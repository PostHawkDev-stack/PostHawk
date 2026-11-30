"""A pretend ElevenLabs text-to-speech API on this computer, for testing the ElevenLabs voice plugin.

It answers the way ElevenLabs' API reference describes (checked 2026-11-22): POST /v1/text-to-speech/<voice id>
with the key in the "xi-api-key" header and the request as JSON, "output_format" in the address, and the sound
as the answer. For pcm_24000 it sends plain 16-bit mono samples (a 220 Hz tone, longer for longer text). Errors
come as {"detail": {"status": ..., "message": ...}}. Plain HTTP/1.1, connections kept open between requests.
"""
import array
import json
import math
import socket
import sys
import threading
import time
import urllib.parse

VOICE = "AbCdEfGhIjKlMnOpQrSt"


def tone(seconds, rate=24000):
    out = array.array("h", (int(12000 * math.sin(2 * math.pi * 220 * i / rate)) for i in range(int(seconds * rate))))
    if sys.byteorder == "big":
        out.byteswap()
    return out.tobytes()


class FakeElevenLabs:
    def __init__(self, key="test-key"):
        self.key = key
        self.voices = {VOICE}
        self.out_of_credits = False
        self.delay = 0.0
        self.asked = []                 # (voice id, query, body) of each request that got sound
        self.headers = []
        self.connections = 0
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            self.connections += 1
            threading.Thread(target=self._client, args=(c,), daemon=True).start()

    def _client(self, c):
        f = c.makefile("rb")
        with c:
            while True:
                line = f.readline()
                if not line:
                    return
                method, target, _ = line.decode("latin-1").split(" ", 2)
                headers = {}
                while True:
                    h = f.readline().decode("latin-1").strip()
                    if not h:
                        break
                    name, _, value = h.partition(":")
                    headers[name.strip().lower()] = value.strip()
                body = f.read(int(headers.get("content-length", 0)))
                self.headers.append(headers)
                status, answer, kind = self._answer(method, target, headers, body)
                c.sendall(f"HTTP/1.1 {status} X\r\nContent-Type: {kind}\r\nContent-Length: {len(answer)}\r\n\r\n"
                          .encode("latin-1") + answer)

    def _answer(self, method, target, headers, body):
        def error(status, why, message):
            return status, json.dumps({"detail": {"status": why, "message": message}}).encode(), "application/json"

        path, _, query = target.partition("?")
        query = dict(urllib.parse.parse_qsl(query))
        if method != "POST" or not path.startswith("/v1/text-to-speech/"):
            return error(404, "not_found", "Not found")
        if headers.get("xi-api-key") != self.key:
            return error(401, "invalid_api_key", "Invalid API key")
        if self.out_of_credits:
            return error(401, "quota_exceeded", "This request exceeds your quota of 10000. You have 3 credits remaining.")
        voice = path.rsplit("/", 1)[1]
        if voice not in self.voices:
            return error(404, "voice_not_found", "A voice with the voice_id was not found.")
        try:
            ask = json.loads(body)
        except ValueError:
            return 422, json.dumps({"detail": [{"loc": ["body"], "msg": "bad JSON", "type": "x"}]}).encode(), "application/json"
        if not ask.get("text"):
            return 422, json.dumps({"detail": [{"loc": ["body", "text"], "msg": "field required", "type": "x"}]}).encode(), "application/json"
        time.sleep(self.delay)
        self.asked.append((voice, query, ask))
        if query.get("output_format") != "pcm_24000":
            return 200, b"ID3not-pcm", "audio/mpeg"
        if "silence" in ask["text"]:
            return 200, b"\0" * 9600, "application/octet-stream"
        return 200, tone(0.3 + 0.02 * len(ask["text"])), "application/octet-stream"

    def close(self):
        self.sock.close()
