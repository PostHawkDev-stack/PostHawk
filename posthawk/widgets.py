"""Building blocks for the window: buttons, switches, scrolling lists.

They are drawn by PostHawk itself from the simplest parts of tkinter (the
window toolkit that comes with Python), so they look the same on every
computer and always follow the theme: black background, white text.
"""
import collections
import tkinter as tk
import tkinter.font as tkfont

FAMILIES = ["Segoe UI", "SF Pro Text", "Helvetica Neue", "Noto Sans", "DejaVu Sans", "Arial", "Helvetica"]


def mix(a, b, t):
    """Blend colour a toward colour b by t (0..1). Colours look like '#RRGGBB'."""
    pa = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    pb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02X}" for x, y in zip(pa, pb))


class Theme:
    """The colours and letter sizes, read from settings.json."""

    def __init__(self, settings):
        t = settings.get("theme")
        self.bg, self.fg, self.soft, self.line = t["background"], t["text"], t["soft"], t["line"]
        self.field, self.hover = t["field"], t["hover"]
        self.good, self.warn, self.bad, self.star, self.danger = t["good"], t["warn"], t["bad"], t["star"], t["danger"]
        self.size = int(settings.get("text_size", 11))
        self.font = self.bold = self.big = self.small = None

    def make_fonts(self):
        """Needs the window to exist first."""
        try:
            have = set(tkfont.families())
        except tk.TclError:
            have = set()
        family = next((f for f in FAMILIES if f in have), "Helvetica")
        self.font = tkfont.Font(family=family, size=self.size)
        self.bold = tkfont.Font(family=family, size=self.size, weight="bold")
        self.big = tkfont.Font(family=family, size=self.size + 5, weight="bold")
        self.small = tkfont.Font(family=family, size=max(self.size - 2, 7))

    def set_size(self, size):
        """Every piece of text follows at once, because they all share these four fonts."""
        self.size = min(max(int(size), 8), 24)
        self.font.configure(size=self.size)
        self.bold.configure(size=self.size)
        self.big.configure(size=self.size + 5)
        self.small.configure(size=max(self.size - 2, 7))


class HawkButton(tk.Label):
    """A flat button. style: 'plain' (dark), 'main' (white, for the main action), 'danger' (red)."""

    def __init__(self, parent, theme, text, command=None, style="plain", small=False):
        super().__init__(parent, text=text, font=theme.small if small else theme.font,
                         padx=8 if small else 14, pady=3 if small else 6, cursor="hand2",
                         highlightthickness=1, takefocus=1)
        self.theme = theme
        self.command = command
        self.style = style
        self.enabled = True
        self._inside = False
        self.bind("<Button-1>", self._click)
        self.bind("<Return>", self._click)
        self.bind("<space>", self._click)
        self.bind("<Enter>", lambda e: self._hover(True))
        self.bind("<Leave>", lambda e: self._hover(False))
        self._paint()

    def _colours(self):
        t = self.theme
        if not self.enabled:
            return t.bg, t.line, t.line
        if self.style == "main":
            return (mix(t.fg, t.bg, 0.15) if self._inside else t.fg), t.bg, t.fg
        if self.style == "danger":
            return (mix(t.danger, "#FFFFFF", 0.18) if self._inside else t.danger), "#FFFFFF", t.danger
        return (t.hover if self._inside else t.field), t.fg, t.line

    def _paint(self):
        bg, fg, edge = self._colours()
        self.configure(bg=bg, fg=fg, highlightbackground=edge, highlightcolor=self.theme.fg,
                       cursor="hand2" if self.enabled else "arrow")

    def _hover(self, inside):
        self._inside = inside
        self._paint()

    def _click(self, event=None):
        if self.enabled:
            self.focus_set()            # so a typing box you were in notices you left it (and saves)
        self.invoke()

    def invoke(self):
        """Press the button (also used by the tests)."""
        if self.enabled and self.command is not None:
            self.command()

    def enable(self, yes=True):
        self.enabled = bool(yes)
        self._paint()

    def set_text(self, text):
        self.configure(text=text)

    def restyle(self, style):
        self.style = style
        self._paint()


class Switch(HawkButton):
    """An ON / OFF switch. Calls command(new_value) when flipped."""

    def __init__(self, parent, theme, value=False, command=None):
        self.value = bool(value)
        self.on_flip = command
        super().__init__(parent, theme, "ON" if value else "OFF", command=self._flip,
                         style="main" if value else "plain", small=True)
        self.configure(width=4)

    def _flip(self):
        self.set(not self.value)
        if self.on_flip is not None:
            self.on_flip(self.value)

    def set(self, value):
        self.value = bool(value)
        self.configure(text="ON" if self.value else "OFF")
        self.restyle("main" if self.value else "plain")

    def get(self):
        return self.value


class Choice(tk.Frame):
    """Pick one of a few options (a row of buttons; the chosen one is white)."""

    def __init__(self, parent, theme, options, value, command=None):
        super().__init__(parent, bg=theme.bg)
        self.command = command
        self.value = value
        self.buttons = {}
        for val, label in options:
            b = HawkButton(self, theme, label, command=lambda v=val: self.pick(v), small=True)
            b.pack(side="left", padx=(0, 4))
            self.buttons[val] = b
        self._paint()

    def _paint(self):
        for val, b in self.buttons.items():
            b.restyle("main" if val == self.value else "plain")

    def pick(self, value):
        if value in self.buttons and value != self.value:
            self.value = value
            self._paint()
            if self.command is not None:
                self.command(value)

    def set(self, value):
        self.value = value
        self._paint()

    def get(self):
        return self.value


class Dot(tk.Canvas):
    """A small status light."""

    def __init__(self, parent, theme, colour=None):
        super().__init__(parent, width=14, height=14, bg=theme.bg, highlightthickness=0, bd=0)
        self._item = self.create_oval(2, 2, 12, 12, fill=colour or theme.line, outline="")

    def set(self, colour):
        self.itemconfigure(self._item, fill=colour)


class Fader(tk.Canvas):
    """A volume slider with a level meter above it (the Studio's sound mixer).

    The meter: how loud it is now (the bar, by its average) and its loudest moment (the thin line), from
    -60 dB at the left to 0 dB (the loudest possible) at the right; red when it reaches the top.
    The slider: 0 to 200 %, with 100 % (as it comes) in the middle. Click or drag to set it; the mouse
    wheel moves it 5 % at a time. on_move(value) is called while it moves, on_done(value) once let go."""
    LOW_DB = -60.0

    def __init__(self, parent, theme, value=100, on_move=None, on_done=None, width=260):
        super().__init__(parent, width=width, height=30, bg=theme.bg, highlightthickness=0, bd=0, cursor="hand2")
        self.theme, self.w = theme, int(width)
        self.on_move, self.on_done = on_move, on_done
        self.value = self._clamp(value)
        self.enabled = True
        self.create_rectangle(0, 3, self.w, 11, fill=theme.field, outline=theme.line)
        self._bar = self.create_rectangle(0, 3, 0, 11, fill=theme.good, outline="")
        self._peak = self.create_rectangle(0, 2, 0, 12, fill=theme.fg, outline="")
        self.create_rectangle(0, 19, self.w, 22, fill=theme.line, outline="")
        self._fill = self.create_rectangle(0, 19, 0, 22, fill=theme.soft, outline="")
        middle = self._x(100)
        self.create_rectangle(middle - 1, 16, middle + 1, 25, fill=theme.line, outline="")
        self._knob = self.create_rectangle(0, 14, 8, 28, fill=theme.fg, outline="")
        self.bind("<Button-1>", self._press)
        self.bind("<B1-Motion>", self._press)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<MouseWheel>", self._wheel)
        self._draw()

    @staticmethod
    def _clamp(value):
        try:
            return int(min(max(round(float(value)), 0), 200))
        except (TypeError, ValueError):
            return 100

    def _x(self, value):
        return 4 + (self.w - 8) * value / 200.0

    def _draw(self):
        x = self._x(self.value)
        self.coords(self._fill, 0, 19, x, 22)
        self.coords(self._knob, x - 4, 14, x + 4, 28)
        self.itemconfigure(self._knob, fill=self.theme.fg if self.enabled else self.theme.line)

    def set(self, value):
        self.value = self._clamp(value)
        self._draw()

    def get(self):
        return self.value

    def enable(self, yes=True):
        self.enabled = bool(yes)
        self._draw()

    def show_level(self, level):
        """[peak dB, average dB] from the sound mixer, or None for no sound at all."""
        if not level:
            peak = average = self.LOW_DB
        else:
            peak, average = float(level[0]), float(level[1])

        def at(value):
            return self.w * min(max((value - self.LOW_DB) / -self.LOW_DB, 0.0), 1.0)
        self.coords(self._bar, 0, 3, at(average), 11)
        self.itemconfigure(self._bar, fill=self.theme.bad if peak >= -1.0 else self.theme.good)
        x = at(peak)
        self.coords(self._peak, max(0.0, x - 1), 2, x + 1 if peak > self.LOW_DB else 0, 12)

    def _value_at(self, x):
        return self._clamp((float(x) - 4) / max(1, self.w - 8) * 200.0)

    def _press(self, event):
        if not self.enabled:
            return
        self.set(self._value_at(event.x))
        if self.on_move is not None:
            self.on_move(self.value)

    def _release(self, event):
        if self.enabled and self.on_done is not None:
            self.on_done(self.value)

    def _wheel(self, event):
        if not self.enabled:
            return
        self.set(self.value + (5 if getattr(event, "delta", 0) > 0 else -5))
        if self.on_done is not None:
            self.on_done(self.value)


class ThinScrollbar(tk.Canvas):
    """A slim scrollbar that follows the theme. Drag the bar, or click above/below it."""

    def __init__(self, parent, theme, command=None):
        super().__init__(parent, width=10, bg=theme.bg, highlightthickness=0, bd=0)
        self.theme = theme
        self.command = command
        self._first, self._last = 0.0, 1.0
        self._grab = 0.0
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<Button-1>", self._press)
        self.bind("<B1-Motion>", self._drag)

    def set(self, first, last):
        """Called by the list it belongs to: which part (0..1) is visible."""
        self._first, self._last = float(first), float(last)
        self._draw()

    def _draw(self):
        self.delete("all")
        if self._last - self._first >= 0.999:
            return                              # everything fits: no bar needed
        h = max(self.winfo_height(), 1)
        top = int(h * self._first)
        bottom = max(int(h * self._last), top + 24)
        self.create_rectangle(2, top, 8, bottom, fill=self.theme.line, outline="")

    def _press(self, event):
        h = max(self.winfo_height(), 1)
        where = event.y / h
        if self._first <= where <= self._last:
            self._grab = where - self._first        # grabbed the bar itself
        elif self.command is not None:
            self._grab = (self._last - self._first) / 2
            self.command("moveto", max(0.0, where - self._grab))

    def _drag(self, event):
        if self.command is not None:
            h = max(self.winfo_height(), 1)
            self.command("moveto", max(0.0, event.y / h - self._grab))


class Feed(tk.Frame):
    """A read-only scrolling list of text lines (chat, logs). Old lines fall off the top."""

    def __init__(self, parent, theme, max_lines=400, height=5):
        super().__init__(parent, bg=theme.bg, highlightthickness=1, highlightbackground=theme.line)
        self.max_lines = max_lines
        self.box = tk.Text(self, bg=theme.bg, fg=theme.fg, font=theme.font, wrap="word", state="disabled",
                           bd=0, highlightthickness=0, padx=10, pady=8, height=height, width=20, cursor="arrow",
                           takefocus=0, insertbackground=theme.fg, selectbackground=theme.hover,
                           selectforeground=theme.fg, inactiveselectbackground=theme.hover,
                           spacing1=1, spacing3=3)
        self.bar = ThinScrollbar(self, theme, command=self.box.yview)
        self.box.configure(yscrollcommand=self.bar.set)
        self.bar.pack(side="right", fill="y")
        self.box.pack(side="left", fill="both", expand=True)
        for name, colour in (("soft", theme.soft), ("star", theme.star), ("good", theme.good),
                             ("warn", theme.warn), ("bad", theme.bad)):
            self.box.tag_configure(name, foreground=colour)
        self.box.tag_configure("bold", font=theme.bold)
        self.box.tag_configure("big", font=theme.big, spacing1=10, spacing3=6)

    def add(self, line, tag=None):
        at_bottom = self.box.yview()[1] >= 0.98     # only follow new lines if the user has not scrolled up
        self.box.configure(state="normal")
        try:
            self._insert(line, tag)
            lines = int(self.box.index("end-1c").split(".")[0])
            if lines > self.max_lines + 1:
                self.box.delete("1.0", f"{lines - self.max_lines}.0")
        finally:
            self.box.configure(state="disabled")
        if at_bottom:
            self.box.see("end")

    def _insert(self, line, tag):
        try:
            if tag:
                self.box.insert("end", line + "\n", tag)
            else:
                self.box.insert("end", line + "\n")
        except tk.TclError:
            # Some older systems cannot draw certain emoji; show the line without them rather than nothing.
            plain = "".join(ch if ord(ch) < 0x10000 else "?" for ch in line)
            self.box.insert("end", plain + "\n")

    def clear(self):
        self.box.configure(state="normal")
        self.box.delete("1.0", "end")
        self.box.configure(state="disabled")

    def set_lines(self, lines):
        """Replace everything. lines: [(text, tag or None)]"""
        self.box.configure(state="normal")
        try:
            self.box.delete("1.0", "end")
            for line, tag in lines:
                self._insert(line, tag)
        finally:
            self.box.configure(state="disabled")

    def text(self):
        return self.box.get("1.0", "end-1c")


# How often the window's own size-answering code has run, since PostHawk started. Read by run_tests.py when a
# group of checks is stuck (2026-12-03: the window's group, inside the toolkit's update(), and nothing to say
# whether the page was going round in circles). Counting costs nothing; nothing in PostHawk reads these.
COUNTS = {"rounds": 0, "rewraps": 0, "fits": 0, "refits": 0, "held": 0}
# The last size changes the window's own code answered, newest last: which piece of the window (its name inside
# the toolkit, never its words), and the sizes it was told and held. Written down with the counts above when a
# group of checks is stuck, so that a window going round in circles shows which pieces are passing it on.
TRAIL = collections.deque(maxlen=48)


def _noted(what, widget, event=None, **more):
    try:
        told = (f"told {event.width}x{event.height} at {event.x},{event.y}" if event is not None else "asked")
        TRAIL.append(f"{what} {str(widget)[-46:]}: {told}" + "".join(f", {k} {v}" for k, v in more.items()))
    except Exception:                               # writing a note must never get in the window's way
        pass


class Scroller(tk.Frame):
    """A page that scrolls up and down. Put things in `.body`."""

    def __init__(self, parent, theme):
        super().__init__(parent, bg=theme.bg)
        self.canvas = tk.Canvas(self, bg=theme.bg, highlightthickness=0, bd=0)
        self.bar = ThinScrollbar(self, theme, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.bar.set)
        self.bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.body = tk.Frame(self.canvas, bg=theme.bg)
        self._window = self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self._sized = False             # has the window told this page a real width yet?
        self._held = None               # the width the page is held at until it has
        self.body.bind("<Configure>", self._body_changed)
        self.canvas.bind("<Configure>", self._canvas_changed)

    def _hold_width(self):
        """Until the window has told this page how wide it is (a window that is not on the screen never does: the
        checks' hidden one; or the moment before a page is first shown), hold the page at the width it asks for
        now, once. A page left to take whatever width its contents ask for can go round in circles: its wrapped
        paragraphs ask for a width that depends on how they were wrapped, and they are wrapped to the width they
        get (2026-12-03: the Internet page, 802 and 832 pixels in turn, about 72 times a second, for as long
        as it was looked at). A held width cannot answer back."""
        if self._sized or self._held is not None:
            return
        wide = self.body.winfo_reqwidth()
        if wide <= 1:
            return                      # nothing in it has been measured yet: asked again at its next change
        self._held = wide
        COUNTS["held"] += 1
        _noted("held at its own width", self.body, None, width=wide)
        self.canvas.itemconfigure(self._window, width=wide)

    def _body_changed(self, event):
        self._hold_width()
        box = self.canvas.bbox("all")
        _noted("scroll area by body", self.body, event, box=box)
        if box:
            self.canvas.configure(scrollregion=box)

    def _canvas_changed(self, event):
        _noted("scroll width by canvas", self.canvas, event)
        if event.width <= 1:            # not a real width (a window that is not on the screen, or made tiny)
            self._hold_width()
            return
        self._sized = True
        self.canvas.itemconfigure(self._window, width=event.width)

    def wheel(self, steps):
        self.canvas.yview_scroll(steps, "units")

    def can_scroll(self):
        """True when there is more than fits: something below or above what is shown."""
        try:
            first, last = self.canvas.yview()
        except Exception:
            return True
        return float(last) - float(first) < 0.999

    def empty(self):
        for child in self.body.winfo_children():
            child.destroy()


class FitScroller(Scroller):
    """A whole page: it fills the window when everything fits (lists stretch as before), and scrolls up and down
    when the window is too short for it (a smaller screen, or a window not maximised). Put things in `.body`."""

    def __init__(self, parent, theme):
        super().__init__(parent, theme)
        self._size = (0, 0)

    def _canvas_changed(self, event):
        self._size = (event.width, event.height)
        if event.width > 1 and event.height > 1:
            self._sized = True          # and it stays so: a window made tiny for a moment keeps its page as it was
        self.fit(event, "canvas")

    def _body_changed(self, event):
        self.fit(event, "body")

    def fit(self, event=None, who="tick"):
        """Size the page to the window, or to what its contents need if that is taller. Called when the window
        changes, and once a second (contents that grow do not always say so)."""
        COUNTS["fits"] += 1
        width, height = self._size
        if width <= 1 or height <= 1:
            self._hold_width()          # the window has not said how big it is: the page must not size itself
            return
        needs = self.body.winfo_reqheight()
        tall = max(height, needs)
        _noted("fit by " + who, self.body if who != "canvas" else self.canvas, event, window=f"{width}x{height}",
               needs=needs, fitted=getattr(self, "_fitted", None))
        if getattr(self, "_fitted", None) != (width, tall):
            COUNTS["refits"] += 1
            self._fitted = (width, tall)
            self.canvas.itemconfigure(self._window, width=width, height=tall)
            self.canvas.configure(scrollregion=(0, 0, width, tall))


class Field(tk.Entry):
    """A one-line typing box in theme colours. secret=True shows * instead of the letters."""

    def __init__(self, parent, theme, value="", width=20, secret=False):
        super().__init__(parent, bg=theme.field, fg=theme.fg, insertbackground=theme.fg, relief="flat", bd=0,
                         highlightthickness=1, highlightbackground=theme.line, highlightcolor=theme.fg,
                         font=theme.font, width=width, selectbackground=theme.hover, selectforeground=theme.fg,
                         show="*" if secret else "")
        self.put(value)

    def put(self, value):
        self.delete(0, "end")
        self.insert(0, str(value))

    def value(self):
        return self.get().strip()


class TextBox(tk.Frame):
    """A typing box for several lines, in theme colours. on_change(text) is called as the user types."""

    def __init__(self, parent, theme, value="", height=3, width=40, on_change=None):
        super().__init__(parent, bg=theme.field, highlightthickness=1, highlightbackground=theme.line)
        self.box = tk.Text(self, bg=theme.field, fg=theme.fg, insertbackground=theme.fg, font=theme.font,
                           wrap="word", bd=0, highlightthickness=0, padx=8, pady=6, height=height, width=width,
                           undo=True, selectbackground=theme.hover, selectforeground=theme.fg,
                           inactiveselectbackground=theme.hover)
        self.bar = ThinScrollbar(self, theme, command=self.box.yview)
        self.bar.configure(height=1)        # let the typing box decide the height (a canvas asks for a lot)
        self.box.configure(yscrollcommand=self.bar.set)
        self.bar.pack(side="right", fill="y")
        self.box.pack(side="left", fill="both", expand=True)
        self.on_change = on_change
        self.box.bind("<KeyRelease>", self._typed)
        self.put(value)

    def _typed(self, event=None):
        if self.on_change:
            self.on_change(self.value())

    def put(self, value):
        self.box.delete("1.0", "end")
        self.box.insert("1.0", str(value))
        self._typed()

    def value(self):
        return self.box.get("1.0", "end-1c").strip()


class Preview(tk.Frame):
    """A picture of the stream as the Studio draws it (PNG pictures, which Tk shows by itself), or, while
    the Studio is off, an outline of the scene's layers. shrink=2 shows the picture at half size."""

    def __init__(self, parent, theme, width, height, shrink=1, idle=""):
        super().__init__(parent, bg=theme.bg)
        self.theme, self.width, self.height, self.shrink, self.idle = theme, width, height, shrink, idle
        self.canvas = tk.Canvas(self, width=width, height=height, bg="#000000", highlightthickness=1,
                                highlightbackground=theme.line)
        self.canvas.pack()
        self.photo = self.shown = None
        self.live = False
        self.outline = []
        self.chosen = []
        self.picture = self.canvas.create_image(0, 0, anchor="nw", state="hidden")
        self.words = self.canvas.create_text(width // 2, height // 2, text=idle, fill=theme.soft, font=theme.small,
                                             width=width - 24, justify="center")

    def show(self, png):
        """Show a picture: base64 PNG text, as the Studio sends it."""
        if self.photo is None:
            self.photo = tk.PhotoImage(master=self, data=png)
        else:
            self.photo.configure(data=png)
        self.shown = self.photo if self.shrink == 1 else self.photo.subsample(self.shrink)
        self.canvas.itemconfigure(self.picture, image=self.shown, state="normal")
        self.canvas.itemconfigure(self.words, state="hidden")
        self._clear_outline()
        self.live = True

    def layout(self, layers, size, words=None):
        """No live picture: draw where each visible layer of the scene sits (colour layers in their colour)."""
        self.live = False
        self.canvas.itemconfigure(self.picture, state="hidden")
        self._clear_outline()
        fx, fy = self.width / size[0], self.height / size[1]
        for layer in layers:
            if not layer.get("visible", True):
                continue
            box = (layer["x"] * fx, layer["y"] * fy, (layer["x"] + layer["w"]) * fx, (layer["y"] + layer["h"]) * fy)
            if layer["kind"] == "color":
                self.outline.append(self.canvas.create_rectangle(*box, fill=layer["color"], outline=""))
            else:
                self.outline.append(self.canvas.create_rectangle(*box, outline=self.theme.soft, dash=(3, 3)))
                self.outline.append(self.canvas.create_text(box[0] + 6, box[1] + 4, text=layer["name"], anchor="nw",
                                                            fill=self.theme.fg, font=self.theme.small))
        self.canvas.itemconfigure(self.words, text=self.idle if words is None else words, state="normal")
        self.canvas.tag_raise(self.words)

    def select(self, box):
        """Mark the chosen layer (box in preview pixels): a white frame with a small square at its bottom right
        corner, which is what you drag to change its size. None takes the mark away."""
        for item in self.chosen:
            self.canvas.delete(item)
        self.chosen = []
        if box is None:
            return
        x0, y0, x1, y1 = box
        self.chosen.append(self.canvas.create_rectangle(x0, y0, x1, y1, outline="#ffffff", width=2))
        self.chosen.append(self.canvas.create_rectangle(x1 - 5, y1 - 5, x1 + 5, y1 + 5, fill="#ffffff",
                                                        outline="#000000"))

    def _clear_outline(self):
        for item in self.outline:
            self.canvas.delete(item)
        self.outline = []


def label(parent, theme, text, kind="normal", **kw):
    """Plain text. kind: normal | soft | bold | big | small | title (small grey capitals for section names)"""
    font = {"bold": theme.bold, "big": theme.big, "small": theme.small, "title": theme.small}.get(kind, theme.font)
    colour = theme.soft if kind in ("soft", "small", "title") else theme.fg
    return tk.Label(parent, text=text, bg=theme.bg, fg=colour, font=font, anchor="w", justify="left", **kw)


def para(parent, theme, text, kind="soft"):
    """Text that wraps to the width it is given. Always pack it with fill='x'."""
    lab = label(parent, theme, text, kind, wraplength=600)

    def rewrap(e):
        COUNTS["rewraps"] += 1
        was, wanted = lab.cget("wraplength"), max(e.width - 6, 120)
        _noted("rewrap", lab, e, wrap_was=was)
        if str(was) != str(wanted):         # told of a move, or of the size it already has: nothing to redo
            lab.configure(wraplength=wanted)
    lab.bind("<Configure>", rewrap)
    return lab


def hline(parent, theme):
    return tk.Frame(parent, bg=theme.line, height=1)
