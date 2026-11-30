"""The parts of the YouTube plugin that need no internet, kept apart so they are easy to test:
understanding links and channel names, reading YouTube's times, counting the daily quota the way
YouTube does, and turning YouTube's live chat messages into PostHawk messages.

YouTube's names used here come from Google's documentation of the YouTube Data API v3
(liveChatMessages, videos, channels and search; checked 2026-11-14).
"""
import calendar
import re
import time
import urllib.parse

VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
CHANNEL_ID = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
HANDLE = re.compile(r"^@?([^\s/?#@&=]{3,30})$")
STAMP = re.compile(r"^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)(?:\.(\d+))?(Z|[+-]\d\d:?\d\d)?$")


# ---- what the person typed into Settings ------------------------------------------------------
def _url(text):
    text = str(text or "").strip().strip('"').strip()
    if not text:
        return None
    if "://" not in text:
        text = "https://" + text
    try:
        return urllib.parse.urlsplit(text)
    except ValueError:
        return None


def video_id_from(text):
    """The 11-character video ID in a YouTube link (watch?v=, youtu.be/, /live/, /shorts/, /embed/,
    YouTube Studio's /video/<id>/livestreaming, the pop-out chat's live_chat?v=), or the ID itself.
    "" when it is not understood."""
    text = str(text or "").strip().strip('"').strip()
    if VIDEO_ID.match(text):
        return text
    url = _url(text)
    if url is None:
        return ""
    host = (url.hostname or "").lower()
    parts = [p for p in url.path.split("/") if p]
    found = ""
    if host == "youtu.be" or host.endswith(".youtu.be"):
        found = parts[0] if parts else ""
    elif host == "youtube.com" or host.endswith(".youtube.com"):
        query = urllib.parse.parse_qs(url.query)
        if query.get("v"):
            found = query["v"][0]
        elif len(parts) >= 2 and parts[0] in ("live", "shorts", "embed", "v", "video"):
            found = parts[1]
    return found if VIDEO_ID.match(found) else ""


def channel_from(text):
    """("id", "UC...") or ("handle", "@name") for a channel link, channel ID or @handle.
    ("", "") when it is empty or not understood."""
    text = str(text or "").strip().strip('"').strip()
    if not text:
        return ("", "")
    if CHANNEL_ID.match(text):
        return ("id", text)
    if "/" in text or ("." in text and not text.startswith("@")):          # a link
        url = _url(text)
        host = (url.hostname or "").lower() if url else ""
        parts = [urllib.parse.unquote(p) for p in url.path.split("/") if p] if url else []
        if host == "youtube.com" or host.endswith(".youtube.com"):
            if len(parts) >= 2 and parts[0] == "channel" and CHANNEL_ID.match(parts[1]):
                return ("id", parts[1])
            if parts and parts[0].startswith("@") and HANDLE.match(parts[0]):
                return ("handle", "@" + HANDLE.match(parts[0]).group(1))
        return ("", "")
    m = HANDLE.match(text)
    return ("handle", "@" + m.group(1)) if m else ("", "")


# ---- times ------------------------------------------------------------------------------------
def seconds_from(stamp):
    """YouTube's time, like 2026-11-14T18:22:13.123+00:00 or ...Z, as seconds since 1970. None if unreadable."""
    m = STAMP.match(str(stamp or "").strip())
    if not m:
        return None
    y, mo, d, h, mi, s, frac, zone = m.groups()
    t = float(calendar.timegm((int(y), int(mo), int(d), int(h), int(mi), int(s), 0, 0, 0)))
    if frac:
        t += float("0." + frac)
    if zone and zone != "Z":
        sign = 1 if zone[0] == "+" else -1
        digits = zone[1:].replace(":", "")
        t -= sign * (int(digits[:2]) * 3600 + int(digits[2:]) * 60)
    return t


def _nth_sunday(year, month, n):
    first = calendar.timegm((year, month, 1, 0, 0, 0, 0, 0, 0))
    weekday = time.gmtime(first).tm_wday                # Monday is 0, Sunday is 6
    return first + ((6 - weekday) % 7 + 7 * (n - 1)) * 86400


def quota_day(now=None):
    """Today's date in California: YouTube starts each key's daily quota again at midnight Pacific time.
    Daylight saving time there runs from the second Sunday of March to the first Sunday of November."""
    t = time.time() if now is None else float(now)
    year = time.gmtime(t).tm_year
    summer = _nth_sunday(year, 3, 2) + 10 * 3600 <= t < _nth_sunday(year, 11, 1) + 9 * 3600
    return time.strftime("%Y-%m-%d", time.gmtime(t - (7 if summer else 8) * 3600))


# ---- live chat messages -------------------------------------------------------------------------
def _amount(micros):
    """YouTube gives money in millionths: 5000000 is 5.00."""
    try:
        return round(float(str(micros)) / 1_000_000, 2)
    except (TypeError, ValueError):
        return 0.0


def _dict(value):
    return value if isinstance(value, dict) else {}


def _whole(value, default=1):
    try:
        return max(1, int(str(value)))
    except (TypeError, ValueError):
        return default


def read_item(item):
    """One YouTube live chat item -> a dict for PostHawk, or None to leave it out:
        {"id", "when", "kind", "user", "text", "amount", "currency", "count", "owner", "paid_with"}
    kind is a PostHawk kind (chat, donation, sub, gift_sub), or "ended" when the chat has ended.
    Left out: deleted-message and ban notices, members-only mode notices, polls, and the
    "received a gifted membership" notes (the gift itself is thanked once, as gifted memberships)."""
    if not isinstance(item, dict):
        return None
    snippet, author = _dict(item.get("snippet")), _dict(item.get("authorDetails"))
    kind = snippet.get("type", "")
    msg = {"id": str(item.get("id", "")), "when": seconds_from(snippet.get("publishedAt")),
           "kind": "", "user": str(author.get("displayName") or "").strip(), "text": "", "amount": 0.0,
           "currency": "", "count": 1, "owner": bool(author.get("isChatOwner")), "paid_with": ""}
    if kind == "textMessageEvent":
        details = _dict(snippet.get("textMessageDetails"))
        msg.update(kind="chat", text=str(details.get("messageText") or snippet.get("displayMessage") or ""))
        if not msg["text"].strip():
            return None
    elif kind == "superChatEvent":
        d = _dict(snippet.get("superChatDetails"))
        msg.update(kind="donation", amount=_amount(d.get("amountMicros")), currency=str(d.get("currency") or ""),
                   text=str(d.get("userComment") or ""), paid_with="super_chat")
    elif kind == "superStickerEvent":
        d = _dict(snippet.get("superStickerDetails"))
        alt = str(_dict(d.get("superStickerMetadata")).get("altText") or "").strip()
        msg.update(kind="donation", amount=_amount(d.get("amountMicros")), currency=str(d.get("currency") or ""),
                   text=f"(sent a Super Sticker: {alt})" if alt else "(sent a Super Sticker)",
                   paid_with="super_sticker")
    elif kind == "giftEvent":
        shown = str(snippet.get("displayMessage") or "").strip()
        msg.update(kind="donation", text=f"(sent a gift: {shown})" if shown else "(sent a gift)", paid_with="gift")
    elif kind == "newSponsorEvent":
        msg.update(kind="sub")
    elif kind == "memberMilestoneChatEvent":
        d = _dict(snippet.get("memberMilestoneChatDetails"))
        msg.update(kind="sub", count=_whole(d.get("memberMonth")), text=str(d.get("userComment") or ""))
    elif kind == "membershipGiftingEvent":
        d = _dict(snippet.get("membershipGiftingDetails"))
        msg.update(kind="gift_sub", count=_whole(d.get("giftMembershipsCount")))
    elif kind == "chatEndedEvent":
        msg.update(kind="ended")
    else:
        return None
    return msg
