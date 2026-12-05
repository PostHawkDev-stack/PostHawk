"""The Studio (plugins/studio): drawing the layers of a scene, receiving VTube Studio's picture over Spout2
(with a stand-in for SpoutGL, tests/support/fake_studio), the helper program, the plugin around it, and
going live (FFmpeg, a pretend sound card, and pretend platforms from tests/support/fake_rtmp.py).

Drawing needs numpy, OpenCV and Pillow, which only the AI Python has. On a Python without them these
checks are skipped, except the last ones, which check that a missing package is explained and how FFmpeg
is found. Going live also needs FFmpeg on this computer."""
import base64
import io
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from support.helpers import ROOT                # noqa: E402
from support.plugin_bench import load_plugin    # noqa: E402
from support.fake_rtmp import Direct, FakeRtmpServer, find_ffmpeg    # noqa: E402

STUDIO = ROOT / "plugins" / "studio"
FAKE_SPOUT = HERE / "support" / "fake_studio"
sys.path.insert(0, str(STUDIO))
try:
    import compositor_worker as comp            # needs numpy, cv2 and PIL
except ImportError:
    comp = None

from posthawk import scenes                     # noqa: E402
from posthawk.plugins import PluginError        # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n"
NEEDS = "numpy, OpenCV and Pillow are not installed in this Python (only the AI Python needs them)"


def layer(kind, x=0, y=0, w=64, h=36, **own):
    raw = scenes.new_layer(kind, scenes.starting_scenes())
    raw.update(x=x, y=y, w=w, h=h, **own)
    return scenes.clean_layer(raw, (64, 36))


@unittest.skipIf(comp is None, NEEDS)
class Drawing(unittest.TestCase):
    def draw(self, layers, vtube=None, size=(64, 36)):
        c = comp.Compositor(*size)
        c.set_layers(layers)
        return c, c.draw(vtube)

    def test_colours_and_see_through(self):
        _, picture = self.draw([layer("color", color="#ff0000"), layer("color", color="#0000ff", opacity=0.5)])
        self.assertEqual(picture[5, 5].tolist(), [128, 0, 127], "half blue over red, in BGR")

    def test_layers_off_the_canvas_are_cut_and_hidden_ones_skipped(self):
        _, picture = self.draw([layer("color", x=-10, y=-10, w=20, h=20, color="#00ff00"),
                                layer("color", x=100, y=100, color="#ffffff"),
                                layer("color", color="#ffffff", visible=False)])
        self.assertEqual(picture[0, 0].tolist(), [0, 255, 0])
        self.assertEqual(picture[11, 11].tolist(), [0, 0, 0])

    def test_text_captions_and_chat(self):
        size = (320, 180)
        c = comp.Compositor(*size)
        cap = scenes.clean_layer(dict(scenes.new_layer("captions", scenes.starting_scenes()), x=0, y=120, w=320,
                                      h=60, size=20), size)
        chat = scenes.clean_layer(dict(scenes.new_layer("chat", scenes.starting_scenes()), x=0, y=0, w=320, h=110,
                                       size=16, highlight="#ffcf00", box_opacity=0), size)
        c.set_layers([cap, chat])
        self.assertEqual(int(c.draw().max()), 0, "no caption and no chat yet: nothing is drawn")
        c.caption = "Hello chat"
        c.add_chat("Sam: hi there")
        c.add_chat("Ana donated $5.00: for the moths", priority=True)
        picture = c.draw()
        self.assertGreater(int(picture[120:].max()), 200, "the caption is drawn")
        pixels = picture[:110].reshape(-1, 3).tolist()
        self.assertTrue(any(b < 80 and g > 150 and r > 200 for b, g, r in pixels), "the donation is highlighted")
        self.assertTrue(any(b > 200 and g > 200 and r > 200 for b, g, r in pixels), "chat is white")
        again = c.draw()
        self.assertEqual(again.tolist(), picture.tolist(), "drawn the same from what was kept")

    def test_chat_shows_where_each_message_came_from(self):
        size = (400, 120)

        def drawn(**own):
            c = comp.Compositor(*size)
            chat = scenes.clean_layer(dict(scenes.new_layer("chat", scenes.starting_scenes()), x=0, y=0, w=400,
                                           h=120, size=20, box_opacity=0, **own), size)
            c.set_layers([chat])
            c.add_chat("Sam: hi there", False, "kick")
            c.add_chat("Ana: hello", False, "twitch")
            c.add_chat("Bo: from the rehearsal", False, "rehearsal")
            return c.draw().reshape(-1, 3).tolist()

        def has(pixels, bgr):
            return any(all(abs(p - q) <= 12 for p, q in zip(px, bgr)) for px in pixels)

        names = drawn()
        self.assertTrue(has(names, (24, 252, 83)), "Kick's badge: its name on its green")
        self.assertTrue(has(names, (255, 70, 145)), "Twitch's: on its purple")
        self.assertFalse(has(drawn(badges="off"), (24, 252, 83)), "badges off: none")
        art = Path(tempfile.mkdtemp()) / "my_badge.png"
        comp.Image.new("RGBA", (40, 40), (0, 0, 255, 255)).save(art)
        mine = drawn(badges="pictures", badge_twitch=str(art))
        self.assertTrue(has(mine, (255, 0, 0)), "your picture for Twitch")
        self.assertFalse(has(mine, (255, 70, 145)), "instead of its name")
        self.assertTrue(has(mine, (24, 252, 83)), "a platform without a picture still shows its name")

    def test_only_the_avatar_is_resized_and_the_picture_is_the_same(self):
        """fitted_visible (step 88) resizes only the part of an avatar's picture that holds something. It must give
        what resizing the whole picture gave: exactly for a big shrink, within one level of 255 otherwise."""
        np, cv2 = comp.np, comp.cv2
        rng = np.random.default_rng(7)
        self.assertIsNone(comp.fitted_visible(np.zeros((1080, 1920, 4), np.uint8), 620, 780, cv2.INTER_LINEAR))
        for (fw, fh), (w, h) in (((1920, 1080), (620, 780)), ((1920, 1080), (960, 540)), ((768, 1024), (375, 500)),
                                 ((1280, 720), (400, 225)), ((1000, 1000), (301, 299)), ((768, 1024), (768, 1024))):
            for box in ((0.3, 0.2, 0.3, 0.5), (0.0, 0.0, 0.2, 0.2), (0.7, 0.6, 0.3, 0.4), (0.05, 0.05, 0.9, 0.9)):
                frame = np.zeros((fh, fw, 4), np.uint8)
                x, y, bw, bh = int(box[0] * fw), int(box[1] * fh), int(box[2] * fw), int(box[3] * fh)
                frame[y:y + bh, x:x + bw] = rng.integers(0, 256, (bh, bw, 4), dtype=np.uint8)
                for how, allowed in ((cv2.INTER_LINEAR, 1), (cv2.INTER_AREA, 0)):
                    whole = np.zeros((h, w, 4), np.uint8)
                    part = np.zeros((h, w, 4), np.uint8)
                    for canvas, got in ((whole, comp.visible_part(cv2.resize(frame, (w, h), interpolation=how))),
                                        (part, comp.fitted_visible(frame, w, h, how))):
                        pixels, px, py = got
                        canvas[py:py + pixels.shape[0], px:px + pixels.shape[1]] = pixels
                    off = int(np.abs(whole.astype(int) - part.astype(int)).max())
                    self.assertLessEqual(off, allowed, ((fw, fh), (w, h), box, how))

    def test_a_solid_capture_is_copied_and_looks_the_same(self):
        """A screen or game with nothing see-through is copied onto the picture instead of mixed in (step 88)."""
        np = comp.np
        rng = np.random.default_rng(8)
        c = comp.Compositor(320, 180)
        c.set_layers([{"id": "bg", "kind": "color", "x": 0, "y": 0, "w": 320, "h": 180, "color": "#204060"},
                      {"id": "cap", "kind": "capture", "x": 20, "y": 10, "w": 200, "h": 120}])
        game = rng.integers(0, 256, (120, 200, 4), dtype=np.uint8)
        game[:, :, 3] = 255
        self.assertTrue(comp.is_solid(game))
        self.assertTrue(c._patch(c.layers[1], None, lambda layer: game).opaque)
        picture = c.draw(capture=lambda layer: game)
        self.assertTrue(np.array_equal(picture[10:130, 20:220], game[:, :, :3]))
        self.assertEqual(tuple(int(v) for v in picture[5, 5]), (0x60, 0x40, 0x20), "the background around it")
        window = game.copy()
        window[:30] = 0                                  # a window with a see-through part is still mixed
        self.assertFalse(comp.is_solid(window))
        self.assertFalse(c._patch(c.layers[1], None, lambda layer: window).opaque)
        picture = c.draw(capture=lambda layer: window)
        self.assertEqual(tuple(int(v) for v in picture[20, 100]), (0x60, 0x40, 0x20), "the background shows through")
        self.assertTrue(np.array_equal(picture[40:130, 20:220], window[30:, :, :3]))

    def test_vtube_studio_cropped_and_fitted(self):
        np = comp.np
        frame = np.zeros((36, 64, 4), np.uint8)
        frame[:, 32:] = (0, 0, 255, 255)               # the right half: solid red
        seen = []

        def vtube(sender):
            seen.append(sender)
            return frame
        _, picture = self.draw([layer("vtube", w=32, h=36, crop_left=32)], vtube)
        self.assertEqual(seen, ["VTubeStudioSpout"])
        self.assertEqual(picture[10, 10].tolist(), [0, 0, 255], "only the red half, fitted into the layer")
        self.assertEqual(picture[10, 50].tolist(), [0, 0, 0])
        _, picture = self.draw([layer("vtube")], lambda sender: None)
        self.assertEqual(int(picture.max()), 0, "no picture from VTube Studio yet: nothing drawn")

    def test_a_picture_file(self):
        folder = Path(tempfile.mkdtemp())
        comp.Image.new("RGBA", (8, 8), (0, 255, 0, 255)).save(folder / "green.png")
        c, picture = self.draw([layer("image", path=str(folder / "green.png"))])
        self.assertEqual(picture[20, 30].tolist(), [0, 255, 0])
        c.set_layers([layer("image", path=str(folder / "missing.png"))])
        c.draw()
        self.assertIn("could not be read", " ".join(c.problems.values()))

    def test_a_pngtuber_lights_up_with_its_sound(self):
        folder = Path(tempfile.mkdtemp())
        comp.Image.new("RGBA", (40, 60), (200, 200, 200, 255)).save(folder / "quiet.png")
        comp.Image.new("RGBA", (40, 60), (0, 0, 255, 255)).save(folder / "speaking.png")        # blue
        c, clock = comp.Compositor(100, 100), [100.0]
        c.clock = lambda: clock[0]
        c.set_layers([layer("pngtuber", x=30, y=20, w=40, h=60, quiet=str(folder / "quiet.png"), sound="mic",
                            speaking=str(folder / "speaking.png"), dim=50, change_ms=100, blur=10, hop=5)])

        def at(t, **levels):
            clock[0] = 100.0 + t
            if levels:
                c.set_loudness(levels)
            return c.draw()
        quiet, lit = [100, 100, 100], [255, 0, 0]
        picture = at(0.0, mic=None)
        self.assertEqual((picture[50, 50].tolist(), int(picture[15, 50].max())), (quiet, 0),
                         "quiet: the quiet picture at half brightness, and nothing above the layer")
        self.assertEqual(at(0.0, mic=-20.0)[50, 50].tolist(), quiet, "louder than -40 dB: the change begins")
        picture = at(0.05)
        b, g, r = picture[50, 50].tolist()
        self.assertTrue(abs(b - 171) <= 3 and abs(g - 75) <= 3 and abs(r - 75) <= 3, picture[50, 50])
        self.assertGreater(int(picture[15, 50].max()), 0, "halfway: lifted and blurred, above its usual top edge")
        self.assertEqual(at(0.1)[50, 50].tolist(), lit, "lit: the speaking picture at full brightness")
        self.assertEqual(int(at(0.1)[15, 50].max()), 0, "and back in its place")
        self.assertEqual(at(0.2, mic=-120.0)[50, 50].tolist(), lit, "a short gap between words keeps it lit")
        self.assertNotIn(at(0.36)[50, 50].tolist(), (quiet, lit), "a longer one: it changes back, more slowly")
        self.assertEqual(at(0.5)[50, 50].tolist(), quiet)
        self.assertEqual(at(1.0, mic=-20.0)[50, 50].tolist(), lit)
        self.assertEqual(at(3.0)[50, 50].tolist(), quiet, "no levels for a while (the mixer stopped): quiet")

    def test_a_pngtuber_for_the_ai_and_its_problems(self):
        folder = Path(tempfile.mkdtemp())
        comp.Image.new("RGBA", (40, 60), (200, 200, 200, 255)).save(folder / "quiet.png")
        c, clock = comp.Compositor(100, 100), [0.0]
        c.clock = lambda: clock[0]
        c.set_layers([layer("pngtuber", x=30, y=20, w=40, h=60, quiet=str(folder / "quiet.png"), dim=50,
                            speaking=str(folder / "missing.png"), change_ms=20)])
        self.assertEqual(c.draw()[50, 50].tolist(), [100, 100, 100])
        self.assertIn("\"missing.png\" could not be read", " ".join(c.problems.values()))
        c.speaking = True                       # a voice that plays its own sound: no level for the AI's voice
        for clock[0] in (0.1, 0.2):
            picture = c.draw()
        self.assertEqual(picture[50, 50].tolist(), [200, 200, 200], "lit while it speaks: without a speaking "
                                                                    "picture, the quiet one at full brightness")
        c.set_loudness({"voice": -120.0})       # a voice that is in the mix: its level counts, not the sentence
        for clock[0] in (0.6, 0.9):
            picture = c.draw()
        self.assertEqual(picture[50, 50].tolist(), [100, 100, 100])
        c.set_layers([layer("pngtuber", x=30, y=20, w=40, h=60)])
        self.assertEqual(int(c.draw().max()), 0)
        self.assertIn("no quiet picture chosen yet", " ".join(c.problems.values()))
        tall = comp.fitted(str(folder / "quiet.png"), 60, 60)                 # 40x60 in a square: in the middle
        self.assertEqual((tall[:, :10].max(), tall[:, 50:].max(), tall[30, 30, 3]), (0, 0, 255))
        comp.Image.new("RGBA", (60, 40), (200, 200, 200, 255)).save(folder / "wide.png")
        wide = comp.fitted(str(folder / "wide.png"), 60, 60)                   # 60x40 in a square: at the bottom
        self.assertEqual((wide[:20].max(), wide[40, 30, 3]), (0, 255), "another shape keeps it, at the bottom middle")

    def test_a_kaliburofkuda_layer_shows_its_spout2_picture_and_drives_her(self):
        class Link:
            def __init__(self, port):
                self.port, self.told, self.problem, self.closed = port, [], "", False

            def tell(self, *what):
                self.told.append(what)

            def close(self):
                self.closed = True

        np = comp.np
        links = {}
        c, clock = comp.Compositor(400, 300), [0.0]
        c.clock = lambda: clock[0]
        c.make_link = lambda port: links.setdefault(port, Link(port))
        her = np.zeros((100, 50, 4), np.uint8)
        her[20:, 10:40] = (90, 90, 90, 255)                   # 50 x 100: her picture over Spout2, mostly empty
        sent = {}
        spout = lambda sender: sent.setdefault(sender, her)    # noqa: E731
        first = scenes.clean_layer(dict(scenes.new_layer("kalibur", scenes.starting_scenes()), x=0, y=0, w=200,
                                        h=300), (400, 300))
        c.set_layers([first])
        picture = c.draw(spout)
        self.assertEqual(list(sent), ["KaliburOfKuda"], "the Spout2 name it sends as")
        self.assertGreater(int(picture[290, 100].max()), 50, "fitted (3 times as big), standing on the bottom")
        self.assertEqual(int(picture[:55].max()), 0, "nothing above her (her picture's empty top, fitted)")
        self.assertEqual(int(picture[:, 200:].max()), 0, "nothing outside the box")
        self.assertEqual([int(picture[200, x].max()) for x in (50, 100, 150)], [0, 90, 0],
                         "150 wide in the middle of the 200-wide box; her body from 55 to 145")
        link = links[47821]
        self.assertEqual(link.told[-1], (False, 0.0, False, (0.0, 0.0), [], ""), "quiet, not thinking, no mood")
        c.thinking = True
        c.react("curious")
        c.set_mouth(0.9)
        clock[0] = 0.1
        c.draw(spout)
        self.assertEqual(link.told[-1], (True, 0.9, True, (0.0, 0.0), [(1, "curious")], ""))
        clock[0] = 1.0                          # the voice's own level is old now, and nothing else says it speaks
        c.thinking = False
        c.draw(spout)
        self.assertEqual(link.told[-1][:3], (False, 0.0, False))
        c.set_loudness({"mic": -20.0})
        c.set_layers([dict(first, sound="mic", look_x=-50, port=47900)])
        c.thinking = True
        c.draw(spout)
        self.assertTrue(link.closed, "no layer drives the old port any more")
        told = links[47900].told[-1]
        self.assertEqual((told[0], told[2], told[3], told[4]), (True, False, (-0.5, 0.0), ()),
                         "the mic is louder than its level; thinking and reactions are only for the AI's voice")
        self.assertNotIn(first["id"], c.problems)

    def test_kaliburofkuda_problems(self):
        class Link:
            problem = "KaliburOfKuda is not listening on port 47821: press Open KaliburOfKuda on the Studio page."

            def tell(self, *what):
                pass

            def close(self):
                pass

        np = comp.np
        c = comp.Compositor(100, 100)
        c.make_link = lambda port: Link()
        c.set_layers([layer("kalibur", x=0, y=0, w=60, h=90)])
        self.assertEqual(int(c.draw(lambda sender: None).max()), 0)
        self.assertIn("not listening on port 47821", " ".join(c.problems.values()))
        Link.problem = ""
        c.draw(lambda sender: None)
        self.assertIn("Nothing from KaliburOfKuda over Spout2 (\"KaliburOfKuda\") yet", " ".join(c.problems.values()))
        c.draw(lambda sender: np.full((10, 10, 4), 255, np.uint8))
        self.assertEqual(c.problems, {}, "her picture comes and she is listening")

    def test_ffmpeg_problems_in_plain_words(self):
        import encoder_worker as enc
        lines = ["[aist#0:0/pcm_s16le @ 1] Guessed Channel Layout: stereo",
                 "[h264_nvenc @ 2] Driver does not support the required nvenc API version. Required: 13.1 Found: 13.0",
                 "[h264_nvenc @ 2] The minimum required Nvidia driver for nvenc is 610.00 or newer",
                 "[vost#0:0/h264_nvenc @ 3] Task finished with error code: -22 (Invalid argument)",
                 "[out#0/flv @ 4] Nothing was written into output file",
                 "frame=    0 fps=0.0 q=0.0 Lsize=       0KiB time=N/A bitrate=N/A speed=N/A"]
        words = enc.explain(lines, -40)
        self.assertTrue(words.startswith("Your NVIDIA driver is older than this FFmpeg's NVIDIA encoder needs."))
        self.assertIn("Required: 13.1 Found: 13.0", words)
        self.assertNotIn("Guessed Channel Layout", words)
        self.assertEqual(enc.explain([], 1), "FFmpeg ended (code 1)")

    def test_the_sound_comes_back_after_the_mixer_lets_go(self):
        import socket
        import threading
        import encoder_worker as enc
        mixer = socket.socket()
        mixer.bind(("127.0.0.1", 0))
        mixer.listen(4)
        asked = []                                  # (when it was asked, the moment asked for)

        def pretend_mixer():                        # sends 1s; lets go of the first line after 0.4 s
            for turn in range(2):
                sock, _ = mixer.accept()
                line = b""
                while not line.endswith(b"\n"):
                    line += sock.recv(64)
                asked.append((time.monotonic(), float(line)))
                end = time.monotonic() + (0.4 if turn == 0 else 30)
                try:
                    while time.monotonic() < end:
                        sock.sendall(b"\x01\x00" * 2 * 480)
                        time.sleep(0.01)
                except OSError:
                    pass
                sock.close()
        threading.Thread(target=pretend_mixer, daemon=True).start()
        ffmpeg, ours = socket.socketpair()          # FFmpeg's end reads everything it is given
        got = bytearray()

        def pretend_ffmpeg():
            while True:
                data = ffmpeg.recv(65536)
                if not data:
                    return
                got.extend(data)
        threading.Thread(target=pretend_ffmpeg, daemon=True).start()
        old = enc.SoundLine.RETRY
        enc.SoundLine.RETRY = 0.5
        t0 = time.monotonic()
        line = enc.SoundLine(ours, mixer.getsockname()[1], t0)
        try:
            end = time.monotonic() + 10
            while time.monotonic() < end and not (line.back and line.from_mixer):
                time.sleep(0.02)
            self.assertEqual((line.lost, line.back), (1, 1))
            self.assertEqual(line.problem, "")
            self.assertIn("back 1 time(s)", line.words())
            first, again = asked
            self.assertAlmostEqual(first[1], t0, places=3)          # from the start
            self.assertGreater(again[1], t0 + 0.4)                  # then from where FFmpeg had got to,
            self.assertLessEqual(again[0] - again[1], line.KEEP + 0.15)   # close to the clock
        finally:
            enc.SoundLine.RETRY = old
            line.stop()
            line.thread.join(2)
            ours.close()
            mixer.close()
        self.assertTrue(any(got[i] for i in range(0, min(len(got), 400000), 2)), "the mixer's sound got through")

    def test_an_ffmpeg_that_refuses_the_input_queue_is_not_given_it(self):
        """FFmpeg 9.1 and the git builds of autumn 2026 took -thread_queue_size away from inputs and do not start
        when it is given (seen on the test PC, 2026-11-29). FFmpeg is asked first, and the option left out."""
        import encoder_worker as enc
        refuses = ("Option thread_queue_size (set the maximum number of queued packets per stream on the muxer) "
                   "cannot be applied to input url posthawk-asks-about-an-option -- you are trying to apply an "
                   "input option to an output file or vice versa. Move this option before the file it belongs to.\r\n"
                   "Error parsing options for input file posthawk-asks-about-an-option.\r\n"
                   "Error opening input files: Invalid argument\r\n")
        takes = ("[in#0 @ 0000] Error opening input: No such file or directory\r\n"
                 "Error opening input file posthawk-asks-about-an-option.\r\n")
        asked = []

        def answering(words):
            class Answer:
                returncode, stdout, stderr = 1, b"", words.encode()
            return lambda command, **kw: asked.append(command) or Answer()

        self.assertFalse(enc.takes_input_queue("ffmpeg.exe", run=answering(refuses)))
        self.assertTrue(enc.takes_input_queue("ffmpeg.exe", run=answering(takes)))
        self.assertEqual(asked[0][0], "ffmpeg.exe")
        self.assertLess(asked[0].index("-thread_queue_size"), asked[0].index("-i"), "asked as an input option")

        def cannot_ask(command, **kw):
            raise OSError("no such program")
        self.assertTrue(enc.takes_input_queue("ffmpeg.exe", run=cannot_ask), "could not ask: as before")
        old = enc.ffmpeg_command("ffmpeg.exe", 1280, 720, 30, 5001, 5002, enc.ENCODERS[0], 4500)
        new = enc.ffmpeg_command("ffmpeg.exe", 1280, 720, 30, 5001, 5002, enc.ENCODERS[0], 4500, input_queue=False)
        self.assertEqual(old.count("-thread_queue_size"), 2)
        self.assertNotIn("-thread_queue_size", new)
        without = [x for i, x in enumerate(old) if x != "-thread_queue_size" and old[i - 1] != "-thread_queue_size"]
        self.assertEqual(new, without, "nothing else about the command changes")
        import shutil
        real = shutil.which("ffmpeg")
        if real:                                            # whichever FFmpeg is here answers one way or the other
            self.assertIn(enc.takes_input_queue(real), (True, False))
            given = enc.ffmpeg_command(real, 64, 64, 5, 1, 2, enc.ENCODERS[0], 500,
                                       input_queue=enc.takes_input_queue(real))
            self.assertEqual("-thread_queue_size" in given, enc.takes_input_queue(real))

    def test_choosing_the_nvidia_card(self):
        import encoder_worker as enc
        said = ["[h264_nvenc @ 1] [ GPU #0 - < NVIDIA GeForce RTX 3060 > has Compute SM 8.6 ]",
                "[h264_nvenc @ 1] [ GPU #1 - < Quadro P6000 > has Compute SM 6.1 ]"]

        class Answer:
            returncode, stdout, stderr = 1, b"", "\r\n".join(said).encode()
        asked = []
        cards, lines = enc.nvenc_cards("ffmpeg.exe", run=lambda command, **kw: asked.append(command) or Answer())
        self.assertEqual(cards, [(0, "NVIDIA GeForce RTX 3060"), (1, "Quadro P6000")])
        self.assertEqual(asked[0][asked[0].index("-gpu") + 1], "list")
        self.assertEqual(enc.choose_card("P6000", cards), (1, "NVENC on Quadro P6000 (#1)"))
        self.assertEqual(enc.choose_card("quadro p6000", cards)[0], 1, "capitals do not matter")
        self.assertEqual(enc.choose_card("0", cards), (0, "NVENC on NVIDIA GeForce RTX 3060 (#0)"))
        self.assertEqual(enc.choose_card("any", cards)[0], -1)
        self.assertEqual(enc.choose_card("-1.0", cards)[0], -1, "the old number setting, saved as -1")
        for choice, part in (("RTX 4090", "matches no card"), ("o", "more than one card"),
                             ("5", "no NVIDIA card #5")):
            with self.assertRaises(RuntimeError) as e:
                enc.choose_card(choice, cards)
            self.assertIn(part, str(e.exception))
        old = ["[h264_nvenc @ 2] Driver does not support the required nvenc API version. Required: 13.1 Found: 13.0"]
        self.assertEqual(enc.choose_card("any", [], old), (-1, ""), "FFmpeg itself explains when it starts")
        with self.assertRaises(RuntimeError) as e:
            enc.choose_card("P6000", [], old)
        self.assertIn("FFmpeg for NVENC", str(e.exception), "the hint: an older FFmpeg only for NVENC")
        self.assertEqual(enc.video_options("NVIDIA (NVENC)", 4500, 1)[-2:], ["-gpu", "1"])

    def test_the_preview(self):
        _, picture = self.draw([layer("color", color="#ffffff")], size=(640, 360))
        png, w, h = comp.preview_png(picture, 160)
        self.assertEqual((png[:8], w, h), (PNG, 160, 90))


@unittest.skipIf(comp is None, NEEDS)
class HelperRequests(unittest.TestCase):
    """Each request the plugin sends, through studio_worker.py's handler and its Studio, into the real compositor:
    the whole way, as on the PC. (Step 58 passed the platform at both ends but not through the middle, and every
    chat message failed: 2026-11-23.)"""

    def test_every_request_reaches_the_compositor(self):
        import studio_worker
        studio = studio_worker.Studio.__new__(studio_worker.Studio)
        studio.comp, studio.lock, studio.clear_at = comp.Compositor(320, 180), threading.Lock(), 0.0
        studio_worker.state["studio"] = studio
        self.addCleanup(studio_worker.state.pop, "studio", None)
        quiet = (None, lambda: False)
        studio_worker.chat({"text": "hi from Kick", "priority": False, "platform": "kick"}, *quiet)
        studio_worker.chat({"text": "a donation", "priority": True}, *quiet)
        self.assertEqual(studio.comp.chat, [("hi from Kick", False, "kick"), ("a donation", True, "")])
        studio_worker.caption({"text": "Hello"}, *quiet)
        self.assertEqual(studio.comp.caption, "Hello")
        for name, msg in (("speaking", {"on": True}), ("thinking", {"on": True}), ("mouth", {"level": 0.5}),
                          ("react", {"what": "curious"}), ("levels", {"levels": {"ai": -20.0}})):
            getattr(studio_worker, name)(msg, *quiet)           # none may fail on the way
        self.assertTrue(studio.comp.speaking and studio.comp.thinking)


@unittest.skipIf(comp is None, NEEDS)
class Capturing(unittest.TestCase):
    """Screen and window capture (capture_worker.py). The real capturing needs Windows; here FFmpeg's test
    picture stands in for a screen."""

    def setUp(self):
        import capture_worker
        self.cw = capture_worker
        raw = dict(scenes.new_layer("capture", scenes.starting_scenes()), x=0, y=0, w=320, h=180)
        self.layer = scenes.clean_layer(raw, (1920, 1080))

    def test_the_commands_for_ffmpeg(self):
        cw, lay = self.cw, dict(self.layer, crop_left=10, cursor=False)
        self.assertEqual(cw.gfxcapture_input(("window", 4242), lay, 30), [
            "-filter_complex", "gfxcapture=hwnd=4242:max_framerate=30:width=320:height=180:resize_mode=scale_aspect:"
            "capture_cursor=0:premultiplied=1:crop_left=10,hwdownload,format=bgra"])
        screen = cw.desktop.Screen(2, 2560, 0, 1920, 1080, False, 9)
        args = cw.gdigrab_input(("screen", screen), lay, 30)
        self.assertEqual(args[:8], ["-f", "gdigrab", "-framerate", "30", "-draw_mouse", "0", "-offset_x", "2570"])
        self.assertIn("1910x1080", args)
        self.assertTrue(args[-1].endswith("pad=320:180:(ow-iw)/2:(oh-ih)/2:color=black@0"), "fitted, see-through bars")
        self.assertEqual(cw.gdigrab_input(("window", "Minecraft 1.21"), self.layer, 30)[7], "title=Minecraft 1.21")

    def test_choosing_how_to_capture(self):
        cw = self.cw
        desktop = cw.desktop
        old = desktop.available, desktop.screens, desktop.windows, cw.screencap.has_gfxcapture
        desktop.available = lambda: True
        desktop.screens = lambda: [desktop.Screen(1, 0, 0, 2560, 1440, True, 101)]
        desktop.windows = lambda: [desktop.Window(201, "Minecraft 1.21", "javaw.exe", 1600, 1000)]
        try:
            cap = cw.Capture.__new__(cw.Capture)
            cap.ffmpeg, cap.fps, cap.layer = "ffmpeg.exe", 30, dict(self.layer)
            cw.screencap.has_gfxcapture = lambda ffmpeg: True
            args, how, what = cap._plan(False)
            self.assertEqual((how, what), ("Windows Graphics Capture", "screen 1"))
            self.assertIn("hmonitor=101", args[1])
            self.assertEqual(cap._plan(True)[1], "gdigrab", "after Windows Graphics Capture failed")
            cap.layer.update(source="window", window="minecraft")
            self.assertIn("hwnd=201", cap._plan(False)[0][1])
            cap.layer.update(window="Discord")
            self.assertEqual(cap._plan(False), "no open window has \"Discord\" in its title")
            cap.layer.update(window="")
            self.assertIn("choose a window", cap._plan(False))
            cap.layer.update(source="screen", screen=3)
            self.assertEqual(cap._plan(False), "there is no screen 3 (this computer has 1)")
            cap.ffmpeg = ""
            self.assertIn("FFmpeg was not found", cap._plan(False))
        finally:
            desktop.available, desktop.screens, desktop.windows, cw.screencap.has_gfxcapture = old

    @unittest.skipIf(find_ffmpeg() is None, "FFmpeg is not on this computer")
    def test_pictures_arrive_and_an_unused_capture_stops(self):
        cw = self.cw

        def plan(cap, failed):
            return (["-f", "lavfi", "-i", "testsrc=size=640x360:rate=30", "-vf", f"scale={cap.w}:{cap.h},format=bgra"],
                    "a test", "a test picture")
        caps = cw.Captures(find_ffmpeg(), 30, None, plan)
        old = cw.IDLE_STOP
        try:
            caps.frame(self.layer)
            end = time.monotonic() + 15
            while caps.frame(self.layer) is None and time.monotonic() < end:
                time.sleep(0.05)
            picture = caps.frame(self.layer)
            self.assertEqual(picture.shape, (180, 320, 4))
            self.assertEqual(caps.states(), [("a test picture (a test)", "")])
            c = comp.Compositor(320, 180)
            c.set_layers([dict(self.layer, x=0, y=0)])
            drawn = c.draw(capture=caps.frame)
            self.assertGreater(int(drawn.max()), 100, "the capture is drawn on the canvas")
            cw.IDLE_STOP = 0.0
            time.sleep(0.05)
            caps.tidy()
            self.assertEqual(caps.states(), [], "not drawn any more: stopped")
        finally:
            cw.IDLE_STOP = old
            caps.stop()

    @unittest.skipIf(find_ffmpeg() is None, "FFmpeg is not on this computer")
    def test_the_older_way_says_what_it_cannot_capture(self):
        cw = self.cw
        old = cw.screencap.has_gfxcapture
        said = []
        try:
            cw.screencap.has_gfxcapture = lambda ffmpeg: False             # an FFmpeg older than gfxcapture
            why = cw.screencap.older_way_why("ffmpeg.exe")
            self.assertIn("this FFmpeg has no Windows Graphics Capture", why)
            self.assertIn("video players, browsers playing video and many games show up blank", why)
            self.assertIn("\"FFmpeg (folder or file)\"", why)
            self.assertIn("did not start", cw.screencap.older_way_why("ffmpeg.exe", failed_with_gfx=True))
            cw.screencap.has_gfxcapture = lambda ffmpeg: True
            self.assertEqual(cw.screencap.older_way_why("ffmpeg.exe"), "")
            cw.screencap.has_gfxcapture = lambda ffmpeg: False

            def plan(cap, failed):                                          # the older way, as on her PC
                return (["-f", "lavfi", "-i", "testsrc=size=640x360:rate=30",
                         "-vf", f"scale={cap.w}:{cap.h},format=bgra"], "gdigrab", "VLC media player")
            caps = cw.Captures(find_ffmpeg(), 30, said.append, plan)
            try:
                caps.frame(self.layer)
                end = time.monotonic() + 15
                while caps.frame(self.layer) is None and time.monotonic() < end:
                    time.sleep(0.05)
                words = caps.states()[0][0]
                self.assertTrue(words.startswith("VLC media player (gdigrab). Note: this FFmpeg has no Windows"), words)
                self.assertEqual(caps.states()[0][1], "", "it works: a note, not a problem")
            finally:
                caps.stop()
        finally:
            cw.screencap.has_gfxcapture = old
        self.assertEqual(sum("this FFmpeg has no Windows Graphics Capture" in line for line in said), 1, "said once")

    def test_ffmpegs_repeated_harmless_note_is_counted_not_written(self):
        import types
        cw = self.cw
        said = []
        cap = cw.Capture.__new__(cw.Capture)
        cap.log = said.append
        note = (b"[rawvideo @ 0000023902bf3240] Application provided invalid, non monotonically increasing dts to "
                b"muxer in stream 0: 1957 >= 1957\n")
        proc = types.SimpleNamespace(stderr=io.BytesIO(note * 2500 + b"Something else went wrong\n"))
        lines = []
        cap._messages(proc, lines)
        self.assertEqual(len(said), 4, said)        # once, at 1000, at 2000, and the other message
        self.assertIn("harmless", said[0])
        self.assertIn("2000 pictures so far", said[2])
        self.assertEqual(list(lines), ["Something else went wrong"])

    def test_not_on_windows(self):
        if self.cw.desktop.available():
            self.skipTest("this computer runs Windows")
        caps = self.cw.Captures("ffmpeg", 30)
        try:
            caps.frame(self.layer)
            end = time.monotonic() + 5
            while not caps.states()[0][1] and time.monotonic() < end:
                time.sleep(0.05)
            self.assertEqual(caps.states()[0][1], "screen and window capture works on Windows only")
        finally:
            caps.stop()


def helper_env():
    """The helper finds the SpoutGL stand-in the way it finds the AI Python's packages."""
    return {"POSTHAWK_AI_SITE": str(FAKE_SPOUT)}


@unittest.skipIf(comp is None, NEEDS)
class ThePlugin(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        (self.home / "logs").mkdir()
        (self.home / "data").mkdir()
        self.old_site = os.environ.get("POSTHAWK_AI_SITE")
        os.environ["POSTHAWK_AI_SITE"] = str(FAKE_SPOUT)
        _, self.p = load_plugin("studio", self.home / "logs", ai_python=sys.executable, preview_fps=20)
        self.p._host.manager.paths.data = self.home / "data"

    def tearDown(self):
        self.p._host.stop_flag.set()
        self.p.cancel()
        self.p.stop()
        if self.old_site is None:
            os.environ.pop("POSTHAWK_AI_SITE", None)
        else:
            os.environ["POSTHAWK_AI_SITE"] = self.old_site

    def sent(self, topic):
        return [data for t, data in list(self.p._host.sent) if t == topic]

    def wait(self, until, seconds=20):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if until():
                return True
            time.sleep(0.05)
        return bool(until())

    def test_previews_of_the_live_scene_with_vtube_studio(self):
        p = self.p
        p.start()
        self.assertTrue(self.wait(lambda: self.sent("ui.studio.preview")), p._host.notes)
        frame = self.sent("ui.studio.preview")[-1]
        self.assertEqual((frame["w"], frame["h"]), (640, 360))
        self.assertEqual(base64.b64decode(frame["png"])[:8], PNG)
        self.assertTrue(self.wait(lambda: any("connected (64x36)" in (d or {}).get("words", "")
                                              for d in self.sent("ui.studio.state"))), self.sent("ui.studio.state"))
        self.assertTrue((self.home / "data" / "scenes.json").exists(), "the starting scenes were written")

        before = len(self.sent("ui.studio.preview"))
        p.on_event("say", {"text": "Moths love lamps.", "origin": "reply"})
        p.on_event("audience", {"summary": "Sam: hi", "lane": "chat"})
        self.assertTrue(self.wait(lambda: len(self.sent("ui.studio.preview")) > before + 3))
        self.assertNotEqual(self.sent("ui.studio.preview")[-1]["png"], frame["png"], "the caption and chat show")

        data = scenes.load(self.home / "data")[0]
        data["active"] = data["scenes"][3]["id"]                        # Ending: no VTube Studio layer
        p.on_event("studio.scenes", data)
        self.assertTrue(self.wait(lambda: any("Showing \"Ending\"" in (d or {}).get("words", "") and
                                              "No VTube Studio layer in this scene" in d["words"]
                                              for d in self.sent("ui.studio.state"))))

        p._host.stop_flag.set()
        p.cancel()
        p.stop()
        self.assertIsNone(self.sent("ui.studio.preview")[-1], "the window is told the preview is gone")

    def test_the_sound_mixer_and_its_meters(self):
        p = self.p
        p.start()

        def latest():
            sent = [d for d in self.sent("ui.studio.sound") if d and d.get("levels")]
            return sent[-1] if sent else {}
        heard = lambda: (latest().get("levels", {}).get("mic") or [-120])[0] > -10       # noqa: E731
        self.assertTrue(self.wait(heard), (self.sent("ui.studio.sound")[-2:], p._host.lines[-5:]))
        notes = latest()["notes"]
        self.assertEqual((notes["mic"], notes["desktop"], notes["program"]),
                         ("Pretend microphone (USB)", "everything Pretend speakers plays", "off"))
        self.assertEqual(notes["voice"], "in desktop sound (the voice in use plays it itself)")
        self.assertTrue(p._host.logged("Per-program sound is not available here (it needs Windows)") or
                        os.name == "nt")
        p.on_event("studio.sound", dict(scenes.clean_sound({}), mic={"on": False}))
        self.assertTrue(self.wait(lambda: latest()["notes"]["mic"] == "off" and latest()["levels"]["mic"] is None))
        p._host.manager.shares_sound = lambda: True     # a voice that hands its sentences over is switched on
        p.tick()
        self.assertTrue(self.wait(lambda: latest()["notes"]["voice"].startswith(
            "in desktop sound: this Windows cannot leave PostHawk out") or os.name == "nt"),
            latest().get("notes"))
        p.on_event("voice.audio", {"play": str(self.home / "nothing.wav")})       # nothing to mix in: no harm done
        p._host.stop_flag.set()
        p.cancel()
        p.stop()
        self.assertIsNone(self.sent("ui.studio.sound")[-1], "the window is told the mixer stopped")

    def test_pngtubers_light_up_with_the_microphone_and_the_ai_voice(self):
        np, cv2 = comp.np, comp.cv2
        folder = Path(tempfile.mkdtemp())
        comp.Image.new("RGBA", (40, 60), (200, 200, 200, 255)).save(folder / "quiet.png")
        comp.Image.new("RGBA", (40, 60), (255, 0, 0, 255)).save(folder / "speaking.png")          # red
        raw = scenes.starting_scenes()
        pictures = {"quiet": str(folder / "quiet.png"), "speaking": str(folder / "speaking.png")}
        mine = dict(scenes.new_layer("pngtuber", raw), x=660, y=180, w=600, h=900, sound="mic", **pictures)
        hers = dict(scenes.new_layer("pngtuber", raw), x=60, y=180, w=300, h=450, sound="voice", **pictures)
        raw["scenes"][1]["layers"] = [raw["scenes"][1]["layers"][0], mine, hers]
        scenes.save(self.home / "data", raw)
        p = self.p
        p.start()

        def colour(x, y):                               # in the newest preview (640x360: a third of the canvas)
            frames = [d for d in self.sent("ui.studio.preview") if d]
            if not frames:
                return [0, 0, 0]
            png = np.frombuffer(base64.b64decode(frames[-1]["png"]), np.uint8)
            return cv2.imdecode(png, cv2.IMREAD_COLOR)[y, x].tolist()
        lit = lambda x, y: colour(x, y)[2] > 200 and colour(x, y)[0] < 60                     # noqa: E731
        quiet = lambda x, y: all(75 <= v <= 105 for v in colour(x, y))                          # noqa: E731
        self.assertTrue(self.wait(lambda: lit(320, 210)), ("the pretend microphone is loud", colour(320, 210)))
        self.assertTrue(quiet(70, 135), "the AI is not speaking")
        p.on_event("studio.sound", dict(scenes.clean_sound({}), mic={"on": False}))
        self.assertTrue(self.wait(lambda: quiet(320, 210)), ("the microphone switched off", colour(320, 210)))
        p.on_event("say", {"text": "Moths love lamps.", "origin": "reply"})     # its voice plays its own sound
        self.assertTrue(self.wait(lambda: lit(70, 135)), ("the AI is speaking", colour(70, 135)))
        p.on_event("voice.said", {"text": "Moths love lamps."})
        self.assertTrue(self.wait(lambda: quiet(70, 135)), ("the sentence was said", colour(70, 135)))

    def test_her_own_words_set_off_her_emotes_and_her_mood(self):
        p, told = self.p, []
        p.start()
        p._tell = lambda do, **fields: told.append((do, fields))
        raw = scenes.starting_scenes()
        p.scenes = raw
        p._send_scene()
        p.on_event("say", {"text": "Wow, no way!", "origin": "brain", "actions": ["flutters her wings"]})
        self.assertEqual([do for do, _ in told if do in ("react", "mood")], [], "no KaliburOfKuda layer: nothing")
        raw["scenes"][1]["layers"].append(scenes.new_layer("kalibur", raw))
        p.scenes = raw
        p._send_scene()
        told.clear()
        moves = lambda: [(do, f.get("what", f.get("name"))) for do, f in told if do in ("react", "mood")]  # noqa: E731
        p.on_event("say", {"text": "Sam donated $5: hello", "origin": "announce", "actions": []})
        self.assertEqual(moves(), [], "a message read out is not her own words")
        p.on_event("say", {"text": "Wow, no way!", "origin": "brain", "actions": ["flutters her wings"]})
        self.assertEqual(moves(), [("react", "flutter"), ("mood", "excited")], "her stage direction, as she says it")
        p.on_event("say", {"text": "That is amazing!", "origin": "brain", "actions": ["ear twitch", "winks"]})
        self.assertEqual(moves()[2:], [("react", "twitch"), ("react", "wink")], "the same mood is not sent twice")
        p.on_event("say", {"text": "The bridge is forty paces long.", "origin": "brain"})
        self.assertEqual(len(moves()), 4, "plain words: nothing")
        p.settings["avatar_feelings"] = False
        p.on_event("say", {"text": "Hehe!", "origin": "brain", "actions": ["giggles"]})
        self.assertEqual(len(moves()), 4, "switched off in the Studio's settings")
        p.on_event("show", {"state": "off"})
        self.assertEqual(moves()[4:], [("mood", "")], "the show ends: her mood is given back")

    def test_kaliburofkuda_gets_thinking_reactions_and_the_mouth(self):
        p, told = self.p, []
        p.start()
        p._tell = lambda do, **fields: told.append((do, fields))
        raw = scenes.starting_scenes()
        p.scenes = raw
        p._send_scene()
        p.on_event("x.mouth", {"level": 0.5})
        p.on_event("audience", {"lane": "chat", "summary": "hi"})
        self.assertEqual([do for do, _ in told], ["scene", "chat"], "no KaliburOfKuda layer: no mouth, no reactions")
        raw["scenes"][1]["layers"].append(scenes.new_layer("kalibur", raw))
        p.scenes = raw
        told.clear()
        p._send_scene()
        p.on_event("turn.start", {"turn": 1})
        p.on_event("say", {"text": "Hello!"})
        p.on_event("x.mouth", {"level": 0.5})
        p.on_event("audience", {"lane": "chat", "summary": "hi", "event": {"platform": "twitch"}})
        p.on_event("audience", {"lane": "priority", "summary": "a $5 Super Chat"})
        p.on_event("audience", {"lane": "creator", "summary": "you, on the mic"})
        p.on_event("turn.end", {"turn": 1})
        self.assertEqual([(do, f.get("on", f.get("what", f.get("level")))) for do, f in told if do != "caption"],
                         [("scene", None), ("thinking", True), ("speaking", True), ("thinking", False),
                          ("mouth", 0.5), ("chat", None), ("react", "curious"), ("chat", None), ("react", "flutter"),
                          ("speaking", False)])
        self.assertEqual([f.get("platform") for do, f in told if do == "chat"], ["twitch", ""],
                         "each message goes to the chat layer with the platform it came from")

    def test_a_screen_layer_away_from_windows(self):
        import capture_worker
        if capture_worker.desktop.available():
            self.skipTest("this computer runs Windows: the real capture is checked by hand (docs/BUILD_LOG.md)")
        raw = scenes.starting_scenes()
        raw["scenes"][1]["layers"].append(scenes.new_layer("capture", raw))
        scenes.save(self.home / "data", raw)
        self.p.start()
        self.assertTrue(self.wait(lambda: any("Screen or window: screen and window capture works on Windows only."
                                              in (d or {}).get("words", "") for d in self.sent("ui.studio.state"))),
                        self.sent("ui.studio.state")[-1:])

    def test_vtube_studio_not_sending_yet(self):
        raw = scenes.starting_scenes()
        for scene in raw["scenes"]:
            for item in scene["layers"]:
                if item["kind"] == "vtube":
                    item["sender"] = "SomeoneElse"
        scenes.save(self.home / "data", raw)
        self.p.start()
        self.assertTrue(self.wait(lambda: any("switch on Spout2" in (d or {}).get("words", "")
                                              for d in self.sent("ui.studio.state"))))


@unittest.skipIf(comp is None or find_ffmpeg() is None, NEEDS + ", or FFmpeg is not on this computer")
class GoingLive(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        (self.home / "logs").mkdir()
        (self.home / "data").mkdir()
        raw = scenes.starting_scenes("1280x720")                       # smaller, so this computer keeps up
        scenes.save(self.home / "data", raw)
        self.old_site = os.environ.get("POSTHAWK_AI_SITE")
        os.environ["POSTHAWK_AI_SITE"] = str(FAKE_SPOUT)
        self.kick, self.twitch = FakeRtmpServer(), FakeRtmpServer()
        self.module, self.p = load_plugin(
            "studio", self.home / "logs", ai_python=sys.executable, preview_fps=4, ffmpeg=find_ffmpeg(),
            encoder="Processor (x264)", kbps=1500, kick_on=True, kick_key="live_kick_123",
            kick_server=f"rtmp://127.0.0.1:{self.kick.port}/app", twitch_on=True, twitch_key="live_twitch_456",
            twitch_test=True, twitch_server=f"rtmp://127.0.0.1:{self.twitch.port}/app")
        self.p._host.manager.paths.data = self.home / "data"
        self.p.connect = lambda host, port, tls=True, timeout=10: Direct(host, port)    # instead of the funnel
        self.funnel_says = ""
        self.p.can_reach = lambda host, port: self.funnel_says

    def tearDown(self):
        self.p._host.stop_flag.set()
        self.p.cancel()
        self.p.stop()
        self.kick.stop()
        self.twitch.stop()
        if self.old_site is None:
            os.environ.pop("POSTHAWK_AI_SITE", None)
        else:
            os.environ["POSTHAWK_AI_SITE"] = self.old_site

    def live(self):
        return [d for d in self.p._host.of("ui.studio.live") if d]

    def wait(self, until, seconds=30):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if until():
                return True
            time.sleep(0.05)
        return bool(until())

    def test_going_live_on_two_platforms_at_once(self):
        p = self.p
        self.module.SHOW_SETTLE = 2                                     # 30 seconds in PostHawk itself
        p.start()
        p.on_event("studio.golive", {"on": True})
        self.assertTrue(self.wait(lambda: any("Kick: waiting: letting the show settle" in d["words"]
                                              for d in self.live()), 5))
        both = lambda: all(s.lines and len(s.lines[-1].media) > 90 for s in (self.kick, self.twitch))  # noqa: E731
        self.assertTrue(self.wait(both, 40), (self.live()[-1:], p._host.lines[-5:]))
        for server, key in ((self.kick, "live_kick_123"), (self.twitch, "live_twitch_456?bandwidthtest=true")):
            line = server.lines[-1]
            self.assertEqual(line.key, key)
            kinds = [m[0] for m in line.media]
            self.assertEqual(kinds[:2], [9, 8], "H.264's and AAC's headers first")
            self.assertEqual(line.media[2][3] >> 4, 1, "then a keyframe")
            self.assertGreater(kinds.count(8), 20, "and sound")
            self.assertEqual(line.meta[1], "onMetaData")
        self.assertEqual(self.live()[-1]["platforms"], ["Kick", "Twitch"], "a Reconnect button for each")
        p.on_event("studio.reconnect", {"name": "Kick"})
        self.assertTrue(self.wait(lambda: len(self.kick.lines) == 2 and len(self.kick.lines[-1].media) > 30, 20),
                        self.live()[-1:])
        self.assertTrue(self.kick.lines[0].ended, "Kick was said goodbye to, then connected again")
        self.assertEqual(len(self.twitch.lines), 1, "Twitch was left alone")
        self.assertTrue(self.p._host.logged("Kick: reconnecting, as you asked."))
        words = self.live()[-1]["words"]
        self.assertTrue(self.wait(lambda: "Sound: from the mixer." in self.live()[-1]["words"], 10),
                        self.live()[-1]["words"])
        self.assertIn("LIVE 0:00:", words)
        self.assertTrue(self.p._host.logged("Going live on Kick and Twitch (1280x720, 30 fps, 1500 kbps"))
        self.assertTrue(self.p._host.logged("Kick: live."))
        self.assertFalse(any("live_kick_123" in text or "live_twitch_456" in text for _, text in p._host.lines))
        p.on_event("studio.golive", {"on": False})
        self.assertFalse(self.live()[-1]["live"])
        self.assertIn("you ended it", self.live()[-1]["words"])
        self.assertTrue(self.wait(lambda: self.kick.lines[-1].ended and self.twitch.lines[-1].ended, 10))
        self.assertTrue((self.home / "logs" / "studio_ffmpeg.log").exists())
        # each platform's own log and the first seconds of what it was sent, which a player can open
        logs = self.home / "logs"
        for name, key in (("kick", "live_kick_123"), ("twitch", "live_twitch_456")):
            text = (logs / f"stream_{name}.log").read_text(encoding="utf-8")
            for words in ("Asked for:", "Waiting before connecting: letting the show settle",
                          "Ready after", "connecting now.", "accepted the stream", "1280x720",
                          "Sent the video decoder's settings: H.264",
                          "Sent the sound decoder's settings: AAC LC, 48000 Hz, stereo",
                          "The first picture sent is a keyframe, at 0 ms", "you ended the stream."):
                self.assertIn(words, text, name)
            self.assertNotIn(key, text)
            self.assertEqual(text.count("Waiting before connecting: letting the show settle"), 1, "said once")
            probe = subprocess.run([find_ffmpeg(), "-hide_banner", "-i",
                                    str(logs / f"stream_{name}.flv")], capture_output=True, text=True)
            self.assertIn("Video: h264", probe.stderr, name)
            self.assertIn("1280x720", probe.stderr, name)
            self.assertIn("Audio: aac", probe.stderr, name)

    def test_a_platform_waits_for_the_funnel(self):
        p = self.p
        p.live_lock = threading.Lock()                                  # (the Studio is not started here)
        self.module.SHOW_SETTLE = 0
        fan = self.module.rtmp.Fanout(lambda words: None)
        fan.steady = lambda: True
        hold = p._hold(fan, "a.rtmps.youtube.com", 443)
        self.funnel_says = "the funnel is closed"
        self.assertTrue(hold().startswith(self.module.rtmp.FUNNEL_HOLD), "waited out, without a time limit")
        self.assertIn("the funnel is closed. Open the funnel", hold())
        self.funnel_says = ""
        self.assertEqual(hold(), "")
        fan.stop()

    def test_an_ffmpeg_only_for_nvenc(self):
        p = self.p
        p.settings.update(encoder="NVIDIA (NVENC)", ffmpeg_nvenc=str(self.home / "no_such_ffmpeg"))
        p.start()
        p.on_event("studio.golive", {"on": True})
        self.assertIn("The FFmpeg for NVENC was not found", self.live()[-1]["words"])
        self.assertIsNone(p.live)

    def test_nothing_to_go_live_on(self):
        p = self.p
        p.settings.update(kick_key="", twitch_on=False)
        p.start()
        p.on_event("studio.golive", {"on": True})
        self.assertIn("Paste your stream key for Kick", self.live()[-1]["words"])
        self.assertIn("under Broadcast", self.live()[-1]["words"], "it says where: beside each platform's chat")
        p.settings.update(kick_on=False)
        p.on_event("studio.golive", {"on": True})
        self.assertIn("Switch on at least one platform", self.live()[-1]["words"])
        p.settings.update(kick_on=True, kick_key="k", kick_server="https://kick.com")
        p.on_event("studio.golive", {"on": True})
        self.assertIn("Kick: the server address should start with rtmps://", self.live()[-1]["words"])
        self.assertIsNone(p.live)


class FindingFfmpeg(unittest.TestCase):
    def test_the_unzipped_download_inside_posthawk(self):
        module, _ = load_plugin("studio", tempfile.mkdtemp())
        root = Path(tempfile.mkdtemp())
        exe = root / "ffmpeg" / "ffmpeg-9.0.2-essentials_build" / "bin" / "ffmpeg.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"")
        self.assertEqual(module.find_ffmpeg("ffmpeg", root), str(exe))
        self.assertEqual(module.find_ffmpeg(str(exe), "/elsewhere"), str(exe), "a full path")
        self.assertEqual(module.find_ffmpeg(f'"{exe}"', "/elsewhere"), str(exe), "quotes around it are fine")
        self.assertEqual(module.find_ffmpeg("ffmpeg", Path(tempfile.mkdtemp())), shutil.which("ffmpeg") or "",
                         "otherwise one the computer already knows, or none")


class MissingPackages(unittest.TestCase):
    def test_a_python_without_the_packages_is_explained(self):
        bare = None
        for name in ("python3.11", "python3.12", "python3.14", "python3.15", sys.executable):
            path = shutil.which(name) or (name if os.path.isabs(name) else None)
            if path and subprocess.run([path, "-s", "-c", "import numpy"], capture_output=True).returncode != 0:
                bare = path
                break
        if bare is None:
            self.skipTest("every Python here has numpy")
        home = Path(tempfile.mkdtemp())
        (home / "logs").mkdir()
        _, p = load_plugin("studio", home / "logs", ai_python=bare)
        p._host.manager.paths.data = home
        try:
            with self.assertRaises(PluginError) as caught:
                p.start()
        finally:
            p.stop()
        self.assertIn("The AI Python is missing", str(caught.exception))
        self.assertIn("The Studio", str(caught.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
