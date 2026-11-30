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


if __name__ == "__main__":
    print("Start-up tests are using", "the real window toolkit" if REAL_TK else "a stand-in for the window toolkit")
    unittest.main(verbosity=2)
