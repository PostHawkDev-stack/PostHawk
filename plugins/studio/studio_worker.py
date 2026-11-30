"""The Studio's helper program: puts the stream's picture together and sends small previews to PostHawk.
Runs in the AI Python with numpy, opencv-python-headless (cv2), Pillow (PIL) and, for VTube Studio's
picture, SpoutGL (docs/ASSEMBLY_GUIDE.md, "The Studio").

Requests from the Studio plugin (plugins/studio/plugin.py):
    setup                  the canvas size, the preview's size and rate, and whether to flip Spout pictures
    scene                  the layers of the scene to show (and the canvas size)
    caption                what the AI is saying now ("" = clear it after a moment)
    chat                   one chat line (text, and whether it is a priority message)
    levels                 how loud each of the sound mixer's sources is now (for PNGtuber layers)
    speaking               whether the AI is saying a sentence (for a voice that plays its own sound)
    preview  (background)  a small PNG of the picture, a few times a second, until cancelled
    golive   (background)  encode the picture with FFmpeg (encoder_worker.py), with the sound mixer's sound
                           (sound_worker.py, the Studio's other helper program), until cancelled
"Screen or window" layers are captured by FFmpeg too (capture_worker.py), each while it is being drawn.
One drawing thread does all the drawing and all the Spout2 receiving (OpenGL wants a single thread).
While live it draws at the stream's rate (30 pictures a second at first); otherwise at the preview's.
"""
import base64
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from posthawk import helper                     # noqa: E402

CAPTION_HOLD = 1.5                              # seconds a finished sentence stays on screen
MISSING = {"numpy": "numpy", "cv2": "opencv-python-headless", "PIL": "Pillow"}

state = {}


class Studio:
    def __init__(self, config, comp, spout, captures=None):
        self.comp_module, self.spout_module = comp, spout
        self.captures = captures
        self.comp = comp.Compositor(int(config.get("width", 1920)), int(config.get("height", 1080)))
        self.rate = max(1.0, min(30.0, float(config.get("preview_fps", 8))))
        self.preview_width = int(config.get("preview_width", 480))
        self.flip = bool(config.get("flip", False))
        self.lock = threading.Lock()
        self.ready = threading.Condition()
        self.png, self.png_size, self.number = b"", (0, 0), 0
        self.receivers = {}
        self.spout_problem = "" if spout is not None else "SpoutGL is not installed in the AI Python"
        self.clear_at = 0.0
        self.live_fps = 0                       # > 0 while live: draw this many pictures a second
        self.frame = None                       # the newest full-size picture, while live
        self.running = True
        self.thread = threading.Thread(target=self._run, name="drawing", daemon=True)
        self.thread.start()

    # ---- what the plugin tells us -------------------------------------------------------------------
    def set_scene(self, msg):
        with self.lock:
            if msg.get("width") and msg.get("height"):
                self.comp.set_size(msg["width"], msg["height"])
            self.comp.set_layers(msg.get("layers") or [])

    def set_caption(self, text):
        with self.lock:
            text = " ".join(str(text or "").split())[:400]
            if text:
                self.comp.caption, self.clear_at = text, 0.0
            elif self.comp.caption:
                self.clear_at = time.monotonic() + CAPTION_HOLD

    def add_chat(self, text, priority, platform=""):
        with self.lock:
            self.comp.add_chat(text, priority, platform)

    def set_levels(self, levels):
        with self.lock:
            self.comp.set_loudness(levels)

    def set_speaking(self, on):
        with self.lock:
            self.comp.speaking = bool(on)

    def set_thinking(self, on):
        with self.lock:
            self.comp.thinking = bool(on)

    def set_mouth(self, level):
        with self.lock:
            self.comp.set_mouth(level)

    def react(self, what):
        with self.lock:
            self.comp.react(str(what))

    def set_mood(self, name):
        with self.lock:
            self.comp.set_mood(name)

    # ---- the drawing thread ---------------------------------------------------------------------------
    def _vtube(self, sender):
        rx = self.receivers.get(sender)
        if rx is None:
            if self.spout_problem:
                return None
            try:
                rx = self.spout_module.Receiver(sender, flip=self.flip)
            except Exception as e:
                self.spout_problem = f"Spout2 could not start ({type(e).__name__}: {e})"
                helper.note(self.spout_problem)
                return None
            self.receivers[sender] = rx
        try:
            return rx.read()
        except Exception as e:
            rx.state = f"Spout2 problem ({type(e).__name__}: {e})"
            return None

    def vtube_state(self):
        senders = [layer.get("sender") for layer in self.comp.layers
                   if layer.get("kind") == "vtube" and layer.get("visible", True)]
        if not senders:
            return "no VTube Studio layer in this scene"
        if self.spout_problem:
            return self.spout_problem
        rx = self.receivers.get(senders[0])
        return rx.state if rx is not None else "waiting"

    # ---- going live (encoder_worker.py) -----------------------------------------------------------------
    def start_live(self, fps):
        self.frame = None
        self.live_fps = max(1, int(fps))

    def stop_live(self):
        self.live_fps = 0
        self.frame = None

    def wait_frame(self, seconds):
        end = time.monotonic() + seconds
        while self.frame is None and time.monotonic() < end and self.running:
            time.sleep(0.01)
        return self.frame

    def _run(self):
        last_preview = 0.0
        while self.running:
            began = time.monotonic()
            live = self.live_fps
            period = 1.0 / live if live else 1.0 / self.rate
            try:
                with self.lock:
                    if self.clear_at and began >= self.clear_at:
                        self.comp.caption, self.clear_at = "", 0.0
                    picture = self.comp.draw(self._vtube, self.captures.frame if self.captures else None)
                    words = self.vtube_state()
                    problems = sorted(set(self.comp.problems.values()))
                captured = []
                if self.captures is not None:
                    self.captures.tidy()
                    for state, problem in self.captures.states():
                        if problem:
                            problems.append(f"Screen or window: {problem}.")
                        else:
                            captured.append(state)
                if live:
                    self.frame = picture
                if not live or began - last_preview >= 1.0 / self.rate - 0.002:
                    last_preview = began
                    png, w, h = self.comp_module.preview_png(picture, self.preview_width)
                    with self.ready:
                        self.png, self.png_size, self.number = png, (w, h), self.number + 1
                        self.info = {"vtube": words, "problems": problems, "captures": captured}
                        self.ready.notify_all()
            except Exception as e:
                helper.note(f"Drawing problem: {type(e).__name__}: {e}")
            time.sleep(max(0.002, period - (time.monotonic() - began)))
        for rx in self.receivers.values():
            rx.close()
        if self.captures is not None:
            self.captures.stop()
        self.comp.close()                       # stop talking to KaliburOfKuda

    def stop(self):
        self.running = False


def setup(config):
    helper.note("Loading numpy, OpenCV and Pillow...")
    for name, package in MISSING.items():
        try:
            __import__(name)
        except ImportError:
            raise helper.HelperError(f"The AI Python is missing {package}. docs/ASSEMBLY_GUIDE.md, \"The Studio\", "
                                     "has the one command that adds what the Studio needs.")
    import compositor_worker as comp
    helper.note("Looking for Spout2 (SpoutGL)...")
    try:
        import SpoutGL                          # noqa: F401
        import spout_worker as spout
    except ImportError:
        spout = None
    import capture_worker
    log_path = config.get("capture_log")

    def log(line):
        if log_path:
            try:
                with open(log_path, "a", encoding="utf-8", errors="replace") as f:
                    f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {line}\n")
            except OSError:
                pass
    if capture_worker.desktop.available():
        capture_worker.desktop.make_dpi_aware()          # real pixels, also on screens scaled above 100%
    captures = capture_worker.Captures(str(config.get("ffmpeg") or ""), int(config.get("fps", 30)), log)
    studio = state["studio"] = Studio(config, comp, spout, captures)
    info = dict(comp.versions())
    info["spout"] = spout.version() if spout is not None else ""
    if spout is None:
        helper.note("SpoutGL is not installed, so VTube Studio's picture cannot be shown.")
    return dict(info, problem=studio.spout_problem)


def scene(msg, send, cancelled):
    state["studio"].set_scene(msg)
    return {}


def caption(msg, send, cancelled):
    state["studio"].set_caption(msg.get("text", ""))
    return {}


def chat(msg, send, cancelled):
    state["studio"].add_chat(msg.get("text", ""), bool(msg.get("priority")), str(msg.get("platform") or ""))
    return {}


def levels(msg, send, cancelled):
    state["studio"].set_levels(msg.get("levels") or {})
    return {}


def speaking(msg, send, cancelled):
    state["studio"].set_speaking(msg.get("on"))
    return {}


def thinking(msg, send, cancelled):
    state["studio"].set_thinking(msg.get("on"))
    return {}


def mouth(msg, send, cancelled):
    state["studio"].set_mouth(msg.get("level", 0))
    return {}


def react(msg, send, cancelled):
    state["studio"].react(msg.get("what", ""))
    return {}


def mood(msg, send, cancelled):
    state["studio"].set_mood(msg.get("name", ""))
    return {}


@helper.background
def golive(msg, send, cancelled):
    import encoder_worker
    try:
        return encoder_worker.run(state["studio"], msg, send, cancelled)
    except RuntimeError as e:
        raise helper.HelperError(str(e))


@helper.background
def preview(msg, send, cancelled):
    studio = state["studio"]
    seen = 0
    while not cancelled():
        with studio.ready:
            if studio.number == seen:
                studio.ready.wait(1.0)
            if studio.number == seen or not studio.png:
                continue
            seen, png, (w, h), info = studio.number, studio.png, studio.png_size, dict(studio.info)
        send(dict(info, png=base64.b64encode(png).decode("ascii"), w=w, h=h))
    return {"sent": seen}


def check():
    info = {"ok": True, "python": sys.version.split()[0]}
    for name, package in MISSING.items():
        try:
            __import__(name)
        except ImportError:
            info["ok"], info["error"] = False, f"{package} is missing"
    try:
        import SpoutGL                          # noqa: F401
        info["spout"] = True
    except ImportError:
        info["spout"] = False
    try:
        import soundcard                        # noqa: F401
        info["soundcard"] = True
    except Exception:
        info["soundcard"] = False
    return info


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    helper.serve(setup, {"scene": scene, "caption": caption, "chat": chat, "levels": levels, "speaking": speaking,
                  "thinking": thinking, "mouth": mouth, "react": react, "mood": mood,
                         "preview": preview, "golive": golive}, check=check)
