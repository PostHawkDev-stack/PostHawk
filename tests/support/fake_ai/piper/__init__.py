"""A stand-in for piper-tts, for PostHawk's tests only: it makes a plain tone instead of a voice.

It follows piper-tts 1.8's Python API (checked on its GitHub, 2026-11-22): PiperVoice.load(model_path,
config_path=None, use_cuda=False), voice.config (sample_rate, num_speakers, speaker_id_map, and the
voice's own length_scale, noise_scale and noise_w_scale), voice.synthesize(text, syn_config) giving
AudioChunk objects (sample_rate, sample_width, sample_channels, audio_int16_bytes), and SynthesisConfig.

The voice's .onnx.json is a real Piper settings file plus three test-only keys:
    "seconds_per_word": how long each word sounds, "record": a file each sentence is written to (JSON lines,
    with the SynthesisConfig it was given), "split": a word after which the sentence comes in two chunks.
A sentence containing "BREAK" raises an error, like a broken voice would. "needs": a module name that is "not
installed", raised as ModuleNotFoundError when speaking (as piper-tts does for a Japanese voice without
pyopenjtalk).
"""
import array
import json
import math
import os
import sys
from dataclasses import asdict, dataclass
from typing import Mapping, Optional

__version__ = "0.0-test"


@dataclass
class SynthesisConfig:
    speaker_id: Optional[int] = None
    length_scale: Optional[float] = None
    noise_scale: Optional[float] = None
    noise_w_scale: Optional[float] = None
    normalize_audio: bool = True
    volume: float = 1.0


@dataclass
class PiperConfig:
    sample_rate: int
    num_speakers: int
    speaker_id_map: Mapping[str, int]
    length_scale: float = 1.0
    noise_scale: float = 0.667
    noise_w_scale: float = 0.8


class AudioChunk:
    def __init__(self, rate, samples):
        self.sample_rate, self.sample_width, self.sample_channels = rate, 2, 1
        self._samples = samples

    @property
    def audio_int16_bytes(self):
        out = array.array("h", self._samples)
        if sys.byteorder == "big":
            out.byteswap()
        return out.tobytes()


class PiperVoice:
    def __init__(self, info, config):
        self.info, self.config = info, config

    @staticmethod
    def load(model_path, config_path=None, use_cuda=False, **kw):
        if not os.path.isfile(model_path):
            raise FileNotFoundError(model_path)
        with open(config_path or f"{model_path}.json", encoding="utf-8") as f:
            info = json.load(f)
        inference = info.get("inference", {})
        config = PiperConfig(sample_rate=int(info["audio"]["sample_rate"]), num_speakers=int(info.get("num_speakers", 1)),
                             speaker_id_map=dict(info.get("speaker_id_map", {})),
                             length_scale=float(inference.get("length_scale", 1.0)),
                             noise_scale=float(inference.get("noise_scale", 0.667)),
                             noise_w_scale=float(inference.get("noise_w", 0.8)))
        return PiperVoice(info, config)

    def synthesize(self, text, syn_config=None, include_alignments=False):
        if self.info.get("needs"):
            raise ModuleNotFoundError(f"No module named {self.info['needs']!r}", name=self.info["needs"])
        if "BREAK" in text:
            raise RuntimeError("the stand-in was told to break")
        syn = syn_config or SynthesisConfig()
        if self.info.get("record"):
            with open(self.info["record"], "a", encoding="utf-8") as f:
                f.write(json.dumps(dict(asdict(syn), text=text)) + "\n")
        rate = self.config.sample_rate
        length = syn.length_scale if syn.length_scale is not None else self.config.length_scale
        words = text.split()
        split = self.info.get("split")
        parts = [words]
        if split in words:
            i = words.index(split) + 1
            parts = [words[:i], words[i:]]
        for part in parts:
            n = int(rate * float(self.info.get("seconds_per_word", 0.05)) * len(part) * length)
            peak = 20000 * min(max(float(syn.volume), 0.0), 1.0)
            # a quiet first tenth (so the mouth starts closed), then a tone
            yield AudioChunk(rate, [0 if i < n // 10 else int(peak * math.sin(2 * math.pi * 200 * i / rate))
                                    for i in range(n)])
