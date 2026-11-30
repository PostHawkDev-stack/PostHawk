"""What PostHawk sent each platform, kept per platform, so a stream that fails on one of them can be looked into.

For each platform (Kick, Twitch, YouTube) going live writes two files in the logs folder:
- stream_<platform>.log: what happened on that platform's line, in plain words. Connecting, every answer the
  platform gave (its own words), what kind of video and sound was sent (size, rate, H.264 profile and level,
  AAC), and every 10 seconds how much went out: kilobits a second, pictures a second, how far apart the
  keyframes were, whether sound and pictures kept in step, and anything odd (time going backwards, gaps,
  skipped video). Then how it ended. Each Go live adds to it; past 2 MB the older half is set aside as
  stream_<platform>.old.log.
- stream_<platform>.flv: the first 30 seconds of exactly what was sent, a video file any player (or FFmpeg's
  ffprobe) can open. It shows what was on stream. Each Go live replaces it.
The stream key never goes into either: every line passes through the platform's own key filter, and the
video file holds only the pictures and sound.

Standard library only.
"""
import struct
import threading
import time
from pathlib import Path

AUDIO, VIDEO, DATA = 8, 9, 18
RECORD_SECONDS = 30
EVERY = 10.0                        # seconds between the summary lines
LOG_LIMIT = 2_000_000               # bytes; past this the older part is set aside at the next Go live
GAP_MS = 1000                       # a jump in time bigger than this is noted
DRIFT_MS = 1000                     # sound and pictures further apart than this are noted
PROFILES = {66: "Baseline", 77: "Main", 88: "Extended", 100: "High", 110: "High 10", 122: "High 4:2:2",
            244: "High 4:4:4"}
AAC_TYPES = {1: "AAC Main", 2: "AAC LC", 3: "AAC SSR", 4: "AAC LTP", 5: "HE-AAC", 29: "HE-AAC v2"}
AAC_RATES = [96000, 88200, 64000, 48000, 44100, 32000, 24000, 22050, 16000, 12000, 11025, 8000, 7350]
VIDEO_CODECS = {7: "H.264", 12: "HEVC"}
AUDIO_CODECS = {10: "AAC", 2: "MP3"}


def file_id(platform):
    return "".join(c for c in str(platform).lower() if c.isalnum()) or "platform"


def log_path(logs, platform):
    return Path(logs) / f"stream_{file_id(platform)}.log"


def recording_path(logs, platform):
    return Path(logs) / f"stream_{file_id(platform)}.flv"


def describe_video_header(data):
    """H.264's sequence header (the decoder's settings) in words: profile and level."""
    if len(data) >= 9 and data[0] & 0x0F == 7 and data[1] == 0:
        profile, level = data[6], data[8]
        return f"H.264 {PROFILES.get(profile, f'profile {profile}')}, level {level // 10}.{level % 10}"
    return f"a video header PostHawk does not know ({len(data)} bytes)"


def describe_audio_header(data):
    """AAC's sequence header in words: kind, sample rate, channels."""
    if len(data) >= 4 and data[0] >> 4 == 10 and data[1] == 0:
        bits = int.from_bytes(data[2:4], "big")
        kind, rate, channels = bits >> 11, (bits >> 7) & 0x0F, (bits >> 3) & 0x0F
        hz = AAC_RATES[rate] if rate < len(AAC_RATES) else None
        return (f"{AAC_TYPES.get(kind, f'AAC type {kind}')}, {hz or 'unknown'} Hz, "
                f"{'stereo' if channels == 2 else 'mono' if channels == 1 else f'{channels} channels'}")
    return f"a sound header PostHawk does not know ({len(data)} bytes)"


def describe_meta(values):
    """FFmpeg's onMetaData (a list of AMF values) in words."""
    info = next((v for v in values if isinstance(v, dict)), {})
    parts = []
    if info.get("width") and info.get("height"):
        parts.append(f"{int(info['width'])}x{int(info['height'])}")
    if info.get("framerate"):
        parts.append(f"{float(info['framerate']):g} fps")
    if "videocodecid" in info:
        parts.append(VIDEO_CODECS.get(int(info["videocodecid"]), f"video codec {info['videocodecid']}"))
    if info.get("videodatarate"):
        parts.append(f"video {float(info['videodatarate']):,.0f} kbps")
    if "audiocodecid" in info:
        parts.append(AUDIO_CODECS.get(int(info["audiocodecid"]), f"sound codec {info['audiocodecid']}"))
    if info.get("audiosamplerate"):
        parts.append(f"{float(info['audiosamplerate']):g} Hz")
    if info.get("encoder"):
        parts.append(f"made by {info['encoder']}")
    return ", ".join(parts) or "no details"


class Window:
    """What went out in the last EVERY seconds."""

    def __init__(self):
        self.bytes = self.video = self.audio = 0
        self.keyframes = []
        self.gaps = []                      # ms between keyframes (the first may reach back before this time)


class StreamLog:
    """One platform's log and recording for one Go live. `private` hides the stream key (Session.private).
    Every method is safe to call from the platform's thread; a full disk or a locked file never stops the
    stream (the log just misses lines)."""

    def __init__(self, logs, platform, private=str, clock=time.monotonic, record_seconds=RECORD_SECONDS):
        self.platform = str(platform)
        self.private, self.clock, self.record_ms = private, clock, int(record_seconds * 1000)
        self.path, self.recording = log_path(logs, platform), recording_path(logs, platform)
        self.lock = threading.Lock()
        self._set_aside()
        self.flv = None
        self.recorded = False               # a recording was made this Go live (only the first connection's)
        self.connections = 0
        self.total_bytes = 0
        self.began = None
        self._new_line()

    # ---- the text log -----------------------------------------------------------------------------------
    def _set_aside(self):
        try:
            if self.path.stat().st_size > LOG_LIMIT:
                old = self.path.with_name(self.path.stem + ".old.log")
                old.unlink(missing_ok=True)
                self.path.rename(old)
        except OSError:
            pass

    def write(self, text):
        line = f"{time.strftime('%H:%M:%S')} {self.private(text)}\n"
        with self.lock:
            try:
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(line)
            except OSError:
                pass

    def start(self, what):
        """A new Go live: a heading line, then what was asked for."""
        try:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} going live on {self.platform} =====\n")
        except OSError:
            pass
        self.write(what)

    # ---- a connection -----------------------------------------------------------------------------------
    def connected(self, meta, meta_values, headers):
        """Publishing started: what is sent first. meta: FFmpeg's onMetaData as sent (bytes, or None), and
        meta_values the same read out; headers: [(kind, data)], the decoders' settings."""
        self.connections += 1
        self.began = self.clock()
        self._new_line()
        if meta_values is not None:
            self.write(f"Sent the stream's description: {describe_meta(meta_values)}.")
        else:
            self.write("No description of the stream (onMetaData) came from the encoder; none was sent.")
        kinds = {kind for kind, _ in headers}
        for kind, data in headers:
            words = describe_video_header(data) if kind == VIDEO else describe_audio_header(data)
            self.write(f"Sent the {'video' if kind == VIDEO else 'sound'} decoder's settings: {words}.")
        for kind, name in ((VIDEO, "video"), (AUDIO, "sound")):
            if kind not in kinds:
                self.write(f"PROBLEM: no {name} decoder settings were sent: players cannot start without them.")
        if not self.recorded:
            self._open_recording(meta, headers)

    def _new_line(self):
        self.window = Window()
        self.window_start = self.clock()
        self.last = {AUDIO: None, VIDEO: None}
        self.first_key = None
        self.last_key = None
        self.packets = 0
        self.odd = 0
        self.not_key_said = False

    def heard(self, values):
        """The platform said something (a command answer or a status)."""
        if not values:
            return
        name = str(values[0])
        info = next((v for v in values[1:] if isinstance(v, dict) and (v.get("code") or v.get("description"))), {})
        words = " - ".join(str(info[k]) for k in ("code", "description") if info.get(k))
        if not words:
            words = " ".join(str(v) for v in values[1:] if isinstance(v, (str, float)) and not isinstance(v, bool))
        level = str(info.get("level", "")).lower()
        mark = "PROBLEM: " if level == "error" or name == "_error" else ""
        self.write(f"{mark}{self.platform} said: {name} {words}".rstrip() + ".")

    def packet(self, kind, ts, data, keyframe):
        """One packet sent (ts: the time in the stream, in ms, as sent)."""
        self.packets += 1
        self.total_bytes += len(data)
        w = self.window
        w.bytes += len(data)
        if kind == VIDEO:
            w.video += 1
            if keyframe:
                w.keyframes.append(ts)
                if self.first_key is None:
                    self.first_key = ts
                    self.write(f"The first picture sent is a keyframe, at {ts} ms. Players can start here.")
                elif self.last_key is not None:
                    w.gaps.append(ts - self.last_key)
                self.last_key = ts
            elif self.first_key is None and not self.not_key_said:
                self.not_key_said = True
                self.write("PROBLEM: the first picture sent is not a keyframe: players must wait for one.")
        elif kind == AUDIO:
            w.audio += 1
        before = self.last.get(kind)
        if before is not None:
            if ts < before:
                self._odd(f"{'video' if kind == VIDEO else 'sound'} time went backwards ({before} -> {ts} ms)")
            elif ts - before > GAP_MS:
                self._odd(f"a gap of {ts - before} ms in the {'video' if kind == VIDEO else 'sound'} "
                          f"(at {before} ms)")
        self.last[kind] = ts
        if self.flv is not None:
            self._record(kind, ts, data)

    def tick(self, queued=0, skipped=0):
        """Called often by the platform's line: writes the summary line when one is due."""
        if self.clock() - self.window_start >= EVERY:
            self.summary(queued, skipped)

    def _odd(self, words):
        self.odd += 1
        if self.odd <= 20:
            self.write(f"PROBLEM: {words}.")
        elif self.odd == 21:
            self.write("More of these follow; only the first 20 are written.")

    def summary(self, queued=0, skipped=0):
        """The last EVERY seconds in one line."""
        now = self.clock()
        seconds = max(0.001, now - self.window_start)
        w = self.window
        parts = [f"Sent {w.bytes * 8 / 1000 / seconds:,.0f} kbps",
                 f"{w.video / seconds:.1f} pictures/s", f"{w.audio / seconds:.1f} sound packets/s"]
        if w.gaps:
            parts.append(f"keyframes every {sum(w.gaps) / len(w.gaps) / 1000:.1f} s "
                         f"(longest {max(w.gaps) / 1000:.1f} s)")
        elif w.keyframes:
            parts.append("the first keyframe")
        else:
            parts.append("NO keyframe in this time")
        v, a = self.last[VIDEO], self.last[AUDIO]
        if v is not None and a is not None:
            parts.append(f"sound {a - v:+d} ms from the pictures")
        if queued:
            parts.append(f"{queued // 1024:,} KB waiting to go out")
        if skipped:
            parts.append(f"video skipped {skipped} time(s) so far (the line was too slow)")
        problems = []
        if w.video == 0:
            problems.append("no pictures went out in this time")
        elif not w.keyframes:
            problems.append("no keyframe went out in this time (a player that joins cannot start)")
        if w.audio == 0:
            problems.append("no sound went out in this time")
        if v is not None and a is not None and abs(a - v) > DRIFT_MS:
            problems.append("sound and pictures are out of step")
        line = ", ".join(parts) + "."
        if problems:
            line = "PROBLEM: " + "; ".join(problems) + ". " + line
        self.write(line)
        self.window = Window()
        self.window_start = now

    def ended(self, why, sent_bytes=None):
        """This connection is over (dropped, refused or stopped)."""
        if self.began is not None:
            minutes, seconds = divmod(int(self.clock() - self.began), 60)
            sent = f"{(sent_bytes if sent_bytes is not None else self.total_bytes) / 1e6:,.1f} MB"
            self.write(f"The line closed after {minutes}:{seconds:02d}, {sent} sent: {why}")
            self.began = None
        else:
            self.write(why)
        self._close_recording()

    # ---- the recording ------------------------------------------------------------------------------------
    def _open_recording(self, meta, headers):
        try:
            self.flv = open(self.recording, "wb")
            kinds = {kind for kind, _ in headers}
            flags = (4 if AUDIO in kinds else 0) | (1 if VIDEO in kinds else 0)
            self.flv.write(b"FLV\x01" + bytes([flags]) + struct.pack(">I", 9) + b"\x00\x00\x00\x00")
            self._recorded_bytes = 0
            if meta:
                self._tag(DATA, 0, meta)
            for kind, data in headers:
                self._tag(kind, 0, data)
        except OSError as e:
            self.flv = None
            self.write(f"The recording {self.recording.name} could not be written ({e}).")

    def _tag(self, kind, ts, data):
        head = bytes([kind]) + len(data).to_bytes(3, "big") + (ts & 0xFFFFFF).to_bytes(3, "big") \
            + bytes([(ts >> 24) & 0xFF]) + b"\x00\x00\x00"
        self.flv.write(head + data + struct.pack(">I", 11 + len(data)))
        self._recorded_bytes += 11 + len(data) + 4

    def _record(self, kind, ts, data):
        try:
            if ts >= self.record_ms:
                self._close_recording()
                return
            self._tag(kind, ts, data)
        except OSError as e:
            self.write(f"The recording stopped: it could not be written ({e}).")
            self._close_recording(quiet=True)

    def _close_recording(self, quiet=False):
        if self.flv is None:
            return
        try:
            self.flv.close()
        except OSError:
            pass
        self.flv = None
        self.recorded = True
        if not quiet:
            self.write(f"Saved what was sent first ({self.record_ms // 1000} s at most, "
                       f"{self._recorded_bytes / 1e6:,.1f} MB) as {self.recording.name}, in the logs folder.")

