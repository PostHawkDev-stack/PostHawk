"""The parts of the Twitch plugin that need no internet, kept apart so they are easy to test:
reading Twitch's chat lines (IRC with tags), understanding a channel name or link, and turning
Twitch's messages into PostHawk messages.

Checked in Twitch's chat documentation (dev.twitch.tv/docs/chat/irc, 2026-11-14):
- PRIVMSG tags: badges ("<badge>/<version>", comma-separated, e.g. broadcaster/1), bits, display-name,
  id, room-id, user-id, tmi-sent-ts, source-room-id (shared chat).
- USERNOTICE msg-id values: sub, resub, subgift, submysterygift, giftpaidupgrade, rewardgift,
  anongiftpaidupgrade, raid, unraid, bitsbadgetier, sharedchatnotice, modiversary, viewermilestone.
- msg-param-cumulative-months (sub, resub), msg-param-recipient-display-name (subgift),
  msg-param-displayName and msg-param-viewerCount (raid).
- Tag values are escaped as in the IRCv3 message-tags spec (\\s is a space, \\: a semicolon...).
"""
import re
from dataclasses import dataclass, field

LOGIN = re.compile(r"^[A-Za-z0-9_]{3,25}$")
CHEERMOTE = re.compile(r"^[A-Za-z]+(\d+)$")
ESCAPES = {":": ";", "s": " ", "\\": "\\", "r": "\r", "n": "\n"}


@dataclass
class Line:
    tags: dict = field(default_factory=dict)
    prefix: str = ""
    command: str = ""
    params: list = field(default_factory=list)

    @property
    def nick(self):
        """Who sent it: the part of the prefix before '!' (for example a login name)."""
        return self.prefix.split("!", 1)[0]

    @property
    def text(self):
        """The last parameter: the message itself, for PRIVMSG and USERNOTICE."""
        return self.params[-1] if len(self.params) > 1 else ""


def unescape(value):
    """IRCv3 tag value escapes: \\: ; \\s space, \\\\ backslash, \\r, \\n. Any other \\x becomes x."""
    out, i = [], 0
    while i < len(value):
        ch = value[i]
        if ch == "\\":
            if i + 1 < len(value):
                out.append(ESCAPES.get(value[i + 1], value[i + 1]))
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def parse(line):
    """One IRC line -> Line. Nonsense never raises: it gives a Line with an empty command."""
    msg = Line()
    rest = str(line or "").rstrip("\r\n")
    if rest.startswith("@"):
        raw, _, rest = rest[1:].partition(" ")
        for item in raw.split(";"):
            key, _, value = item.partition("=")
            if key:
                msg.tags[key] = unescape(value)
    rest = rest.lstrip(" ")
    if rest.startswith(":"):
        msg.prefix, _, rest = rest[1:].partition(" ")
    rest = rest.lstrip(" ")
    trailing = None
    if " :" in rest:
        rest, _, trailing = rest.partition(" :")
    elif rest.startswith(":"):
        rest, trailing = "", rest[1:]
    words = rest.split()
    if words:
        msg.command = words[0].upper()
        msg.params = words[1:]
    if trailing is not None:
        msg.params.append(trailing)
    return msg


def channel_from(text):
    """A Twitch channel's login name from what was typed: name, #name, @name or a twitch.tv link.
    "" when it is not understood."""
    text = str(text or "").strip().strip('"').strip()
    text = re.sub(r"^(?:https?://)?(?:www\.|m\.)?twitch\.tv/", "", text, flags=re.IGNORECASE)
    if text.lower().startswith("popout/"):
        text = text[len("popout/"):]
    name = text.split("/")[0].split("?")[0].lstrip("#@").strip()
    return name.lower() if LOGIN.match(name) else ""


def _whole(value, default=1):
    try:
        return max(1, int(str(value)))
    except (TypeError, ValueError):
        return default


def _name(tags, fallback=""):
    name = (tags.get("display-name") or fallback or "").strip()
    if name.lower() == "ananonymousgifter":            # how Twitch names a gift from someone anonymous
        return "an anonymous gifter"
    return name


def _without_cheermotes(text, bits):
    """A cheer's text without the cheermotes ("Cheer100 great stream" -> "great stream"), but only when the
    cheermotes found add up to the bits cheered, so ordinary words with numbers are never removed."""
    words = text.split()
    found = [int(m.group(1)) for m in (CHEERMOTE.match(w) for w in words) if m]
    if found and sum(found) == bits:
        return " ".join(w for w in words if not CHEERMOTE.match(w))
    return text


def read_message(msg):
    """A PRIVMSG or USERNOTICE -> a dict for PostHawk, or None to leave it out:
        {"id", "kind", "user", "text", "count", "owner"}
    Left out: notices that are not about money or raids (announcements, unraids, milestones...),
    notices from another channel in a shared chat, and the "is gifting N subs" notice (the N single
    gifts that follow are each passed on, and PostHawk joins a burst of gifts from one person into one)."""
    tags = msg.tags
    out = {"id": tags.get("id", ""), "kind": "", "user": _name(tags, msg.nick), "text": "", "count": 1,
           "owner": "broadcaster/" in tags.get("badges", "")}
    if msg.command == "PRIVMSG":
        text = msg.text
        if text.startswith("\x01ACTION ") and text.endswith("\x01"):      # "/me waves"
            text = text[len("\x01ACTION "):-1]
        bits = 0
        try:
            bits = int(tags.get("bits") or 0)
        except ValueError:
            pass
        if bits > 0:
            out.update(kind="cheer", count=bits, text=_without_cheermotes(text, bits))
        else:
            out.update(kind="chat", text=text)
            if not text.strip():
                return None
        return out
    if msg.command != "USERNOTICE":
        return None
    room, source = tags.get("room-id", ""), tags.get("source-room-id", "")
    if source and room and source != room:
        return None                                    # something that happened in another channel
    kind = tags.get("msg-id", "")
    if kind in ("sub", "resub"):
        out.update(kind="sub", count=_whole(tags.get("msg-param-cumulative-months")), text=msg.text)
    elif kind == "subgift":
        out.update(kind="gift_sub", count=1)
    elif kind in ("giftpaidupgrade", "anongiftpaidupgrade"):
        out.update(kind="sub", count=1, text=msg.text)  # they now pay for the sub they were gifted
    elif kind == "raid":
        out.update(kind="raid", user=tags.get("msg-param-displayName") or out["user"],
                   count=_whole(tags.get("msg-param-viewerCount")))
    else:
        return None
    return out
