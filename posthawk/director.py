"""The director: decides who gets answered next and paces the show.

One "turn" = one audience message being answered:
    1. take the next message (priority lane first, always in order; then what the streamer said on
       the mic, through a hearing plugin; then regular chat)
    2. optionally read it out ("Sam donated $5.00: hello")
    3. ask the brain plugin for a reply, which arrives sentence by sentence
    4. hand the sentences to the voice plugin one at a time
       (no voice plugin? then they are shown as captions at reading speed)
    5. when everything is said, the turn ends and the next message is taken

Feeding the voice ONE sentence at a time is what lets a donation cut in
cleanly: the current sentence finishes, the rest of that chat reply is dropped,
and the donation is read next.

When nobody is waiting and chat has been quiet for a while (or the streamer
presses "Talk about it now"), the director starts a "monologue" turn: the AI
talks about today's topic on its own for a few sentences, or, when a vision
plugin saw something new on screen, reacts to that (taking turns with the
topic when there is one). Viewers always come first: any message that arrives
cuts a monologue after the sentence being said.

Keeping its own talk fresh over a long show:
  - the brain's memory keeps the last exchanges with viewers (and you) apart from its own talk, of which
    only the last few are kept, so hours of talking on its own cannot push chat out of its memory;
  - when someone talked to it recently, its next own talk starts from what they said;
  - each own talk is told how its earlier ones today began, to choose something else;
  - every sentence it has said is remembered (posthawk/repeats.py). If its own talk is about to say
    something again, the sentence is held back: as the first sentence, the talk is asked for once more
    with a note; later on, the talk ends there.

Promotion spam in chat ("find me on Discord", "I can get you more viewers") is left out before anyone sees
it (posthawk/spam.py; Settings page, on at first).

The director is a plain state machine: it only reacts to messages handed to
`handle()` and to the clock in `tick()`. That makes it easy to test without
threads, plugins or a window (see tests/test_director.py).
"""
import collections
import dataclasses
import time

from . import context, repeats, spam
from .events import CHAT, CREATOR, KIND_LABELS, MONOLOGUE, clean_line, monologue_event
from .lanes import Inbox
from .textutil import actions_in, is_cue, is_lead_in, reading_seconds, unlabelled, without_actions, without_call_out

OFF, STARTING, LIVE, PAUSED = "off", "starting", "live", "paused"
VISION_KEEP = 600                            # screen notes older than this (seconds) are not shown to the brain
MEMORY_PLUGINS = 4                           # plugins that may give the brain memory notes at once
SCREEN_FRESH = 90                            # a screen note newer than this can still be reacted to
HISTORY_KEEP = 200                           # exchanges remembered (the brain is shown some of them)
OWN_KEEP = 3                                 # of its own talks, only this many recent ones are in its memory
COVERED_KEEP = 12                            # how its last own talks began, listed as "already said today"
COVERED_CHARS = 100
PICK_UP_WITHIN = 900                         # what someone said this recently (seconds) can be picked up again
WORN_LOOK = 8                                # its last own talks looked at for a subject it keeps coming back to
WORN_IN = 4                                  # a word in at least this many of them is "worn": it is asked to move on
OPENINGS_KEEP = 16                           # how its last own talks began (and the starts held back as repeats)
OPENING_WORN = 2                             # an opening seen this often among them: it is asked not to begin so
FAMILY_WORN = 3                              # this many starting with the same two words: those two words, too
BACK_OFF_MOST = 8                            # after own talks that all came to nothing, it waits up to this many
BACK_OFF_LONGEST = 180                       # times its quiet time before the next one, but never over this (s)

STATE_WORDS = {
    OFF: "The show is off.",
    STARTING: "Getting ready: plugins are loading.",
    LIVE: "The show is live.",
    PAUSED: "The show is paused. Messages are still collected.",
}


class Turn:
    def __init__(self, turn_id, event, now):
        self.id = turn_id
        self.event = event
        self.started = now
        self.pending = collections.deque()   # (text, earliest time it may be said, "announce" or "brain")
        self.said = []                       # (text, origin) already said
        self.seq = 0
        self.speaking = None                 # (seq, text, origin, deadline, waiting_for_voice_plugin)
        self.brain = "none"                  # none | waiting | done
        self.brain_deadline = 0.0
        self.cut = False
        self.why = ""                        # why it was cut: swapped | repeat | someone | skipped | stopped
        self.lead = []                       # its own talk: lead-in sentences waiting for the sentence they lead to
        self.in_action = False               # the brain's last sentence ended inside a *stage direction*
        self.acts_waiting = []               # stage directions taken out, waiting for the next sentence to be said
        self.acts = {}                       # the number a sentence will be said under -> its stage directions


def announce(event):
    """The sentence that reads a message out, e.g. 'Sam donated $5.00: hello.'"""
    if event.kind == CHAT:
        line = f"{event.user or 'Someone'} says: {event.text}" if event.text else ""
    else:
        line = event.summary()
    if line and line[-1] not in ".!?":
        line += "."
    return line


class Director:
    def __init__(self, bus, settings, stage, log, persona=lambda: "", topic=lambda: "", clock=time.time,
                 name=lambda: ""):
        """stage = the plugin manager (or a stand-in in tests). It must offer:
        active(slot), settled(), filters(), cancel(slot, turn_id).
        persona() and topic() give the character and today's topic, as they are right now; name() the AI's
        name (a reply that starts "Name: ..." has that label taken away before it is said)."""
        self.bus = bus
        self.settings = settings
        self.stage = stage
        self.log = log
        self.persona = persona
        self.topic = topic
        self.name = name
        self.clock = clock
        self.quiet_since = clock()           # when the show last went quiet (a turn ended, a message came in)
        self.talk_now = False                # "Talk about it now" was pressed
        self.monologues = 0                  # monologue turns so far (picks a different way into the topic)
        self.state = OFF
        self.inbox = Inbox(settings)
        self.turn = None
        self.history = collections.deque(maxlen=HISTORY_KEEP)
        self.said = repeats.SaidBefore()     # every sentence the AI said since PostHawk was opened
        self.covered = collections.deque(maxlen=COVERED_KEEP)   # how its own talks this show began
        self.spam = spam.SpamGuard()
        self._retry = None                   # {"about", "avoid"}: an own talk to ask for once more
        self._picked = None                  # the exchange its own talk last went back to
        self._part = 0                       # which part of today's topic the next own talk takes
        self.openings = collections.deque(maxlen=OPENINGS_KEEP)  # how its recent own talks began (see _openings)
        self._shape = 0                      # which kind of thing a second try asks for next (context.RETRY_SHAPES)
        self._dry = 0                        # own talks in a row that came to nothing (all held back as repeats)
        self.vision = collections.deque(maxlen=4)  # (when, note) from vision plugins
        self.memory = {}                     # plugin id -> its memory notes for the brain (Plugin.brain_note)
        self.screen_done = 0.0               # when the newest screen note it already reacted to arrived
        self.last_own = ""                   # what its last own turn was about: "topic" or "screen"
        self._turn_ids = 0
        self._streak = 0                     # priority turns in a row (for the optional fairness rule)
        self._halted = 0                     # number of the latest End / STOP EVERYTHING press (see _control)

    # ---- the two ways in -----------------------------------------------------
    def handle(self, topic, data):
        now = self.clock()
        if topic == "audience.in":
            self._intake(data, now)
        elif topic == "brain.sentence":
            self._brain_sentence(data, now)
        elif topic == "brain.end":
            self._brain_end(data, now)
        elif topic == "voice.said":
            self._voice_said(data)
        elif topic == "vision.note":
            text = clean_line((data or {}).get("text", ""), 300)
            if text:
                self.vision.append((now, text))
        elif topic == "brain.note":
            who = str((data or {}).get("plugin", ""))
            text = context.clean_notes((data or {}).get("text", ""))
            self.memory.pop(who, None)
            if who and text and len(self.memory) < MEMORY_PLUGINS:
                self.memory[who] = text
        elif topic == "control":
            data = data or {}
            self._control(data.get("action"), now, int(data.get("gen", 0) or 0))
        self._advance(now)

    def tick(self):
        self._advance(self.clock())

    # ---- small helpers -------------------------------------------------------
    def _num(self, name, default, low, high):
        return self.settings.number("show." + name, default, low, high)

    def _set_state(self, state):
        if state != self.state:
            self.state = state
            if state == LIVE:
                self.quiet_since = self.clock()
            self.bus.publish("show", {"state": state, "words": STATE_WORDS[state]})
            self.log.write(STATE_WORDS[state], "good" if state == LIVE else "info")

    def _lanes(self, now):
        snap = self.inbox.snapshot(now)
        snap["answering"] = self.turn.event.summary() if self.turn else ""
        self.bus.publish("lanes", snap)

    def _filtered(self, text, event=None):
        """Run the safety filters. Returns (text or None, name of the filter that blocked it).
        If a filter breaks, the text is held back: failing closed is the safe choice on a live stream."""
        limit = int(self._num("max_message_chars", 300, 20, 4000)) if event is not None else 2000
        for f in self.stage.filters():
            name = getattr(f, "name", "a filter")
            try:
                result = f.incoming(text, event) if event is not None else f.outgoing(text)
            except Exception as e:
                self.log.write(f"The filter '{name}' had a problem ({type(e).__name__}: {e}). "
                               f"The text was held back to be safe.", "warn")
                return None, name
            if result is None or result is False:
                return None, name
            if result is not True:
                text = clean_line(result, limit)
        return text, ""

    # ---- audience messages coming in -----------------------------------------
    def _intake(self, event, now):
        text, blocked_by = self._filtered(event.text, event)
        if text is None:
            if not self.inbox.is_priority_kind(event.kind):
                self.bus.publish("audience.blocked", {"summary": f"{event.user or 'Someone'}: (message held back)",
                                                      "by": blocked_by})
                return
            # A blocked donation is still a donation: thank them, just do not read the text.
            event.text = ""
            event.data["text_hidden"] = True
        else:
            event.text = text
            if event.kind == CHAT and self.settings.get("show.leave_out_spam", True):
                verdict, reasons = self.spam.check(event)
                if verdict:
                    self._left_out(event, verdict, reasons)
                    return
        self._retry = None                   # someone is here: no need to ask its own talk again
        lane = self.inbox.add(event, now)
        self.bus.publish("audience", {"event": event.as_dict(), "summary": event.summary(), "lane": lane,
                                      "text_hidden": bool(event.data.get("text_hidden")), "by": blocked_by})
        if lane == "creator":
            if self.settings.get("log_chat_text", False):
                self.log.write(f"Heard you: {event.text}")
        elif lane not in ("chat", "joined"):
            self.log.write(f"{KIND_LABELS.get(event.kind, event.kind)} received"
                           f"{' on ' + event.platform if event.platform else ''}. "
                           f"Waiting in the priority lane: {len(self.inbox.priority)}.")
        elif self.settings.get("log_chat_text", False):
            self.log.write(f"Chat: {event.summary()}")
        self.quiet_since = now
        t = self.turn
        own = t is not None and t.event.kind == MONOLOGUE
        # Who may cut in: priority before you and chat, you before chat (never before priority, and you never
        # cut your own answer short), and anyone before the AI talking on its own.
        outranks = t is not None and not t.event.priority and (
            lane in ("priority", "merged") or (lane == "creator" and t.event.kind != CREATOR))
        if t and not t.cut and (own or outranks):
            mode = self.settings.get("show.interrupt", "after_sentence")
            if lane not in ("chat", "joined") and mode == "now":
                self._cut(t, hard=True, why="someone")
            elif own or mode != "after_reply":
                self._cut(t, hard=False, why="someone")     # viewers always come before the AI talking on its own
        self._lanes(now)

    def _left_out(self, event, verdict, reasons):
        """A chat message the promotion spam check left out: shown as held back, and said in the log."""
        who = event.user or "Someone"
        where = f" ({event.platform})" if event.platform else ""
        self.bus.publish("audience.blocked", {"summary": f"{who}: (message held back)",
                                              "by": "the promotion spam check"})
        if verdict == "muted":
            return                          # said once already, when they were left out
        why = ", ".join(reasons)
        if verdict == "now muted":
            self.log.write(f"Left out a chat message from {who}{where} as promotion spam ({why}). That makes "
                           f"{self.spam.strikes}: their chat is left out for the rest of this show.", "warn")
        else:
            self.log.write(f"Left out a chat message from {who}{where} as promotion spam ({why}).")

    # ---- a turn --------------------------------------------------------------
    def _memory(self, turns):
        """What the brain is shown of the conversation: the last `turns` exchanges with viewers and you, and
        only the last few of its own talks, so a long quiet stretch cannot push chat out of its memory."""
        if turns <= 0:
            return []
        keep, chat, own = [], 0, 0
        for item in reversed(self.history):
            if item.get("own"):
                if own < min(OWN_KEEP, turns):
                    own += 1
                    keep.append(item)
            elif chat < turns:
                chat += 1
                keep.append(item)
        keep.reverse()
        return keep

    def _worn(self):
        """Words most of its last own talks came back to (not words of the topic's scene, the lines that are
        not one of its parts, and not its own name): up to 3."""
        talks = [item["reply"] for item in self.history if item.get("own") and item.get("about") != "screen"]
        talks = talks[-WORN_LOOK:]
        if len(talks) < WORN_IN:
            return []
        parts = {f"{label}: {text}" for label, text in context.topic_parts(self.topic())}
        scene = " ".join(line for line in str(self.topic() or "").splitlines()
                         if line.strip() and not any(line.strip().endswith(p.split(": ", 1)[1]) for p in parts))
        known = repeats.words(scene) | repeats.words(self.name()) | repeats.words(self.name() + "s")
        counts = collections.Counter(w for talk in talks for w in repeats.words(talk) - known)
        return [w for w, n in counts.most_common(3) if n >= WORN_IN]

    def _openings(self):
        """Ways its recent own talks kept beginning (first three words, from what it said and from starts held
        back as repeats): those seen OPENING_WORN times or more, and two-word beginnings shared by FAMILY_WORN
        of them ("as i" for "as i watch", "as i sit", "as i gaze"). Up to 6, the most used first."""
        seen = collections.Counter(self.openings)
        family = collections.Counter(" ".join(o.split()[:2]) for o in self.openings)
        out = [f for f, n in family.most_common() if n >= FAMILY_WORN]
        out += [o for o, n in seen.most_common() if n >= OPENING_WORN and " ".join(o.split()[:2]) not in out]
        return out[:6]

    def _pick_up(self, now):
        """The newest exchange with a viewer (or you) from the last PICK_UP_WITHIN seconds, if its own talk has
        not gone back to it yet; else None."""
        for item in reversed(self.history):
            if item.get("own"):
                continue
            if item.get("id") == self._picked or now - item.get("time", now) > PICK_UP_WITHIN:
                return None
            return item
        return None

    def _start_turn(self, event, now):
        self._turn_ids += 1
        t = self.turn = Turn(self._turn_ids, event, now)
        self.bus.publish("turn.start", {"turn": t.id, "event": event.as_dict(), "summary": event.summary()})
        has_brain = self.stage.active("brain")
        aloud = event.kind != CREATOR and self.settings.get(
            "show.read_priority_aloud" if event.priority else "show.read_chat_aloud", False)
        if event.kind != MONOLOGUE and (aloud or (event.priority and not has_brain)):
            self._queue(t, announce(event), now, "announce")    # a donation is never swallowed in silence
        if has_brain:
            t.brain = "waiting"
            t.brain_deadline = now + self._num("brain_wait_seconds", 45, 2, 600)
            turns = int(self._num("memory_turns", 12, 0, 50))
            waiting = {"priority": len(self.inbox.priority), "chat": len(self.inbox.chat)}
            notes = [(when, text) for when, text in self.vision if now - when <= VISION_KEEP]
            on_topic = event.kind == MONOLOGUE and (event.data or {}).get("about") != "screen"
            pick = self._pick_up(now) if on_topic and turns else None
            if pick:
                self._picked = pick.get("id")
            focus, worn = None, []
            if on_topic:
                parts = context.topic_parts(self.topic())
                if parts and not pick:
                    focus = parts[self._part % len(parts)]
                    self._part += 1
                worn = self._worn()
            ctx = context.build(event, self.persona(), self._memory(turns), notes, waiting, now,
                                topic=self.topic(), monologue_count=self.monologues,
                                covered=list(self.covered) if on_topic else [], pick_up=bool(pick),
                                avoid=str((event.data or {}).get("avoid", "")) if event.kind == MONOLOGUE else "",
                                focus=focus, worn=worn, openings=self._openings() if on_topic else [],
                                shape=str((event.data or {}).get("shape", "")) if on_topic else "",
                                cues=bool(self.settings.get("show.avatar_cues", False)),
                                memory=[self.memory[k] for k in sorted(self.memory)])
            copy = dataclasses.replace(event, data=dict(event.data))
            self.bus.publish("brain.ask", {"turn": t.id, "event": copy, "context": ctx})
        else:
            t.brain = "done"
        self._lanes(now)

    def _queue(self, t, text, now, origin):
        if not text:
            return
        text, blocked_by = self._filtered(text)
        if text is None:
            self.log.write(f"A sentence was held back by the filter '{blocked_by}'.", "warn")
            return
        if text:
            t.pending.append((text, now + self._num("output_delay_seconds", 0, 0, 30), origin))
            if origin == "brain" and t.acts_waiting:        # its stage directions go out with it (for an avatar)
                t.acts[t.seq + len(t.pending)] = t.acts_waiting[-6:]
                t.acts_waiting = []

    def _brain_sentence(self, data, now):
        t = self.turn
        if t and data.get("turn") == t.id and t.brain == "waiting" and not t.cut:
            raw = clean_line(data.get("text", ""), 2000)
            t.acts_waiting += actions_in(raw, t.in_action)  # never said or shown; handed on with the next sentence
            text, t.in_action = without_actions(raw, t.in_action)
            text = unlabelled(text, self.name())
            if not text:                                    # only a *stage direction*: nothing to say or show
                t.brain_deadline = now + self._num("brain_wait_seconds", 45, 2, 600)
                return
            own = t.event.kind == MONOLOGUE
            if own and self._at_start(t):
                text = without_call_out(text)               # not "Oh, <a viewer's name>!" talk after talk
            t.brain_deadline = now + self._num("brain_wait_seconds", 45, 2, 600)
            if own and text:
                earlier = self.said.repeat_of(text)
                if earlier:
                    self._repeat(t, text)
                    return
                if is_lead_in(text):                        # wait for what it leads to: if that is held back,
                    t.lead.append(text)                     # this goes too, instead of hanging in the air
                    return
            for held in t.lead:
                self._queue(t, held, now, "brain")
            t.lead = []
            self._queue(t, text, now, "brain")

    @staticmethod
    def _at_start(t):
        return not t.said and t.speaking is None and not t.pending and not t.lead

    def _repeat(self, t, text):
        """Its own talk was about to say again something already said: hold the sentence back. As the first
        sentence, ask once more for something new; if the new talk starts with a repeat too, only that sentence
        is left out and the talk goes on (no silence); a repeat later on ends the talk where it is."""
        first = not t.said and t.speaking is None and not t.pending
        dangling = len(t.lead)
        t.lead = []
        again = first and not (t.event.data or {}).get("avoid")
        start = clean_line(text, 60)
        if first and context.opening(text):
            self.openings.append(context.opening(text))        # a start it keeps reaching for
        if again:
            self._cut(t, hard=False, why="swapped")
            self._retry = {"about": (t.event.data or {}).get("about", "topic"), "avoid": text}
            self.log.write(f'Talking on its own: it was about to repeat something already said ("{start}"), '
                           "so it was asked for something new.")
        elif first:
            self.log.write(f'Talking on its own: its new start repeated something already said too ("{start}"), '
                           "so that sentence was left out and it carries on with the rest.")
        else:
            self._cut(t, hard=False, why="repeat")
            self.log.write(f'Talking on its own: a sentence repeating something already said ("{start}") was left '
                           "out, and that talk ended there"
                           + (", with the sentence leading into it." if dangling else "."))

    def _brain_end(self, data, now):
        t = self.turn
        if t and data.get("turn") == t.id and t.brain == "waiting":
            t.brain = "done"
            if t.lead:                                      # the talk ended on a lead-in: a trailing "..." is
                keep = [s for s in t.lead if not is_cue(s)]             # said; "You know what?" is not
                t.lead = []
                for held in keep:
                    self._queue(t, held, now, "brain")
            if data.get("error"):
                self.log.write(f"The brain plugin had a problem with this reply: {data['error']}", "warn")

    def _voice_said(self, data):
        t = self.turn
        if t and t.speaking and data.get("turn") == t.id and data.get("seq") == t.speaking[0]:
            self._sentence_done(t)

    def _sentence_done(self, t):
        t.said.append((t.speaking[1], t.speaking[2]))
        t.speaking = None

    def _say_next(self, t, now):
        text, _, origin = t.pending.popleft()
        t.seq += 1
        by_voice = self.stage.active("voice")
        if by_voice:
            deadline = now + 8 + 0.2 * len(text)         # generous: only to survive a stuck voice plugin
        else:
            deadline = now + reading_seconds(text, self._num("caption_chars_per_second", 15, 1, 1000),
                                             self._num("caption_min_seconds", 1.0, 0, 10))
        t.speaking = (t.seq, text, origin, deadline, by_voice)
        upcoming = t.pending[0][0] if t.pending else ""      # lets a slow voice get it ready meanwhile
        self.bus.publish("say", {"turn": t.id, "seq": t.seq, "text": text, "origin": origin,
                                 "kind": t.event.kind, "priority": t.event.priority, "next": upcoming,
                                 "actions": t.acts.pop(t.seq, [])})

    def _cut(self, t, hard, why="stopped"):
        """Stop this reply. Soft: let the current sentence finish. Hard: stop right now."""
        if not t.cut:
            t.why = why
        t.cut = True
        t.pending.clear()
        t.lead = []
        if t.brain == "waiting":
            t.brain = "done"
            self.stage.cancel("brain", t.id)
        if hard and t.speaking:
            if t.speaking[4]:
                self.stage.cancel("voice", t.id)
            t.speaking = None

    def _finish(self, t, now):
        self.turn = None
        reply = " ".join(text for text, origin in t.said if origin == "brain")
        spoken = " ".join(text for text, _ in t.said)
        self.bus.publish("turn.end", {"turn": t.id, "event": t.event.as_dict(), "summary": t.event.summary(),
                                      "text": spoken, "reply": reply, "cut": t.cut,
                                      "why": t.why if t.cut else ""})
        own = t.event.kind == MONOLOGUE
        if reply:
            about = (t.event.data or {}).get("about", "") if own else ""
            self.history.append({"viewer": t.event.summary(), "reply": reply, "own": own,
                                 "creator": t.event.kind == CREATOR, "about": about,
                                 "time": t.event.time, "id": t.event.id})
            spoken_by_brain = [text for text, origin in t.said if origin == "brain"]
            for sentence in spoken_by_brain:
                self.said.add(sentence)
            if own and about != "screen":
                self.covered.append(clean_line(spoken_by_brain[0], COVERED_CHARS))
                if context.opening(spoken_by_brain[0]):
                    self.openings.append(context.opening(spoken_by_brain[0]))
            self._dry = 0
        elif own and t.why != "swapped":                    # an own talk that came to nothing (not its first
            self._dry += 1                                  # try, which gets a second one)
            if self._dry >= 2:
                wait = self._quiet_seconds()
                self.log.write(f"Talking on its own: its last {self._dry} talks were all held back as repeats, so it "
                               f"waits {wait:.0f} seconds of quiet before the next one (it goes back to normal as "
                               "soon as it says something, or chat does).")
        if own:
            self.monologues += 1
        self.quiet_since = now
        self._streak = self._streak + 1 if t.event.priority else 0
        if t.event.priority:
            self.log.write(f"{KIND_LABELS.get(t.event.kind, t.event.kind)} read"
                           f"{' (cut short)' if t.cut else ''}. Still waiting: {len(self.inbox.priority)}.")
        self._lanes(now)

    def _pick(self, now):
        chat_ok = self.stage.active("brain") or bool(self.settings.get("show.read_chat_aloud", False))
        fair = int(self._num("let_chat_in_after", 0, 0, 100))
        return self.inbox.next(now, allow_chat=chat_ok, chat_first=fair > 0 and self._streak >= fair,
                               allow_creator=bool(self.stage.active("brain")))    # you are answered, never read out

    # ---- the clock -----------------------------------------------------------
    def _advance(self, now):
        if self.state == STARTING and self.stage.settled():
            self._set_state(LIVE)
        self._work(now)
        if self.turn is None and self.state == LIVE:
            event = self._pick(now)
            if event is None and self._retry and self.stage.active("brain") and not (
                    self.inbox.priority or self.inbox.chat or self.inbox.creator):
                retry, self._retry = self._retry, None
                event = monologue_event(now, retry["about"])
                event.data["avoid"] = retry["avoid"]
                event.data["shape"] = context.retry_shape(self._shape)  # another kind of thing, not just "again"
                self._shape += 1
            if event is None:
                about = self._own_turn(now)
                if about:
                    self.talk_now = False
                    self.last_own = about
                    if about == "screen":
                        self.screen_done = self.vision[-1][0]
                    event = monologue_event(now, about)
            if event:
                self._start_turn(event, now)
                self._work(now)                 # its first sentence may be ready to say right away

    def _fresh_screen(self, now):
        """A vision plugin saw something new on screen that the AI has not reacted to yet."""
        if not self.vision:
            return False
        newest = self.vision[-1][0]
        return newest > self.screen_done and now - newest <= SCREEN_FRESH

    def _own_turn(self, now):
        """Talk on its own now? "topic" (today's topic), "screen" (react to the screen) or "" (no).
        Only with a brain and with nobody waiting, and either after the "Talk about it now" button or once
        chat has been quiet long enough. The topic needs a topic written; the screen needs something new
        from a vision plugin. With both, they take turns."""
        has_topic = bool(str(self.topic() or "").strip())
        has_screen = self._fresh_screen(now)
        if not self.stage.active("brain") or not (has_topic or has_screen):
            self.talk_now = False
            return ""
        if self.inbox.priority or self.inbox.chat or self.inbox.creator:
            return ""
        quiet = now - self.quiet_since >= self._quiet_seconds()
        topic = has_topic and (self.talk_now or (bool(self.settings.get("show.monologue", True)) and quiet))
        screen = has_screen and (self.talk_now or (bool(self.settings.get("show.react_to_screen", True)) and quiet))
        if screen and (not topic or self.last_own != "screen"):
            return "screen"
        return "topic" if topic else ""

    def _quiet_seconds(self):
        """How long chat must be quiet before it talks on its own: your setting, longer (doubling each time, up to
        BACK_OFF_MOST times and BACK_OFF_LONGEST seconds) after own talks in a row that all came to nothing."""
        base = self._num("monologue_quiet_seconds", 30, 10, 600)
        if self._dry < 2:
            return base
        return max(base, min(base * min(2 ** (self._dry - 1), BACK_OFF_MOST), BACK_OFF_LONGEST))

    def _work(self, now):
        """Move the current turn along: time-outs, the next sentence, or the end of the turn."""
        t = self.turn
        if not t:
            return
        if t.speaking and now >= t.speaking[3]:
            if t.speaking[4]:
                self.log.write("The voice plugin did not report back in time; moving on.", "warn")
            self._sentence_done(t)
        if t.brain == "waiting" and now >= t.brain_deadline:
            t.brain = "done"
            self.stage.cancel("brain", t.id)
            self.log.write("The brain did not answer in time; moving on.", "warn")
        if not t.speaking:
            if t.pending:
                if t.pending[0][1] <= now:
                    self._say_next(t, now)
            elif t.brain != "waiting":
                self._finish(t, now)

    # ---- buttons ---------------------------------------------------------------
    def _control(self, action, now, gen=0):
        """Every press carries a number that goes up each time End or STOP EVERYTHING is pressed.
        A Start that was pressed BEFORE the latest stop is ignored, even if it arrives later
        (plugins can take a while to load), so a stop always wins."""
        t = self.turn
        if action == "start":
            if gen < self._halted:
                return
            if self.state == OFF:
                self._set_state(STARTING)
            elif self.state == PAUSED:
                self._set_state(LIVE)
        elif action == "pause":
            if self.state == LIVE:
                self._set_state(PAUSED)
        elif action == "resume":
            if self.state == PAUSED:
                self._set_state(LIVE)
        elif action == "skip":
            if t:
                self._cut(t, hard=True, why="skipped")
                self.log.write("Reply skipped.")
        elif action == "monologue":
            if self.state in (LIVE, PAUSED):
                self.talk_now = True        # starts as soon as nothing else is being said or waiting
        elif action in ("end", "panic"):
            self.talk_now = False
            self._halted = max(self._halted, gen)
            if t:
                self._cut(t, hard=True)
                self._finish(t, now)
            self.inbox.clear_chat()
            self.vision.clear()                 # the next show starts without old screen notes (another
            self.screen_done = 0.0              # screen, another window, another game) or old replies
            self.last_own = ""                  # built on them
            self.history.clear()
            self.covered.clear()                # (what it said stays in self.said: no repeats after a restart)
            self.spam.clear()
            self._retry = None
            self._picked = None
            self._part = 0
            self.openings.clear()
            self._dry = 0
            self._set_state(OFF)
            self._lanes(now)
