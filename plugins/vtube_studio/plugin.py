"""VTube Studio avatar: moves your avatar in VTube Studio while the show runs.

VTube Studio draws the avatar; this plugin only tells it how to move, through
VTube Studio's own public API on this computer (no internet):
  - the mouth moves while a sentence is being said;
  - while idle: blinking, glancing around, a gentle head sway (can be switched off);
  - a chosen expression (for example Happy) while a donation, sub, gifted sub or raid is read;
  - tidying up: PostHawk's own expression is switched off again if the connection dropped while it was on,
    and, with "One expression at a time" on, an expression coming on (from PostHawk, a VTube Studio
    hotkey or VTube Studio's own Twitch triggers) switches off the others, so arm poses and the like
    cannot pile up.

The first time, VTube Studio shows a popup asking whether to allow "PostHawk".
Click Allow. The permission is remembered (in data/secrets.json), so it does not ask again.
"""
import random
import time

from posthawk.plugins import Extra

from vtube_studio_api import USER_DENIED, VTSClient, VTSError
from vtube_studio_motion import Blinker, Glancer, Mouth, Sway

PRIORITY_KINDS = ("donation", "sub", "gift_sub", "raid")
PROBLEMS = (VTSError, OSError, ValueError)          # connection problems never count as plugin crashes


class Plugin(Extra):
    tick_seconds = 1 / 30                           # move the avatar 30 times a second
    retry_seconds = 5.0                             # how often to look for VTube Studio again
    model_check_seconds = 10.0                      # how often to check whether another model was loaded
    expression_check_seconds = 1.0                  # how often "One expression at a time" looks

    def start(self):
        s = self.settings
        self.port = int(s.get("port", 8001))
        self.idle = bool(s.get("idle_movement", True))
        self.smile = float(s.get("smile", 0.5))
        self.eye_openness = float(s.get("eye_openness", 1.0))
        self.wanted = str(s.get("priority_expression", "")).strip()
        self.expression_seconds = float(s.get("expression_seconds", 6))
        self.one_at_a_time = bool(s.get("one_at_a_time", False))
        self.seen_on = set()                        # expressions that were on at the last look
        self.next_expression_check = 0.0
        rnd = random.Random()
        self.blinker, self.glancer, self.sway = Blinker(rnd), Glancer(rnd), Sway(rnd)
        self.mouth = Mouth(speed=s.get("talk_speed", 14), strength=s.get("mouth_strength", 0.9))
        self.vts = None
        self.model_id = None
        self.expression_file = None                 # the file of the wanted expression, once found
        self.expression_off_at = None
        self.brows_until = 0.0
        self.next_try = 0.0
        self.next_model_check = 0.0
        self.denied = False
        self.warned_missing = False
        self.last = time.monotonic()
        self.status("looking for VTube Studio...")

    def stop(self):
        vts, self.vts = self.vts, None
        if vts is None:
            return
        try:
            if self.expression_off_at is not None and self.expression_file:
                vts.set_expression(self.expression_file, False)
            vts.inject({"MouthOpen": 0.0}, face_found=False)
        except PROBLEMS:
            pass
        vts.close()

    # ---- finding and logging in to VTube Studio ---------------------------------------
    def _asking(self):
        self.status("VTube Studio is asking whether to allow PostHawk: click Allow in VTube Studio.")
        self.log("Waiting for you to click Allow in VTube Studio (only needed the first time).")

    def _connect(self):
        self.next_try = time.monotonic() + self.retry_seconds
        vts = VTSClient(self.port)
        try:
            vts.connect()
            vts.request("APIStateRequest")
            token = vts.authenticate(self.recall("token"), ask=self._asking, should_stop=lambda: self.stopping)
            if token is None:                       # switched off while waiting for the click
                vts.close()
                return
            self.remember("token", token)
            self.vts = vts
            self.log("Connected to VTube Studio.", "good")
            self._check_model(force=True)
        except VTSError as e:
            vts.close()
            self.vts = None
            if e.error_id == USER_DENIED:
                self.denied = True
                self.status("You clicked Deny in VTube Studio. Switch this plugin off and on again to be asked again.")
                self.log("VTube Studio refused PostHawk (Deny was clicked).", "warn")
            else:
                self.status(f"VTube Studio problem: {e}. Trying again every {self.retry_seconds:g} seconds.")
        except (OSError, ValueError):
            vts.close()
            self.vts = None
            self.status(f"VTube Studio not found on port {self.port}. Is it running, with 'Allow Plugin API "
                        f"access' on? Trying again every {self.retry_seconds:g} seconds.")

    def _lost(self, problem):
        if self.vts is not None:
            self.vts.close()
            self.vts = None
            self.log(f"Lost the connection to VTube Studio ({problem}). Trying again.", "warn")
        self.model_id = None
        self.expression_off_at = None
        self.next_try = time.monotonic() + self.retry_seconds
        self.status(f"Lost VTube Studio. Trying again every {self.retry_seconds:g} seconds.")

    def _check_model(self, force=False):
        """Which model is loaded, and its expressions (again whenever another model is loaded)."""
        self.next_model_check = time.monotonic() + self.model_check_seconds
        model = self.vts.current_model()
        if not model.get("modelLoaded"):
            if force or self.model_id is not None:
                self.status("Connected, but no model is loaded in VTube Studio.")
            self.model_id = None
            self.expression_file = None
            return
        if not force and model.get("modelID") == self.model_id:
            return
        self.model_id = model.get("modelID")
        name = model.get("modelName") or "your model"
        states = self.vts.expression_states()
        expressions = [(n, f) for n, f, _ in states]
        names = ", ".join(n for n, _ in expressions) or "none"
        self.log(f"VTube Studio model: {name}. Its expressions: {names}.")
        self.expression_file = self._find_expression(expressions)
        self._tidy(states)
        self.status(f"connected: moving {name}")

    def _switch_off(self, states, files):
        for _, file, _ in states:
            if file in files:
                self.vts.set_expression(file, False)
        return [n for n, f, _ in states if f in files]

    def _tidy(self, states):
        """After connecting (or another model): PostHawk's own expression is switched off if it was left on
        (the connection dropped while it was shown); with "One expression at a time", if several are on,
        all of them are (a clean start)."""
        on = {f for _, f, active in states if active}
        off = set()
        if self.expression_file in on and self.expression_off_at is None:
            off.add(self.expression_file)
        if self.one_at_a_time and len(on) > 1:
            off |= on
        if off:
            names = self._switch_off(states, off)
            self.log(f"Switched off expressions left on in VTube Studio: {', '.join(names)}.")
        self.seen_on = on - off

    def _one_at_a_time(self, states, keep=None):
        """If more than one expression is on, keep the one that came on last (or `keep`) and switch off the rest."""
        on = [f for _, f, active in states if active]
        if len(on) > 1:
            if keep not in on:
                new = [f for f in on if f not in self.seen_on]
                keep = new[-1] if new else on[-1]
            names = self._switch_off(states, set(on) - {keep})
            kept = next(n for n, f, _ in states if f == keep)
            self.log(f"One expression at a time: {kept} came on, so {', '.join(names)} "
                     f"{'was' if len(names) == 1 else 'were'} switched off.")
            on = [keep]
        self.seen_on = set(on)

    def _find_expression(self, expressions):
        if not self.wanted:
            return None
        want = self.wanted.lower()
        for name, file in expressions:
            stem = file[:-len(".exp3.json")] if file.lower().endswith(".exp3.json") else file
            if want in (name.lower(), file.lower(), stem.lower()):
                return file
        if not self.warned_missing:
            self.warned_missing = True
            names = ", ".join(n for n, _ in expressions) or "none"
            self.log(f"The expression '{self.wanted}' is not in this model, so none will be shown. "
                     f"Its expressions are: {names}.", "warn")
        return None

    # ---- every frame ---------------------------------------------------------------------
    def tick(self):
        now = time.monotonic()
        dt = min(0.2, max(0.0, now - self.last))
        self.last = now
        if self.vts is None:
            if not self.denied and now >= self.next_try:
                self._connect()
            return
        try:
            self.vts.inject(self._pose(now, dt), face_found=self.idle)
            if self.expression_off_at is not None and now >= self.expression_off_at:
                self._expression(False)
            if now >= self.next_model_check:
                self._check_model()
            if self.one_at_a_time and self.model_id is not None and now >= self.next_expression_check:
                self.next_expression_check = now + self.expression_check_seconds
                self._one_at_a_time(self.vts.expression_states())
        except PROBLEMS as e:
            self._lost(e)

    def _pose(self, now, dt):
        talking = self.mouth.value(now, dt)
        values = {"MouthOpen": talking}
        if self.idle:
            eye = self.blinker.value(now) * self.eye_openness
            gx, gy = self.glancer.value(now, dt)
            ax, ay, az = self.sway.value(now, talking)
            values.update({
                "EyeOpenLeft": eye, "EyeOpenRight": eye,
                "EyeLeftX": gx, "EyeRightX": gx, "EyeLeftY": gy, "EyeRightY": gy,
                "FaceAngleX": ax, "FaceAngleY": ay, "FaceAngleZ": az,
                "MouthSmile": self.smile,
                "Brows": 0.8 if now < self.brows_until else 0.5,     # brows up for a moment: "oh!"
            })
        return values

    def _expression(self, on):
        if not self.expression_file or self.vts is None:
            return
        try:
            self.vts.set_expression(self.expression_file, on)
            if on and self.one_at_a_time:
                self._one_at_a_time(self.vts.expression_states(), keep=self.expression_file)
        except PROBLEMS as e:
            self._lost(e)
            return
        self.expression_off_at = time.monotonic() + self.expression_seconds if on else None

    # ---- what the show is doing -------------------------------------------------------------
    def on_event(self, topic, data):
        now = time.monotonic()
        data = data if isinstance(data, dict) else {}
        if topic == "say":
            self.mouth.start(data.get("text", ""), now)
        elif topic in ("voice.said", "turn.end"):
            self.mouth.stop()
        elif topic == "turn.start":
            event = data.get("event") or {}
            if event.get("priority") and event.get("kind") in PRIORITY_KINDS:
                self.brows_until = now + 1.2
                self._expression(True)
        elif topic == "show" and data.get("state") == "off":
            self.mouth.stop()
        elif topic == "x.mouth":
            self.mouth.heard(data.get("level"), now)
