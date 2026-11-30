"""A tiny helper program for testing posthawk/helper.py: it echoes words back, can be told to fail,
crash or be slow, reports loading steps, and tries the internet so the test can see the guard stop it."""
import importlib
import os
import socket
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from posthawk import helper                     # noqa: E402


def setup(config):
    for step in config.get("notes", []):
        helper.note(step)
        time.sleep(float(config.get("note_pause", 0)))
    if config.get("import"):
        return {"imported": importlib.import_module(config["import"]).VALUE}
    if config.get("slow"):
        time.sleep(float(config["slow"]))
    if config.get("crash"):
        os._exit(3)
    if config.get("fail"):
        raise helper.HelperError("The test asked for a failure.")
    return {"hello": config.get("name", ""), "seen_env": os.environ.get("POSTHAWK_TEST_VALUE", "")}


def echo(msg, send, cancelled):
    count = 0
    for word in str(msg.get("text", "")).split():
        if cancelled():
            return {"cancelled": True, "count": count}
        send({"piece": word})
        count += 1
        time.sleep(float(msg.get("pause", 0)))
    return {"count": count}


def net(msg, send, cancelled):
    try:
        socket.create_connection(("192.0.2.1", 80), timeout=2)     # a documentation address, never real
    except Exception as e:
        return {"blocked": type(e).__name__, "words": str(e)}
    return {"blocked": ""}


def chatty(msg, send, cancelled):
    print("stray words on the normal output")                        # must not garble the messages
    os.write(1, b"more stray bytes\n")
    return {"ok": True}


def stdin_kind(msg, send, cancelled):
    """What the helper's standard input is, asked the way a loading DLL asks it. On Windows this used to
    freeze while the listener waited on the pipe; now the standard input is NUL (a character device)."""
    if os.name == "nt":
        import ctypes
        kernel32 = ctypes.windll.kernel32
        kernel32.GetStdHandle.restype = ctypes.c_void_p
        kernel32.GetFileType.argtypes = [ctypes.c_void_p]
        kind = kernel32.GetFileType(kernel32.GetStdHandle(ctypes.c_uint32(0xFFFFFFF6)))
        return {"kind": {1: "file", 2: "char", 3: "pipe"}.get(kind, str(kind))}
    import stat
    mode = os.fstat(0).st_mode
    return {"kind": "char" if stat.S_ISCHR(mode) else "pipe" if stat.S_ISFIFO(mode) else "other"}


def die(msg, send, cancelled):
    os._exit(5)


@helper.background
def ticker(msg, send, cancelled):
    """Sends a tick every 20 ms until cancelled, on its own thread: other requests go on meanwhile."""
    count = 0
    while not cancelled() and count < 1000:
        send({"tick": count})
        count += 1
        time.sleep(0.02)
    return {"ticks": count}


def check():
    return {"ok": True, "python": sys.version.split()[0]}


if __name__ == "__main__":
    helper.serve(setup, {"echo": echo, "net": net, "chatty": chatty, "die": die, "stdin_kind": stdin_kind,
                         "ticker": ticker}, check=check)
