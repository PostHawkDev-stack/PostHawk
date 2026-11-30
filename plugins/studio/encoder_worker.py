"""Going live: the Studio's picture and its sound, encoded by FFmpeg (used by studio_worker.py).
Runs in the AI Python with numpy.

    drawing thread --frames--> paced writer --raw pictures on FFmpeg's stdin--------------+
    the sound mixer (sound_worker.py, its own helper) --local port--> SoundLine --local port--+--> FFmpeg
                                                         FFmpeg --FLV, local port--> the Studio plugin
FFmpeg only ever talks to this computer. The Studio plugin sends the stream on to Kick, Twitch and
YouTube through PostHawk's funnel (plugins/studio/rtmp.py).

Pictures and sound start at the same moment (t0, when FFmpeg connects), by the same clock: the mixer is
told t0 and sends its sound from exactly then on, and FFmpeg counts the timestamps (frames, samples), so
they stay together.
"""
import os
import re
import socket
import subprocess
import threading
import time
from collections import deque

RATE = 48000                        # sound: samples per second, two channels, 16-bit
BLOCK = 480                         # 10 ms

ENCODERS = ("Processor (x264)", "NVIDIA (NVENC)", "AMD (AMF)", "Intel (Quick Sync)")      # the first is the default


def video_options(encoder, kbps, gpu):
    rate = ["-b:v", f"{kbps}k", "-maxrate", f"{kbps}k", "-bufsize", f"{kbps * 2}k"]
    if encoder == "NVIDIA (NVENC)":           # Kick's guide: P6, Ultra Low Latency, CBR, main
        gpu_choice = ["-gpu", str(int(gpu))] if int(gpu) >= 0 else []
        return ["-c:v", "h264_nvenc", "-preset", "p6", "-tune", "ull", "-rc", "cbr", "-profile:v", "main", *rate,
                *gpu_choice]
    if encoder == "AMD (AMF)":
        return ["-c:v", "h264_amf", "-rc", "cbr", "-profile:v", "main", *rate]
    if encoder == "Intel (Quick Sync)":
        return ["-c:v", "h264_qsv", "-profile:v", "main", *rate]
    return ["-c:v", "libx264", "-preset", "veryfast", "-tune", "zerolatency", "-profile:v", "main",
            *rate, "-x264-params", "nal-hrd=cbr"]     # the processor (the default); Kick's guide: veryfast, main


def takes_input_queue(ffmpeg, run=subprocess.run):
    """Whether this FFmpeg takes -thread_queue_size before an input. FFmpeg up to 9.0 does, and it keeps the
    sound and the pictures from being dropped while the other is waited for. FFmpeg 9.1 (November 2026) and the
    git builds from autumn 2026 on took the input side of it away and refuse to start when it is given: "Option
    thread_queue_size ... cannot be applied to input url". FFmpeg is asked itself, with an input that is not
    there: only what it says about the option is read."""
    command = [ffmpeg, "-hide_banner", "-nostdin", "-thread_queue_size", "8", "-f", "s16le", "-ar", "8000", "-ac", "1",
               "-i", "posthawk-asks-about-an-option", "-f", "null", "-"]
    try:
        r = run(command, capture_output=True, timeout=20, stdin=subprocess.DEVNULL,
                creationflags=0x08000000 if os.name == "nt" else 0)
    except (OSError, subprocess.SubprocessError):
        return True                     # could not ask: as before; FFmpeg says what is wrong when it starts
    said = (r.stdout + r.stderr).decode("utf-8", "replace")
    return "thread_queue_size" not in said


def ffmpeg_command(ffmpeg, width, height, fps, audio_port, out_port, encoder, kbps, gpu=-1, audio_kbps=160,
                   input_queue=True):
    """input_queue: give -thread_queue_size before each input (see takes_input_queue)."""
    sound_queue = ["-thread_queue_size", "1024"] if input_queue else []
    picture_queue = ["-thread_queue_size", "64"] if input_queue else []
    return [ffmpeg, "-hide_banner", "-loglevel", "warning", "-stats", "-stats_period", "2",
            *sound_queue, "-f", "s16le", "-ar", str(RATE), "-ac", "2",
            "-i", f"tcp://127.0.0.1:{audio_port}",
            *picture_queue, "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{width}x{height}",
            "-r", str(fps), "-i", "pipe:0",
            "-map", "1:v:0", "-map", "0:a:0",
            *video_options(encoder, kbps, gpu), "-pix_fmt", "yuv420p", "-g", str(fps * 2),
            "-keyint_min", str(fps * 2),
            "-c:a", "aac", "-b:a", f"{audio_kbps}k", "-ar", str(RATE), "-ac", "2",
            "-f", "flv", "-flvflags", "no_duration_filesize", f"tcp://127.0.0.1:{out_port}"]


# ---- which NVIDIA card ----------------------------------------------------------------------------------
CARD = re.compile(r"GPU\s*#?(\d+)\s*-\s*<\s*(.+?)\s*>")   # nvenc: "[ GPU #1 - < Quadro P6000 > has Compute SM 6.1 ]"


def nvenc_cards(ffmpeg, run=subprocess.run):
    """FFmpeg's own list of the NVIDIA cards it can encode with, numbered as FFmpeg numbers them (its -gpu
    numbers can differ from Windows' and nvidia-smi's): ([(number, name)], FFmpeg's message lines)."""
    command = [ffmpeg, "-hide_banner", "-f", "lavfi", "-i", "color=black:s=256x256:d=0.1", "-frames:v", "1",
               "-c:v", "h264_nvenc", "-gpu", "list", "-f", "null", "-"]
    try:
        r = run(command, capture_output=True, timeout=30, stdin=subprocess.DEVNULL,
                creationflags=0x08000000 if os.name == "nt" else 0)
    except (OSError, subprocess.SubprocessError) as e:
        return [], [f"FFmpeg could not be asked for its NVIDIA cards ({e})"]
    lines = [x.strip() for x in (r.stdout + r.stderr).decode("utf-8", "replace").splitlines() if x.strip()]
    cards = [(int(m.group(1)), m.group(2).strip()) for m in map(CARD.search, lines) if m]
    return cards, lines


def choose_card(choice, cards, lines=()):
    """The Studio's "Graphics card for NVENC" -> (FFmpeg's -gpu number, or -1 for any; words for the Studio page).
    choice: "any", FFmpeg's number, or part of the card's name ("P6000"). Raises RuntimeError in plain words."""
    choice = str(choice if choice is not None else "").strip().strip('"')
    listed = ", ".join(f"#{n} {name}" for n, name in cards)
    try:
        number = -1 if choice.lower() in ("", "any") else int(float(choice))
    except ValueError:
        number = None
    if not cards:
        if number is not None:              # FFmpeg itself says what is wrong, if anything, when it starts
            return max(number, -1), ""
        raise RuntimeError("FFmpeg listed no NVIDIA card it can encode with, so PostHawk cannot find "
                           f"\"{choice}\". " + explain(list(lines)))
    if number is not None:
        if number < 0:
            return -1, f"NVENC on any card (FFmpeg's cards: {listed})"
        name = dict(cards).get(number)
        if name is None:
            raise RuntimeError(f"FFmpeg has no NVIDIA card #{number}. Its cards: {listed}. Put the card's name, for "
                               "example P6000, in \"Graphics card for NVENC\" in the Studio's Settings.")
        return number, f"NVENC on {name} (#{number})"
    found = [(n, name) for n, name in cards if choice.lower() in name.lower()]
    if len(found) != 1:
        how = "more than one card" if found else "no card"
        raise RuntimeError(f"\"{choice}\" matches {how} of FFmpeg's: {listed}. Put more of its name in \"Graphics "
                           "card for NVENC\" in the Studio's Settings.")
    return found[0][0], f"NVENC on {found[0][1]} (#{found[0][0]})"


# ---- sound ----------------------------------------------------------------------------------------------
class SoundLine:
    """The stream's sound for FFmpeg, from the moment t0 on: passed along from the Studio's sound mixer
    (sound_worker.py, a helper program of its own), or silence, kept in time, when the mixer is not there.

    If the mixer lets go of the line (it does when FFmpeg stops taking sound for 5 seconds, which happens
    while the encoder cannot keep up), the stream gets silence, kept in time, and the line asks the mixer
    again every RETRY seconds: once the encoder has caught up, the sound comes back by itself."""

    RETRY = 2.0                                     # seconds between asking the mixer again
    KEEP = 0.5                                      # on asking again: be at most this far behind the clock

    def __init__(self, ffmpeg_sock, port, t0):
        self.out, self.port, self.t0 = ffmpeg_sock, int(port or 0), t0
        self.sent = 0                                   # bytes given to FFmpeg
        self.running = True
        self.from_mixer = False
        self.lost = 0                                   # times the mixer's line was lost
        self.back = 0                                   # times it came back
        self.problem = "" if self.port else "the sound mixer is not running, so the stream is silent"
        self.thread = threading.Thread(target=self._run, name="sound-line", daemon=True)
        self.thread.start()

    def _run(self):
        try:
            while self.running:
                if self.port:
                    self._catch_up()
                    self._relay()
                if not self.running:
                    break
                self._silence(self.RETRY if self.port else None)
        except OSError as e:
            if self.running:
                self.problem = f"the sound line to FFmpeg closed ({e})"

    def _catch_up(self):
        """Before asking the mixer again: fill with silence up to KEEP seconds behind the clock, so the sound
        it gives is from the moment FFmpeg is at (the mixer keeps only the last 2 seconds)."""
        due = int((time.monotonic() - self.t0 - self.KEEP) * RATE) * 4
        while self.running and self.sent < due:
            n = min(due - self.sent, RATE * 4 // 10) // 4 * 4
            if n <= 0:
                break
            self.out.sendall(bytes(n))
            self.sent += n

    def _relay(self):
        try:
            mixer = socket.create_connection(("127.0.0.1", self.port), timeout=3)
            mixer.sendall(f"{self.t0 + self.sent / 4 / RATE:.6f}\n".encode("ascii"))     # from where FFmpeg is
            mixer.settimeout(0.5)
        except OSError as e:
            if not self.lost:
                self.problem = f"the sound mixer could not be reached ({e}), so the stream is silent; trying again"
            return
        if self.lost:
            self.back += 1
            self.problem = ""
        self.from_mixer = True
        try:
            while self.running:
                try:
                    data = mixer.recv(65536)
                except (TimeoutError, socket.timeout):
                    continue
                if not data:
                    raise ConnectionError("the mixer ended its line")
                self.out.sendall(data)                  # an error here is FFmpeg's line: _run reports it
                self.sent += len(data)
        except ConnectionError as e:
            if self.running:
                self.lost += 1
                self.problem = (f"the sound mixer let go of the line ({e}: the encoder fell behind), so the stream "
                                "is silent until the encoder catches up; the sound comes back by itself")
        finally:
            self.from_mixer = False
            try:
                mixer.close()
            except OSError:
                pass

    def _silence(self, seconds=None):
        """Silence, kept in step with the clock, for `seconds` (or until the end)."""
        until = None if seconds is None else time.monotonic() + seconds
        while self.running and (until is None or time.monotonic() < until):
            due = int((time.monotonic() - self.t0) * RATE) * 4
            n = (due - self.sent) // 4 * 4
            if n < BLOCK * 4:
                time.sleep(0.005)
                continue
            self.out.sendall(bytes(n))
            self.sent += n

    def words(self):
        if not self.from_mixer:
            return ""
        return "Sound: from the mixer" + (f" (back {self.back} time(s) after the encoder fell behind)."
                                          if self.back else ".")

    def stop(self):
        self.running = False


# ---- FFmpeg ---------------------------------------------------------------------------------------------
STATS = re.compile(r"fps=\s*([\d.]+).*?speed=\s*([\d.]+)x")
IMPORTANT = re.compile(r"driver|error|cannot|could not|not found|unknown|no nvenc|failed|invalid", re.I)
HINTS = (   # FFmpeg's words -> what to do, in plain words
    (re.compile(r"required nvenc API version|minimum required Nvidia driver", re.I),
     "Your NVIDIA driver is older than this FFmpeg's NVIDIA encoder needs. Put an older FFmpeg (7.1) in \"FFmpeg for "
     "NVENC\" in the Studio's Settings (cards like the Quadro P6000 stay on driver 580), update the driver if your "
     "cards allow it, or choose \"Processor (x264)\" as the Encoder."),
    (re.compile(r"No NVENC capable devices|Cannot load nvcuda|CUDA_ERROR_NO_DEVICE", re.I),
     "FFmpeg found no NVIDIA encoder. Choose another Encoder in the Studio's Settings, or another graphics card number."),
    (re.compile(r"Unknown encoder|Encoder not found", re.I),
     "This FFmpeg does not have that encoder. Choose another Encoder in the Studio's Settings."),
)


def explain(lines, code=None):
    """FFmpeg's messages in plain words: a hint first when one fits, then its most telling lines."""
    lines = [str(x) for x in lines]
    hints = [hint for pattern, hint in HINTS if any(pattern.search(x) for x in lines)]
    telling = [x for x in lines if IMPORTANT.search(x) and not x.startswith("frame=")][:3] or lines[-3:]
    words = " ".join(hints + [" / ".join(telling)]).strip()
    return words or f"FFmpeg ended (code {code})"


class Encoder:
    """FFmpeg, started and watched. Its messages go to logs/studio_ffmpeg.log."""

    def __init__(self, command, log_path):
        flags = 0x08000000 if os.name == "nt" else 0               # CREATE_NO_WINDOW: no black box pops up
        self.log = open(log_path, "a", encoding="utf-8", errors="replace") if log_path else None
        if self.log:
            self.log.write(f"\n---- {time.strftime('%Y-%m-%d %H:%M:%S')} starting FFmpeg\n")
            self.log.flush()
        self.proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.PIPE, creationflags=flags)
        self.last = deque(maxlen=60)
        self.fps, self.speed = 0.0, 0.0
        self.thread = threading.Thread(target=self._read, name="ffmpeg-messages", daemon=True)
        self.thread.start()

    def _read(self):
        part = b""
        while True:
            data = self.proc.stderr.read1(4096) if hasattr(self.proc.stderr, "read1") else self.proc.stderr.read(1)
            if not data:
                break
            part += data
            pieces = re.split(rb"[\r\n]+", part)
            part = pieces.pop()
            for raw in pieces:
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                found = STATS.search(line)
                if found:
                    self.fps, self.speed = float(found.group(1)), float(found.group(2))
                    continue
                self.last.append(line)
                if self.log:
                    self.log.write(line + "\n")
                    self.log.flush()

    def alive(self):
        return self.proc.poll() is None

    def why(self):
        return explain(list(self.last), self.proc.returncode)

    def finish(self):
        try:
            self.proc.stdin.close()                 # FFmpeg ends the stream properly once its input ends
        except OSError:
            pass
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(5)
        self.thread.join(2)
        if self.log:
            self.log.write(f"---- FFmpeg ended (code {self.proc.returncode})\n")
            self.log.close()


def accept(server, encoder, seconds):
    """Wait for FFmpeg to open the sound line."""
    end = time.monotonic() + seconds
    server.settimeout(0.25)
    while time.monotonic() < end:
        if not encoder.alive():
            return None
        try:
            sock, _ = server.accept()
            return sock
        except (TimeoutError, socket.timeout):
            continue
    return None


def run(studio, msg, send, cancelled):
    """The golive request: until cancelled. Sends {"state": words} now and then."""
    width, height = studio.comp.width, studio.comp.height
    fps = int(msg.get("fps", 30))
    ffmpeg = str(msg.get("ffmpeg") or "")
    if not ffmpeg or not os.path.isfile(ffmpeg):
        raise RuntimeError(f"FFmpeg was not found at {ffmpeg or '(nowhere)'}")
    chosen = str(msg.get("encoder") or ENCODERS[0])
    gpu, card = -1, ""
    if chosen == "NVIDIA (NVENC)":
        send({"state": "asking FFmpeg for its NVIDIA cards..."})
        gpu, card = choose_card(msg.get("gpu", "any"), *nvenc_cards(ffmpeg))
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    command = ffmpeg_command(ffmpeg, width, height, fps, server.getsockname()[1], int(msg["port"]),
                             chosen, int(msg.get("kbps", 6000)), gpu, int(msg.get("audio_kbps", 160)),
                             input_queue=takes_input_queue(ffmpeg))
    encoder = Encoder(command, msg.get("log"))
    line = None
    sound = None
    try:
        sound = accept(server, encoder, 20)
        if sound is None:
            raise RuntimeError(f"FFmpeg did not start: {encoder.why()}")
        studio.start_live(fps)
        t0 = time.monotonic()
        line = SoundLine(sound, msg.get("sound_port"), t0)
        send({"state": f"encoding {width}x{height} at {fps} fps" + (f", {card}." if card else ".")})
        frame = studio.wait_frame(10)
        if frame is None:
            raise RuntimeError("the Studio drew no picture")
        n, last_word, slow_since = 0, time.monotonic(), None
        while not cancelled():
            due = t0 + n / fps
            now = time.monotonic()
            if due > now:
                time.sleep(due - now)
            frame = studio.frame if studio.frame is not None else frame
            try:
                encoder.proc.stdin.write(frame.data)
                encoder.proc.stdin.flush()
            except (OSError, ValueError):
                raise RuntimeError(f"FFmpeg stopped: {encoder.why()}")
            n += 1
            now = time.monotonic()
            if now - last_word >= 2:
                last_word = now
                behind = now - (t0 + n / fps)
                slow_since = (slow_since or now) if behind > 1.0 else None
                words = f"encoding: {encoder.fps:.0f} fps, speed {encoder.speed:.2f}x"
                words += f", {card}." if card else "."
                if line.words():
                    words += " " + line.words()
                if slow_since and now - slow_since > 5:
                    words += " The encoder cannot keep up: choose a lower bitrate or another encoder."
                if line.problem:
                    words += " " + line.problem[:1].upper() + line.problem[1:] + "."
                send({"state": words})
            if not encoder.alive():
                raise RuntimeError(f"FFmpeg stopped: {encoder.why()}")
        return {"frames": n}
    finally:
        studio.stop_live()
        if line is not None:
            line.stop()
            line.thread.join(1)
        for s in (sound, server):                   # FFmpeg ends once both its inputs have ended
            if s is not None:
                try:
                    s.close()
                except OSError:
                    pass
        encoder.finish()
