"""The Piper voice's helper program: turns sentences into WAV sound files with Piper (the piper-tts package).

PostHawk starts this in the AI Python (see plugin.py next to this file, and posthawk/helper.py).
It never uses the internet: PostHawk's guard is on, and the voice is read from its two files
(the .onnx model and its .onnx.json settings). It runs on the processor.
Besides the sound, it measures how loud each moment is, so the avatar's mouth can follow the voice.

piper-tts is GPL-3.0 and is not part of PostHawk: you install it yourself into the AI Python
(docs/ASSEMBLY_GUIDE.md, "The Piper voice"). This file only calls it.

A quick health check, by hand (shows whether piper-tts loads):
    ai_python\\Scripts\\python.exe plugins\\piper_voice\\piper_worker.py --check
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
WARM_UP = "Hello."                              # said silently while loading: the first sentence is the slowest
NOISE, NOISE_W = 0.667, 0.8                     # Piper's own amounts, for a voice whose settings do not say
# Some languages need one of Piper's extras (its setup.py): the package missing -> the extra to install.
EXTRAS = {"pyopenjtalk": ("ja", "Japanese"), "g2pW": ("zh", "Chinese"), "sentence_stream": ("zh", "Chinese"),
          "unicode_rbnf": ("zh", "Chinese"), "transformers": ("zh", "Chinese"), "tltk": ("th", "Thai")}


def missing_extra(e):
    """Plain words for a voice whose language needs one of Piper's extras, or None."""
    name = (getattr(e, "name", "") or "").split(".")[0]
    if not isinstance(e, ImportError) or name not in EXTRAS:
        return None
    extra, language = EXTRAS[name]
    return (f"This voice is {language}, and Piper needs its {language} extra for it ({name} is missing). Close "
            f"PostHawk and run in the PostHawk folder: ai_python\\Scripts\\python -m pip install \"piper-tts[{extra}]\" "
            "(docs/ASSEMBLY_GUIDE.md, \"The Piper voice\").")


def loudness(samples, rate, frame=FRAME_SECONDS, span_db=22.0, floor_db=-52.0):
    """How wide the mouth should be: one number (0 closed to 1 wide open) per `frame` seconds of 16-bit sound
    (the same measure as the Kokoro voice's)."""
    n = max(1, int(round(rate * frame)))
    count = len(samples) // n
    if count == 0:
        return []
    scale = 1.0 / (32768.0 * 32768.0 * n)
    dbs = [10.0 * math.log10(sum(x * x for x in samples[i * n:(i + 1) * n]) * scale + 1e-12) for i in range(count)]
    voiced = sorted(d for d in dbs if d > floor_db)
    if not voiced:
        return [0.0] * count
    k = (len(voiced) - 1) * 0.92
    lo, hi = math.floor(k), math.ceil(k)
    ref = voiced[lo] + (voiced[hi] - voiced[lo]) * (k - lo)
    return [0.0 if d <= floor_db else round(min(max((d - (ref - span_db)) / span_db, 0.0), 1.0) ** 0.9, 3)
            for d in dbs]


def speaker_id(wanted, names, count):
    """The speaker number for a name or number typed in Settings (None for a voice with one speaker)."""
    wanted = str(wanted or "").strip()
    if count <= 1:
        return None
    if not wanted:
        return 0
    if wanted.isdigit() and int(wanted) < count:
        return int(wanted)
    if wanted in names:
        return int(names[wanted])
    listed = ", ".join(sorted(names, key=lambda n: names[n])[:40]) or f"0 to {count - 1}"
    raise helper.HelperError(f"The speaker {wanted!r} is not in this voice. Its speakers are: {listed}.")


def load_piper():
    try:
        from piper import PiperVoice, SynthesisConfig
    except Exception as e:
        raise helper.HelperError(f"piper-tts could not be loaded in the AI Python ({type(e).__name__}: {e}). "
                                 "docs/ASSEMBLY_GUIDE.md (\"The Piper voice\") shows how to install it.")
    return PiperVoice, SynthesisConfig


class Voice:
    voice = None

    def setup(self, config):
        helper.note("Loading piper-tts...")
        PiperVoice, self.Config = load_piper()
        helper.note("Loading the Piper voice...")
        try:
            self.voice = PiperVoice.load(config["model"], config_path=config["config"], use_cuda=False)
        except Exception as e:
            raise helper.HelperError(f"The Piper voice could not be loaded ({type(e).__name__}: {e}). Its two files "
                                     "may be damaged, unfinished or not a pair: download them again.")
        c = self.voice.config
        self.count = int(getattr(c, "num_speakers", 1) or 1)
        self.names = dict(getattr(c, "speaker_id_map", None) or {})
        self.base_length = float(getattr(c, "length_scale", 1.0) or 1.0)
        self.base_noise = float(getattr(c, "noise_scale", NOISE) or NOISE)
        self.base_noise_w = float(getattr(c, "noise_w_scale", NOISE_W) or NOISE_W)
        speaker_id(config.get("speaker"), self.names, self.count)      # a wrong name is said now, not later
        helper.note("Saying a silent test word...")
        try:
            self.make(WARM_UP, {})
        except Exception as e:
            raise helper.HelperError(missing_extra(e) or f"The Piper voice loaded, but could not speak a test word "
                                                         f"({type(e).__name__}: {e}).")
        self.out = Path(config["out_dir"])
        self.out.mkdir(parents=True, exist_ok=True)
        self.numbers = itertools.count(1)
        return {"voice": Path(config["model"]).stem, "speakers": self.count,
                "rate": int(getattr(c, "sample_rate", 0) or 0)}

    def make(self, text, msg):
        """The sentence as 16-bit samples and their rate."""
        liveliness = min(max(float(msg.get("variation", 50)), 0.0), 100.0) / 50.0
        syn = self.Config(speaker_id=speaker_id(msg.get("speaker"), self.names, self.count),
                          length_scale=self.base_length / min(max(float(msg.get("speed", 1.0)), 0.5), 2.0),
                          noise_scale=self.base_noise * liveliness, noise_w_scale=self.base_noise_w * liveliness,
                          volume=min(max(float(msg.get("volume", 1.0)), 0.0), 1.0))
        samples, rate = array.array("h"), 0
        for chunk in self.voice.synthesize(text, syn):
            if chunk.sample_width != 2:
                raise helper.HelperError("Piper sent sound in a form PostHawk does not read (not 16-bit).")
            rate = int(chunk.sample_rate)
            part = array.array("h")
            part.frombytes(chunk.audio_int16_bytes)
            if sys.byteorder == "big":
                part.byteswap()
            samples.extend(part[::max(1, int(chunk.sample_channels))])
        return samples, rate

    def say(self, msg, send, cancelled):
        text = " ".join(str(msg.get("text", "")).replace("’", "'").replace("‘", "'").split())
        if not text or cancelled():
            return {"wav": "", "seconds": 0, "frame": FRAME_SECONDS, "levels": []}
        samples, rate = self.make(text, msg)
        if not samples or not rate:
            return {"wav": "", "seconds": 0, "frame": FRAME_SECONDS, "levels": []}
        path = self.out / f"{next(self.numbers)}.wav"
        out = samples
        if sys.byteorder == "big":
            out = array.array("h", samples)
            out.byteswap()
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(out.tobytes())
        return {"wav": str(path), "seconds": len(samples) / rate, "frame": FRAME_SECONDS,
                "levels": loudness(samples, rate)}


def check():
    info = {"python": sys.version.split()[0]}
    try:
        load_piper()
    except helper.HelperError as e:
        return dict(info, ok=False, error=str(e))
    try:
        from importlib.metadata import version
        info["version"] = version("piper-tts")
    except Exception:
        info["version"] = "unknown"
    return dict(info, ok=True)


if __name__ == "__main__":
    voice = Voice()
    helper.serve(voice.setup, {"say": voice.say}, check=check)
