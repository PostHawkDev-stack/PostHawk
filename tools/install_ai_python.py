"""Install the AI Python: the separate Python the AI plugins' helper programs run in (docs/ASSEMBLY_GUIDE.md,
"The local AI brain and the Kokoro voice"). Double-click "Install AI Python.bat" to run it.

What it does, in order, asking before anything is downloaded:
1. Finds Python 3.12 on this computer (the AI packages are published for it). If there is none, on Windows it
   offers to download the official installer from python.org (3.12.10, the last 3.12 with a Windows installer),
   checks the file against the SHA-256 sum python.org publishes for it, and installs it for this Windows user only.
2. If PostHawk has no `ai_python` folder, makes one (a Python "virtual environment" built on that 3.12) and
   installs every package the plugins that come with PostHawk use, at the versions tested on the PostHawk test
   PC. With an NVIDIA graphics card, llama-cpp-python's graphics card build and NVIDIA's runtime; without one,
   its processor build.
3. If there already is an `ai_python` folder, it never replaces, moves or deletes it: it only installs the
   packages that are missing, and leaves the ones that are there as they are.
4. Runs every AI plugin's own check and says, in plain words, what works.

Downloads come from python.org, pypi.org (the official package index) and llama-cpp-python's own download page
(abetlen.github.io). This is a setup step you choose to run, outside PostHawk: PostHawk itself never downloads
anything. What happened goes into logs/install_ai_python.log.

    python tools/install_ai_python.py [--yes]

Standard library only.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODEL_FOLDERS = ("models", "models/kokoro", "models/vision", "models/whisper/small.en")    # where the models go
OTHER_FOLDERS = ("ffmpeg",)                                                                 # where FFmpeg is unzipped
FOLDER = "ai_python"
WANT = (3, 12)
PYTHON_URL = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe"
# The installer's SHA-256 sum, as python.org publishes it in the file's own parts list (the "SBOM" link on its
# 3.12.10 release page: PYTHON_URL + ".spdx.json", the package named python-3.12.10-amd64.exe). The release page
# itself shows only an MD5 sum (5eddb0b6f12c852725de071ae681dde4), which is too weak to trust a program by.
PYTHON_SHA256 = "67b5635e80ea51072b87941312d00ec8927c4db9ba18938f7ad2d27b328b95fb"
PYTHON_OPTIONS = ["/passive", "InstallAllUsers=0", "InstallLauncherAllUsers=0", "Include_launcher=1",
                  "PrependPath=0", "Include_test=0", "Shortcuts=0"]   # this user only: no Windows permission asked
LLAMA_INDEX = {"nvidia": "https://abetlen.github.io/llama-cpp-python/whl/cu124",
               "processor": "https://abetlen.github.io/llama-cpp-python/whl/cpu"}
NO_WINDOW = 0x08000000
ASK_PYTHON = "import sys; print(sys.executable); print(sys.version_info[:2])"

# The packages, at the versions that run on the PostHawk test PC (Windows, Python 3.12, 2026-11-16).
# (pip name, version, what it is for, when it is needed)
PACKAGES = [
    ("llama-cpp-python", "0.3.36", "the AI brain and screen vision (runs .gguf models)", "always"),
    ("nvidia-cuda-runtime-cu12", "12.4.127", "NVIDIA's runtime, for the brain on the graphics card", "nvidia"),
    ("nvidia-cublas-cu12", "12.4.5.8", "NVIDIA's maths library, for the brain on the graphics card", "nvidia"),
    ("kokoro-onnx", "0.6.1", "the Kokoro voice", "always"),
    ("numpy", "2.5.4", "numbers for the Studio, the sound mixer and hearing", "always"),
    ("opencv-python-headless", "5.0.0.93", "the Studio's drawing", "always"),
    ("pillow", "13.0.0", "the Studio's text and pictures, and vision", "always"),
    ("spoutgl", "0.1.1", "your avatar's picture in the Studio (Spout2: KaliburOfKuda or VTube Studio)", "windows"),
    ("soundcard", "0.4.6", "the sound mixer and hearing", "always"),
    ("faster-whisper", "1.2.1", "hearing you (speech to text)", "always"),
]
CHECKS = [("llama_brain", "llama_worker.py", "The brain (llama-cpp-python)"),
          ("kokoro_voice", "kokoro_worker.py", "The Kokoro voice"),
          ("studio", "studio_worker.py", "The Studio"),
          ("studio", "sound_worker.py", "The sound mixer"),
          ("screen_vision", "vision_worker.py", "Screen vision"),
          ("creator_mic", "hearing_worker.py", "Hearing you")]
DOWNLOAD_ABOUT = {"nvidia": "about 1.5 GB", "processor": "about 600 MB"}


def norm(name):
    return re.sub(r"[-_.]+", "-", str(name)).lower()


def run_command(command, timeout=3600):
    """Run a program and give back (exit code, everything it printed)."""
    r = subprocess.run(command, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL,
                       creationflags=NO_WINDOW if os.name == "nt" else 0)
    return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace")


def download(url, target, out=print):
    """Fetch url into target (a file), showing progress."""
    with urllib.request.urlopen(url, timeout=60) as r, open(target, "wb") as f:
        total, done, shown = int(r.headers.get("Content-Length") or 0), 0, -1
        while True:
            block = r.read(1024 * 256)
            if not block:
                break
            f.write(block)
            done += len(block)
            step = done * 10 // total if total else -1
            if step != shown and total:
                shown = step
                out(f"  {done / 1e6:5.1f} of {total / 1e6:.1f} MB")


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


class Installer:
    def __init__(self, root=ROOT, run=run_command, fetch=download, ask=input, out=print, windows=None,
                 yes=False, log=None):
        self.root = Path(root)
        self.run, self.fetch, self.ask, self.yes = run, fetch, ask, yes
        self.windows = (os.name == "nt") if windows is None else windows
        self.log_file = Path(log) if log else self.root / "logs" / "install_ai_python.log"
        self._out = out

    # ---- talking ----------------------------------------------------------------------------------------
    def say(self, text=""):
        self._out(text)
        try:
            self.log_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.log_file, "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}\n")
        except OSError:
            pass

    def agree(self, question):
        if self.yes:
            self.say(f"{question} (yes: --yes)")
            return True
        answer = self.ask(f"{question} Type Y and press Enter: ")
        return str(answer).strip().lower() in ("y", "yes")

    # ---- this computer ------------------------------------------------------------------------------------
    def env(self):
        return self.root / FOLDER

    def env_python(self):
        env = self.env()
        return env / "Scripts" / "python.exe" if self.windows else env / "bin" / "python"

    def env_version(self):
        """The Python version the existing ai_python is built on, as (major, minor), from its pyvenv.cfg."""
        try:
            text = (self.env() / "pyvenv.cfg").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        m = re.search(r"^\s*version(?:_info)?\s*=\s*(\d+)\.(\d+)", text, re.M)
        return (int(m.group(1)), int(m.group(2))) if m else None

    def gpu(self):
        """'nvidia' when an NVIDIA graphics card answers (nvidia-smi), else 'processor'."""
        try:
            code, text = self.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], timeout=30)
        except (OSError, subprocess.SubprocessError):
            return "processor", []
        names = [line.strip() for line in text.splitlines() if line.strip()] if code == 0 else []
        return ("nvidia" if names else "processor"), names

    def find_python312(self):
        """The full path of a Python 3.12 on this computer, or None."""
        tries = [["py", "-3.12"]] if self.windows else [["python3.12"]]
        if self.windows:
            local = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Python" / "Python312" / "python.exe"
            tries.append([str(local)])
        for command in tries:
            try:
                code, text = self.run(command + ["-c", ASK_PYTHON], timeout=60)
            except (OSError, subprocess.SubprocessError):
                continue
            lines = [line.strip() for line in text.splitlines() if line.strip()]
            if code == 0 and len(lines) >= 2 and lines[-1] == str(WANT):
                return lines[-2]
        return None

    def installed(self):
        """{pip name: version} in the ai_python, or None if it cannot be asked."""
        code_ = ("import importlib.metadata as m, json; "
                 "print(json.dumps({d.metadata['Name']: d.version for d in m.distributions() if d.metadata['Name']}))")
        try:
            code, text = self.run([str(self.env_python()), "-c", code_], timeout=120)
            if code != 0:
                return None
            return {norm(k): v for k, v in json.loads(text.strip().splitlines()[-1]).items()}
        except (OSError, subprocess.SubprocessError, ValueError, IndexError):
            return None

    def wanted(self, gpu):
        return [p for p in PACKAGES if p[3] == "always" or p[3] == gpu or (p[3] == "windows" and self.windows)]

    # ---- steps --------------------------------------------------------------------------------------------
    def get_python(self):
        python = self.find_python312()
        if python:
            self.say(f"Python 3.12: found ({python}).")
            return python
        if not self.windows:
            self.say("Python 3.12 was not found. Install it with your system's package manager (for example "
                     "python3.12 and python3.12-venv), then run this again.")
            return None
        self.say("Python 3.12 was not found on this computer. The AI packages are published for it.")
        self.say(f"It can be downloaded from python.org ({PYTHON_URL}, 25.7 MB) and installed for this Windows "
                 "user only, with no changes for other users and without asking Windows' permission.")
        if not self.agree("Download and install Python 3.12.10 from python.org?"):
            self.say("Python 3.12 was not installed. Get it yourself from https://www.python.org/downloads/ "
                     "(docs/ASSEMBLY_GUIDE.md, \"Getting Python\"), then run this again.")
            return None
        folder = Path(tempfile.mkdtemp(prefix="posthawk-python-"))
        installer = folder / PYTHON_URL.rsplit("/", 1)[1]
        try:
            self.say("Downloading...")
            self.fetch(PYTHON_URL, installer, self.say)
            if sha256_of(installer) != PYTHON_SHA256:
                self.say("The downloaded file is not the one python.org published (its SHA-256 sum differs), so "
                         "it was not run. Try again later, or install Python 3.12 yourself from python.org.")
                return None
            self.say("The file matches python.org's published SHA-256 sum. Installing (a small progress window "
                     "opens)...")
            code, text = self.run([str(installer)] + PYTHON_OPTIONS, timeout=1800)
            if code != 0:
                self.say(f"Python's installer stopped (code {code}). {text.strip()[-300:]}")
                return None
        except OSError as e:
            self.say(f"The download did not work ({e}). Check the internet connection, or install Python 3.12 "
                     "yourself from python.org.")
            return None
        finally:
            shutil.rmtree(folder, ignore_errors=True)
        python = self.find_python312()
        if python:
            self.say(f"Python 3.12 is installed ({python}).")
        else:
            self.say("Python 3.12 was installed but cannot be found yet. Close this window and run "
                     "\"Install AI Python.bat\" again.")
        return python

    def pip(self, args, what):
        self.say(what)
        command = [str(self.env_python()), "-m", "pip", "install", "--disable-pip-version-check"] + args
        code, text = self.run(command, timeout=3600)
        tail = [line for line in text.splitlines() if line.strip()][-6:]
        for line in tail:
            self.say("    " + line.strip()[:200])
        if code != 0:
            self.say(f"  That did not work (pip ended with code {code}). The lines above say why; the whole "
                     f"answer is in {self.log_file.name}.")
            try:
                with open(self.log_file, "a", encoding="utf-8") as f:
                    f.write(text + "\n")
            except OSError:
                pass
        return code == 0

    def install(self, todo, gpu):
        """Install the packages in todo; llama-cpp-python from its own download page."""
        ok = True
        llama = [p for p in todo if p[0] == "llama-cpp-python"]
        rest = [p for p in todo if p[0] != "llama-cpp-python"]
        if llama:
            ok &= self.pip([f"llama-cpp-python=={llama[0][1]}", "--only-binary=llama-cpp-python",
                            "--extra-index-url", LLAMA_INDEX[gpu]],
                           f"Installing llama-cpp-python {llama[0][1]} "
                           f"({'graphics card' if gpu == 'nvidia' else 'processor'} build)...")
        if rest:
            ok &= self.pip([f"{name}=={version}" for name, version, _, _ in rest],
                           "Installing " + ", ".join(name for name, _, _, _ in rest) + "...")
        return ok

    def checks(self, timeout=300):
        """Every AI plugin's own check, run the way PostHawk runs its helpers. Plain sentences."""
        if str(self.root) not in sys.path:
            sys.path.insert(0, str(self.root))
        from posthawk.helper import launch_command
        command, extra = launch_command(str(self.env_python()), windows=self.windows, root=self.root)
        lines = []
        for plugin, script, what in CHECKS:
            path = self.root / "plugins" / plugin / script
            if not path.is_file():
                continue
            try:
                r = subprocess.run(command + [str(path), "--check"], capture_output=True, timeout=timeout,
                                   cwd=str(self.root), env=dict(os.environ, **extra), stdin=subprocess.DEVNULL,
                                   creationflags=NO_WINDOW if os.name == "nt" else 0)
                answer = json.loads((r.stdout.decode("utf-8", "replace").strip().splitlines() or ["{}"])[-1])
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                lines.append(f"{what}: the check could not run ({type(e).__name__}: {e}).")
                continue
            if answer.get("ok"):
                extra_words = ""
                if plugin == "llama_brain":
                    extra_words = {True: ", graphics card: yes", False: ", graphics card: no (processor only)"}.get(
                        answer.get("gpu"), "")
                lines.append(f"{what}: works{extra_words}.")
            else:
                missing = [k for k, v in answer.items()
                           if v is False or (isinstance(v, str) and v.startswith("missing"))]
                why = answer.get("error") or (("missing: " + ", ".join(missing)) if missing else "No answer.")
                lines.append(f"{what}: NOT working. {why}")
        return lines

    # ---- the whole thing ----------------------------------------------------------------------------------
    def model_folders(self):
        """Make the empty folders the models and FFmpeg go in, where they are missing. Nothing that is there is touched.
        True if they are all there afterwards."""
        try:
            for folder in MODEL_FOLDERS + OTHER_FOLDERS:
                (self.root / folder).mkdir(parents=True, exist_ok=True)
        except OSError as error:
            self.say(f"The models folder could not be made ({error}). Make it by hand: INSTALL.md, Part 3.")
            return False
        return True

    def main(self):
        self.say("")
        self.say(f"===== {time.strftime('%Y-%m-%d %H:%M:%S')} PostHawk: install the AI Python =====")
        gpu, cards = self.gpu()
        self.say("NVIDIA graphics card: " + (", ".join(cards) if cards else
                                             "none found, so the processor build is used (much slower for the brain)"))
        wanted = self.wanted(gpu)
        if self.env().exists():
            version = self.env_version()
            if version is None or not self.env_python().is_file():
                self.say(f"There is a folder named {FOLDER}, but it is not a working Python environment (no "
                         "pyvenv.cfg or no python program in it). Nothing was changed. Rename or remove that "
                         "folder yourself, then run this again.")
                return 1
            if version != WANT:
                self.say(f"Your {FOLDER} is built on Python {version[0]}.{version[1]}, not 3.12, so the tested "
                         "packages may not fit it. Nothing was changed. To get a fresh one, rename the folder "
                         f"(for example to {FOLDER}.old) and run this again.")
                return 1
            have = self.installed()
            if have is None:
                self.say(f"Your {FOLDER} did not answer when asked which packages it has. Nothing was changed.")
                return 1
            todo = [p for p in wanted if norm(p[0]) not in have]
            self.say(f"You already have an {FOLDER} (Python 3.12). It is kept as it is: only missing packages are "
                     "added, and none that are there are changed.")
            for name, version_, what, _ in wanted:
                there = have.get(norm(name))
                self.say(f"  {name}: {'has ' + there if there else 'MISSING'} ({what})")
            if todo and not self.agree(f"Install the {len(todo)} missing package(s) now (they come from pypi.org"
                                       + (" and abetlen.github.io" if any(p[0] == 'llama-cpp-python' for p in todo)
                                          else "") + ")?"):
                self.say("Nothing was installed.")
                return 0
            if todo and not self.install(todo, gpu):
                return 1
            if not todo:
                self.say("Nothing is missing.")
        else:
            self.say(f"There is no {FOLDER} yet. This makes one and installs these packages, at the versions tested "
                     "with PostHawk:")
            for name, version_, what, _ in wanted:
                self.say(f"  {name} {version_}: {what}")
            self.say(f"Download: {DOWNLOAD_ABOUT[gpu]}, from pypi.org and abetlen.github.io (llama-cpp-python's own "
                     "download page). Some packages bring others with them; docs/ASSEMBLY_GUIDE.md lists their "
                     "licenses.")
            if not self.agree("Go ahead?"):
                self.say("Nothing was installed.")
                return 0
            python = self.get_python()
            if not python:
                return 1
            self.say(f"Making the {FOLDER} folder...")
            code, text = self.run([python, "-m", "venv", str(self.env())], timeout=600)
            if code != 0 or not self.env_python().is_file():
                self.say(f"The {FOLDER} could not be made. {text.strip()[-300:]}")
                return 1
            self.pip(["--upgrade", "pip"], "Updating pip (the package installer) in it...")
            if not self.install(wanted, gpu):
                self.say(f"The {FOLDER} folder was made but is not complete. Run this again: it carries on with "
                         "what is missing.")
                return 1
        self.say("")
        self.say("Checking each AI plugin's helper (this can take a minute)...")
        for line in self.checks():
            self.say("  " + line)
        self.say("")
        made = self.model_folders()
        self.say("Next:")
        self.say("  - The models are not part of this: docs/ASSEMBLY_GUIDE.md says where to get each one and "
                 "where it goes (models, models\\kokoro, models\\vision, models\\whisper\\small.en)."
                 + (" Those folders have been made for you, empty." if made else ""))
        if made:
            self.say("  - For the Studio, FFmpeg is unzipped into the ffmpeg folder (made for you too, empty): "
                     "INSTALL.md, Part 5.")
        self.say("  - If you use the funnel's outer wall: open PostHawk, Internet page, press Build the outer wall "
                 "(with the show off), so it covers this AI Python.")
        return 0


def main(argv):
    return Installer(yes="--yes" in argv).main()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
