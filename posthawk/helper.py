"""Helper programs: run a plugin's heavy part, such as an AI model, as a separate program.

Why a separate program?
- AI models need outside packages (llama-cpp-python, kokoro-onnx...) that are built for one particular
  Python version. PostHawk itself only uses Python's standard library, on whatever Python you have.
  The helper runs in the "AI Python" (the ai_python folder): the Python that has those packages.
- If the model crashes, only the helper stops. PostHawk keeps running and says so in plain words.
- Unloading is certain: when the helper program ends, Windows takes back ALL of its memory,
  graphics card memory included.

How they talk: one line of JSON text per message, through the helper's own input and output
(pipes inside this computer, no network). The helper puts PostHawk's internet guard on itself
(funnel.install_guard), so its Python code cannot reach the internet either.

    PostHawk side (in a plugin):                 Helper side (the helper's own script):
        h = HelperProcess(python, script)            from posthawk import helper
        info = h.start(config)          ----->       helper.serve(setup, {"chat": chat})
                                                       setup(config) loads the model; what it returns
                                                       comes back as `info`
        rid = h.ask("chat", text="hi")  ----->         chat(message, send, cancelled) calls send({...})
        for msg in h.stream(rid): ...   <-----         for each piece, and returns a final dict
        h.cancel(rid)                   ----->         cancelled() turns True
        h.close()                       ----->       the helper ends and its memory is freed

If PostHawk itself closes or crashes, the helper notices (its input closes) and ends at once,
so a model is never left behind on the graphics card.

While it loads, the helper reports each step ("Loading the model..."). The plugin shows these on the
Plugins page, and waiting only counts as "stuck" when a single step takes too long.
docs/PLUGIN_GUIDE.md ("Heavy models: helper programs") walks through it.
"""
import faulthandler
import itertools
import json
import os
import queue
import subprocess
import sys
import threading
import time
import traceback
import weakref
from pathlib import Path

from .activity import rotate
from .plugins import PluginError

NO_WINDOW = 0x08000000          # Windows: start the helper without a black console window
ROOT = Path(__file__).resolve().parent.parent       # the PostHawk folder
RUNNING = weakref.WeakSet()     # the helpers started so far: the outer wall checks which program each one runs


class HelperError(PluginError):
    """A problem with a helper program, worded for the person using the app."""


def find_python(where, root):
    """The AI Python's program file. `where` is a folder (like "ai_python") or the program itself,
    inside the PostHawk folder `root` unless it is a full path."""
    text = str(where or "").strip().strip('"') or "ai_python"
    p = Path(text)
    if not p.is_absolute():
        p = Path(root) / p
    if p.is_file():
        return p
    for rel in ("Scripts/python.exe", "python.exe", "bin/python3", "bin/python"):
        if (p / rel).is_file():
            return p / rel
    raise HelperError(f"The AI Python was not found in {p}. It is the separate Python that holds the outside "
                      "packages the AI models need. 'Bring in AI files.bat' copies one from another app, and "
                      "docs/ASSEMBLY_GUIDE.md explains a fresh install.")


def real_python(python, windows=None):
    """The program that really runs for this AI Python, and where its packages are: (program, folder or None).

    On Windows, the python.exe inside a Python environment (a "venv", like ai_python) is only a small
    launcher that starts the real Python as a second program: the one named in the environment's
    pyvenv.cfg. The packages folder is the environment's own. Anything else is its own program (None)."""
    python = Path(python)
    windows = os.name == "nt" if windows is None else windows
    env_dir = python.parent.parent
    cfg = env_dir / "pyvenv.cfg"
    if windows and python.parent.name.lower() == "scripts" and cfg.is_file():
        home = ""
        try:
            for line in cfg.read_text(encoding="utf-8", errors="replace").splitlines():
                key, sep, value = line.partition("=")
                if sep and key.strip().lower() == "home":
                    home = value.strip()
        except OSError:
            pass
        base = Path(home) if home else None
        if base is not None and not base.is_absolute():
            base = env_dir / base
        packages = env_dir / "Lib" / "site-packages"
        if base is not None and (base / "python.exe").is_file() and packages.is_dir():
            return base / "python.exe", packages
    return python, None


def launch_command(python, windows=None, root=None):
    """How to start the AI Python: (the start of the command, extra settings for it).

    For an environment, PostHawk starts the real Python directly (see real_python) and points it at the
    environment's packages. That keeps one program fewer between PostHawk and the model, and when PostHawk
    ends the helper, the program that holds the model really ends.
    On Windows, once the funnel's outer wall is built (wall.py), PostHawk starts its own copy of that
    program instead, the one Windows' firewall blocks, with PYTHONHOME saying where the rest of that
    Python is. `root` is the PostHawk folder (where the outer_wall folder is).
    Anything else is started as it is."""
    windows = os.name == "nt" if windows is None else windows
    real, packages = real_python(python, windows)
    if windows:
        from . import wall
        copy = wall.walled_copy(real, root or ROOT)
        if copy is not None:
            site = packages if packages is not None else real.parent / "Lib" / "site-packages"
            return [str(copy), "-S"], {"POSTHAWK_AI_SITE": str(site), "PYTHONHOME": str(real.parent)}
    if packages is not None:
        return [str(real), "-S"], {"POSTHAWK_AI_SITE": str(packages)}
    return [str(real), "-s"], {}


def _words(error):
    """An error in plain words: our own messages as they are, others with their kind in front."""
    if isinstance(error, PluginError):
        return str(error)
    return f"{type(error).__name__}: {error}"


_folders = []                                   # keeps the Windows DLL folder handles alive


def add_cuda_folders():
    """In a helper program, on Windows: show llama.cpp where NVIDIA's CUDA runtime files are: the nvidia-*
    packages inside the AI Python, or an installed CUDA Toolkit. Without this, loading llama-cpp-python says a
    DLL is missing. Used by the local brain and by vision plugins."""
    if os.name != "nt":
        return
    import site
    roots = {Path(sys.prefix) / "Lib" / "site-packages"}
    roots.update(Path(p) for p in sys.path if p and Path(p).name.lower() == "site-packages")
    try:
        roots.update(Path(p) for p in site.getsitepackages())
    except Exception:
        pass
    folders = [d for r in roots for d in sorted((r / "nvidia").glob("*/bin"))]
    if os.environ.get("CUDA_PATH"):
        folders.append(Path(os.environ["CUDA_PATH"]) / "bin")
    for d in folders:
        if d.is_dir():
            os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")
            try:
                _folders.append(os.add_dll_directory(str(d)))
            except (OSError, AttributeError):
                pass


# =============================================================================
#  PostHawk's side
# =============================================================================
class HelperProcess:
    """One helper program, started and stopped by a plugin."""

    def __init__(self, python, script, name="helper", log_path=None, env=None, args=()):
        """python: the AI Python's program file. script: the helper's .py file.
        log_path: where the helper's own messages and error details go (logs/...).
        env: extra settings for the helper, for example which graphics card it may use."""
        self.python = str(python)
        self.script = str(script)
        self.name = name
        self.log_path = Path(log_path) if log_path else None
        self.env = dict(env or {})
        self.args = [str(a) for a in args]
        self.proc = None
        self.command = []                   # how it was started: the program first
        self.reason = ""                    # why the helper stopped, once it has
        self.last_note = ""                 # the last step it reported while loading
        self._noted = 0.0                   # when it reported it
        self._on_note = None
        self._closing = False
        self._log = None
        self._reader = None
        self._first = queue.Queue()         # the helper's first answer: "ready", or why not
        self._boxes = {}                    # request number -> queue of its messages
        self._forgotten = {}                # request number -> what to do with its last message
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()

    @property
    def alive(self):
        return self.proc is not None and self.proc.poll() is None and not self.reason

    def _details(self):
        return f"Details are in logs/{self.log_path.name}." if self.log_path is not None else ""

    # ---- starting --------------------------------------------------------------------------
    def start(self, config, timeout=120.0, should_stop=None, on_note=None):
        """Start the helper and hand it `config`. Waits until it says it is ready and returns what it
        said (a dict). on_note(text) is called with each loading step the helper reports.
        Raises HelperError in plain words if it fails, if one step takes longer than `timeout` seconds,
        or if should_stop() turns True (the plugin is being switched off)."""
        should_stop = should_stop or (lambda: False)
        self._on_note = on_note
        command, extra = launch_command(self.python)
        env = dict(os.environ)
        env.update({"PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1", "PYTHONNOUSERSITE": "1",
                    "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})
        env.update(extra)
        env.update(self.env)
        errors = subprocess.DEVNULL
        if self.log_path is not None:
            try:
                self.log_path.parent.mkdir(parents=True, exist_ok=True)
                rotate(self.log_path)
                self._log = open(self.log_path, "ab")
                self._log.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} starting {self.name}: "
                                f"{' '.join(command)} {self.script} =====\n".encode("utf-8", "replace"))
                self._log.flush()
                errors = self._log
            except OSError:
                self._log = None
        try:
            self.proc = subprocess.Popen(
                command + [self.script] + self.args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=errors, env=env, cwd=str(Path(self.script).parent),
                creationflags=NO_WINDOW if os.name == "nt" else 0)
        except OSError as e:
            self._close_log()
            raise HelperError(f"The helper program could not be started with {self.python} ({e}).")
        self.command = list(command)
        RUNNING.add(self)
        self._reader = threading.Thread(target=self._read, name="helper:" + self.name, daemon=True)
        self._reader.start()
        try:
            self._send({"do": "setup", "config": config})
        except HelperError:
            pass                            # it stopped at once: the reason arrives in a moment
        began = time.monotonic()
        while True:
            try:
                msg = self._first.get(timeout=0.2)
            except queue.Empty:
                if should_stop():
                    self.close(wait=0)
                    raise HelperError("Stopped while loading.")
                if time.monotonic() - max(began, self._noted) > float(timeout):
                    self.close(wait=0)
                    if not self.last_note:
                        where = "It never reported starting up."
                    else:
                        where = f"It was at: {self.last_note.rstrip('.')}."
                    raise HelperError(f"The helper did not finish loading within {int(timeout)} seconds. "
                                      f"{where} {self._details()}".strip())
                continue
            if msg.get("ready"):
                info = dict(msg)
                info.pop("ready", None)
                return info
            self.close(wait=1.0)
            why = str(msg.get("error") or "The helper stopped while loading.")
            raise HelperError(why if msg.get("stopped") else (why + " " + self._details()).strip())

    # ---- asking -----------------------------------------------------------------------------
    def ask(self, do, **fields):
        """Send one request (the helper's handler named `do`). Returns its number, at once."""
        if not self.alive:
            raise HelperError(self.reason or "The helper program is not running.")
        rid = next(self._ids)
        with self._lock:
            self._boxes[rid] = queue.Queue()
        try:
            self._send(dict(fields, do=do, id=rid))
        except HelperError:
            with self._lock:
                self._boxes.pop(rid, None)
            raise
        return rid

    def stream(self, rid, timeout=60.0, should_stop=None):
        """Yield the helper's messages for request `rid` as they come, until it ends.
        timeout: the longest wait between two messages. Stops quietly once should_stop() is True."""
        inner = self._messages(rid, timeout, should_stop or (lambda: False), None)
        try:
            for msg in inner:
                if not msg.get("end"):
                    yield msg
        finally:
            inner.close()

    def result(self, rid, timeout=60.0, should_stop=None, abandon=None):
        """Wait for request `rid` to end and return its final message (a dict), or None if
        should_stop() turned True first. Then `abandon(final_message)` is called when it does end,
        for tidying up (for example deleting a sound file nobody will play)."""
        last = None
        for msg in self._messages(rid, timeout, should_stop or (lambda: False), abandon):
            last = msg
        return last if last is not None and last.get("end") else None

    def cancel(self, rid):
        """Tell the helper that request `rid` is no longer needed (it stops as soon as it can)."""
        if self.alive:
            try:
                self._send({"do": "cancel", "id": rid})
            except HelperError:
                pass

    def forget(self, rid, when_done=None):
        """Stop waiting for request `rid`. If given, when_done(final_message) is called once it ends."""
        last = None
        with self._lock:
            box = self._boxes.pop(rid, None)
            if box is not None:
                while True:
                    try:
                        msg = box.get_nowait()
                    except queue.Empty:
                        break
                    if msg.get("end"):
                        last = msg
                        break
                if last is None and when_done is not None and self.alive:
                    self._forgotten[rid] = when_done
        if last is not None and when_done is not None and not last.get("stopped"):
            self._call(when_done, last)

    def _messages(self, rid, timeout, should_stop, abandon):
        with self._lock:
            box = self._boxes.get(rid)
        if box is None:
            raise HelperError("That request is not known any more.")
        heard = time.monotonic()
        finished = False
        try:
            while True:
                if should_stop():
                    return
                try:
                    msg = box.get(timeout=0.05)
                except queue.Empty:
                    if timeout and time.monotonic() - heard > timeout:
                        raise HelperError(f"The helper did not answer for {int(timeout)} seconds.")
                    continue
                heard = time.monotonic()
                if msg.get("end"):
                    finished = True
                    if msg.get("error"):
                        raise HelperError(str(msg["error"]))
                    yield msg
                    return
                yield msg
        finally:
            if finished:
                with self._lock:
                    self._boxes.pop(rid, None)
            else:
                self.cancel(rid)
                self.forget(rid, abandon)

    # ---- closing ----------------------------------------------------------------------------
    def close(self, wait=2.0):
        """End the helper: ask it nicely, then make sure. Its memory (graphics card too) is freed."""
        proc = self.proc
        if proc is None:
            return
        self._closing = True
        if proc.poll() is None and wait > 0:
            try:
                self._send({"do": "quit"})
            except HelperError:
                pass
        try:
            proc.stdin.close()
        except (OSError, ValueError):
            pass
        if proc.poll() is None and wait > 0:
            try:
                proc.wait(wait)
            except subprocess.TimeoutExpired:
                pass
        if proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
            try:
                proc.wait(3)
            except subprocess.TimeoutExpired:
                pass
        reader = self._reader
        if reader is not None and reader is not threading.current_thread():
            reader.join(3)
        self._close_log()

    def _close_log(self):
        log, self._log = self._log, None
        if log is not None:
            try:
                log.close()
            except OSError:
                pass

    # ---- the pipes --------------------------------------------------------------------------
    def _send(self, msg):
        line = (json.dumps(msg, ensure_ascii=True) + "\n").encode("ascii")
        with self._write_lock:
            try:
                self.proc.stdin.write(line)
                self.proc.stdin.flush()
            except (OSError, ValueError, AttributeError):
                raise HelperError(self.reason or "The helper program is not running.")

    def _read(self):
        out = self.proc.stdout
        while True:
            try:
                line = out.readline()
            except (OSError, ValueError):
                line = b""
            if not line:
                break
            try:
                msg = json.loads(line.decode("utf-8", "replace"))
            except ValueError:
                continue
            if isinstance(msg, dict):
                self._route(msg)
        code = None
        try:
            code = self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        if self._closing:
            self.reason = "The helper program was closed."
        else:
            exit_code = f" (exit code {code})" if code is not None else ""
            self.reason = f"The helper program stopped unexpectedly{exit_code}. {self._details()}".strip()
        last = {"end": True, "error": self.reason, "stopped": True}
        self._first.put(last)
        with self._lock:
            boxes = list(self._boxes.values())
            self._forgotten.clear()
        for box in boxes:
            box.put(last)
        try:
            out.close()
        except OSError:
            pass

    def _route(self, msg):
        rid = msg.get("id")
        if rid is None and "note" in msg:
            self.last_note, self._noted = str(msg["note"]), time.monotonic()
            if self._on_note is not None:
                self._call(self._on_note, self.last_note)
            return
        if rid is None:
            self._first.put(msg)
            return
        done = None
        box = None
        with self._lock:
            if rid in self._forgotten:
                if not msg.get("end"):
                    return
                done = self._forgotten.pop(rid)
            else:
                box = self._boxes.get(rid)
        if done is not None:
            self._call(done, msg)
        elif box is not None:
            box.put(msg)

    def _call(self, fn, msg):
        try:
            fn(msg)
        except Exception:
            pass


# =============================================================================
#  The helper's side (runs inside the AI Python)
# =============================================================================
def serve(setup, handlers, check=None):
    """The helper program's main loop: answer PostHawk until told to quit. Never returns.

    setup(config) -> dict     loads the model; what it returns is sent back with "ready"
    handlers = {"name": fn}   fn(message, send, cancelled) -> dict or None, one request at a time
                              send(dict) sends a message at once (for example the next few words);
                              cancelled() turns True when PostHawk no longer needs the answer
    check() -> dict           optional: what `python helper_script.py --check` prints (a quick health check)

    Inside setup, call helper.note("Loading the model...") before each slow step: PostHawk shows it on
    the Plugins page, and only a single step that takes too long counts as stuck.
    """
    _use_ai_packages()
    channel = _private_output()
    inbox = _private_input()
    from .funnel import install_guard
    install_guard(report=_note)
    write = _writer(channel)
    _state["write"] = write
    if check is not None and "--check" in sys.argv[1:]:
        try:
            info = check()
        except Exception as e:
            info = {"ok": False, "error": _words(e)}
        write(info)
        _exit(0)
    work = queue.Queue()
    cancelled = set()
    threading.Thread(target=_listen, args=(inbox, work, cancelled), name="listen", daemon=True).start()
    note(f"The helper program is running (Python {sys.version.split()[0]}). Waiting for its settings...")
    first = work.get()
    if not first or first.get("do") != "setup":
        _exit(0)
    _note("Got the settings from PostHawk.")
    slow = float(os.environ.get("POSTHAWK_HELPER_STACK_SECONDS", "45") or 45)
    faulthandler.dump_traceback_later(slow, repeat=True, file=sys.stderr)  # a step this slow: log where it is
    try:
        info = setup(first.get("config") or {}) or {}
    except BaseException as e:              # SystemExit too: some libraries use it for errors
        traceback.print_exc()
        write({"error": _words(e)})
        _exit(1)
    faulthandler.cancel_dump_traceback_later()
    _note("Ready.")
    write(dict(info, ready=True))
    while True:
        msg = work.get()
        rid = msg.get("id")
        fn = handlers.get(msg.get("do"))
        if fn is None:
            write({"id": rid, "end": True, "error": f"The helper does not know how to '{msg.get('do')}'."})
        elif getattr(fn, "background", False):
            threading.Thread(target=_answer, args=(fn, msg, write, cancelled), name="request", daemon=True).start()
        else:
            _answer(fn, msg, write, cancelled)


def background(fn):
    """Mark a request handler to run on a thread of its own, so a long request (a stream of preview
    pictures, say) does not hold up the others. It must end soon after cancelled() turns True."""
    fn.background = True
    return fn


def _answer(fn, msg, write, cancelled):
    rid = msg.get("id")

    def send(fields):
        write(dict(fields, id=rid))
    try:
        result = fn(msg, send, lambda: rid in cancelled) or {}
        write(dict(result, id=rid, end=True))
    except Exception as e:
        traceback.print_exc()
        write({"id": rid, "end": True, "error": _words(e)})
    finally:
        cancelled.discard(rid)


_state = {"write": None}


def note(text):
    """Report a loading step to PostHawk (shown on the Plugins page) and to the helper's log."""
    _note(text)
    write = _state["write"]
    if write is not None:
        write({"note": str(text)})


def _use_ai_packages():
    """When PostHawk starts the real Python of an AI Python environment directly (see launch_command),
    it says where that environment keeps its packages. Make them importable, the way the environment would."""
    where = os.environ.get("POSTHAWK_AI_SITE", "")
    if where:
        import site
        site.addsitedir(where)


def _listen(source, work, cancelled):
    while True:
        try:
            line = source.readline()
        except (OSError, ValueError):
            line = b""
        if not line:
            _exit(0)                        # PostHawk closed or stopped: end now, giving the memory back
        try:
            msg = json.loads(line.decode("utf-8", "replace"))
        except ValueError:
            continue
        if not isinstance(msg, dict):
            continue
        do = msg.get("do")
        if do == "quit":
            _exit(0)
        elif do == "cancel":
            cancelled.add(msg.get("id"))
        else:
            work.put(msg)


def _set_std_handle(which, fd):
    """Windows: make the program's standard input (-10) or output (-11) point at file descriptor `fd`."""
    if os.name != "nt":
        return
    try:
        import ctypes
        import msvcrt
        kernel32 = ctypes.windll.kernel32
        kernel32.SetStdHandle.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
        kernel32.SetStdHandle(which & 0xFFFFFFFF, msvcrt.get_osfhandle(fd))
    except Exception:
        pass


def _private_output():
    """Keep the real output for PostHawk's messages only. Anything else that gets printed
    (by a library, say) goes to the helper's log file instead, so it can never garble a message."""
    fd = os.dup(1)
    os.dup2(2, 1)
    _set_std_handle(-11, 2)
    sys.stdout = sys.stderr
    return os.fdopen(fd, "wb")


def _private_input():
    """Keep the input pipe for PostHawk's messages only, out of sight of everything else in the helper;
    the standard input now points at nothing (NUL).

    Why: on Windows, while one thread waits on a pipe, any other thread that merely asks Windows about
    that pipe has to wait too. Many DLLs do exactly that to the standard input when they load (their
    C runtime starts up). So with the listener waiting for PostHawk's next message, loading numpy, and
    with it llama-cpp-python and kokoro-onnx, froze for good (found in the helper logs, 2026-11-14)."""
    fd = os.dup(0)
    nothing = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nothing, 0)
    os.close(nothing)
    _set_std_handle(-10, 0)
    return os.fdopen(fd, "rb")


def _writer(channel):
    lock = threading.Lock()

    def write(msg):
        data = (json.dumps(msg, ensure_ascii=True, default=str) + "\n").encode("ascii")
        with lock:
            try:
                channel.write(data)
                channel.flush()
            except (OSError, ValueError):
                _exit(0)                    # PostHawk is gone
    return write


def _note(text):
    try:
        print(time.strftime("%H:%M:%S ") + str(text), file=sys.stderr, flush=True)
    except Exception:
        pass


def _exit(code):
    try:
        sys.stderr.flush()
    except Exception:
        pass
    os._exit(code)
