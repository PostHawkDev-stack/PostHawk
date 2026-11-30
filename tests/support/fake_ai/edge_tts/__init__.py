"""A stand-in for edge-tts (the tests' fake), so the Edge voice can be tested without Microsoft.

Like the real one it goes through the proxy it is given, with a CONNECT request and the key from the proxy
address. Instead of Microsoft's encrypted speech protocol it sends one line of JSON (what to say, in which
voice), and the "service" at the other end (tests/test_edge_voice.py) answers with MP3 bytes. No sound
back raises NoAudioReceived, as the real one does.
"""
import asyncio
import base64
import json
import socket
from urllib.parse import urlsplit

from . import exceptions

__version__ = "0.0-test"
SERVICE = ("speech.platform.bing.com", 443)


class ProxyRefused(Exception):
    """What aiohttp raises when a proxy answers with an error (ClientHttpProxyError, in the real one)."""


class Communicate:
    def __init__(self, text, voice="en-US-EmmaMultilingualNeural", *, rate="+0%", volume="+0%", pitch="+0Hz",
                 boundary="SentenceBoundary", connector=None, proxy=None, connect_timeout=10, receive_timeout=60):
        self.ask = {"text": text, "voice": voice, "rate": rate, "volume": volume, "pitch": pitch}
        self.proxy, self.timeout = proxy, connect_timeout

    def _talk(self):
        if not self.proxy:
            raise ConnectionError("the stand-in only works through a proxy")
        where = urlsplit(self.proxy)
        sock = socket.create_connection((where.hostname, where.port), self.timeout)
        try:
            key = base64.b64encode(f"{where.username}:{where.password}".encode()).decode()
            sock.sendall(f"CONNECT {SERVICE[0]}:{SERVICE[1]} HTTP/1.1\r\nHost: {SERVICE[0]}:{SERVICE[1]}\r\n"
                         f"Proxy-Authorization: Basic {key}\r\n\r\n".encode())
            head = b""
            while b"\r\n\r\n" not in head:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                head += chunk
            head, _, rest = head.partition(b"\r\n\r\n")
            status = head.split(b"\r\n")[0].decode("latin-1")
            if " 200 " not in status + " ":
                raise ProxyRefused(f"{status} {rest.decode('utf-8', 'replace').strip()}")
            sock.sendall(json.dumps(self.ask).encode("utf-8") + b"\n")
            sound = bytearray(rest)
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                sound += chunk
            return bytes(sound)
        finally:
            sock.close()

    async def stream(self):
        sound = await asyncio.get_running_loop().run_in_executor(None, self._talk)
        if not sound:
            raise exceptions.NoAudioReceived("No audio was received.")
        for i in range(0, len(sound), 4096):
            yield {"type": "audio", "data": sound[i:i + 4096]}
        yield {"type": "WordBoundary", "offset": 0, "duration": 0, "text": self.ask["text"]}
