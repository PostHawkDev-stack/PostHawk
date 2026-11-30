"""Bring in AI files: copy an AI model, the Kokoro voice files and an "AI Python" from another app's
folder into PostHawk, so PostHawk has its own copies and keeps working even if that app changes.

How to use it: double-click "Bring in AI files.bat", then drag the other app's folder into the window
and press Enter. Or drag the folder straight onto "Bring in AI files.bat". Nothing in the other folder
is changed or moved.

What it looks for in that folder:
    .gguf model files (not the "mmproj" vision parts)          -> PostHawk/models/
    kokoro-v1.0.onnx and voices-v1.0.bin                       -> PostHawk/models/kokoro/
    a Python environment (a folder with a pyvenv.cfg file)
    that has llama-cpp-python or kokoro-onnx in it              -> PostHawk/ai_python/
Then it checks that the copied AI Python really loads them.

The copies stay on this computer: .gitignore keeps models/ and ai_python/ out of anything you share,
because each model has its own license and the AI Python holds other people's software.
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from posthawk.helper import NO_WINDOW, HelperError, find_python, launch_command     # noqa: E402

SKIP = {"__pycache__", ".git", "node_modules"}
PACKAGES = {"llama_cpp": "llama-cpp-python (for the brain)", "kokoro_onnx": "kokoro-onnx (for the voice)"}
SPARE = 512 * 1024 ** 2                         # keep at least this much disk space free after copying
CHECKS = [("llama_brain", "llama_worker.py", "The brain's llama-cpp-python"),
          ("kokoro_voice", "kokoro_worker.py", "The voice's kokoro-onnx")]


def gb(n):
    return f"{n / 1024 ** 3:.1f} GB" if n >= 1024 ** 3 / 10 else f"{n / 1024 ** 2:.0f} MB"


# ---- finding ------------------------------------------------------------------------------
def site_packages(env):
    """The folders where a Python environment keeps its installed packages."""
    env = Path(env)
    return [p for p in [env / "Lib" / "site-packages"] + sorted(env.glob("lib/python3*/site-packages"))
            if p.is_dir()]


def env_packages(env):
    """Which of the AI packages this Python environment has."""
    return [name for name in PACKAGES if any((sp / name).is_dir() for sp in site_packages(env))]


def env_info(env):
    """pyvenv.cfg as a dictionary (home = where its base Python lives, version = which Python)."""
    info = {}
    try:
        for line in (Path(env) / "pyvenv.cfg").read_text(encoding="utf-8", errors="replace").splitlines():
            key, sep, value = line.partition("=")
            if sep:
                info[key.strip().lower()] = value.strip()
    except OSError:
        pass
    return info


def find(folder, depth=4):
    """Everything worth bringing in from `folder`."""
    folder = Path(folder)
    found = {"models": [], "kokoro": [], "env": None, "env_has": []}
    onnx = voices = None
    envs = []
    for here, dirs, files in os.walk(folder):
        here = Path(here)
        if (here / "pyvenv.cfg").is_file():
            envs.append(here)
            dirs[:] = []                        # a Python environment is copied as a whole, not searched
            continue
        level = len(here.relative_to(folder).parts)
        dirs[:] = sorted(d for d in dirs if d not in SKIP) if level < depth else []
        for name in sorted(files):
            low, path = name.lower(), here / name
            if low.endswith(".gguf") and "mmproj" not in low:
                found["models"].append(path)
            elif low.startswith("kokoro") and low.endswith(".onnx") and (onnx is None or low == "kokoro-v1.0.onnx"):
                onnx = path
            elif low.startswith("voices") and low.endswith(".bin") and (voices is None or low == "voices-v1.0.bin"):
                voices = path
    if onnx is not None and voices is not None:
        found["kokoro"] = [onnx, voices]
    for env in envs:
        has = env_packages(env)
        if has:
            found["env"], found["env_has"] = env, has
            break
    return found


# ---- planning -----------------------------------------------------------------------------
def plan(found, root=ROOT):
    """[(source, destination, kind)] for everything to copy. kind: file | folder"""
    root = Path(root)
    jobs = [(m, root / "models" / m.name, "file") for m in found["models"]]
    jobs += [(k, root / "models" / "kokoro" / k.name, "file") for k in found["kokoro"]]
    if found["env"] is not None:
        jobs.append((found["env"], root / "ai_python", "folder"))
    return jobs


def _same(a, b):
    try:
        return b.is_file() and b.stat().st_size == a.stat().st_size
    except OSError:
        return False


def folder_files(src):
    for here, dirs, files in os.walk(src):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for name in sorted(files):
            yield Path(here) / name


def sizes(jobs):
    """(bytes in total, bytes still to copy). Files already copied (same size) are not copied again."""
    total = todo = 0
    for src, dst, kind in jobs:
        pairs = [(src, dst)] if kind == "file" else [(f, dst / f.relative_to(src)) for f in folder_files(src)]
        for a, b in pairs:
            size = a.stat().st_size
            total += size
            if not _same(a, b):
                todo += size
    return total, todo


# ---- copying ------------------------------------------------------------------------------
class Progress:
    """Prints how far the copying is, every 5 percent or so."""

    def __init__(self, todo, out=print):
        self.todo, self.done, self.out = max(todo, 1), 0, out
        self.shown = -5
        self.last = 0.0

    def add(self, n):
        self.done += n
        percent = min(100, int(self.done * 100 / self.todo))
        if (percent == 100 and self.shown < 100) or (percent >= self.shown + 5 and time.monotonic() - self.last > 2):
            self.shown, self.last = percent, time.monotonic()
            self.out(f"  Copying... {percent}% ({gb(self.done)} of {gb(self.todo)})")


def copy_file(src, dst, progress):
    """Copy one file in big pieces. It is written as name.part and renamed at the end, so a copy that was
    interrupted can never be mistaken for a whole file."""
    if _same(src, dst):
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + ".part")
    with open(src, "rb") as a, open(part, "wb") as b:
        while True:
            chunk = a.read(16 * 1024 ** 2)
            if not chunk:
                break
            b.write(chunk)
            progress.add(len(chunk))
    shutil.copystat(src, part)
    os.replace(part, dst)


def copy_folder(src, dst, progress):
    for a in folder_files(src):
        b = dst / a.relative_to(src)
        if _same(a, b):
            continue
        b.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy2(a, b, follow_symlinks=False)
        except OSError:
            shutil.copy2(a, b)
        progress.add(a.stat().st_size)


def copy_all(jobs, out=print, root=ROOT):
    _, todo = sizes(jobs)
    progress = Progress(todo, out)
    for src, dst, kind in jobs:
        out(f"- {src.name}  ->  PostHawk/{dst.relative_to(root).as_posix()}{'/' if kind == 'folder' else ''}")
        if kind == "file":
            copy_file(src, dst, progress)
        else:
            copy_folder(src, dst, progress)
    progress.add(0)


# ---- checking -----------------------------------------------------------------------------
def check_ai_python(root=ROOT, timeout=180):
    """Ask the copied AI Python whether it can load the brain's and the voice's packages.
    Returns a list of plain sentences."""
    root = Path(root)
    lines = []
    try:
        python = find_python("ai_python", root)
    except HelperError as e:
        return [str(e)]
    home = env_info(root / "ai_python").get("home", "")
    if home and not (Path(home) / "python.exe").is_file() and not (Path(home) / "python3").exists():
        lines.append(f"Note: the AI Python is built on the Python installed in {home}. Keep that Python "
                     "installed, or the AI Python stops working.")
    command, launch_env = launch_command(python)           # started exactly the way the plugins start it
    for plugin, script, what in CHECKS:
        try:
            r = subprocess.run(command + [str(root / "plugins" / plugin / script), "--check"],
                               capture_output=True, timeout=timeout, cwd=str(root),
                               env=dict(os.environ, **launch_env),
                               creationflags=NO_WINDOW if os.name == "nt" else 0)
            answer = json.loads((r.stdout.decode("utf-8", "replace").strip().splitlines() or ["{}"])[-1])
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            lines.append(f"{what}: the check could not run ({type(e).__name__}: {e}).")
            continue
        if not answer.get("ok"):
            lines.append(f"{what}: NOT working. {answer.get('error', 'No answer.')}")
            continue
        extra = ""
        if plugin == "llama_brain":
            extra = {True: ", graphics card support: yes", False: ", graphics card support: NO (very slow)"}.get(
                answer.get("gpu"), "")
        lines.append(f"{what}: works (version {answer.get('version', '?')}, Python {answer.get('python', '?')}"
                     f"{extra}).")
    return lines


# ---- the conversation -------------------------------------------------------------------------
def describe(found):
    lines = []
    for m in found["models"]:
        lines.append(f"  Brain model:  {m.name} ({gb(m.stat().st_size)})")
    if found["kokoro"]:
        size = sum(k.stat().st_size for k in found["kokoro"])
        lines.append(f"  Voice model:  {' + '.join(k.name for k in found['kokoro'])} ({gb(size)})")
    if found["env"] is not None:
        version = env_info(found["env"]).get("version") or env_info(found["env"]).get("version_info", "?")
        has = ", ".join(PACKAGES[n] for n in found["env_has"])
        lines.append(f"  AI Python:    the folder '{found['env'].name}' (Python {version}) with {has}")
    return lines


def main(argv, ask=input, out=print, root=ROOT):
    root = Path(root)
    yes = "--yes" in argv
    argv = [a for a in argv if a != "--yes"]
    out("PostHawk: bring in AI files from another app's folder.")
    out("Nothing in that folder is changed: PostHawk gets its own copies.")
    out("")
    if argv:
        source = argv[0]
    else:
        out("Drag the other app's folder into this window (or type its path), then press Enter:")
        source = ask("> ")
    folder = Path(str(source).strip().strip('"'))
    if not folder.is_dir():
        out(f"That folder was not found: {folder}")
        return 1
    if folder.resolve() == root.resolve() or root.resolve() in folder.resolve().parents:
        out("That is PostHawk's own folder. Choose the OTHER app's folder (the one that has the files).")
        return 1
    found = find(folder)
    if not (found["models"] or found["kokoro"] or found["env"]):
        out("No AI files were found there: no .gguf model, no Kokoro voice files and no Python environment "
            "with llama-cpp-python or kokoro-onnx. docs/ASSEMBLY_GUIDE.md explains where to get them.")
        return 1
    out("Found:")
    for line in describe(found):
        out(line)
    jobs = plan(found, root)
    total, todo = sizes(jobs)
    free = shutil.disk_usage(root).free
    out("")
    if todo == 0:
        out("PostHawk already has copies of all of these.")
    else:
        out(f"Space needed: {gb(todo)}. Free on this drive: {gb(free)}.")
        if todo + SPARE > free:
            out("There is not enough free space for the copies. Free up some space, then run this again.")
            return 1
        if not yes:
            answer = ask("Copy them into PostHawk now? Type Y and press Enter: ")
            if str(answer).strip().lower() not in ("y", "yes"):
                out("Nothing was copied.")
                return 0
        out("")
        try:
            copy_all(jobs, out, root)
        except OSError as e:
            out(f"The copy stopped: {e}")
            out("If PostHawk is open, close it first (it may be using these files), then run this again. "
                "Files that were copied completely are kept, so it carries on where it stopped.")
            return 1
        out("All copied.")
    if (root / "ai_python").is_dir():
        out("")
        out("Checking the AI Python (this can take a little while)...")
        for line in check_ai_python(root):
            out("  " + line)
    out("")
    out("Next: open PostHawk, go to the Plugins page and switch on 'Local AI brain (llama.cpp)' and "
        "'Kokoro voice (local)'. Then press Start the show.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
