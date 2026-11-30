"""The Twitch chat plugin, against a strict pretend Twitch on this computer (tests/support/fake_twitch.py)
that follows Twitch's chat documentation. Everything goes through a real funnel. The real Twitch is
checked on a PC with a real channel."""
import shutil
import socket
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from support.fake_twitch import FakeTwitch, chat, notice, tags              # noqa: E402
from support.helpers import ROOT, WallUp, wait_for                          # noqa: E402
from support.plugin_bench import load_plugin                                # noqa: E402

sys.path.insert(0, str(ROOT / "plugins" / "twitch_chat"))
import twitch_irc as irc                        # noqa: E402

from posthawk.app import App                    # noqa: E402
from posthawk.bus import Bus                    # noqa: E402
from posthawk.funnel import Funnel              # noqa: E402
from posthawk.plugins import PluginError, read_manifest     # noqa: E402

CH = "hawkstream"


# ============================================================================== no internet needed
class Reading(unittest.TestCase):
    def test_a_tagged_line(self):
        m = irc.parse("@badges=broadcaster/1;display-name=Hawk\\sStream;bits=;emotes= "
                      ":hawk!hawk@hawk.tmi.twitch.tv PRIVMSG #hawkstream :hello there : with colons")
        self.assertEqual(m.command, "PRIVMSG")
        self.assertEqual(m.tags["display-name"], "Hawk Stream")
        self.assertEqual(m.tags["bits"], "")
        self.assertEqual(m.nick, "hawk")
        self.assertEqual(m.params, ["#hawkstream", "hello there : with colons"])
        self.assertEqual(m.text, "hello there : with colons")

    def test_escapes_and_odd_lines(self):
        self.assertEqual(irc.unescape(r"a\sb\:c\\d\ne\x"), "a b;c\\d\nex")
        self.assertEqual(irc.parse("PING :tmi.twitch.tv").params, ["tmi.twitch.tv"])
        self.assertEqual(irc.parse(":tmi.twitch.tv RECONNECT").command, "RECONNECT")
        for nonsense in ("", "   ", "@", ":only.a.prefix", None):
            self.assertEqual(irc.parse(nonsense).command, "", repr(nonsense))

    def test_channel_names_and_links(self):
        for typed in ("HawkStream", "#hawkstream", "@HawkStream", "twitch.tv/hawkstream",
                      "https://www.twitch.tv/HawkStream", "https://www.twitch.tv/hawkstream/videos",
                      "https://www.twitch.tv/popout/hawkstream/chat?popout="):
            self.assertEqual(irc.channel_from(typed), "hawkstream", typed)
        for bad in ("", "hi there", "a", "https://example.com/x y"):
            self.assertEqual(irc.channel_from(bad), "", bad)

    def kinds(self, *lines):
        out = []
        for line in lines:
            m = irc.read_message(irc.parse(line))
            out.append(None if m is None else (m["kind"], m["user"], m["text"], m["count"]))
        return out

    def test_what_each_message_becomes(self):
        self.assertEqual(self.kinds(
            chat(CH, "Ana", "hi everyone", "m1"),
            chat(CH, "Bo", "Cheer100 Cheer50 great stream", "m2", bits=150),
            chat(CH, "Cy", "I spent 2024 cheering Cheer10", "m3", bits=25),
            notice(CH, "sub", "Di", "n1", msg_param_cumulative_months=1, msg_param_sub_plan="1000"),
            notice(CH, "resub", "Ed", "n2", "six months already!", msg_param_cumulative_months=6),
            notice(CH, "subgift", "Fy", "n3", msg_param_recipient_display_name="Gus", msg_param_months=1),
            notice(CH, "subgift", "AnAnonymousGifter", "n4", msg_param_recipient_display_name="Hal"),
            notice(CH, "submysterygift", "Fy", "n5", msg_param_mass_gift_count=5),
            notice(CH, "raid", "raider", "n6", msg_param_displayName="BigRaider", msg_param_viewerCount=42),
            notice(CH, "giftpaidupgrade", "Ivy", "n7"),
            notice(CH, "announcement", "Hawk", "n8", "hello all"),
            notice(CH, "sub", "Jo", "n9", room="1234", source_room="5555", msg_param_cumulative_months=1),
        ), [("chat", "Ana", "hi everyone", 1),
            ("cheer", "Bo", "great stream", 150),
            ("cheer", "Cy", "I spent 2024 cheering Cheer10", 25),      # did not add up: text left alone
            ("sub", "Di", "", 1),
            ("sub", "Ed", "six months already!", 6),
            ("gift_sub", "Fy", "", 1),
            ("gift_sub", "an anonymous gifter", "", 1),
            None,                                                      # the single gifts that follow count
            ("raid", "BigRaider", "", 42),
            ("sub", "Ivy", "", 1),
            None,
            None])                                                     # another channel's, in shared chat

    def test_own_messages_actions_and_empty_ones(self):
        m = irc.read_message(irc.parse(chat(CH, "Hawk", "\x01ACTION waves\x01", "m9", badges="broadcaster/1")))
        self.assertEqual((m["text"], m["owner"]), ("waves", True))
        self.assertIsNone(irc.read_message(irc.parse(chat(CH, "Ana", " ", "m10"))))
        shared = irc.read_message(irc.parse(chat(CH, "Kim", "hi from the other channel", "m11", source_room="5555")))
        self.assertEqual(shared["kind"], "chat", "chat in a shared chat is still chat")


# ============================================================================== through the funnel
class Base(unittest.TestCase):
    def setUp(self):
        self.tw = FakeTwitch(CH)
        self.addCleanup(self.tw.close)
        home = Path(tempfile.mkdtemp())
        (home / "data").mkdir()
        (home / "logs").mkdir()
        self.home = home
        self.funnel = Funnel(home / "data", home / "logs", Bus())
        # pretend irc-ws.chat.twitch.tv is on the internet; really it is the pretend Twitch on this computer
        self.funnel._dial = lambda host, port, timeout: socket.create_connection(("127.0.0.1", self.tw.port), timeout)
        info = read_manifest(ROOT / "plugins" / "twitch_chat")
        self.funnel.declare_all([("twitch_chat", n["host"], n["port"], n["why"]) for n in info.network])
        self.funnel.approve("twitch_chat", "irc-ws.chat.twitch.tv", 443)
        self.funnel.set_open(True)
        self.plugins = []

    def tearDown(self):
        for p in self.plugins:
            p._host.stop_flag.set()
            p.cancel()
            p.stop()
        self.assertEqual(self.tw.problems, [], "everything the plugin sent is what Twitch accepts")

    def plugin(self, **settings):
        settings.setdefault("channel", "HawkStream")
        _, p = load_plugin("twitch_chat", self.home / "logs", **settings)
        p.tls = False                           # the pretend Twitch has no encryption
        p._host.manager.funnel = self.funnel
        p.start()
        self.plugins.append(p)
        return p

    @staticmethod
    def drive(p, until, seconds=5.0):
        """Let the plugin work (as PostHawk would, tick after tick) until until() is true."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            p.tick()
            if until():
                return True
        return bool(until())

    @staticmethod
    def posted(p):
        return [(kind, d["user"], d.get("text", ""), d.get("count", 1)) for kind, d in p._host.posted]


class Starting(Base):
    def test_what_is_missing_is_explained(self):
        for typed, words in (("", "Type your Twitch channel"), ("two words here", "not understood")):
            _, p = load_plugin("twitch_chat", self.home / "logs", channel=typed)
            with self.assertRaises(PluginError) as caught:
                p.start()
            self.assertIn(words, str(caught.exception))

    def test_the_plugin_card(self):
        info = read_manifest(ROOT / "plugins" / "twitch_chat")
        self.assertEqual(info.problem, "")
        self.assertEqual([(n["host"], n["port"]) for n in info.network], [("irc-ws.chat.twitch.tv", 443)])
        self.assertFalse(info.default_on)


class ReadingChat(Base):
    def test_joining_and_reading(self):
        p = self.plugin()
        self.assertTrue(self.drive(p, lambda: "Reading #hawkstream" in (p._host.notes or [""])[-1]))
        self.assertEqual([line.split(" ")[0] for line in self.tw.got], ["CAP", "PASS", "NICK", "JOIN"])
        self.assertEqual(self.tw.got[0], "CAP REQ :twitch.tv/tags twitch.tv/commands")
        self.assertEqual(self.tw.got[3], "JOIN #hawkstream")
        self.tw.send(chat(CH, "Ana", "hi everyone", "m1"),
                     chat(CH, "Hawk", "my own message", "m2", badges="broadcaster/1,subscriber/0"),
                     chat(CH, "Nightbot", "Follow the stream!", "m3"),
                     chat(CH, "Bo", "!uptime", "m4"),
                     chat(CH, "Bo", "Cheer100 love it", "m5", bits=100),
                     notice(CH, "resub", "Ed", "n1", "six months!", msg_param_cumulative_months=6),
                     notice(CH, "submysterygift", "Fy", "n2", msg_param_mass_gift_count=3),
                     *[notice(CH, "subgift", "Fy", f"g{i}", msg_param_recipient_display_name=f"R{i}") for i in range(3)],
                     notice(CH, "raid", "raider", "n3", msg_param_displayName="BigRaider", msg_param_viewerCount=42),
                     chat(CH, "Ana", "hi everyone", "m1"))                  # the same message twice
        self.assertTrue(self.drive(p, lambda: len(p._host.posted) >= 7))
        self.drive(p, lambda: False, seconds=0.3)              # anything more would arrive by now
        self.assertEqual(self.posted(p), [
            ("chat", "Ana", "hi everyone", 1),
            ("cheer", "Bo", "love it", 100),
            ("sub", "Ed", "six months!", 6),
            ("gift_sub", "Fy", "", 1), ("gift_sub", "Fy", "", 1), ("gift_sub", "Fy", "", 1),
            ("raid", "BigRaider", "", 42)])
        self.assertEqual({d["platform"] for _, d in p._host.posted}, {"twitch"})
        self.assertIn("7 messages so far", p._host.notes[-1])
        self.assertEqual(len(self.funnel.connections()), 1)

    def test_my_messages_and_commands_when_asked(self):
        p = self.plugin(answer_my_messages=True, skip_commands=False, ignore_users="")
        self.assertTrue(self.drive(p, lambda: self.tw.connected.is_set()))
        self.tw.send(chat(CH, "Hawk", "hello chat", "m1", badges="broadcaster/1"),
                     chat(CH, "Nightbot", "!commands", "m2"))
        self.assertTrue(self.drive(p, lambda: len(p._host.posted) == 2))

    def test_ping_is_answered_with_the_same_text(self):
        p = self.plugin()
        self.assertTrue(self.drive(p, lambda: self.tw.connected.is_set()))
        self.tw.send("PING :tmi.twitch.tv")
        self.assertTrue(self.drive(p, lambda: "PONG :tmi.twitch.tv" in self.tw.got))

    def test_twitch_asking_to_reconnect(self):
        p = self.plugin()
        self.assertTrue(self.drive(p, lambda: self.tw.connected.is_set()))
        self.tw.connected.clear()
        self.tw.send(":tmi.twitch.tv RECONNECT")
        self.assertTrue(self.drive(p, lambda: self.tw.logins == 2 and self.tw.connected.is_set()))
        self.assertEqual(self.tw.got.count("JOIN #hawkstream"), 2, "it joined the channel again")

    def test_a_dropped_connection_comes_back(self):
        p = self.plugin()
        self.assertTrue(self.drive(p, lambda: self.tw.connected.is_set()))
        self.tw.connected.clear()
        self.tw.hang_up()
        self.assertTrue(self.drive(p, lambda: p.ws is None))
        self.assertIn("Trying again in 2 seconds", p._host.notes[-1])
        p.next_try = 0
        self.assertTrue(self.drive(p, lambda: self.tw.connected.is_set()))

    def test_a_quiet_line_is_checked_then_replaced(self):
        p = self.plugin()
        self.assertTrue(self.drive(p, lambda: p.joined))
        p.last_heard -= 250
        self.assertTrue(self.drive(p, lambda: "PING :posthawk" in self.tw.got), "it asks whether the line is alive")
        p.last_heard -= 400
        p.tick()
        self.assertIsNone(p.ws, "nothing heard for 5 minutes: connect again")


class Problems(Base):
    def test_the_read_only_login_refused(self):
        self.tw.accept_login = False
        p = self.plugin()
        self.assertTrue(self.drive(p, lambda: p.ws is None and p.next_try > time.monotonic() + 200))
        self.assertIn("refused the read-only login", p._host.notes[-1])
        self.assertTrue(any(level == "bad" for level, _ in p._host.lines))

    def test_a_channel_twitch_does_not_confirm(self):
        self.tw.confirm_join = False
        p = self.plugin(channel="nosuchchannel")
        self.assertTrue(self.drive(p, lambda: p.ws is not None))
        p.joined_by = 0
        p.tick()
        self.assertIn("has not confirmed the channel #nosuchchannel", p._host.notes[-1])

    def test_the_funnel_closed_then_opened(self):
        self.funnel.set_open(False)
        p = self.plugin()
        p.tick()
        self.assertIn("approve irc-ws.chat.twitch.tv", p._host.notes[-1])
        self.assertEqual(self.tw.logins, 0)
        self.funnel.set_open(True)
        p.next_try = 0
        self.assertTrue(self.drive(p, lambda: self.tw.connected.is_set()))

    def test_switching_off_cuts_the_line_at_once(self):
        p = self.plugin()
        self.assertTrue(self.drive(p, lambda: self.tw.connected.is_set()))
        p._host.stop_flag.set()
        p.cancel()
        self.assertTrue(self.tw.gone.wait(3), "the pretend Twitch saw PostHawk leave")
        self.assertEqual(self.funnel.connections(), [])


# ============================================================================== the whole show
class InTheRealApp(unittest.TestCase):
    def test_a_raid_reaches_the_show_through_the_funnel(self):
        tw = FakeTwitch(CH)
        self.addCleanup(tw.close)
        root = Path(tempfile.mkdtemp())
        shutil.copytree(ROOT / "plugins" / "twitch_chat", root / "plugins" / "twitch_chat")
        app = App(root, home=root, wall=WallUp())
        try:
            app.plugins.set_values("twitch_chat", {"channel": "HawkStream"})
            app.plugins.set_enabled("twitch_chat", True)
            real_connect = app.funnel.connect
            app.funnel._dial = lambda host, port, timeout: socket.create_connection(("127.0.0.1", tw.port), timeout)
            app.funnel.connect = lambda plugin, host, port, tls=True, timeout=10: real_connect(
                plugin, host, port, tls=False, timeout=timeout)
            self.assertTrue(app.funnel.approve("twitch_chat", "irc-ws.chat.twitch.tv", 443))
            app.funnel.set_open(True)
            watch = app.bus.mailbox("test", ["audience.in"])
            got = []

            def arrived():
                while True:
                    msg = watch.get_nowait()
                    if msg is None:
                        return got
                    got.append(msg[1])

            app.start()
            app.start_show()
            self.assertTrue(tw.connected.wait(10), app.plugins.describe())
            tw.send(notice(CH, "raid", "raider", "r1", msg_param_displayName="BigRaider", msg_param_viewerCount=42))
            self.assertTrue(wait_for(lambda: arrived(), 10))
            event = got[0]
            self.assertEqual((event.kind, event.user, event.count, event.platform), ("raid", "BigRaider", 42, "twitch"))
        finally:
            app.shutdown()
        self.assertEqual(tw.problems, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
