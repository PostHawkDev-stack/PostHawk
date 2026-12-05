"""Starting PostHawk the way the .bat file does, and the plain-language messages when something is missing.
Every start here uses a temporary data folder (--home), so your real settings and logs are never touched."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from support.helpers import ROOT            # noqa: E402

sys.path.insert(0, str(ROOT))

STAND_IN = HERE / "support" / "faketk"


def real_window_toolkit_works():
    if os.environ.get("POSTHAWK_TEST_STAND_IN"):
        return False
    try:
        r = subprocess.run([sys.executable, "-c", "import tkinter; tkinter.Tk().destroy()"],
                           capture_output=True, timeout=60)
        return r.returncode == 0
    except Exception:
        return False


REAL_TK = real_window_toolkit_works()


def run(args, extra_path=None, module=False):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    if extra_path is not None:
        env["PYTHONPATH"] = str(extra_path) + os.pathsep + env.get("PYTHONPATH", "")
    command = [sys.executable] + (["-m", "posthawk"] if module else [str(ROOT / "start_posthawk.py")]) + args
    return subprocess.run(command, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=180, env=env)


class Starting(unittest.TestCase):
    def test_it_starts_and_closes_cleanly(self):
        home = Path(tempfile.mkdtemp())
        real_data_existed = (ROOT / "data").exists()
        r = run(["--check", "--home", str(home)], None if REAL_TK else STAND_IN)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("started and closed normally", r.stdout)
        log = (home / "logs" / "activity.log").read_text(encoding="utf-8")
        self.assertIn("started", log)
        self.assertIn("PostHawk closed.", log)
        self.assertTrue((home / "data" / "character.json").is_file())
        self.assertFalse((home / "logs" / "startup_error.log").exists())
        if not real_data_existed:
            self.assertFalse((ROOT / "data").exists(), "--home must keep everything in the temporary folder")

    def test_python_dash_m_posthawk_works_too(self):
        home = Path(tempfile.mkdtemp())
        r = run(["--check", "--home", str(home)], None if REAL_TK else STAND_IN, module=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("started and closed normally", r.stdout)

    def test_a_missing_window_toolkit_is_explained_in_plain_words(self):
        broken = Path(tempfile.mkdtemp())
        (broken / "tkinter").mkdir()
        (broken / "tkinter" / "__init__.py").write_text('raise ImportError("no window toolkit here")\n',
                                                        encoding="utf-8")
        home = Path(tempfile.mkdtemp())
        r = run(["--check", "--home", str(home)], broken)
        self.assertEqual(r.returncode, 1)
        self.assertIn("window toolkit", r.stderr)
        saved = (home / "logs" / "startup_error.log").read_text(encoding="utf-8")
        self.assertIn("tcl/tk and IDLE", saved)

    def test_a_python_that_is_too_old_is_explained(self):
        from posthawk import launch
        saved_min, saved_box = launch.MIN_PYTHON, launch._message_box
        launch.MIN_PYTHON, launch._message_box = (99, 0), (lambda *a: False)
        home = Path(tempfile.mkdtemp())
        try:
            code = launch.main(ROOT, ["--home", str(home)])
        finally:
            launch.MIN_PYTHON, launch._message_box = saved_min, saved_box
        self.assertEqual(code, 1)
        text = (home / "logs" / "startup_error.log").read_text(encoding="utf-8")
        self.assertIn("needs Python 99.0 or newer", text)


class Stuck(unittest.TestCase):
    """run_tests.py runs every group of checks under a watcher. 2026-12-03: one look at a stuck window group
    could not tell a window going round in circles from one standing still."""

    def test_a_group_that_gets_stuck_says_where_several_times(self):
        folder = Path(tempfile.mkdtemp())
        group = folder / "test_never_ends.py"
        group.write_text("import time\nprint('check one ... ok', flush=True)\n"
                         "def waiting_here():\n    time.sleep(60)\nwaiting_here()\n", encoding="utf-8")
        code = ("import sys; sys.path.insert(0, sys.argv[2]); import run_tests; "
                "run_tests.watch(sys.argv[1], 2, looks=3, apart=0.5)")
        try:
            subprocess.run([sys.executable, "-u", "-c", code, str(group), str(ROOT)], capture_output=True,
                           text=True, timeout=6)
            self.fail("it should still have been running")
        except subprocess.TimeoutExpired as stuck:
            said = "".join(part.decode("utf-8", "replace") if isinstance(part, bytes) else (part or "")
                           for part in (stuck.stdout, stuck.stderr))
        self.assertIn("check one ... ok", said)
        for n in (1, 2, 3):
            self.assertIn(f"look {n} of 3 ---", said)
        self.assertEqual(said.count("Processor time used in the last"), 3, "each look says how busy it was")
        self.assertEqual(said.count("in waiting_here"), 3, "each look names where the group is waiting")

    def test_a_group_that_finishes_is_left_alone(self):
        import run_tests
        folder = Path(tempfile.mkdtemp())
        group = folder / "test_quick.py"
        group.write_text("print('done', flush=True)\n", encoding="utf-8")
        r = subprocess.run([sys.executable, "-u", "-c", run_tests.WATCHED, str(group), "280", str(ROOT)],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout.strip(), r.stderr.strip()), (0, "done", ""))
        state = run_tests.window_thread_state(0)        # asking Windows never raises, and says nothing elsewhere
        self.assertIsInstance(state, str)
        if sys.platform != "win32":
            self.assertEqual(state, "")
        self.assertNotIn("Could not ask Windows", state)


class Looping(unittest.TestCase):
    def test_runs_again_and_again_and_keeps_the_reports_of_runs_that_were_not_clean(self):
        """2026-12-03: a fault that showed in one run in seven had to be caught by running the checks by hand,
        and each run wrote over the last one's report."""
        import run_tests
        folder = Path(tempfile.mkdtemp())
        results = iter([([], 620, 63), (["test_window"], 588, 63), ([], 620, 63),
                        (["test_window", "test_rtmp"], 562, 63)])
        report = folder / "the_last_report.txt"
        seen = []

        def once(say):
            failed, ran, skipped = next(results)
            say("  FAILED  the window" if failed else "  OK      everything")
            say()                                               # the real one says an empty line too
            report.write_text(f"report of a run with {failed}", encoding="utf-8")
            return failed, ran, skipped
        bad = run_tests.loop(4, once=once, folder=folder, say=seen.append, sleep=lambda s: None, report=report)
        self.assertEqual(bad, 2)
        kept = sorted(p.name for p in folder.glob("*_run*.txt"))
        self.assertEqual([name.split("_run")[1] for name in kept], ["002_test_window.txt", "004_test_window_test_rtmp.txt"])
        self.assertIn("['test_window', 'test_rtmp']", (folder / kept[1]).read_text(encoding="utf-8"))
        summary = next(folder.glob("summary_*.txt")).read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(summary), 4)
        self.assertIn("clean: 620 ran, 63 skipped", summary[0])
        self.assertIn("NOT CLEAN: test_window (report kept as", summary[1])
        said = "\n".join(str(s) for s in seen)
        self.assertIn("4 runs: 2 clean, 2 not clean (test_window 2x, test_rtmp 1x)", said)
        self.assertEqual(said.count("FAILED  the window"), 2, "a run that is not clean shows what failed")
        self.assertNotIn("OK      everything", said, "a clean run is one line")

    def test_stopping_it_with_ctrl_c_ends_with_the_count_so_far(self):
        import run_tests
        folder = Path(tempfile.mkdtemp())
        calls = []

        def once(say):
            calls.append(1)
            if len(calls) == 3:
                raise KeyboardInterrupt
            return [], 620, 63
        seen = []
        self.assertEqual(run_tests.loop(0, once=once, folder=folder, say=seen.append, sleep=lambda s: None), 0)
        said = "\n".join(str(s) for s in seen)
        self.assertIn("Stopped during run 3, which is not counted.", said)
        self.assertIn("2 runs: 2 clean, 0 not clean", said)

class Counting(unittest.TestCase):
    def test_checks_are_counted_the_same_whether_or_not_python_counts_the_skipped_ones(self):
        """Python 3.12.1 leaves skipped checks out of "Ran N tests"; others count them in (seen in
        KaliburOfKuda's checks on the test PC, 2026-12-03)."""
        import run_tests
        listed = ("test_a (x.A.test_a) ... ok\n"
                  "test_b (x.A.test_b)\nWhat it is about, on a line of its own. ... ok\n"
                  "test_c (x.A.test_c) ... skipped 'this is about other systems'\n"
                  "\n" + "-" * 70 + "\n")
        for ran in (2, 3):
            said = listed + f"Ran {ran} tests in 0.1s\n\nOK (skipped=1)\n"
            self.assertEqual(run_tests.count_checks(said), (3, ["this is about other systems"]))
        self.assertEqual(run_tests.count_checks("test_a (x.A.test_a) ... ok\nRan 1 test in 0.1s\n\nOK\n"), (1, []))
        self.assertEqual(run_tests.count_checks("Stopped after 5 minutes without finishing."), (0, []))
        cut = "test_a (x.A.test_a) ... Exception in thread T:\nok\nRan 4 tests in 0.1s\n"
        self.assertEqual(run_tests.count_checks(cut), (4, []), "a broken-up list never lowers Python's own count")

    def test_a_group_skipped_whole_is_not_called_a_failure(self):
        """The same Python ends a group whose every check was skipped with code 5 and "NO TESTS RAN
        (skipped=N)" (2026-12-04): that is not a failure. An empty group and every other code still are."""
        import run_tests
        whole = ("test_a (x.A.test_a) ... skipped 'numpy is not installed'\n\n"
                 + "-" * 70 + "\nRan 0 tests in 0.000s\n\nNO TESTS RAN (skipped=1)\n")
        self.assertTrue(run_tests.went_well(0, "Ran 3 tests in 0.1s\n\nOK\n"))
        self.assertTrue(run_tests.went_well(5, whole))
        self.assertEqual(run_tests.count_checks(whole)[0], 1)
        self.assertFalse(run_tests.went_well(5, "Ran 0 tests in 0.000s\n\nNO TESTS RAN\n"), "an empty group")
        self.assertFalse(run_tests.went_well(5, "Ran 0 tests in 0.000s\n\nNO TESTS RAN (skipped=0)\n"))
        self.assertFalse(run_tests.went_well(1, whole), "any other code is a failure")
        self.assertFalse(run_tests.went_well(1, "Ran 3 tests in 0.1s\n\nFAILED (failures=1)\n"))
        self.assertFalse(run_tests.went_well(-1, "Stopped after 5 minutes without finishing."))


if __name__ == "__main__":
    print("Start-up tests are using", "the real window toolkit" if REAL_TK else "a stand-in for the window toolkit")
    unittest.main(verbosity=2)
