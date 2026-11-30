"""The switchboard. Parts of PostHawk never call each other directly; they post
messages here and the bus drops a copy into the letterbox of everyone who asked
for that kind of message.

Why letterboxes: every part (each plugin, the window, the director) reads its
own letterbox at its own pace. A slow or broken plugin can only delay itself.
It can never freeze the window or the show.

A message is a pair: (topic, data). The list of topics is in docs/HOW_IT_WORKS.md.
"""
import collections
import threading


class Mailbox:
    """One part's own letterbox. Safe to use from any thread."""

    def __init__(self, name, limit=2000):
        self.name = name
        self.limit = limit
        self.dropped = 0            # how many old messages were thrown away because nobody read them
        self._items = collections.deque()
        self._cond = threading.Condition()

    def put(self, topic, data=None):
        with self._cond:
            if len(self._items) >= self.limit:
                self._items.popleft()
                self.dropped += 1
            self._items.append((topic, data))
            self._cond.notify()

    def get(self, timeout=None):
        """Wait up to `timeout` seconds for a message. Returns (topic, data), or None if nothing came."""
        with self._cond:
            if not self._items:
                self._cond.wait(timeout)
            return self._items.popleft() if self._items else None

    def get_nowait(self):
        with self._cond:
            return self._items.popleft() if self._items else None

    def __len__(self):
        with self._cond:
            return len(self._items)


class Bus:
    def __init__(self):
        self._lock = threading.Lock()
        self._subs = []             # (pattern, mailbox)

    def mailbox(self, name, topics, limit=2000):
        """Make a letterbox that receives the given topics.
        A topic can be exact ("say"), a family ("turn.*") or everything ("*")."""
        box = Mailbox(name, limit)
        with self._lock:
            for t in topics:
                self._subs.append((t, box))
        return box

    def close(self, box):
        with self._lock:
            self._subs = [(t, b) for (t, b) in self._subs if b is not box]

    @staticmethod
    def _match(pattern, topic):
        if pattern == "*" or pattern == topic:
            return True
        return pattern.endswith(".*") and topic.startswith(pattern[:-1])

    def publish(self, topic, data=None):
        with self._lock:
            targets = [b for (t, b) in self._subs if self._match(t, topic)]
        seen = set()
        for box in targets:
            if id(box) not in seen:         # one copy per letterbox even if two patterns match
                seen.add(id(box))
                box.put(topic, data)
