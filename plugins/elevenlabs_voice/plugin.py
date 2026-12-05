"""ElevenLabs voice: ElevenLabs' online voices, with your own account and API key, and real lip sync for the avatar.

Nothing to install: ElevenLabs is reached with PostHawk's own small web client (posthawk/web.py), through the
funnel (self.connect), only to the address in plugin.json, only while you have approved it and the funnel is
open, and logged in logs/network.log. The API key goes in a request header, never into an address or a log.

ElevenLabs is asked for plain 16-bit sound at 24,000 samples a second ("pcm_24000"), so no FFmpeg is needed: the
sound is written straight into a WAV file and measured for the mouth here.

Playing the file, moving the avatar's mouth, making the next sentence while this one plays, falling silent at
once on cancel() and saying why a sentence was skipped are the same for every voice: posthawk/voice_base.py.
This voice has no helper program, so its sentences are made on a thread of its own, one request at a time.

When the funnel is closed (or ElevenLabs refuses, for example when the month's credits have run out) a sentence
is skipped and the reason goes on the Log page once a minute, in plain words; nothing is retried behind your back.
"""
import array
import io
import itertools
import re
import sys
import time
import wave
from concurrent.futures import ThreadPoolExecutor, TimeoutError as Waiting

from posthawk import voice_sound
from posthawk.funnel import Blocked
from posthawk.plugins import PluginError
from posthawk.textutil import for_speech
from posthawk.voice_base import SpokenVoice
from posthawk.voice_sound import FRAME_SECONDS
from posthawk.web import JsonClient, WebError

HOST = "api.elevenlabs.io"
SERVICE = (HOST, 443)
RATE = 24000                                    # "pcm_24000": 24,000 samples a second
VOICE_ID = re.compile(r"[A-Za-z0-9]{10,40}")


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


def loudness(samples, rate=RATE):
    """The mouth levels of 16-bit sound (the measure every voice shares, posthawk/voice_sound.py)."""
    return voice_sound.loudness(samples, rate, full=32768.0)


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


class Plugin(SpokenVoice):
    client = None
    maker = None
    service = SERVICE
    tls = True                                  # the tests use a pretend ElevenLabs on this computer, unencrypted

    def start(self):
        s = self.settings
        key = str(s.get("api_key", "")).strip()
        if not key:
            raise PluginError("Paste your ElevenLabs API key into this plugin's Settings (in ElevenLabs: your profile, "
                              "API Keys, Create).")
        self._voice_id()
        self._begin()
        self.characters = 0
        self.numbers = itertools.count(1)
        self._workroom()
        self.client = JsonClient(self.connect, HOST, 443, tls=self.tls, timeout=30, headers={"xi-api-key": key})
        self.maker = ThreadPoolExecutor(1, thread_name_prefix="elevenlabs")
        self.status(f"ready: {self._voice_id()} ({s.get('model', '')})")
        self.log(f"The ElevenLabs voice is ready ({s.get('model', '')}). It speaks only while the funnel is open and "
                 "ElevenLabs is approved on the Internet page; each sentence uses your ElevenLabs credits.", "good")
        why = self._unreachable()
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

    # ---- making a sentence (the rest of speaking is posthawk/voice_base.py) ------------------
    def _ready(self):
        return self.maker is not None

    def _on_problem(self, problem):
        self.status(f"silent: {problem[:60]}")

    def _on_spoken(self, text):
        self.status(f"ready: {self.settings.get('voice_id', '')} ({self.characters:,} characters this show)")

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

    def _collect(self, job, timeout=60.0):
        """The finished sentence, or None if it was cancelled meanwhile. Keeps the mouth shut while waiting."""
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            if self._still_making():
                self._forget(job)
                return None
            try:
                return job.result(timeout=0.1)
            except Waiting:
                pass
        self._forget(job)
        return {"problem": "ElevenLabs took more than a minute to answer."}

    def _forget(self, job):
        """A sentence that will not be played: its file goes as soon as it is made."""
        def tidy(f):
            if not f.cancelled() and f.exception() is None:
                self._delete((f.result() or {}).get("wav"))
        job.add_done_callback(tidy)

    # ---- stopping ----------------------------------------------------------------------------
    def _close(self):
        if self.client is not None:
            self.client.close(for_good=True)
        maker, self.maker = self.maker, None
        if maker is not None:
            maker.shutdown(wait=False, cancel_futures=True)
        if getattr(self, "characters", 0):
            self.log(f"ElevenLabs made {self.characters:,} characters of speech this time.")
            self.characters = 0


def _between(value, low, high):
    try:
        return min(max(float(value), low), high)
    except (TypeError, ValueError):
        return low
