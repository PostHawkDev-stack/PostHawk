"""How the avatar moves: blinking, glancing, a gentle head sway, and the mouth while speaking.

Plain arithmetic on the clock, so it can be tested without VTube Studio. The values are
VTube Studio's own input parameters, which your model's VTube Studio setup already maps
onto the model:
    EyeOpenLeft / EyeOpenRight   0 (closed) to 1 (open)
    EyeLeftX/Y, EyeRightX/Y      -1 to 1 (where the eyes look)
    FaceAngleX / Y / Z           degrees (head turn, nod, tilt)
    MouthOpen                    0 (closed) to 1 (open)
    MouthSmile, Brows            0 to 1 (0.5 is neutral for most models)
"""
import math

VOWELS = set("aeiouyAEIOUYàáâäãåæèéêëìíîïòóôöõøùúûüýÿ")
PAUSES = set(",.;:!?…")


class Blinker:
    """Closes the eyes for a moment every few seconds, now and then twice in a row."""

    def __init__(self, rnd, every=(2.0, 6.0), length=0.18, double_chance=0.2):
        self.rnd, self.every, self.length, self.double_chance = rnd, every, length, double_chance
        self.next = None
        self.doubled = False

    def value(self, now):
        """1 = open, 0 = closed."""
        if self.next is None:
            self.next = now + self.rnd.uniform(*self.every)
        t = now - self.next
        if t < 0:
            return 1.0
        if t > self.length:
            if not self.doubled and self.rnd.random() < self.double_chance:
                self.doubled = True
                self.next = now + 0.12
            else:
                self.doubled = False
                self.next = now + self.rnd.uniform(*self.every)
            return 1.0
        half = self.length / 2
        return min(1.0, abs(t - half) / half)          # open, quickly shut, open again


class Glancer:
    """Now and then the eyes look somewhere else for a moment, then come back to the middle."""

    def __init__(self, rnd, every=(1.2, 4.5), reach=0.45):
        self.rnd, self.every, self.reach = rnd, every, reach
        self.x = self.y = 0.0
        self.tx = self.ty = 0.0
        self.until = None

    def value(self, now, dt):
        if self.until is None or now >= self.until:
            if (self.tx or self.ty) or self.rnd.random() < 0.4:
                self.tx = self.ty = 0.0                     # back to the middle (the camera)
            else:
                self.tx = self.rnd.uniform(-self.reach, self.reach)
                self.ty = self.rnd.uniform(-self.reach / 2, self.reach / 2)
            self.until = now + self.rnd.uniform(*self.every)
        k = min(1.0, dt * 14)                               # eyes move quickly
        self.x += (self.tx - self.x) * k
        self.y += (self.ty - self.y) * k
        return self.x, self.y


class Sway:
    """The head drifts slowly, like someone sitting and chatting, and nods a little while talking."""

    def __init__(self, rnd, strength=1.0):
        self.p = [rnd.uniform(0, 2 * math.pi) for _ in range(7)]
        self.strength = strength

    def value(self, now, talking=0.0):
        p, s = self.p, self.strength
        x = s * (6.0 * math.sin(0.31 * now + p[0]) + 2.5 * math.sin(0.83 * now + p[1]))
        y = s * (3.5 * math.sin(0.27 * now + p[2]) + 1.5 * math.sin(1.10 * now + p[3]))
        y += 2.5 * min(1.0, talking) * math.sin(5.3 * now + p[6])   # small nods while speaking
        z = s * (3.5 * math.sin(0.23 * now + p[4]) + 1.2 * math.sin(0.71 * now + p[5]))
        return x, y, z


class Mouth:
    """Opens and closes the mouth while a sentence is spoken.

    If the voice plugin sends real loudness (a message "mouth" with a level from 0 to 1, see
    docs/PLUGIN_GUIDE.md), that is used. Otherwise the mouth follows the letters of the sentence:
    open on vowels, half open on consonants, shut at commas and full stops."""

    def __init__(self, speed=14.0, strength=0.9, give_up_after=3.0):
        self.speed = max(1.0, float(speed))
        self.strength = float(strength)
        self.give_up_after = give_up_after                  # x the expected time, in case "said" never comes
        self.text = ""
        self.started = None
        self.open = 0.0
        self.level = None
        self.level_time = -1e9

    def start(self, text, now):
        self.text = str(text or "")
        self.started = now if self.text else None

    def stop(self):
        self.started = None

    def heard(self, level, now):
        try:
            self.level = max(0.0, min(1.0, float(level)))
        except (TypeError, ValueError):
            return
        self.level_time = now

    @staticmethod
    def _wobble(i):
        return ((i * 2654435761) % 1000) / 1000.0            # the same "random" amount for the same letter

    def target(self, now):
        if self.level is not None and now - self.level_time < 0.3:
            return self.level
        if self.started is None:
            return 0.0
        spoken = (now - self.started) * self.speed
        if spoken > len(self.text) * self.give_up_after + 2 * self.speed:
            self.started = None                             # nobody said the sentence was done: stop anyway
            return 0.0
        i = int(spoken) % len(self.text)                     # voice slower than expected: keep going
        ch = self.text[i]
        if ch in PAUSES:
            return 0.0
        if ch.isspace():
            return 0.12
        if ch in VOWELS:
            return 0.65 + 0.35 * self._wobble(i)
        if ch.isalnum():
            return 0.22 + 0.18 * self._wobble(i)
        return 0.08

    def value(self, now, dt):
        goal = self.target(now) * self.strength
        rate = 22.0 if goal > self.open else 14.0            # opens a little faster than it closes
        self.open += (goal - self.open) * min(1.0, dt * rate)
        return max(0.0, min(1.0, self.open))
