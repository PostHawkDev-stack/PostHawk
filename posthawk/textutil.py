"""Small text helpers (no outside libraries).

- SentenceSplitter: an AI model writes its reply a few letters at a time. This
  cuts that stream into whole sentences, so the voice can start speaking the
  first sentence while the model is still writing the rest, and so a donation
  can cut in cleanly "after the current sentence".
- for_speech: strips things a voice should not read aloud (markdown, links, emoji).
- unlabelled: takes away what a chat model sometimes writes around its own line, like a script:
  a leading speaker label ('Hana: "...') and a stray quote mark left at either end of a sentence.
- reading_seconds: how long a caption should stay up when there is no voice.
"""
import re

# A sentence ends with . ! ? or ... (plus closing quotes/brackets) followed by a space, or with a line break.
_BOUNDARY = re.compile(r'(?:[.!?…]+["”’\')\]]*\s+|\n+)')
_EMOJI = re.compile("[\U0001F000-\U0001FFFF☀-➿⬀-⯿️‍]")


def pop_sentences(buf, min_chars=14):
    """Split finished sentences off the front of a growing text.
    Returns (sentences, remainder). Very short bits ("Hi.") wait and join the next sentence."""
    out = []
    start = 0
    for m in _BOUNDARY.finditer(buf):
        seg = buf[start:m.end()].strip()
        if not seg:
            start = m.end()
            continue
        if len(seg) >= min_chars or "\n" in m.group(0):
            out.append(seg)
            start = m.end()
    return out, buf[start:]


class SentenceSplitter:
    def __init__(self, min_chars=14):
        self.buf = ""
        self.min_chars = min_chars

    def feed(self, piece):
        """Add the next piece of text; get back any sentences that are now complete."""
        self.buf += str(piece)
        done, self.buf = pop_sentences(self.buf, self.min_chars)
        return done

    def flush(self):
        """The reply is over: return whatever is left."""
        rest, self.buf = self.buf.strip(), ""
        return [rest] if rest else []


_QUOTES = '"“”'
_LABEL = re.compile(r"""^\s*([A-Za-z][\w'’. -]{0,30}?)\s*:\s*""")


def without_actions(sentence, inside=False):
    """(the sentence without *stage directions*, whether an action is still open at its end).

    Models like Mistral Nemo write actions between single asterisks ('*looks around the tavern* "Hi!"')
    although the rules ask them not to. The voice never reads them, so they are taken out before the
    sentence is shown, said or checked for repeats (2026-11-19: 840 of 1,011 swapped talks were only an
    action written the same way again). `inside`: the sentence before ended inside an action that carries
    on here (a long action can be split into two sentences). **bold** keeps its words."""
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", str(sentence or ""))
    kept = [part for n, part in enumerate(text.split("*")) if (n % 2 == 0) != bool(inside)]
    still_inside = bool(inside) != (text.count("*") % 2 == 1)
    words = re.sub(r"\s+", " ", "".join(kept)).strip().lstrip(",;:-– ").strip()
    return (words if re.search(r"[A-Za-z0-9]", words) else ""), still_inside


def actions_in(sentence, inside=False):
    """The *stage directions* in a sentence, as plain text, in order (the parts without_actions takes out).
    They are never said or shown, but they say what she is doing, so they are handed on with the sentence for
    an avatar to act on ("say" messages carry them as "actions"). `inside` as for without_actions."""
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", str(sentence or ""))
    parts = [part for n, part in enumerate(text.split("*")) if (n % 2 == 1) != bool(inside)]
    return [words for words in (re.sub(r"\s+", " ", part).strip()[:120] for part in parts)
            if re.search(r"[A-Za-z]", words)]


def unlabelled(sentence, name=""):
    """One sentence of the AI's reply, without a speaker label or a stray quote mark around it.
    A label is taken away when it is the AI's own name ('Hana: hi') or when a quote follows it
    ('Narrator: "hi'), so ordinary sentences like 'Fun fact: cats purr' stay as they are.
    Quote marks are taken away only at the ends, and only when they do not pair up inside the sentence."""
    text = str(sentence or "").strip()
    m = _LABEL.match(text)
    if m:
        rest = text[m.end():]
        own = name and m.group(1).strip().lower() == str(name).strip().lower()
        if own or rest[:1] in _QUOTES:
            text = rest.strip()
    count = sum(text.count(q) for q in _QUOTES)
    if count == 2 and text[:1] in _QUOTES and text[-1:] in _QUOTES:
        text = text[1:-1].strip()                   # the whole sentence in quotes
    elif count % 2 == 1:
        if text[:1] in _QUOTES:
            text = text[1:].lstrip()
        elif text[-1:] in _QUOTES:
            text = text[:-1].rstrip()
    return text


_CALL_OUT = re.compile(r"""^\s*(?:oh|ohh|ah|ahh|ooh|hey|well|wow)\s*,?\s+[A-Z][\w'’-]*\s*!+\s*""", re.IGNORECASE)
_LEAD_IN = re.compile(r"""^(?:(?:oh|ah|so|well|hey|okay|ok|and)\s+)?(?:you\s+know\s+what|guess\s+what|know\s+what|
    here'?s\s+(?:the|a)\s+thing|i'?ve\s+been\s+(?:thinking|wondering|pondering)|i\s+was\s+(?:just\s+)?(?:thinking|wondering)|
    i\s+(?:just\s+)?(?:had|have)\s+(?:a|an)\s+(?:thought|idea))(?:\s+(?:about|of))?(?:\s+(?:something|this))?
    (?:\s+(?:i'?ve|i)\s+been\s+(?:thinking|wondering|pondering)(?:\s+about)?)?$""", re.IGNORECASE | re.VERBOSE)


def without_call_out(sentence):
    """The AI's own talk without an opening call-out like "Oh, Mira!" (Nemo began talk after talk that way,
    2026-11-18). Only an exclamation is taken away: "Mira, have you ever...?" stays as it is."""
    text = str(sentence or "").strip()
    m = _CALL_OUT.match(text)
    if not m:
        return text
    rest = text[m.end():].strip()
    return rest[:1].upper() + rest[1:] if rest else ""


def is_cue(sentence):
    """A sentence that says nothing but "more is coming": "Oh, you know what?", "I've been thinking..."."""
    words = re.sub(r"[^\w\s']", " ", str(sentence or "").replace("’", "'")).split()
    return 0 < len(words) <= 9 and bool(_LEAD_IN.match(" ".join(words)))


def is_lead_in(sentence):
    """A sentence that leads into the next one: a cue, or one that trails off ("Both are amazing, but if I had
    to pick...") or opens a list (":"). Said alone, it leaves the talk hanging."""
    return str(sentence or "").strip().endswith(("...", "…", ":")) or is_cue(sentence)


def for_speech(text):
    """Keep only what a voice should read: no code blocks, links, markdown, *actions* or emoji."""
    t = re.sub(r"```.*?```", " ", text, flags=re.S)
    t = re.sub(r"https?://\S+", " link ", t)
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", t)
    t = re.sub(r"\*[^*\n]{1,120}\*", " ", t)
    t = re.sub(r"(?m)^\s*[-•]\s+", "", t)
    t = re.sub(r"[#>`_~|*]", "", t)
    t = _EMOJI.sub("", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t if re.search(r"[A-Za-z0-9]", t) else ""


def reading_seconds(text, chars_per_second=15.0, minimum=1.0):
    """How long to leave a sentence on screen when no voice plugin is speaking it."""
    cps = max(float(chars_per_second), 0.1)
    return max(float(minimum), len(text) / cps)
