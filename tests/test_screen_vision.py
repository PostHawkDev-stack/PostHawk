"""Screen vision (plugins/screen_vision): finding the model and its projector, taking a picture and having it
described (with a stand-in for llama-cpp-python, tests/support/fake_ai, and FFmpeg's test picture standing in
for a screen), noticing when nothing changed, and the plugin around it. The real capturing needs Windows."""
import contextlib
import importlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from support.helpers import ROOT                                        # noqa: E402
from support.plugin_bench import FAKE_AI, load_plugin                   # noqa: E402
from support.fake_rtmp import find_ffmpeg                               # noqa: E402

VISION = ROOT / "plugins" / "screen_vision"
sys.path.insert(0, str(VISION))
import vision_worker                                                    # noqa: E402

from posthawk import desktop, screencap                                 # noqa: E402
from posthawk.plugins import PluginError                                # noqa: E402

HAVE_PIL = importlib.util.find_spec("PIL") is not None                  # Pillow: only the AI Python needs it


def files(*names):
    folder = Path(tempfile.mkdtemp())
    for name in names:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text("{}", encoding="utf-8")
    return folder


class FindingTheModel(unittest.TestCase):
    def setUp(self):
        self.module, _ = load_plugin("screen_vision", tempfile.mkdtemp())

    def test_a_folder_with_the_model_and_its_projector(self):
        root = files("models/vision/gemma-3-4b-it-Q4_K_M.gguf", "models/vision/mmproj-model-f16.gguf")
        model, projector = self.module.find_model("models/vision", "", root)
        self.assertEqual((model.name, projector.name), ("gemma-3-4b-it-Q4_K_M.gguf", "mmproj-model-f16.gguf"))
        model, projector = self.module.find_model(str(model), "", "/elsewhere")
        self.assertEqual(projector.name, "mmproj-model-f16.gguf", "the model file itself: the projector beside it")

    def test_what_is_missing_is_said_plainly(self):
        cases = [((), "No vision model was found"),
                 (("models/vision/a.gguf", "models/vision/b.gguf", "models/vision/mmproj-a.gguf"), "There are 2 models"),
                 (("models/vision/a.gguf",), "projector file (a .gguf with \"mmproj\""),
                 (("models/vision/a.gguf", "models/vision/mmproj-1.gguf", "models/vision/mmproj-2.gguf"),
                  "There are 2 projector files")]
        for names, words in cases:
            root = files(*names)
            (root / "models" / "vision").mkdir(parents=True, exist_ok=True)
            with self.assertRaises(PluginError, msg=names) as caught:
                self.module.find_model("models/vision", "", root)
            self.assertIn(words, str(caught.exception))
        root = files("models/vision/a.gguf", "models/vision/mmproj-1.gguf", "models/vision/mmproj-2.gguf")
        self.assertEqual(self.module.find_model("models/vision", "mmproj-2.gguf", root)[1].name, "mmproj-2.gguf",
                         "the projector named in the Settings")
        with self.assertRaises(PluginError):
            self.module.find_model("models/nothing-here", "", root)


class Describing(unittest.TestCase):
    """The helper's parts, run here directly, with the stand-in model."""

    def setUp(self):
        sys.path.insert(0, str(FAKE_AI))
        for name in [n for n in sys.modules if n == "llama_cpp" or n.startswith("llama_cpp.")]:
            del sys.modules[name]
        importlib.invalidate_caches()
        self.folder = Path(tempfile.mkdtemp())
        self.record = self.folder / "record.jsonl"
        self.model = self.folder / "vision.gguf"
        self.model.write_text(json.dumps({"reply": "A racing game: the player just *crashed* into a wall.",
                                          "record": str(self.record)}), encoding="utf-8")
        self.projector = self.folder / "mmproj-vision.gguf"
        self.projector.write_text("{}", encoding="utf-8")
        vision_worker.state.update(last=None, failed_gfx=False)
        self.quiet = contextlib.redirect_stderr(io.StringIO())     # the helper's loading notes
        self.quiet.__enter__()

    def tearDown(self):
        self.quiet.__exit__(None, None, None)
        sys.path.remove(str(FAKE_AI))

    def records(self):
        return [json.loads(line) for line in self.record.read_text(encoding="utf-8").splitlines()]

    def test_loading_the_model_with_its_projector(self):
        info = vision_worker.setup({"model": str(self.model), "projector": str(self.projector), "ffmpeg": "ffmpeg",
                                    "gpu_layers": -1, "n_ctx": 4096})
        self.assertEqual((info["version"], info["pillow"]), ("0.0-test", HAVE_PIL))
        loaded = self.records()[0]["loaded"]
        self.assertEqual((loaded["n_ctx"], loaded["n_gpu_layers"], loaded["projector"]), (4096, -1, str(self.projector)))
        with self.assertRaises(vision_worker.helper.HelperError):
            vision_worker.setup({"model": str(self.model), "projector": str(self.folder / "missing.gguf")})

    def test_the_words_are_tidied(self):
        self.assertEqual(vision_worker.tidy("  **A menu.**\n\n# Start  "), "A menu. Start")
        long = "A very long description of the screen. " * 12
        tidy = vision_worker.tidy(long)
        self.assertLessEqual(len(tidy), vision_worker.MOST_CHARS)
        self.assertTrue(tidy.endswith("."), "cut at the end of a sentence")

    @unittest.skipIf(find_ffmpeg() is None or not HAVE_PIL, "needs FFmpeg and Pillow")
    def test_a_look_described_once_until_the_picture_changes(self):
        vision_worker.setup({"model": str(self.model), "projector": str(self.projector), "ffmpeg": find_ffmpeg()})
        pictures = iter(["testsrc=size=640x360", "testsrc=size=640x360", "color=c=red:size=640x360"])

        def plan(target, ffmpeg, fps, failed, choose=""):
            self.assertEqual((target["w"], target["h"], target["cursor"]), (1280, 720, False))
            return ["-f", "lavfi", "-i", next(pictures) + ":rate=5"], "a test", "a test picture"
        old = screencap.plan
        screencap.plan = plan
        try:
            first = vision_worker.look({"target": {"source": "screen", "screen": 1}}, None, lambda: False)
            second = vision_worker.look({"target": {"source": "screen", "screen": 1}}, None, lambda: False)
            third = vision_worker.look({"target": {"source": "screen", "screen": 1}}, None, lambda: False)
        finally:
            screencap.plan = old
        self.assertEqual((first["changed"], first["note"]), (True, "A racing game: the player just crashed into a wall."))
        self.assertEqual(second, {"changed": False, "how": "a test", "what": "a test picture"}, "the same picture again")
        self.assertTrue(third["changed"], "a different picture")
        asked = [r for r in self.records() if "messages" in r][0]
        content = asked["messages"][0]["content"]
        self.assertEqual(content[0]["picture"], "data:image/jpeg;base64")
        self.assertGreater(content[0]["bytes"], 1000)
        self.assertIn("which program or game", content[1]["text"])

    def test_what_helps_it_read_the_picture(self):
        bare = vision_worker.prompt()
        self.assertEqual(bare, vision_worker.PROMPT, "nothing given: the plain question")
        text = vision_worker.prompt("  I'm playing Wuthering   Waves, an action game. " + "x" * 400, "Wuthering Waves",
                                    ["A character runs across a field.", "A boss fight starts."])
        self.assertIn("What the streamer says about it (trust this for names): I'm playing Wuthering Waves, an "
                      "action game.", text)
        self.assertLess(len(text), len(vision_worker.PROMPT) + 700, "your hint is kept short")
        self.assertIn('The window shown is titled "Wuthering Waves"', text)
        self.assertIn("What you saw a moment ago (it may have changed; describe what you see now, and what is new): "
                      "A character runs across a field. / A boss fight starts.", text)

    @unittest.skipIf(find_ffmpeg() is None or not HAVE_PIL, "needs FFmpeg and Pillow")
    def test_the_hint_the_title_and_its_earlier_looks_reach_the_model(self):
        vision_worker.setup({"model": str(self.model), "projector": str(self.projector), "ffmpeg": find_ffmpeg(),
                             "core_pid": 1})
        colours = iter(["red", "blue", "green", "white"])

        def plan(target, ffmpeg, fps, failed, choose=""):
            return (["-f", "lavfi", "-i", f"color=c={next(colours)}:size=640x360:rate=5"], "a test",
                    "Wuthering Waves")
        old = screencap.plan
        screencap.plan = plan
        target = {"source": "window", "window": "wuthering"}
        try:
            first = vision_worker.look({"target": target, "hint": "My character is Rover."}, None, lambda: False)
            vision_worker.look({"target": target, "hint": "My character is Rover.", "remember": 2}, None, lambda: False)
            vision_worker.look({"target": target, "remember": 2, "use_title": False}, None, lambda: False)
            vision_worker.look({"target": target, "remember": 0}, None, lambda: False)
        finally:
            screencap.plan = old
        self.assertEqual(first["title"], "Wuthering Waves", "the window it found")
        asked = [r["messages"][0]["content"][1]["text"] for r in self.records() if "messages" in r]
        self.assertIn("My character is Rover.", asked[0])
        self.assertIn('titled "Wuthering Waves"', asked[0])
        self.assertNotIn("a moment ago", asked[0], "nothing seen before the first look")
        self.assertIn("a moment ago", asked[1])
        self.assertEqual(asked[2].count("crashed into a wall"), 2, "its last two notes")
        self.assertNotIn("titled", asked[2], "the title can be left out")
        self.assertNotIn("My character", asked[2], "the hint as it is now (emptied)")
        self.assertNotIn("a moment ago", asked[3], "remember 0: every look starts fresh")
        vision_worker.setup({"model": str(self.model), "projector": str(self.projector), "ffmpeg": find_ffmpeg()})
        self.assertEqual(vision_worker.state["notes"], [], "a new show forgets them")

    def test_cannot_see(self):
        vision_worker.state["ffmpeg"] = ""
        got = vision_worker.look({"target": {"source": "window", "window": ""}}, None, lambda: False)
        if desktop.available():
            self.assertIn("FFmpeg was not found", got["problem"])
        else:
            self.assertEqual(got, {"problem": "screen and window capture works on Windows only"})


class ThePlugin(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        (self.home / "logs").mkdir()
        vision = self.home / "vision"
        vision.mkdir()
        (vision / "small.gguf").write_text(json.dumps({"reply": "A card game."}), encoding="utf-8")
        (vision / "mmproj-small.gguf").write_text("{}", encoding="utf-8")
        self.old_site = os.environ.get("POSTHAWK_AI_SITE")
        os.environ["POSTHAWK_AI_SITE"] = str(FAKE_AI)
        _, self.p = load_plugin("screen_vision", self.home / "logs", ai_python=sys.executable, model=str(vision),
                                ffmpeg=find_ffmpeg() or sys.executable, look_seconds=3, gpu=-1)

    def tearDown(self):
        self.p._host.stop_flag.set()
        self.p.cancel()
        self.p.stop()
        if self.old_site is None:
            os.environ.pop("POSTHAWK_AI_SITE", None)
        else:
            os.environ["POSTHAWK_AI_SITE"] = self.old_site

    @unittest.skipIf(desktop.available(), "this computer runs Windows: the real capture is checked by hand")
    def test_it_starts_and_says_why_it_cannot_see_here(self):
        p = self.p
        p.start()
        self.assertTrue(p._host.logged("Vision is on: small.gguf, looking at screen 1 every 3 s."))
        p.tick()
        self.assertEqual(p._host.notes[-1], "Cannot see: screen and window capture works on Windows only.")
        p.next_look = 0
        p.tick()
        self.assertEqual(sum("Windows only" in text for _, text in p._host.lines), 1, "logged once, not every look")
        self.assertEqual(p._host.of("vision.note"), [], "no note without a picture")


if __name__ == "__main__":
    unittest.main(verbosity=2)
