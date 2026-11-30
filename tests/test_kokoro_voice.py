"""The Kokoro voice plugin (plugins/kokoro_voice), run against a stand-in for kokoro-onnx
(tests/support/fake_ai/kokoro_onnx) and a silent stand-in for the Windows sound player, so the tests
make no sound. The real Kokoro voice is checked on a PC with the real AI Python."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support.helpers import ROOT, wait_for      # noqa: E402
from support.plugin_bench import FAKE_AI, load_plugin     # noqa: E402

sys.path.insert(0, str(ROOT / "plugins" / "kokoro_voice"))
import kokoro_worker                            # noqa: E402

from posthawk.plugins import PluginError        # noqa: E402


class FakePlayer:
    """Checks each sound file the moment it is played, and makes no sound."""

    def __init__(self):
        self.played = []
        self.stops = 0

    def play(self, path):
        with wave.open(str(path), "rb") as w:
            frames = w.readframes(w.getnframes())
            self.played.append({"path": str(path), "channels": w.getnchannels(), "width": w.getsampwidth(),
                                "rate": w.getframerate(), "frames": w.getnframes(), "silent": not any(frames)})

    def stop(self):
        self.stops += 1


class SoundMaths(unittest.TestCase):
    def test_voice_blends(self):
        self.assertEqual(kokoro_worker.parse_blend("af_nicole:0.7+jf_tebukuro:0.3"),
                         [("af_nicole", 0.7), ("jf_tebukuro", 0.3)])
        self.assertEqual(kokoro_worker.parse_blend("af_nicole bf_emma"), [("af_nicole", 0.5), ("bf_emma", 0.5)])
        self.assertEqual(kokoro_worker.parse_blend("a:2, b:2"), [("a", 0.5), ("b", 0.5)])
        for bad in ("", "a:x", "a:-1", ":0.5"):
            with self.assertRaises(PluginError, msg=bad):
                kokoro_worker.parse_blend(bad)

    def test_sound_samples_are_clipped_and_follow_the_volume(self):
        import array
        samples = kokoro_worker.to_floats([0.0, 0.5, -0.5, 2.0, -2.0])
        pcm = array.array("h")
        pcm.frombytes(kokoro_worker.pcm16(samples, 1.0))
        if sys.byteorder == "big":
            pcm.byteswap()
        self.assertEqual(list(pcm), [0, 16383, -16383, 32767, -32767])
        self.assertFalse(any(kokoro_worker.pcm16(samples, 0.0)), "volume 0 is silent")

    def test_mouth_levels_follow_the_loudness(self):
        import math
        rate = 24000
        quiet = [0.0] * 2400
        loud = [0.8 * math.sin(2 * math.pi * 220 * i / rate) for i in range(4800)]
        levels = kokoro_worker.loudness(kokoro_worker.to_floats(quiet + loud + quiet), rate)
        self.assertEqual(len(levels), (2400 + 4800 + 2400) // 576)
        self.assertEqual(levels[0], 0.0, "silence: mouth closed")
        self.assertEqual(levels[-1], 0.0)
        self.assertGreater(max(levels), 0.9, "the loud part opens it wide")
        self.assertTrue(all(0.0 <= v <= 1.0 for v in levels))
        self.assertEqual(kokoro_worker.loudness(kokoro_worker.to_floats(quiet), rate), [0.0] * (2400 // 576))
        self.assertEqual(kokoro_worker.loudness(kokoro_worker.to_floats([]), rate), [])


class KokoroVoice(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.record = self.tmp / "record.jsonl"
        models = self.tmp / "kokoro"
        models.mkdir()
        (models / "kokoro-v1.0.onnx").write_bytes(b"stand-in")
        (models / "voices-v1.0.bin").write_text(json.dumps({
            "voices": ["af_heart", "af_nicole", "jf_tebukuro"], "seconds_per_word": 0.05,
            "record": str(self.record)}), encoding="utf-8")
        self.models = models
        self.env = mock.patch.dict(os.environ, {"PYTHONPATH": str(FAKE_AI)})
        self.env.start()
        self.plugins = []

    def tearDown(self):
        for plugin in self.plugins:
            plugin.stop()
        self.env.stop()

    def voice(self, **settings):
        values = dict(ai_python=sys.executable, model_folder=str(self.models))
        values.update(settings)
        _, plugin = load_plugin("kokoro_voice", self.tmp, **values)
        self.player = FakePlayer()
        plugin.make_player = lambda: self.player
        self.plugins.append(plugin)
        return plugin

    def records(self):
        """What the stand-in was asked to say, without the silent warm-up word said while loading."""
        lines = self.record.read_text(encoding="utf-8").splitlines() if self.record.exists() else []
        return [r for r in map(json.loads, lines) if r["text"] != kokoro_worker.WARM_UP]

    def test_speaks_a_sentence_with_the_blended_voice(self):
        v = self.voice()
        v.start()
        self.assertEqual(v._host.notes[-1], "ready: af_nicole:0.7+jf_tebukuro:0.3")
        for step in ("Loading kokoro-onnx...", "Loading the Kokoro voice model...", "Saying a silent test word..."):
            self.assertIn(step, v._host.notes, "each loading step is shown on the Plugins page")
        started = time.monotonic()
        v.speak("Hello there, lovely chat.")
        took = time.monotonic() - started
        sound = self.player.played[-1]
        self.assertEqual((sound["channels"], sound["width"], sound["rate"]), (1, 2, 24000))
        self.assertEqual(sound["frames"], int(24000 * 0.05 * 4))
        self.assertFalse(sound["silent"])
        self.assertGreater(took, 0.18, "speak() returns when the sentence has been heard")
        made = self.records()[-1]
        self.assertEqual(made["text"], "Hello there, lovely chat.")
        self.assertEqual(made["voice"][0], "blend", "two voices mixed")
        self.assertAlmostEqual(made["voice"][1], 0.7 * 9 + 0.3 * 11, places=3, msg="70% af_nicole, 30% jf_tebukuro")
        self.assertEqual((made["speed"], made["lang"]), (1.0, "en-us"))
        self.assertFalse(Path(sound["path"]).exists(), "the sound file is deleted after it played")
        self.assertEqual(v._host.of("voice.audio"), [{"play": sound["path"]}],
                         "the Studio's sound mixer is handed the sentence as it starts")

    def test_the_mouth_follows_the_voice(self):
        v = self.voice()
        v.start()
        v.speak("one two three four five six")
        levels = [d["level"] for d in v._host.of("x.mouth")]
        self.assertGreater(len(levels), 5, "about 30 mouth updates a second")
        self.assertGreater(max(levels), 0.8, "wide open on the loud part")
        self.assertEqual(levels[0], 0.0, "closed at the quiet start")
        self.assertEqual(levels[-1], 0.0, "closed at the end")

    def test_one_voice_speed_accent_and_volume(self):
        v = self.voice(voice="af_heart", speed=1.25, language="en-gb", volume=0)
        v.start()
        v.speak("Testing the settings now.")
        made = self.records()[-1]
        self.assertEqual((made["voice"], made["speed"], made["lang"]), ("af_heart", 1.25, "en-gb"))
        self.assertTrue(self.player.played[-1]["silent"], "volume 0")

    def test_the_next_sentence_is_made_while_this_one_plays(self):
        v = self.voice()
        v.start()
        v.prepare("And this is the second one.")
        v.speak("This is the first sentence.")
        self.assertEqual([r["text"] for r in self.records()],
                         ["This is the first sentence.", "And this is the second one."],
                         "the second was already made before it was asked for")
        v.speak("And this is the second one.")
        self.assertEqual(len(self.records()), 2, "and it was not made twice")
        self.assertEqual(len(self.player.played), 2)

    def test_a_sentence_made_ahead_but_not_needed_is_thrown_away(self):
        v = self.voice()
        v.start()
        v.prepare("Never said.")
        v.speak("First sentence of a chat reply.")              # 6 words
        v.speak("Thank you so much for the donation!")          # 7 words: a donation cut in
        self.assertIn("Never said.", [r["text"] for r in self.records()], "it had been made ahead")
        self.assertEqual([p["frames"] for p in self.player.played], [6 * 1200, 7 * 1200], "but never played")
        self.assertTrue(wait_for(lambda: not any(v.tmp.glob("*.wav")), 5), "and its sound file was deleted")

    def test_cancel_silences_at_once(self):
        v = self.voice()
        v.start()
        done = threading.Event()
        threading.Thread(target=lambda: (v.speak(" ".join(["word"] * 60)), done.set()), daemon=True).start()
        self.assertTrue(wait_for(lambda: self.player.played, 10))
        time.sleep(0.2)
        v.cancel()
        self.assertTrue(done.wait(1.0), "speak() returns right away")
        self.assertGreaterEqual(self.player.stops, 1)
        self.assertEqual(v._host.of("x.mouth")[-1]["level"], 0.0, "and the mouth closes")
        self.assertEqual(v._host.of("voice.audio")[-1], {"stop": True}, "the stream's copy stops too")
        v.speak("The next sentence is fine.")
        self.assertEqual(len(self.player.played), 2)

    def test_a_wrong_voice_name_lists_the_voices(self):
        v = self.voice(voice="af_nobody:0.5+af_heart:0.5")
        with self.assertRaises(PluginError) as caught:
            v.start()
        self.assertIn("'af_nobody' is not in the voices file", str(caught.exception))
        self.assertIn("af_heart, af_nicole, jf_tebukuro", str(caught.exception))

    def test_a_broken_sentence_is_reported_and_the_next_works(self):
        v = self.voice()
        v.start()
        with self.assertRaises(PluginError) as caught:
            v.speak("Please BREAK now.")
        self.assertIn("broken sentence", str(caught.exception))
        v.speak("Still talking afterwards.")
        self.assertEqual(len(self.player.played), 1)

    def test_nothing_readable_is_not_spoken(self):
        v = self.voice()
        v.start()
        v.speak("** 🎉 **")
        self.assertEqual(self.player.played, [])

    def test_missing_files_are_explained(self):
        v = self.voice(model_folder=str(self.tmp / "nothing"))
        with self.assertRaises(PluginError) as caught:
            v.start()
        self.assertIn("kokoro-v1.0.onnx", str(caught.exception))
        self.assertIn("Bring in AI files.bat", str(caught.exception))

    def test_the_voice_is_warmed_up_while_loading(self):
        v = self.voice(language="en-gb")
        v.start()
        first = json.loads(self.record.read_text(encoding="utf-8").splitlines()[0])
        self.assertEqual((first["text"], first["lang"]), (kokoro_worker.WARM_UP, "en-gb"))
        self.assertEqual(self.player.played, [], "silently: nothing is played")

    def test_stop_ends_the_helper_and_tidies_up(self):
        v = self.voice()
        v.start()
        v.speak("A sentence.")
        proc, folder = v.helper.proc, v.tmp
        v.stop()
        self.assertIsNotNone(proc.poll())
        self.assertFalse(folder.exists(), "the temporary sound folder is removed")

    @unittest.skipIf(os.name == "nt", "on Windows the real sound player is used")
    def test_needs_windows_for_sound(self):
        _, plugin = load_plugin("kokoro_voice", self.tmp, ai_python=sys.executable, model_folder=str(self.models))
        with self.assertRaises(PluginError) as caught:
            plugin.start()
        self.assertIn("only works on Windows", str(caught.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
