"""ElevenLabs voice: ElevenLabs' online voices, with your own account and API key, and real lip sync for the avatar.

Nothing to install: ElevenLabs is reached with PostHawk's own small web client (posthawk/web.py), through the
funnel (self.connect), only to the address in plugin.json, only while you have approved it and the funnel is
open, and logged in logs/network.log. The API key goes in a request header, never into an address or a log.

ElevenLabs is asked for plain 16-bit sound at 24,000 samples a second ("pcm_24000"), so no FFmpeg is needed: the
sound is written straight into a WAV file and measured for the mouth here.

Playing works exactly like the Edge and Kokoro voices: Windows' own sound player, the sound handed to the
Studio's mixer as it starts (share_sound), the "mouth" message for the avatar while it plays, and the next
sentence made while the current one plays (prepare). cancel() silences it at once. One request at a time.

When the funnel is closed (or ElevenLabs refuses, for example when the month's credits have run out) a sentence
is skipped and the reason goes on the Log page once a minute, in plain words; nothing is retried behind your back.
"""
import array
import io
import itertools
import math
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import wave
from concurrent.futures import ThreadPoolExecutor, TimeoutError as Waiting
from pathlib import Path

from posthawk.funnel import Blocked
from posthawk.plugins import PluginError, Voice
from posthawk.textutil import for_speech
from posthawk.web import JsonClient, WebError

HOST = "api.elevenlabs.io"
SERVICE = (HOST, 443)
RATE = 24000                                    # "pcm_24000": 24,000 samples a second
FRAME_SECONDS = 0.024                           # one mouth value per 24 milliseconds of sound
QUIET_SECONDS = 60.0                            # the same problem goes on the Log page at most once a minute
VOICE_ID = re.compile(r"[A-Za-z0-9]{10,40}")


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


# ---- the sound -----------------------------------------------------------------------------------
def samples_of(audio):
    """ElevenLabs' answer as 16-bit samples: plain little-endian mono for pcm_*, or a WAV file if it sent one."""
    if audio[:4] == b"RIFF":
        with wave.open(io.BytesIO(audio), "rb") as w:
            if w.getsampwidth() != 2:
                return array.array("h")
            raw, channels = w.readframes(w.getnframes()), w.getnchannels()
        out = array.array("h", raw[:len(raw) // 2 * 2])
        if sys.byteorder == "big":
            out.byteswap()
        return out[::channels] if channels > 1 else out
    out = array.array("h", audio[:len(audio) // 2 * 2])
    if sys.byteorder == "big":
        out.byteswap()
    return out


def louder(samples, volume):
    """The samples at `volume` (0 to 1)."""
    v = min(max(float(volume), 0.0), 1.0)
    if v >= 1.0:
        return samples
    return array.array("h", (int(s * v) for s in samples))


def loudness(samples, rate=RATE, frame=FRAME_SECONDS, span_db=22.0, floor_db=-52.0):
    """How wide the mouth should be: one number (0 closed to 1 wide open) per `frame` seconds of sound
    (the same measure as the Kokoro and Edge voices')."""
    n = max(1, int(round(rate * frame)))
    count = len(samples) // n
    if count == 0:
        return []
    scale = 1.0 / (32768.0 * 32768.0 * n)
    dbs = []
    for i in range(count):
        part = samples[i * n:(i + 1) * n]
        dbs.append(10.0 * math.log10(sum(x * x for x in part) * scale + 1e-12))
    voiced = sorted(d for d in dbs if d > floor_db)
    if not voiced:
        return [0.0] * count
    k = (len(voiced) - 1) * 0.92
    lo, hi = math.floor(k), math.ceil(k)
    ref = voiced[lo] + (voiced[hi] - voiced[lo]) * (k - lo)
    return [0.0 if d <= floor_db else round(min(max((d - (ref - span_db)) / span_db, 0.0), 1.0) ** 0.9, 3)
            for d in dbs]


def plain_problem(e):
    """What ElevenLabs' refusal means, in plain words, with its own words after."""
    own = str(e).partition(": ")[2] if ": " in str(e) else ""
    reasons = " ".join(getattr(e, "reasons", []) or []).lower()
    status = getattr(e, "status", 0)
    if "quota" in reasons or "credits" in own.lower():
        words = "your ElevenLabs credits have run out (they refill each month, or with a bigger plan)"
    elif status == 401:
        words = "ElevenLabs did not accept the API key (check it in this plugin's Settings)"
    elif status == 404 or "voice_not_found" in reasons:
        words = "ElevenLabs does not know this Voice ID (copy it again from ElevenLabs)"
    elif status == 422 or status == 400:
        words = "ElevenLabs did not accept the request (the model may not be on your plan, or a setting is off)"
    elif status == 429:
        words = "ElevenLabs is busy or too many sentences were asked at once (it tries again with the next one)"
    elif status:
        words = f"ElevenLabs answered {status}"
    else:
        words = "no proper answer came from ElevenLabs"
    return f"{words}. ElevenLabs said: {own}" if own else f"{words}."


class Plugin(Voice):
    client = None
    maker = None
    player = None
    tmp = None
    tls = True                                  # the tests use a pretend ElevenLabs on this computer, unencrypted
    make_player = staticmethod(windows_player)  # the tests swap in a silent stand-in
    shares_sound = True
    mouth_per_second = 30
    tail_seconds = 0.12

    def start(self):
        s = self.settings
        key = str(s.get("api_key", "")).strip()
        if not key:
            raise PluginError("Paste your ElevenLabs API key into this plugin's Settings (in ElevenLabs: your profile, "
                              "API Keys, Create).")
        self._voice_id()
        self.hush = threading.Event()
        self.hint = ""
        self.last = ""                          # the sentence said before (for "Smooth between sentences")
        self.made = {}                          # sentence -> its sound being made ahead
        self.told = {}                          # problem -> when it last went on the Log page
        self.characters = 0
        self.numbers = itertools.count(1)
        self.player = self.make_player()
        self.tmp = Path(tempfile.mkdtemp(prefix="posthawk_voice_"))
        self.client = JsonClient(self.connect, HOST, 443, tls=self.tls, timeout=30, headers={"xi-api-key": key})
        self.maker = ThreadPoolExecutor(1, thread_name_prefix="elevenlabs")
        self.status(f"ready: {self._voice_id()} ({s.get('model', '')})")
        self.log(f"The ElevenLabs voice is ready ({s.get('model', '')}). It speaks only while the funnel is open and "
                 "ElevenLabs is approved on the Internet page; each sentence uses your ElevenLabs credits.", "good")
        why = self.can_reach(*SERVICE)
        if why:
            self._tell(f"For now it cannot speak: {why}.")

    def _voice_id(self):
        voice = str(self.settings.get("voice_id", "")).strip()
        if not voice:
            raise PluginError("Put a Voice ID in this plugin's Settings (in ElevenLabs: My Voices, the voice's menu, "
                              "Copy voice ID).")
        if not VOICE_ID.fullmatch(voice):
            raise PluginError(f"The Voice ID \"{voice[:40]}\" does not look like one: it is about 20 letters and "
                              "numbers, not the voice's name (in ElevenLabs: My Voices, the voice's menu, Copy voice ID).")
        return voice

    # ---- speaking --------------------------------------------------------------------------
    def prepare(self, text):
        self.hint = text

    def speak(self, text):
        text = for_speech(text)
        if not text or self.stopping or self.maker is None:
            return
        self.hush.clear()
        job = self.made.pop(text, None)
        self._drop_unused()
        if job is None:
            why = self.can_reach(*SERVICE)
            if why:
                self.status(f"silent: {why}")
                return self._tell(f"A sentence was skipped: {why}.")
            job = self._make(text, self.last)
        done = self._wait(job)
        if done is None:
            return
        if done.get("problem"):
            words = text if len(text) <= 80 else text[:77] + "..."
            self.status(f"silent: {done['problem'][:60]}")
            return self._tell(f"A sentence was skipped: {done['problem']}", f'("{words}")')
        self.last = text
        self.status(f"ready: {self.settings.get('voice_id', '')} ({self.characters:,} characters this show)")
        self._play(done, text)

    def _make(self, text, before=""):
        return self.maker.submit(self._fetch, text, before, for_speech(self.hint) if self.hint != text else "")

    def _fetch(self, text, before, after):
        """In the maker's thread: one sentence from ElevenLabs, as a WAV file and its mouth levels."""
        s = self.settings
        try:
            voice = self._voice_id()
        except PluginError as e:
            return {"problem": str(e)}
        body = {"text": text, "model_id": str(s.get("model", "eleven_flash_v2_5")),
                "voice_settings": {"stability": _between(s.get("stability", 0.5), 0, 1),
                                   "similarity_boost": _between(s.get("similarity", 0.75), 0, 1),
                                   "style": _between(s.get("style", 0), 0, 100) / 100.0,
                                   "speed": _between(s.get("speed", 1.0), 0.7, 1.2),
                                   "use_speaker_boost": True}}
        if s.get("smooth"):
            if before:
                body["previous_text"] = before
            if after:
                body["next_text"] = after
        try:
            audio = self.client.post_raw(f"/v1/text-to-speech/{voice}", body, {"output_format": "pcm_24000"})
        except Blocked as e:
            return {"problem": str(e)}
        except WebError as e:
            return {"problem": plain_problem(e)}
        except OSError as e:
            return {"problem": f"ElevenLabs could not be reached ({e})."}
        self.characters += len(text)
        samples = samples_of(audio)
        if not samples or not any(samples):
            return {"problem": "ElevenLabs sent no sound back."}
        path = self.tmp / f"{next(self.numbers)}.wav"
        loud = louder(samples, float(s.get("volume", 100)) / 100.0)
        if sys.byteorder == "big":
            loud = array.array("h", loud)
            loud.byteswap()
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(loud.tobytes())
        return {"wav": str(path), "seconds": len(samples) / RATE, "frame": FRAME_SECONDS,
                "levels": loudness(samples)}

    def _wait(self, job, timeout=60.0):
        """The finished sentence, or None if it was cancelled (or took too long). Keeps the mouth shut meanwhile."""
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            if self._quiet():
                self._forget(job)
                return None
            try:
                return job.result(timeout=0.1)
            except Waiting:
                self.emit("mouth", {"level": 0.0})
        self._forget(job)
        return {"problem": "ElevenLabs took more than a minute to answer."}

    def _tell(self, words, which=""):
        """A problem on the Log page, at most once a minute for the same reason (`which`, the sentence it was about,
        is shown with it but does not count as another reason)."""
        now = time.monotonic()
        if now - self.told.get(words, -QUIET_SECONDS) >= QUIET_SECONDS:
            self.told[words] = now
            self.log(f"{words} {which}".strip(), "warn")

    def _drop_unused(self):
        made, self.made = self.made, {}
        for job in made.values():
            self._forget(job)

    def _forget(self, job):
        """A sentence that will not be played: its file goes as soon as it is made."""
        def tidy(f):
            if not f.cancelled() and f.exception() is None:
                self._delete((f.result() or {}).get("wav"))
        job.add_done_callback(tidy)

    def _play(self, done, text):
        path, seconds = done.get("wav"), float(done.get("seconds", 0))
        levels, frame = done.get("levels") or [], float(done.get("frame") or FRAME_SECONDS)
        offset = float(self.settings.get("lip_sync_ms", 0)) / 1000.0
        self.player.play(path)
        self.share_sound(path)
        began = time.monotonic()
        upcoming, self.hint = for_speech(self.hint), ""
        if upcoming and upcoming not in self.made and not self.can_reach(*SERVICE):
            try:
                self.made[upcoming] = self._make(upcoming, text)
            except RuntimeError:                # stopping: the maker takes no more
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
        if self.client is not None:
            self.client.close(for_good=True)
        maker, self.maker = self.maker, None
        if maker is not None:
            maker.shutdown(wait=False, cancel_futures=True)
        if getattr(self, "characters", 0):
            self.log(f"ElevenLabs made {self.characters:,} characters of speech this time.")
            self.characters = 0
        if self.tmp is not None:
            shutil.rmtree(self.tmp, ignore_errors=True)


def _between(value, low, high):
    try:
        return min(max(float(value), low), high)
    except (TypeError, ValueError):
        return low
