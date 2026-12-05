"""The window: black background, white text, seven pages.

    Show      start / pause / end the show, today's topic, who is up next and what is on air, rehearse
    Character who the AI is: its character card (filled in here, or imported from a card file)
    Plugins   what is plugged into each slot, switch things on and off, plugin settings
    Internet  the funnel: the one door to the internet, who may use it, and its log
    Settings  text size and the rules of the show
    Log       a plain-language diary of what happened
    Help      the quick start guide

The window never does real work itself. It asks the App to do things and it
listens to the bus. All messages from other threads arrive through a letterbox
that is emptied a few times a second (see _pump), because the window toolkit
may only be touched from the main thread.
"""
import os
import subprocess
import sys
import threading
import time
import tkinter as tk
import traceback
from pathlib import Path

from . import APP_NAME, character, gpu, scenes
from .intro import PROBLEMS as INTRO_PROBLEMS, Intro
from .events import CHAT, CREATOR, DONATION, GIFT_SUB, KIND_LABELS, KINDS, MONOLOGUE, RAID, SUB
from .plugins import SLOTS, platform_name
from .studio_page import StudioPage
from .widgets import (COUNTS, Choice, Dot, Feed, Field, FitScroller, HawkButton, Preview, Scroller, Switch, TextBox, Theme,
                      hline, label, para)

CUT_WORDS = {"swapped": "(swapped for something new: it was about to repeat itself)",
             "repeat": "(ended there: the next sentence repeated something already said)",
             "someone": "(stopped to answer someone)", "skipped": "(skipped)"}
PAGES = [("show", "Show"), ("studio", "Studio"), ("character", "Character"), ("plugins", "Plugins"),
         ("internet", "Internet"), ("settings", "Settings"), ("log", "Log"), ("help", "Help")]



# The Character page: a short help line and the height of each box.
CHARACTER_HELP = {
    "name": ("What the AI is called on stream.", 0),
    "who": ("Their personality, their story, what makes them them.", 6),
    "talk": ("Their style: favourite words, how long their answers are, how they joke.", 3),
    "likes": ("What they love to talk about. Optional.", 2),
    "never": ("Things they never say or do, on top of PostHawk's own rules. Optional.", 2),
    "examples": ("A few lines in their voice, to show how they sound. The AI does not repeat them word for "
                 "word.", 5),
}

STATE_TEXT = {
    "off": "The show is OFF. Nothing is loaded.",
    "starting": "Getting ready...",
    "live": "LIVE. Answering the audience.",
    "paused": "PAUSED. Messages are still collected.",
}

INTERRUPT_CHOICES = [("after_sentence", "Finish the sentence, then switch"),
                     ("after_reply", "Finish the whole reply first"),
                     ("now", "Switch immediately")]

# The Plugins page, under BROADCAST: each platform's stream and chat side by side.
PLATFORMS_ABOUT = ("Each platform's stream and its chat, side by side. The switch beside a platform's name turns "
                   "both on or off. The two under it also work on their own: the stream without reading that "
                   "chat, or the chat without going live from PostHawk (while you stream with another program, "
                   "say). A Stream switch is used the next time you press Go live; a Chat switch works at once.")


def _listed(names):
    """["A", "B", "C"] -> "A, B and C"."""
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def dark_title_bar(root):
    """Windows 10 and 11: make the title bar dark to match the black window.
    Purely cosmetic. On other systems, or if Windows says no, nothing happens."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        on = ctypes.c_int(1)
        for attribute in (20, 19):          # "use dark mode" on current Windows, then on older Windows 10
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(on),
                                                          ctypes.sizeof(on)) == 0:
                # ask Windows to redraw the frame now (no move, no resize, no reorder, no focus change)
                ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020)
                return True
    except Exception:
        pass
    return False


def open_in_file_manager(path):
    """Show a folder (or open a text file) with the computer's own program. True if it worked."""
    try:
        if os.name == "nt":
            os.startfile(str(path))
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
        return True
    except Exception:
        return False


ICONS = Path(__file__).resolve().parent.parent / "assets"


def set_icon(root, windows=None):
    """PostHawk's own icon (the ouroboros in assets/) on the window, its taskbar button and Alt+Tab. On Windows
    the .ico, which holds every size Windows asks for; elsewhere the PNG. Returns the pictures to keep (Tk
    forgets a picture nobody keeps), or [] if the icon could not be set: the window works without it."""
    windows = os.name == "nt" if windows is None else windows
    try:
        if windows:
            root.iconbitmap(default=str(ICONS / "posthawk.ico"))
            return []
        picture = tk.PhotoImage(master=root, file=str(ICONS / "posthawk.png"))
        root.iconphoto(True, picture)
        return [picture]
    except (tk.TclError, OSError):
        return []


STREAM_LOGS = ("Kick", "Twitch", "YouTube")      # each has its own log while live (plugins/studio/streamlog.py)
STREAM_LOG_LINES = 600


def stream_log_tail(path, lines=STREAM_LOG_LINES):
    """The last lines of a platform's stream log ([] if there is none yet)."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 250_000))
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return []
    out = text.splitlines()
    if size > 250_000:
        out = out[1:]                               # the first line read may be cut
    return out[-lines:]


class Window:
    def __init__(self, app, hidden=False):
        self.app = app
        self.problems = []              # errors inside button handlers etc. (shown in the Log, checked by tests)
        self.root = tk.Tk()
        if hidden:
            self.root.withdraw()
        self.root.report_callback_exception = self._callback_problem
        self.theme = Theme(app.settings)
        self.theme.make_fonts()
        self.root.title(APP_NAME)
        self.icons = set_icon(self.root)
        self.root.configure(bg=self.theme.bg)
        try:
            self.root.geometry(str(app.settings.get("window_size", "1180x780")))
        except tk.TclError:
            self.root.geometry("1180x780")
        self.root.minsize(900, 600)

        self.box = app.bus.mailbox("window", ["audience", "audience.blocked", "lanes", "show", "turn.*", "say",
                                              "plugin", "log", "net", "ui.*"], limit=5000)
        earlier_log = list(app.log.recent)
        earlier_net = list(app.funnel.recent)

        self.state = app.state
        self.page = None
        self.pages = {}
        self.tabs = {}
        self.scrollers = {}
        self.fits = {}                  # page -> its FitScroller (the whole page scrolls when too short)
        self.plugin_rows = {}
        self._closing = False

        self._build_frame()
        self._studio_frame = None
        self._studio_sound = None
        self._page_show(self._new_page("show"))
        self._page_studio(self._new_page("studio"))
        self._page_character(self._new_page("character", fit=False))       # these three scroll on their own
        self._page_plugins(self._new_page("plugins", fit=False))
        self._page_internet(self._new_page("internet"))
        self._page_settings(self._new_page("settings", fit=False))
        self._page_log(self._new_page("log"))
        self._page_help(self._new_page("help"))
        for line in earlier_log:
            self._log_line(line)
        for line in earlier_net:
            self._net_line(line)
        self._show_state(self.state)
        self._refresh_internet()
        self.show_page("show")

        if not hidden:
            self.root.after(50, lambda: dark_title_bar(self.root))
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.bind_all("<MouseWheel>", self._wheel)
        self.root.bind_all("<Button-4>", self._wheel)
        self.root.bind_all("<Button-5>", self._wheel)
        self._pump_id = self.root.after(60, self._pump)
        self._second_id = self.root.after(1000, self._every_second)
        self.intro = None
        if self.intro_wanted(app.settings, hidden):
            self.play_intro()

    def run(self):
        self.root.mainloop()

    @staticmethod
    def intro_wanted(settings, hidden):
        """The intro plays when PostHawk opens for you to see, unless you switched it off in Settings."""
        return not hidden and bool(settings.get("intro", True))

    def play_intro(self, path=None, clock=None):
        """The intro (posthawk/intro.py), over the whole window. Returns it, or None if it cannot be played:
        PostHawk opens just the same."""
        path = path or ICONS / "intro.zip"
        try:
            self.intro = Intro(self.root, path, APP_NAME, self.theme, done=self._intro_over,
                               **({"clock": clock} if clock else {}))
        except INTRO_PROBLEMS as e:
            self.intro = None
            self.app.log.write(f"The intro was left out: its file {Path(path).name} could not be played "
                               f"({type(e).__name__}: {e}). PostHawk works without it.", "warn")
        return self.intro

    def _intro_over(self):
        self.intro = None

    # ======================================================================
    #  The frame around every page
    # ======================================================================
    def _build_frame(self):
        t = self.theme
        head = tk.Frame(self.root, bg=t.bg)
        head.pack(fill="x", padx=16, pady=(12, 8))
        label(head, t, APP_NAME, "big").pack(side="left", padx=(0, 16))
        for key, text in PAGES:
            b = HawkButton(head, t, text, command=lambda k=key: self.show_page(k))
            b.pack(side="left", padx=(0, 6))
            self.tabs[key] = b
        self.stop_button = HawkButton(head, t, "STOP EVERYTHING", command=self._panic, style="danger")
        self.stop_button.pack(side="right")
        hline(self.root, t).pack(fill="x")

        status = tk.Frame(self.root, bg=t.bg)
        status.pack(fill="x", padx=16, pady=8)
        self.show_dot = Dot(status, t)
        self.show_dot.pack(side="left", padx=(0, 8))
        self.show_words = label(status, t, "", "bold")
        self.show_words.pack(side="left")
        self.net_words = label(status, t, "")
        self.net_words.pack(side="right")
        self.net_dot = Dot(status, t)
        self.net_dot.pack(side="right", padx=(0, 8))
        hline(self.root, t).pack(fill="x")

        self.body = tk.Frame(self.root, bg=t.bg)
        self.body.pack(fill="both", expand=True)

    def _new_page(self, key, fit=True):
        """A page. With fit (most pages), it fills the window when it fits and scrolls when the window is too short
        for it (a 1080p screen, a smaller window): returns the frame to build it in."""
        page = tk.Frame(self.body, bg=self.theme.bg)
        self.pages[key] = page
        if not fit:
            return page
        outer = FitScroller(page, self.theme)
        outer.pack(fill="both", expand=True)
        self.fits[key] = outer
        return outer.body

    def show_page(self, key):
        if key not in self.pages or key == self.page:
            return
        if self.page is not None:
            self.pages[self.page].pack_forget()
        self.page = key
        self.pages[key].pack(fill="both", expand=True)
        if key in self.fits:
            self.fits[key].fit()
        for name, button in self.tabs.items():
            button.restyle("main" if name == key else "plain")
        if key == "internet":
            self._refresh_internet()
        elif key == "plugins":
            self._sync_plugin_rows()

    def _scroll_page(self, key):
        scroller = Scroller(self.pages[key], self.theme)
        scroller.pack(fill="both", expand=True, padx=(16, 4), pady=(8, 8))
        self.scrollers[key] = scroller
        return scroller

    def _wheel(self, event):
        scroller = self._wheel_target(event.widget)
        if scroller is None:
            return
        try:
            if event.widget.winfo_class() in ("Text", "Entry"):
                return                      # lists of text scroll themselves
        except Exception:
            pass
        if getattr(event, "num", 0) == 4:
            steps = -2
        elif getattr(event, "num", 0) == 5:
            steps = 2
        else:
            delta = getattr(event, "delta", 0)
            steps = -2 if delta > 0 else 2 if delta < 0 else 0
        if steps:
            scroller.wheel(steps)

    def _wheel_target(self, widget):
        """What the mouse wheel scrolls: the page's own scrolling part when the mouse is over it and it has more to
        show, otherwise the whole page when the window is too short for it."""
        inner, outer = self.scrollers.get(self.page), self.fits.get(self.page)
        if inner is not None and (outer is None or (_inside(widget, inner) and inner.can_scroll())):
            return inner
        if outer is not None and outer.can_scroll():
            return outer
        return inner

    # ======================================================================
    #  Page: Show
    # ======================================================================
    def _page_show(self, page):
        t = self.theme
        bar = tk.Frame(page, bg=t.bg)
        bar.pack(fill="x", padx=16, pady=(12, 8))
        self.main_button = HawkButton(bar, t, "Start the show", command=self._main_pressed, style="main")
        self.main_button.pack(side="left", padx=(0, 8))
        self.end_button = HawkButton(bar, t, "End the show", command=self.app.end_show)
        self.end_button.pack(side="left", padx=(0, 8))
        self.skip_button = HawkButton(bar, t, "Skip this reply", command=self.app.skip)
        self.skip_button.pack(side="left", padx=(0, 12))
        self.hint = label(bar, t, "", "soft")
        self.hint.pack(side="left")

        top = tk.Frame(page, bg=t.bg)
        top.pack(fill="x", padx=16, pady=(0, 8))
        self.show_preview = Preview(top, t, 320, 180, shrink=2, idle="Studio preview")
        self.show_preview.pack(side="right", anchor="n", padx=(12, 0))
        words = tk.Frame(top, bg=t.bg)
        words.pack(side="left", fill="x", expand=True, anchor="n")
        head = tk.Frame(words, bg=t.bg)
        head.pack(fill="x")
        label(head, t, "TODAY'S STREAM  (the AI talks about this when chat is quiet)", "title").pack(side="left")
        self.topic_note = label(head, t, "", "soft")
        self.topic_note.pack(side="right")
        line = tk.Frame(words, bg=t.bg)
        line.pack(fill="x", pady=(4, 0))
        self.topic_box = TextBox(line, t, self.app.topic, height=2, on_change=self._topic_typed)
        self.topic_box.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.topic_box.box.bind("<FocusOut>", lambda e: self.save_topic())
        self.talk_button = HawkButton(line, t, "Talk about it now", command=self.talk_now, small=True)
        self.talk_button.pack(side="left", anchor="n")

        mid = tk.Frame(page, bg=t.bg)
        mid.pack(fill="both", expand=True, padx=16)
        mid.columnconfigure(0, weight=2, uniform="half")
        mid.columnconfigure(1, weight=3, uniform="half")
        mid.rowconfigure(1, weight=2)
        mid.rowconfigure(3, weight=3)
        self.up_next_title = label(mid, t, "UP NEXT  (read before chat)", "title")
        self.up_next_title.grid(row=0, column=0, sticky="w", pady=(0, 4))
        label(mid, t, "ON AIR", "title").grid(row=0, column=1, sticky="w", padx=(12, 0), pady=(0, 4))
        self.up_next = Feed(mid, t, max_lines=60)
        self.up_next.grid(row=1, column=0, sticky="nsew")
        self.on_air = Feed(mid, t, max_lines=200)
        self.on_air.grid(row=1, column=1, sticky="nsew", padx=(12, 0))
        label(mid, t, "CHAT AND EVENTS", "title").grid(row=2, column=0, columnspan=2, sticky="w", pady=(10, 4))
        self.chat_feed = Feed(mid, t, max_lines=400)
        self.chat_feed.grid(row=3, column=0, columnspan=2, sticky="nsew")

        reh = tk.Frame(page, bg=t.bg)
        reh.pack(fill="x", padx=16, pady=(10, 12))
        label(reh, t, "Rehearse:", "bold").pack(side="left", padx=(0, 8))
        label(reh, t, "name", "soft").pack(side="left", padx=(0, 4))
        self.reh_name = Field(reh, t, "Sam", width=10)
        self.reh_name.pack(side="left", padx=(0, 8))
        label(reh, t, "message", "soft").pack(side="left", padx=(0, 4))
        self.reh_text = Field(reh, t, "hello from rehearsal", width=28)
        self.reh_text.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.reh_buttons = {}
        for kind, text in ((CHAT, "Chat"), (DONATION, "Donation $5"), (SUB, "Sub"),
                           (GIFT_SUB, "Gift x5"), (RAID, "Raid"), (CREATOR, "Me (mic)")):
            b = HawkButton(reh, t, text, command=lambda k=kind: self.rehearse(k), small=True)
            b.pack(side="left", padx=(0, 4))
            self.reh_buttons[kind] = b
        self.up_next.set_lines([("Nothing is waiting.", "soft")])

    # ---- the Studio ----------------------------------------------------------------------------------
    def _page_studio(self, page):
        self.studio = StudioPage(self, page)

    def show_layout(self):
        """While there is no live picture, the Show page's small preview outlines the scene's layers."""
        if hasattr(self, "show_preview") and not self.show_preview.live:
            self.show_preview.layout(scenes.active(self.app.scenes)["layers"], scenes.canvas_size(self.app.scenes),
                                     "Studio preview")

    def _studio_picture(self, data):
        png = data.get("png") if isinstance(data, dict) else None
        if png:
            self.show_preview.show(png)
        else:
            self.show_preview.live = False
            self.show_layout()
        self.studio.picture(png)

    # ---- today's topic ------------------------------------------------------------------------------
    def _topic_typed(self, text):
        if hasattr(self, "topic_note"):
            self.topic_note.configure(text="" if text == self.app.topic else "Not saved yet: click outside the box.")

    def save_topic(self):
        text = self.topic_box.value()
        if text != self.app.topic:
            self.app.set_topic(text)
            self.topic_note.configure(text="Saved." if text else "Saved (no topic: the AI only answers chat).")

    def talk_now(self):
        """The "Talk about it now" button."""
        self.save_topic()
        if not self.app.topic:
            self.hint.configure(text="Write what today's stream is about first, in the box below.")
        elif self.app.state not in ("live", "paused"):
            self.hint.configure(text="Start the show first.")
        else:
            self.app.talk_now()
            self.hint.configure(text="The AI talks about today's topic as soon as nothing else is waiting.")

    def _main_pressed(self):
        if self.state == "off":
            self.save_topic()
            self.app.start_show()
        elif self.state == "live":
            self.app.pause()
        elif self.state == "paused":
            self.app.resume()

    def rehearse(self, kind):
        """Pretend an audience message arrived (the Rehearse buttons)."""
        name = self.reh_name.value() or "Sam"
        text = self.reh_text.value()
        try:
            if kind == DONATION:
                self.app.submit(kind, user=name, text=text, amount=5, currency="USD", platform="rehearsal")
            elif kind == GIFT_SUB:
                for _ in range(5):          # five separate gifts, the way streaming sites send them
                    self.app.submit(kind, user=name, platform="rehearsal")
            elif kind == RAID:
                self.app.submit(kind, user=name, count=20, platform="rehearsal")
            elif kind == SUB:
                self.app.submit(kind, user=name, platform="rehearsal")
            elif kind == CREATOR:          # as if you said the message on your microphone
                self.app.submit(kind, text=text or "hello", platform="mic")
            else:
                self.app.submit(kind, user=name, text=text or "hello", platform="rehearsal")
        except ValueError as e:
            self.hint.configure(text=str(e))
            return
        if self.state == "off":
            self.hint.configure(text="Collected. It will be answered when you start the show.")

    def _show_state(self, state):
        t = self.theme
        self.state = state
        colour = {"off": t.line, "starting": t.warn, "live": t.good, "paused": t.warn}[state]
        self.show_dot.set(colour)
        words = STATE_TEXT[state]
        if state == "starting":
            loading = [p["name"] for p in self.app.plugins.describe() if p["state"] == "starting"]
            if loading:
                words += " Waiting for: " + ", ".join(loading)
        self.show_words.configure(text=words)
        self.main_button.set_text({"off": "Start the show", "starting": "Getting ready...",
                                   "live": "Pause", "paused": "Resume"}[state])
        self.main_button.enable(state != "starting")
        self.end_button.enable(state != "off")
        self.skip_button.enable(state in ("live", "paused"))
        if state != "off":
            self.hint.configure(text="")

    def _lanes(self, data):
        lines = [(f"{n}.  {item['summary']}", "star") for n, item in enumerate(data["priority"], 1)]
        more = data["priority_count"] - len(data["priority"])
        if more > 0:
            lines.append((f"... and {more} more", "soft"))
        if not lines:
            lines.append(("Nothing is waiting.", "soft"))
        if data.get("creator_waiting"):
            lines.append((f"You (mic), waiting: {data['creator_waiting']}", "star"))
        chat = f"Regular chat waiting: {data['chat_waiting']}"
        if data["skipped"]:
            chat += f"   (let go unanswered so far: {data['skipped']})"
        lines.append((chat, "soft"))
        self.up_next.set_lines(lines)

    def _chat_line(self, data):
        event = data["event"]
        where = f"[{event['platform']}]  " if event["platform"] else ""
        line = f"{time.strftime('%H:%M:%S', time.localtime(event['time']))}  {where}"
        if data["lane"] in ("chat", "joined"):
            self.chat_feed.add(line + data["summary"])
        else:
            note = "  (added to the gift already waiting)" if data["lane"] == "merged" else ""
            if data.get("text_hidden"):
                note += f"  (text held back by {data.get('by') or 'a filter'})"
            self.chat_feed.add(line + "★ " + data["summary"] + note, "star")

    # ======================================================================
    #  Page: Character
    # ======================================================================
    def _page_character(self, page):
        t = self.theme
        body = self._scroll_page("character").body
        self.char_boxes = {}
        self.char_counts = {}
        label(body, t, "Character", "big").pack(fill="x", pady=(4, 0))
        para(body, t, "Who the AI is on stream. It reads this with every reply, after PostHawk's own rules, so make "
                      "it your own, to go with your avatar.").pack(fill="x")
        r = tk.Frame(body, bg=t.bg)
        r.pack(fill="x", pady=(10, 2))
        HawkButton(r, t, "Import a character card...", command=self.import_card, small=True).pack(side="left")
        para(body, t, "A .png or .json character card from SillyTavern or a similar app fills Name, Who they are "
                      "and Example lines. Nothing is used until you press Save.").pack(fill="x")
        for key, name, most in character.FIELDS:
            words, height = CHARACTER_HELP[key]
            hline(body, t).pack(fill="x", pady=(10, 6))
            head = tk.Frame(body, bg=t.bg)
            head.pack(fill="x")
            label(head, t, name, "bold").pack(side="left")
            count = label(head, t, "", "soft")
            count.pack(side="right", padx=(0, 8))
            self.char_counts[key] = (count, most)
            para(body, t, words).pack(fill="x")
            if height:
                box = TextBox(body, t, "", height=height, on_change=lambda text, k=key: self._char_typed(k))
                box.pack(fill="x", pady=(4, 0), padx=(0, 8))
            else:
                box = Field(body, t, "", width=30)
                box.pack(anchor="w", pady=(4, 0))
                box.bind("<KeyRelease>", lambda e, k=key: self._char_typed(k))
            self.char_boxes[key] = box
        bar = tk.Frame(body, bg=t.bg)
        bar.pack(fill="x", pady=(14, 4))
        HawkButton(bar, t, "Save", command=self.save_character, style="main").pack(side="left", padx=(0, 8))
        HawkButton(bar, t, "Undo changes", command=self.reset_character, small=True).pack(side="left")
        self.char_note = para(body, t, "")
        self.char_note.pack(fill="x", pady=(4, 16))
        self.reset_character()

    def _char_typed(self, key):
        box = self.char_boxes.get(key)
        if box is None:
            return
        count, most = self.char_counts[key]
        n = len(box.value())
        count.configure(text=f"{n:,} of {most:,} letters" + ("  (too long: the end is cut on Save)" if n > most
                                                                else ""),
                        fg=self.theme.warn if n > most else self.theme.soft)

    def character_values(self):
        return {key: box.value() for key, box in self.char_boxes.items()}

    def reset_character(self):
        """Show the saved character again (the "Undo changes" button)."""
        for key, box in self.char_boxes.items():
            box.put(self.app.character.get(key, ""))
            self._char_typed(key)
        self.char_note.configure(text="")

    def save_character(self):
        notes = self.app.save_character(self.character_values())
        for key, box in self.char_boxes.items():   # show it as it was kept (long boxes are cut)
            box.put(self.app.character.get(key, ""))
            self._char_typed(key)
        self.char_note.configure(text=" ".join(["Saved. The AI uses it from its next reply."] + list(notes)))

    def import_card(self, path=None):
        """Fill the boxes from a character card file. Nothing is kept until Save."""
        if path is None:
            try:
                from tkinter import filedialog
                path = filedialog.askopenfilename(parent=self.root, title="Choose a character card",
                                                  filetypes=[("Character cards", "*.png *.json"),
                                                             ("All files", "*.*")])
            except Exception as e:
                self.char_note.configure(text=f"The file chooser could not open ({type(e).__name__}).")
                return
            if not path:
                return
        try:
            card, notes = character.read_card_file(path)
        except character.CardError as e:
            self.char_note.configure(text=str(e))
            return
        for key, value in card.items():
            self.char_boxes[key].put(value)
            self._char_typed(key)
        self.char_note.configure(text=" ".join(notes))

    # ======================================================================
    #  Page: Plugins
    # ======================================================================
    def _page_plugins(self, page):
        self._scroll_page("plugins")
        self._fill_plugins()

    def _fill_plugins(self):
        t = self.theme
        scroller = self.scrollers["plugins"]
        scroller.empty()
        self.plugin_rows = {}
        self.stream_rows, self.platform_cards, self.chat_platform = {}, {}, {}
        body = scroller.body
        label(body, t, "What is plugged in", "big").pack(fill="x", pady=(4, 2))
        para(body, t, "PostHawk is the base. Each SLOT below is a socket, and a PLUGIN is something you plug "
                      "into it. Switch a plugin ON to plug it in. Nothing is loaded until you start the show, "
                      "and ending the show unloads everything again.").pack(fill="x", pady=(0, 6))
        tools = tk.Frame(body, bg=t.bg)
        tools.pack(fill="x", pady=(0, 8))
        HawkButton(tools, t, "Look for new plugins", command=self.rescan_plugins, small=True).pack(side="left")
        HawkButton(tools, t, "Open the plugins folder", small=True,
                   command=lambda: open_in_file_manager(self.app.paths.plugins)).pack(side="left", padx=6)
        plugins = self.app.plugins.describe()
        platforms = self._platforms(plugins)
        paired = {c["id"] for plat in platforms for c in plat["chats"]}
        for slot in SLOTS:
            hline(body, t).pack(fill="x", pady=(8, 8))
            label(body, t, slot["name"].upper(), "bold").pack(fill="x")
            para(body, t, slot["about"]).pack(fill="x", pady=(0, 4))
            mine = [p for p in plugins if p["slot"] == slot["id"] and p["id"] not in paired]
            moved = [p["name"] for p in plugins if p["slot"] == slot["id"] and p["id"] in paired]
            if moved:
                one = len(moved) == 1
                para(body, t, f"{_listed(moved)} {'is' if one else 'are'} under BROADCAST below, "
                              f"{'beside its' if one else 'each beside its'} platform's stream.", "small"
                     ).pack(fill="x", pady=(0, 4))
            elif not mine and not (slot["id"] == "broadcast" and platforms):
                label(body, t, "(nothing plugged in yet)", "soft").pack(fill="x", padx=(24, 0), pady=(2, 2))
            for p in mine:
                self._plugin_row(body, p)
            if slot["id"] == "broadcast" and platforms:
                self._platforms_block(body, platforms)
        hline(body, t).pack(fill="x", pady=(8, 8))
        label(body, t, "GRAPHICS MEMORY", "bold").pack(fill="x")
        para(body, t, "AI models live in your graphics card's memory. Check what is free before loading "
                      "a heavy plugin (NVIDIA cards only).").pack(fill="x")
        row = tk.Frame(body, bg=t.bg)
        row.pack(fill="x", pady=(4, 16))
        HawkButton(row, t, "Check graphics memory", command=self.check_gpu, small=True).pack(side="left")
        self.gpu_words = label(row, t, "", "soft")
        self.gpu_words.pack(side="left", padx=10)

    def _plugin_row(self, parent, p):
        t = self.theme
        row = tk.Frame(parent, bg=t.bg)
        row.pack(fill="x", pady=(6, 2))
        left = tk.Frame(row, bg=t.bg, width=64)
        left.pack(side="left", anchor="n", padx=(0, 10))
        right = tk.Frame(row, bg=t.bg)
        right.pack(side="left", fill="x", expand=True)
        top = tk.Frame(right, bg=t.bg)
        top.pack(fill="x")
        label(top, t, p["name"], "bold").pack(side="left")
        if p["problem"]:
            label(left, t, "  --  ", "soft").pack()
            lab = para(right, t, "Cannot be used: " + p["problem"] + ".")
            lab.configure(fg=t.bad)
            lab.pack(fill="x")
            return
        switch = Switch(left, t, p["enabled"], command=lambda on, pid=p["id"]: self.switch_plugin(pid, on))
        switch.pack()
        dot = Dot(top, t)
        dot.pack(side="left", padx=(12, 6))
        status = label(top, t, "", "soft")
        status.pack(side="left")
        if p["about"]:
            para(right, t, p["about"]).pack(fill="x")
        facts = []
        if p["needs"]:
            facts.append("Needs: " + p["needs"])
        if p["network"]:
            facts.append("Internet: asks for " + ", ".join(f"{n['host']}:{n['port']}" for n in p["network"])
                         + " (you approve this on the Internet page)")
        else:
            facts.append("Internet: none")
        credit = " ".join(x for x in (("version " + p["version"]) if p["version"] else "",
                                      ("by " + p["author"]) if p["author"] else "",
                                      ("(" + p["license"] + ")") if p["license"] else "") if x)
        if credit:
            facts.append(credit)
        para(right, t, "   |   ".join(facts), "small").pack(fill="x")
        fields = [f for f in p["fields"] if not f.get("platform")]      # a platform's own settings sit under it
        entry = self.plugin_rows[p["id"]] = {"switch": switch, "dot": dot, "status": status, "form": None,
                                             "fields": {}, "holder": None, "form_fields": fields}
        if fields:
            entry["holder"] = tk.Frame(right, bg=t.bg)
            entry["holder"].pack(fill="x", pady=(4, 0))
            HawkButton(entry["holder"], t, "Settings", small=True,
                       command=lambda pid=p["id"]: self.toggle_settings(pid)).pack(anchor="w")
        self._paint_plugin(p["id"], p["state"], p["message"], p["enabled"])

    def _paint_plugin(self, pid, state, message, enabled):
        row = self.plugin_rows.get(pid)
        if row is None:
            return
        t = self.theme
        if state == "ready":
            colour, words = t.good, "running"
        elif state == "starting":
            colour, words = t.warn, "loading..."
        elif state == "error":
            colour, words = t.bad, "problem"
        elif enabled:
            colour, words = t.soft, "plugged in (loads when the show starts)"
        else:
            colour, words = t.line, "off"
        if message and state in ("ready", "error", "starting"):
            words += ": " + message
        row["dot"].set(colour)
        row["status"].configure(text=words, fg=t.bad if state == "error" else t.soft)
        row["switch"].set(enabled)
        if pid in self.chat_platform:
            self._paint_platform(self.chat_platform[pid])
        elif any(r["pid"] == pid for r in self.stream_rows.values()):     # the broadcast plugin went on or off
            for plat in self.platform_cards:
                self._paint_platform(plat)

    def _sync_plugin_rows(self):
        for p in self.app.plugins.describe():
            self._paint_plugin(p["id"], p["state"], p["message"], p["enabled"])

    def _toggle_form(self, key, holder, fields):
        row = self._form_row(key)
        if row["form"] is not None:
            row["form"].destroy()
            row["form"], row["fields"] = None, {}
            return
        t = self.theme
        form = tk.Frame(holder, bg=t.bg, highlightthickness=1, highlightbackground=t.line)
        form.pack(fill="x", pady=(6, 4))
        values = self.app.plugins.values(row.get("pid", key))
        controls = {}
        n = 0
        for f in fields:
            label(form, t, f["label"]).grid(row=n, column=0, sticky="w", padx=10, pady=4)
            value = values.get(f["key"], f["default"])
            if f["type"] == "checkbox":
                control = Switch(form, t, bool(value))
            elif f["type"] == "choice":
                control = Choice(form, t, [(c, c) for c in f["choices"]], value)
            else:
                control = Field(form, t, value, width=34, secret=f["type"] == "secret")
            control.grid(row=n, column=1, sticky="w", padx=10, pady=4)
            controls[f["key"]] = control
            n += 1
            if f.get("help"):
                label(form, t, f["help"], "small", wraplength=420).grid(row=n, column=1, sticky="w", padx=10)
                n += 1
            if f["type"] == "secret":
                label(form, t, "Private: kept in data/secrets.json, never shown in logs.", "small"
                      ).grid(row=n, column=1, sticky="w", padx=10)
                n += 1
        note = label(form, t, "", "soft")
        save = HawkButton(form, t, "Save", small=True, style="main",
                          command=lambda: self.save_plugin_form(key, note))
        save.grid(row=n, column=0, sticky="w", padx=10, pady=(4, 10))
        note.grid(row=n, column=1, sticky="w", padx=10, pady=(4, 10))
        row["form"], row["fields"], row["save"] = form, controls, save

    def save_plugin_form(self, key, note=None):
        row = self._form_row(key)
        pid, live = row.get("pid", key), bool(row.get("platform"))     # a platform's stream: used at the next Go live
        values = {}
        for name, control in row["fields"].items():
            values[name] = control.value() if isinstance(control, Field) else control.get()
        now_used = self.app.plugins.set_values(pid, values, live=live) or []
        fresh = self.app.plugins.values(pid)
        for name, control in row["fields"].items():          # show what was really saved (numbers are kept in range)
            if isinstance(control, Field) and control.cget("show") == "":
                control.put(fresh.get(name, ""))
        if note is not None:
            note.configure(text="Saved. Used the next time you press Go live." if live
                           else "Saved. Liveliness and the like are in use now; the rest is used the next time this "
                                "plugin starts." if now_used
                           else "Saved. Used the next time this plugin starts.")

    def _form_row(self, key):
        """The row a Settings form belongs to: a plugin's (its id), or a platform's stream ("studio:kick")."""
        return self.plugin_rows.get(key) or self.stream_rows[key]

    def toggle_settings(self, key):
        """Open or close the Settings form under a plugin, or under a platform's stream."""
        row = self._form_row(key)
        self._toggle_form(key, row["holder"], row["form_fields"])

    def switch_plugin(self, pid, on):
        """A plugin's own ON/OFF switch. For a chat plugin, its platform's switch changes with it."""
        if pid in self.plugin_rows:
            self.plugin_rows[pid]["switch"].set(on)
        self.app.set_plugin(pid, on)
        if pid in self.chat_platform:
            self._paint_platform(self.chat_platform[pid])

    # ---- platforms: each one's stream and chat together (under BROADCAST) -----------------
    @staticmethod
    def _platforms(plugins):
        """Each platform: the broadcast plugins that can send the stream there, and its chat plugins. In the order
        the broadcast plugins list them; a platform only a chat plugin names comes after them."""
        out = {}
        for p in plugins:
            if p["slot"] == "broadcast" and not p["problem"]:
                for entry in p["platforms"]:
                    out.setdefault(entry["id"], {"id": entry["id"], "name": entry["name"], "streams": [], "chats": []}
                                   )["streams"].append((p, entry))
        for p in plugins:
            if p["slot"] == "chat" and p["platform"]:
                out.setdefault(p["platform"], {"id": p["platform"], "name": platform_name(p["platform"]),
                                               "streams": [], "chats": []})["chats"].append(p)
        return list(out.values())

    def _platforms_block(self, body, platforms):
        t = self.theme
        label(body, t, "PLATFORMS: STREAM AND CHAT", "title").pack(fill="x", pady=(12, 2))
        para(body, t, PLATFORMS_ABOUT).pack(fill="x", pady=(0, 2))
        for plat in platforms:
            self._platform_card(body, plat)

    def _platform_card(self, parent, plat):
        t = self.theme
        card = tk.Frame(parent, bg=t.bg, highlightthickness=1, highlightbackground=t.line)
        card.pack(fill="x", pady=(8, 4))
        head = tk.Frame(card, bg=t.bg)
        head.pack(fill="x", padx=10, pady=(8, 2))
        both = Switch(head, t, False, command=lambda on, pid=plat["id"]: self.set_platform(pid, on))
        both.pack(side="left")
        label(head, t, plat["name"].upper(), "bold").pack(side="left", padx=(10, 0))
        words = label(head, t, "", "soft")
        words.pack(side="left", padx=12)
        inner = tk.Frame(card, bg=t.bg)
        inner.pack(fill="x", padx=(24, 10), pady=(0, 8))
        streams = [self._stream_row(inner, p, entry) for p, entry in plat["streams"]]
        for c in plat["chats"]:
            self._plugin_row(inner, c)
            self.chat_platform[c["id"]] = plat["id"]
        self.platform_cards[plat["id"]] = {"switch": both, "words": words, "streams": streams,
                                           "chats": [c["id"] for c in plat["chats"] if not c["problem"]]}
        self._paint_platform(plat["id"])

    def _stream_row(self, parent, p, entry):
        """A platform's stream: the broadcast plugin's switch for that platform, and that platform's settings."""
        t = self.theme
        key = f"{p['id']}:{entry['id']}"
        row = tk.Frame(parent, bg=t.bg)
        row.pack(fill="x", pady=(6, 2))
        left = tk.Frame(row, bg=t.bg, width=64)
        left.pack(side="left", anchor="n", padx=(0, 10))
        right = tk.Frame(row, bg=t.bg)
        right.pack(side="left", fill="x", expand=True)
        on = bool(self.app.plugins.values(p["id"]).get(entry["switch"]))
        switch = Switch(left, t, on, command=lambda yes, k=key: self.set_stream(k, yes))
        switch.pack()
        top = tk.Frame(right, bg=t.bg)
        top.pack(fill="x")
        label(top, t, f"Stream ({p['name']})", "bold").pack(side="left")
        dot = Dot(top, t)
        dot.pack(side="left", padx=(12, 6))
        status = label(top, t, "", "soft")
        status.pack(side="left")
        para(right, t, f"Your stream goes to {entry['name']} when you press Go live.").pack(fill="x")
        hosts = [n["host"] for n in p["network"] if n.get("platform") == entry["id"]]
        if hosts:
            para(right, t, f"Internet: {', '.join(hosts)} (approve {'it' if len(hosts) == 1 else 'them'} on the "
                           f"Internet page, under {entry['name']})", "small").pack(fill="x")
        fields = [f for f in p["fields"] if f.get("platform") == entry["id"] and f["key"] != entry["switch"]]
        info = self.stream_rows[key] = {"switch": switch, "dot": dot, "status": status, "form": None, "fields": {},
                                        "pid": p["id"], "platform": entry["id"], "setting": entry["switch"],
                                        "maker": p["name"], "holder": None, "form_fields": fields}
        if fields:
            info["holder"] = tk.Frame(right, bg=t.bg)
            info["holder"].pack(fill="x", pady=(4, 0))
            HawkButton(info["holder"], t, "Settings", small=True,
                       command=lambda k=key: self.toggle_settings(k)).pack(anchor="w")
        return key

    def set_stream(self, key, on):
        """A platform's Stream switch: saved, and handed to the broadcast plugin for its next Go live."""
        row = self.stream_rows[key]
        row["switch"].set(on)
        self.app.plugins.set_values(row["pid"], {row["setting"]: bool(on)}, live=True)
        self._paint_platform(row["platform"])

    def set_platform(self, plat_id, on):
        """The switch beside a platform's name: its stream and its chat, together."""
        card = self.platform_cards[plat_id]
        for key in card["streams"]:
            row = self.stream_rows[key]
            row["switch"].set(on)
            self.app.plugins.set_values(row["pid"], {row["setting"]: bool(on)}, live=True)
        for pid in card["chats"]:
            if self.plugin_rows[pid]["switch"].get() != bool(on):
                self.switch_plugin(pid, on)
        self._paint_platform(plat_id)

    def _paint_platform(self, plat_id):
        card = self.platform_cards.get(plat_id)
        if card is None:
            return
        streams = [self.stream_rows[k]["switch"].get() for k in card["streams"]]
        chats = [self.plugin_rows[c]["switch"].get() for c in card["chats"]]
        card["switch"].set(bool(streams + chats) and all(streams + chats))
        stream, chat = any(streams), any(chats)
        card["words"].configure(text="stream and chat" if stream and chat else "stream only" if stream
                                else "chat only" if chat else "off")
        for key in card["streams"]:
            self._paint_stream(key)

    def _paint_stream(self, key):
        t = self.theme
        row = self.stream_rows[key]
        if not row["switch"].get():
            colour, words = t.line, "off"
        elif not self.app.plugins.enabled(row["pid"]):
            colour, words = t.warn, f"on, but the {row['maker']} plugin is off (switch it on above), so nothing is sent"
        else:
            colour, words = t.good, "on: used when you press Go live"
        row["dot"].set(colour)
        row["status"].configure(text=words)

    def rescan_plugins(self):
        self.app.plugins.rescan()
        self._fill_plugins()
        self._entries_shown = None                  # names and groups may have changed even if the addresses did not
        self._refresh_internet()

    def check_gpu(self):
        self.gpu_words.configure(text="Checking...")

        def work():
            cards = gpu.describe(gpu.gpu_info())
            self.app.bus.publish("ui.gpu", cards or ["No NVIDIA graphics card was found (or its driver tool is missing)."])
        threading.Thread(target=work, name="gpu-check", daemon=True).start()

    # ======================================================================
    #  Page: Internet (the funnel)
    # ======================================================================
    def _page_internet(self, page):
        t = self.theme
        top = tk.Frame(page, bg=t.bg)
        top.pack(fill="x", padx=16, pady=(12, 0))
        label(top, t, "The funnel: the only door to the internet", "big").pack(fill="x")
        para(top, t, "PostHawk works offline. The only way anything here can reach the internet is through "
                     "this funnel, and only when three things are true: the funnel is open, the plugin listed "
                     "the exact destination it needs, and you approved it below. Everything else is blocked "
                     "and written to the log. The funnel is closed every time PostHawk starts.").pack(fill="x", pady=(2, 8))
        row = tk.Frame(top, bg=t.bg)
        row.pack(fill="x")
        self.funnel_button = HawkButton(row, t, "Open the funnel", command=self.toggle_funnel)
        self.funnel_button.pack(side="left")
        self.funnel_words = label(row, t, "", "bold")
        self.funnel_words.pack(side="left", padx=12)
        self._page_wall(top)
        label(top, t, "WHO MAY GO WHERE", "title").pack(fill="x", pady=(14, 2))
        para(top, t, "Grouped by platform, with one switch for each thing a plugin does there. A switch approves "
                     "every address listed under it.").pack(fill="x")
        self.entries_box = tk.Frame(top, bg=t.bg)
        self.entries_box.pack(fill="x")
        self.entry_switches, self.entry_notes, self.internet_groups = {}, {}, []
        label(top, t, "OPEN CONNECTIONS RIGHT NOW", "title").pack(fill="x", pady=(12, 2))
        self.conn_words = label(top, t, "None.", "soft")
        self.conn_words.pack(fill="x")
        row = tk.Frame(top, bg=t.bg)
        row.pack(fill="x", pady=(12, 0))
        HawkButton(row, t, "Run the leak test", command=self.leak_test, small=True).pack(side="left")
        self.leak_words = label(row, t, "Tries to get out past the guard. It should fail.", "soft")
        self.leak_words.pack(side="left", padx=10)
        label(top, t, "NETWORK LOG", "title").pack(fill="x", pady=(14, 4))
        self.net_feed = Feed(page, t, max_lines=300)
        self.net_feed.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        self._entries_shown = None
        if self.app.wall.status is not None:        # the wall was looked at before the window opened
            self._paint_wall(dict(self.app.wall.status, busy=self.app.wall.busy))

    def _page_wall(self, top):
        """The outer wall: Windows' own firewall blocks every program PostHawk starts (posthawk/wall.py)."""
        t = self.theme
        label(top, t, "THE OUTER WALL: WINDOWS' OWN FIREWALL", "title").pack(fill="x", pady=(14, 2))
        para(top, t, "A second wall, kept by Windows itself. Windows' firewall blocks every program PostHawk starts "
                     "(the AI helpers and FFmpeg) from the internet, so only PostHawk's main program, where this "
                     "funnel lives, can reach it. The funnel opens only while the wall is up. Building the wall or "
                     "taking it down asks Windows' permission (the usual yes/no prompt).").pack(fill="x")
        self.wall_words = label(top, t, "Checking the outer wall...", "bold")
        self.wall_words.pack(fill="x", pady=(6, 0))
        self.wall_list = para(top, t, "", "small")
        self.wall_list.pack(fill="x")
        row = tk.Frame(top, bg=t.bg)
        row.pack(fill="x", pady=(6, 0))
        self.wall_build = HawkButton(row, t, "Build the outer wall", command=self.build_wall, small=True)
        self.wall_build.pack(side="left")
        self.wall_check = HawkButton(row, t, "Check the wall", command=self.check_wall, small=True)
        self.wall_check.pack(side="left", padx=(8, 0))
        self.wall_down = HawkButton(row, t, "Take it down", command=self.take_wall_down, small=True)
        self.wall_down.pack(side="left", padx=(8, 0))
        self.wall_note = para(top, t, "", "soft")
        self.wall_note.pack(fill="x", pady=(4, 0))
        self.wall_state, self._wall_working, self._opening = None, False, False

    def build_wall(self):
        self._wall_job(self.app.wall.build, "Building the outer wall... Windows will ask for permission.")

    def check_wall(self):
        self._wall_job(self.app.wall.check, "Checking the outer wall...")

    def take_wall_down(self):
        self._wall_job(self.app.wall.take_down, "Taking the outer wall down... Windows will ask for permission.")

    def _wall_job(self, fn, words):
        """Building, checking and taking down take a few seconds (and Windows' prompt waits for you): not on the
        window's own thread, so the window never freezes."""
        if self._wall_working:
            return
        self._wall_working = True
        self.wall_words.configure(text=words, fg=self.theme.fg)

        def work():
            try:
                fn()
            finally:
                self.app.bus.publish("ui.wall.done", {})
        threading.Thread(target=work, name="outer-wall-job", daemon=True).start()

    def _paint_wall(self, st):
        t = self.theme
        self.wall_state = st
        if st.get("busy"):
            self.wall_words.configure(text=st["busy"], fg=t.fg)
        elif st["up"]:
            n = len(st["programs"])
            words = f"UP. Windows' firewall blocks {n} program{'s' if n != 1 else ''} PostHawk starts." if n else "UP."
            self.wall_words.configure(text=" ".join(w for w in (words, st.get("test", "")) if w), fg=t.good)
        else:
            self.wall_words.configure(text="DOWN. " + st["why"], fg=t.bad)
        lines = []
        for p in st["programs"]:
            where = (f"PostHawk's own copy of the Python in {p['home']}, at {p['program']}" if p["copy"]
                     else p["program"])
            line = f"{p['label']}: {where}. Used by {', '.join(p['used_by'])}."
            if p["kind"] == "ffmpeg" and p["outside"]:
                line += " It is outside the PostHawk folder, so the wall blocks it for your other programs too."
            lines.append(line + (f" Now: {p['state']}." if p.get("state") else ""))
        if len(st["problems"]) > 1:
            lines.append("Also: " + " ".join(st["problems"][1:4]))
        self.wall_list.configure(text="\n".join(lines))
        self.wall_note.configure(text=st.get("note", ""))
        self._refresh_internet()

    def toggle_funnel(self):
        """Closing is at once. Opening asks the outer wall first, which can take a moment, so it happens on a
        thread of its own; the funnel itself refuses to open while the wall is down."""
        funnel = self.app.funnel
        if funnel.is_open:
            funnel.set_open(False, "you closed it")
            self._refresh_internet()
            return
        if self._opening:
            return
        self._opening = True
        self.funnel_words.configure(text="Checking the outer wall first...", fg=self.theme.fg)

        def work():
            opened = False
            try:
                opened = funnel.set_open(True)
            finally:
                self.app.bus.publish("ui.funnel", {"opened": bool(opened)})
        threading.Thread(target=work, name="open-funnel", daemon=True).start()

    def leak_test(self):
        ok, words = self.app.funnel.leak_test()
        self.leak_words.configure(text=words, fg=self.theme.good if ok else self.theme.bad)
        return ok

    def approve_all(self, entries, yes):
        """One switch on the Internet page: every address listed under it."""
        for e in entries:
            self.app.funnel.approve(e["plugin"], e["host"], e["port"], yes)

    def _refresh_internet(self):
        t = self.theme
        funnel = self.app.funnel
        conns = funnel.connections()
        if funnel.is_open:
            self.net_dot.set(t.warn)
            self.net_words.configure(text=f"Internet funnel: OPEN ({len(conns)} connection{'s' if len(conns) != 1 else ''})")
            self.funnel_words.configure(text="OPEN. Only the approved destinations below can be reached.", fg=t.warn)
            self.funnel_button.set_text("Close the funnel")
        else:
            self.net_dot.set(t.line)
            self.net_words.configure(text="Internet funnel: CLOSED")
            wall = self.wall_state
            if self._opening:
                pass                        # "Checking the outer wall first..." stays until the answer comes
            elif wall is not None and not wall["up"] and not wall.get("busy"):
                self.funnel_words.configure(text="CLOSED. It opens only while the outer wall below is up, and the "
                                                 "wall is down.", fg=t.warn)
            else:
                self.funnel_words.configure(text="CLOSED. PostHawk cannot reach the internet.", fg=t.fg)
            self.funnel_button.set_text("Open the funnel")
        if conns:
            self.conn_words.configure(text="\n".join(
                f"{c['plugin']} -> {c['host']}:{c['port']}   open {c['seconds']}s   "
                f"sent {c['sent']:,} bytes   received {c['received']:,} bytes" for c in conns))
        else:
            self.conn_words.configure(text="None.")
        entries = funnel.entries()
        if entries == self._entries_shown:
            return
        self._entries_shown = entries
        for child in self.entries_box.winfo_children():
            child.destroy()
        self.entry_switches, self.entry_notes, self.internet_groups = {}, {}, []
        if not entries:
            para(self.entries_box, t, "No plugin has asked for internet access.").pack(fill="x")
        for title, rows in self._internet_groups(entries):
            self.internet_groups.append(title)
            label(self.entries_box, t, title.upper(), "bold").pack(fill="x", pady=(8, 2))
            for r in rows:
                self._entry_row(r, title)

    def _internet_groups(self, entries):
        """The approvals in groups: one per platform (in the Plugins page's order), then Other. In each group, one
        row per plugin, its stream first and then its chat, holding all the addresses it needs there."""
        plugins = {p["id"]: p for p in self.app.plugins.describe()}
        known = self._platforms(list(plugins.values()))
        order, names = [plat["id"] for plat in known], {plat["id"]: plat["name"] for plat in known}
        rows = {}
        for e in entries:
            p = plugins.get(e["plugin"])
            listed = p["network"] if p else []
            spot = next((i for i, n in enumerate(listed) if (n["host"], n["port"]) == (e["host"], e["port"])),
                        len(listed))
            plat = listed[spot].get("platform", "") if spot < len(listed) else ""
            row = rows.setdefault((plat, e["plugin"]), {"platform": plat, "plugin": e["plugin"], "entries": [],
                                                        "name": p["name"] if p else e["plugin"],
                                                        "slot": p["slot"] if p else ""})
            row["entries"].append((spot, e))
        groups = {}
        for row in rows.values():
            row["entries"] = [e for _, e in sorted(row["entries"], key=lambda x: (x[0], x[1]["host"]))]
            groups.setdefault(row["platform"], []).append(row)
        rank = {"broadcast": 0, "chat": 1}
        out = []
        for plat in sorted(groups, key=lambda g: (g == "", order.index(g) if g in order else len(order), g)):
            title = names.get(plat) or (platform_name(plat) if plat else "Other")
            out.append((title, sorted(groups[plat], key=lambda r: (rank.get(r["slot"], 2), r["name"]))))
        return out

    def _entry_row(self, r, title):
        """One switch for every address one plugin needs on one platform (Kick chat needs three)."""
        t = self.theme
        row = tk.Frame(self.entries_box, bg=t.bg)
        row.pack(fill="x", pady=(2, 4), padx=(12, 0))
        approved = [e["approved"] for e in r["entries"]]
        sw = Switch(row, t, all(approved), command=lambda yes, entries=r["entries"]: self.approve_all(entries, yes))
        sw.pack(side="left", anchor="n", padx=(0, 10))
        right = tk.Frame(row, bg=t.bg)
        right.pack(side="left", fill="x", expand=True)
        role = {"broadcast": "Stream", "chat": "Chat and events"}.get(r["slot"], "") if r["platform"] else ""
        label(right, t, f"{role}: {r['name']}" if role else r["name"], "bold").pack(fill="x")
        for e in r["entries"]:
            why = e["why"][len(title) + 2:] if e["why"].startswith(title + ": ") else e["why"]
            para(right, t, f"{e['host']} (port {e['port']})" + (f": {why}" if why else ""), "small").pack(fill="x")
        note = label(right, t, "", "soft")
        if any(approved) and not all(approved):
            note.configure(text="Only some of these are approved now. Switch it on to approve them all.", fg=t.warn)
            note.pack(fill="x")
        self.entry_switches[(r["platform"], r["plugin"])] = sw
        self.entry_notes[(r["platform"], r["plugin"])] = note

    def _net_line(self, line):
        tag = {"blocked": "bad", "refused": "warn", "open": "good"}.get(line.get("kind"))
        self.net_feed.add(f"{line['time']}  {line['text']}", tag)

    # ======================================================================
    #  Page: Settings
    # ======================================================================
    def _page_settings(self, page):
        t = self.theme
        s = self.app.settings
        body = self._scroll_page("settings").body
        self.setting_controls = {}

        def section(title, words=""):
            hline(body, t).pack(fill="x", pady=(10, 8))
            label(body, t, title, "bold").pack(fill="x")
            if words:
                para(body, t, words).pack(fill="x", pady=(0, 4))

        def row(text):
            r = tk.Frame(body, bg=t.bg)
            r.pack(fill="x", pady=3)
            label(r, t, text).pack(side="left", padx=(0, 12))
            return r

        label(body, t, "Settings", "big").pack(fill="x", pady=(4, 0))
        para(body, t, "Changes are saved as you make them and take effect right away.").pack(fill="x")

        section("TEXT SIZE")
        r = row("Make everything bigger or smaller")
        HawkButton(r, t, "A -", command=lambda: self.set_text_size(self.theme.size - 1), small=True).pack(side="left")
        HawkButton(r, t, "A +", command=lambda: self.set_text_size(self.theme.size + 1), small=True).pack(side="left", padx=6)
        self.size_words = label(r, t, f"size {t.size}", "soft")
        self.size_words.pack(side="left", padx=6)

        section("WHEN POSTHAWK OPENS")
        r = row("Play the intro (5 seconds; a click or any key skips it)")
        sw = Switch(r, t, bool(s.get("intro", True)), command=lambda on: s.set("intro", bool(on)))
        sw.pack(side="left")
        self.setting_controls["intro"] = sw

        section("READ FIRST (THE PRIORITY LANE)",
                "Messages of these kinds are read before regular chat, in the order they arrive, and are never "
                "thrown away. Everything else waits in the chat line.")
        kinds = s.get("show.priority_kinds", [])
        for kind in KINDS:
            if kind == CHAT:
                continue
            r = row(KIND_LABELS[kind])
            sw = Switch(r, t, kind in kinds, command=lambda on, k=kind: self.set_priority_kind(k, on))
            sw.pack(side="left")
            self.setting_controls["priority." + kind] = sw

        section("WHEN A PRIORITY MESSAGE ARRIVES WHILE A CHAT REPLY IS BEING SPOKEN")
        c = Choice(body, t, INTERRUPT_CHOICES, s.get("show.interrupt", "after_sentence"),
                   command=lambda v: s.set("show.interrupt", v))
        c.pack(anchor="w", pady=3)
        self.setting_controls["interrupt"] = c

        section("READING MESSAGES OUT LOUD")
        for key, text in (("read_priority_aloud", "Also read priority messages out before the reply (\"Sam donated $5: hello\"). "
                                                  "Off: the brain still sees them and answers"),
                          ("read_chat_aloud", "Read chat messages out before replying (\"Ana says: hello\")")):
            r = row(text)
            sw = Switch(r, t, bool(s.get("show." + key, False)), command=lambda on, k=key: s.set("show." + k, bool(on)))
            sw.pack(side="left")
            self.setting_controls[key] = sw

        section("TALKING ON ITS OWN",
                "When nobody is waiting, the AI can talk about today's topic (written on the Show page) for a few "
                "sentences, or react to something new on screen (with a vision plugin on). Any viewer message cuts "
                "in after the sentence being said.")
        r = row("Talk about today's topic when chat is quiet")
        sw = Switch(r, t, bool(s.get("show.monologue", True)), command=lambda on: s.set("show.monologue", bool(on)))
        sw.pack(side="left")
        self.setting_controls["monologue"] = sw
        r = row("React to what is on screen when chat is quiet")
        sw = Switch(r, t, bool(s.get("show.react_to_screen", True)),
                    command=lambda on: s.set("show.react_to_screen", bool(on)))
        sw.pack(side="left")
        self.setting_controls["react_to_screen"] = sw
        r = row("Let the AI move its avatar with short stage directions (*flutters*, *winks*). They are never said "
                "or shown; a KaliburOfKuda layer acts on them")
        sw = Switch(r, t, bool(s.get("show.avatar_cues", False)),
                    command=lambda on: s.set("show.avatar_cues", bool(on)))
        sw.pack(side="left")
        self.setting_controls["avatar_cues"] = sw
        self._number(body, "monologue_quiet_seconds", "Start after chat has been quiet for this many seconds", 10, 600)
        para(body, t, "Shorter keeps the stream lively; longer gives each talk more room to be new. Either way it "
                      "does not repeat itself: every sentence it says is remembered, and a repeat is held back and "
                      "swapped for something new. When someone talked to it recently, its next talk starts from "
                      "what they said.", "soft").pack(fill="x", pady=(0, 4))

        section("REGULAR CHAT", "A busy chat sends more than anyone can answer, so the chat line is allowed to forget. "
                                "It is also fair: each viewer has one turn waiting (a second message joins their "
                                "first), and viewers take turns, whoever was answered longest ago going first.")
        r = row("Leave out promotion spam (\"find me on Discord\", \"I can get you more viewers\"). Someone who "
                "sends two is left out for the rest of the show")
        sw = Switch(r, t, bool(s.get("show.leave_out_spam", True)),
                    command=lambda on: s.set("show.leave_out_spam", bool(on)))
        sw.pack(side="left")
        self.setting_controls["leave_out_spam"] = sw
        r = row("When several are waiting, answer the")
        c = Choice(r, t, [("newest", "Newest"), ("oldest", "Oldest")], s.get("show.chat_pick", "newest"),
                   command=lambda v: s.set("show.chat_pick", v))
        c.pack(side="left")
        self.setting_controls["chat_pick"] = c
        self._number(body, "chat_stale_seconds", "Forget an unanswered chat message after this many seconds", 5, 3600)
        self._number(body, "chat_queue_max", "Keep at most this many chat messages waiting", 1, 1000)
        self._number(body, "let_chat_in_after",
                     "Answer one chat message after this many priority messages in a row (0 = never)", 0, 100)

        section("PACING AND SAFETY")
        self._number(body, "output_delay_seconds",
                     "Wait this many seconds before each sentence is spoken (time to press Skip)", 0, 30)
        self._number(body, "brain_wait_seconds", "Give up on a reply if the brain is silent for this many seconds", 2, 600)
        self._number(body, "max_message_chars", "Cut viewer messages longer than this many letters", 20, 4000)
        r = row("Keep viewer messages in the log file (off = more private)")
        sw = Switch(r, t, bool(s.get("log_chat_text", False)), command=lambda on: s.set("log_chat_text", bool(on)))
        sw.pack(side="left")
        self.setting_controls["log_chat_text"] = sw

        section("FILES", "Your settings, your character (character.json), today's topic (today.txt) and the logs "
                         "are plain text files in the data and logs folders.")
        r = tk.Frame(body, bg=t.bg)
        r.pack(fill="x", pady=(3, 16))
        for text, target in (("Open the data folder", self.app.paths.data),
                             ("Open the logs folder", self.app.paths.logs)):
            HawkButton(r, t, text, small=True, command=lambda p=target: open_in_file_manager(p)).pack(side="left", padx=(0, 6))

    def _number(self, body, key, text, low, high):
        t = self.theme
        s = self.app.settings
        r = tk.Frame(body, bg=t.bg)
        r.pack(fill="x", pady=3)
        field = Field(r, t, self._tidy(s.number("show." + key, low, low, high)), width=7)
        field.pack(side="left", padx=(0, 10))
        label(r, t, text).pack(side="left")

        def commit(event=None):
            try:
                value = min(max(float(field.value()), low), high)
            except ValueError:
                value = s.number("show." + key, low, low, high)
            value = int(value) if value == int(value) else value
            if value != s.get("show." + key):
                s.set("show." + key, value)
            field.put(self._tidy(value))
        field.bind("<Return>", commit)
        field.bind("<FocusOut>", commit)
        field.commit = commit
        self.setting_controls[key] = field

    @staticmethod
    def _tidy(number):
        return str(int(number)) if float(number) == int(number) else str(number)

    def set_text_size(self, size):
        self.theme.set_size(size)
        self.app.settings.set("text_size", self.theme.size)
        self.size_words.configure(text=f"size {self.theme.size}")

    def set_priority_kind(self, kind, on):
        kinds = [k for k in self.app.settings.get("show.priority_kinds", []) if k != kind]
        if on:
            kinds.append(kind)
        self.app.settings.set("show.priority_kinds", [k for k in KINDS if k in kinds])

    # ======================================================================
    #  Pages: Log and Help
    # ======================================================================
    def _page_log(self, page):
        t = self.theme
        head = tk.Frame(page, bg=t.bg)
        head.pack(fill="x", padx=16, pady=(12, 6))
        label(head, t, "What happened", "big").pack(side="left")
        HawkButton(head, t, "Open the logs folder", small=True,
                   command=lambda: open_in_file_manager(self.app.paths.logs)).pack(side="right")
        pick = tk.Frame(page, bg=t.bg)
        pick.pack(fill="x", padx=16, pady=(0, 6))
        label(pick, t, "Show:", "small").pack(side="left", padx=(0, 8))
        self.log_choice = Choice(pick, t, [("all", "Everything")] + [(p.lower(), f"{p} stream") for p in STREAM_LOGS],
                                 "all", command=self.show_log)
        self.log_choice.pack(side="left")
        self.log_note = para(page, t, "")
        self.log_feed = Feed(page, t, max_lines=1000)
        self.log_feed.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        self.stream_feed = Feed(page, t, max_lines=STREAM_LOG_LINES)
        self.log_view = "all"
        self.log_seen = None

    def show_log(self, view):
        """Everything PostHawk did, or what it sent one platform while live (that platform's own log, kept
        by the Studio as logs/stream_<platform>.log, with the first 30 seconds of the stream beside it)."""
        self.log_view = view
        if view == "all":
            self.log_note.pack_forget()
            self.stream_feed.pack_forget()
            self.log_feed.pack(fill="both", expand=True, padx=16, pady=(0, 12))
            return
        self.log_feed.pack_forget()
        self.log_note.pack(fill="x", padx=16, pady=(0, 6))
        self.stream_feed.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        self.log_seen = None
        self._refresh_stream_log()

    def _refresh_stream_log(self):
        name = dict((p.lower(), p) for p in STREAM_LOGS)[self.log_view]
        log = self.app.paths.logs / f"stream_{self.log_view}.log"
        flv = self.app.paths.logs / f"stream_{self.log_view}.flv"
        try:
            seen = (log.stat().st_mtime, log.stat().st_size)
        except OSError:
            seen = None
        try:
            flv_size = flv.stat().st_size
        except OSError:
            flv_size = None
        if seen == self.log_seen and seen is not None:
            return
        self.log_seen = seen
        note = (f"What PostHawk sent {name} each time it went live: every answer {name} gave, what kind of video "
                f"and sound went out, and every 10 seconds how it was going. Lines starting with PROBLEM are the "
                f"ones to look at. The file is logs/{log.name}.")
        if flv_size is not None:
            note += (f" The first 30 seconds of the last stream are in logs/{flv.name} ({flv_size / 1e6:,.1f} MB): "
                     "any video player opens it. It shows what was on stream, so share it only with someone you "
                     "trust.")
        self.log_note.configure(text=note)
        lines = stream_log_tail(log, STREAM_LOG_LINES)
        if not lines:
            self.stream_feed.set_lines([(f"Nothing sent to {name} yet. This fills in when you go live on {name} "
                                         "from the Studio page.", "soft")])
            return
        self.stream_feed.set_lines([(line, "warn" if "PROBLEM" in line else "bold" if line.startswith("=====")
                                     else None) for line in lines])

    def _log_line(self, line):
        tag = {"good": "good", "warn": "warn", "bad": "bad"}.get(line.get("level"))
        self.log_feed.add(f"{line['time']}  {line['text']}", tag)

    def _page_help(self, page):
        self.help_feed = Feed(page, self.theme, max_lines=2000)
        self.help_feed.pack(fill="both", expand=True, padx=16, pady=12)
        try:
            text = (self.app.paths.docs / "QUICK_START.md").read_text(encoding="utf-8")
        except OSError:
            text = "# Help\nThe quick start guide (docs/QUICK_START.md) was not found."
        lines = []
        for raw in text.splitlines():
            if raw.startswith("# "):
                lines.append((raw[2:], "big"))
            elif raw.startswith("## "):
                lines.append((raw[3:], "bold"))
            else:
                lines.append((raw.replace("**", "").replace("`", ""), None))
        self.help_feed.set_lines(lines)

    # ======================================================================
    #  Messages from the rest of the app
    # ======================================================================
    def _pump(self):
        """Empty the letterbox. Runs on the main thread a few times a second."""
        if self._closing:
            return
        COUNTS["rounds"] += 1
        try:
            for _ in range(300):
                msg = self.box.get_nowait()
                if msg is None:
                    break
                self._handle(msg[0], msg[1])
            if self._studio_frame is not None:
                frame, self._studio_frame = self._studio_frame[0], None
                self._studio_picture(frame)
            if self._studio_sound is not None:
                sound, self._studio_sound = self._studio_sound[0], None
                self.studio.sound_meters(sound)
        except Exception:
            self._callback_problem(*sys.exc_info())
        self._pump_id = self.root.after(60, self._pump)

    def _every_second(self):
        if self._closing:
            return
        try:                                    # one chain of these only, even when called directly
            self.root.after_cancel(self._second_id)
        except Exception:
            pass
        try:
            if self.page in self.fits:
                self.fits[self.page].fit()
            if self.page == "internet" or self.app.funnel.is_open:
                self._refresh_internet()
            if self.page == "log" and self.log_view != "all":
                self._refresh_stream_log()
        except Exception:
            self._callback_problem(*sys.exc_info())
        self._second_id = self.root.after(1000, self._every_second)

    def _handle(self, topic, data):
        if topic == "audience":
            self._chat_line(data)
        elif topic == "audience.blocked":
            self.chat_feed.add(f"{time.strftime('%H:%M:%S')}  {data['summary']}  (by {data['by']})", "soft")
        elif topic == "lanes":
            self._lanes(data)
        elif topic == "show":
            self._show_state(data["state"])
            self._sync_plugin_rows()
        elif topic == "turn.start":
            if data["event"].get("kind") == MONOLOGUE:
                words = str(data.get("summary") or "talking about today's topic (chat is quiet)")
                self.on_air.add("On its own:  " + words[:1].lower() + words[1:], "soft")
            else:
                self.on_air.add("Answering:  " + data["summary"], "soft")
        elif topic == "say":
            self.on_air.add(data["text"], "star" if data.get("origin") == "announce" else None)
        elif topic == "turn.end":
            if data.get("cut"):
                self.on_air.add(CUT_WORDS.get(data.get("why") or "", "(cut short)"), "soft")
        elif topic == "plugin":
            self._paint_plugin(data["id"], data["state"], data["message"], self.app.plugins.enabled(data["id"]))
            if self.state == "starting":
                self._show_state("starting")
        elif topic == "log":
            self._log_line(data)
        elif topic == "net":
            self._net_line(data)
            self._refresh_internet()
        elif topic == "ui.gpu":
            self.gpu_words.configure(text="\n".join(data))
        elif topic == "ui.wall":
            self._paint_wall(data)
        elif topic == "ui.wall.done":
            self._wall_working = False
            if self.app.wall.status is not None:
                self._paint_wall(dict(self.app.wall.status, busy=self.app.wall.busy))
        elif topic == "ui.funnel":
            self._opening = False
            self._refresh_internet()
        elif topic == "ui.studio.preview":
            self._studio_frame = (data,)        # drawn once per round: only the newest picture matters
        elif topic == "ui.studio.live":
            self.studio.live_state(data if isinstance(data, dict) else {})
        elif topic == "ui.studio.state":
            self.studio.state(data.get("words", ""))
        elif topic == "ui.studio.sound":
            self._studio_sound = (data if isinstance(data, dict) else None,)    # only the newest meters matter

    def _callback_problem(self, kind, value, trace):
        """A mistake inside the window's own code must not close the window."""
        text = "".join(traceback.format_exception(kind, value, trace))
        self.problems.append(text)
        try:
            with open(self.app.paths.logs / "core_errors.log", "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S window\n") + text + "\n")
        except OSError:
            pass
        self.app.log.write(f"The window had an internal problem ({kind.__name__}: {value}). "
                           f"Details are in logs/core_errors.log.", "bad")

    # ======================================================================
    #  Buttons in the frame, and closing
    # ======================================================================
    def _panic(self):
        self.app.panic()
        self.hint.configure(text="Everything was stopped. The internet funnel is closed.")
        self._refresh_internet()

    def close(self):
        if self._closing:
            return
        self._closing = True
        for timer in (self._pump_id, self._second_id):
            try:
                self.root.after_cancel(timer)
            except Exception:
                pass
        if self.intro is not None:
            self.intro.stop()
            self.intro = None
        try:
            self.studio.close()
        except Exception:
            pass
        try:
            self.app.settings.set("window_size", f"{self.root.winfo_width()}x{self.root.winfo_height()}"
                                  if self.root.winfo_width() > 200 else self.app.settings.get("window_size"))
        except Exception:
            pass
        self.app.bus.close(self.box)
        try:
            self.root.withdraw()                # disappear at once; unloading plugins can take a few seconds
        except Exception:
            pass
        try:
            self.app.shutdown()
        finally:
            self.root.destroy()


def _inside(widget, container):
    """True when `widget` is `container` or somewhere inside it."""
    while widget is not None and not isinstance(widget, str):
        if widget is container:
            return True
        widget = getattr(widget, "master", None)
    return False
