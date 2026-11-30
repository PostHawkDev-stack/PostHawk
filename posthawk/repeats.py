"""Noticing when the AI is about to say again something it already said.

A chat model talking on its own about one topic for hours keeps coming back to the few facts it knows
("a group of cats is called a clowder"), often after its memory of the conversation has moved past them.
The director keeps every sentence the AI said since PostHawk was opened (a SaidBefore), and checks each
sentence of the AI's own talk against it before it is spoken.

How two sentences are compared, in plain words:
- each sentence becomes a set of its meaningful words: small words ("the", "really", "just", "think")
  and the framing of a talk ("I've been pondering the curious case of ...", "quick question, chat")
  are left out, and "cats" counts as "cat", so only the subject is compared;
- words that come up all the time (the day's topic, like "cat") count for little, and rare words
  ("clowder", "whiskers", "sweetness") count for a lot;
- it is a repeat when the shared words carry at least REPEAT_SCORE of the weight of the shorter sentence,
  with at least three shared words (a sentence of two or three meaningful words, like "I've been thinking
  about mimic dreams", must share all of them).
Different stories of the same shape ("my neighbour's cat chases laser pointers" against "...chases dust
bunnies") stay below the line.

Standard library only.
"""
import collections
import math
import re

REPEAT_SCORE = 0.55          # share of the shorter sentence's weight that must be shared (tuned on a 12-hour stream)
SHORTEST = 2                 # sentences with fewer meaningful words are never called repeats (too little to tell)
KEEP = 3000                  # sentences remembered at most (the oldest are let go)
LIGHTEST = 0.05              # the least a word can count for

_WORD = re.compile(r"[a-z0-9]+(?:'[a-z]+)*")
_STOP = frozenset("""
a an the and or but if then so as of to in on at by for with from into onto about over under up down out off
than too very just really actually quite pretty such that this these those there here it its i me my mine you
your yours we our us they their them he she his her him is am are was were be been being do does did doing done
have has had having will would can could should shall may might must not no yes oh ah hey well like know think
thought wonder imagine maybe kind sort lot lots bit thing things something anything everything someone everyone
anyone what when where which who whom whose why how all any some each every more most much many other another
same own one ones get got getting make makes made let say said says go going gone see seen look looking way ways
time times fun fact learned learn even also still ever never always only again new okay ok super totally
definitely honestly absolutely incredibly especially probably
pondering ponder pondered musing muse mused thinking debating debate debated wondering wondered curious
case bold claim quick question questions great merit merits feeling rather today tonight chat everyone
folks friends guys hey hmm well alright
""".split())


def _stem(word):
    if word.endswith("'s"):
        word = word[:-2]
    if "'" in word:                         # don't, isn't, they're: only small words
        return ""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith(("xes", "ches", "shes", "sses")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us")):
        return word[:-1]
    return word


def words(text):
    """The meaningful words of a sentence, as a set ("Cats can taste sweetness!" -> {cat, taste, sweetness})."""
    text = str(text or "").lower().replace("’", "'").replace("‘", "'")
    found = set()
    for w in _WORD.findall(text):
        w = _stem(w)
        if len(w) > 2 and w not in _STOP:
            found.add(w)
    return found


class SaidBefore:
    """Every sentence said so far, and a check whether a new one says the same again."""

    def __init__(self, keep=KEEP):
        self.items = collections.deque()    # word sets, oldest first
        self.texts = collections.deque()
        self.seen = collections.Counter()   # word -> in how many remembered sentences
        self.keep = int(keep)

    def __len__(self):
        return len(self.items)

    def add(self, text):
        found = words(text)
        if not found:
            return
        self.items.append(found)
        self.texts.append(str(text))
        self.seen.update(found)
        while len(self.items) > self.keep:
            self.seen.subtract(self.items.popleft())
            self.texts.popleft()

    def _weight(self, word):
        return max(math.log((len(self.items) + 1) / (self.seen.get(word, 0) + 0.5)), LIGHTEST)

    def repeat_of(self, text):
        """The earlier sentence this one repeats, or "" when it is new."""
        new = words(text)
        if len(new) < SHORTEST:
            return ""
        need = min(len(new), 3)             # a short one ("mimic dreams") must share all its words
        best, match = 0.0, ""
        new_weight = sum(self._weight(w) for w in new)
        for old, old_text in zip(self.items, self.texts):
            shared = new & old
            if len(shared) < need or len(old) < SHORTEST:
                continue
            score = sum(self._weight(w) for w in shared) / min(new_weight, sum(self._weight(w) for w in old))
            if score > best:
                best, match = score, old_text
        return match if best >= REPEAT_SCORE else ""

    def clear(self):
        self.items.clear()
        self.texts.clear()
        self.seen.clear()
