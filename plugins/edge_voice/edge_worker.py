"""The Edge voice's helper program: gets each sentence spoken by Microsoft's online voices (edge-tts),
then turns the sound into a WAV file with FFmpeg and measures how loud each moment is (for the mouth).

PostHawk starts this in the AI Python (see plugin.py next to this file, and posthawk/helper.py).
PostHawk's guard is on in here and the outer wall blocks this Python from the internet, so edge-tts is
given PostHawk's door as its proxy (posthawk/door.py): its one connection goes through the funnel, to the
one address in plugin.json, and is logged in logs/network.log. Loading needs no internet.

A quick health check, by hand (shows whether edge-tts loads; it does not go online):
    ai_python\\Scripts\\python.exe plugins\\edge_voice\\edge_worker.py --check
"""
import array
import asyncio
import itertools
import math
import re
import subprocess
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from posthawk import helper                     # noqa: E402

FRAME_SECONDS = 0.024                           # one mouth value per 24 milliseconds of sound
RATE = 24000                                    # Microsoft's voices are 24,000 samples a second
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
TIMEOUTS = {"connect_timeout": 10, "receive_timeout": 30}


def rate_text(speed):
    """1.0 -> '+0%', 1.25 -> '+25%', 0.8 -> '-20%' (how edge-tts is told the speed)."""
    pct = int(round((min(max(float(speed), 0.5), 2.0) - 1.0) * 100))
    return f"{pct:+d}%"


def pitch_text(pitch):
    return f"{int(round(min(max(float(pitch), -50), 50))):+d}Hz"


def plain_words(text):
    """The sentence with only letters, numbers and simple punctuation (a retry when the service
    sent no sound back, which some symbols and emoji cause)."""
    words = re.sub(r"[^\w\s.,!?'-]", " ", str(text))
    return re.sub(r"\s+", " ", words).strip()


def pcm16(floats, volume=1.0):
    """The sound as 16-bit samples for a WAV file, at `volume` (0 to 1), clipped so it never crackles."""
    v = min(max(float(volume), 0.0), 1.0)
    out = array.array("h", [int(32767 * (1.0 if x > 1.0 else -1.0 if x < -1.0 else x)) for x in (s * v for s in floats)])
    if sys.byteorder == "big":
        out.byteswap()                          # WAV files are little-endian
    return out.tobytes()


def loudness(floats, rate, frame=FRAME_SECONDS, span_db=22.0, floor_db=-52.0):
    """How wide the mouth should be: one number (0 closed to 1 wide open) per `frame` seconds of sound
    (the same measure as the Kokoro voice's)."""
    n = max(1, int(round(rate * frame)))
    count = len(floats) // n
    if count == 0:
        return []
    dbs = []
    for i in range(count):
        part = floats[i * n:(i + 1) * n]
        dbs.append(10.0 * math.log10(sum(x * x for x in part) / n + 1e-12))
    voiced = sorted(d for d in dbs if d > floor_db)
    if not voiced:
        return [0.0] * count
    k = (len(voiced) - 1) * 0.92
    lo, hi = math.floor(k), math.ceil(k)
    ref = voiced[lo] + (voiced[hi] - voiced[lo]) * (k - lo)
    levels = []
    for d in dbs:
        x = 0.0 if d <= floor_db else min(max((d - (ref - span_db)) / span_db, 0.0), 1.0) ** 0.9
        levels.append(round(x, 3))
    return levels


def load_edge_tts():
    try:
        import edge_tts
    except Exception as e:
        raise helper.HelperError(f"edge-tts could not be loaded in the AI Python ({type(e).__name__}: {e}). "
                                 "docs/ASSEMBLY_GUIDE.md shows how to install it.")
    return edge_tts


class Voice:
    def setup(self, config):
        helper.note("Loading edge-tts...")
        self.edge = load_edge_tts()
        self.door = str(config.get("door") or "")
        self.ffmpeg = str(config.get("ffmpeg") or "")
        self.voice = str(config.get("voice") or "").strip() or "en-IE-EmilyNeural"
        if not self.door:
            raise helper.HelperError("PostHawk did not give the voice its way through the funnel.")
        helper.note("Checking FFmpeg...")
        try:
            subprocess.run([self.ffmpeg, "-hide_banner", "-version"], capture_output=True, timeout=20,
                           creationflags=NO_WINDOW, check=True)
        except (OSError, subprocess.SubprocessError) as e:
            raise helper.HelperError(f"FFmpeg could not be started ({type(e).__name__}: {e}). Check the FFmpeg "
                                     "setting: the same FFmpeg as the Studio's.")
        self.out = Path(config["out_dir"])
        self.out.mkdir(parents=True, exist_ok=True)
        self.numbers = itertools.count(1)
        try:
            from importlib.metadata import version
            made_by = version("edge-tts")
        except Exception:
            made_by = "unknown"
        return {"voice": self.voice, "version": made_by}

    async def _fetch(self, text, msg):
        talk = self.edge.Communicate(text, self.voice, rate=rate_text(msg.get("speed", 1.0)),
                                     pitch=pitch_text(msg.get("pitch", 0)), proxy=self.door, **TIMEOUTS)
        sound = bytearray()
        async for chunk in talk.stream():
            if chunk.get("type") == "audio":
                sound += chunk.get("data") or b""
        return bytes(sound)

    def fetch(self, text, msg):
        """Microsoft's sound for the sentence (MP3 bytes), with one retry in plain words if none came back."""
        no_audio = getattr(getattr(self.edge, "exceptions", None), "NoAudioReceived", ())
        try:
            return asyncio.run(self._fetch(text, msg))
        except no_audio:
            simpler = plain_words(text)
            if not simpler or simpler == text:
                print(f"No sound back from Microsoft for: {text!r}", file=sys.stderr, flush=True)
                return b""
            try:
                return asyncio.run(self._fetch(simpler, msg))
            except no_audio:
                print(f"No sound back from Microsoft for: {text!r}, nor in plain words: {simpler!r}",
                      file=sys.stderr, flush=True)
                return b""

    def decode(self, mp3):
        """MP3 bytes -> plain numbers from -1 to 1, one channel at 24,000 a second, by FFmpeg."""
        done = subprocess.run([self.ffmpeg, "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
                               "-f", "s16le", "-ac", "1", "-ar", str(RATE), "pipe:1"],
                              input=mp3, capture_output=True, timeout=60, creationflags=NO_WINDOW)
        if done.returncode != 0:
            raise helper.HelperError("FFmpeg could not read the sound from Microsoft: "
                                     + done.stderr.decode("utf-8", "replace").strip()[-300:])
        samples = array.array("h")
        samples.frombytes(done.stdout[:len(done.stdout) // 2 * 2])
        if sys.byteorder == "big":
            samples.byteswap()
        return [s / 32768.0 for s in samples]

    def say(self, msg, send, cancelled):
        text = str(msg.get("text", "")).replace("’", "'").replace("‘", "'").strip()
        empty = {"wav": "", "seconds": 0, "frame": FRAME_SECONDS, "levels": []}
        if not text or cancelled():
            return empty
        try:
            mp3 = self.fetch(text, msg)
        except Exception as e:                  # refused by the funnel, the service down, no internet...
            return dict(empty, problem=f"{type(e).__name__}: {e}")
        if not mp3 or cancelled():
            return dict(empty, problem="" if cancelled() else "Microsoft sent no sound back for this sentence.")
        floats = self.decode(mp3)
        path = self.out / f"{next(self.numbers)}.wav"
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(pcm16(floats, msg.get("volume", 1.0)))
        return {"wav": str(path), "seconds": len(floats) / RATE, "frame": FRAME_SECONDS,
                "levels": loudness(floats, RATE)}


def check():
    info = {"python": sys.version.split()[0]}
    try:
        load_edge_tts()
    except helper.HelperError as e:
        return dict(info, ok=False, error=str(e))
    try:
        from importlib.metadata import version
        info["version"] = version("edge-tts")
    except Exception:
        info["version"] = "unknown"
    return dict(info, ok=True)


if __name__ == "__main__":
    voice = Voice()
    helper.serve(voice.setup, {"say": voice.say}, check=check)
