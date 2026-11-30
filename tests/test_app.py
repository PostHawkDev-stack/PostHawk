"""The whole core running for real (threads and the plugins that ship with PostHawk), without a window."""
import json
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support.helpers import ROOT, WallUp, no_real_wall, wait_for      # noqa: E402

from posthawk.app import App                    # noqa: E402


def quick_app():
    """An app on a temporary data folder, tuned so the test does not wait at reading speed."""
    app = no_real_wall(App(ROOT, home=tempfile.mkdtemp()))
    app.settings.set("show.caption_chars_per_second", 1000)
    app.settings.set("show.caption_min_seconds", 0)
    app.settings.set("show.gift_settle_seconds", 0.2)
    app.plugins.set_values("placeholder_brain", {"seconds_per_sentence": 0})
    app.watch = app.bus.mailbox("test", ["*"])
    app.seen = []
    app.start()
    return app


def app_with(**plugins):
    """An app on a temporary folder whose plugins folder holds only the plugins given here."""
    root = Path(tempfile.mkdtemp())
    for pid, (slot, code) in plugins.items():
        folder = root / "plugins" / pid
        folder.mkdir(parents=True)
        (folder / "plugin.json").write_text(json.dumps({"name": pid, "slot": slot, "on_by_default": True}),
                                            encoding="utf-8")
        (folder / "plugin.py").write_text(textwrap.dedent(code), encoding="utf-8")
    app = no_real_wall(App(root, home=root))
    app.root = root
    app.settings.set("show.caption_chars_per_second", 1000)
    app.settings.set("show.caption_min_seconds", 0)
    app.watch = app.bus.mailbox("test", ["*"])
    app.seen = []
    app.start()
    return app


COUNTING_BRAIN = """
    import time
    from posthawk.plugins import Brain
    class Plugin(Brain):
        def start(self):
            with open(self.folder / "loads.txt", "a") as f:
                f.write("loaded\\n")
        def reply(self, event, context):
            return "A reply."
        def stop(self):
            time.sleep(1.0)                 # pretend a big model takes a moment to unload
"""
SLOW_TO_STOP = """
    import time
    from posthawk.plugins import Brain
    class Plugin(Brain):
        def reply(self, event, context):
            return "A reply."
        def stop(self):
            time.sleep(1.0)                 # pretend a big model takes a moment to unload
"""
SLOW_TO_LOAD = """
    from posthawk.plugins import Brain
    class Plugin(Brain):
        def start(self):
            self.wait(1.0)                  # pretend a big model takes a moment to load
        def reply(self, event, context):
            return "A reply."
"""


def of(app, topic):
    while True:
        msg = app.watch.get_nowait()
        if msg is None:
            break
        app.seen.append(msg)
    return [d for (t, d) in app.seen if t == topic]


class Races(unittest.TestCase):
    """Buttons pressed in quick succession. STOP EVERYTHING and End must always win."""

    def tearDown(self):
        self.app.shutdown()

    def states(self):
        return [d["state"] for d in of(self.app, "show")]

    def test_end_then_start_straight_away_reloads_the_plugins(self):
        app = self.app = app_with(brain=("brain", COUNTING_BRAIN))
        app.start_show()
        self.assertTrue(wait_for(lambda: app.state == "live" and app.plugins.active("brain")))
        app.end_show()
        app.start_show()                    # no pause in between, while the brain is still unloading
        loads = app.root / "plugins" / "brain" / "loads.txt"
        self.assertTrue(wait_for(lambda: len(loads.read_text().split()) == 2, 8),
                        "the brain must really be unloaded and loaded again")
        self.assertTrue(wait_for(lambda: app.state == "live" and app.plugins.active("brain"), 8), self.states())
        wait_for(lambda: False, 1.5)        # and it stays that way
        self.assertEqual(app.state, "live")
        self.assertTrue(app.plugins.active("brain"))
        self.assertEqual(self.states(), ["starting", "live", "off", "starting", "live"])

    def test_stop_everything_while_a_plugin_is_still_loading(self):
        app = self.app = app_with(slow=("brain", SLOW_TO_LOAD))
        app.start_show()
        self.assertTrue(wait_for(lambda: app.plugins.hosts["slow"].state == "starting"))
        app.panic()
        self.assertTrue(wait_for(lambda: app.plugins.hosts["slow"].state == "off" and app.state == "off", 6))
        wait_for(lambda: False, 1.5)        # give a late "start" every chance to sneak back in
        self.assertEqual(app.state, "off")
        self.assertNotIn("live", self.states())
        self.assertEqual(app.plugins.hosts["slow"].state, "off")

    def test_stop_everything_beats_a_start_that_is_still_waiting_its_turn(self):
        app = self.app = app_with(slow=("brain", SLOW_TO_STOP))
        app.start_show()
        self.assertTrue(wait_for(lambda: app.state == "live" and app.plugins.active("brain")))
        app.end_show()                      # unloading takes about a second...
        app.start_show()                    # ...so this Start waits in line behind it...
        app.panic()                         # ...and STOP EVERYTHING is pressed before its turn comes
        self.assertTrue(wait_for(lambda: app.state == "off" and app.plugins.hosts["slow"].state == "off", 8))
        wait_for(lambda: False, 2.5)
        self.assertEqual(app.state, "off")
        self.assertEqual(app.plugins.hosts["slow"].state, "off")
        self.assertEqual(self.states(), ["starting", "live", "off"])


class WholeShow(unittest.TestCase):
    def setUp(self):
        self.app = quick_app()

    def tearDown(self):
        self.app.shutdown()

    def test_an_older_settings_file_is_updated_and_the_log_says_so(self):
        home = Path(tempfile.mkdtemp())
        (home / "data").mkdir()
        (home / "data" / "settings.json").write_text(json.dumps({"show": {"read_priority_aloud": True}}),
                                                     encoding="utf-8")
        older = App(ROOT, home=home)
        try:
            self.assertFalse(older.settings.get("show.read_priority_aloud"))
            self.assertTrue(any("no longer read out" in line["text"] for line in older.log.recent))
        finally:
            older.shutdown()

    def test_the_sound_mixer_starts_from_the_studios_old_sound_settings(self):
        home = Path(tempfile.mkdtemp())
        first = App(ROOT, home=home)
        first.settings.set_plugin_values("studio", {"mic": True, "mic_name": "Headset", "mic_volume": 120,
                                                    "desktop": False, "kbps": 4000})
        data = json.loads((home / "data" / "scenes.json").read_text(encoding="utf-8"))
        first.shutdown()
        del data["sound"]                                   # a scenes file from before the mixer
        (home / "data" / "scenes.json").write_text(json.dumps(data), encoding="utf-8")
        again = App(ROOT, home=home)
        try:
            sound = again.scenes["sound"]
            self.assertEqual((sound["mic"]["device"], sound["mic"]["volume"], sound["desktop"]["on"]),
                             ("Headset", 120, False))
            kept = json.loads((home / "data" / "scenes.json").read_text(encoding="utf-8"))["sound"]
            self.assertEqual(kept, sound, "and kept")
            self.assertFalse(any("sound mixer is new" in line["text"] for line in again.log.recent))
            heard = again.bus.mailbox("test", ["studio.sound"])
            sound["master"]["volume"] = 80
            again.save_sound(sound, keep=False)             # a slider still moving
            self.assertEqual(heard.get(2)[1]["master"]["volume"], 80, "the Studio hears it at once")
            on_disk = json.loads((home / "data" / "scenes.json").read_text(encoding="utf-8"))["sound"]
            self.assertEqual(on_disk["master"]["volume"], 100, "not kept until it is let go")
            again.save_sound(sound)
            on_disk = json.loads((home / "data" / "scenes.json").read_text(encoding="utf-8"))["sound"]
            self.assertEqual((on_disk["master"]["volume"], again.scenes["sound"]["master"]["volume"]), (80, 80))
        finally:
            again.shutdown()

    def test_first_run_is_safe_and_quiet(self):
        app = self.app
        self.assertEqual(app.state, "off")
        self.assertFalse(app.funnel.is_open)
        self.assertEqual([(e["plugin"], e["host"], e["port"], e["approved"]) for e in app.funnel.entries()],
                         [("edge_voice", "speech.platform.bing.com", 443, False),
                          ("elevenlabs_voice", "api.elevenlabs.io", 443, False),
                          ("kick_chat", "kick.com", 443, False),
                          ("kick_chat", "web.kick.com", 443, False),
                          ("kick_chat", "ws-us2.pusher.com", 443, False),
                          ("studio", "a.rtmps.youtube.com", 443, False),
                          ("studio", "fa723fc1b171.global-contribute.live-video.net", 443, False),
                          ("studio", "ingest.global-contribute.live-video.net", 443, False),
                          ("twitch_chat", "irc-ws.chat.twitch.tv", 443, False),
                          ("youtube_chat", "www.googleapis.com", 443, False)],
                         "the chat plugins', the Studio's and the Edge voice's addresses are listed, but nothing is approved on a first run")
        self.assertTrue(all(p["state"] == "off" for p in app.plugins.describe()), "nothing loads before Start")
        on = sorted(p["id"] for p in app.plugins.describe() if p["enabled"])
        self.assertEqual(on, ["placeholder_brain", "word_filter"])
        self.assertTrue((app.paths.data / "character.json").is_file(), "the starter character is made")
        self.assertTrue((app.paths.logs / "activity.log").is_file())

    def test_rehearsal_donation_is_answered_before_earlier_chat(self):
        app = self.app
        app.submit("chat", user="Ana", text="hello there", platform="rehearsal")
        app.submit("donation", user="Sam", text="love it", amount=5, currency="USD", platform="rehearsal")
        self.assertTrue(wait_for(lambda: len(of(app, "audience")) == 2))
        self.assertEqual(of(app, "turn.start"), [], "nothing is answered while the show is off")
        app.start_show()
        self.assertTrue(wait_for(lambda: len(of(app, "turn.end")) == 2), of(app, "log"))
        first, second = of(app, "turn.end")
        self.assertEqual(first["summary"], "Sam donated $5.00: love it")
        self.assertEqual(second["summary"], "Ana: hello there")
        said = [d["text"] for d in of(app, "say")]
        self.assertNotIn("Sam donated $5.00: love it.", said, "the donation itself is not read out twice")
        self.assertEqual(said[0], "Thank you so much, Sam!", "the brain answers it directly")
        self.assertEqual([d for d in of(app, "say") if d["origin"] == "announce"], [])
        self.assertEqual(app.state, "live")
        states = [d["state"] for d in of(app, "show")]
        self.assertEqual(states[:2], ["starting", "live"])

    def test_gift_burst_and_filter_work_end_to_end(self):
        app = self.app
        app.settings.set("show.read_priority_aloud", True)        # the option to hear them read out too
        app.plugins.set_values("word_filter", {"blocked_words": "badword, worse word"})
        app.start_show()
        self.assertTrue(wait_for(lambda: app.state == "live"))
        for _ in range(5):
            app.submit("gift_sub", user="Kim")
        app.submit("chat", user="Troll", text="a BADWORD here")
        app.submit("donation", user="Dan", text="visit www.example.com now", amount=3, currency="USD")
        self.assertTrue(wait_for(lambda: len(of(app, "turn.end")) == 2), of(app, "log"))
        said = " | ".join(d["text"] for d in of(app, "say"))
        self.assertIn("Kim gifted 5 subs.", said)
        self.assertIn("Dan donated $3.00: visit (link removed) now.", said)
        self.assertNotIn("BADWORD", said)
        self.assertEqual(len(of(app, "audience.blocked")), 1)

    def test_stop_everything(self):
        app = self.app
        app.wall = WallUp()                     # the funnel opens only while the outer wall is up (test_wall.py)
        app.funnel.gate = app.wall.ready
        self.assertTrue(app.funnel.set_open(True))
        app.start_show()
        self.assertTrue(wait_for(lambda: app.state == "live"))
        app.submit("donation", user="Sam", amount=5)
        app.panic()
        self.assertTrue(wait_for(lambda: app.state == "off"))
        self.assertFalse(app.funnel.is_open)
        self.assertTrue(wait_for(lambda: all(p["state"] == "off" for p in app.plugins.describe())))
        self.assertTrue(any("STOP EVERYTHING" in d["text"] for d in of(app, "log")))

    def test_end_show_unloads_plugins_and_start_loads_them_again(self):
        app = self.app
        app.start_show()
        self.assertTrue(wait_for(lambda: app.state == "live" and app.plugins.active("brain")))
        app.end_show()
        self.assertTrue(wait_for(lambda: app.state == "off" and not app.plugins.active("brain")))
        app.start_show()
        self.assertTrue(wait_for(lambda: app.state == "live" and app.plugins.active("brain")))

    def test_pause_and_resume_buttons(self):
        app = self.app
        app.start_show()
        self.assertTrue(wait_for(lambda: app.state == "live"))
        app.pause()
        self.assertTrue(wait_for(lambda: app.is_paused))
        app.submit("donation", user="Sam", amount=5)
        wait_for(lambda: False, 0.4)
        self.assertEqual(of(app, "turn.start"), [])
        app.start_show()                        # the same big button resumes
        self.assertTrue(wait_for(lambda: len(of(app, "turn.end")) == 1))

    def test_plugins_can_be_switched_while_the_show_is_on(self):
        app = self.app
        app.plugins.set_values("practice_chat", {"seconds_between": 1, "special_every": 2})
        app.start_show()
        self.assertTrue(wait_for(lambda: app.state == "live"))
        app.set_plugin("practice_chat", True)
        self.assertTrue(wait_for(lambda: len(of(app, "audience")) >= 2, 8))
        self.assertEqual(of(app, "audience")[0]["event"]["platform"], "practice")
        app.set_plugin("practice_chat", False)
        self.assertTrue(wait_for(lambda: app.plugins.hosts["practice_chat"].state == "off"))

    def test_a_made_up_kind_of_event_is_refused(self):
        with self.assertRaises(ValueError):
            self.app.submit("free_money", user="Sam")

    def test_the_app_itself_cannot_reach_the_internet(self):
        ok, words = self.app.funnel.leak_test()
        self.assertTrue(ok, words)


if __name__ == "__main__":
    unittest.main(verbosity=2)
