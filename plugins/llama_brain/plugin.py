"""Local AI brain: writes the replies with a .gguf language model (for example Gemma 3 12B) using llama.cpp.

The model itself runs in a separate helper program, llama_worker.py, inside the AI Python. That is
because llama-cpp-python is an outside package built for one particular Python version, while
PostHawk itself only uses Python's standard library (posthawk/helper.py explains more).

- start():  checks the files and the graphics card's free memory, then starts the helper, which
            loads the model onto the card (that can take a minute)
- reply():  sends the safely built conversation (posthawk.context.chat_turns) and yields the words
            as the model writes them; PostHawk cuts them into sentences for the voice
- cancel(): tells the helper to stop the current reply (a donation cut in, Skip, STOP EVERYTHING)
- stop():   ends the helper program, so the card's memory is given back at once
"""
from pathlib import Path

from posthawk import context, gpu
from posthawk.helper import HelperProcess, find_python
from posthawk.events import MONOLOGUE
from posthawk.plugins import Brain, PluginError


def pick_model(root, wanted):
    """The model file: the one named in the settings, or else the biggest .gguf in the models folder."""
    folder = Path(root) / "models"
    wanted = str(wanted or "").strip().strip('"')
    if wanted:
        path = Path(wanted)
        if not path.is_absolute():
            path = folder / path
        if path.is_file():
            return path
        raise PluginError(f"The model file was not found: {path}. Check 'Model file' in this plugin's settings.")
    found = [p for p in folder.glob("*.gguf") if "mmproj" not in p.name.lower()] if folder.is_dir() else []
    if not found:
        raise PluginError(f"No .gguf model file was found in {folder}. 'Bring in AI files.bat' can copy one "
                          "from another app, or see docs/ASSEMBLY_GUIDE.md for where to get one.")
    return max(found, key=lambda p: (p.stat().st_size, p.name))


class Plugin(Brain):
    helper = None
    request = None                              # the reply being written right now (its number)

    def start(self):
        s = self.settings
        root = self.folder.parent.parent
        python = find_python(s.get("ai_python", "ai_python"), root)
        model = pick_model(root, s.get("model_file", ""))
        card = int(s.get("gpu", 0))
        where = self._check_card(card, float(s.get("needs_gb", 10)))
        self.status(f"Loading {model.name} onto {where}. This can take a minute...")
        self.log(f"Loading the model {model.name} onto {where}.")
        env = {"CUDA_DEVICE_ORDER": "PCI_BUS_ID",                   # number the cards like nvidia-smi does
               "CUDA_VISIBLE_DEVICES": str(card) if card >= 0 else ""}   # the model sees ONLY this card
        self.helper = HelperProcess(python, self.folder / "llama_worker.py", name="llama_brain",
                                    log_path=self.log_file("llama_brain_helper.log"), env=env)
        ready = self.helper.start({"model": str(model), "n_ctx": int(s.get("context_tokens", 4096)),
                                   "n_gpu_layers": -1 if card >= 0 else 0, "n_batch": 512},
                                  timeout=float(s.get("load_seconds", 300)), should_stop=lambda: self.stopping,
                                  on_note=self.status)
        self.n_ctx = int(ready.get("n_ctx") or s.get("context_tokens", 4096))
        if card >= 0 and ready.get("gpu") is False:
            self.log("This copy of llama-cpp-python has no graphics card support, so the model runs on the "
                     "processor, which is very slow. docs/ASSEMBLY_GUIDE.md explains the graphics card version.",
                     "warn")
            where = "the processor (no graphics card support)"
        self.status(f"{model.name} on {where}")
        self.log(f"The model is loaded ({model.name} on {where}).", "good")

    def _check_card(self, card, needs_gb):
        """Say which card is used, and refuse politely if it lacks the free memory the model needs."""
        if card < 0:
            return "the processor (no graphics card)"
        info = gpu.free_mb(card)
        if info is None:
            return f"graphics card {card}"
        where = f"graphics card {card} ({info['name']})"
        for _ in range(2):                      # memory a model just let go of can take a moment to show as free
            if needs_gb <= 0 or info["free"] >= needs_gb * 1024 or not self.wait(0.7):
                break
            info = gpu.free_mb(card) or info
        if needs_gb > 0 and info["free"] < needs_gb * 1024:
            raise PluginError(f"{where} has only {info['free'] / 1024:.1f} GB free, and the model needs about "
                              f"{needs_gb:g} GB. Another program is probably using it, for example another AI "
                              "app. Close that program, then start the show again.")
        return where

    def reply(self, event, ctx):
        helper = self.helper
        if helper is None or not helper.alive:
            raise PluginError("The model is not running: its helper program stopped. End the show and start it "
                              "again to reload it. Details are in logs/llama_brain_helper.log.")
        s = self.settings
        instructions, turns = context.chat_turns(ctx)
        longest = int(s.get("max_reply_tokens", 160))
        if ctx.get("keep_short"):
            longest = min(longest, 80)
        own = getattr(event, "kind", "") == MONOLOGUE             # its own talk: its own liveliness
        lively = float(s.get("own_temperature", 0.8) if own else s.get("temperature", 0.8))
        rid = helper.ask("chat", instructions=instructions, turns=turns, max_tokens=longest,
                         temperature=lively, top_p=float(s.get("top_p", 0.95)),
                         repeat_penalty=float(s.get("repeat_penalty", 1.1)))
        self.request = rid
        try:
            for msg in helper.stream(rid, timeout=90, should_stop=lambda: ctx["cancelled"]() or self.stopping):
                piece = msg.get("piece")
                if piece:
                    yield piece
        finally:
            self.request = None

    def cancel(self):
        rid, helper = self.request, self.helper
        if rid is not None and helper is not None:
            helper.cancel(rid)

    def stop(self):
        helper, self.helper = self.helper, None
        if helper is not None:
            helper.close(wait=2.0)
            self.log("The model was unloaded; the graphics card memory is free again.")
