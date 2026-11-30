"""The Edge voice plugin (plugins/edge_voice), run against a stand-in for edge-tts
(tests/support/fake_ai/edge_tts) that really goes through PostHawk's door and the funnel, to a stand-in
for Microsoft's service on this computer that answers with a real MP3 made by FFmpeg. A silent stand-in
plays the sound. The real Microsoft voices are checked on a PC with the real AI Python."""
import json
import os
import socket
import subprocess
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

sys.path.insert(0, str(ROOT / "plugins" / "edge_voice"))
import edge_worker                              # noqa: E402

from posthawk.funnel import Funnel              # noqa: E402
from posthawk.plugins import PluginError        # noqa: E402
from posthawk.screencap import find_ffmpeg      # noqa: E402

SERVICE = ("speech.platform.bing.com", 443)
FFMPEG = find_ffmpeg("ffmpeg", ROOT)


class FakePlayer:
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


class FakeMicrosoft:
    """Reads one line of JSON (what to say) and answers with an MP3; nothing for text with symbols."""

    def __init__(self, mp3):
        self.mp3, self.asked = mp3, []
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(c,), daemon=True).start()

    def _one(self, c):
        with c:
            data = b""
            while b"\n" not in data:
                chunk = c.recv(4096)
                if not chunk:
                    return
                data += chunk
            ask = json.loads(data.split(b"\n")[0])
            self.asked.append(ask)
            if ask["text"].isascii():
                c.sendall(self.mp3)


class SoundMaths(unittest.TestCase):
    def test_speed_and_pitch_in_edge_tts_words(self):
        self.assertEqual([edge_worker.rate_text(x) for x in (1.0, 1.25, 0.8, 9)], ["+0%", "+25%", "-20%", "+100%"])
        self.assertEqual([edge_worker.pitch_text(x) for x in (0, 12.4, -80)], ["+0Hz", "+12Hz", "-50Hz"])
        self.assertEqual(edge_worker.plain_words("Hi 🙂 chat, 50€!"), "Hi chat, 50 !")


@unittest.skipUnless(FFMPEG, "FFmpeg is not on this computer")
class EdgeVoice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = Path(tempfile.mkdtemp())
        mp3 = tmp / "tone.mp3"
        subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                        "sine=frequency=220:duration=0.6", "-ar", "24000", "-ac", "1", str(mp3)], check=True)
        cls.mp3 = mp3.read_bytes()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.ms = FakeMicrosoft(self.mp3)
        self.funnel = Funnel(self.tmp, self.tmp)
        self.funnel.declare_all([("edge_voice", *SERVICE, "speak")])
        self.funnel.approve("edge_voice", *SERVICE)
        self.funnel.set_open(True)
        dial = mock.patch.object(self.funnel, "_dial",
                                 side_effect=lambda h, p, t: socket.create_connection(("127.0.0.1", self.ms.port), t))
        dial.start()
        self.addCleanup(dial.stop)
        self.env = mock.patch.dict(os.environ, {"PYTHONPATH": str(FAKE_AI)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.plugins = []

    def tearDown(self):
        for plugin in self.plugins:
            plugin.stop()

    def voice(self, **settings):
        values = dict(ai_python=sys.executable, ffmpeg=FFMPEG)
        values.update(settings)
        _, plugin = load_plugin("edge_voice", self.tmp, **values)
        plugin._host.manager.funnel = self.funnel
        self.player = FakePlayer()
        plugin.make_player = lambda: self.player
        self.plugins.append(plugin)
        return plugin

    def network_log(self):
        return (self.tmp / "network.log").read_text(encoding="utf-8")

    def test_speaks_through_the_funnel_and_moves_the_mouth(self):
        v = self.voice(speed=1.2, pitch=-5)
        v.start()
        self.assertEqual(v._host.notes[-1], "ready: en-IE-EmilyNeural")
        self.assertEqual(self.ms.asked, [], "loading needs no internet")
        v.speak("Hello there, lovely chat.")
        sound = self.player.played[-1]
        self.assertEqual((sound["channels"], sound["width"], sound["rate"]), (1, 2, 24000))
        self.assertGreater(sound["frames"], 24000 * 0.5)
        self.assertFalse(sound["silent"])
        self.assertEqual(self.ms.asked[-1], {"text": "Hello there, lovely chat.", "voice": "en-IE-EmilyNeural",
                                             "rate": "+20%", "volume": "+0%", "pitch": "-5Hz"})
        self.assertGreater(max(d["level"] for d in v._host.of("x.mouth")), 0.8, "the mouth follows the voice")
        self.assertEqual(v._host.of("x.mouth")[-1], {"level": 0.0}, "and closes at the end")
        self.assertEqual(v._host.of("voice.audio"), [{"play": sound["path"]}])
        self.assertFalse(Path(sound["path"]).exists(), "the sound file is deleted after it played")
        wait_for(lambda: "CLOSED edge_voice" in self.network_log())
        self.assertIn(f"OPENED edge_voice -> {SERVICE[0]}:443", self.network_log())

    def test_symbols_that_get_no_sound_are_retried_in_plain_words(self):
        v = self.voice()
        v.start()
        v.speak("Tickets cost 50€ today")
        self.assertEqual([a["text"] for a in self.ms.asked], ["Tickets cost 50€ today", "Tickets cost 50 today"])
        self.assertEqual(len(self.player.played), 1)

    def test_a_sentence_without_sound_is_named_on_the_log_page(self):
        v = self.voice()
        v.start()
        v.speak("Café €5 time")
        warned = [t for lvl, t in v._host.lines if lvl == "warn"]
        self.assertTrue(any("Microsoft sent no sound back" in t and '("Café €5 time")' in t for t in warned),
                        warned)
        log = (self.tmp / "edge_voice_helper.log").read_text(encoding="utf-8", errors="replace")
        self.assertIn("No sound back from Microsoft for: 'Café €5 time', nor in plain words: 'Café 5 time'", log)

    def test_with_the_funnel_closed_it_stays_quiet_and_says_why_once(self):
        v = self.voice()
        self.funnel.set_open(False)
        v.start()
        self.assertIn("ready: en-IE-EmilyNeural", v._host.notes, "it still loads")
        v.speak("one")
        v.speak("two")
        self.assertEqual((self.player.played, self.ms.asked), ([], []))
        warned = [t for lvl, t in v._host.lines if lvl == "warn"]
        self.assertEqual(sum("skipped: the funnel is closed" in t for t in warned), 1, "once, not every sentence")
        self.funnel.set_open(True)
        v.speak("three")
        self.assertEqual([a["text"] for a in self.ms.asked], ["three"])

    def test_not_approved_is_refused_by_the_funnel_itself(self):
        self.funnel.approve("edge_voice", *SERVICE, yes=False)
        v = self.voice()
        v.start()
        v.speak("hello")
        self.assertEqual(self.ms.asked, [])
        self.assertTrue(any("not approved this destination" in t for _, t in v._host.lines))

    def test_the_next_sentence_is_made_while_this_one_plays(self):
        v = self.voice()
        v.start()
        v.prepare("Second sentence.")
        v.speak("First sentence.")
        self.assertEqual([a["text"] for a in self.ms.asked], ["First sentence.", "Second sentence."])
        v.speak("Second sentence.")
        self.assertEqual(len(self.ms.asked), 2, "not asked for twice")
        self.assertEqual(len(self.player.played), 2)

    def test_stopping_closes_the_door(self):
        v = self.voice()
        v.start()
        port = v._door.port
        v.stop()
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1", port), 1).recv(1) or (_ for _ in ()).throw(OSError())

    def test_without_ffmpeg_it_says_so(self):
        v = self.voice(ffmpeg=str(self.tmp / "no-ffmpeg-here"))
        with mock.patch("shutil.which", return_value=None), self.assertRaises(PluginError) as e:
            v.start()
        self.assertIn("FFmpeg was not found", str(e.exception))


if __name__ == "__main__":
    unittest.main()
