"""A pretend Twitch chat server on this computer, for testing the Twitch chat plugin: Twitch's chat language
(IRC with tags) over a WebSocket, as Twitch's chat documentation describes it (checked 2026-11-14).

It is strict about the order a client must follow (capabilities, PASS, NICK, JOIN) and records anything the
real Twitch would not accept in `problems`, so a mistake shows up in the tests."""
import queue
import re
import socket
import threading

from support.wsserver import WSServer

CLOSE = object()


def tags(**values):
    """'@key=value;...' with IRCv3 escaping (spaces become \\s)."""
    def esc(v):
        return str(v).replace("\\", "\\\\").replace(";", "\\:").replace(" ", "\\s")
    return "@" + ";".join(f"{k.replace('_', '-')}={esc(v)}" for k, v in values.items())


def chat(channel, name, text, msg_id, badges="", bits=None, room="1234", source_room=None):
    extra = {"bits": bits} if bits else {}
    if source_room:
        extra["source_room_id"] = source_room
    t = tags(badges=badges, color="", display_name=name, id=msg_id, room_id=room, tmi_sent_ts="1794715000000",
             user_id="99", **extra)
    login = name.lower()
    return f"{t} :{login}!{login}@{login}.tmi.twitch.tv PRIVMSG #{channel} :{text}"


def notice(channel, kind, name, msg_id, text="", room="1234", source_room=None, **params):
    values = dict(badges="", display_name=name, id=msg_id, login=name.lower(), msg_id=kind, room_id=room,
                  system_msg=f"{name} did {kind}", tmi_sent_ts="1794715000000", user_id="98")
    if source_room:
        values["source_room_id"] = source_room
    values.update({(k if k.startswith("msg_param_") else "msg_param_" + k): v for k, v in params.items()})
    line = f"{tags(**values)} :tmi.twitch.tv USERNOTICE #{channel}"
    return line + (f" :{text}" if text else "")


class FakeTwitch:
    def __init__(self, channel="hawkstream", accept_login=True, confirm_join=True):
        self.channel = channel
        self.accept_login = accept_login
        self.confirm_join = confirm_join
        self.got = []               # every line a client sent, in order
        self.problems = []
        self.logins = 0
        self.outbox = queue.Queue()
        self.connected = threading.Event()
        self.gone = threading.Event()
        self.server = WSServer(self._client)
        self.port = self.server.port

    def send(self, *lines):
        """Lines for the plugin; several in one message, the way Twitch often sends them."""
        self.outbox.put("\r\n".join(lines) + "\r\n")

    def hang_up(self):
        self.outbox.put(CLOSE)

    def close(self):
        self.server.close()

    def _client(self, conn):
        self.logins += 1
        self.gone.clear()
        steps = []
        try:
            while True:
                try:
                    text = conn.recv_text(timeout=0.02)
                except (socket.timeout, TimeoutError):
                    text = None
                for line in (text or "").split("\r\n"):
                    if line:
                        self.got.append(line)
                        self._answer(conn, line, steps)
                while True:
                    try:
                        item = self.outbox.get_nowait()
                    except queue.Empty:
                        break
                    if item is CLOSE:
                        return
                    conn.send_text(item)
        except (ConnectionError, OSError):
            pass
        finally:
            self.gone.set()

    def _answer(self, conn, line, steps):
        word = line.split(" ", 1)[0]
        steps.append(word)
        if word == "CAP":
            if "twitch.tv/tags" in line and "twitch.tv/commands" not in line:
                self.problems.append("tags asked for without commands")
            conn.send_text(f":tmi.twitch.tv CAP * ACK :{line.split(':', 1)[-1]}\r\n")
        elif word == "NICK":
            if steps[:3] != ["CAP", "PASS", "NICK"]:
                self.problems.append(f"login in the wrong order: {steps}")
            nick = line.split(" ", 1)[1]
            if not re.fullmatch(r"justinfan\d+", nick):
                self.problems.append(f"not an anonymous name: {nick}")
            if not self.accept_login:
                conn.send_text(":tmi.twitch.tv NOTICE * :Login authentication failed\r\n")
                return
            self.nick = nick
            conn.send_text(f":tmi.twitch.tv 001 {nick} :Welcome, GLHF!\r\n")
        elif word == "JOIN":
            channel = line.split("#", 1)[-1]
            if channel != channel.lower():
                self.problems.append("channel names must be lower case")
            if self.confirm_join and channel == self.channel:
                nick = getattr(self, "nick", "justinfan1")
                conn.send_text(f":{nick}!{nick}@{nick}.tmi.twitch.tv JOIN #{channel}\r\n"
                               f"@emote-only=0;followers-only=-1;r9k=0;room-id=1234;slow=0;subs-only=0 "
                               f":tmi.twitch.tv ROOMSTATE #{channel}\r\n")
                self.connected.set()
        elif word in ("PRIVMSG",):
            self.problems.append("a read-only visitor must never post")
