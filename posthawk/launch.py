"""Starting PostHawk: a few checks explained in plain words, then the window.

"Start PostHawk.bat" runs start_posthawk.py, which calls main() below.
`python -m posthawk` (from inside the PostHawk folder) does the same.

Because the .bat starts PostHawk WITHOUT a console window, any start-up problem
is shown in a message box and also written to logs/startup_error.log.
"""
import os
import sys
import time
import traceback
from pathlib import Path

MIN_PYTHON = (3, 11)


def _message_box(title, text):
    """Show a message even when there is no console window. Returns False if that is impossible."""
    try:
        import tkinter
        from tkinter import messagebox
        box = tkinter.Tk()
        box.withdraw()
        messagebox.showerror(title, text, parent=box)
        box.destroy()
        return True
    except Exception:
        return False


def tell(root, title, text):
    """Report a start-up problem every way we can: console, log file, message box."""
    print(f"\n{title}\n{text}\n", file=sys.stderr)
    try:
        logs = Path(root) / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        with open(logs / "startup_error.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S  ") + title + "\n" + text + "\n\n")
    except OSError:
        pass
    _message_box(title, text)


def sharp_text_on_windows():
    """Ask Windows for crisp text on high-resolution screens (without this the window can look blurry)."""
    if os.name != "nt":
        return
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def own_taskbar_button():
    """Tell Windows that PostHawk is its own program, not "Python": its taskbar button then shows PostHawk's
    icon instead of Python's, and is not grouped with other Python windows. Must happen before the window opens."""
    if os.name != "nt":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PostHawk.PostHawk")
    except Exception:
        pass


def main(root, argv=None):
    """Open PostHawk.
    --check        open it hidden, then close it at once (a quick "does it start?" test)
    --home FOLDER  keep data/ and logs/ in FOLDER instead of the PostHawk folder (used by the tests)"""
    argv = list(sys.argv[1:] if argv is None else argv)
    root = Path(root).resolve()
    home = None
    if "--home" in argv and argv.index("--home") + 1 < len(argv):
        home = Path(argv[argv.index("--home") + 1]).resolve()
    where = home or root
    if sys.version_info < MIN_PYTHON:
        tell(where, "PostHawk needs a newer Python",
             f"PostHawk needs Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or newer, but this is Python "
             f"{sys.version.split()[0]}.\nSee docs/ASSEMBLY_GUIDE.md for where to get it.")
        return 1

    from . import funnel
    funnel.install_guard()          # first of all: from here on nothing gets out except through the funnel

    try:
        import tkinter              # noqa: F401  (Python's own window toolkit)
    except ImportError:
        tell(where, "PostHawk cannot open its window",
             "Python's window toolkit (called tkinter, or tcl/tk) is missing.\n"
             "Run the Python installer again, choose Modify, make sure 'tcl/tk and IDLE' is ticked, "
             "then start PostHawk again. See docs/ASSEMBLY_GUIDE.md.")
        return 1

    sharp_text_on_windows()
    own_taskbar_button()
    check = "--check" in argv
    app = None
    try:
        from .app import App
        from .window import Window
        app = App(root, home=home)
        win = Window(app, hidden=check)
        app.start()
    except Exception:
        tell(where, "PostHawk could not start", traceback.format_exc())
        if app is not None:
            app.shutdown()
        return 1
    if check:
        win.root.after(300, win.close)
    try:
        win.run()
    except KeyboardInterrupt:
        pass
    except Exception:
        tell(where, "PostHawk stopped unexpectedly", traceback.format_exc())
        return 1
    finally:
        app.shutdown()              # does nothing if the window already closed it
    if check:
        print("PostHawk started and closed normally.")
    return 0
