"""Talking to VTube Studio through its public API: a WebSocket on this computer.

The message format comes from VTube Studio's official API documentation
(github.com/DenchiSoft/VTubeStudio). Every request looks like
    {"apiName": "VTubeStudioPublicAPI", "apiVersion": "1.0", "requestID": ..., "messageType": ..., "data": {...}}
and every answer carries the same requestID. Problems come back as messageType
"APIError" with an errorID; 50 means the user clicked Deny.
"""
import itertools
import json
import time

from posthawk.websocket import connect_local

PLUGIN_NAME = "PostHawk"                # what VTube Studio shows in its "allow this plugin?" popup
PLUGIN_DEVELOPER = "PostHawk"
USER_DENIED = 50


class VTSError(Exception):
    def __init__(self, error_id, message):
        super().__init__(message)
        self.error_id = error_id


class VTSClient:
    def __init__(self, port, timeout=3.0):
        self.port = int(port)
        self.timeout = timeout
        self.ws = None
        self._ids = itertools.count(1)

    def connect(self):
        self.ws = connect_local(self.port, timeout=self.timeout)

    def close(self):
        if self.ws is not None:
            self.ws.close()
            self.ws = None

    def request(self, message_type, data=None, wait=None, should_stop=None):
        """Send one request and return the answer's data. wait: seconds to wait for the answer.
        should_stop(): checked while waiting; if it says stop, None is returned."""
        request_id = f"posthawk-{next(self._ids)}"
        message = {"apiName": "VTubeStudioPublicAPI", "apiVersion": "1.0", "requestID": request_id,
                   "messageType": message_type}
        if data is not None:
            message["data"] = data
        self.ws.send_text(json.dumps(message))
        deadline = time.monotonic() + (self.timeout if wait is None else wait)
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise VTSError(-1, f"VTube Studio did not answer in time ({message_type})")
            if should_stop is not None and should_stop():
                return None
            raw = self.ws.recv(timeout=min(left, 0.5))
            if raw is None:
                continue
            try:
                answer = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(answer, dict) or answer.get("requestID") != request_id:
                continue                    # something else (an event, or a late answer): not ours
            body = answer.get("data") or {}
            if answer.get("messageType") == "APIError":
                raise VTSError(body.get("errorID"), str(body.get("message", "unknown problem")))
            return body

    # ---- logging in ---------------------------------------------------------------------
    def _who(self, token=None):
        data = {"pluginName": PLUGIN_NAME, "pluginDeveloper": PLUGIN_DEVELOPER}
        if token is not None:
            data["authenticationToken"] = token
        return data

    def authenticate(self, token, ask, should_stop=None):
        """Log in with a saved token, or ask for a new one (VTube Studio then shows Allow / Deny).
        ask(): called just before the popup appears. Returns the token that worked (keep it for next time),
        or None if should_stop() said stop while waiting for the click."""
        if token:
            if self.request("AuthenticationRequest", self._who(token)).get("authenticated"):
                return token
        ask()
        body = self.request("AuthenticationTokenRequest", self._who(), wait=600, should_stop=should_stop)
        if body is None:
            return None
        token = body.get("authenticationToken")
        if not token:
            raise VTSError(-1, "VTube Studio did not hand out a permission token")
        answer = self.request("AuthenticationRequest", self._who(token))
        if not answer.get("authenticated"):
            raise VTSError(-1, "VTube Studio did not accept its own token: " + str(answer.get("reason", "")))
        return token

    # ---- the model ----------------------------------------------------------------------
    def current_model(self):
        """{"modelLoaded": bool, "modelName": ..., "modelID": ...}"""
        return self.request("CurrentModelRequest")

    def expression_states(self):
        """[(name, file, on)] for every expression of the current model (on: shown right now)."""
        body = self.request("ExpressionStateRequest", {"details": False, "expressionFile": ""})
        found = []
        for e in body.get("expressions") or []:
            if isinstance(e, dict) and e.get("file"):
                found.append((str(e.get("name") or e["file"]), str(e["file"]), bool(e.get("active"))))
        return found

    def expressions(self):
        """[(name, file)] for every expression of the current model."""
        return [(name, file) for name, file, _ in self.expression_states()]

    def set_expression(self, file, active, fade=0.5):
        self.request("ExpressionActivationRequest", {"expressionFile": file, "fadeTime": fade, "active": bool(active)})

    def inject(self, values, face_found=True):
        """Set VTube Studio's own input parameters (MouthOpen, EyeOpenLeft, FaceAngleX...) for this moment.
        They must be sent again at least once a second, or VTube Studio takes control back."""
        self.request("InjectParameterDataRequest", {
            "faceFound": bool(face_found), "mode": "set",
            "parameterValues": [{"id": key, "value": round(float(value), 4)} for key, value in values.items()]})
