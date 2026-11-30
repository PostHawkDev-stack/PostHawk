"""The intro: the ouroboros turning in flames for five seconds, when PostHawk opens.

Its pictures are in assets/intro.zip (open it like any zip file to look at them): 000.png, 001.png and so on,
and intro.json, which says how many are shown each second. Python's own window toolkit shows PNG pictures by
itself, so nothing else is needed and nothing is installed.

The intro covers the window while it plays, then takes itself away. A click or any key ends it early, and
Settings has a switch for it. If the file is missing or damaged, PostHawk simply opens without it.

Standard library only.
"""
import base64
import json
import time
import tkinter as tk
import tkinter.font as tkfont
import zipfile
import zlib

BLACK = "#000000"
HINT = "Click or press any key to skip"
HINT_COLOUR = "#6A6A6A"
MAX_SECONDS = 12                    # a file that claims to be longer, larger or bigger than these is not played
MAX_FRAMES = 600
MAX_SIDE = 1200
MAX_FRAME_BYTES = 4_000_000
NAME_FROM, NAME_BY = 0.66, 0.84     # the name appears between these parts of the way through
OUT_FROM = 0.94                     # and leaves with the last pictures, which fade to black
PROBLEMS = (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile, zlib.error, tk.TclError)


class Frames:
    """The intro's pictures, read from its zip file one at a time."""

    def __init__(self, path):
        self.zip = zipfile.ZipFile(path)
        try:
            about = json.loads(self.zip.read("intro.json").decode("utf-8"))
            self.fps = float(about["fps"])
            self.names = sorted(i.filename for i in self.zip.infolist()
                                if i.filename.lower().endswith(".png") and "/" not in i.filename)
            sizes = {i.filename: i.file_size for i in self.zip.infolist()}
            if not 1 <= self.fps <= 60:
                raise ValueError(f"{self.fps} pictures a second")
            if not 1 <= len(self.names) <= MAX_FRAMES or len(self.names) / self.fps > MAX_SECONDS:
                raise ValueError(f"{len(self.names)} pictures at {self.fps} a second")
            if any(sizes[name] > MAX_FRAME_BYTES for name in self.names):
                raise ValueError("a picture is too large")
            head = self._read(0)[:24]
            if head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
                raise ValueError("the first picture is not a PNG")
            self.width, self.height = int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
            if not (16 <= self.width <= MAX_SIDE and 16 <= self.height <= MAX_SIDE):
                raise ValueError(f"pictures of {self.width} x {self.height}")
        except Exception:
            self.zip.close()
            raise
        self.count = len(self.names)
        self.seconds = self.count / self.fps

    def _read(self, index):
        return self.zip.read(self.names[index])

    def picture(self, index):
        """Picture number index as base64 text, the form the window toolkit takes."""
        return base64.b64encode(self._read(index)).decode("ascii")

    def close(self):
        try:
            self.zip.close()
        except OSError:
            pass


class Intro:
    """Plays the intro over everything in `root`. Raises one of PROBLEMS if it cannot start (the caller then
    just carries on). done() is called once it is over, however it ended."""

    def __init__(self, root, path, name, theme, done=None, clock=time.monotonic):
        self.root, self.done, self.clock = root, done, clock
        self.frames = Frames(path)
        self.over = False
        self.started = None             # the clock's time at the first picture
        self.shown = -1
        self.grey = -1
        self.timer = None
        self.cover = None
        try:
            self.cover = tk.Frame(root, bg=BLACK)
            self.cover.place(x=0, y=0, relwidth=1, relheight=1)
            self.cover.lift()
            middle = tk.Frame(self.cover, bg=BLACK)
            middle.place(relx=0.5, rely=0.5, anchor="center")
            self.photo = tk.PhotoImage(master=self.cover, data=self.frames.picture(0))
            self.picture = tk.Label(middle, image=self.photo, bg=BLACK, bd=0, highlightthickness=0)
            self.picture.pack()
            self.font = tkfont.Font(root=root, family=theme.big.actual("family"), size=theme.size + 11, weight="bold")
            self.name = tk.Label(middle, text=name, bg=BLACK, fg=BLACK, font=self.font)
            self.name.pack(pady=(6, 0))
            self.hint = tk.Label(self.cover, text=HINT, bg=BLACK, fg=HINT_COLOUR, font=theme.small)
            self.hint.place(relx=0.5, rely=1.0, anchor="s", y=-14)
            for widget in (self.cover, middle, self.picture, self.name, self.hint):
                widget.bind("<Button-1>", self.skip)
            self.cover.bind("<Key>", self.skip)
            self.cover.focus_set()
            self.shown = 0
            self.timer = root.after(40, self.tick)
        except Exception:
            self._clear()
            raise

    def tick(self):
        """Show the picture that is due now, and come back for the next one."""
        if self.timer is not None:      # called by hand (the tests do): the call that was waiting is not needed
            try:
                self.root.after_cancel(self.timer)
            except tk.TclError:
                pass
            self.timer = None
        if self.over:
            return
        now = self.clock()
        if self.started is None:
            self.started = now          # the clock starts with the window's first quiet moment, not before
        index = int((now - self.started) * self.frames.fps + 1e-6)
        if index >= self.frames.count:
            self.finish()
            return
        try:
            if index != self.shown:     # a late picture is skipped, so the intro always takes the same time
                self.photo.configure(data=self.frames.picture(index))
                self.shown = index
            self._name((now - self.started) / self.frames.seconds)
        except PROBLEMS:
            self.finish()
            return
        wait = (index + 1) / self.frames.fps - (self.clock() - self.started)
        self.timer = self.root.after(max(1, int(wait * 1000)), self.tick)

    def _name(self, part):
        """The name under the picture: from black to white, and back to black with the last pictures."""
        level = min(max((part - NAME_FROM) / (NAME_BY - NAME_FROM), 0.0), 1.0)
        level *= min(max((1.0 - part) / (1.0 - OUT_FROM), 0.0), 1.0)
        grey = int(round(255 * level))
        if grey != self.grey:
            self.grey = grey
            self.name.configure(fg=f"#{grey:02X}{grey:02X}{grey:02X}")

    def skip(self, event=None):
        self.finish()

    def finish(self):
        if self.over:
            return
        self._clear()
        try:
            self.root.focus_set()
        except tk.TclError:
            pass
        if self.done is not None:
            self.done()

    def stop(self):
        """End it without a word (the window is closing)."""
        self._clear()

    def _clear(self):
        self.over = True
        if self.timer is not None:
            try:
                self.root.after_cancel(self.timer)
            except tk.TclError:
                pass
            self.timer = None
        self.frames.close()
        if self.cover is not None:
            try:
                self.cover.destroy()
            except tk.TclError:
                pass
        self.photo = self.font = None
