"""Scenes (posthawk/scenes.py): the starting scenes, cleaning what is read, new layers, another canvas size,
and keeping data/scenes.json (a broken file is set aside, the way settings.json is)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support.helpers                          # noqa: E402,F401  (puts PostHawk itself on the path)

from posthawk import scenes                     # noqa: E402


class StartingScenes(unittest.TestCase):
    def test_four_scenes_with_live_shown(self):
        data = scenes.starting_scenes()
        self.assertEqual([s["name"] for s in data["scenes"]], ["Starting soon", "Live", "Be right back", "Ending"])
        live = scenes.active(data)
        self.assertEqual(live["name"], "Live")
        self.assertEqual([layer["kind"] for layer in live["layers"]], ["color", "vtube", "chat", "captions"])
        self.assertEqual(scenes.clean(data), (data, []), "the starting scenes are already clean")
        ids = [s["id"] for s in data["scenes"]] + [layer["id"] for s in data["scenes"] for layer in s["layers"]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_a_smaller_canvas(self):
        data = scenes.starting_scenes("1280x720")
        chat = next(layer for layer in scenes.active(data)["layers"] if layer["kind"] == "chat")
        self.assertEqual((chat["x"], chat["w"], chat["size"]), (960, 293, 19))
        self.assertEqual(scenes.canvas_size(data), (1280, 720))


class Cleaning(unittest.TestCase):
    def test_wrong_values_become_the_nearest_allowed(self):
        raw = scenes.starting_scenes()
        layer = raw["scenes"][0]["layers"][1]
        layer.update(size=10000, opacity=7, color="red", align="middle", x="abc", bold="yes", text="a\x00b\nc",
                     w=-5, name="  ")
        got = scenes.clean(raw)[0]["scenes"][0]["layers"][1]
        self.assertEqual((got["size"], got["opacity"], got["color"], got["align"], got["x"], got["bold"],
                          got["text"], got["w"]), (400, 1.0, "#ffffff", "center", 0, True, "ab\nc", 4))
        self.assertEqual(got["name"].strip(), "")

    def test_unknown_layers_and_twin_ids(self):
        raw = scenes.starting_scenes()
        layers = raw["scenes"][0]["layers"]
        layers.append({"kind": "hologram"})
        layers.append(dict(layers[0]))
        data, notes = scenes.clean(raw)
        kept = data["scenes"][0]["layers"]
        self.assertEqual(len(kept), 4, "the unknown layer is left out")
        self.assertNotEqual(kept[0]["id"], kept[3]["id"], "a twin id gets a new one")
        self.assertTrue(any("not understood" in n for n in notes))

    def test_the_shown_scene_falls_back_to_the_first(self):
        raw = scenes.starting_scenes()
        raw["active"] = "nope"
        data = scenes.clean(raw)[0]
        self.assertEqual(scenes.active(data)["name"], "Starting soon")

    def test_nonsense(self):
        for raw in (None, [], {"scenes": "x"}, {"scenes": []}, {"scenes": [5, "x"]}):
            data, notes = scenes.clean(raw)
            self.assertEqual(len(data["scenes"]), 4, repr(raw))
            self.assertTrue(notes, repr(raw))
        data = scenes.clean(dict(scenes.starting_scenes(), canvas={"size": "800x600", "fps": 15}))[0]
        self.assertEqual(data["canvas"], {"size": "1920x1080", "fps": 30})


class Layers(unittest.TestCase):
    def test_new_layers_have_their_settings_and_a_place(self):
        data = scenes.starting_scenes()
        for kind in scenes.KINDS:
            layer = scenes.new_layer(kind, data)
            self.assertEqual(layer["kind"], kind)
            self.assertEqual(layer["name"], scenes.KIND_NAMES[kind])
            for name, spec in scenes.OWN[kind].items():
                self.assertEqual(layer[name], spec[1])
            self.assertTrue(0 <= layer["x"] < 1920 and 0 <= layer["y"] < 1080 and layer["w"] > 0 and layer["h"] > 0)

    def test_another_canvas_size_keeps_the_proportions(self):
        data = scenes.rescale(scenes.starting_scenes(), "1280x720")
        chat = next(layer for layer in scenes.active(data)["layers"] if layer["kind"] == "chat")
        self.assertEqual((chat["x"], chat["y"], chat["w"], chat["h"], chat["size"]), (960, 53, 293, 427, 19))
        self.assertEqual(data["canvas"]["size"], "1280x720")


def live(data):
    return data["scenes"][1]


class Editing(unittest.TestCase):
    """What the Studio page does to the scenes. Each change gives a new copy and leaves the old one as it was."""
    def setUp(self):
        self.data = scenes.starting_scenes()
        self.sid = live(self.data)["id"]

    def test_add_move_and_remove_layers(self):
        before = json.dumps(self.data)
        data, lid = scenes.add_layer(self.data, self.sid, "text")
        self.assertEqual(json.dumps(self.data), before, "the old copy is untouched")
        self.assertEqual((live(data)["layers"][-1]["id"], live(data)["layers"][-1]["kind"]), (lid, "text"), "on top")
        data = scenes.move_layer(data, self.sid, lid, -1)
        self.assertEqual(live(data)["layers"][-2]["id"], lid, "one down")
        data = scenes.move_layer(data, self.sid, lid, -99)
        self.assertEqual(live(data)["layers"][0]["id"], lid, "it stops at the bottom")
        data = scenes.move_layer(data, self.sid, lid, 99)
        self.assertEqual(live(data)["layers"][-1]["id"], lid, "and at the top")
        data = scenes.remove_layer(data, self.sid, lid)
        self.assertEqual([x["kind"] for x in live(data)["layers"]], ["color", "vtube", "chat", "captions"])
        self.assertEqual(scenes.add_layer(data, self.sid, "nonsense")[1], None)
        self.assertEqual(scenes.add_layer(data, "no such scene", "text")[1], None)
        while scenes.add_layer(data, self.sid, "color")[1]:
            data = scenes.add_layer(data, self.sid, "color")[0]
        self.assertEqual(len(live(data)["layers"]), scenes.MOST_LAYERS, "a scene holds at most 30 layers")
        self.assertEqual(scenes.duplicate_layer(data, self.sid, live(data)["layers"][0]["id"])[1], None)

    def test_changes_are_cleaned(self):
        chat = live(self.data)["layers"][2]
        data = scenes.update_layer(self.data, self.sid, chat["id"], {"x": -99999, "lines": 999, "color": "pink",
                                                                     "visible": False, "id": "new", "kind": "color"})
        got = live(data)["layers"][2]
        self.assertEqual((got["x"], got["lines"], got["color"], got["visible"]), (-1920, 40, "#ffffff", False))
        self.assertEqual((got["id"], got["kind"]), (chat["id"], "chat"), "what a layer is cannot be changed")

    def test_a_copy_of_a_layer(self):
        chat = live(self.data)["layers"][2]
        data, lid = scenes.duplicate_layer(self.data, self.sid, chat["id"])
        twin = live(data)["layers"][3]
        self.assertEqual((twin["id"], twin["name"], twin["x"], twin["y"]), (lid, "Chat copy", chat["x"] + 20, chat["y"] + 20))
        self.assertNotEqual(lid, chat["id"])
        self.assertEqual(scenes.duplicate_layer(self.data, self.sid, "no such layer"), (self.data, None))

    def test_add_copy_rename_and_remove_scenes(self):
        data, sid = scenes.add_scene(self.data)
        new = scenes.find(data, sid)
        self.assertEqual((data["active"], new["name"], [x["name"] for x in new["layers"]]), (sid, "Scene 5", ["Background"]))
        data, copy_id = scenes.add_scene(data, copy_of=self.sid)
        copy = scenes.find(data, copy_id)
        self.assertEqual((copy["name"], [x["kind"] for x in copy["layers"]]),
                         ("Live copy", [x["kind"] for x in live(self.data)["layers"]]))
        self.assertFalse({x["id"] for x in copy["layers"]} & {x["id"] for x in live(self.data)["layers"]},
                         "the copy's layers have their own ids")
        data = scenes.rename_scene(data, copy_id, "  Moth   hour  ")
        self.assertEqual(scenes.find(data, copy_id)["name"], "Moth hour")
        self.assertEqual(scenes.rename_scene(data, copy_id, "   ")["scenes"], data["scenes"], "no name: no change")
        data = scenes.remove_scene(data, copy_id)
        self.assertEqual((len(data["scenes"]), data["active"]), (5, data["scenes"][0]["id"]),
                         "the scene shown was removed: the first one is shown")
        while len(data["scenes"]) > 1:
            data = scenes.remove_scene(data, data["scenes"][-1]["id"])
        self.assertEqual(len(scenes.remove_scene(data, data["scenes"][0]["id"])["scenes"]), 1, "the last one stays")
        while scenes.add_scene(data)[1]:
            data = scenes.add_scene(data)[0]
        self.assertEqual(len(data["scenes"]), scenes.MOST_SCENES)

    def test_the_layer_under_the_mouse(self):
        scene = live(self.data)
        bg, vtube, chat, captions = (x["id"] for x in scene["layers"])
        self.assertEqual(scenes.layer_at(scene, 1500, 100), chat, "the one on top")
        self.assertEqual(scenes.layer_at(scene, 300, 900), captions)
        self.assertEqual(scenes.layer_at(scene, 100, 100), vtube)
        hidden = scenes.update_layer(self.data, self.sid, vtube, {"visible": False})
        self.assertEqual(scenes.layer_at(live(hidden), 100, 100), bg, "hidden layers cannot be clicked")
        self.assertIsNone(scenes.layer_at(scene, 5000, 100))

    def test_the_size_of_a_picture_file(self):
        folder = Path(tempfile.mkdtemp())
        files = {
            "a.png": b"\x89PNG\r\n\x1a\n" + (13).to_bytes(4, "big") + b"IHDR" + (200).to_bytes(4, "big") +
                     (100).to_bytes(4, "big") + bytes(5),
            "a.gif": b"GIF89a" + (33).to_bytes(2, "little") + (44).to_bytes(2, "little") + bytes(10),
            "a.bmp": b"BM" + bytes(16) + (120).to_bytes(4, "little", signed=True) +
                     (-80).to_bytes(4, "little", signed=True) + bytes(10),
            "a.jpg": b"\xff\xd8" + b"\xff\xe0" + (16).to_bytes(2, "big") + b"JFIF\x00" + bytes(9) +
                     b"\xff\xc4" + (5).to_bytes(2, "big") + bytes(3) +
                     b"\xff\xc0" + (17).to_bytes(2, "big") + b"\x08" + (300).to_bytes(2, "big") +
                     (400).to_bytes(2, "big") + bytes(12),
            "x.webp": b"RIFF" + bytes(4) + b"WEBPVP8X" + bytes(8) + (299).to_bytes(3, "little") +
                      (149).to_bytes(3, "little") + bytes(4),
            "l.webp": b"RIFF" + bytes(4) + b"WEBPVP8L" + bytes(4) + b"\x2f" + (99 | 49 << 14).to_bytes(4, "little") +
                      bytes(9),
            "v.webp": b"RIFF" + bytes(4) + b"WEBPVP8 " + bytes(7) + b"\x9d\x01\x2a" + (640).to_bytes(2, "little") +
                      (480).to_bytes(2, "little") + bytes(4),
            "a.txt": b"just words",
        }
        for name, body in files.items():
            (folder / name).write_bytes(body)
        got = {name: scenes.picture_size(folder / name) for name in files}
        self.assertEqual(got, {"a.png": (200, 100), "a.gif": (33, 44), "a.bmp": (120, 80), "a.jpg": (400, 300),
                               "x.webp": (300, 150), "l.webp": (100, 50), "v.webp": (640, 480), "a.txt": None})
        self.assertIsNone(scenes.picture_size(folder / "missing.png"))


class Capture(unittest.TestCase):
    def test_a_pngtuber_layer(self):
        data = scenes.starting_scenes()
        layer = scenes.new_layer("pngtuber", data)
        self.assertEqual((layer["name"], layer["quiet"], layer["speaking"], layer["sound"], layer["threshold_db"],
                          layer["dim"], layer["change_ms"], layer["blur"], layer["hop"]),
                         ("PNGtuber", "", "", "voice", -40, 45, 150, 5, 2), "lit by the AI's voice, with the small hop")
        self.assertEqual((layer["x"], layer["y"], layer["w"], layer["h"]), (60, 360, 480, 720))
        wrong = scenes.clean_layer(dict(layer, sound="nose", dim=300, hop=-5, threshold_db="loud", change_ms=5),
                                   (1920, 1080))
        self.assertEqual((wrong["sound"], wrong["dim"], wrong["hop"], wrong["threshold_db"], wrong["change_ms"]),
                         ("voice", 100, 0, -40, 20))
        self.assertEqual(scenes.clean_layer(dict(layer, sound="mic"), (1920, 1080))["sound"], "mic")

    def test_a_kaliburofkuda_layer(self):
        layer = scenes.new_layer("kalibur", scenes.starting_scenes())
        self.assertEqual((layer["name"], layer["sender"], layer["port"], layer["sound"], layer["look_x"]),
                         ("KaliburOfKuda", "KaliburOfKuda", 47821, "voice", 0),
                         "shows KaliburOfKuda's Spout2 picture, drives it on its own port, follows the AI's voice")
        odd = scenes.clean_layer(dict(layer, port=80, look_y=-500, sound="tail"), (1920, 1080))
        self.assertEqual((odd["port"], odd["look_y"], odd["sound"]), (1024, -100, "voice"))
        old = scenes.clean_layer(dict(layer, rig="C:/rigs/hana", motion=1.5, fade=False), (1920, 1080))
        self.assertNotIn("rig", old, "a layer from before KaliburOfKuda was its own program: its rig folder goes")
        self.assertEqual(old["sender"], "KaliburOfKuda")

    def test_a_screen_or_window_layer(self):
        layer = scenes.new_layer("capture", scenes.starting_scenes())
        self.assertEqual((layer["source"], layer["screen"], layer["window"], layer["cursor"]), ("screen", 1, "", True))
        self.assertEqual((layer["x"], layer["y"], layer["w"], layer["h"]), (320, 180, 1280, 720))
        odd = scenes.clean_layer(dict(layer, source="camera", screen=99, crop_left=-5), (1920, 1080))
        self.assertEqual((odd["source"], odd["screen"], odd["crop_left"]), ("screen", 16, 0))
        self.assertEqual(scenes.clean_layer(dict(layer, source="window", window="Minecraft"), (1920, 1080))["window"],
                         "Minecraft")


class Sound(unittest.TestCase):
    def test_the_mixer_starts_with_everything_but_a_program(self):
        sound = scenes.starting_scenes()["sound"]
        self.assertEqual([sid for sid in scenes.SOUND_IDS if sound[sid]["on"]], ["mic", "voice", "desktop"])
        self.assertEqual({sound[sid]["volume"] for sid in scenes.SOUND_IDS} | {sound["master"]["volume"]}, {100})
        self.assertEqual((sound["mic"]["gate"], sound["mic"]["gate_db"], sound["program"]["exe"]), (False, -45, ""))

    def test_wrong_values_become_the_nearest_allowed(self):
        sound = scenes.clean_sound({"mic": {"volume": 900, "delay_ms": -5, "gate_db": "loud", "device": "  USB\nMic "},
                                    "program": {"on": "yes", "exe": "game.exe"}, "master": {"volume": -1}})
        self.assertEqual((sound["mic"]["volume"], sound["mic"]["delay_ms"], sound["mic"]["gate_db"]), (200, 0, -45))
        self.assertEqual(sound["mic"]["device"], "USB Mic")
        self.assertEqual((sound["program"]["on"], sound["program"]["exe"]), (False, "game.exe"))
        self.assertEqual(sound["master"]["volume"], 0)
        self.assertEqual(scenes.clean_sound("nonsense"), scenes.starting_scenes()["sound"])

    def test_an_older_file_says_the_mixer_is_new_and_the_old_settings_carry_over(self):
        old = scenes.starting_scenes()
        del old["sound"]
        data, notes = scenes.clean(old)
        self.assertIn(scenes.SOUND_NEW, notes)
        self.assertEqual(data["sound"], scenes.starting_scenes()["sound"])
        self.assertNotIn(scenes.SOUND_NEW, scenes.clean(data)[1], "only once")
        sound = scenes.sound_from_old(data["sound"], {"mic": False, "mic_name": "USB", "mic_volume": 150,
                                                      "desktop": True, "desktop_volume": 80})
        self.assertEqual((sound["mic"]["on"], sound["mic"]["device"], sound["mic"]["volume"]), (False, "USB", 150))
        self.assertEqual((sound["desktop"]["on"], sound["desktop"]["volume"]), (True, 80))

    def test_editing_the_scenes_keeps_the_sound(self):
        data = scenes.starting_scenes()
        data["sound"]["mic"]["volume"] = 70
        data, _ = scenes.add_layer(data, data["scenes"][0]["id"], "text")
        data = scenes.rescale(data, "1280x720")
        self.assertEqual(data["sound"]["mic"]["volume"], 70)


class Keeping(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())

    def test_the_first_time_the_starting_scenes_are_written(self):
        data, notes = scenes.load(self.folder)
        self.assertEqual(notes, [])
        self.assertEqual(json.loads((self.folder / "scenes.json").read_text(encoding="utf-8")), data)

    def test_save_then_load(self):
        data = scenes.starting_scenes()
        data["active"] = data["scenes"][3]["id"]
        scenes.save(self.folder, data)
        self.assertEqual(scenes.load(self.folder), (data, []))

    def test_a_broken_file_is_set_aside(self):
        (self.folder / "scenes.json").write_text("{ not json", encoding="utf-8")
        data, notes = scenes.load(self.folder)
        self.assertEqual(len(data["scenes"]), 4)
        self.assertIn("scenes.json.broken", notes[0])
        self.assertEqual((self.folder / "scenes.json.broken").read_text(encoding="utf-8"), "{ not json")


if __name__ == "__main__":
    unittest.main(verbosity=2)
