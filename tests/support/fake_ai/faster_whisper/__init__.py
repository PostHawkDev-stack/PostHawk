"""A stand-in for faster-whisper, for PostHawk's tests only: no real speech model.

The "model folder" it loads holds a model.bin that is a small JSON file the test writes, for example
    {"words": ["Hey Hana, how are you?", "thank you"], "record": "path/to/record.jsonl"}
Each piece of sound it is given is "heard" as the next line of "words" (round and round). A line may also be
a list of [text, no_speech_prob, avg_logprob] pieces, to stand for parts the model was unsure were speech.
What it was loaded with, and each piece of sound (its length in seconds and the options), go to "record".
Like the real one, it only reads a folder that is there (local_files_only) and sound at 16 kHz.
"""
import json
import os
from collections import namedtuple

__version__ = "0.0-test"

Segment = namedtuple("Segment", "text no_speech_prob avg_logprob")
Info = namedtuple("Info", "language duration")


class WhisperModel:
    def __init__(self, model_size_or_path, device="auto", device_index=0, compute_type="default", cpu_threads=0,
                 local_files_only=False, **extra):
        path = os.path.join(model_size_or_path, "model.bin")
        if not os.path.isfile(path):
            raise RuntimeError(f"Unable to open file 'model.bin' in model '{model_size_or_path}'")
        with open(path, encoding="utf-8") as f:
            self.script = json.load(f)
        self.next = 0
        self._record({"loaded": {"device": device, "device_index": device_index, "compute_type": compute_type,
                                 "cpu_threads": cpu_threads, "local_files_only": local_files_only,
                                 "CUDA_VISIBLE_DEVICES": os.environ.get("CUDA_VISIBLE_DEVICES"),
                                 "HF_HUB_OFFLINE": os.environ.get("HF_HUB_OFFLINE")}})

    def _record(self, entry):
        path = self.script.get("record")
        if path:
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")

    def transcribe(self, audio, language=None, beam_size=5, vad_filter=False, condition_on_previous_text=True,
                   without_timestamps=False, hotwords=None, **extra):
        seconds = len(audio) / 16000
        self._record({"heard": {"seconds": round(seconds, 2), "language": language, "beam_size": beam_size,
                                "vad_filter": vad_filter, "condition_on_previous_text": condition_on_previous_text,
                                "without_timestamps": without_timestamps, "hotwords": hotwords,
                                "dtype": str(getattr(audio, "dtype", type(audio).__name__))}})
        words = self.script.get("words") or [""]
        line = words[self.next % len(words)]
        self.next += 1
        parts = line if isinstance(line, list) else [[line, 0.01, -0.2]]
        segments = (Segment(" " + str(t), float(p), float(lp)) for t, p, lp in parts)
        return segments, Info(language or "en", seconds)
