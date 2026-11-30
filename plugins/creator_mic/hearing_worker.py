"""The hearing plugin's helper program: listens to your microphone, finds where you start and stop talking,
and turns what you said into words with a speech model on this computer (faster-whisper).
Runs in the AI Python with faster-whisper, numpy and soundcard. It never uses the internet: PostHawk's guard
is on, and the model is read from its folder (nothing is downloaded).

Requests from the plugin (plugins/creator_mic/plugin.py):
    setup   the model, where it runs, the microphone, and how you talk to it (pauses, or a push-to-talk key)
    heard   what was heard since the last time it was asked, and how the listening is going
A quick health check, by hand:
    ai_python\\Scripts\\python.exe plugins\\creator_mic\\hearing_worker.py --check
"""
import collections
import math
import queue
import sys
import threading
import time
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
for folder in (ROOT, HERE):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
from posthawk import helper                     # noqa: E402
import listening                                # noqa: E402

RATE = 16000                                    # what the speech model hears
MIC_RATE = 48000                                # what the microphone is asked for (3 x 16000)
STEP = MIC_RATE // RATE
FRAME = int(MIC_RATE * listening.FRAME_SECONDS)
BEFORE = 10                                     # frames kept from just before you started (0.3 s)
AFTER = 10                                      # frames of the pause kept after you stopped (0.3 s)
WAITING_MOST = 4                                # pieces waiting for the model; older ones are let go
INSTALL = ("docs/ASSEMBLY_GUIDE.md, \"Hearing you\", has the one command that adds it "
           "(ai_python\\Scripts\\python -m pip install faster-whisper soundcard).")

state = {"np": None, "model": None, "options": {}, "key": None, "key_down": None, "level": -120.0,
         "words": "Starting...", "stop": None}
results = collections.deque(maxlen=20)          # what was heard, until the plugin asks
pieces = queue.Queue()                          # (sound, when it ended, seconds long) for the model


# ---- loading ---------------------------------------------------------------------------------------------
def setup(config):
    helper.note("Loading numpy and soundcard...")
    try:
        import numpy as np
        import soundcard
    except Exception as e:
        raise helper.HelperError(f"A package is missing in the AI Python ({type(e).__name__}: {e}). {INSTALL}")
    device = "cuda" if config.get("device") == "cuda" else "cpu"
    if device == "cuda":
        helper.add_cuda_folders()
    helper.note("Loading faster-whisper...")
    try:
        from faster_whisper import WhisperModel
        import faster_whisper
    except Exception as e:
        raise helper.HelperError(f"faster-whisper could not be loaded ({type(e).__name__}: {e}). {INSTALL}")
    mic = find_microphone(soundcard, str(config.get("mic") or ""))
    mode = config.get("mode", listening.NAME)
    key_down = None
    if mode == listening.KEY:
        key_down = windows_key(listening.key_code(config.get("key")))
    helper.note("Loading the speech model (the first time, this can take a minute)...")
    began = time.monotonic()
    try:
        model = WhisperModel(str(config["model"]), device=device, device_index=0,
                             compute_type="int8" if device == "cpu" else "auto",
                             cpu_threads=int(config.get("threads", 4)), local_files_only=True)
    except Exception as e:
        hint = (" On a graphics card it also needs NVIDIA's cuBLAS and cuDNN 9 for CUDA 12 in the AI Python "
                "(docs/ASSEMBLY_GUIDE.md, \"Hearing you\"), or choose the processor." if device == "cuda" else "")
        raise helper.HelperError(f"The speech model could not be loaded ({type(e).__name__}: {e}). Check that its "
                                 f"folder holds model.bin, config.json and tokenizer.json.{hint}")
    hotwords = ", ".join(str(n) for n in config.get("names") or [] if str(n).strip())
    state.update(np=np, model=model, key_down=key_down, level=-120.0, words="Listening.",
                 options={"language": str(config.get("language") or "").strip() or None,
                          "beam_size": int(config.get("beam", 1)), "hotwords": hotwords or None})
    stop = state["stop"] = threading.Event()
    endpointer = listening.Endpointer(pause=float(config.get("pause", 0.8)))
    threading.Thread(target=listen, args=(mic, endpointer, stop), name="microphone", daemon=True).start()
    threading.Thread(target=transcribe_all, args=(stop,), name="speech model", daemon=True).start()
    helper.note(f"The speech model is loaded ({time.monotonic() - began:.0f} s).")
    return {"version": getattr(faster_whisper, "__version__", "unknown"), "mic": mic.name, "device": device}


def find_microphone(soundcard, name):
    """Windows' default microphone, or the first whose name holds `name` (the same rule as the Studio's)."""
    if name:
        for mic in soundcard.all_microphones():
            if name.lower() in mic.name.lower():
                return mic
        known = ", ".join(m.name for m in soundcard.all_microphones()) or "none"
        raise helper.HelperError(f"No microphone has \"{name}\" in its name. Microphones found: {known}.")
    try:
        mic = soundcard.default_microphone()
    except Exception as e:
        raise helper.HelperError(f"Windows has no default microphone ({type(e).__name__}: {e}).")
    if mic is None:
        raise helper.HelperError("Windows has no default microphone.")
    return mic


def windows_key(code):
    """A function that says whether this key is held down right now, even while a game has the focus."""
    if code is None:
        raise helper.HelperError(f"The push-to-talk key was not understood. These work: {listening.KEY_NAMES}.")
    try:
        import ctypes
        get = ctypes.windll.user32.GetAsyncKeyState
    except (ImportError, AttributeError):
        raise helper.HelperError("Push-to-talk works on Windows only.")
    return lambda: bool(get(code) & 0x8000)


# ---- listening --------------------------------------------------------------------------------------------
def listen(mic, endpointer, stop):
    """The microphone's own thread: 30 ms at a time, mono, 16 kHz, into hand()."""
    np = state["np"]
    warnings.simplefilter("ignore")                 # soundcard warns about every small gap
    took = {"before": collections.deque(maxlen=BEFORE), "now": None, "quiet": 0}
    while not stop.is_set():
        try:
            for channels in (1, None):              # some microphones only open with their own channel count
                try:
                    recorder = mic.recorder(samplerate=MIC_RATE, channels=channels, blocksize=FRAME)
                    recorder.__enter__()
                    break
                except Exception:
                    if channels is None:
                        raise
            try:
                state["words"] = "Listening."
                while not stop.is_set():
                    block = np.asarray(recorder.record(numframes=FRAME), dtype=np.float32)
                    mono = block.mean(axis=1) if block.ndim == 2 else block
                    usable = len(mono) - len(mono) % STEP
                    hand(mono[:usable].reshape(-1, STEP).mean(axis=1), endpointer, took)
            finally:
                recorder.__exit__(None, None, None)
        except Exception as e:
            state["words"] = f"The microphone stopped ({type(e).__name__}: {e}). Trying again in 3 seconds."
            helper.note(state["words"])
            stop.wait(3)


def loudness(frame):
    np = state["np"]
    rms = float(np.sqrt(np.mean(np.square(frame, dtype=np.float64)))) if len(frame) else 0.0
    return 20 * math.log10(max(rms, 1e-6))


def hand(frame, endpointer, took):
    """One 30 ms frame of 16 kHz sound. Collects what you say, and sends each finished piece to the model."""
    db = state["level"] = loudness(frame)
    key_down = state.get("key_down")
    if key_down is not None:                        # push-to-talk: only while the key is held
        if key_down():
            if took["now"] is None:
                took["now"] = list(took["before"])
            took["now"].append(frame)
            took["quiet"] = 0
        elif took["now"] is not None:
            took["now"].append(frame)               # a little after letting go, so the last word is whole
            took["quiet"] += 1
            if took["quiet"] >= 6:
                finish(took["now"], endpointer=None)
                took["now"] = None
        took["before"].append(frame)
        return
    said = endpointer.feed(db)
    if said == "start":
        took["now"] = list(took["before"])
    if took["now"] is not None:
        took["now"].append(frame)
    took["before"].append(frame)
    if said in ("end", "cut", "drop") and took["now"] is not None:
        if said != "drop":
            finish(took["now"], endpointer)
        took["now"] = None


def finish(frames, endpointer):
    np = state["np"]
    if endpointer is not None and len(frames) > endpointer.pause_frames:
        frames = frames[:len(frames) - endpointer.pause_frames + AFTER]       # most of the pause left out
    sound = np.concatenate(frames).astype(np.float32)
    if len(sound) < RATE * 0.3:
        return
    while pieces.qsize() >= WAITING_MOST:
        try:
            pieces.get_nowait()                     # the model is behind: the oldest piece is let go
        except queue.Empty:
            break
    pieces.put((sound, time.monotonic(), len(sound) / RATE))


# ---- turning it into words --------------------------------------------------------------------------------
def transcribe_all(stop):
    while not stop.is_set():
        try:
            sound, ended, length = pieces.get(timeout=0.5)
        except queue.Empty:
            continue
        state["words"] = "Hearing you..."
        began = time.monotonic()
        try:
            text = words_in(sound)
        except Exception as e:
            state["words"] = f"The speech model had a problem ({type(e).__name__}: {e})."
            helper.note(state["words"])
            continue
        state["words"] = "Listening."
        if text:
            results.append({"text": text, "ended": ended, "length": round(length, 2),
                            "seconds": round(time.monotonic() - began, 2)})


def words_in(sound):
    """The words in one piece of sound, leaving out parts the model itself thinks were not speech."""
    o = state["options"]
    segments, _ = state["model"].transcribe(sound, language=o.get("language"), beam_size=o.get("beam_size", 1),
                                            vad_filter=True, condition_on_previous_text=False,
                                            without_timestamps=True, hotwords=o.get("hotwords"))
    kept = []
    for seg in segments:
        if getattr(seg, "no_speech_prob", 0.0) > 0.6 and getattr(seg, "avg_logprob", 0.0) < -1.0:
            continue
        kept.append(str(seg.text).strip())
    text = " ".join(t for t in kept if t).strip()
    return "" if listening.junk(text) else text


# ---- requests ---------------------------------------------------------------------------------------------
def heard(msg, send, cancelled):
    now = time.monotonic()
    out = []
    while results:
        item = results.popleft()
        out.append({"text": item["text"], "ago": round(now - item["ended"], 2), "length": item["length"],
                    "seconds": item["seconds"]})
    return {"heard": out, "words": state["words"], "level": round(state["level"], 1)}


def check():
    info = {"ok": True, "python": sys.version.split()[0]}
    for name in ("faster_whisper", "numpy", "soundcard"):
        try:
            module = __import__(name)
            info[name] = getattr(module, "__version__", True)
        except Exception as e:
            info["ok"], info[name] = False, f"missing ({type(e).__name__})"
    if info.get("soundcard") not in (None, False) and "missing" not in str(info.get("soundcard")):
        try:
            import soundcard
            info["microphone"] = soundcard.default_microphone().name
        except Exception as e:
            info["microphone"] = f"none ({type(e).__name__})"
    return info


if __name__ == "__main__":
    helper.serve(setup, {"heard": heard}, check=check)
