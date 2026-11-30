"""The Studio page: your stream's scenes, a live preview, the editor for scenes and their layers, and the
sound mixer (SOUND, at the top of the right-hand column).

On the preview: click a layer to pick it, drag it to move it, and drag the small square at its bottom right
corner to change its size. Pictures and VTube Studio keep their shape (hold Shift to stretch them), and
edges snap to the sides and the middle of the canvas. Every change is kept at once (data/scenes.json), and
the Studio plugin shows it a moment later. The scene being edited is the scene being shown.

SOUND: each source (your microphone, the AI's voice, desktop sound, one program) is switched on or off and has
a slider with a meter above it; More shows its other settings. A slider is heard at once while it moves and
kept once it is let go (data/scenes.json, "sound"). The meters come from the Studio plugin ("ui.studio.sound").
"""
import copy
import os
import re
import time
import tkinter as tk

from . import desktop, scenes
from .widgets import Choice, Fader, Field, HawkButton, Preview, Scroller, Switch, TextBox, label

PREVIEW = (640, 360)
HANDLE = 10                     # preview pixels around the bottom right corner that grab the size
SNAP = 16                       # canvas pixels: this close to an edge or the middle of the canvas, it snaps there
KEEP_SHAPE = ("image", "vtube", "capture", "pngtuber", "kalibur")
ADD = (("image", "Picture"), ("color", "Colour"), ("text", "Text"), ("vtube", "VTube Studio"),
       ("captions", "Captions"), ("chat", "Chat"), ("capture", "Screen or window"), ("pngtuber", "PNGtuber"),
       ("kalibur", "KaliburOfKuda"))
COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
LABELS = {"name": "Name", "x": "Left edge (x)", "y": "Top edge (y)", "w": "Width", "h": "Height",
          "opacity": "Opacity (0 to 1)", "color": "Colour", "path": "Picture file", "text": "Text",
          "size": "Letter size", "outline": "Outline thickness", "bold": "Bold", "align": "Lines up",
          "sender": "Spout2 name", "crop_left": "Cut off left", "crop_top": "Cut off top",
          "crop_right": "Cut off right", "crop_bottom": "Cut off bottom", "box": "Backing colour",
          "box_opacity": "Backing opacity (0 to 1)", "highlight": "Highlight colour",
          "lines": "Most lines shown", "source": "Shows", "screen": "Screen number",
          "window": "Window (part of its title)", "cursor": "Mouse pointer", "quiet": "Quiet picture",
          "speaking": "Speaking picture", "sound": "Lights up with",
          "threshold_db": "Lights up above (dB, -90 to 0)",
          "dim": "Quiet brightness (%)", "change_ms": "Change time (milliseconds)",
          "blur": "Motion blur (% of its height)", "hop": "Hop (% of its height)",
          "port": "Other programs port",
          "look_x": "Looks left / right (-100 to 100)", "look_y": "Looks up / down (-100 to 100)",
          "badges": "Platform badges", "badge_kick": "Kick badge picture", "badge_twitch": "Twitch badge picture",
          "badge_youtube": "YouTube badge picture"}
KIND_LABELS = {("kalibur", "sound"): "Talks with", ("kalibur", "threshold_db"): "Talks above (dB, -90 to 0)"}
PICKS = {"source": [("screen", "A screen"), ("window", "A window")],
         "sound": [("voice", "AI's voice"), ("mic", "Your mic"), ("desktop", "Desktop"),
                   ("program", "Program")],
         "badges": [("off", "Off"), ("names", "Platform names"), ("pictures", "Your pictures (logos)")]}
PICTURES = ("path", "quiet", "speaking", "badge_kick", "badge_twitch", "badge_youtube")  # Choose... beside them;
BADGES = ("badge_kick", "badge_twitch", "badge_youtube")    # a new "path" or "quiet" sets the height, a badge not
NUMBERS = ("int", "float")

NOT_LIVE = ("Not live. Choose the platforms and paste their stream keys on the Plugins page, under Broadcast. Go "
            "live sends this picture to all of them at once, through the funnel.")
SOUND_IDLE = "The meters move while the show is on, with the Studio plugin switched on."
SOUND_LABELS = {"device": "Microphone (part of its name)", "gate": "Noise gate", "gate_db": "Gate opens above (dB, -90 to 0)",
                "delay_ms": "Delay (milliseconds, 0 to 1000)"}
IDLE = "The Studio is off. Switch on the Studio plugin (Plugins page) and start the show to see your stream here."
HELP = ("Click a layer on the preview to pick it. Drag it to move it; drag the small square at its corner to change "
        "its size (pictures, PNGtubers and VTube Studio keep their shape: hold Shift to stretch them). Edges snap to the sides "
        "and the middle. Change the rest under Layer settings. Every change is kept at once, and the scene you edit "
        "is the one being shown. VTube Studio's 'Cut off' sizes are in its own picture's pixels.")


class StudioPage:
    def __init__(self, window, page):
        self.win, self.app, self.t = window, window.app, window.theme
        self.selected = None                    # the id of the layer being edited
        self.picking = None                     # the layer whose screen or window is being chosen
        self.drag = None
        self.delete_armed = 0.0
        self.timer = None                       # puts "Delete scene" back if no second click comes
        self.inputs, self.swatches = {}, {}
        self.form_for = "nothing yet"
        self._build(page)
        self.refresh()

    # ---- what is being edited -----------------------------------------------------------------------
    def scene(self):
        return scenes.active(self.app.scenes)

    def layer(self):
        return next((layer for layer in self.scene()["layers"] if layer["id"] == self.selected), None)

    def _scale(self):
        return PREVIEW[0] / scenes.canvas_size(self.app.scenes)[0]

    def _keep(self, data, note=""):
        """Keep changed scenes, tell the Studio plugin, and show them."""
        self.app.save_scenes(data)
        self.refresh(form=True)
        self.note.configure(text=note)

    # ---- building the page --------------------------------------------------------------------------
    def _build(self, page):
        t = self.t
        bar = tk.Frame(page, bg=t.bg)
        bar.pack(fill="x", padx=16, pady=(12, 4))
        label(bar, t, "SCENES", "title").pack(side="left", padx=(0, 10))
        self.scene_bar = tk.Frame(bar, bg=t.bg)
        self.scene_bar.pack(side="left")
        self.scene_buttons = {}
        tools = tk.Frame(page, bg=t.bg)
        tools.pack(fill="x", padx=16, pady=(0, 8))
        label(tools, t, "This scene:", "soft").pack(side="left", padx=(0, 6))
        self.scene_name = Field(tools, t, "", width=18)
        self.scene_name.pack(side="left")
        self.scene_name.bind("<Return>", lambda e: self.rename_scene())
        for text, fn in (("Rename", self.rename_scene), ("New scene", self.new_scene), ("Copy scene", self.copy_scene)):
            HawkButton(tools, t, text, command=fn, small=True).pack(side="left", padx=(6, 0))
        self.delete_button = HawkButton(tools, t, "Delete scene", command=self.delete_scene, small=True)
        self.delete_button.pack(side="left", padx=(6, 0))
        self.note = label(tools, t, "", "soft")
        self.note.pack(side="left", padx=(12, 0))

        stream = tk.Frame(page, bg=t.bg)
        stream.pack(fill="x", padx=16, pady=(0, 8))
        label(stream, t, "STREAM", "title").pack(side="left", padx=(0, 10), anchor="n")
        self.live_button = HawkButton(stream, t, "Go live", command=self.toggle_live, style="main", small=True)
        self.live_button.pack(side="left", anchor="n")
        self.reconnects = tk.Frame(stream, bg=t.bg)    # a Reconnect button per platform, while live
        self.reconnects.pack(side="left", anchor="n")
        self.reconnect_for = ()
        self.live_words = label(stream, t, NOT_LIVE, "soft", wraplength=900)
        self.live_words.pack(side="left", padx=(12, 0), anchor="n")
        self.is_live = False

        body = tk.Frame(page, bg=t.bg)
        body.pack(fill="both", expand=True, padx=16, pady=(0, 8))
        left = tk.Frame(body, bg=t.bg)
        left.pack(side="left", fill="y", anchor="n")
        self.preview = Preview(left, t, *PREVIEW, idle=IDLE)
        self.preview.pack(anchor="nw")
        canvas = self.preview.canvas
        canvas.bind("<Button-1>", self.press)
        canvas.bind("<B1-Motion>", self.drag_to)
        canvas.bind("<ButtonRelease-1>", self.release)
        self.words = label(left, t, "", "soft", wraplength=PREVIEW[0])
        self.words.pack(anchor="w", fill="x", pady=(6, 0))
        label(left, t, HELP, "soft", wraplength=PREVIEW[0]).pack(anchor="w", fill="x", pady=(8, 0))

        scroller = Scroller(body, t)
        scroller.pack(side="left", fill="both", expand=True, padx=(16, 0))
        self.win.scrollers["studio"] = scroller
        right = scroller.body
        self._build_sound(right)
        label(right, t, "LAYERS  (the top one is drawn over the others)", "title").pack(anchor="w")
        self.layer_box = tk.Frame(right, bg=t.bg)
        self.layer_box.pack(fill="x", pady=(4, 6))
        adding = tk.Frame(right, bg=t.bg)
        adding.pack(fill="x")
        label(adding, t, "Add:", "soft").pack(side="left", padx=(0, 6), anchor="n")
        kinds = tk.Frame(adding, bg=t.bg)
        kinds.pack(side="left")
        for i, (kind, text) in enumerate(ADD):                      # four to a row
            HawkButton(kinds, t, text, command=lambda k=kind: self.add_layer(k), small=True).grid(
                row=i // 4, column=i % 4, sticky="w", padx=(0, 4), pady=(0, 3))
        HawkButton(kinds, t, "Open KaliburOfKuda", command=self.open_kalibur, small=True).grid(
            row=len(ADD) // 4, column=len(ADD) % 4, sticky="w", padx=(0, 4), pady=(0, 3))
        moving = tk.Frame(right, bg=t.bg)
        moving.pack(fill="x", pady=(6, 0))
        label(moving, t, "This layer:", "soft").pack(side="left", padx=(0, 6))
        self.layer_buttons = {}
        for key, text, fn in (("up", "Up", lambda: self.move(1)), ("down", "Down", lambda: self.move(-1)),
                              ("hide", "Hide", self.toggle), ("copy", "Copy", self.duplicate),
                              ("remove", "Remove", self.remove)):
            b = HawkButton(moving, t, text, command=fn, small=True)
            b.pack(side="left", padx=(0, 4))
            self.layer_buttons[key] = b
        label(right, t, "LAYER SETTINGS", "title").pack(anchor="w", pady=(14, 4))
        self.form = tk.Frame(right, bg=t.bg)
        self.form.pack(fill="x")
        self.form_note = None

    # ---- the sound mixer --------------------------------------------------------------------------------
    def _build_sound(self, parent):
        t = self.t
        box = tk.Frame(parent, bg=t.bg)
        box.pack(anchor="w", fill="x", pady=(0, 14))
        label(box, t, "SOUND  (what the stream hears)", "title").grid(row=0, column=0, columnspan=5, sticky="w")
        self.sound_rows = {}
        self.picking_program = False
        sound = self.sound()
        row = 1
        for sid in scenes.SOUND_IDS + ("master",):
            part = sound[sid]
            switch = more = None
            if sid != "master":
                switch = Switch(box, t, part["on"], command=lambda on, s=sid: self.sound_switch(s, on))
                switch.grid(row=row, column=0, sticky="w", padx=(0, 6), pady=(6, 0))
            label(box, t, scenes.SOUND_NAMES[sid], "bold" if sid == "master" else "normal").grid(
                row=row, column=1, sticky="w", padx=(0, 8), pady=(6, 0))
            fader = Fader(box, t, part["volume"], width=180,
                          on_move=lambda v, s=sid: self.sound_volume(s, v, keep=False),
                          on_done=lambda v, s=sid: self.sound_volume(s, v, keep=True))
            fader.grid(row=row, column=2, sticky="w", pady=(6, 0))
            value = label(box, t, f"{part['volume']}%", "soft")
            value.grid(row=row, column=3, sticky="w", padx=(6, 6), pady=(6, 0))
            if sid != "master":
                more = HawkButton(box, t, "More", command=lambda s=sid: self.sound_more(s), small=True)
                more.grid(row=row, column=4, sticky="w", pady=(6, 0))
            note = label(box, t, "", "soft", wraplength=420)
            note.grid(row=row + 1, column=1, columnspan=4, sticky="w")
            extra = tk.Frame(box, bg=t.bg)
            extra.grid(row=row + 2, column=1, columnspan=4, sticky="w")
            self.sound_rows[sid] = {"switch": switch, "fader": fader, "value": value, "more": more, "note": note,
                                    "extra": extra, "open": False, "inputs": {}, "said": None}
            row += 3
        self.sound_problem = label(box, t, SOUND_IDLE, "soft", wraplength=420)
        self.sound_problem.grid(row=row, column=0, columnspan=5, sticky="w", pady=(6, 0))

    def sound(self):
        """The mixer's settings, as kept (a copy to change)."""
        return copy.deepcopy(self.app.scenes.get("sound") or scenes.clean_sound({}))

    def sound_switch(self, sid, on):
        sound = self.sound()
        sound[sid]["on"] = bool(on)
        self.app.save_sound(sound)
        if sid == "program" and on and not sound["program"]["exe"]:      # nothing chosen yet: choose one now
            self.sound_rows[sid]["open"] = True
            self.choose_program()

    def sound_volume(self, sid, value, keep):
        self.sound_rows[sid]["value"].configure(text=f"{int(value)}%")
        sound = self.sound()
        sound[sid]["volume"] = int(value)
        self.app.save_sound(sound, keep=keep)

    def sound_more(self, sid):
        row = self.sound_rows[sid]
        row["open"] = not row["open"]
        if sid == "program":
            self.picking_program = False
        self._build_more(sid)

    def _build_more(self, sid):
        t, row = self.t, self.sound_rows[sid]
        frame = row["extra"]
        for child in frame.winfo_children():
            child.destroy()
        row["inputs"], row["more_note"] = {}, None
        row["more"].set_text("Less" if row["open"] else "More")
        if not row["open"]:
            return
        part, r = self.sound()[sid], 0

        def put(widget, column=0, span=1):
            widget.grid(row=r, column=column, columnspan=span, sticky="w", padx=(0, 8), pady=2)
        if sid == "program":
            chosen = (f"Chosen: {part['title'] or part['exe']}   ({part['exe']})" if part["exe"]
                      else "No program chosen yet.")
            put(label(frame, t, chosen, "soft"), span=2)
            put(HawkButton(frame, t, "Choose...", command=self.choose_program, small=True), column=2)
            r += 1
            if self.picking_program:
                r = self._build_program_picker(frame, r)
        keys = (["device", "gate", "gate_db"] if sid == "mic" else []) + ["delay_ms"]
        for key in keys:
            put(label(frame, t, SOUND_LABELS[key]))
            if key == "gate":
                widget = Switch(frame, t, part[key])
            else:
                widget = Field(frame, t, part[key], width=24 if key == "device" else 8)
                widget.bind("<Return>", lambda e, s=sid: self.save_more(s))
            put(widget, column=1)
            row["inputs"][key] = widget
            r += 1
        put(HawkButton(frame, t, "Save", command=lambda s=sid: self.save_more(s), style="main", small=True), column=1)
        r += 1
        row["more_note"] = label(frame, t, "", "soft", wraplength=400)
        put(row["more_note"], span=3)

    def save_more(self, sid):
        """Keep what was typed under More. A box that is not a number is left as it was."""
        row, sound = self.sound_rows[sid], self.sound()
        problems = []
        for key, widget in row["inputs"].items():
            if key == "gate":
                sound[sid][key] = widget.get()
            elif key == "device":
                sound[sid][key] = widget.value()
            else:
                try:
                    sound[sid][key] = float(widget.value())
                except ValueError:
                    problems.append(f"\"{SOUND_LABELS[key]}\" was not a number")
        self.app.save_sound(sound)
        if row.get("more_note") is not None:
            row["more_note"].configure(text="Saved." if not problems else
                                       "Saved, except: " + "; ".join(problems) + " (left as it was).")

    def choose_program(self):
        """List the open windows under the program's More, to choose whose sound to take."""
        self.picking_program = True
        self.sound_rows["program"]["open"] = True
        self._build_more("program")

    def _build_program_picker(self, frame, r):
        t = self.t
        label(frame, t, "Whose sound? Choose its window:", "bold").grid(row=r, column=0, columnspan=3, sticky="w",
                                                                        pady=(6, 1))
        r += 1
        if not desktop.available():
            label(frame, t, "Choosing a program works on Windows only.", "soft").grid(row=r, column=0, columnspan=3,
                                                                                     sticky="w")
            r += 1
        mine = os.getpid()                      # PostHawk's own window: its voice has its own slider already
        found = [w for w in desktop.windows() if w.exe and desktop.process_id(w.handle) != mine][:30]
        for w in found:
            HawkButton(frame, t, desktop.window_label(w), small=True, command=lambda w=w: self.pick_program(w)).grid(
                row=r, column=0, columnspan=3, sticky="w", pady=(0, 1))
            r += 1
        if not found:
            label(frame, t, "No open windows were found.", "soft").grid(row=r, column=0, columnspan=3, sticky="w")
            r += 1
        HawkButton(frame, t, "Cancel", command=self.cancel_program, small=True).grid(row=r, column=0, sticky="w",
                                                                                   pady=(4, 6))
        return r + 1

    def pick_program(self, window):
        sound = self.sound()
        sound["program"].update(exe=window.exe, title=window.title, on=True)
        self.picking_program = False
        self.app.save_sound(sound)
        self.sound_rows["program"]["switch"].set(True)
        self._build_more("program")

    def cancel_program(self):
        self.picking_program = False
        self._build_more("program")

    def sound_meters(self, data):
        """The mixer's meters and how each source is doing, from the Studio plugin (None: it stopped)."""
        rows = self.sound_rows
        if not data or data.get("problem"):
            for row in rows.values():
                row["fader"].show_level(None)
            words = str(data.get("problem")) if data else SOUND_IDLE
            if self.sound_problem.cget("text") != words:
                self.sound_problem.configure(text=words)
            return
        if self.sound_problem.cget("text"):
            self.sound_problem.configure(text="")
        levels, notes = data.get("levels") or {}, data.get("notes") or {}
        for sid in scenes.SOUND_IDS:
            rows[sid]["fader"].show_level(levels.get(sid))
            note = str(notes.get(sid) or "")
            if rows[sid]["said"] != note:
                rows[sid]["said"] = note
                rows[sid]["note"].configure(text=note)
        rows["master"]["fader"].show_level(data.get("master"))

    # ---- showing the scenes ---------------------------------------------------------------------------
    def refresh(self, form=False):
        scene = self.scene()
        if self.layer() is None:
            self.selected = None
        for button in self.scene_buttons.values():
            button.destroy()
        self.scene_buttons = {}
        for i, s in enumerate(self.app.scenes["scenes"]):          # eight to a row
            b = HawkButton(self.scene_bar, self.t, s["name"], small=True,
                           style="main" if s["id"] == scene["id"] else "plain",
                           command=lambda sid=s["id"]: self.show_scene(sid))
            b.grid(row=i // 8, column=i % 8, sticky="w", padx=(0, 6), pady=(0, 4))
            self.scene_buttons[s["id"]] = b
        self.scene_name.put(scene["name"])
        for child in self.layer_box.winfo_children():
            child.destroy()
        self.layer_rows = {}
        if not scene["layers"]:
            label(self.layer_box, self.t, "No layers yet: add one below.", "soft").pack(anchor="w")
        for layer in reversed(scene["layers"]):
            words = f"{layer['name']}   ({scenes.KIND_NAMES[layer['kind']]})"
            if not layer.get("visible", True):
                words += "   hidden"
            b = HawkButton(self.layer_box, self.t, words, small=True,
                           style="main" if layer["id"] == self.selected else "plain",
                           command=lambda lid=layer["id"]: self.select(lid))
            b.configure(anchor="w")
            b.pack(fill="x", pady=(0, 2))
            self.layer_rows[layer["id"]] = b
        chosen = self.layer()
        for key, b in self.layer_buttons.items():
            b.enable(chosen is not None)
        self.layer_buttons["hide"].set_text("Show" if chosen is not None and not chosen.get("visible", True) else "Hide")
        if form or self.form_for != self.selected:
            self._build_form()
        self.paint()
        self.win.show_layout()

    def paint(self):
        """The outlines (while there is no live picture) and the chosen layer's box on the preview."""
        if not self.preview.live:
            self.preview.layout(self.scene()["layers"], scenes.canvas_size(self.app.scenes))
        self._mark()

    def _mark(self):
        """The box around the chosen layer, where a drag has it so far (new pictures keep arriving meanwhile)."""
        d, layer, f = self.drag, self.layer(), self._scale()
        if d is not None and d["box"] is not None:
            x, y, w, h = d["box"]
        elif layer is not None:
            x, y, w, h = layer["x"], layer["y"], layer["w"], layer["h"]
        else:
            self.preview.select(None)
            return
        self.preview.select((x * f, y * f, (x + w) * f, (y + h) * f))

    def picture(self, png):
        """A picture from the Studio plugin (base64 PNG), or None when it stopped."""
        if png:
            self.preview.show(png)
        else:
            self.preview.live = False
            self.words.configure(text="")
        self.paint()

    def state(self, words):
        self.words.configure(text=str(words or ""))

    # ---- going live -----------------------------------------------------------------------------------
    def toggle_live(self):
        if self.is_live:
            self.app.bus.publish("studio.golive", {"on": False})
            self.live_words.configure(text="Ending the stream...")
            return
        if not self.preview.live:
            self.live_words.configure(text="Start the show first, with the Studio plugin switched on (Plugins page, "
                                           "under Broadcast). Going live sends what the preview shows.")
            return
        self.app.bus.publish("studio.golive", {"on": True})
        self.live_words.configure(text="Starting...")

    def live_state(self, data):
        """How the stream is going, from the Studio plugin."""
        self.is_live = bool(data.get("live"))
        self.live_button.set_text("End stream" if self.is_live else "Go live")
        self.live_button.restyle("danger" if self.is_live else "main")
        self.live_words.configure(text=str(data.get("words") or (NOT_LIVE if not self.is_live else "")))
        names = tuple(str(n) for n in data.get("platforms") or ()) if self.is_live else ()
        if names != self.reconnect_for:
            self.reconnect_for = names
            for child in self.reconnects.winfo_children():
                child.destroy()
            for name in names:
                HawkButton(self.reconnects, self.t, f"Reconnect {name}", small=True,
                           command=lambda n=name: self.reconnect(n)).pack(side="top", anchor="w", padx=(6, 0),
                                                                           pady=(0, 2))

    def reconnect(self, name):
        """Close one platform's line and connect it again: for a platform that shows you live but plays nothing."""
        self.app.bus.publish("studio.reconnect", {"name": name})
        self.live_words.configure(text=f"Reconnecting {name}...")

    # ---- scenes ---------------------------------------------------------------------------------------
    def show_scene(self, scene_id):
        if scene_id != self.scene()["id"]:
            self.selected = None
        self.app.show_scene(scene_id)
        self.refresh(form=True)
        self.note.configure(text="")

    def new_scene(self):
        self._add_scene(None)

    def copy_scene(self):
        self._add_scene(self.scene()["id"])

    def _add_scene(self, model):
        data, sid = scenes.add_scene(self.app.scenes, copy_of=model)
        if sid is None:
            self.note.configure(text=f"There can be at most {scenes.MOST_SCENES} scenes.")
            return
        self.selected = None
        self._keep(data, note="Copied: now showing the copy." if model else "A new scene, now shown.")

    def rename_scene(self):
        name = self.scene_name.value()
        if not name:
            self.note.configure(text="Type a name first.")
            return
        self._keep(scenes.rename_scene(self.app.scenes, self.scene()["id"], name), note="Renamed.")

    def delete_scene(self):
        if len(self.app.scenes["scenes"]) <= 1:
            self.note.configure(text="The last scene cannot be deleted.")
            return
        if time.monotonic() > self.delete_armed:            # first click: ask for a second one
            self.delete_armed = time.monotonic() + 4
            self.delete_button.set_text("Click again to delete")
            self._stop_timer()
            self.timer = self.win.root.after(4000, self._disarm)
            return
        self._disarm()
        name = self.scene()["name"]
        self.selected = None
        self._keep(scenes.remove_scene(self.app.scenes, self.scene()["id"]), note=f"\"{name}\" was deleted.")

    def _disarm(self):
        self._stop_timer()
        self.delete_armed = 0.0
        self.delete_button.set_text("Delete scene")

    def _stop_timer(self):
        timer, self.timer = self.timer, None
        if timer is not None:
            try:
                self.win.root.after_cancel(timer)
            except Exception:
                pass

    def close(self):
        """The window is closing."""
        self._stop_timer()

    # ---- layers ---------------------------------------------------------------------------------------
    def select(self, layer_id):
        self.selected = layer_id
        self.refresh()

    def add_layer(self, kind):
        data, lid = scenes.add_layer(self.app.scenes, self.scene()["id"], kind)
        if lid is None:
            self.note.configure(text=f"A scene can hold at most {scenes.MOST_LAYERS} layers.")
            return
        self.selected = lid
        self._keep(data, note={"image": "Now choose its picture file under Layer settings.",
                               "pngtuber": "Now choose its quiet and speaking pictures under Layer settings, and "
                                           "the sound it lights up with.",
                               "kalibur": "Now press Open KaliburOfKuda: she shows here over Spout2 once it is "
                                          "open (choose her avatar in KaliburOfKuda)."}.get(kind, ""))

    def move(self, step):
        if self.selected:
            self._keep(scenes.move_layer(self.app.scenes, self.scene()["id"], self.selected, step))

    def toggle(self):
        layer = self.layer()
        if layer is not None:
            self._change({"visible": not layer.get("visible", True)})

    def duplicate(self):
        if self.selected:
            data, lid = scenes.duplicate_layer(self.app.scenes, self.scene()["id"], self.selected)
            if lid is None:
                self.note.configure(text=f"A scene can hold at most {scenes.MOST_LAYERS} layers.")
                return
            self.selected = lid
            self._keep(data)

    def remove(self):
        if self.selected:
            data = scenes.remove_layer(self.app.scenes, self.scene()["id"], self.selected)
            self.selected = None
            self._keep(data)

    def _change(self, changes, note=""):
        if self.selected:
            self._keep(scenes.update_layer(self.app.scenes, self.scene()["id"], self.selected, changes), note=note)

    # ---- dragging on the preview ----------------------------------------------------------------------
    def press(self, event):
        f, layer = self._scale(), self.layer()
        if layer is not None and abs(event.x - (layer["x"] + layer["w"]) * f) <= HANDLE and \
                abs(event.y - (layer["y"] + layer["h"]) * f) <= HANDLE:
            mode = "size"
        else:
            hit = scenes.layer_at(self.scene(), event.x / f, event.y / f)
            if hit != self.selected:
                self.select(hit)
            layer, mode = self.layer(), "move"
        self.drag = None if layer is None else {"mode": mode, "x": event.x, "y": event.y, "kind": layer["kind"],
                                                "start": (layer["x"], layer["y"], layer["w"], layer["h"]), "box": None}

    def drag_to(self, event):
        d = self.drag
        if d is None:
            return
        f = self._scale()
        width, height = scenes.canvas_size(self.app.scenes)
        dx, dy = (event.x - d["x"]) / f, (event.y - d["y"]) / f
        x, y, w, h = d["start"]
        if d["mode"] == "move":
            x, y = _snap(x + dx, w, width), _snap(y + dy, h, height)
        else:
            w, h = max(8.0, w + dx), max(8.0, h + dy)
            state = getattr(event, "state", 0)
            stretch = isinstance(state, int) and state & 1               # Shift held down
            if d["kind"] in KEEP_SHAPE and not stretch:
                ratio = d["start"][2] / d["start"][3]
                if abs(dx) >= abs(dy) * ratio:
                    h = w / ratio
                else:
                    w = h * ratio
            else:
                if abs(x + w - width) < SNAP:
                    w = width - x
                if abs(y + h - height) < SNAP:
                    h = height - y
        d["box"] = (round(x), round(y), round(w), round(h))
        self._mark()

    def release(self, event):
        d, self.drag = self.drag, None
        if d is not None and d["box"] is not None and self.selected:
            x, y, w, h = d["box"]
            self._change({"x": x, "y": y, "w": w, "h": h})

    # ---- layer settings -------------------------------------------------------------------------------
    def _build_form(self):
        for child in self.form.winfo_children():
            child.destroy()
        self.inputs, self.swatches = {}, {}
        self.form_for = self.selected
        t, layer = self.t, self.layer()
        if layer is None:
            label(self.form, t, "Pick a layer: click it on the preview or in the list.", "soft").grid(row=0, column=0,
                                                                                                    sticky="w")
            self.form_note = None
            return
        if self.picking == layer["id"]:
            self._build_picker()
            return
        self.picking = None
        own = scenes.OWN[layer["kind"]]
        keys = ["name", "x", "y", "w", "h", "opacity"] + list(own)
        for row, key in enumerate(keys):
            kind = own[key][0] if key in own else {"name": "text", "opacity": "float"}.get(key, "int")
            words = KIND_LABELS.get((layer["kind"], key), LABELS.get(key, key))
            label(self.form, t, words).grid(row=row, column=0, sticky="w", padx=(0, 8), pady=2)
            value = layer[key]
            if kind == "bool":
                widget = Switch(self.form, t, value)
                widget.grid(row=row, column=1, sticky="w", pady=2)
            elif kind == "align":
                widget = Choice(self.form, t, [("left", "Left"), ("center", "Centre"), ("right", "Right")], value)
                widget.grid(row=row, column=1, columnspan=2, sticky="w", pady=2)
            elif kind == "pick":
                widget = Choice(self.form, t, PICKS[key], value)
                widget.grid(row=row, column=1, sticky="w", pady=2)
            elif key == "text":
                widget = TextBox(self.form, t, value, height=2, width=28)
                widget.grid(row=row, column=1, columnspan=2, sticky="we", pady=2)
            else:
                widget = Field(self.form, t, value, width=24 if kind == "text" else 10)
                widget.grid(row=row, column=1, sticky="w", pady=2)
                widget.bind("<Return>", lambda e: self.save_layer())
            if kind == "color":
                extra = tk.Frame(self.form, bg=t.bg)
                extra.grid(row=row, column=2, sticky="w", padx=(6, 0))
                self.swatches[key] = tk.Label(extra, bg=value, width=2, relief="solid", bd=1)
                self.swatches[key].pack(side="left", padx=(0, 6))
                HawkButton(extra, t, "Pick", command=lambda k=key: self.pick_colour(k), small=True).pack(side="left")
            elif key == "source":
                HawkButton(self.form, t, "Choose...", command=self.choose_source, small=True).grid(
                    row=row, column=2, sticky="w", padx=(6, 0))
            elif key in PICTURES:
                HawkButton(self.form, t, "Choose...", command=lambda k=key: self.choose_picture(key=k),
                           small=True).grid(
                    row=row, column=2, sticky="w", padx=(6, 0))
            self.inputs[key] = (kind, widget)
        row = len(keys)
        HawkButton(self.form, t, "Save layer", command=self.save_layer, style="main", small=True).grid(
            row=row, column=1, sticky="w", pady=(8, 0))
        self.form_note = label(self.form, t, "", "soft", wraplength=420)
        self.form_note.grid(row=row + 1, column=0, columnspan=3, sticky="w", pady=(4, 0))

    def save_layer(self):
        """Keep what was typed under Layer settings. A box that does not make sense is left as it was."""
        if self.layer() is None:
            return
        changes, problems = {}, []
        for key, (kind, widget) in self.inputs.items():
            if kind in ("bool", "align", "pick"):
                changes[key] = widget.get()
                continue
            text = widget.value()
            if kind in NUMBERS:
                try:
                    changes[key] = float(text)
                except ValueError:
                    problems.append(f"\"{LABELS.get(key, key)}\" was not a number")
            elif kind == "color":
                if COLOR.match(text):
                    changes[key] = text
                else:
                    problems.append(f"\"{LABELS.get(key, key)}\" was not a colour like #ff8800")
            else:
                changes[key] = text
        note = "Saved." if not problems else "Saved, except: " + "; ".join(problems) + " (left as it was)."
        self._change(changes)
        if self.form_note is not None:
            self.form_note.configure(text=note)

    # ---- what a "Screen or window" layer shows ------------------------------------------------------
    def choose_source(self):
        """Show the screens and the open windows under Layer settings, to pick one."""
        if self.layer() is not None:
            self.picking = self.selected
            self._build_form()

    def _build_picker(self):
        t, row = self.t, 0

        def line(widget, top=0):
            nonlocal row
            widget.grid(row=row, column=0, columnspan=3, sticky="w", pady=(top, 1))
            row += 1
        line(label(self.form, t, "Choose what this layer shows:", "bold"))
        if not desktop.available():
            line(label(self.form, t, "Screen and window capture works on Windows only.", "soft"))
        line(label(self.form, t, "SCREENS", "title"), 6)
        for s in desktop.screens():
            line(HawkButton(self.form, t, desktop.screen_label(s), small=True,
                            command=lambda s=s: self.pick_source("screen", s)))
        line(label(self.form, t, "WINDOWS", "title"), 6)
        found = desktop.windows()
        for w in found[:40]:
            line(HawkButton(self.form, t, desktop.window_label(w), small=True,
                            command=lambda w=w: self.pick_source("window", w)))
        if not found:
            line(label(self.form, t, "No open windows were found.", "soft"))
        line(HawkButton(self.form, t, "Cancel", command=self.cancel_pick, small=True), 8)
        self.form_note = None

    def pick_source(self, kind, item):
        """A screen or a window was picked: show it, with the layer's height fitted to its shape."""
        layer = self.layer()
        self.picking = None
        if layer is None:
            return
        changes = {"source": kind}
        if kind == "screen":
            changes["screen"], what = item.number, f"screen {item.number}"
        else:
            changes["window"], what = item.title, f"the window \"{item.title[:40]}\""
        if item.w > 0 and item.h > 0:
            changes["h"] = round(layer["w"] * item.h / item.w)
        self._change(changes, note=f"This layer now shows {what}.")

    def cancel_pick(self):
        self.picking = None
        self._build_form()

    def choose_picture(self, path=None, key="path"):
        """Pick a picture file: a Picture layer's, or a PNGtuber's quiet or speaking picture. The layer's height then
        follows the shape of its picture (a PNGtuber's quiet one)."""
        layer = self.layer()
        if layer is None:
            return
        if path is None:
            try:
                from tkinter import filedialog
                path = filedialog.askopenfilename(parent=self.win.root, title="Choose a picture",
                                                  filetypes=[("Pictures", "*.png *.jpg *.jpeg *.gif *.bmp *.webp"),
                                                             ("All files", "*.*")])
            except Exception as e:
                self.note.configure(text=f"The file chooser could not open ({type(e).__name__}).")
                return
            if not path:
                return
        changes = {key: str(path)}
        size = scenes.picture_size(path)
        if key in BADGES:
            changes["badges"] = "pictures"
        elif key != "speaking" and size and size[0] > 0 and size[1] > 0:
            changes["h"] = round(layer["w"] * size[1] / size[0])
        self._change(changes, note={"quiet": "Quiet picture chosen.", "speaking": "Speaking picture chosen."}.get(
            key, "Badge picture chosen: chat now shows your pictures (a platform without one shows its name)."
            if key in BADGES else "Picture chosen."))

    def open_kalibur(self, folder=None):
        """Start KaliburOfKuda (its own program) with Spout2 and Other programs on, unless it is open already. Its
        folder is found beside PostHawk's, or chosen once and remembered. A KaliburOfKuda layer then shows her."""
        from . import kalibur_launch
        settings = self.app.settings
        layer = self.layer()
        port = layer.get("port", 47821) if layer is not None and layer.get("kind") == "kalibur" else 47821
        spawn = getattr(self.win, "spawn", None) or kalibur_launch.subprocess.Popen
        chosen = folder or settings.get("kalibur_folder") or ""
        words, found = kalibur_launch.open_kalibur(chosen, self.app.paths.root, port, spawn=spawn,
                                                   connect=getattr(self.win, "kalibur_connect", None))
        if not words and folder is None:
            try:
                from tkinter import filedialog
                picked = filedialog.askdirectory(parent=self.win.root, mustexist=True,
                                                 title="Choose the KaliburOfKuda folder (with start_kalibur.py)")
            except Exception as e:
                self.note.configure(text=f"The folder chooser could not open ({type(e).__name__}).")
                return
            if not picked:
                return
            return self.open_kalibur(picked)
        if not words:
            self.note.configure(text="That folder has no start_kalibur.py: choose the KaliburOfKuda folder "
                                     "(KaliburOfKuda2d).")
            return
        if found is not None and str(found) != settings.get("kalibur_folder"):
            settings.set("kalibur_folder", str(found))
        if not any(x["kind"] == "kalibur" for x in self.scene()["layers"]):
            words += " (This scene has no KaliburOfKuda layer yet: Add KaliburOfKuda.)"
        self.note.configure(text=words)

    def pick_colour(self, key, colour=None):
        """Pick a colour with Windows' colour chooser; it is kept at once."""
        if key not in self.inputs or self.layer() is None:
            return
        if colour is None:
            try:
                from tkinter import colorchooser
                colour = colorchooser.askcolor(initialcolor=self.layer()[key], parent=self.win.root,
                                               title="Pick a colour")[1]
            except Exception as e:
                self.note.configure(text=f"The colour chooser could not open ({type(e).__name__}).")
                return
            if not colour:
                return
        self._change({key: str(colour).lower()})


def _snap(position, size, total):
    """Snap a layer's left/top edge so that an edge or its middle lands on the canvas's edge or middle."""
    for target in (0.0, total - size, (total - size) / 2):
        if abs(position - target) < SNAP:
            return target
    return position
