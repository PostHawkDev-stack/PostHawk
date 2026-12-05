"""Piper voice: a quick natural local voice (Piper, on the processor), with real lip sync for the avatar.

Piper needs outside packages (piper-tts and onnxruntime), so it runs in a separate helper program,
piper_worker.py, inside the AI Python (posthawk/helper.py explains why). The helper turns a sentence into a
short sound file (WAV) and measures how loud each moment of it is. Nothing is counted or sent anywhere,
so it suits long streams.

Playing the file, moving the avatar's mouth with the real voice, making the next sentence while this one
plays and falling silent at once on cancel() are the same for every voice: posthawk/voice_base.py.
"""
from pathlib import Path

from posthawk.helper import HelperProcess, find_python
from posthawk.plugins import PluginError
from posthawk.voice_base import SpokenVoice


HOW_TO_GET = ("docs/ASSEMBLY_GUIDE.md (\"The Piper voice\") shows how to download one: "
              "ai_python\\Scripts\\python -m piper.download_voices en_US-lessac-medium --data-dir models\\piper")


def find_voice(root, where, name):
    """The voice's .onnx file and its .onnx.json settings: `name` in the voices folder (inside PostHawk unless a
    full path), a full path to the .onnx file, or, with no name, the one voice in the folder."""
    folder = Path(str(where or "").strip().strip('"') or "models/piper")
    if not folder.is_absolute():
        folder = Path(root) / folder
    name = str(name or "").strip().strip('"')
    if name:
        model = Path(name)
        if not model.is_absolute():
            model = folder / name
        if model.suffix.lower() != ".onnx":
            model = model.with_name(model.name + ".onnx")
        if not model.is_file():
            there = _voices(folder)
            raise PluginError(f"The Piper voice {model.name} was not found in {model.parent}. "
                              + (f"The voices there: {', '.join(there)}." if there else HOW_TO_GET))
    else:
        there = _voices(folder)
        if not there:
            raise PluginError(f"No Piper voice was found in {folder}. {HOW_TO_GET}")
        if len(there) > 1:
            raise PluginError(f"There are {len(there)} Piper voices in {folder}: type one of them under Voice in "
                              f"this plugin's Settings ({', '.join(there)}).")
        model = folder / (there[0] + ".onnx")
    config = model.with_name(model.name + ".json")
    if not config.is_file():
        raise PluginError(f"The Piper voice {model.stem} has no settings file next to it ({config.name}): each "
                          "voice is two files, download both.")
    return model, config


def _voices(folder):
    return sorted(p.stem for p in folder.glob("*.onnx")) if folder.is_dir() else []


class Plugin(SpokenVoice):
    def start(self):
        s = self.settings
        root = self.folder.parent.parent
        self._begin()
        python = find_python(s.get("ai_python", "ai_python"), root)
        model, config = find_voice(root, s.get("model_folder", "models/piper"), s.get("voice", ""))
        self._workroom()
        self.status("Loading the Piper voice...")
        self.helper = HelperProcess(python, self.folder / "piper_worker.py", name="piper_voice",
                                    log_path=self.log_file("piper_voice_helper.log"),
                                    env={"CUDA_VISIBLE_DEVICES": ""})     # the voice never uses a graphics card
        ready = self.helper.start({"model": str(model), "config": str(config), "speaker": s.get("speaker", ""),
                                   "out_dir": str(self.tmp)},
                                  timeout=120, should_stop=lambda: self.stopping, on_note=self.status)
        self.status(f"ready: {ready.get('voice', '')}")
        speakers = int(ready.get("speakers", 1) or 1)
        self.log(f"The Piper voice is ready ({ready.get('voice', '')}"
                 + (f", {speakers} speakers" if speakers > 1 else "") + ").", "good")

    def _make(self, text, before=""):
        s = self.settings
        return self.helper.ask("say", text=text, speed=float(s.get("speed", 1.0)), speaker=s.get("speaker", ""),
                               variation=float(s.get("variation", 50)), volume=float(s.get("volume", 100)) / 100.0)
