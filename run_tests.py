"""Runs all of PostHawk's automatic checks and says in plain words whether it works on this computer.

On Windows, double-click "Run the tests.bat". Anywhere else:  python3 run_tests.py
A full report is saved to logs/test_report.txt (send that file if something fails).

For a fault that only shows now and then:  python3 run_tests.py --loop [how many]   ("Run the tests in a loop.bat")
runs them again and again and keeps the report of every run that was not clean in logs/test_loop/.
"""
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent

ABOUT = {
    "test_core": "messages, waiting lines, settings, noticing repeats, promotion spam",
    "test_director": "show rules: donations first, interrupting, safety filters, its own talk kept fresh",
    "test_funnel": "the internet funnel and its guard",
    "test_plugins": "finding, loading and running plugins",
    "test_app": "the whole show running together",
    "test_launch": "starting and closing PostHawk",
    "test_guide": "the examples in the plugin guide",
    "test_websocket": "the WebSocket client",
    "test_vtube_studio": "the VTube Studio avatar",
    "test_release": "MIT license check: only our own code, and every shared file accounted for",
    "test_window": "the window and its buttons, and the scene editor",
    "test_helper": "helper programs that run the AI models",
    "test_llama_brain": "the local AI brain (with a stand-in model)",
    "test_kokoro_voice": "the Kokoro voice (with a stand-in voice, silent)",
    "test_edge_voice": "the Edge voice (with a stand-in edge-tts and a pretend Microsoft, silent)",
    "test_door": "the door through the funnel for helper programs",
    "test_kalibur": "KaliburOfKuda, its own program, driven from the Studio (with a stand-in KaliburOfKuda)",
    "test_bring_in": "copying AI files in from another app",
    "test_install": "installing the AI Python (with stand-ins for pip, python.org and the programs it runs)",
    "test_web": "web requests through the funnel",
    "test_youtube_chat": "YouTube live chat (with a pretend YouTube)",
    "test_character": "the character card and today's topic",
    "test_twitch_chat": "Twitch chat (with a pretend Twitch)",
    "test_kick_chat": "Kick chat (with a pretend Kick)",
    "test_scenes": "the Studio's scenes, editing them, and the sound mixer's settings",
    "test_studio": "the Studio: drawing, Spout2, its helper and going live (with stand-ins for SpoutGL, the sound card and the platforms)",
    "test_sound": "the Studio's sound mixer (with a stand-in sound card) and Windows' per-program sound",
    "test_rtmp": "sending the stream to the platforms (RTMP), with pretend platforms",
    "test_desktop": "the screens and windows to capture (the real lists on Windows only)",
    "test_screen_vision": "screen vision (with a stand-in model and FFmpeg's test picture)",
    "test_hearing": "hearing you on the mic (with stand-ins for the speech model and the sound card)",
    "test_wall": "the funnel's outer wall in Windows' firewall (with a stand-in Windows; one real copy of this Python)",
}


STUCK_AFTER = 300                   # seconds: a group still running after this is stuck (the longest takes about 60)
LOOKS = 6                           # how many times a stuck group writes down where it is, ten seconds apart
# Each group is run through this file's own watch(), so that a stuck one says where: in its last minute it writes
# down, several times, where every one of its threads is waiting. One look cannot tell a program that is going
# round in circles from one that is standing still; several can.
WATCHED = "import sys; sys.path.insert(0, sys.argv[3]); import run_tests; run_tests.watch(sys.argv[1], int(sys.argv[2]))"

MODES = ((0x02, "moving or resizing a window"), (0x04, "inside a menu"), (0x08, "inside a window's own system menu"),
         (0x10, "inside a pop-up menu"))


def window_thread_state(thread_id):
    """On Windows: what Windows itself says the thread that owns the windows is doing (inside a menu, moving a
    window: both stop a program's own work until they end), and what kind of window is in front. Only kinds of
    windows are written down, never a window's title: a title can hold anything. '' on other systems."""
    if sys.platform != "win32":
        return ""
    try:
        import ctypes
        from ctypes import wintypes

        class Info(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), ("hwndActive", wintypes.HWND),
                        ("hwndFocus", wintypes.HWND), ("hwndCapture", wintypes.HWND),
                        ("hwndMenuOwner", wintypes.HWND), ("hwndMoveSize", wintypes.HWND),
                        ("hwndCaret", wintypes.HWND), ("rcCaret", wintypes.RECT)]
        user = ctypes.windll.user32
        user.GetForegroundWindow.restype = wintypes.HWND

        def kind(handle):
            if not handle:
                return "none"
            name = ctypes.create_unicode_buffer(120)
            user.GetClassNameW(wintypes.HWND(handle), name, 120)
            owner = wintypes.DWORD(0)
            user.GetWindowThreadProcessId(wintypes.HWND(handle), ctypes.byref(owner))
            whose = "this program's" if owner.value == os.getpid() else "another program's"
            return f"{whose} window of the kind {name.value or '?'}"
        info = Info()
        info.cbSize = ctypes.sizeof(Info)
        if not user.GetGUIThreadInfo(wintypes.DWORD(thread_id), ctypes.byref(info)):
            return "Windows had nothing to say about the window's thread (it owns no window yet)."
        doing = [words for bit, words in MODES if info.flags & bit]
        return ("Windows says the window's thread is " + (" and ".join(doing) if doing else "in no menu and moving "
                "no window") + f". Holding the mouse: {kind(info.hwndCapture)}. Its active window: "
                f"{kind(info.hwndActive)}. In front on the screen: {kind(user.GetForegroundWindow())}.")
    except Exception as e:                                      # a look that fails must never fail the checks
        return f"(Could not ask Windows about the window's thread: {type(e).__name__}: {e})"


def busy_words(seen):
    """Whether the group is working or waiting, in words: how much processor time it has used since the last
    look (near the seconds gone by: going round in circles; near nothing: standing still, waiting for
    something), and how often the window's own code has run since then (posthawk/widgets.py COUNTS), which
    says who is going round. `seen` keeps the last reading. Also which window toolkit it is, once."""
    now, used = time.time(), time.process_time()
    words = []
    if "at" in seen:
        words.append(f"Processor time used in the last {now - seen['at']:.0f} seconds: {used - seen['used']:.1f} "
                     "seconds.")
    widgets = sys.modules.get("posthawk.widgets")
    counts = dict(getattr(widgets, "COUNTS", {}) or {})
    if counts:
        before = seen.get("counts", {})
        words.append("The window's own code since the last look: " + ", ".join(
            f"{name} {counts[name] - before.get(name, 0)} (so far {counts[name]})" for name in sorted(counts)) + ".")
    tk = sys.modules.get("_tkinter")
    if tk is not None:
        words.append(f"Window toolkit: Tk {getattr(tk, 'TK_VERSION', '?')} (Tcl {getattr(tk, 'TCL_VERSION', '?')}).")
    trail = []
    for _ in range(3):                              # the window's thread may be adding to it this very moment
        try:
            trail = list(getattr(widgets, "TRAIL", ()))
            break
        except RuntimeError:
            continue
    if trail and counts != seen.get("counts"):
        words.append("The last size changes it answered, newest last:\n  " + "\n  ".join(trail))
    seen.update(at=now, used=used, counts=counts)
    return " ".join(words) or "(nothing to say about how busy it is yet)"


def watch(path, after, looks=LOOKS, apart=10.0, out=None):
    """Run one group of checks (a test file) as its own program, and if it is still running `after` seconds later,
    write down `looks` times, `apart` seconds apart and the last one at `after`, where each of its threads is."""
    import faulthandler
    import runpy
    import threading
    out = out or sys.stderr
    main_thread = threading.get_native_id()
    started = time.time()

    seen = {}

    def look():
        time.sleep(max(0.0, after - apart * (looks - 1) - 2.0))
        busy_words(seen)                                # a first reading, to measure the first look against
        time.sleep(2.0)
        for n in range(looks):
            out.write(f"\n--- Still running after {time.time() - started:.0f} seconds: look {n + 1} of {looks} ---\n")
            state = window_thread_state(main_thread)
            if state:
                out.write(state + "\n")
            out.write(busy_words(seen) + "\n")
            out.flush()
            faulthandler.dump_traceback(file=out, all_threads=True)
            out.flush()
            if n + 1 < looks:
                time.sleep(apart)
    threading.Thread(target=look, name="stuck-watch", daemon=True).start()
    sys.argv = [path]
    runpy.run_path(path, run_name="__main__")


RESULT = re.compile(r"\.\.\. (?:ok|FAIL|ERROR|skipped '[^']*'|expected failure|unexpected success)\s*$", re.MULTILINE)


def count_checks(out):
    """(how many checks a group holds, why each skipped one was skipped), from what the group printed.
    Python's own "Ran N tests" line counts the skipped checks in most versions and leaves them out in a few
    (seen with 3.12.1 in KaliburOfKuda's checks on the test PC, 2026-12-03). So the checks listed one by one
    are counted too: when they come to N plus the skipped ones, N left them out and they are added back."""
    found = re.findall(r"Ran (\d+) tests?", out)
    ran = int(found[-1]) if found else 0
    skips = re.findall(r"\.\.\. skipped '([^']*)'", out)
    if skips and len(RESULT.findall(out)) == ran + len(skips):
        ran += len(skips)
    return ran, skips


def went_well(code, out):
    """True when a group ended well. Python says so with exit code 0. A few versions (3.12.1, same place and
    day) end with code 5 and "NO TESTS RAN (skipped=N)" when every check in a group was skipped: that is a
    group skipped whole, not one that failed. Code 5 with nothing skipped (an empty group) and every other
    code are failures."""
    if code == 0:
        return True
    return code == 5 and re.search(r"NO TESTS RAN \(skipped=[1-9]\d*\)\s*$", out.strip()) is not None \
        and "FAILED" not in out


def check_once(say=print):
    """Run every group once. Returns (the groups that failed, checks that ran, checks skipped)."""
    tests = sorted((ROOT / "tests").glob("test_*.py"))
    say(f"PostHawk self-check, using Python {sys.version.split()[0]} ({sys.executable})")
    say(f"{len(tests)} groups of checks. This takes about a minute.\n")
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    report = [f"PostHawk test report  {time.strftime('%Y-%m-%d %H:%M:%S')}",
              f"Python {sys.version}", f"Platform {sys.platform}", ""]
    failed = []
    total = 0
    skipped = {}                                    # why a check was skipped -> how many
    stand_in = False
    for path in tests:
        name = path.stem
        started = time.time()
        try:
            r = subprocess.run([sys.executable, "-u", "-c", WATCHED, str(path), str(STUCK_AFTER - 20), str(ROOT)],
                               cwd=str(ROOT), env=env, capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=STUCK_AFTER)
            out, code = (r.stdout or "") + (r.stderr or ""), r.returncode
        except subprocess.TimeoutExpired as stuck:
            # keep what it had said: the last check named is the one that never finished, and under it is where
            # each of its threads was waiting (written by the group itself, several times in its last minute)
            said = "".join(part.decode("utf-8", "replace") if isinstance(part, bytes) else (part or "")
                           for part in (stuck.stdout, stuck.stderr))
            out, code = (f"Stopped after {STUCK_AFTER // 60} minutes without finishing. What it had said until then "
                         f"(the last check named is the one that got stuck):\n\n{said.strip() or '(nothing)'}"), -1
        count, skips = count_checks(out)
        total += count
        for why in skips:
            skipped[why] = skipped.get(why, 0) + 1
        ok = went_well(code, out)
        if not ok:
            failed.append(name)
        note = ""
        if name == "test_window":
            stand_in = "real window toolkit" not in out
            note = "  (stand-in, no screen)" if stand_in else "  (real window toolkit)"
        if code == -1:
            note = "  (got stuck and was stopped: logs/test_report.txt says where)"
        say(f"  {'OK    ' if ok else 'FAILED'}  {ABOUT.get(name, name)}: {count} checks"
              + (f" ({len(skips)} skipped)" if skips else "") + f", {time.time() - started:.1f}s{note}")
        report += [f"===== {name}: {'OK' if ok else 'FAILED'} ({count} checks) =====", out.strip(), ""]
    try:
        (ROOT / "logs").mkdir(exist_ok=True)
        (ROOT / "logs" / "test_report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
        saved = "The full report is in logs/test_report.txt."
    except OSError as e:
        saved = f"(Could not save the report: {e})"
    say()
    if failed:
        say(f"Something is not right: {len(failed)} group(s) failed ({', '.join(failed)}).")
        say(saved + " Send that file to whoever is helping you.")
        return failed, total - sum(skipped.values()), sum(skipped.values())
    done = total - sum(skipped.values())
    if skipped:
        say(f"Everything passed: {done} checks ran, and {sum(skipped.values())} were skipped because this computer "
              "cannot run them:")
        for why, n in sorted(skipped.items(), key=lambda item: -item[1]):
            say(f"  {n} x {why}")
        say("Skipped checks are not failures: they need something only some computers have.")
    else:
        say(f"Everything passed ({total} checks). PostHawk works on this computer.")
    if stand_in:
        say("Note: this computer has no screen or no window toolkit, so the window was checked with a stand-in.")
    say(saved)
    return [], done, sum(skipped.values())


def loop(times=0, pause=3.0, once=check_once, folder=None, say=print, sleep=time.sleep, report=None):
    """Run all the checks again and again (times=0: until stopped with Ctrl+C), for a fault that only shows now
    and then. One line a run; a run that is not clean also shows its table, and its full report is kept under
    logs/test_loop/ with the run's number, so nothing is lost when the next run writes logs/test_report.txt
    anew. logs/test_loop/summary.txt holds one line per run. Returns how many runs were not clean."""
    folder = Path(folder) if folder else ROOT / "logs" / "test_loop"
    report = Path(report) if report else ROOT / "logs" / "test_report.txt"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d_%H%M%S")
    summary = folder / f"summary_{stamp}.txt"
    say(f"PostHawk self-check, again and again ({'until you press Ctrl+C' if not times else f'{times} run' + ('' if times == 1 else 's')}), "
        f"using Python {sys.version.split()[0]}.")
    say(f"Reports of runs that are not clean are kept in {folder}.\n")
    run = finished = bad = 0
    tally = {}
    try:
        while not times or run < times:
            run += 1
            started, lines = time.time(), []
            failed, ran, skipped = once(say=lambda *words: lines.append(" ".join(str(w) for w in words)))
            took = time.time() - started
            if failed:
                bad += 1
                for name in failed:
                    tally[name] = tally.get(name, 0) + 1
                kept = folder / f"{stamp}_run{run:03d}_{'_'.join(failed)[:60]}.txt"
                try:
                    kept.write_bytes(report.read_bytes())
                    where = f"report kept as {kept.name}"
                except OSError as e:
                    where = f"its report could not be kept ({e})"
                words = f"NOT CLEAN: {', '.join(failed)} ({where})"
                say("\n".join(str(line) for line in lines if "FAILED" in str(line)))
            else:
                words = f"clean: {ran} ran, {skipped} skipped"
            finished = run
            line = f"run {run:3d}  {time.strftime('%H:%M:%S')}  {took:5.0f}s  {words}"
            say(line)
            try:
                with open(summary, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
            except OSError:
                pass
            if not times or run < times:
                sleep(pause)
    except KeyboardInterrupt:
        say("\nStopped" + (f" during run {run}, which is not counted." if run > finished else "."))
    run = finished
    done = f"{run} run{'' if run == 1 else 's'}: {run - bad} clean, {bad} not clean"
    if tally:
        done += " (" + ", ".join(f"{name} {n}x" for name, n in sorted(tally.items(), key=lambda kv: -kv[1])) + ")"
    say("\n" + done + f". The list is in {summary}.")
    return bad


def main(args=None):
    args = list(sys.argv[1:] if args is None else args)
    if args and args[0] == "--loop":
        try:
            times = int(args[1]) if len(args) > 1 else 0
        except ValueError:
            times = 0
        return 1 if loop(max(0, times)) else 0
    failed, _, _ = check_once()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
