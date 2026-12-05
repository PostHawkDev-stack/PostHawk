"""A stand-in for tkinter (the window toolkit), used ONLY by the tests.

Why it exists: the window tests should run on machines that have no screen
(a build server, a container). This stand-in draws nothing. What it does do is
be STRICT about the mistakes that would crash or silently break the real thing:

  * an option a widget does not have (real tkinter: 'unknown option "-foo"')
  * a colour, cursor, anchor or state that does not exist
  * mixing pack() and grid() inside the same container
  * using a widget after it was destroyed
  * touching the window from any thread but the main one
  * typing into a read-only text box (real tkinter silently ignores it)

On a normal PC the tests use the real tkinter instead (see tests/test_window.py).
The option lists below follow Tk 8.6, the version that ships with Python on Windows.
"""
import base64
import binascii
import re
import os
import sys
import threading
import time
import types

TkVersion = 8.6
TclVersion = 8.6
END = "end"
IS_STAND_IN = True


class TclError(Exception):
    pass


_default_root = None
_COLOUR = re.compile(r"^#(?:[0-9A-Fa-f]{3}|[0-9A-Fa-f]{6})$")
_NAMED = {"white", "black", "red", "green", "blue", "gray", "grey", "yellow", "orange", "systembuttonface"}
_ALIASES = {"bg": "background", "fg": "foreground", "bd": "borderwidth"}
_COLOUR_OPTS = {"background", "foreground", "highlightbackground", "highlightcolor", "insertbackground",
                "selectbackground", "selectforeground", "inactiveselectbackground", "activebackground",
                "activeforeground", "disabledforeground", "disabledbackground", "readonlybackground"}
_NUMBER_OPTS = {"borderwidth", "highlightthickness", "width", "height", "padx", "pady", "wraplength", "spacing1",
                "spacing2", "spacing3", "insertwidth", "lmargin1", "lmargin2", "rmargin"}
_CURSORS = {"", "arrow", "hand2", "xterm", "watch", "crosshair", "fleur", "sb_v_double_arrow", "sb_h_double_arrow"}
_RELIEFS = {"flat", "raised", "sunken", "groove", "ridge", "solid"}
_ANCHORS = {"n", "ne", "e", "se", "s", "sw", "w", "nw", "center"}
_STATES = {"Label": {"normal", "active", "disabled"}, "Entry": {"normal", "disabled", "readonly"},
           "Text": {"normal", "disabled"}, "Canvas": {"normal", "disabled", "hidden"}}
_COMMON = {"background", "borderwidth", "cursor", "highlightbackground", "highlightcolor", "highlightthickness",
           "relief", "takefocus"}
_OPTIONS = {
    "Tk": {"background", "borderwidth", "cursor", "height", "highlightbackground", "highlightcolor",
           "highlightthickness", "menu", "padx", "pady", "relief", "takefocus", "width"},
    "Frame": _COMMON | {"class", "colormap", "container", "height", "padx", "pady", "visual", "width"},
    "Label": _COMMON | {"activebackground", "activeforeground", "anchor", "bitmap", "compound",
                        "disabledforeground", "font", "foreground", "height", "image", "justify", "padx", "pady",
                        "state", "text", "textvariable", "underline", "width", "wraplength"},
    "Entry": _COMMON | {"disabledbackground", "disabledforeground", "exportselection", "font", "foreground",
                        "insertbackground", "insertborderwidth", "insertofftime", "insertontime", "insertwidth",
                        "invalidcommand", "justify", "readonlybackground", "selectbackground",
                        "selectborderwidth", "selectforeground", "show", "state", "textvariable", "validate",
                        "validatecommand", "width", "xscrollcommand"},
    "Text": _COMMON | {"autoseparators", "blockcursor", "endline", "exportselection", "font", "foreground",
                       "height", "inactiveselectbackground", "insertbackground", "insertborderwidth",
                       "insertofftime", "insertontime", "insertunfocussed", "insertwidth", "maxundo", "padx",
                       "pady", "selectbackground", "selectborderwidth", "selectforeground", "setgrid", "spacing1",
                       "spacing2", "spacing3", "startline", "state", "tabs", "tabstyle", "undo", "width", "wrap",
                       "xscrollcommand", "yscrollcommand"},
    "Canvas": _COMMON | {"closeenough", "confine", "height", "insertbackground", "insertborderwidth",
                         "insertofftime", "insertontime", "insertwidth", "offset", "scrollregion",
                         "selectbackground", "selectborderwidth", "selectforeground", "state", "width",
                         "xscrollcommand", "xscrollincrement", "yscrollcommand", "yscrollincrement"},
}
_TAG_OPTS = {"background", "bgstipple", "borderwidth", "elide", "fgstipple", "font", "foreground", "justify",
             "lmargin1", "lmargin2", "offset", "overstrike", "relief", "rmargin", "selectbackground",
             "selectforeground", "spacing1", "spacing2", "spacing3", "tabs", "tabstyle", "underline", "wrap"}
_ITEM_OPTS = {"shape": {"fill", "outline", "width", "state", "tags", "dash", "stipple", "activefill"},
              "line": {"fill", "width", "state", "tags", "dash", "arrow", "capstyle", "joinstyle", "smooth"},
              "window": {"window", "anchor", "width", "height", "state", "tags"},
              "image": {"image", "anchor", "state", "tags"},
              "text": {"text", "fill", "font", "anchor", "width", "justify", "state", "tags"}}
_PACK_OPTS = {"after", "anchor", "before", "expand", "fill", "in_", "ipadx", "ipady", "padx", "pady", "side"}
_GRID_OPTS = {"column", "columnspan", "in_", "ipadx", "ipady", "padx", "pady", "row", "rowspan", "sticky"}
_GRIDCONF_OPTS = {"minsize", "pad", "uniform", "weight"}
_PLACE_OPTS = {"anchor", "bordermode", "height", "in_", "relheight", "relwidth", "relx", "rely", "width", "x", "y"}
_EVENT = re.compile(r"^<(?:(?:Control|Shift|Alt|Double|Triple|B1|B2|B3)-)*"
                    r"(?:Button-[1-5]|ButtonRelease-[1-5]|Motion|Return|space|Escape|Tab|Enter|Leave|Configure|"
                    r"FocusIn|FocusOut|MouseWheel|Key|KeyPress|KeyRelease|Destroy|Map|Unmap|"
                    r"(?:KeyPress-|KeyRelease-|Key-)?[A-Za-z0-9]+)>$")
# Methods that talk to the toolkit: they need a live widget and the main thread.
_TK_METHODS = {"configure", "config", "cget", "pack", "grid", "pack_forget", "grid_forget", "bind", "bind_all",
               "place", "place_forget", "lift", "tkraise",
               "focus_set", "columnconfigure", "rowconfigure", "winfo_children", "winfo_class", "winfo_width",
               "winfo_height", "winfo_reqheight", "winfo_containing", "after", "after_cancel", "update", "update_idletasks", "insert", "delete", "get",
               "index", "see", "yview", "yview_scroll", "yview_moveto", "tag_configure", "create_oval",
               "create_rectangle", "create_line", "create_window", "create_image", "create_text", "itemconfigure", "itemcget",
               "tag_raise", "bbox", "title", "geometry", "minsize",
               "protocol", "withdraw", "deiconify", "mainloop", "event_generate"}


def _is_number(value):
    try:
        float(value)
        return True
    except (TypeError, ValueError):
        return False


def _check_pad(name, value):
    parts = value if isinstance(value, (tuple, list)) else (value,)
    if len(parts) > 2 or not all(_is_number(p) for p in parts):
        raise TclError(f'bad pad value "{value}" for -{name}')


class Event:
    def __init__(self, widget, **kw):
        self.widget = widget
        self.x = self.y = 0
        self.width = self.height = 0
        self.delta = 0
        self.num = "??"
        self.keysym = "??"
        self.__dict__.update(kw)


class Misc:
    _kind = "Frame"

    def __init__(self, master=None, cnf=None, **kw):
        if cnf:
            kw = {**cnf, **kw}
        root = _default_root
        if master is None:
            master = root
        if master is None:
            raise RuntimeError("Too early to create a widget: no window exists yet")
        if master._dead:
            raise TclError("the parent of this widget was destroyed")
        object.__setattr__(self, "_dead", False)
        self.master = master
        self._root = master._root
        self._kids = []
        self._opts = {}
        self._bindings = {}
        self._managed = None            # "pack" | "grid" | None
        self._manager_counts = {"pack": 0, "grid": 0}
        self._defaults()
        master._kids.append(self)
        self.configure(**kw)

    def _defaults(self):
        self._opts.update({"background": "systembuttonface", "text": "", "state": "normal", "show": ""})

    # every toolkit call passes through here
    def __getattribute__(self, name):
        if name in _TK_METHODS:
            if object.__getattribute__(self, "_dead"):
                raise TclError(f"invalid command name: this {type(self).__name__} was destroyed "
                               f"(something called .{name}() on it afterwards)")
            root = object.__getattribute__(self, "_root")
            if threading.get_ident() != root._thread:
                raise RuntimeError(f"tkinter was used from the wrong thread (.{name}() on thread "
                                   f"{threading.current_thread().name}); only the main thread may touch the window")
        return object.__getattribute__(self, name)

    # ---- options ---------------------------------------------------------------
    def configure(self, cnf=None, **kw):
        if cnf:
            kw = {**cnf, **kw}
        allowed = _OPTIONS[self._kind]
        for key, value in kw.items():
            name = _ALIASES.get(key, key)
            if name not in allowed:
                raise TclError(f'unknown option "-{key}" for a {self._kind}')
            self._check(name, value)
            self._opts[name] = value
        self._changed(kw)

    config = configure

    def _changed(self, kw):
        pass

    def _check(self, name, value):
        if name in _COLOUR_OPTS:
            if not (isinstance(value, str) and (_COLOUR.match(value) or value.lower() in _NAMED)):
                raise TclError(f'unknown color name "{value}"')
        elif name == "font":
            if not isinstance(value, (Font, tuple, str)):
                raise TclError(f'bad font "{value!r}"')
        elif name == "cursor" and value not in _CURSORS:
            raise TclError(f'bad cursor spec "{value}"')
        elif name == "relief" and value not in _RELIEFS:
            raise TclError(f'bad relief "{value}"')
        elif name == "anchor" and value not in _ANCHORS:
            raise TclError(f'bad anchor "{value}"')
        elif name == "justify" and value not in ("left", "center", "right"):
            raise TclError(f'bad justification "{value}"')
        elif name == "wrap" and value not in ("none", "char", "word"):
            raise TclError(f'bad wrap mode "{value}"')
        elif name == "state" and value not in _STATES.get(self._kind, {"normal", "disabled"}):
            raise TclError(f'bad state "{value}"')
        elif name in _NUMBER_OPTS and not _is_number(value):
            raise TclError(f'expected a number for -{name} but got "{value}"')
        elif name in ("yscrollcommand", "xscrollcommand") and not callable(value):
            raise TclError(f"-{name} must be something that can be called")
        elif name == "scrollregion" and not (isinstance(value, (tuple, list)) and len(value) == 4):
            raise TclError(f'bad scrollRegion "{value}"')

    def cget(self, key):
        name = _ALIASES.get(key, key)
        if name not in _OPTIONS[self._kind]:
            raise TclError(f'unknown option "-{key}"')
        return self._opts.get(name, "")

    # ---- layout ----------------------------------------------------------------
    def _manage(self, kind, kw, allowed):
        for key, value in kw.items():
            if key not in allowed:
                raise TclError(f'bad option "-{key}" for {kind}')
            if key in ("padx", "pady", "ipadx", "ipady"):
                _check_pad(key, value)
            elif key == "side" and value not in ("top", "bottom", "left", "right"):
                raise TclError(f'bad side "{value}"')
            elif key == "fill" and value not in ("none", "x", "y", "both"):
                raise TclError(f'bad fill style "{value}"')
            elif key == "anchor" and value not in _ANCHORS:
                raise TclError(f'bad anchor "{value}"')
            elif key == "sticky" and not set(str(value)) <= set("nsew"):
                raise TclError(f'bad stickyness value "{value}"')
            elif key in ("row", "column", "rowspan", "columnspan") and not (isinstance(value, int) and value >= 0):
                raise TclError(f'bad {key} value "{value}"')
        box = self.master
        other = "grid" if kind == "pack" else "pack"
        if self._managed != kind:
            if box._manager_counts[other] > 0:
                raise TclError(f"cannot use geometry manager {kind} inside a container "
                               f"which already has children managed by {other}")
            if self._managed in ("pack", "grid"):
                box._manager_counts[self._managed] -= 1
            box._manager_counts[kind] += 1
            self._managed = kind

    def pack(self, cnf=None, **kw):
        self._manage("pack", kw, _PACK_OPTS)

    def grid(self, cnf=None, **kw):
        self._manage("grid", kw, _GRID_OPTS)

    def place(self, cnf=None, **kw):
        """A fixed spot in its container. Unlike pack and grid, place may be mixed with either of them."""
        if cnf:
            kw = {**cnf, **kw}
        for key, value in kw.items():
            if key not in _PLACE_OPTS:
                raise TclError(f'unknown option "-{key}" for place')
            if key == "anchor" and value not in _ANCHORS:
                raise TclError(f'bad anchor "{value}"')
            elif key == "bordermode" and value not in ("inside", "outside", "ignore"):
                raise TclError(f'bad bordermode "{value}"')
            elif key not in ("anchor", "bordermode", "in_") and value != "" and not _is_number(value):
                raise TclError(f'expected a number for -{key} but got "{value}"')
        self._forget()
        self._managed = "place"
        self._place = {**getattr(self, "_place", {}), **kw}

    def place_forget(self):
        self._forget()

    def lift(self, above=None):
        """Draw this widget over its siblings (the newest sibling is on top until then)."""
        if above is not None and (not isinstance(above, Misc) or above.master is not self.master):
            raise TclError("can't raise a widget above one that is not beside it")
        kids = self.master._kids
        kids.remove(self)
        kids.insert(kids.index(above) + 1 if above is not None else len(kids), self)

    tkraise = lift

    def _forget(self):
        if self._managed in ("pack", "grid"):
            self.master._manager_counts[self._managed] -= 1
        self._managed = None

    def pack_forget(self):
        self._forget()

    def grid_forget(self):
        self._forget()

    def columnconfigure(self, index, **kw):
        if set(kw) - _GRIDCONF_OPTS or not isinstance(index, int):
            raise TclError(f"bad option for columnconfigure: {kw}")

    def rowconfigure(self, index, **kw):
        if set(kw) - _GRIDCONF_OPTS or not isinstance(index, int):
            raise TclError(f"bad option for rowconfigure: {kw}")

    # ---- events ----------------------------------------------------------------
    def bind(self, sequence=None, func=None, add=None):
        if not _EVENT.match(sequence or ""):
            raise TclError(f'bad event type or keysym "{sequence}"')
        if not callable(func):
            raise TclError("bind needs a function")
        self._bindings.setdefault(sequence, []).append(func)

    def bind_all(self, sequence=None, func=None, add=None):
        if not _EVENT.match(sequence or ""):
            raise TclError(f'bad event type or keysym "{sequence}"')
        self._root._all_bindings.setdefault(sequence, []).append(func)

    def event_generate(self, sequence, **kw):
        """Pretend the user did something to this widget (the tests use this)."""
        event = Event(self, **kw)
        for func in list(self._bindings.get(sequence, [])) + list(self._root._all_bindings.get(sequence, [])):
            self._root._call(func, event)

    def focus_set(self):
        old = self._root._focus
        self._root._focus = self
        if old is not None and old is not self and not old._dead:
            old.event_generate("<FocusOut>")

    # ---- facts -----------------------------------------------------------------
    def winfo_children(self):
        return list(self._kids)

    def winfo_exists(self):
        return 0 if self._dead else 1

    def winfo_manager(self):
        """Which geometry manager places this widget: "pack", "grid", "place", or "" for none."""
        return self._managed or ""

    def winfo_class(self):
        return self._kind

    def winfo_width(self):
        return int(float(self._opts.get("width") or 200))

    def winfo_height(self):
        return int(float(self._opts.get("height") or 100))

    def winfo_reqwidth(self):
        """The width its contents ask for (a test can set it with ._reqwidth)."""
        return int(getattr(self, "_reqwidth", 0) or float(self._opts.get("width") or 200))

    def winfo_reqheight(self):
        """The height its contents ask for (a test can set it with ._reqheight)."""
        return int(getattr(self, "_reqheight", 0) or float(self._opts.get("height") or 100))

    def winfo_containing(self, x, y):
        return None

    def after(self, ms, func=None, *args):
        return self._root._after(ms, func, args)

    def after_cancel(self, timer):
        self._root._timers.pop(timer, None)

    def update(self):
        self._root._run_due()

    update_idletasks = update

    def destroy(self):
        if self._dead:
            return
        for kid in list(self._kids):
            kid.destroy()
        if self._managed in ("pack", "grid"):
            self.master._manager_counts[self._managed] -= 1
        object.__setattr__(self, "_dead", True)
        if self.master is not None and self in self.master._kids:
            self.master._kids.remove(self)
        if self._root._focus is self:
            self._root._focus = None


class Tk(Misc):
    _kind = "Tk"

    def __init__(self):
        global _default_root
        object.__setattr__(self, "_dead", False)
        self.master = None
        self._root = self
        self._thread = threading.get_ident()
        self._kids = []
        self._opts = {}
        self._bindings = {}
        self._all_bindings = {}
        self._managed = None
        self._manager_counts = {"pack": 0, "grid": 0}
        self._timers = {}
        self._timer_ids = 0
        self._focus = None
        self._protocols = {}
        self._geometry = "200x200"
        self._hidden = False
        self.callback_errors = []
        _default_root = self

    def report_callback_exception(self, kind, value, trace):
        import traceback
        self.callback_errors.append(value)
        traceback.print_exception(kind, value, trace, file=sys.stderr)

    def _call(self, func, *args):
        try:
            func(*args)
        except Exception:
            self.report_callback_exception(*sys.exc_info())

    def _after(self, ms, func, args):
        if func is None:
            time.sleep(ms / 1000)
            return None
        self._timer_ids += 1
        name = f"after#{self._timer_ids}"
        self._timers[name] = (time.time() + ms / 1000.0, func, args)
        return name

    def _run_due(self):
        now = time.time()
        for name, (due, func, args) in sorted(self._timers.items(), key=lambda kv: kv[1][0]):
            if due <= now and name in self._timers:
                del self._timers[name]
                self._call(func, *args)
                if self._dead:
                    return

    def title(self, text=None):
        self._title = text

    def geometry(self, spec=None):
        if spec is None:
            return self._geometry
        if not re.match(r"^\d+x\d+([+-]\d+[+-]\d+)?$|^[+-]\d+[+-]\d+$", str(spec)):
            raise TclError(f'bad geometry specifier "{spec}"')
        self._geometry = str(spec)

    def iconbitmap(self, bitmap=None, default=None):
        """Real Tk reads an .ico only on Windows; a missing file is an error everywhere."""
        name = default if default is not None else bitmap
        if name is None:
            return ""
        if not os.path.isfile(str(name)):
            raise TclError(f'bitmap "{name}" not defined')
        if sys.platform != "win32" and str(name).lower().endswith(".ico"):
            raise TclError(f'bitmap "{name}" not defined')
        self._icon = str(name)

    def iconphoto(self, default, *images):
        if not images or not all(isinstance(i, PhotoImage) for i in images):
            raise TclError("iconphoto needs at least one picture")
        self._icon = images

    def minsize(self, width=None, height=None):
        if not (_is_number(width) and _is_number(height)):
            raise TclError("bad minsize")

    def protocol(self, name, func):
        self._protocols[name] = func

    def withdraw(self):
        self._hidden = True

    def deiconify(self):
        self._hidden = False

    def winfo_width(self):
        return 1 if self._hidden else int(self._geometry.split("x")[0])

    def winfo_height(self):
        return 1 if self._hidden else int(self._geometry.split("x")[1].split("+")[0])

    def mainloop(self):
        while not self._dead:
            self._run_due()
            time.sleep(0.005)

    def destroy(self):
        global _default_root
        for kid in list(self._kids):
            kid.destroy()
        object.__setattr__(self, "_dead", True)
        self._timers.clear()
        if _default_root is self:
            _default_root = None


class Frame(Misc):
    _kind = "Frame"


class Label(Misc):
    _kind = "Label"


class Entry(Misc):
    _kind = "Entry"

    def _defaults(self):
        super()._defaults()
        self._value = ""

    def _locked(self):
        return self._opts.get("state", "normal") != "normal"

    def get(self):
        return self._value

    def insert(self, index, text):
        if self._locked():
            return
        if index in (END, "insert"):
            index = len(self._value)
        if not isinstance(index, int):
            raise TclError(f'bad entry index "{index}"')
        self._value = self._value[:index] + str(text) + self._value[index:]

    def delete(self, first, last=None):
        if self._locked():
            return
        end = len(self._value) if last == END else (first + 1 if last is None else last)
        if not isinstance(first, int) or not isinstance(end, int):
            raise TclError(f'bad entry index "{first}" / "{last}"')
        self._value = self._value[:first] + self._value[end:]


class Text(Misc):
    _kind = "Text"

    def _defaults(self):
        super()._defaults()
        self._content = ""
        self._tags = set()
        self.inserted_tags = []         # (text, tags) of every insert, for tests that care about colours

    def _offset(self, index):
        index = str(index)
        if index in ("end", "end-1c"):
            return len(self._content)
        m = re.match(r"^(\d+)\.(\d+)$", index)
        if not m:
            raise TclError(f'bad text index "{index}"')
        line, col = int(m.group(1)), int(m.group(2))
        lines = self._content.split("\n")
        if line < 1:
            return 0
        if line > len(lines):
            return len(self._content)
        return min(sum(len(l) + 1 for l in lines[:line - 1]) + col, len(self._content))

    def index(self, index):
        offset = self._offset(index)
        before = self._content[:offset]
        return f"{before.count(chr(10)) + 1}.{len(before) - (before.rfind(chr(10)) + 1)}"

    def insert(self, index, chars, *tags):
        offset = self._offset(index)
        for tag in tags:
            names = tag if isinstance(tag, (tuple, list)) else (tag,)
            if not all(isinstance(n, str) and n for n in names):
                raise TclError(f'bad tag "{tag}"')
        if self._opts.get("state", "normal") != "normal":
            return                      # exactly like the real thing: a read-only box ignores it silently
        self._content = self._content[:offset] + str(chars) + self._content[offset:]
        self.inserted_tags.append((str(chars), tags))

    def delete(self, first, last=None):
        a = self._offset(first)
        b = self._offset(last) if last is not None else a + 1
        if self._opts.get("state", "normal") != "normal":
            return
        self._content = self._content[:a] + self._content[b:]

    def get(self, first, last=None):
        a = self._offset(first)
        b = self._offset(last) if last is not None else a + 1
        text = self._content[a:b]
        return text + "\n" if str(last) == "end" else text

    def see(self, index):
        self._offset(index)

    def tag_configure(self, name, **kw):
        for key, value in kw.items():
            if _ALIASES.get(key, key) not in _TAG_OPTS:
                raise TclError(f'unknown option "-{key}" for a text tag')
            self._check(_ALIASES.get(key, key), value)
        self._tags.add(name)

    def yview(self, *args):
        if not args:
            return (0.0, 1.0)
        _check_view(args)

    def yview_scroll(self, number, what):
        _check_view(("scroll", number, what))

    def yview_moveto(self, fraction):
        _check_view(("moveto", fraction))


def _check_view(args):
    if args[0] == "moveto" and len(args) == 2 and _is_number(args[1]):
        return
    if args[0] == "scroll" and len(args) == 3 and _is_number(args[1]) and args[2] in ("units", "pages"):
        return
    raise TclError(f"bad arguments for yview: {args}")


class Canvas(Misc):
    _kind = "Canvas"

    def _defaults(self):
        super()._defaults()
        self._items = {}
        self._coords = {}
        self._item_ids = 0

    def _create(self, kind, coords, kw, need):
        flat = []
        for c in coords:
            flat.extend(c if isinstance(c, (tuple, list)) else (c,))
        if len(flat) != need or not all(_is_number(c) for c in flat):
            raise TclError(f"wrong coordinates for a canvas {kind}: {coords}")
        self._item_ids += 1
        self._items[self._item_ids] = (kind, {})
        self._coords[self._item_ids] = [float(c) for c in flat]
        self.itemconfigure(self._item_ids, **kw)
        return self._item_ids

    def coords(self, item, *new):
        """Like Tk: an item's coordinates as floats (an empty list for an item that is not there)."""
        if new and item in self._items:
            flat = [float(c) for c in new]
            if len(flat) != len(self._coords[item]):
                raise TclError("wrong number of coordinates")
            self._coords[item] = flat
        return list(self._coords.get(item, []))

    def create_oval(self, *coords, **kw):
        return self._create("shape", coords, kw, 4)

    def create_rectangle(self, *coords, **kw):
        return self._create("shape", coords, kw, 4)

    def create_line(self, *coords, **kw):
        flat = [c for co in coords for c in (co if isinstance(co, (tuple, list)) else (co,))]
        if len(flat) < 4 or len(flat) % 2:
            raise TclError(f"wrong # coordinates: expected an even number, at least 4, got {len(flat)}")
        return self._create("line", flat, kw, len(flat))

    def create_window(self, *coords, **kw):
        if not isinstance(kw.get("window"), Misc):
            raise TclError("create_window needs window=<a widget>")
        return self._create("window", coords, kw, 2)

    def create_image(self, *coords, **kw):
        return self._create("image", coords, kw, 2)

    def create_text(self, *coords, **kw):
        return self._create("text", coords, kw, 2)

    def itemcget(self, item, option):
        if item not in self._items:
            raise TclError(f'canvas item "{item}" does not exist')
        return self._items[item][1].get(option, "")

    def tag_raise(self, item, above=None):
        if item not in self._items:
            raise TclError(f'tag or id "{item}" does not match any items')


    def lift(self, *args):
        """As in the real toolkit: on a canvas, lift and tkraise raise one of its drawings, not the canvas."""
        return self.tag_raise(*args)

    tkraise = lift

    def itemconfigure(self, item, **kw):
        if item not in self._items:
            raise TclError(f'canvas item "{item}" does not exist')
        kind, opts = self._items[item]
        for key, value in kw.items():
            if key not in _ITEM_OPTS[kind]:
                raise TclError(f'unknown option "-{key}" for a canvas {kind}')
            if key in ("fill", "outline") and value != "" and not (_COLOUR.match(str(value))
                                                                   or str(value).lower() in _NAMED):
                raise TclError(f'unknown color name "{value}"')
            if key == "anchor" and value not in _ANCHORS:
                raise TclError(f'bad anchor "{value}"')
            if key == "state" and value not in ("normal", "hidden", "disabled"):
                raise TclError(f'bad state "{value}"')
            if key == "justify" and value not in ("left", "center", "right"):
                raise TclError(f'bad justification "{value}"')
            if key == "image" and value != "" and not isinstance(value, PhotoImage):
                raise TclError(f'image "{value}" doesn\'t exist')
            opts[key] = value

    def delete(self, what):
        if what == "all":
            self._items.clear()
            self._coords.clear()
        else:
            self._items.pop(what, None)
            self._coords.pop(what, None)

    def bbox(self, what):
        return (0, 0, 300, 40 * len(self._items)) if self._items else None

    def yview(self, *args):
        if not args:
            return (0.0, 1.0)
        _check_view(args)

    def yview_scroll(self, number, what):
        _check_view(("scroll", number, what))

    def yview_moveto(self, fraction):
        _check_view(("moveto", fraction))


def _picture_size(data):
    """Width and height of PNG or GIF image data (base64 text or bytes), as Tk's photo images read it."""
    raw = data
    if isinstance(data, str):
        try:
            raw = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError):
            raw = data.encode("latin-1", "replace")
    if raw[:8] == b"\x89PNG\r\n\x1a\n" and raw[12:16] == b"IHDR":
        return int.from_bytes(raw[16:20], "big"), int.from_bytes(raw[20:24], "big")
    if raw[:6] in (b"GIF87a", b"GIF89a"):
        return int.from_bytes(raw[6:8], "little"), int.from_bytes(raw[8:10], "little")
    raise TclError("couldn't recognize image data")


class PhotoImage:
    """A picture made from PNG or GIF data, the formats Tk 8.6 reads by itself."""
    _OPTS = {"data", "format", "file", "gamma", "height", "palette", "width"}

    def __init__(self, name=None, cnf=None, master=None, **kw):
        if _default_root is None:
            raise RuntimeError("Too early to create image: no default root window")
        self.master = master
        self.size = (0, 0)
        self.configure(**kw)

    @staticmethod
    def _main():
        if threading.current_thread() is not threading.main_thread():
            raise RuntimeError("main thread is not in main loop")

    def configure(self, **kw):
        self._main()
        for key, value in kw.items():
            if key not in self._OPTS:
                raise TclError(f'unknown option "-{key}"')
            if key == "data":
                self.size = _picture_size(value)
            if key == "file":
                try:
                    with open(value, "rb") as f:
                        self.size = _picture_size(f.read())
                except OSError:
                    raise TclError(f'couldn\'t open "{value}": no such file or directory') from None

    config = configure

    def width(self):
        return self.size[0]

    def height(self):
        return self.size[1]

    def zoom(self, x, y=""):
        self._main()
        bigger = PhotoImage.__new__(PhotoImage)
        bigger.master = self.master
        bigger.size = (self.size[0] * int(x), self.size[1] * int(y or x))
        return bigger

    def subsample(self, x, y=""):
        self._main()
        smaller = PhotoImage.__new__(PhotoImage)
        smaller.master = self.master
        smaller.size = (max(1, self.size[0] // int(x)), max(1, self.size[1] // int(y or x)))
        return smaller


class Font:
    _OPTS = {"family", "size", "weight", "slant", "underline", "overstrike"}

    def __init__(self, root=None, font=None, name=None, exists=False, **kw):
        if _default_root is None:
            raise RuntimeError("Too early to use a font: no window exists yet")
        self._opts = {"family": "Helvetica", "size": 10, "weight": "normal", "slant": "roman"}
        self.configure(**kw)

    def configure(self, **kw):
        for key, value in kw.items():
            if key not in self._OPTS:
                raise TclError(f'bad option "-{key}" for a font')
            if key == "size" and not isinstance(value, int):
                raise TclError(f'expected a whole number for the font size but got "{value}"')
            if key == "weight" and value not in ("normal", "bold"):
                raise TclError(f'bad font weight "{value}"')
            self._opts[key] = value

    config = configure

    def cget(self, key):
        return self._opts[key]

    def actual(self, key=None):
        return self._opts[key] if key else dict(self._opts)

    def measure(self, text):
        return len(text) * 7

    def metrics(self, key=None):
        return 16


def _families(root=None):
    return ("Arial", "Consolas", "DejaVu Sans", "Segoe UI")


font = types.ModuleType("tkinter.font")
font.Font = Font
font.families = _families
font.NORMAL, font.BOLD = "normal", "bold"
sys.modules["tkinter.font"] = font

messagebox = types.ModuleType("tkinter.messagebox")
messagebox.shown = []
messagebox.showerror = lambda title=None, message=None, **kw: messagebox.shown.append((title, message))
messagebox.showinfo = messagebox.showerror
sys.modules["tkinter.messagebox"] = messagebox
