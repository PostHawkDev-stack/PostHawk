"""The parts of the Kick plugin that need no internet, kept apart so they are easy to test:
understanding a channel name or link, Kick's chat service messages (the Pusher protocol), and turning
Kick's events into PostHawk messages.

NONE of this is official. Kick's official API sends chat only as webhooks, which need a public web address
reaching this computer. So, like Kick's own website, this reads the chat service Kick uses (Pusher). As
community tools describe it (checked 2026-11-14: the kick-api Rust crate, a community type list, and a
browser script):
- the address is ws-us2.pusher.com (Pusher's "us2" cluster) and the channel "chatrooms.<number>.v2";
- the events are App\\Events\\ChatMessageEvent (id, content, sender.username, sender.identity.badges),
  SubscriptionEvent (username, months), GiftedSubscriptionsEvent (gifter_username, gifted_usernames) and
  StreamHostEvent (host_username, number_viewers, optional_message);
- emotes in a message look like [emote:37226:KEKW];
- the chatroom number comes from kick.com/api/v2/channels/<name> ("chatroom": {"id": ...}); in those links
  a name's _ becomes - (Hawk_Stream -> hawk-stream).
The chat key (Pusher's "app key"): Kick changed it in mid-October 2026. The old key 32cbd69e4b950bf97679 is
now turned away with "App key ... not in this cluster" (code 4001), as seen on the PostHawk PC on 2026-11-15.
Kick's own website asks for the current one before connecting: POST web.kick.com/api/v1/realtime/connection
(no login), answered with {"data": {"connections": [{"provider": "pusher", "credentials": {"app_key",
"cluster"}}]}}. Community chat tools fixed for the change (October 2026) describe that, and give
34bf7a0ff419a2a775b9 on "us2" as the new key. Kick also offers a newer chat service there (Centrifugo);
asking for Pusher only keeps the answer to Pusher.
Kick can change any of it without notice; the plugin then says so in plain words.
"""
import json
import re

PUSHER_HOST = "ws-us2.pusher.com"
PUSHER_CLUSTER = "us2"
PUSHER_KEY = "34bf7a0ff419a2a775b9"         # the key PostHawk knows; web.kick.com gives the current one
LOOKUP_HOST = "kick.com"
REALTIME_HOST = "web.kick.com"
REALTIME_PATH = "/api/v1/realtime/connection"

SLUG = re.compile(r"^[A-Za-z0-9_-]{2,30}$")
KEY = re.compile(r"^[A-Za-z0-9]{8,64}$")
EMOTE = re.compile(r"\[emote:\d+:([^\]]+)\]")


def channel_from(text):
    """A Kick channel name from what was typed: name, @name or a kick.com link. "" when not understood."""
    text = str(text or "").strip().strip('"').strip()
    text = re.sub(r"^(?:https?://)?(?:www\.)?kick\.com/", "", text, flags=re.IGNORECASE)
    if text.lower().startswith("popout/"):
        text = text[len("popout/"):]
    name = text.split("/")[0].split("?")[0].lstrip("@").strip()
    return name.lower().replace("_", "-") if SLUG.match(name) else ""


def chatroom_from(text):
    """A typed chatroom number (digits only), or ""."""
    text = str(text or "").strip()
    return text if text.isascii() and text.isdigit() and 0 < len(text) <= 12 and int(text) > 0 else ""


def chatroom_in(answer):
    """The chatroom number in kick.com's answer about a channel ("chatroom": {"id": 12345, ...}), or ""."""
    room = answer.get("chatroom") if isinstance(answer, dict) else None
    number = room.get("id") if isinstance(room, dict) else None
    return chatroom_from(number) if isinstance(number, (int, str)) and not isinstance(number, bool) else ""


def key_from(text):
    """A chat key (letters and digits only), or ""."""
    text = str(text or "").strip()
    return text if KEY.match(text) else ""


def pusher_path(key):
    return f"/app/{key}?protocol=7&client=js&version=8.4.0&flash=false"


def realtime_request(client_id):
    """What Kick's website sends web.kick.com to learn its current chat connection, asking for Pusher only."""
    return {"client": {"id": client_id, "type": "web"},
            "capabilities": {"accepted_providers": [{"provider": "pusher"}]}}


def _connections(answer):
    data = answer.get("data") if isinstance(answer, dict) else None
    if not isinstance(data, dict):
        data = answer if isinstance(answer, dict) else {}
    connections = data.get("connections")
    return [c for c in connections if isinstance(c, dict)] if isinstance(connections, list) else []


def providers_in(answer):
    """The chat services web.kick.com's answer offers, for messages ("pusher", "centrifugo"...)."""
    return [str(c.get("provider") or c.get("type") or "pusher").lower()[:30] for c in _connections(answer)]


def pusher_credentials_in(answer):
    """(key, cluster) from web.kick.com's answer, or ("", "") when it holds no usable Pusher key."""
    for conn in _connections(answer):
        provider = str(conn.get("provider") or conn.get("type") or "pusher").lower()
        creds = conn.get("credentials")
        if provider != "pusher" or not isinstance(creds, dict):
            continue
        key = key_from(creds.get("app_key") or creds.get("key"))
        cluster = str(creds.get("cluster") or PUSHER_CLUSTER).strip().lower()
        if key and cluster.replace("-", "").isalnum():
            return key, cluster
    return "", ""


def subscribe(chatroom):
    return json.dumps({"event": "pusher:subscribe", "data": {"auth": "", "channel": f"chatrooms.{chatroom}.v2"}})


def pong():
    return json.dumps({"event": "pusher:pong", "data": {}})


def ping():
    return json.dumps({"event": "pusher:ping", "data": {}})


def parse(text):
    """One Pusher message -> (event name, data as a dict). The data often arrives as a JSON string inside
    the JSON message. Nonsense gives ("", {})."""
    try:
        msg = json.loads(text)
    except ValueError:
        return "", {}
    if not isinstance(msg, dict):
        return "", {}
    data = msg.get("data")
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError:
            data = {}
    return str(msg.get("event") or ""), data if isinstance(data, dict) else {}


def _dict(value):
    return value if isinstance(value, dict) else {}


def _whole(value, default=1):
    try:
        return max(1, int(str(value)))
    except (TypeError, ValueError):
        return default


def clean_emotes(text):
    """[emote:37226:KEKW] -> KEKW, so the AI reads the emote's name, not its code."""
    return EMOTE.sub(lambda m: m.group(1), text)


def read_event(name, data):
    """A Kick event -> a dict for PostHawk, or None to leave it out:
        {"id", "kind", "user", "login", "text", "count", "owner"}   (login: the sender's name in links)"""
    short = str(name).rsplit("\\", 1)[-1]
    out = {"id": "", "kind": "", "user": "", "login": "", "text": "", "count": 1, "owner": False}
    if short == "ChatMessageEvent":
        sender = _dict(data.get("sender"))
        badges = _dict(sender.get("identity")).get("badges")
        badges = [str(b.get("type", "")) for b in badges if isinstance(b, dict)] if isinstance(badges, list) else []
        text = clean_emotes(str(data.get("content") or "")).strip()
        if not text:
            return None
        out.update(id=str(data.get("id") or ""), kind="chat", user=str(sender.get("username") or ""), text=text,
                   login=str(sender.get("slug") or ""), owner="broadcaster" in badges)
    elif short == "SubscriptionEvent":
        out.update(kind="sub", user=str(data.get("username") or ""), count=_whole(data.get("months")))
    elif short == "GiftedSubscriptionsEvent":
        gifted = data.get("gifted_usernames")
        out.update(kind="gift_sub", user=str(data.get("gifter_username") or "") or "an anonymous gifter",
                   count=len(gifted) if isinstance(gifted, list) and gifted else 1)
    elif short == "StreamHostEvent":
        out.update(kind="raid", user=str(data.get("host_username") or ""), count=_whole(data.get("number_viewers")),
                   text=str(data.get("optional_message") or ""))
    else:
        return None
    return out
