"""Scenes: what your stream looks like (the Studio page, and the Studio plugin in plugins/studio).

A scene is a stack of layers, drawn from the bottom up onto the canvas (1920x1080 at first). Layer kinds:
    color      a coloured rectangle: a background, a box
    image      a picture file (.png can have see-through parts, or .jpg)
    text       your own words
    vtube      VTube Studio's picture, shared with PostHawk over Spout2 (see-through around your avatar)
    captions   what the AI is saying right now
    chat       the latest chat messages, with donations, subs, gifted subs and raids highlighted
    capture    a screen or a window
    pngtuber   a PNGtuber: a quiet picture, shown darker, that lights up and turns into a speaking picture
               (with a little motion blur and a hop) while its sound is heard: the AI's voice, your microphone,
               desktop sound or a program, from the sound mixer
    kalibur    KaliburOfKuda, its own program (the KaliburOfKuda2d folder), shown over Spout2 like VTube Studio
               (plugins/studio/kalibur_link.py). It talks with its sound; for the AI's voice it also thinks and
               reacts to chat, donations, subs and raids. Its avatar is chosen and rigged in KaliburOfKuda
Every layer has a place and a size on the canvas (x, y, w and h, in canvas pixels; 0, 0 is the top left
corner), an opacity (0 to 1), and it can be hidden. There are several scenes (Starting soon, Live,
Be right back, Ending...), and one of them is shown at a time ("active").

Kept in data/scenes.json. If that file is broken, it is set aside as scenes.json.broken and the starting
scenes are used, the way data/settings.json works. Standard library only.
"""
import copy
import json
import os
import re
from pathlib import Path

FILE = "scenes.json"
VERSION = 1
SIZES = {"1920x1080": (1920, 1080), "1280x720": (1280, 720)}
RATES = (30, 60)
KINDS = ("color", "image", "text", "vtube", "captions", "chat", "capture", "pngtuber", "kalibur")
KIND_NAMES = {"color": "Colour", "image": "Picture", "text": "Text", "vtube": "VTube Studio",
              "captions": "Captions", "chat": "Chat", "capture": "Screen or window", "pngtuber": "PNGtuber",
              "kalibur": "KaliburOfKuda"}
MOST_SCENES = 20
MOST_LAYERS = 30
ALIGN = ("left", "center", "right")
_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")

# Each kind's own settings: name -> (type, starting value, limits...)
OWN = {
    "color": {"color": ("color", "#1b1b24")},
    "image": {"path": ("text", "", 500)},
    "text": {"text": ("text", "Your text here", 500), "size": ("int", 64, 8, 400), "color": ("color", "#ffffff"),
             "outline": ("int", 3, 0, 30), "bold": ("bool", True), "align": ("align", "center")},
    "vtube": {"sender": ("text", "VTubeStudioSpout", 100), "crop_left": ("int", 0, 0, 8000),
              "crop_top": ("int", 0, 0, 8000), "crop_right": ("int", 0, 0, 8000), "crop_bottom": ("int", 0, 0, 8000)},
    "captions": {"size": ("int", 44, 8, 300), "color": ("color", "#ffffff"), "outline": ("int", 3, 0, 30),
                 "bold": ("bool", True), "align": ("align", "center"), "box": ("color", "#000000"),
                 "box_opacity": ("float", 0.55, 0.0, 1.0)},
    "chat": {"size": ("int", 28, 8, 200), "color": ("color", "#ffffff"), "highlight": ("color", "#ffcf5a"),
             "outline": ("int", 2, 0, 30), "bold": ("bool", False), "lines": ("int", 8, 1, 40),
             "box": ("color", "#000000"), "box_opacity": ("float", 0.45, 0.0, 1.0),
             # a badge before each message, for the platform it came from: off, the platform's name in its colour,
             # or a picture you chose for each (a logo from the platform's own brand page; PostHawk ships none)
             "badges": ("pick", "names", ("off", "names", "pictures")),
             "badge_kick": ("text", "", 500), "badge_twitch": ("text", "", 500), "badge_youtube": ("text", "", 500)},
    # a screen (by its number, 1 = the first Windows lists) or a window (by a part of its title)
    "capture": {"source": ("pick", "screen", ("screen", "window")), "screen": ("int", 1, 1, 16),
                "window": ("text", "", 200), "cursor": ("bool", True), "crop_left": ("int", 0, 0, 8000),
                "crop_top": ("int", 0, 0, 8000), "crop_right": ("int", 0, 0, 8000), "crop_bottom": ("int", 0, 0, 8000)},
    # lit up by one of the sound mixer's sources while it is louder than threshold_db (its average, in dB); dim is
    # the quiet picture's brightness (%); change_ms how long lighting up takes (changing back takes twice as long);
    # blur and hop: how much it blurs and lifts halfway through the change (% of its height)
    "pngtuber": {"quiet": ("text", "", 500), "speaking": ("text", "", 500),
                 "sound": ("pick", "voice", ("voice", "mic", "desktop", "program")),
                 "threshold_db": ("int", -40, -90, 0), "dim": ("int", 45, 0, 100), "change_ms": ("int", 150, 20, 2000),
                 "blur": ("int", 5, 0, 30), "hop": ("int", 2, 0, 20)},
    # KaliburOfKuda: the Spout2 name it sends as and the port its "Other programs" listens on (both as set in
    # KaliburOfKuda); the sound that moves its mouth (the AI's voice also brings thinking and reactions); where it
    # looks (-100 to 100: left/up to right/down; 0 and 0 leave it to KaliburOfKuda)
    "kalibur": {"sender": ("text", "KaliburOfKuda", 100), "port": ("int", 47821, 1024, 65535),
                "sound": ("pick", "voice", ("voice", "mic", "desktop", "program")),
                "threshold_db": ("int", -40, -90, 0), "look_x": ("int", 0, -100, 100), "look_y": ("int", 0, -100, 100)},
}


# The sound mixer (Studio page, "sound"): each source's place in the stream, and the master volume. The Studio
# plugin's sound helper (plugins/studio/sound_worker.py) mixes it; the volumes are percentages (100 = as it comes).
SOUND_IDS = ("mic", "voice", "desktop", "program")
SOUND_NAMES = {"mic": "Microphone", "voice": "The AI's voice", "desktop": "Desktop sound", "program": "A program",
               "master": "Master"}
SOUND_COMMON = {"on": ("bool", True), "volume": ("int", 100, 0, 200), "delay_ms": ("int", 0, 0, 1000)}
SOUND_OWN = {"mic": {"device": ("text", "", 100), "gate": ("bool", False), "gate_db": ("int", -45, -90, 0)},
             "voice": {}, "desktop": {}, "program": {"exe": ("text", "", 260), "title": ("text", "", 200)}}
SOUND_NEW = "(the sound mixer is new in this file)"     # clean()'s note for a file from before the mixer


def clean_sound(raw):
    """The sound mixer's settings, cleaned (a missing or wrong value becomes its starting value)."""
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for sid in SOUND_IDS:
        part = raw.get(sid) if isinstance(raw.get(sid), dict) else {}
        entry = {}
        for name, spec in SOUND_COMMON.items():
            if name == "on" and sid == "program":
                spec = ("bool", False)                  # a program's sound only once one is chosen
            entry[name] = _value(spec, part.get(name, spec[1]))
        for name, spec in SOUND_OWN[sid].items():
            value = _value(spec, part.get(name, spec[1]))
            entry[name] = " ".join(value.split()) if spec[0] == "text" else value
        out[sid] = entry
    master = raw.get("master") if isinstance(raw.get("master"), dict) else {}
    out["master"] = {"volume": _value(("int", 100, 0, 200), master.get("volume", 100))}
    return out


def sound_from_old(sound, old):
    """The mixer's first settings, from the Studio plugin's sound settings before there was a mixer."""
    sound = clean_sound(sound)
    old = old if isinstance(old, dict) else {}
    for sid, prefix in (("mic", "mic"), ("desktop", "desktop")):
        if isinstance(old.get(prefix), bool):
            sound[sid]["on"] = old[prefix]
        if old.get(f"{prefix}_volume") is not None:
            sound[sid]["volume"] = old[f"{prefix}_volume"]
    if old.get("mic_name"):
        sound["mic"]["device"] = str(old["mic_name"])
    return clean_sound(sound)


def _new_id(prefix):
    return prefix + os.urandom(4).hex()


def _value(spec, raw):
    """One setting, cleaned: a wrong type or an out-of-range number becomes the nearest allowed value."""
    kind, start = spec[0], spec[1]
    if kind == "color":
        text = str(raw or "").strip()
        return text.lower() if _COLOR.match(text) else start
    if kind == "text":
        return "".join(ch for ch in str(raw if raw is not None else start) if ch == "\n" or ch >= " ")[:spec[2]]
    if kind == "bool":
        return raw if isinstance(raw, bool) else start
    if kind == "align":
        return raw if raw in ALIGN else start
    if kind == "pick":
        return raw if raw in spec[2] else start
    try:
        number = float(raw)
    except (TypeError, ValueError):
        return start
    if number != number:                        # not a number at all (NaN)
        return start
    number = min(max(number, spec[2]), spec[3])
    return round(number, 3) if kind == "float" else int(round(number))


def canvas_size(data):
    return SIZES.get(str((data.get("canvas") or {}).get("size")), SIZES["1920x1080"])


def clean_layer(raw, size):
    """One layer, cleaned; None if it cannot be a layer at all."""
    if not isinstance(raw, dict) or raw.get("kind") not in KINDS:
        return None
    width, height = size
    kind = raw["kind"]
    layer = {"id": str(raw.get("id") or "")[:20] or _new_id("L"), "kind": kind,
             "name": _value(("text", KIND_NAMES[kind], 60), raw.get("name")).replace("\n", " ") or KIND_NAMES[kind],
             "x": _value(("int", 0, -width, 2 * width), raw.get("x")),
             "y": _value(("int", 0, -height, 2 * height), raw.get("y")),
             "w": _value(("int", width, 4, 3 * width), raw.get("w")),
             "h": _value(("int", height, 4, 3 * height), raw.get("h")),
             "opacity": _value(("float", 1.0, 0.0, 1.0), raw.get("opacity")),
             "visible": raw.get("visible") if isinstance(raw.get("visible"), bool) else True}
    for name, spec in OWN[kind].items():
        layer[name] = _value(spec, raw.get(name, spec[1]))
    return layer


def clean(raw):
    """The whole scenes file, cleaned. Returns (data, notes): notes say in plain words what had to change."""
    notes = []
    if not isinstance(raw, dict) or not isinstance(raw.get("scenes"), list):
        return starting_scenes(), ["The scenes were not understood, so the starting scenes are used."]
    canvas = raw.get("canvas") if isinstance(raw.get("canvas"), dict) else {}
    size_name = canvas.get("size") if canvas.get("size") in SIZES else "1920x1080"
    fps = canvas.get("fps") if canvas.get("fps") in RATES else 30
    size = SIZES[size_name]
    out, seen = [], set()
    for scene in raw["scenes"][:MOST_SCENES]:
        if not isinstance(scene, dict):
            continue
        sid = str(scene.get("id") or "")[:20]
        if not sid or sid in seen:
            sid = _new_id("S")
        seen.add(sid)
        layers, ids = [], set()
        for item in (scene.get("layers") if isinstance(scene.get("layers"), list) else [])[:MOST_LAYERS]:
            layer = clean_layer(item, size)
            if layer is None:
                notes.append(f"A layer in the scene \"{scene.get('name')}\" was not understood and was left out.")
                continue
            if layer["id"] in ids:
                layer["id"] = _new_id("L")
            ids.add(layer["id"])
            layers.append(layer)
        name = _value(("text", "Scene", 40), scene.get("name")).replace("\n", " ").strip() or "Scene"
        out.append({"id": sid, "name": name, "layers": layers})
    if not out:
        return starting_scenes(size_name), notes + ["There were no scenes, so the starting scenes are used."]
    active = raw.get("active") if any(s["id"] == raw.get("active") for s in out) else out[0]["id"]
    if not isinstance(raw.get("sound"), dict):
        notes.append(SOUND_NEW)
    return {"version": VERSION, "canvas": {"size": size_name, "fps": fps}, "active": active, "scenes": out,
            "sound": clean_sound(raw.get("sound"))}, notes


def _box(size, x, y, w, h):
    """A place given for 1920x1080, made to fit this canvas size."""
    f = size[0] / 1920
    return {"x": round(x * f), "y": round(y * f), "w": round(w * f), "h": round(h * f)}


def _layer(kind, canvas, name, box, **own):
    layer = {"id": _new_id("L"), "kind": kind, "name": name, "opacity": 1.0, "visible": True}
    layer.update(_box(canvas, *box))
    layer.update({k: spec[1] for k, spec in OWN[kind].items()})
    layer.update(own)
    return clean_layer(layer, canvas)


def starting_scenes(size_name="1920x1080"):
    """The scenes PostHawk starts with: Starting soon, Live, Be right back and Ending."""
    size = SIZES.get(size_name, SIZES["1920x1080"])
    f = size[0] / 1920

    def background():
        return _layer("color", size, "Background", (0, 0, 1920, 1080), color="#1b1b24")

    def chat():
        return _layer("chat", size, "Chat", (1440, 80, 440, 640), size=round(28 * f))

    def words(text):
        return _layer("text", size, "Text", (160, 400, 1600, 240), text=text, size=round(110 * f))

    scenes = [
        {"id": _new_id("S"), "name": "Starting soon", "layers": [background(), words("Starting soon"), chat()]},
        {"id": _new_id("S"), "name": "Live", "layers": [
            background(), _layer("vtube", size, "VTube Studio", (0, 0, 1920, 1080)), chat(),
            _layer("captions", size, "Captions", (240, 860, 1440, 170), size=round(44 * f))]},
        {"id": _new_id("S"), "name": "Be right back", "layers": [background(), words("Be right back"), chat()]},
        {"id": _new_id("S"), "name": "Ending", "layers": [background(), words("Thanks for watching!")]},
    ]
    return {"version": VERSION, "canvas": {"size": size_name if size_name in SIZES else "1920x1080", "fps": 30},
            "active": scenes[1]["id"], "scenes": scenes, "sound": clean_sound({})}


def new_layer(kind, data, name=""):
    """A new layer of this kind, with its starting settings and a sensible place on the canvas."""
    size = canvas_size(data)
    box = {"color": (0, 0, 1920, 1080), "image": (640, 300, 640, 480), "text": (160, 420, 1600, 200),
           "vtube": (0, 0, 1920, 1080), "captions": (240, 860, 1440, 170), "chat": (1440, 80, 440, 640),
           "capture": (320, 180, 1280, 720), "pngtuber": (60, 360, 480, 720),
           "kalibur": (40, 240, 600, 840)}[kind]
    return _layer(kind, size, name or KIND_NAMES[kind], box)


def active(data):
    """The scene being shown."""
    return next((s for s in data["scenes"] if s["id"] == data.get("active")), data["scenes"][0])


def find(data, scene_id):
    return next((s for s in data["scenes"] if s["id"] == scene_id), None)


def rescale(data, size_name):
    """The same scenes on another canvas size: every place and size changes in proportion."""
    if size_name not in SIZES:
        return copy.deepcopy(data)
    old, new = canvas_size(data), SIZES[size_name]
    out = copy.deepcopy(data)
    out["canvas"]["size"] = size_name
    fx, fy = new[0] / old[0], new[1] / old[1]
    for scene in out["scenes"]:
        for layer in scene["layers"]:
            for key, f in (("x", fx), ("y", fy), ("w", fx), ("h", fy)):
                layer[key] = round(layer[key] * f)
            for key in ("size",):
                if key in layer:
                    layer[key] = max(8, round(layer[key] * fx))
    return clean(out)[0]


# ---- editing (the Studio page): each returns a new copy, the given data stays as it was ----------------
def _layer_in(data, scene_id, layer_id):
    scene = find(data, scene_id)
    if scene is None:
        return None, None
    return scene, next((layer for layer in scene["layers"] if layer["id"] == layer_id), None)


def add_layer(data, scene_id, kind):
    """A new layer of this kind on top of the scene: (data, its id), or (data, None) if the scene is full."""
    out = copy.deepcopy(data)
    scene = find(out, scene_id)
    if scene is None or kind not in KINDS or len(scene["layers"]) >= MOST_LAYERS:
        return out, None
    layer = new_layer(kind, out)
    scene["layers"].append(layer)
    return out, layer["id"]


def update_layer(data, scene_id, layer_id, changes):
    """The layer with these settings changed (cleaned: a wrong value becomes the nearest allowed one)."""
    out = copy.deepcopy(data)
    _, layer = _layer_in(out, scene_id, layer_id)
    if layer is not None:
        layer.update({k: v for k, v in changes.items() if k not in ("id", "kind")})
    return clean(out)[0]


def remove_layer(data, scene_id, layer_id):
    out = copy.deepcopy(data)
    scene, layer = _layer_in(out, scene_id, layer_id)
    if layer is not None:
        scene["layers"].remove(layer)
    return out


def move_layer(data, scene_id, layer_id, step):
    """Move a layer up (step 1: drawn later, over the others) or down (step -1) in the stack."""
    out = copy.deepcopy(data)
    scene, layer = _layer_in(out, scene_id, layer_id)
    if layer is not None:
        i = scene["layers"].index(layer)
        j = min(max(i + int(step), 0), len(scene["layers"]) - 1)
        scene["layers"].insert(j, scene["layers"].pop(i))
    return out


def duplicate_layer(data, scene_id, layer_id):
    """A copy of the layer just above it, a little to the right and down: (data, its id) or (data, None)."""
    out = copy.deepcopy(data)
    scene, layer = _layer_in(out, scene_id, layer_id)
    if layer is None or len(scene["layers"]) >= MOST_LAYERS:
        return out, None
    twin = clean_layer(dict(layer, id=_new_id("L"), name=layer["name"] + " copy", x=layer["x"] + 20,
                            y=layer["y"] + 20), canvas_size(out))
    scene["layers"].insert(scene["layers"].index(layer) + 1, twin)
    return out, twin["id"]


def add_scene(data, name="", copy_of=None):
    """A new scene, shown at once: empty but for a background, or a copy of another scene.
    Returns (data, its id), or (data, None) when there are already as many scenes as allowed."""
    out = copy.deepcopy(data)
    if len(out["scenes"]) >= MOST_SCENES:
        return out, None
    model = find(out, copy_of) if copy_of else None
    if model is not None:
        scene = {"id": _new_id("S"), "name": (name or model["name"] + " copy")[:40],
                 "layers": [dict(layer, id=_new_id("L")) for layer in model["layers"]]}
    else:
        size = canvas_size(out)
        scene = {"id": _new_id("S"), "name": (name or f"Scene {len(out['scenes']) + 1}")[:40],
                 "layers": [_layer("color", size, "Background", (0, 0, 1920, 1080), color="#1b1b24")]}
    out["scenes"].append(scene)
    out["active"] = scene["id"]
    return out, scene["id"]


def rename_scene(data, scene_id, name):
    out = copy.deepcopy(data)
    scene = find(out, scene_id)
    name = " ".join(str(name or "").split())[:40]
    if scene is not None and name:
        scene["name"] = name
    return out


def remove_scene(data, scene_id):
    """Without that scene; the last scene is never removed. A removed scene that was shown gives way to the first."""
    out = copy.deepcopy(data)
    scene = find(out, scene_id)
    if scene is not None and len(out["scenes"]) > 1:
        out["scenes"].remove(scene)
        if out["active"] == scene_id:
            out["active"] = out["scenes"][0]["id"]
    return out


def layer_at(scene, x, y):
    """The id of the topmost visible layer at this point of the canvas, or None."""
    for layer in reversed(scene["layers"]):
        if layer.get("visible", True) and layer["x"] <= x < layer["x"] + layer["w"] and \
                layer["y"] <= y < layer["y"] + layer["h"]:
            return layer["id"]
    return None


def picture_size(path):
    """(width, height) of a PNG, GIF, JPEG, BMP or WebP picture file, read from its first bytes; None if unknown."""
    try:
        with open(path, "rb") as f:
            head = f.read(64)
            if head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
                return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
            if head[:6] in (b"GIF87a", b"GIF89a"):
                return int.from_bytes(head[6:8], "little"), int.from_bytes(head[8:10], "little")
            if head[:4] == b"RIFF" and head[8:12] == b"WEBP" and len(head) >= 30:
                part = head[12:16]
                if part == b"VP8X":
                    return 1 + int.from_bytes(head[24:27], "little"), 1 + int.from_bytes(head[27:30], "little")
                if part == b"VP8L" and head[20] == 0x2F:
                    bits = int.from_bytes(head[21:25], "little")
                    return 1 + (bits & 0x3FFF), 1 + ((bits >> 14) & 0x3FFF)
                if part == b"VP8 " and head[23:26] == b"\x9d\x01\x2a":
                    return (int.from_bytes(head[26:28], "little") & 0x3FFF,
                            int.from_bytes(head[28:30], "little") & 0x3FFF)
                return None
            if head[:2] == b"BM" and len(head) >= 26:
                return int.from_bytes(head[18:22], "little", signed=True), abs(int.from_bytes(head[22:26], "little",
                                                                                              signed=True))
            if head[:2] == b"\xff\xd8":                 # JPEG: walk the parts to the one that holds the size
                f.seek(2)
                while True:
                    mark = f.read(2)
                    if len(mark) < 2 or mark[0] != 0xFF:
                        return None
                    if mark[1] in (0xD8, 0x01) or 0xD0 <= mark[1] <= 0xD7:
                        continue
                    length = int.from_bytes(f.read(2), "big")
                    if 0xC0 <= mark[1] <= 0xCF and mark[1] not in (0xC4, 0xC8, 0xCC):
                        part = f.read(5)
                        return int.from_bytes(part[3:5], "big"), int.from_bytes(part[1:3], "big")
                    f.seek(length - 2, 1)
    except (OSError, ValueError):
        return None
    return None


def load(data_dir):
    """Read data/scenes.json (written with the starting scenes the first time). Returns (data, notes)."""
    path = Path(data_dir) / FILE
    if not path.exists():
        data = starting_scenes()
        try:
            save(data_dir, data)
        except OSError:
            pass
        return data, []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        aside = path.with_name(FILE + ".broken")
        try:
            os.replace(path, aside)
        except OSError:
            pass
        data = starting_scenes()
        try:
            save(data_dir, data)
        except OSError:
            pass
        return data, [f"data/{FILE} could not be read, so it was set aside as {aside.name} and the starting "
                      "scenes are used."]
    return clean(raw)


def save(data_dir, data):
    """Clean and keep the scenes. Returns them as kept."""
    data = clean(data)[0]
    path = Path(data_dir) / FILE
    temp = path.with_name(FILE + ".new")
    temp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, path)
    return data
