"""The door through the funnel for helper programs (posthawk/door.py): a proxy on this computer only, that
lets a helper out only where the funnel would let its plugin out, with every connection logged."""
import base64
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support.helpers import wait_for            # noqa: E402

from posthawk.door import HelperDoor             # noqa: E402
from posthawk.funnel import Funnel               # noqa: E402

HOST = "speech.example.test"


class EchoServer:
    """The far end: answers each line with the same line in capitals."""

    def __init__(self):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(5)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(c,), daemon=True).start()

    @staticmethod
    def _one(c):
        with c:
            while True:
                data = c.recv(4096)
                if not data:
                    return
                c.sendall(data.upper())


class Door(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        self.far = EchoServer()
        self.funnel = Funnel(tmp, tmp)
        self.funnel.declare_all([("edge_voice", HOST, 443, "speak"), ("other", HOST, 443, "other")])
        self.funnel.approve("edge_voice", HOST, 443)
        self.funnel.set_open(True)
        patch = mock.patch.object(self.funnel, "_dial",
                                  side_effect=lambda h, p, t: socket.create_connection(("127.0.0.1", self.far.port), t))
        patch.start()
        self.addCleanup(patch.stop)
        self.door = HelperDoor(self.funnel, "edge_voice")
        self.addCleanup(self.door.close)
        self.log = tmp / "network.log"

    def ask(self, first_line, key=True, door=None):
        door = door or self.door
        s = socket.create_connection(("127.0.0.1", door.port), 5)
        s.settimeout(5)
        auth = base64.b64encode(f"posthawk:{door.key}".encode()).decode() if key is True else key
        s.sendall(f"{first_line}\r\n".encode() + (f"Proxy-Authorization: Basic {auth}\r\n".encode() if auth else b"")
                  + b"\r\n")
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = s.recv(4096)
            if not chunk:
                break
            head += chunk
        return s, head.split(b"\r\n")[0].decode(), head

    def test_an_approved_destination_goes_through_and_is_logged_with_its_bytes(self):
        self.assertTrue(self.door.url.startswith("http://posthawk:") and self.door.url.endswith(f"@127.0.0.1:{self.door.port}"))
        s, status, _ = self.ask(f"CONNECT {HOST}:443 HTTP/1.1")
        self.assertIn(" 200 ", status)
        s.sendall(b"hello\n")
        self.assertEqual(s.recv(100), b"HELLO\n")
        self.assertEqual([c["plugin"] for c in self.funnel.connections()], ["edge_voice"], "it shows as the plugin's")
        s.close()
        wait_for(lambda: not self.funnel.connections())
        log = self.log.read_text(encoding="utf-8")
        self.assertIn(f"OPENED edge_voice -> {HOST}:443", log)
        self.assertIn("Sent 6 bytes, received 6 bytes", log)

    def test_without_the_key_or_with_anything_but_connect_nothing_happens(self):
        _, status, head = self.ask(f"CONNECT {HOST}:443 HTTP/1.1", key=None)
        self.assertIn(" 407 ", status)
        self.assertIn(b"Proxy-Authenticate", head)
        _, status, _ = self.ask(f"CONNECT {HOST}:443 HTTP/1.1", key=base64.b64encode(b"posthawk:wrong").decode())
        self.assertIn(" 407 ", status)
        _, status, _ = self.ask(f"GET http://{HOST}/ HTTP/1.1")
        self.assertIn(" 405 ", status)
        _, status, _ = self.ask("CONNECT nowhere HTTP/1.1")
        self.assertIn(" 400 ", status)
        self.assertEqual(self.funnel.connections(), [])
        self.assertNotIn("OPENED", self.log.read_text(encoding="utf-8"))

    def test_the_funnel_still_decides(self):
        _, status, head = self.ask("CONNECT elsewhere.example.test:443 HTTP/1.1")
        self.assertIn(" 403 ", status, "not listed in its plugin.json")
        other = HelperDoor(self.funnel, "other")
        self.addCleanup(other.close)
        _, status, _ = self.ask(f"CONNECT {HOST}:443 HTTP/1.1", door=other)
        self.assertIn(" 403 ", status, "listed, but not approved for that plugin")
        self.funnel.set_open(False)
        _, status, _ = self.ask(f"CONNECT {HOST}:443 HTTP/1.1")
        self.assertIn(" 403 ", status, "the funnel is closed")
        self.assertIn("REFUSED edge_voice -> elsewhere.example.test:443", self.log.read_text(encoding="utf-8"))

    def test_closing_the_funnel_or_the_door_cuts_the_connection(self):
        s, status, _ = self.ask(f"CONNECT {HOST}:443 HTTP/1.1")
        self.assertIn(" 200 ", status)
        self.funnel.set_open(False)
        wait_for(lambda: not self.funnel.connections())
        self.assertEqual(s.recv(100), b"", "cut at once")
        self.funnel.set_open(True)
        s, status, _ = self.ask(f"CONNECT {HOST}:443 HTTP/1.1")
        self.assertIn(" 200 ", status)
        self.door.close()
        wait_for(lambda: not self.funnel.connections())
        self.assertEqual(s.recv(100), b"")
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1", self.door.port), 1).recv(1) or (_ for _ in ()).throw(OSError())

    def test_it_listens_on_this_computer_only(self):
        self.assertEqual(self.door.listener.getsockname()[0], "127.0.0.1")


if __name__ == "__main__":
    unittest.main()
