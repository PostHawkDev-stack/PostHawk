"""The funnel's outer wall: Windows' own firewall keeps every program PostHawk starts off the internet.

The funnel (funnel.py) is the one door to the internet, inside PostHawk's main program. The outer wall has
Windows itself enforce the rest: every OTHER program PostHawk starts gets a rule in Windows Defender Firewall
that blocks its outgoing connections to everything except this computer itself (so PostHawk's parts can still
talk to each other). Those programs are:
- the AI Python, which runs the helper programs (the brain, the Kokoro voice, hearing, vision and the Studio's
  helpers). Windows' firewall tells programs apart by their program file, and an environment like ai_python
  only borrows the program file of a Python installed elsewhere, shared with every other program that uses
  that Python. So PostHawk keeps its own copy of that program file (python.exe and the few files beside it,
  about 7 MB) in the outer_wall folder, blocks the copy and starts its helpers with it (helper.launch_command).
  Other Python programs, and pip, are not affected. A Python inside the PostHawk folder is blocked as it is.
- FFmpeg, which the Studio's helpers start for going live and for screen layers.
Plugins name these programs in the settings "ai_python" and "ffmpeg" (or "ffmpeg_" something, like the Studio's
"ffmpeg_nvenc"), switched on or not, so the wall finds them.

The funnel opens only while the wall is up (her decision, step 34). "Up" means: this is Windows; PostHawk's
copies are made and current; each program has its rule (switched on, outgoing, block); Windows' firewall is
on for the network the computer is on; no helper is still running on an unblocked program; and the wall test
passed: PostHawk's copy of the AI Python tried to reach a test address that leads nowhere (192.0.2.1, kept for
examples and never used on the internet) and Windows refused at once.

Checking needs no permission. Building or taking down the wall changes Windows' settings, so it asks Windows'
permission (the usual yes/no prompt) and runs tools/outer_wall.py, which only ever adds "block" rules named
"PostHawk outer wall: ..." or removes rules with that name.

Honest limits (docs/NETWORK_FUNNEL.md): the main program itself is limited by the funnel, not by Windows,
because a firewall rule cannot tell approved sites apart by name; programs that belong to Windows or a driver
(PowerShell for the Windows voice, nvidia-smi for the graphics card list) are shared with the rest of the
computer and are not blocked; and Windows looks up internet addresses in a service of its own, so a blocked
program may still learn an address, though it cannot connect to it.
"""
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import helper
from .screencap import find_ffmpeg

PREFIX = "PostHawk outer wall: "        # every rule PostHawk makes, and the only ones it ever removes
FOLDER = "outer_wall"                   # PostHawk's own copies, inside the PostHawk folder
KEYS = ("ai_python", "ffmpeg")          # the plugin settings that name a program PostHawk starts (and ffmpeg_...)
NO_WINDOW = 0x08000000                  # Windows: no black console window
OUT, BLOCK = 2, 0                       # Windows' numbers for an outgoing rule and for "block"
REFUSED = 10013                         # Windows: "...access a socket in a way forbidden by its access permissions"
FRESH_FOR = 120.0                       # a check this recent is good enough for opening the funnel
LIGHT_EVERY = 10.0                      # while the funnel is open: quick look (programs, copies, helpers)
FULL_EVERY = 300.0                      # ... and a full check (rules, wall test)
PROFILE_NAMES = {1: "work (domain)", 2: "private", 4: "public"}

NEEDS_WINDOWS = ("The outer wall needs Windows: it is made of rules in Windows' own firewall. On this computer the "
                 "funnel stays closed.")
COPY_NOTE = ("PostHawk's own copy of the Python program from {source}.\n"
             "Windows' firewall blocks this copy from the internet (the funnel's outer wall), and PostHawk starts its "
             "AI helpers with it.\nMade by PostHawk. If you delete it, the wall is down until you press Build the "
             "outer wall again. docs/NETWORK_FUNNEL.md explains.\n")

# Run by PostHawk's copy of the AI Python, with no guard and none of its packages: Windows must refuse at once.
TEST_CODE = (
    "import json, socket, time\n"
    "t = time.monotonic()\n"
    "s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)\n"
    "s.settimeout(4)\n"
    "try:\n"
    "    s.connect(('192.0.2.1', 9))\n"
    "    r = {'result': 'connected', 'error': ''}\n"
    "except OSError as e:\n"
    "    w = getattr(e, 'winerror', None)\n"
    "    r = {'result': 'refused' if w == 10013 else 'other', 'error': type(e).__name__ + ': ' + str(e)}\n"
    "finally:\n"
    "    s.close()\n"
    "r['seconds'] = round(time.monotonic() - t, 2)\n"
    "print(json.dumps(r))\n")
SMOKE_CODE = ("import ctypes, json, socket, ssl, sys\n"
              "print(json.dumps({'ok': True, 'version': sys.version.split()[0], 'prefix': sys.prefix}))\n")
# Asks Windows' firewall (no permission needed) for PostHawk's rules and whether it is on. Single quotes only, and
# the answer comes back as base64 so no letter can be garbled on the way.
LIST_RULES = (
    "$ErrorActionPreference = 'Stop'; $fw = New-Object -ComObject HNetCfg.FwPolicy2; "
    "$cur = [int]$fw.CurrentProfileTypes; $profiles = @(); foreach ($p in 1, 2, 4) { if ($cur -band $p) { "
    "$profiles += [pscustomobject]@{ type = $p; on = [bool]$fw.FirewallEnabled($p) } } }; "
    "$rules = @(); foreach ($r in $fw.Rules) { if ($r.Name -like 'PostHawk outer wall: *') { "
    "$rules += [pscustomobject]@{ name = [string]$r.Name; program = [string]$r.ApplicationName; "
    "enabled = [bool]$r.Enabled; direction = [int]$r.Direction; action = [int]$r.Action; "
    "profiles = [int]$r.Profiles } } }; "
    "$json = [pscustomobject]@{ current = $cur; profiles = $profiles; rules = $rules } | ConvertTo-Json -Depth 4 "
    "-Compress; [Console]::Out.WriteLine([Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($json)))")


class WallError(Exception):
    """A step of checking or building the wall that did not work, in plain words."""


def _norm(path):
    return os.path.normcase(os.path.normpath(os.path.expandvars(str(path or "")))) if path else ""


def _which(programs):
    return {(p["kind"], _norm(p["program"])) for p in programs}


def inside(path, root):
    """True if `path` is in the PostHawk folder `root`."""
    p, r = _norm(Path(path).absolute()), _norm(Path(root).absolute())
    return p.startswith(r.rstrip("\\/") + os.sep)


# ---- PostHawk's own copy of a Python's program --------------------------------------------------------------
def copy_files(source_dir):
    """What PostHawk copies from a Python's folder: its program and the libraries it loads from its own folder
    (pythonXY.dll, python3.dll, vcruntime140*.dll). Everything else stays where it is (PYTHONHOME points there)."""
    source_dir = Path(source_dir)
    try:
        dlls = sorted(p.name for p in source_dir.iterdir()
                      if p.suffix.lower() == ".dll" and p.name.lower().startswith(("python", "vcruntime")))
    except OSError:
        dlls = []
    return ["python.exe"] + dlls


def copy_folder(source_exe, root):
    """Where PostHawk keeps its own copy of the Python whose program is source_exe: outer_wall/<its folder>-<tag>,
    the tag telling apart two Pythons whose folders have the same name."""
    source_dir = Path(source_exe).parent
    tag = hashlib.sha1(_norm(source_dir).encode("utf-8")).hexdigest()[:6]
    name = "".join(c for c in source_dir.name if c.isalnum() or c in "-_.") or "python"
    return Path(root) / FOLDER / f"{name}-{tag}"


def copy_state(source_exe, folder):
    """"ok", "missing" (not made yet) or "old" (the Python it came from was updated since)."""
    source_dir, folder = Path(source_exe).parent, Path(folder)
    for name in copy_files(source_dir):
        try:
            a, b = (source_dir / name).stat(), (folder / name).stat()
        except OSError:
            return "missing"
        if a.st_size != b.st_size or int(a.st_mtime) != int(b.st_mtime):
            return "old"
    return "ok"


def make_copy(source_exe, folder):
    """Copy (or bring up to date) the program files. Raises OSError, for example while a helper runs on the copy."""
    source_dir, folder = Path(source_exe).parent, Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for name in copy_files(source_dir):
        if not (source_dir / name).is_file():
            raise OSError(f"{source_dir / name} is missing")
        new = folder / (name + ".new")
        shutil.copy2(source_dir / name, new)
        os.replace(new, folder / name)
    (folder / "README.txt").write_text(COPY_NOTE.format(source=source_dir), encoding="utf-8")


def walled_copy(real_exe, root):
    """PostHawk's own copy of this Python's program, if it is made and current; else None (start the real one).
    A Python inside the PostHawk folder needs no copy: the wall blocks it as it is."""
    if inside(real_exe, root):
        return None
    folder = copy_folder(real_exe, root)
    return folder / "python.exe" if copy_state(real_exe, folder) == "ok" else None


# ---- asking Windows' permission ---------------------------------------------------------------------------
def elevate_program(program, args, cwd, timeout=180.0):
    """Run a program with Windows' permission (the yes/no prompt) and wait for it to finish.
    Returns (its exit code, "") or (None, why not, in plain words)."""
    if os.name != "nt":
        return None, "Windows' permission can only be asked on Windows."
    import ctypes
    from ctypes import wintypes

    class ShellExecuteInfo(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG), ("hwnd", wintypes.HWND),
                    ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                    ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                    ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                    ("dwHotKey", wintypes.DWORD), ("hIconOrMonitor", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(ShellExecuteInfo)]
    shell32.ShellExecuteExW.restype = wintypes.BOOL
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    info = ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040 | 0x00000100            # keep the process handle; finish starting before returning
    info.lpVerb = "runas"                           # "run as administrator": Windows shows its yes/no prompt
    info.lpFile = str(program)
    info.lpParameters = subprocess.list2cmdline([str(a) for a in args])
    info.lpDirectory = str(cwd)
    info.nShow = 0
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        error = ctypes.get_last_error()
        if error == 1223:                           # ERROR_CANCELLED: No was chosen
            return None, "Windows' permission was not given (No was chosen), so nothing was changed."
        return None, f"Windows could not start the change ({ctypes.FormatError(error).strip()})."
    if not info.hProcess:
        return None, "Windows started the change but gave no way to wait for it."
    try:
        if kernel32.WaitForSingleObject(info.hProcess, int(timeout * 1000)) != 0:
            return None, f"The change did not finish within {int(timeout)} seconds."
        code = wintypes.DWORD()
        kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
        return int(code.value), ""
    finally:
        kernel32.CloseHandle(info.hProcess)


def run_program(command, timeout, env=None):
    """Run a program, return (exit code, output, errors) as text. Raises WallError if it cannot run."""
    try:
        r = subprocess.run([str(c) for c in command], capture_output=True, timeout=timeout, env=env,
                           stdin=subprocess.DEVNULL, creationflags=NO_WINDOW if os.name == "nt" else 0)
    except subprocess.TimeoutExpired:
        raise WallError(f"{Path(str(command[0])).name} did not answer within {int(timeout)} seconds")
    except OSError as e:
        raise WallError(f"{Path(str(command[0])).name} could not be started ({e})")
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


def _first_line(text):
    return next((line.strip() for line in str(text).splitlines() if line.strip()), "")


class OuterWall:
    """The outer wall of one PostHawk: what it blocks, whether it is up, building it and taking it down.

    The Internet page shows `status` and calls check(), build() and take_down() on a background thread (each
    can take a few seconds). The funnel asks ready() before it opens. While the funnel is open, a watch thread
    looks every few seconds and closes the funnel if the wall goes down."""

    def __init__(self, root, logs, plugins, funnel, log, bus=None, windows=None, run=None, elevate=None,
                 helpers=None, clock=time.time):
        self.root, self.logs = Path(root), Path(logs)
        self.plugins, self.funnel, self.log, self.bus = plugins, funnel, log, bus
        self.windows = os.name == "nt" if windows is None else bool(windows)
        self.run = run or run_program
        self.elevate = elevate or elevate_program
        self.helpers = helpers or (lambda: list(helper.RUNNING))
        self.clock = clock
        self.status = None                  # the last check: see check()
        self.busy = ""                      # what it is doing now, in words ("" when idle)
        self._was_up = None
        self._check_lock = threading.Lock()
        self._job_lock = threading.Lock()
        self._quit = threading.Event()
        self._thread = None

    # ---- what the wall blocks --------------------------------------------------------------------------------
    def programs(self):
        """Every program the wall must block, one entry each, in the order the plugins name them:
        {kind, label, rule, program (the file Windows blocks), source (where it came from), home (PYTHONHOME),
         copy (PostHawk's own copy?), outside (outside the PostHawk folder?), used_by (plugin names), state}."""
        found = {}
        infos = getattr(self.plugins, "infos", {}) or {}
        for pid in sorted(infos):
            info = infos[pid]
            if getattr(info, "problem", ""):
                continue
            keys = [f["key"] for f in info.fields if f["key"] in KEYS or f["key"].startswith("ffmpeg")]
            for key in keys:
                value = self.plugins.setting(pid, key)
                item = self._program(key, value) if value is not None else None
                if item is None:
                    continue
                item = found.setdefault(_norm(item["program"]), item)
                if info.name not in item["used_by"]:
                    item["used_by"].append(info.name)
        items = list(found.values())
        for kind, word in (("ai_python", "AI Python"), ("ffmpeg", "FFmpeg")):
            same = [i for i in items if i["kind"] == kind]
            for n, item in enumerate(same, 1):
                item["label"] = word if len(same) == 1 else f"{word} ({item['tag']})"
                if kind == "ai_python":
                    item["rule"] = f"{PREFIX}{word} ({item['tag']})"
                else:
                    item["rule"] = PREFIX + word + (f" {n}" if n > 1 else "")
        return items

    def _program(self, key, value):
        if key == "ai_python":
            try:
                python = helper.find_python(value, self.root)
            except helper.HelperError:
                return None                 # no AI Python there: nothing that could run, nothing to block
            real, _ = helper.real_python(python, self.windows)
            real = Path(real).absolute()
            if inside(real, self.root):
                program, copy, tag = real, False, real.parent.name
            else:
                folder = copy_folder(real, self.root)
                program, copy, tag = folder / "python.exe", True, folder.name
            return {"kind": "ai_python", "program": str(program), "source": str(real), "home": str(real.parent),
                    "copy": copy, "outside": not inside(program, self.root), "tag": tag, "used_by": [],
                    "label": "", "rule": "", "state": ""}
        found = find_ffmpeg(value, self.root) if str(value).strip() else ""
        if not found:
            return None
        path = Path(found).absolute()
        return {"kind": "ffmpeg", "program": str(path), "source": str(path), "home": "", "copy": False,
                "outside": not inside(path, self.root), "tag": path.parent.name, "used_by": [], "label": "",
                "rule": "", "state": ""}

    # ---- is it up? -------------------------------------------------------------------------------------------
    def ready(self):
        """For the funnel: (up?, why not). Uses the last check if it is recent and nothing changed since."""
        st = self.status
        if st is None or not st["up"] or self.clock() - st["checked"] > FRESH_FOR or self._changed(st):
            st = self.check()
        return st["up"], st["why"]

    def check(self):
        """Look at everything (and run the wall test). Returns the status, also kept in self.status:
        {up, why (the first problem), problems, programs, test (the wall test's words), checked, note}."""
        with self._check_lock:
            try:
                status = self._look()
            except Exception as e:          # a mistake here must never count as "up"
                status = self._status([f"The outer wall could not be checked ({type(e).__name__}: {e})."], [])
            self.status = status
        self._changed_state(status)
        self._publish()
        return status

    def _status(self, problems, programs, test=""):
        return {"up": not problems, "why": problems[0] if problems else "", "problems": list(problems),
                "programs": programs, "test": test, "checked": self.clock(), "note": "", "windows": self.windows}

    def _look(self):
        if not self.windows:
            return self._status([NEEDS_WINDOWS], [])
        progs = self.programs()
        if not progs:
            return self._status([], [], "PostHawk starts no outside programs yet, so Windows has nothing to block.")
        problems = []
        for p in progs:
            if p["copy"]:
                state = copy_state(p["source"], Path(p["program"]).parent)
                if state == "missing":
                    p["state"] = "PostHawk's copy is not made yet"
                    problems.append(f"PostHawk's own copy of the {p['label']} is not made yet. Press Build the outer "
                                    "wall.")
                elif state == "old":
                    p["state"] = "PostHawk's copy is out of date"
                    problems.append(f"PostHawk's own copy of the {p['label']} is out of date (that Python was updated "
                                    "since). End the show if it is on, then press Build the outer wall.")
        try:
            listing = self.firewall()
        except WallError as e:
            listing = None
            problems.append(f"Windows' firewall could not be asked about its rules: {e}.")
        if listing is not None:
            off = [PROFILE_NAMES.get(p["type"], "current") for p in listing["profiles"] if not p["on"]]
            if off:
                problems.append(f"Windows' firewall is switched off for the {' and '.join(off)} network this computer "
                                "is on, so its rules do nothing. Switch it on in Windows Security, Firewall & "
                                "network protection.")
            current = listing["current"]
            for p in progs:
                mine = [r for r in listing["rules"] if _norm(r["program"]) == _norm(p["program"])]
                good = [r for r in mine if r["enabled"] and r["direction"] == OUT and r["action"] == BLOCK
                        and (r["profiles"] & current) == current]
                if good:
                    p["state"] = p["state"] or "blocked by Windows"
                elif mine:
                    p["state"] = p["state"] or "its rule is switched off or was changed"
                    problems.append(f"The rule for the {p['label']} in Windows' firewall is switched off or was "
                                    "changed. Press Build the outer wall to make it again.")
                else:
                    p["state"] = p["state"] or "no rule yet"
                    problems.append(f"The {p['label']} has no rule in Windows' firewall yet. Press Build the outer "
                                    "wall.")
        late = self.unwalled_helpers(progs)
        if late:
            problems.append(f"These helpers started before the wall was built, on a Python Windows does not block: "
                            f"{', '.join(late)}. End the show and start it again.")
        test = ""
        if not problems:
            for p in progs:
                if p["kind"] == "ai_python":
                    ok, test = self.wall_test(p)
                    if not ok:
                        p["state"] = "the wall test failed"
                        problems.append(test)
                        break
        return self._status(problems, progs, test)

    def unwalled_helpers(self, progs):
        """The helpers running now on a program the wall does not block (started before it was built)."""
        walled = {_norm(p["program"]) for p in progs if p["kind"] == "ai_python"}
        late = set()
        for h in self.helpers():
            try:
                if h.alive and h.command and _norm(h.command[0]) not in walled:
                    late.add(h.name)
            except Exception:
                continue
        return sorted(late)

    def firewall(self):
        """PostHawk's rules in Windows' firewall, and whether it is on for the network the computer is on now:
        {current, profiles: [{type, on}], rules: [{name, program, enabled, direction, action, profiles}]}."""
        code, out, err = self.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", LIST_RULES], 60)
        if code != 0:
            raise WallError(_first_line(err) or f"PowerShell stopped with code {code}")
        try:
            data = json.loads(base64.b64decode(out.strip().splitlines()[-1]).decode("utf-8"))
        except (ValueError, IndexError) as e:
            raise WallError(f"its answer could not be read ({e})")

        def listed(value):
            return [value] if isinstance(value, dict) else list(value or [])

        def number(value, empty):
            return empty if value is None else int(value)
        return {"current": number(data.get("current"), 0),
                "profiles": [{"type": number(p.get("type"), 0), "on": bool(p.get("on"))}
                             for p in listed(data.get("profiles"))],
                "rules": [{"name": str(r.get("name") or ""), "program": str(r.get("program") or ""),
                           "enabled": bool(r.get("enabled")), "direction": number(r.get("direction"), -1),
                           "action": number(r.get("action"), -1), "profiles": number(r.get("profiles"), 0)}
                          for r in listed(data.get("rules"))]}

    def wall_test(self, p):
        """PostHawk's copy of the AI Python, with no guard, tries a test address that leads nowhere.
        Passed only if Windows refuses it at once. Returns (passed?, words)."""
        env = self._python_env(p)
        try:
            code, out, err = self.run([p["program"], "-S", "-c", TEST_CODE], 20, env=env)
            answer = json.loads((out.strip().splitlines() or ["{}"])[-1])
        except (WallError, ValueError) as e:
            return False, f"The wall test could not run the {p['label']} ({e})."
        if code != 0 or not isinstance(answer, dict) or "result" not in answer:
            return False, f"The wall test could not run the {p['label']} ({_first_line(err) or f'code {code}'})."
        result, error = answer.get("result"), str(answer.get("error") or "")
        if result == "refused":
            return True, (f"Wall test passed: Windows refused the {p['label']}'s test connection at once "
                          f"({answer.get('seconds', 0)} s).")
        if result == "connected":
            how = "got through"
        elif "timed out" in error.lower():
            how = "was not refused: it timed out"
        else:
            how = f"was not refused by Windows ({error or 'no answer'})"
        return False, (f"Wall test FAILED: the {p['label']}'s test connection {how}. If another security program "
                       "runs this computer's firewall, Windows' own rules may not apply.")

    def _python_env(self, p):
        env = dict(os.environ, PYTHONHOME=p["home"], PYTHONIOENCODING="utf-8")
        for name in ("PYTHONPATH", "PYTHONSTARTUP", "POSTHAWK_AI_SITE"):
            env.pop(name, None)
        return env

    def _changed(self, st):
        """True if something the last check relied on has changed: the programs, a copy, a late helper."""
        if not self.windows:
            return False
        now = self.programs()
        if _which(now) != _which(st["programs"]):
            return True
        if any(p["copy"] and copy_state(p["source"], Path(p["program"]).parent) != "ok" for p in now):
            return True
        return bool(self.unwalled_helpers(now))

    # ---- building and taking down ------------------------------------------------------------------------------
    def build(self):
        """Make PostHawk's own copies, then ask Windows' permission and add the rules. Returns the new status;
        its "note" says what happened."""
        if not self._job_lock.acquire(blocking=False):
            return self._noted("The outer wall is already being changed. Wait for that to finish.")
        try:
            self._set_busy("Building the outer wall: making PostHawk's own copies...")
            if not self.windows:
                return self._noted(NEEDS_WINDOWS)
            progs = self.programs()
            if not progs:
                return self._noted("PostHawk starts no outside programs yet, so there is nothing to block.")
            for p in progs:
                if p["copy"]:
                    try:
                        make_copy(p["source"], Path(p["program"]).parent)
                        self._smoke(p)
                    except (OSError, WallError) as e:
                        words = (f"PostHawk could not make its own copy of the {p['label']} ({e}). If the show is on, "
                                 "end it and try again.")
                        self.log.write(words, "bad")
                        return self._noted(words)
            self._set_busy("Building the outer wall: waiting for Windows' permission...")
            plan = {"remove": self._our_rules(), "add": [{"name": p["rule"], "program": p["program"]} for p in progs]}
            ok, words = self._apply(plan)
            if ok:
                self._remember([p["rule"] for p in progs])
                blocked = ", ".join(f"{p['label']} ({p['program']})" for p in progs)
                self.funnel.note(f"The outer wall was built: Windows' firewall now blocks {blocked}.")
                words = "Built. Windows' firewall now blocks " + " and ".join(p["label"] for p in progs) + "."
            else:
                self.log.write(words, "bad")
            return self._noted(words)
        finally:
            self._set_busy("")
            self._job_lock.release()

    def take_down(self):
        """Close the funnel, then ask Windows' permission and remove PostHawk's rules. Returns the new status."""
        if not self._job_lock.acquire(blocking=False):
            return self._noted("The outer wall is already being changed. Wait for that to finish.")
        try:
            self._set_busy("Taking the outer wall down: waiting for Windows' permission...")
            self.funnel.set_open(False, "you took the outer wall down")
            if not self.windows:
                return self._noted(NEEDS_WINDOWS)
            names = self._our_rules()
            if not names:
                return self._noted("There is no outer wall to take down.")
            ok, words = self._apply({"remove": names, "add": []})
            if ok:
                self._remember([])
                self.funnel.note("The outer wall was taken down: Windows no longer blocks PostHawk's programs. The "
                                 "funnel stays closed until it is built again.")
                words = "Taken down. The funnel stays closed until you build the wall again."
            else:
                self.log.write(words, "bad")
            return self._noted(words)
        finally:
            self._set_busy("")
            self._job_lock.release()

    def _smoke(self, p):
        """Start the fresh copy once: it must find the rest of its Python (PYTHONHOME) and its own libraries."""
        code, out, err = self.run([p["program"], "-S", "-c", SMOKE_CODE], 30, env=self._python_env(p))
        try:
            answer = json.loads((out.strip().splitlines() or ["{}"])[-1])
        except ValueError:
            answer = {}
        if code != 0 or not answer.get("ok"):
            raise WallError(f"the copy did not start: {_first_line(err) or f'code {code}'}")

    def _our_rules(self):
        """The names of PostHawk's rules now: as Windows lists them, plus what PostHawk remembers making."""
        names = set(self._remembered())
        try:
            names.update(r["name"] for r in self.firewall()["rules"] if r["name"].startswith(PREFIX))
        except WallError:
            pass
        return sorted(names)

    def _record_file(self):
        return self.root / FOLDER / "outer_wall.json"

    def _remembered(self):
        try:
            names = json.loads(self._record_file().read_text(encoding="utf-8")).get("rules", [])
        except (OSError, ValueError, AttributeError):
            return []
        return [str(n) for n in names if str(n).startswith(PREFIX)]

    def _remember(self, names):
        try:
            self._record_file().parent.mkdir(parents=True, exist_ok=True)
            self._record_file().write_text(json.dumps({"rules": names, "changed": time.strftime("%Y-%m-%d %H:%M:%S")},
                                                      indent=2), encoding="utf-8")
        except OSError:
            pass

    def _apply(self, plan):
        """Hand the plan to tools/outer_wall.py, run with Windows' permission. Returns (worked?, words)."""
        plan_file = self.logs / "outer_wall_plan.json"
        result_file = self.logs / "outer_wall_plan.result.json"
        try:
            self.logs.mkdir(parents=True, exist_ok=True)
            if result_file.exists():
                result_file.unlink()
            plan_file.write_text(json.dumps(plan, indent=2), encoding="utf-8")
        except OSError as e:
            return False, f"PostHawk could not write the plan for Windows' firewall ({e})."
        tool = self.root / "tools" / "outer_wall.py"
        code, words = self.elevate(sys.executable, [str(tool), "apply", str(plan_file)], self.root)
        if code is None:
            return False, words
        try:
            result = json.loads(result_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            result = {}
        if code != 0 or not result.get("ok"):
            problems = result.get("problems") or [f"the change ended with code {code}"]
            return False, ("Windows' firewall was not changed as planned: " + "; ".join(problems) +
                           ". Details are in logs/outer_wall.log.")
        return True, ""

    def _noted(self, words):
        """Check again, and give the status the words of what was just done."""
        status = self.check()
        status["note"] = words
        self._publish()
        return status

    # ---- watching while the funnel is open ------------------------------------------------------------------------
    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._watch, name="outer-wall", daemon=True)
            self._thread.start()

    def stop(self):
        """Stop watching. A check still under way finishes, but a stopped wall tells the window nothing more:
        its late words would cover those of the wall that took its place (or of a window being closed)."""
        self._quit.set()

    def _watch(self):
        self._safely(self.check)            # a first look, so the Internet page can say how things stand
        while not self._quit.wait(LIGHT_EVERY):
            self._safely(self.keep_watch)

    def keep_watch(self):
        """While the funnel is open: close it if the wall went down. Returns True if it closed it."""
        if not self.funnel.is_open or self._job_lock.locked():
            return False
        st = self.status
        if st is None or not st["up"] or self.clock() - st["checked"] > FULL_EVERY or self._changed(st):
            st = self.check()
        if st["up"]:
            return False
        self.funnel.set_open(False, f"the outer wall went down: {st['why']}")
        self.log.write(f"The funnel was closed because the outer wall went down: {st['why']}", "warn")
        return True

    def _safely(self, fn):
        try:
            fn()
        except Exception as e:
            try:
                self.log.write(f"The outer wall's watch had a problem ({type(e).__name__}: {e}).", "warn")
            except Exception:
                pass

    # ---- telling the window ---------------------------------------------------------------------------------------
    def _set_busy(self, words):
        self.busy = words
        self._publish()

    def _publish(self):
        if self.bus is not None and self.status is not None and not self._quit.is_set():
            self.bus.publish("ui.wall", dict(self.status, busy=self.busy))

    def _changed_state(self, status):
        if status["up"] == self._was_up:
            return
        first = self._was_up is None
        self._was_up = status["up"]
        if status["up"]:
            self.log.write("The outer wall is UP: Windows' firewall blocks every program PostHawk starts.", "good")
        elif not first:
            self.log.write(f"The outer wall is DOWN: {status['why']}", "warn")
