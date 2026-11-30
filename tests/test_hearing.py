"""Hearing you (plugins/creator_mic): finding where you start and stop talking, push-to-talk keys, names,
the AI's own voice coming back, deciding what was meant for the AI, the helper program with stand-ins for
faster-whisper and the sound card (tests/support/fake_ai, tests/support/fake_studio), and the plugin around it.
The helper's own checks need numpy, so they run only on a Python that has it."""
import contextlib
import importlib
import importlib.util
import io
import json
import math
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from support.helpers import ROOT                                        # noqa: E402
from support.plugin_bench import FAKE_AI, load_plugin                   # noqa: E402

MIC = ROOT / "plugins" / "creator_mic"
sys.path.insert(0, str(MIC))
import listening                                                        # noqa: E402

from posthawk.plugins import PluginError                                # noqa: E402

FAKE_SOUND = HERE / "support" / "fake_studio"
HAVE_NUMPY = importlib.util.find_spec("numpy") is not None
QUIET, VOICE = -70.0, -20.0


def feed(ep, levels):
    """What the endpointer says, frame by frame, as (frame number, word) for the frames where it says something."""
    out = []
    for n, db in enumerate(levels):
        said = ep.feed(db)
        if said:
            out.append((n, said))
    return out


class FindingWhereYouTalk(unittest.TestCase):
    def test_a_sentence_between_two_pauses(self):
        ep = listening.Endpointer(pause=0.6)
        said = feed(ep, [QUIET] * 30 + [VOICE] * 40 + [QUIET] * 30)
        self.assertEqual([w for _, w in said], ["start", "end"])
        self.assertEqual(said[0][0], 33, "voice in 4 of the last 6 frames starts it")
        self.assertEqual(said[1][0], 69 + 20, "0.6 s (20 frames) of quiet ends it")

    def test_a_short_breath_inside_a_sentence_does_not_end_it(self):
        ep = listening.Endpointer(pause=0.8)
        said = feed(ep, [QUIET] * 20 + [VOICE] * 20 + [QUIET] * 10 + [VOICE] * 20 + [QUIET] * 40)
        self.assertEqual([w for _, w in said], ["start", "end"])

    def test_a_click_or_a_cough_is_not_kept(self):
        ep = listening.Endpointer(shortest=0.35)
        self.assertEqual(feed(ep, [QUIET] * 20 + [VOICE] * 3 + [QUIET] * 40), [], "3 frames never start")
        said = feed(ep, [VOICE] * 6 + [QUIET] * 40)
        self.assertEqual([w for _, w in said], ["start", "drop"], "0.18 s of voice is let go")

    def test_talking_on_and_on_is_cut_into_pieces(self):
        ep = listening.Endpointer(longest=3.0)
        said = feed(ep, [QUIET] * 10 + [VOICE] * 250)
        self.assertEqual([w for _, w in said][:3], ["start", "cut", "start"])

    def test_it_learns_how_loud_the_room_is(self):
        ep = listening.Endpointer()
        self.assertEqual(feed(ep, [-40.0] * 200 + [-35.0] * 40), [], "a fan humming, then a bit louder: not voice")
        self.assertAlmostEqual(ep.noise, -40, delta=2.5)
        self.assertEqual([w for _, w in feed(ep, [-15.0] * 30 + [-40.0] * 40)], ["start", "end"])


class PushToTalkKeys(unittest.TestCase):
    def test_key_names(self):
        for name, code in (("F8", 0x77), ("f1", 0x70), ("F24", 0x87), ("Mouse 4", 0x05), ("mouse  5", 0x06),
                           ("a", 0x41), ("7", 0x37), ("Right Ctrl", 0xA3), ("caps_lock", 0x14)):
            self.assertEqual(listening.key_code(name), code, name)
        for name in ("", "F25", "the big red one", "ab"):
            self.assertIsNone(listening.key_code(name), name)


class WhatWasHeard(unittest.TestCase):
    def test_made_up_lines_from_silence(self):
        for text in ("", " ", "Thank you.", "Thanks for watching!", "you", "...", "Um."):
            self.assertTrue(listening.junk(text), text)
        for text in ("Thank you, Hana.", "Hana, what's up?", "no"):
            self.assertFalse(listening.junk(text), text)

    def test_the_name_however_it_is_spelled(self):
        for text in ("Hey Hana, what do you think?", "Hannah, look at this!", "hanna?", "HANA!"):
            self.assertTrue(listening.says_name(text, ["Hana"]), text)
        for text in ("I have a banana", "hand me that", "Anna said hi", "what do you think?"):
            self.assertFalse(listening.says_name(text, ["Hana"]), text)
        self.assertTrue(listening.says_name("Katarine, are you there?", ["Katarina"]), "a long name, one letter off")
        self.assertTrue(listening.says_name("ok bunny", ["Hana", "Bunny Girl"]), "any word of another name")
        self.assertFalse(listening.says_name("anything", []))

    def test_its_own_voice_coming_back(self):
        spoken = ["Moths are drawn to light because they navigate by the moon.", "Isn't that wild?"]
        self.assertTrue(listening.echo_of("moths are drawn to light because they navigate", spoken))
        self.assertFalse(listening.echo_of("Hana, moths are gross", spoken))
        self.assertFalse(listening.echo_of("wild", spoken), "one word is not enough to tell")


class Deciding(unittest.TestCase):
    def test_when_its_name_is_said_then_for_a_while_without_it(self):
        g = listening.Gate(listening.NAME, ["Hana"], follow=20)
        self.assertEqual(g.decide("what a day", 0, 2, 3), (False, "its name was not said"))
        self.assertEqual(g.decide("Hana, what a day", 10, 12, 13), (True, "its name was said"))
        self.assertEqual(g.decide("and the boss was so hard", 20, 22, 23), (True, "you were already talking with it"))
        g.ai_said("Oh no, which boss?", 24)
        g.ai_done(30, answered_you=True)
        self.assertTrue(g.decide("the dragon one", 45, 47, 48)[0], "within 20 s of its answer")
        self.assertFalse(g.decide("ok chat, back to the game", 80, 82, 83)[0], "long after")
        g0 = listening.Gate(listening.NAME, ["Hana"], follow=0)
        self.assertTrue(g0.decide("Hana hi", 0, 1, 2)[0])
        self.assertFalse(g0.decide("and another thing", 3, 4, 5)[0], "0: always say the name")

    def test_not_while_the_ai_talks(self):
        g = listening.Gate(listening.EVERYTHING, ["Hana"])
        g.ai_said("Thanks for the raid, everyone!", 100)
        self.assertEqual(g.decide("totally different words here", 101, 103, 104), (False, "the AI was talking"))
        g.ai_done(105)
        self.assertFalse(g.decide("something else entirely", 105.3, 107, 108)[0], "its voice can still be in the room")
        self.assertTrue(g.decide("something else entirely", 107, 109, 110)[0])
        g2 = listening.Gate(listening.EVERYTHING, ["Hana"], ignore_while_talking=False)
        g2.ai_said("Moths are drawn to light because they navigate by the moon.", 200)
        self.assertTrue(g2.decide("wait, Hana, really?", 201, 202, 203)[0], "with headphones you can talk over it")
        self.assertEqual(g2.decide("drawn to light because they navigate by the moon", 201, 203, 204),
                         (False, "it sounded like the AI's own words"))

    def test_everything_and_push_to_talk(self):
        self.assertEqual(listening.Gate(listening.EVERYTHING).decide("hi", 0, 1, 2), (True, "everything counts"))
        self.assertEqual(listening.Gate(listening.KEY).decide("hi", 0, 1, 2), (True, "push-to-talk"))
        self.assertEqual(listening.Gate(listening.KEY).decide("Thank you.", 0, 1, 2), (False, "not words"))


@unittest.skipUnless(HAVE_NUMPY, "the helper program needs numpy")
class TheHelperProgram(unittest.TestCase):
    """The helper's parts, run here directly, with the stand-ins."""

    def setUp(self):
        for path in (FAKE_AI, FAKE_SOUND):
            sys.path.insert(0, str(path))
        for name in [n for n in sys.modules if n.split(".")[0] in ("faster_whisper", "soundcard")]:
            del sys.modules[name]
        importlib.invalidate_caches()
        import hearing_worker
        self.w = hearing_worker
        self.np = importlib.import_module("numpy")      # only the AI Python needs it
        self.folder = Path(tempfile.mkdtemp())
        self.record = self.folder / "record.jsonl"
        self.model = self.folder / "small.en"
        self.model.mkdir()
        self.script({"words": ["Hey Hana, how was your day?"]})
        self.quiet = contextlib.redirect_stderr(io.StringIO())
        self.quiet.__enter__()

    def tearDown(self):
        stop = self.w.state.get("stop")
        if stop is not None:
            stop.set()
        self.quiet.__exit__(None, None, None)
        for path in (FAKE_AI, FAKE_SOUND):
            sys.path.remove(str(path))
        self.w.results.clear()
        while not self.w.pieces.empty():
            self.w.pieces.get_nowait()

    def script(self, script):
        (self.model / "model.bin").write_text(json.dumps(dict(script, record=str(self.record))), encoding="utf-8")

    def records(self):
        return [json.loads(line) for line in self.record.read_text(encoding="utf-8").splitlines()]

    def frames(self, loudness, count):
        t = self.np.arange(480) / 16000
        return [(loudness * self.np.sin(2 * math.pi * 220 * t)).astype(self.np.float32) for _ in range(count)]

    def test_loading_the_model_and_the_microphone(self):
        info = self.w.setup({"model": str(self.model), "device": "cpu", "threads": 3, "mic": "usb",
                             "names": ["Hana", "Hannah"], "language": "en"})
        self.assertEqual((info["mic"], info["device"], info["version"]), ("Pretend microphone (USB)", "cpu", "0.0-test"))
        loaded = self.records()[0]["loaded"]
        self.assertEqual((loaded["device"], loaded["compute_type"], loaded["cpu_threads"], loaded["local_files_only"]),
                         ("cpu", "int8", 3, True))
        self.assertEqual(self.w.state["options"], {"language": "en", "beam_size": 1, "hotwords": "Hana, Hannah"})
        self.w.state["stop"].set()
        with self.assertRaises(self.w.helper.HelperError) as caught:
            self.w.setup({"model": str(self.model), "mic": "studio mic"})
        self.assertIn("Microphones found: Pretend microphone (USB)", str(caught.exception))
        with self.assertRaises(self.w.helper.HelperError) as caught:
            self.w.setup({"model": str(self.folder / "nothing")})
        self.assertIn("model.bin, config.json and tokenizer.json", str(caught.exception))
        if os.name != "nt":
            with self.assertRaises(self.w.helper.HelperError) as caught:
                self.w.setup({"model": str(self.model), "mode": "key", "key": "F8"})
            self.assertIn("Windows only", str(caught.exception))
        with self.assertRaises(self.w.helper.HelperError) as caught:
            self.w.setup({"model": str(self.model), "mode": "key", "key": "the big red one"})
        self.assertIn("not understood", str(caught.exception))

    def test_a_sentence_is_cut_out_of_the_sound_and_heard(self):
        self.w.state.update(np=self.np, key_down=None)
        ep = listening.Endpointer(pause=0.6)
        took = {"before": __import__("collections").deque(maxlen=self.w.BEFORE), "now": None, "quiet": 0}
        for frame in self.frames(0.0003, 40) + self.frames(0.3, 50) + self.frames(0.0003, 40):
            self.w.hand(frame, ep, took)
        sound, ended, length = self.w.pieces.get_nowait()
        self.assertEqual(sound.dtype, self.np.float32)
        self.assertAlmostEqual(length, (self.w.BEFORE + 50 + self.w.AFTER) * 0.03, delta=0.15,
                               msg="the voice, with a little before and after, not the whole pause")
        self.assertTrue(self.w.pieces.empty())

    def test_push_to_talk_hears_only_while_the_key_is_held(self):
        held = {"down": False}
        self.w.state.update(np=self.np, key_down=lambda: held["down"])
        took = {"before": __import__("collections").deque(maxlen=self.w.BEFORE), "now": None, "quiet": 0}
        for frame in self.frames(0.3, 40):
            self.w.hand(frame, None, took)
        self.assertTrue(self.w.pieces.empty(), "talking without the key")
        held["down"] = True
        for frame in self.frames(0.3, 30):
            self.w.hand(frame, None, took)
        held["down"] = False
        for frame in self.frames(0.0003, 10):
            self.w.hand(frame, None, took)
        _, _, length = self.w.pieces.get_nowait()
        self.assertAlmostEqual(length, (self.w.BEFORE + 30 + 6) * 0.03, delta=0.05)
        self.w.state["key_down"] = None

    def test_words_and_what_is_left_out(self):
        self.script({"words": ["Hana, look at this!", "Thank you.",
                               [["Hana, the boss", 0.05, -0.3], ["ooh ah", 0.9, -1.5]]]})
        self.w.setup({"model": str(self.model), "beam": 2, "language": "", "names": ["Hana"]})
        self.w.state["stop"].set()
        sound = self.np.zeros(16000, self.np.float32)
        self.assertEqual(self.w.words_in(sound), "Hana, look at this!")
        self.assertEqual(self.w.words_in(sound), "", "a line made up from silence")
        self.assertEqual(self.w.words_in(sound), "Hana, the boss", "a part the model thought was not speech")
        heard = [r["heard"] for r in self.records() if "heard" in r][0]
        self.assertEqual((heard["seconds"], heard["language"], heard["beam_size"], heard["vad_filter"],
                          heard["condition_on_previous_text"], heard["hotwords"], heard["dtype"]),
                         (1.0, None, 2, True, False, "Hana", "float32"))

    def test_what_was_heard_is_handed_over_once(self):
        self.w.state.update(words="Listening.", level=-61.23)
        self.w.results.append({"text": "Hana hi", "ended": time.monotonic() - 1.5, "length": 1.2, "seconds": 0.4})
        got = self.w.heard({}, None, lambda: False)
        self.assertEqual([(h["text"], h["length"], h["seconds"]) for h in got["heard"]], [("Hana hi", 1.2, 0.4)])
        self.assertAlmostEqual(got["heard"][0]["ago"], 1.5, delta=0.3)
        self.assertEqual((got["words"], got["level"]), ("Listening.", -61.2))
        self.assertEqual(self.w.heard({}, None, lambda: False)["heard"], [])


class StandInHelper:
    """In place of the helper program, for the plugin's own checks: hands over what a test says was heard."""

    def __init__(self):
        self.alive, self.reason, self.items, self.words = True, "", [], "Listening."

    def ask(self, do, **fields):
        return do

    def result(self, rid, timeout=60, should_stop=None):
        items, self.items = self.items, []
        return {"heard": items, "words": self.words, "level": -60}

    def close(self, wait=2.0):
        self.alive = False


class ThePlugin(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        (self.home / "logs").mkdir()
        self.module, self.p = load_plugin("creator_mic", self.home / "logs", names="Hana")

    def test_finding_the_speech_model(self):
        root = Path(tempfile.mkdtemp())
        with self.assertRaises(PluginError) as caught:
            self.module.find_model("models/whisper", root)
        self.assertIn("was not found", str(caught.exception))
        (root / "models" / "whisper").mkdir(parents=True)
        with self.assertRaises(PluginError) as caught:
            self.module.find_model("models/whisper", root)
        self.assertIn("No speech model was found", str(caught.exception))
        for name in ("small.en", "base.en"):
            (root / "models" / "whisper" / name).mkdir()
            (root / "models" / "whisper" / name / "model.bin").write_bytes(b"x")
        with self.assertRaises(PluginError) as caught:
            self.module.find_model("models/whisper", root)
        self.assertIn("There are 2 speech models", str(caught.exception))
        self.assertEqual(self.module.find_model("models/whisper/small.en", root).name, "small.en")
        self.assertEqual(self.module.find_model('"' + str(root / "models/whisper/base.en") + '"', "/x").name, "base.en")

    def test_the_names_it_answers_to(self):
        data = Path(tempfile.mkdtemp())
        (data / "character.json").write_text(json.dumps({"name": "Hana"}), encoding="utf-8")
        self.assertEqual(self.module.names_for({"names": "Hannah, hana , Hanna"}, data), ["Hana", "Hannah", "Hanna"])
        self.assertEqual(self.module.names_for({"names": ""}, None), [])

    def test_what_is_heard_reaches_the_show_or_not(self):
        p = self.p
        p.helper = StandInHelper()
        p.gate = self.module.listening.Gate(self.module.listening.NAME, ["Hana"], follow=20)
        p.who, p.last, p.said = "Zaikiri", "", ""
        p.helper.items = [{"text": "Hana, what do you think of this boss?", "ago": 0.2, "length": 2.0, "seconds": 0.6},
                          {"text": "ok chat", "ago": 0.1, "length": 0.5, "seconds": 0.2}]
        p.tick()
        self.assertEqual(p._host.posted, [("creator", {"user": "Zaikiri", "text": text, "platform": "mic",
                                                       "source": "creator_mic", "data": {}})
                                          for text in ("Hana, what do you think of this boss?", "ok chat")],
                         "its name, then what you went on to say")
        self.assertIn("answering you", p._host.notes[-1])
        self.assertTrue(p._host.notes[-1].startswith("Listening. Heard \"ok chat\""), "the follow-up counts too")
        p._host.posted.clear()
        p.on_event("say", {"text": "Oh, that boss looks rough!"})
        p.gate.talking[-1][0] -= 3                  # it started talking 3 seconds ago
        p.helper.items = [{"text": "it really is rough", "ago": 0.1, "length": 1.0, "seconds": 0.3}]
        p.tick()
        self.assertEqual(p._host.posted, [], "heard while the AI talked")
        self.assertIn("not answered (the AI was talking)", p._host.notes[-1])
        p.on_event("turn.end", {"event": {"kind": "creator"}})
        p.helper.words = "The microphone stopped (OSError: unplugged). Trying again in 3 seconds."
        p.tick()
        p.tick()
        self.assertEqual(sum("unplugged" in text for _, text in p._host.lines), 1, "logged once, not every check")
        p.helper.alive = False
        with self.assertRaises(PluginError):
            p.tick()

    def test_settings_that_cannot_work_are_said_plainly(self):
        root = ROOT
        _, p = load_plugin("creator_mic", self.home / "logs", names="", ai_python=sys.executable)
        model = self.home / "small.en"
        model.mkdir()
        (model / "model.bin").write_text("{}", encoding="utf-8")
        p.settings["model"] = str(model)
        with self.assertRaises(PluginError) as caught:
            p.start()
        self.assertIn("no name to listen for", str(caught.exception))
        _, p = load_plugin("creator_mic", self.home / "logs", answer="While you hold a key", key="Hyper",
                           ai_python=sys.executable, model=str(model))
        with self.assertRaises(PluginError) as caught:
            p.start()
        self.assertIn("\"Hyper\" was not understood", str(caught.exception))
        self.assertTrue(root)

    @unittest.skipUnless(HAVE_NUMPY, "the helper program needs numpy")
    def test_it_starts_the_helper_and_listens(self):
        site = Path(tempfile.mkdtemp())
        (site / "stand_ins.pth").write_text(f"{FAKE_AI}\n{FAKE_SOUND}\n", encoding="utf-8")
        model = self.home / "small.en"
        model.mkdir()
        record = self.home / "record.jsonl"
        (model / "model.bin").write_text(json.dumps({"words": ["Hana hi"], "record": str(record)}), encoding="utf-8")
        old = os.environ.get("POSTHAWK_AI_SITE")
        os.environ["POSTHAWK_AI_SITE"] = str(site)
        _, p = load_plugin("creator_mic", self.home / "logs", names="Hana", ai_python=sys.executable,
                           model=str(model), threads=2, device="Graphics card", gpu=1)
        try:
            p.start()
            self.assertTrue(p._host.logged("Hearing is on: small.en on graphics card 1, microphone "
                                           "\"Pretend microphone (USB)\". It answers when you say \"Hana\"."))
            p.tick()
            self.assertTrue(p._host.notes[-1].startswith(("Listening.", "Hearing you...")), p._host.notes[-1])
            loaded = json.loads(record.read_text(encoding="utf-8").splitlines()[0])["loaded"]
            self.assertEqual((loaded["device"], loaded["CUDA_VISIBLE_DEVICES"], loaded["HF_HUB_OFFLINE"]),
                             ("cuda", "1", "1"))
        finally:
            p._host.stop_flag.set()
            p.cancel()
            p.stop()
            if old is None:
                os.environ.pop("POSTHAWK_AI_SITE", None)
            else:
                os.environ["POSTHAWK_AI_SITE"] = old


if __name__ == "__main__":
    unittest.main(verbosity=2)
