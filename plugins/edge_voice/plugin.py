"""Edge voice: Microsoft Edge's natural online voices (through edge-tts), with real lip sync for the avatar.

edge-tts is an outside package, so it runs in a separate helper program, edge_worker.py, inside the AI
Python (posthawk/helper.py explains why). That Python is kept off the internet by the outer wall and the
guard, so this plugin opens a door through the funnel for it (Plugin.internet_door, posthawk/door.py): the
helper's one connection, to Microsoft's speech service, goes through the funnel, only to the address in
plugin.json, only while you have approved it and the funnel is open, and is logged.

Playing works exactly like the Kokoro voice: Windows' own sound player, the sound handed to the Studio's
mixer as it starts (share_sound), the "mouth" message for the avatar while it plays, and the next
sentence made while the current one plays (prepare). cancel() silences it at once.

When the funnel is closed (or Microsoft's service is down) a sentence is skipped and the reason goes on
the Log page once, in plain words; nothing is retried behind your back.
"""
import os
import shutil
import tempfile
import threading
import time
from pathlib import Path

from posthawk.helper import HelperProcess, find_python
from posthawk.plugins import PluginError, Voice
from posthawk.screencap import find_ffmpeg
from posthawk.textutil import for_speech

SERVICE = ("speech.platform.bing.com", 443)
QUIET_SECONDS = 60.0                            # the same problem goes on the Log page at most once a minute


class WindowsPlayer:
    """Plays a WAV file through Windows' default sound output (Python's own winsound)."""

    def __init__(self):
        import winsound
        self.ws = winsound

    def play(self, path):
        self.ws.PlaySound(str(path), self.ws.SND_FILENAME | self.ws.SND_ASYNC | self.ws.SND_NODEFAULT)

    def stop(self):
        try:
            self.ws.PlaySound(None, 0)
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
    shares_sound = True
    mouth_per_second = 30
    tail_seconds = 0.12

    def start(self):
        s = self.settings
        root = self.folder.parent.parent
        self.hush = threading.Event()
        self.hint = ""
        self.made = {}
        self.told = {}                          # problem -> when it last went on the Log page
        self.player = self.make_player()
        python = find_python(s.get("ai_python", "ai_python"), root)
        ffmpeg = find_ffmpeg(s.get("ffmpeg", "ffmpeg"), root)
        if not ffmpeg:
            raise PluginError("FFmpeg was not found. Set the FFmpeg setting to the same FFmpeg as the Studio's "
                              "(the ffmpeg folder inside PostHawk, or a full path).")
        door = self.internet_door()
        self.tmp = Path(tempfile.mkdtemp(prefix="posthawk_voice_"))
        self.status("Loading the Edge voice...")
        self.helper = HelperProcess(python, self.folder / "edge_worker.py", name="edge_voice",
                                    log_path=self.log_file("edge_voice_helper.log"))
        ready = self.helper.start({"door": door, "ffmpeg": ffmpeg, "voice": s.get("voice", ""),
                                   "out_dir": str(self.tmp)},
                                  timeout=120, should_stop=lambda: self.stopping, on_note=self.status)
        self.status(f"ready: {ready.get('voice', '')}")
        self.log(f"The Edge voice is ready ({ready.get('voice', '')}, edge-tts {ready.get('version', '?')}). "
                 "It speaks only while the funnel is open and Microsoft's speech service is approved on the "
                 "Internet page.", "good")
        why = self.can_reach(*SERVICE)
        if why:
            self._tell(f"For now it cannot speak: {why}.")

    # ---- speaking --------------------------------------------------------------------------
    def prepare(self, text):
        self.hint = text

    def speak(self, text):
        text = for_speech(text)
        if not text or self.stopping or self.helper is None:
            return
        self.hush.clear()
        rid = self.made.pop(text, None)
        self._drop_unused()
        if rid is None:
            why = self.can_reach(*SERVICE)
            if why:
                self.status(f"silent: {why}")
                return self._tell(f"A sentence was skipped: {why}.")
            rid = self._make(text)
        self._shut = 0.0
        done = self.helper.result(rid, timeout=60, should_stop=self._still_making, abandon=self._tidy)
        if done is None:
            return
        if done.get("problem"):
            words = text if len(text) <= 80 else text[:77] + "..."
            return self._tell(f"A sentence was skipped: {done['problem']}", f'("{words}")')
        if done.get("wav"):
            self.status(f"ready: {self.settings.get('voice', '')}")
            self._play(done)

    def _make(self, text):
        s = self.settings
        return self.helper.ask("say", text=text, speed=float(s.get("speed", 1.0)), pitch=float(s.get("pitch", 0)),
                               volume=float(s.get("volume", 100)) / 100.0)

    def _tell(self, words, which=""):
        """A problem on the Log page, at most once a minute for the same reason (`which`, the sentence it was about,
        is shown with it but does not count as another reason)."""
        now = time.monotonic()
        if now - self.told.get(words, -QUIET_SECONDS) >= QUIET_SECONDS:
            self.told[words] = now
            self.log(f"{words} {which}".strip(), "warn")

    def _drop_unused(self):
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
        if upcoming and upcoming not in self.made and not self.can_reach(*SERVICE):
            try:
                self.made[upcoming] = self._make(upcoming)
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
                pass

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
        self.close_internet_door()
        helper, self.helper = self.helper, None
        if helper is not None:
            helper.close(wait=2.0)
        if self.tmp is not None:
            shutil.rmtree(self.tmp, ignore_errors=True)
