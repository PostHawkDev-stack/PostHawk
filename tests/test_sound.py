"""The Studio's sound mixer (plugins/studio/sound_worker.py), Windows' per-program capture (loopback.py, its
parts that run anywhere), and the encoder's sound line (encoder_worker.SoundLine).

The mixer's checks need numpy, which only the AI Python has, so on a Python without it they are skipped. The
sound card is the stand-in in tests/support/fake_studio (a microphone humming 440 Hz, speakers playing 880 Hz),
and Windows' per-program capture is a stand-in here (FakeLoopback): the real one needs Windows."""
import contextlib
import importlib
import importlib.util
import io
import math
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from support.helpers import ROOT                    # noqa: E402

STUDIO = ROOT / "plugins" / "studio"
FAKE_SOUND = HERE / "support" / "fake_studio"
sys.path.insert(0, str(STUDIO))
import encoder_worker                               # noqa: E402
import loopback                                     # noqa: E402

HAVE_NUMPY = importlib.util.find_spec("numpy") is not None
NEEDS = "numpy is not installed in this Python (only the AI Python needs it)"
RATE = 48000


def wait_for(until, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if until():
            return True
        time.sleep(0.02)
    return bool(until())


class PerProgramSound(unittest.TestCase):
    def test_the_shapes_windows_wants(self):
        g = loopback.guid("41D949AB-9862-444A-80F6-C261334DA5EB")
        self.assertEqual(bytes(g).hex(), "ab49d94162984a4480f6c261334da5eb", "GUIDs are laid out the way Windows reads them")
        import ctypes
        self.assertEqual(ctypes.sizeof(loopback.WaveFormatEx), 18)
        self.assertEqual(ctypes.sizeof(loopback.ActivationParams), 12)

    def test_finding_a_program_by_its_file_name(self):
        running = [(10, 1, "launcher.exe"), (20, 10, "Game.exe"), (30, 20, "game.exe"), (40, 1, "other.exe")]
        self.assertEqual(loopback.find_process("GAME.EXE", running), 20, "the first of its processes")
        self.assertIsNone(loopback.find_process("closed.exe", running))
        self.assertIsNone(loopback.find_process("", running))

    @unittest.skipIf(os.name == "nt", "this is about other systems")
    def test_not_on_windows(self):
        self.assertFalse(loopback.available())
        with self.assertRaises(loopback.LoopbackError) as caught:
            loopback.Capture(1234, include=True)
        self.assertIn("Windows only", str(caught.exception))


class PretendMixer:
    """A local port that acts like the sound mixer: reads the moment asked for, then sends a pattern."""

    def __init__(self, data, then_close=True):
        self.server = socket.socket()
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(1)
        self.port = self.server.getsockname()[1]
        self.asked = None
        threading.Thread(target=self._run, args=(data, then_close), daemon=True).start()

    def _run(self, data, then_close):
        sock, _ = self.server.accept()
        line = b""
        while not line.endswith(b"\n"):
            line += sock.recv(1)
        self.asked = float(line)
        sock.sendall(data)
        if then_close:
            time.sleep(0.2)
            sock.close()


class TheSoundLine(unittest.TestCase):
    """The encoder's end: FFmpeg reads the stream's sound from it."""

    def setUp(self):
        self.ffmpeg, self.ours = socket.socketpair()
        self.got = bytearray()
        self.reading = True
        threading.Thread(target=self._read, daemon=True).start()

    def tearDown(self):
        self.reading = False
        for s in (self.ffmpeg, self.ours):
            s.close()

    def _read(self):
        self.ffmpeg.settimeout(0.2)
        while self.reading:
            try:
                data = self.ffmpeg.recv(65536)
            except (OSError, socket.timeout):
                continue
            if not data:
                break
            self.got += data

    def test_silence_in_time_when_there_is_no_mixer(self):
        t0 = time.monotonic()
        line = encoder_worker.SoundLine(self.ours, 0, t0)
        time.sleep(0.5)
        line.stop()
        self.assertIn("not running", line.problem)
        self.assertAlmostEqual(len(self.got) / (RATE * 4), 0.5, delta=0.08, msg="half a second of sound, on time")
        self.assertEqual(set(self.got), {0}, "silence")
        self.assertEqual(line.words(), "")

    def test_the_mixers_sound_from_the_moment_asked_then_silence_if_it_stops(self):
        pattern = bytes(range(256)) * 375                       # 96000 bytes: half a second
        mixer = PretendMixer(pattern)
        t0 = time.monotonic()
        line = encoder_worker.SoundLine(self.ours, mixer.port, t0)
        self.assertTrue(wait_for(lambda: len(self.got) >= len(pattern)))
        self.assertAlmostEqual(mixer.asked, t0, places=5, msg="the mixer is told the moment the pictures start")
        self.assertEqual(bytes(self.got[:len(pattern)]), pattern, "passed along exactly")
        self.assertTrue(wait_for(lambda: "let go of the line" in line.problem, 3), line.problem)
        self.assertIn("comes back by itself", line.problem)                 # it keeps asking (test_studio)
        self.assertEqual(line.lost, 1)
        time.sleep(0.4)
        line.stop()
        expected = (time.monotonic() - t0) * RATE * 4
        self.assertAlmostEqual(len(self.got) / expected, 1.0, delta=0.12, msg="silence goes on from where it was")
        self.assertEqual(len(self.got) % 4, 0, "whole frames only")


def tone(seconds, pitch, loudness, rate=RATE):
    np = importlib.import_module("numpy")              # only the AI Python has it
    t = np.arange(int(seconds * rate)) / rate
    wave_ = (loudness * np.sin(2 * math.pi * pitch * t)).astype(np.float32)
    return np.stack([wave_, wave_], axis=1)


class FakeCapture:
    """Windows' per-program capture, pretended: a 660 Hz tone, 10 ms at a time, in real time."""

    def __init__(self):
        self.began = time.monotonic()
        self.done = 0
        self.closed = False

    def read(self, timeout=0.02):
        np = importlib.import_module("numpy")
        due = int((time.monotonic() - self.began) * RATE)
        if due - self.done < 480:
            time.sleep(min(timeout, 0.01))
            return b""
        n = due - self.done
        t = (self.done + np.arange(n)) / RATE
        v = (0.2 * 32767 * np.sin(2 * math.pi * 660 * t)).astype("<i2")
        self.done += n
        return np.stack([v, v], axis=1).tobytes()

    def close(self):
        self.closed = True


class FakeLoopback:
    """Stands in for loopback.py: which captures were made, and a Windows that can or cannot leave PostHawk out."""
    LoopbackError = loopback.LoopbackError

    def __init__(self, can_exclude=True, running=None, windows=True):
        self.can_exclude, self.windows = can_exclude, windows
        self.running = {"game.exe": 777} if running is None else running
        self.made = []

    def available(self):
        return self.windows

    def com_ready(self):
        pass

    def find_process(self, exe):
        return self.running.get(str(exe).lower())

    def Capture(self, pid, include):
        if not include and not self.can_exclude:
            raise loopback.LoopbackError("Setting up per-program sound failed (0x88890021)")
        self.made.append((pid, include))
        return FakeCapture()


@unittest.skipUnless(HAVE_NUMPY, NEEDS)
class Feeds(unittest.TestCase):
    """Keeping each source smooth: a little in hand, and a hair faster or slower to keep it that way."""

    def setUp(self):
        import sound_worker
        self.np = importlib.import_module("numpy")
        sound_worker.np = self.np
        self.sw = sound_worker

    def test_it_starts_once_enough_is_in_hand_and_passes_the_sound_through(self):
        f = self.sw.Feed()
        ramp = self.np.arange(10000, dtype=self.np.float32)[:, None].repeat(2, axis=1) / 10000
        f.put(ramp[:2000])
        self.assertIsNone(f.take(480), "less than 60 ms in hand: not yet")
        f.put(ramp[2000:])
        out = f.take(480)
        self.assertTrue(self.np.allclose(out[:, 0], ramp[:480, 0], atol=2e-4), "as it came (no drift to correct yet)")
        self.assertEqual(out.dtype, self.np.float32)

    def test_a_fast_or_slow_sound_card_stays_steady(self):
        for speed in (1.0015, 0.9985, 1.0):
            f = self.sw.Feed()
            pushed = 0
            for step in range(6000):                    # a minute, 10 ms at a time
                due = int(RATE * speed * 0.01 * (step + 1))
                f.put(self.np.zeros((due - pushed, 2), self.np.float32))
                pushed = due
                f.take(480)
            self.assertEqual((f.gaps, f.dropped), (0, 0), f"speed {speed}: no gaps, nothing let go")
            self.assertLess(abs(f.level - f.target), 300, f"speed {speed}: still about 60 ms in hand")
            self.assertLessEqual(abs(f.ratio - 1), self.sw.DRIFT + 1e-9, "never more than 0.2 % faster or slower")

    def test_bunched_up_deliveries_never_run_dry(self):
        f = self.sw.Feed()
        silent = []
        for step in range(3000):                        # 30 seconds: the card hands over 30 ms at once, every 30 ms
            if step % 3 == 0:
                f.put(self.np.zeros((1440, 2), self.np.float32))
            if f.take(480) is None:
                silent.append(step)
        self.assertEqual(silent, [0, 1, 2], "only until the first 60 ms were in hand")
        self.assertEqual((f.gaps, f.dropped), (0, 0))

    def test_running_dry_then_starting_fresh(self):
        f = self.sw.Feed()
        f.put(self.np.ones((3000, 2), self.np.float32))
        self.assertIsNotNone(f.take(2000))
        self.assertIsNone(f.take(2000), "ran dry: silence")
        self.assertEqual(f.gaps, 1)
        self.assertAlmostEqual(f.have, 1000, delta=5, msg="what was left is kept for later")
        f.put(self.np.ones((1000, 2), self.np.float32))
        self.assertIsNone(f.take(480), "it waits to have 60 ms in hand again")
        f.put(self.np.ones((2000, 2), self.np.float32))
        self.assertIsNotNone(f.take(480))

    def test_a_long_hiccup_lets_the_oldest_go(self):
        f = self.sw.Feed()
        f.put(self.np.zeros((RATE, 2), self.np.float32))       # a whole second at once
        self.assertEqual((f.have, f.dropped), (f.target, 1))

    def test_a_delay_keeps_more_in_hand(self):
        f = self.sw.Feed(delay=0.2)
        self.assertEqual(f.target, int(0.26 * RATE))


@unittest.skipUnless(HAVE_NUMPY, NEEDS)
class VoiceAndShaping(unittest.TestCase):
    def setUp(self):
        import sound_worker
        self.np = importlib.import_module("numpy")
        sound_worker.np = self.np
        self.sw = sound_worker

    def crossings(self, x):
        return int(self.np.sum(self.np.diff(self.np.sign(x)) != 0))

    def test_kokoros_24000_made_48000_cleanly(self):
        src = tone(1.0, 1000, 0.5, rate=24000)
        out = self.sw.to_rate(src, 24000)
        self.assertEqual(len(out), 48000)
        self.assertAlmostEqual(self.crossings(out[1000:-1000, 0]), self.crossings(src[500:-500, 0]), delta=2,
                               msg="the same pitch")
        self.assertAlmostEqual(float(self.np.abs(out[1000:-1000]).max()), 0.5, delta=0.02, msg="the same loudness")
        self.assertEqual(len(self.sw.to_rate(tone(1.0, 440, 0.5, rate=44100), 44100)), 48000, "other rates too")

    def test_reading_a_voice_file(self):
        path = Path(tempfile.mkdtemp()) / "sentence.wav"
        samples = (tone(0.25, 300, 0.4, rate=24000)[:, 0] * 32767).astype("<i2")
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes(samples.tobytes())
        sound = self.sw.read_wav(path)
        self.assertEqual(sound.shape, (12000, 2), "stereo, 48000 a second")
        self.assertTrue(self.np.array_equal(sound[:, 0], sound[:, 1]))

    def test_the_voice_starts_in_step_and_stops_at_once(self):
        v = self.sw.VoiceFeed()
        self.assertIsNone(v.take(480), "nothing said: nothing")
        v.play(self.np.ones((4800, 2), self.np.float32))
        lead = v.take(int(self.sw.FEED * RATE))
        self.assertEqual(float(self.np.abs(lead).max()), 0.0, "first 60 ms of silence, like every other source")
        self.assertEqual(float(v.take(480).min()), 1.0)
        v.stop()
        fade = v.take(960)
        self.assertGreater(float(fade[0].min()), 0.99)
        self.assertEqual(float(self.np.abs(fade[479:]).max()), 0.0, "faded out within 10 ms")
        self.assertIsNone(v.take(480), "and the rest of the sentence dropped")

    def test_the_gate_shuts_out_the_room_and_lets_you_through(self):
        g = self.sw.Gate(-40)
        room = tone(0.01, 100, 0.001)
        voice = tone(0.01, 200, 0.3)
        g.apply(room)
        self.assertLess(float(self.np.abs(g.apply(room)).max()), 1e-6, "the room alone: shut")
        g.apply(voice)
        self.assertAlmostEqual(float(self.np.abs(g.apply(voice)).max()), 0.3, delta=0.01, msg="you speak: open")
        for _ in range(15):                              # 150 ms quieter: still open (the ends of words)
            out = g.apply(room)
        self.assertGreater(float(self.np.abs(out).max()), 0.0)
        for _ in range(10):
            out = g.apply(room)
        self.assertEqual(float(self.np.abs(out).max()), 0.0, "shut again after 0.2 s")

    def test_the_limiter_never_lets_it_clip(self):
        lim = self.sw.Limiter()
        loud = tone(0.01, 300, 2.0)
        for _ in range(20):
            out = lim.apply(loud)
            self.assertLessEqual(float(self.np.abs(out).max()), 1.0)
        self.assertLessEqual(float(self.np.abs(out).max()), lim.CEILING + 1e-4, "settled under -0.5 dB")
        quiet = tone(0.01, 300, 0.1)
        for _ in range(300):                            # three seconds later it is back to full
            out = lim.apply(quiet)
        self.assertAlmostEqual(lim.gain, 1.0, places=3)

    def test_meters_in_db(self):
        m = self.sw.Meter()
        self.assertEqual(m.read(), [-120.0, -120.0], "nothing")
        m.add(tone(0.1, 300, 0.5))
        peak, average = m.read()
        self.assertAlmostEqual(peak, -6.0, delta=0.1)
        self.assertAlmostEqual(average, -9.0, delta=0.1)


@unittest.skipUnless(HAVE_NUMPY, NEEDS)
class TheMixer(unittest.TestCase):
    """The whole mixer, with the stand-in sound card and the stand-in per-program capture."""

    def setUp(self):
        import sound_worker
        self.np = importlib.import_module("numpy")
        sound_worker.np = self.np
        self.sw = sound_worker
        sys.path.insert(0, str(FAKE_SOUND))
        sys.modules.pop("soundcard", None)
        self.sc = importlib.import_module("soundcard")
        self.engines = []
        self.quiet = contextlib.redirect_stderr(io.StringIO())
        self.quiet.__enter__()

    def tearDown(self):
        for e in self.engines:
            e.stop()
        self.quiet.__exit__(None, None, None)
        sys.path.remove(str(FAKE_SOUND))
        sys.modules.pop("soundcard", None)

    def engine(self, sound=None, voice_direct=False, lb=None):
        from posthawk import scenes
        e = self.sw.Engine(self.sc, 4321, lb=lb or FakeLoopback())
        self.engines.append(e)
        e.configure(scenes.clean_sound(sound or {}), voice_direct)
        return e

    def settle(self, e, seconds=0.5):
        time.sleep(seconds)
        return e.meters()

    def test_mic_and_desktop_sound_when_the_voice_plays_itself(self):
        lb = FakeLoopback()
        e = self.engine(lb=lb)
        m = self.settle(e)
        self.assertAlmostEqual(m["levels"]["mic"][0], -6.0, delta=0.5, msg="the microphone (0.5) heard")
        self.assertAlmostEqual(m["levels"]["desktop"][0], -12.0, delta=0.5, msg="the speakers (0.25) heard")
        self.assertEqual(m["notes"]["mic"], "Pretend microphone (USB)")
        self.assertEqual(m["notes"]["desktop"], "everything Pretend speakers plays", "recorded whole")
        self.assertEqual(m["notes"]["voice"], "in desktop sound (the voice in use plays it itself)")
        self.assertEqual((m["levels"]["voice"], m["notes"]["program"]), (None, "off"))
        self.assertEqual(lb.made, [], "no per-program capture needed")
        self.assertEqual(m["gaps"], {"mic": 0, "desktop": 0}, "no gaps")
        self.assertGreater(m["master"][0], -6.0)

    def test_the_voice_handed_over_goes_in_directly_and_desktop_sound_leaves_posthawk_out(self):
        lb = FakeLoopback()
        e = self.engine(voice_direct=True, lb=lb)
        self.assertTrue(wait_for(lambda: lb.made))
        self.assertEqual(lb.made, [(4321, False)], "everything but PostHawk's own process (and what it started)")
        path = Path(tempfile.mkdtemp()) / "sentence.wav"
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes((tone(0.5, 300, 0.5, rate=24000)[:, 0] * 32767).astype("<i2").tobytes())
        self.assertEqual(e.voice({"play": str(path)}), {"playing": True})
        m = self.settle(e, 0.35)
        self.assertGreater(m["levels"]["voice"][0], -7.0, "the voice is in the mix")
        self.assertEqual(m["notes"]["desktop"], "everything you hear, without PostHawk's own voice")
        self.assertGreater(m["levels"]["desktop"][0], -16.0, "the rest of desktop sound (660 Hz) is there")
        e.voice({"stop": True})
        self.settle(e, 0.1)
        self.assertLess(self.settle(e, 0.2)["levels"]["voice"][0], -100, "cut off at once")
        self.assertEqual(e.voice({"play": str(path) + ".gone"}), {"playing": False})
        self.assertIn("could not be read", e.meters()["notes"]["voice"])

    def test_a_windows_that_cannot_leave_posthawk_out_keeps_the_voice_in_desktop_sound(self):
        lb = FakeLoopback(can_exclude=False)
        e = self.engine(voice_direct=True, lb=lb)
        self.assertTrue(wait_for(lambda: e.meters()["notes"]["desktop"].startswith("everything Pretend"), 5))
        m = e.meters()
        self.assertTrue(m["notes"]["voice"].startswith("in desktop sound: this Windows cannot leave PostHawk out"),
                        m["notes"]["voice"])
        self.assertNotIn("voice", e.channels, "never twice: the voice is not added again")
        self.assertEqual(e.voice({"play": "x.wav"}), {"playing": False})

    def test_one_programs_sound(self):
        lb = FakeLoopback()
        e = self.engine({"program": {"on": True, "exe": "Game.exe", "title": "The Game"}}, lb=lb)
        self.assertEqual(e.meters()["notes"]["program"],
                         "desktop sound already has it: switch desktop sound off to use this one", "never twice")
        e.configure({"desktop": {"on": False}, "program": {"on": True, "exe": "Game.exe", "title": "The Game"},
                     "mic": {"on": False}})
        m = self.settle(e)
        self.assertEqual(lb.made, [(777, True)], "the game's process, and what it started")
        self.assertEqual(m["notes"]["program"], "Game.exe")
        self.assertAlmostEqual(m["levels"]["program"][0], -14.0, delta=0.6)
        self.assertEqual((m["notes"]["mic"], m["notes"]["desktop"]), ("off", "off"))
        e.configure({"desktop": {"on": False}, "mic": {"on": False}, "program": {"on": True, "exe": "Closed.exe"}})
        self.assertTrue(wait_for(lambda: e.meters()["notes"]["program"] == "waiting for Closed.exe to start"))
        e.configure({"desktop": {"on": False}, "program": {"on": True, "exe": ""}})
        self.assertEqual(e.meters()["notes"]["program"], "choose a program first")
        lb.running["pythonw.exe"] = 4321                # PostHawk's own process (the engine was told 4321)
        e.configure({"desktop": {"on": False}, "mic": {"on": False}, "program": {"on": True, "exe": "pythonw.exe"}})
        self.assertTrue(wait_for(lambda: e.meters()["notes"]["program"].startswith("that is PostHawk itself")),
                        e.meters()["notes"]["program"])
        self.assertNotIn((4321, True), lb.made, "never: the AI's voice would be in the stream twice")
        e2 = self.engine({"desktop": {"on": False}, "program": {"on": True, "exe": "Game.exe"}},
                         lb=FakeLoopback(windows=False))
        self.assertEqual(e2.meters()["notes"]["program"], "per-program sound works on Windows only")

    def test_volumes_the_gate_and_the_master(self):
        e = self.engine({"mic": {"volume": 50}, "desktop": {"on": False}, "master": {"volume": 50}})
        m = self.settle(e)
        self.assertAlmostEqual(m["levels"]["mic"][0], -12.0, delta=0.5, msg="half of the microphone")
        self.assertAlmostEqual(m["master"][0], -18.0, delta=0.6, msg="and half of that")
        e.configure({"mic": {"volume": 0}, "desktop": {"on": False}})
        self.settle(e, 0.2)
        self.assertLess(self.settle(e, 0.2)["levels"]["mic"][0], -100, "0 %: silent")
        e.configure({"mic": {"gate": True, "gate_db": -3}, "desktop": {"on": False}})
        self.settle(e, 0.4)
        self.assertLess(self.settle(e, 0.2)["levels"]["mic"][0], -100, "a hum below the gate stays out")
        e.configure({"mic": {"gate": True, "gate_db": -30}, "desktop": {"on": False}})
        self.assertGreater(self.settle(e, 0.3)["levels"]["mic"][0], -7.0, "above it: through")

    def test_an_encoder_gets_the_sound_from_the_moment_it_asks(self):
        e = self.engine()
        time.sleep(0.3)
        got = {}
        for name in ("first", "second"):
            sock = socket.create_connection(("127.0.0.1", e.port))
            t0 = time.monotonic()
            sock.sendall(f"{t0:.6f}\n".encode())
            got[name] = (sock, t0, bytearray())
        end = time.monotonic() + 1.0
        while time.monotonic() < end:
            for sock, _, data in got.values():
                sock.settimeout(0.05)
                try:
                    data += sock.recv(65536)
                except socket.timeout:
                    pass
        for name, (sock, t0, data) in got.items():
            frames = len(data) / 4
            expected = (time.monotonic() - t0 - 0.1) * RATE
            self.assertAlmostEqual(frames / expected, 1.0, delta=0.15, msg=f"{name}: in step with the clock")
            samples = self.np.frombuffer(bytes(data[:len(data) // 4 * 4]), "<i2")
            self.assertGreater(int(self.np.abs(samples).max()), 10000, "with the microphone and desktop sound")
            sock.close()
        busy = socket.create_connection(("127.0.0.1", e.port))
        busy.sendall(b"not a time\n")
        busy.settimeout(2)
        self.assertEqual(busy.recv(10), b"", "a line that does not say when is closed")


if __name__ == "__main__":
    unittest.main(verbosity=2)
