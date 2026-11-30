"""'Bring in AI files' (tools/bring_in_ai_files.py): copies a model, the Kokoro files and an AI Python
from another app's folder into PostHawk. Tested with a made-up app folder and a made-up PostHawk folder."""
import io
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support.helpers import ROOT                 # noqa: E402

sys.path.insert(0, str(ROOT / "tools"))
import bring_in_ai_files as bring                # noqa: E402


def make_app_folder():
    """A folder laid out like another AI app: a model, a vision part, Kokoro files and a Python environment."""
    app = Path(tempfile.mkdtemp()) / "HanaLike"
    (app / "models" / "kokoro").mkdir(parents=True)
    (app / "models" / "google_gemma-3-12b-it-Q4_K_M.gguf").write_bytes(b"g" * 5000)
    (app / "models" / "mmproj-vision.gguf").write_bytes(b"m" * 100)
    (app / "models" / "kokoro" / "kokoro-v1.0.onnx").write_bytes(b"k" * 300)
    (app / "models" / "kokoro" / "voices-v1.0.bin").write_bytes(b"v" * 200)
    env = app / ".venv"
    for rel in ("Lib/site-packages/llama_cpp/__init__.py", "Lib/site-packages/kokoro_onnx/__init__.py",
                "Lib/site-packages/llama_cpp/lib/llama.dll", "Scripts/python.exe"):
        (env / rel).parent.mkdir(parents=True, exist_ok=True)
        (env / rel).write_bytes(b"x" * 50)
    (env / "Lib/site-packages/llama_cpp/__pycache__").mkdir()
    (env / "Lib/site-packages/llama_cpp/__pycache__/x.pyc").write_bytes(b"p")
    (env / "pyvenv.cfg").write_text("home = C:\\Python312\nversion = 3.12.1\n", encoding="utf-8")
    (app / "app.py").write_text("print('the other app')\n", encoding="utf-8")
    return app


def make_posthawk():
    root = Path(tempfile.mkdtemp()) / "PostHawk"
    shutil.copytree(ROOT / "plugins" / "llama_brain", root / "plugins" / "llama_brain")
    shutil.copytree(ROOT / "plugins" / "kokoro_voice", root / "plugins" / "kokoro_voice")
    return root


class Finding(unittest.TestCase):
    def test_finds_the_model_the_voice_and_the_ai_python(self):
        app = make_app_folder()
        found = bring.find(app)
        self.assertEqual([m.name for m in found["models"]], ["google_gemma-3-12b-it-Q4_K_M.gguf"],
                         "the vision part (mmproj) is left out")
        self.assertEqual([k.name for k in found["kokoro"]], ["kokoro-v1.0.onnx", "voices-v1.0.bin"])
        self.assertEqual(found["env"], app / ".venv")
        self.assertEqual(found["env_has"], ["llama_cpp", "kokoro_onnx"])
        text = "\n".join(bring.describe(found))
        self.assertIn("Python 3.12.1", text)
        self.assertIn("llama-cpp-python (for the brain), kokoro-onnx (for the voice)", text)

    def test_a_python_environment_without_ai_packages_is_ignored(self):
        app = make_app_folder()
        shutil.rmtree(app / ".venv" / "Lib" / "site-packages")
        self.assertIsNone(bring.find(app)["env"])


class Copying(unittest.TestCase):
    def run_tool(self, root, *args, answers=("y",)):
        out = []
        replies = iter(answers)
        code = bring.main(list(args), ask=lambda prompt="": next(replies), out=out.append, root=root)
        return code, "\n".join(out)

    def test_copies_everything_and_leaves_the_other_folder_alone(self):
        app, root = make_app_folder(), make_posthawk()
        before = sorted(str(p) for p in app.rglob("*"))
        with mock.patch.object(bring, "check_ai_python", return_value=["checked"]):
            code, text = self.run_tool(root, str(app))
        self.assertEqual(code, 0, text)
        self.assertEqual((root / "models" / "google_gemma-3-12b-it-Q4_K_M.gguf").read_bytes(), b"g" * 5000)
        self.assertEqual((root / "models" / "kokoro" / "voices-v1.0.bin").read_bytes(), b"v" * 200)
        self.assertTrue((root / "ai_python" / "Scripts" / "python.exe").is_file())
        self.assertTrue((root / "ai_python" / "pyvenv.cfg").is_file())
        self.assertTrue((root / "ai_python" / "Lib/site-packages/llama_cpp/lib/llama.dll").is_file())
        self.assertFalse((root / "ai_python" / "Lib/site-packages/llama_cpp/__pycache__").exists())
        self.assertFalse((root / "models" / "mmproj-vision.gguf").exists())
        self.assertEqual(list(root.rglob("*.part")), [], "no half-copied files")
        self.assertEqual(sorted(str(p) for p in app.rglob("*")), before, "nothing in the other folder changed")
        self.assertIn("Copying... 100%", text)
        self.assertIn("checked", text)
        self.assertIn("switch on 'Local AI brain (llama.cpp)'", text)

    def test_running_it_again_copies_nothing_new(self):
        app, root = make_app_folder(), make_posthawk()
        with mock.patch.object(bring, "check_ai_python", return_value=[]):
            self.run_tool(root, str(app))
            code, text = self.run_tool(root, str(app), answers=())
        self.assertEqual(code, 0)
        self.assertIn("already has copies of all of these", text)

    def test_saying_no_copies_nothing(self):
        app, root = make_app_folder(), make_posthawk()
        code, text = self.run_tool(root, str(app), answers=("n",))
        self.assertEqual(code, 0)
        self.assertIn("Nothing was copied", text)
        self.assertFalse((root / "models").exists())

    def test_asks_for_the_folder_and_accepts_a_dragged_in_path(self):
        app, root = make_app_folder(), make_posthawk()
        with mock.patch.object(bring, "check_ai_python", return_value=[]):
            code, text = self.run_tool(root, answers=(f'"{app}"', "y"))
        self.assertEqual(code, 0, text)
        self.assertTrue((root / "models" / "google_gemma-3-12b-it-Q4_K_M.gguf").is_file())

    def test_not_enough_disk_space(self):
        app, root = make_app_folder(), make_posthawk()
        with mock.patch.object(bring.shutil, "disk_usage", return_value=mock.Mock(free=1000)):
            code, text = self.run_tool(root, str(app))
        self.assertEqual(code, 1)
        self.assertIn("not enough free space", text)
        self.assertFalse((root / "models").exists())

    def test_wrong_folders_are_explained(self):
        root = make_posthawk()
        code, text = self.run_tool(root, str(root / "missing"))
        self.assertEqual(code, 1)
        self.assertIn("That folder was not found", text)
        code, text = self.run_tool(root, str(root))
        self.assertIn("That is PostHawk's own folder", text)
        empty = Path(tempfile.mkdtemp())
        code, text = self.run_tool(root, str(empty))
        self.assertEqual(code, 1)
        self.assertIn("No AI files were found there", text)

    def test_the_check_runs_the_real_health_checks(self):
        """With the test's own Python as the 'AI Python' and the stand-in packages, both checks pass."""
        root = make_posthawk()
        shutil.copytree(ROOT / "posthawk", root / "posthawk", ignore=shutil.ignore_patterns("__pycache__"))
        fake_env = root / "ai_python"
        fake_env.mkdir()
        (fake_env / "pyvenv.cfg").write_text("version = 3\n", encoding="utf-8")
        fake_ai = Path(__file__).resolve().parent / "support" / "fake_ai"
        with mock.patch.object(bring, "find_python", return_value=Path(sys.executable)), \
                mock.patch.dict("os.environ", {"PYTHONPATH": str(fake_ai)}):
            lines = bring.check_ai_python(root, timeout=60)
        self.assertIn("The brain's llama-cpp-python: works (version 0.0-test", lines[0])
        self.assertIn("graphics card support: yes", lines[0])
        self.assertTrue(lines[1].startswith("The voice's kokoro-onnx: works"), lines)


if __name__ == "__main__":
    unittest.main(verbosity=2)
