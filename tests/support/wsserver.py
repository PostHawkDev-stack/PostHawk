"""A tiny WebSocket server on this computer, for the tests only.
It checks that our client follows the rules (for example that every frame it sends is masked)."""
import base64
import hashlib
import socket
import struct
import threading

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class ServerConn:
    def __init__(self, sock):
        self.sock = sock
        self.buf = b""
        self.client_frames_masked = []

    def _fill(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("client went away")
            self.buf += chunk

    def recv_frame(self, timeout=5.0):
        """(fin, opcode, payload) from the client, unmasked."""
        self.sock.settimeout(timeout)
        self._fill(2)
        b0, b1 = self.buf[0], self.buf[1]
        size, at = b1 & 0x7F, 2
        if size == 126:
            self._fill(4)
            size, at = struct.unpack(">H", self.buf[2:4])[0], 4
        elif size == 127:
            self._fill(10)
            size, at = struct.unpack(">Q", self.buf[2:10])[0], 10
        masked = bool(b1 & 0x80)
        self.client_frames_masked.append(masked)
        key = b""
        if masked:
            self._fill(at + 4)
            key, at = self.buf[at:at + 4], at + 4
        self._fill(at + size)
        payload = bytes(b ^ key[i % 4] for i, b in enumerate(self.buf[at:at + size])) if masked \
            else self.buf[at:at + size]
        self.buf = self.buf[at + size:]
        return bool(b0 & 0x80), b0 & 0x0F, payload

    def recv_text(self, timeout=5.0):
        while True:
            fin, opcode, payload = self.recv_frame(timeout)
            if opcode == 0x1:
                return payload.decode("utf-8")
            if opcode == 0x8:
                raise ConnectionError("client closed")

    @staticmethod
    def frame(opcode, payload, fin=True):
        n = len(payload)
        if n < 126:
            head = struct.pack(">BB", (0x80 if fin else 0) | opcode, n)
        elif n < 65536:
            head = struct.pack(">BBH", (0x80 if fin else 0) | opcode, 126, n)
        else:
            head = struct.pack(">BBQ", (0x80 if fin else 0) | opcode, 127, n)
        return head + payload

    def send(self, opcode, payload, fin=True):
        self.sock.sendall(self.frame(opcode, payload, fin))

    def send_text(self, text):
        self.send(0x1, text.encode("utf-8"))

    def send_raw(self, data):
        self.sock.sendall(data)

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class WSServer:
    """handler(conn) is called on its own thread for every client after the handshake.
    accept: "right" (normal), "wrong" (a bad answer key) or "refuse" (a 403 answer)."""

    def __init__(self, handler, accept="right", port=0):
        self.handler = handler
        self.accept = accept
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", port))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        self.conns = []
        self.requests = []                  # the raw handshake requests seen
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                sock, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._client, args=(sock,), daemon=True).start()

    def _client(self, sock):
        conn = ServerConn(sock)
        self.conns.append(conn)
        try:
            while b"\r\n\r\n" not in conn.buf:
                chunk = sock.recv(4096)
                if not chunk:
                    return
                conn.buf += chunk
            head, _, conn.buf = conn.buf.partition(b"\r\n\r\n")
            text = head.decode("latin-1")
            self.requests.append(text)
            key = ""
            for line in text.split("\r\n")[1:]:
                name, _, value = line.partition(":")
                if name.strip().lower() == "sec-websocket-key":
                    key = value.strip()
            if self.accept == "refuse":
                sock.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
                return
            answer = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
            if self.accept == "wrong":
                answer = base64.b64encode(b"definitely not right").decode()
            sock.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                          f"Sec-WebSocket-Accept: {answer}\r\n\r\n").encode("ascii"))
            self.handler(conn)
        except (OSError, ConnectionError):
            pass
        finally:
            conn.close()

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)        # wakes the thread waiting for new clients
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass
        for c in self.conns:
            try:
                c.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            c.close()
