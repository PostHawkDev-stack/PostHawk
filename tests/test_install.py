"""Installing the AI Python (tools/install_ai_python.py), with stand-ins for every program it runs and for the
download, so nothing here goes online: a fresh install with and without an NVIDIA card, an ai_python that is
already there (only what is missing is added, nothing is replaced), saying no, Python 3.12 missing (downloaded
from python.org and checked against its SHA-256 sum, or refused when the file differs), and pip failing.
One more check runs every AI plugin's own --check with this Python. Standard library only."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from support.helpers import ROOT                # noqa: E402

sys.path.insert(0, str(ROOT / "tools"))
import install_ai_python as ins                 # noqa: E402

PY312 = r"D:\Pythons\Python312\python.exe"


class Pretend:
    """Every program the installer runs, pretended. Records what was run."""

    def __init__(self, root, nvidia=True, python312=True, have=None, pip_fails=False):
        self.root, self.nvidia, self.python312 = Path(root), nvidia, python312
        self.have = dict(have or {})
        self.pip_fails = pip_fails
        self.ran = []

    def __call__(self, command, timeout=0):
        self.ran.append([str(c) for c in command])
        first = str(command[0])
        if first == "nvidia-smi":
            if self.nvidia:
                return 0, "Quadro P6000\nNVIDIA GeForce RTX 3060\n"
            raise FileNotFoundError("nvidia-smi")
        if first.endswith(".exe") and "python-3.12.10" in first:           # python.org's installer
            self.python312 = True
            return 0, ""
        if command[1:3] == ["-m", "venv"]:
            env = Path(command[3])
            (env / "Scripts").mkdir(parents=True)
            (env / "Scripts" / "python.exe").write_text("pretend")
            (env / "pyvenv.cfg").write_text("home = C:\\Python312\nversion = 3.12.10\n")
            return 0, ""
        if command[1:3] == ["-m", "pip"]:
            if self.pip_fails:
                return 1, "ERROR: Could not find a version that satisfies the requirement llama-cpp-python==0.3.36"
            for arg in command[5:]:
                if "==" in arg:
                    name, version = arg.split("==")
                    self.have[ins.norm(name)] = version
            return 0, "Successfully installed"
        if "sys.executable" in command[-1]:                                   # looking for Python 3.12
            if self.python312:
                return 0, f"{PY312}\n(3, 12)\n"
            return 1, "No suitable Python runtime found"
        if command[1:2] == ["-c"]:                                            # which packages are there
            return 0, json.dumps(self.have) + "\n"
        raise AssertionError(f"not expected: {command}")

    def pips(self):
        return [c for c in self.ran if c[1:3] == ["-m", "pip"]]


def installer(root, run, answers=("y",), fetch=None, windows=True):
    said = []
    answers = list(answers)
    asked = []

    def ask(question):
        asked.append(question)
        return answers.pop(0) if answers else "n"
    i = ins.Installer(root=root, run=run, fetch=fetch or (lambda url, target, out: None), ask=ask,
                      out=said.append, windows=windows)
    i.checks = lambda: ["The brain (llama-cpp-python): works, graphics card: yes."]
    return i, said, asked


def existing(root, version="3.12.1"):
    env = Path(root) / "ai_python"
    (env / "Scripts").mkdir(parents=True)
    (env / "Scripts" / "python.exe").write_text("pretend")
    (env / "pyvenv.cfg").write_text(f"home = C:\\Python312\nversion = {version}\n")
    (env / "keep-me.txt").write_text("the user's own file")
    return env


class Installing(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())

    def test_a_fresh_install_with_an_nvidia_card(self):
        run = Pretend(self.root)
        i, said, asked = installer(self.root, run)
        self.assertEqual(i.main(), 0, said)
        self.assertEqual(len(asked), 1, "one question: go ahead?")
        for folder in ("models", "models/kokoro", "models/vision", "models/whisper/small.en", "ffmpeg"):
            self.assertTrue((self.root / folder).is_dir(), folder + ": the empty folders the models go in are made")
        self.assertIn("Those folders have been made for you, empty.", " ".join(said))
        self.assertIn([PY312, "-m", "venv", str(self.root / "ai_python")], run.ran)
        pips = run.pips()
        self.assertIn("--upgrade", pips[0])
        llama = pips[1]
        self.assertIn("llama-cpp-python==0.3.36", llama)
        self.assertIn("--only-binary=llama-cpp-python", llama)
        self.assertEqual(llama[llama.index("--extra-index-url") + 1], ins.LLAMA_INDEX["nvidia"])
        rest = pips[2]
        for spec in ("nvidia-cuda-runtime-cu12==12.4.127", "nvidia-cublas-cu12==12.4.5.8", "kokoro-onnx==0.6.1",
                     "numpy==2.5.4", "opencv-python-headless==5.0.0.93", "pillow==13.0.0", "spoutgl==0.1.1",
                     "soundcard==0.4.6", "faster-whisper==1.2.1"):
            self.assertIn(spec, rest)
        text = "\n".join(said)
        self.assertIn("NVIDIA graphics card: Quadro P6000, NVIDIA GeForce RTX 3060", text)
        self.assertIn("about 1.5 GB", text)
        self.assertIn("The brain (llama-cpp-python): works", text)
        self.assertIn("Build the outer wall", text)
        self.assertIn("PostHawk: install the AI Python", (self.root / "logs" / "install_ai_python.log").read_text())

    def test_without_an_nvidia_card_the_processor_build(self):
        run = Pretend(self.root, nvidia=False)
        i, said, _ = installer(self.root, run)
        self.assertEqual(i.main(), 0, said)
        llama, rest = run.pips()[1:3]
        self.assertEqual(llama[llama.index("--extra-index-url") + 1], ins.LLAMA_INDEX["processor"])
        self.assertFalse(any("nvidia" in a for a in rest))
        self.assertIn("processor build is used", "\n".join(said))

    def test_model_folders_that_are_there_are_left_as_they_are(self):
        (self.root / "models" / "kokoro").mkdir(parents=True)
        (self.root / "models" / "my-model.gguf").write_text("the user's own model")
        (self.root / "models" / "kokoro" / "voices-v1.0.bin").write_text("a voice")
        i, said, _ = installer(self.root, Pretend(self.root))
        self.assertEqual(i.main(), 0, said)
        self.assertEqual((self.root / "models" / "my-model.gguf").read_text(), "the user's own model")
        self.assertEqual((self.root / "models" / "kokoro" / "voices-v1.0.bin").read_text(), "a voice")
        self.assertTrue((self.root / "models" / "whisper" / "small.en").is_dir())

    def test_saying_no_changes_nothing(self):
        run = Pretend(self.root)
        i, said, _ = installer(self.root, run, answers=("n",))
        self.assertEqual(i.main(), 0)
        self.assertFalse((self.root / "ai_python").exists())
        self.assertEqual(run.pips(), [])
        self.assertIn("Nothing was installed.", said)

    def test_an_existing_ai_python_only_gets_what_is_missing(self):
        env = existing(self.root)
        have = {ins.norm(n): v for n, v, _, _ in ins.PACKAGES}
        del have["faster-whisper"], have["spoutgl"]
        have["numpy"] = "2.1.0"                                          # another version: left as it is
        run = Pretend(self.root, have=have)
        i, said, asked = installer(self.root, run)
        self.assertEqual(i.main(), 0, said)
        self.assertFalse(any(c[1:3] == ["-m", "venv"] for c in run.ran), "never made again")
        pips = run.pips()
        self.assertEqual(len(pips), 1)
        self.assertEqual(sorted(a for a in pips[0] if "==" in a), ["faster-whisper==1.2.1", "spoutgl==0.1.1"])
        self.assertEqual((env / "keep-me.txt").read_text(), "the user's own file")
        text = "\n".join(said)
        self.assertIn("It is kept as it is", text)
        self.assertIn("numpy: has 2.1.0", text)
        self.assertIn("faster-whisper: MISSING", text)
        self.assertIn("2 missing package(s)", asked[0])
        self.assertNotIn("abetlen", asked[0], "llama-cpp-python is there: nothing from its page")
        run2 = Pretend(self.root, have={ins.norm(n): v for n, v, _, _ in ins.PACKAGES})
        i2, said2, asked2 = installer(self.root, run2)
        self.assertEqual(i2.main(), 0)
        self.assertEqual((run2.pips(), asked2), ([], []))
        self.assertIn("Nothing is missing.", said2)

    def test_an_ai_python_on_another_python_or_broken_is_left_alone(self):
        env = existing(self.root, version="3.11.9")
        run = Pretend(self.root)
        i, said, _ = installer(self.root, run)
        self.assertEqual(i.main(), 1)
        self.assertIn("built on Python 3.11, not 3.12", "\n".join(said))
        self.assertEqual(run.pips(), [])
        (env / "pyvenv.cfg").unlink()
        i, said, _ = installer(self.root, run)
        self.assertEqual(i.main(), 1)
        self.assertIn("not a working Python environment", "\n".join(said))
        self.assertTrue((env / "keep-me.txt").exists())

    def test_python_312_downloaded_from_python_org_and_checked(self):
        fake_installer = b"pretend python.org installer"

        def fetch(url, target, out):
            self.assertEqual(url, "https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe")
            Path(target).write_bytes(fake_installer)
        old = ins.PYTHON_SHA256
        self.assertRegex(old, r"^[0-9a-f]{64}$", "a whole SHA-256 sum, not the weaker MD5")
        self.assertFalse(hasattr(ins, "PYTHON_MD5"))
        try:
            run = Pretend(self.root, python312=False)                    # a file that differs: never run
            i, said, asked = installer(self.root, run, answers=("y", "y"), fetch=fetch)
            self.assertEqual(i.main(), 1)
            self.assertIn("its SHA-256 sum differs", "\n".join(said))
            self.assertFalse(any("python-3.12.10" in c[0] for c in run.ran))
            ins.PYTHON_SHA256 = hashlib.sha256(fake_installer).hexdigest()    # the published file: installed, used
            self.assertNotEqual(ins.PYTHON_SHA256, old)
            run = Pretend(self.root, python312=False)
            i, said, asked = installer(self.root, run, answers=("y", "y"), fetch=fetch)
            self.assertEqual(i.main(), 0, said)
            setup = next(c for c in run.ran if "python-3.12.10" in c[0])
            for option in ("/passive", "InstallAllUsers=0", "InstallLauncherAllUsers=0", "PrependPath=0"):
                self.assertIn(option, setup)
            self.assertIn("Download and install Python 3.12.10 from python.org?", asked[1])
            self.assertTrue((self.root / "ai_python" / "pyvenv.cfg").exists())
            run = Pretend(self.root / "x", python312=False)               # saying no to the download
            (self.root / "x").mkdir()
            i, said, _ = installer(self.root / "x", run, answers=("y", "n"), fetch=fetch)
            self.assertEqual(i.main(), 1)
            self.assertIn("https://www.python.org/downloads/", "\n".join(said))
        finally:
            ins.PYTHON_SHA256 = old

    def test_pip_failing_is_said_plainly(self):
        run = Pretend(self.root, pip_fails=True)
        i, said, _ = installer(self.root, run)
        self.assertEqual(i.main(), 1)
        text = "\n".join(said)
        self.assertIn("pip ended with code 1", text)
        self.assertIn("Could not find a version", text)
        self.assertIn("Run this again: it carries on with what is missing", text)

    def test_away_from_windows(self):
        run = Pretend(self.root, python312=False)
        i, said, _ = installer(self.root, run, windows=False)
        self.assertEqual(i.main(), 1)
        self.assertIn("package manager", "\n".join(said))
        self.assertFalse(any("python-3.12.10" in c[0] for c in run.ran))


class TheChecks(unittest.TestCase):
    def test_each_plugin_is_asked_with_its_own_check(self):
        i = ins.Installer(root=ROOT, windows=False, out=lambda t: None, log=Path(tempfile.mkdtemp()) / "x.log")
        i.env_python = lambda: Path(sys.executable)
        lines = i.checks(timeout=120)
        self.assertEqual([line.split(":")[0] for line in lines], [what for _, _, what in ins.CHECKS])
        self.assertTrue(all("works" in line or "NOT working" in line for line in lines), lines)


if __name__ == "__main__":
    unittest.main()
