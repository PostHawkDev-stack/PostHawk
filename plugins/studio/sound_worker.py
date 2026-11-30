"""The Studio's sound mixer: a helper program of its own (in the AI Python, with numpy and soundcard), so that
drawing the picture can never make the stream's sound stutter.

    microphone         (soundcard)   --+
    the AI's voice     (its files)   --+--> each one's volume (the mic's gate) --> master volume --> limiter
    desktop sound      (Windows)     --+                                                |
    a program          (Windows)     --+                         meters <---------------+---> FFmpeg, while live

Every source is recorded on its own thread into a Feed: a little sound is always kept in hand (FEED seconds,
plus the source's own delay), so a late or bunched-up delivery from the sound card never leaves a gap. Sound
cards keep their own time, which drifts from the computer's, so each source is played back a hair faster
or slower (at most 0.2 %, far too little to hear) to keep that amount steady. The mix is made in step with
the computer's clock, the same clock the pictures are timed by, so sound and picture stay together.

Desktop sound and "a program" use Windows' per-program capture (loopback.py): desktop sound leaves PostHawk
itself out whenever the voice plugin hands its sentences over directly ("voice"), so the AI's voice is never
in the stream twice. Where Windows cannot do that, the voice stays in desktop sound and is not added again.

Requests from the Studio plugin (plugins/studio/plugin.py):
    setup    the mixer's settings ("sound" in data/scenes.json), PostHawk's own process number, and whether
             the voice plugin hands its sentences over; answers with the local port the sound is taken from
    set      new settings (a slider moved, a source switched on or off), or the voice plugin changed
    voice    {"play": a WAV file} the AI starts saying a sentence now, or {"stop": true}
    meters   (background) how loud each source is, and how it is doing, 20 times a second, until cancelled
             (the Studio page's meters, and the PNGtuber layers, which light up with their sound)
The encoder (encoder_worker.py, in the Studio's own helper) connects to the port, says from which moment it
wants sound (by this computer's clock), and gets 16-bit stereo at 48000 Hz from then on.
A quick health check, by hand:
    ai_python\\Scripts\\python.exe plugins\\studio\\sound_worker.py --check
"""
import collections
import math
import os
import queue
import socket
import sys
import threading
import time
import warnings
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
for folder in (HERE.parents[1], HERE):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
from posthawk import helper             # noqa: E402
import loopback                         # noqa: E402

np = None                               # numpy, loaded by setup() (only the AI Python has it)

METERS_EVERY = 0.05                     # seconds between meter readings (PNGtuber layers follow them)
RATE = 48000                            # samples a second, two channels
BLOCK = 480                             # the mix is made 10 ms at a time (or more, to catch up)
FEED = 0.06                             # seconds of sound kept in hand for every source
MOST_AHEAD = 0.30                       # more than this beyond it (a long hiccup): the oldest is let go
DRIFT = 0.002                           # the most a source is sped up or slowed down (0.2 %)
DEVICE_BUFFER = RATE // 5               # the sound card's own buffer for each recording: 200 ms
RING = RATE * 2                         # the last 2 seconds of the mix, for an encoder that asks from a moment ago
SOURCES = ("mic", "voice", "desktop", "program")
NAMES = {"mic": "Microphone", "voice": "The AI's voice", "desktop": "Desktop sound", "program": "A program"}


def db(value):
    return round(20 * math.log10(max(float(value), 1e-6)), 1)


def stereo(data):
    """float32 frames x 2 from what a sound card gave (frames x channels, or a flat array for one channel)."""
    a = np.asarray(data, dtype=np.float32)
    if a.ndim == 1:
        a = a[:, None]
    if a.shape[1] == 1:
        a = np.repeat(a, 2, axis=1)
    return np.ascontiguousarray(a[:, :2])


# ---- keeping each source smooth ------------------------------------------------------------------------------
class Feed:
    """What one source recorded, waiting to be mixed. take() starts only once `target` frames are in hand, and
    after that plays them a hair faster or slower to keep about that many: sound cards' clocks drift."""

    def __init__(self, delay=0.0):
        self.lock = threading.Lock()
        self.parts = collections.deque()
        self.have = 0                   # frames waiting
        self.pos = 0.0                  # how far into the first waiting frame playback is (0 to 1)
        self.primed = False
        self.level = 0.0                # frames waiting, smoothed
        self.ratio = 1.0
        self.gaps = 0                   # times it ran dry (each one is a short silence)
        self.dropped = 0                # times it had far too much and let the oldest go
        self.set_delay(delay)

    def set_delay(self, delay):
        self.target = int((FEED + max(0.0, float(delay))) * RATE)

    def put(self, block):
        if block is None or len(block) == 0:
            return
        with self.lock:
            self.parts.append(block)
            self.have += len(block)
            if self.have > self.target + int(MOST_AHEAD * RATE):
                self._drop(self.have - self.target)
                self.pos, self.level = 0.0, float(self.target)
                self.dropped += 1

    def _drop(self, n):
        while n > 0 and self.parts:
            first = self.parts[0]
            if len(first) <= n:
                self.parts.popleft()
                self.have -= len(first)
                n -= len(first)
            else:
                self.parts[0] = first[n:]
                self.have -= n
                n = 0

    def _first(self, n):
        out, got = [], 0
        for part in self.parts:
            out.append(part[:n - got])
            got += len(out[-1])
            if got >= n:
                break
        return out[0] if len(out) == 1 else np.concatenate(out)

    def take(self, n):
        """n frames, or None while there is nothing to play yet (or it just ran dry: silence, then a fresh start)."""
        with self.lock:
            if not self.primed:
                if self.have < self.target:
                    return None
                self.primed, self.level = True, float(self.have)
            self.level += 0.02 * (self.have - self.level)
            self.ratio = 1.0 + min(DRIFT, max(-DRIFT, (self.level - self.target) / (2.0 * RATE)))
            where = self.pos + np.arange(n) * self.ratio
            need = int(where[-1]) + 2
            if self.have < need:
                self.primed = False
                self.gaps += 1
                return None
            x = self._first(need)
            i = where.astype(np.int64)
            f = (where - i).astype(np.float32)[:, None]
            out = x[i] * (1.0 - f) + x[i + 1] * f
            ahead = self.pos + n * self.ratio
            used = int(ahead)
            self.pos = ahead - used
            self._drop(used)
            return out.astype(np.float32, copy=False)


class VoiceFeed:
    """The AI's voice, straight from the voice plugin's sound files. A sentence starts FEED (plus the delay) after
    it was handed over, in step with the other sources, which are kept that far behind the moment."""

    def __init__(self, delay=0.0):
        self.lock = threading.Lock()
        self.clips = collections.deque()
        self.gaps = self.dropped = 0
        self.set_delay(delay)

    def set_delay(self, delay):
        self.lead = int((FEED + max(0.0, float(delay))) * RATE)

    def play(self, sound):
        with self.lock:
            if not self.clips:
                self.clips.append(np.zeros((self.lead, 2), np.float32))
            self.clips.append(sound)

    def stop(self):
        """Cut it short (a donation cut in, Skip, STOP EVERYTHING): fade out over 10 ms, drop the rest."""
        with self.lock:
            if self.clips:
                now = self.clips[0][:BLOCK]
                fade = now * np.linspace(1.0, 0.0, len(now), dtype=np.float32)[:, None]
                self.clips.clear()
                self.clips.append(fade)

    def take(self, n):
        with self.lock:
            if not self.clips:
                return None
            out = np.zeros((n, 2), np.float32)
            got = 0
            while got < n and self.clips:
                clip = self.clips[0]
                use = min(n - got, len(clip))
                out[got:got + use] = clip[:use]
                got += use
                if use == len(clip):
                    self.clips.popleft()
                else:
                    self.clips[0] = clip[use:]
            return out


def lowpass(factor):
    """A smooth filter for making sound `factor` times denser (a windowed sinc: no harsh edges added)."""
    taps = 16 * factor + 1
    cut = 0.45 / factor
    k = np.arange(taps) - (taps - 1) / 2
    h = 2 * cut * np.sinc(2 * cut * k) * np.blackman(taps)
    return (h / h.sum()).astype(np.float32)


def to_rate(x, rate):
    """Sound at `rate` samples a second, made 48000: cleanly for whole factors (Kokoro's 24000), else in a line."""
    rate = int(rate)
    if rate == RATE or len(x) == 0:
        return x.astype(np.float32, copy=False)
    if RATE % rate == 0:
        factor = RATE // rate
        up = np.zeros((len(x) * factor, x.shape[1]), np.float32)
        up[::factor] = x
        h = lowpass(factor) * factor
        return np.stack([np.convolve(up[:, c], h, mode="same") for c in range(x.shape[1])], axis=1).astype(np.float32)
    t = np.arange(int(len(x) * RATE / rate)) * (rate / RATE)
    src = np.arange(len(x))
    return np.stack([np.interp(t, src, x[:, c]) for c in range(x.shape[1])], axis=1).astype(np.float32)


def read_wav(path):
    """A 16-bit WAV file (what the Kokoro voice writes), as float32 stereo at 48000 Hz."""
    with wave.open(str(path), "rb") as w:
        rate, channels, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if width != 2:
        raise ValueError(f"only 16-bit WAV files can be mixed in (this one has {8 * width}-bit samples)")
    x = (np.frombuffer(raw, "<i2").astype(np.float32) / 32768.0).reshape(-1, channels)
    return to_rate(stereo(x), rate)


# ---- shaping the sound -----------------------------------------------------------------------------------
class Gate:
    """The microphone's noise gate: silent while it only hears the room, open as soon as you speak, and kept
    open for 0.2 s after you stop, so the ends of words are not cut."""
    HOLD = int(0.2 * RATE)

    def __init__(self, threshold_db=-45):
        self.threshold = float(threshold_db)
        self.gain, self.frames, self.open_until = 1.0, 0, 0

    def apply(self, block):
        n = len(block)
        rms = float(np.sqrt(np.mean(np.square(block, dtype=np.float64)))) if n else 0.0
        self.frames += n
        if db(rms) >= self.threshold:
            self.open_until = self.frames + self.HOLD
        want = 1.0 if self.frames <= self.open_until else 0.0
        ramp = np.linspace(self.gain, want, n, dtype=np.float32)[:, None]
        self.gain = want
        return block * ramp


class Limiter:
    """Keeps the mix from ever clipping: a quick turn-down when it would go over -0.5 dB, and a slow recovery
    (10 dB a second), instead of the crackle of cut-off peaks."""
    CEILING = 0.944
    RECOVERY_DB = 10.0

    def __init__(self):
        self.gain = 1.0

    def apply(self, block):
        n = len(block)
        if n == 0:
            return block
        peak = float(np.abs(block).max())
        recovered = min(1.0, self.gain * 10 ** (self.RECOVERY_DB * n / RATE / 20))
        want = min(recovered, self.CEILING / peak) if peak > 0 else recovered
        if want < self.gain:                                # turn down within 1 ms, then hold
            g = np.full(n, want, np.float32)
            k = min(n, 48)
            g[:k] = np.linspace(self.gain, want, k, dtype=np.float32)
        else:
            g = np.linspace(self.gain, want, n, dtype=np.float32)
        self.gain = want
        out = block * g[:, None]
        np.clip(out, -1.0, 1.0, out=out)
        return out


class Meter:
    """How loud something was since the last look: (peak, average), in dB below the loudest possible."""

    def __init__(self):
        self.lock = threading.Lock()
        self.peak = self.squares = 0.0
        self.count = 0

    def add(self, block):
        if block is None or len(block) == 0:
            return
        with self.lock:
            self.peak = max(self.peak, float(np.abs(block).max()))
            self.squares += float(np.sum(np.square(block, dtype=np.float64)))
            self.count += block.size

    def read(self):
        with self.lock:
            peak, rms = self.peak, (math.sqrt(self.squares / self.count) if self.count else 0.0)
            self.peak = self.squares = 0.0
            self.count = 0
        return [db(peak), db(rms)]


# ---- recording --------------------------------------------------------------------------------------------
class Channel:
    """One source in the mix: how it is recorded (its key), its feed, its volume, and how it is doing."""

    def __init__(self, sid, key, feed):
        self.id, self.key, self.feed = sid, key, feed
        self.volume = 1.0
        self.gate = None
        self.meter = Meter()
        self.note = ""                  # what it is recording, in plain words
        self.problem = ""
        self.stop = threading.Event()
        self.thread = None

    def take(self, n):
        return self.feed.take(n)

    def close(self):
        self.stop.set()


def run_device(engine, ch, kind, name):
    """A microphone (kind "mic") or what the speakers play ("loopback"), with the soundcard package."""
    warnings.simplefilter("ignore")                     # soundcard warns about every small gap
    sc = engine.sc
    while not ch.stop.is_set():
        try:
            if kind == "mic":
                device = _microphone(sc, name)
                ch.note = device.name
            else:
                speaker = sc.default_speaker()
                device = sc.get_microphone(id=str(speaker.name), include_loopback=True)
                ch.note = f"everything {speaker.name} plays"
            for channels in (2, None):                  # stereo, or else what it has (a mono microphone)
                try:
                    recorder = device.recorder(samplerate=RATE, channels=channels, blocksize=DEVICE_BUFFER)
                    recorder.__enter__()
                    break
                except Exception:
                    if channels is None:
                        raise
            try:
                ch.problem = ""
                while not ch.stop.is_set():
                    try:
                        data = recorder.record(numframes=None)      # whatever the sound card has: about 10 ms
                    except TypeError:                               # an older soundcard: a set amount
                        data = recorder.record(numframes=BLOCK)
                    ch.feed.put(stereo(data))
            finally:
                recorder.__exit__(None, None, None)
        except Exception as e:
            ch.problem = f"it stopped ({type(e).__name__}: {e}); trying again"
            ch.stop.wait(2)


def _microphone(sc, name):
    if name:
        for mic in sc.all_microphones():
            if name.lower() in str(mic.name).lower():
                return mic
        known = ", ".join(str(m.name) for m in sc.all_microphones()) or "none"
        raise LookupError(f"no microphone has \"{name}\" in its name (found: {known})")
    mic = sc.default_microphone()
    if mic is None:
        raise LookupError("Windows has no default microphone")
    return mic


def run_program(engine, ch, include, target):
    """One program's sound (include=True, target: its file name), or everything but PostHawk's own
    (include=False, target: PostHawk's process number), with Windows' per-program capture."""
    lb = engine.loopback
    try:
        lb.com_ready()
    except lb.LoopbackError as e:
        ch.problem = str(e)
        return
    while not ch.stop.is_set():
        pid = lb.find_process(target) if include else int(target)
        if pid is None:
            ch.note, ch.problem = f"waiting for {target} to start", ""
            ch.stop.wait(3)
            continue
        if include and pid == engine.core_pid:          # PostHawk itself: its voice would be in the stream twice
            ch.note, ch.problem = "", "that is PostHawk itself: the AI's voice has its own slider, so choose another"
            ch.stop.wait(3)
            continue
        try:
            capture = lb.Capture(pid, include)
        except lb.LoopbackError as e:
            if not include:                             # this Windows cannot leave PostHawk out: plan again without
                engine.no_exclusion(str(e))
                return
            ch.problem = f"{e}; trying again"
            ch.stop.wait(3)
            continue
        ch.note, ch.problem = (f"{target}" if include else "everything you hear, without PostHawk's own voice"), ""
        last = checked = time.monotonic()
        try:
            while not ch.stop.is_set():
                raw = capture.read(0.02)
                now = time.monotonic()
                if raw:
                    ch.feed.put(np.frombuffer(raw, "<i2").reshape(-1, 2).astype(np.float32) / 32768.0)
                    last = now
                elif now - last > 0.05:                 # nothing playing: Windows sends nothing, so time goes on in silence
                    ch.feed.put(np.zeros((int((now - last) * RATE), 2), np.float32))
                    last = now
                if include and now - checked > 3:
                    checked = now
                    if lb.find_process(target) != pid:  # the program closed (or restarted): find it again
                        break
        except lb.LoopbackError as e:
            ch.problem = f"{e}; trying again"
            ch.stop.wait(1)
        finally:
            capture.close()


# ---- the mixer ----------------------------------------------------------------------------------------------
class Listener:
    """An encoder taking the mix from frame `start` on, through a socket, on a thread of its own (so a slow
    reader never holds up the mixing)."""

    def __init__(self, sock, start):
        self.sock, self.start = sock, start
        self.queue = queue.Queue()
        self.alive = True
        threading.Thread(target=self._send, name="sound-out", daemon=True).start()

    def push(self, at, data):
        frames = len(data) // 4
        if at + frames <= self.start or not self.alive:
            return
        if at < self.start:
            data = data[(self.start - at) * 4:]
        if self.queue.qsize() > 500:                    # five seconds behind: it is not reading any more
            self.alive = False
            return
        self.queue.put(data)

    def _send(self):
        try:
            while self.alive:
                data = self.queue.get()
                if data is None:
                    break
                self.sock.sendall(data)
        except OSError:
            pass
        self.alive = False
        try:
            self.sock.close()
        except OSError:
            pass

    def close(self):
        self.alive = False
        self.queue.put(None)


class Engine:
    def __init__(self, sc, core_pid, lb=loopback):
        self.sc, self.core_pid, self.loopback = sc, int(core_pid or 0), lb
        self.lock = threading.RLock()
        self.channels = {}
        self.sound, self.voice_direct = {}, False
        self.master, self.limiter, self.master_meter = 1.0, Limiter(), Meter()
        self.exclusion_problem = ""                     # set when Windows cannot leave PostHawk out of desktop sound
        self.notes = {}
        self.replan = threading.Event()
        self.running = True
        self.t_start = time.monotonic()
        self.made = 0
        self.ring = collections.deque()
        self.listeners = []
        self.out_lock = threading.Lock()
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(4)
        self.port = self.server.getsockname()[1]
        for target, name in ((self._mixing, "mixing"), (self._accepting, "sound-port"), (self._minding, "sound-plans")):
            threading.Thread(target=target, name=name, daemon=True).start()

    # ---- what to record ------------------------------------------------------------------------------
    def configure(self, sound=None, voice_direct=None):
        with self.lock:
            if sound is not None:
                self.sound = sound if isinstance(sound, dict) else {}
            if voice_direct is not None:
                self.voice_direct = bool(voice_direct)
            plans, self.notes = self._plan()
            for sid in list(self.channels):
                if sid not in plans or plans[sid] != self.channels[sid].key:
                    self.channels.pop(sid).close()
            for sid, key in plans.items():
                if sid not in self.channels:
                    self.channels[sid] = self._open(sid, key)
            for sid, ch in self.channels.items():
                part = self._part(sid)
                ch.volume = _volume(part)
                ch.feed.set_delay(_number(part.get("delay_ms"), 0, 0, 1000) / 1000.0)
                if sid == "mic" and part.get("gate"):
                    threshold = _number(part.get("gate_db"), -45, -90, 0)
                    if ch.gate is None or ch.gate.threshold != threshold:
                        ch.gate = Gate(threshold)
                elif sid == "mic":
                    ch.gate = None
            self.master = _volume(self._part("master"))

    def _part(self, sid):
        part = self.sound.get(sid)
        return part if isinstance(part, dict) else {}

    def _plan(self):
        """{source: how to record it} for the sources to mix, and {source: why not} for the others."""
        on = {sid: bool(self._part(sid).get("on", sid != "program")) for sid in SOURCES}
        plans, notes = {}, {}
        lb_ok = self.loopback.available()
        leave_out = self.voice_direct and lb_ok and self.core_pid > 0 and not self.exclusion_problem
        if on["mic"]:
            if self.sc is None:
                notes["mic"] = "the soundcard package is missing in the AI Python"
            else:
                plans["mic"] = ("mic", str(self._part("mic").get("device") or "").strip())
        if not self.voice_direct:
            notes["voice"] = ("in desktop sound (the voice in use plays it itself)" if on["desktop"] else
                              "not in the stream: the voice in use plays it itself, so switch desktop sound on")
        elif on["desktop"] and not leave_out:
            notes["voice"] = ("in desktop sound: this Windows cannot leave PostHawk out of it"
                              + (f" ({self.exclusion_problem})" if self.exclusion_problem else ""))
        elif on["voice"]:
            plans["voice"] = ("voice",)
        if on["desktop"]:
            if leave_out:
                plans["desktop"] = ("exclude", self.core_pid)
            elif self.sc is None:
                notes["desktop"] = "the soundcard package is missing in the AI Python"
            else:
                plans["desktop"] = ("loopback",)
        if on["program"]:
            exe = str(self._part("program").get("exe") or "").strip()
            if on["desktop"]:
                notes["program"] = "desktop sound already has it: switch desktop sound off to use this one"
            elif not exe:
                notes["program"] = "choose a program first"
            elif not lb_ok:
                notes["program"] = "per-program sound works on Windows only"
            else:
                plans["program"] = ("include", exe)
        for sid in SOURCES:
            if not on[sid] and sid not in notes:
                notes[sid] = "off"
        return plans, notes

    def _open(self, sid, key):
        delay = _number(self._part(sid).get("delay_ms"), 0, 0, 1000) / 1000.0
        ch = Channel(sid, key, VoiceFeed(delay) if key[0] == "voice" else Feed(delay))
        how = key[0]
        if how == "voice":
            ch.note = "straight from the voice"
            return ch
        if how in ("mic", "loopback"):
            args = (self, ch, "mic" if how == "mic" else "loopback", key[1] if how == "mic" else "")
            target = run_device
        else:
            args = (self, ch, how == "include", key[1])
            target = run_program
        ch.thread = threading.Thread(target=target, args=args, name=f"sound-{sid}", daemon=True)
        ch.thread.start()
        return ch

    def no_exclusion(self, why):
        """Windows cannot leave PostHawk out of desktop sound: plan again, with the voice inside desktop sound."""
        self.exclusion_problem = why
        self.replan.set()

    def _minding(self):
        while self.running:
            if self.replan.wait(0.5):
                self.replan.clear()
                self.configure()

    # ---- the AI's voice ------------------------------------------------------------------------------
    def voice(self, msg):
        ch = self.channels.get("voice")
        if msg.get("stop"):
            if ch is not None:
                ch.feed.stop()
            return {"playing": False}
        path = str(msg.get("play") or "")
        if ch is None or not path:
            return {"playing": False}
        try:
            ch.feed.play(read_wav(path))
            ch.problem = ""
        except (OSError, ValueError, EOFError, wave.Error) as e:
            ch.problem = f"a sentence could not be read ({type(e).__name__}: {e})"
            return {"playing": False}
        return {"playing": True}

    # ---- mixing, in step with the clock ---------------------------------------------------------------
    def _mixing(self):
        while self.running:
            due = int((time.monotonic() - self.t_start) * RATE)
            n = due - self.made
            if n < BLOCK:
                time.sleep(0.003)
                continue
            n = min(n, RATE // 10)
            data = self.mix(n)
            self._out(self.made, (data * 32767.0).astype("<i2").tobytes())
            self.made += n

    def mix(self, n):
        out = np.zeros((n, 2), np.float32)
        with self.lock:
            channels, master = list(self.channels.values()), self.master
        for ch in channels:
            part = ch.take(n)
            if part is None:
                continue
            part = part * ch.volume
            if ch.gate is not None:
                part = ch.gate.apply(part)
            ch.meter.add(part)
            out += part
        out = self.limiter.apply(out * master)
        self.master_meter.add(out)
        return out

    def _out(self, at, data):
        with self.out_lock:
            self.ring.append((at, data))
            while self.ring and self.ring[0][0] < at - RING:
                self.ring.popleft()
            for listener in self.listeners:
                listener.push(at, data)
            self.listeners = [x for x in self.listeners if x.alive]

    def _accepting(self):
        while self.running:
            try:
                sock, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._welcome, args=(sock,), name="sound-welcome", daemon=True).start()

    def _welcome(self, sock):
        """An encoder: it says from which moment (this computer's clock) it wants the sound."""
        try:
            sock.settimeout(3)
            line = b""
            while not line.endswith(b"\n") and len(line) < 64:
                part = sock.recv(64 - len(line))
                if not part:
                    raise OSError("closed")
                line += part
            t0 = float(line.decode("ascii").strip())
            sock.settimeout(None)
        except (OSError, ValueError):
            try:
                sock.close()
            except OSError:
                pass
            return
        start = max(0, int(round((t0 - self.t_start) * RATE)))
        listener = Listener(sock, start)
        with self.out_lock:
            if self.ring and start < self.ring[0][0]:
                listener.start = self.ring[0][0]        # asked from too long ago: from the oldest kept
            for at, data in self.ring:
                listener.push(at, data)
            self.listeners.append(listener)

    # ---- how it is doing ------------------------------------------------------------------------------
    def meters(self):
        with self.lock:
            channels, notes = dict(self.channels), dict(self.notes)
        levels, words = {}, {}
        for sid in SOURCES:
            ch = channels.get(sid)
            if ch is None:
                levels[sid] = None
                words[sid] = notes.get(sid, "")
            else:
                levels[sid] = ch.meter.read()
                words[sid] = ch.problem or ch.note
        return {"levels": levels, "notes": words, "master": self.master_meter.read(),
                "gaps": {sid: ch.feed.gaps for sid, ch in channels.items()}}

    def stop(self):
        self.running = False
        with self.lock:
            for ch in self.channels.values():
                ch.close()
            self.channels = {}
        with self.out_lock:
            for listener in self.listeners:
                listener.close()
            self.listeners = []
        try:
            self.server.close()
        except OSError:
            pass


def _number(value, start, low, high):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return start
    return start if number != number else min(max(number, low), high)


def _volume(part):
    """A source's volume: 0 to 200 % in the mixer, as a multiplier (100 % = as it comes)."""
    return _number(part.get("volume"), 100, 0, 200) / 100.0


# ---- requests ---------------------------------------------------------------------------------------------
state = {"engine": None}


def setup(config):
    global np
    helper.note("Loading numpy and soundcard...")
    try:
        import numpy
    except ImportError:
        raise helper.HelperError("The AI Python is missing numpy. docs/ASSEMBLY_GUIDE.md, \"The Studio\", has the "
                                 "one command that adds what the Studio needs.")
    np = numpy
    try:
        import soundcard
    except Exception as e:                              # not installed, or no sound devices at all
        soundcard = None
        helper.note(f"soundcard could not be loaded ({type(e).__name__}): no microphone or plain desktop sound.")
    engine = state["engine"] = Engine(soundcard, config.get("core_pid") or 0)
    engine.configure(config.get("sound") or {}, bool(config.get("voice_direct")))
    return {"port": engine.port, "per_program": loopback.available(), "soundcard": soundcard is not None}


def set_(msg, send, cancelled):
    state["engine"].configure(msg.get("sound"), msg.get("voice_direct"))
    return {}


def voice(msg, send, cancelled):
    return state["engine"].voice(msg)


@helper.background
def meters(msg, send, cancelled):
    engine = state["engine"]
    while not cancelled():
        time.sleep(METERS_EVERY)
        send(engine.meters())
    return {}


def check():
    info = {"ok": True, "python": sys.version.split()[0]}
    try:
        import numpy                                    # noqa: F401
        info["numpy"] = True
    except ImportError:
        info["ok"], info["numpy"] = False, False
    try:
        import soundcard
        info["soundcard"] = True
        info["microphone"] = str(soundcard.default_microphone().name)
        info["speakers"] = str(soundcard.default_speaker().name)
    except Exception as e:
        info["soundcard"] = f"missing or no devices ({type(e).__name__})"
    if loopback.available():
        try:
            loopback.com_ready()
            capture = loopback.Capture(os.getpid(), include=False)
            got = b""
            end = time.monotonic() + 0.5
            while time.monotonic() < end:
                got += capture.read(0.05)
            capture.close()
            info["per_program"] = f"works ({len(got) // 4} frames in half a second)"
        except Exception as e:
            info["per_program"] = f"not available ({e})"
    else:
        info["per_program"] = "Windows only"
    return info


if __name__ == "__main__":
    helper.serve(setup, {"set": set_, "voice": voice, "meters": meters}, check=check)
