"""Placeholder brain: an example of a "brain" plugin. It is NOT an AI.

A real brain plugin would load a language model in start(), build a prompt in
reply() from context["rules"], context["persona"] and context["event_text"],
and yield the model's words as they are produced.

This one shows the same shape with fixed lines:
- reply() YIELDS its answer piece by piece (PostHawk cuts it into sentences);
- it checks context["cancelled"]() so a donation can cut a chat reply short;
- it keeps it brief when context["keep_short"] says others are waiting.
"""
from posthawk.events import money
from posthawk.plugins import Brain

CHAT_REPLIES = [
    ["Hey {user}, thanks for chatting!", "I am only the placeholder brain, so I cannot really answer yet.",
     "Plug in a real model and I will have a lot more to say."],
    ["Good to see you, {user}.", "This reply is a fixed line used for testing the wiring.",
     "Everything you see here will be written by a real model later."],
    ["Hi {user}!", "You said something, and the show picked it up, which is exactly what we are testing."],
]


class Plugin(Brain):
    def start(self):
        self.pause = float(self.settings.get("seconds_per_sentence", 0.4))
        self.turns = 0
        self.status("fixed test lines, no AI")

    def reply(self, event, context):
        self.turns += 1
        user = event.user or "friend"
        if event.kind == "donation":
            lines = [f"Thank you so much, {user}!", f"That {money(event.amount, event.currency)} means a lot."]
        elif event.kind == "sub":
            lines = [f"Welcome aboard, {user}!", "Thank you for subscribing."]
        elif event.kind == "gift_sub":
            lines = [f"{user}, that is {event.count} gifted subs!", "You are a legend, thank you."]
        elif event.kind == "raid":
            lines = [f"Welcome, raiders!", f"Thank you {user} for bringing {event.count} friends."]
        elif context.get("monologue"):          # nobody asked: talking about today's topic on its own
            topic = " ".join(str(context.get("topic", "")).split())[:120]
            lines = ["It is quiet, so let me talk about today's topic for a moment.",
                     f"Today is all about this: {topic}" if topic else "Today's topic is still a secret.",
                     "Tell me what you think in chat!"]
        else:
            lines = [line.format(user=user) for line in CHAT_REPLIES[self.turns % len(CHAT_REPLIES)]]
        if context["keep_short"]:               # someone important is waiting: one sentence only
            lines = lines[:1]
        for line in lines:
            if not self.wait(self.pause) or context["cancelled"]():
                return                          # switched off, skipped, or cut short by a priority message
            yield line + " "
