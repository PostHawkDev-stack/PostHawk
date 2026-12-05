"""What every voice plugin shares: playing a sentence, moving the avatar's mouth, and making the next one ahead.

A voice plugin (Kokoro, Piper, Edge, ElevenLabs) only has to make a sentence's sound: a WAV file and how loud
each moment of it is. Everything after that is the same for all of them and lives here, once:
- the file is played through Windows' own sound player (Python's winsound, nothing to install) and handed to
  the Studio's sound mixer as it starts (share_sound), so the stream gets the voice directly, on its own slider;
- while it plays, the avatar is told how wide to open its mouth (the "mouth" message), from the real loudness
  of the voice;
- the NEXT sentence is made while the current one plays (prepare), so there is hardly a pause;
- cancel() silences it at once (Skip, STOP EVERYTHING, a donation cutting in);
- a voice that needs the internet stays quiet while it cannot reach its service, and a sentence that could not
  be made is skipped; either way the reason goes on the Log page, at most once a minute for the same reason.

A voice says what is its own by filling in:
    _make(text, before)   start making this sentence; returns a ticket for it (`before` is the sentence said
                          just before it, for a voice that carries its tone on)
    _collect(ticket)      wait for it: {"wav", "seconds", "frame", "levels"}, or {"problem": words}, or None
                          when it was cancelled meanwhile
    _forget(ticket)       it will not be said after all: delete its file when it is made
A voice whose sound is made by a helper program (self.helper, posthawk/helper.py) gets the last two as they are
here, and _make is one helper.ask().

Standard library only.
"""
import os
import shutil
import tempfile
import threading
import time
from pathlib import Path

from .plugins import PluginError, Voice
from .textutil import for_speech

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
            self.ws.PlaySound(None, 0)          # stops whatever is playing
        except RuntimeError:
            pass


def windows_player():
    if os.name != "nt":
        raise PluginError("This voice plays its sound through Windows, so it only works on Windows.")
    return WindowsPlayer()


class SpokenVoice(Voice):
    helper = None
    player = None
    tmp = None
    service = None                              # (host, port) of the service an online voice needs; None: none
    make_player = staticmethod(windows_player)  # the tests swap in a silent stand-in
    shares_sound = True                         # each sentence's file goes to the Studio's sound mixer too
    mouth_per_second = 30
    tail_seconds = 0.12                         # a short breath after each sentence, so its end is never cut off

    # ---- starting (called from the voice's own start()) ------------------------------------
    def _begin(self):
        self.hush = threading.Event()           # set by cancel(): stop talking now
        self.hint = ""                          # the sentence that will probably come next (prepare)
        self.last = ""                          # the sentence said before this one
        self.made = {}                          # sentence -> its ticket, already being made
        self.told = {}                          # problem -> when it last went on the Log page
        self._shut = 0.0
        self.player = self.make_player()

    def _workroom(self):
        """A folder of its own for the sentences' sound files; removed at stop()."""
        self.tmp = Path(tempfile.mkdtemp(prefix="posthawk_voice_"))
        return self.tmp

    # ---- what a voice fills in ---------------------------------------------------------------
    def _make(self, text, before=""):
        raise NotImplementedError

    def _ready(self):
        return self.helper is not None

    def _collect(self, ticket):
        return self.helper.result(ticket, timeout=60, should_stop=self._still_making, abandon=self._tidy)

    def _forget(self, ticket):
        self.helper.forget(ticket, when_done=self._tidy)

    def _unreachable(self):
        """Why its service cannot be reached just now (plain words), or "" (also for a voice that needs none)."""
        return self.can_reach(*self.service) if self.service else ""

    def _on_problem(self, problem):
        pass

    def _on_spoken(self, text):
        pass

    def _close(self):
        helper, self.helper = self.helper, None
        if helper is not None:
            helper.close(wait=2.0)

    # ---- speaking --------------------------------------------------------------------------
    def prepare(self, text):
        self.hint = text                        # made while the current sentence plays (see _play)

    def speak(self, text):
        text = for_speech(text)
        if not text or self.stopping or not self._ready():
            return
        self.hush.clear()
        ticket = self.made.pop(text, None)
        self._drop_unused()
        if ticket is None:
            why = self._unreachable()
            if why:
                self.status(f"silent: {why}")
                return self._tell(f"A sentence was skipped: {why}.")
            ticket = self._make(text, self.last)
        self._shut = 0.0
        done = self._collect(ticket)
        if done is None:
            return
        if done.get("problem"):
            words = text if len(text) <= 80 else text[:77] + "..."
            self._on_problem(done["problem"])
            return self._tell(f"A sentence was skipped: {done['problem']}", f'("{words}")')
        if done.get("wav"):
            self.last = text
            self._on_spoken(text)
            self._play(done, text)

    def _drop_unused(self):
        """Sentences made ahead that will not be said after all (a donation cut in): delete their files."""
        made, self.made = self.made, {}
        for ticket in made.values():
            self._forget(ticket)

    def _play(self, done, text=""):
        path, seconds = done.get("wav"), float(done.get("seconds", 0))
        levels, frame = done.get("levels") or [], float(done.get("frame") or 0.024)
        offset = float(self.settings.get("lip_sync_ms", 0)) / 1000.0
        self.player.play(path)
        self.share_sound(path)
        began = time.monotonic()
        upcoming, self.hint = for_speech(self.hint), ""
        if upcoming and upcoming not in self.made and not self._unreachable():
            try:
                self.made[upcoming] = self._make(upcoming, text)        # made while this one plays
            except (PluginError, RuntimeError):                         # stopping: nothing more is made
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

    def _tell(self, words, which=""):
        """A problem on the Log page, at most once a minute for the same reason (`which`, the sentence it was about,
        is shown with it but does not count as another reason)."""
        now = time.monotonic()
        if now - self.told.get(words, -QUIET_SECONDS) >= QUIET_SECONDS:
            self.told[words] = now
            self.log(f"{words} {which}".strip(), "warn")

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
        self._close()
        if self.tmp is not None:
            shutil.rmtree(self.tmp, ignore_errors=True)
