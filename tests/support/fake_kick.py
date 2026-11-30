"""A pretend Kick on this computer, for testing the Kick chat plugin. Three parts, like the real thing:
- kick.com's channel lookup: GET /api/v2/channels/<name> answers {"id", "slug", "chatroom": {"id"}...};
- web.kick.com's "which chat connection now": POST /api/v1/realtime/connection answers the current chat
  key, {"data": {"connections": [{"provider": "pusher", "credentials": {"app_key", "cluster"}}]}};
- Kick's chat service: the Pusher protocol over a WebSocket (pusher.com/docs/pusher_protocol, checked
  2026-11-14). Like the real one since October 2026, it turns an old chat key away with code 4001,
  "App key ... not in this cluster".
The addresses, keys and event shapes come from community tools (see plugins/kick_chat/kick_api.py), not
official Kick documentation. It is strict: anything a read-only visitor should not send is written in
`problems`, so a mistake shows up in the tests. Plain HTTP and WebSocket, without encryption."""
import json
import queue
import socket
import struct
import threading

from support.wsserver import WSServer

CLOSE = object()
KEY = "34bf7a0ff419a2a775b9"
QUERY = "?protocol=7&client=js&version=8.4.0&flash=false"


def chat_event(name, text, msg_id, badges=(), slug=None, room=668):
    data = {"id": msg_id, "chatroom_id": room, "content": text, "type": "message",
            "created_at": "2026-11-14T20:00:00+00:00",
            "sender": {"id": 99, "username": name, "slug": slug or name.lower(),
                       "identity": {"color": "#FF9D00", "badges": [{"type": b, "text": b.title()} for b in badges]}}}
    return "App\\Events\\ChatMessageEvent", data


def sub_event(name, months, room=668):
    return "App\\Events\\SubscriptionEvent", {"chatroom_id": room, "username": name, "months": months}


def gift_event(gifter, recipients, room=668):
    return "App\\Events\\GiftedSubscriptionsEvent", {"chatroom_id": room, "gifted_usernames": list(recipients),
                                                     "gifter_username": gifter}


def host_event(name, viewers, message="", room=668):
    return "App\\Events\\StreamHostEvent", {"chatroom_id": room, "optional_message": message,
                                            "number_viewers": viewers, "host_username": name}


class FakeKick:
    def __init__(self, channel="hawkstream", room=668, lookup="answer"):
        """lookup: "answer", "block" (turned away with a 403 web page, as a site guard does) or "missing" (404)."""
        self.channel, self.room, self.lookup = channel, room, lookup
        self.app_key, self.cluster = KEY, "us2"     # what web.kick.com says, and what the chat service takes
        self.refuse_all = ""                        # a reason to turn every chat connection away (code 4001)
        self.lookups = []           # the path of every kick.com request
        self.asks = []              # every request to web.kick.com (its JSON)
        self.keys_used = []         # the chat key of every chat connection
        self.got = []               # every message a client sent the chat service (as dicts)
        self.problems = []
        self.logins = 0
        self.activity_timeout = 120
        self.answer_pings = True
        self.outbox = queue.Queue()
        self.connected = threading.Event()      # subscribed to the right chatroom
        self.gone = threading.Event()
        self.chat = WSServer(self._client)
        self.ws_port = self.chat.port
        self._web = socket.socket()
        self._web.bind(("127.0.0.1", 0))
        self._web.listen(8)
        self.web_port = self._web.getsockname()[1]
        threading.Thread(target=self._serve_web, daemon=True).start()

    def dial(self, host, port, timeout):
        """For Funnel._dial: the pretend Kick stands in for all of the plugin's addresses."""
        target = {"ws-us2.pusher.com": self.ws_port, "kick.com": self.web_port, "web.kick.com": self.web_port}.get(host)
        if target is None or port != 443:
            raise OSError(f"the pretend Kick has no {host}:{port}")
        return socket.create_connection(("127.0.0.1", target), timeout)

    # ---- what a test sends --------------------------------------------------------------------------
    def send(self, event, data, channel=None):
        """One event, the way Pusher sends it: its data as JSON text inside the JSON message."""
        self.outbox.put(json.dumps({"event": event, "data": json.dumps(data),
                                    "channel": channel or f"chatrooms.{self.room}.v2"}))

    def send_raw(self, message):
        self.outbox.put(json.dumps(message))

    def error(self, code, message):
        """A pusher:error, then the line is closed with the same code, as the protocol describes."""
        self.outbox.put(json.dumps({"event": "pusher:error", "data": {"code": code, "message": message}}))
        self.outbox.put(("close", code))

    def close_with(self, code):
        self.outbox.put(("close", code))

    def hang_up(self):
        self.outbox.put(CLOSE)

    def close(self):
        self.chat.close()
        try:
            self._web.close()
        except OSError:
            pass

    # ---- the chat service ---------------------------------------------------------------------------
    def _client(self, conn):
        self.logins += 1
        self.gone.clear()
        request = self.chat.requests[-1]
        first = request.split("\r\n")[0]
        target = first.split(" ")[1] if first.count(" ") == 2 else ""
        key = target[len("/app/"):].split("?")[0] if target.startswith("/app/") else ""
        self.keys_used.append(key)
        if not first.startswith("GET ") or not first.endswith(" HTTP/1.1") or target != f"/app/{key}{QUERY}":
            self.problems.append(f"the wrong address: {first}")
        if "\r\nhost: ws-us2.pusher.com" not in request.lower():
            self.problems.append("the wrong Host")
        try:
            refusal = self.refuse_all or ("" if key == self.app_key else
                                          f"App key {key} not in this cluster. Did you forget to specify the cluster?")
            if refusal:
                conn.send_text(json.dumps({"event": "pusher:error", "data": {"code": 4001, "message": refusal}}))
                conn.send(0x8, struct.pack(">H", 4001) + b"refused")
                return
            conn.send_text(json.dumps({"event": "pusher:connection_established", "data": json.dumps(
                {"socket_id": "123456.7890123", "activity_timeout": self.activity_timeout})}))
            while True:
                try:
                    text = conn.recv_text(timeout=0.02)
                except (socket.timeout, TimeoutError):
                    text = None
                if text is not None:
                    self._answer(conn, text)
                while True:
                    try:
                        item = self.outbox.get_nowait()
                    except queue.Empty:
                        break
                    if item is CLOSE:
                        return
                    if isinstance(item, tuple):
                        conn.send(0x8, struct.pack(">H", item[1]) + b"bye")
                        return
                    conn.send_text(item)
        except (ConnectionError, OSError):
            pass
        finally:
            self.gone.set()

    def _answer(self, conn, text):
        try:
            msg = json.loads(text)
        except ValueError:
            self.problems.append(f"not JSON: {text[:80]}")
            return
        self.got.append(msg)
        event, data = msg.get("event"), msg.get("data")
        if event == "pusher:subscribe":
            want = f"chatrooms.{self.room}.v2"
            if not isinstance(data, dict) or data.get("channel") != want:
                self.problems.append(f"subscribed with {data!r}, not to {want}")
                return
            if data.get("auth"):
                self.problems.append("a public chatroom needs no permission")
            conn.send_text(json.dumps({"event": "pusher_internal:subscription_succeeded", "data": "{}",
                                       "channel": want}))
            self.connected.set()
        elif event == "pusher:ping":
            if self.answer_pings:
                conn.send_text(json.dumps({"event": "pusher:pong", "data": "{}"}))
        elif event != "pusher:pong":
            self.problems.append(f"a read-only visitor sends nothing else: {event}")

    # ---- kick.com and web.kick.com --------------------------------------------------------------------
    def _serve_web(self):
        while True:
            try:
                conn, _ = self._web.accept()
            except OSError:
                return
            threading.Thread(target=self._talk, args=(conn,), daemon=True).start()

    def _talk(self, conn):
        buf = b""
        try:
            while True:
                while b"\r\n\r\n" not in buf:
                    chunk = conn.recv(65536)
                    if not chunk:
                        return
                    buf += chunk
                head, _, buf = buf.partition(b"\r\n\r\n")
                lines = head.decode("ascii").split("\r\n")
                method, path, _version = lines[0].split(" ")
                headers = {k.strip().lower(): v.strip() for k, _, v in (h.partition(":") for h in lines[1:])}
                length = int(headers.get("content-length") or 0)
                while len(buf) < length:
                    chunk = conn.recv(65536)
                    if not chunk:
                        return
                    buf += chunk
                body, buf = buf[:length], buf[length:]
                host = headers.get("host")
                if host == "kick.com" and method == "GET":
                    self.lookups.append(path)
                    status, kind, answer = self._lookup_answer(path)
                elif host == "web.kick.com" and method == "POST":
                    status, kind, answer = self._realtime_answer(path, headers, body)
                else:
                    self.problems.append(f"an odd request: {lines[0]} for {host}")
                    status, kind, answer = "404 Not Found", "application/json", b"{}"
                conn.sendall(f"HTTP/1.1 {status}\r\nContent-Type: {kind}\r\nContent-Length: {len(answer)}\r\n\r\n"
                             .encode("ascii") + answer)
        except (OSError, ValueError):
            return
        finally:
            conn.close()

    def _lookup_answer(self, path):
        if self.lookup == "block":
            return "403 Forbidden", "text/html; charset=UTF-8", b"<!DOCTYPE html><title>Just a moment...</title>"
        prefix = "/api/v2/channels/"
        name = path[len(prefix):] if path.startswith(prefix) else ""
        if self.lookup == "missing" or name != self.channel:
            return "404 Not Found", "application/json", b'{"message":"Not Found"}'
        answer = {"id": 4321, "user_id": 8765, "slug": self.channel, "is_banned": False,
                  "chatroom": {"id": self.room, "chatable_type": "App\\Models\\Channel", "channel_id": 4321}}
        return "200 OK", "application/json", json.dumps(answer).encode("utf-8")

    def _realtime_answer(self, path, headers, body):
        try:
            asked = json.loads(body.decode("utf-8"))
        except ValueError:
            asked = None
        self.asks.append(asked)
        providers = (asked or {}).get("capabilities", {}).get("accepted_providers") if isinstance(asked, dict) else None
        if path != "/api/v1/realtime/connection" or headers.get("content-type") != "application/json":
            self.problems.append(f"an odd chat-key request: {path} {headers.get('content-type')}")
        if providers != [{"provider": "pusher"}] or not (asked.get("client") or {}).get("id"):
            self.problems.append(f"the chat-key request asked for something else: {asked!r}")
        answer = {"data": {"connections": [{"provider": "pusher",
                                            "credentials": {"app_key": self.app_key, "cluster": self.cluster}}]}}
        return "200 OK", "application/json", json.dumps(answer).encode("utf-8")
