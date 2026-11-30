"""The Piper voice plugin (plugins/piper_voice), run against a stand-in for piper-tts
(tests/support/fake_ai/piper) and a silent stand-in for the Windows sound player, so the tests make no sound.
The real Piper voice is checked on a PC with the real AI Python."""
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

sys.path.insert(0, str(ROOT / "plugins" / "piper_voice"))
import piper_worker                             # noqa: E402

from posthawk.plugins import PluginError        # noqa: E402

LESSAC = "en_US-lessac-medium"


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
    def test_speakers_by_name_or_number(self):
        names = {"p225": 0, "p226": 1, "p227": 2}
        self.assertIsNone(piper_worker.speaker_id("p226", {}, 1), "one speaker: none is named")
        self.assertEqual(piper_worker.speaker_id("", names, 3), 0)
        self.assertEqual(piper_worker.speaker_id("p227", names, 3), 2)
        self.assertEqual(piper_worker.speaker_id("1", names, 3), 1)
        with self.assertRaises(PluginError) as e:
            piper_worker.speaker_id("nobody", names, 3)
        self.assertIn("p225, p226, p227", str(e.exception))

    def test_mouth_levels_follow_the_loudness(self):
        import array
        import math
        rate = 22050
        loud = [int(20000 * math.sin(2 * math.pi * 200 * i / rate)) for i in range(4410)]
        levels = piper_worker.loudness(array.array("h", [0] * 2205 + loud), rate)
        self.assertEqual(levels[0], 0.0)
        self.assertGreater(max(levels), 0.9)
        self.assertEqual(piper_worker.loudness(array.array("h"), rate), [])


class PiperVoice(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.record = self.tmp / "record.jsonl"
        self.models = self.tmp / "piper"
        self.models.mkdir()
        self.add_voice(LESSAC)
        self.env = mock.patch.dict(os.environ, {"PYTHONPATH": str(FAKE_AI)})
        self.env.start()
        self.plugins = []

    def tearDown(self):
        for plugin in self.plugins:
            plugin.stop()
        self.env.stop()

    def add_voice(self, name, **extra):
        (self.models / f"{name}.onnx").write_bytes(b"stand-in")
        info = {"audio": {"sample_rate": 22050}, "num_speakers": 1, "speaker_id_map": {},
                "inference": {"noise_scale": 0.667, "length_scale": 1, "noise_w": 0.8},
                "seconds_per_word": 0.05, "record": str(self.record)}
        info.update(extra)
        (self.models / f"{name}.onnx.json").write_text(json.dumps(info), encoding="utf-8")

    def voice(self, **settings):
        values = dict(ai_python=sys.executable, model_folder=str(self.models))
        values.update(settings)
        _, plugin = load_plugin("piper_voice", self.tmp, **values)
        self.player = FakePlayer()
        plugin.make_player = lambda: self.player
        self.plugins.append(plugin)
        return plugin

    def records(self):
        lines = self.record.read_text(encoding="utf-8").splitlines() if self.record.exists() else []
        return [r for r in map(json.loads, lines) if r["text"] != piper_worker.WARM_UP]

    def test_speaks_with_the_one_voice_in_the_folder(self):
        v = self.voice()
        v.start()
        self.assertEqual(v._host.notes[-1], f"ready: {LESSAC}")
        for step in ("Loading piper-tts...", "Loading the Piper voice...", "Saying a silent test word..."):
            self.assertIn(step, v._host.notes)
        v.speak("Hello there, lovely chat.")
        sound = self.player.played[-1]
        self.assertEqual((sound["channels"], sound["width"], sound["rate"]), (1, 2, 22050))
        self.assertEqual(sound["frames"], int(22050 * 0.05 * 4))
        self.assertFalse(sound["silent"])
        made = self.records()[-1]
        self.assertEqual(made["text"], "Hello there, lovely chat.")
        self.assertEqual((made["speaker_id"], made["length_scale"], made["volume"]), (None, 1.0, 1.0))
        self.assertAlmostEqual(made["noise_scale"], 0.667)
        self.assertAlmostEqual(made["noise_w_scale"], 0.8)
        self.assertFalse(Path(sound["path"]).exists(), "the sound file is deleted after it played")
        self.assertEqual(v._host.of("voice.audio"), [{"play": sound["path"]}])
        levels = [d["level"] for d in v._host.of("x.mouth")]
        self.assertGreater(max(levels), 0.8, "the mouth follows the voice")
        self.assertEqual(levels[-1], 0.0)

    def test_settings_change_during_the_show(self):
        v = self.voice(speed=2.0, variation=0, volume=0)
        v.start()
        v.speak("Testing the settings now.")
        made = self.records()[-1]
        self.assertEqual((made["length_scale"], made["noise_scale"], made["noise_w_scale"]), (0.5, 0.0, 0.0))
        self.assertTrue(self.player.played[-1]["silent"], "volume 0")
        v.settings.update(speed=0.5, variation=100, volume=100)            # live: the next sentence uses them
        v.speak("And again.")
        made = self.records()[-1]
        self.assertEqual(made["length_scale"], 2.0)
        self.assertAlmostEqual(made["noise_scale"], 1.334)
        self.assertFalse(self.player.played[-1]["silent"])

    def test_a_voice_with_several_speakers(self):
        self.add_voice("en_GB-vctk-medium", num_speakers=3, speaker_id_map={"p225": 0, "p226": 1, "p227": 2})
        v = self.voice(voice="en_GB-vctk-medium", speaker="p226")
        v.start()
        self.assertTrue(v._host.logged("3 speakers"))
        v.speak("Hello chat.")
        self.assertEqual(self.records()[-1]["speaker_id"], 1)
        v.settings["speaker"] = "2"
        v.speak("Hi.")
        self.assertEqual(self.records()[-1]["speaker_id"], 2)
        with self.assertRaises(PluginError) as e:
            self.voice(voice="en_GB-vctk-medium", speaker="p999").start()
        self.assertIn("p225, p226, p227", str(e.exception))

    def test_a_sentence_in_two_pieces_is_one_sound(self):
        self.add_voice(LESSAC, split="first.")
        v = self.voice()
        v.start()
        v.speak("This is the first. And the second part.")
        self.assertEqual(len(self.player.played), 1)
        self.assertEqual(self.player.played[0]["frames"], 2 * int(22050 * 0.05 * 4))

    def test_the_next_sentence_is_made_while_this_one_plays(self):
        v = self.voice()
        v.start()
        v.prepare("And this is the second one.")
        v.speak("This is the first sentence.")
        self.assertEqual([r["text"] for r in self.records()], ["This is the first sentence.", "And this is the second one."])
        v.speak("And this is the second one.")
        self.assertEqual(len(self.records()), 2, "not made twice")
        self.assertEqual(len(self.player.played), 2)

    def test_cancel_silences_at_once(self):
        v = self.voice()
        v.start()
        done = threading.Event()
        threading.Thread(target=lambda: (v.speak(" ".join(["word"] * 60)), done.set()), daemon=True).start()
        self.assertTrue(wait_for(lambda: self.player.played, 10))
        time.sleep(0.2)
        v.cancel()
        self.assertTrue(done.wait(1.0), "speak() returns right away")
        self.assertEqual(v._host.of("x.mouth")[-1]["level"], 0.0)
        self.assertEqual(v._host.of("voice.audio")[-1], {"stop": True})

    def test_a_broken_sentence_is_reported_and_the_next_works(self):
        v = self.voice()
        v.start()
        with self.assertRaises(PluginError):
            v.speak("Please BREAK now.")
        v.speak("Still talking afterwards.")
        self.assertEqual(len(self.player.played), 1)

    def test_finding_the_voice_is_explained(self):
        for settings, words in ((dict(model_folder=str(self.tmp / "nothing")), "No Piper voice was found"),
                                (dict(voice="en_US-amy-low"), f"The voices there: {LESSAC}")):
            with self.assertRaises(PluginError) as e:
                self.voice(**settings).start()
            self.assertIn(words, str(e.exception))
        self.assertIn("piper.download_voices", str(self.voice_error(model_folder=str(self.tmp / "nothing"))))
        self.add_voice("en_US-amy-low")
        self.assertIn("There are 2 Piper voices", str(self.voice_error()))
        (self.models / "en_US-amy-low.onnx.json").unlink()
        self.assertIn("each voice is two files", str(self.voice_error(voice="en_US-amy-low.onnx")))
        v = self.voice(voice=str(self.models / f"{LESSAC}.onnx"))          # a full path works too
        v.start()
        self.assertEqual(v._host.notes[-1], f"ready: {LESSAC}")

    def test_a_language_that_needs_an_extra_says_how_to_install_it(self):
        self.add_voice("ja_JP-test-medium", needs="pyopenjtalk")
        error = str(self.voice_error(voice="ja_JP-test-medium"))
        self.assertIn("This voice is Japanese", error)
        self.assertIn('pip install "piper-tts[ja]"', error)
        self.assertIsNone(piper_worker.missing_extra(RuntimeError("other")))

    def voice_error(self, **settings):
        with self.assertRaises(PluginError) as e:
            self.voice(**settings).start()
        return e.exception

    def test_stop_ends_the_helper_and_tidies_up(self):
        v = self.voice()
        v.start()
        v.speak("A sentence.")
        proc, folder = v.helper.proc, v.tmp
        v.stop()
        self.assertIsNotNone(proc.poll())
        self.assertFalse(folder.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
