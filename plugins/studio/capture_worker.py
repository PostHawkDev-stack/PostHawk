"""Screen and window capture for the Studio's "Screen or window" layers (used by studio_worker.py).
Runs in the AI Python with numpy. FFmpeg does the capturing, one FFmpeg for each such layer, and hands
over raw pictures (BGRA, already the layer's size) on its output:

    gfxcapture   Windows' own capture (Windows Graphics Capture, as OBS uses), in newer FFmpeg builds:
                 works for windows drawn by the graphics card (browsers, games), even behind other windows
    gdigrab      the older way, in every FFmpeg for Windows: a screen, or a window by its exact title
                 (windows drawn by the graphics card can come out black this way)

PostHawk asks FFmpeg once whether it has gfxcapture, and otherwise uses gdigrab (posthawk/screencap.py,
shared with vision plugins).
A capture nobody has drawn for a while (its layer was hidden, removed or resized, or another scene is
shown) is stopped; a capture that ends (its window closed) is tried again every few seconds.
"""
import subprocess
import threading
import time
from collections import deque

import numpy as np

from posthawk import desktop, screencap          # desktop: used by studio_worker.py, as capture_worker.desktop
from posthawk.screencap import NO_WINDOW, gdigrab_input, gfxcapture_input, has_gfxcapture   # noqa: F401

IDLE_STOP = 8.0                     # seconds without being drawn before a capture is stopped
RETRY = 3.0                         # seconds between tries when a capture cannot start


def capture_key(layer):
    """What makes two layers the same capture (the place does not matter; the size does)."""
    return tuple(layer.get(k) for k in ("source", "screen", "window", "cursor", "crop_left", "crop_top", "crop_right",
                                        "crop_bottom", "w", "h"))


REPEATED = "non monotonically increasing dts"     # FFmpeg's note when two pictures come with the same time
REPEAT_EVERY = 1000


class Capture:
    """One running capture: FFmpeg, and a thread keeping its newest picture."""

    def __init__(self, layer, ffmpeg, fps, log, plan=None):
        self.layer = dict(layer)
        self.w, self.h = int(layer["w"]), int(layer["h"])
        self.ffmpeg, self.fps, self.log = ffmpeg, fps, log
        self.custom = plan                  # for the tests: plan(capture, failed_with_gfx) instead of _plan
        self.frame = None
        self.frames = 0
        self.words = "starting..."
        self.problem = ""
        self.said_why = ""
        self.used = time.monotonic()
        self.running = True
        self.proc = None
        self.thread = threading.Thread(target=self._run, name="capture", daemon=True)
        self.thread.start()

    # ---- what to capture, and how ------------------------------------------------------------------
    def _plan(self, failed_with_gfx):
        """(FFmpeg's input arguments, how, what) for this layer, or a problem in plain words."""
        return screencap.plan(self.layer, self.ffmpeg, self.fps, failed_with_gfx)

    # ---- running FFmpeg ------------------------------------------------------------------------------
    def _run(self):
        failed_with_gfx = False
        while self.running:
            plan = self.custom(self, failed_with_gfx) if self.custom else self._plan(failed_with_gfx)
            if isinstance(plan, str):
                self.problem, self.words = plan, plan
                self._pause(RETRY)
                continue
            inputs, how, what = plan
            began, before = time.monotonic(), self.frames
            why = screencap.older_way_why(self.ffmpeg, failed_with_gfx) if how == "gdigrab" else ""
            if why and why != self.said_why and self.log:
                self.said_why = why
                self.log(f"capture of {what}: {why}.")
            last = self._capture(inputs, f"{what} ({how})" + (f". Note: {why}." if why else ""))
            if not self.running:
                break
            got = self.frames > before
            if how == screencap.WGC and not got and time.monotonic() - began < 10:
                failed_with_gfx = True                  # try the older way next time
            self.problem = f"{what}: capture stopped" + (f" ({last})" if last else "")
            self.words = self.problem
            self._pause(RETRY)

    def _capture(self, inputs, working):
        plan_words = ""
        command = [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", *inputs,
                   "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "bgra", "pipe:1"]
        lines = deque(maxlen=20)
        try:
            self.proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE, bufsize=0, creationflags=NO_WINDOW)
        except OSError as e:
            return f"FFmpeg could not start: {e}"
        threading.Thread(target=self._messages, args=(self.proc, lines), name="capture-messages",
                         daemon=True).start()
        size = self.w * self.h * 4
        out = self.proc.stdout
        while self.running:
            buf = bytearray(size)
            view, got = memoryview(buf), 0
            while got < size:
                n = out.readinto(view[got:])
                if not n:
                    break
                got += n
            if got < size:
                break
            self.frame = np.frombuffer(buf, np.uint8).reshape(self.h, self.w, 4)
            self.frames += 1
            if self.words != working:
                self.problem, self.words = "", working
        self._stop_process()
        if lines:
            plan_words = lines[-1][:200]
        return plan_words

    def _messages(self, proc, lines):
        repeats = 0
        for raw in iter(proc.stderr.readline, b""):
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                continue
            if REPEATED in line:                    # harmless, and many a second: written once, then counted
                repeats += 1
                if repeats == 1 and self.log:
                    self.log(f"capture: {line} (harmless: two pictures came with the same time; more of these "
                             f"are counted, not written)")
                elif repeats % REPEAT_EVERY == 0 and self.log:
                    self.log(f"capture: {repeats} pictures so far came with the same time as the one before "
                             "(harmless)")
                continue
            lines.append(line)
            if self.log:
                self.log(f"capture: {line}")

    def _stop_process(self):
        proc, self.proc = self.proc, None
        if proc is not None and proc.poll() is None:
            proc.kill()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                pass

    def _pause(self, seconds):
        end = time.monotonic() + seconds
        while self.running and time.monotonic() < end:
            time.sleep(0.1)

    def stop(self):
        self.running = False
        self._stop_process()


class Captures:
    """All captures, started when a layer is first drawn and stopped when no longer drawn."""

    def __init__(self, ffmpeg, fps, log=None, plan=None):
        self.ffmpeg, self.fps, self.log, self.plan = ffmpeg, int(fps), log, plan
        self.running = {}
        self.lock = threading.Lock()

    def frame(self, layer):
        """The newest picture for this layer (premultiplied BGRA, the layer's size), or None for now."""
        key = capture_key(layer)
        with self.lock:
            cap = self.running.get(key)
            if cap is None:
                cap = self.running[key] = Capture(layer, self.ffmpeg, self.fps, self.log, self.plan)
            cap.used = time.monotonic()
        return cap.frame

    def tidy(self):
        """Stop the captures no layer has drawn for a while."""
        now = time.monotonic()
        with self.lock:
            idle = [k for k, cap in self.running.items() if now - cap.used > IDLE_STOP]
            stopping = [self.running.pop(k) for k in idle]
        for cap in stopping:
            cap.stop()

    def states(self):
        """(words, problem) of each capture in use, for the line under the preview."""
        with self.lock:
            return [(cap.words, cap.problem) for cap in self.running.values()]

    def stop(self):
        with self.lock:
            caps, self.running = list(self.running.values()), {}
        for cap in caps:
            cap.stop()
