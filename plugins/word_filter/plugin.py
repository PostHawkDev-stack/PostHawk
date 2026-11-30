"""Word filter: an example of a "filter" plugin.

A filter sees two things and must be quick about both:
    incoming(text, event)  a viewer's text, before anyone reads it
    outgoing(text)         a sentence the show is about to say
Return the text to let it through (you may change it), or None to hold it back.

Note what happens to a held-back DONATION: PostHawk still thanks the donor,
it just does not read their text.
"""
import re

from posthawk.plugins import Filter

LINK = re.compile(r"(?i)\b(?:https?://|www\.)\S+|\b[a-z0-9-]+\.(?:com|net|org|gg|tv|io|co|me|ly|xyz)\b\S*")


class Plugin(Filter):
    def start(self):
        words = [w.strip().lower() for w in str(self.settings.get("blocked_words", "")).split(",")]
        words = [re.escape(w) for w in words if w]
        # \b = "whole word": blocking "ass" must not block "class".
        self.blocked = re.compile(r"(?i)\b(?:" + "|".join(words) + r")\b") if words else None
        self.remove_links = bool(self.settings.get("remove_links", True))
        self.status(f"{len(words)} blocked word{'s' if len(words) != 1 else ''}")

    def _check(self, text):
        if self.blocked is not None and self.blocked.search(text):
            return None
        if self.remove_links:
            text = LINK.sub("(link removed)", text)
        return text

    def incoming(self, text, event):
        return self._check(text)

    def outgoing(self, text):
        return self._check(text)
