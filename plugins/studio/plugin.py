"""Studio: puts the stream's picture together from the scenes on the Studio page, and shows a live preview.

The drawing happens in a helper program in the AI Python (studio_worker.py): it takes VTube Studio's
picture over Spout2, draws every layer of the scene being shown, and sends small preview pictures back.
This plugin gives it:
    the scenes        when the Studio page changes them ("studio.scenes")
    the captions      each sentence as the voice gets it ("say"), cleared once it has been said
    the chat          every message that reaches the show ("audience"); priority ones are highlighted
    the sound levels  for PNGtuber layers: the mixer's meters, while the scene shown has one; and whether the
                      AI is saying a sentence ("say" until "voice.said"), for a voice that plays its own sound
    KaliburOfKuda     for its layers, while the scene shown has one: the voice's own loudness ("x.mouth", 30
                      times a second, from the Kokoro and Edge voices), thinking (a turn has started and no
                      sentence is out yet), "curious" for a chat message and "happy" for a donation, sub,
                      gifted sub or raid
and hands the previews to the window ("ui.studio.preview"), with how VTube Studio's picture is doing.

Sound: a second helper program (sound_worker.py) is the sound mixer: your microphone, the AI's voice,
desktop sound and one program's sound, each with its own volume, set on the Studio page ("sound" in
data/scenes.json, "studio.sound" while a slider moves). Its meters go to the window ("ui.studio.sound").
When the voice plugin hands its sentences over ("voice.audio", the Kokoro voice does), they go into the mix
directly, and desktop sound leaves PostHawk out, so the voice is never in the stream twice.

Going live ("studio.golive" from the Studio page's Go live button): the helper encodes the picture, with
the mixer's sound, with FFmpeg (encoder_worker.py) and sends it to a port on this computer; rtmp.py sends
it on to every platform switched on in the Settings, at once, each through the funnel. "ui.studio.live"
tells the window how it is going.
"""
import os
import threading
import time
from pathlib import Path

import feelings
import rtmp
import streamlog

from posthawk import scenes
from posthawk.helper import HelperError, HelperProcess, find_python
from posthawk.plugins import Broadcast, PluginError
from posthawk.screencap import find_ffmpeg          # noqa: F401  (also used by the tests as plugin.find_ffmpeg)

PREVIEW_WIDTH = 640                     # the Studio page shows it as it is, the Show page at half size
PLATFORMS = (("kick", "Kick", "app"), ("twitch", "Twitch", "app"), ("youtube", "YouTube", "live2"))
SHOW_SETTLE = 30                        # seconds after the show starts before a platform connects (see Session.hold)


def loudness(levels):
    """Each source's average level, in dB, from the mixer's meters ([peak, average], or None while it is off)."""
    return {str(sid): float(v[1]) if isinstance(v, (list, tuple)) and len(v) > 1 and v[1] is not None else None
            for sid, v in (levels or {}).items()}


class Plugin(Broadcast):
    tick_seconds = 0.5
    helper = None
    sound = None
    sound_port = 0
    live = None
    talkers = False                     # the scene shown has a PNGtuber or KaliburOfKuda layer
    riggers = False                     # the scene shown has a KaliburOfKuda layer
    ai_speaking = False
    ai_thinking = False
    show_began = 0.0
    feels = None                        # her mood and emotes from her own words (feelings.py), for KaliburOfKuda
    mood_sent = ""

    def start(self):
        s = self.settings
        self.show_began = time.monotonic()      # plugins start when the show does
        self.feels, self.mood_sent = feelings.Feelings(), ""
        root = self.root = self.folder.parent.parent
        self.live_lock = threading.Lock()
        python = find_python(s.get("ai_python", "ai_python"), root)
        self.data_dir = self._host.manager.paths.data if self._host is not None else root / "data"
        self.scenes, notes = scenes.load(self.data_dir)
        for note in notes:
            self.log(note, "warn")
        width, height = scenes.canvas_size(self.scenes)
        self.said = {}
        self.status("Starting the Studio's helper program...")
        self.helper = HelperProcess(python, self.folder / "studio_worker.py", name="studio",
                                    log_path=self.log_file("studio_helper.log"))
        ready = self.helper.start({"width": width, "height": height, "preview_width": PREVIEW_WIDTH,
                                   "preview_fps": float(s.get("preview_fps", 8)), "flip": bool(s.get("flip_vtube")),
                                   "ffmpeg": find_ffmpeg(s.get("ffmpeg", "ffmpeg"), root),
                                   "fps": int((self.scenes.get("canvas") or {}).get("fps", 30)),
                                   "capture_log": str(self.log_file("studio_capture.log"))},
                                  timeout=float(s.get("load_seconds", 120)), should_stop=lambda: self.stopping,
                                  on_note=self.status)
        if ready.get("problem"):
            self.log(f"VTube Studio's picture cannot be shown: {ready['problem']}. docs/ASSEMBLY_GUIDE.md, "
                     "\"The Studio\", explains.", "warn")
        self._send_scene()
        self.preview_id = self.helper.ask("preview")
        self.reader = threading.Thread(target=self._previews, args=(self.preview_id,), name="studio-preview",
                                       daemon=True)
        self.reader.start()
        self._start_sound(python)
        self.log(f"The Studio is running, showing \"{scenes.active(self.scenes)['name']}\".", "good")

    # ---- the sound mixer ------------------------------------------------------------------------------
    def _start_sound(self, python):
        """The sound mixer's own helper program. Without it the Studio still works, with a silent stream."""
        self.voice_direct = self._voice_direct()
        self.status("Starting the sound mixer...")
        sound = HelperProcess(python, self.folder / "sound_worker.py", name="studio_sound",
                              log_path=self.log_file("studio_sound_helper.log"))
        try:
            ready = sound.start({"sound": self.scenes.get("sound"), "core_pid": os.getpid(),
                                 "voice_direct": self.voice_direct},
                                timeout=float(self.settings.get("load_seconds", 120)),
                                should_stop=lambda: self.stopping, on_note=self.status)
        except HelperError as e:
            sound.close(wait=0)
            if not self.stopping:
                self.log(f"The sound mixer could not start, so the stream will be silent: {e}", "warn")
                self._publish("ui.studio.sound", {"problem": f"The sound mixer could not start: {e}"})
            return
        self.sound, self.sound_port = sound, int(ready.get("port") or 0)
        if not ready.get("per_program"):
            self.log("Per-program sound is not available here (it needs Windows), so desktop sound is recorded "
                     "as a whole and \"A program\" cannot be used.", "warn")
        threading.Thread(target=self._meters, args=(sound, sound.ask("meters")), name="studio-meters",
                         daemon=True).start()

    def _voice_direct(self):
        """Whether the voice plugin in use hands its sentences over ("voice.audio"), so they go into the mix."""
        manager = self._host.manager if self._host is not None else None
        try:
            return bool(manager.shares_sound()) if manager is not None else False
        except AttributeError:
            return False

    def _sound_set(self):
        self._tell_sound("set", sound=self.scenes.get("sound"), voice_direct=self.voice_direct)

    def _tell_sound(self, do, **fields):
        sound = self.sound
        if sound is None or not sound.alive:
            return
        try:
            sound.forget(sound.ask(do, **fields))
        except HelperError:
            pass

    def _meters(self, sound, rid):
        try:
            for msg in sound.stream(rid, timeout=30, should_stop=lambda: self.stopping or self.sound is not sound):
                if "levels" in msg:
                    self._publish("ui.studio.sound", {"levels": msg["levels"], "master": msg.get("master"),
                                                      "notes": msg.get("notes") or {}})
                    if self.talkers:
                        self._tell("levels", levels=loudness(msg["levels"]))
        except HelperError as e:
            if not self.stopping and self.sound is sound:
                self.log(f"The sound mixer stopped: {e}. The stream is silent until the show is started again.",
                         "warn")
                self._publish("ui.studio.sound", {"problem": f"The sound mixer stopped: {e}"})

    def stop(self):
        self._end_live("the show was stopped")
        helper, self.helper = self.helper, None
        if helper is not None:
            helper.close()
        sound, self.sound = self.sound, None
        if sound is not None:
            sound.close()
        self._publish("ui.studio.preview", None)
        self._publish("ui.studio.sound", None)

    def cancel(self):
        if self.stopping:
            for helper in (self.helper, self.sound):
                if helper is not None:
                    helper.close(wait=0)        # wakes the preview and meter readers at once

    def tick(self):
        if self.helper is not None and not self.helper.alive and not self.stopping:
            self._end_live("the Studio's helper program stopped")
            raise PluginError(f"The Studio's helper program stopped: {self.helper.reason or 'no reason given'}")
        if self.feels is not None and self.mood_sent:      # a mood fades by itself when nothing feeds it
            self._mood(self.feels.later(time.monotonic()))
        direct = self._voice_direct()
        if self.sound is not None and direct != getattr(self, "voice_direct", direct):
            self.voice_direct = direct          # the voice plugin was switched: its sentences come in, or not
            self._sound_set()

    # ---- show messages --------------------------------------------------------------------------------
    def on_event(self, topic, data):
        if topic == "studio.golive" and isinstance(data, dict):
            if data.get("on"):
                self._go_live()
            else:
                self._end_live("you ended it")
        elif topic == "studio.reconnect" and isinstance(data, dict):
            self._reconnect(str(data.get("name") or ""))
        elif topic == "studio.scenes" and isinstance(data, dict):
            self.scenes = scenes.clean(data)[0]
            self._send_scene()
            self._sound_set()
        elif topic == "studio.sound" and isinstance(data, dict):
            self.scenes = dict(self.scenes, sound=scenes.clean_sound(data))
            self._sound_set()
        elif topic == "voice.audio" and isinstance(data, dict):
            self._tell_sound("voice", **{k: data[k] for k in ("play", "stop") if k in data})
        elif topic == "say" and isinstance(data, dict):
            self._tell("caption", text=str(data.get("text") or ""))
            self._speaking(True)
            self._thinking(False)
            self._feel(data)
        elif topic == "turn.start":
            self._thinking(True)
        elif topic in ("voice.said", "turn.end"):
            self._tell("caption", text="")
            self._speaking(False)
            if topic == "turn.end":
                self._thinking(False)
        elif topic == "show" and isinstance(data, dict) and data.get("state") in ("off", "paused"):
            self._tell("caption", text="")
            self._speaking(False)
            self._thinking(False)
            if self.feels is not None and data.get("state") == "off":
                self._mood(self.feels.clear())
        elif topic == "audience" and isinstance(data, dict) and data.get("lane") != "creator":   # not your mic
            priority = data.get("lane") == "priority"
            platform = str((data.get("event") or {}).get("platform") or "")
            self._tell("chat", text=str(data.get("summary") or ""), priority=priority, platform=platform)
            if self.riggers:
                self._tell("react", what="flutter" if priority else "curious")
        elif topic == "x.mouth" and isinstance(data, dict) and self.riggers:
            self._tell("mouth", level=data.get("level", 0))

    def _send_scene(self):
        width, height = scenes.canvas_size(self.scenes)
        scene = scenes.active(self.scenes)
        self._tell("scene", width=width, height=height, layers=scene["layers"], name=scene["name"])
        self.showing = scene["name"]
        shown = [layer["kind"] for layer in scene["layers"] if layer.get("visible", True)]
        self.riggers = "kalibur" in shown
        self.talkers = self.riggers or "pngtuber" in shown

    def _speaking(self, on):
        """Whether the AI is saying a sentence. It lights up a PNGtuber that follows the AI's voice when that voice
        plays its own sound (the Windows voice), so it is not in the mix and has no meter."""
        if on != self.ai_speaking:
            self.ai_speaking = on
            self._tell("speaking", on=on)

    def _feel(self, said):
        """A sentence of the AI's own is being spoken: her stage directions and her words set off her emotes and
        lean her mood (KaliburOfKuda layers; "Her own words move her" in the Studio's settings)."""
        if self.feels is None or not self.riggers or not self.settings.get("avatar_feelings", True):
            return
        if said.get("origin") != "brain":                   # a message read out is not her own words
            return
        actions = [str(a) for a in said.get("actions") or [] if isinstance(a, str)]
        emotes, mood = self.feels.heard(str(said.get("text") or ""), actions, time.monotonic())
        for emote in emotes:
            self._tell("react", what=emote)
        self._mood(mood)

    def _mood(self, mood):
        if mood != self.mood_sent:
            self.mood_sent = mood
            self._tell("mood", name=mood)
            if mood:
                self.log(f"Her words set her mood: {mood}.")

    def _thinking(self, on):
        """Whether the AI's brain is working on a turn and has not said its first sentence yet (KaliburOfKuda)."""
        if on != self.ai_thinking:
            self.ai_thinking = on
            if self.riggers or not on:
                self._tell("thinking", on=on)

    def _tell(self, do, **fields):
        """Send the helper a quick request, without waiting for its answer."""
        helper = self.helper
        if helper is None or not helper.alive:
            return
        try:
            helper.forget(helper.ask(do, **fields))
        except HelperError:
            pass

    # ---- previews -----------------------------------------------------------------------------------
    def _previews(self, rid):
        helper = self.helper
        last = None
        try:
            for msg in helper.stream(rid, timeout=30, should_stop=lambda: self.stopping):
                if msg.get("png"):
                    self._publish("ui.studio.preview", {"png": msg["png"], "w": msg.get("w"), "h": msg.get("h")})
                words = self._words(msg)
                if words != last:
                    last = words
                    self.status(words)
                    self._publish("ui.studio.state", {"words": words})
        except HelperError as e:
            if not self.stopping:
                self.log(f"The Studio's preview stopped: {e}", "warn")

    def _words(self, msg):
        vtube = str(msg.get("vtube") or "")
        if vtube == "waiting":
            vtube = "VTube Studio: waiting for its picture (switch on Spout2 in VTube Studio's settings)"
        elif vtube.startswith("connected"):
            vtube = "VTube Studio: " + vtube
        words = f"Showing \"{getattr(self, 'showing', '')}\". {vtube[:1].upper() + vtube[1:]}."
        captures = [str(c) for c in msg.get("captures") or []]
        if captures:
            words += " Capturing " + ", ".join(captures) + "."
        problems = [str(p) for p in msg.get("problems") or []]
        return " ".join([words] + problems)

    # ---- going live -----------------------------------------------------------------------------------
    def _go_live(self):
        s = self.settings
        if self.live is not None:
            return
        chosen, missing = [], []
        for key, name, app in PLATFORMS:
            if not s.get(f"{key}_on"):
                continue
            stream_key = rtmp.tidy_key(s.get(f"{key}_key"))       # without quotation marks pasted along with it
            if not stream_key:
                missing.append(name)
                continue
            if key == "twitch" and s.get("twitch_test"):
                stream_key += "?bandwidthtest=true"          # Twitch's test run: nobody sees it
            chosen.append((name, s.get(f"{key}_server"), stream_key, app))
        problem = ""
        if missing:
            where = f"{missing[0]}'s" if len(missing) == 1 else "each one's"
            problem = (f"Paste your stream key for {' and '.join(missing)} first: Plugins page, under Broadcast, "
                       f"the Settings under {where} Stream.")
        elif not chosen:
            problem = ("Switch on at least one platform's Stream first: Plugins page, under Broadcast (with its "
                       "stream key in the Settings under it).")
        ffmpeg = "" if problem else find_ffmpeg(s.get("ffmpeg", "ffmpeg"), self.root)
        if not problem and not ffmpeg:
            problem = ("FFmpeg was not found. docs/ASSEMBLY_GUIDE.md, \"FFmpeg\", says where to get it and where "
                       "to put it.")
        nvenc_ffmpeg = str(s.get("ffmpeg_nvenc") or "").strip()
        if not problem and s.get("encoder") == "NVIDIA (NVENC)" and nvenc_ffmpeg:
            where = Path(nvenc_ffmpeg.strip('"').strip("'"))       # an older FFmpeg, only for encoding with NVENC
            where = where if where.is_absolute() else Path(self.root) / where
            ffmpeg = find_ffmpeg(str(where), self.root) if where.exists() else ""     # never another one instead
            if not ffmpeg:
                problem = (f"The FFmpeg for NVENC was not found at {nvenc_ffmpeg}. Check \"FFmpeg for NVENC\" in "
                           "the Studio's Settings, or leave it empty.")
        fan = rtmp.Fanout(lambda words: self.log(f"Going live: {words}", "warn"))
        sessions = []
        if not problem:
            try:
                for name, server, stream_key, app in chosen:
                    session = rtmp.Session(name, server, stream_key, app, self._dial, fan, self._changed)
                    session.hold = self._hold(fan, session.host, session.port)
                    sessions.append(session)
            except ValueError as e:
                name = chosen[len(sessions)][0]
                problem = f"{name}: {e}. Check it: Plugins page, under Broadcast, the Settings under {name}'s Stream."
        if problem:
            fan.stop()
            self.log(f"Not live: {problem}", "warn")
            self._publish("ui.studio.live", {"live": False, "words": f"Not live. {problem}"})
            return
        fan.sessions = sessions
        width, height = scenes.canvas_size(self.scenes)
        fps = int((self.scenes.get("canvas") or {}).get("fps", 30))
        logs = self.log_file("x")
        for session in sessions if logs is not None else []:         # each platform's own log and recording
            session.log = streamlog.StreamLog(logs.parent, session.name, session.private)
            session.log.start(f"Asked for: {session.host}/{session.app} ({'RTMPS' if session.tls else 'RTMP'}), "
                              f"{width}x{height} at {fps} fps, {int(s.get('kbps', 6000))} kbps, "
                              f"{s.get('encoder', 'Processor (x264)')}"
                              + (f" on card {s.get('gpu', 'any')}" if s.get('encoder') == 'NVIDIA (NVENC)' else "")
                              + ". The stream key is never written here.")
        live = {"fan": fan, "sessions": sessions, "encoder": "starting the encoder...", "began": time.time(),
                "rid": None, "said": {}}
        with self.live_lock:
            self.live = live
        fan.start()
        for session in sessions:
            session.start()
        try:
            live["rid"] = self.helper.ask(
                "golive", ffmpeg=ffmpeg, port=fan.port, fps=fps, encoder=s.get("encoder", "Processor (x264)"),
                kbps=int(s.get("kbps", 6000)), gpu=str(s.get("gpu", "any")), audio_kbps=160,
                sound_port=self.sound_port if self.sound is not None and self.sound.alive else 0,
                log=str(self.log_file("studio_ffmpeg.log")))
        except HelperError as e:
            self._end_live(f"the helper program could not start the encoder ({e})")
            return
        threading.Thread(target=self._encoding, args=(live,), name="studio-live", daemon=True).start()
        names = " and ".join(session.name for session in sessions)
        self.log(f"Going live on {names} ({width}x{height}, {fps} fps, {int(s.get('kbps', 6000))} kbps, "
                 f"{s.get('encoder', 'Processor (x264)')}).", "good")
        self._show_live()

    def _reconnect(self, name):
        live = self.live
        session = next((x for x in live["sessions"] if x.name == name), None) if live is not None else None
        if session is None:
            return
        self.log(f"{name}: reconnecting, as you asked.", "info")
        if session.log is not None:
            session.log.write("You pressed Reconnect.")
        session.reconnect()

    def _dial(self, host, port, tls):
        return self.connect(host, port, tls=tls, timeout=15)

    def _encoding(self, live):
        """Follow the helper's encoder until it ends; then the stream ends too."""
        reason = "the encoder stopped"
        try:
            for msg in self.helper.stream(live["rid"], timeout=60, should_stop=lambda: self.live is not live):
                if msg.get("state"):
                    live["encoder"] = str(msg["state"])
                    self._show_live()
        except HelperError as e:
            reason = f"the encoder stopped: {e}"
        except Exception as e:                  # the helper was closed meanwhile
            reason = f"the encoder stopped ({type(e).__name__})"
        if self.live is live:
            self._end_live(reason)

    def _hold(self, fan, host, port):
        """Why a platform should not connect yet ("" when it may): the funnel would refuse it (closed, or the
        platform not approved: waited for as long as it lasts, instead of being refused every 10 seconds; on
        2026-11-18 YouTube showed a stream started that way as live but got no video), the show has only just
        started (helpers and models still loading), or the encoder is not yet keeping a steady pace."""
        def hold():
            refused = self.can_reach(host, port)
            if refused:
                return (f"the funnel would refuse it: {refused}. Open the funnel, and approve this platform's "
                        "Stream, on the Internet page")
            settle = SHOW_SETTLE - (time.monotonic() - self.show_began)
            if settle > 0:
                return f"letting the show settle after starting ({int(settle) + 1} s more)"
            if not fan.steady():
                return "letting the encoder settle into a steady pace"
            return ""
        return hold

    def _changed(self, session):
        """A platform's line changed (called from its thread)."""
        live = self.live
        if live is None:
            return
        said = live["said"].get(session.name)
        now = (session.live, session.words.split(" Trying again")[0].split(",")[0])
        if said != now:
            live["said"][session.name] = now
            if session.live and session.words.startswith("live"):
                self.log(f"{session.name}: live.", "good")
            elif session.words.startswith("not live"):
                self.log(f"{session.name}: {session.words}", "warn")
        self._show_live()

    def _show_live(self):
        live = self.live
        if live is None:
            return
        minutes, seconds = divmod(int(time.time() - live["began"]), 60)
        hours, minutes = divmod(minutes, 60)
        on = [x.name for x in live["sessions"] if x.live]
        words = f"LIVE {hours}:{minutes:02d}:{seconds:02d}" if on else "Starting..."
        lines = [f"{words}. Encoder: {live['encoder']}"]
        lines += [f"{x.name}: {x.words}" for x in live["sessions"]]
        self.status(f"Live on {', '.join(on)}." if on else "Going live...")
        self._publish("ui.studio.live", {"live": True, "on": on, "words": "\n".join(lines),
                                         "platforms": [x.name for x in live["sessions"]]})

    def _end_live(self, reason):
        with self.live_lock:
            live, self.live = self.live, None
        if live is None:
            return
        helper = self.helper
        if live["rid"] is not None and helper is not None:
            helper.cancel(live["rid"])          # FFmpeg finishes, then the platforms' lines close
        time.sleep(0.2)
        for session in live["sessions"]:
            session.stop()
        live["fan"].stop()
        for session in live["sessions"]:
            session.join(5)
        minutes = int(time.time() - live["began"]) // 60
        self.log(f"The stream ended after {minutes} minute(s): {reason}.", "good")
        self.status("The stream ended.")
        self._publish("ui.studio.live", {"live": False, "on": [], "words": f"Not live. The stream ended: {reason}."})

    def _publish(self, topic, data):
        if self._host is not None:
            self._host.manager.bus.publish(topic, data)
