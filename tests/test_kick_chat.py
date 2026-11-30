"""The Kick chat plugin, against a pretend Kick on this computer (tests/support/fake_kick.py): kick.com's
channel lookup and Kick's chat service (the Pusher protocol). Everything goes through a real funnel.
Kick's chat connection is not official; the real Kick is checked on a PC with a real channel."""
import json
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from support.fake_kick import KEY, FakeKick, chat_event, gift_event, host_event, sub_event    # noqa: E402
from support.helpers import ROOT, WallUp, wait_for                                      # noqa: E402
from support.plugin_bench import load_plugin                                            # noqa: E402

sys.path.insert(0, str(ROOT / "plugins" / "kick_chat"))
import kick_api as kick                         # noqa: E402

from posthawk.app import App                    # noqa: E402
from posthawk.bus import Bus                    # noqa: E402
from posthawk.funnel import Funnel              # noqa: E402
from posthawk.plugins import PluginError, read_manifest     # noqa: E402

CH, ROOM = "hawkstream", 668


# ============================================================================== no internet needed
class Reading(unittest.TestCase):
    def test_channel_names_and_links(self):
        for typed in ("HawkStream", "@hawkstream", "kick.com/hawkstream", "https://kick.com/HawkStream",
                      "https://www.kick.com/hawkstream/videos", "https://kick.com/popout/hawkstream/chat",
                      ' "hawkstream" '):
            self.assertEqual(kick.channel_from(typed), "hawkstream", typed)
        self.assertEqual(kick.channel_from("kick.com/hawk-stream_2"), "hawk-stream-2", "Kick's links use - for _")
        self.assertEqual(kick.channel_from("Hawk_Stream"), "hawk-stream")
        for bad in ("", "hi there", "a", "https://example.com/x y", "kick.com/"):
            self.assertEqual(kick.channel_from(bad), "", bad)

    def test_chatroom_numbers(self):
        for typed, room in (("668", "668"), (" 668 ", "668"), (668, "668"), ("0", ""), ("-5", ""), ("6a8", ""),
                            ("", ""), (None, ""), ("٦٦٨", ""), ("1" * 13, "")):
            self.assertEqual(kick.chatroom_from(typed), room, repr(typed))
        self.assertEqual(kick.chatroom_in({"id": 4321, "chatroom": {"id": 668}}), "668")
        for answer in ({}, {"chatroom": None}, {"chatroom": {"id": "x"}}, {"chatroom": {"id": True}}, [], None):
            self.assertEqual(kick.chatroom_in(answer), "", repr(answer))

    def test_the_chat_key(self):
        self.assertEqual(kick.PUSHER_KEY, KEY)
        self.assertEqual(kick.pusher_path("abc12345"), "/app/abc12345?protocol=7&client=js&version=8.4.0&flash=false")
        self.assertEqual(kick.realtime_request("id-1"), {"client": {"id": "id-1", "type": "web"},
                                                         "capabilities": {"accepted_providers": [{"provider": "pusher"}]}})
        good = {"data": {"connections": [{"provider": "centrifugo", "credentials": {"url": "wss://x"}},
                                         {"provider": "pusher", "credentials": {"app_key": "newkey123", "cluster": "us2"}}]}}
        self.assertEqual(kick.pusher_credentials_in(good), ("newkey123", "us2"))
        self.assertEqual(kick.pusher_credentials_in({"connections": [{"credentials": {"key": "newkey123"}}]}),
                         ("newkey123", "us2"), "no data wrapper, no provider and no cluster: Pusher on us2")
        self.assertEqual(kick.pusher_credentials_in({"data": {"connections": [{"provider": "pusher", "credentials":
                                                     {"app_key": "newkey123", "cluster": "MT1"}}]}}), ("newkey123", "mt1"))
        for nonsense in ({}, None, [], {"data": {"connections": {"a": 1}}},
                         {"data": {"connections": [{"provider": "pusher", "credentials": {"app_key": "bad key!"}}]}},
                         {"data": {"connections": [{"provider": "pusher", "credentials": {"app_key": "newkey123",
                                                                                          "cluster": "us2/../x"}}]}},
                         {"data": {"connections": [{"provider": "centrifugo", "credentials": {"app_key": "newkey123"}}]}}):
            self.assertEqual(kick.pusher_credentials_in(nonsense), ("", ""), repr(nonsense))
        self.assertEqual((kick.key_from(" newkey123 "), kick.key_from("short"), kick.key_from(None)), ("newkey123", "", ""))
        self.assertEqual(kick.providers_in(good), ["centrifugo", "pusher"])
        self.assertEqual(kick.providers_in({"data": "x"}), [])

    def test_the_chat_service_messages(self):
        self.assertEqual(json.loads(kick.subscribe("668")),
                         {"event": "pusher:subscribe", "data": {"auth": "", "channel": "chatrooms.668.v2"}})
        self.assertEqual(json.loads(kick.pong())["event"], "pusher:pong")
        self.assertEqual(json.loads(kick.ping())["event"], "pusher:ping")
        self.assertEqual(kick.parse('{"event":"x","data":"{\\"a\\":1}"}'), ("x", {"a": 1}), "data as JSON text")
        self.assertEqual(kick.parse('{"event":"x","data":{"a":1}}'), ("x", {"a": 1}))
        self.assertEqual(kick.parse('{"event":"x","data":"not json"}'), ("x", {}))
        for nonsense in ("", "nope", "[]", '{"data":5}', "null"):
            self.assertEqual(kick.parse(nonsense), ("", {}), nonsense)

    @staticmethod
    def kinds(*events):
        out = []
        for name, data in events:
            m = kick.read_event(name, data)
            out.append(None if m is None else (m["kind"], m["user"], m["text"], m["count"]))
        return out

    def test_what_each_event_becomes(self):
        self.assertEqual(self.kinds(
            chat_event("Ana", "hi everyone", "m1"),
            chat_event("Bo", "so funny [emote:37226:KEKW] [emote:39261:kkHuh]", "m2"),
            chat_event("Cy", "[emote:37226:KEKW]", "m3"),
            chat_event("Di", "  ", "m4"),
            sub_event("Ed", 6),
            sub_event("Fy", "x"),
            gift_event("Gus", ["a", "b", "c"]),
            gift_event("", ["a"]),
            host_event("BigHost", 42, "have fun"),
            ("App\\Events\\UserBannedEvent", {"user": {"username": "x"}}),
            ("App\\Events\\FollowersUpdated", {"followersCount": 10}),
            ("App\\Events\\MessageDeletedEvent", {"id": "z", "message": {"id": "m1"}}),
        ), [("chat", "Ana", "hi everyone", 1),
            ("chat", "Bo", "so funny KEKW kkHuh", 1),
            ("chat", "Cy", "KEKW", 1),
            None,                                                   # nothing to answer
            ("sub", "Ed", "", 6),
            ("sub", "Fy", "", 1),
            ("gift_sub", "Gus", "", 3),
            ("gift_sub", "an anonymous gifter", "", 1),
            ("raid", "BigHost", "have fun", 42),
            None, None, None])

    def test_the_streamer_and_odd_shapes(self):
        m = kick.read_event(*chat_event("Hawk", "hello", "m1", badges=("broadcaster", "og")))
        self.assertEqual((m["owner"], m["login"], m["id"]), (True, "hawk", "m1"))
        odd = kick.read_event("App\\Events\\ChatMessageEvent", {"content": "hi", "sender": {"identity": {"badges": 5}}})
        self.assertEqual((odd["kind"], odd["user"], odd["owner"]), ("chat", "", False))
        self.assertIsNone(kick.read_event("App\\Events\\ChatMessageEvent", {"sender": "nope"}))


# ============================================================================== through the funnel
class Base(unittest.TestCase):
    lookup = "answer"
    approve_web = True                          # web.kick.com, for the current chat key

    def setUp(self):
        self.kick = FakeKick(CH, ROOM, lookup=self.lookup)
        self.addCleanup(self.kick.close)
        home = Path(tempfile.mkdtemp())
        (home / "data").mkdir()
        (home / "logs").mkdir()
        self.home = home
        self.funnel = Funnel(home / "data", home / "logs", Bus())
        self.funnel._dial = self.kick.dial      # the pretend Kick stands in for ws-us2.pusher.com and kick.com
        info = read_manifest(ROOT / "plugins" / "kick_chat")
        self.funnel.declare_all([("kick_chat", n["host"], n["port"], n["why"]) for n in info.network])
        self.funnel.approve("kick_chat", "ws-us2.pusher.com", 443)
        self.funnel.approve("kick_chat", "kick.com", 443)
        if self.approve_web:
            self.funnel.approve("kick_chat", "web.kick.com", 443)
        self.funnel.set_open(True)
        self.plugins = []

    def tearDown(self):
        for p in self.plugins:
            p._host.stop_flag.set()
            p.cancel()
            p.stop()
        self.assertEqual(self.kick.problems, [], "everything the plugin sent is what a read-only visitor sends")

    def plugin(self, kept=None, **settings):
        settings.setdefault("channel", "HawkStream")
        _, p = load_plugin("kick_chat", self.home / "logs", **settings)
        p.tls = False                           # the pretend Kick has no encryption
        p._host.manager.funnel = self.funnel
        if kept:
            p._host.kept["kick_chat"] = dict(kept)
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
    def note(p):
        return (p._host.notes or [""])[-1]

    @staticmethod
    def posted(p):
        return [(kind, d["user"], d.get("text", ""), d.get("count", 1)) for kind, d in p._host.posted]


class Starting(Base):
    def test_what_is_missing_is_explained(self):
        for settings, words in (({"channel": ""}, "Type your Kick channel"),
                                ({"channel": "two words here"}, "not understood"),
                                ({"chatroom": "abc"}, "chatroom number was not understood")):
            settings.setdefault("channel", "hawkstream")
            _, p = load_plugin("kick_chat", self.home / "logs", **settings)
            with self.assertRaises(PluginError) as caught:
                p.start()
            self.assertIn(words, str(caught.exception))

    def test_the_plugin_card(self):
        info = read_manifest(ROOT / "plugins" / "kick_chat")
        self.assertEqual(info.problem, "")
        self.assertEqual([(n["host"], n["port"]) for n in info.network],
                         [("ws-us2.pusher.com", 443), ("kick.com", 443), ("web.kick.com", 443)])
        self.assertFalse(info.default_on)
        self.assertIn("NOT OFFICIAL", info.about)


class ReadingChat(Base):
    def test_looking_up_then_reading(self):
        p = self.plugin()
        self.assertTrue(self.drive(p, lambda: "Reading hawkstream's Kick chat" in self.note(p)))
        self.assertEqual(self.kick.lookups, ["/api/v2/channels/hawkstream"])
        self.assertEqual(p._host.kept["kick_chat"]["memory.chatroom"], "hawkstream=668", "remembered for next time")
        self.assertEqual([m["event"] for m in self.kick.got], ["pusher:subscribe"])
        self.assertEqual((len(self.kick.asks), self.kick.keys_used), (1, [KEY]), "Kick was asked for its chat key")
        for event in (chat_event("Ana", "hi everyone", "m1"),
                      chat_event("Hawk", "my own message", "m2", badges=("broadcaster",)),
                      chat_event("HawkStream", "also mine, without the badge", "m3"),
                      chat_event("BotRix", "Follow the stream!", "m4"),
                      chat_event("Bo", "!discord", "m5"),
                      chat_event("Cy", "so funny [emote:37226:KEKW]", "m6"),
                      sub_event("Ed", 6),
                      gift_event("Fy", ["a", "b", "c"]),
                      host_event("BigHost", 42),
                      chat_event("Ana", "hi everyone", "m1"),           # the same message twice
                      ("App\\Events\\UserBannedEvent", {"user": {"username": "x"}})):
            self.kick.send(*event)
        self.assertTrue(self.drive(p, lambda: len(p._host.posted) >= 5))
        self.drive(p, lambda: False, seconds=0.3)              # anything more would arrive by now
        self.assertEqual(self.posted(p), [
            ("chat", "Ana", "hi everyone", 1),
            ("chat", "Cy", "so funny KEKW", 1),
            ("sub", "Ed", "", 6),
            ("gift_sub", "Fy", "", 3),
            ("raid", "BigHost", "", 42)])
        self.assertEqual({d["platform"] for _, d in p._host.posted}, {"kick"})
        self.assertIn("5 messages so far", self.note(p))
        self.assertEqual(len(self.funnel.connections()), 1, "the lookup's connection was closed")

    def test_my_messages_and_commands_when_asked(self):
        p = self.plugin(chatroom="668", answer_my_messages=True, skip_commands=False, ignore_users="")
        self.assertTrue(self.drive(p, lambda: self.kick.connected.is_set()))
        self.kick.send(*chat_event("Hawk", "hello chat", "m1", badges=("broadcaster",)))
        self.kick.send(*chat_event("BotRix", "!commands", "m2"))
        self.assertTrue(self.drive(p, lambda: len(p._host.posted) == 2))

    def test_a_typed_or_remembered_number_needs_no_lookup(self):
        p = self.plugin(chatroom="668")
        self.assertTrue(self.drive(p, lambda: self.kick.connected.is_set()))
        q = self.plugin(kept={"memory.chatroom": "hawkstream=668"})
        self.assertEqual(q.room, "668")
        other = self.plugin(channel="otherchannel", kept={"memory.chatroom": "hawkstream=668"})
        self.assertEqual(other.room, "", "a number found for another channel is not used")
        only = self.plugin(channel="", chatroom="668")
        self.kick.connected.clear()
        self.assertTrue(self.drive(only, lambda: "Reading Kick chatroom 668" in self.note(only)))
        self.assertEqual(self.kick.lookups, [])

    def test_pings_both_ways(self):
        self.kick.activity_timeout = 60
        p = self.plugin(chatroom="668")
        self.assertTrue(self.drive(p, lambda: p.joined))
        self.assertEqual(p.quiet_ping, 60, "the chat service's own, shorter, quiet time is used")
        self.kick.send_raw({"event": "pusher:ping", "data": {}})
        self.assertTrue(self.drive(p, lambda: any(m["event"] == "pusher:pong" for m in self.kick.got)))
        p.last_heard -= 61
        self.assertTrue(self.drive(p, lambda: p.pinged_at == 0.0
                                   and any(m["event"] == "pusher:ping" for m in self.kick.got)),
                        "after a quiet minute it asks, and the answer counts")

    def test_a_quiet_line_without_an_answer_is_replaced(self):
        self.kick.answer_pings = False
        p = self.plugin(chatroom="668")
        self.assertTrue(self.drive(p, lambda: p.joined))
        p.last_heard -= 121
        self.assertTrue(self.drive(p, lambda: p.pinged_at > 0))
        p.pinged_at -= 31
        p.tick()
        self.assertIsNone(p.ws)
        self.assertIn("stopped answering", self.note(p))

    def test_asked_to_connect_again(self):
        p = self.plugin(chatroom="668")
        self.assertTrue(self.drive(p, lambda: self.kick.connected.is_set()))
        self.kick.connected.clear()
        self.kick.error(4200, "Generic reconnect immediately")
        self.assertTrue(self.drive(p, lambda: self.kick.logins == 2 and self.kick.connected.is_set()))

    def test_a_dropped_connection_comes_back(self):
        p = self.plugin(chatroom="668")
        self.assertTrue(self.drive(p, lambda: self.kick.connected.is_set()))
        self.kick.connected.clear()
        self.kick.hang_up()
        self.assertTrue(self.drive(p, lambda: p.ws is None))
        self.assertIn("Trying again in 2 seconds", self.note(p))
        p.next_try = 0
        self.assertTrue(self.drive(p, lambda: self.kick.connected.is_set()))

    def test_closed_with_a_busy_code(self):
        p = self.plugin(chatroom="668")
        self.assertTrue(self.drive(p, lambda: self.kick.connected.is_set()))
        self.kick.close_with(4100)
        self.assertTrue(self.drive(p, lambda: p.ws is None))
        self.assertIn("code 4100", self.note(p))
        self.assertIn("Trying again in 2 seconds", self.note(p))


class ChatKey(Base):
    def test_kick_gives_a_new_key(self):
        self.kick.app_key = "f00d1e5f00d1e5f00d1e"
        p = self.plugin(chatroom="668")
        self.assertTrue(self.drive(p, lambda: p.joined))
        self.assertEqual(self.kick.keys_used, ["f00d1e5f00d1e5f00d1e"])
        self.assertEqual(p._host.kept["kick_chat"]["memory.pusher_key"], "f00d1e5f00d1e5f00d1e", "remembered")
        self.assertTrue(any("current chat key" in text for _, text in p._host.lines))
        self.assertTrue(self.kick.asks[0]["client"]["id"])

    def test_a_key_change_while_reading(self):
        p = self.plugin(chatroom="668")
        self.assertTrue(self.drive(p, lambda: self.kick.connected.is_set()))
        self.kick.connected.clear()
        self.kick.app_key = "0dd5ea50dd5ea50dd5ea"
        self.kick.error(4001, "App key 34bf7a0ff419a2a775b9 not in this cluster. Did you forget to specify the cluster?")
        self.assertTrue(self.drive(p, lambda: self.kick.connected.is_set()), "asked again, and back in")
        self.assertEqual(self.kick.keys_used, [KEY, "0dd5ea50dd5ea50dd5ea"])
        self.assertEqual(len(self.kick.asks), 2)

    def test_turned_away_for_good(self):
        self.kick.refuse_all = "Application does not exist"
        p = self.plugin(chatroom="668")
        self.assertTrue(self.drive(p, lambda: p.next_try == float("inf")))
        self.assertEqual((self.kick.logins, len(self.kick.asks)), (2, 2), "asked again and tried once more, then stopped")
        self.assertIn("code 4001: Application does not exist", self.note(p))
        self.assertIn("even with the chat key Kick gave it", self.note(p))
        self.assertIn("switch the plugin off and on", self.note(p))
        self.assertTrue(any(level == "bad" for level, _ in p._host.lines))
        self.drive(p, lambda: False, seconds=0.3)
        self.assertEqual(self.kick.logins, 2, "the protocol says: do not connect again unchanged")

    def test_kick_moved_its_chat_elsewhere(self):
        self.kick.cluster = "mt1"
        p = self.plugin(chatroom="668")
        self.assertTrue(self.drive(p, lambda: p.next_try == float("inf")))
        self.assertIn("another Pusher server (cluster mt1)", self.note(p))
        self.assertEqual(self.kick.logins, 0)


class WithoutWebKick(Base):
    approve_web = False

    def test_the_known_key_is_used(self):
        p = self.plugin(chatroom="668")
        self.assertTrue(self.drive(p, lambda: p.joined))
        self.assertEqual((self.kick.asks, self.kick.keys_used), ([], [KEY]))
        self.assertEqual(sum("Could not ask web.kick.com" in text for _, text in p._host.lines), 1)

    def test_an_old_key_needs_web_kick_com(self):
        kept = {"memory.pusher_key": "32cbd69e4b950bf97679"}            # the key Kick used before October 2026
        p = self.plugin(chatroom="668", kept=kept)
        self.assertTrue(self.drive(p, lambda: p.next_try == float("inf")))
        self.assertEqual(self.kick.keys_used, ["32cbd69e4b950bf97679"] * 2)
        self.assertIn("approve web.kick.com", self.note(p))
        self.funnel.approve("kick_chat", "web.kick.com", 443)
        again = self.plugin(chatroom="668", kept=kept)                  # switched off and on
        self.assertTrue(self.drive(again, lambda: again.joined))
        self.assertEqual(self.kick.keys_used[-1], KEY)
        self.assertEqual(again._host.kept["kick_chat"]["memory.pusher_key"], KEY)


class Problems(Base):

    def test_the_funnel_closed_then_opened(self):
        self.funnel.set_open(False)
        p = self.plugin()
        p.tick()
        self.assertIn("approve kick.com", self.note(p))
        q = self.plugin(chatroom="668")
        q.tick()
        self.assertIn("approve ws-us2.pusher.com", self.note(q))
        self.assertEqual((self.kick.lookups, self.kick.logins), ([], 0))
        self.funnel.set_open(True)
        p.next_try = 0
        self.assertTrue(self.drive(p, lambda: self.kick.connected.is_set()))

    def test_switching_off_cuts_the_line_at_once(self):
        p = self.plugin(chatroom="668")
        self.assertTrue(self.drive(p, lambda: self.kick.connected.is_set()))
        p._host.stop_flag.set()
        p.cancel()
        self.assertTrue(self.kick.gone.wait(3), "the pretend Kick saw PostHawk leave")
        self.assertEqual(self.funnel.connections(), [])


class LookupTurnedAway(Base):
    lookup = "block"

    def test_the_way_by_hand_is_explained(self):
        p = self.plugin()
        self.assertTrue(self.drive(p, lambda: p.next_try > time.monotonic() + 500))
        note = self.note(p)
        for words in ("it answered 403", "kick.com/api/v2/channels/hawkstream", "\"Chatroom number\"",
                      "tries again in 10 minutes"):
            self.assertIn(words, note)
        self.assertEqual(self.kick.logins, 0)
        self.assertNotIn("kick_chat", p._host.kept)
        self.assertEqual(self.funnel.connections(), [])


class LookupMissing(Base):
    lookup = "missing"

    def test_an_unknown_channel(self):
        p = self.plugin(channel="nosuchchannel")
        self.assertTrue(self.drive(p, lambda: "does not know a channel called nosuchchannel" in self.note(p)))
        self.assertEqual(self.kick.logins, 0)


# ============================================================================== the whole show
class InTheRealApp(unittest.TestCase):
    def test_a_host_reaches_the_show_through_the_funnel(self):
        fake = FakeKick(CH, ROOM)
        self.addCleanup(fake.close)
        root = Path(tempfile.mkdtemp())
        shutil.copytree(ROOT / "plugins" / "kick_chat", root / "plugins" / "kick_chat")
        app = App(root, home=root, wall=WallUp())
        try:
            app.plugins.set_values("kick_chat", {"channel": "HawkStream"})
            app.plugins.set_enabled("kick_chat", True)
            real_connect = app.funnel.connect
            app.funnel._dial = fake.dial
            app.funnel.connect = lambda plugin, host, port, tls=True, timeout=10: real_connect(
                plugin, host, port, tls=False, timeout=timeout)
            self.assertTrue(app.funnel.approve("kick_chat", "ws-us2.pusher.com", 443))
            self.assertTrue(app.funnel.approve("kick_chat", "kick.com", 443))
            self.assertTrue(app.funnel.approve("kick_chat", "web.kick.com", 443))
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
            self.assertTrue(fake.connected.wait(10), app.plugins.describe())
            fake.send(*host_event("BigHost", 42))
            self.assertTrue(wait_for(lambda: arrived(), 10))
            event = got[0]
            self.assertEqual((event.kind, event.user, event.count, event.platform), ("raid", "BigHost", 42, "kick"))
            self.assertTrue(wait_for(lambda: "hawkstream=668" in (app.paths.data / "secrets.json").read_text(
                encoding="utf-8"), 5), "the number found is remembered privately for next time")
            self.assertNotIn("hawkstream=668", (app.paths.data / "settings.json").read_text(encoding="utf-8"))
        finally:
            app.shutdown()
        self.assertEqual(fake.problems, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
