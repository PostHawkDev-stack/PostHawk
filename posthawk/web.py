"""Small web requests through the funnel, for plugins that use a website's official API (YouTube's, say).

    client = JsonClient(self.connect, "www.googleapis.com")
    data = client.get("/youtube/v3/videos", {"part": "snippet", "id": "abc123", "key": api_key})
    answer = client.post("/some/path", {"send": "this as JSON"})
    sound = client.post_raw("/some/sound", {"text": "hi"}, {"format": "pcm"})   # the answer's bytes as they came

- `headers` given to JsonClient go with every request (a service's own key header, say: never logged).
- Every connection goes through the funnel (`self.connect` of a plugin), so the destination must be
  listed in plugin.json and approved on the Internet page, and the funnel must be open. If not, the
  funnel's own Blocked error comes straight back, so the plugin can say what to do.
- One connection is kept open between requests, the way a browser does, and a new one is opened
  when the site has closed it.
- An answer that is not "200 OK" raises WebError, carrying the site's status number and its own
  short reason (for example "quotaExceeded"), so the plugin can explain it in plain words.
- Nothing here ever writes the request's address to a log: addresses can hold private keys.
Standard library only.
"""
import json
import urllib.parse

from .plugins import PluginError

MAX_BODY = 8 * 1024 * 1024                  # no answer from an API is bigger than this


class WebError(PluginError):
    """A website answered with an error, or no proper answer came.
    status:  its number (403...), 0 when there was no answer
    reason:  the site's own short reason, for example "quotaExceeded" ("" if none)
    reasons: every reason the answer gave (Google gives a general one and a more exact one)"""

    def __init__(self, message, status=0, reason="", reasons=()):
        super().__init__(message)
        self.status = status
        self.reason = reason
        self.reasons = list(reasons) or ([reason] if reason else [])


class JsonClient:
    def __init__(self, connect, host, port=443, tls=True, timeout=15.0, agent="PostHawk", headers=None):
        """connect(host, port, tls=..., timeout=...) opens a funnel connection (a plugin's self.connect).
        headers: extra request headers sent every time, e.g. {"xi-api-key": key}."""
        self._connect = connect
        self.headers = {str(k): str(v) for k, v in (headers or {}).items()}
        self.host, self.port, self.tls = host, int(port), bool(tls)
        self.timeout = float(timeout)
        self.agent = agent
        self.conn = None
        self.requests = 0
        self.done = False

    def get(self, path, params=None):
        """GET `path` with these query parameters and return the decoded JSON answer (a dict)."""
        query = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v is not None and v != ""})
        return self._json(*self._request("GET", path + ("?" + query if query else ""), None))

    def post(self, path, data):
        """POST `data` (a dict, sent as JSON) to `path` and return the decoded JSON answer (a dict)."""
        return self._json(*self._request("POST", path, _as_json(data)))

    def post_raw(self, path, data, params=None, accept="*/*"):
        """POST `data` (sent as JSON) to `path` with these query parameters, and return the answer's bytes as they
        came (a sound, a picture...). An answer that is not 200 raises WebError, as for post()."""
        query = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v is not None and v != ""})
        status, phrase, body = self._request("POST", path + ("?" + query if query else ""), _as_json(data), accept)
        if status != 200:
            raise self._error(status, phrase, _decoded(body))
        return body

    def _json(self, status, phrase, body):
        data = _decoded(body)
        if status != 200:
            raise self._error(status, phrase, data)
        if not isinstance(data, dict):
            raise WebError(f"{self.host} sent an answer that was not understood.", status)
        return data

    def _request(self, method, target, content, accept="application/json"):
        for attempt in (1, 2):
            if self.done:
                raise WebError("Stopped.")
            fresh = self.conn is None
            if fresh:
                self.conn = self._connect(self.host, self.port, tls=self.tls, timeout=self.timeout)
                if self.done:                   # stopped while connecting
                    self.close()
                    raise WebError("Stopped.")
            try:
                status, phrase, headers, body = self._exchange(self.conn, method, target, content, accept)
                break
            except (OSError, ValueError) as e:
                self.close()
                if fresh or attempt == 2 or self.done:      # a brand-new connection failed: a real problem
                    raise WebError(f"No proper answer came from {self.host} ({type(e).__name__}).")
                # the connection kept open since the last request had been closed by the site: use a new one
        self.requests += 1
        if headers.get("connection", "").lower() == "close":
            self.close()
        return status, phrase, body

    def close(self, for_good=False):
        """Close the connection (the next request opens a new one). for_good=True: requests are refused
        from now on, and a request waiting for an answer in another thread gives up at once."""
        if for_good:
            self.done = True
        conn, self.conn = self.conn, None
        if conn is not None:
            try:
                conn.close()
            except OSError:
                pass

    # ---- one request and its answer --------------------------------------------------------------
    def _exchange(self, conn, method, target, content=None, accept="application/json"):
        conn.settimeout(self.timeout)
        head = (f"{method} {target} HTTP/1.1\r\nHost: {self.host}\r\nUser-Agent: {self.agent}\r\n"
                f"Accept: {accept}\r\nAccept-Encoding: identity\r\nConnection: keep-alive\r\n")
        head += "".join(f"{k}: {v}\r\n" for k, v in self.headers.items())
        if content is not None:
            head += f"Content-Type: application/json\r\nContent-Length: {len(content)}\r\n"
        conn.send((head + "\r\n").encode("ascii") + (content or b""))
        line = conn.readline()
        if line is None:
            raise ConnectionError("the connection was closed")
        parts = line.split(" ", 2)
        if len(parts) < 2 or not parts[0].startswith("HTTP/") or not parts[1].isdigit():
            raise ValueError("the answer was not a web answer")
        status, phrase = int(parts[1]), (parts[2] if len(parts) > 2 else "")
        headers = {}
        while True:
            line = conn.readline()
            if line is None:
                raise ConnectionError("the connection was closed in the middle of an answer")
            if line == "":
                break
            name, _, value = line.partition(":")
            headers[name.strip().lower()] = value.strip()
        if status in (204, 304) or 100 <= status < 200:
            body = b""                          # these never have a body
        elif "chunked" in headers.get("transfer-encoding", "").lower():
            body = self._chunked(conn)
        elif "content-length" in headers:
            size = int(headers["content-length"])
            if size > MAX_BODY:
                raise ValueError("the answer was too big")
            body = conn.read(size)
            if len(body) < size:
                raise ConnectionError("the answer was cut short")
        else:
            body = conn.read(MAX_BODY)          # no length given: the answer ends when the site closes
            headers["connection"] = "close"
        return status, phrase, headers, body

    @staticmethod
    def _chunked(conn):
        body = bytearray()
        while True:
            line = conn.readline()
            if line is None:
                raise ConnectionError("the connection was closed in the middle of an answer")
            size = int(line.split(";", 1)[0].strip() or "0", 16)
            if size == 0:
                while True:                     # optional trailer lines, then an empty line
                    line = conn.readline()
                    if not line:
                        return bytes(body)
            if len(body) + size > MAX_BODY:
                raise ValueError("the answer was too big")
            data = conn.read(size)
            if len(data) < size:
                raise ConnectionError("the answer was cut short")
            body += data
            conn.readline()                     # the line break after each piece

    def _error(self, status, phrase, data):
        """Google's errors look like {"error": {"message": ..., "errors": [{"reason": ...}],
        "status": ..., "details": [{"reason": ...}]}}. Others say {"detail": {"status": ..., "message": ...}}
        or {"detail": [{"msg": ...}]} (ElevenLabs, FastAPI)."""
        err = data.get("error") if isinstance(data, dict) else None
        message, reasons = "", []
        detail = data.get("detail") if isinstance(data, dict) and err is None else None
        if isinstance(detail, dict):
            message = str(detail.get("message", ""))[:300]
            if detail.get("status"):
                reasons.append(str(detail["status"]))
        elif isinstance(detail, list):
            message = "; ".join(str(d.get("msg", "")) for d in detail if isinstance(d, dict))[:300]
        elif isinstance(detail, str):
            message = detail[:300]
        if isinstance(err, dict):
            message = str(err.get("message", ""))[:300]
            for group in ("errors", "details"):
                for item in err.get(group) or []:
                    if isinstance(item, dict) and item.get("reason"):
                        reasons.append(str(item["reason"]))
            if err.get("status"):
                reasons.append(str(err["status"]))
        return WebError(f"{self.host} answered {status} {phrase}".strip() + (f": {message}" if message else "."),
                        status, reasons[0] if reasons else "", reasons)


def _as_json(data):
    return json.dumps(data, separators=(",", ":")).encode("utf-8")


def _decoded(body):
    try:
        return json.loads(body.decode("utf-8")) if body else {}
    except ValueError:
        return {}
