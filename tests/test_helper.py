"""Helper programs (posthawk/helper.py): a plugin's AI model runs as a separate program that PostHawk
starts, talks to through pipes, and ends. Tested with a tiny echo helper (tests/support/echo_worker.py)."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support.helpers import ROOT, wait_for      # noqa: E402

from posthawk.helper import HelperError, HelperProcess, find_python, launch_command     # noqa: E402
from posthawk.plugins import PluginError        # noqa: E402

ECHO = Path(__file__).resolve().parent / "support" / "echo_worker.py"


class Helpers(unittest.TestCase):
    def setUp(self):
        self.logs = Path(tempfile.mkdtemp())
        self.helpers = []

    def tearDown(self):
        for h in self.helpers:
            h.close(wait=0)

    def make(self, **env):
        h = HelperProcess(sys.executable, ECHO, name="echo", log_path=self.logs / "echo_helper.log", env=env)
        self.helpers.append(h)
        return h

    def log_text(self):
        return (self.logs / "echo_helper.log").read_text(encoding="utf-8", errors="replace")

    def test_start_ask_and_stream(self):
        h = self.make(POSTHAWK_TEST_VALUE="card 1")
        info = h.start({"name": "Hana"}, timeout=30)
        self.assertEqual(info, {"hello": "Hana", "seen_env": "card 1"}, "the config and the extra settings arrive")
        rid = h.ask("echo", text="one two three")
        self.assertEqual([m["piece"] for m in h.stream(rid, timeout=10)], ["one", "two", "three"])
        self.assertEqual(h.result(h.ask("echo", text="a b"), timeout=10)["count"], 2)
        self.assertTrue(h.alive)

    def test_loading_steps_are_reported(self):
        h = self.make()
        seen = []
        h.start({"notes": ["Loading the model...", "Almost there..."]}, timeout=30, on_note=seen.append)
        self.assertTrue(seen[0].startswith("The helper program is running (Python"), seen)
        self.assertIn("Waiting for its settings", seen[0], "said before it reads anything from PostHawk")
        self.assertEqual(seen[1:], ["Loading the model...", "Almost there..."])
        h.close()
        log = self.log_text()
        self.assertIn("Got the settings from PostHawk.", log)
        self.assertIn("Loading the model...", log)
        self.assertIn("Ready.", log)

    def test_only_a_single_slow_step_counts_as_stuck(self):
        h = self.make()
        steps = [f"step {n}" for n in range(6)]
        started = time.monotonic()
        h.start({"notes": steps, "note_pause": 0.4}, timeout=1.5)     # 2.4 seconds in all, but never stuck
        self.assertGreater(time.monotonic() - started, 2.0)
        h2 = self.make()
        with self.assertRaises(HelperError) as caught:
            h2.start({"notes": ["Loading the model..."], "slow": 30}, timeout=1)
        self.assertIn("It was at: Loading the model.", str(caught.exception))

    def test_a_stuck_step_writes_where_it_is_stuck_to_the_log(self):
        h = self.make(POSTHAWK_HELPER_STACK_SECONDS="0.5")
        h.start({"slow": 1.5}, timeout=30)
        h.close()
        log = self.log_text()
        self.assertIn("most recent call first", log, "a stack dump shows which line it was waiting in")
        self.assertIn("echo_worker.py", log)

    def test_the_ai_pythons_packages_are_made_importable(self):
        packages = Path(tempfile.mkdtemp())
        (packages / "posthawk_probe_module.py").write_text("VALUE = 'found it'\n", encoding="utf-8")
        h = self.make(POSTHAWK_AI_SITE=str(packages))
        self.assertEqual(h.start({"import": "posthawk_probe_module"}, timeout=30), {"imported": "found it"})

    def test_loading_a_library_cannot_freeze_on_the_message_pipe(self):
        """The bug found on the PC: while the listener waited for PostHawk's next message, a DLL that asked
        Windows about the standard input (as numpy's does when it loads) froze for good. Now the
        standard input is NUL and only the listener sees the pipe, so the question is answered at once."""
        h = self.make()
        h.start({}, timeout=30)
        started = time.monotonic()
        self.assertEqual(h.result(h.ask("stdin_kind"), timeout=10)["kind"], "char")
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(h.result(h.ask("echo", text="still listening"), timeout=10)["count"], 2)

    def test_stray_printing_goes_to_the_log_not_the_messages(self):
        h = self.make()
        h.start({}, timeout=30)
        self.assertTrue(h.result(h.ask("chatty"), timeout=10)["ok"])
        self.assertEqual(h.result(h.ask("echo", text="still fine"), timeout=10)["count"], 2)
        h.close()
        self.assertIn("stray words on the normal output", self.log_text())
        self.assertIn("more stray bytes", self.log_text())

    def test_a_failed_setup_is_explained(self):
        h = self.make()
        with self.assertRaises(HelperError) as caught:
            h.start({"fail": True}, timeout=30)
        self.assertIn("The test asked for a failure.", str(caught.exception))
        self.assertIsInstance(caught.exception, PluginError, "so plugins show it in plain words")
        self.assertTrue(wait_for(lambda: not h.alive, 5))

    def test_a_crash_while_loading_is_explained(self):
        h = self.make()
        with self.assertRaises(HelperError) as caught:
            h.start({"crash": True}, timeout=30)
        self.assertIn("stopped unexpectedly (exit code 3)", str(caught.exception))
        self.assertIn("logs/echo_helper.log", str(caught.exception))

    def test_a_crash_during_a_request_is_explained(self):
        h = self.make()
        h.start({}, timeout=30)
        rid = h.ask("die")
        with self.assertRaises(HelperError) as caught:
            list(h.stream(rid, timeout=10))
        self.assertIn("stopped unexpectedly (exit code 5)", str(caught.exception))
        self.assertFalse(h.alive)
        with self.assertRaises(HelperError):
            h.ask("echo", text="anyone there?")

    def test_cancel_stops_a_request_early(self):
        h = self.make()
        h.start({}, timeout=30)
        rid = h.ask("echo", text=" ".join(["word"] * 100), pause=0.02)
        got = []
        for msg in h.stream(rid, timeout=10):
            got.append(msg["piece"])
            if len(got) == 3:
                h.cancel(rid)
        self.assertLess(len(got), 20)
        self.assertEqual(h.result(h.ask("echo", text="next one"), timeout=10)["count"], 2, "and it carries on")

    def test_a_background_request_does_not_hold_up_the_others(self):
        h = self.make()
        h.start({}, timeout=30)
        ticks = h.ask("ticker")
        stream = h.stream(ticks, timeout=10)
        self.assertEqual(next(stream)["tick"], 0)
        self.assertEqual(h.result(h.ask("echo", text="meanwhile it answers"), timeout=10)["count"], 3)
        self.assertGreater(next(stream)["tick"], 0, "and the ticks keep coming")
        h.cancel(ticks)
        self.assertLess(h.result(ticks, timeout=10)["ticks"], 1000, "a cancel ends it")

    def test_walking_away_from_a_request_cancels_it(self):
        h = self.make()
        h.start({}, timeout=30)
        rid = h.ask("echo", text=" ".join(["word"] * 200), pause=0.02)
        for _ in h.stream(rid, timeout=10):
            break                                   # the reader stops listening (for example: Skip)
        started = time.monotonic()
        self.assertEqual(h.result(h.ask("echo", text="quick"), timeout=10)["count"], 1)
        self.assertLess(time.monotonic() - started, 2.0, "the abandoned request did not run to the end")

    def test_should_stop_while_waiting_returns_quietly_and_tidies_up(self):
        h = self.make()
        h.start({}, timeout=30)
        tidied = []
        rid = h.ask("echo", text="slow words here", pause=0.2)
        self.assertIsNone(h.result(rid, timeout=10, should_stop=lambda: True, abandon=tidied.append))
        self.assertTrue(wait_for(lambda: tidied, 5), "the final message is handed over for tidying up")
        self.assertTrue(tidied[0]["end"])

    def test_forget_after_the_end_still_tidies_up(self):
        h = self.make()
        h.start({}, timeout=30)
        rid = h.ask("echo", text="done")
        time.sleep(0.5)
        tidied = []
        h.forget(rid, when_done=tidied.append)
        self.assertEqual(tidied[0]["count"], 1)

    def test_stopping_while_loading(self):
        h = self.make()
        stop = []
        started = time.monotonic()
        threading.Timer(0.5, lambda: stop.append(True)).start()
        with self.assertRaises(HelperError) as caught:
            h.start({"slow": 30}, timeout=60, should_stop=lambda: bool(stop))
        self.assertIn("Stopped while loading", str(caught.exception))
        self.assertLess(time.monotonic() - started, 5)
        self.assertTrue(wait_for(lambda: h.proc.poll() is not None, 5), "the helper program is ended")

    def test_too_slow_to_load(self):
        h = self.make()
        with self.assertRaises(HelperError) as caught:
            h.start({"slow": 30}, timeout=1)
        self.assertIn("did not finish loading within 1 seconds", str(caught.exception))
        self.assertTrue(wait_for(lambda: h.proc.poll() is not None, 5))

    def test_close_ends_the_program(self):
        h = self.make()
        h.start({}, timeout=30)
        h.close()
        self.assertIsNotNone(h.proc.poll())
        self.assertFalse(h.alive)
        self.assertIn("was closed", h.reason)

    def test_the_helper_ends_by_itself_when_posthawk_goes_away(self):
        h = self.make()
        h.start({}, timeout=30)
        h.proc.stdin.close()                        # what happens when PostHawk closes or crashes
        self.assertTrue(wait_for(lambda: h.proc.poll() is not None, 5), "nothing is left on the graphics card")

    def test_the_internet_guard_is_on_inside_the_helper(self):
        h = self.make()
        h.start({}, timeout=30)
        answer = h.result(h.ask("net"), timeout=20)
        self.assertEqual(answer["blocked"], "Blocked")
        self.assertIn("only the funnel may use the internet", answer["words"])
        h.close()
        self.assertIn("BLOCKED outside the funnel", self.log_text())

    def test_an_unknown_request(self):
        h = self.make()
        h.start({}, timeout=30)
        with self.assertRaises(HelperError) as caught:
            h.result(h.ask("dance"), timeout=10)
        self.assertIn("does not know how to 'dance'", str(caught.exception))

    def test_a_missing_python_is_explained(self):
        h = HelperProcess(str(self.logs / "no_python_here.exe"), ECHO, name="echo")
        with self.assertRaises(HelperError) as caught:
            h.start({}, timeout=5)
        self.assertIn("could not be started", str(caught.exception))

    def test_the_health_check(self):
        r = subprocess.run([sys.executable, str(ECHO), "--check"], capture_output=True, timeout=30)
        answer = json.loads(r.stdout.decode().strip().splitlines()[-1])
        self.assertEqual(answer, {"ok": True, "python": sys.version.split()[0]})


class StartingTheAIPython(unittest.TestCase):
    """On Windows, an environment's Scripts\\python.exe is only a launcher that starts a second program,
    so PostHawk starts the real Python named in pyvenv.cfg and points it at the environment's packages."""

    def layout(self, home="base", make_base=True):
        root = Path(tempfile.mkdtemp())
        env = root / "ai_python"
        (env / "Scripts").mkdir(parents=True)
        (env / "Scripts" / "python.exe").write_bytes(b"")
        (env / "Lib" / "site-packages").mkdir(parents=True)
        base = root / "base"
        base.mkdir()
        if make_base:
            (base / "python.exe").write_bytes(b"")
        (env / "pyvenv.cfg").write_text(f"home = {base if home == 'base' else home}\nversion = 3.12.1\n",
                                        encoding="utf-8")
        return env, base

    def test_a_windows_environment_starts_its_real_python(self):
        env, base = self.layout()
        command, extra = launch_command(env / "Scripts" / "python.exe", windows=True)
        self.assertEqual(command, [str(base / "python.exe"), "-S"], "-S: none of the base Python's own packages")
        self.assertEqual(extra, {"POSTHAWK_AI_SITE": str(env / "Lib" / "site-packages")})

    def test_otherwise_the_python_is_started_as_it_is(self):
        env, _ = self.layout()
        python = env / "Scripts" / "python.exe"
        self.assertEqual(launch_command(python, windows=False), ([str(python), "-s"], {}))
        env2, _ = self.layout(make_base=False)
        python2 = env2 / "Scripts" / "python.exe"
        self.assertEqual(launch_command(python2, windows=True), ([str(python2), "-s"], {}),
                         "if the real Python is missing, the launcher is tried after all")
        self.assertEqual(launch_command(Path(sys.executable)), ([sys.executable, "-s"], {}))


class FindingThePython(unittest.TestCase):
    def test_a_folder_or_the_program_itself(self):
        root = Path(tempfile.mkdtemp())
        win = root / "ai_python" / "Scripts" / "python.exe"
        win.parent.mkdir(parents=True)
        win.write_bytes(b"")
        self.assertEqual(find_python("ai_python", root), win)
        self.assertEqual(find_python("", root), win, "empty means the ai_python folder")
        self.assertEqual(find_python(f'"{win}"', root), win, "a full path in quotes")
        other = root / "elsewhere" / "bin" / "python3"
        other.parent.mkdir(parents=True)
        other.write_bytes(b"")
        self.assertEqual(find_python(str(root / "elsewhere"), root), other)

    def test_missing(self):
        with self.assertRaises(HelperError) as caught:
            find_python("ai_python", Path(tempfile.mkdtemp()))
        self.assertIn("Bring in AI files.bat", str(caught.exception))
        self.assertIn("docs/ASSEMBLY_GUIDE.md", str(caught.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
