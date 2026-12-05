"""Shared bits for the tests: a fake clock, a stand-in stage (plugins) and a director test bench."""
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from posthawk.bus import Bus                    # noqa: E402
from posthawk.director import Director          # noqa: E402
from posthawk.events import make_event          # noqa: E402
from posthawk.settings import Settings          # noqa: E402


def private_folders(root=ROOT):
    """The folder names root/.gitignore keeps out of anything shared, in small letters (as Windows compares
    them): "models", "data", and any plugin of the owner's own that is named there."""
    lines = [line.strip() for line in (Path(root) / ".gitignore").read_text(encoding="utf-8").splitlines()]
    return {line.rstrip("/").lower() for line in lines if line.endswith("/") and not line.startswith("#")}


def shipped(names, root=ROOT):
    """Of these plugin folders, the ones that ship with PostHawk: every one except those .gitignore keeps out.
    So a private plugin on the owner's PC does not fail the checks that list the shipped plugins."""
    private = private_folders(root)
    return sorted(n for n in names if n.lower() not in private)


class Clock:
    """A clock the test moves by hand, so nothing depends on real time."""

    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def no_real_wall(app):
    """Give a test's app an outer wall that behaves as it does away from Windows: down, and asking Windows
    nothing. Without this, on Windows every test app takes a real look at Windows' own firewall (PowerShell, a
    copy of Python trying the internet), and what it finds on that computer changes how the test goes: seen on
    the test PC on 2026-11-29, once a real wall had been built there, as window checks failing and one run
    never finishing. Returns the app."""
    from posthawk.wall import OuterWall
    app.wall.stop()
    app.wall = OuterWall(app.paths.root, app.paths.logs, app.plugins, app.funnel, app.log, app.bus, windows=False)
    app.funnel.gate = app.wall.ready
    return app


class WallUp:
    """Stands in for the funnel's outer wall (posthawk/wall.py) where a test needs the funnel open: always up.
    The wall itself is tested in test_wall.py."""

    def __init__(self):
        self.status = {"up": True, "why": "", "problems": [], "programs": [], "checked": time.time(), "note": "",
                       "test": "Wall test passed (a stand-in).", "windows": True}
        self.busy = ""
        self.calls = []

    def ready(self):
        return True, ""

    def check(self):
        self.calls.append("check")
        return self.status

    def build(self):
        self.calls.append("build")
        return self.status

    def take_down(self):
        self.calls.append("take_down")
        return self.status

    def start(self):
        pass

    def stop(self):
        pass


class FakeLog:
    def __init__(self):
        self.lines = []

    def write(self, text, level="info"):
        self.lines.append((level, text))

    def has(self, part):
        return any(part in text for _, text in self.lines)


class FakeStage:
    """Stands in for the plugin manager."""

    def __init__(self, brain=True, voice=True):
        self.on = {"brain": brain, "voice": voice}
        self.ready = True
        self.filter_list = []
        self.cancelled = []

    def active(self, slot):
        return self.on.get(slot, False)

    def settled(self):
        return self.ready

    def filters(self):
        return self.filter_list

    def cancel(self, slot, turn):
        self.cancelled.append((slot, turn))


class Bench:
    """A director with everything around it faked, driven step by step."""

    def __init__(self, brain=True, voice=True, topic="", **show):
        self.settings = Settings(Path(tempfile.mkdtemp()) / "settings.json")
        self.topic = topic                      # today's topic (tests may change it)
        show.setdefault("read_priority_aloud", False)
        for key, value in show.items():
            self.settings.set("show." + key, value, save=False)
        self.bus = Bus()
        self.box = self.bus.mailbox("test", ["*"])
        self.clock = Clock()
        self.stage = FakeStage(brain, voice)
        self.log = FakeLog()
        self.d = Director(self.bus, self.settings, self.stage, self.log, persona=lambda: "Test persona.",
                          topic=lambda: self.topic, clock=self.clock)
        self.seen = []

    def read(self):
        while True:
            msg = self.box.get_nowait()
            if msg is None:
                return self.seen
            self.seen.append(msg)

    def of(self, topic):
        return [data for (t, data) in self.read() if t == topic]

    def said(self):
        return [d["text"] for d in self.of("say")]

    def started(self):
        return [d["summary"] for d in self.of("turn.start")]

    def send(self, kind, user="Sam", text="hi", **kw):
        event = make_event(kind, user=user, text=text, now=self.clock.t, **kw)
        self.d.handle("audience.in", event)
        return event

    def control(self, action):
        self.d.handle("control", {"action": action})

    def brain(self, *sentences, end=True):
        turn = self.d.turn.id
        for s in sentences:
            self.d.handle("brain.sentence", {"turn": turn, "text": s})
        if end:
            self.d.handle("brain.end", {"turn": turn, "error": ""})

    def voice_done(self):
        t = self.d.turn
        self.d.handle("voice.said", {"turn": t.id, "seq": t.speaking[0]})

    def later(self, seconds):
        self.clock.t += seconds
        self.d.tick()


def wait_for(condition, timeout=8.0, step=0.02):
    """Wait (real time) until condition() is true. Returns whether it became true."""
    end = time.time() + timeout
    while time.time() < end:
        if condition():
            return True
        time.sleep(step)
    return bool(condition())
