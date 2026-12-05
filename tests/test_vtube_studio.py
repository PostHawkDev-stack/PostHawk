"""The VTube Studio avatar plugin, against a strict stand-in for VTube Studio (tests/support/fake_vts.py)
that follows VTube Studio's official API documentation. The real VTube Studio is checked on a PC."""
import json
import random
import socket
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from support.fake_vts import RANGES, FakeVTS    # noqa: E402
from support.helpers import ROOT, no_real_wall, wait_for       # noqa: E402

sys.path.insert(0, str(ROOT / "plugins" / "vtube_studio"))
from vtube_studio_motion import Blinker, Glancer, Mouth, Sway   # noqa: E402

from posthawk.app import App                     # noqa: E402


# ============================================================================== movement maths
class Movement(unittest.TestCase):
    def test_blinking(self):
        b = Blinker(random.Random(1))
        values = [b.value(i / 60) for i in range(60 * 20)]          # 20 seconds at 60 frames a second
        self.assertTrue(all(0.0 <= v <= 1.0 for v in values))
        closed = sum(1 for i in range(1, len(values)) if values[i] < 0.2 <= values[i - 1])
        self.assertGreaterEqual(closed, 3, "several blinks in 20 seconds")
        self.assertGreater(sum(1 for v in values if v == 1.0) / len(values), 0.9, "eyes open most of the time")

    def test_glancing_stays_in_reach_and_comes_back(self):
        g = Glancer(random.Random(2), reach=0.45)
        points = [g.value(i / 30, 1 / 30) for i in range(30 * 30)]
        self.assertTrue(all(abs(x) <= 0.45 and abs(y) <= 0.23 for x, y in points))
        self.assertTrue(any(abs(x) > 0.1 for x, _ in points), "the eyes do look around")
        self.assertTrue(any(abs(x) < 0.02 and abs(y) < 0.02 for x, y in points[200:]), "and come back")

    def test_sway_is_gentle(self):
        s = Sway(random.Random(3))
        poses = [s.value(i / 30, talking=1.0) for i in range(30 * 60)]
        self.assertTrue(all(abs(x) <= 8.5 and abs(y) <= 7.5 and abs(z) <= 4.7 for x, y, z in poses))
        self.assertGreater(max(x for x, _, _ in poses) - min(x for x, _, _ in poses), 4, "it does move")

    def test_mouth_follows_the_letters(self):
        m = Mouth(speed=10, strength=1.0)
        self.assertGreater(m.target(0) + 1, 0)            # nothing to say: closed
        self.assertEqual(m.target(0), 0.0)
        m.start("ah, mm", 0.0)
        self.assertGreater(m.target(0.05), 0.6)            # 'a' (vowel): wide open
        self.assertEqual(m.target(0.25), 0.0)              # ',' : shut
        self.assertLess(m.target(0.45), 0.45)              # 'm' (consonant): half
        values, t = [], 0.0
        m.start("Hello there, my friend. How are you today?", 0.0)
        while t < 3.0:
            values.append(m.value(t, 1 / 30))
            t += 1 / 30
        self.assertGreater(max(values), 0.6)
        self.assertTrue(any(v < 0.25 for v in values[10:]), "it closes between sounds")
        m.stop()
        for _ in range(15):
            t += 1 / 30
            last = m.value(t, 1 / 30)
        self.assertLess(last, 0.05, "closes after the sentence")

    def test_mouth_gives_up_if_nobody_says_the_sentence_is_done(self):
        m = Mouth(speed=10, strength=1.0, give_up_after=3)
        m.start("hello", 0.0)
        self.assertGreater(max(m.target(t / 10) for t in range(0, 30)), 0.5)
        self.assertEqual(m.target(10.0), 0.0)             # 5 letters x 3 at 10 per second, plus 2 seconds

    def test_real_loudness_wins(self):
        m = Mouth(speed=10, strength=1.0)
        m.heard(0.8, 1.0)
        self.assertEqual(m.target(1.1), 0.8)
        self.assertEqual(m.target(1.5), 0.0, "old loudness is ignored after 0.3 seconds")
        m.heard("loud", 2.0)                               # nonsense is ignored
        self.assertEqual(m.target(2.0), 0.0)


# ============================================================================== the plugin
class WithVTS(unittest.TestCase):
    def setUp(self):
        self.fakes = []
        self.app = None

    def tearDown(self):
        if self.app is not None:
            self.app.shutdown()
        for fake in self.fakes:
            self.assertEqual(fake.problems, [], "PostHawk broke a rule of VTube Studio's API")
            fake.close()

    def fake(self, **kw):
        f = FakeVTS(**kw)
        self.fakes.append(f)
        return f

    def start(self, port, **values):
        app = self.app = no_real_wall(App(ROOT, home=tempfile.mkdtemp()))
        app.plugins.set_values("placeholder_brain", {"seconds_per_sentence": 0})
        app.plugins.set_values("vtube_studio", dict({"port": port}, **values))
        app.settings.set_plugin_enabled("vtube_studio", True)
        app.watch = app.bus.mailbox("test", ["log"])
        app.start()
        app.start_show()
        host = app.plugins.hosts["vtube_studio"]
        if not wait_for(lambda: host.state == "ready", 8):      # say what it was doing: "False is not true" (seen
            started = time.time()                               # once, 2026-12-03) tells nobody anything
            later = wait_for(lambda: host.state == "ready", 30)
            self.fail(f"The VTube Studio plugin was not ready 8 seconds after the show started. It was "
                      f"\"{host.state}\" saying \"{host.message}\". "
                      + (f"It became ready {time.time() - started:.1f} seconds later." if later else
                         f"It was still \"{host.state}\" (\"{host.message}\") 30 seconds after that.")
                      + " The log: " + " | ".join(self.logs()[-12:]))
        return app

    def host(self):
        return self.app.plugins.hosts["vtube_studio"]

    def status(self):
        return self.host().message

    def logs(self):
        lines = []
        while True:
            msg = self.app.watch.get_nowait()
            if msg is None:
                return lines
            lines.append(msg[1]["text"])

    def connected(self, timeout=8):
        return wait_for(lambda: self.status().startswith("connected"), timeout)

    def test_first_time_it_asks_once_then_remembers(self):
        vts = self.fake(token_answer="wait")
        app = self.start(vts.port)
        self.assertTrue(wait_for(lambda: "click Allow" in self.status(), 8), self.status())
        vts.click.set()                                      # the user clicks Allow in VTube Studio
        self.assertTrue(self.connected(), self.status())
        self.assertEqual(self.status(), "connected: moving Test Model")
        secrets = (app.paths.data / "secrets.json").read_text(encoding="utf-8")
        self.assertIn("token-1", secrets, "the permission is remembered privately")
        self.assertNotIn("token-1", (app.paths.data / "settings.json").read_text(encoding="utf-8"))
        self.assertNotIn("token-1", (app.paths.logs / "activity.log").read_text(encoding="utf-8"))
        app.end_show()
        self.assertTrue(wait_for(lambda: self.host().state == "off", 8))
        app.start_show()
        self.assertTrue(wait_for(lambda: vts.count("AuthenticationRequest") == 2 and self.status().startswith("connected"), 8))
        self.assertEqual(vts.count("AuthenticationTokenRequest"), 1, "no second popup")

    def test_the_mouth_moves_while_talking_and_closes_after(self):
        vts = self.fake()
        app = self.start(vts.port)
        self.assertTrue(self.connected())
        self.assertTrue(wait_for(lambda: vts.last("MouthOpen") == 0.0, 3))
        app.submit("chat", user="Ana", text="hello there", platform="rehearsal")
        began = time.monotonic()
        self.assertTrue(wait_for(lambda: max(vts.values("MouthOpen", began) or [0]) > 0.4, 8), "mouth opens")
        self.assertTrue(wait_for(lambda: app.director.turn is None and app.director.history, 15))
        self.assertTrue(wait_for(lambda: (vts.last("MouthOpen") or 1) < 0.05, 3), "mouth closes after")

    def test_idle_movement_stays_inside_vtube_studios_ranges(self):
        vts = self.fake()
        self.start(vts.port)
        self.assertTrue(self.connected())
        began = time.monotonic()
        time.sleep(2.5)
        frames = [v for t, v, _, _ in list(vts.injected) if t >= began]
        self.assertGreater(len(frames), 40, "about 30 updates a second")
        for name in RANGES:
            self.assertIn(name, frames[-1], name)
        xs = [v["FaceAngleX"] for v in frames]
        self.assertGreater(max(xs) - min(xs), 0.2, "the head sways")
        self.assertTrue(all(face is True and mode == "set" for _, _, face, mode in list(vts.injected)))

    def test_eye_openness_can_be_tuned(self):
        vts = self.fake()
        self.start(vts.port, eye_openness=0.55)
        self.assertTrue(self.connected())
        time.sleep(0.6)
        self.assertLessEqual(max(vts.values("EyeOpenLeft")), 0.55)
        self.assertGreater(max(vts.values("EyeOpenLeft")), 0.5)

    def test_idle_movement_can_be_switched_off(self):
        vts = self.fake()
        self.start(vts.port, idle_movement=False)
        self.assertTrue(self.connected())
        time.sleep(0.5)
        last = list(vts.injected)[-1]
        self.assertEqual(set(last[1]), {"MouthOpen"}, "only the mouth, so webcam tracking keeps the rest")
        self.assertFalse(last[2], "and it does not pretend to see a face")

    def test_an_expression_while_priority_messages_are_read(self):
        vts = self.fake()
        app = self.start(vts.port, priority_expression="happy", expression_seconds=1)
        self.assertTrue(self.connected())
        logs = " ".join(self.logs())
        self.assertIn("Its expressions: Happy, Sad", logs)
        app.submit("donation", user="Sam", text="hi", amount=5, currency="USD", platform="rehearsal")
        self.assertTrue(wait_for(lambda: ("Happy.exp3.json", True) in vts.expression_log, 8))
        self.assertTrue(wait_for(lambda: ("Happy.exp3.json", False) in vts.expression_log, 5), "and off again")
        app.submit("chat", user="Ana", text="no expression for chat", platform="rehearsal")
        time.sleep(1.0)
        self.assertEqual(vts.expression_log.count(("Happy.exp3.json", True)), 1)

    def test_its_own_expression_left_on_is_switched_off_when_it_connects(self):
        vts = self.fake()
        vts.expressions["Happy.exp3.json"][1] = True           # the connection dropped while it was shown
        self.start(vts.port, priority_expression="happy")
        self.assertTrue(self.connected())
        self.assertTrue(wait_for(lambda: ("Happy.exp3.json", False) in vts.expression_log, 5))
        self.assertTrue(wait_for(lambda: any("Switched off expressions left on in VTube Studio: Happy" in line
                                             for line in self.logs()), 3))
        self.assertNotIn(("Sad.exp3.json", False), vts.expression_log, "nothing else is touched")

    def test_one_expression_at_a_time(self):
        arms = (("Arm Love", "ArmLove.exp3.json"), ("Arm Console", "ArmConsole.exp3.json"), ("Happy", "Happy.exp3.json"))
        vts = self.fake(expressions=arms)
        on = vts.expressions
        on["ArmLove.exp3.json"][1] = on["ArmConsole.exp3.json"][1] = True      # two at once: a clean start
        app = self.start(vts.port, one_at_a_time=True, priority_expression="Happy", expression_seconds=1)
        self.assertTrue(self.connected())
        self.assertTrue(wait_for(lambda: not any(active for _, active in on.values()), 5), on)
        on["ArmLove.exp3.json"][1] = True                       # a hotkey (or a Twitch trigger): one is fine
        time.sleep(1.5)
        self.assertTrue(on["ArmLove.exp3.json"][1])
        on["ArmConsole.exp3.json"][1] = True                    # another comes on: the first one goes
        self.assertTrue(wait_for(lambda: not on["ArmLove.exp3.json"][1], 5))
        self.assertTrue(on["ArmConsole.exp3.json"][1])
        self.assertTrue(wait_for(lambda: any("One expression at a time: Arm Console came on, so Arm Love was "
                                             "switched off." in line for line in self.logs()), 3))
        app.submit("donation", user="Sam", text="hi", amount=5, currency="USD", platform="rehearsal")
        self.assertTrue(wait_for(lambda: ("Happy.exp3.json", True) in vts.expression_log, 8))
        self.assertTrue(wait_for(lambda: ("ArmConsole.exp3.json", False) in vts.expression_log, 3),
                        "PostHawk's own expression for a donation takes the arm off at once")

    def test_an_unknown_expression_is_explained(self):
        vts = self.fake()
        self.start(vts.port, priority_expression="Dance")
        self.assertTrue(self.connected())
        self.assertTrue(wait_for(lambda: any("'Dance' is not in this model" in line and "Happy, Sad" in line
                                             for line in self.logs()), 3))

    def test_vtube_studio_not_running_then_started(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        self.start(port)
        self.assertTrue(wait_for(lambda: "not found on port" in self.status(), 5), self.status())
        self.assertEqual(self.host().state, "ready", "not a crash, just waiting")
        plugin = self.host().plugin
        plugin.retry_seconds, plugin.next_try = 0.3, 0
        self.fake(port=port)
        self.assertTrue(self.connected(), self.status())

    def test_vtube_studio_closing_is_noticed_and_it_reconnects(self):
        first = self.fake()
        self.start(first.port)
        self.assertTrue(self.connected())
        plugin = self.host().plugin
        plugin.retry_seconds = 0.3
        tokens = set(first.tokens)
        first.close()
        self.assertTrue(wait_for(lambda: "Lost VTube Studio" in self.status(), 5), self.status())
        second = self.fake(port=first.port)
        second.tokens = tokens                               # VTube Studio remembers the permission
        self.assertTrue(self.connected(), self.status())
        self.assertEqual(second.count("AuthenticationTokenRequest"), 0, "no new popup after a restart")

    def test_deny_is_respected(self):
        vts = self.fake(token_answer="deny")
        self.start(vts.port)
        self.assertTrue(wait_for(lambda: "clicked Deny" in self.status(), 8), self.status())
        self.host().plugin.retry_seconds = 0.2
        time.sleep(1.0)
        self.assertEqual(vts.count("AuthenticationTokenRequest"), 1, "it does not keep asking")

    def test_real_mouth_levels_from_a_voice_plugin(self):
        vts = self.fake()
        app = self.start(vts.port, mouth_strength=1.0)
        self.assertTrue(self.connected())
        end = time.monotonic() + 1.0
        while time.monotonic() < end:
            app.bus.publish("x.mouth", {"level": 0.8})      # what a voice plugin would send
            time.sleep(0.05)
        self.assertGreater(vts.last("MouthOpen"), 0.7)

    def test_it_never_leaves_this_computer(self):
        card = json.loads((ROOT / "plugins" / "vtube_studio" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(card["network"], [])
        vts = self.fake()
        app = self.start(vts.port)
        self.assertTrue(self.connected())
        time.sleep(0.5)
        net = " ".join(line["text"] for line in app.funnel.recent)
        self.assertNotIn("BLOCKED", net)
        self.assertNotIn("OPENED", net)
        self.assertFalse(app.funnel.is_open)


if __name__ == "__main__":
    unittest.main(verbosity=2)
