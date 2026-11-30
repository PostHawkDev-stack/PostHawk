"""Web requests through the funnel (posthawk/web.py): answers of every shape, connections kept open and
opened again, the website's own error reasons, nothing private in error messages, and stopping at once."""
import json
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support.helpers                          # noqa: E402,F401  (puts PostHawk itself on the path)

from posthawk.bus import Bus                    # noqa: E402
from posthawk.funnel import Blocked, Funnel     # noqa: E402
from posthawk.web import JsonClient, WebError   # noqa: E402

HOST = "api.example.test"
CLOSE = object()                                # close the connection instead of answering
SILENT = object()                               # never answer


def answer(body, status="200 OK", headers=()):
    data = json.dumps(body).encode() if not isinstance(body, bytes) else body
    head = [f"HTTP/1.1 {status}", "Content-Type: application/json", f"Content-Length: {len(data)}", *headers]
    return ("\r\n".join(head) + "\r\n\r\n").encode() + data


def chunked(body, size=7):
    data = json.dumps(body).encode()
    pieces = b"".join(b"%x;note=x\r\n" % len(data[i:i + size]) + data[i:i + size] + b"\r\n"
                      for i in range(0, len(data), size))
    return (b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n" + pieces + b"0\r\nX-Trailer: yes\r\n\r\n")


class ScriptServer:
    """Answers each request with the next reply on its list."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []
        self.bodies = []
        self.connections = 0
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(5)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            self.connections += 1
            threading.Thread(target=self._talk, args=(conn,), daemon=True).start()

    def _talk(self, conn):
        buf = b""
        with conn:
            while True:
                while b"\r\n\r\n" not in buf:
                    chunk = conn.recv(4096)
                    if not chunk:
                        return
                    buf += chunk
                head, _, buf = buf.partition(b"\r\n\r\n")
                text = head.decode()
                length = 0
                for line in text.split("\r\n")[1:]:
                    name, _, value = line.partition(":")
                    if name.strip().lower() == "content-length":
                        length = int(value.strip())
                while len(buf) < length:
                    chunk = conn.recv(4096)
                    if not chunk:
                        return
                    buf += chunk
                self.requests.append(text)
                self.bodies.append(buf[:length])
                buf = buf[length:]
                reply = self.replies.pop(0) if self.replies else CLOSE
                if reply is CLOSE:
                    return
                if reply is SILENT:
                    time.sleep(30)
                    return
                if isinstance(reply, tuple):            # (bytes, "close"): answer, then close
                    conn.sendall(reply[0])
                    return
                conn.sendall(reply)

    def close(self):
        self.sock.close()


class Base(unittest.TestCase):
    def setUp(self):
        home = Path(tempfile.mkdtemp())
        (home / "data").mkdir()
        (home / "logs").mkdir()
        self.funnel = Funnel(home / "data", home / "logs", Bus())
        self.funnel.declare_all([("demo", HOST, 443, "read things")])
        self.funnel.approve("demo", HOST, 443)
        self.funnel.set_open(True)

    def serve(self, *replies):
        server = ScriptServer(*replies)
        self.addCleanup(server.close)
        # pretend api.example.test is on the internet; really it is the test server on this computer
        self.funnel._dial = lambda host, port, timeout: socket.create_connection(("127.0.0.1", server.port), timeout)
        return server

    def client(self, timeout=5):
        connect = lambda host, port, tls, timeout: self.funnel.connect("demo", host, port, tls=tls, timeout=timeout)
        c = JsonClient(connect, HOST, 443, tls=False, timeout=timeout)
        self.addCleanup(c.close)
        return c


class ReadingExactly(Base):
    def test_lines_then_exact_sizes_then_whatever_is_left(self):
        server = self.serve(b"first line\r\nABCDEFGHIJ" + b"z" * 200_000)
        conn = self.funnel.connect("demo", HOST, 443, tls=False)
        self.addCleanup(conn.close)
        conn.send(b"GET / HTTP/1.1\r\n\r\n")
        self.assertEqual(conn.readline(), "first line")
        self.assertEqual(conn.read(4), b"ABCD")
        self.assertEqual(conn.recv(6), b"EFGHIJ", "recv() gives what readline() had already read first")
        self.assertEqual(conn.read(200_000), b"z" * 200_000, "big reads come back whole")
        self.assertEqual(server.connections, 1)


class Answers(Base):
    def test_an_answer_with_a_length(self):
        server = self.serve(answer({"items": [1, 2, 3]}))
        self.assertEqual(self.client().get("/v3/things", {"part": "id", "q": "a b&c", "empty": "", "none": None}),
                         {"items": [1, 2, 3]})
        first = server.requests[0].split("\r\n")
        self.assertEqual(first[0], "GET /v3/things?part=id&q=a+b%26c HTTP/1.1", "empty values are left out")
        self.assertIn(f"Host: {HOST}", first)
        self.assertIn("Accept-Encoding: identity", first)

    def test_sending_json(self):
        server = self.serve(answer({"ok": 1}), answer({"ok": 2}))
        c = self.client()
        self.assertEqual(c.post("/v1/hello", {"name": "\u00e9", "n": [1]}), {"ok": 1})
        self.assertEqual(c.get("/after"), {"ok": 2}, "the same connection carries on after a body was sent")
        first = server.requests[0].split("\r\n")
        self.assertEqual(first[0], "POST /v1/hello HTTP/1.1")
        self.assertIn("Content-Type: application/json", first)
        self.assertIn(f"Content-Length: {len(server.bodies[0])}", first)
        self.assertEqual(json.loads(server.bodies[0].decode("utf-8")), {"name": "\u00e9", "n": [1]})
        self.assertEqual((server.connections, server.bodies[1]), (1, b""))

    def test_an_answer_in_pieces(self):
        self.serve(chunked({"text": "x" * 500, "n": 1}))
        self.assertEqual(self.client().get("/v3/things"), {"text": "x" * 500, "n": 1})

    def test_an_answer_that_ends_when_the_site_closes(self):
        server = self.serve((b"HTTP/1.1 200 OK\r\n\r\n" + json.dumps({"ok": True}).encode(), "close"),
                            answer({"again": True}))
        c = self.client()
        self.assertEqual(c.get("/a"), {"ok": True})
        self.assertIsNone(c.conn, "that connection is finished")
        self.assertEqual(c.get("/b"), {"again": True})
        self.assertEqual(server.connections, 2)

    def test_one_connection_is_kept_for_many_requests(self):
        server = self.serve(answer({"n": 1}), chunked({"n": 2}), answer({"n": 3}))
        c = self.client()
        self.assertEqual([c.get("/x")["n"] for _ in range(3)], [1, 2, 3])
        self.assertEqual(server.connections, 1)
        self.assertEqual(len(self.funnel.connections()), 1)

    def test_a_connection_the_site_closed_is_opened_again(self):
        server = self.serve(answer({"n": 1}), CLOSE, answer({"n": 2}))
        c = self.client()
        self.assertEqual(c.get("/x"), {"n": 1})
        self.assertEqual(c.get("/x"), {"n": 2}, "the second try used a new connection")
        self.assertEqual(server.connections, 2)

    def test_a_new_connection_that_fails_is_reported(self):
        self.serve(CLOSE)
        with self.assertRaises(WebError) as caught:
            self.client().get("/x")
        self.assertEqual(caught.exception.status, 0)
        self.assertIn("No proper answer", str(caught.exception))

    def test_something_that_is_not_a_web_answer(self):
        self.serve(b"SSH-2.0-OpenSSH\r\n\r\n")
        with self.assertRaises(WebError):
            self.client().get("/x")

    def test_an_answer_that_is_not_a_json_object(self):
        self.serve(answer([1, 2]))
        with self.assertRaises(WebError):
            self.client().get("/x")


class Errors(Base):
    def test_the_sites_own_reasons_come_through_but_never_the_address(self):
        error = {"error": {"code": 403, "message": "The request cannot be completed because you have exceeded your "
                           "quota.", "errors": [{"reason": "quotaExceeded", "domain": "youtube.quota"}],
                           "status": "PERMISSION_DENIED", "details": [{"reason": "RATE_LIMIT_EXCEEDED"}]}}
        self.serve(answer(error, "403 Forbidden"))
        with self.assertRaises(WebError) as caught:
            self.client().get("/v3/things", {"key": "very-secret-key"})
        e = caught.exception
        self.assertEqual((e.status, e.reason), (403, "quotaExceeded"))
        self.assertEqual(e.reasons, ["quotaExceeded", "RATE_LIMIT_EXCEEDED", "PERMISSION_DENIED"])
        self.assertIn("exceeded your quota", str(e))
        self.assertNotIn("very-secret-key", str(e))
        self.assertNotIn("/v3/things", str(e))

    def test_an_error_without_details(self):
        self.serve(answer(b"<html>Bad gateway</html>", "502 Bad Gateway"))
        with self.assertRaises(WebError) as caught:
            self.client().get("/x")
        self.assertEqual((caught.exception.status, caught.exception.reason), (502, ""))

    def test_the_funnel_says_why_it_refused(self):
        self.serve(answer({"n": 1}))
        self.funnel.set_open(False)
        with self.assertRaises(Blocked):
            self.client().get("/x")

    def test_closing_the_funnel_mid_way_is_noticed(self):
        self.serve(answer({"n": 1}), answer({"n": 2}))
        c = self.client()
        c.get("/x")
        self.funnel.set_open(False)                     # cuts every connection
        with self.assertRaises(Blocked):
            c.get("/x")


class Stopping(Base):
    def test_closed_for_good_refuses_more_requests(self):
        server = self.serve(answer({"n": 1}))
        c = self.client()
        c.close(for_good=True)
        with self.assertRaises(WebError):
            c.get("/x")
        self.assertEqual(server.connections, 0)

    def test_a_request_waiting_for_an_answer_gives_up_at_once(self):
        self.serve(SILENT)
        c = self.client(timeout=20)
        result = {}

        def ask():
            try:
                c.get("/slow")
            except WebError as e:
                result["error"] = e

        t = threading.Thread(target=ask, daemon=True)
        started = time.monotonic()
        t.start()
        time.sleep(0.4)
        c.close(for_good=True)
        t.join(5)
        self.assertFalse(t.is_alive(), "the waiting request stopped")
        self.assertLess(time.monotonic() - started, 4)
        self.assertIn("error", result)
        self.assertEqual(self.funnel.connections(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
