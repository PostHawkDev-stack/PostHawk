"""Where your choices are remembered.

Everything is kept in plain text files you can open with Notepad:
    data/settings.json   your choices (colors, text size, show rules, which plugins are on)
    data/secrets.json    private values a plugin needs (for example a stream key)
    data/character.json  who the AI is (the Character page; see character.py)
    data/today.txt       what today's stream is about (the Show page)
    data/persona.txt     the old character notes: read once to fill character.json, then left alone

The "data" folder is yours. It is never uploaded anywhere and it is left out of
the GitHub release (see .gitignore), so private values cannot leak that way.
"""
import copy
import json
import os
import re
import threading
from pathlib import Path

from .events import DEFAULT_PRIORITY_KINDS

SETTINGS_VERSION = 2       # raised whenever an older settings file needs a one-time update (see _upgrade)

DEFAULTS = {
    "settings_version": SETTINGS_VERSION,
    "theme": {
        "background": "#000000",   # the window background (black by default)
        "text": "#FFFFFF",         # normal text (white by default)
        "soft": "#A8A8A8",         # less important text
        "line": "#333333",         # thin separator lines and borders
        "field": "#151515",        # typing boxes and buttons
        "hover": "#2B2B2B",        # a button under the mouse
        "good": "#4ADE80",         # "ready / live"
        "warn": "#FBBF24",         # "waiting / paused"
        "bad": "#F87171",          # "problem"
        "star": "#FFD54A",         # priority messages
        "danger": "#B3001B",       # the STOP EVERYTHING button
    },
    "text_size": 11,
    "window_size": "1180x780",
    "intro": True,                       # play the five-second intro when PostHawk opens
    "show": {
        "priority_kinds": list(DEFAULT_PRIORITY_KINDS),   # read before regular chat
        "interrupt": "after_sentence",   # after_sentence | after_reply | now
        "read_priority_aloud": False,    # also say "Sam donated $5: hello" before the brain's reply (off: no doubling)
        "read_chat_aloud": False,        # say "Sam says: hello" before replying
        "chat_pick": "newest",           # newest | oldest (among viewers who take turns alike; see lanes.py)
        "leave_out_spam": True,          # leave out promotion spam ("find me on Discord", "more viewers")
        "chat_queue_max": 50,            # regular chat messages kept waiting at most
        "chat_stale_seconds": 90,        # unanswered chat older than this is forgotten
        "creator_stale_seconds": 30,     # what you said on the mic is let go if not answered within this
        "gift_group_seconds": 12,        # gifted subs from one person within this time are read as one
        "gift_settle_seconds": 3,        # wait this long after the last gift of a burst before reading it
        "let_chat_in_after": 0,          # after this many priority messages in a row, answer one chat (0 = never)
        "output_delay_seconds": 0,       # pause before each sentence is spoken (time to press Skip)
        "brain_wait_seconds": 45,        # give up on a reply if the brain is silent this long
        "max_message_chars": 300,        # longer viewer messages are cut
        "memory_turns": 12,              # how many recent exchanges the brain is shown
        "monologue": True,               # talk about today's topic when chat is quiet (only if a topic is written)
        "monologue_quiet_seconds": 30,   # how long chat must be quiet before it does
        "react_to_screen": True,         # react to what a vision plugin saw on screen when chat is quiet
        "avatar_cues": False,            # the AI may write short *stage directions* to move its avatar (never said)
        "caption_chars_per_second": 15,  # reading speed when no voice plugin is on
        "caption_min_seconds": 1.0,
    },
    "kalibur_folder": "",                # KaliburOfKuda's folder, once found or chosen (Open KaliburOfKuda)
    "log_chat_text": False,              # keep viewer messages out of the log file unless you turn this on
    "plugins": {},                       # plugin id -> {"enabled": bool, "values": {...}}
}

DEFAULT_PERSONA = """\
# Persona notes (placeholder). Lines starting with # are ignored.
# Describe your streamer here: name, personality, how they talk, what they never say.
# The brain plugin receives this text with every message.
You are the host of a live "just chatting" stream. Be friendly, natural and brief.
Answer in one to three short spoken sentences. Never read out links or personal details.
"""

_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


class Paths:
    """Where things live. `home` is where the data and logs folders go (tests use a temporary one)."""

    def __init__(self, root, home=None):
        self.root = Path(root)
        self.home = Path(home) if home else self.root
        self.plugins = self.root / "plugins"
        self.docs = self.root / "docs"
        self.data = self.home / "data"
        self.logs = self.home / "logs"

    def make(self):
        self.data.mkdir(parents=True, exist_ok=True)
        self.logs.mkdir(parents=True, exist_ok=True)


def _merge(base, extra):
    """Copy `extra` over `base`, going into nested dictionaries. Unknown keys are kept."""
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value
    return base


def _write_json(path, data):
    """Write to a temporary file first, then swap it in, so a crash can never leave half a file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def _read_json(path, notices, what):
    path = Path(path)
    if not path.is_file():
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("the file does not hold a settings table")
        return data
    except (OSError, ValueError) as e:
        broken = path.with_name(path.stem + ".broken" + path.suffix)
        try:
            os.replace(path, broken)
            notices.append(f"The {what} file could not be read ({e}). It was set aside as {broken.name} "
                           f"and PostHawk started with a fresh one.")
        except OSError:
            notices.append(f"The {what} file could not be read ({e}). PostHawk is using the defaults.")
        return {}


class Settings:
    def __init__(self, path):
        self.path = Path(path)
        self.notices = []                 # problems the user should be told about (shown on the Log page)
        self.updates = []                 # one-time changes made to an older settings file (also on the Log page)
        self.watch = None                   # called (key, before, after) when a "show." setting changes
        self._lock = threading.RLock()
        raw = _read_json(self.path, self.notices, "settings")
        self._data = _merge(copy.deepcopy(DEFAULTS), raw)
        self._repair()
        self._upgrade(raw)

    def _upgrade(self, raw):
        """Bring a settings file saved by an older PostHawk up to date, once."""
        version = raw.get("settings_version", 1) if raw else SETTINGS_VERSION
        if not isinstance(version, int) or version >= SETTINGS_VERSION:
            return
        if version < 2 and self._data["show"].get("read_priority_aloud") is True:
            # 2026-11-14: reading a donation out before the brain's reply said it twice, so this is now off.
            self._data["show"]["read_priority_aloud"] = False
            self.updates.append("Donations, subs and raids are no longer read out before the reply: the brain "
                                "answers them directly. To hear them read out too, switch it on in Settings, "
                                "READING MESSAGES OUT LOUD.")
        self._data["settings_version"] = SETTINGS_VERSION
        self.save()

    def _repair(self):
        """A typo in settings.json must never stop the app from opening."""
        theme = self._data.get("theme")
        if not isinstance(theme, dict):
            theme = self._data["theme"] = {}
        for key, default in DEFAULTS["theme"].items():
            if not isinstance(theme.get(key), str) or not _COLOR.match(theme[key]):
                theme[key] = default
        try:
            self._data["text_size"] = min(max(int(self._data.get("text_size", 11)), 8), 24)
        except (TypeError, ValueError):
            self._data["text_size"] = 11
        if not isinstance(self._data.get("show"), dict):
            self._data["show"] = copy.deepcopy(DEFAULTS["show"])
        if not isinstance(self._data.get("plugins"), dict):
            self._data["plugins"] = {}

    # ---- reading and writing one value, e.g. get("show.interrupt") ------------
    def get(self, dotted, default=None):
        with self._lock:
            node = self._data
            for part in dotted.split("."):
                if not isinstance(node, dict) or part not in node:
                    return default
                node = node[part]
            return copy.deepcopy(node) if isinstance(node, (dict, list)) else node

    def set(self, dotted, value, save=True):
        before = self.get(dotted) if self.watch is not None else None
        with self._lock:
            node = self._data
            parts = dotted.split(".")
            for part in parts[:-1]:
                if not isinstance(node.get(part), dict):
                    node[part] = {}
                node = node[part]
            node[parts[-1]] = value
            if save:
                self.save()
        if self.watch is not None and dotted.startswith("show.") and before != value:
            try:
                self.watch(dotted, before, value)
            except Exception:
                pass

    def number(self, dotted, default, low, high):
        """A number setting that is always inside sensible limits, whatever the file says."""
        try:
            value = float(self.get(dotted, default))
        except (TypeError, ValueError):
            value = float(default)
        if value != value:
            value = float(default)
        return min(max(value, low), high)

    def save(self):
        with self._lock:
            try:
                _write_json(self.path, self._data)
            except OSError as e:
                self.notices.append(f"Could not save settings: {e}")

    # ---- plugins ---------------------------------------------------------------
    def plugin_enabled(self, plugin_id, default=False):
        with self._lock:
            entry = self._data["plugins"].get(plugin_id)
            if isinstance(entry, dict) and isinstance(entry.get("enabled"), bool):
                return entry["enabled"]
            return bool(default)

    def set_plugin_enabled(self, plugin_id, on):
        with self._lock:
            entry = self._data["plugins"].setdefault(plugin_id, {})
            entry["enabled"] = bool(on)
            self.save()

    def plugin_values(self, plugin_id):
        with self._lock:
            entry = self._data["plugins"].get(plugin_id)
            values = entry.get("values") if isinstance(entry, dict) else None
            return copy.deepcopy(values) if isinstance(values, dict) else {}

    def set_plugin_values(self, plugin_id, values):
        with self._lock:
            entry = self._data["plugins"].setdefault(plugin_id, {})
            entry["values"] = dict(values)
            self.save()


class Secrets:
    """Private values (stream keys, tokens). Kept apart from settings so they are never shown,
    never written to a log and never included when you share your settings."""

    def __init__(self, path):
        self.path = Path(path)
        self.notices = []
        self._lock = threading.Lock()
        self._data = _read_json(self.path, self.notices, "secrets")

    def get(self, plugin_id):
        with self._lock:
            values = self._data.get(plugin_id)
            return dict(values) if isinstance(values, dict) else {}

    def set(self, plugin_id, key, value):
        with self._lock:
            entry = self._data.setdefault(plugin_id, {})
            if not isinstance(entry, dict):
                entry = self._data[plugin_id] = {}
            if value:
                entry[key] = str(value)
            else:
                entry.pop(key, None)
            try:
                _write_json(self.path, self._data)
            except OSError as e:
                self.notices.append(f"Could not save a private value: {e}")


def load_persona(paths):
    """The character notes, without the # comment lines. Makes the placeholder file on first run."""
    path = paths.data / "persona.txt"
    try:
        if not path.is_file():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(DEFAULT_PERSONA, encoding="utf-8")
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = DEFAULT_PERSONA.splitlines()
    return "\n".join(l for l in lines if not l.lstrip().startswith("#")).strip()[:4000]
