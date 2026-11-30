"""The WebSocket client: the handshake, messages of every size, split messages, ping/pong, closing,
time-outs in the middle of a message, size limits, and the "this computer only" rule."""
import socket
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support.helpers import wait_for            # noqa: E402
from support.wsserver import ServerConn, WSServer   # noqa: E402

from posthawk.funnel import install_guard       # noqa: E402
from posthawk.websocket import (ConnectionClosed, WebSocket, WebSocketError, accept_key,  # noqa: E402
                                connect_local, mask)

install_guard()                                 # exactly as in the real app


def echo(conn):
    while True:
        conn.send_text(conn.recv_text(timeout=10))


class Basics(unittest.TestCase):
    def test_the_standard_example_handshake_key(self):
        # the example given in the WebSocket standard itself (RFC 6455, section 1.3)
        self.assertEqual(accept_key("dGhlIHNhbXBsZSBub25jZQ=="), "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")

    def test_masking_twice_gives_the_original_back(self):
        data = bytes(range(256)) * 3
        self.assertEqual(mask(mask(data, b"abcd"), b"abcd"), data)
        self.assertNotEqual(mask(data, b"abcd"), data)
        self.assertEqual(mask(b"", b"abcd"), b"")


class Talking(unittest.TestCase):
    def setUp(self):
        self.server = WSServer(echo)
        self.ws = connect_local(self.server.port, timeout=5)

    def tearDown(self):
        self.ws.close()
        self.server.close()

    def test_messages_of_every_size_go_there_and_back(self):
        for size in (0, 1, 125, 126, 127, 65535, 65536, 300000):
            text = ("x" * size) if size else ""
            self.ws.send_text(text)
            self.assertEqual(self.ws.recv(timeout=10), text, size)
        self.ws.send_text("héllo \U0001F985")
        self.assertEqual(self.ws.recv(timeout=5), "héllo \U0001F985")
        self.assertTrue(all(self.server.conns[0].client_frames_masked), "a client must mask every frame")

    def test_the_handshake_asks_politely(self):
        self.ws.send_text("hi")
        self.ws.recv(timeout=5)
        request = self.server.requests[0]
        self.assertTrue(request.startswith("GET / HTTP/1.1"))
        self.assertIn("Upgrade: websocket", request)
        self.assertIn("Sec-WebSocket-Version: 13", request)


class ServerBehaviour(unittest.TestCase):
    def run_with(self, handler, **kw):
        self.server = WSServer(handler, **kw)
        self.addCleanup(self.server.close)
        return connect_local(self.server.port, timeout=5)

    def test_a_message_split_into_pieces_is_put_back_together(self):
        def split(conn):
            conn.send(0x1, b"Hel", fin=False)
            conn.send(0x9, b"are you there?")      # a ping in the middle is allowed
            conn.send(0x0, b"lo ", fin=False)
            conn.send(0x0, b"world", fin=True)
            conn.got_pong = conn.recv_frame(5)
            time.sleep(0.5)
        ws = self.run_with(split)
        self.assertEqual(ws.recv(timeout=5), "Hello world")
        self.assertTrue(wait_for(lambda: getattr(self.server.conns[0], "got_pong", None) is not None, 3))
        fin, opcode, payload = self.server.conns[0].got_pong
        self.assertEqual((opcode, payload), (0xA, b"are you there?"))
        ws.close()

    def test_a_timeout_in_the_middle_of_a_message_loses_nothing(self):
        def slow(conn):
            whole = ServerConn.frame(0x1, ("y" * 1000).encode())
            conn.send_raw(whole[:300])
            time.sleep(0.6)
            conn.send_raw(whole[300:])
            time.sleep(0.5)
        ws = self.run_with(slow)
        self.assertIsNone(ws.recv(timeout=0.2), "nothing complete yet")
        self.assertEqual(ws.recv(timeout=3), "y" * 1000)
        ws.close()

    def test_nothing_arriving_is_not_an_error(self):
        ws = self.run_with(lambda conn: time.sleep(1))
        self.assertIsNone(ws.recv(timeout=0.2))
        ws.close()

    def test_the_other_side_closing_is_reported(self):
        def bye(conn):
            conn.send(0x8, b"\x03\xe8")
            time.sleep(0.5)
        ws = self.run_with(bye)
        with self.assertRaises(ConnectionClosed):
            ws.recv(timeout=3)
        self.assertTrue(ws.closed)
        with self.assertRaises(ConnectionClosed):
            ws.send_text("anyone?")

    def test_the_other_side_vanishing_is_reported(self):
        ws = self.run_with(lambda conn: conn.close())
        with self.assertRaises(ConnectionClosed):
            ws.recv(timeout=3)

    def test_oversized_messages_are_refused(self):
        def big(conn):
            conn.send_text("z" * 5000)
            time.sleep(0.5)
        self.server = WSServer(big)
        self.addCleanup(self.server.close)
        sock = socket.create_connection(("127.0.0.1", self.server.port), 5)
        from posthawk.websocket import _SocketPipe
        ws = WebSocket(_SocketPipe(sock), host="localhost", max_message=1000)
        with self.assertRaises(WebSocketError):
            ws.recv(timeout=3)
        ws.close()

    def test_a_wrong_or_refused_handshake_is_explained(self):
        for accept, words in (("wrong", "handshake wrongly"), ("refuse", "refused")):
            server = WSServer(lambda conn: time.sleep(1), accept=accept)
            try:
                with self.assertRaises(WebSocketError) as caught:
                    connect_local(server.port, timeout=3)
                self.assertIn(words, str(caught.exception))
            finally:
                server.close()


class ThroughTheFunnel(unittest.TestCase):
    def test_a_websocket_can_run_over_an_approved_funnel_connection(self):
        import tempfile
        from posthawk.bus import Bus
        from posthawk.funnel import Funnel
        server = WSServer(echo)
        self.addCleanup(server.close)
        home = Path(tempfile.mkdtemp())
        (home / "data").mkdir()
        (home / "logs").mkdir()
        funnel = Funnel(home / "data", home / "logs", Bus())
        # pretend "events.example.test" is on the internet; really it is the local test server
        funnel._dial = lambda host, port, timeout: socket.create_connection(("127.0.0.1", server.port), timeout)
        funnel.declare_all([("demo", "events.example.test", 443, "read events")])
        funnel.approve("demo", "events.example.test", 443)
        funnel.set_open(True)
        conn = funnel.connect("demo", "events.example.test", 443, tls=False)
        ws = WebSocket(conn, host="events.example.test", path="/socket")
        ws.send_text("through the funnel")
        self.assertEqual(ws.recv(timeout=5), "through the funnel")
        self.assertIn("GET /socket HTTP/1.1", server.requests[0])
        self.assertGreater(conn.sent, 0)
        ws.close()
        self.assertEqual(funnel.connections(), [], "closing the WebSocket closes the funnel connection")


class OnlyThisComputer(unittest.TestCase):
    def test_connect_local_refuses_other_computers(self):
        with self.assertRaises(WebSocketError) as caught:
            connect_local(80, host="example.com")
        self.assertIn("only connects to this computer", str(caught.exception))

    def test_nothing_listening_is_explained(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()                               # a port with nothing on it
        with self.assertRaises(WebSocketError) as caught:
            connect_local(port, timeout=2)
        self.assertIn("nothing is answering", str(caught.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
