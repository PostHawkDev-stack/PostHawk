"""What a plugin is, and the code that finds, loads and runs plugins.

A plugin is a folder inside "plugins" holding two files:
    plugin.json   a small description card (name, which slot it fits, what it needs)
    plugin.py     the code: a class named Plugin, based on one of the classes below

SLOTS are the sockets on the base. Each plugin fits exactly one slot.
docs/PLUGIN_GUIDE.md walks through writing one, with a full example.

How plugins are kept from hurting the show:
- every plugin runs on its own thread with its own letterbox, so a slow one
  only delays itself;
- every call into a plugin is wrapped: if it crashes, the problem is logged in
  plain words and the show goes on; after 5 problems in a row it is switched off;
- a plugin has no internet unless it asks for it in plugin.json AND you approve
  it AND the funnel is open (see funnel.py).
"""
import importlib.abc
import importlib.util
import itertools
import json
import re
import sys
import threading
import time
import traceback

from .textutil import SentenceSplitter

SLOTS = [
    {"id": "brain", "name": "Brain", "many": False,
     "about": "The AI model that writes the replies. One at a time."},
    {"id": "voice", "name": "Voice", "many": False,
     "about": "Turns the replies into speech. One at a time. With none, replies are shown as captions."},
    {"id": "chat", "name": "Chat and events", "many": True,
     "about": "Where chat, donations, subs and raids come from."},
    {"id": "hearing", "name": "Hearing", "many": True,
     "about": "Lets the AI hear you: your microphone, turned into words on this computer. You are answered "
              "after donations, subs and raids, and before regular chat."},
    {"id": "vision", "name": "Vision", "many": True,
     "about": "Lets the AI see a screen, a window or a camera, as short text notes."},
    {"id": "filter", "name": "Safety filters", "many": True,
     "about": "Check viewer messages before they are read, and replies before they are said."},
    {"id": "broadcast", "name": "Broadcast", "many": True,
     "about": "Sends the finished stream out using your stream key."},
    {"id": "extra", "name": "Extras", "many": True,
     "about": "Anything else: an avatar, an overlay, sound effects."},
]
SLOT_IDS = [s["id"] for s in SLOTS]

# Which messages each slot's letterbox receives (the full list is in docs/HOW_IT_WORKS.md).
TOPICS = {
    "brain": ["brain.ask"],
    "voice": ["say"],
    "chat": [],
    "hearing": ["say", "voice.said", "turn.*", "show"],
    "vision": [],
    "filter": [],
    "broadcast": ["show", "say", "turn.*", "audience", "voice.said", "voice.audio", "studio.*", "x.mouth"],
    "extra": ["audience", "lanes", "turn.*", "say", "voice.said", "show", "vision.note", "x.*"],
}

FIELD_TYPES = ("text", "number", "checkbox", "choice", "secret")
_ID = re.compile(r"^[a-z0-9_]{1,40}$")
_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,39}$")
_MODULE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,60}$")
_counter = itertools.count(1)


class _Beside(importlib.abc.MetaPathFinder):
    """Lets a plugin import the files that sit next to its plugin.py ("import kick_api"), without touching
    Python's module search path.

    Until step 97 the loader put the plugin's folder at the front of sys.path while it loaded the plugin, and
    took it out again. Every plugin does that on its own thread, at the same time, when a show starts; and
    Python walks sys.path entry by entry while it looks for a module. An entry taken out by one thread makes
    another thread's walk step over the next entry: when that was the plugin's own folder, its import failed
    ("No module named 'vtube_studio_api'", 3 starts in 82 on the test PC, 2026-12-03/04), and when it was one
    of Python's own folders, something else failed (step 84). Nothing is put in or taken out now.

    While a plugin is being loaded, its own folder is looked in first (so two plugins may each have a file of
    the same name). Afterwards any plugin's file can still be found by its name, for an import made later.
    A file named like one of Python's own modules is never used: Python's own always wins."""

    def __init__(self):
        self.loading = threading.local()            # .folder: the plugin folder this thread is loading from
        self.known = {}                             # module name -> the file (or package folder) it is

    @staticmethod
    def _here(folder, name):
        file = folder / (name + ".py")
        if file.is_file():
            return file
        package = folder / name / "__init__.py"
        return package if package.is_file() else None

    def learn(self, folder):
        """Remember the files beside this plugin, so an import the plugin makes later (not while it is being
        loaded) still finds them. A name another plugin already uses keeps the file it had."""
        for file in sorted(folder.glob("*.py")):           # folder: a pathlib.Path
            if file.stem != "plugin" and file.stem.isidentifier() and file.stem not in sys.stdlib_module_names:
                self.known.setdefault(file.stem, file)

    def find_spec(self, name, path=None, target=None):
        if path is not None or "." in name or name in sys.stdlib_module_names or not name.isidentifier():
            return None                             # only whole modules of a plugin's own
        folder = getattr(self.loading, "folder", None)
        file = self._here(folder, name) if folder is not None else None
        if file is None:
            file = self.known.get(name)
            if file is None or not file.is_file():
                return None
        else:
            self.known[name] = file
        inside = [str(file.parent)] if file.name == "__init__.py" else None
        return importlib.util.spec_from_file_location(name, file, submodule_search_locations=inside)


_BESIDE = _Beside()
sys.meta_path.insert(0, _BESIDE)                    # once, as PostHawk starts, before any plugin thread exists

# Platforms, by the names people know them by. A chat plugin names its platform in plugin.json ("platform":
# "kick"), and a broadcast plugin lists the platforms it sends the stream to ("platforms"). The Plugins page then
# shows each platform's stream and chat together, and the Internet page groups their addresses.
PLATFORM_NAMES = {"kick": "Kick", "twitch": "Twitch", "youtube": "YouTube"}


class PluginError(Exception):
    """A problem with a plugin, worded for the person using the app."""


# =============================================================================
#  The classes a plugin is based on
# =============================================================================
class Plugin:
    """Things every plugin can do. Base your class on one of the slot classes below."""
    slot = "extra"
    tick_seconds = 0            # set above 0 to have tick() called this often while running

    def __init__(self):
        self.id = ""            # the folder name
        self.name = ""          # the display name from plugin.json
        self.folder = None      # the plugin's own folder (a pathlib.Path)
        self.settings = {}      # the values from the Settings form on the Plugins page
        self._host = None

    # ---- you may write these ---------------------------------------------------
    def start(self):
        """Called once when the plugin is switched on. Load what you need here."""

    def stop(self):
        """Called once when the plugin is switched off. Free what you loaded."""

    def tick(self):
        """Called every tick_seconds while running (if tick_seconds is above 0)."""

    def cancel(self):
        """Stop what you are doing right now (a reply, a spoken sentence).
        May be called from another thread while your code is busy, so keep it tiny:
        usually it just sets a flag that your loop checks."""

    def on_event(self, topic, data):
        """Extras and broadcast plugins receive show messages here."""

    # ---- you may call these ------------------------------------------------------
    @property
    def stopping(self):
        """True once the plugin is being switched off. Long loops should check this."""
        return self._host is not None and self._host.stop_flag.is_set()

    def wait(self, seconds):
        """Sleep, but wake up at once if the plugin is being switched off.
        Returns True to keep going, False when it is time to stop."""
        if self._host is None:
            time.sleep(seconds)
            return True
        return not self._host.stop_flag.wait(seconds)

    def log(self, text, level="info"):
        """Write a line to the Log page. level: info | good | warn | bad"""
        if self._host is not None:
            self._host.manager.log.write(f"[{self.name}] {text}", level)

    def status(self, text):
        """A short note shown next to the plugin on the Plugins page, e.g. 'model loaded'."""
        if self._host is not None:
            self._host.set_message(str(text))

    def connect(self, host, port, tls=True, timeout=10):
        """Open an internet connection THROUGH THE FUNNEL. Only works if this destination is listed
        under "network" in plugin.json, the user approved it and the funnel is open.
        Otherwise it raises posthawk.funnel.Blocked with the reason."""
        if self._host is None:
            raise PluginError("this plugin is not running inside PostHawk")
        return self._host.manager.funnel.connect(self.id, host, port, tls=tls, timeout=timeout)

    def internet_door(self):
        """A proxy address for this plugin's HELPER program, which the outer wall keeps off the internet:
        "http://posthawk:<key>@127.0.0.1:<port>". The helper reaches the internet through it, and only
        through the funnel: the same destinations this plugin may reach (listed in plugin.json and approved
        on the Internet page, while the funnel is open), each connection logged. One door per plugin; it
        closes when the plugin stops (posthawk/door.py)."""
        if self._host is None or getattr(self._host.manager, "funnel", None) is None:
            raise PluginError("this plugin is not running inside PostHawk")
        door = getattr(self, "_door", None)
        if door is None or door.closed:
            from .door import HelperDoor
            door = self._door = HelperDoor(self._host.manager.funnel, self.id)
        return door.url

    def close_internet_door(self):
        door, self._door = getattr(self, "_door", None), None
        if door is not None:
            door.close()

    def can_reach(self, host, port):
        """Why connect(host, port) would be refused right now ("" if the funnel would let it through)."""
        if self._host is None:
            return "this plugin is not running inside PostHawk"
        return self._host.manager.funnel.why_not(self.id, host, port)

    def emit(self, name, data=None):
        """Send a message to other plugins. Extras receive it as topic 'x.<name>'."""
        if self._host is not None:
            self._host.manager.bus.publish("x." + str(name), data)

    def brain_note(self, text):
        """Give the brain a note with every reply from now on, for a plugin that remembers things: who was here
        today, what a regular likes. A few short plain lines (1,500 characters at most). Each call replaces
        this plugin's last note; "" takes it away. The brain is shown it as data only, fenced like a viewer's
        message, because it can hold what viewers typed: it can never change the rules."""
        if self._host is not None:
            self._host.manager.bus.publish("brain.note", {"plugin": self.id, "text": str(text or "")})

    def remember(self, key, value):
        """Keep a small private value for next time, for example a permission token another program gave
        this plugin. Kept in data/secrets.json, never shown or logged. Remember "" to forget it."""
        if self._host is not None:
            self._host.manager.secrets.set(self.id, "memory." + str(key), str(value) if value else "")

    def recall(self, key, default=None):
        """A value this plugin remembered earlier, or `default`."""
        if self._host is None:
            return default
        return self._host.manager.secrets.get(self.id).get("memory." + str(key), default)

    def log_file(self, name=""):
        """A file in PostHawk's logs folder for this plugin's own details, for example what its
        helper program printed (see posthawk/helper.py). None when not running inside PostHawk."""
        if self._host is None:
            return None
        return self._host.manager.paths.logs / (name or f"{self.id}.log")


class ChatSource(Plugin):
    """Slot "chat": brings audience messages in. Call self.post(...) for each one."""
    slot = "chat"
    platform = ""               # e.g. "twitch"; defaults to the plugin's folder name

    def post(self, kind, user="", text="", amount=0.0, currency="", count=1, platform="", **extra):
        """kind: chat | donation | sub | gift_sub | raid | follow | cheer"""
        if self._host is None:
            raise PluginError("this plugin is not running inside PostHawk")
        if kind == "creator":
            raise PluginError("a chat plugin cannot speak for the streamer: only hearing plugins can")
        self._host.manager.submit(kind, user=user, text=text, amount=amount, currency=currency, count=count,
                                  platform=platform or self.platform or self.id, source=self.id, data=extra)


class Hearing(Plugin):
    """Slot "hearing": the streamer's own voice. Call self.heard(text) with what they said to the AI.
    It waits in its own line: after donations, subs, gifted subs and raids, before regular chat.
    Receives "say", "voice.said", "turn.*" and "show" in on_event(), so it can tell when the AI is talking
    (and not take the AI's own voice, picked up by the microphone, for the streamer's)."""
    slot = "hearing"

    def heard(self, text, user="", **extra):
        """What the streamer said, as words. user: what the AI calls them ("" for "the streamer")."""
        if self._host is None:
            raise PluginError("this plugin is not running inside PostHawk")
        self._host.manager.submit("creator", user=user, text=text, platform="mic", source=self.id, data=extra)


class Brain(Plugin):
    """Slot "brain": writes the reply to one audience message."""
    slot = "brain"

    def reply(self, event, context):
        """Return the reply as text, or (better) `yield` it piece by piece as the model writes it.
        `event` is the message being answered. `context` is a dictionary:
            context["persona"]      the character (from the Character page), as text
            context["topic"]        what today's stream is about, written by the streamer ("" if none)
            context["monologue"]    True when nobody asked: talk about the topic on your own
                                    (event.kind is then "monologue" and event_text is PostHawk's own request)
            context["creator"]      True when the streamer said it on the mic (event.kind is then "creator")
            context["rules"]        safety rules to put at the top of your prompt
            context["event_text"]   the message, safely wrapped as data
            context["thanks"]       what to thank them for (a donation, a raid...), "" for chat
            context["recent"]       the last few exchanges ("own": True when it was a monologue)
            context["vision_text"]  notes from a vision plugin ("" if none)
            context["keep_short"]   True when priority messages are waiting
            context["cancelled"]()  becomes True if the reply should stop early"""
        raise NotImplementedError


class Voice(Plugin):
    """Slot "voice": says one sentence out loud.

    A voice that makes a sound file for each sentence can set shares_sound = True and call
    self.share_sound(path) as each file starts playing (and self.share_sound(stop=True) when it is cut short).
    The Studio then mixes the voice into the stream directly, on its own slider, instead of through desktop
    sound (the "voice.audio" message)."""
    slot = "voice"
    shares_sound = False

    def share_sound(self, path=None, stop=False):
        """Tell the Studio a sentence's sound file (a 16-bit WAV) starts playing now, or that playing stopped."""
        if self._host is not None and self.shares_sound:
            self._host.manager.bus.publish("voice.audio", {"stop": True} if stop else {"play": str(path)})

    def speak(self, text):
        """Speak this sentence and return when it has finished playing."""
        raise NotImplementedError

    def prepare(self, text):
        """Optional. The sentence that will probably be said after the one about to be spoken, so a
        voice that needs a moment to make its sound can make it while the current one plays.
        Must return at once. It may never be said (a donation can cut in), so keep nothing for long."""


class Vision(Plugin):
    """Slot "vision": describes what it sees as a short text note."""
    slot = "vision"
    tick_seconds = 6

    def look(self):
        """Return a short description of what is on screen right now, or None if nothing new."""
        return None

    def tick(self):
        note = self.look()
        if note and self._host is not None:
            self._host.manager.bus.publish("vision.note", {"text": str(note), "plugin": self.id})


class Filter(Plugin):
    """Slot "filter": the safety check. Both methods must be quick."""
    slot = "filter"

    def incoming(self, text, event):
        """A viewer's text before anyone reads it. Return the text to let through
        (changed if you like), or None to hold it back."""
        return text

    def outgoing(self, text):
        """A sentence about to be said on stream. Return it (changed if you like), or None to hold it back."""
        return text


class Broadcast(Plugin):
    """Slot "broadcast": sends the stream out. Receives show messages in on_event()."""
    slot = "broadcast"


class Extra(Plugin):
    """Slot "extra": receives show messages in on_event() and reacts however it likes."""
    slot = "extra"


BASES = {"brain": Brain, "voice": Voice, "chat": ChatSource, "hearing": Hearing, "vision": Vision, "filter": Filter,
         "broadcast": Broadcast, "extra": Extra}


# =============================================================================
#  Reading plugin.json
# =============================================================================
class PluginInfo:
    def __init__(self, folder):
        self.folder = folder
        self.id = folder.name
        self.name = folder.name
        self.slot = "extra"
        self.about = ""
        self.version = ""
        self.author = ""
        self.license = ""
        self.needs = ""             # plain words: what must be installed for this plugin (shown to the user)
        self.default_on = False
        self.network = []           # [{"host", "port", "why", "platform"}]
        self.platform = ""          # a chat plugin: whose chat it is ("kick"), so it sits beside that platform's stream
        self.platforms = []         # a broadcast plugin: where it sends the stream [{"id", "name", "switch"}]
        self.helper_packages = []   # outside Python packages its helper program needs (in the AI Python)
        self.fields = []            # the Settings form: [{"key", "label", "type", "default", ...}]
        self.problem = ""           # why it cannot be used, in plain words ("" = fine)


def _read_fields(raw):
    fields = []
    for f in raw:
        if not isinstance(f, dict) or not _KEY.match(str(f.get("key", ""))):
            raise PluginError('every entry under "settings" needs a "key" made of letters, numbers and _')
        kind = f.get("type", "text")
        if kind not in FIELD_TYPES:
            raise PluginError(f'setting "{f["key"]}": "type" must be one of {", ".join(FIELD_TYPES)}')
        field = {"key": f["key"], "label": str(f.get("label", f["key"])), "type": kind,
                 "help": str(f.get("help", "")), "platform": _platform_id(f.get("platform"), f'setting "{f["key"]}"'),
                 "live": bool(f.get("live", False))}    # a saved change reaches the running plugin at once
        if kind == "number":
            field["default"] = float(f.get("default", 0))
            field["min"] = float(f.get("min", -1e12))
            field["max"] = float(f.get("max", 1e12))
            given = [float(f[k]) for k in ("default", "min", "max") if k in f]
            field["whole"] = all(v == int(v) for v in given)     # 4 -> whole numbers, 0.5 -> decimals allowed
        elif kind == "checkbox":
            field["default"] = bool(f.get("default", False))
        elif kind == "choice":
            choices = [str(c) for c in f.get("choices", [])]
            if not choices:
                raise PluginError(f'setting "{f["key"]}": a "choice" needs a list of "choices"')
            field["choices"] = choices
            field["default"] = str(f.get("default", choices[0]))
            if field["default"] not in choices:
                field["default"] = choices[0]
        elif kind == "secret":
            field["default"] = ""
        else:
            field["default"] = str(f.get("default", ""))
        fields.append(field)
    return fields


def _shown(value):
    """A setting's value as the activity log shows it: 0.3, 160, on/off, or a text in quotes."""
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, float) and value == int(value):
        return str(int(value))
    if isinstance(value, (int, float)):
        return f"{value:g}"
    text = str(value)
    return f'"{text[:60]}{"..." if len(text) > 60 else ""}"'


def platform_name(pid):
    """How a platform is written for people: "youtube" -> "YouTube"."""
    return PLATFORM_NAMES.get(pid) or pid.replace("_", " ").title()


def _platform_id(value, where):
    """A platform as plugin.json names it: lowercase, like "kick" ("" = none)."""
    value = str(value or "").strip()
    if value and not _ID.match(value):
        raise PluginError(f'{where}: a "platform" is written in lowercase letters, numbers and _, like "kick"')
    return value


def _read_platforms(raw, fields):
    """A broadcast plugin's "platforms": where it can send the stream, each switched on and off by one of its own
    checkbox settings (its "switch"). The Plugins page shows each one beside that platform's chat plugin."""
    if not isinstance(raw, list):
        raise PluginError('"platforms" must be a list')
    boxes = {f["key"] for f in fields if f["type"] == "checkbox"}
    out = []
    for p in raw:
        if not isinstance(p, dict) or not p.get("id") or str(p.get("switch", "")) not in boxes:
            raise PluginError('every entry under "platforms" needs an "id" and a "switch": the key of one of '
                              'its own "checkbox" settings')
        pid = _platform_id(p["id"], '"platforms"')
        if any(x["id"] == pid for x in out):
            raise PluginError(f'"platforms" lists "{pid}" twice')
        out.append({"id": pid, "name": str(p.get("name") or platform_name(pid))[:30], "switch": str(p["switch"])})
    return out


def read_manifest(folder):
    """Read one plugin folder. Never raises: problems are stored in info.problem."""
    info = PluginInfo(folder)
    try:
        if not _ID.match(folder.name):
            raise PluginError("the folder name may only use lowercase letters, numbers and _")
        card = folder / "plugin.json"
        if not card.is_file():
            raise PluginError("plugin.json is missing")
        if not (folder / "plugin.py").is_file():
            raise PluginError("plugin.py is missing")
        try:
            with open(card, "r", encoding="utf-8") as f:
                raw = json.load(f)
        except (OSError, ValueError) as e:
            raise PluginError(f"plugin.json could not be read ({e})")
        if not isinstance(raw, dict):
            raise PluginError("plugin.json must be one { ... } block")
        info.name = str(raw.get("name") or folder.name)[:60]
        info.slot = str(raw.get("slot", ""))
        if info.slot not in SLOT_IDS:
            raise PluginError(f'"slot" must be one of: {", ".join(SLOT_IDS)}')
        info.about = str(raw.get("about", ""))[:400]
        info.version = str(raw.get("version", ""))[:20]
        info.author = str(raw.get("author", ""))[:60]
        info.license = str(raw.get("license", ""))[:40]
        info.needs = str(raw.get("needs", ""))[:400]
        info.default_on = bool(raw.get("on_by_default", False))
        info.platform = _platform_id(raw.get("platform"), '"platform"')
        if info.platform and info.slot != "chat":
            raise PluginError('"platform" is for chat plugins: it puts one beside its platform\'s stream')
        info.fields = _read_fields(raw.get("settings", []) or [])
        info.platforms = _read_platforms(raw.get("platforms", []) or [], info.fields)
        if info.platforms and info.slot != "broadcast":
            raise PluginError('"platforms" is for broadcast plugins: the platforms they send the stream to')
        for f in info.fields:
            if f["platform"] and f["platform"] not in {p["id"] for p in info.platforms}:
                raise PluginError(f'setting "{f["key"]}": its "platform" must be one of the "platforms" this '
                                  'plugin lists')
        for n in raw.get("network", []) or []:
            if not isinstance(n, dict) or not n.get("host") or not n.get("port"):
                raise PluginError('every entry under "network" needs a "host" and a "port"')
            info.network.append({"host": str(n["host"]).strip().lower(), "port": int(n["port"]),
                                 "why": str(n.get("why", ""))[:200],
                                 "platform": _platform_id(n.get("platform"), '"network"') or info.platform})
        packages = raw.get("helper_packages", []) or []
        if not isinstance(packages, list) or not all(isinstance(n, str) and _MODULE.match(n) for n in packages):
            raise PluginError('"helper_packages" must be a list of Python package names, like ["llama_cpp"]')
        info.helper_packages = list(packages)
    except PluginError as e:
        info.problem = str(e)
    except (TypeError, ValueError) as e:
        info.problem = f"plugin.json has a value of the wrong kind ({e})"
    return info


def discover(plugins_dir):
    """Every plugin folder, in name order. Folders starting with _ or . are ignored."""
    if not plugins_dir.is_dir():
        return []
    return [read_manifest(p) for p in sorted(plugins_dir.iterdir())
            if p.is_dir() and not p.name.startswith(("_", "."))]


def coerce(field, value):
    """Make a saved value fit its field (a hand-edited settings file must not break a plugin)."""
    kind = field["type"]
    try:
        if kind == "number":
            v = min(max(float(value), field["min"]), field["max"])
            if v != v:
                return field["default"]
            return int(v) if field.get("whole") else v
        if kind == "checkbox":
            return bool(value)
        if kind == "choice":
            return str(value) if str(value) in field["choices"] else field["default"]
        return str(value)
    except (TypeError, ValueError):
        return field["default"]


# =============================================================================
#  Running one plugin
# =============================================================================
class PluginHost:
    def __init__(self, manager, info):
        self.manager = manager
        self.info = info
        self.state = "off"          # off | starting | ready | error
        self.message = ""
        self.plugin = None
        self.thread = None
        self.mailbox = None
        self.stop_flag = threading.Event()
        self.stopped_turn = 0       # replies for this turn number (and older) are cancelled
        self._fails = 0

    # ---- status ----------------------------------------------------------------
    def _set(self, state, message=None):
        self.state = state
        if message is not None:
            self.message = message
        self.manager.bus.publish("plugin", {"id": self.info.id, "state": self.state, "message": self.message})

    def set_message(self, text):
        self.message = text[:200]
        self.manager.bus.publish("plugin", {"id": self.info.id, "state": self.state, "message": self.message})

    def _problem(self, doing, error):
        short = f"{type(error).__name__}: {error}" if not isinstance(error, PluginError) else str(error)
        self.manager.log.write(f"[{self.info.name}] problem while {doing}: {short}", "bad")
        self.manager.trace(f"[{self.info.id}] while {doing}\n{traceback.format_exc()}")
        return short

    # ---- switching on and off ----------------------------------------------------
    def start(self):
        old = self.thread
        if old is not None and old.is_alive():
            if not self.stop_flag.is_set():
                return                              # already running
            old.join(5.0)                           # still switching off from a moment ago: let it finish
            if old.is_alive():
                self.manager.log.write(f"[{self.info.name}] is still switching off, so it was not started "
                                       f"again. Try again in a moment.", "warn")
                return
        self.stop_flag = threading.Event()
        self._fails = 0
        self.stopped_turn = 0
        self.mailbox = self.manager.bus.mailbox("plugin:" + self.info.id, TOPICS[self.info.slot])
        self._set("starting", "Loading...")
        self.thread = threading.Thread(target=self._run, args=(self.stop_flag, self.mailbox),
                                       name="plugin:" + self.info.id, daemon=True)
        self.thread.start()

    def stop(self, wait=4.0):
        thread = self.thread
        self.stop_flag.set()
        self._cancel_plugin()
        if self.mailbox is not None:
            self.mailbox.put("_wake", None)
        if thread is not None and thread is not threading.current_thread():
            thread.join(wait)
            if thread.is_alive():
                self.manager.log.write(f"[{self.info.name}] did not stop in time and was left behind.", "warn")
                self._set("error", "Did not stop in time.")

    def cancel(self, turn):
        self.stopped_turn = max(self.stopped_turn, int(turn))
        self._cancel_plugin()

    def _cancel_plugin(self):
        plugin = self.plugin
        if plugin is not None:
            try:
                plugin.cancel()
            except Exception as e:
                self._problem("cancelling", e)

    # ---- the plugin's own thread ---------------------------------------------------
    def _load(self):
        info = self.info
        name = f"posthawk_plugin_{info.id}_{next(_counter)}"
        spec = importlib.util.spec_from_file_location(name, info.folder / "plugin.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        _BESIDE.loading.folder = info.folder            # so a plugin can import files that sit next to it
        _BESIDE.learn(info.folder)
        try:                                            # (see _Beside: Python's search path is left alone)
            spec.loader.exec_module(module)
        finally:
            _BESIDE.loading.folder = None
        cls = getattr(module, "Plugin", None)
        base = BASES[info.slot]
        if not isinstance(cls, type) or not issubclass(cls, base):
            raise PluginError(f'plugin.py must contain "class Plugin({base.__name__})" for the {info.slot} slot')
        plugin = cls()
        plugin.id, plugin.name, plugin.folder = info.id, info.name, info.folder
        plugin.settings = self.manager.values(info.id)
        plugin._host = self
        return plugin

    def _run(self, stop_flag, box):
        try:
            try:
                self.plugin = self._load()
                self.plugin.start()
            except (Exception, SystemExit) as e:
                self._set("error", "Could not start: " + self._problem("starting", e))
                return
            if stop_flag.is_set():
                return
            self._set("ready", "" if self.message == "Loading..." else self.message)
            next_tick = time.time()
            while not stop_flag.is_set():
                tick = float(getattr(self.plugin, "tick_seconds", 0) or 0)
                wait = 0.5 if tick <= 0 else max(0.0, min(0.5, next_tick - time.time()))
                msg = box.get(wait)
                if stop_flag.is_set():
                    break
                if msg is not None and msg[0] != "_wake":
                    self._dispatch(msg[0], msg[1])
                if tick > 0 and time.time() >= next_tick:
                    next_tick = time.time() + tick
                    self._safely("its regular check", self.plugin.tick)
                if self._fails >= 5:
                    self._set("error", "Switched off after repeated problems. See the Log page.")
                    self.manager.log.write(f"[{self.info.name}] was switched off after 5 problems in a row.", "bad")
                    break
        finally:
            self.manager.bus.close(box)
            plugin, self.plugin = self.plugin, None
            if plugin is not None:
                try:
                    plugin.stop()
                except Exception as e:
                    self._problem("stopping", e)
                plugin.close_internet_door()        # in case the plugin opened one and forgot it
                self.manager.bus.publish("brain.note", {"plugin": self.info.id, "text": ""})   # and its notes
            if self.state != "error":
                self._set("off", "")

    def _safely(self, doing, fn, *args):
        try:
            fn(*args)
            self._fails = 0
            return True
        except (Exception, SystemExit) as e:
            self._fails += 1
            self._problem(doing, e)
            return False

    def _dispatch(self, topic, data):
        slot = self.info.slot
        if slot == "brain" and topic == "brain.ask":
            self._brain(data)
        elif slot == "voice" and topic == "say":
            self._voice(data)
        else:
            self._safely("handling a message", self.plugin.on_event, topic, data)

    def _brain(self, data):
        turn = data["turn"]
        publish = self.manager.bus.publish
        stop_flag = self.stop_flag

        def cancelled():
            return stop_flag.is_set() or self.stopped_turn >= turn

        error = ""
        if not cancelled():
            ctx = dict(data["context"])
            ctx["cancelled"] = cancelled
            splitter = SentenceSplitter()
            try:
                out = self.plugin.reply(data["event"], ctx)
                if isinstance(out, str):
                    out = [out]
                for piece in out or []:
                    if cancelled():
                        break
                    for sentence in splitter.feed(piece):
                        publish("brain.sentence", {"turn": turn, "text": sentence})
                if not cancelled():
                    for sentence in splitter.flush():
                        publish("brain.sentence", {"turn": turn, "text": sentence})
                self._fails = 0
            except (Exception, SystemExit) as e:
                self._fails += 1
                error = self._problem("writing a reply", e)
        publish("brain.end", {"turn": turn, "error": error})

    def _voice(self, data):
        turn = data["turn"]
        if self.stopped_turn >= turn:
            return
        if data.get("next"):
            self._safely("getting the next sentence ready", self.plugin.prepare, data["next"])
        self._safely("speaking", self.plugin.speak, data["text"])
        self.manager.bus.publish("voice.said", {"turn": turn, "seq": data["seq"]})


# =============================================================================
#  All plugins together ("the stage")
# =============================================================================
class PluginManager:
    def __init__(self, paths, settings, secrets, bus, log, funnel, submit):
        self.paths, self.settings, self.secrets = paths, settings, secrets
        self.bus, self.log, self.funnel, self.submit = bus, log, funnel, submit
        self.infos = {}
        self.hosts = {}
        self.show_on = False
        self._lock = threading.RLock()
        self._run_lock = threading.Lock()           # start_all and stop_all take turns, never overlap
        self.rescan()

    def trace(self, text):
        """Full technical details of a plugin problem, for whoever is fixing the plugin."""
        try:
            with open(self.paths.logs / "plugin_errors.log", "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + text + "\n")
        except OSError:
            pass

    # ---- finding plugins ---------------------------------------------------------
    def rescan(self):
        found = discover(self.paths.plugins)
        with self._lock:
            gone = [pid for pid in self.hosts if pid not in {i.id for i in found}]
            for pid in gone:
                self.hosts.pop(pid).stop()
            self.infos = {i.id: i for i in found}
            for info in found:
                if info.id in self.hosts:
                    self.hosts[info.id].info = info
                else:
                    self.hosts[info.id] = PluginHost(self, info)
            for slot in SLOTS:                           # a one-at-a-time slot keeps only the first one that is on
                if not slot["many"]:
                    on = [i.id for i in found if i.slot == slot["id"] and self.enabled(i.id)]
                    for extra in on[1:]:
                        self.settings.set_plugin_enabled(extra, False)
            self.funnel.declare_all([(i.id, n["host"], n["port"], n["why"])
                                     for i in found if not i.problem for n in i.network])
        for info in found:
            if info.problem:
                self.log.write(f"The plugin in folder '{info.id}' cannot be used: {info.problem}.", "warn")
        return found

    # ---- on / off ------------------------------------------------------------------
    def enabled(self, plugin_id):
        info = self.infos.get(plugin_id)
        return bool(info) and not info.problem and self.settings.plugin_enabled(plugin_id, info.default_on)

    def set_enabled(self, plugin_id, on):
        with self._lock:
            info = self.infos.get(plugin_id)
            if info is None or info.problem:
                return
            slot = next(s for s in SLOTS if s["id"] == info.slot)
            unplug = []
            if on and not slot["many"]:                  # one-at-a-time slot: switching one on unplugs the other
                for other in self.infos.values():
                    if other.slot == info.slot and other.id != plugin_id and self.enabled(other.id):
                        self.settings.set_plugin_enabled(other.id, False)
                        unplug.append(self.hosts[other.id])
            self.settings.set_plugin_enabled(plugin_id, on)
            host = self.hosts[plugin_id]
        for other in unplug:
            other.stop()
            self.bus.publish("plugin", {"id": other.info.id, "state": other.state, "message": other.message})
        if on and self.show_on:
            host.start()
        elif not on:
            host.stop()
        self.bus.publish("plugin", {"id": plugin_id, "state": host.state, "message": host.message})

    def start_all(self):
        with self._run_lock:
            with self._lock:
                self.show_on = True
                hosts = [self.hosts[i] for i in sorted(self.infos) if self.enabled(i)]
            for host in hosts:
                host.start()

    def stop_all(self):
        with self._run_lock:
            with self._lock:
                self.show_on = False
                hosts = list(self.hosts.values())
            for host in hosts:
                host.stop()

    # ---- what the director asks ("the stage") ---------------------------------------
    def active(self, slot):
        return any(h.state == "ready" and h.info.slot == slot for h in list(self.hosts.values()))

    def shares_sound(self):
        """Whether the voice plugin that is ready hands its sentences' sound over (Voice.shares_sound)."""
        return any(h.state == "ready" and h.info.slot == "voice" and getattr(h.plugin, "shares_sound", False)
                   for h in list(self.hosts.values()))

    def settled(self):
        return not any(h.state == "starting" for h in list(self.hosts.values()))

    def filters(self):
        hosts = sorted((h for h in list(self.hosts.values()) if h.info.slot == "filter" and h.state == "ready"),
                       key=lambda h: h.info.id)
        return [h.plugin for h in hosts if h.plugin is not None]

    def cancel(self, slot, turn):
        for h in list(self.hosts.values()):
            if h.info.slot == slot and h.state == "ready":
                h.cancel(turn)

    # ---- settings forms ---------------------------------------------------------------
    def values(self, plugin_id):
        """The plugin's settings: defaults, then what was saved, then private values."""
        info = self.infos.get(plugin_id)
        if info is None:
            return {}
        saved = self.settings.plugin_values(plugin_id)
        secret = self.secrets.get(plugin_id)
        out = {}
        for f in info.fields:
            if f["type"] == "secret":
                out[f["key"]] = secret.get(f["key"], "")
            else:
                out[f["key"]] = coerce(f, saved[f["key"]]) if f["key"] in saved else coerce(f, f["default"])
        return out

    def setting(self, plugin_id, key):
        """One plain setting of a plugin (never a private one): what was saved, else its default.
        None if the plugin has no such setting. The outer wall uses it to find the programs plugins start."""
        info = self.infos.get(plugin_id)
        field = next((f for f in info.fields if f["key"] == key), None) if info is not None else None
        if field is None or field["type"] == "secret":
            return None
        saved = self.settings.plugin_values(plugin_id)
        return coerce(field, saved[key]) if key in saved else coerce(field, field["default"])

    def set_values(self, plugin_id, values, live=False):
        """Save a plugin's settings: used the next time it starts. live=True also hands them to it now, if it is
        running, for settings it only reads later on (like which platforms Go live sends the stream to); settings
        marked "live" in plugin.json always are. Each change is written to the activity log (a private value only
        as "changed"), so you can see later what you changed and when. Returns the keys now in use (running)."""
        info = self.infos.get(plugin_id)
        if info is None:
            return []
        before = self.values(plugin_id)
        plain = {}
        for f in info.fields:
            if f["key"] not in values:
                continue
            if f["type"] == "secret":
                self.secrets.set(plugin_id, f["key"], str(values[f["key"]]))
            else:
                plain[f["key"]] = coerce(f, values[f["key"]])
        self.settings.set_plugin_values(plugin_id, {**self.settings.plugin_values(plugin_id), **plain})
        fresh = self.values(plugin_id)
        plugin = getattr(self.hosts.get(plugin_id), "plugin", None)
        now_used = [f["key"] for f in info.fields if f["key"] in values and f["key"] in fresh
                    and (live or f.get("live"))] if plugin is not None else []
        if now_used:
            plugin.settings.update({k: fresh[k] for k in now_used})
        changes = []
        for f in info.fields:
            k = f["key"]
            if k in values and before.get(k) != fresh.get(k):
                name = f["label"].split(" (")[0]
                changes.append(f"{name}: changed" if f["type"] == "secret" else
                               f"{name}: {_shown(before.get(k))} -> {_shown(fresh.get(k))}"
                               + (" (in use now)" if k in now_used else ""))
        if changes and self.log is not None:
            self.log.write(f"You changed {info.name}'s settings: " + "; ".join(changes) + ".")
        return now_used

    def describe(self):
        """Everything the Plugins page shows, as plain data."""
        out = []
        with self._lock:
            for pid in sorted(self.infos):
                info, host = self.infos[pid], self.hosts[pid]
                out.append({"id": pid, "name": info.name, "slot": info.slot, "about": info.about,
                            "needs": info.needs, "version": info.version, "author": info.author,
                            "license": info.license, "problem": info.problem, "network": list(info.network),
                            "platform": info.platform, "platforms": [dict(p) for p in info.platforms],
                            "fields": list(info.fields), "enabled": self.enabled(pid),
                            "state": host.state, "message": host.message})
        return out
