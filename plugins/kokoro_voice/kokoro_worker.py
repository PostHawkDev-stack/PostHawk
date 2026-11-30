"""The voice's helper program: turns sentences into WAV sound files with Kokoro (kokoro-onnx).

PostHawk starts this in the AI Python (see plugin.py next to this file, and posthawk/helper.py).
It never uses the internet: PostHawk's guard is on, and the model is read from files.
Besides the sound, it measures how loud each moment is, so the avatar's mouth can follow the voice.

A quick health check, by hand (shows whether kokoro-onnx loads):
    ai_python\\Scripts\\python.exe plugins\\kokoro_voice\\kokoro_worker.py --check
"""
import array
import itertools
import math
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from posthawk import helper                     # noqa: E402

FRAME_SECONDS = 0.024                           # one mouth value per 24 milliseconds of sound
WARM_UP = "Hello."                              # said silently while loading (see Voice.setup)


def parse_blend(spec):
    """'af_nicole:0.7+jf_tebukuro:0.3' -> [('af_nicole', 0.7), ('jf_tebukuro', 0.3)], shares adding up to 1.
    Names are separated by + , or spaces. A name without a share counts 1, so 'af_nicole bf_emma' is half each."""
    parts = []
    for tok in str(spec).replace(",", " ").replace("+", " ").split():
        name, _, share = tok.partition(":")
        try:
            weight = float(share) if share else 1.0
        except ValueError:
            raise helper.HelperError(f"The voice setting has a share that is not a number: {tok!r}.")
        if weight < 0 or not name:
            raise helper.HelperError(f"The voice setting has a mistake here: {tok!r}.")
        parts.append((name, weight))
    total = sum(w for _, w in parts)
    if not parts or total <= 0:
        raise helper.HelperError("The voice setting is empty. Type a voice name, for example af_heart.")
    return [(n, w / total) for n, w in parts]


def to_floats(samples):
    """Kokoro's sound (a numpy array, or any list of numbers) as plain 32-bit numbers from -1 to 1."""
    if hasattr(samples, "astype"):
        flat = samples.astype("float32").reshape(-1)
        out = array.array("f")
        out.frombytes(flat.tobytes())
        return out
    return array.array("f", samples)


def pcm16(floats, volume=1.0):
    """The sound as 16-bit samples for a WAV file, at `volume` (0 to 1), clipped so it never crackles."""
    v = min(max(float(volume), 0.0), 1.0)
    out = array.array("h", [int(32767 * (1.0 if x > 1.0 else -1.0 if x < -1.0 else x)) for x in (s * v for s in floats)])
    if sys.byteorder == "big":
        out.byteswap()                          # WAV files are little-endian
    return out.tobytes()


def loudness(floats, rate, frame=FRAME_SECONDS, span_db=22.0, floor_db=-52.0):
    """How wide the mouth should be: one number (0 closed to 1 wide open) per `frame` seconds of sound.
    The loud parts of the sentence open it fully, parts `span_db` quieter or more close it, and near-silence
    (below `floor_db`, a breath or a pause) is closed."""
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
    ref = _percentile(voiced, 0.92)
    levels = []
    for d in dbs:
        if d <= floor_db:
            levels.append(0.0)
            continue
        x = (d - (ref - span_db)) / span_db
        levels.append(round(min(max(x, 0.0), 1.0) ** 0.9, 3))
    return levels


def _percentile(ordered, q):
    k = (len(ordered) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def load_kokoro():
    try:
        from kokoro_onnx import Kokoro
    except Exception as e:
        raise helper.HelperError(f"kokoro-onnx could not be loaded in the AI Python ({type(e).__name__}: {e}). "
                                 "docs/ASSEMBLY_GUIDE.md shows how to install it.")
    return Kokoro


class Voice:
    kokoro = None

    def setup(self, config):
        helper.note("Loading kokoro-onnx...")
        Kokoro = load_kokoro()
        helper.note("Loading the Kokoro voice model...")
        try:
            self.kokoro = Kokoro(config["model"], config["voices"])
        except Exception as e:
            raise helper.HelperError(f"The Kokoro model could not be loaded ({type(e).__name__}: {e}). The model "
                                     "files may be damaged or unfinished: copy them again.")
        try:
            self.names = sorted(self.kokoro.get_voices())
        except Exception:
            self.names = []
        spec = str(config.get("voice") or "").strip() or "af_heart"
        self.style = self.blend(spec)
        helper.note("Saying a silent test word...")
        try:                                    # the first sentence is the slowest: get it over with now
            self.kokoro.create(WARM_UP, voice=self.style, speed=1.0, lang=str(config.get("lang", "en-us")))
        except Exception as e:
            raise helper.HelperError(f"The Kokoro voice loaded, but could not speak a test word "
                                     f"({type(e).__name__}: {e}).")
        self.out = Path(config["out_dir"])
        self.out.mkdir(parents=True, exist_ok=True)
        self.numbers = itertools.count(1)
        return {"voice": spec, "voices": len(self.names)}

    def blend(self, spec):
        parts = parse_blend(spec)
        unknown = [n for n, _ in parts if self.names and n not in self.names]
        if unknown:
            raise helper.HelperError(f"The voice {unknown[0]!r} is not in the voices file. "
                                     f"The voices are: {', '.join(self.names)}.")
        if len(parts) == 1:
            return parts[0][0]                  # one plain name: Kokoro looks it up itself
        mix = None
        for name, share in parts:
            style = self.kokoro.get_voice_style(name) * share
            mix = style if mix is None else mix + style
        return mix.astype("float32") if hasattr(mix, "astype") else mix

    def say(self, msg, send, cancelled):
        text = str(msg.get("text", "")).replace("’", "'").replace("‘", "'")
        if not text.strip() or cancelled():
            return {"wav": "", "seconds": 0, "frame": FRAME_SECONDS, "levels": []}
        samples, rate = self.kokoro.create(text, voice=self.style, speed=float(msg.get("speed", 1.0)),
                                           lang=str(msg.get("lang", "en-us")))
        floats, rate = to_floats(samples), int(rate)
        path = self.out / f"{next(self.numbers)}.wav"
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(pcm16(floats, msg.get("volume", 1.0)))
        return {"wav": str(path), "seconds": len(floats) / rate if rate else 0.0, "frame": FRAME_SECONDS,
                "levels": loudness(floats, rate)}


def check():
    info = {"python": sys.version.split()[0]}
    try:
        load_kokoro()
    except helper.HelperError as e:
        return dict(info, ok=False, error=str(e))
    try:
        from importlib.metadata import version
        info["version"] = version("kokoro-onnx")
    except Exception:
        info["version"] = "unknown"
    return dict(info, ok=True)


if __name__ == "__main__":
    voice = Voice()
    helper.serve(voice.setup, {"say": voice.say}, check=check)
