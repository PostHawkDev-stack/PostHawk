"""Release checks for sharing PostHawk under the MIT license:
the app itself is only our own code (on top of Python's standard library), the license file is there,
private folders stay out of the release, the guides the README points to exist, and PROVENANCE.md says
where every shared file comes from."""
import ast
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support.helpers import ROOT, private_folders  # noqa: E402

from posthawk.plugins import read_manifest  # noqa: E402

STDLIB = set(sys.stdlib_module_names)
IGNORED = [line.strip() for line in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
           if line.strip() and not line.strip().startswith("#")]
LIVE2D_FILES = (".moc3", ".model3.json", ".exp3.json", ".motion3.json", ".physics3.json", ".cdi3.json",
                ".pose3.json", ".userdata3.json", ".vtube.json", ".cmo3", ".can3")
MODEL_FILES = (".gguf", ".onnx", ".safetensors", ".pt", ".pth", ".ckpt")


sys.path.insert(0, str(ROOT / "tools"))
from make_release_zip import release_files  # noqa: E402  (the release zip uses the very same rules)


# The plugin folders that ship: not one .gitignore keeps out (a private plugin of the owner's own).
SHIPPED_PLUGINS = sorted(p for p in (ROOT / "plugins").iterdir() if p.is_dir() and not p.name.startswith("_")
                         and p.name.lower() not in private_folders())
PLUGIN_HELPERS = {p.stem for p in (ROOT / "plugins").glob("*/*.py")}    # a plugin's own helper files
TOOLS = {p.stem for p in (ROOT / "tools").glob("*.py")}
PERSONAL_PATH = re.compile(r"(?i)c:[\\/]+users[\\/]+(?![\\/]|you\b|<)")     # C:\Users\<someone>, but not C:\Users\You
TEXT_KINDS = (".py", ".md", ".json", ".bat", ".txt", "")                 # "": LICENSE, .gitignore, .gitattributes
TEXT_FILES = [p for p in release_files() if p.suffix in TEXT_KINDS]
CODE_KINDS = (".py", ".bat", ".json")
# What a piece of someone else's work brings with it when it is pasted in: its copyright line, its licence's
# heading, or a note of where it was found. Put together from pieces, so that this file passes its own check.
NOTICES = ["copy" + "right (c)", "copy" + "right " + chr(169), "all rights " + "reserved", "spdx-" + "license",
           "gnu general " + "public license", "apache " + "license, version", "licensed " + "under the",
           "redistribution and use in " + "source and binary", "stack" + "overflow.com", "gist." + "github"]
FOUND_ELSEWHERE = re.compile(r"\b(?:adapted|ported|borrowed|lifted)\s+" + "from" + r"\b", re.IGNORECASE)


def notices(text):
    """The signs in this text that something was brought in from another work (an empty list when there are none)."""
    lower = text.lower()
    return [n for n in NOTICES if n in lower] + [m.group(0) for m in FOUND_ELSEWHERE.finditer(text)]


def top_level_imports(path):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name.split(".")[0], node.lineno
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            yield node.module.split(".")[0], node.lineno


class OwnCodeOnly(unittest.TestCase):
    def check(self, files, ours):
        self.assertTrue(files)
        problems = [f"{path.relative_to(ROOT)} line {line} uses '{name}', which is not part of Python itself"
                    for path in files for name, line in top_level_imports(path)
                    if name not in STDLIB and name not in ours]
        self.assertEqual(problems, [])

    def test_the_core_uses_nothing_but_pythons_standard_library(self):
        files = sorted((ROOT / "posthawk").glob("*.py")) + [ROOT / "start_posthawk.py", ROOT / "run_tests.py"]
        self.check(files, {"posthawk"})

    def test_the_plugins_that_ship_with_posthawk_need_nothing_extra(self):
        """A plugin runs inside PostHawk's own Python, so it uses nothing but the standard library.
        Only its helper program (a *_worker.py file, run in the AI Python) may use the outside packages it
        lists under "helper_packages" in plugin.json; those are never shipped (see the next test)."""
        for folder in SHIPPED_PLUGINS:
            own = {f.stem for f in folder.glob("*.py")}
            outside = set(read_manifest(folder).helper_packages)
            workers = sorted(folder.glob("*_worker.py"))
            self.check(sorted(set(folder.glob("*.py")) - set(workers)), {"posthawk"} | own)
            if workers:
                self.check(workers, {"posthawk"} | own | outside)

    def test_every_outside_package_is_in_the_assembly_guide(self):
        guide = (ROOT / "docs" / "ASSEMBLY_GUIDE.md").read_text(encoding="utf-8")
        listed = [n for p in SHIPPED_PLUGINS for n in read_manifest(p).helper_packages]
        self.assertEqual(sorted(set(listed)), ["PIL", "SpoutGL", "cv2", "edge_tts", "faster_whisper", "kokoro_onnx", "llama_cpp", "numpy",
                                              "piper", "soundcard"])
        for name in listed:
            self.assertIn(f"`{name}`", guide, f"docs/ASSEMBLY_GUIDE.md must say where {name} comes from")

    def test_the_tools_need_nothing_extra(self):
        self.check(sorted((ROOT / "tools").glob("*.py")), {"posthawk"})

    def test_the_tests_need_nothing_extra(self):
        self.check(sorted((ROOT / "tests").rglob("*.py")),
                   {"posthawk", "support", "run_tests"} | PLUGIN_HELPERS | TOOLS)     # run_tests: PostHawk's own runner


class LicenseAndPrivacy(unittest.TestCase):
    def test_mit_license_file(self):
        text = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("MIT License"))
        self.assertIn("Permission is hereby granted, free of charge", text)
        self.assertIn('THE SOFTWARE IS PROVIDED "AS IS"', text)

    def test_private_folders_stay_out_of_the_release(self):
        for entry in ("data/", "logs/", "__pycache__/", "live2davatar/", "avatars/", "*.moc3",
                      "models/", "ai_python/", "*.gguf", "*.onnx", "ffmpeg/", "outer_wall/"):
            self.assertIn(entry, IGNORED)

    def test_no_ai_model_files_are_shared(self):
        """AI models have their own licenses (Gemma: the Gemma Terms of Use) and are never part of the release."""
        found = [str(p.relative_to(ROOT)) for p in release_files() if p.name.lower().endswith(MODEL_FILES)
                 or (p.name.lower().startswith("voices") and p.suffix == ".bin")]
        self.assertEqual(found, [], "AI model files belong in the models folder, which is never shared")

    def test_no_avatar_model_files_are_shared(self):
        """Live2D models are paid or licensed artwork: they must never end up in the release."""
        found = [str(p.relative_to(ROOT)) for p in release_files() if p.name.lower().endswith(LIVE2D_FILES)]
        self.assertEqual(found, [], "move avatar models into the live2davatar or avatars folder")

    def test_the_avatar_check_really_works(self):
        import shutil
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        shutil.copy(ROOT / ".gitignore", tmp / ".gitignore")
        for rel in ("live2davatar/me/me.model3.json", "live2davatar/me/me.moc3", "plugins/oops/model.exp3.json",
                    "notes.txt", "models/gemma.gguf", "models/kokoro/voices-v1.0.bin", "stray.gguf",
                    "ai_python/Lib/site-packages/llama_cpp/__init__.py", "plugins/x/kokoro.onnx",
                    "FFmpeg/bin/ffmpeg.exe", "outer_wall/Python312-abc123/python.exe"):
            (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            (tmp / rel).write_text("x", encoding="utf-8")
        shared = sorted(str(p.relative_to(tmp)).replace("\\", "/") for p in release_files(tmp))
        self.assertEqual(shared, [".gitignore", "notes.txt", "plugins/oops/model.exp3.json"])

    def test_no_personal_folder_paths_in_shared_files(self):
        drive = "C:"                                                  # kept apart, so this file holds no path itself
        for sample in (drive + "\\Users\\Someone\\Desktop", "c:" + "/users/someone", drive + "\\\\Users\\\\Someone"):
            self.assertTrue(PERSONAL_PATH.search(sample), sample)      # the check really catches a path...
        self.assertFalse(PERSONAL_PATH.search(drive + "\\Users\\You\\Desktop"))   # ...but not the example "You"
        hits = [str(p.relative_to(ROOT)) for p in TEXT_FILES
                if PERSONAL_PATH.search(p.read_text(encoding="utf-8", errors="replace"))]
        self.assertEqual(hits, [], "a shared file mentions someone's own Windows user folder")


class ReleaseZip(unittest.TestCase):
    """tools/make_release_zip.py: only what may be shared, and no zip at all if something private slipped in."""

    def folder(self):
        import shutil
        import tempfile
        home = Path(tempfile.mkdtemp())
        root = home / "PostHawk"
        root.mkdir()
        shutil.copy(ROOT / ".gitignore", root / ".gitignore")
        (root / "posthawk").mkdir()
        (root / "posthawk" / "__init__.py").write_text('VERSION = "9.9.9"\n')
        (root / "README.md").write_text("# PostHawk\nStart it.\n")
        for private in ("data/secrets.json", "data/settings.json", "logs/stream_youtube.flv", "models/brain.gguf",
                        "ai_python/pyvenv.cfg", "FFmpeg/bin/ffmpeg.exe", "live2davatar/model.moc3",
                        "outer_wall/x/python.exe"):
            (root / private).parent.mkdir(parents=True, exist_ok=True)
            (root / private).write_text("private")
        keys = {"plugins": {"studio": {"youtube_key": "abcd-efgh-ijkl-mnop"}}}
        (root / "data" / "secrets.json").write_text(json.dumps(keys))
        return home, root

    def test_only_what_may_be_shared_goes_in(self):
        import zipfile
        import make_release_zip as mrz
        home, root = self.folder()
        said = []
        path = mrz.make(root, out=said.append, today="2026-11-17")
        self.assertEqual(path, home / "PostHawk-9.9.9-2026-11-17.zip")
        with zipfile.ZipFile(path) as z:
            self.assertEqual(sorted(z.namelist()), ["PostHawk/.gitignore", "PostHawk/README.md",
                                                    "PostHawk/posthawk/__init__.py"])
        text = "\n".join(said)
        self.assertIn("Kept out (yours, or other people's software): FFmpeg, ai_python, data, live2davatar, logs, "
                      "models, outer_wall.", text)
        self.assertEqual(mrz.target(root, today="2026-11-17").name, "PostHawk-9.9.9-2026-11-17-2.zip")

    def test_no_zip_when_something_private_slipped_in(self):
        import make_release_zip as mrz
        home, root = self.folder()
        (root / "docs").mkdir()
        (root / "docs" / "notes.md").write_text("my key is abcd-efgh-ijkl-mnop\n")
        drive = "C:"                                                  # kept apart: this file holds no path itself
        (root / "docs" / "paths.md").write_text("PostHawk is in " + drive + "\\Users\\Zed\\Desktop\\PostHawk\n")
        (root / "docs" / "ok.md").write_text("Put it in " + drive + "\\Users\\You\\Desktop or "
                                             + drive + "\\Users\\<name>.\n")
        (root / "extra.gguf").write_text("a model")                 # kept out by .gitignore anyway
        (root / "face.exp3.json").write_text("{}")                  # a Live2D file .gitignore misses
        said = []
        self.assertIsNone(mrz.make(root, out=said.append))
        self.assertEqual(list(home.glob("*.zip*")), [], "nothing written, not even a part")
        text = "\n".join(said)
        self.assertIn("docs/notes.md: it holds one of your private values", text)
        self.assertIn("docs/paths.md: it mentions a folder inside someone's own Windows user folder", text)
        self.assertIn("face.exp3.json: a model or Live2D file", text)
        self.assertNotIn("extra.gguf", text)
        self.assertNotIn("docs/ok.md", text)
        self.assertNotIn("abcd-efgh", text, "the value itself is never shown")

    def test_posthawk_itself_would_be_safe_to_share(self):
        import make_release_zip as mrz
        self.assertEqual([(n, why) for n, why in mrz.problems(ROOT) if "private values" not in why], [])


class Provenance(unittest.TestCase):
    """PROVENANCE.md says where every shared file comes from. These keep it true as files come and go."""

    def test_provenance_lists_every_shared_file_and_no_other(self):
        page = (ROOT / "PROVENANCE.md").read_text(encoding="utf-8")
        parts = re.split(r"(?m)^## .*Every shared file *$", page)
        self.assertEqual(len(parts), 2, 'PROVENANCE.md must keep its part "Every shared file"')
        listed = re.findall(r"(?m)^\| `([^`]+)` \| \S", parts[1])
        self.assertEqual(len(listed), len(set(listed)), "PROVENANCE.md lists a file twice")
        shared = {p.relative_to(ROOT).as_posix() for p in release_files()}
        self.assertEqual(sorted(shared - set(listed)), [],
                         "these files would be shared, and PROVENANCE.md has no line for them. A file of your own "
                         "belongs in data/ or outside the PostHawk folder; a file that is new to PostHawk needs its "
                         'line in PROVENANCE.md, "Every shared file"')
        self.assertEqual(sorted(set(listed) - shared), [], "PROVENANCE.md lists files that are not here")
        self.assertTrue("PROVENANCE.md" in (ROOT / "README.md").read_text(encoding="utf-8"),
                        "the README's list of guides must point to PROVENANCE.md")

    def test_the_only_shared_files_that_are_not_text_are_the_artwork(self):
        """A picture, a sound, a font or a program among the shared files would be someone's work: it has to be
        accounted for (PROVENANCE.md, "The artwork", and the README's Credits) before it is shared."""
        not_text = sorted(p.relative_to(ROOT).as_posix() for p in release_files() if p.suffix not in TEXT_KINDS)
        self.assertEqual(not_text, ["assets/intro.zip", "assets/posthawk.ico", "assets/posthawk.png"],
                         "the shared files that are not text are no longer just the icon and the intro. Whatever is "
                         "new has to be accounted for before it is shared; a file of your own belongs in data/ or "
                         "outside the PostHawk folder")
        for path in TEXT_FILES:
            try:
                path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                self.fail(f"{path.relative_to(ROOT).as_posix()} is not a text file")

    def test_no_code_file_carries_another_works_notice(self):
        """Our own code needs nobody else's copyright line or licence heading. One of those in a code file would
        mean something was pasted in, and PROVENANCE.md would no longer be true."""
        for sample in ("# " + "Copy" + "right (c) 2020 Someone Else", "rem All Rights " + "Reserved.",
                       "# ad" + "apted from a library", "// SPDX-" + "License-Identifier: MIT"):
            self.assertTrue(notices(sample), sample)                  # the check really catches one...
        self.assertEqual(notices("a card imported from a file, and the port the sound is taken from"), [])
        for path in release_files():
            if path.suffix in CODE_KINDS:
                self.assertEqual(notices(path.read_text(encoding="utf-8")), [],
                                 f"{path.relative_to(ROOT).as_posix()} carries a sign of someone else's work. If "
                                 "something was brought in, PROVENANCE.md has to say so first")


class Guides(unittest.TestCase):
    def test_every_guide_the_readme_mentions_exists(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        mentioned = set(re.findall(r"docs/[A-Z_]+\.md", readme))
        self.assertGreaterEqual(len(mentioned), 6)
        for doc in sorted(mentioned):
            self.assertTrue((ROOT / doc).is_file(), doc)

    def test_the_help_page_starts_with_the_quick_start(self):
        first = (ROOT / "docs" / "QUICK_START.md").read_text(encoding="utf-8").splitlines()[0]
        self.assertEqual(first, "# Quick start")

    def test_the_double_click_files_for_windows(self):
        for name, target in (("Start PostHawk.bat", b"start_posthawk.py"), ("Run the tests.bat", b"run_tests.py"),
                             ("Run the tests in a loop.bat", b"run_tests.py\" --loop"),
                             ("Bring in AI files.bat", b"tools\\bring_in_ai_files.py"),
                             ("Make a desktop shortcut.bat", b"assets\\posthawk.ico"),
                             ("Install AI Python.bat", b"tools\\install_ai_python.py"),
                             ("Make release zip.bat", b"tools\\make_release_zip.py")):
            raw = (ROOT / name).read_bytes()
            self.assertIn(target, raw)
            self.assertTrue(raw.isascii())
            self.assertNotIn(b"\n", raw.replace(b"\r\n", b""), f"{name} must use Windows line endings")


if __name__ == "__main__":
    unittest.main(verbosity=2)
