"""The internet funnel: closed by default, approved destinations only, everything logged,
and a guard that stops anything trying to go around it."""
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support.helpers import ROOT, wait_for      # noqa: E402

from posthawk import funnel as funnel_module    # noqa: E402
from posthawk.bus import Bus                    # noqa: E402
from posthawk.funnel import Blocked, Funnel     # noqa: E402


class EchoServer:
    """A tiny server on this computer that sends back whatever it receives."""

    def __init__(self):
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
            threading.Thread(target=self._echo, args=(conn,), daemon=True).start()

    @staticmethod
    def _echo(conn):
        try:
            while True:
                data = conn.recv(4096)
                if not data:
                    break
                conn.sendall(data)
        except OSError:
            pass
        finally:
            conn.close()


def make_funnel(home=None):
    home = Path(home or tempfile.mkdtemp())
    (home / "data").mkdir(exist_ok=True)
    (home / "logs").mkdir(exist_ok=True)
    f = Funnel(home / "data", home / "logs", Bus())
    f.home = home
    return f


class Rules(unittest.TestCase):
    def setUp(self):
        self.server = EchoServer()
        self.f = make_funnel()
        # Pretend "chat.example.test" is a site on the internet; really it is our echo server.
        self.f._dial = lambda host, port, timeout: socket.create_connection(("127.0.0.1", self.server.port), timeout)
        self.f.declare_all([("twitch_chat", "chat.example.test", 6697, "read chat")])

    def refused(self, *args):
        with self.assertRaises(Blocked) as caught:
            self.f.connect(*args, tls=False)
        return str(caught.exception)

    def test_the_funnel_starts_closed(self):
        self.assertFalse(self.f.is_open)
        self.f.approve("twitch_chat", "chat.example.test", 6697)
        self.assertIn("closed", self.refused("twitch_chat", "chat.example.test", 6697))

    def test_a_destination_the_plugin_never_listed_is_refused(self):
        self.f.set_open(True)
        self.assertIn("did not list", self.refused("twitch_chat", "evil.example.test", 443))
        self.assertIn("did not list", self.refused("other_plugin", "chat.example.test", 6697))

    def test_asking_why_not_without_connecting(self):
        f = self.f
        self.assertEqual(f.why_not("twitch_chat", "chat.example.test", 6697), "the funnel is closed")
        f.set_open(True)
        self.assertIn("not approved", f.why_not("twitch_chat", "Chat.Example.Test", 6697))
        self.assertIn("did not list", f.why_not("twitch_chat", "evil.example.test", 443))
        f.approve("twitch_chat", "chat.example.test", 6697)
        self.assertEqual(f.why_not("twitch_chat", "chat.example.test", 6697), "")
        log = (f.home / "logs" / "network.log").read_text(encoding="utf-8")
        self.assertNotIn("REFUSED", log, "asking is not a refusal")

    def test_a_listed_destination_still_needs_your_approval(self):
        self.f.set_open(True)
        self.assertIn("not approved", self.refused("twitch_chat", "chat.example.test", 6697))
        self.assertFalse(self.f.approve("twitch_chat", "never.listed.test", 1), "cannot approve what was not listed")

    def test_open_and_approved_connects_and_counts_every_byte(self):
        self.f.set_open(True)
        self.f.approve("twitch_chat", "chat.example.test", 6697)
        conn = self.f.connect("twitch_chat", "Chat.Example.Test", 6697, tls=False)
        conn.send("hello\r\nworld\n")
        self.assertEqual(conn.readline(), "hello")
        self.assertEqual(conn.readline(), "world")
        self.assertEqual((conn.sent, conn.received), (13, 13))
        self.assertEqual(self.f.connections()[0]["host"], "chat.example.test")
        conn.close()
        self.assertEqual(self.f.connections(), [])
        log = (self.f.home / "logs" / "network.log").read_text(encoding="utf-8")
        self.assertIn("OPENED twitch_chat -> chat.example.test:6697", log)
        self.assertIn("Sent 13 bytes, received 13 bytes", log)

    def test_a_connection_says_when_something_has_arrived(self):
        self.f.set_open(True)
        self.f.approve("twitch_chat", "chat.example.test", 6697)
        conn = self.f.connect("twitch_chat", "chat.example.test", 6697, tls=False)
        self.assertFalse(conn.waiting(), "nothing yet, and it does not wait")
        conn.send("ping\n")
        self.assertTrue(conn.waiting(2))
        self.assertEqual(conn.readline(), "ping")
        self.assertFalse(conn.waiting(0.05))
        conn.close()

    def test_closing_the_funnel_cuts_every_connection(self):
        self.f.set_open(True)
        self.f.approve("twitch_chat", "chat.example.test", 6697)
        conn = self.f.connect("twitch_chat", "chat.example.test", 6697, tls=False)
        self.f.set_open(False, "test")
        self.assertTrue(conn.closed)
        with self.assertRaises(OSError):
            conn.send("still there?")
        self.assertIn("closed", self.refused("twitch_chat", "chat.example.test", 6697))

    def test_withdrawing_approval_cuts_that_connection(self):
        self.f.set_open(True)
        self.f.approve("twitch_chat", "chat.example.test", 6697)
        conn = self.f.connect("twitch_chat", "chat.example.test", 6697, tls=False)
        self.f.approve("twitch_chat", "chat.example.test", 6697, yes=False)
        self.assertTrue(conn.closed)
        self.assertIn("not approved", self.refused("twitch_chat", "chat.example.test", 6697))

    def test_approvals_are_remembered_but_the_switch_is_not(self):
        self.f.approve("twitch_chat", "chat.example.test", 6697)
        self.f.set_open(True)
        again = make_funnel(self.f.home)
        again.declare_all([("twitch_chat", "chat.example.test", 6697, "read chat")])
        self.assertTrue(again.entries()[0]["approved"])
        self.assertFalse(again.is_open, "the funnel must start closed every time")

    def test_refusals_are_logged_in_plain_words(self):
        self.refused("twitch_chat", "chat.example.test", 6697)
        self.assertTrue(any("REFUSED" in line["text"] and "funnel is closed" in line["text"]
                            for line in self.f.recent))


class Guard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.f = make_funnel()
        cls.f.start_guard()

    def test_a_direct_connection_is_blocked_before_anything_is_sent(self):
        s = socket.socket()
        with self.assertRaises(Blocked):
            s.connect(("192.0.2.1", 80))
        with self.assertRaises(Blocked):
            s.connect_ex(("example.com", 80))
        s.close()
        with self.assertRaises(Blocked):
            socket.create_connection(("example.com", 443), 1)

    def test_looking_up_a_web_address_is_blocked(self):
        for call in (lambda: socket.getaddrinfo("example.com", 80), lambda: socket.gethostbyname("example.com"),
                     lambda: socket.gethostbyname_ex("example.com")):
            with self.assertRaises(Blocked):
                call()

    def test_looking_up_the_name_of_an_address_is_blocked(self):
        with self.assertRaises(Blocked):
            socket.gethostbyaddr("192.0.2.1")
        with self.assertRaises(Blocked):
            socket.getnameinfo(("192.0.2.1", 80), 0)
        flags = socket.NI_NUMERICHOST | socket.NI_NUMERICSERV
        self.assertEqual(socket.getnameinfo(("127.0.0.1", 80), flags), ("127.0.0.1", "80"))

    def test_sending_without_connecting_is_blocked(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        with self.assertRaises(Blocked):
            s.sendto(b"hi", ("192.0.2.1", 9))
        s.close()

    def test_listening_to_the_network_is_blocked(self):
        s = socket.socket()
        with self.assertRaises(Blocked):
            s.bind(("0.0.0.0", 0))
        with self.assertRaises(Blocked):
            s.bind(("", 0))
        s.close()

    def test_this_computer_itself_is_still_reachable(self):
        server = EchoServer()                                   # binds to 127.0.0.1: allowed
        s = socket.create_connection(("127.0.0.1", server.port), 2)
        s.sendall(b"ping")
        self.assertEqual(s.recv(10), b"ping")
        s.close()
        self.assertTrue(socket.getaddrinfo("localhost", 80))

    def test_the_funnel_itself_passes_the_guard(self):
        server = EchoServer()
        f = make_funnel()
        seen = []
        real = socket.create_connection

        def dial(host, port, timeout):
            seen.append(funnel_module._inside_funnel())
            return real(("127.0.0.1", server.port), timeout)
        f._dial = dial
        f.declare_all([("p", "site.example.test", 443, "test")])
        f.approve("p", "site.example.test", 443)
        f.set_open(True)
        f.connect("p", "site.example.test", 443, tls=False).close()
        self.assertEqual(seen, [True])
        self.assertFalse(funnel_module._inside_funnel(), "the pass must not stay behind after the call")

    def test_blocked_attempts_from_other_threads_are_blocked_and_reported(self):
        result = []

        def sneaky():
            try:
                socket.create_connection(("example.com", 80), 1)
                result.append("got out")
            except Blocked:
                result.append("blocked")
        t = threading.Thread(target=sneaky, name="plugin:sneaky")
        t.start()
        t.join()
        self.assertEqual(result, ["blocked"])
        self.assertTrue(wait_for(lambda: any("plugin:sneaky" in line["text"] for line in self.f.recent), 2))

    def test_leak_test_passes(self):
        ok, words = self.f.leak_test()
        self.assertTrue(ok, words)
        self.assertIn("passed", words)


class NamedAddresses(unittest.TestCase):
    """Python turns every named address into bytes with its "idna" encoding, found by importing a module the
    first time it is needed; if that first import fails, Python calls the encoding unknown for good. The funnel
    looks it up once at the start (the note at the top of posthawk/funnel.py says why)."""

    def use_it(self, first):
        """A fresh Python: do `first`, then make the encoding's module impossible to import, then use it."""
        code = ("import sys; sys.path.insert(0, sys.argv[1]); " + first +
                "sys.modules['encodings.idna'] = None; print('example.com'.encode('idna').decode())")
        return subprocess.run([sys.executable, "-c", code, str(ROOT)], capture_output=True, text=True, timeout=120)

    def test_the_encoding_for_named_addresses_is_ready_from_the_start(self):
        r = self.use_it("import posthawk.funnel; ")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "example.com"), r.stderr)

    def test_that_check_really_works(self):
        r = self.use_it("")                 # without the funnel, the same failed import leaves it unknown
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("unknown encoding: idna", r.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
