"""The window: it opens black with white text, every page works, and the buttons do what they say.

On a normal PC this uses the real window toolkit (tkinter) with the window kept hidden.
On a machine without a screen it uses the strict stand-in in tests/support/faketk."""
import base64
import json
import os
import struct
import sys
import tempfile
import time
import types
import unittest
import zipfile
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from support.helpers import ROOT, WallUp, no_real_wall, shipped    # noqa: E402


def choose_toolkit():
    if not os.environ.get("POSTHAWK_TEST_STAND_IN"):
        try:
            import tkinter
            tkinter.Tk().destroy()
            return "the real window toolkit"
        except Exception:
            pass
    for name in [m for m in sys.modules if m == "tkinter" or m.startswith("tkinter.")]:
        del sys.modules[name]
    sys.path.insert(0, str(HERE / "support" / "faketk"))
    import tkinter                          # noqa: F401
    return "a stand-in (no screen or no tkinter on this machine)"


TOOLKIT = choose_toolkit()

from posthawk import desktop, scenes        # noqa: E402
from posthawk.app import App                # noqa: E402
from posthawk.window import PAGES, Window   # noqa: E402


def tiny_png(width, height):
    """A real PNG picture (grey), as base64 text: what the Studio sends for the preview."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    rows = b"".join(b"\x00" + b"\x40\x40\x60" * width for _ in range(height))
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) +
           chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
    return base64.b64encode(png).decode("ascii")


def intro_zip(frames=6, fps=30, side=32, spoil=None):
    """An intro file made the way PostHawk's own is: PNG pictures and intro.json in a zip.
    spoil: "json" leaves the note out, "png" makes the third picture rubbish."""
    path = Path(tempfile.mkdtemp()) / "intro.zip"
    picture = base64.b64decode(tiny_png(side, side))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:
        if spoil != "json":
            z.writestr("intro.json", json.dumps({"fps": fps, "width": side, "height": side, "frames": frames}))
        for i in range(frames):
            z.writestr(f"{i:03d}.png", b"not a picture" if spoil == "png" and i == 2 else picture)
    return path


def png_chunks(raw):
    """The parts of a PNG file: [(kind, data)]."""
    parts, at = [], 8
    while at < len(raw):
        size = struct.unpack(">I", raw[at:at + 4])[0]
        parts.append((raw[at + 4:at + 8], raw[at + 8:at + 8 + size]))
        at += 12 + size
    return parts


class Clock:
    """A clock the tests turn by hand."""

    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def words_in(frame):
    """The words on the labels and buttons in a frame (not its typing boxes)."""
    return [w.cget("text") for w in frame.winfo_children() if w.winfo_class() == "Label"]


def mouse(x, y, state=0):
    """What Tk hands a mouse handler: where the pointer is (preview pixels) and the keys held (1 = Shift)."""
    return types.SimpleNamespace(x=x, y=y, state=state)


class WindowTests(unittest.TestCase):
    def setUp(self):
        self.app = no_real_wall(App(ROOT, home=tempfile.mkdtemp()))     # Windows' own firewall is left alone
        self.app.settings.set("show.caption_chars_per_second", 1000)
        self.app.settings.set("show.caption_min_seconds", 0)
        self.app.settings.set("show.gift_settle_seconds", 0.2)
        self.app.plugins.set_values("placeholder_brain", {"seconds_per_sentence": 0})
        self.win = Window(self.app, hidden=True)
        self.app.start()

    def tearDown(self):
        problems = list(self.win.problems)
        self.win.close()
        self.assertEqual(problems, [], "the window reported an internal problem")

    def pump(self, until=None, seconds=6.0):
        """Let the window work for a while (or until something becomes true)."""
        end = time.time() + (seconds if until else 0.3)
        while time.time() < end:
            self.win.root.update()
            if until and until():
                return True
            time.sleep(0.01)
        return bool(until and until())

    # ---- looks ---------------------------------------------------------------------
    def test_it_opens_black_with_white_text(self):
        w = self.win
        self.assertEqual(w.theme.bg, "#000000")
        self.assertEqual(w.theme.fg, "#FFFFFF")
        self.assertEqual(str(w.root.cget("bg")).upper(), "#000000")
        self.assertEqual(str(w.body.cget("bg")).upper(), "#000000")
        self.assertEqual(str(w.show_words.cget("fg")).upper(), "#FFFFFF")
        self.assertEqual(str(w.chat_feed.box.cget("bg")).upper(), "#000000")
        self.assertEqual(str(w.chat_feed.box.cget("fg")).upper(), "#FFFFFF")
        self.assertEqual(str(w.reh_name.cget("fg")).upper(), "#FFFFFF")
        self.assertIn("OFF", w.show_words.cget("text"))
        self.assertIn("CLOSED", w.net_words.cget("text"))

    def test_it_has_posthawks_own_icon(self):
        from posthawk import window as window_module
        self.assertTrue((ROOT / "assets" / "posthawk.ico").is_file())
        self.assertTrue((ROOT / "assets" / "posthawk.png").is_file())
        if os.name == "nt":
            self.assertEqual(self.win.icons, [])            # the .ico, set with iconbitmap
        else:
            self.assertEqual(len(self.win.icons), 1)
            self.assertEqual((self.win.icons[0].width(), self.win.icons[0].height()), (256, 256))
        # a missing icon is no reason not to open
        old = window_module.ICONS
        window_module.ICONS = ROOT / "no such folder"
        try:
            self.assertEqual(window_module.set_icon(self.win.root), [])
        finally:
            window_module.ICONS = old

    # ---- the intro ---------------------------------------------------------------------
    def test_the_intro_plays_over_the_window_and_then_leaves(self):
        self.assertIsNone(self.win.intro)               # a hidden window (these tests, and --check) plays none
        children = len(self.win.root.winfo_children())
        clock = Clock()
        intro = self.win.play_intro(intro_zip(frames=6, fps=30), clock=clock)
        self.assertIs(self.win.intro, intro)
        self.assertIs(self.win.root.winfo_children()[-1], intro.cover)       # over everything else in the window
        self.assertEqual((intro.frames.count, intro.frames.width, intro.frames.height), (6, 32, 32))
        self.assertAlmostEqual(intro.frames.seconds, 0.2)
        shown, name = [], []
        for after in (0.0, 0.034, 0.07, 0.07, 0.17):    # its clock starts at the first look; picture 3 and 4 come late
            clock.now = 100.0 + after
            intro.tick()
            shown.append(intro.shown)
            name.append(str(intro.name.cget("fg")).upper())
        self.assertEqual(shown, [0, 1, 2, 2, 5])        # a late picture is skipped: the intro keeps its length
        self.assertEqual(name[0], "#000000")            # the name comes up out of the black near the end
        self.assertEqual(name[-1], "#FFFFFF")
        self.assertEqual(intro.name.cget("text"), "PostHawk")
        clock.now = 100.21
        intro.tick()
        self.assertTrue(intro.over)
        self.assertIsNone(self.win.intro)
        self.assertFalse(intro.cover.winfo_exists())
        self.pump()                                     # and nothing of it comes back
        self.assertEqual(len(self.win.root.winfo_children()), children)

    def test_a_click_or_a_key_ends_the_intro_early(self):
        intro = self.win.play_intro(intro_zip(frames=60, fps=10))           # six seconds, on the real clock
        self.assertTrue(self.pump(lambda: intro.shown >= 1, 3))             # the second picture, 0.1 s in
        self.assertFalse(intro.over)
        self.assertGreaterEqual(intro.shown, 1)
        intro.skip(types.SimpleNamespace())             # what a click and a key press both call
        self.assertTrue(intro.over)
        self.assertIsNone(self.win.intro)
        self.assertFalse(intro.cover.winfo_exists())
        self.pump()
        self.win.play_intro(intro_zip(frames=60, fps=10))                   # and closing the window while one plays
        self.pump()                                                         # (tearDown closes it) is no problem

    def test_a_missing_or_damaged_intro_is_left_out(self):
        children = len(self.win.root.winfo_children())
        before = len(self.app.log.recent)
        not_a_zip = Path(tempfile.mkdtemp()) / "intro.zip"
        not_a_zip.write_bytes(b"this is not a zip file")
        for path in (Path(tempfile.mkdtemp()) / "nothing.zip", not_a_zip, intro_zip(spoil="json"),
                     intro_zip(frames=700),             # more pictures than an intro may have
                     intro_zip(frames=40, fps=2)):      # twenty seconds: too long
            self.assertIsNone(self.win.play_intro(path))
            self.assertIsNone(self.win.intro)
        said = [line["text"] for line in list(self.app.log.recent)[before:]]
        self.assertEqual(len(said), 5)
        self.assertTrue(all("PostHawk works without it" in words for words in said), said)
        self.assertEqual(len(self.win.root.winfo_children()), children)      # nothing is left over the window
        clock = Clock()                                 # a picture that turns out bad ends the intro there
        intro = self.win.play_intro(intro_zip(frames=6, fps=30, spoil="png"), clock=clock)
        intro.tick()
        clock.now += 0.04
        intro.tick()
        self.assertEqual(intro.shown, 1)
        clock.now += 0.04
        intro.tick()
        self.assertTrue(intro.over)
        self.assertIsNone(self.win.intro)
        self.assertEqual(len(self.win.root.winfo_children()), children)

    def test_posthawks_own_intro(self):
        path = ROOT / "assets" / "intro.zip"
        self.assertLess(path.stat().st_size, 9_000_000)
        with zipfile.ZipFile(path) as z:
            pictures = sorted(n for n in z.namelist() if n.endswith(".png"))
            self.assertEqual(pictures, [f"{i:03d}.png" for i in range(120)])
            self.assertEqual(sorted(z.namelist()), sorted(pictures + ["intro.json"]))
            self.assertEqual(json.loads(z.read("intro.json"))["fps"], 24)   # 120 pictures, 24 a second: 5 seconds
            for name in pictures:
                raw = z.read(name)
                self.assertEqual(raw[:8], b"\x89PNG\r\n\x1a\n", name)
                parts = png_chunks(raw)
                width, height, depth, kind, _, _, interlace = struct.unpack(">IIBBBBB", parts[0][1])
                self.assertEqual((width, height, depth, interlace), (480, 480, 8, 0), name)
                self.assertIn(kind, (2, 3), name)       # plain colour, or up to 256 colours: Tk reads both
                self.assertLessEqual({k for k, _ in parts}, {b"IHDR", b"PLTE", b"IDAT", b"IEND"}, name)
            for name in (pictures[0], pictures[-1]):    # it comes out of black and goes back into black
                palette = dict(png_chunks(z.read(name)))[b"PLTE"]
                self.assertEqual(set(palette), {0}, name)
        clock = Clock()                                 # and the window plays it: the start, the middle, the end
        intro = self.win.play_intro(clock=clock)
        self.assertIsNotNone(intro)
        self.assertEqual((intro.frames.count, intro.frames.seconds), (120, 5.0))
        self.assertEqual((intro.frames.width, intro.frames.height), (480, 480))
        intro.tick()
        clock.now += 2.5
        intro.tick()
        self.assertEqual(intro.shown, 60)
        clock.now += 2.45
        intro.tick()
        self.assertEqual(intro.shown, 118)
        clock.now += 0.06
        intro.tick()
        self.assertTrue(intro.over)
        self.assertIsNone(self.win.intro)

    def test_the_intro_has_a_switch_in_settings(self):
        settings = self.app.settings
        self.assertIs(settings.get("intro"), True)
        self.assertTrue(Window.intro_wanted(settings, hidden=False))
        self.assertFalse(Window.intro_wanted(settings, hidden=True))        # --check and the tests
        self.win.show_page("settings")
        self.win.setting_controls["intro"].invoke()
        self.assertIs(settings.get("intro"), False)
        self.assertFalse(Window.intro_wanted(settings, hidden=False))
        self.win.setting_controls["intro"].invoke()
        self.assertTrue(Window.intro_wanted(settings, hidden=False))

    def test_the_log_page_shows_each_platforms_stream_log(self):
        w = self.win
        w.show_page("log")
        logs = self.app.paths.logs
        (logs / "stream_youtube.log").write_text(
            "\n===== 2026-11-17 00:20:24 going live on YouTube =====\n00:20:24 Asked for: a.rtmps.youtube.com/live2\n"
            "00:20:30 YouTube said: onStatus NetStream.Publish.Start - Publishing.\n"
            "00:20:40 PROBLEM: no keyframe went out in this time. Sent 4,700 kbps.\n", encoding="utf-8")
        (logs / "stream_youtube.flv").write_bytes(b"FLV" + bytes(2_500_000))
        w.log_choice.pick("youtube")
        self.assertEqual(w.log_view, "youtube")
        shown = w.stream_feed.text()
        self.assertIn("YouTube said: onStatus NetStream.Publish.Start", shown)
        self.assertIn("PROBLEM: no keyframe went out", shown)
        note = w.log_note.cget("text")
        self.assertIn("logs/stream_youtube.log", note)
        self.assertIn("logs/stream_youtube.flv (2.5 MB)", note)
        self.assertEqual(w.stream_feed.winfo_manager(), "pack")
        with open(logs / "stream_youtube.log", "a", encoding="utf-8") as f:     # it follows the file while shown
            f.write("00:20:50 Sent 4,600 kbps, 30.0 pictures/s.\n")
        w._every_second()
        self.assertIn("Sent 4,600 kbps", w.stream_feed.text())
        w.log_choice.pick("kick")
        self.assertIn("Nothing sent to Kick yet", w.stream_feed.text())
        self.assertNotIn("stream_kick.flv", w.log_note.cget("text"))
        w.log_choice.pick("all")
        self.assertEqual(w.log_feed.winfo_manager(), "pack")
        self.assertEqual(w.stream_feed.winfo_manager(), "")

    def test_every_page_opens(self):
        for key, _ in PAGES:
            self.win.show_page(key)
            self.pump()
            self.assertEqual(self.win.page, key)
        self.assertIn("Quick start", self.win.help_feed.text())
        self.assertIn("started", self.win.log_feed.text())
        self.assertIn("guard is on", self.win.net_feed.text())

    # ---- the Studio ------------------------------------------------------------------
    def test_studio_page_switches_scenes_and_shows_the_preview(self):
        w, s = self.win, self.win.studio
        w.show_page("studio")
        self.pump()
        self.assertEqual([s.scene_buttons[x["id"]].cget("text") for x in self.app.scenes["scenes"]],
                         ["Starting soon", "Live", "Be right back", "Ending"])
        self.assertFalse(s.preview.live, "the Studio is off: the layers of the scene are outlined")
        heard = self.app.bus.mailbox("test", ["studio.scenes"])
        ending = self.app.scenes["scenes"][3]["id"]
        s.show_scene(ending)
        self.assertEqual((self.app.scenes["active"], s.scene_buttons[ending].style), (ending, "main"))
        topic, data = heard.get(2)
        self.assertEqual((topic, data["active"]), ("studio.scenes", ending), "the Studio plugin is told")
        kept = json.loads((self.app.paths.data / "scenes.json").read_text(encoding="utf-8"))
        self.assertEqual(kept["active"], ending)

        self.app.bus.publish("ui.studio.preview", {"png": tiny_png(640, 360), "w": 640, "h": 360})
        self.app.bus.publish("ui.studio.state", {"words": "Showing \"Ending\". No VTube Studio layer in this scene."})
        self.assertTrue(self.pump(lambda: s.preview.live and w.show_preview.live))
        self.assertEqual((s.preview.photo.width(), s.preview.photo.height()), (640, 360))
        self.assertEqual(w.show_preview.shown.width(), 320, "half size on the Show page")
        self.assertIn("No VTube Studio layer", s.words.cget("text"))
        self.app.bus.publish("ui.studio.preview", None)                 # the Studio stopped
        self.assertTrue(self.pump(lambda: not s.preview.live and not w.show_preview.live))

    def test_studio_editor_drag_to_move_and_resize(self):
        s = self.win.studio
        self.win.show_page("studio")
        f = 640 / 1920
        chat = next(x for x in scenes.active(self.app.scenes)["layers"] if x["kind"] == "chat")
        s.press(mouse((chat["x"] + 50) * f, (chat["y"] + 50) * f))
        self.assertEqual(s.selected, chat["id"], "a click picks the layer on top at that spot")
        self.assertIn("lines", s.inputs, "and its settings show")
        s.drag_to(mouse((chat["x"] + 50) * f - 30, (chat["y"] + 50) * f + 15))
        self.app.bus.publish("ui.studio.preview", {"png": tiny_png(640, 360), "w": 640, "h": 360})
        self.assertTrue(self.pump(lambda: s.preview.live))
        box = s.preview.canvas.coords(s.preview.chosen[0])
        self.assertEqual([round(v) for v in box[:2]], [round((chat["x"] - 90) * f), round((chat["y"] + 45) * f)],
                         "a new picture arriving while dragging keeps the box where the drag has it")
        s.release(mouse(0, 0))
        moved = s.layer()
        self.assertEqual((moved["x"], moved["y"], moved["w"]), (chat["x"] - 90, chat["y"] + 45, chat["w"]))
        kept = json.loads((self.app.paths.data / "scenes.json").read_text(encoding="utf-8"))
        self.assertIn(moved, scenes.active(kept)["layers"], "kept at once")

        s.press(mouse(60, 160))                                         # only VTube Studio is there
        self.assertEqual(s.layer()["kind"], "vtube")
        s.press(mouse(638, 358))                                        # its corner: change its size
        s.drag_to(mouse(538, 340))
        s.release(mouse(0, 0))
        self.assertEqual((s.layer()["w"], s.layer()["h"]), (1620, 911), "VTube Studio keeps its shape")
        s.press(mouse(540, 304))
        s.drag_to(mouse(560, 330, state=1))                             # Shift: stretch freely
        s.release(mouse(0, 0))
        self.assertEqual((s.layer()["w"], s.layer()["h"]), (1680, 989))
        s.press(mouse(5, 5))
        s.drag_to(mouse(8, 9))
        s.release(mouse(0, 0))
        self.assertEqual((s.layer()["x"], s.layer()["y"]), (0, 0), "it snaps to the corner")

    def test_studio_editor_layers_and_their_settings(self):
        s = self.win.studio
        self.win.show_page("studio")
        before = len(scenes.active(self.app.scenes)["layers"])
        s.add_layer("text")
        layers = scenes.active(self.app.scenes)["layers"]
        self.assertEqual((len(layers), layers[-1]["id"], layers[-1]["kind"]), (before + 1, s.selected, "text"))
        s.inputs["text"][1].put("Hello moths")
        s.inputs["size"][1].put("90000")
        s.inputs["color"][1].put("not a colour")
        s.inputs["x"][1].put("abc")
        s.save_layer()
        got = s.layer()
        self.assertEqual((got["text"], got["size"], got["color"], got["x"]), ("Hello moths", 400, "#ffffff", 160))
        self.assertIn("was not a number", s.form_note.cget("text"))
        s.pick_colour("color", "#FF8800")
        self.assertEqual(s.layer()["color"], "#ff8800")
        s.move(-1)
        self.assertEqual(scenes.active(self.app.scenes)["layers"][-2]["id"], s.selected, "one down")
        s.toggle()
        self.assertFalse(s.layer()["visible"])
        self.assertIn("hidden", s.layer_rows[s.selected].cget("text"))
        self.assertEqual(s.layer_buttons["hide"].cget("text"), "Show")
        s.toggle()
        first = s.selected
        s.duplicate()
        self.assertNotEqual(s.selected, first)
        self.assertEqual(len(scenes.active(self.app.scenes)["layers"]), before + 2)
        s.remove()
        self.assertEqual((s.selected, len(scenes.active(self.app.scenes)["layers"])), (None, before + 1))

        s.add_layer("image")
        picture = Path(tempfile.mkdtemp()) / "moth.png"
        picture.write_bytes(base64.b64decode(tiny_png(200, 100)))
        s.choose_picture(str(picture))
        self.assertEqual((s.layer()["path"], s.layer()["w"], s.layer()["h"]), (str(picture), 640, 320),
                         "the height follows the picture's shape")

    def test_studio_editor_pngtuber_layer(self):
        s = self.win.studio
        self.win.show_page("studio")
        s.add_layer("pngtuber")
        self.assertEqual(s.layer()["kind"], "pngtuber")
        self.assertIn("quiet and speaking pictures", s.note.cget("text"))
        for key in ("quiet", "speaking", "sound", "threshold_db", "dim", "change_ms", "blur", "hop"):
            self.assertIn(key, s.inputs)
        folder = Path(tempfile.mkdtemp())
        quiet, speaking = folder / "quiet.png", folder / "speaking.png"
        quiet.write_bytes(base64.b64decode(tiny_png(100, 150)))
        speaking.write_bytes(base64.b64decode(tiny_png(150, 150)))
        s.choose_picture(str(quiet), key="quiet")
        self.assertEqual((s.layer()["quiet"], s.layer()["w"], s.layer()["h"]), (str(quiet), 480, 720),
                         "the height follows the quiet picture's shape")
        s.choose_picture(str(speaking), key="speaking")
        self.assertEqual((s.layer()["speaking"], s.layer()["h"]), (str(speaking), 720), "and stays for the other")
        s.inputs["sound"][1].set("mic")
        s.inputs["hop"][1].put("0")
        s.save_layer()
        self.assertEqual((s.layer()["sound"], s.layer()["hop"], s.layer()["quiet"]), ("mic", 0, str(quiet)))

    def test_studio_editor_kaliburofkuda_layer_and_opening_it(self):
        import socket
        s = self.win.studio
        self.win.show_page("studio")
        self.assertNotIn("rig", self.win.pages, "no rig builder of its own any more: KaliburOfKuda has its own")
        started = []
        self.win.spawn = lambda cmd, **kw: started.append((cmd, kw))
        self.win.kalibur_connect = lambda: socket.create_connection(("127.0.0.1", 9), timeout=0.2)   # nobody there
        folder = Path(tempfile.mkdtemp()) / "KaliburOfKuda2d"
        folder.mkdir()
        (folder / "start_kalibur.py").write_text("# stand-in\n", encoding="utf-8")
        s.add_layer("kalibur")
        self.assertEqual(s.layer()["kind"], "kalibur")
        self.assertIn("press Open KaliburOfKuda", s.note.cget("text"))
        for key in ("sender", "port", "sound", "threshold_db", "look_x", "look_y"):
            self.assertIn(key, s.inputs)
        for key in ("rig", "motion", "fade"):
            self.assertNotIn(key, s.inputs)
        s.open_kalibur(str(folder))
        self.assertEqual(started[0][0][1:], [str(folder / "start_kalibur.py"), "--connect"])
        self.assertIn("Starting KaliburOfKuda, with Spout2 and Other programs on", s.note.cget("text"))
        self.assertEqual(self.app.settings.get("kalibur_folder"), str(folder), "remembered for next time")
        s.open_kalibur()
        self.assertEqual(len(started), 2, "found again from the setting")
        s.inputs["port"][1].put("47900")
        s.inputs["sender"][1].put("Her")
        s.save_layer()
        self.assertEqual((s.layer()["port"], s.layer()["sender"]), (47900, "Her"))
        s.add_layer("chat")
        art = Path(tempfile.mkdtemp()) / "badge.png"
        art.write_bytes(base64.b64decode(tiny_png(64, 64)))
        before = s.layer()["h"]
        s.choose_picture(str(art), key="badge_kick")
        self.assertEqual((s.layer()["badge_kick"], s.layer()["badges"], s.layer()["h"]), (str(art), "pictures", before),
                         "a badge picture switches badges to pictures and leaves the layer's size alone")
        self.assertIn("Badge picture chosen", s.note.cget("text"))

    def test_studio_go_live_and_end_stream(self):
        s = self.win.studio
        self.win.show_page("studio")
        heard = self.app.bus.mailbox("test", ["studio.golive"])
        s.live_button.invoke()
        self.assertIn("Start the show first", s.live_words.cget("text"))
        self.assertIsNone(heard.get_nowait(), "nothing to send while the Studio is not running")
        self.app.bus.publish("ui.studio.preview", {"png": tiny_png(640, 360), "w": 640, "h": 360})
        self.assertTrue(self.pump(lambda: s.preview.live))
        s.live_button.invoke()
        self.assertEqual(heard.get(2), ("studio.golive", {"on": True}))
        self.app.bus.publish("ui.studio.live", {"live": True, "on": ["Kick"],
                                                "words": "LIVE 0:00:05. Encoder: encoding...\nKick: live, 6,000 kbps."})
        self.assertTrue(self.pump(lambda: s.is_live))
        self.assertEqual((s.live_button.cget("text"), s.live_button.style), ("End stream", "danger"))
        self.assertIn("Kick: live, 6,000 kbps.", s.live_words.cget("text"))
        self.assertEqual(s.reconnects.winfo_children(), [], "no platform list: no Reconnect buttons")
        reconnect = self.app.bus.mailbox("test2", ["studio.reconnect"])
        self.app.bus.publish("ui.studio.live", {"live": True, "on": ["Kick"], "platforms": ["Kick", "YouTube"],
                                                "words": "LIVE 0:00:07. Encoder: encoding..."})
        self.assertTrue(self.pump(lambda: len(s.reconnects.winfo_children()) == 2))
        buttons = s.reconnects.winfo_children()
        self.assertEqual([b.cget("text") for b in buttons], ["Reconnect Kick", "Reconnect YouTube"])
        buttons[1].invoke()
        self.assertEqual(reconnect.get(2), ("studio.reconnect", {"name": "YouTube"}))
        self.assertIn("Reconnecting YouTube", s.live_words.cget("text"))
        s.live_button.invoke()
        self.assertEqual(heard.get(2), ("studio.golive", {"on": False}))
        self.app.bus.publish("ui.studio.live", {"live": False, "words": "Not live. The stream ended: you ended it."})
        self.assertTrue(self.pump(lambda: not s.is_live))
        self.assertEqual(s.reconnects.winfo_children(), [], "the Reconnect buttons go when the stream ends")
        self.assertEqual((s.live_button.cget("text"), s.live_button.style), ("Go live", "main"))
        self.assertIn("you ended it", s.live_words.cget("text"))

    def test_studio_screen_or_window_layer(self):
        s = self.win.studio
        self.win.show_page("studio")
        old = desktop.available, desktop.screens, desktop.windows
        desktop.available = lambda: True
        desktop.screens = lambda: [desktop.Screen(1, 0, 0, 2560, 1440, True, 101),
                                   desktop.Screen(2, 2560, 0, 1080, 1920, False, 102)]
        desktop.windows = lambda: [desktop.Window(201, "Minecraft 1.21", "javaw.exe", 1600, 1000)]
        try:
            s.add_layer("capture")
            self.assertEqual((s.layer()["kind"], s.layer()["source"]), ("capture", "screen"))
            self.assertEqual(s.inputs["source"][1].get(), "screen")
            s.choose_source()
            shown = [w.cget("text") for w in s.form.winfo_children()]
            self.assertIn("Screen 1: 2560x1440 (main)", shown)
            self.assertIn("Minecraft 1.21   (javaw.exe)", shown)
            s.cancel_pick()
            self.assertIn("source", s.inputs, "Cancel: the settings again")
            s.choose_source()
            button = next(w for w in s.form.winfo_children() if w.cget("text").startswith("Minecraft"))
            button.invoke()
            got = s.layer()
            self.assertEqual((got["source"], got["window"], got["w"], got["h"]), ("window", "Minecraft 1.21", 1280, 800),
                             "the window, with the layer's height fitted to its shape")
            self.assertIn("Minecraft", s.note.cget("text"))
            s.choose_source()
            next(w for w in s.form.winfo_children() if w.cget("text").startswith("Screen 2")).invoke()
            got = s.layer()
            self.assertEqual((got["source"], got["screen"], got["h"]), ("screen", 2, 2276), "a standing screen")
            s.inputs["window"][1].put("craft")
            s.save_layer()
            self.assertEqual((s.layer()["window"], s.layer()["source"]), ("craft", "screen"))
        finally:
            desktop.available, desktop.screens, desktop.windows = old

    def test_studio_sound_mixer(self):
        s, app = self.win.studio, self.app
        self.win.show_page("studio")
        heard = app.bus.mailbox("test", ["studio.sound"])
        rows = s.sound_rows
        on_disk = lambda: json.loads((app.paths.data / "scenes.json").read_text(encoding="utf-8"))["sound"]  # noqa: E731
        self.assertEqual(list(rows), ["mic", "voice", "desktop", "program", "master"])
        self.assertEqual([rows[k]["switch"].get() for k in ("mic", "voice", "desktop", "program")],
                         [True, True, True, False])
        self.assertIn("meters move while the show is on", s.sound_problem.cget("text"))

        fader = rows["desktop"]["fader"]
        fader._press(mouse(4 + 172 * 0.25, 20))                             # dragged to a quarter: 50 %
        self.assertEqual(heard.get(2)[1]["desktop"]["volume"], 50, "heard at once while it moves")
        self.assertEqual(on_disk()["desktop"]["volume"], 100, "kept only once it is let go")
        fader._release(mouse(4 + 172 * 0.25, 20))
        self.assertEqual((on_disk()["desktop"]["volume"], rows["desktop"]["value"].cget("text")), (50, "50%"))
        fader._wheel(types.SimpleNamespace(delta=120))
        self.assertEqual((on_disk()["desktop"]["volume"], fader.get()), (55, 55), "the wheel: 5 % at a time")

        rows["voice"]["switch"].invoke()
        self.assertFalse(on_disk()["voice"]["on"])

        rows["mic"]["more"].invoke()
        self.assertEqual(sorted(rows["mic"]["inputs"]), ["delay_ms", "device", "gate", "gate_db"])
        rows["mic"]["inputs"]["device"].put("Headset")
        rows["mic"]["inputs"]["gate"].invoke()
        rows["mic"]["inputs"]["gate_db"].put("-50")
        rows["mic"]["inputs"]["delay_ms"].put("soon")
        s.save_more("mic")
        mic = on_disk()["mic"]
        self.assertEqual((mic["device"], mic["gate"], mic["gate_db"], mic["delay_ms"]), ("Headset", True, -50, 0))
        self.assertIn("Delay (milliseconds, 0 to 1000)\" was not a number", rows["mic"]["more_note"].cget("text"))
        rows["mic"]["more"].invoke()
        self.assertEqual((rows["mic"]["inputs"], rows["mic"]["more"].cget("text")), ({}, "More"), "Less: closed")

        old = desktop.available, desktop.windows, desktop.process_id
        desktop.available = lambda: True
        desktop.windows = lambda: [desktop.Window(301, "Wuthering Waves", "Client-Win64-Shipping.exe", 1920, 1080),
                                   desktop.Window(302, "A window with no program", "", 800, 600),
                                   desktop.Window(303, "PostHawk", "pythonw.exe", 1180, 780)]
        desktop.process_id = lambda handle: os.getpid() if handle == 303 else 4242
        try:
            rows["program"]["switch"].invoke()                              # nothing chosen yet: the chooser opens
            shown = words_in(rows["program"]["extra"])
            self.assertIn("Wuthering Waves   (Client-Win64-Shipping.exe)", shown)
            self.assertNotIn("A window with no program", shown, "only windows whose program is known")
            self.assertNotIn("PostHawk   (pythonw.exe)", shown, "not PostHawk itself: its voice has its own slider")
            next(w for w in rows["program"]["extra"].winfo_children()
                 if w.winfo_class() == "Label" and w.cget("text").startswith("Wuthering")).invoke()
        finally:
            desktop.available, desktop.windows, desktop.process_id = old
        program = on_disk()["program"]
        self.assertEqual((program["on"], program["exe"], program["title"]),
                         (True, "Client-Win64-Shipping.exe", "Wuthering Waves"))
        self.assertTrue(rows["program"]["switch"].get())
        self.assertIn("Chosen: Wuthering Waves   (Client-Win64-Shipping.exe)", words_in(rows["program"]["extra"]))

        app.bus.publish("ui.studio.sound", {"levels": {"mic": [-6.0, -9.0], "voice": None, "desktop": [-0.4, -3.0],
                                                       "program": [-20.0, -24.0]},
                                            "master": [-5.0, -8.0],
                                            "notes": {"mic": "Headset (LE-HS012 Basic)", "voice": "off",
                                                      "desktop": "everything you hear, without PostHawk's own voice",
                                                      "program": "desktop sound already has it: switch desktop sound "
                                                                 "off to use this one"}})
        self.assertTrue(self.pump(lambda: rows["mic"]["note"].cget("text") == "Headset (LE-HS012 Basic)"))
        self.assertEqual(s.sound_problem.cget("text"), "")
        self.assertEqual(rows["desktop"]["fader"].itemcget(rows["desktop"]["fader"]._bar, "fill"), self.win.theme.bad,
                         "red at the top")
        self.assertEqual(rows["mic"]["fader"].itemcget(rows["mic"]["fader"]._bar, "fill"), self.win.theme.good)
        app.bus.publish("ui.studio.sound", {"problem": "The sound mixer could not start: numpy is missing"})
        self.assertTrue(self.pump(lambda: "numpy is missing" in s.sound_problem.cget("text")))
        app.bus.publish("ui.studio.sound", None)                            # the Studio stopped
        self.assertTrue(self.pump(lambda: "meters move while the show is on" in s.sound_problem.cget("text")))

    def test_studio_editor_scenes(self):
        s = self.win.studio
        self.win.show_page("studio")
        s.new_scene()
        data = self.app.scenes
        self.assertEqual((len(data["scenes"]), scenes.active(data)["name"]), (5, "Scene 5"))
        s.scene_name.put("Moth hour")
        s.rename_scene()
        self.assertEqual(scenes.active(self.app.scenes)["name"], "Moth hour")
        s.copy_scene()
        copy, model = scenes.active(self.app.scenes), self.app.scenes["scenes"][4]
        self.assertEqual(copy["name"], "Moth hour copy")
        self.assertEqual(len(copy["layers"]), len(model["layers"]))
        self.assertNotEqual(copy["layers"][0]["id"], model["layers"][0]["id"])
        s.delete_scene()
        self.assertEqual((len(self.app.scenes["scenes"]), s.delete_button.cget("text")), (6, "Click again to delete"))
        s.delete_scene()
        self.assertEqual(len(self.app.scenes["scenes"]), 5)
        self.assertEqual(s.delete_button.cget("text"), "Delete scene")
        while len(self.app.scenes["scenes"]) > 1:
            s.delete_scene()
            s.delete_scene()
        s.delete_scene()
        self.assertIn("last scene", s.note.cget("text"))

    # ---- the show --------------------------------------------------------------------
    def test_rehearsal_from_the_buttons_through_to_the_reply(self):
        w = self.win
        w.reh_name.put("Ana")
        w.reh_text.put("hello there")
        w.reh_buttons["chat"].invoke()
        w.reh_name.put("Sam")
        w.reh_text.put("love the stream")
        w.reh_buttons["donation"].invoke()
        self.assertTrue(self.pump(lambda: "Sam donated $5.00" in w.up_next.text()))
        self.assertIn("1.  Sam donated $5.00: love the stream", w.up_next.text())
        self.assertIn("Regular chat waiting: 1", w.up_next.text())
        w.reh_text.put("Hana, are you ready?")
        w.reh_buttons["creator"].invoke()                   # as if said on the microphone
        self.assertTrue(self.pump(lambda: "You (mic), waiting: 1" in w.up_next.text()), w.up_next.text())
        w.reh_text.put("love the stream")
        self.assertIn("Ana: hello there", w.chat_feed.text())
        self.assertIn("★ Sam donated $5.00", w.chat_feed.text())
        self.assertIn("Collected", w.hint.cget("text"))
        self.assertEqual(w.on_air.text(), "", "nothing is said while the show is off")

        w.main_button.invoke()
        self.assertTrue(self.pump(lambda: "Hey Ana" in w.on_air.text() or "Good to see you, Ana" in w.on_air.text()
                                  or "Hi Ana" in w.on_air.text()), w.on_air.text())
        air = w.on_air.text()
        self.assertLess(air.index("Answering:  Sam donated"), air.index("Answering:  Ana:"),
                        "the donation must be answered before the chat message that came first")
        self.assertLess(air.index("Answering:  You (mic): Hana, are you ready?"), air.index("Answering:  Ana:"),
                        "you come before regular chat")
        self.assertIn("Thank you so much, Sam!", air)
        self.assertIn("LIVE", w.show_words.cget("text"))
        self.assertEqual(w.main_button.cget("text"), "Pause")

        w.main_button.invoke()
        self.assertTrue(self.pump(lambda: w.state == "paused"))
        self.assertEqual(w.main_button.cget("text"), "Resume")
        w.main_button.invoke()
        self.assertTrue(self.pump(lambda: w.state == "live"))
        w.end_button.invoke()
        self.assertTrue(self.pump(lambda: w.state == "off"))
        self.assertEqual(w.main_button.cget("text"), "Start the show")

    def test_five_gifts_show_up_as_one_line(self):
        w = self.win
        w.reh_name.put("Kim")
        w.reh_buttons["gift_sub"].invoke()
        self.assertTrue(self.pump(lambda: "Kim gifted 5 subs" in w.up_next.text()))
        self.assertEqual(w.up_next.text().count("Kim gifted"), 1)
        w.reh_buttons["raid"].invoke()
        w.reh_buttons["sub"].invoke()
        self.assertTrue(self.pump(lambda: "3.  Kim subscribed" in w.up_next.text()), w.up_next.text())

    def test_stop_everything_button(self):
        w = self.win
        w.show_page("internet")
        self.app.wall = WallUp()                # the funnel opens only while the outer wall is up
        self.app.funnel.gate = self.app.wall.ready
        w.funnel_button.invoke()
        self.assertTrue(self.pump(lambda: self.app.funnel.is_open))
        self.assertTrue(self.pump(lambda: "OPEN" in w.net_words.cget("text")))
        w.main_button.invoke()
        self.assertTrue(self.pump(lambda: w.state == "live"))
        w.stop_button.invoke()
        self.assertTrue(self.pump(lambda: w.state == "off"))
        self.assertFalse(self.app.funnel.is_open)
        self.assertIn("CLOSED", w.net_words.cget("text"))
        self.assertTrue(self.pump(lambda: "STOP EVERYTHING" in w.log_feed.text()))

    # ---- plugins ----------------------------------------------------------------------
    def test_plugins_page_switches_and_settings(self):
        w = self.win
        w.show_page("plugins")
        self.assertEqual(shipped(w.plugin_rows), ["creator_mic", "edge_voice", "elevenlabs_voice", "kick_chat", "kokoro_voice", "llama_brain", "piper_voice", "placeholder_brain",
                                                 "practice_chat", "screen_vision", "studio", "twitch_chat", "vtube_studio",
                                                 "windows_voice",
                                                 "word_filter", "youtube_chat"])
        row = w.plugin_rows["practice_chat"]
        self.assertFalse(row["switch"].get())
        self.assertEqual(row["status"].cget("text"), "off")
        self.assertIn("plugged in", w.plugin_rows["placeholder_brain"]["status"].cget("text"))

        row["switch"].invoke()
        self.assertTrue(self.pump(lambda: self.app.plugins.enabled("practice_chat")))
        self.pump()
        self.assertIn("plugged in", row["status"].cget("text"))

        w._toggle_form("practice_chat", row["switch"].master.master, self.app.plugins.infos["practice_chat"].fields)
        self.assertEqual(sorted(row["fields"]), ["seconds_between", "special_every"])
        row["fields"]["seconds_between"].put("2")
        row["fields"]["special_every"].put("9999")
        row["save"].invoke()
        self.assertEqual(self.app.plugins.values("practice_chat"), {"seconds_between": 2, "special_every": 100})
        self.assertEqual(row["fields"]["special_every"].value(), "100", "the form shows what was really saved")

        w.main_button.invoke()
        self.assertTrue(self.pump(lambda: "running" in row["status"].cget("text")
                                  and "running" in w.plugin_rows["placeholder_brain"]["status"].cget("text")))
        self.assertTrue(self.pump(lambda: "[practice]" in w.chat_feed.text(), 8))
        row["switch"].invoke()
        self.assertTrue(self.pump(lambda: row["status"].cget("text") == "off"))

    def test_look_for_new_plugins_rebuilds_the_page(self):
        w = self.win
        w.show_page("plugins")
        old = w.plugin_rows["word_filter"]["status"]
        w.rescan_plugins()
        self.pump()
        self.assertIsNot(w.plugin_rows["word_filter"]["status"], old)
        self.app.bus.publish("plugin", {"id": "word_filter", "state": "off", "message": ""})
        self.pump()                             # a late message must not touch the old, destroyed row

    def test_plugins_page_puts_each_platforms_stream_and_chat_together(self):
        w = self.win
        w.show_page("plugins")
        self.assertEqual(list(w.platform_cards), ["kick", "twitch", "youtube"])
        self.assertEqual(w.chat_platform, {"kick_chat": "kick", "twitch_chat": "twitch", "youtube_chat": "youtube"})
        self.assertEqual(sorted(w.stream_rows), ["studio:kick", "studio:twitch", "studio:youtube"])
        kick, stream = w.platform_cards["kick"], w.stream_rows["studio:kick"]
        self.assertEqual((kick["switch"].get(), kick["words"].cget("text")), (False, "off"))

        kick["switch"].invoke()                                     # the platform's switch: stream and chat together
        self.assertTrue(self.app.plugins.values("studio")["kick_on"])
        self.assertTrue(self.pump(lambda: self.app.plugins.enabled("kick_chat")))
        self.pump()
        self.assertEqual((kick["switch"].get(), kick["words"].cget("text")), (True, "stream and chat"))
        self.assertIn("Studio plugin is off", stream["status"].cget("text"), "it says why nothing would be sent")

        stream["switch"].invoke()                                   # the chat, without going live
        self.assertFalse(self.app.plugins.values("studio")["kick_on"])
        self.assertEqual((kick["switch"].get(), kick["words"].cget("text")), (False, "chat only"))
        w.plugin_rows["kick_chat"]["switch"].invoke()
        self.assertTrue(self.pump(lambda: not self.app.plugins.enabled("kick_chat")))
        self.assertEqual(kick["words"].cget("text"), "off")
        w.stream_rows["studio:twitch"]["switch"].invoke()           # a stream, without reading its chat
        self.assertEqual(w.platform_cards["twitch"]["words"].cget("text"), "stream only")
        self.assertFalse(self.app.plugins.enabled("twitch_chat"))
        self.app.set_plugin("studio", True)
        self.assertTrue(self.pump(lambda: "Go live" in w.stream_rows["studio:twitch"]["status"].cget("text")))

        w.toggle_settings("studio:twitch")                          # each platform's own settings, under its stream
        twitch = w.stream_rows["studio:twitch"]
        self.assertEqual(list(twitch["fields"]), ["twitch_key", "twitch_test", "twitch_server"])
        twitch["fields"]["twitch_test"].set(True)
        twitch["save"].invoke()
        self.assertTrue(self.app.plugins.values("studio")["twitch_test"])
        w.toggle_settings("studio")                                 # and the Studio's own form, without them
        own = w.plugin_rows["studio"]["fields"]
        self.assertIn("encoder", own)
        self.assertEqual([k for k in own if k.split("_")[0] in ("kick", "twitch", "youtube")], [])

    def test_a_page_the_window_has_not_sized_is_held_at_one_width(self):
        """2026-12-03: this group got stuck in 4 runs of 30 on the test PC. The checks' window is never put on the
        screen, so a page was never told its width and took whatever its paragraphs asked for; they asked for
        a width that depended on how they were wrapped, and were wrapped to the width they got: 802 and 832
        pixels in turn, for as long as anyone looked."""
        from posthawk.widgets import COUNTS, FitScroller, Scroller
        w = self.win

        def told(width, height):
            return type("E", (), {"width": width, "height": height, "x": 0, "y": 0})()

        def wide(page):
            return int(float(page.canvas.itemcget(page._window, "width") or 0))
        for kind in (FitScroller, Scroller):
            page = kind(w.root, w.theme)
            page.body.winfo_reqwidth = lambda: 834
            page.body.winfo_reqheight = lambda: 300
            held = COUNTS["held"]
            page._body_changed(told(834, 300))                  # its contents were laid out: no window size yet
            self.assertEqual((wide(page), COUNTS["held"] - held), (834, 1), kind.__name__)
            page.body.winfo_reqwidth = lambda: 864              # they ask for another width now: it is not given
            page._body_changed(told(834, 320))
            page._canvas_changed(told(1, 1))
            if kind is FitScroller:
                page.fit()
            self.assertEqual((wide(page), COUNTS["held"] - held), (834, 1), "held once, and it stays")
            page._canvas_changed(told(700, 500))                # the window says how big it is: that is used
            self.assertEqual(wide(page), 700)
            page._canvas_changed(told(1, 1))                    # made tiny for a moment (minimised): left as it was
            page._body_changed(told(700, 500))
            self.assertEqual((wide(page), COUNTS["held"] - held), (700, 1))
            page.destroy()

    def test_every_page_comes_to_rest(self):
        """Each page is shown and left alone: after a moment the window's own size-answering code must have
        nothing more to do. A page going round in circles answers thousands of size changes a second (and with
        the real window toolkit this check then never finishes, and the report says where)."""
        from posthawk.widgets import COUNTS
        w = self.win
        for key in w.pages:
            w.show_page(key)
            self.pump()
            self.pump()
            before = COUNTS["rewraps"] + COUNTS["fits"]
            self.pump()
            self.assertLess(COUNTS["rewraps"] + COUNTS["fits"] - before, 60, f"the {key} page is still shifting")
        for key, page in w.fits.items():
            w.show_page(key)
            self.pump()
            width = int(float(page.canvas.itemcget(page._window, "width") or 0))
            self.assertGreater(width, 1, f"the {key} page has a width of its own, not whatever its contents ask")

    def test_every_page_scrolls_when_the_window_is_too_short(self):
        w = self.win
        self.assertEqual(sorted(w.fits), ["help", "internet", "log", "show", "studio"],
                         "the other three pages (Character, Plugins, Settings) already scroll on their own")
        self.assertEqual(sorted(w.scrollers), ["character", "plugins", "settings", "studio"])
        page = w.fits["internet"]
        # what the Internet page needs is said here, so the check is the same on the stand-in window toolkit and on
        # the real one (where the real page's own height would be asked instead)
        page.body.winfo_reqheight = lambda: 900
        for window, tall in ((1200, 1200), (500, 900)):  # a tall screen: it fills; a short one: it scrolls
            page._canvas_changed(type("E", (), {"width": 800, "height": window})())
            self.assertEqual(int(float(page.canvas.itemcget(page._window, "height"))), tall)
            region = page.canvas.cget("scrollregion")       # the real window toolkit answers in words: "0 0 800 1200"
            region = tuple(int(float(n)) for n in (region.split() if isinstance(region, str) else region))
            self.assertEqual(region, (0, 0, 800, tall))
        page.body.winfo_reqheight = lambda: 1400        # it grew (more plugins): fitted within a second
        w.show_page("internet")
        w._every_second()
        self.assertEqual(int(float(page.canvas.itemcget(page._window, "height"))), 1400)
        w.show_page("internet")
        page.canvas.yview = lambda *a: (0.0, 1.0)       # all of the page is shown
        self.assertIsNone(w._wheel_target(page.body), "all of it shown: the wheel does nothing")
        page.canvas.yview = lambda *a: (0.0, 0.4)       # 40 % of the page is shown
        self.assertIs(w._wheel_target(page.body), page, "the wheel scrolls the page")
        w.show_page("plugins")
        self.assertIs(w._wheel_target(None), w.scrollers["plugins"])
        w.show_page("studio")
        w.scrollers["studio"].canvas.yview = lambda *a: (0.0, 0.5)      # the layers have more to show
        self.assertIs(w._wheel_target(w.scrollers["studio"].body), w.scrollers["studio"], "over the layers: the layers")

    # ---- internet -----------------------------------------------------------------------
    def test_internet_page_groups_by_platform_with_one_switch_per_job(self):
        w = self.win
        w.show_page("internet")
        self.assertIn("CLOSED", w.funnel_words.cget("text"))
        self.assertEqual(w.internet_groups, ["Kick", "Twitch", "YouTube", "Other"], "the Edge voice is under Other")
        self.assertEqual(sorted(w.entry_switches), [("", "edge_voice"), ("", "elevenlabs_voice"), ("kick", "kick_chat"), ("kick", "studio"), ("twitch", "studio"),
                                                    ("twitch", "twitch_chat"), ("youtube", "studio"),
                                                    ("youtube", "youtube_chat")])
        self.assertFalse(any(sw.get() for sw in w.entry_switches.values()), "none is approved until you approve it")

        w.entry_switches[("kick", "kick_chat")].invoke()            # one switch: the three addresses Kick chat needs
        approved = {(e["plugin"], e["host"]) for e in self.app.funnel.entries() if e["approved"]}
        self.assertEqual(approved, {("kick_chat", "ws-us2.pusher.com"), ("kick_chat", "kick.com"),
                                    ("kick_chat", "web.kick.com")})
        self.assertTrue(self.pump(lambda: w.entry_switches[("kick", "kick_chat")].get()))
        self.app.funnel.approve("kick_chat", "kick.com", 443, False)    # one withdrawn on its own (an older setup)
        self.assertTrue(self.pump(lambda: not w.entry_switches[("kick", "kick_chat")].get()))
        self.assertIn("Only some", w.entry_notes[("kick", "kick_chat")].cget("text"))
        w.entry_switches[("kick", "kick_chat")].invoke()
        self.assertTrue(all(e["approved"] for e in self.app.funnel.entries() if e["plugin"] == "kick_chat"))

        self.app.funnel.declare_all([("practice_chat", "chat.example.test", 6697, "read chat")])
        w._refresh_internet()
        self.assertEqual(w.internet_groups, ["Other"], "an address that belongs to no platform goes under Other")
        key = ("", "practice_chat")
        self.assertFalse(w.entry_switches[key].get())
        w.entry_switches[key].invoke()
        self.assertTrue(self.app.funnel.entries()[0]["approved"])
        self.pump()
        self.assertTrue(w.entry_switches[key].get())
        self.app.wall = WallUp()                # the funnel opens only while the outer wall is up (see below)
        self.app.funnel.gate = self.app.wall.ready
        w.funnel_button.invoke()
        self.assertTrue(self.pump(lambda: "OPEN" in w.funnel_words.cget("text")))
        self.assertEqual(w.funnel_button.cget("text"), "Close the funnel")
        w.funnel_button.invoke()
        self.assertTrue(self.pump(lambda: "CLOSED" in w.funnel_words.cget("text")), w.funnel_words.cget("text"))
        self.assertTrue(w.leak_test())
        self.assertIn("passed", w.leak_words.cget("text"))
        self.assertTrue(self.pump(lambda: "BLOCKED outside the funnel" in w.net_feed.text()))

    def test_internet_page_outer_wall(self):
        """The wall's block on the Internet page. A real wall that behaves as away from Windows (on every computer,
        so a wall you built on your own PC changes nothing here) is down, so the funnel stays closed and says why;
        with a wall that is up it opens. test_wall.py checks the wall itself."""
        from posthawk.wall import OuterWall
        w, app = self.win, self.app
        app.wall.stop()                         # on Windows its first look (Windows' firewall) can still be under way
        app.wall = OuterWall(app.paths.root, app.paths.logs, app.plugins, app.funnel, app.log, app.bus, windows=False)
        app.funnel.gate = app.wall.ready
        app.wall.start()
        w.show_page("internet")
        self.assertTrue(self.pump(lambda: "DOWN" in w.wall_words.cget("text")))
        self.assertIn("needs Windows", w.wall_words.cget("text"))
        self.assertIn("outer wall", w.funnel_words.cget("text"))
        w.funnel_button.invoke()
        self.assertTrue(self.pump(lambda: not w._opening))
        self.assertFalse(self.app.funnel.is_open)
        self.assertIn("outer wall", w.funnel_words.cget("text"))
        self.assertTrue(self.pump(lambda: "stays CLOSED" in w.net_feed.text()))
        w.wall_build.invoke()                   # on another system: it says so, nothing is changed
        self.assertTrue(self.pump(lambda: not w._wall_working))
        self.assertIn("needs Windows", w.wall_note.cget("text"))

        self.app.wall.stop()
        wall = self.app.wall = WallUp()
        wall.status = dict(wall.status, programs=[
            {"kind": "ai_python", "label": "AI Python", "home": r"C:\Python312",
             "program": r"C:\PostHawk\outer_wall\Python312-abc123\python.exe", "copy": True, "outside": False,
             "used_by": ["Local brain", "Studio"], "state": "blocked by Windows"},
            {"kind": "ffmpeg", "label": "FFmpeg", "program": r"D:\tools\ffmpeg.exe", "home": "", "copy": False,
             "outside": True, "used_by": ["Studio"], "state": "blocked by Windows"}])
        self.app.funnel.gate = wall.ready
        w.wall_check.invoke()
        self.assertTrue(self.pump(lambda: not w._wall_working and "UP" in w.wall_words.cget("text")))
        self.assertIn("blocks 2 programs", w.wall_words.cget("text"))
        shown = w.wall_list.cget("text")
        self.assertIn("PostHawk's own copy of the Python in C:\\Python312", shown)
        self.assertIn("Used by Local brain, Studio", shown)
        self.assertIn("outside the PostHawk folder", shown)
        w.funnel_button.invoke()
        self.assertTrue(self.pump(lambda: self.app.funnel.is_open))
        self.assertTrue(self.pump(lambda: "OPEN" in w.funnel_words.cget("text")))
        w.wall_down.invoke()
        self.assertTrue(self.pump(lambda: not w._wall_working))
        self.assertEqual(wall.calls, ["check", "take_down"])
        w.funnel_button.invoke()                # closing needs no wall
        self.assertFalse(self.app.funnel.is_open)

    # ---- settings -------------------------------------------------------------------------
    def test_settings_page_saves_choices(self):
        w, s = self.win, self.app.settings
        w.show_page("settings")
        w.set_text_size(w.theme.size + 1)
        self.assertEqual((s.get("text_size"), w.theme.font.cget("size")), (12, 12))
        self.assertIn("12", w.size_words.cget("text"))

        w.setting_controls["priority.follow"].invoke()
        self.assertEqual(s.get("show.priority_kinds"), ["donation", "sub", "gift_sub", "raid", "follow"])
        w.setting_controls["priority.raid"].invoke()
        self.assertEqual(s.get("show.priority_kinds"), ["donation", "sub", "gift_sub", "follow"])

        w.setting_controls["interrupt"].pick("now")
        self.assertEqual(s.get("show.interrupt"), "now")
        w.setting_controls["read_chat_aloud"].invoke()
        self.assertTrue(s.get("show.read_chat_aloud"))
        w.setting_controls["chat_pick"].pick("oldest")
        self.assertEqual(s.get("show.chat_pick"), "oldest")
        self.assertTrue(s.get("show.leave_out_spam"), "the promotion spam check is on at first")
        w.setting_controls["leave_out_spam"].invoke()
        self.assertFalse(s.get("show.leave_out_spam"))

        field = w.setting_controls["chat_stale_seconds"]
        field.put("not a number")
        field.commit()
        self.assertEqual((field.value(), s.get("show.chat_stale_seconds")), ("90", 90))
        field.put("999999")
        field.commit()
        self.assertEqual((field.value(), s.get("show.chat_stale_seconds")), ("3600", 3600))
        delay = w.setting_controls["output_delay_seconds"]
        delay.put("1.5")
        delay.commit()
        self.assertEqual(s.get("show.output_delay_seconds"), 1.5)

    # ---- sturdiness -------------------------------------------------------------------------
    def test_a_mistake_inside_the_window_does_not_close_it(self):
        w = self.win
        w.root.after(1, lambda: 1 / 0)
        self.assertTrue(self.pump(lambda: len(w.problems) == 1))
        self.assertTrue(self.pump(lambda: "internal problem" in w.log_feed.text()))
        self.assertTrue((self.app.paths.logs / "core_errors.log").is_file())
        w.problems.clear()
        w.show_page("plugins")                  # and it carries on working
        self.assertEqual(w.page, "plugins")

    def test_a_flood_of_chat_keeps_only_the_newest_lines(self):
        w = self.win
        for n in range(450):
            self.app.submit("chat", user=f"V{n}", text="spam " * 3, platform="rehearsal")
        self.assertTrue(self.pump(lambda: "V449" in w.chat_feed.text()))
        text = w.chat_feed.text()
        self.assertNotIn("V0:", text)
        self.assertLessEqual(text.count("\n"), 401)


    # ---- the character and today's topic --------------------------------------------------------
    def test_character_page_saves_and_imports(self):
        self.win.show_page("character")
        self.pump()
        boxes = self.win.char_boxes
        boxes["name"].put("Hawk")
        boxes["who"].put("A cheerful host who loves cards.")
        self.win.save_character()
        self.assertEqual(self.app.character["name"], "Hawk")
        self.assertIn("Your name is Hawk.", self.app._persona)
        saved = json.loads((self.app.paths.data / "character.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["who"], "A cheerful host who loves cards.")
        self.assertIn("Saved", self.win.char_note.cget("text"))
        card = Path(tempfile.mkdtemp()) / "luna.json"
        card.write_text(json.dumps({"spec": "chara_card_v2", "data": {"name": "Luna", "description": "A fox.",
                                                                    "mes_example": ""}}), encoding="utf-8")
        boxes["never"].put("Swear.")
        self.win.import_card(str(card))
        self.assertEqual(boxes["name"].value(), "Luna")
        self.assertEqual(boxes["never"].value(), "Swear.", "boxes the card does not have are left as they were")
        self.assertIn("Filled from", self.win.char_note.cget("text"))
        self.assertEqual(self.app.character["name"], "Hawk", "nothing is used until Save")
        self.win.reset_character()
        self.assertEqual(boxes["name"].value(), "Hawk")
        self.win.import_card(str(card.with_name("missing.png")))
        self.assertIn("could not be opened", self.win.char_note.cget("text"))

    def test_todays_topic_and_the_talk_button(self):
        self.win.topic_box.put("Cards and the new set")
        self.assertIn("Not saved yet", self.win.topic_note.cget("text"))
        self.win.talk_now()
        self.assertEqual(self.app.topic, "Cards and the new set")
        self.assertIn("Start the show first", self.win.hint.cget("text"))
        kept = (self.app.paths.data / "today.txt").read_text(encoding="utf-8").strip()
        self.assertEqual(kept, "Cards and the new set")
        self.app.start_show()
        self.assertTrue(self.pump(lambda: self.app.state == "live"))
        self.win.talk_now()
        self.assertTrue(self.pump(lambda: "talking about today's topic" in self.win.on_air.text()))
        self.assertTrue(self.pump(lambda: "Cards and the new set" in self.win.on_air.text()),
                        "the placeholder brain talks about it")
        for why, words in (("swapped", "(swapped for something new"), ("someone", "(stopped to answer someone)"),
                           ("", "(cut short)")):
            self.app.bus.publish("turn.end", {"cut": True, "why": why})
            self.assertTrue(self.pump(lambda: words in self.win.on_air.text()), why)

if __name__ == "__main__":
    print("Window tests are using", TOOLKIT)
    unittest.main(verbosity=2)
