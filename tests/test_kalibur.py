"""KaliburOfKuda, its own program, driven from PostHawk: plugins/studio/kalibur_link.py (the mouth, thinking, looks
reactions and her mood, over its remote control), plugins/studio/feelings.py (her own words setting off her emotes
and her mood) and posthawk/kalibur_launch.py (the Open KaliburOfKuda button).
With a stand-in KaliburOfKuda that answers its protocol (docs/REMOTE_CONTROL.md in the KaliburOfKuda2d folder).
Standard library only."""
import json
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support.helpers import ROOT                # noqa: E402

sys.path.insert(0, str(ROOT / "plugins" / "studio"))
import feelings                                 # noqa: E402
import kalibur_link as K                        # noqa: E402
from posthawk import kalibur_launch             # noqa: E402


class StandIn:
    """A pretend KaliburOfKuda's Other programs: one JSON command per line, one answer each, on 127.0.0.1."""

    def __init__(self, reactions=("blink", "wink", "curious")):
        self.reactions = reactions
        self.got = []
        self.conns = []
        self.server = socket.socket()
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(4)
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            self.conns.append(conn)
            threading.Thread(target=self._talk, args=(conn,), daemon=True).start()

    def _talk(self, conn):
        with conn, conn.makefile("rb") as lines:
            for line in iter(lines.readline, b""):
                command = json.loads(line)
                self.got.append(command)
                if command["do"] == "hello":
                    answer = {"ok": True, "program": "KaliburOfKuda", "version": "3.0.0a23", "rig": "Persphone",
                              "reactions": list(self.reactions)}
                elif command["do"] == "react" and command["name"] not in self.reactions:
                    answer = {"ok": False, "error": f"\"{command['name']}\" is not one of its reactions."}
                else:
                    answer = {"ok": True}
                conn.sendall((json.dumps(answer) + "\n").encode("utf-8"))

    def close(self):
        try:
            self.server.shutdown(socket.SHUT_RDWR)      # unblocks accept() on Linux; Windows says not connected
        except OSError:
            pass
        self.server.close()
        for conn in self.conns:
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def did(self):
        return [(c["do"], c.get("name"), c.get("value", c.get("level", c.get("release")))) for c in self.got]


class Link(unittest.TestCase):
    def setUp(self):
        self.her = StandIn()
        self.addCleanup(self.her.close)
        self.clock = [100.0]
        self.link = K.KaliburLink(self.her.port, clock=lambda: self.clock[0], start=False)
        self.addCleanup(self.link.close)

    def step(self, seconds=0.0):
        self.clock[0] += seconds
        self.link.step()
        time.sleep(0.05)                    # the stand-in writes down what it got on its own thread

    def test_it_says_hello_then_moves_her_mouth_while_the_voice_speaks(self):
        self.step()
        self.assertTrue(self.link.connected, self.link.problem)
        self.assertEqual(self.link.who["rig"], "Persphone")
        self.assertEqual(self.her.did(), [("hello", None, None)], "quiet: nothing more to say")
        self.link.tell(True, 0.62, False)
        self.step(1 / 30)
        self.assertEqual(self.her.did()[1:], [("voice", None, 0.62), ("dial", "speaking", 1)])
        self.assertEqual(self.her.got[1]["hold"], K.VOICE_HOLD, "the mouth closes by itself if PostHawk stops")
        self.link.tell(True, 0.3, False)
        self.step(1 / 30)
        self.assertEqual(self.her.did()[3:], [("voice", None, 0.3)], "the speaking dial only twice a second")
        self.link.tell(False, 0.0, False)
        self.step(1 / 30)
        self.assertEqual(self.her.did()[4:], [("dial", "speaking", True)], "done speaking: let go at once")
        self.step(1 / 30)
        self.assertEqual(len(self.her.got), 5, "quiet again: nothing sent")

    def test_thinking_looks_and_reactions(self):
        self.link.tell(False, 0.0, False, reactions=[(1, "happy")])
        self.step()
        self.link.tell(False, 0.0, True, look=(-0.5, 0.2), reactions=[(1, "happy"), (2, "curious"), (3, "happy")])
        self.step(0.1)
        self.assertEqual(self.her.did(), [("hello", None, None), ("dial", "thinking", 1), ("dial", "look_x", -0.5),
                                          ("dial", "look_y", 0.2), ("react", "curious", None),
                                          ("react", "happy", None)],
                         "a reaction from before she was there is not played; one her rig lacks does no harm")
        self.assertTrue(self.link.connected)
        self.step(0.1)
        self.assertEqual(len(self.her.got), 6, "nothing new: nothing sent")
        self.step(0.5)
        self.assertEqual([d for d in self.her.did()[6:]], [("dial", "thinking", 1), ("dial", "look_x", -0.5),
                                                          ("dial", "look_y", 0.2)], "held dials sent again in time")
        self.link.tell(False, 0.0, False)
        self.step(0.1)
        self.assertEqual(self.her.did()[9:], [("dial", "thinking", True), ("dial", "look_x", True),
                                              ("dial", "look_y", True)], "let go: KaliburOfKuda's own look again")

    def test_her_mood_is_sent_when_it_changes_and_given_back(self):
        self.link.tell(False, 0.0, False)                   # no word about her mood: hers to choose in KaliburOfKuda
        self.step()
        self.link.tell(False, 0.0, False, mood="")
        self.step(0.1)
        self.assertEqual(self.her.did(), [("hello", None, None)], "no mood yet: a mood chosen by hand is left alone")
        self.link.tell(False, 0.0, False, mood="shy")
        self.step(0.1)
        self.step(0.1)
        self.assertEqual(self.her.did()[1:], [("mood", "shy", None)], "once, not every round")
        self.link.tell(False, 0.0, False, mood="excited")
        self.step(0.1)
        self.link.tell(False, 0.0, False, mood="")
        self.step(0.1)
        self.assertEqual(self.her.did()[2:], [("mood", "excited", None), ("mood", "none", None)], "faded: given back")
        self.link.tell(False, 0.0, False, mood=None)
        self.step(0.1)
        self.assertEqual(len(self.her.got), 4, "a layer that does not follow the AI says nothing about her mood")

    def test_when_she_is_not_listening_it_says_so_and_tries_again(self):
        port = self.her.port
        self.her.close()
        lone = K.KaliburLink(port, clock=lambda: self.clock[0], start=False)
        self.addCleanup(lone.close)
        lone.step()
        self.assertFalse(lone.connected)
        self.assertIn(f"KaliburOfKuda is not listening on port {port}: press Open KaliburOfKuda", lone.problem)
        her = StandIn()
        self.addCleanup(her.close)
        lone.port = her.port
        lone._connect = lambda: socket.create_connection(("127.0.0.1", her.port), timeout=0.5)
        self.clock[0] += 1.0
        lone.step()
        self.assertFalse(lone.connected, "not again straight away")
        self.clock[0] += 1.5
        lone.step()
        self.assertTrue(lone.connected, lone.problem)
        self.assertEqual(lone.problem, "")
        her.close()                         # KaliburOfKuda closed
        time.sleep(0.1)
        lone.tell(True, 0.5, False)
        lone.step()
        self.assertFalse(lone.connected)
        self.assertIn("stopped answering", lone.problem)

    def test_its_own_thread(self):
        link = K.KaliburLink(self.her.port)
        self.addCleanup(link.close)
        link.tell(True, 0.4, False)
        end = time.monotonic() + 5
        while sum(1 for c in self.her.got if c["do"] == "voice") < 3 and time.monotonic() < end:
            time.sleep(0.02)
        self.assertGreaterEqual(sum(1 for c in self.her.got if c["do"] == "voice"), 3, "about 30 a second")
        link.close()


class HerOwnWords(unittest.TestCase):
    def test_stage_directions_become_emotes(self):
        self.assertEqual(feelings.emotes_of(["flutters her wings happily"]), ["flutter"])
        self.assertEqual(feelings.emotes_of(["ear twitch", "winks", "giggles"]), ["twitch", "wink"], "two at most")
        self.assertEqual(feelings.emotes_of(["Flutter", "flutter"]), ["flutter"], "the bare name; each once")
        self.assertEqual(feelings.emotes_of(["tilts her head"]), ["curious"])
        self.assertEqual(feelings.emotes_of(["looks around the tavern, eyes landing on a bard"]), ["curious"])
        self.assertEqual(feelings.emotes_of(["pours a mug of cider"]), [], "nothing she has an emote for")
        for emote in feelings.emotes_of(["wink", "blink", "twitch", "happy", "curious", "flutter"]):
            self.assertIn(emote, feelings.EMOTES)

    def test_words_and_directions_lean_her_mood(self):
        self.assertEqual(set(feelings.leanings("Haha, thank you, I love that!")), {"cheerful"})
        self.assertEqual(set(feelings.leanings("Hmm, I wonder how that works.")), {"curious"})
        self.assertEqual(set(feelings.leanings("So.", ["yawns and stretches"])), {"sleepy"})
        self.assertEqual(feelings.leanings("", ["mood: shy"]), {"shy": feelings.MOST}, "she may name it herself")
        self.assertEqual(feelings.leanings("The bridge is forty paces long."), {})
        self.assertLessEqual(max(feelings.leanings("haha hehe lol yay thanks, so fun, so nice!").values()),
                             feelings.ONCE, "one sentence moves a mood only so far")

    def test_her_mood_builds_holds_changes_and_fades(self):
        f = feelings.Feelings()
        self.assertEqual(f.heard("That is a nice hat.", [], 0), ([], ""), "nothing to go by: no mood")
        emotes, mood = f.heard("Haha, thank you!", [], 5)
        self.assertEqual((emotes, mood), (["happy"], "cheerful"))
        self.assertEqual(f.heard("Hehe, yay!", [], 8), ([], "cheerful"), "word emotes only now and then")
        self.assertEqual(f.heard("Hmm.", [], 12)[1], "cheerful", "one sentence does not throw her mood about")
        f.heard("Um, I guess so, sorry.", ["blushes"], 20)
        self.assertEqual(f.heard("Don't tease me, I am so embarrassed.", ["hides her face"], 26)[1], "shy",
                         "she kept at it: her mood changed")
        self.assertEqual(f.later(60), "shy")
        self.assertEqual(f.later(26 + 6 * feelings.HALF_LIFE), "", "it fades by itself")
        self.assertEqual(f.heard("Wow!", ["mood: excited"], 400)[1], "excited")
        self.assertEqual(f.clear(), "")


class Launch(unittest.TestCase):
    def setUp(self):
        self.top = Path(tempfile.mkdtemp())
        self.posthawk = self.top / "PostHawk"
        self.posthawk.mkdir()

    def kalibur(self, name="KaliburOfKuda"):
        folder = self.top / name
        folder.mkdir()
        (folder / "start_kalibur.py").write_text("# stand-in\n", encoding="utf-8")
        return folder

    def test_it_finds_kaliburofkuda_beside_posthawk_and_starts_it_connected(self):
        started = []
        nobody = lambda: socket.create_connection(("127.0.0.1", 9), timeout=0.2)    # noqa: E731
        words, found = kalibur_launch.open_kalibur("", self.posthawk, connect=nobody, python="py",
                                                   spawn=lambda cmd, **kw: started.append((cmd, kw)))
        self.assertEqual((words, found, started), ("", None, []), "not there: the page asks where it is")
        self.kalibur("KaliburOfKudAv3")                 # a closed, older KaliburOfKuda beside it is never started
        self.assertEqual(kalibur_launch.open_kalibur("", self.posthawk, connect=nobody, python="py",
                                                     spawn=lambda cmd, **kw: started.append((cmd, kw))),
                         ("", None))
        self.assertEqual(started, [])
        folder = self.kalibur()
        words, found = kalibur_launch.open_kalibur("", self.posthawk, connect=nobody, python="py",
                                                   spawn=lambda cmd, **kw: started.append((cmd, kw)))
        self.assertEqual(found, folder)
        self.assertEqual(started[0][0], ["py", str(folder / "start_kalibur.py"), "--connect"])
        self.assertEqual(started[0][1]["cwd"], str(folder))
        self.assertIn("Starting KaliburOfKuda, with Spout2 and Other programs on", words)
        newer = self.kalibur("KaliburOfKuda2d")
        self.assertEqual(kalibur_launch.find_folder("", self.posthawk), newer, "KaliburOfKuda 2D is looked for first")
        self.assertEqual(kalibur_launch.find_folder(str(folder), self.posthawk), folder, "the one chosen before stays")
        elsewhere = self.kalibur("somewhere else")
        self.assertEqual(kalibur_launch.find_folder(str(elsewhere), self.posthawk), elsewhere, "the one chosen first")
        self.assertEqual(kalibur_launch.find_folder(str(self.top / "gone"), self.posthawk), newer)

    def test_already_open_nothing_is_started(self):
        her = StandIn()
        self.addCleanup(her.close)
        self.kalibur()
        started = []
        words, found = kalibur_launch.open_kalibur("", self.posthawk, her.port,
                                                   spawn=lambda cmd, **kw: started.append(cmd))
        self.assertEqual((started, found), ([], None))
        self.assertEqual(words, "KaliburOfKuda is open already (Persphone): she shows on a KaliburOfKuda layer.")


if __name__ == "__main__":
    unittest.main(verbosity=2)
