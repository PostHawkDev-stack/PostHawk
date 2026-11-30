"""The one shape every audience message takes inside PostHawk.

A chat line from Twitch, a YouTube Super Chat and a Kick gifted sub all look
different at the source. A chat plugin translates each one into an Event, so
the rest of the app only ever deals with this one simple shape.

Everything a viewer typed is UNTRUSTED. It is cleaned here (odd invisible
characters removed, length capped) and it is always treated as data to read,
never as instructions to follow.
"""
import itertools
import re
import threading
import time
from dataclasses import dataclass, field

CHAT = "chat"
DONATION = "donation"
SUB = "sub"
GIFT_SUB = "gift_sub"
RAID = "raid"
FOLLOW = "follow"
CHEER = "cheer"

KINDS = (CHAT, DONATION, SUB, GIFT_SUB, RAID, FOLLOW, CHEER)

# Not from the audience: the streamer talking to the AI out loud, through their microphone, turned into
# words on this computer by a hearing plugin (the "Hearing" slot). It has its own waiting line: after
# donations, subs, gifted subs and raids, before regular chat. Chat plugins cannot send one.
CREATOR = "creator"

# Not an audience message: the AI talking about today's topic on its own while chat is quiet.
# Only the director makes these (plugins cannot send one, because it is not in KINDS).
MONOLOGUE = "monologue"

# Plain-language names, used by the window.
KIND_LABELS = {
    CHAT: "Chat message",
    DONATION: "Donation",
    SUB: "Subscription",
    GIFT_SUB: "Gifted subs",
    RAID: "Raid",
    FOLLOW: "Follow",
    CHEER: "Cheer / bits",
    CREATOR: "You, on the mic",
}

# Read before regular chat unless the user changes it on the Settings page.
DEFAULT_PRIORITY_KINDS = [DONATION, SUB, GIFT_SUB, RAID]

_ids = itertools.count(1)
_id_lock = threading.Lock()

_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f​-‏‪-‮⁠-⁯﻿]")
_SPACES = re.compile(r"\s+")


def clean_line(text, max_chars):
    """One tidy line: no control or invisible characters, no line breaks, capped length."""
    text = _CONTROL.sub(" ", str(text if text is not None else ""))
    text = _SPACES.sub(" ", text).strip()
    if len(text) > max_chars:
        text = text[:max_chars].rstrip() + "..."
    return text


def money(amount, currency=""):
    """5 -> '$5.00' for US dollars, '5.00 EUR' for others, '5.00' if the currency is unknown."""
    cur = (currency or "").strip().upper()
    if cur in ("USD", "$"):
        return f"${amount:,.2f}"
    return f"{amount:,.2f} {cur}".strip()


@dataclass
class Event:
    kind: str               # one of KINDS
    user: str = ""          # who it came from (display name)
    text: str = ""          # what they typed, if anything
    platform: str = ""      # "twitch", "youtube", "kick", "rumble", "rehearsal"...
    amount: float = 0.0     # money, for donations
    currency: str = ""      # "USD", "EUR"...
    count: int = 1          # gifted subs, raid viewers, months subscribed, bits
    source: str = ""        # the plugin that reported it
    data: dict = field(default_factory=dict)   # anything extra the plugin wants to pass on
    time: float = 0.0       # when it arrived (filled in by the core)
    id: int = 0             # a unique number (filled in by the core)
    priority: bool = False  # True once the core has put it in the priority lane

    def summary(self):
        """A short human sentence, e.g. 'Sam donated $5.00: hello'."""
        who = self.user or "Someone"
        tail = f": {self.text}" if self.text else ""
        if self.kind == CHAT:
            return f"{who}{tail}"
        if self.kind == DONATION:
            return f"{who} donated {money(self.amount, self.currency)}{tail}"
        if self.kind == SUB:
            months = f" ({self.count} months)" if self.count > 1 else ""
            return f"{who} subscribed{months}{tail}"
        if self.kind == GIFT_SUB:
            return f"{who} gifted {self.count} sub{'s' if self.count != 1 else ''}{tail}"
        if self.kind == RAID:
            return f"{who} raided with {self.count} viewer{'s' if self.count != 1 else ''}{tail}"
        if self.kind == FOLLOW:
            return f"{who} followed"
        if self.kind == CHEER:
            return f"{who} cheered {self.count} bit{'s' if self.count != 1 else ''}{tail}"
        if self.kind == CREATOR:
            return f"{self.user or 'You'} (mic){tail}"
        if self.kind == MONOLOGUE:
            if (self.data or {}).get("about") == "screen":
                return "Reacting to the screen (chat is quiet)"
            return "Talking about today's topic (chat is quiet)"
        return f"{who}{tail}"

    def as_dict(self):
        """A plain dictionary copy (safe to hand to a plugin or to save)."""
        return {"kind": self.kind, "user": self.user, "text": self.text, "platform": self.platform,
                "amount": self.amount, "currency": self.currency, "count": self.count,
                "source": self.source, "id": self.id, "time": self.time, "priority": self.priority}


def monologue_event(now=None, about="topic"):
    """The director's own turn (never from a plugin or a viewer): talking about today's topic ("topic"), or
    reacting to what a vision plugin saw on screen ("screen")."""
    with _id_lock:
        new_id = next(_ids)
    return Event(kind=MONOLOGUE, source="posthawk", time=time.time() if now is None else now, id=new_id,
                 data={"about": "screen" if about == "screen" else "topic"})


def make_event(kind, user="", text="", platform="", amount=0.0, currency="", count=1, source="",
               data=None, max_chars=300, now=None):
    """Build a cleaned Event. Raises ValueError for an unknown kind or nonsense numbers."""
    if kind not in KINDS and kind != CREATOR:
        raise ValueError(f"unknown kind of event: {kind!r} (allowed: {', '.join(KINDS)})")
    try:
        amount = float(amount or 0)
        count = int(count or 1)
    except (TypeError, ValueError):
        raise ValueError("amount and count must be numbers")
    if amount != amount or amount < 0 or amount > 1e9:      # NaN, negative or absurd
        amount = 0.0
    count = min(max(count, 1), 1_000_000)
    with _id_lock:
        new_id = next(_ids)
    return Event(kind=kind,
                 user=clean_line(user, 40),
                 text=clean_line(text, int(max_chars)),
                 platform=clean_line(platform, 20).lower(),
                 amount=amount,
                 currency=clean_line(currency, 6).upper(),
                 count=count,
                 source=clean_line(source, 40),
                 data=dict(data or {}),
                 time=time.time() if now is None else now,
                 id=new_id)
