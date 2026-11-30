"""The character card: who the AI is on stream, and what today's stream is about.

    data/character.json   the character, filled in on the Character page
    data/today.txt        today's topic, written on the Show page (the AI talks about it when chat is quiet)

The card has PostHawk's own simple boxes (FIELDS below). It can also be filled from a character card made
elsewhere, in the formats SillyTavern and similar apps share:
- a .json file: Character Card V1 (the fields at the top), V2 (spec "chara_card_v2") or V3 ("chara_card_v3"),
  with V2 and V3 keeping the fields inside "data";
- a .png picture with the card hidden inside it: a tEXt chunk named "ccv3" (read first) or "chara", holding
  base64-encoded UTF-8 JSON.
(Checked 2026-11-14 against SillyTavern's own card reader and card checker.)

Only the parts that describe the character are taken: name, description, personality and example messages.
A card's own system prompt, scenario, greetings and lorebook are left out: PostHawk's rules always come first,
and a stream is not a role-play scene. An imported card only fills the boxes; nothing is used until Save.

Everything here is the streamer's own text, so it goes into the brain's instructions (after PostHawk's rules).
Standard library only.
"""
import base64
import json
import re
from pathlib import Path

# (key, label on the Character page, longest allowed). About 5,000 letters in all, roughly 1,250 tokens:
# the AI's memory (4,096 tokens) must still hold the rules, the conversation and the reply.
FIELDS = [
    ("name", "Name", 60),
    ("who", "Who they are", 2000),
    ("talk", "How they talk", 600),
    ("likes", "Likes and interests", 500),
    ("never", "Never says or does", 500),
    ("examples", "Example lines", 1200),
]
LIMITS = {key: most for key, _, most in FIELDS}
TOPIC_MOST = 1500
CARD_FILE_MOST = 30 * 1024 * 1024           # no character card picture is bigger than this

STARTER = {
    "name": "",
    "who": "The host of a live \"just chatting\" stream: friendly, curious and easy to talk to.",
    "talk": "Warm, natural spoken sentences. Short answers, a little playful.",
    "likes": "",
    "never": "",
    "examples": "",
}

OLD_PLACEHOLDER = ("You are the host of a live \"just chatting\" stream. Be friendly, natural and brief.\n"
                   "Answer in one to three short spoken sentences. Never read out links or personal details.")


class CardError(ValueError):
    """A character card file could not be read. The message says why, in plain words."""


# ---- the card ---------------------------------------------------------------------------------
def clean(card):
    """Only the known boxes, as text, each cut to its longest allowed length.
    Returns (card, notes): notes say which boxes were cut short."""
    out, notes = {}, []
    card = card if isinstance(card, dict) else {}
    for key, name, most in FIELDS:
        value = card.get(key, "")
        value = "" if value is None else str(value)
        value = value.replace("\r\n", "\n").replace("\r", "\n").strip()
        if key == "name":
            value = " ".join(value.split())
        if len(value) > most:
            value = value[:most].rstrip()
            notes.append(f"\"{name}\" was cut to {most:,} letters, so it fits in the AI's memory.")
        out[key] = value
    return out, notes


def load(data_folder):
    """The saved character. On the first run, data/character.json is made from the old persona notes
    (data/persona.txt, which is then left alone), or from a friendly starter when those were never changed."""
    data_folder = Path(data_folder)
    path = data_folder / "character.json"
    if path.is_file():
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                return clean(saved)[0]
        except (OSError, ValueError):
            pass
        return clean(STARTER)[0]            # a damaged file is kept as it is (it may be fixed by hand)
    card = dict(STARTER)
    old = _old_persona(data_folder / "persona.txt")
    if old and old != OLD_PLACEHOLDER:
        card = dict(STARTER, who=old)
    card = clean(card)[0]
    try:
        save(data_folder, card)
    except OSError:
        pass
    return card


def _old_persona(path):
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    return "\n".join(l for l in lines if not l.lstrip().startswith("#")).strip()


def save(data_folder, card):
    """Keep the character in data/character.json. Returns the notes from clean()."""
    card, notes = clean(card)
    path = Path(data_folder) / "character.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(card, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temp.replace(path)
    return notes


def to_text(card):
    """The character as the brain sees it, inside its instructions."""
    card = clean(card)[0]
    lines = []
    if card["name"]:
        lines.append(f"Your name is {card['name']}.")
    for key, heading in (("who", "Who you are"), ("talk", "How you talk"), ("likes", "Your likes and interests"),
                         ("never", "You never say or do"), ("examples", "Example lines, to show how you sound "
                                                                         "(never repeat them word for word)")):
        if card[key]:
            lines.append(f"{heading}:\n{card[key]}")
    return "\n\n".join(lines)


# ---- today's topic ------------------------------------------------------------------------------
def load_topic(data_folder):
    try:
        text = (Path(data_folder) / "today.txt").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return text.replace("\r\n", "\n").strip()[:TOPIC_MOST]


def save_topic(data_folder, text):
    text = str(text or "").replace("\r\n", "\n").strip()[:TOPIC_MOST]
    path = Path(data_folder) / "today.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text + ("\n" if text else ""), encoding="utf-8")
    return text


# ---- character cards made elsewhere ------------------------------------------------------------------
def read_card_file(path):
    """Read a character card (.png or .json). Returns (card, notes) for the Character page to show.
    Raises CardError with a plain reason when it is not a card PostHawk can read."""
    path = Path(path)
    try:
        if path.stat().st_size > CARD_FILE_MOST:
            raise CardError("That file is too big to be a character card.")
        raw = path.read_bytes()
    except OSError as e:
        raise CardError(f"That file could not be opened ({type(e).__name__}).")
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        text = _card_in_png(raw)
    else:
        text = raw.decode("utf-8-sig", errors="replace")
    try:
        found = json.loads(text)
    except ValueError:
        raise CardError("No character card was found in that file. Use a .png or .json character card.")
    card, notes = from_card(found)
    notes.insert(0, f"Filled from \"{path.name}\". Check the boxes, then press Save.")
    return card, notes


def _card_in_png(raw):
    """The JSON hidden in a PNG's "ccv3" or "chara" text chunk (base64 of UTF-8)."""
    chunks = {}
    at = 8
    while at + 12 <= len(raw):
        size = int.from_bytes(raw[at:at + 4], "big")
        kind = raw[at + 4:at + 8]
        body = raw[at + 8:at + 8 + size]
        if len(body) < size:
            break
        if kind == b"tEXt" and b"\0" in body:
            keyword, _, value = body.partition(b"\0")
            chunks.setdefault(keyword.decode("latin-1").lower(), value)
        if kind == b"IEND":
            break
        at += 12 + size
    for keyword in ("ccv3", "chara"):
        if keyword in chunks:
            try:
                return base64.b64decode(chunks[keyword], validate=False).decode("utf-8")
            except (ValueError, UnicodeDecodeError):
                raise CardError("The character card inside that picture is damaged.")
    raise CardError("That picture has no character card inside it.")


MACROS = re.compile(r"\{\{\s*(char|user)\s*\}\}|<(BOT|USER)>", re.IGNORECASE)
IMPORTED = ("name", "who", "examples")      # the boxes an imported card fills; the others are left as they were


def from_card(found):
    """A character card's JSON (V1, V2 or V3) -> (PostHawk card, notes)."""
    if not isinstance(found, dict):
        raise CardError("No character card was found in that file.")
    spec = str(found.get("spec", ""))
    if spec in ("chara_card_v2", "chara_card_v3") and isinstance(found.get("data"), dict):
        data, version = found["data"], "V3" if spec.endswith("v3") else "V2"
    elif "name" in found and ("description" in found or "personality" in found):
        data, version = found, "V1"
    else:
        raise CardError("That file is not a character card PostHawk knows (V1, V2 or V3).")

    def text(key):
        value = data.get(key, "")
        return value.strip() if isinstance(value, str) else ""

    name = " ".join(text("name").split())

    def fill(value):
        """{{char}} becomes the name; {{user}}, the person the character talks to, becomes "chat"."""
        return MACROS.sub(lambda m: (name or "the host") if (m.group(1) or m.group(2) or "").lower()
                          in ("char", "bot") else "chat", value)

    who = fill(text("description"))
    personality = fill(text("personality"))
    if personality and personality not in who:
        who = (who + "\n\nPersonality: " + personality).strip()
    examples = fill(text("mes_example"))
    examples = re.sub(r"(?im)^\s*<START>\s*$", "", examples)
    examples = re.sub(r"\n{3,}", "\n\n", examples).strip()
    card, notes = clean({"name": name, "who": who, "examples": examples})
    card = {key: card[key] for key in IMPORTED}
    creator = text("creator")
    notes.insert(0, f"Character Card {version}" + (f", by {creator}." if creator else "."))
    left_out = [label for key, label in (("scenario", "scenario"), ("first_mes", "first message"),
                                          ("alternate_greetings", "other greetings"),
                                          ("system_prompt", "own system prompt"),
                                          ("post_history_instructions", "after-chat instructions"),
                                          ("character_book", "lorebook")) if data.get(key)]
    if left_out:
        notes.append("Left out: the card's " + ", ".join(left_out) + ". PostHawk's own rules always come first, "
                     "and a live stream is not a role-play scene.")
    notes.append("\"How they talk\", \"Likes and interests\" and \"Never says or does\" were left as they were.")
    return card, notes
