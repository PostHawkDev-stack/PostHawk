"""A door through the funnel for a plugin's helper program.

Helper programs (the *_worker.py files, run in the AI Python) are behind the outer wall: Windows' firewall
blocks them from the internet, and PostHawk's guard is on inside them too. A few outside packages can only
work online (Edge TTS speaks through Microsoft's servers). For those, the plugin opens a door: a small
proxy on THIS computer only (127.0.0.1), which the helper is given as its "proxy" address.

Everything that goes through the door goes through the funnel, exactly like a plugin's own connections:
- the helper asks for "CONNECT host:port" (the standard way any program uses a proxy for encrypted
  connections); the funnel lets it through only if the plugin listed that destination in its plugin.json,
  you approved it on the Internet page, and the funnel is open. Otherwise the door answers "403" with the
  reason, and the refusal is in logs/network.log;
- every connection that opens and closes is written to logs/network.log with its byte counts, under the
  plugin's name; closing the funnel cuts it at once;
- the door needs a key that only the helper is given (inside the proxy address), so other programs on this
  computer cannot use it; it listens on this computer only, and it closes when the plugin stops.

The encryption is between the helper and the real server: the door sees the destination and the number of
bytes, never what is inside (the same as the funnel sees for any encrypted connection).
"""
import base64
import hmac
import secrets
import socket
import threading

from .funnel import Blocked

HEAD_LIMIT = 8192                   # a proxy request is a few short lines
HEAD_SECONDS = 10.0                 # how long a helper may take to say what it wants


class HelperDoor:
    def __init__(self, funnel, plugin, timeout=10.0):
        self.funnel, self.plugin, self.timeout = funnel, plugin, float(timeout)
        self.key = secrets.token_urlsafe(18)
        self.closed = False
        self._lock = threading.Lock()
        self._open = set()          # (client socket, funnel connection) pairs being relayed
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(16)
        self.port = self.listener.getsockname()[1]
        threading.Thread(target=self._accept, name=f"door:{plugin}", daemon=True).start()

    @property
    def url(self):
        """The proxy address to give the helper (it carries the key)."""
        return f"http://posthawk:{self.key}@127.0.0.1:{self.port}"

    # ---- serving -------------------------------------------------------------------------
    def _accept(self):
        while not self.closed:
            try:
                client, _ = self.listener.accept()
            except OSError:
                break
            threading.Thread(target=self._serve, args=(client,), name=f"door:{self.plugin}", daemon=True).start()

    def _serve(self, client):
        try:
            client.settimeout(HEAD_SECONDS)
            head, extra = self._read_head(client)
            if head is None:
                return client.close()
            lines = head.decode("latin-1").split("\r\n")
            parts = lines[0].split()
            if len(parts) < 2 or parts[0].upper() != "CONNECT":
                return self._answer(client, 405, "Only CONNECT is offered here (encrypted connections).")
            if not self._key_ok(lines[1:]):
                return self._answer(client, 407, "This door needs PostHawk's key.",
                                    'Proxy-Authenticate: Basic realm="PostHawk"\r\n')
            host, port = self._target(parts[1])
            if host is None:
                return self._answer(client, 400, "The destination is not host:port.")
            try:
                conn = self.funnel.connect(self.plugin, host, port, tls=False, timeout=self.timeout)
            except Blocked as e:
                return self._answer(client, 403, str(e))
            except OSError as e:
                return self._answer(client, 502, f"Could not reach {host}:{port} ({e}).")
            if self.closed:
                conn.close("the door was closed")
                return client.close()
            client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            client.settimeout(None)
            if extra:
                conn.send(extra)
            self._relay(client, conn)
        except OSError:
            try:
                client.close()
            except OSError:
                pass

    @staticmethod
    def _read_head(client):
        data = b""
        while b"\r\n\r\n" not in data:
            if len(data) > HEAD_LIMIT:
                return None, b""
            chunk = client.recv(4096)
            if not chunk:
                return None, b""
            data += chunk
        head, _, extra = data.partition(b"\r\n\r\n")
        return head, extra

    def _key_ok(self, header_lines):
        want = "Basic " + base64.b64encode(f"posthawk:{self.key}".encode("ascii")).decode("ascii")
        for line in header_lines:
            name, _, value = line.partition(":")
            if name.strip().lower() == "proxy-authorization" and hmac.compare_digest(value.strip(), want):
                return True
        return False

    @staticmethod
    def _target(text):
        host, sep, port = text.rpartition(":")
        host = host.strip("[]")
        if not sep or not host or not port.isdigit() or not 0 < int(port) < 65536:
            return None, None
        return host, int(port)

    @staticmethod
    def _answer(client, code, words, extra_headers=""):
        reason = {400: "Bad Request", 403: "Forbidden", 405: "Method Not Allowed", 407: "Proxy Authentication Required",
                  502: "Bad Gateway"}[code]
        body = (words + "\n").encode("utf-8")
        try:
            client.sendall(f"HTTP/1.1 {code} {reason}\r\n{extra_headers}Content-Type: text/plain; charset=utf-8\r\n"
                           f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode("latin-1") + body)
        finally:
            client.close()

    def _relay(self, client, conn):
        pair = (client, conn)
        with self._lock:
            self._open.add(pair)
        done = threading.Event()

        def finish(why):
            if done.is_set():
                return
            done.set()
            with self._lock:
                self._open.discard(pair)
            _hang_up(client)
            conn.close(why)

        def upward():                       # helper -> internet
            try:
                while True:
                    data = client.recv(65536)
                    if not data:
                        break
                    conn.send(data)
            except OSError:
                pass
            finish("the helper finished")

        threading.Thread(target=upward, name=f"door-up:{self.plugin}", daemon=True).start()
        try:                                # internet -> helper
            while True:
                data = conn.recv(65536)
                if not data:
                    break
                client.sendall(data)
        except OSError:
            pass
        finish("the other side finished")

    # ---- closing -------------------------------------------------------------------------
    def close(self):
        """Stop taking new connections and cut the open ones (the plugin stopped)."""
        self.closed = True
        _hang_up(self.listener)
        with self._lock:
            pairs = list(self._open)
        for client, conn in pairs:
            _hang_up(client)
            conn.close("the plugin stopped")


def _hang_up(sock):
    """Close a socket so the other end hears it at once, even while another thread is reading from it."""
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    try:
        sock.close()
    except OSError:
        pass
