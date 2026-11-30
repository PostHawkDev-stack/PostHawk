"""The brain's helper program: loads a .gguf model with llama-cpp-python and writes the replies.

PostHawk starts this in the AI Python (see plugin.py next to this file, and posthawk/helper.py).
It never uses the internet: PostHawk's guard is on, and the model is read from a file.

A quick health check, by hand (shows whether llama-cpp-python loads and can use a graphics card):
    ai_python\\Scripts\\python.exe plugins\\llama_brain\\llama_worker.py --check
"""
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from posthawk import helper                     # noqa: E402
from posthawk.context import fit_turns          # noqa: E402
from posthawk.helper import add_cuda_folders     # noqa: E402,F401  (shared with vision plugins)

def load_llama():
    add_cuda_folders()
    try:
        import llama_cpp                        # imported late, after the card choice and DLL folders are set
    except Exception as e:
        raise helper.HelperError(f"llama-cpp-python could not be loaded in the AI Python ({type(e).__name__}: {e}). "
                                 "If a DLL is missing, the CUDA runtime packages are not installed: "
                                 "docs/ASSEMBLY_GUIDE.md shows how to install them.")
    return llama_cpp


def gpu_support(llama_cpp):
    try:
        return bool(llama_cpp.llama_supports_gpu_offload())
    except Exception:
        return None


class Brain:
    llm = None
    n_ctx = 4096

    def setup(self, config):
        helper.note("Loading llama-cpp-python...")
        started = time.monotonic()
        llama_cpp = load_llama()
        helper.note(f"llama-cpp-python {getattr(llama_cpp, '__version__', '')} loaded in "
                    f"{time.monotonic() - started:.0f} s. Loading the model onto the graphics card "
                    "(the first time after copying, this can take a few minutes)...")
        self.n_ctx = int(config.get("n_ctx", 4096))
        model = config["model"]
        started = time.monotonic()
        try:
            self.llm = llama_cpp.Llama(model_path=model, n_ctx=self.n_ctx,
                                       n_gpu_layers=int(config.get("n_gpu_layers", -1)),
                                       n_batch=int(config.get("n_batch", 512)), verbose=False)
        except Exception as e:
            raise helper.HelperError(
                f"The model could not be loaded ({type(e).__name__}: {e}). The usual reasons: not enough free "
                "graphics memory (another program is using the card), or a damaged or unfinished model file.")
        helper.note(f"The model loaded in {time.monotonic() - started:.0f} s.")
        return {"gpu": gpu_support(llama_cpp), "n_ctx": self.n_ctx,
                "version": getattr(llama_cpp, "__version__", "unknown")}

    def count(self, text):
        return len(self.llm.tokenize(str(text).encode("utf-8"), add_bos=False))

    def chat(self, msg, send, cancelled):
        longest = int(msg.get("max_tokens", 160))
        messages = fit_turns(msg["instructions"], msg["turns"], self.count, self.n_ctx - longest - 64)
        stream = self.llm.create_chat_completion(
            messages=messages, max_tokens=longest, temperature=float(msg.get("temperature", 0.8)),
            top_p=float(msg.get("top_p", 0.95)), repeat_penalty=float(msg.get("repeat_penalty", 1.1)),
            stream=True)
        try:
            for chunk in stream:
                if cancelled():
                    break
                piece = chunk["choices"][0]["delta"].get("content")
                if piece:
                    send({"piece": piece})
        finally:
            close = getattr(stream, "close", None)
            if close is not None:
                close()
        return {}


def check():
    try:
        llama_cpp = load_llama()
    except helper.HelperError as e:
        return {"ok": False, "python": sys.version.split()[0], "error": str(e)}
    return {"ok": True, "python": sys.version.split()[0], "version": getattr(llama_cpp, "__version__", "unknown"),
            "gpu": gpu_support(llama_cpp)}


if __name__ == "__main__":
    brain = Brain()
    helper.serve(brain.setup, {"chat": brain.chat}, check=check)
