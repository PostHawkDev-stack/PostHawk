"""Piper voice: a quick natural local voice (Piper, on the processor), with real lip sync for the avatar.

Piper needs outside packages (piper-tts and onnxruntime), so it runs in a separate helper program,
piper_worker.py, inside the AI Python (posthawk/helper.py explains why). The helper turns a sentence into a
short sound file (WAV) and measures how loud each moment of it is. Nothing is counted or sent anywhere,
so it suits long streams.

This plugin then:
- plays the file through Windows' own sound player (Python's winsound, nothing to install), and hands
  it to the Studio's sound mixer as it starts (share_sound), so the stream gets the voice directly, on its
  own slider;
- while it plays, tells the avatar how wide to open its mouth: the "mouth" message, which the
  VTube Studio plugin turns into mouth movement that follows the real voice;
- has the NEXT sentence made while the current one plays (prepare), so there is hardly a pause.

cancel() silences it at once (Skip, STOP EVERYTHING, a donation cutting in).
"""
import os
import shutil
import tempfile
import threading
import time
from pathlib import Path

from posthawk.helper import HelperProcess, find_python
from posthawk.plugins import PluginError, Voice
from posthawk.textutil import for_speech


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


class WindowsPlayer:
    """Plays a WAV file through Windows' default sound output (Python's own winsound)."""

    def __init__(self):
        import winsound
        self.ws = winsound

    def play(self, path):
        self.ws.PlaySound(str(path), self.ws.SND_FILENAME | self.ws.SND_ASYNC | self.ws.SND_NODEFAULT)

    def stop(self):
        try:
            self.ws.PlaySound(None, 0)          # stops whatever is playing
        except RuntimeError:
            pass


def windows_player():
    if os.name != "nt":
        raise PluginError("This voice plays its sound through Windows, so it only works on Windows.")
    return WindowsPlayer()


class Plugin(Voice):
    helper = None
    player = None
    tmp = None
    make_player = staticmethod(windows_player)  # the tests swap in a silent stand-in
    shares_sound = True                         # each sentence's file goes to the Studio's sound mixer too
    mouth_per_second = 30
    tail_seconds = 0.12                         # a short breath after each sentence, so its end is never cut off

    def start(self):
        s = self.settings
        root = self.folder.parent.parent
        self.hush = threading.Event()           # set by cancel(): stop talking now
        self.hint = ""                          # the sentence that will probably come next (prepare)
        self.made = {}                          # sentence -> request number, already being made
        self.player = self.make_player()
        python = find_python(s.get("ai_python", "ai_python"), root)
        model, config = find_voice(root, s.get("model_folder", "models/piper"), s.get("voice", ""))
        self.tmp = Path(tempfile.mkdtemp(prefix="posthawk_voice_"))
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

    # ---- speaking --------------------------------------------------------------------------
    def prepare(self, text):
        self.hint = text                        # made while the current sentence plays (see _play)

    def speak(self, text):
        text = for_speech(text)
        if not text or self.stopping or self.helper is None:
            return
        self.hush.clear()
        rid = self.made.pop(text, None)
        self._drop_unused()
        if rid is None:
            rid = self._make(text)
        self._shut = 0.0
        done = self.helper.result(rid, timeout=60, should_stop=self._still_making, abandon=self._tidy)
        if done is not None and done.get("wav"):
            self._play(done)

    def _make(self, text):
        s = self.settings
        return self.helper.ask("say", text=text, speed=float(s.get("speed", 1.0)), speaker=s.get("speaker", ""),
                               variation=float(s.get("variation", 50)), volume=float(s.get("volume", 100)) / 100.0)

    def _drop_unused(self):
        """Sentences made ahead that will not be said after all (a donation cut in): delete their files."""
        made, self.made = self.made, {}
        for rid in made.values():
            self.helper.forget(rid, when_done=self._tidy)

    def _play(self, done):
        path, seconds = done.get("wav"), float(done.get("seconds", 0))
        levels, frame = done.get("levels") or [], float(done.get("frame") or 0.024)
        offset = float(self.settings.get("lip_sync_ms", 0)) / 1000.0
        self.player.play(path)
        self.share_sound(path)
        began = time.monotonic()
        upcoming, self.hint = for_speech(self.hint), ""
        if upcoming and upcoming not in self.made:
            try:
                self.made[upcoming] = self._make(upcoming)      # the helper makes it while this one plays
            except PluginError:
                pass
        try:
            while not self._quiet():
                heard = time.monotonic() - began
                if heard >= seconds + self.tail_seconds:
                    break
                k = int((heard + offset) / frame)
                self.emit("mouth", {"level": levels[k] if 0 <= k < len(levels) else 0.0})
                self.hush.wait(1.0 / self.mouth_per_second)
            if self._quiet():
                self.player.stop()
                self.share_sound(stop=True)
        finally:
            self.emit("mouth", {"level": 0.0})
            self._delete(path)

    def _quiet(self):
        return self.hush.is_set() or self.stopping

    def _still_making(self):
        """While the sound is still being made there is nothing to hear yet, so keep the avatar's mouth
        shut (otherwise it would start moving to the letters before the voice starts)."""
        now = time.monotonic()
        if now - self._shut > 0.1:
            self._shut = now
            self.emit("mouth", {"level": 0.0})
        return self._quiet()

    def _tidy(self, msg):
        self._delete(msg.get("wav"))

    @staticmethod
    def _delete(path):
        if path:
            try:
                os.remove(path)
            except OSError:
                pass                            # still in use for a moment; the folder is removed at stop()

    # ---- stopping ----------------------------------------------------------------------------
    def cancel(self):
        hush = getattr(self, "hush", None)
        if hush is not None:
            hush.set()
        if self.player is not None:
            try:
                self.player.stop()
            except Exception:
                pass

    def stop(self):
        self.cancel()
        helper, self.helper = self.helper, None
        if helper is not None:
            helper.close(wait=2.0)
        if self.tmp is not None:
            shutil.rmtree(self.tmp, ignore_errors=True)
