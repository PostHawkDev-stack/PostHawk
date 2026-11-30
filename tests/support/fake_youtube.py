"""A pretend YouTube Data API v3 on this computer, for testing the YouTube live chat plugin.

It answers like Google's documentation says the real one does (checked 2026-11-14): the same addresses,
parameters, answer shapes and error format. It is strict: a request the real API would refuse, or one
missing what the plugin must send, is refused here too, so a mistake shows up in the tests.
It talks plain HTTP/1.1 (no encryption) and keeps connections open between requests, like Google does.
"""
import json
import socket
import threading
import urllib.parse

PREFIX = "/youtube/v3/"


def google_error(code, reason, message, status="", detail=""):
    """An error answer in Google's own shape."""
    err = {"code": code, "message": message,
           "errors": [{"message": message, "domain": "youtube.api", "reason": reason}]}
    if status:
        err["status"] = status
    if detail:
        err["details"] = [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": detail,
                           "domain": "googleapis.com"}]
    return {"error": err}


def text_item(item_id, name, text, when, owner=False):
    return {"kind": "youtube#liveChatMessage", "id": item_id,
            "snippet": {"type": "textMessageEvent", "publishedAt": when, "hasDisplayContent": True,
                        "displayMessage": text, "textMessageDetails": {"messageText": text}},
            "authorDetails": {"displayName": name, "isChatOwner": owner, "isChatSponsor": False,
                              "isChatModerator": False}}


def event_item(item_id, name, kind, when, **details):
    """Any other kind of live chat message, e.g. event_item("x", "Sam", "superChatEvent", when,
    superChatDetails={...})."""
    snippet = {"type": kind, "publishedAt": when, "hasDisplayContent": True, "displayMessage": f"{name} did a thing"}
    snippet.update(details)
    return {"kind": "youtube#liveChatMessage", "id": item_id, "snippet": snippet,
            "authorDetails": {"displayName": name, "isChatOwner": False}}


class FakeYouTube:
    def __init__(self, key="test-key"):
        self.key = key
        self.videos = {}                # video id -> {"snippet": ..., "liveStreamingDetails": ...}
        self.handles = {}               # "@name" -> channel id
        self.live_on = {}               # channel id -> the video that is live there now
        self.chats = {}                 # live chat id -> list of items (the newest last)
        self.offline = set()            # live chat ids whose stream has gone offline
        self.fail = []                  # (path, status, answer, times) errors to give before answering
        self.polling_ms = 2000
        self.chunked = False            # send answers in pieces ("chunked"), as Google often does
        self.requests = []              # (endpoint, parameters) in the order they came
        self.problems = []              # requests the real YouTube would not accept either
        self.connections = 0
        self._lock = threading.Lock()
        self._sock = socket.socket()
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(8)
        self.port = self._sock.getsockname()[1]
        self._open = []
        threading.Thread(target=self._serve, daemon=True).start()

    # ---- setting the scene ------------------------------------------------------------------------
    def add_video(self, video_id, state="live", chat_id="", ended=False):
        """state: live | upcoming | none (a normal video, or with ended=True a stream that has ended)."""
        video = {"kind": "youtube#video", "id": video_id,
                 "snippet": {"title": "Test stream", "liveBroadcastContent": state}}
        if state in ("live", "upcoming"):
            details = ({"actualStartTime": "2026-11-14T18:00:00Z"} if state == "live"
                       else {"scheduledStartTime": "2026-11-14T22:00:00Z"})
            if chat_id:
                details["activeLiveChatId"] = chat_id
                self.chats.setdefault(chat_id, [])
            video["liveStreamingDetails"] = details
        elif ended:
            video["liveStreamingDetails"] = {"actualStartTime": "2026-11-14T18:00:00Z",
                                             "actualEndTime": "2026-11-14T20:00:00Z"}
        self.videos[video_id] = video

    def say(self, chat_id, *items):
        with self._lock:
            self.chats.setdefault(chat_id, []).extend(items)

    def fail_next(self, endpoint, status, answer, times=1):
        self.fail.append([endpoint, status, answer, times])

    def calls(self, endpoint):
        return [params for e, params in list(self.requests) if e == endpoint]

    def close(self):
        try:
            self._sock.close()
        except OSError:
            pass
        for conn in list(self._open):
            try:
                conn.close()
            except OSError:
                pass

    def drop_connections(self):
        """Close every open connection, as a web server does after a while."""
        for conn in list(self._open):
            try:
                conn.shutdown(socket.SHUT_RDWR)
                conn.close()
            except OSError:
                pass

    # ---- the server ---------------------------------------------------------------------------------
    def _serve(self):
        while True:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                return
            self.connections += 1
            self._open.append(conn)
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
                method, target, version = lines[0].split(" ")
                headers = {k.strip().lower(): v.strip() for k, _, v in (h.partition(":") for h in lines[1:])}
                assert method == "GET" and version == "HTTP/1.1", lines[0]
                assert headers.get("host") == "www.googleapis.com", headers
                assert headers.get("accept-encoding") == "identity", "PostHawk cannot unpack compressed answers"
                status, answer = self._answer(target)
                self._send(conn, status, answer)
        except AssertionError as e:
            self.problems.append(str(e))
        except (OSError, ValueError):
            return
        finally:
            try:
                conn.close()
            except OSError:
                pass
            if conn in self._open:
                self._open.remove(conn)

    def _send(self, conn, status, answer):
        body = json.dumps(answer).encode("utf-8")
        reason = {200: "OK", 400: "Bad Request", 403: "Forbidden", 404: "Not Found", 429: "Too Many Requests",
                  500: "Internal Server Error", 503: "Service Unavailable"}.get(status, "Error")
        head = f"HTTP/1.1 {status} {reason}\r\nContent-Type: application/json; charset=UTF-8\r\n"
        if self.chunked:
            pieces = [body[i:i + 100] for i in range(0, len(body), 100)]
            data = b"".join(b"%x\r\n" % len(p) + p + b"\r\n" for p in pieces) + b"0\r\n\r\n"
            conn.sendall((head + "Transfer-Encoding: chunked\r\n\r\n").encode("ascii") + data)
        else:
            conn.sendall((head + f"Content-Length: {len(body)}\r\n\r\n").encode("ascii") + body)

    def _answer(self, target):
        url = urllib.parse.urlsplit(target)
        params = dict(urllib.parse.parse_qsl(url.query, keep_blank_values=True))
        if not url.path.startswith(PREFIX):
            return 404, google_error(404, "notFound", "Not Found")
        endpoint = url.path[len(PREFIX):]
        with self._lock:
            self.requests.append((endpoint, params))
        if params.get("key") != self.key:
            return 400, google_error(400, "badRequest", "API key not valid. Please pass a valid API key.",
                                     "INVALID_ARGUMENT", "API_KEY_INVALID")
        for f in self.fail:
            if f[0] == endpoint and f[3] > 0:
                f[3] -= 1
                return f[1], f[2]
        handler = {"videos": self._videos, "channels": self._channels, "search": self._search,
                   "liveChat/messages": self._messages}.get(endpoint)
        if handler is None:
            return 404, google_error(404, "notFound", "Not Found")
        return handler(params)

    @staticmethod
    def _need(params, **wanted):
        for name, value in wanted.items():
            if name not in params:
                return 400, google_error(400, "required", f"Required parameter: {name}")
            if value is not None and params[name] != value:
                return 400, google_error(400, "invalidParameter", f"Unexpected {name}: {params[name]}")
        return None

    def _videos(self, params):
        refused = self._need(params, part=None, id=None)
        if refused:
            return refused
        parts = set(params["part"].split(","))
        assert "liveStreamingDetails" in parts, "the chat's id comes from liveStreamingDetails"
        items = [dict(self.videos[v]) for v in params["id"].split(",") if v in self.videos]
        return 200, {"kind": "youtube#videoListResponse", "items": items,
                     "pageInfo": {"totalResults": len(items), "resultsPerPage": len(items)}}

    def _channels(self, params):
        refused = self._need(params, part=None, forHandle=None)
        if refused:
            return refused
        handle = params["forHandle"] if params["forHandle"].startswith("@") else "@" + params["forHandle"]
        found = self.handles.get(handle)
        return 200, {"kind": "youtube#channelListResponse", "pageInfo": {"totalResults": 1 if found else 0},
                     **({"items": [{"kind": "youtube#channel", "id": found}]} if found else {})}

    def _search(self, params):
        refused = self._need(params, part=None, channelId=None, eventType="live", type="video")
        if refused:
            return refused
        video = self.live_on.get(params["channelId"])
        items = [{"kind": "youtube#searchResult", "id": {"kind": "youtube#video", "videoId": video}}] if video else []
        return 200, {"kind": "youtube#searchListResponse", "items": items}

    def _messages(self, params):
        refused = self._need(params, liveChatId=None, part=None)
        if refused:
            return refused
        parts = set(params["part"].split(","))
        assert {"snippet", "authorDetails"} <= parts, params["part"]
        chat = params["liveChatId"]
        if chat not in self.chats:
            return 404, google_error(404, "liveChatNotFound", "The live chat that you are trying to retrieve "
                                     "cannot be found.")
        with self._lock:
            items = list(self.chats[chat])
        start = int(params.get("pageToken") or 0)
        answer = {"kind": "youtube#liveChatMessageListResponse", "pollingIntervalMillis": self.polling_ms,
                  "nextPageToken": str(len(items)), "items": items[start:],
                  "pageInfo": {"totalResults": len(items) - start, "resultsPerPage": len(items) - start}}
        if chat in self.offline:
            answer["offlineAt"] = "2026-11-14T20:00:00Z"
        return 200, answer
