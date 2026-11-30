"""Screen vision (local): lets the AI see a screen or a window.

Every few seconds the helper program (vision_worker.py, in the AI Python) takes a picture with FFmpeg, and
when it has changed since the last look, a small local vision model describes it in a sentence or two. That
note goes to the director ("vision.note"), which hands the latest notes to the brain with every reply,
fenced as data, and lets the AI react to something new on screen when chat is quiet (Settings page).
Notes never start anything that jumps the line: donations, subs and raids come only from chat plugins.
"""
import os
import time
from pathlib import Path

from posthawk import gpu
from posthawk.helper import HelperError, HelperProcess, find_python
from posthawk.plugins import PluginError, Vision
from posthawk.screencap import find_ffmpeg

SOURCES = {"A screen": "screen", "A window": "window"}


def find_model(where, projector, root):
    """(model file, projector file) from the settings: a folder holding both .gguf files (the projector has
    "mmproj" in its name), or the model file itself. Raises PluginError in plain words."""
    root = Path(root)
    path = Path(str(where or "").strip().strip('"') or "models/vision")
    path = path if path.is_absolute() else root / path
    guide = "docs/ASSEMBLY_GUIDE.md, \"Screen vision\", says which two files to get and where to put them."
    if path.is_dir():
        found = sorted(path.glob("*.gguf"))
        models = [p for p in found if "mmproj" not in p.name.lower()]
        projectors = [p for p in found if "mmproj" in p.name.lower()]
        if not models:
            raise PluginError(f"No vision model was found in {path}. {guide}")
        if len(models) > 1:
            raise PluginError(f"There are {len(models)} models in {path}: put the one to use in this plugin's "
                              "Settings (Vision model), as a file.")
        model = models[0]
    elif path.is_file():
        model = path
        projectors = sorted(p for p in path.parent.glob("*.gguf") if "mmproj" in p.name.lower())
    else:
        raise PluginError(f"The vision model was not found: {path}. {guide}")
    chosen = str(projector or "").strip().strip('"')
    if chosen:
        p = Path(chosen)
        p = p if p.is_absolute() else (root / p if (root / p).exists() else model.parent / p)
        if not p.is_file():
            raise PluginError(f"The projector file was not found: {p}.")
        return model, p
    if not projectors:
        raise PluginError(f"The projector file (a .gguf with \"mmproj\" in its name) was not found next to "
                          f"{model.name}. {guide}")
    if len(projectors) > 1:
        raise PluginError(f"There are {len(projectors)} projector files next to {model.name}: put the one that "
                          "belongs to it in this plugin's Settings (Projector file).")
    return model, projectors[0]


class Plugin(Vision):
    tick_seconds = 1
    helper = None

    def start(self):
        s = self.settings
        root = self.folder.parent.parent
        python = find_python(s.get("ai_python", "ai_python"), root)
        model, projector = find_model(s.get("model"), s.get("projector"), root)
        ffmpeg = find_ffmpeg(s.get("ffmpeg", "ffmpeg"), root)
        if not ffmpeg:
            raise PluginError("FFmpeg was not found. Vision uses it to take pictures of the screen: "
                              "docs/ASSEMBLY_GUIDE.md, \"FFmpeg\", says where to get it and where to put it.")
        card = int(s.get("gpu", 0))
        env = {"CUDA_DEVICE_ORDER": "PCI_BUS_ID",                   # number the cards like nvidia-smi does
               "CUDA_VISIBLE_DEVICES": str(card) if card >= 0 else ""}
        if card >= 0 and gpu.gpu_info() and gpu.free_mb(card) is None:
            raise PluginError(f"There is no graphics card number {card}. The cards are numbered from 0, like "
                              "nvidia-smi numbers them: choose another in this plugin's Settings.")
        self.status("Starting the vision helper program...")
        self.helper = HelperProcess(python, self.folder / "vision_worker.py", name="vision",
                                    log_path=self.log_file("screen_vision_helper.log"), env=env)
        ready = self.helper.start({"model": str(model), "projector": str(projector), "ffmpeg": ffmpeg,
                                   "gpu_layers": -1 if card >= 0 else 0, "n_ctx": 4096, "core_pid": os.getpid()},
                                  timeout=float(s.get("load_seconds", 300)), should_stop=lambda: self.stopping,
                                  on_note=self.status)
        if card >= 0 and ready.get("gpu") is False:
            self.log("This llama-cpp-python has no graphics card support, so vision runs on the processor and "
                     "each look is slow.", "warn")
        self.every = max(3.0, float(s.get("look_seconds", 10)))
        self.next_look = 0.0
        self.last = {}
        self.said = ""
        self.target = {"source": SOURCES.get(s.get("source"), "screen"), "screen": int(s.get("screen", 1)),
                       "window": str(s.get("window") or "")}
        self.log(f"Vision is on: {model.name}, looking at {self._what()} every {self.every:.0f} s.", "good")

    def _what(self):
        t = self.target
        return f"the window \"{t['window']}\"" if t["source"] == "window" else f"screen {t['screen']}"

    def stop(self):
        helper, self.helper = self.helper, None
        if helper is not None:
            helper.close()

    def cancel(self):
        if self.stopping and self.helper is not None:
            self.helper.close(wait=0)           # wakes a look that is waiting for the model

    def tick(self):
        helper = self.helper
        if helper is None:
            return
        if not helper.alive and not self.stopping:
            raise PluginError(f"The vision helper program stopped: {helper.reason or 'no reason given'}")
        now = time.monotonic()
        if now < self.next_look:
            return
        self.next_look = now + self.every
        super().tick()                          # look(), and a new note goes to the director

    def look(self):
        try:
            s = self.settings                   # read each look: changes saved during the show are used at once
            got = self.helper.result(self.helper.ask("look", target=self.target, hint=str(s.get("hint") or ""),
                                                     use_title=bool(s.get("use_title", True)),
                                                     remember=int(s.get("remember", 2))), timeout=120,
                                     should_stop=lambda: self.stopping)
        except HelperError as e:
            if not self.stopping:
                self._say(f"The last look failed: {e}", "warn")
            return None
        if not got:
            return None
        if got.get("error"):
            self._say(f"The last look failed: {got['error']}", "warn")
            return None
        if got.get("problem"):
            self._say(f"Cannot see: {got['problem']}.", "warn")
            return None
        how = f" ({got.get('how')})" if got.get("how") else ""
        if not got.get("changed"):
            self.status(f"Looking at {got.get('what') or self._what()}{how}: nothing new. "
                        f"Last note: {self.last.get('note', '(none yet)')}")
            self.said = ""
            return None
        note = str(got.get("note") or "").strip()
        if not note:
            return None
        self.last = got
        self.status(f"Looking at {got.get('what') or self._what()}{how}. New note ({got.get('seconds', '?')} s): "
                    f"{note}")
        self.said = ""
        return note

    def _say(self, words, level):
        """A problem: on the Plugins page every time, in the log once until it changes."""
        self.status(words)
        if words != self.said:
            self.said = words
            self.log(words, level)
