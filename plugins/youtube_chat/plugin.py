"""YouTube live chat: brings your YouTube live chat into PostHawk.

It reads with YouTube's official API (the YouTube Data API v3) and your own API key, through the
funnel, from one approved address: www.googleapis.com. It only reads. It never posts in your chat.

In order:
1. Find the stream's chat: from the live link (videos.list, 1 unit), or from the channel
   (search.list, 100 units, at most every 3 minutes and 20 times a day).
2. Read the chat (liveChatMessages.list, 5 units) every "Seconds between chat checks", and pass each new
   message on. Super Chats, Super Stickers and gifts are donations, new members and member milestones
   are subs, gifted memberships are gifted subs.
   - Each check asks only for messages newer than the last check (YouTube's page token), so a message is
     never read twice. But YouTube cannot say "something new" without being asked, and every check
     costs 5 units, even when the answer is "nothing new". (Its push way, streamList, needs gRPC, which
     Python's standard library cannot speak.)
   - So while nothing new comes in, each check waits a quarter longer, up to twice the normal time,
     and it is back to normal as soon as anything arrives. YouTube asking for more time is respected too.
   - While the stream is offline (YouTube gets no video), the chat is still read, once a minute: the
     stream may come back, and viewers may still write.
3. When the chat ends, go back to step 1 and wait. If the same chat comes back, reading carries on where
   it stopped, so nothing is read twice and nothing written in between is missed.

A new key may use 10,000 units a day, and when they run out the chat stops until midnight Pacific
time, so the units are counted here and shown next to the plugin. Setup: docs/ASSEMBLY_GUIDE.md,
"YouTube live chat". The key is never written to the log or shown anywhere.
"""
import collections
import json
import socket
import ssl
import time

import youtube_chat_api as api

from posthawk.funnel import Blocked
from posthawk.plugins import ChatSource, PluginError
from posthawk.web import JsonClient, WebError

HOST = "www.googleapis.com"
API = "/youtube/v3/"
COST = {"videos": 1, "channels": 1, "search": 100, "liveChat/messages": 5}   # units per request
DAILY_UNITS = 10_000            # what a new key may use each day
WARN_AT = 8_000
SEARCH_EVERY = 180              # seconds between looks for a live stream on the channel
SEARCHES_A_DAY = 20             # 20 looks use 2,000 units
CHAT_CATCH_UP = 60              # starting in the middle of a stream: chat from the last minute is answered,
PAID_CATCH_UP = 600             # and Super Chats, memberships and gifts from the last 10 minutes are thanked
SEEN_MAX = 5000
NOT_ANSWERED = 30               # a problem nobody planned for: try again after this many seconds
QUIET_STEP = 0.25               # each check in a row that brings nothing new waits a quarter longer,
QUIET_MOST = 2.0                # up to twice the normal time
OFFLINE_WAIT = 60               # while the stream is offline, its chat is read once a minute

NO_FUNNEL = ("The funnel is closed, or www.googleapis.com is not approved yet. On the Internet page, under "
             "YouTube, switch on YouTube live chat to approve www.googleapis.com, and open the funnel.")


def _number(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _when(iso):
    """' (on 17 Nov at 16:56)' in this computer's time, from YouTube's '2026-11-17T22:56:57Z'; '' if unreadable."""
    try:
        import datetime
        moment = datetime.datetime.strptime(str(iso)[:19], "%Y-%m-%dT%H:%M:%S").replace(
            tzinfo=datetime.timezone.utc).astimezone()
    except (ValueError, OSError, OverflowError):
        return ""
    return f" (on {moment.day} {moment.strftime('%b')} at {moment.strftime('%H:%M')})"


def _plain(error):
    if isinstance(error, TimeoutError):
        return "it did not answer in time"
    if isinstance(error, ssl.SSLCertVerificationError):
        return "the secure connection could not be checked"
    if isinstance(error, socket.gaierror):
        return "the address could not be looked up"
    return type(error).__name__


class Plugin(ChatSource):
    platform = "youtube"
    tick_seconds = 1
    tls = True                  # the tests use a pretend YouTube on this computer, without encryption

    # ---- switching on and off -------------------------------------------------------------------
    def start(self):
        s = self.settings
        self.key = str(s.get("api_key") or "").strip()
        if not self.key:
            raise PluginError("Paste your YouTube API key into this plugin's Settings first. "
                              "docs/ASSEMBLY_GUIDE.md shows how to make one (it is free).")
        link = str(s.get("stream") or "").strip()
        self.video = api.video_id_from(link) if link else ""
        if link and not self.video:
            raise PluginError("The live link was not understood. Open your stream on YouTube and copy the link "
                              "from the address bar (it looks like youtube.com/live/... or youtube.com/watch?v=...).")
        typed = str(s.get("channel") or "").strip()
        self.channel = api.channel_from(typed) if typed and not self.video else ("", "")
        if typed and not self.video and not self.channel[0]:
            raise PluginError("The channel was not understood. Type your @handle (with the @) or paste your "
                              "channel's link.")
        if not self.video and not self.channel[0]:
            raise PluginError("Paste your live link into this plugin's Settings (or fill in your channel).")
        self.every = int(min(60, max(5, _number(s.get("check_seconds"), 12))))
        self.answer_mine = bool(s.get("answer_my_messages"))
        self.slow_when_quiet = bool(s.get("slow_when_quiet", True))
        self.client = JsonClient(self.connect, HOST, 443, tls=self.tls, timeout=15)
        self.channel_id = self.channel[1] if self.channel[0] == "id" else ""
        self.found = ""             # the live video found on the channel
        self.chat_id = ""           # the live chat being read
        self.page = ""              # where the last read stopped (YouTube's page token)...
        self.page_chat = ""         # ...and which chat that was
        self.quiet = 0              # checks in a row that brought nothing new
        self.offline = False        # YouTube gets no video from the stream right now
        self.next_at = 0.0
        self.last_search = -1e9
        self.said = ""
        self.passed = 0
        self.seen = set()
        self.seen_order = collections.deque()
        self.thanked = _number(self.recall("last_thanked", "0"))   # newest donation or membership thanked
        self.counts = self._load_counts()
        self.saved_at = time.monotonic()
        self.status("Looking for your live stream...")

    def stop(self):
        if getattr(self, "counts", None) is not None:
            self._save_counts(force=True)
        client = getattr(self, "client", None)
        if client is not None:
            client.close(for_good=True)

    def cancel(self):
        client = getattr(self, "client", None)
        if self.stopping and client is not None:
            client.close(for_good=True)     # a read that is waiting for YouTube gives up at once

    # ---- every second ---------------------------------------------------------------------------
    def tick(self):
        if self.stopping or time.monotonic() < self.next_at:
            return
        self.next_at = time.monotonic() + NOT_ANSWERED
        try:
            wait = self._read() if self.chat_id else self._find()
        except Blocked:
            wait = self._say(NO_FUNNEL, 5, "warn")
        except WebError as e:
            if self.stopping:
                return
            wait = self._web_trouble(e)
        except OSError as e:
            if self.stopping:
                return
            wait = self._say(f"Could not reach YouTube ({_plain(e)}). Is the internet working? "
                             "Trying again in 15 seconds.", 15, "warn")
        self.next_at = time.monotonic() + wait
        self._save_counts()

    # ---- finding the stream -----------------------------------------------------------------------
    def _find(self):
        video = self.video or self.found
        if not video:
            return self._look_on_channel()
        data = self._call("videos", {"part": "snippet,liveStreamingDetails", "id": video})
        items = [i for i in data.get("items") or [] if isinstance(i, dict)]
        if not items:
            if self.found:
                self.found = ""
                return 5
            return self._say("That video was not found on YouTube. Check the live link in this plugin's Settings.",
                             60, "warn")
        live = items[0].get("liveStreamingDetails") or {}
        state = (items[0].get("snippet") or {}).get("liveBroadcastContent", "")
        if live.get("activeLiveChatId"):
            chat = str(live["activeLiveChatId"])
            again = chat == self.page_chat and self.page
            if not again:
                self.page, self.page_chat = "", chat
            self.chat_id, self.quiet = chat, 0
            if again:
                return self._say("Your stream's chat is back. Reading carries on where it stopped.", 0, "good")
            return self._say(f"Found your live stream. Reading its chat every {self.every} seconds.", 0, "good")
        self.found = ""
        if state == "upcoming":
            return self._say("Your stream has not started yet. Checking again in 30 seconds.", 30)
        if not live:
            return self._say("That link is a normal video, not a live stream. Paste your live stream's link "
                             "into Settings.", 60, "warn")
        if live.get("actualEndTime") and self.video:
            return self._say(f"That link is for a stream that already ended{_when(live['actualEndTime'])}. Each "
                             "YouTube stream gets a new link: paste today's link into this plugin's Settings (or "
                             "empty the link and fill in your channel, so PostHawk finds each new stream itself). "
                             "Checking the old link again every minute.", 60, "warn")
        if live.get("actualEndTime") or state == "none":
            if self.video:
                return self._say("That stream is not live. Checking again every minute (for a new stream, paste "
                                 "its link into Settings).", 60)
            return 5                        # look on the channel again
        return self._say("Live chat is off for this stream. Turn it on in YouTube Studio.", 60, "warn")

    def _look_on_channel(self):
        if not self.channel_id:
            data = self._call("channels", {"part": "id", "forHandle": self.channel[1]})
            items = [i for i in data.get("items") or [] if isinstance(i, dict) and i.get("id")]
            if not items:
                return self._say(f"YouTube has no channel with the handle {self.channel[1]}. Check the channel in "
                                 "this plugin's Settings.", 300, "warn")
            self.channel_id = str(items[0]["id"])
        wait = self.last_search + SEARCH_EVERY - time.monotonic()
        if wait > 0:
            return wait
        left = SEARCHES_A_DAY - self._today()["searches"]
        if left <= 0:
            return self._say("Stopped looking for your stream on your channel for today (each look uses 100 units). "
                             "Paste your live link into Settings instead: it uses almost nothing.", 600, "warn")
        data = self._call("search", {"part": "id", "channelId": self.channel_id, "eventType": "live",
                                     "type": "video", "maxResults": 1})
        for item in data.get("items") or []:
            video = str(((item or {}).get("id") or {}).get("videoId", "")) if isinstance(item, dict) else ""
            if api.VIDEO_ID.match(video):
                self.found = video
                return 0
        return self._say(f"Your channel is not live yet. Looking again in 3 minutes ({left - 1} looks left today; "
                         "a live link in Settings uses almost nothing).", SEARCH_EVERY)

    # ---- reading the chat ---------------------------------------------------------------------------
    def _read(self):
        fresh = not self.page
        data = self._call("liveChat/messages", {"liveChatId": self.chat_id, "part": "id,snippet,authorDetails",
                                                 "pageToken": self.page})
        self.page = str(data.get("nextPageToken") or self.page)
        self.page_chat = self.chat_id
        now = time.time()
        ended, new = False, 0
        for item in data.get("items") or []:
            msg = api.read_item(item)
            if msg is None or (msg["id"] and self._seen(msg["id"])):
                continue
            new += 1
            if msg["kind"] == "ended":
                ended = True
            elif fresh and self._too_old(msg, now):
                continue
            elif msg["kind"] == "chat" and msg["owner"] and not self.answer_mine:
                continue
            else:
                self._pass_on(msg)
        if ended:
            return self._ended()
        offline = bool(data.get("offlineAt"))
        if offline != self.offline:
            self.offline = offline
            if offline:
                self.log("Your stream went offline: YouTube gets no video from it. PostHawk keeps reading its chat "
                         "once a minute, in case it comes back.", "warn")
            else:
                self.log("Your stream is back online.", "good")
        self.quiet = 0 if new else self.quiet + 1
        wait = float(self.every)
        if self.slow_when_quiet:
            wait *= min(QUIET_MOST, 1 + QUIET_STEP * self.quiet)
        wait = max(wait, _number(data.get("pollingIntervalMillis")) / 1000, OFFLINE_WAIT if offline else 0)
        self.said = ""
        so_far = f"{self.passed} message{'' if self.passed == 1 else 's'} so far"
        if offline:
            self.status(f"Your stream is offline. Its chat is still read once a minute: {so_far}. {self._quota_text()}")
        else:
            self.status(f"Reading live chat: {so_far}, next check in {wait:.0f} s. {self._quota_text()}")
        return wait

    def _seen(self, item_id):
        if item_id in self.seen:
            return True
        self.seen.add(item_id)
        self.seen_order.append(item_id)
        while len(self.seen_order) > SEEN_MAX:
            self.seen.discard(self.seen_order.popleft())
        return False

    def _too_old(self, msg, now):
        """Starting in the middle of a stream, the first answer holds older messages too."""
        when = msg["when"]
        if when is None:
            return False
        if msg["kind"] == "chat":
            return when < now - CHAT_CATCH_UP
        return when < now - PAID_CATCH_UP or when <= self.thanked

    def _pass_on(self, msg):
        extra = {"paid_with": msg["paid_with"]} if msg["paid_with"] else {}
        self.post(msg["kind"], user=msg["user"], text=msg["text"], amount=msg["amount"],
                  currency=msg["currency"], count=msg["count"], **extra)
        self.passed += 1
        if msg["kind"] != "chat" and msg["when"]:
            self.thanked = max(self.thanked, msg["when"])
            self.remember("last_thanked", repr(self.thanked))

    def _ended(self):
        # The page token is kept: if this same chat comes back, reading carries on where it stopped.
        self.chat_id, self.found, self.offline = "", "", False
        if self.video:
            return self._say("Your stream's chat has ended. Checking the link again every minute (for a new stream, "
                             "paste its link into Settings).", 60)
        return self._say("Your stream's chat has ended. PostHawk will look for your next stream on your channel.", 30)

    # ---- talking to YouTube ---------------------------------------------------------------------------
    def _call(self, what, params):
        try:
            data = self.client.get(API + what, dict(params, key=self.key))
        except WebError as e:
            if e.status:                    # YouTube counts a refused request too
                self._spend(what)
            raise
        self._spend(what)
        return data

    def _web_trouble(self, e):
        reasons = set(e.reasons)
        if reasons & {"API_KEY_INVALID", "keyInvalid"} or "API key not valid" in str(e):
            return self._say("YouTube says the API key is not valid. Copy it again from the Google Cloud Console "
                             "into this plugin's Settings.", 300, "bad")
        if reasons & {"accessNotConfigured", "SERVICE_DISABLED"}:
            return self._say("The YouTube Data API v3 is not switched on for your key. Enable it in the Google Cloud "
                             "Console (see docs/ASSEMBLY_GUIDE.md), then wait a few minutes.", 300, "bad")
        if reasons & {"API_KEY_SERVICE_BLOCKED"}:
            return self._say("Your key is not allowed to use the YouTube Data API v3. In the Google Cloud Console, "
                             "add it to the key's API restrictions.", 300, "bad")
        if any(r.startswith("API_KEY_") and r.endswith("_BLOCKED") for r in reasons):
            return self._say("Your key's application restriction stops PostHawk. In the Google Cloud Console, set "
                             "the key's application restrictions to None.", 300, "bad")
        if reasons & {"quotaExceeded", "dailyLimitExceeded"}:
            today = self._today()
            today["units"] = max(today["units"], DAILY_UNITS)
            return self._say("Today's YouTube quota for your key is used up, so chat cannot be read until midnight "
                             "Pacific time. PostHawk tries again every hour.", 3600, "bad")
        if reasons & {"rateLimitExceeded", "userRateLimitExceeded", "RATE_LIMIT_EXCEEDED"} or e.status == 429:
            self.every = min(60, self.every + 5)
            return self._say(f"YouTube asked PostHawk to check less often. Now checking every {self.every} seconds.",
                             self.every, "warn")
        if reasons & {"liveChatEnded"}:
            return self._ended()
        if reasons & {"liveChatNotFound", "liveChatDisabled"}:
            self.chat_id, self.page, self.page_chat, self.found = "", "", "", ""
            if "liveChatDisabled" in reasons:
                return self._say("Live chat is turned off for this stream. Turn it on in YouTube Studio.", 60, "warn")
            return self._say("YouTube could not find the stream's chat any more. Looking for the stream again.", 15)
        if "forbidden" in reasons and self.chat_id:
            return self._say("YouTube does not let this key read the chat. A Private stream cannot be read: make it "
                             "Public or Unlisted.", 300, "bad")
        if e.status == 400 and self.chat_id and self.page:
            self.page = ""                  # YouTube no longer takes the old page token: start from the newest
            return self._say("YouTube did not accept where reading had stopped, so it starts again from the newest "
                             "messages.", 5, "warn")
        if e.status == 0:
            return self._say("No proper answer came from YouTube. Trying again in 15 seconds.", 15, "warn")
        if e.status >= 500:
            return self._say(f"YouTube had a problem on its side ({e.status}). Trying again in 30 seconds.", 30, "warn")
        return self._say(f"YouTube refused: {e} Trying again in a minute.", 60, "warn")

    def _say(self, text, wait, level="info"):
        """Show `text` next to the plugin, and write it to the Log page once (not on every retry)."""
        if self.key and self.key in text:   # a web page's error never holds the key, but be sure
            text = text.replace(self.key, "[your key]")
        if text != self.said:
            self.said = text
            self.log(text, level)
        self.status(text)
        return wait

    # ---- the daily quota --------------------------------------------------------------------------------
    def _today(self):
        day = api.quota_day()
        if self.counts.get("day") != day:
            self.counts = {"day": day, "units": 0, "searches": 0, "warned": False}
        return self.counts

    def _spend(self, what):
        today = self._today()
        today["units"] += COST[what]
        if what == "search":
            today["searches"] += 1
            self.last_search = time.monotonic()
        if today["units"] >= WARN_AT and not today["warned"]:
            today["warned"] = True
            self.log(f"About {today['units']:,} of today's {DAILY_UNITS:,} YouTube units are used. When they run "
                     "out, chat stops until midnight Pacific time. More seconds between chat checks make them "
                     "last longer.", "warn")

    def _quota_text(self):
        used = self._today()["units"]
        hours = max(0, DAILY_UNITS - used) / (COST["liveChat/messages"] * 3600 / self.every)
        return f"About {used:,} of {DAILY_UNITS:,} daily units used: enough for at least {hours:.1f} more hours."

    def _load_counts(self):
        day = api.quota_day()
        counts = {"day": day, "units": 0, "searches": 0, "warned": False}
        try:
            saved = json.loads(self.recall("quota", "") or "{}")
            if isinstance(saved, dict) and saved.get("day") == day:
                counts.update(units=int(saved.get("units", 0)), searches=int(saved.get("searches", 0)),
                              warned=bool(saved.get("warned")))
        except (TypeError, ValueError):
            pass
        return counts

    def _save_counts(self, force=False):
        if force or time.monotonic() - self.saved_at >= 60:
            self.saved_at = time.monotonic()
            self.remember("quota", json.dumps(self._today()))
