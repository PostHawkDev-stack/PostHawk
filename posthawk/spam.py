"""Promotion spam in chat: "find me on Discord", "I can get you more viewers", "best viewers with <site> .com".

Promoters and bots post these on small streams. PostHawk leaves them out before the AI or the chat on stream
sees them (Settings page, "Leave out promotion spam", on at first), and someone who sends two is left out for
the rest of the show. Only regular chat is checked: donations, subs, gifted subs, raids, follows, cheers and
you on the mic never are.

The check counts points:
- an invitation to talk somewhere else ("find me on Discord", "my telegram is ...", "let's talk on Discord"): 2;
- each kind of growth offer: 1 (promotion, more or new viewers, a number of followers, money per stream,
  "boost your channel", "best viewers", "your content caught my attention", "help you reach ...", "share your
  stream in a Kick community", "earn per stream");
- a web address, even with spaces ("examplebots .com", "examplebots com", "... (remove the space)"): 1;
- a bot's way to stop its messages ("type !noads", "to stop receiving messages"): 2.
Two points or more is promotion spam. One growth word on its own ("how do I get more viewers?") is not.

Standard library only.
"""
import re

APPS = (r"(?:discord|telegram|whats\s?app|instagram|insta|snapchat|snap|skype|signal|kik|wechat|e-?mail|gmail)")

INVITES = [
    re.compile(r"\b(?:find|add|meet|dm|pm|message|msg|text|contact|reach|hit|ping|call)\s+(?:me|us)\b"
               r"[^.!?\n]{0,20}?\b" + APPS + r"\b", re.I),
    re.compile(r"\b(?:talk|chat|connect|speak)\b[^.!?\n]{0,12}?\b(?:on|in|over|via|through)\s+" + APPS + r"\b",
               re.I),
    re.compile(r"\b(?:my|our)\s+" + APPS + r"\s*(?:is\b|name\b|id\b|tag\b|handle\b|user(?:name)?\b|[:=@])", re.I),
    re.compile(r"\b" + APPS + r"\s*(?:[:=@]|id\b|tag\b|handle\b|user(?:name)?\b)\s*\S", re.I),
]

OFFERS = {
    "promotion": re.compile(r"\bpromot(?:e|es|ed|ing|ion|ions|er)\b|\bstrateg(?:y|ies)\b", re.I),
    "more viewers": re.compile(r"\b(?:more|new|real|active|organic|free)\s+(?:viewers|followers|subs|subscribers|"
                               r"views|audience|fans)\b", re.I),
    "a number of followers": re.compile(r"\b\d[\d,.]*\s*k?\s*\+?\s*(?:viewers|followers|subs|subscribers|views)\b",
                                        re.I),
    "money": re.compile(r"\b(?:earn|make|making)\s+(?:up\s+to\s+)?\$|\$\s?\d[\d,.]*\s*(?:per|a|each|every|/)\s*"
                        r"(?:stream|day|week|month|hour)\b|\bearn(?:s|ing)?\s+(?:money\s+|cash\s+)?(?:per|each|every)\s+"
                        r"(?:stream|day|week|month|hour|view|viewer)\b|\bearn(?:s|ing)?\s+(?:real\s+)?(?:money|cash)\b", re.I),
    "growing your stream": re.compile(r"\b(?:boost|grow|blow\s+up|expand|push|share|feature)\s+(?:your|ur|the)\s+"
                                      r"(?:stream|channel|account|content|page|audience)\b", re.I),
    "selling viewers": re.compile(r"\b(?:best|cheap|buy|real)\s+(?:viewers|followers|views)\b|\bview\s?bot", re.I),
    "flattery": re.compile(r"\b(?:your|ur)\s+(?:\w+\s+){0,2}(?:content|stream|channel)\s+(?:caught|got|grabbed)\s+"
                           r"my\s+(?:attention|eye)\b", re.I),
    "a community to share it in": re.compile(r"\b(?:share|post|add|put|feature|promote)\s+(?:your|ur)\s+(?:stream|channel|"
                                             r"content|streams)\s+(?:in|into|to|on|with|across)\s+(?:\w+\s+){0,3}?"
                                             r"(?:community|communities|group|groups|servers?|network)\b", re.I),
    "help offer": re.compile(r"\bhelp\s+(?:you|u)\s+(?:to\s+)?(?:reach|grow|get|gain|hit|build)\b", re.I),
    "making your stream better": re.compile(r"\b(?:make|get|take|turn)\s+(?:your|ur)\s+(?:stream|channel|chat|content)\s+"
                                            r"(?:\w+\s+)?(?:fire|lit|better|bigger|popular|famous|viral|"
                                            r"to\s+the\s+next\s+level|active|alive)\b", re.I),
    "a stream service": re.compile(r"\b(?:our|my)\s+(?:\w+\s+){0,2}(?:service|services|bot|bots|agency)\b|"
                                   r"\b(?:stays?|online|active)\s+(?:online\s+)?24\s?/\s?7\b", re.I),
}

OPT_OUT = re.compile(r"\b(?:to\s+stop\s+(?:receiving|getting)\s+(?:these\s+)?messages|"
                     r"(?:type|reply|send|write)\s+\W{0,2}!?\s?(?:no\s?ads|stop|unsubscribe)\b)|![a-z]*noads\b",
                     re.I)

ADDRESS = re.compile(r"\bremove\s+(?:the\s+|all\s+)?spaces?\b|\b[a-z0-9-]{3,}\s?(?:\.|\bdot\b)\s?(?:com|net|org|io|gg|tv|xyz|live|co|me|ru|shop|store|"
                     r"site|online|pro)\b|\b[a-z0-9-]{3,}\s+com\b(?!\s*(?:on|in|back|here|to)\b)", re.I)

STRIKES = 2                  # promotion messages after which someone is left out for the rest of the show


def promotion(text):
    """Why this chat message looks like promotion spam (a list of plain-words reasons), or [] when it does not."""
    text = str(text or "")
    reasons, points = [], 0
    if any(p.search(text) for p in INVITES):
        reasons.append("an invitation to talk on another app")
        points += 2
    for name, pattern in OFFERS.items():
        if pattern.search(text):
            reasons.append(name)
            points += 1
    if ADDRESS.search(text):
        reasons.append("a web address")
        points += 1
    if OPT_OUT.search(text):
        reasons.append("a bot's way to stop its messages")
        points += 2
    return reasons if points >= 2 else []


class SpamGuard:
    """Remembers who sent promotion spam during this show."""

    def __init__(self, strikes=STRIKES):
        self.strikes = strikes
        self.count = {}             # (platform, name) -> promotion messages so far
        self.left_out = set()       # (platform, name) left out for the rest of the show

    @staticmethod
    def who(event):
        return (str(event.platform or ""), str(event.user or "").strip().lower())

    def check(self, event):
        """(verdict, reasons). verdict: "" (fine), "spam" (this message), "muted" (someone already left out),
        or "now muted" (this message was their last chance)."""
        key = self.who(event)
        if key in self.left_out:
            return "muted", []
        reasons = promotion(event.text)
        if not reasons:
            return "", []
        self.count[key] = self.count.get(key, 0) + 1
        if key[1] and self.count[key] >= self.strikes:
            self.left_out.add(key)
            return "now muted", reasons
        return "spam", reasons

    def clear(self):
        self.count.clear()
        self.left_out.clear()
