"""What the AI's own words do to her KaliburOfKuda avatar (used by plugin.py). Standard library only.

She sets off her own emotes and her own mood, two ways:
- **Stage directions.** What she writes between asterisks ("*flutters her wings*", "*ears twitch*", "*yawns*")
  is never said or shown (the director takes it out), but it is handed on with the sentence it came with, and
  read here: an emote KaliburOfKuda has (blink, wink, twitch, curious, happy, flutter) is set off as that
  sentence is spoken, and it leans her mood.
- **What she says.** Her spoken words lean her mood too ("haha" cheerful, "I wonder" curious, "wow" excited,
  "so sleepy" sleepy, "um, well" shy, "it's alright" calm), and a laugh, a wondering or a cheer sets off an
  emote now and then.
Her mood is not thrown about by one sentence: each mood has a score that builds with what she says and fades
by itself (half in HALF_LIFE seconds), and the mood shown changes only when another has clearly overtaken it;
when all have faded she has no mood, as before.

Only plain word lists: no model, nothing learnt, nothing sent anywhere.
"""
import re

EMOTES = ("blink", "wink", "twitch", "curious", "happy", "flutter")
MOODS = ("calm", "cheerful", "shy", "curious", "sleepy", "excited")

# stage directions -> an emote (the first that fits, in this order)
ACTION_EMOTES = (
    ("wink", r"\bwink"),
    ("flutter", r"\bflutter|\bflap|\bbounc|\bhops?\b|\bjumps?\b|\bspins?\b|\btwirl|\bwiggl|\bclaps?\b|\bcheers?\b|\bsqueal"),
    ("twitch", r"\btwitch|\bflick|\bperk|\bswish|\bshiver|\bstartl|\bflinch|\bjolt"),
    ("curious", r"\btilt|\bpeer|\blean|\bsquint|\bponder|\blooks? (?:around|closer|up|over)|\bcurious|\bwonder|\braises? (?:an? )?(?:eye)?brow"),
    ("happy", r"\bgiggl|\blaugh|\bchuckl|\bgrin|\bsmil|\bbeam|\bpurr|\bhum|\bnod"),
    ("blink", r"\bblink"),
)
# stage directions -> a mood they lean (points)
ACTION_MOODS = (
    ("shy", 1.2, r"\bblush|\bshy|\bfidget|\bhid(?:e|es|ing)\b|\bbashful|\bsheepish|\blooks? away|\bmumbl"),
    ("sleepy", 1.2, r"\byawn|\bsleepy|\bdrows|\bstretch|\bdoz|\bnods? off|\brubs? (?:her |his |their )?eyes"),
    ("excited", 1.2, r"\bbounc|\bexcit|\bjumps?\b|\bsqueal|\bflutter|\bspins?\b|\btwirl|\bcheers?\b|\bgasp"),
    ("cheerful", 1.0, r"\bgiggl|\blaugh|\bchuckl|\bgrin|\bsmil|\bbeam|\bpurr|\bhum"),
    ("curious", 1.0, r"\btilt|\bpeer|\blean|\bsquint|\bponder|\bcurious|\bwonder"),
    ("calm", 1.0, r"\brelax|\bsigh|\bsettl|\bcalm|\bbreath|\bsips?\b|\bleans? back"),
)
# spoken words -> a mood they lean (points)
SPOKEN_MOODS = (
    ("cheerful", 0.7, r"\bha(?:ha)+\b|\bhe(?:he)+\b|\blol\b|\bthank(?:s| you)\b|\blove (?:it|that|this)\b|\bso (?:fun|nice|sweet|cute)\b"
                      r"|\bglad\b|\bhappy\b|\byay\b|\bwonderful\b|\bdelight"),
    ("excited", 0.7, r"\bwow\b|\bwhoa\b|\bno way\b|\bamazing\b|\bincredible\b|\bawesome\b|\bcan'?t wait\b|\blet'?s go\b|\bso excit"
                     r"|\bunbelievable\b|!{2,}"),
    ("curious", 0.6, r"\bi wonder\b|\bwonder (?:if|what|why|how)\b|\bhmm+\b|\bcurious\b|\binteresting\b|\bwhat if\b|\bhow (?:come|does|do|did)\b"
                     r"|\bwhy (?:does|do|did|is|are)\b|\btell me (?:more|about)\b"),
    ("shy", 0.7, r"\bum+\b|\buh+\b|\bembarrass|\bblush|\bshy\b|\bsorry\b|\bi guess\b|\bdon'?t tease\b|\bflustered\b|\bawkward\b"),
    ("sleepy", 0.8, r"\bsleepy\b|\btired\b|\byawn|\bdrowsy\b|\bnap\b|\bbedtime\b|\bexhausted\b|\bcozy\b|\bcosy\b"),
    ("calm", 0.5, r"\bit'?s (?:okay|alright|all right|fine)\b|\bno worries\b|\btake (?:it|your) (?:easy|time)\b|\brelax\b|\bpeaceful\b"
                  r"|\bquiet (?:night|evening|moment)\b|\bgentle\b|\bbreathe\b"),
)
# spoken words -> an emote, now and then
SPOKEN_EMOTES = (
    ("happy", r"\bha(?:ha)+\b|\bhe(?:he)+\b|\blol\b|\byay\b"),
    ("flutter", r"\bwow\b|\bwhoa\b|\bno way\b|\bamazing\b|\blet'?s go\b|!{2,}"),
    ("curious", r"\bi wonder\b|\bhmm+\b|\bwhat if\b"),
)
NAMED = re.compile(r"^\s*(?:mood|feeling|feels?)\s*[:=-]?\s*([a-z]+)\s*$")   # "*mood: shy*": she names it herself

HALF_LIFE = 45.0            # seconds for a mood's score to fall by half
TAKES = 1.0                 # a mood shows once its score reaches this...
LEAD = 0.3                  # ...and is this far ahead of the mood showing now
GONE = 0.35                 # the mood showing is let go below this
MOST = 2.5                  # no score above this (so one long burst does not hold a mood for minutes)
ONCE = 1.5                  # one sentence adds this much to a mood at most
SPOKEN_GAP = 8.0            # seconds between emotes set off by spoken words alone
MOST_EMOTES = 2             # emotes from one sentence's stage directions at most


def _low(text):
    return " ".join(str(text or "").lower().replace("’", "'").split())


def emotes_of(actions):
    """The emotes her stage directions ask for, in order, each once, MOST_EMOTES at most. A direction that is the
    bare name of an emote ("*flutter*") counts as that emote."""
    found = []
    for action in actions or ():
        words = _low(action)
        named = words.strip(" .!") if words.strip(" .!") in EMOTES else ""
        hit = named or next((emote for emote, pattern in ACTION_EMOTES if re.search(pattern, words)), "")
        if hit and hit not in found:
            found.append(hit)
    return found[:MOST_EMOTES]


def spoken_emote(text):
    """An emote her spoken words fit ("" if none)."""
    words = _low(text)
    return next((emote for emote, pattern in SPOKEN_EMOTES if re.search(pattern, words)), "")


def leanings(text, actions=()):
    """{mood: points} from what she says and from her stage directions. "*mood: shy*" names one outright."""
    points = {}
    for action in actions or ():
        words = _low(action)
        named = NAMED.match(words)
        if named and named.group(1) in MOODS:
            points[named.group(1)] = points.get(named.group(1), 0.0) + MOST
            continue
        for mood, worth, pattern in ACTION_MOODS:
            if re.search(pattern, words):
                points[mood] = points.get(mood, 0.0) + worth
    words = _low(text)
    for mood, worth, pattern in SPOKEN_MOODS:
        hits = len(re.findall(pattern, words))
        if hits:
            points[mood] = points.get(mood, 0.0) + worth * min(hits, 2)
    return {mood: min(worth, MOST if worth >= MOST else ONCE) for mood, worth in points.items()}


class Feelings:
    """Her mood, kept from sentence to sentence, and which emotes to set off."""

    def __init__(self):
        self.scores = {}
        self.at = None
        self.mood = ""              # the mood showing now ("" for none)
        self._spoken_at = None

    def _fade(self, now):
        if self.at is not None and now > self.at:
            keep = 0.5 ** ((now - self.at) / HALF_LIFE)
            self.scores = {m: v * keep for m, v in self.scores.items() if v * keep > 0.02}
        self.at = now

    def heard(self, text, actions, now):
        """One sentence being spoken now. Returns (the emotes to set off, the mood to show now)."""
        emotes = emotes_of(actions)
        if not emotes:
            spoken = spoken_emote(text)
            if spoken and (self._spoken_at is None or now - self._spoken_at >= SPOKEN_GAP):
                emotes, self._spoken_at = [spoken], now
        self._fade(now)
        for mood, worth in leanings(text, actions).items():
            self.scores[mood] = min(self.scores.get(mood, 0.0) + worth, MOST)
        return emotes, self._settle()

    def later(self, now):
        """Time passing with nothing said: the mood to show now (it fades to none)."""
        self._fade(now)
        return self._settle()

    def clear(self):
        self.scores, self.at, self.mood, self._spoken_at = {}, None, "", None
        return ""

    def _settle(self):
        mine = self.scores.get(self.mood, 0.0) if self.mood else 0.0
        top = max(self.scores, key=lambda m: (self.scores[m], m), default="")
        if top and top != self.mood and self.scores[top] >= TAKES and self.scores[top] >= mine + LEAD:
            self.mood = top
        elif self.mood and mine < GONE:
            self.mood = ""
        return self.mood
