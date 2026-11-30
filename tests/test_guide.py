"""Every example in docs/PLUGIN_GUIDE.md is copied out of the guide, loaded as a real plugin and run,
so the guide can never drift away from how PostHawk really works."""
import json
import re
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support.helpers import ROOT, WallUp, wait_for      # noqa: E402

from posthawk.app import App                    # noqa: E402

GUIDE = (ROOT / "docs" / "PLUGIN_GUIDE.md").read_text(encoding="utf-8")


def examples():
    """{folder name: (plugin.json text, plugin.py text)} for every '### Example: `name`' section."""
    found = {}
    for name, body in re.findall(r"### Example: `([a-z0-9_]+)`\n(.*?)(?=\n### |\n## |\Z)", GUIDE, re.S):
        card = re.search(r"```json\n(.*?)\n```", body, re.S)
        code = re.search(r"```python\n(.*?)\n```", body, re.S)
        found[name] = (card.group(1) if card else None, code.group(1) if code else None)
    return found


class ChatServer:
    """Stands in for 'chat.example.com': sends one chat line to whoever connects, then stays quiet."""

    def __init__(self, line):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(2)
        self.port = self.sock.getsockname()[1]
        self.line = line
        self.clients = []
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            self.clients.append(conn)
            conn.sendall(self.line.encode("utf-8"))

    def close(self):
        for c in self.clients:
            c.close()
        self.sock.close()


class GuideExamples(unittest.TestCase):
    def test_the_guide_has_an_example_for_every_slot(self):
        found = examples()
        slots = set()
        for name, (card, code) in found.items():
            self.assertIsNotNone(card, f"{name}: no plugin.json block")
            self.assertIsNotNone(code, f"{name}: no plugin.py block")
            slots.add(json.loads(card)["slot"])
        self.assertEqual(slots, {"extra", "chat", "brain", "voice", "vision", "filter", "broadcast", "hearing"})

    def test_every_example_runs_in_a_real_show(self):
        root = Path(tempfile.mkdtemp())
        for name, (card, code) in examples().items():
            folder = root / "plugins" / name
            folder.mkdir(parents=True)
            (folder / "plugin.json").write_text(card, encoding="utf-8")
            (folder / "plugin.py").write_text(code + "\n", encoding="utf-8")
        server = ChatServer("Ana: hello from the example chat server\n")
        app = App(root, home=root, wall=WallUp())
        try:
            for info in app.plugins.describe():
                self.assertEqual(info["problem"], "", info["id"])
                app.settings.set_plugin_enabled(info["id"], True)
            app.settings.set("show.caption_chars_per_second", 1000)
            # The example chat connects to chat.example.com through the funnel. Point the funnel at the local
            # stand-in server instead, without encryption, and approve the destination the example listed.
            real_connect = app.funnel.connect
            app.funnel._dial = lambda host, port, timeout: socket.create_connection(("127.0.0.1", server.port), timeout)
            app.funnel.connect = lambda plugin, host, port, tls=True, timeout=10: real_connect(
                plugin, host, port, tls=False, timeout=timeout)
            entry = app.funnel.entries()[0]
            self.assertEqual((entry["plugin"], entry["host"], entry["port"]), ("example_chat", "chat.example.com", 6697))
            self.assertTrue(app.funnel.approve("example_chat", "chat.example.com", 6697))
            app.funnel.set_open(True)
            watch = app.bus.mailbox("test", ["*"])
            seen = []

            def of(topic):
                while True:
                    msg = watch.get_nowait()
                    if msg is None:
                        break
                    seen.append(msg)
                return [d for (t, d) in seen if t == topic]

            app.start()
            app.start_show()
            self.assertTrue(wait_for(lambda: app.state == "live", 10))
            states = {p["id"]: p["state"] for p in app.plugins.describe()}
            self.assertEqual(set(states.values()), {"ready"}, states)

            # chat example: the line from the server arrived, was answered by the example brain, and was spoken
            self.assertTrue(wait_for(lambda: any(d["summary"].startswith("Ana: hello from the example")
                                                 for d in of("turn.end")), 10), of("log"))
            end = [d for d in of("turn.end") if d["summary"].startswith("Ana:")][0]
            self.assertEqual(end["reply"], "This is where the model's reply would appear, one piece at a time.")
            self.assertTrue(of("voice.said"), "the example voice reported each sentence as said")
            self.assertTrue(any("example_chat" in line["text"] and "OPENED" in line["text"]
                                for line in app.funnel.recent))
            self.assertEqual(app.plugins.hosts["example_chat"].message, "connected")

            # filter example: shouting is calmed down before anyone reads it
            app.submit("chat", user="Bo", text="THIS IS A VERY LOUD MESSAGE", platform="rehearsal")
            self.assertTrue(wait_for(lambda: any(d["summary"] == "Bo: this is a very loud message"
                                                 for d in of("audience")), 5))

            # caption file example: the file holds the sentence being said, and is cleared after each reply
            captions = root / "plugins" / "caption_file" / "captions.txt"
            self.assertTrue(captions.is_file())
            self.assertTrue(wait_for(lambda: len(of("turn.end")) >= 2 and captions.read_text(encoding="utf-8") == "", 10))

            # hearing example: a typed line is answered as the streamer's, not a viewer's (written only now:
            # said while the chat example's reply was on air, it would rightly cut that reply short)
            (root / "plugins" / "example_hearing" / "say.txt").write_text("hello from the hearing example\n",
                                                                         encoding="utf-8")
            self.assertTrue(wait_for(lambda: any(d["summary"] == "You (mic): hello from the hearing example"
                                                 for d in of("turn.end")), 10))

            # vision example: one note, not repeated
            self.assertEqual([d["text"] for d in of("vision.note")], ["a chat window is open"])

            # broadcast example: noticed the show going live, without a stream key
            self.assertTrue(any("The show went live (no stream key yet)" in d["text"] for d in of("log")))
        finally:
            app.shutdown()
            server.close()

    def test_the_chat_example_waits_politely_while_the_funnel_is_closed(self):
        root = Path(tempfile.mkdtemp())
        card, code = examples()["example_chat"]
        folder = root / "plugins" / "example_chat"
        folder.mkdir(parents=True)
        (folder / "plugin.json").write_text(card, encoding="utf-8")
        (folder / "plugin.py").write_text(code + "\n", encoding="utf-8")
        app = App(root, home=root, wall=WallUp())
        try:
            app.settings.set_plugin_enabled("example_chat", True)
            app.start()
            app.start_show()
            self.assertTrue(wait_for(lambda: "funnel is closed" in app.plugins.hosts["example_chat"].message, 8))
            self.assertEqual(app.plugins.hosts["example_chat"].state, "ready")
        finally:
            app.shutdown()


if __name__ == "__main__":
    unittest.main(verbosity=2)
