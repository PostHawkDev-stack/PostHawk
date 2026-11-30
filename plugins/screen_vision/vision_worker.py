"""The Screen vision plugin's helper program: takes a picture of a screen or a window with FFmpeg, and has a
small local vision model describe it in a sentence or two.
Runs in the AI Python with llama-cpp-python (0.3.26 or newer, for its MTMDChatHandler, which reads pictures
with any model llama.cpp can see with: the model's .gguf and its projector, the "mmproj" .gguf) and Pillow.
It never uses the internet: PostHawk's guard is on, the model is read from files and FFmpeg only captures.

Requests from the plugin (plugins/screen_vision/plugin.py):
    setup   the model, its projector, the graphics card layers, and FFmpeg
    look    one picture: described when it has changed since the last look, else {"changed": false}
A quick health check, by hand:
    ai_python\\Scripts\\python.exe plugins\\screen_vision\\vision_worker.py --check
"""
import base64
import io
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from posthawk import desktop, helper, screencap         # noqa: E402

PICTURE = (1280, 720)               # the picture's size for the model (the screen is fitted inside it)
CHANGE = 4.0                        # how different (0 to 255 on average) a picture must be to describe it again
MOST_CHARS = 280                    # the director keeps a note's first 300 characters
PROMPT = ("You are the eyes of a live streamer's AI co-host. In one or two short sentences (under 40 words), say "
          "what is on this screen: which program or game, and what is happening right now. Mention only what "
          "someone watching the stream would care about. Do not copy long text, usernames, links or numbers.")

HINT_CHARS = 300                    # the most of your hint the model is given
REMEMBER_MOST = 5                   # the most earlier notes it can be shown

state = {"last": None, "failed_gfx": False, "notes": [], "core_pid": None}


def prompt(hint="", title="", earlier=()):
    """What the model is asked, with what helps it read the picture: your hint ("I'm playing Wuthering Waves, an
    open-world action game"), the title of the window it looks at (or of the one in front, on that screen), and
    what it saw a moment ago, so it can follow what is going on instead of starting from nothing each time."""
    text = PROMPT
    hint = " ".join(str(hint or "").split())[:HINT_CHARS]
    if hint:
        text += f"\nWhat the streamer says about it (trust this for names): {hint}"
    if title:
        text += f'\nThe window shown is titled "{title}": most likely the program or game.'
    if earlier:
        text += ("\nWhat you saw a moment ago (it may have changed; describe what you see now, and what is new): "
                 + " / ".join(earlier))
    return text


def setup(config):
    state["notes"], state["core_pid"] = [], config.get("core_pid")     # a new show: no earlier notes
    helper.note("Loading llama-cpp-python...")
    helper.add_cuda_folders()
    try:
        import llama_cpp
    except Exception as e:
        raise helper.HelperError(f"llama-cpp-python could not be loaded in the AI Python ({type(e).__name__}: {e}).")
    version = getattr(llama_cpp, "__version__", "unknown")
    try:
        from llama_cpp.llama_chat_format import MTMDChatHandler
    except ImportError:
        raise helper.HelperError(f"This llama-cpp-python ({version}) cannot read pictures: version 0.3.26 or newer "
                                 "has what vision needs (MTMDChatHandler). docs/ASSEMBLY_GUIDE.md, \"Screen "
                                 "vision\", has the command that updates it.")
    try:
        from PIL import Image
    except ImportError:
        Image = None
        helper.note("Pillow is not installed: every look is described, changed or not.")
    helper.note("Loading the vision model (the first time, this can take a minute)...")
    began = time.monotonic()
    try:
        handler = picture_reader(MTMDChatHandler, str(config["projector"]))
        llm = llama_cpp.Llama(model_path=str(config["model"]), chat_handler=handler,
                              n_ctx=int(config.get("n_ctx", 4096)), n_gpu_layers=int(config.get("gpu_layers", -1)),
                              verbose=False)
    except Exception as e:
        raise helper.HelperError(f"The vision model could not be loaded ({type(e).__name__}: {e}). Check that the "
                                 "projector (mmproj) file belongs to the same model.")
    try:
        gpu = bool(llama_cpp.llama_supports_gpu_offload())
    except Exception:
        gpu = None
    state.update(llm=llm, image=Image, ffmpeg=str(config.get("ffmpeg") or ""))
    helper.note(f"The vision model is loaded ({time.monotonic() - began:.0f} s).")
    return {"version": version, "gpu": gpu, "pillow": Image is not None}


def picture_reader(kind, projector):
    """The chat handler that reads pictures, made the way its version wants (README: clip_model_path=...)."""
    last = None
    for make in (lambda: kind(clip_model_path=projector, verbose=False), lambda: kind(clip_model_path=projector),
                 lambda: kind(projector)):
        try:
            return make()
        except TypeError as e:              # another version's way of naming it: try the next
            last = e
    raise last


def grab(inputs):
    """One JPEG picture from FFmpeg, or (b"", why not)."""
    command = [state["ffmpeg"], "-hide_banner", "-loglevel", "error", "-nostdin", *inputs, "-frames:v", "1",
               "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "3", "pipe:1"]
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=20,
                              creationflags=screencap.NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as e:
        return b"", str(e)
    picture = done.stdout
    if done.returncode == 0 and picture[:2] == b"\xff\xd8":
        return picture, ""
    lines = [x.strip() for x in done.stderr.decode("utf-8", "replace").splitlines() if x.strip()]
    return b"", (lines[-1][:200] if lines else f"FFmpeg ended with code {done.returncode}")


def changed(picture):
    """Whether this picture differs from the last one described (a tiny grey copy of each is compared)."""
    image = state.get("image")
    if image is None:
        return True
    try:
        small = image.open(io.BytesIO(picture)).convert("L").resize((32, 18)).tobytes()
    except Exception:
        return True
    last, state["last"] = state["last"], small
    if last is None or len(last) != len(small):
        return True
    return sum(abs(a - b) for a, b in zip(small, last)) / len(small) > CHANGE


def describe(picture, ask=PROMPT):
    url = "data:image/jpeg;base64," + base64.b64encode(picture).decode("ascii")
    messages = [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": url}},
                                             {"type": "text", "text": ask}]}]
    out = state["llm"].create_chat_completion(messages=messages, max_tokens=96, temperature=0.2, stream=False)
    return tidy(out["choices"][0]["message"]["content"])


def tidy(text):
    """One plain line: no markdown, no line breaks, at most MOST_CHARS characters, ending at a sentence."""
    text = " ".join(str(text or "").replace("*", "").replace("#", "").split())
    if len(text) > MOST_CHARS:
        cut = text[:MOST_CHARS]
        end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
        text = cut[:end + 1] if end > 40 else cut.rstrip() + "..."
    return text


def look(msg, send, cancelled):
    target = dict(msg.get("target") or {}, w=PICTURE[0], h=PICTURE[1], cursor=False)
    plan = screencap.plan(target, state["ffmpeg"], 5, state["failed_gfx"],
                          choose="choose a window in this plugin's Settings")
    if isinstance(plan, str):
        return {"problem": plan}
    inputs, how, what = plan
    picture, why = grab(inputs)
    if not picture:
        if how == screencap.WGC:
            state["failed_gfx"] = True              # try the older way next time
        return {"problem": f"no picture of {what} ({why})", "how": how, "what": what}
    if not changed(picture) and not msg.get("always"):
        return {"changed": False, "how": how, "what": what}
    title = ""
    if msg.get("use_title", True):
        if target.get("source") == "window":
            title = what                                   # the window it found by your words
        else:
            screens = desktop.screens()
            n = int(target.get("screen", 1))
            handle = screens[n - 1].handle if 1 <= n <= len(screens) else None
            title = desktop.in_front(handle, [p for p in (state["core_pid"], os.getpid()) if p]) if handle else ""
    remember = min(max(int(msg.get("remember", 2)), 0), REMEMBER_MOST)
    earlier = state["notes"][-remember:] if remember else []
    began = time.monotonic()
    note = describe(picture, prompt(msg.get("hint", ""), title, earlier))
    if note:
        state["notes"] = (state["notes"] + [note])[-REMEMBER_MOST:]
    return {"changed": True, "note": note, "how": how, "what": what, "seconds": round(time.monotonic() - began, 1),
            "title": title}


def check():
    info = {"ok": True, "python": sys.version.split()[0]}
    helper.add_cuda_folders()
    try:
        import llama_cpp
        info["version"] = getattr(llama_cpp, "__version__", "unknown")
        from llama_cpp.llama_chat_format import MTMDChatHandler    # noqa: F401
        info["pictures"] = True
    except ImportError as e:
        info["ok"], info["pictures"], info["error"] = False, False, str(e)
    try:
        import PIL                                  # noqa: F401
        info["pillow"] = True
    except ImportError:
        info["pillow"] = False
    return info


if __name__ == "__main__":
    helper.serve(setup, {"look": look}, check=check)
