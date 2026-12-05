"""Wires the core together: settings, the bus, the funnel and its outer wall, the plugins and the director.

The window (window.py) only ever talks to this class. Everything here is safe
to call from the window: each method returns at once and the real work happens
on background threads, so the window never freezes.

Loading and unloading plugins is done by ONE helper thread, the "stagehand",
strictly in the order the buttons were pressed. So "End the show" followed
quickly by "Start the show" always unloads first and then loads again.
"""
import copy
import queue
import threading
import time
import traceback

from . import APP_NAME, VERSION, character, scenes
from .activity import ActivityLog, rotate
from .bus import Bus
from .director import PAUSED, Director
from .events import make_event
from .funnel import Funnel
from .plugins import PluginManager
from .settings import Paths, Secrets, Settings
from .wall import OuterWall


class App:
    def __init__(self, root, home=None, guard=True, clock=time.time, wall=None):
        """root: the PostHawk folder. home: where data/ and logs/ go (tests pass a temporary folder).
        guard=False leaves Python's networking unguarded (only the tests of other parts use that).
        wall: the funnel's outer wall (wall.OuterWall unless a test passes a stand-in)."""
        self.paths = Paths(root, home)
        self.paths.make()
        for name in ("plugin_errors.log", "core_errors.log"):
            rotate(self.paths.logs / name)
        self.bus = Bus()
        self.settings = Settings(self.paths.data / "settings.json")
        self.secrets = Secrets(self.paths.data / "secrets.json")
        self.log = ActivityLog(self.paths.logs, self.bus)
        self.settings.watch = self._setting_changed        # your changes go in the activity log, with the time
        self.funnel = Funnel(self.paths.data, self.paths.logs, self.bus)
        if guard:
            self.funnel.start_guard()
        self.plugins = PluginManager(self.paths, self.settings, self.secrets, self.bus, self.log,
                                     self.funnel, self.submit)
        self.wall = wall if wall is not None else OuterWall(self.paths.root, self.paths.logs, self.plugins,
                                                            self.funnel, self.log, self.bus)
        self.funnel.gate = self.wall.ready      # the funnel opens only while the outer wall is up
        self.character, self._persona, self.topic = {}, "", ""
        self._read_character()
        self.scenes, scene_notes = scenes.load(self.paths.data)
        if scenes.SOUND_NEW in scene_notes:     # a scenes file from before the sound mixer: start it from the old settings
            scene_notes = [note for note in scene_notes if note != scenes.SOUND_NEW]
            self._first_sound()
        self.director = Director(self.bus, self.settings, self.plugins, self.log,
                                 persona=lambda: self._persona, topic=lambda: self.topic, clock=clock,
                                 name=lambda: str((self.character or {}).get("name", "") or ""))
        self._box = self.bus.mailbox("director", ["audience.in", "brain.sentence", "brain.end", "voice.said",
                                                  "vision.note", "brain.note", "control"], limit=5000)
        self._quit = threading.Event()
        self._thread = None
        # Every End / STOP EVERYTHING press raises this number. A Start carries the number it saw when it was
        # pressed, so a Start that is still loading plugins can never switch the show back on after a stop.
        self._gen = 0
        self._gen_lock = threading.Lock()
        self._showing = False                   # True from "Start the show" until "End" / STOP EVERYTHING
        self._jobs = queue.Queue()
        self._stagehand = threading.Thread(target=self._stagehand_run, name="stagehand", daemon=True)
        self._stagehand.start()
        for notice in self.settings.notices + self.secrets.notices:
            self.log.write(notice, "warn")
        for update in self.settings.updates:
            self.log.write(update)
        for note in scene_notes:
            self.log.write(note, "warn")
        self.log.write(f"{APP_NAME} {VERSION} started. The show is off. Nothing is loaded yet.")

    # ---- the director's thread -----------------------------------------------------

    def _setting_changed(self, key, before, after):
        """A show setting changed (the Settings page): written to the activity log, so what you changed during a
        stream, and when, can be lined up with how the AI behaved."""
        def shown(v):
            return "on" if v is True else "off" if v is False else "not set" if v is None else str(v)
        self.log.write(f"You changed a show setting: {key.split('.', 1)[1].replace('_', ' ')}: {shown(before)} -> "
                       f"{shown(after)}.")
    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="director", daemon=True)
            self._thread.start()
            self.wall.start()                   # a first look at the wall, then a watch while the funnel is open

    def _run(self):
        while not self._quit.is_set():
            msg = self._box.get(0.1)
            try:
                if msg is None:
                    self.director.tick()
                elif msg[0] != "_quit":
                    self.director.handle(msg[0], msg[1])
            except Exception:
                self._core_problem(traceback.format_exc())

    def _core_problem(self, details):
        try:
            with open(self.paths.logs / "core_errors.log", "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S\n") + details + "\n")
        except OSError:
            pass
        self.log.write("An internal problem happened. Details were saved in logs/core_errors.log.", "bad")

    def _job(self, fn, *args):
        """Give the stagehand a job. Returns an Event that is set when the job is done."""
        done = threading.Event()
        self._jobs.put((fn, args, done))
        return done

    def _stagehand_run(self):
        while True:
            item = self._jobs.get()
            if item is None:
                return
            fn, args, done = item
            try:
                fn(*args)
            except Exception:
                self._core_problem(traceback.format_exc())
            finally:
                done.set()

    # ---- audience messages in --------------------------------------------------------
    def submit(self, kind, user="", text="", platform="", amount=0.0, currency="", count=1,
               source="rehearsal", data=None):
        """Hand one audience message to the show. Chat plugins use this (through self.post),
        and so do the Rehearse buttons in the window. Raises ValueError for an unknown kind."""
        event = make_event(kind, user=user, text=text, platform=platform, amount=amount, currency=currency,
                           count=count, source=source, data=data,
                           max_chars=self.settings.number("show.max_message_chars", 300, 20, 4000))
        self.bus.publish("audience.in", event)
        return event

    # ---- the buttons -------------------------------------------------------------------
    def _control(self, action, gen=None):
        self.bus.publish("control", {"action": action, "gen": self._gen if gen is None else gen})

    def _stop_number(self):
        with self._gen_lock:
            self._gen += 1
            return self._gen

    def start_show(self):
        """Off -> load every plugin that is switched on, then go live. Paused -> live again."""
        if not self._showing:
            self._showing = True
            return self._job(self._go_live, self._gen)
        self._control("start")
        return None

    def _go_live(self, gen):
        if gen != self._gen:                    # End or STOP EVERYTHING was pressed before we got here
            return
        self._read_character()                  # in case the files were changed by hand
        self.plugins.start_all()                # may take a while (a big AI model)
        if gen != self._gen:                    # ...or while the plugins were loading
            self.plugins.stop_all()
            return
        self._control("start", gen)

    # ---- the character and today's topic --------------------------------------------------
    def _read_character(self):
        self.character = character.load(self.paths.data)
        self._persona = character.to_text(self.character)
        self.topic = character.load_topic(self.paths.data)

    def save_character(self, card):
        """Keep the character (Character page). It is used from the next reply on. Returns notes to show."""
        try:
            notes = character.save(self.paths.data, card)
        except OSError as e:
            return [f"The character could not be saved: {e}"]
        self.character = character.load(self.paths.data)
        self._persona = character.to_text(self.character)
        self.log.write("The character was saved. The AI uses it from its next reply.", "good")
        return notes

    def set_topic(self, text):
        """Keep today's topic (Show page). Returns it as kept (cut to its longest allowed length)."""
        try:
            self.topic = character.save_topic(self.paths.data, text)
        except OSError as e:
            self.log.write(f"Today's topic could not be saved: {e}", "warn")
            self.topic = str(text or "").strip()[:character.TOPIC_MOST]
        return self.topic

    # ---- the Studio's scenes --------------------------------------------------------------------------
    def save_scenes(self, data):
        """Keep the scenes (Studio page) and tell the Studio plugin. Returns them as kept."""
        try:
            self.scenes = scenes.save(self.paths.data, data)
        except OSError as e:
            self.log.write(f"The scenes could not be saved: {e}", "warn")
            self.scenes = scenes.clean(data)[0]
        self.bus.publish("studio.scenes", copy.deepcopy(self.scenes))
        return self.scenes

    def _first_sound(self):
        data = copy.deepcopy(self.scenes)
        data["sound"] = scenes.sound_from_old(data.get("sound"), self.settings.plugin_values("studio"))
        try:
            self.scenes = scenes.save(self.paths.data, data)
        except OSError:
            self.scenes = scenes.clean(data)[0]

    def save_sound(self, sound, keep=True):
        """The sound mixer's settings (Studio page): sent to the Studio plugin at once, and kept in data/scenes.json
        when keep is True (a slider being dragged is kept once it is let go). Returns them as kept."""
        data = copy.deepcopy(self.scenes)
        data["sound"] = scenes.clean_sound(sound)
        if keep:
            try:
                data = scenes.save(self.paths.data, data)
            except OSError as e:
                self.log.write(f"The sound settings could not be saved: {e}", "warn")
        self.scenes = data
        self.bus.publish("studio.sound", copy.deepcopy(data["sound"]))
        return data["sound"]

    def show_scene(self, scene_id):
        """Show another scene (Studio page). Returns the scenes as kept."""
        if scenes.find(self.scenes, scene_id) is None:
            return self.scenes
        data = copy.deepcopy(self.scenes)
        data["active"] = scene_id
        self.log.write(f"Showing the scene \"{scenes.find(data, scene_id)['name']}\".")
        return self.save_scenes(data)

    def talk_now(self):
        """The AI talks about today's topic as soon as nothing else is being said or waiting."""
        self._control("monologue")

    def pause(self):
        self._control("pause")

    def resume(self):
        self._control("resume")

    def skip(self):
        self._control("skip")

    def end_show(self):
        """Stop answering and unload every plugin (frees memory, for example the graphics card)."""
        self._showing = False
        self._control("end", self._stop_number())
        return self._job(self.plugins.stop_all)

    def panic(self):
        """STOP EVERYTHING: silence, show off, plugins unloaded, internet funnel closed."""
        self._showing = False
        gen = self._stop_number()
        self._control("panic", gen)
        self.funnel.set_open(False, "STOP EVERYTHING was pressed")
        self.log.write("STOP EVERYTHING was pressed: the show is off and the funnel is closed.", "bad")
        return self._job(self.plugins.stop_all)

    def set_plugin(self, plugin_id, on):
        return self._job(self.plugins.set_enabled, plugin_id, bool(on))

    @property
    def state(self):
        return self.director.state

    @property
    def is_paused(self):
        return self.director.state == PAUSED

    # ---- closing -----------------------------------------------------------------------
    def shutdown(self):
        if self._quit.is_set():
            return
        self._showing = False
        self._stop_number()
        self._quit.set()
        self._box.put("_quit", None)
        self._jobs.put(None)                    # the stagehand finishes the job it is on, then stops
        self.wall.stop()
        try:
            self.plugins.stop_all()
        finally:
            self.funnel.set_open(False, "PostHawk is closing")
            if self._thread is not None:
                self._thread.join(3)
            self.log.write(f"{APP_NAME} closed.")
