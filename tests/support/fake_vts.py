"""A stand-in for VTube Studio, for the tests only.

It speaks the parts of VTube Studio's public API that PostHawk uses, as described in VTube Studio's
official documentation (github.com/DenchiSoft/VTubeStudio), and it is strict: wrong envelopes,
unknown parameter names or out-of-range values make it fail loudly."""
import json
import threading
import time

from support.wsserver import WSServer

# VTube Studio's default input parameters (from its documentation) and the ranges PostHawk must keep to.
RANGES = {
    "MouthOpen": (0, 1), "MouthSmile": (0, 1), "Brows": (0, 1),
    "EyeOpenLeft": (0, 1), "EyeOpenRight": (0, 1),
    "EyeLeftX": (-1, 1), "EyeLeftY": (-1, 1), "EyeRightX": (-1, 1), "EyeRightY": (-1, 1),
    "FaceAngleX": (-30, 30), "FaceAngleY": (-20, 20), "FaceAngleZ": (-30, 30),
}


class FakeVTS:
    def __init__(self, port=0, token_answer="allow", model_name="Test Model",
                 expressions=(("Happy", "Happy.exp3.json"), ("Sad", "Sad.exp3.json"))):
        self.token_answer = token_answer            # "allow", "deny", or "wait" (until click is set)
        self.click = threading.Event()
        self.tokens = set()
        self.requests = []                          # (messageType, data)
        self.injected = []                          # (time, {id: value}, faceFound, mode)
        self.problems = []                          # anything PostHawk did wrong
        self.model = {"modelLoaded": True, "modelName": model_name, "modelID": "model-1"}
        self.expressions = {file: [name, False] for name, file in expressions}
        self.expression_log = []                    # (file, active)
        self.server = WSServer(self._client, port=port)
        self.port = self.server.port

    def close(self):
        self.server.close()

    def count(self, kind):
        return sum(1 for k, _ in list(self.requests) if k == kind)

    def last(self, name):
        for _, values, _, _ in reversed(list(self.injected)):
            if name in values:
                return values[name]
        return None

    def values(self, name, since=0.0):
        return [v[name] for t, v, _, _ in list(self.injected) if t >= since and name in v]

    def _client(self, conn):
        authed = False
        while True:
            msg = json.loads(conn.recv_text(timeout=60))
            rid, kind, data = msg.get("requestID"), msg.get("messageType"), msg.get("data") or {}
            if msg.get("apiName") != "VTubeStudioPublicAPI" or msg.get("apiVersion") != "1.0" \
                    or not rid or len(rid) >= 64:
                self.problems.append(f"bad envelope: {msg}")
            self.requests.append((kind, data))

            def answer(message_type, body):
                conn.send_text(json.dumps({"apiName": "VTubeStudioPublicAPI", "apiVersion": "1.0",
                                           "timestamp": int(time.time() * 1000), "requestID": rid,
                                           "messageType": message_type, "data": body}))

            def error(error_id, text):
                answer("APIError", {"errorID": error_id, "message": text})

            if kind == "APIStateRequest":
                answer("APIStateResponse", {"active": True, "vTubeStudioVersion": "1.35.8",
                                            "currentSessionAuthenticated": authed})
            elif kind == "AuthenticationTokenRequest":
                if not all(3 <= len(str(data.get(k, ""))) <= 32 for k in ("pluginName", "pluginDeveloper")):
                    self.problems.append("plugin name or developer must be 3 to 32 characters")
                if self.token_answer == "deny":
                    error(50, "User has denied API access for your plugin.")
                    continue
                if self.token_answer == "wait":
                    self.click.wait(60)
                token = f"token-{len(self.tokens) + 1}"
                self.tokens.add(token)
                answer("AuthenticationTokenResponse", {"authenticationToken": token})
            elif kind == "AuthenticationRequest":
                authed = data.get("authenticationToken") in self.tokens
                answer("AuthenticationResponse", {"authenticated": authed,
                                                  "reason": "Token valid." if authed else "Token invalid."})
            elif not authed:
                error(8, "This request requires authentication.")
            elif kind == "CurrentModelRequest":
                answer("CurrentModelResponse", dict(self.model))
            elif kind == "ExpressionStateRequest":
                answer("ExpressionStateResponse", dict(self.model, expressions=[
                    {"name": n, "file": f, "active": a} for f, (n, a) in self.expressions.items()]))
            elif kind == "ExpressionActivationRequest":
                f = data.get("expressionFile")
                if f not in self.expressions or not 0 <= float(data.get("fadeTime", 0.25)) <= 2:
                    error(400, "Expression not found or bad fade time.")
                    continue
                self.expressions[f][1] = bool(data.get("active"))
                self.expression_log.append((f, bool(data.get("active"))))
                answer("ExpressionActivationResponse", {})
            elif kind == "InjectParameterDataRequest":
                values = {}
                for p in data.get("parameterValues", []):
                    pid, value = p.get("id"), float(p.get("value"))
                    low, high = RANGES.get(pid, (None, None))
                    if low is None:
                        self.problems.append(f"unknown parameter {pid}")
                    elif not low <= value <= high:
                        self.problems.append(f"{pid}={value} is outside {low}..{high}")
                    values[pid] = value
                if data.get("mode") not in ("set", "add"):
                    self.problems.append(f"bad mode {data.get('mode')}")
                self.injected.append((time.monotonic(), values, data.get("faceFound"), data.get("mode")))
                answer("InjectParameterDataResponse", {})
            else:
                error(1, f"Unknown request {kind}")
