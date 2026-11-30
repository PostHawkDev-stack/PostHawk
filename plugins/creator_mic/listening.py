"""The parts of hearing you that need nothing but Python itself, shared by the plugin (plugin.py) and its
helper program (hearing_worker.py), and easy to test:

    Endpointer   finds where you start and stop talking, from how loud each 30 ms of sound is
    key_code     the Windows number of a push-to-talk key ("F8", "Mouse 4"...)
    junk         words a speech model is known to make up from silence or noise
    says_name    whether the AI's name was said ("Hannah" counts for "Hana")
    echo_of      whether what was heard sounds like the AI's own words coming back through the speakers
    Gate         decides whether something heard was meant for the AI
"""
import collections
import re

FRAME_SECONDS = 0.03                    # the sound is judged in pieces this long


class Endpointer:
    """Feed it the loudness of each frame (dBFS: 0 is the loudest possible, -60 is very quiet). It learns how
    loud the room is when you are quiet, and says when you start ("start") and stop ("end") talking. Something
    shorter than `shortest` seconds of voice ("drop": a cough, a click) is not kept; talking longer than
    `longest` seconds is cut there ("cut") and the rest is heard as the next piece."""

    def __init__(self, pause=0.8, shortest=0.35, longest=15.0, margin=12.0, lowest=-52.0):
        self.pause_frames = max(1, round(pause / FRAME_SECONDS))
        self.shortest_frames = max(1, round(shortest / FRAME_SECONDS))
        self.longest_frames = max(2, round(longest / FRAME_SECONDS))
        self.margin = float(margin)             # how much louder than the room counts as voice
        self.lowest = float(lowest)             # never count anything quieter than this as voice
        self.noise = -70.0                      # the room's loudness, learned while you are quiet
        self.first = []                         # the first 0.3 s: how loud the room is to begin with
        self.recent = collections.deque(maxlen=6)
        self.speaking = False
        self.frames = self.silent = self.voiced = 0

    def threshold(self):
        return max(self.noise + self.margin, self.lowest)

    def feed(self, db):
        db = max(-120.0, float(db))
        if len(self.first) < 10:
            self.first.append(db)
            self.noise = min(max(sum(self.first) / len(self.first), -95.0), -30.0)
            return ""
        if not self.speaking:
            loud = db >= self.threshold()
            self.recent.append(loud)
            if db < self.noise:
                self.noise = 0.7 * self.noise + 0.3 * db            # quieter: follow it quickly
            elif not loud:
                self.noise += 0.05                                  # a little louder: follow it slowly
            self.noise = min(max(self.noise, -95.0), -30.0)
            if sum(self.recent) >= 4:                               # 4 of the last 6 frames were voice
                self.speaking = True
                self.frames, self.silent, self.voiced = len(self.recent), 0, sum(self.recent)
                self.recent.clear()
                return "start"
            return ""
        self.frames += 1
        if db >= self.threshold() - 4.0:                            # a softer ending still counts as voice
            self.voiced += 1
            self.silent = 0
        else:
            self.silent += 1
        if self.silent >= self.pause_frames:
            self.speaking = False
            return "end" if self.voiced >= self.shortest_frames else "drop"
        if self.frames >= self.longest_frames:
            self.speaking = False
            self.noise = min(self.noise + 3.0, -30.0)   # so long without a pause: perhaps the room got louder
            return "cut"
        return ""

    def reset(self):
        self.speaking = False
        self.recent.clear()
        self.frames = self.silent = self.voiced = 0


# ---- push-to-talk ---------------------------------------------------------------------------------------
_NAMED = {"mouse 4": 0x05, "mouse 5": 0x06, "caps lock": 0x14, "scroll lock": 0x91, "pause": 0x13,
          "insert": 0x2D, "home": 0x24, "end": 0x23, "page up": 0x21, "page down": 0x22,
          "right ctrl": 0xA3, "right alt": 0xA5, "right shift": 0xA1, "left ctrl": 0xA2, "left alt": 0xA4,
          "left shift": 0xA0, "space": 0x20, "tab": 0x09, "`": 0xC0}
KEY_NAMES = "F1 to F24, A to Z, 0 to 9, Mouse 4, Mouse 5, Caps Lock, Scroll Lock, Pause, Insert, Home, End, " \
            "Page Up, Page Down, Right Ctrl, Right Alt, Right Shift, Space"


def key_code(name):
    """The Windows virtual-key number for a key's name, or None when it is not one PostHawk knows."""
    words = " ".join(str(name or "").lower().replace("_", " ").split())
    if words in _NAMED:
        return _NAMED[words]
    if re.fullmatch(r"f([1-9]|1[0-9]|2[0-4])", words):
        return 0x70 + int(words[1:]) - 1
    if re.fullmatch(r"[a-z0-9]", words):
        return ord(words.upper())
    return None


# ---- what was heard ---------------------------------------------------------------------------------------
# Speech models trained on subtitles are known to write these when they hear only silence or noise.
JUNK = {"you", "thank you", "thanks for watching", "thank you for watching", "thank you very much",
        "thanks for watching and see you next time", "please subscribe", "subtitles by the amara org community",
        "bye", "uh", "um", "hmm", "mm", "oh"}


def plain_words(text):
    return re.findall(r"[a-z0-9']+", str(text or "").lower())


def junk(text):
    """True when this is nothing worth answering: no words, or only a known made-up line."""
    words = plain_words(text)
    return not words or " ".join(w.replace("'", "") for w in words) in JUNK


def simplify(word):
    """A name's rough sound: lower case, letters only, double letters once, no "h" at the end.
    So "Hannah", "Hanna" and "Hana" all become "hana"."""
    w = re.sub(r"[^a-z]", "", str(word).lower())
    w = re.sub(r"(.)\1+", r"\1", w)
    if len(w) > 3 and w.endswith("h"):
        w = w[:-1]
    return w


def _one_apart(a, b):
    """True when a and b differ by one letter changed, added or left out."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    if len(a) > len(b):
        a, b = b, a
    return any(b[:i] + b[i + 1:] == a for i in range(len(b)))


def says_name(text, names):
    """Whether one of these names was said. Names of 6 letters or more may be one letter off, the way a
    speech model sometimes spells an unusual name."""
    heard = [simplify(w) for w in re.findall(r"[A-Za-z]+", str(text or ""))]
    for name in names:
        for part in str(name).split():
            target = simplify(part)
            if len(target) < 2:
                continue
            for w in heard:
                if w == target or (len(target) >= 6 and _one_apart(w, target)):
                    return True
    return False


def echo_of(text, spoken):
    """Whether what was heard is mostly the AI's own recent words (its voice picked up by the microphone)."""
    heard = [w for w in plain_words(text) if len(w) >= 3]
    if len(heard) < 2:
        return False
    said = {w for line in spoken for w in plain_words(line) if len(w) >= 3}
    return sum(w in said for w in heard) / len(heard) >= 0.7


# ---- deciding ---------------------------------------------------------------------------------------------
NAME, EVERYTHING, KEY = "name", "everything", "key"


class Gate:
    """Decides whether something heard was meant for the AI, from the plugin's settings and from what the
    show says (when the AI talks, and when it has answered you). All times are time.monotonic() seconds.

    mode: NAME (its name must be said, or you are still talking with it), EVERYTHING, or KEY (push-to-talk:
    the helper only hears you while the key is held). follow: in NAME mode, how long after it answered you
    (or after it heard its name) you can go on without saying the name."""

    TAIL = 0.8                          # the AI's voice can still be in the room this long after it stops
    ECHO_SECONDS = 90                   # how far back its own words are compared with what was heard

    def __init__(self, mode=NAME, names=(), follow=20.0, ignore_while_talking=True):
        self.mode = mode if mode in (NAME, EVERYTHING, KEY) else NAME
        self.names = [n for n in names if str(n).strip()]
        self.follow = max(0.0, float(follow))
        self.ignore_while_talking = bool(ignore_while_talking)
        self.talking = collections.deque(maxlen=20)     # [start, end or None] while the AI talked
        self.spoken = collections.deque(maxlen=12)      # (when, sentence) the AI said
        self.follow_until = 0.0

    # what the show says
    def ai_said(self, text, now):
        if not self.talking or self.talking[-1][1] is not None:
            self.talking.append([now, None])
        self.spoken.append((now, str(text or "")))

    def ai_done(self, now, answered_you=False):
        if self.talking and self.talking[-1][1] is None:
            self.talking[-1][1] = now
        if answered_you and self.mode == NAME:
            self.follow_until = max(self.follow_until, now + self.follow)

    def _over_ai(self, start, end, now):
        length = max(0.05, end - start)
        for began, ended in self.talking:
            stop = (now if ended is None else ended) + self.TAIL
            overlap = min(end, stop) - max(start, began)
            if overlap > 0 and (overlap / length >= 0.3 or began <= start <= stop):
                return True
        return False

    def decide(self, text, start, end, now):
        """(answer it?, why) for words heard between start and end."""
        if junk(text):
            return False, "not words"
        if self.ignore_while_talking and self._over_ai(start, end, now):
            return False, "the AI was talking"
        recent = [line for when, line in self.spoken if now - when <= self.ECHO_SECONDS]
        if echo_of(text, recent):
            return False, "it sounded like the AI's own words"
        if self.mode != NAME:
            return True, "push-to-talk" if self.mode == KEY else "everything counts"
        if says_name(text, self.names):
            self.follow_until = max(self.follow_until, now + self.follow)
            return True, "its name was said"
        if now <= self.follow_until:
            self.follow_until = now + self.follow
            return True, "you were already talking with it"
        return False, "its name was not said"
