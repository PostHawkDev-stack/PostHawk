"""Twitch chat: brings your Twitch chat, subs, gifted subs, raids and cheers (bits) into PostHawk.

It watches your channel's chat read-only, the way a logged-out visitor does: no Twitch account, key or
login, and it never posts. It connects through the funnel to one address, irc-ws.chat.twitch.tv (port 443,
encrypted), and reads Twitch's chat language (IRC with tags) over a WebSocket.

Checked in Twitch's chat documentation (dev.twitch.tv/docs/chat/irc, 2026-11-14): the address, the
capabilities (tags needs commands too), answering PING with PONG and the same text, RECONNECT, the message
tags and the kinds of USERNOTICE. Twitch recommends EventSub for new chat bots, but has not said IRC will go.
NOT in that documentation: the read-only login without an account ("justinfan" with any password). It has
worked for many years and many chat tools use it, but Twitch could change it. If it stops working, this
plugin says so in plain words, and a "log in with Twitch" option can be added.

What comes in:
    chat messages                    -> chat
    cheers (bits)                    -> cheer, with the number of bits (the cheermotes are taken out)
    subs and resubs                  -> sub, with the months
    gifted subs                      -> gifted subs, one per gift (PostHawk joins a burst into one thank-you)
    raids                            -> raid, with the number of viewers
Left out: your own messages (unless switched on), commands starting with "!", chat bots on the ignore list,
and events from another channel in a shared chat.
"""
import collections
import random
import socket
import ssl
import time

import twitch_irc as irc

from posthawk.funnel import Blocked
from posthawk.plugins import ChatSource, PluginError
from posthawk.websocket import ConnectionClosed, WebSocket, WebSocketError

HOST = "irc-ws.chat.twitch.tv"
RETRY = [2, 5, 15, 30, 60]          # seconds before connecting again, after 1, 2, 3... failures in a row
REFUSED_WAIT = 300                  # Twitch refused the read-only login: try again after 5 minutes
JOIN_WAIT = 15                      # seconds for Twitch to confirm the channel
PING_AFTER = 240                    # nothing heard this long: ask Twitch whether the line is still alive
DEAD_AFTER = 300                    # nothing heard this long: the line is dead, connect again
SEEN_MAX = 2000

NO_FUNNEL = ("The funnel is closed, or irc-ws.chat.twitch.tv is not approved yet. On the Internet page, under "
             "Twitch, switch on Twitch chat to approve irc-ws.chat.twitch.tv, and open the funnel.")


def _plain(error):
    if isinstance(error, ConnectionClosed):
        return "Twitch closed it"
    if isinstance(error, TimeoutError):
        return "it did not answer in time"
    if isinstance(error, ssl.SSLCertVerificationError):
        return "the secure connection could not be checked"
    if isinstance(error, socket.gaierror):
        return "the address could not be looked up"
    return type(error).__name__


class Plugin(ChatSource):
    platform = "twitch"
    tick_seconds = 0.1
    tls = True                      # the tests use a pretend Twitch on this computer, without encryption

    # ---- switching on and off -------------------------------------------------------------------
    def start(self):
        s = self.settings
        typed = str(s.get("channel") or "").strip()
        if not typed:
            raise PluginError("Type your Twitch channel name into this plugin's Settings first.")
        self.channel = irc.channel_from(typed)
        if not self.channel:
            raise PluginError("The channel was not understood. Type your channel name (letters, numbers and _) "
                              "or paste your twitch.tv link.")
        self.answer_mine = bool(s.get("answer_my_messages"))
        self.skip_commands = bool(s.get("skip_commands", True))
        self.ignore = {n.strip().lstrip("@").lower() for n in str(s.get("ignore_users") or "").split(",")
                       if n.strip()}
        self.ws = None
        self.fails = 0
        self.next_try = 0.0
        self.joined = False
        self.joined_by = 0.0
        self.last_heard = 0.0
        self.pinged = False
        self.said = ""
        self.passed = 0
        self.seen = set()
        self.seen_order = collections.deque()
        self.status(f"Connecting to #{self.channel}...")

    def stop(self):
        self._hang_up(polite=True)

    def cancel(self):
        if self.stopping:
            self._hang_up(polite=False)     # wakes up a read that is waiting, at once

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
                self._connect()
            return
        try:
            text = ws.recv(timeout=0.5)
            while text is not None and not self.stopping:
                self._read(ws, text)
                if self.ws is not ws:       # Twitch asked for a new connection, or refused us
                    return
                text = ws.recv(timeout=0.05)
        except (WebSocketError, OSError) as e:
            if not self.stopping:
                self._lost(f"The connection to Twitch was lost ({_plain(e)}).")
            return
        self._check_line(ws)

    def _check_line(self, ws):
        quiet = time.monotonic() - self.last_heard
        if quiet > DEAD_AFTER:
            self._lost("Twitch stopped answering.")
        elif quiet > PING_AFTER and not self.pinged:
            self.pinged = True
            try:
                ws.send_text("PING :posthawk")
            except OSError as e:
                self._lost(f"The connection to Twitch was lost ({_plain(e)}).")
        elif not self.joined and time.monotonic() > self.joined_by:
            self.joined_by = time.monotonic() + 60
            self._say(f"Twitch has not confirmed the channel #{self.channel}. Check its spelling in this plugin's "
                      "Settings.", "warn")

    # ---- connecting -------------------------------------------------------------------------------
    def _connect(self):
        try:
            conn = self.connect(HOST, 443, tls=self.tls, timeout=10)
        except Blocked:
            self.next_try = time.monotonic() + 5
            self._say(NO_FUNNEL, "warn")
            return
        except OSError as e:
            self._failed(f"Could not reach Twitch ({_plain(e)}). Is the internet working?")
            return
        try:
            ws = WebSocket(conn, HOST, "/", timeout=10)
            for line in ("CAP REQ :twitch.tv/tags twitch.tv/commands",
                         "PASS SCHMOOPIIE",                         # any text: Twitch does not check it here
                         f"NICK justinfan{random.randint(10000, 99999)}",  # a logged-out visitor's name
                         f"JOIN #{self.channel}"):
                ws.send_text(line)
        except (WebSocketError, OSError) as e:
            try:
                conn.close()
            except OSError:
                pass
            self._failed(f"Twitch did not accept the connection ({_plain(e)}).")
            return
        self.ws = ws
        self.joined, self.pinged = False, False
        self.joined_by = self.last_heard = time.monotonic()
        self.joined_by += JOIN_WAIT
        self.status(f"Connected. Joining #{self.channel}...")

    def _failed(self, text):
        self.fails += 1
        wait = RETRY[min(self.fails, len(RETRY)) - 1]
        self.next_try = time.monotonic() + wait
        self._say(f"{text} Trying again in {wait} seconds.", "warn")

    def _lost(self, text):
        self._hang_up(polite=True)
        self._failed(text)

    # ---- what Twitch sends ---------------------------------------------------------------------------
    def _read(self, ws, text):
        self.last_heard, self.pinged = time.monotonic(), False
        for raw in text.split("\n"):
            raw = raw.rstrip("\r")
            if not raw:
                continue
            msg = irc.parse(raw)
            cmd = msg.command
            if cmd == "PING":
                ws.send_text("PONG :" + (msg.params[-1] if msg.params else "tmi.twitch.tv"))
            elif cmd == "RECONNECT":
                self._hang_up(polite=True)
                self.fails, self.next_try = 0, 0.0
                self._say("Twitch asked PostHawk to connect again (server upkeep). Connecting again.")
                return
            elif cmd == "ROOMSTATE" and not self.joined:
                self.joined, self.fails = True, 0
                self.said = ""
                self.log(f"Reading #{self.channel}'s chat.", "good")
                self._show()
            elif cmd == "NOTICE":
                self._notice(msg)
                if self.ws is not ws:
                    return
            elif cmd in ("PRIVMSG", "USERNOTICE"):
                self._message(msg)

    def _notice(self, msg):
        words, kind = msg.text, msg.tags.get("msg-id", "")
        if "authentication failed" in words.lower() or "improperly formatted auth" in words.lower():
            self._hang_up(polite=True)
            self.next_try = time.monotonic() + REFUSED_WAIT
            self._say("Twitch refused the read-only login without an account. Twitch may have changed how "
                      "logged-out visitors read chat. PostHawk tries again in 5 minutes; if it keeps happening, "
                      "a \"log in with Twitch\" option is needed.", "bad")
        elif kind in ("msg_channel_suspended", "msg_banned"):
            self._hang_up(polite=True)
            self.next_try = time.monotonic() + REFUSED_WAIT
            self._say(f"Twitch says the chat of #{self.channel} cannot be read ({kind}). Trying again in 5 "
                      "minutes.", "bad")
        elif words:
            self.log(f"Twitch says: {words[:200]}")

    def _message(self, msg):
        m = irc.read_message(msg)
        if m is None or (m["id"] and self._seen(m["id"])):
            return
        if m["kind"] == "chat":
            if m["owner"] and not self.answer_mine:
                return
            if m["user"].lower() in self.ignore or msg.nick.lower() in self.ignore:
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
        self.status(f"Reading #{self.channel}'s chat: {n} message{'' if n == 1 else 's'} so far.")

    def _say(self, text, level="info"):
        """Show `text` next to the plugin, and write it to the Log page once (not on every retry)."""
        if text != self.said:
            self.said = text
            self.log(text, level)
        self.status(text)
