"""The activity log: a plain-language diary of what PostHawk did.

Lines go to logs/activity.log and to the Log page of the window.
By default viewer messages are NOT written to the file (privacy); only what
happened is ("a donation was read", "the brain plugin stopped").
"""
import collections
import threading
import time


def rotate(path, max_bytes=1_000_000):
    """If a log file is bigger than max_bytes, rename it to *.old.log (replacing the previous old one)."""
    try:
        if path.is_file() and path.stat().st_size > max_bytes:
            path.replace(path.with_name(path.stem + ".old" + path.suffix))
    except OSError:
        pass


class ActivityLog:
    def __init__(self, logs_dir, bus, keep=400, max_bytes=1_000_000):
        self.bus = bus
        self.path = logs_dir / "activity.log"
        self.recent = collections.deque(maxlen=keep)     # so a window opened later can show earlier lines
        self._lock = threading.Lock()
        rotate(self.path, max_bytes)

    def write(self, text, level="info"):
        """level: info | good | warn | bad"""
        line = {"time": time.strftime("%H:%M:%S"), "text": str(text), "level": level}
        with self._lock:
            self.recent.append(line)
            try:
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} | {level:<4} | {line['text']}\n")
            except OSError:
                pass
        self.bus.publish("log", line)
