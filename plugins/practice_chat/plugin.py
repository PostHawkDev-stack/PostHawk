"""Practice chat: an example of a "chat" plugin (and a handy rehearsal tool).

A real chat plugin would connect to a streaming site through the funnel and
call self.post(...) for every message it receives. This one just makes
messages up on a timer, which is why it needs no internet at all.

The whole job of a chat plugin is: turn whatever the outside world sends into
calls to self.post(kind, user=..., text=..., amount=..., count=...).
"""
import random

from posthawk.plugins import ChatSource

NAMES = ["Ana", "Bo", "Cy", "Dee", "Eli", "Fox", "Gia", "Hal", "Ivy", "Jax"]
LINES = [
    "hello from the practice chat",
    "what are we doing today?",
    "first time here, hi!",
    "can you say hi to me?",
    "this is a test message",
    "what is your favorite color?",
    "how long have you been streaming?",
    "that was funny",
    "tell us a fun fact",
    "good evening everyone",
]
SPECIALS = ["donation", "sub", "gift_sub", "raid"]


class Plugin(ChatSource):
    platform = "practice"

    def start(self):
        # self.settings holds the values from this plugin's Settings form.
        self.tick_seconds = float(self.settings.get("seconds_between", 5))
        self.special_every = int(self.settings.get("special_every", 5))
        self.sent = 0
        self.status("pretend viewers are chatting")

    def tick(self):
        # Called every tick_seconds while the plugin is on.
        self.sent += 1
        name = random.choice(NAMES)
        if self.sent % self.special_every:
            self.post("chat", user=name, text=random.choice(LINES))
            return
        kind = SPECIALS[(self.sent // self.special_every) % len(SPECIALS)]
        if kind == "donation":
            self.post("donation", user=name, text=random.choice(LINES),
                      amount=random.choice([2, 5, 10, 20]), currency="USD")
        elif kind == "sub":
            self.post("sub", user=name, count=random.choice([1, 1, 3, 12]))
        elif kind == "gift_sub":
            for _ in range(5):                  # many sites send one event per gifted sub;
                self.post("gift_sub", user=name)    # PostHawk adds them up into "gifted 5 subs"
        else:
            self.post("raid", user=name, count=random.randint(8, 80))
