"""The waiting lines for audience messages (and for you, the streamer).

PRIORITY lane: donations, subs, gifted subs and raids (you choose which on the
Settings page). Nothing in this lane is ever thrown away, and it is read in the
order it arrived, before any regular chat.

YOU (the "creator" lane): what you say to the AI on your microphone (a hearing plugin turns it into
words). It comes after the priority lane and before regular chat. Only a few are kept, and anything you
said more than a short while ago is let go: a late answer to something you said a minute ago would be odd.

CHAT lane: everything else. A busy chat produces far more messages than anyone
can answer, so this lane is allowed to forget: it keeps a limited number, and
messages that waited too long are dropped as stale. It is also fair:
  - each viewer has at most one turn waiting: a second message from someone who is still waiting joins their
    first ("hi / what game is this?"), keeping their newest few messages, so one fast typer cannot fill the line;
  - viewers take turns: the next one answered is whoever was answered longest ago (or never), and only among
    viewers alike does "newest" or "oldest" first decide.

Gifted subs: one person gifting 20 subs often arrives as 20 separate events.
Events from the same gifter are added together while they wait, so they are
read once ("Sam gifted 20 subs") instead of twenty times.
"""
import collections

from .events import CREATOR, GIFT_SUB

CREATOR_KEEP = 3                            # what you said that is still waiting (the oldest goes first)
JOINED_KEEP = 3                             # a waiting viewer's newest messages kept together in their turn
ANSWERED_KEEP = 500                         # viewers remembered for taking turns (the longest-ago are let go)


class Inbox:
    def __init__(self, settings):
        self.settings = settings
        self.priority = collections.deque()
        self.chat = collections.deque()
        self.creator = collections.deque()
        self.skipped = 0                    # regular chat messages forgotten so far
        self.answered = {}                  # (platform, name) -> when that viewer's last turn was taken

    # ---- helpers -------------------------------------------------------------
    def is_priority_kind(self, kind):
        kinds = self.settings.get("show.priority_kinds", [])
        return kind in kinds if isinstance(kinds, list) else False

    def _trim(self, now):
        mine = self.settings.number("show.creator_stale_seconds", 30, 5, 600)
        while self.creator and now - self.creator[0].time > mine:
            self.creator.popleft()
        while len(self.creator) > CREATOR_KEEP:
            self.creator.popleft()
        stale = self.settings.number("show.chat_stale_seconds", 90, 5, 3600)
        while self.chat and now - self.chat[0].time > stale:
            self.chat.popleft()
            self.skipped += 1
        limit = int(self.settings.number("show.chat_queue_max", 50, 1, 1000))
        while len(self.chat) > limit:
            self.chat.popleft()
            self.skipped += 1

    @staticmethod
    def _who(event):
        return (event.platform, (event.user or "").strip().lower())

    def _join(self, event, now):
        """A second message from a viewer who is still waiting joins their turn. Returns True if it did."""
        who = self._who(event)
        if not who[1]:
            return False                    # no name: nobody to join
        for old in self.chat:
            if self._who(old) == who:
                parts = old.data.setdefault("joined", [old.text] if old.text else [])
                if event.text:
                    parts.append(event.text)
                del parts[:-JOINED_KEEP]
                limit = int(self.settings.number("show.max_message_chars", 300, 20, 4000))
                text = " / ".join(parts)
                while len(text) > limit and len(parts) > 1:
                    parts.pop(0)
                    text = " / ".join(parts)
                old.text = text[:limit]
                old.time = now               # still a live conversation: not stale yet
                self.chat.remove(old)
                self.chat.append(old)        # it is now the newest in the line
                return True
        return False

    def _merge_gift(self, event, now):
        window = self.settings.number("show.gift_group_seconds", 12, 0, 300)
        if window <= 0:
            return False
        for old in reversed(self.priority):
            if (old.kind == GIFT_SUB and old.platform == event.platform
                    and old.user.lower() == event.user.lower()
                    and now - old.data.get("last_gift", old.time) <= window):
                old.count += event.count
                old.data["last_gift"] = now
                if event.text and not old.text:
                    old.text = event.text
                return True
        return False

    def _ready(self, event, now):
        """A gifted-sub event waits a moment, so the rest of the burst can join it."""
        if event.kind != GIFT_SUB:
            return True
        settle = min(self.settings.number("show.gift_settle_seconds", 3, 0, 30),
                     self.settings.number("show.gift_group_seconds", 12, 0, 300))
        return now - event.data.get("last_gift", event.time) >= settle

    # ---- used by the director ------------------------------------------------
    def add(self, event, now):
        """Put a new event in the right lane. Returns 'priority', 'merged', 'creator', 'chat' or 'joined'
        (a chat message that joined the same viewer's waiting turn)."""
        if event.kind == CREATOR:
            event.priority = False
            self.creator.append(event)
            self._trim(now)
            return "creator"
        if self.is_priority_kind(event.kind):
            event.priority = True
            if event.kind == GIFT_SUB:
                if self._merge_gift(event, now):
                    return "merged"
                event.data["last_gift"] = now
            self.priority.append(event)
            return "priority"
        event.priority = False
        if self._join(event, now):
            return "joined"
        self.chat.append(event)
        self._trim(now)
        return "chat"

    def next(self, now, allow_chat=True, chat_first=False, allow_creator=True):
        """Take the next event to answer, or None. Priority first, in order, then you, then chat."""
        self._trim(now)
        if chat_first and allow_chat and self.chat:
            return self._take_chat(now)
        for event in self.priority:
            if self._ready(event, now):
                self.priority.remove(event)
                return event
        if self.priority:
            return None             # a gift burst is still settling: wait for it rather than start on chat
        if allow_creator and self.creator:
            return self.creator.popleft()
        if allow_chat and self.chat:
            return self._take_chat(now)
        return None

    def _take_chat(self, now):
        """Whoever was answered longest ago (or never) goes first; among them, the newest (or oldest) message."""
        newest = self.settings.get("show.chat_pick", "newest") != "oldest"
        never = float("-inf")

        def rank(pair):
            place, event = pair
            return (self.answered.get(self._who(event), never), -place if newest else place)
        _, event = min(enumerate(self.chat), key=rank)
        self.chat.remove(event)
        self.answered[self._who(event)] = now
        if len(self.answered) > ANSWERED_KEEP:
            for who in sorted(self.answered, key=self.answered.get)[:len(self.answered) - ANSWERED_KEEP]:
                del self.answered[who]
        return event

    def has_priority(self):
        return bool(self.priority)

    def clear_chat(self):
        self.chat.clear()
        self.creator.clear()
        self.answered.clear()

    def snapshot(self, now, limit=30):
        """What the window shows under "Up next"."""
        self._trim(now)
        return {
            "priority": [{"id": e.id, "kind": e.kind, "summary": e.summary()}
                         for e in list(self.priority)[:limit]],
            "priority_count": len(self.priority),
            "chat_waiting": len(self.chat),
            "creator_waiting": len(self.creator),
            "skipped": self.skipped,
        }
