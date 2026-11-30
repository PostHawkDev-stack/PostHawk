"""A stand-in for llama-cpp-python, for PostHawk's tests only: no real model and no graphics card.

The "model file" it loads is a small JSON file that the test writes, for example
    {"reply": "Words to answer with.", "pause": 0.01, "record": "path/to/record.jsonl"}
What it was loaded with, and every conversation it is shown, is written to "record", so a test can
check exactly what the model saw. It counts one token per word.
Pictures: llama_chat_format.MTMDChatHandler stands in for the generic picture reader (llama-cpp-python 0.3.26
and newer); a picture in a message is recorded by its kind and size, not its bytes.
"""
import json
import os
import time

__version__ = "0.0-test"


def llama_supports_gpu_offload():
    return os.environ.get("FAKE_LLAMA_GPU", "1") == "1"


class Llama:
    def __init__(self, model_path, n_ctx=512, n_gpu_layers=0, n_batch=512, verbose=True, **extra):
        try:
            with open(model_path, encoding="utf-8") as f:
                self.script = json.load(f)
        except (OSError, ValueError):
            raise ValueError(f"Failed to load model from file: {model_path}")
        if self.script.get("fail_load"):
            raise ValueError("Failed to load model from file: out of memory (a test)")
        handler = extra.get("chat_handler")
        self._record({"loaded": {"n_ctx": n_ctx, "n_gpu_layers": n_gpu_layers, "n_batch": n_batch,
                                 "CUDA_VISIBLE_DEVICES": os.environ.get("CUDA_VISIBLE_DEVICES"),
                                 "CUDA_DEVICE_ORDER": os.environ.get("CUDA_DEVICE_ORDER"),
                                 "projector": getattr(handler, "clip_model_path", None)}})

    def _record(self, entry):
        path = self.script.get("record")
        if path:
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")

    def tokenize(self, data, add_bos=True, special=False):
        return data.split()

    def create_chat_completion(self, messages, max_tokens=16, temperature=0.8, top_p=0.95, repeat_penalty=1.1,
                               stream=False, **extra):
        self._record({"messages": [_shown(m) for m in messages], "max_tokens": max_tokens,
                      "temperature": temperature, "top_p": top_p, "repeat_penalty": repeat_penalty})
        if self.script.get("crash_on_chat"):
            os._exit(9)
        words = str(self.script.get("reply", "Hello there.")).split(" ")[:max_tokens]
        pause = float(self.script.get("pause", 0))
        if not stream:
            time.sleep(pause * len(words))
            return {"choices": [{"message": {"role": "assistant", "content": " ".join(words)}}]}

        def pieces():
            for i, word in enumerate(words):
                time.sleep(pause)
                yield {"choices": [{"delta": {"content": word + (" " if i < len(words) - 1 else "")}}]}
        return pieces()


def _shown(message):
    """A message as recorded: pictures by their kind and size only."""
    content = message.get("content")
    if not isinstance(content, list):
        return message
    parts = []
    for part in content:
        if part.get("type") == "image_url":
            url = str((part.get("image_url") or {}).get("url", ""))
            head, _, data = url.partition(",")
            parts.append({"picture": head, "bytes": len(data) * 3 // 4})
        else:
            parts.append(part)
    return dict(message, content=parts)
