"""A small WebSocket client (RFC 6455), standard library only.

WebSocket is a common way for programs to talk in both directions: VTube Studio on
this computer uses it, and so do many chat and event services on the internet.
This client speaks just enough of it: text messages, ping/pong and closing.

Two ways to open one:
    connect_local(port)              a program on THIS computer (never leaves the PC)
    WebSocket(funnel_connection,...)  a service on the internet, through the funnel

What arrives is treated like everything else from outside: as data, never as
instructions, and with a size limit.
"""
import base64
import hashlib
import os
import socket
import struct

from .funnel import is_local

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"       # fixed by the WebSocket standard
TEXT, BINARY, CLOSE, PING, PONG, CONTINUATION = 0x1, 0x2, 0x8, 0x9, 0xA, 0x0


class WebSocketError(OSError):
    """Something went wrong with a WebSocket, explained in plain words."""


class ConnectionClosed(WebSocketError):
    """The other side closed the connection. `code` is the number it gave for closing (0 if none)."""
    code = 0


class _SocketPipe:
    """Gives a plain socket the same small interface as a funnel connection."""

    def __init__(self, sock):
        self.sock = sock

    def send(self, data):
        self.sock.sendall(data)

    def recv(self, size):
        return self.sock.recv(size)

    def settimeout(self, seconds):
        self.sock.settimeout(seconds)

    def close(self, *why):
        try:
            self.sock.close()
        except OSError:
            pass


def accept_key(key):
    """What the other side must answer to our handshake key (fixed by the standard)."""
    return base64.b64encode(hashlib.sha1((key + GUID).encode("ascii")).digest()).decode("ascii")


def mask(payload, key):
    """Scramble (or unscramble) a payload with a 4-byte key, as the standard requires of clients."""
    if not payload:
        return b""
    repeated = (key * (len(payload) // 4 + 1))[:len(payload)]
    return (int.from_bytes(payload, "big") ^ int.from_bytes(repeated, "big")).to_bytes(len(payload), "big")


def connect_local(port, path="/", host="localhost", timeout=5.0):
    """Open a WebSocket to a program on THIS computer. Anything else is refused:
    internet connections must go through the funnel."""
    if not is_local(host):
        raise WebSocketError(f"connect_local only connects to this computer, not to {host!r}")
    try:
        sock = socket.create_connection((host, int(port)), timeout)
    except OSError as e:
        raise WebSocketError(f"nothing is answering on port {port} of this computer ({e})") from e
    try:
        return WebSocket(_SocketPipe(sock), host=f"{host}:{int(port)}", path=path, timeout=timeout)
    except Exception:
        sock.close()
        raise


class WebSocket:
    def __init__(self, pipe, host, path="/", timeout=5.0, max_message=16 * 1024 * 1024):
        """pipe: anything with send(bytes), recv(size), settimeout(seconds) and close().
        A funnel connection fits, and so does a plain socket wrapped by connect_local."""
        self.pipe = pipe
        self.max_message = int(max_message)
        self.closed = False
        self._buf = b""
        self._parts = []                    # pieces of a message split over several frames
        self._parts_size = 0
        self._parts_kind = None
        pipe.settimeout(timeout)
        self._handshake(host, path)

    # ---- opening ------------------------------------------------------------------
    def _handshake(self, host, path):
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        request = (f"GET {path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.pipe.send(request.encode("ascii"))
        head = self._read_until(b"\r\n\r\n", 16384).decode("latin-1")
        lines = head.split("\r\n")
        status = lines[0].split(" ")
        if len(status) < 2 or status[1] != "101":
            raise WebSocketError(f"the other side refused the WebSocket connection ({lines[0][:80]})")
        headers = {}
        for line in lines[1:]:
            name, _, value = line.partition(":")
            headers[name.strip().lower()] = value.strip()
        if headers.get("sec-websocket-accept") != accept_key(key):
            raise WebSocketError("the other side answered the WebSocket handshake wrongly")

    # ---- reading bytes -----------------------------------------------------------------
    def _fill(self, n):
        """Make sure at least n bytes are waiting in the buffer. A time-out keeps what arrived so far."""
        while len(self._buf) < n:
            chunk = self.pipe.recv(max(4096, n - len(self._buf)))
            if not chunk:
                self.closed = True
                self.pipe.close()
                raise ConnectionClosed("the other side closed the connection")
            self._buf += chunk

    def _read_until(self, marker, limit):
        while marker not in self._buf:
            if len(self._buf) > limit:
                raise WebSocketError("the other side sent an unexpectedly long answer")
            self._fill(len(self._buf) + 1)
        head, _, self._buf = self._buf.partition(marker)
        return head

    def _read_frame(self):
        """One frame: (fin, opcode, payload). Nothing is used up until the whole frame has arrived,
        so a time-out in the middle never loses our place."""
        self._fill(2)
        b0, b1 = self._buf[0], self._buf[1]
        fin, opcode, masked, size = b0 & 0x80, b0 & 0x0F, b1 & 0x80, b1 & 0x7F
        at = 2
        if size == 126:
            self._fill(at + 2)
            size = struct.unpack(">H", self._buf[at:at + 2])[0]
            at += 2
        elif size == 127:
            self._fill(at + 8)
            size = struct.unpack(">Q", self._buf[at:at + 8])[0]
            at += 8
        if size > self.max_message:
            raise WebSocketError(f"a message of {size:,} bytes is bigger than the {self.max_message:,} allowed")
        key = b""
        if masked:
            self._fill(at + 4)
            key = self._buf[at:at + 4]
            at += 4
        self._fill(at + size)
        payload = self._buf[at:at + size]
        self._buf = self._buf[at + size:]
        return bool(fin), opcode, mask(payload, key) if masked else payload

    # ---- sending -----------------------------------------------------------------------
    def _send_frame(self, opcode, payload):
        if self.closed:
            raise ConnectionClosed("the connection is already closed")
        n = len(payload)
        if n < 126:
            header = struct.pack(">BB", 0x80 | opcode, 0x80 | n)
        elif n < 65536:
            header = struct.pack(">BBH", 0x80 | opcode, 0x80 | 126, n)
        else:
            header = struct.pack(">BBQ", 0x80 | opcode, 0x80 | 127, n)
        key = os.urandom(4)
        self.pipe.send(header + key + mask(payload, key))

    def send_text(self, text):
        self._send_frame(TEXT, str(text).encode("utf-8"))

    # ---- receiving ---------------------------------------------------------------------
    def recv(self, timeout=None):
        """The next text message, or None if nothing complete arrived within `timeout` seconds.
        Pings are answered automatically. Raises ConnectionClosed when the other side closes."""
        if self.closed:
            raise ConnectionClosed("the connection is closed")
        if timeout is not None:
            self.pipe.settimeout(timeout)
        while True:
            try:
                fin, opcode, payload = self._read_frame()
            except socket.timeout:
                return None
            if opcode == PING:
                self._send_frame(PONG, payload)
                continue
            if opcode == PONG:
                continue
            if opcode == CLOSE:
                if not self.closed:
                    try:
                        self._send_frame(CLOSE, payload[:2])
                    except OSError:
                        pass
                self.closed = True
                self.pipe.close()
                closed = ConnectionClosed("the other side closed the connection")
                closed.code = int.from_bytes(payload[:2], "big") if len(payload) >= 2 else 0
                raise closed
            if opcode in (TEXT, BINARY):
                self._parts, self._parts_size, self._parts_kind = [], 0, opcode
            elif opcode != CONTINUATION or self._parts_kind is None:
                raise WebSocketError(f"the other side sent something unexpected (frame type {opcode})")
            self._parts.append(payload)
            self._parts_size += len(payload)
            if self._parts_size > self.max_message:
                raise WebSocketError(f"a message bigger than the {self.max_message:,} bytes allowed arrived")
            if fin:
                data, kind = b"".join(self._parts), self._parts_kind
                self._parts, self._parts_size, self._parts_kind = [], 0, None
                return data.decode("utf-8", "replace") if kind == TEXT else data

    # ---- closing ------------------------------------------------------------------------
    def close(self):
        if not self.closed:
            try:
                self._send_frame(CLOSE, struct.pack(">H", 1000))
            except OSError:
                pass
            self.closed = True
        self.pipe.close()
