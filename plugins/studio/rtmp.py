"""Sending the stream out: FLV in (from FFmpeg, on this computer), RTMP out (one line per platform).

Standard library only, so the stream leaves PostHawk through the funnel like everything else:
    FFmpeg --FLV over a local port--> FlvReader --> Fanout --> Session (Kick) --RTMPS, through the funnel-->
                                                         \\--> Session (Twitch) --> ...
One encode feeds every platform. Each platform has its own line and its own thread: if one is slow or
drops, the others go on, and that one reconnects by itself.

The RTMP parts follow Adobe's "Real-Time Messaging Protocol (RTMP) specification" (handshake, chunks,
the connect / createStream / publish commands) and its AMF0 format for the commands' values.
"""
import os
import re
import socket
import ssl
import struct
import threading
import time
from collections import deque
from urllib.parse import urlsplit

# ---- AMF0: how RTMP writes command values ---------------------------------------------------------------
_END = b"\x00\x00\x09"


def amf_encode(*values):
    return b"".join(_amf_one(v) for v in values)


def _amf_one(v):
    if v is None:
        return b"\x05"
    if isinstance(v, bool):
        return b"\x01" + (b"\x01" if v else b"\x00")
    if isinstance(v, (int, float)):
        return b"\x00" + struct.pack(">d", float(v))
    if isinstance(v, str):
        raw = v.encode("utf-8")
        if len(raw) < 65536:
            return b"\x02" + struct.pack(">H", len(raw)) + raw
        return b"\x0c" + struct.pack(">I", len(raw)) + raw
    if isinstance(v, dict):
        out = bytearray(b"\x03")
        for key, value in v.items():
            name = str(key).encode("utf-8")
            out += struct.pack(">H", len(name)) + name + _amf_one(value)
        return bytes(out + _END)
    if isinstance(v, (list, tuple)):
        return b"\x0a" + struct.pack(">I", len(v)) + b"".join(_amf_one(x) for x in v)
    raise TypeError(f"AMF0 cannot hold a {type(v).__name__}")


def amf_decode(data):
    """Every value in `data`, in order. Unknown kinds end the list (what came before is kept)."""
    values, pos = [], 0
    while pos < len(data):
        try:
            value, pos = _amf_read(data, pos)
        except (ValueError, IndexError, struct.error):
            break
        values.append(value)
    return values


def _amf_read(d, p):
    kind = d[p]
    p += 1
    if kind == 0:
        return struct.unpack(">d", d[p:p + 8])[0], p + 8
    if kind == 1:
        return d[p] != 0, p + 1
    if kind == 2:
        n = struct.unpack(">H", d[p:p + 2])[0]
        return d[p + 2:p + 2 + n].decode("utf-8", "replace"), p + 2 + n
    if kind == 12:
        n = struct.unpack(">I", d[p:p + 4])[0]
        return d[p + 4:p + 4 + n].decode("utf-8", "replace"), p + 4 + n
    if kind in (3, 8):                                  # object, or "ECMA array" (a count, then the same)
        if kind == 8:
            p += 4
        out = {}
        while True:
            if d[p:p + 3] == _END:
                return out, p + 3
            n = struct.unpack(">H", d[p:p + 2])[0]
            if p + 2 + n > len(d):
                raise ValueError("cut short")
            key = d[p + 2:p + 2 + n].decode("utf-8", "replace")
            out[key], p = _amf_read(d, p + 2 + n)
    if kind in (5, 6):
        return None, p
    if kind == 10:
        n = struct.unpack(">I", d[p:p + 4])[0]
        p += 4
        out = []
        for _ in range(n):
            value, p = _amf_read(d, p)
            out.append(value)
        return out, p
    if kind == 11:                                      # a date: milliseconds, then a time zone
        return struct.unpack(">d", d[p:p + 8])[0], p + 10
    raise ValueError(f"unknown AMF0 kind {kind}")


# ---- FLV: what FFmpeg sends us ------------------------------------------------------------------------
AUDIO, VIDEO, DATA = 8, 9, 18


class FlvReader:
    """Turns the bytes of an FLV stream into its tags: (kind, timestamp in ms, data)."""

    def __init__(self):
        self.buf = bytearray()
        self.header_done = False

    def feed(self, data):
        self.buf += data
        tags = []
        if not self.header_done:
            if len(self.buf) < 9:
                return tags
            if self.buf[:3] != b"FLV":
                raise ValueError("this is not an FLV stream")
            skip = struct.unpack(">I", self.buf[5:9])[0] + 4         # the header, then "previous tag size" 0
            if len(self.buf) < skip:
                return tags
            del self.buf[:skip]
            self.header_done = True
        while len(self.buf) >= 11:
            size = int.from_bytes(self.buf[1:4], "big")
            if len(self.buf) < 11 + size + 4:
                break
            kind = self.buf[0] & 0x1F
            ts = int.from_bytes(self.buf[4:7], "big") | (self.buf[7] << 24)
            tags.append((kind, ts, bytes(self.buf[11:11 + size])))
            del self.buf[:11 + size + 4]
        return tags


def is_keyframe(kind, data):
    return kind == VIDEO and len(data) > 0 and data[0] >> 4 == 1


def is_header(kind, data):
    """H.264's and AAC's "sequence headers": a new viewer's decoder needs them before anything else."""
    if kind == VIDEO:
        return len(data) > 1 and data[0] & 0x0F == 7 and data[1] == 0
    if kind == AUDIO:
        return len(data) > 1 and data[0] >> 4 == 10 and data[1] == 0
    return False


# ---- where a platform wants the stream --------------------------------------------------------------------
def parse_server(url, default_app):
    """'rtmps://host[:port]/app' -> (tls, host, port, app). Raises ValueError in plain words."""
    text = str(url or "").strip()
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        raise ValueError(f"the server address \"{text}\" is not understood")
    scheme = parts.scheme.lower()
    if scheme not in ("rtmp", "rtmps") or not parts.hostname:
        raise ValueError(f"the server address should start with rtmps:// (it is \"{text}\")")
    tls = scheme == "rtmps"
    app = parts.path.strip("/") or default_app
    return tls, parts.hostname.lower(), port or (443 if tls else 1935), app


class RtmpError(Exception):
    pass


# ---- RTMP: chunks ---------------------------------------------------------------------------------------
class Chunks:
    """Writes RTMP messages as chunks, and reads chunks back into whole messages (both directions of one
    line). `send(bytes)` writes to the line; incoming bytes go to `take(bytes)`, which returns the messages
    that are now complete: (type, stream id, timestamp, payload)."""

    def __init__(self, send):
        self._send = send
        self.out_size = 128
        self.in_size = 128
        self._in = bytearray()
        self._state = {}

    def write(self, csid, mtype, sid, ts, payload):
        ts &= 0xFFFFFFFF
        long_ts = ts >= 0xFFFFFF
        out = bytearray()
        size = len(payload)
        pos = 0
        while True:
            if pos == 0:
                out.append(csid)
                out += (0xFFFFFF if long_ts else ts).to_bytes(3, "big") + size.to_bytes(3, "big")
                out.append(mtype)
                out += int(sid).to_bytes(4, "little")
            else:
                out.append(0xC0 | csid)
            if long_ts:
                out += ts.to_bytes(4, "big")
            out += payload[pos:pos + self.out_size]
            pos += self.out_size
            if pos >= size:
                break
        self._send(bytes(out))

    def take(self, data):
        self._in += data
        messages = []
        while True:
            got = self._one()
            if got is None:
                return messages
            if got is not True:
                messages.append(got)

    def _one(self):
        b = self._in
        if not b:
            return None
        fmt, csid, pos = b[0] >> 6, b[0] & 0x3F, 1
        if csid == 0:
            if len(b) < 2:
                return None
            csid, pos = 64 + b[1], 2
        elif csid == 1:
            if len(b) < 3:
                return None
            csid, pos = 64 + b[1] + 256 * b[2], 3
        st = self._state.get(csid) or {"ts": 0, "delta": 0, "len": 0, "type": 0, "sid": 0, "long": False,
                                       "buf": bytearray()}
        size = (11, 7, 3, 0)[fmt]
        if len(b) < pos + size:
            return None
        head = b[pos:pos + size]
        pos += size
        length, mtype, sid = st["len"], st["type"], st["sid"]
        if fmt <= 2:
            field = int.from_bytes(head[0:3], "big")
            long_ts = field == 0xFFFFFF
        else:
            field, long_ts = None, st["long"]
        if fmt <= 1:
            length, mtype = int.from_bytes(head[3:6], "big"), head[6]
        if fmt == 0:
            sid = int.from_bytes(head[7:11], "little")
        if long_ts:
            if len(b) < pos + 4:
                return None
            long_value = int.from_bytes(b[pos:pos + 4], "big")
            pos += 4
            if field is not None:
                field = long_value
        continuing = fmt == 3 and len(st["buf"]) > 0
        take = min(self.in_size, length - (len(st["buf"]) if continuing else 0))
        if len(b) < pos + take:
            return None
        # the whole chunk is here: now change the state
        new = dict(st)
        if not continuing:
            new["buf"] = bytearray()
            if fmt == 0:
                new["ts"] = field
            elif fmt in (1, 2):
                new["delta"] = field
                new["ts"] = (st["ts"] + field) & 0xFFFFFFFF
            else:
                new["ts"] = (st["ts"] + st["delta"]) & 0xFFFFFFFF
        new.update(len=length, type=mtype, sid=sid, long=long_ts)
        new["buf"] += b[pos:pos + take]
        del b[:pos + take]
        self._state[csid] = new
        if len(new["buf"]) >= length:
            payload, new["buf"] = bytes(new["buf"]), bytearray()
            if mtype == 1 and len(payload) >= 4:            # the other side's chunk size, used from now on
                self.in_size = max(1, int.from_bytes(payload[:4], "big") & 0x7FFFFFFF)
            return mtype, sid, new["ts"], payload
        return True


# ---- RTMP: publishing one stream ---------------------------------------------------------------------------
CSID_CONTROL, CSID_COMMAND, CSID_AUDIO, CSID_DATA, CSID_VIDEO = 2, 3, 4, 5, 6
OUT_CHUNK = 4096


class Publisher:
    """One RTMP line to one platform: handshake, connect, createStream, publish, then the stream.
    `conn` is an open connection (from the funnel): send(bytes), recv(n), settimeout(s), close()."""

    def __init__(self, conn, host, port, app, key, tls, timeout=15.0):
        self.conn, self.host, self.port, self.app, self.key = conn, host, port, app, key
        scheme = "rtmps" if tls else "rtmp"
        default = 443 if tls else 1935
        self.tc_url = f"{scheme}://{host}{'' if port == default else f':{port}'}/{app}"
        self.timeout = timeout
        self.chunks = Chunks(self._send)
        self.sid = 0
        self.window = 0
        self.received = 0
        self.acked = 0
        self.sent = 0
        self.statuses = []
        self.heard = None                       # heard(values): told of every command the server sends

    def _send(self, data):
        self.conn.send(data)
        self.sent += len(data)

    # ---- starting ------------------------------------------------------------------------------------
    def start(self):
        self.conn.settimeout(self.timeout)
        self._handshake()
        self.chunks.write(CSID_CONTROL, 1, 0, 0, struct.pack(">I", OUT_CHUNK))       # our chunk size
        self.chunks.out_size = OUT_CHUNK
        self._command(0, "connect", 1, {"app": self.app, "type": "nonprivate",
                                        "flashVer": "FMLE/3.0 (compatible; FMSc/1.0)", "swfUrl": self.tc_url,
                                        "tcUrl": self.tc_url})
        self._wait_result(1, "connecting")
        self._command(0, "releaseStream", 2, None, self.key)
        self._command(0, "FCPublish", 3, None, self.key)
        self._command(0, "createStream", 4, None)
        values = self._wait_result(4, "making the stream")
        self.sid = int(values[3]) if len(values) > 3 and isinstance(values[3], float) else 1
        self._command(self.sid, "publish", 5, None, self.key, "live")
        self._wait_status("NetStream.Publish.Start", "starting to publish")

    def _handshake(self):
        c1 = struct.pack(">II", int(time.time()) & 0xFFFFFFFF, 0) + os.urandom(1528)
        self._send(b"\x03" + c1)
        got = self._read_exactly(1 + 1536 + 1536)
        if got[0] != 3:
            raise RtmpError(f"the server answered the handshake with version {got[0]}, not RTMP's 3")
        self._send(got[1:1537])                                                      # C2: S1, echoed

    def _read_exactly(self, n):
        out = bytearray()
        while len(out) < n:
            data = self.conn.recv(n - len(out))
            if not data:
                raise RtmpError("the server closed the line during the handshake")
            out += data
        self.received += len(out)
        return bytes(out)

    def _command(self, sid, name, txn, *args):
        self.chunks.write(CSID_COMMAND, 20, sid, 0, amf_encode(name, float(txn), *args))

    def _wait(self, wanted, what):
        end = time.monotonic() + self.timeout
        while time.monotonic() < end:
            data = self.conn.recv(65536)
            if not data:
                raise RtmpError(f"the server closed the line while {what}")
            for found in self._handle(data):
                got = wanted(found)
                if got is not None:
                    return got
        raise RtmpError(f"no answer from the server while {what}")

    def _wait_result(self, txn, what):
        def wanted(values):
            if len(values) >= 2 and values[1] == float(txn):
                if values[0] == "_result":
                    return values
                if values[0] == "_error":
                    raise RtmpError(f"the server said no while {what}: {_describe(values)}")
            return None
        return self._wait(wanted, what)

    def _wait_status(self, code, what):
        def wanted(values):
            if values and values[0] == "onStatus":
                info = next((v for v in values[1:] if isinstance(v, dict)), {})
                if info.get("code") == code:
                    return values
                if str(info.get("level", "")).lower() == "error":
                    raise RtmpError(f"the server said no while {what}: {_describe(values)}")
            elif len(values) >= 2 and values[0] == "_error":
                raise RtmpError(f"the server said no while {what}: {_describe(values)}")
            return None
        return self._wait(wanted, what)

    # ---- what the server sends -------------------------------------------------------------------------
    def _handle(self, data):
        """Read incoming bytes; answer the control messages; return the commands (AMF0 value lists)."""
        self.received += len(data)
        commands = []
        for mtype, sid, ts, payload in self.chunks.take(data):
            if mtype == 4 and len(payload) >= 6 and payload[:2] == b"\x00\x06":          # ping: answer it
                self.chunks.write(CSID_CONTROL, 4, 0, 0, b"\x00\x07" + payload[2:6])
            elif mtype == 5 and len(payload) >= 4:
                self.window = int.from_bytes(payload[:4], "big")
            elif mtype in (20, 17):
                values = amf_decode(payload[1:] if mtype == 17 else payload)
                commands.append(values)
                if self.heard is not None:
                    self.heard(values)
                if values and values[0] == "onStatus":
                    info = next((v for v in values[1:] if isinstance(v, dict)), {})
                    self.statuses.append(str(info.get("code", "")))
                    if str(info.get("level", "")).lower() == "error" and self.sid:
                        raise RtmpError(f"the server stopped the stream: {_describe(values)}")
        if self.window and self.received - self.acked >= self.window // 2:
            self.acked = self.received
            self.chunks.write(CSID_CONTROL, 3, 0, 0, struct.pack(">I", self.received & 0xFFFFFFFF))
        return commands

    def poll(self, waiting):
        """Read what the server sent meanwhile, without waiting. waiting(): True if bytes have arrived."""
        while waiting():
            self.conn.settimeout(0.2)
            try:
                data = self.conn.recv(65536)
            except (TimeoutError, socket.timeout, ssl.SSLWantReadError, BlockingIOError):
                data = None
            finally:
                self.conn.settimeout(self.timeout)
            if data is None:
                return
            if not data:
                raise RtmpError("the server closed the line")
            self._handle(data)

    # ---- the stream -----------------------------------------------------------------------------------------
    def send_meta(self, data):
        """FFmpeg's "onMetaData" (the size, rate and codecs of the stream), as RTMP's @setDataFrame."""
        self.chunks.write(CSID_DATA, DATA, self.sid, 0, amf_encode("@setDataFrame") + data)

    def send(self, kind, ts, data):
        self.chunks.write(CSID_AUDIO if kind == AUDIO else CSID_VIDEO, kind, self.sid, ts, data)

    def close(self):
        try:
            if self.sid:
                self._command(0, "FCUnpublish", 6, None, self.key)
                self._command(0, "deleteStream", 7, None, float(self.sid))
        except (OSError, RtmpError):
            pass
        try:
            self.conn.close()
        except Exception:
            pass


def _describe(values):
    for v in values:
        if isinstance(v, dict) and (v.get("description") or v.get("code")):
            return str(v.get("description") or v.get("code"))
    return " ".join(str(v) for v in values if isinstance(v, str))[:200] or "no reason given"


class Redo(Exception):
    """You pressed Reconnect."""


# ---- one platform's line, kept going --------------------------------------------------------------------------
QUEUE_BYTES = 6 * 1024 * 1024           # about 8 seconds at 6000 kbps; more and the line is too slow
STEADY_SECONDS = 3.0                    # the encoder must keep pace with the clock this long before a platform connects
HOLD_MAX = 90.0                         # after this long waiting, connect anyway (and say so in the stream log)
FUNNEL_HOLD = "the funnel"              # a hold() reason starting so is waited out for as long as it lasts


def plain(e):
    """A network error in words a streamer can act on, with the computer's own words after it."""
    text = str(e) or type(e).__name__
    code = getattr(e, "winerror", None) or getattr(e, "errno", None)
    low = text.lower()
    if code == 10038 or "not a socket" in low:
        words = ("the connection was closed on this computer (usually because the funnel was closed, or "
                 "switched off and on, or an approval was withdrawn on the Internet page)")
    elif code in (10054, 104) or isinstance(e, ConnectionResetError):
        words = "the platform closed the connection"
    elif code in (10053, 32) or isinstance(e, (ConnectionAbortedError, BrokenPipeError)):
        words = "the connection was dropped on this computer or by the router"
    elif code == 11001 or "getaddrinfo" in low:
        words = "the platform's address could not be looked up (is the internet down?)"
    elif "timed out" in low or isinstance(e, (TimeoutError, socket.timeout)):
        words = "the internet was too slow to answer (it timed out)"
    else:
        return text
    return f"{words} ({text.rstrip('.')})"


HIDDEN = "(your stream key)"
# The shapes of stream keys: Twitch "live_<numbers>_<letters>", Kick "sk_<region>_<letters>", YouTube four or
# five groups of four joined by "-". Hidden wherever they turn up, whoever's they are.
KEY_SHAPED = re.compile(r"live_\d+_[A-Za-z0-9]{4,}|sk_[a-z]{2}(?:-[a-z0-9]+)*_[A-Za-z0-9_\-]{6,}"
                        r"|\b(?:[A-Za-z0-9]{4}-){3,4}[A-Za-z0-9]{4}\b", re.I)
# What each platform's own keys look like, for saying whether the key in hand looks like one. Only its shape is
# ever said, never any of its letters.
KEY_SHAPES = {"twitch": (re.compile(r"live_\d+_[A-Za-z0-9]{10,}"), "live_ then numbers, _ and letters"),
              "kick": (re.compile(r"sk_[a-z]{2}(?:-[a-z0-9]+)*_[A-Za-z0-9_\-]{10,}"), "sk_ then a region, _ and letters"),
              "youtube": (re.compile(r"(?:[A-Za-z0-9]{4}-){3,4}[A-Za-z0-9]{4}"), "groups of four joined by -")}


def key_words(platform, key):
    """Words for when a platform closes the line as publishing starts, which is what it does with a stream key
    it does not know: how long the key in hand is and whether it has the shape of that platform's keys. Nothing
    of the key itself is said."""
    bare = str(key or "").split("?")[0]
    words = (f"A platform does this when it does not know the stream key. The {platform} stream key PostHawk has "
             f"is {len(bare)} characters long")
    shape = KEY_SHAPES.get(str(platform).lower())
    if shape is not None:
        words += (f" and has the shape of a {platform} key" if shape[0].fullmatch(bare) else
                  f" and does NOT have the shape of a {platform} key ({shape[1]})")
    return words + (". Copy it again from the platform's own page and paste it into this stream's Settings (the box "
                    "shows stars, so a stray space, quotation mark or missing piece cannot be seen).")


def tidy_key(text):
    """A stream key as it was pasted, without what often comes along with it: spaces, quotation marks, a comma
    at the end, or the whole line of a settings file ("twitch_key": "the key",). Seen on the test PC
    (2026-11-29): a key copied out of data/secrets.json with its quotation marks was sent to Twitch as it was,
    and Twitch closed the line each time without saying why."""
    text = str(text or "").strip().rstrip(",").strip()
    whole_line = re.fullmatch(r"""["']?[\w .\-]+["']?\s*[:=]\s*["'](.+?)["']""", text)
    if whole_line:
        text = whole_line.group(1)
    while len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'`":
        text = text[1:-1].strip()
    return text.strip()


def hide_key(text, key):
    """text with the stream key taken out of it. A platform can send the key back in its own words (Twitch's
    "Publishing <key>." was seen on 2026-11-29), whole, cut short, or with something of its own added, so more
    than the exact key is looked for."""
    text, key = str(text), str(key or "").strip()
    bare = key.split("?")[0]
    for secret in sorted({key, bare}, key=len, reverse=True):
        if secret:
            text = re.sub(re.escape(secret), HIDDEN, text, flags=re.I)
    low = bare.lower()
    for token in sorted(set(re.findall(r"[A-Za-z0-9_\-]{8,}", text)), key=len, reverse=True):
        if token.lower() in low:                            # a piece of the key, eight characters or more
            text = text.replace(token, HIDDEN)
    return KEY_SHAPED.sub(HIDDEN, text)


class Session:
    """Keeps one platform's stream going, on its own thread: connects, publishes, sends what the Fanout
    gives it, and reconnects after a drop (waiting 2, 4, 8... up to 30 seconds).
    dial(host, port, tls) opens a connection (through the funnel); it may raise funnel.Blocked."""

    def __init__(self, name, server, key, default_app, dial, fanout, report, log=None, hold=None):
        self.name, self.key = name, str(key)
        self.hold = hold                        # hold(): words saying why not to connect yet, or "" when ready
        self.log = log                          # a streamlog.StreamLog: this platform's own log and recording
        self.tls, self.host, self.port, self.app = parse_server(server, default_app)
        self.dial, self.fanout, self.report = dial, fanout, report
        self.lock = threading.Condition()
        self.queue = deque()
        self.queued = 0
        self.ready = False                      # publishing: packets are queued for it
        self.need_key = True                    # start (or restart) at a keyframe
        self.base = None                        # the stream time this line's 0 stands for (set per connection)
        self.stopping = False
        self.redo = False                       # you pressed Reconnect
        self.words = "connecting..."
        self.live = False
        self.sent_log = deque()                 # (time, bytes) for the bitrate shown
        self.skipped = 0
        self.publisher = None
        self.thread = threading.Thread(target=self._run, name=f"stream-{name.lower()}", daemon=True)

    def start(self):
        self.thread.start()

    def private(self, text):
        """Never let the stream key into the log or the window: the key as it was given (with or without what
        follows a "?"), any piece of it a server sends back cut short or in other letters' case, and anything
        that has the shape of a platform's stream key (see hide_key)."""
        return hide_key(text, self.key)

    def _say(self, words, live=None):
        self.words = self.private(words)
        if live is not None:
            self.live = live
        self.report(self)

    # ---- fed by the Fanout's thread ---------------------------------------------------------------------
    def offer(self, kind, ts, data, keyframe):
        with self.lock:
            if not self.ready:
                return
            if self.need_key:
                if not keyframe:
                    return
                self.need_key = False
                if self.base is None:                       # a new connection starts at 0; after a skip the
                    self.base = ts                          # time goes on: Twitch and Kick never take it going back
            if self.queued > QUEUE_BYTES:                   # too slow: skip ahead to a fresh keyframe
                if self.log is not None:
                    self.log.write(f"PROBLEM: the line was too slow ({self.queued // 1024:,} KB waiting to go out): "
                                   "the waiting video was dropped, going on from the next keyframe.")
                self.queue.clear()
                self.queued = 0
                self.need_key = True
                self.skipped += 1
                return
            self.queue.append((kind, max(0, ts - self.base), data))
            self.queued += len(data)
            self.lock.notify()

    # ---- its own thread -------------------------------------------------------------------------------------
    def _run(self):
        wait = 2.0
        while not self.stopping:
            began = time.monotonic()
            try:
                self._publish()
            except Exception as e:                          # funnel refusals, network drops, RTMP errors
                if self.stopping:
                    break
                if isinstance(e, Redo):
                    self._say("reconnecting, as you asked...", live=False)
                    self._note_end("you pressed Reconnect: connecting again.")
                    wait = 2.0
                    continue
                reason = plain(e)
                at_the_start = "starting to publish" in reason or (
                    "stopped the stream" in reason and time.monotonic() - began < 15)
                if at_the_start:                            # most often: a stream key the platform does not know
                    reason = reason.rstrip(".") + ". " + key_words(self.name, self.key)
                blocked = type(e).__name__ == "Blocked"
                if time.monotonic() - began > 60:
                    wait = 2.0                              # it was live for a while: try again soon
                pause = 10.0 if blocked else wait
                self._say(f"not live: {reason.rstrip('.')}. Trying again in {int(pause)} s.", live=False)
                self._note_end(f"PROBLEM: {reason.rstrip('.')}. Trying again in {int(pause)} s.")
                end = time.monotonic() + pause
                while not self.stopping and not self.redo and time.monotonic() < end:
                    time.sleep(0.2)
                wait = min(30.0, wait * 2)
            finally:
                with self.lock:
                    self.ready = False
                    self.queue.clear()
                    self.queued = 0
                pub, self.publisher = self.publisher, None
                if pub is not None:
                    pub.close()
                if self.stopping:
                    self._note_end("you ended the stream.", pub)
        self._say("ended.", live=False)

    def _note_end(self, why, pub=None):
        if self.log is not None:
            self.log.ended(why, None if pub is None else pub.sent)

    def _publish(self):
        self.redo = False
        self._say("waiting for the encoder...")
        while not self.stopping and not self.fanout.has_headers():  # a platform must get these first
            time.sleep(0.1)
        if self.stopping:
            return
        log = self.log
        if not self._held(log):
            return
        self._say("connecting...")
        if log is not None:
            log.write(f"Connecting to {self.host}:{self.port} ({'RTMPS, encrypted' if self.tls else 'RTMP'}), "
                      "through the funnel.")
        conn = self.dial(self.host, self.port, self.tls)
        pub = self.publisher = Publisher(conn, self.host, self.port, self.app, self.key, self.tls)
        if log is not None:
            pub.heard = log.heard
        if self.stopping:
            return
        pub.start()
        meta, headers = self.fanout.starting_point()
        if log is not None:
            log.write(f"{self.name} accepted the stream (publishing to the app \"{self.app}\").")
            log.connected(meta, amf_decode(meta) if meta is not None else None, headers)
        if meta is not None:
            pub.send_meta(meta)
        for kind, data in headers:
            pub.send(kind, 0, data)
        with self.lock:
            self.queue.clear()
            self.queued = 0
            self.need_key = True
            self.base = None                                # this connection's stream starts at 0
            self.ready = True
        self._say("live.", live=True)
        waiting = getattr(conn, "waiting", None) or (lambda: False)
        last_word = time.monotonic()
        while not self.stopping:
            if self.redo:
                raise Redo()
            with self.lock:
                if not self.queue:
                    self.lock.wait(0.25)
                batch = list(self.queue)
                self.queue.clear()
                self.queued = 0
            for kind, ts, data in batch:
                pub.send(kind, ts, data)
                self.sent_log.append((time.monotonic(), len(data)))
                if log is not None:
                    log.packet(kind, ts, data, is_keyframe(kind, data))
            if log is not None:
                with self.lock:
                    queued = self.queued
                log.tick(queued, self.skipped)
            pub.poll(waiting)
            now = time.monotonic()
            while self.sent_log and self.sent_log[0][0] < now - 5:
                self.sent_log.popleft()
            if now - last_word >= 2:
                last_word = now
                kbps = sum(n for _, n in self.sent_log) * 8 / 5000
                extra = f" Too slow at times: video skipped {self.skipped} time(s)." if self.skipped else ""
                self._say(f"live, {kbps:,.0f} kbps.{extra}", live=True)

    def _held(self, log):
        """Wait while hold() gives a reason (a platform's first seconds should be steady: on 2026-11-17 YouTube
        three times took a stream started right after the show began but never showed it). False if stopped."""
        if self.hold is None:
            return True
        began, said, written = time.monotonic(), "", ""
        counted = began                                     # waiting for the funnel does not count towards HOLD_MAX
        while not self.stopping:
            why = self.hold()
            if not why:
                if said and log is not None:
                    log.write(f"Ready after {time.monotonic() - began:.0f} s of waiting: connecting now.")
                return True
            if why.startswith(FUNNEL_HOLD):
                counted = time.monotonic()
            elif time.monotonic() - counted > HOLD_MAX:
                if log is not None:
                    log.write(f"PROBLEM: still {why} after {HOLD_MAX:.0f} s: connecting anyway.")
                return True
            if why != said:
                said = why
                self._say(f"waiting: {why}...")
                kind = why.split(" (")[0]                   # a countdown is written once, not every second
                if log is not None and kind != written:
                    written = kind
                    log.write(f"Waiting before connecting: {why}.")
            time.sleep(0.2)
        return False

    def reconnect(self):
        """You pressed Reconnect: it says goodbye to the platform and connects again at once (a fresh start
        there often clears a platform that shows the stream as live but plays nothing)."""
        self.redo = True
        with self.lock:
            self.lock.notify_all()

    def stop(self):
        """Ask it to end: it says goodbye to the platform (FCUnpublish, deleteStream) and closes."""
        self.stopping = True
        with self.lock:
            self.lock.notify_all()

    def join(self, seconds=5.0):
        if not self.thread.is_alive():
            return
        self.thread.join(min(1.5, seconds))
        pub = self.publisher
        if self.thread.is_alive() and pub is not None:
            try:
                pub.conn.close()                            # stuck on the network: cut the line
            except Exception:
                pass
            self.thread.join(max(0.0, seconds - 1.5))


class Fanout:
    """Reads FFmpeg's FLV from a local port and hands every packet to every Session. Keeps the stream's
    metadata and sequence headers, which a platform that (re)connects needs first."""

    def __init__(self, report_problem):
        self.report_problem = report_problem
        self.sessions = []
        self.meta = None
        self.headers = {}
        self.lock = threading.Lock()
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(1)
        self.server.settimeout(0.5)
        self.port = self.server.getsockname()[1]
        self.stopping = False
        self.connected = False
        self.packets = 0
        self.first_at = None                    # when the first picture arrived (monotonic)
        self.arrivals = deque()                 # (when it arrived, its time in the stream in ms), pictures only
        self.thread = threading.Thread(target=self._run, name="stream-fanout", daemon=True)

    def start(self):
        self.thread.start()

    def has_headers(self):
        with self.lock:
            return VIDEO in self.headers and AUDIO in self.headers

    def steady(self, seconds=None, now=None):
        """True once the encoder keeps pace with the clock: over the last `seconds`, its pictures' times moved
        on as much as the clock did (within 10 %). Not while it is still starting up, catching up or behind."""
        seconds = STEADY_SECONDS if seconds is None else seconds
        now = time.monotonic() if now is None else now
        with self.lock:
            if self.first_at is None or now - self.first_at < seconds:
                return False
            recent = [(w, t) for w, t in self.arrivals if w >= now - seconds]
        if len(recent) < 2:
            return False
        wall = recent[-1][0] - recent[0][0]
        stream = (recent[-1][1] - recent[0][1]) / 1000
        return wall >= seconds * 0.8 and abs(stream - wall) <= 0.1 * wall

    def starting_point(self):
        with self.lock:
            return self.meta, [(k, self.headers[k]) for k in (VIDEO, AUDIO) if k in self.headers]

    def _run(self):
        sock = None
        try:
            while not self.stopping and sock is None:
                try:
                    sock, _ = self.server.accept()
                except (TimeoutError, socket.timeout):
                    continue
            if sock is None:
                return
            self.connected = True
            sock.settimeout(0.5)
            reader = FlvReader()
            while not self.stopping:
                try:
                    data = sock.recv(262144)
                except (TimeoutError, socket.timeout):
                    continue
                if not data:
                    break
                for kind, ts, payload in reader.feed(data):
                    self._pass(kind, ts, payload)
        except (OSError, ValueError) as e:
            if not self.stopping:
                self.report_problem(f"the encoder's stream could not be read ({e})")
        finally:
            if sock is not None:
                sock.close()

    def _pass(self, kind, ts, payload):
        if kind == DATA:
            values = amf_decode(payload)
            if values and values[0] == "onMetaData":
                with self.lock:
                    self.meta = payload
            return
        if kind not in (AUDIO, VIDEO):
            return
        if is_header(kind, payload):
            with self.lock:
                self.headers[kind] = payload
            return
        self.packets += 1
        if kind == VIDEO:
            now = time.monotonic()
            with self.lock:
                if self.first_at is None:
                    self.first_at = now
                self.arrivals.append((now, ts))
                while self.arrivals and self.arrivals[0][0] < now - 15:
                    self.arrivals.popleft()
        key = is_keyframe(kind, payload)
        for session in self.sessions:
            session.offer(kind, ts, payload, key)

    def stop(self):
        self.stopping = True
        try:
            self.server.close()
        except OSError:
            pass

    def join(self, seconds=3.0):
        if self.thread.is_alive():
            self.thread.join(seconds)
