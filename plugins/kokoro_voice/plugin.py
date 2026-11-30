"""Kokoro voice: a natural local voice (the Kokoro-82M model), with real lip sync for the avatar.

Kokoro needs outside packages (kokoro-onnx and the packages it uses), so it runs in a separate helper
program, kokoro_worker.py, inside the AI Python (posthawk/helper.py explains why). The helper turns a
sentence into a short sound file (WAV) and measures how loud each moment of it is.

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
        model, voices = find_files(root, s.get("model_folder", "models/kokoro"))
        self.tmp = Path(tempfile.mkdtemp(prefix="posthawk_voice_"))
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
        return self.helper.ask("say", text=text, speed=float(s.get("speed", 1.0)), lang=s.get("language", "en-us"),
                               volume=float(s.get("volume", 100)) / 100.0)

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
