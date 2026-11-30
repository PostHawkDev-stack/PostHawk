"""The funnel's outer wall (posthawk/wall.py and tools/outer_wall.py): Windows' own firewall blocks every program
PostHawk starts, and the funnel opens only while that wall is up.

Windows' firewall is not here, so most of these checks use a stand-in (FakeWindows below) that answers the way
Windows does: PowerShell's list of PostHawk's rules, netsh adding and removing them (through the real
tools/outer_wall.py), and the wall test of PostHawk's copy of the AI Python. One check runs a real copy of this
Python, the way the helpers will run. On the PC, the Internet page's "Check the wall" runs the real wall test."""
import base64
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support.helpers import ROOT, Clock, FakeLog        # noqa: E402

sys.path.insert(0, str(ROOT / "tools"))
import outer_wall as tool                       # noqa: E402

from posthawk import wall                       # noqa: E402
from posthawk.bus import Bus                    # noqa: E402
from posthawk.funnel import Funnel              # noqa: E402
from posthawk.helper import launch_command      # noqa: E402

ALL = 0x7FFFFFFF                                # Windows' number for "every network type"


def write(path, data=b"x"):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def python_folder(where, version="312"):
    """A pretend installed Python: its program, the libraries beside it, and one library that is not copied."""
    where = Path(where)
    for name in ("python.exe", "pythonw.exe", f"python{version}.dll", "python3.dll", "vcruntime140.dll",
                 "vcruntime140_1.dll", "libffi-8.dll"):
        write(where / name, name.encode())
    (where / "Lib").mkdir(exist_ok=True)
    return where / "python.exe"


def layout():
    """A PostHawk folder whose ai_python is an environment of a Python installed outside it, and FFmpeg inside."""
    top = Path(tempfile.mkdtemp())
    root, base = top / "PostHawk", top / "Programs" / "Python312"
    python_folder(base)
    env = root / "ai_python"
    write(env / "Scripts" / "python.exe")
    (env / "Lib" / "site-packages").mkdir(parents=True)
    (env / "pyvenv.cfg").write_text(f"home = {base}\nversion = 3.12.1\n", encoding="utf-8")
    ffmpeg = write(root / "FFmpeg" / "bin" / "ffmpeg.exe")
    (root / "data").mkdir()
    (root / "logs").mkdir()
    return root, base, env, ffmpeg


class FakePlugins:
    """Stands in for the plugin manager: plugins that name an AI Python and an FFmpeg in their settings."""

    def __init__(self, plugins):
        """plugins: {plugin id: (its name, {setting: value})}"""
        self.infos = {pid: types.SimpleNamespace(name=name, problem="", fields=[{"key": k} for k in values])
                      for pid, (name, values) in plugins.items()}
        self.values = {pid: dict(values) for pid, (name, values) in plugins.items()}

    def setting(self, pid, key):
        return self.values.get(pid, {}).get(key)


def her_plugins(ffmpeg="FFmpeg"):
    return FakePlugins({"llama_brain": ("Local brain", {"ai_python": "ai_python"}),
                        "kokoro_voice": ("Kokoro voice", {"ai_python": "ai_python"}),
                        "studio": ("Studio", {"ai_python": "ai_python", "ffmpeg": ffmpeg}),
                        "screen_vision": ("Screen vision", {"ai_python": "ai_python", "ffmpeg": ffmpeg}),
                        "word_filter": ("Word filter", {})})


class FakeWindows:
    """Answers like Windows: PowerShell lists PostHawk's firewall rules, netsh changes them (through the real
    tools/outer_wall.py), and PostHawk's copy of the AI Python is refused at once once its rule is there."""

    def __init__(self):
        self.rules = []                 # {name, program, enabled, direction, action, profiles, remote}
        self.current = 2                # the private network type
        self.firewall_on = {1: True, 2: True, 4: True}
        self.answer = None              # the wall test: None = what the rules say; "timeout" | "connected" | "broken"
        self.powershell_fails = ""
        self.permission = True
        self.calls, self.elevated = [], []

    def blocked(self, program):
        return self.firewall_on[self.current] and any(
            wall._norm(r["program"]) == wall._norm(program) and r["enabled"] and r["action"] == wall.BLOCK and
            r["direction"] == wall.OUT for r in self.rules)

    def run(self, command, timeout, env=None):
        self.calls.append(list(command))
        if command[0] == "powershell":
            if self.powershell_fails:
                return 1, "", self.powershell_fails + "\r\n"
            data = {"current": self.current,
                    "profiles": [{"type": p, "on": self.firewall_on[p]} for p in (1, 2, 4) if self.current & p],
                    "rules": [{k: r[k] for k in ("name", "program", "enabled", "direction", "action", "profiles")}
                              for r in self.rules if r["name"].startswith(wall.PREFIX)]}
            return 0, base64.b64encode(json.dumps(data).encode("utf-8")).decode("ascii") + "\r\n", ""
        program, code = command[0], command[-1]
        assert env and env["PYTHONHOME"], "the copy must be told where the rest of its Python is"
        assert "POSTHAWK_AI_SITE" not in env and command[1] == "-S", "the wall test runs none of the AI packages"
        if not Path(program).is_file():
            raise wall.WallError(f"{Path(program).name} could not be started (not found)")
        if code == wall.SMOKE_CODE:
            return 0, json.dumps({"ok": True, "version": "3.12.1", "prefix": env["PYTHONHOME"]}), ""
        assert code == wall.TEST_CODE, command
        if self.answer == "broken":
            return 1, "", "Fatal Python error: failed to get the Python codec of the filesystem encoding\r\n"
        if self.answer is None and self.blocked(program):
            return 0, json.dumps({"result": "refused", "seconds": 0.01, "error": "PermissionError: [WinError 10013] "
                                  "An attempt was made to access a socket in a way forbidden by its access "
                                  "permissions"}), ""
        if self.answer == "connected":
            return 0, json.dumps({"result": "connected", "error": "", "seconds": 0.2}), ""
        return 0, json.dumps({"result": "other", "error": "TimeoutError: timed out", "seconds": 4.0}), ""

    def netsh(self, command):
        """What netsh does with the commands tools/outer_wall.py gives it."""
        assert command[:3] == ["netsh", "advfirewall", "firewall"], command
        words = dict(w.split("=", 1) for w in command[5:])
        if command[3] == "delete":
            before = len(self.rules)
            self.rules = [r for r in self.rules if r["name"] != words["name"]]
            gone = before - len(self.rules)
            return (0, f"Deleted {gone} rule(s). Ok.") if gone else (1, "No rules match the specified criteria.")
        self.rules.append({"name": words["name"], "program": words["program"], "enabled": words["enable"] == "yes",
                           "direction": wall.OUT if words["dir"] == "out" else 1,
                           "action": wall.BLOCK if words["action"] == "block" else 1,
                           "profiles": ALL if words["profile"] == "any" else 0, "remote": words["remoteip"]})
        return 0, "Ok."

    def elevate(self, program, args, cwd):
        self.elevated.append([program] + list(args))
        if not self.permission:
            return None, "Windows' permission was not given (No was chosen), so nothing was changed."
        assert Path(args[0]) == Path(cwd) / "tools" / "outer_wall.py" and args[1] == "apply", args
        return tool.apply(args[2], run=self.netsh), ""


class Helper:
    """Stands in for a running helper program (helper.HelperProcess)."""

    def __init__(self, name, program):
        self.name, self.command, self.alive = name, [str(program), "-S"], True


def make_wall(root, windows, plugins=None, helpers=None, clock=None):
    log = FakeLog()
    funnel = Funnel(root / "data", root / "logs", Bus())
    w = wall.OuterWall(root, root / "logs", plugins or her_plugins(), funnel, log, windows=True, run=windows.run,
                       elevate=windows.elevate, helpers=lambda: list(helpers or []), clock=clock or Clock())
    funnel.gate = w.ready
    return w, funnel, log


# ---- PostHawk's own copy of the AI Python ---------------------------------------------------------------------
class TheCopy(unittest.TestCase):
    def test_what_is_copied_and_where(self):
        top = Path(tempfile.mkdtemp())
        exe = python_folder(top / "Python312")
        self.assertEqual(wall.copy_files(exe.parent), ["python.exe", "python3.dll", "python312.dll",
                                                       "vcruntime140.dll", "vcruntime140_1.dll"])
        root = top / "PostHawk"
        folder = wall.copy_folder(exe, root)
        self.assertEqual(folder.parent, root / "outer_wall")
        self.assertTrue(folder.name.startswith("Python312-"), folder.name)
        self.assertEqual(folder, wall.copy_folder(exe, root), "the same Python always gets the same folder")
        other = python_folder(top / "elsewhere" / "Python312")
        self.assertNotEqual(wall.copy_folder(other, root), folder, "two Pythons whose folders share a name")

    def test_made_current_and_out_of_date(self):
        top = Path(tempfile.mkdtemp())
        exe = python_folder(top / "Python312")
        folder = wall.copy_folder(exe, top / "PostHawk")
        self.assertEqual(wall.copy_state(exe, folder), "missing")
        self.assertIsNone(wall.walled_copy(exe, top / "PostHawk"))
        wall.make_copy(exe, folder)
        self.assertEqual(wall.copy_state(exe, folder), "ok")
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["README.txt", "python.exe", "python3.dll",
                                                                     "python312.dll", "vcruntime140.dll",
                                                                     "vcruntime140_1.dll"])
        self.assertIn(str(exe.parent), (folder / "README.txt").read_text(encoding="utf-8"))
        self.assertEqual(wall.walled_copy(exe, top / "PostHawk"), folder / "python.exe")
        write(exe.parent / "python312.dll", b"an updated Python")
        self.assertEqual(wall.copy_state(exe, folder), "old")
        self.assertIsNone(wall.walled_copy(exe, top / "PostHawk"), "an old copy is not used")
        wall.make_copy(exe, folder)
        self.assertEqual(wall.copy_state(exe, folder), "ok")
        self.assertEqual((folder / "python312.dll").read_bytes(), b"an updated Python")

    def test_helpers_start_on_the_copy_once_it_is_made(self):
        root, base, env, _ = layout()
        python = env / "Scripts" / "python.exe"
        self.assertEqual(launch_command(python, windows=True, root=root),
                         ([str(base / "python.exe"), "-S"], {"POSTHAWK_AI_SITE": str(env / "Lib" / "site-packages")}),
                         "before the wall: the real Python, as before")
        folder = wall.copy_folder(base / "python.exe", root)
        wall.make_copy(base / "python.exe", folder)
        self.assertEqual(launch_command(python, windows=True, root=root),
                         ([str(folder / "python.exe"), "-S"], {"POSTHAWK_AI_SITE": str(env / "Lib" / "site-packages"),
                                                               "PYTHONHOME": str(base)}))
        self.assertEqual(launch_command(python, windows=False, root=root)[0], [str(python), "-s"],
                         "elsewhere than Windows there is no wall")
        write(base / "python312.dll", b"updated")
        self.assertEqual(launch_command(python, windows=True, root=root)[0], [str(base / "python.exe"), "-S"],
                         "a copy that is out of date is not used (the wall then says it is down)")

    def test_a_python_that_is_not_an_environment(self):
        top = Path(tempfile.mkdtemp())
        root = top / "PostHawk"
        alone = python_folder(top / "MyPython")
        folder = wall.copy_folder(alone, root)
        wall.make_copy(alone, folder)
        self.assertEqual(launch_command(alone, windows=True, root=root),
                         ([str(folder / "python.exe"), "-S"], {"POSTHAWK_AI_SITE": str(alone.parent / "Lib" /
                                                                                       "site-packages"),
                                                               "PYTHONHOME": str(alone.parent)}))
        own = python_folder(root / "ai_python")
        self.assertIsNone(wall.walled_copy(own, root), "a Python inside the PostHawk folder is blocked as it is")
        self.assertEqual(launch_command(own, windows=True, root=root), ([str(own), "-s"], {}))


class ARealCopy(unittest.TestCase):
    def test_a_copy_of_this_python_runs_with_pythonhome(self):
        """The way the helpers run once the wall is built: a copy of the Python program, told where the rest of
        its Python is. On Windows this copies python.exe and its libraries exactly as the wall does."""
        folder = Path(tempfile.mkdtemp())
        try:
            if os.name == "nt":
                source = Path(getattr(sys, "_base_executable", "") or sys.executable)
                wall.make_copy(source, folder)
                copy, home = folder / "python.exe", source.parent
            else:
                copy, home = folder / "python", Path(sys.base_prefix)
                shutil.copy2(os.path.realpath(sys.executable), copy)
        except OSError as e:
            self.skipTest(f"this Python cannot be copied ({e})")
        env = dict(os.environ, PYTHONHOME=str(home))
        env.pop("PYTHONPATH", None)
        code = ("import ctypes, json, socket, ssl, sys\n"
                "print(json.dumps({'version': sys.version.split()[0], 'executable': sys.executable,"
                " 'base': getattr(sys, '_base_executable', sys.executable)}))\n")
        r = subprocess.run([str(copy), "-S", "-c", code], capture_output=True, timeout=60, env=env,
                           creationflags=wall.NO_WINDOW if os.name == "nt" else 0)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        answer = json.loads(r.stdout.decode("utf-8").strip().splitlines()[-1])
        self.assertEqual(answer["version"], sys.version.split()[0])
        self.assertEqual(wall._norm(answer["executable"]), wall._norm(copy))
        self.assertEqual(wall._norm(answer["base"]), wall._norm(copy),
                         "programs a helper starts with Python's multiprocessing run on the copy too")


# ---- what the wall blocks ---------------------------------------------------------------------------------------
class WhatItBlocks(unittest.TestCase):
    def test_her_setup_one_ai_python_and_one_ffmpeg(self):
        root, base, env, ffmpeg = layout()
        w, _, _ = make_wall(root, FakeWindows())
        ai, ff = w.programs()
        folder = wall.copy_folder(base / "python.exe", root)
        self.assertEqual((ai["kind"], ai["label"], ai["program"], ai["home"], ai["copy"], ai["outside"]),
                         ("ai_python", "AI Python", str(folder / "python.exe"), str(base), True, False))
        self.assertEqual(ai["used_by"], ["Kokoro voice", "Local brain", "Screen vision", "Studio"])
        self.assertEqual(ai["rule"], f"PostHawk outer wall: AI Python ({folder.name})")
        self.assertEqual((ff["kind"], ff["label"], ff["program"], ff["outside"], ff["rule"]),
                         ("ffmpeg", "FFmpeg", str(ffmpeg), False, "PostHawk outer wall: FFmpeg"))
        self.assertEqual(ff["used_by"], ["Screen vision", "Studio"])
        older = write(root / "FFmpeg" / "ffmpeg-7.1" / "bin" / "ffmpeg.exe")
        w.plugins.values["studio"]["ffmpeg_nvenc"] = str(older)       # the Studio's FFmpeg only for NVENC
        w.plugins.infos["studio"].fields.append({"key": "ffmpeg_nvenc"})
        self.assertEqual([p["program"] for p in w.programs()], [ai["program"], str(ffmpeg), str(older)])
        self.assertEqual(w.programs()[2]["rule"], "PostHawk outer wall: FFmpeg 2")
        w.plugins.values["studio"]["ffmpeg_nvenc"] = ""                # empty: nothing more to block
        self.assertEqual(len(w.programs()), 2)

    def test_ffmpeg_outside_the_folder_and_plugins_it_skips(self):
        root, _, _, _ = layout()
        outside = write(root.parent / "tools" / "ffmpeg.exe")
        plugins = FakePlugins({"studio": ("Studio", {"ai_python": "ai_python", "ffmpeg": str(outside)}),
                               "odd": ("Odd plugin", {"ai_python": "no_such_folder"}),
                               "broken": ("Broken", {"ai_python": "ai_python"})})
        plugins.infos["broken"].problem = "its plugin.json cannot be read"
        w, _, _ = make_wall(root, FakeWindows(), plugins)
        ai, ff = w.programs()
        self.assertEqual(ai["used_by"], ["Studio"], "a missing AI Python and a broken plugin add nothing")
        self.assertTrue(ff["outside"])

    def test_nothing_to_block(self):
        root, _, _, _ = layout()
        windows = FakeWindows()
        w, funnel, _ = make_wall(root, windows, FakePlugins({"word_filter": ("Word filter", {})}))
        st = w.check()
        self.assertTrue(st["up"])
        self.assertIn("nothing to block", st["test"])
        self.assertTrue(funnel.set_open(True))


# ---- up or down, and the funnel ---------------------------------------------------------------------------------
class UpAndDown(unittest.TestCase):
    def built(self, helpers=None):
        root, base, env, ffmpeg = layout()
        self.windows = FakeWindows()
        self.clock = Clock()
        self.helpers = list(helpers or [])
        w, funnel, log = make_wall(root, self.windows, helpers=self.helpers, clock=self.clock)
        self.root, self.base = root, base
        st = w.build()
        self.assertTrue(st["up"], st)
        return w, funnel, log

    def test_on_another_system_it_is_down_and_the_funnel_stays_closed(self):
        root, _, _, _ = layout()
        funnel = Funnel(root / "data", root / "logs", Bus())
        w = wall.OuterWall(root, root / "logs", her_plugins(), funnel, FakeLog(), windows=False)
        funnel.gate = w.ready
        self.assertFalse(funnel.set_open(True))
        self.assertFalse(funnel.is_open)
        self.assertEqual(w.status["why"], wall.NEEDS_WINDOWS)
        self.assertTrue(any("stays CLOSED" in line["text"] and "needs Windows" in line["text"]
                            for line in funnel.recent))
        self.assertIn("needs Windows", w.build()["note"])

    def test_building_it_then_the_funnel_opens(self):
        root, base, env, ffmpeg = layout()
        windows = FakeWindows()
        w, funnel, log = make_wall(root, windows)
        st = w.check()
        self.assertFalse(st["up"])
        self.assertIn("not made yet", st["why"])
        self.assertFalse(funnel.set_open(True), "the wall is not built yet")

        st = w.build()
        self.assertTrue(st["up"], st)
        self.assertTrue(st["note"].startswith("Built."), st["note"])
        self.assertIn("Wall test passed", st["test"])
        copy = wall.copy_folder(base / "python.exe", root) / "python.exe"
        self.assertEqual(wall.copy_state(base / "python.exe", copy.parent), "ok")
        self.assertEqual(len(windows.elevated), 1, "one yes/no prompt for the whole wall")
        self.assertEqual(windows.elevated[0][:3], [sys.executable, str(root / "tools" / "outer_wall.py"), "apply"])
        self.assertEqual(sorted((r["name"], r["program"]) for r in windows.rules),
                         [("PostHawk outer wall: AI Python (" + copy.parent.name + ")", str(copy)),
                          ("PostHawk outer wall: FFmpeg", str(ffmpeg))])
        for rule in windows.rules:
            self.assertEqual((rule["direction"], rule["action"], rule["enabled"], rule["profiles"]),
                             (wall.OUT, wall.BLOCK, True, ALL))
            self.assertEqual(rule["remote"], tool.EVERYWHERE_ELSE, "this computer itself stays reachable")
            self.assertNotIn("127.", rule["remote"])
        self.assertEqual(json.loads((root / "outer_wall" / "outer_wall.json").read_text())["rules"],
                         [r["rule"] for r in w.programs()])
        self.assertTrue(log.has("The outer wall is UP"))
        self.assertTrue(any("outer wall was built" in line["text"] for line in funnel.recent))
        self.assertTrue(funnel.set_open(True))
        self.assertTrue(funnel.is_open)

        windows.elevated.clear()
        self.assertTrue(w.build()["up"], "building again replaces the rules, it does not add more")
        self.assertEqual(len(windows.rules), 2)

    def test_permission_not_given_changes_nothing(self):
        root, _, _, _ = layout()
        windows = FakeWindows()
        windows.permission = False
        w, funnel, log = make_wall(root, windows)
        st = w.build()
        self.assertFalse(st["up"])
        self.assertIn("permission was not given", st["note"])
        self.assertEqual(windows.rules, [])
        self.assertIn("has no rule", st["why"])
        self.assertFalse(funnel.set_open(True))

    def test_each_problem_keeps_it_down(self):
        cases = []
        w, funnel, _ = self.built()
        windows, rules = self.windows, [dict(r) for r in self.windows.rules]

        def again(why, part):
            st = w.check()
            cases.append(why)
            self.assertFalse(st["up"], why)
            self.assertIn(part, " ".join(st["problems"]), why)
            self.assertFalse(funnel.set_open(True), why)
            windows.rules = [dict(r) for r in rules]
            windows.firewall_on = {1: True, 2: True, 4: True}
            windows.answer, windows.powershell_fails = None, ""
            self.assertTrue(w.check()["up"], f"back up after: {why}")

        windows.rules[0]["enabled"] = False
        again("a rule switched off by hand", "switched off or was changed")
        windows.rules[1]["action"] = 1
        again("a rule changed to allow", "switched off or was changed")
        windows.rules = windows.rules[:1]
        again("a rule deleted by hand", "has no rule in Windows' firewall yet")
        windows.firewall_on[2] = False
        again("the firewall switched off for this network", "switched off for the private network")
        windows.answer = "timeout"
        again("another program runs the firewall", "Wall test FAILED")
        windows.answer = "connected"
        again("the test connection got through", "got through")
        windows.answer = "broken"
        again("the copy does not start", "could not run")
        windows.powershell_fails = "New-Object : Retrieving the COM class factory failed"
        again("the firewall cannot be asked", "could not be asked about its rules: New-Object")
        self.helpers.append(Helper("llama_brain", self.base / "python.exe"))
        again_late = w.check()
        self.assertFalse(again_late["up"])
        self.assertIn("llama_brain", again_late["why"])
        self.assertIn("End the show and start it again", again_late["why"])
        self.helpers.clear()
        write(self.base / "python312.dll", b"updated")
        st = w.check()
        self.assertFalse(st["up"])
        self.assertIn("out of date", st["why"])
        self.assertTrue(w.build()["up"], "building again brings the copy up to date")
        self.assertEqual(len(cases), 8)

    def test_the_watch_closes_the_funnel_when_the_wall_goes_down(self):
        w, funnel, log = self.built()
        self.assertTrue(funnel.set_open(True))
        self.assertFalse(w.keep_watch(), "nothing changed")
        self.windows.rules.clear()                      # taken down by hand in Windows' settings
        self.assertFalse(w.keep_watch(), "the full check comes every few minutes")
        self.clock.t += wall.FULL_EVERY + 1
        self.assertTrue(w.keep_watch())
        self.assertFalse(funnel.is_open)
        self.assertTrue(log.has("closed because the outer wall went down"))
        self.assertTrue(any("went down" in line["text"] for line in funnel.recent))

    def test_the_watch_looks_again_at_once_when_a_program_changes(self):
        w, funnel, _ = self.built()
        self.assertTrue(funnel.set_open(True))
        newer = write(self.root / "ffmpeg-8" / "ffmpeg.exe")
        w.plugins.values["studio"]["ffmpeg"] = str(newer)       # the Studio now starts another FFmpeg
        self.assertTrue(w.keep_watch())
        self.assertFalse(funnel.is_open)
        self.assertIn("has no rule", w.status["why"])

    def test_the_watch_and_a_helper_that_started_before_the_wall(self):
        w, funnel, _ = self.built()
        self.assertTrue(funnel.set_open(True))
        self.helpers.append(Helper("kokoro_voice", self.base / "python.exe"))
        self.assertTrue(w.keep_watch())
        self.assertFalse(funnel.is_open)
        self.helpers[0] = Helper("kokoro_voice", w.programs()[0]["program"])     # started again, on the copy
        self.assertTrue(funnel.set_open(True))

    def test_opening_uses_a_recent_check(self):
        w, funnel, _ = self.built()
        asked = len([c for c in self.windows.calls if c[0] == "powershell"])
        self.assertTrue(funnel.set_open(True))
        funnel.set_open(False)
        self.assertTrue(funnel.set_open(True))
        self.assertEqual(len([c for c in self.windows.calls if c[0] == "powershell"]), asked,
                         "a check from a moment ago is used")
        funnel.set_open(False)
        self.clock.t += wall.FRESH_FOR + 1
        self.assertTrue(funnel.set_open(True))
        self.assertEqual(len([c for c in self.windows.calls if c[0] == "powershell"]), asked + 1)

    def test_taking_it_down_closes_the_funnel_and_removes_only_ours(self):
        w, funnel, _ = self.built()
        self.windows.rules.append({"name": "Some other program", "program": r"C:\Games\game.exe", "enabled": True,
                                   "direction": wall.OUT, "action": wall.BLOCK, "profiles": ALL, "remote": "*"})
        self.assertTrue(funnel.set_open(True))
        st = w.take_down()
        self.assertFalse(funnel.is_open)
        self.assertFalse(st["up"])
        self.assertTrue(st["note"].startswith("Taken down."), st["note"])
        self.assertEqual([r["name"] for r in self.windows.rules], ["Some other program"])
        self.assertEqual(json.loads((self.root / "outer_wall" / "outer_wall.json").read_text())["rules"], [])
        self.assertIn("no outer wall to take down", w.take_down()["note"])
        self.assertFalse(funnel.set_open(True))

    def test_a_gate_that_cannot_answer_counts_as_no(self):
        root, _, _, _ = layout()
        funnel = Funnel(root / "data", root / "logs", Bus(), gate=lambda: 1 / 0)
        self.assertFalse(funnel.set_open(True))
        self.assertTrue(any("could not be checked" in line["text"] for line in funnel.recent))
        self.assertTrue(Funnel(root / "data", root / "logs", Bus()).set_open(True), "no gate: the funnel's own tests")


# ---- tools/outer_wall.py, the part that runs with Windows' permission ------------------------------------------
class Stopping(unittest.TestCase):
    def test_a_stopped_wall_tells_the_window_nothing_more(self):
        """Swapping or closing the wall while a check is under way (on Windows a look at the firewall takes a few
        seconds): the check finishes, but its words must not cover those of the wall that took its place."""
        root, *_ = layout()
        bus = Bus()
        box = bus.mailbox("window", ["ui.wall"])
        w = wall.OuterWall(root, root / "logs", her_plugins(), Funnel(root / "data", root / "logs", Bus()),
                           FakeLog(), bus, windows=False)
        under_way, go_on = threading.Event(), threading.Event()
        look = w._look

        def slow_look():
            under_way.set()
            go_on.wait(5)
            return look()
        w._look = slow_look
        w.start()
        self.assertTrue(under_way.wait(5))
        w.stop()
        go_on.set()
        w._thread.join(5)
        self.assertFalse(w._thread.is_alive())
        self.assertIsNotNone(w.status, "the check still finishes")
        self.assertIsNone(box.get_nowait(), "but tells the window nothing")


class TheTool(unittest.TestCase):
    def plan(self, **plan):
        folder = Path(tempfile.mkdtemp())
        path = folder / "outer_wall_plan.json"
        path.write_text(json.dumps(plan), encoding="utf-8")
        return path

    def test_it_only_takes_plans_it_should(self):
        exe = write(Path(tempfile.mkdtemp()) / "python.exe")
        good = {"name": tool.PREFIX + "AI Python", "program": str(exe)}
        self.assertEqual(tool.problems_in({"remove": [tool.PREFIX + "FFmpeg"], "add": [good]}), [])
        bad = [({"remove": ["Core Networking - DNS (UDP-Out)"]}, "not PostHawk's"),
               ({"add": [dict(good, name="Allow everything")]}, "PostHawk name"),
               ({"add": [dict(good, program="python.exe")]}, "full path"),
               ({"add": [dict(good, program=str(exe.with_suffix(".bat")))]}, "full path"),
               ({"add": [dict(good, program=str(exe.with_name("gone.exe")))]}, "does not exist"),
               ({"remove": [], "add": []}, "empty"),
               ("not a plan", "not a list")]
        for plan, part in bad:
            self.assertIn(part, " ".join(tool.problems_in(plan)), plan)
        self.assertNotEqual(tool.apply(self.plan(remove=["Core Networking - DNS (UDP-Out)"]), run=None), 0,
                            "a bad plan is refused before netsh is ever run")

    def test_it_removes_then_adds_block_rules_and_writes_down_what_it_did(self):
        exe = write(Path(tempfile.mkdtemp()) / "My Programs" / "ffmpeg.exe")
        path = self.plan(remove=[tool.PREFIX + "Old"], add=[{"name": tool.PREFIX + "FFmpeg", "program": str(exe)}])
        ran = []

        def netsh(command):
            ran.append(command)
            return (1, "No rules match the specified criteria.") if command[3] == "delete" else (0, "Ok.")
        self.assertEqual(tool.apply(path, run=netsh), 0)
        self.assertEqual(ran[0], ["netsh", "advfirewall", "firewall", "delete", "rule",
                                  "name=PostHawk outer wall: Old"])
        self.assertEqual(ran[1][4:6], ["rule", "name=PostHawk outer wall: FFmpeg"])
        self.assertEqual(ran[2][:9], ["netsh", "advfirewall", "firewall", "add", "rule",
                                      "name=PostHawk outer wall: FFmpeg", "dir=out", "action=block",
                                      f"program={exe}"])
        self.assertIn(f"remoteip={tool.EVERYWHERE_ELSE}", ran[2])
        self.assertFalse(any("allow" in word for command in ran for word in command), "it never allows anything")
        result = json.loads(path.with_name("outer_wall_plan.result.json").read_text(encoding="utf-8"))
        self.assertTrue(result["ok"])
        self.assertIn("added: PostHawk outer wall: FFmpeg", result["done"])
        self.assertIn("(there was none)", result["done"][0])
        self.assertIn("done    | added: PostHawk outer wall: FFmpeg",
                      (path.parent / "outer_wall.log").read_text(encoding="utf-8"))

    def test_a_rule_windows_will_not_add(self):
        exe = write(Path(tempfile.mkdtemp()) / "ffmpeg.exe")
        path = self.plan(add=[{"name": tool.PREFIX + "FFmpeg", "program": str(exe)}])
        self.assertEqual(tool.apply(path, run=lambda c: (1, "No rules match.") if c[3] == "delete" else
                                    (1, "The requested operation requires elevation (Run as administrator).")), 1)
        result = json.loads(path.with_name("outer_wall_plan.result.json").read_text(encoding="utf-8"))
        self.assertFalse(result["ok"])
        self.assertIn("requires elevation", result["problems"][0])

    def test_how_it_is_started(self):
        with contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(tool.main([]), 2)
            self.assertEqual(tool.main(["remove-everything", "x"]), 2)
        self.assertIn("tools/outer_wall.py apply", shown.getvalue())


if __name__ == "__main__":
    unittest.main()
