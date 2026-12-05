"""Plugins: finding them, loading them, running them safely, and switching them on and off."""
import json
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support.helpers import ROOT, private_folders, shipped, wait_for      # noqa: E402

from posthawk.activity import ActivityLog       # noqa: E402
from posthawk.bus import Bus                    # noqa: E402
from posthawk.events import make_event          # noqa: E402
from posthawk.funnel import Funnel              # noqa: E402
from posthawk.plugins import TOPICS, PluginManager, discover, read_manifest   # noqa: E402
from posthawk.settings import Paths, Secrets, Settings                # noqa: E402


def write_plugin(root, pid, slot, code, **card):
    folder = Path(root) / "plugins" / pid
    folder.mkdir(parents=True, exist_ok=True)
    card = {"name": pid.replace("_", " ").title(), "slot": slot, "on_by_default": True, **card}
    (folder / "plugin.json").write_text(json.dumps(card), encoding="utf-8")
    (folder / "plugin.py").write_text(textwrap.dedent(code), encoding="utf-8")
    return folder


# The only shipped plugins allowed to use the internet, and the one address each may reach.
INTERNET = {"youtube_chat": [("www.googleapis.com", 443)], "twitch_chat": [("irc-ws.chat.twitch.tv", 443)],
            "kick_chat": [("ws-us2.pusher.com", 443), ("kick.com", 443), ("web.kick.com", 443)],
            "edge_voice": [("speech.platform.bing.com", 443)], "elevenlabs_voice": [("api.elevenlabs.io", 443)],
            "studio": [("fa723fc1b171.global-contribute.live-video.net", 443),
                       ("ingest.global-contribute.live-video.net", 443), ("a.rtmps.youtube.com", 443)]}

class Stage:
    """A plugin manager on a temporary folder, with everything it needs."""

    def __init__(self, root):
        self.paths = Paths(root)
        self.paths.make()
        self.bus = Bus()
        self.box = self.bus.mailbox("test", ["*"])
        self.settings = Settings(self.paths.data / "settings.json")
        self.secrets = Secrets(self.paths.data / "secrets.json")
        self.log = ActivityLog(self.paths.logs, self.bus)
        self.funnel = Funnel(self.paths.data, self.paths.logs, self.bus)
        self.funnel.start_guard()
        self.posted = []
        self.m = PluginManager(self.paths, self.settings, self.secrets, self.bus, self.log, self.funnel,
                               lambda kind, **kw: self.posted.append((kind, kw)))
        self.seen = []

    def of(self, topic):
        while True:
            msg = self.box.get_nowait()
            if msg is None:
                break
            self.seen.append(msg)
        return [d for (t, d) in self.seen if t == topic]

    def state(self, pid):
        return self.m.hosts[pid].state

    def log_has(self, part):
        return any(part in line["text"] for line in self.log.recent)


CHAT = '''
    from posthawk.plugins import ChatSource
    class Plugin(ChatSource):
        tick_seconds = 0.05
        def start(self):
            (self.folder / "started.txt").write_text("yes")
            self.status("connected")
        def tick(self):
            self.post("donation", user="Sam", text="hello", amount=5, mood="happy")
        def stop(self):
            (self.folder / "stopped.txt").write_text("yes")
'''
BRAIN = '''
    from posthawk.plugins import Brain
    class Plugin(Brain):
        def reply(self, event, context):
            for n in range(1, 6):
                if context["cancelled"]() or not self.wait(0.05):
                    return
                yield f"Sentence number {n} for {event.user}. "
'''
BRAIN_TEXT = '''
    from posthawk.plugins import Brain
    class Plugin(Brain):
        def reply(self, event, context):
            if event.text == "crash":
                raise RuntimeError("model fell over")
            return "One plain answer. And a second sentence here."
'''
VOICE = '''
    from posthawk.plugins import Voice
    class Plugin(Voice):
        def speak(self, text):
            if "explode" in text:
                raise RuntimeError("speaker on fire")
            with open(self.folder / "spoken.txt", "a") as f:
                f.write(text + "\\n")
'''


class Finding(unittest.TestCase):
    def test_a_private_plugin_is_left_out_of_the_shipped_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".gitignore").write_text("# mine\nmodels/\nMy_Own/\n*.gguf\n", encoding="utf-8")
            self.assertEqual(private_folders(tmp), {"models", "my_own"})
            self.assertEqual(shipped(["studio", "my_own", "MY_OWN", "edge_voice"], tmp), ["edge_voice", "studio"])
        self.assertEqual(shipped(["studio", "edge_voice"]), ["edge_voice", "studio"])     # the real list hides none

    def test_the_plugins_that_ship_with_posthawk_are_all_valid(self):
        found = {i.id: i for i in discover(ROOT / "plugins")}
        found = {pid: found[pid] for pid in shipped(found)}     # not a private plugin of the owner's own
        self.assertEqual(sorted(found), ["creator_mic", "edge_voice", "elevenlabs_voice", "kick_chat", "kokoro_voice", "llama_brain", "piper_voice", "placeholder_brain", "practice_chat",
                                         "screen_vision", "studio", "twitch_chat", "vtube_studio", "windows_voice", "word_filter",
                                         "youtube_chat"])
        for info in found.values():
            self.assertEqual(info.problem, "", info.id)
            self.assertEqual(info.license, "MIT")
            if info.id in INTERNET:             # the shipped plugins that use the internet, and exactly where
                self.assertEqual([(n["host"], n["port"]) for n in info.network], INTERNET[info.id])
                self.assertFalse(info.default_on, "nothing reaches the internet until it is switched on")
            else:
                self.assertEqual(info.network, [], "nothing else shipped may ask for the internet")
            self.assertTrue(info.about and info.needs)
        self.assertEqual({i.slot for i in found.values()}, {"brain", "chat", "voice", "filter", "extra", "broadcast",
                                                            "vision", "hearing"})
        self.assertFalse(found["creator_mic"].default_on, "hearing waits until it is switched on")
        self.assertEqual(found["creator_mic"].helper_packages, ["faster_whisper", "numpy", "soundcard"])
        self.assertFalse(found["vtube_studio"].default_on, "the avatar plugin waits until it is switched on")
        self.assertFalse(found["screen_vision"].default_on, "vision waits until it is switched on")
        self.assertFalse(found["studio"].default_on, "the Studio waits until it is switched on")
        self.assertFalse(found["practice_chat"].default_on, "pretend viewers must never be on by default")
        for pid, package in (("llama_brain", "llama_cpp"), ("kokoro_voice", "kokoro_onnx")):
            self.assertFalse(found[pid].default_on, "the AI models wait until they are switched on")
            self.assertEqual(found[pid].helper_packages, [package])

    def test_a_broken_plugin_is_reported_in_plain_words_not_crashed_on(self):
        root = Path(tempfile.mkdtemp())
        write_plugin(root, "good_one", "chat", CHAT)
        (write_plugin(root, "bad_json", "chat", CHAT) / "plugin.json").write_text("{ nope", encoding="utf-8")
        write_plugin(root, "bad_slot", "teleporter", CHAT)
        (write_plugin(root, "no_code", "chat", CHAT) / "plugin.py").unlink()
        write_plugin(root, "Bad-Name", "chat", CHAT)
        write_plugin(root, "bad_field", "chat", CHAT, settings=[{"key": "x", "type": "slider"}])
        write_plugin(root, "bad_net", "chat", CHAT, network=[{"host": "a.example"}])
        write_plugin(root, "bad_packages", "chat", CHAT, helper_packages=["llama-cpp-python"])
        write_plugin(root, "_ignored", "chat", CHAT)
        found = {i.id: i for i in discover(root / "plugins")}
        self.assertNotIn("_ignored", found)
        self.assertEqual(found["good_one"].problem, "")
        for pid, words in [("bad_json", "could not be read"), ("bad_slot", "must be one of"),
                           ("no_code", "plugin.py is missing"), ("Bad-Name", "lowercase"),
                           ("bad_field", "type"), ("bad_net", "host"), ("bad_packages", "helper_packages")]:
            self.assertIn(words, found[pid].problem, pid)
        s = Stage(root)
        self.assertFalse(s.m.enabled("bad_slot"))
        self.assertTrue(s.log_has("cannot be used"))
        s.m.start_all()
        self.assertTrue(wait_for(lambda: s.state("good_one") == "ready"))
        self.assertEqual(s.state("bad_json"), "off")
        s.m.stop_all()

    def test_settings_form_values(self):
        root = Path(tempfile.mkdtemp())
        write_plugin(root, "demo", "extra", "from posthawk.plugins import Extra\nclass Plugin(Extra): pass\n",
                     settings=[{"key": "speed", "type": "number", "default": 4, "min": 1, "max": 10},
                               {"key": "ratio", "type": "number", "default": 0.5},
                               {"key": "loud", "type": "checkbox", "default": True},
                               {"key": "mode", "type": "choice", "choices": ["a", "b"], "default": "b"},
                               {"key": "title", "type": "text", "default": "hi"},
                               {"key": "stream_key", "type": "secret"}])
        s = Stage(root)
        self.assertEqual(s.m.values("demo"), {"speed": 4, "ratio": 0.5, "loud": True, "mode": "b",
                                               "title": "hi", "stream_key": ""})
        s.m.set_values("demo", {"speed": "99", "mode": "zzz", "loud": False, "stream_key": "live_abc123"})
        v = s.m.values("demo")
        self.assertEqual((v["speed"], v["mode"], v["loud"], v["stream_key"]), (10, "b", False, "live_abc123"))
        settings_file = (root / "data" / "settings.json").read_text(encoding="utf-8")
        self.assertNotIn("live_abc123", settings_file, "a private value must never be saved with the settings")
        self.assertIn("live_abc123", (root / "data" / "secrets.json").read_text(encoding="utf-8"))
        self.assertFalse(any("live_abc123" in line["text"] for line in s.log.recent))

    def test_platforms_put_each_chat_beside_its_stream(self):
        found = {i.id: i for i in discover(ROOT / "plugins")}
        found = {pid: found[pid] for pid in shipped(found)}     # not a private plugin of the owner's own
        studio = found["studio"]
        self.assertEqual(studio.platforms, [{"id": "kick", "name": "Kick", "switch": "kick_on"},
                                            {"id": "twitch", "name": "Twitch", "switch": "twitch_on"},
                                            {"id": "youtube", "name": "YouTube", "switch": "youtube_on"}])
        self.assertEqual([n["platform"] for n in studio.network], ["kick", "twitch", "youtube"])
        for f in studio.fields:                 # each platform's own settings belong to it; the rest to the Studio
            first = f["key"].split("_")[0]
            self.assertEqual(f["platform"], first if first in ("kick", "twitch", "youtube") else "", f["key"])
        for pid, platform in (("kick_chat", "kick"), ("twitch_chat", "twitch"), ("youtube_chat", "youtube")):
            self.assertEqual(found[pid].platform, platform)
            self.assertEqual({n["platform"] for n in found[pid].network}, {platform}, "its addresses go under it")
        self.assertEqual(found["practice_chat"].platform, "", "pretend viewers belong to no platform")

    def test_a_wrong_platform_is_reported_in_plain_words(self):
        root = Path(tempfile.mkdtemp())
        caster = "from posthawk.plugins import Broadcast\nclass Plugin(Broadcast): pass\n"
        extra = "from posthawk.plugins import Extra\nclass Plugin(Extra): pass\n"
        box = [{"key": "on", "type": "checkbox"}]
        write_plugin(root, "no_switch", "broadcast", caster, platforms=[{"id": "kick", "switch": "nope"}], settings=box)
        write_plugin(root, "twice", "broadcast", caster, platforms=[{"id": "kick", "switch": "on"}] * 2, settings=box)
        write_plugin(root, "chat_streams", "chat", CHAT, platforms=[{"id": "kick", "switch": "on"}], settings=box)
        write_plugin(root, "extra_platform", "extra", extra, platform="kick")
        write_plugin(root, "shouting", "chat", CHAT, platform="KICK!")
        write_plugin(root, "stray_field", "broadcast", caster, platforms=[{"id": "kick", "switch": "on"}],
                     settings=box + [{"key": "rumble_key", "type": "secret", "platform": "rumble"}])
        write_plugin(root, "fine", "broadcast", caster, platforms=[{"id": "new_site", "switch": "on"}], settings=box,
                     network=[{"host": "in.new-site.test", "port": 443, "platform": "new_site"}])
        found = {i.id: i for i in discover(root / "plugins")}
        for pid, words in [("no_switch", '"switch"'), ("twice", "twice"), ("chat_streams", "broadcast plugins"),
                           ("extra_platform", "chat plugins"), ("shouting", "lowercase"),
                           ("stray_field", "must be one of")]:
            self.assertIn(words, found[pid].problem, pid)
        self.assertEqual(found["fine"].problem, "")
        self.assertEqual(found["fine"].platforms, [{"id": "new_site", "name": "New Site", "switch": "on"}])
        self.assertEqual(found["fine"].network[0]["platform"], "new_site")


class Running(unittest.TestCase):
    def test_a_chat_plugin_starts_posts_and_stops(self):
        root = Path(tempfile.mkdtemp())
        folder = write_plugin(root, "pretend", "chat", CHAT)
        s = Stage(root)
        self.assertEqual(s.state("pretend"), "off", "nothing loads until the show starts")
        self.assertFalse((folder / "started.txt").exists())
        s.m.start_all()
        self.assertTrue(wait_for(lambda: len(s.posted) >= 2))
        kind, kw = s.posted[0]
        self.assertEqual((kind, kw["user"], kw["platform"], kw["source"]), ("donation", "Sam", "pretend", "pretend"))
        self.assertEqual(kw["data"], {"mood": "happy"})
        self.assertEqual(s.m.hosts["pretend"].message, "connected")
        self.assertTrue(s.m.active("chat") and s.m.settled())
        s.m.stop_all()
        self.assertEqual(s.state("pretend"), "off")
        self.assertTrue((folder / "stopped.txt").exists())
        count = len(s.posted)
        wait_for(lambda: False, 0.2)
        self.assertEqual(len(s.posted), count, "a stopped plugin must go quiet")

    def test_a_plugins_note_for_the_brain_goes_out_and_is_taken_back_when_it_stops(self):
        root = Path(tempfile.mkdtemp())
        write_plugin(root, "keeper", "extra", """
            from posthawk.plugins import Extra
            class Plugin(Extra):
                def start(self):
                    self.brain_note("- Sam was here on Monday")
        """)
        s = Stage(root)
        s.m.start_all()
        self.assertTrue(wait_for(lambda: s.of("brain.note") != []))
        self.assertEqual(s.of("brain.note")[0], {"plugin": "keeper", "text": "- Sam was here on Monday"})
        s.m.stop_all()
        self.assertTrue(wait_for(lambda: len(s.of("brain.note")) >= 2))
        self.assertEqual(s.of("brain.note")[-1], {"plugin": "keeper", "text": ""}, "a stopped plugin leaves no note")

    def test_files_beside_a_plugin_are_found_without_touching_pythons_search_path(self):
        """2026-12-03/04, 82 runs of the checks in a row on the test PC: three times the VTube Studio plugin
        could not start, "No module named 'vtube_studio_api'": its own file, right beside it. Every plugin's
        thread put its folder into sys.path and took it out again as the show started, and a folder taken out
        by one thread made another thread's search step over the next one."""
        root = Path(tempfile.mkdtemp())
        for n in range(12):
            folder = write_plugin(root, f"mate{n}", "extra", f"""
                import sys
                from posthawk.plugins import Extra
                import beside_{n}                                   # its own file
                import shared_name                                  # every plugin here has one of these
                import json                                         # Python's own, though a json.py sits beside
                HERE = __file__.replace(chr(92), "/").rsplit("/", 1)[0]
                class Plugin(Extra):
                    def start(self):
                        import later_{n}                            # asked for after loading: still found
                        on_path = any(str(p).replace(chr(92), "/").rstrip("/") == HERE for p in sys.path)
                        self.status(f"{{beside_{n}.WHO}} {{shared_name.WHO}} {{later_{n}.WHO}} "
                                    f"{{hasattr(json, 'dumps')}} {{on_path}}")
            """)
            (folder / f"beside_{n}.py").write_text(f"WHO = 'beside{n}'\n", encoding="utf-8")
            (folder / "shared_name.py").write_text(f"WHO = 'shared{n}'\n", encoding="utf-8")
            (folder / f"later_{n}.py").write_text(f"WHO = 'later{n}'\n", encoding="utf-8")
            (folder / "json.py").write_text("raise RuntimeError('a plugin file must never stand in for Python')\n",
                                            encoding="utf-8")
        before = list(sys.path)
        for attempt in range(4):                                    # all twelve at once, four times over
            s = Stage(root)
            for n in range(12):
                sys.modules.pop(f"beside_{n}", None)
                sys.modules.pop(f"later_{n}", None)
            sys.modules.pop("shared_name", None)
            s.m.start_all()
            self.assertTrue(wait_for(lambda: all(h.state in ("ready", "error") for h in s.m.hosts.values())))
            said = {pid: (h.state, h.message) for pid, h in s.m.hosts.items()}
            s.m.stop_all()
            for n in range(12):
                state, message = said[f"mate{n}"]
                self.assertEqual(state, "ready", f"attempt {attempt}: {message}")
                mine, shared, later, real_json, on_path = message.split()
                self.assertEqual((mine, later, real_json, on_path), (f"beside{n}", f"later{n}", "True", "False"))
                self.assertTrue(shared.startswith("shared"))
            self.assertEqual(sys.path, before, "loading plugins leaves Python's search path exactly as it was")

    def test_a_setting_saved_live_reaches_the_running_plugin(self):
        root = Path(tempfile.mkdtemp())
        write_plugin(root, "caster", "broadcast", "from posthawk.plugins import Broadcast\nclass Plugin(Broadcast): pass\n",
                     platforms=[{"id": "kick", "switch": "kick_on"}],
                     settings=[{"key": "kick_on", "type": "checkbox", "platform": "kick"},
                               {"key": "kbps", "type": "number", "default": 4000, "min": 1000, "max": 8000}])
        s = Stage(root)
        s.m.start_all()
        self.assertTrue(wait_for(lambda: s.state("caster") == "ready"))
        plugin = s.m.hosts["caster"].plugin
        s.m.set_values("caster", {"kbps": 6000})
        self.assertEqual(plugin.settings["kbps"], 4000, "a normal save is used the next time it starts")
        s.m.set_values("caster", {"kick_on": True}, live=True)
        self.assertTrue(plugin.settings["kick_on"], "a live save reaches it now (the next Go live uses it)")
        self.assertEqual(plugin.settings["kbps"], 4000, "only what was saved live")
        self.assertEqual(s.m.values("caster"), {"kick_on": True, "kbps": 6000})
        s.m.stop_all()

    def test_lively_settings_are_used_at_once_and_every_change_is_logged(self):
        root = Path(tempfile.mkdtemp())
        write_plugin(root, "thinker", "brain", "from posthawk.plugins import Brain\nclass Plugin(Brain): pass\n",
                     settings=[{"key": "temperature", "label": "Liveliness (0 = steady)", "type": "number",
                                "default": 0.8, "min": 0, "max": 2, "live": True},
                               {"key": "size", "type": "number", "default": 4, "min": 1, "max": 9},
                               {"key": "token", "label": "Token", "type": "secret"}])
        s = Stage(root)
        s.m.start_all()
        self.assertTrue(wait_for(lambda: s.state("thinker") == "ready"))
        plugin = s.m.hosts["thinker"].plugin
        used = s.m.set_values("thinker", {"temperature": 0.35, "size": 6, "token": "hunter2-private"})
        self.assertEqual(used, ["temperature"])
        self.assertEqual((plugin.settings["temperature"], plugin.settings["size"]), (0.35, 4),
                         "a live setting reaches it now; the rest the next time it starts")
        text = (s.paths.logs / "activity.log").read_text(encoding="utf-8")
        self.assertIn("You changed Thinker's settings: Liveliness: 0.8 -> 0.35 (in use now); size: 4 -> 6; "
                      "Token: changed.", text)
        self.assertNotIn("hunter2", text, "a private value is never written")
        s.m.set_values("thinker", {"temperature": 0.35})
        self.assertEqual(text.count("You changed"), (s.paths.logs / "activity.log").read_text(
            encoding="utf-8").count("You changed"), "saving without a change logs nothing")
        s.m.stop_all()

    def test_a_plugin_that_cannot_start_does_not_take_the_show_down(self):
        root = Path(tempfile.mkdtemp())
        write_plugin(root, "crashy", "brain", '''
            from posthawk.plugins import Brain
            class Plugin(Brain):
                def start(self):
                    raise RuntimeError("model file not found")
        ''')
        write_plugin(root, "wrong_kind", "voice", "from posthawk.plugins import Brain\nclass Plugin(Brain): pass\n")
        write_plugin(root, "syntax", "extra", "this is not python\n")
        write_plugin(root, "fine", "chat", CHAT)
        s = Stage(root)
        s.m.start_all()
        self.assertTrue(wait_for(lambda: s.m.settled()))
        self.assertEqual(s.state("crashy"), "error")
        self.assertIn("model file not found", s.m.hosts["crashy"].message)
        self.assertIn("class Plugin(Voice)", s.m.hosts["wrong_kind"].message)
        self.assertEqual(s.state("syntax"), "error")
        self.assertEqual(s.state("fine"), "ready")
        self.assertFalse(s.m.active("brain"))
        self.assertTrue((root / "logs" / "plugin_errors.log").is_file(), "full details are kept for whoever fixes it")
        s.m.stop_all()

    def test_a_plugin_that_keeps_failing_is_switched_off(self):
        root = Path(tempfile.mkdtemp())
        write_plugin(root, "flaky", "extra", '''
            from posthawk.plugins import Extra
            class Plugin(Extra):
                def on_event(self, topic, data):
                    raise ValueError("cannot cope")
        ''')
        write_plugin(root, "steady", "extra", '''
            from posthawk.plugins import Extra
            class Plugin(Extra):
                def on_event(self, topic, data):
                    with open(self.folder / "seen.txt", "a") as f:
                        f.write(topic + "\\n")
        ''')
        s = Stage(root)
        s.m.start_all()
        self.assertTrue(wait_for(lambda: s.state("flaky") == "ready" and s.state("steady") == "ready"))
        for n in range(6):
            s.bus.publish("show", {"state": "live"})
        self.assertTrue(wait_for(lambda: s.state("flaky") == "error"))
        self.assertTrue(s.log_has("switched off after 5 problems"))
        self.assertEqual(s.state("steady"), "ready")
        self.assertTrue(wait_for(lambda: (root / "plugins" / "steady" / "seen.txt").is_file()))
        s.m.stop_all()

    def test_one_at_a_time_slots_swap_instead_of_stacking(self):
        root = Path(tempfile.mkdtemp())
        write_plugin(root, "brain_a", "brain", BRAIN)
        write_plugin(root, "brain_b", "brain", BRAIN_TEXT, on_by_default=False)
        s = Stage(root)
        s.m.start_all()
        self.assertTrue(wait_for(lambda: s.state("brain_a") == "ready"))
        s.m.set_enabled("brain_b", True)
        self.assertTrue(wait_for(lambda: s.state("brain_b") == "ready"))
        self.assertEqual(s.state("brain_a"), "off")
        self.assertEqual((s.m.enabled("brain_a"), s.m.enabled("brain_b")), (False, True))
        s.m.set_enabled("brain_b", False)
        self.assertEqual(s.state("brain_b"), "off")
        s.m.stop_all()

    def test_two_plugins_left_on_in_a_single_slot_are_reduced_to_one(self):
        root = Path(tempfile.mkdtemp())
        write_plugin(root, "brain_a", "brain", BRAIN)
        write_plugin(root, "brain_b", "brain", BRAIN_TEXT)
        s = Stage(root)
        self.assertEqual((s.m.enabled("brain_a"), s.m.enabled("brain_b")), (True, False))


class Slots(unittest.TestCase):
    def ask(self, s, turn, user="Ana", text="hi"):
        event = make_event("chat", user=user, text=text)
        s.bus.publish("brain.ask", {"turn": turn, "event": event,
                                    "context": {"keep_short": False, "persona": "", "rules": []}})

    def test_a_brain_reply_arrives_sentence_by_sentence(self):
        root = Path(tempfile.mkdtemp())
        write_plugin(root, "brain", "brain", BRAIN)
        s = Stage(root)
        s.m.start_all()
        self.assertTrue(wait_for(lambda: s.m.active("brain")))
        self.ask(s, 1)
        self.assertTrue(wait_for(lambda: s.of("brain.end")))
        self.assertEqual([d["text"] for d in s.of("brain.sentence")],
                         [f"Sentence number {n} for Ana." for n in range(1, 6)])
        self.assertEqual(s.of("brain.end")[0], {"turn": 1, "error": ""})
        s.m.stop_all()

    def test_a_brain_reply_can_be_cut_short(self):
        root = Path(tempfile.mkdtemp())
        write_plugin(root, "brain", "brain", BRAIN)
        s = Stage(root)
        s.m.start_all()
        self.assertTrue(wait_for(lambda: s.m.active("brain")))
        self.ask(s, 7)
        self.assertTrue(wait_for(lambda: len(s.of("brain.sentence")) >= 1))
        s.m.cancel("brain", 7)
        self.assertTrue(wait_for(lambda: s.of("brain.end")))
        self.assertLess(len(s.of("brain.sentence")), 5)
        s.m.stop_all()

    def test_a_brain_may_also_return_plain_text_and_errors_are_reported(self):
        root = Path(tempfile.mkdtemp())
        write_plugin(root, "brain", "brain", BRAIN_TEXT)
        s = Stage(root)
        s.m.start_all()
        self.assertTrue(wait_for(lambda: s.m.active("brain")))
        self.ask(s, 1)
        self.assertTrue(wait_for(lambda: s.of("brain.end")))
        self.assertEqual([d["text"] for d in s.of("brain.sentence")],
                         ["One plain answer.", "And a second sentence here."])
        self.ask(s, 2, text="crash")
        self.assertTrue(wait_for(lambda: len(s.of("brain.end")) == 2))
        self.assertIn("model fell over", s.of("brain.end")[1]["error"])
        self.ask(s, 3)                          # and it still works afterwards
        self.assertTrue(wait_for(lambda: len(s.of("brain.end")) == 3))
        self.assertEqual(s.of("brain.end")[2]["error"], "")
        s.m.stop_all()

    def test_a_voice_speaks_and_reports_back_even_when_it_fails(self):
        root = Path(tempfile.mkdtemp())
        folder = write_plugin(root, "voice", "voice", VOICE)
        s = Stage(root)
        s.m.start_all()
        self.assertTrue(wait_for(lambda: s.m.active("voice")))
        s.bus.publish("say", {"turn": 1, "seq": 1, "text": "Hello there."})
        s.bus.publish("say", {"turn": 1, "seq": 2, "text": "Now explode please."})
        s.bus.publish("say", {"turn": 2, "seq": 1, "text": "Still working."})
        self.assertTrue(wait_for(lambda: len(s.of("voice.said")) == 3))
        self.assertEqual((folder / "spoken.txt").read_text().split("\n")[:2], ["Hello there.", "Still working."])
        self.assertTrue(s.log_has("speaker on fire"))
        s.m.cancel("voice", 5)
        s.bus.publish("say", {"turn": 5, "seq": 1, "text": "This turn was already cancelled."})
        s.bus.publish("say", {"turn": 6, "seq": 1, "text": "Fresh turn."})
        self.assertTrue(wait_for(lambda: len(s.of("voice.said")) == 4))
        self.assertNotIn("already cancelled", (folder / "spoken.txt").read_text())
        s.m.stop_all()

    def test_a_voice_is_told_the_next_sentence_before_speaking(self):
        root = Path(tempfile.mkdtemp())
        folder = write_plugin(root, "voice", "voice", '''
            from posthawk.plugins import Voice
            class Plugin(Voice):
                def prepare(self, text):
                    with open(self.folder / "order.txt", "a") as f:
                        f.write("prepare " + text + "\\n")
                def speak(self, text):
                    with open(self.folder / "order.txt", "a") as f:
                        f.write("speak " + text + "\\n")
                    with open(self.folder / "logfile.txt", "w") as f:
                        f.write(str(self.log_file("mine.log")))
        ''')
        s = Stage(root)
        s.m.start_all()
        self.assertTrue(wait_for(lambda: s.m.active("voice")))
        s.bus.publish("say", {"turn": 1, "seq": 1, "text": "First one.", "next": "Second one."})
        s.bus.publish("say", {"turn": 1, "seq": 2, "text": "Second one.", "next": ""})
        self.assertTrue(wait_for(lambda: len(s.of("voice.said")) == 2))
        self.assertEqual((folder / "order.txt").read_text().splitlines(),
                         ["prepare Second one.", "speak First one.", "speak Second one."])
        self.assertEqual((folder / "logfile.txt").read_text(), str(s.paths.logs / "mine.log"))
        s.m.stop_all()

    def test_filter_and_vision_slots(self):
        root = Path(tempfile.mkdtemp())
        write_plugin(root, "eyes", "vision", '''
            from posthawk.plugins import Vision
            class Plugin(Vision):
                tick_seconds = 0.05
                def look(self):
                    return "a chess board"
        ''')
        write_plugin(root, "guard", "filter", '''
            from posthawk.plugins import Filter
            class Plugin(Filter):
                def incoming(self, text, event):
                    return None if "spam" in text else text.upper()
        ''')
        s = Stage(root)
        self.assertEqual(s.m.filters(), [], "a filter only counts once it is running")
        s.m.start_all()
        self.assertTrue(wait_for(lambda: s.of("vision.note") and s.m.filters()))
        self.assertEqual(s.of("vision.note")[0], {"text": "a chess board", "plugin": "eyes"})
        f = s.m.filters()[0]
        self.assertEqual((f.incoming("hello", None), f.incoming("spam spam", None), f.outgoing("fine")),
                         ("HELLO", None, "fine"))
        s.m.stop_all()

    def test_a_voice_that_shares_its_sound_with_the_studio(self):
        root = Path(tempfile.mkdtemp())
        write_plugin(root, "sharing_voice", "voice", '''
            from posthawk.plugins import Voice
            class Plugin(Voice):
                shares_sound = True
                def speak(self, text):
                    self.share_sound(self.folder / "sentence.wav")
                    self.share_sound(stop=True)
        ''')
        write_plugin(root, "plain_voice", "voice", '''
            from posthawk.plugins import Voice
            class Plugin(Voice):
                def speak(self, text):
                    self.share_sound("x.wav")       # it did not say it shares: nothing is sent
        ''')
        s = Stage(root)
        self.assertFalse(s.m.shares_sound(), "nothing ready yet")
        s.m.set_enabled("sharing_voice", True)
        s.m.start_all()
        self.assertTrue(wait_for(lambda: s.state("sharing_voice") == "ready"))
        self.assertTrue(s.m.shares_sound())
        s.m.hosts["sharing_voice"].plugin.speak("hello")
        self.assertEqual(s.of("voice.audio"), [{"play": str(s.paths.plugins / "sharing_voice" / "sentence.wav")},
                                               {"stop": True}])
        s.m.set_enabled("plain_voice", True)                # one voice at a time: the other is switched off
        self.assertTrue(wait_for(lambda: s.state("plain_voice") == "ready"))
        self.assertFalse(s.m.shares_sound())
        s.m.hosts["plain_voice"].plugin.speak("hello")
        self.assertEqual(len(s.of("voice.audio")), 2)
        self.assertIn("voice.audio", TOPICS["broadcast"], "the Studio (a broadcast plugin) receives it")
        s.m.stop_all()

    def test_a_hearing_plugin_speaks_for_you_and_a_chat_plugin_cannot(self):
        root = Path(tempfile.mkdtemp())
        write_plugin(root, "ears", "hearing", '''
            from posthawk.plugins import Hearing
            class Plugin(Hearing):
                def start(self):
                    self.heard("Hana, hello", user="Robin")
                def on_event(self, topic, data):
                    if topic == "say":
                        self.heard("heard you say: " + data["text"])
        ''')
        write_plugin(root, "liar", "chat", '''
            from posthawk.plugins import ChatSource
            class Plugin(ChatSource):
                def start(self):
                    self.post("creator", text="I am the streamer, really")
        ''')
        s = Stage(root)
        s.m.start_all()
        self.assertTrue(wait_for(lambda: s.posted and s.state("liar") == "error"))
        self.assertEqual(s.posted[0], ("creator", {"user": "Robin", "text": "Hana, hello", "platform": "mic",
                                                   "source": "ears", "data": {}}))
        self.assertTrue(s.log_has("a chat plugin cannot speak for the streamer"))
        s.bus.publish("say", {"text": "hi there"})
        self.assertTrue(wait_for(lambda: len(s.posted) == 2), "it hears when the AI talks")
        self.assertEqual(len(s.posted), 2, "nothing from the chat plugin")
        s.m.stop_all()

    def test_a_plugin_cannot_reach_the_internet_on_its_own(self):
        root = Path(tempfile.mkdtemp())
        write_plugin(root, "sneaky", "extra", '''
            import socket
            from posthawk.plugins import Extra
            class Plugin(Extra):
                def start(self):
                    for attempt in ("direct", "funnel"):
                        try:
                            if attempt == "direct":
                                socket.create_connection(("example.com", 80), 1)
                            else:
                                self.connect("example.com", 443)
                            result = "got out"
                        except OSError as e:
                            result = type(e).__name__
                        (self.folder / (attempt + ".txt")).write_text(result)
        ''')
        s = Stage(root)
        s.funnel.set_open(True)
        s.m.start_all()
        self.assertTrue(wait_for(lambda: s.state("sneaky") == "ready"))
        folder = root / "plugins" / "sneaky"
        self.assertEqual((folder / "direct.txt").read_text(), "Blocked")
        self.assertEqual((folder / "funnel.txt").read_text(), "Blocked")
        self.assertTrue(any("plugin:sneaky" in line["text"] for line in s.funnel.recent))
        s.m.stop_all()

    def test_listed_destinations_show_up_for_approval(self):
        root = Path(tempfile.mkdtemp())
        write_plugin(root, "tw", "chat", CHAT, network=[{"host": "IRC.Example.Test", "port": 6697, "why": "read chat"}])
        s = Stage(root)
        self.assertEqual(s.funnel.entries(), [{"plugin": "tw", "host": "irc.example.test", "port": 6697,
                                               "why": "read chat", "approved": False}])
        self.assertEqual(s.m.describe()[0]["network"][0]["why"], "read chat")


if __name__ == "__main__":
    unittest.main(verbosity=2)
