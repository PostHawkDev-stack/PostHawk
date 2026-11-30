"""A pretend streaming platform: an RTMP server on this computer that does what Adobe's RTMP specification
describes and what the platforms do: the handshake, the connect / createStream / publish commands, a ping,
and then it keeps every audio and video message it receives.

    refuse=True       publishing is turned away the way a wrong stream key is ("NetStream.Publish.BadName"),
                      and the reason repeats the key, as some servers do
    drop_after=N      the line is cut after N audio/video messages (once), to see the reconnecting
    no_answer=True    never answers "connect"
"""
import os
import select
import shutil
import socket
import struct
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "plugins" / "studio"))
import rtmp                                     # noqa: E402


class Line:
    def __init__(self):
        self.app = self.tc_url = self.key = None
        self.media = []                         # (type, timestamp, size, first byte)
        self.meta = None
        self.pongs = 0
        self.acks = 0
        self.ended = False
        self.chunk_size = 128


class FakeRtmpServer:
    def __init__(self, refuse=False, drop_after=None, no_answer=False):
        self.refuse, self.drop_after, self.no_answer = refuse, drop_after, no_answer
        self.lines = []
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(5)
        self.port = self.server.getsockname()[1]
        self.stopping = False
        self.dropped = False
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while not self.stopping:
            try:
                sock, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(sock,), daemon=True).start()

    def _read(self, sock, n):
        out = b""
        while len(out) < n:
            part = sock.recv(n - len(out))
            if not part:
                raise ConnectionError("closed")
            out += part
        return out

    def _serve(self, sock):
        line = Line()
        self.lines.append(line)
        try:
            c0c1 = self._read(sock, 1537)
            assert c0c1[0] == 3
            sock.sendall(b"\x03" + struct.pack(">II", 0, 0) + os.urandom(1528) + c0c1[1:])
            self._read(sock, 1536)                                  # C2
            chunks = rtmp.Chunks(sock.sendall)
            while True:
                data = sock.recv(65536)
                if not data:
                    return
                for mtype, sid, ts, payload in chunks.take(data):
                    line.chunk_size = chunks.in_size
                    if mtype == 20:
                        self._command(chunks, line, rtmp.amf_decode(payload))
                    elif mtype == rtmp.DATA:
                        line.meta = rtmp.amf_decode(payload)
                    elif mtype in (rtmp.AUDIO, rtmp.VIDEO):
                        line.media.append((mtype, ts, len(payload), payload[0] if payload else None))
                        if self.drop_after and not self.dropped and len(line.media) >= self.drop_after:
                            self.dropped = True
                            return
                    elif mtype == 4 and payload[:2] == b"\x00\x07":
                        line.pongs += 1
                    elif mtype == 3:
                        line.acks += 1
        except (OSError, ConnectionError, AssertionError):
            return
        finally:
            sock.close()

    def _command(self, chunks, line, values):
        name = values[0] if values else ""
        txn = values[1] if len(values) > 1 else 0.0
        if name == "connect":
            info = values[2] if len(values) > 2 and isinstance(values[2], dict) else {}
            line.app, line.tc_url = info.get("app"), info.get("tcUrl")
            if self.no_answer:
                return
            chunks.write(2, 5, 0, 0, struct.pack(">I", 2500000))            # window acknowledgement size
            chunks.write(2, 6, 0, 0, struct.pack(">IB", 2500000, 2))        # set peer bandwidth
            chunks.write(2, 1, 0, 0, struct.pack(">I", 4096))                # our chunk size
            chunks.out_size = 4096
            chunks.write(3, 20, 0, 0, rtmp.amf_encode("_result", txn, {"fmsVer": "FMS/3,0,1,123"},
                                                      {"level": "status", "code": "NetConnection.Connect.Success"}))
        elif name == "createStream":
            chunks.write(3, 20, 0, 0, rtmp.amf_encode("_result", txn, None, 1.0))
        elif name == "publish":
            line.key = values[3] if len(values) > 3 else None
            if self.refuse:
                chunks.write(5, 20, 1, 0, rtmp.amf_encode("onStatus", 0.0, None, {
                    "level": "error", "code": "NetStream.Publish.BadName",
                    "description": f"Stream key {line.key} is not valid"}))
                return
            chunks.write(5, 20, 1, 0, rtmp.amf_encode("onStatus", 0.0, None, {
                "level": "status", "code": "NetStream.Publish.Start", "description": "Publishing"}))
            chunks.write(2, 4, 0, 0, b"\x00\x06" + struct.pack(">I", 1234))  # a ping: it must be answered
        elif name == "deleteStream":
            line.ended = True

    def stop(self):
        self.stopping = True
        self.server.close()


class Direct:
    """A plain connection on this computer, with what the funnel's connections offer."""

    def __init__(self, host, port, tls=False):
        self.s = socket.create_connection((host, port), 5)

    def send(self, data):
        self.s.sendall(data)

    def recv(self, n):
        return self.s.recv(n)

    def settimeout(self, seconds):
        self.s.settimeout(seconds)

    def waiting(self, seconds=0.0):
        try:
            return bool(select.select([self.s], [], [], seconds)[0])
        except (OSError, ValueError):
            return True

    def close(self):
        self.s.close()


def find_ffmpeg():
    for p in sorted((ROOT / "ffmpeg").glob("**/ffmpeg*")) if (ROOT / "ffmpeg").is_dir() else []:
        if p.is_file() and p.stem == "ffmpeg":
            return str(p)
    return shutil.which("ffmpeg")
