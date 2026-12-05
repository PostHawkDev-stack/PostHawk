"""Opening KaliburOfKuda from PostHawk (the Studio page's "Open KaliburOfKuda" button). Standard library only.

KaliburOfKuda is its own program, in its own folder (normally KaliburOfKuda2d beside the PostHawk folder): you
choose and rig the avatar there, and it sends its picture over Spout2 while PostHawk moves her through its
"Other programs" control (plugins/studio/kalibur_link.py). This file finds that folder, sees whether KaliburOfKuda
is already open and listening, and if not starts it with --connect, which switches Spout2 and Other programs on
in it. It is started through its own start_kalibur.py, which finds a Python that has what it needs.
"""
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

# folder names looked for beside PostHawk's, the newest first (KaliburOfKuda2d is KaliburOfKuda 2D, with KaliburForge)
NAMES = ("KaliburOfKuda2d", "KaliburOfKuda2D", "KaliburOfKuda")     # not the closed ones (KaliburOfKudAv3...)
STARTER = "start_kalibur.py"
NO_WINDOW = 0x08000000 if os.name == "nt" else 0                 # CREATE_NO_WINDOW: no console flashing up


def is_kalibur(folder):
    return bool(folder) and (Path(folder) / STARTER).is_file()


def find_folder(chosen, root):
    """The KaliburOfKuda folder: the one chosen before (settings) if it still has start_kalibur.py, else one beside
    PostHawk's folder (root's parent); None if neither."""
    if chosen and is_kalibur(chosen):
        return Path(chosen)
    for name in NAMES:
        folder = Path(root).parent / name
        if is_kalibur(folder):
            return folder
    return None


def hello(port, connect=None):
    """KaliburOfKuda's answer to hello on this port ({"program": ..., "rig": ...}), or None if nothing answers."""
    try:
        with (connect or (lambda: socket.create_connection(("127.0.0.1", int(port)), timeout=0.5)))() as s:
            s.settimeout(1.5)
            s.sendall(b'{"do": "hello"}\n')
            answer = json.loads(s.makefile("rb").readline() or b"null")
    except (OSError, ValueError):
        return None
    return answer if isinstance(answer, dict) and answer.get("ok") else None


def start(folder, python=None, spawn=subprocess.Popen):
    """Start KaliburOfKuda from its folder with Spout2 and Other programs on. Returns plain words for the page."""
    folder = Path(folder)
    python = python or sys.executable
    spawn([python, str(folder / STARTER), "--connect"], cwd=str(folder), creationflags=NO_WINDOW)
    return ("Starting KaliburOfKuda, with Spout2 and Other programs on. Choose her avatar there; she shows on "
            "a KaliburOfKuda layer in a few seconds.")


def open_kalibur(chosen, root, port=47821, python=None, spawn=subprocess.Popen, connect=None):
    """The button: (plain words, the folder or None). Nothing is started when she is already listening."""
    answer = hello(port, connect)
    if answer is not None:
        rig = answer.get("rig") or "no avatar chosen yet"
        return f"KaliburOfKuda is open already ({rig}): she shows on a KaliburOfKuda layer.", None
    folder = find_folder(chosen, root)
    if folder is None:
        return "", None
    return start(folder, python, spawn), folder
