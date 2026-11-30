"""A stand-in for kokoro-onnx, for PostHawk's tests only: it makes a plain tone instead of a voice.

The "voices file" is a small JSON file that the test writes, for example
    {"voices": ["af_heart", "af_nicole"], "seconds_per_word": 0.05, "record": "path/to/record.jsonl"}
Every sentence is written to "record" with the voice, speed and accent it was asked for.
"""
import array
import json
import math
import os

__version__ = "0.0-test"


class Style(list):
    """A voice style that can be scaled and added, like the real ones."""

    def __mul__(self, k):
        return Style(x * k for x in self)

    __rmul__ = __mul__

    def __add__(self, other):
        return Style(a + b for a, b in zip(self, other))

    def astype(self, kind):
        return self


class Kokoro:
    def __init__(self, model_path, voices_path):
        if not os.path.isfile(model_path):
            raise FileNotFoundError(model_path)
        with open(voices_path, encoding="utf-8") as f:
            self.info = json.load(f)

    def get_voices(self):
        return list(self.info["voices"])

    def get_voice_style(self, name):
        return Style([float(len(name)), 1.0, 2.0])

    def create(self, text, voice, speed=1.0, lang="en-us", **extra):
        record = self.info.get("record")
        if record:
            used = voice if isinstance(voice, str) else ["blend"] + [round(v, 4) for v in voice]
            with open(record, "a", encoding="utf-8") as f:
                f.write(json.dumps({"text": text, "voice": used, "speed": speed, "lang": lang}) + "\n")
        if "BREAK" in text:
            raise RuntimeError("the test asked for a broken sentence")
        rate = 24000
        n = int(rate * float(self.info.get("seconds_per_word", 0.05)) * max(1, len(text.split())) / speed)
        loud = range(int(n * 0.2), int(n * 0.8))       # silent at both ends, a loud tone in the middle
        samples = array.array("f", (0.8 * math.sin(2 * math.pi * 220 * i / rate) if i in loud else 0.0
                                    for i in range(n)))
        return samples, rate
