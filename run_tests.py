"""Runs all of PostHawk's automatic checks and says in plain words whether it works on this computer.

On Windows, double-click "Run the tests.bat". Anywhere else:  python3 run_tests.py
A full report is saved to logs/test_report.txt (send that file if something fails).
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
# Each group is run through this, so that a stuck one says where: 20 seconds before it is stopped it writes down
# where every one of its threads is waiting.
WATCHED = ("import faulthandler, runpy, sys; path, after = sys.argv[1], int(sys.argv[2]); "
           "faulthandler.dump_traceback_later(after, exit=False); sys.argv = [path]; "
           "runpy.run_path(path, run_name='__main__')")


def main():
    tests = sorted((ROOT / "tests").glob("test_*.py"))
    print(f"PostHawk self-check, using Python {sys.version.split()[0]} ({sys.executable})")
    print(f"{len(tests)} groups of checks. This takes about a minute.\n")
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
            r = subprocess.run([sys.executable, "-u", "-c", WATCHED, str(path), str(STUCK_AFTER - 20)],
                               cwd=str(ROOT), env=env, capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=STUCK_AFTER)
            out, code = (r.stdout or "") + (r.stderr or ""), r.returncode
        except subprocess.TimeoutExpired as stuck:
            # keep what it had said: the last check named is the one that never finished, and under it is where
            # each of its threads was waiting (written by the group itself, 20 seconds before it was stopped)
            said = "".join(part.decode("utf-8", "replace") if isinstance(part, bytes) else (part or "")
                           for part in (stuck.stdout, stuck.stderr))
            out, code = (f"Stopped after {STUCK_AFTER // 60} minutes without finishing. What it had said until then "
                         f"(the last check named is the one that got stuck):\n\n{said.strip() or '(nothing)'}"), -1
        found = re.findall(r"Ran (\d+) tests?", out)
        count = int(found[-1]) if found else 0
        total += count
        skips = re.findall(r"\.\.\. skipped '([^']*)'", out)
        for why in skips:
            skipped[why] = skipped.get(why, 0) + 1
        ok = code == 0
        if not ok:
            failed.append(name)
        note = ""
        if name == "test_window":
            stand_in = "real window toolkit" not in out
            note = "  (stand-in, no screen)" if stand_in else "  (real window toolkit)"
        if code == -1:
            note = "  (got stuck and was stopped: logs/test_report.txt says where)"
        print(f"  {'OK    ' if ok else 'FAILED'}  {ABOUT.get(name, name)}: {count} checks"
              + (f" ({len(skips)} skipped)" if skips else "") + f", {time.time() - started:.1f}s{note}")
        report += [f"===== {name}: {'OK' if ok else 'FAILED'} ({count} checks) =====", out.strip(), ""]
    try:
        (ROOT / "logs").mkdir(exist_ok=True)
        (ROOT / "logs" / "test_report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
        saved = "The full report is in logs/test_report.txt."
    except OSError as e:
        saved = f"(Could not save the report: {e})"
    print()
    if failed:
        print(f"Something is not right: {len(failed)} group(s) failed ({', '.join(failed)}).")
        print(saved + " Send that file to whoever is helping you.")
        return 1
    done = total - sum(skipped.values())
    if skipped:
        print(f"Everything passed: {done} checks ran, and {sum(skipped.values())} were skipped because this computer "
              "cannot run them:")
        for why, n in sorted(skipped.items(), key=lambda item: -item[1]):
            print(f"  {n} x {why}")
        print("Skipped checks are not failures: they need something only some computers have.")
    else:
        print(f"Everything passed ({total} checks). PostHawk works on this computer.")
    if stand_in:
        print("Note: this computer has no screen or no window toolkit, so the window was checked with a stand-in.")
    print(saved)
    return 0


if __name__ == "__main__":
    sys.exit(main())
