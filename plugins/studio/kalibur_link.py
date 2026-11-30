"""KaliburOfKuda's avatar, driven from the Studio (used by compositor_worker.py). Standard library only.

KaliburOfKuda is its own program (the KaliburOfKuda2d folder): you choose and rig the avatar there. It sends its
picture over Spout2 (as "KaliburOfKuda" unless you change it), which a KaliburOfKuda layer shows the way a VTube
Studio layer shows VTube Studio. This file is the other half: it moves her with the show, through KaliburOfKuda's
own remote control (its docs/REMOTE_CONTROL.md: one JSON command per line, on 127.0.0.1 only, port 47821 unless
changed):
- the AI's voice moves her mouth ("voice", about 30 times a second while it speaks, and "speaking");
- thinking gives her the thinking look ("thinking" dial);
- a chat message, a donation, sub or raid sets off a reaction ("react"; one her rig does not have is skipped), and
  so do the AI's own words and stage directions (feelings.py), which also give her a mood ("mood");
- a layer's look settings, when not 0, turn her eyes ("look_x" and "look_y" dials).
Every dial it writes runs out after a moment (a "hold"), so if PostHawk stops, she is never left stuck.

The drawing thread only hands over what she should do now (tell); a thread of this link's own does the talking,
so a slow or closed KaliburOfKuda never holds up the picture. While KaliburOfKuda is not listening, it tries again
every few seconds and says so in plain words (problem).
"""
import json
import socket
import threading
import time

HOST = "127.0.0.1"
DEFAULT_PORT = 47821
RATE = 30.0                     # commands a second at most while she speaks
AGAIN = 2.0                     # seconds between tries to connect
VOICE_HOLD = 0.3                # seconds a mouth level lasts (sent again well before that while speaking)
DIAL_HOLD = 1.5                 # seconds a thinking or look dial lasts (sent again twice a second)
REFRESH = 0.5
ANSWER_WAIT = 2.0               # seconds to wait for KaliburOfKuda's answer


class KaliburLink:
    def __init__(self, port=DEFAULT_PORT, connect=None, clock=time.monotonic, start=True):
        self.port = int(port)
        self._connect = connect or (lambda: socket.create_connection((HOST, self.port), timeout=0.5))
        self.clock = clock
        self.lock = threading.Lock()
        self.want = {"speaking": False, "level": 0.0, "thinking": False, "look": (0.0, 0.0), "reactions": (),
                     "mood": None}
        self.connected = False
        self.problem = ""
        self.who = {}                   # KaliburOfKuda's hello: program, version, rig, reactions
        self.sent = 0                   # commands sent (tests)
        self._seen = 0                  # the newest reaction number passed on
        self._was = {"speaking": False, "thinking": False, "look": False}
        self._last = {}
        self._mood = ""
        self._sock = self._reader = None
        self._tried = None
        self._stop = threading.Event()
        self._thread = None
        if start:
            self._thread = threading.Thread(target=self._run, name=f"kalibur-link-{self.port}", daemon=True)
            self._thread.start()

    # ---- the drawing thread
    def tell(self, speaking, level, thinking, look=(0.0, 0.0), reactions=(), mood=None):
        """What she should do now. reactions: [(number, what)], numbered in order (only newer ones are sent).
        mood: the mood the show gives her ("" for none); None leaves her mood to KaliburOfKuda's own buttons."""
        with self.lock:
            self.want = {"speaking": bool(speaking), "level": min(max(float(level), 0.0), 1.0),
                         "thinking": bool(thinking), "look": (float(look[0]), float(look[1])),
                         "reactions": tuple(reactions), "mood": None if mood is None else str(mood)}

    def close(self):
        self._stop.set()
        self._drop()

    # ---- its own thread
    def _run(self):
        while not self._stop.is_set():
            self.step()
            self._stop.wait(1.0 / RATE)

    def step(self):
        """One round: connect if need be, then send what has changed or is due. Also called by tests."""
        now = self.clock()
        if self._sock is None:
            if self._tried is not None and now - self._tried < AGAIN:
                return
            self._tried = now
            if not self._open():
                return
        with self.lock:
            want = dict(self.want)
        try:
            self._send_what(want, now)
        except (OSError, ValueError) as e:
            self._lost(f"KaliburOfKuda stopped answering ({type(e).__name__}). Trying again.")

    def _open(self):
        try:
            self._sock = self._connect()
            self._sock.settimeout(ANSWER_WAIT)
            self._reader = self._sock.makefile("rb")
            hello = self._ask({"do": "hello"})
        except (OSError, ValueError) as e:
            self._drop()
            self.connected = False
            self.problem = (f"KaliburOfKuda is not listening on port {self.port}: press Open KaliburOfKuda on the "
                            f"Studio page, or switch Other programs on in it ({type(e).__name__}).")
            return False
        self.who = {k: hello.get(k) for k in ("program", "version", "rig", "reactions")}
        self.connected, self.problem = True, ""
        self._was = {"speaking": False, "thinking": False, "look": False}
        self._last = {}
        self._mood = ""                 # the mood this link last gave her ("" = none given)
        with self.lock:                 # reactions from before she was there are not played now
            self._seen = max([n for n, _ in self.want["reactions"]] + [self._seen])
        return True

    def _lost(self, words):
        self._drop()
        self.connected, self.problem = False, words
        self._tried = self.clock()

    def _drop(self):
        for thing in (self._reader, self._sock):
            try:
                if thing is not None:
                    thing.close()
            except OSError:
                pass
        self._sock = self._reader = None

    def _ask(self, command):
        self._sock.sendall((json.dumps(command) + "\n").encode("utf-8"))
        self.sent += 1
        line = self._reader.readline()
        if not line:
            raise ValueError("closed")
        answer = json.loads(line)
        if not isinstance(answer, dict):
            raise ValueError("not an answer")
        return answer

    def _due(self, what, now, every):
        if now - self._last.get(what, -1e9) >= every:
            self._last[what] = now
            return True
        return False

    def _send_what(self, want, now):
        # the mouth: while it speaks, about 30 times a second
        talking = want["speaking"] or want["level"] > 0.02
        if talking:
            self._ask({"do": "voice", "level": round(want["level"], 3), "hold": VOICE_HOLD})
            if self._due("speaking", now, REFRESH):
                self._ask({"do": "dial", "name": "speaking", "value": 1, "hold": DIAL_HOLD})
        elif self._was["speaking"]:
            self._ask({"do": "dial", "name": "speaking", "release": True})
            self._last.pop("speaking", None)
        self._was["speaking"] = talking
        # thinking
        if want["thinking"]:
            if self._due("thinking", now, REFRESH):
                self._ask({"do": "dial", "name": "thinking", "value": 1, "hold": DIAL_HOLD})
        elif self._was["thinking"]:
            self._ask({"do": "dial", "name": "thinking", "release": True})
            self._last.pop("thinking", None)
        self._was["thinking"] = want["thinking"]
        # where she looks: only when the layer says so (0, 0 leaves it to KaliburOfKuda: its mouse, its idling)
        x, y = want["look"]
        looking = abs(x) > 1e-3 or abs(y) > 1e-3
        if looking:
            if self._due("look", now, REFRESH) or self._last.get("look_at") != (x, y):
                self._last["look_at"] = (x, y)
                self._ask({"do": "dial", "name": "look_x", "value": x, "hold": DIAL_HOLD})
                self._ask({"do": "dial", "name": "look_y", "value": y, "hold": DIAL_HOLD})
        elif self._was["look"]:
            self._ask({"do": "dial", "name": "look_x", "release": True})
            self._ask({"do": "dial", "name": "look_y", "release": True})
            self._last.pop("look", None)
            self._last.pop("look_at", None)
        self._was["look"] = looking
        # her mood, when the show gives her one: sent when it changes. It is only taken back ("none") if this
        # link set one, so a mood chosen by hand in KaliburOfKuda is left alone until the show has one of its own
        mood = want.get("mood")
        if mood is not None and mood != self._mood:
            self._ask({"do": "mood", "name": mood or "none"})
            self._mood = mood
        # reactions: each new one once; one her rig does not have is skipped (KaliburOfKuda says so; fine)
        newest = max([n for n, _ in want["reactions"]] or [0])
        for n, what in want["reactions"]:
            if n > self._seen:
                self._ask({"do": "react", "name": str(what)})
        self._seen = max(self._seen, newest)
