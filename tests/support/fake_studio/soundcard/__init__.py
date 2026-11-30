"""A stand-in for the soundcard package (bastibe/SoundCard), with the parts the Studio uses:
default_microphone(), all_microphones(include_loopback), default_speaker(), get_microphone(id, include_loopback)
and a device's recorder(samplerate, channels, blocksize) whose record(numframes) gives float32 frames x channels.
The pretend microphone hums 440 Hz; the pretend speakers' loopback (desktop sound) plays 880 Hz, quieter.
Like a real device, record() returns in real time. Standard library only (the Studio turns the rows into
a numpy array itself)."""
import math
import time


class _Recorder:
    def __init__(self, device, samplerate, channels, blocksize):
        self.device, self.rate, self.channels = device, int(samplerate), int(channels or 2)
        self.done = 0
        self.start = None

    def __enter__(self):
        self.start = time.monotonic()
        return self

    def __exit__(self, *exc):
        return False

    def record(self, numframes=None):
        n = int(numframes or 480)
        due = self.start + (self.done + n) / self.rate
        wait = due - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        rows = []
        for i in range(self.done, self.done + n):
            v = self.device.loudness * math.sin(2 * math.pi * self.device.pitch * i / self.rate)
            rows.append([v] * self.channels)
        self.done += n
        return rows


class _Microphone:
    def __init__(self, name, pitch, loudness, isloopback=False):
        self.name, self.pitch, self.loudness, self.isloopback = name, pitch, loudness, isloopback
        self.id = name

    def recorder(self, samplerate, channels=None, blocksize=None, exclusive_mode=False):
        return _Recorder(self, samplerate, channels, blocksize)


class _Speaker:
    name = "Pretend speakers"
    id = "Pretend speakers"


_MIC = _Microphone("Pretend microphone (USB)", 440, 0.5)
_LOOP = _Microphone("Pretend speakers", 880, 0.25, isloopback=True)


def default_microphone():
    return _MIC


def default_speaker():
    return _Speaker()


def all_microphones(include_loopback=False, exclude_monitors=True):
    return [_MIC, _LOOP] if include_loopback else [_MIC]


def get_microphone(id, include_loopback=False, exclude_monitors=True):
    for mic in all_microphones(include_loopback):
        if str(id).lower() in mic.name.lower():
            return mic
    raise IndexError(f"no microphone with id {id}")
