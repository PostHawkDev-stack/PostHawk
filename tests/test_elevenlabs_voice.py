"""The ElevenLabs voice plugin (plugins/elevenlabs_voice), run against a pretend ElevenLabs on this computer
(tests/support/fake_elevenlabs.py), through the real funnel, with a silent player. The real ElevenLabs is
checked on a PC with an ElevenLabs account."""
import array
import io
import socket
import sys
import tempfile
import time
import unittest
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support.fake_elevenlabs import VOICE, FakeElevenLabs, tone     # noqa: E402
from support.helpers import wait_for            # noqa: E402
from support.plugin_bench import load_plugin    # noqa: E402

from posthawk.funnel import Funnel              # noqa: E402
from posthawk.plugins import PluginError        # noqa: E402

SERVICE = ("api.elevenlabs.io", 443)


class FakePlayer:
    def __init__(self):
        self.played = []
        self.stops = 0

    def play(self, path):
        with wave.open(str(path), "rb") as w:
            frames = w.readframes(w.getnframes())
            self.played.append({"path": str(path), "channels": w.getnchannels(), "width": w.getsampwidth(),
                                "rate": w.getframerate(), "frames": w.getnframes(), "silent": not any(frames),
                                "peak": max(abs(x) for x in array.array("h", frames))})

    def stop(self):
        self.stops += 1


class SoundMaths(unittest.TestCase):
    def setUp(self):
        import importlib.util
        from support.helpers import ROOT
        spec = importlib.util.spec_from_file_location("el_plugin", ROOT / "plugins" / "elevenlabs_voice" / "plugin.py")
        self.m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.m)

    def test_plain_samples_and_a_wav_file_both_read(self):
        raw = tone(0.1)
        self.assertEqual(len(self.m.samples_of(raw)), 2400)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes(raw + raw)
        self.assertEqual(len(self.m.samples_of(buf.getvalue())), 2400, "stereo: one side kept")
        self.assertEqual(len(self.m.samples_of(raw + b"\1")), 2400, "a stray byte is dropped")

    def test_the_mouth_follows_the_loudness(self):
        levels = self.m.loudness(self.m.samples_of(b"\0" * 4800 + tone(0.2)))
        self.assertEqual(levels[:3], [0.0, 0.0, 0.0])
        self.assertGreater(max(levels), 0.9)
        self.assertEqual(self.m.louder(array.array("h", [1000, -2000]), 0.5).tolist(), [500, -1000])


class ElevenLabsVoice(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.el = FakeElevenLabs()
        self.addCleanup(self.el.close)
        self.funnel = Funnel(self.tmp, self.tmp)
        self.funnel.declare_all([("elevenlabs_voice", *SERVICE, "speak")])
        self.funnel.approve("elevenlabs_voice", *SERVICE)
        self.funnel.set_open(True)
        self.funnel._dial = lambda host, port, timeout: socket.create_connection(("127.0.0.1", self.el.port), timeout)
        self.plugins = []

    def tearDown(self):
        for plugin in self.plugins:
            plugin.stop()

    def voice(self, **settings):
        values = dict(api_key="test-key", voice_id=VOICE)
        values.update(settings)
        _, plugin = load_plugin("elevenlabs_voice", self.tmp, **values)
        plugin._host.manager.funnel = self.funnel
        plugin.tls = False                      # the pretend ElevenLabs has no encryption
        self.player = FakePlayer()
        plugin.make_player = lambda: self.player
        self.plugins.append(plugin)
        return plugin

    def network_log(self):
        return (self.tmp / "network.log").read_text(encoding="utf-8")

    def warnings(self, v):
        return [t for lvl, t in v._host.lines if lvl == "warn"]

    def test_speaks_through_the_funnel_and_moves_the_mouth(self):
        v = self.voice(stability=0.3, style=40, speed=1.1)
        v.start()
        self.assertEqual(self.el.asked, [], "starting needs no internet")
        v.speak("Hello there, lovely chat.")
        sound = self.player.played[-1]
        self.assertEqual((sound["channels"], sound["width"], sound["rate"]), (1, 2, 24000))
        self.assertGreater(sound["frames"], 24000 * 0.5)
        self.assertFalse(sound["silent"])
        voice, query, ask = self.el.asked[-1]
        self.assertEqual((voice, query), (VOICE, {"output_format": "pcm_24000"}))
        self.assertEqual(ask, {"text": "Hello there, lovely chat.", "model_id": "eleven_flash_v2_5",
                               "voice_settings": {"stability": 0.3, "similarity_boost": 0.75, "style": 0.4,
                                                  "speed": 1.1, "use_speaker_boost": True}})
        self.assertEqual(self.el.headers[-1]["xi-api-key"], "test-key")
        self.assertGreater(max(d["level"] for d in v._host.of("x.mouth")), 0.8, "the mouth follows the voice")
        self.assertEqual(v._host.of("x.mouth")[-1], {"level": 0.0}, "and closes at the end")
        self.assertEqual(v._host.of("voice.audio"), [{"play": sound["path"]}])
        self.assertFalse(Path(sound["path"]).exists(), "the sound file is deleted after it played")
        self.assertIn(f"OPENED elevenlabs_voice -> {SERVICE[0]}:443", self.network_log())
        v.settings.update(model="eleven_multilingual_v2", volume=50)      # a live change: used at once
        v.speak("Privet, chat!")
        self.assertEqual(self.el.asked[-1][2]["model_id"], "eleven_multilingual_v2")
        self.assertLess(self.player.played[-1]["peak"], 6100, "half as loud")
        v.stop()
        self.assertTrue(v._host.logged("made 38 characters of speech"))
        everything = self.network_log() + "".join(t for _, t in v._host.lines) + "".join(v._host.notes)
        self.assertNotIn("test-key", everything, "the key is never written anywhere")

    def test_the_next_sentence_is_made_while_this_one_plays_on_one_connection(self):
        v = self.voice()
        v.start()
        v.prepare("Second sentence.")
        v.speak("First sentence.")
        wait_for(lambda: len(self.el.asked) == 2)
        self.assertEqual([a[2]["text"] for a in self.el.asked], ["First sentence.", "Second sentence."])
        v.speak("Second sentence.")
        self.assertEqual(len(self.el.asked), 2, "not asked for twice")
        self.assertEqual(len(self.player.played), 2)
        self.assertEqual(self.el.connections, 1, "one connection, kept open")
        self.assertNotIn("previous_text", self.el.asked[1][2], "smoothing is off at first")

    def test_smooth_sends_the_sentences_around_it(self):
        v = self.voice(smooth=True)
        v.start()
        v.speak("One.")
        v.prepare("Three.")
        v.speak("Two.")
        wait_for(lambda: len(self.el.asked) == 3)
        asks = [a[2] for a in self.el.asked]
        self.assertNotIn("previous_text", asks[0])
        self.assertEqual((asks[1]["previous_text"], asks[1]["next_text"]), ("One.", "Three."))
        self.assertEqual(asks[2]["previous_text"], "Two.")

    def test_with_the_funnel_closed_it_stays_quiet_and_says_why_once(self):
        v = self.voice()
        self.funnel.set_open(False)
        v.start()
        v.speak("one")
        v.speak("two")
        self.assertEqual((self.player.played, self.el.asked), ([], []))
        self.assertEqual(sum("skipped: the funnel is closed" in t for t in self.warnings(v)), 1)
        self.funnel.set_open(True)
        v.speak("three")
        self.assertEqual([a[2]["text"] for a in self.el.asked], ["three"])

    def test_refusals_are_said_in_plain_words(self):
        v = self.voice(api_key="wrong")
        v.start()
        v.speak("Hello.")
        self.assertTrue(any("did not accept the API key" in t and '("Hello.")' in t for t in self.warnings(v)),
                        self.warnings(v))
        v = self.voice()
        v.start()
        self.el.out_of_credits = True
        v.speak("Hello.")
        self.assertTrue(any("credits have run out" in t and "3 credits remaining" in t for t in self.warnings(v)))
        self.el.out_of_credits = False
        v.settings["voice_id"] = "ZzZzZzZzZzZzZzZzZzZz"
        v.speak("Hello.")
        self.assertTrue(any("does not know this Voice ID" in t for t in self.warnings(v)))
        v.settings["voice_id"] = VOICE
        v.speak("silence please")
        self.assertTrue(any("sent no sound back" in t for t in self.warnings(v)))
        self.assertEqual(self.player.played, [])

    def test_a_missing_key_or_a_voice_name_is_explained_at_start(self):
        with self.assertRaises(PluginError) as e:
            self.voice(api_key="").start()
        self.assertIn("API key", str(e.exception))
        with self.assertRaises(PluginError) as e:
            self.voice(voice_id="Rachel").start()
        self.assertIn("not the voice's name", str(e.exception))

    def test_cancel_while_it_is_being_made(self):
        self.el.delay = 1.0
        v = self.voice()
        v.start()
        began = time.monotonic()
        import threading
        threading.Timer(0.2, v.cancel).start()
        v.speak("A slow one.")
        self.assertLess(time.monotonic() - began, 0.8, "cancel does not wait for ElevenLabs")
        self.assertEqual(self.player.played, [])
        wait_for(lambda: len(self.el.asked) == 1)
        wait_for(lambda: not list(v.tmp.glob("*.wav")), timeout=3)

    def test_not_approved_is_refused_by_the_funnel_itself(self):
        self.funnel.approve("elevenlabs_voice", *SERVICE, yes=False)
        v = self.voice()
        v.start()
        v.speak("hello")
        self.assertEqual(self.el.asked, [])
        self.assertTrue(any("not approved this destination" in t for t in self.warnings(v)))


if __name__ == "__main__":
    unittest.main()
