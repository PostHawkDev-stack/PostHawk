"""Kick chat: brings your Kick chat, subs, gifted subs and hosts (Kick's raids) into PostHawk.

NOT OFFICIAL. Kick's official API sends chat only as webhooks: Kick's servers call a public web address,
and a computer at home does not have one. So this plugin reads the chat the way Kick's own website does,
through the chat service Kick uses (run by a company called Pusher), like a logged-out visitor: no account,
key or login, and it never posts. Kick can change this without notice; when something stops working, the
plugin says so in plain words. kick_api.py lists what this is based on.

Three addresses, all through the funnel, port 443, encrypted:
    ws-us2.pusher.com   the chat itself, over a WebSocket.
    kick.com            once, for your channel's chatroom number (kick.com/api/v2/channels/<name>). Kick's
                        website may turn programs away there (Cloudflare). Then the plugin explains how
                        to find the number in a web browser and type it into its Settings. A number found
                        once is remembered, so kick.com is not needed again.
    web.kick.com        before connecting: which chat key Kick's own website uses now. Kick changed it in
                        October 2026 and the old one stopped working. Without this address the plugin uses the
                        key it knows: the last one Kick gave it, or the one it came with. If the chat service
                        turns PostHawk away, the plugin asks Kick once more and connects again, then stops and
                        says why.

What comes in:
    chat messages            -> chat (emotes become their names, like KEKW)
    subs                     -> sub, with the months
    gifted subs              -> gifted subs, with how many (one thank-you for the gifter)
    hosts (Kick's raids)     -> raid, with the number of viewers
Not read yet: Kicks (Kick's tips) and follows. Nothing we could check describes how they arrive here.
Left out: your own messages (unless switched on), commands starting with "!", and chat bots on the ignore list.

The chat service follows the Pusher protocol (pusher.com/docs/pusher_protocol, checked 2026-11-14): answer
pusher:ping with pusher:pong; after a quiet spell send pusher:ping and wait 30 seconds for an answer; and
pusher:error codes 4000-4099 mean "do not connect again unchanged", 4100-4199 "wait, then connect again",
4200-4299 "connect again at once".
"""
import collections
import socket
import ssl
import time
import uuid

import kick_api as kick

from posthawk.funnel import Blocked
from posthawk.plugins import ChatSource, PluginError
from posthawk.web import JsonClient, WebError
from posthawk.websocket import ConnectionClosed, WebSocket, WebSocketError

RETRY = [2, 5, 15, 30, 60]          # seconds before connecting again, after 1, 2, 3... failures in a row
LOOKUP_WAIT = 600                   # kick.com turned the lookup away: try again after 10 minutes
JOIN_WAIT = 15                      # seconds for the chat service to confirm the chatroom
QUIET_PING = 120                    # nothing heard this long: ask whether the line is still alive
PONG_WAIT = 30                      # ...and wait this long for an answer
ASK_WAIT = 600                      # asking web.kick.com failed: use the key PostHawk knows, ask again in 10 minutes
SEEN_MAX = 2000

NO_FUNNEL = ("The funnel is closed, or ws-us2.pusher.com is not approved yet. On the Internet page, under Kick, "
             "switch on Kick chat to approve ws-us2.pusher.com, and open the funnel.")
NO_FUNNEL_LOOKUP = ("The funnel is closed, or kick.com is not approved yet. On the Internet page, under Kick, switch "
                    "on Kick chat to approve kick.com (it looks up your chatroom number once), and open the funnel. "
                    "Or type the chatroom number into this plugin's Settings.")


def _plain(error):
    if isinstance(error, ConnectionClosed):
        return "it was closed from the other side"
    if isinstance(error, TimeoutError):
        return "it did not answer in time"
    if isinstance(error, ssl.SSLCertVerificationError):
        return "the secure connection could not be checked"
    if isinstance(error, socket.gaierror):
        return "the address could not be looked up"
    return type(error).__name__


def _number(value):
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return 0


def _said(code, words):
    return f"code {code}: {words}" if code and words else (f"code {code}" if code else words or "no reason given")


class Plugin(ChatSource):
    platform = "kick"
    tick_seconds = 0.1
    tls = True                      # the tests use a pretend Kick on this computer, without encryption

    # ---- switching on and off -------------------------------------------------------------------
    def start(self):
        s = self.settings
        typed = str(s.get("channel") or "").strip()
        typed_room = str(s.get("chatroom") or "").strip()
        if not typed and not typed_room:
            raise PluginError("Type your Kick channel name into this plugin's Settings first.")
        self.channel = kick.channel_from(typed) if typed else ""
        if typed and not self.channel:
            raise PluginError("The channel was not understood. Type your channel name as in your channel's link "
                              "(kick.com/yourname), or paste the link.")
        self.room = kick.chatroom_from(typed_room)
        if typed_room and not self.room:
            raise PluginError("The chatroom number was not understood: it is digits only, for example 668. Leave "
                              "it empty to have PostHawk look it up.")
        self.room = self.room or self._remembered()
        self.key = kick.key_from(self.recall("pusher_key", "")) or kick.PUSHER_KEY
        self.client_id = str(uuid.uuid4())  # a fresh made-up name for each start, as Kick's website uses
        self.fresh = False                  # the key in use was just given by Kick (web.kick.com)
        self.ask_trouble = ""               # why asking web.kick.com failed the last time
        self.ask_blocked = False            # ...because the funnel said no
        self.ask_said = ""
        self.next_ask = 0.0
        self.asked_again = False            # turned away once: Kick was asked again (until a chatroom is joined)
        self.answer_mine = bool(s.get("answer_my_messages"))
        self.skip_commands = bool(s.get("skip_commands", True))
        self.ignore = {n.strip().lstrip("@").lower() for n in str(s.get("ignore_users") or "").split(",")
                       if n.strip()}
        self.ws = None
        self.web = None
        self.fails = 0
        self.next_try = 0.0
        self.joined = False
        self.joined_by = 0.0
        self.last_heard = 0.0
        self.pinged_at = 0.0
        self.quiet_ping = QUIET_PING
        self.said = ""
        self.passed = 0
        self.seen = set()
        self.seen_order = collections.deque()
        self.status(f"Connecting to {self.where}..." if self.room
                    else f"Looking up {self.channel}'s chatroom number on kick.com...")

    @property
    def where(self):
        return f"{self.channel}'s Kick chat" if self.channel else f"Kick chatroom {self.room}"

    def _remembered(self):
        """The chatroom number found for this channel before ("" if none)."""
        name, _, number = str(self.recall("chatroom", "") or "").partition("=")
        return kick.chatroom_from(number) if self.channel and name == self.channel else ""

    def stop(self):
        self._hang_up(polite=True)

    def cancel(self):
        if self.stopping:
            self._hang_up(polite=False)     # wakes up a read that is waiting, at once
            web = getattr(self, "web", None)
            if web is not None:
                web.close(for_good=True)    # and a lookup that is waiting

    def _hang_up(self, polite):
        ws, self.ws = getattr(self, "ws", None), None
        if ws is None:
            return
        try:
            if polite:
                ws.close()                  # says goodbye properly
            else:
                ws.pipe.close()             # from another thread: just cut the line
        except OSError:
            pass

    # ---- every tenth of a second ------------------------------------------------------------------
    def tick(self):
        if self.stopping:
            return
        ws = self.ws
        if ws is None:
            if time.monotonic() >= self.next_try:
                if self.room:
                    self._connect()
                else:
                    self._look_up()
            return
        try:
            text = ws.recv(timeout=0.5)
            while text is not None and not self.stopping:
                self._read(ws, text)
                if self.ws is not ws:       # asked to connect again, or turned away
                    return
                text = ws.recv(timeout=0.05)
        except (WebSocketError, OSError) as e:
            if not self.stopping:
                self._closed(e)
            return
        self._check_line(ws)

    def _check_line(self, ws):
        now = time.monotonic()
        if self.pinged_at:
            if now - self.pinged_at > PONG_WAIT:
                self._lost("Kick's chat service stopped answering.")
        elif now - self.last_heard > self.quiet_ping:
            self.pinged_at = now
            try:
                ws.send_text(kick.ping())
            except OSError as e:
                self._lost(f"The connection to Kick's chat service was lost ({_plain(e)}).")
        elif not self.joined and now > self.joined_by:
            self.joined_by = now + 60
            self._say(f"Kick's chat service has not confirmed chatroom {self.room} yet.", "warn")

    # ---- the chatroom number -------------------------------------------------------------------------
    def _look_up(self):
        client = self.web = JsonClient(self.connect, kick.LOOKUP_HOST, tls=self.tls, timeout=15)
        try:
            answer = client.get(f"/api/v2/channels/{self.channel}")
        except Blocked:
            self.next_try = time.monotonic() + 5
            self._say(NO_FUNNEL_LOOKUP, "warn")
            return
        except WebError as e:
            if self.stopping:
                return
            if e.status == 404:
                self.next_try = time.monotonic() + LOOKUP_WAIT
                self._say(f"Kick does not know a channel called {self.channel}. Check the spelling in this plugin's "
                          "Settings: your channel name as in your channel's link (kick.com/yourname).", "bad")
            else:
                self._by_hand(f"it answered {e.status}" if e.status else "no proper answer came")
            return
        except OSError as e:
            if not self.stopping:
                self._failed(f"Could not reach kick.com ({_plain(e)}). Is the internet working?")
            return
        finally:
            client.close(for_good=True)
            self.web = None
        room = kick.chatroom_in(answer)
        if not room:
            self._by_hand("its answer had no chatroom number")
            return
        self.room = room
        self.remember("chatroom", f"{self.channel}={room}")
        self.fails, self.next_try = 0, 0.0
        self.log(f"Found {self.channel}'s chatroom number on kick.com: {room}. It is remembered for next time.", "good")
        self.status(f"Connecting to {self.where}...")

    def _by_hand(self, why):
        self.next_try = time.monotonic() + LOOKUP_WAIT
        self._say(f"kick.com did not give PostHawk the chatroom number for {self.channel} ({why}). Kick's website "
                  "often turns programs away. You can find the number yourself: open "
                  f"kick.com/api/v2/channels/{self.channel} in your web browser, press Ctrl+F, search for chatroom, "
                  "and copy the number right after \"id\":. Type it into this plugin's Settings under \"Chatroom "
                  "number\", press Save, and switch the plugin off and on. PostHawk tries again in 10 minutes.",
                  "warn")

    # ---- the chat key ----------------------------------------------------------------------------------
    def _ask_for_key(self):
        """Ask web.kick.com which chat key Kick's own website uses now, the way the website does (no login).
        If that fails, the key PostHawk knows is used. False: connecting cannot work (and the plugin said why)."""
        self.fresh = False
        if time.monotonic() < self.next_ask:
            return True
        client = self.web = JsonClient(self.connect, kick.REALTIME_HOST, tls=self.tls, timeout=15)
        try:
            answer = client.post(kick.REALTIME_PATH, kick.realtime_request(self.client_id))
        except Blocked:
            return self._ask_failed("the funnel is closed, or web.kick.com is not approved", blocked=True)
        except WebError as e:
            return not self.stopping and self._ask_failed(f"it answered {e.status}" if e.status
                                                          else "no proper answer came")
        except OSError as e:
            return not self.stopping and self._ask_failed(_plain(e))
        finally:
            client.close(for_good=True)
            self.web = None
        key, cluster = kick.pusher_credentials_in(answer)
        if not key:
            offered = ", ".join(kick.providers_in(answer)) or "nothing"
            return self._ask_failed(f"its answer had no Pusher chat key; it offered: {offered}")
        if cluster != kick.PUSHER_CLUSTER:
            self.next_try = float("inf")
            self._say(f"Kick now runs its chat on another Pusher server (cluster {cluster}), and this plugin may only "
                      f"connect to {kick.PUSHER_HOST}. It needs an update. To try again, switch the plugin off and on.",
                      "bad")
            return False
        self.fresh, self.ask_trouble, self.ask_blocked = True, "", False
        if key != self.key:
            self.key = key
            self.remember("pusher_key", key)
            self.log(f"Kick gave PostHawk its current chat key ({key}). It is remembered for next time.", "good")
        return True

    def _ask_failed(self, why, blocked=False):
        self.ask_trouble, self.ask_blocked = why, blocked
        self.next_ask = time.monotonic() + ASK_WAIT
        note = f"Could not ask web.kick.com for Kick's current chat key ({why}). Using the key PostHawk knows."
        if note != self.ask_said:
            self.ask_said = note
            self.log(note)
        return True

    # ---- connecting -------------------------------------------------------------------------------
    def _connect(self):
        if not self._ask_for_key():
            return
        try:
            conn = self.connect(kick.PUSHER_HOST, 443, tls=self.tls, timeout=10)
        except Blocked:
            self.next_try = time.monotonic() + 5
            self._say(NO_FUNNEL, "warn")
            return
        except OSError as e:
            self._failed(f"Could not reach Kick's chat service ({_plain(e)}). Is the internet working?")
            return
        try:
            ws = WebSocket(conn, kick.PUSHER_HOST, kick.pusher_path(self.key), timeout=10)
        except (WebSocketError, OSError) as e:
            try:
                conn.close()
            except OSError:
                pass
            self._failed(f"Kick's chat service did not accept the connection ({_plain(e)}).")
            return
        self.ws = ws
        self.joined, self.pinged_at = False, 0.0
        self.last_heard = time.monotonic()
        self.joined_by = self.last_heard + JOIN_WAIT
        self.status(f"Connected. Joining {self.where}...")

    def _failed(self, text):
        self.fails += 1
        wait = RETRY[min(self.fails, len(RETRY)) - 1]
        self.next_try = time.monotonic() + wait
        self._say(f"{text} Trying again in {wait} seconds.", "warn")

    def _lost(self, text):
        self._hang_up(polite=True)
        self._failed(text)

    def _closed(self, error):
        code = getattr(error, "code", 0)
        if 4000 <= code < 4100:
            self._refused(code, "")
        elif 4200 <= code < 4300:
            self._again()
        else:
            self._lost(f"The connection to Kick's chat service was lost ({_plain(error)}"
                       + (f", code {code})." if code else ")."))

    def _refused(self, code, words):
        said = _said(code, words)
        self._hang_up(polite=True)
        if not self.asked_again:            # maybe Kick changed its chat key: ask for it, and connect again once
            self.asked_again = True
            self.next_ask = 0.0
            self.fails, self.next_try = 0, 0.0
            self._say(f"Kick's chat service turned PostHawk away ({said}). Asking Kick for its current chat key and "
                      "connecting again.", "warn")
            return
        self.next_try = float("inf")        # the protocol says: do not connect again unchanged
        if self.fresh:
            self._say(f"Kick's chat service turned PostHawk away ({said}), even with the chat key Kick gave it. Kick "
                      "may have changed how its chat works, and this plugin may need an update. To try again, switch "
                      "the plugin off and on.", "bad")
        elif self.ask_blocked:
            self._say(f"Kick's chat service turned down the chat key PostHawk knows ({said}). Kick changes it now and "
                      "then. On the Internet page, under Kick, switch on Kick chat to approve web.kick.com, so "
                      "PostHawk can ask Kick for the current key, and open the funnel. Then switch the plugin off "
                      "and on.", "bad")
        else:
            self._say(f"Kick's chat service turned down the chat key PostHawk knows ({said}), and PostHawk could not "
                      f"ask Kick for the current one ({self.ask_trouble}). This plugin may need an update. To try "
                      "again, switch the plugin off and on.", "bad")

    def _again(self):
        self._hang_up(polite=True)
        self.fails, self.next_try = 0, 0.0
        self._say("Kick's chat service asked PostHawk to connect again. Connecting again.")

    # ---- what the chat service sends -----------------------------------------------------------------
    def _read(self, ws, text):
        self.last_heard, self.pinged_at = time.monotonic(), 0.0
        event, data = kick.parse(text)
        if event == "pusher:connection_established":
            given = _number(data.get("activity_timeout"))
            self.quiet_ping = min(QUIET_PING, max(10, given)) if given else QUIET_PING
            ws.send_text(kick.subscribe(self.room))
        elif event == "pusher:ping":
            ws.send_text(kick.pong())
        elif event == "pusher_internal:subscription_succeeded":
            if not self.joined:
                self.joined, self.fails, self.said, self.asked_again = True, 0, "", False
                self.log(f"Reading {self.where}.", "good")
                self._show()
        elif event == "pusher:error":
            code, words = _number(data.get("code")), str(data.get("message") or "").strip()[:200]
            if 4000 <= code < 4100:
                self._refused(code, words)
            elif 4100 <= code < 4200:
                self._lost(f"Kick's chat service is busy ({_said(code, words)}).")
            elif 4200 <= code < 4300:
                self._again()
            else:
                self.log(f"Kick's chat service says: {_said(code, words)}")
        elif event == "pusher:subscription_error":
            self._hang_up(polite=True)
            self.next_try = time.monotonic() + LOOKUP_WAIT
            self._say(f"Kick's chat service would not open chatroom {self.room} "
                      f"({str(data.get('error') or data.get('message') or 'no reason given')[:200]}). Check the chatroom "
                      "number in this plugin's Settings. Trying again in 10 minutes.", "bad")
        elif event and not event.startswith("pusher"):
            self._message(event, data)

    def _message(self, event, data):
        m = kick.read_event(event, data)
        if m is None or (m["id"] and self._seen(m["id"])):
            return
        if m["kind"] == "chat":
            mine = m["owner"] or (self.channel and m["login"].lower() == self.channel)
            if mine and not self.answer_mine:
                return
            if m["user"].lower() in self.ignore or m["login"].lower() in self.ignore:
                return
            if self.skip_commands and m["text"].lstrip().startswith("!"):
                return
        self.post(m["kind"], user=m["user"], text=m["text"], count=m["count"])
        self.passed += 1
        self._show()

    def _seen(self, message_id):
        if message_id in self.seen:
            return True
        self.seen.add(message_id)
        self.seen_order.append(message_id)
        while len(self.seen_order) > SEEN_MAX:
            self.seen.discard(self.seen_order.popleft())
        return False

    # ---- telling the streamer ------------------------------------------------------------------------
    def _show(self):
        n = self.passed
        self.status(f"Reading {self.where}: {n} message{'' if n == 1 else 's'} so far.")

    def _say(self, text, level="info"):
        """Show `text` next to the plugin, and write it to the Log page once (not on every retry)."""
        if text != self.said:
            self.said = text
            self.log(text, level)
        self.status(text)
