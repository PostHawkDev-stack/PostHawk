"""Kokoro voice: a natural local voice (the Kokoro-82M model), with real lip sync for the avatar.

Kokoro needs outside packages (kokoro-onnx and the packages it uses), so it runs in a separate helper
program, kokoro_worker.py, inside the AI Python (posthawk/helper.py explains why). The helper turns a
sentence into a short sound file (WAV) and measures how loud each moment of it is.

Playing the file, moving the avatar's mouth with the real voice, making the next sentence while this one
plays and falling silent at once on cancel() are the same for every voice: posthawk/voice_base.py.
"""
from pathlib import Path

from posthawk.helper import HelperProcess, find_python
from posthawk.plugins import PluginError
from posthawk.voice_base import SpokenVoice


def find_files(root, where):
    """The Kokoro model file and voices file in the model folder (inside PostHawk unless a full path)."""
    folder = Path(str(where or "").strip().strip('"') or "models/kokoro")
    if not folder.is_absolute():
        folder = Path(root) / folder
    model = _first(folder, "kokoro-v1.0.onnx", "kokoro*.onnx")
    voices = _first(folder, "voices-v1.0.bin", "voices*.bin")
    if model is None or voices is None:
        raise PluginError(f"The Kokoro files were not found in {folder}: it needs kokoro-v1.0.onnx and "
                          "voices-v1.0.bin. 'Bring in AI files.bat' copies them from another app, or see "
                          "docs/ASSEMBLY_GUIDE.md for where to get them.")
    return model, voices


def _first(folder, exact, pattern):
    if (folder / exact).is_file():
        return folder / exact
    found = sorted(folder.glob(pattern)) if folder.is_dir() else []
    return found[-1] if found else None         # the highest version number sorts last


class Plugin(SpokenVoice):
    def start(self):
        s = self.settings
        root = self.folder.parent.parent
        self._begin()
        python = find_python(s.get("ai_python", "ai_python"), root)
        model, voices = find_files(root, s.get("model_folder", "models/kokoro"))
        self._workroom()
        self.status("Loading the Kokoro voice...")
        self.helper = HelperProcess(python, self.folder / "kokoro_worker.py", name="kokoro_voice",
                                    log_path=self.log_file("kokoro_voice_helper.log"),
                                    env={"CUDA_VISIBLE_DEVICES": ""})     # the voice never uses a graphics card
        ready = self.helper.start({"model": str(model), "voices": str(voices), "voice": s.get("voice", ""),
                                   "lang": s.get("language", "en-us"), "out_dir": str(self.tmp)},
                                  timeout=180, should_stop=lambda: self.stopping, on_note=self.status)
        self.status(f"ready: {ready.get('voice', '')}")
        self.log(f"The Kokoro voice is ready ({ready.get('voice', '')}; the voices file has "
                 f"{ready.get('voices', '?')} voices).", "good")

    def _make(self, text, before=""):
        s = self.settings
        return self.helper.ask("say", text=text, speed=float(s.get("speed", 1.0)), lang=s.get("language", "en-us"),
                               volume=float(s.get("volume", 100)) / 100.0)
