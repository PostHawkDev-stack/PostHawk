"""Draws the stream's picture: the layers of one scene, from the bottom up (used by studio_worker.py).
Runs in the AI Python, with numpy, OpenCV (cv2) and Pillow (PIL).

Every drawn layer is kept as "premultiplied" BGRA: each colour already multiplied by how see-through it
is. Drawing a layer onto the picture is then: new = layer + old * (1 - layer's alpha). VTube Studio's
Spout2 picture comes this way too (its wiki: OBS must use "Premultiplied Alpha" for accurate colours).
What does not change between pictures (a colour, a picture file, text) is drawn once and kept.

A PNGtuber layer follows a sound from the sound mixer (Talker): while the sound is quiet it shows its quiet
picture, darker; when the sound gets louder than the layer's level, it lights up and turns into its speaking
picture, blurred up and down and lifted a little halfway through, so the swap is hidden (TalkingPicture). Its
quiet and lit pictures are kept; only the pictures in between are worked out, while it changes.

A KaliburOfKuda layer shows KaliburOfKuda, its own program (the KaliburOfKuda2d folder), the way a VTube Studio
layer shows VTube Studio: its picture comes over Spout2 (as "KaliburOfKuda" unless changed), fitted into the
layer's box, standing on its bottom edge. The layer also drives her (kalibur_link.py): her mouth moves with its
sound, and for the AI's voice she thinks while the brain works, reacts to chat, donations, subs and raids, and
takes her emotes and her mood from the AI's own words (feelings.py, in plugin.py).
"""
import json
import math
import os
import time

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONT_FILES = {False: ("segoeui.ttf", "arial.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf"),
              True: ("segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf")}
FONT_DIRS = (os.path.join(os.environ.get("WINDIR", "C:\\Windows"), "Fonts"), "/usr/share/fonts/truetype/dejavu",
             "/usr/share/fonts/truetype/liberation", "/usr/share/fonts/TTF", "/Library/Fonts")
CHAT_KEEP = 60                          # chat lines kept; the chat layer shows the newest that fit
OUTLINE = (0, 0, 0, 255)                # text outline colour
TALK_HOLD = 0.25                        # PNGtuber: seconds of quiet between words that keep it lit
TALK_BACK = 2.0                         # changing back to quiet takes this many times the layer's change time
TALK_STALE = 1.0                        # a sound's level older than this (seconds) counts as quiet: the mixer stopped
MOUTH_STALE = 0.25                      # KaliburOfKuda: the voice's own mouth levels older than this are not used
RIG_FLOOR_DB, RIG_SPAN_DB = -52.0, 30.0 # KaliburOfKuda: a mixer level in dB -> how open the mouth is (0 to 1)


class Patch:
    """A drawn layer: premultiplied BGRA pixels (h x w x 4), whether it has no see-through parts, and where
    it sits inside its layer (dx, dy: only the part of VTube Studio's picture that has the avatar is kept)."""
    __slots__ = ("pixels", "opaque", "dx", "dy")

    def __init__(self, pixels, opaque=None, dx=0, dy=0):
        self.pixels = pixels
        self.opaque = bool(pixels[:, :, 3].min() == 255) if opaque is None else opaque
        self.dx, self.dy = int(dx), int(dy)


def hex_rgb(text):
    text = str(text).lstrip("#")
    return int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)


def premultiplied_bgra(rgba):
    """A Pillow RGBA picture (colours not yet multiplied) -> premultiplied BGRA."""
    rgba = np.asarray(rgba, dtype=np.uint16)
    alpha = rgba[:, :, 3:4]
    out = np.empty(rgba.shape, np.uint8)
    out[:, :, :3] = ((rgba[:, :, 2::-1] * alpha + 127) // 255).astype(np.uint8)
    out[:, :, 3] = rgba[:, :, 3]
    return out


def fade(pixels, opacity):
    """The same premultiplied picture, more see-through (opacity 0 to 1): all four channels scale."""
    if opacity >= 1:
        return pixels
    return (pixels.astype(np.float32) * float(opacity) + 0.5).astype(np.uint8)


def blend(canvas, patch, x, y):
    """Draw a patch onto the BGR picture with its layer's top left corner at x, y (parts off the picture are cut).
    OpenCV does the sums (rounded and capped at 255 the same way), many times faster than numpy."""
    x, y = x + patch.dx, y + patch.dy
    height, width = canvas.shape[:2]
    h, w = patch.pixels.shape[:2]
    x0, y0, x1, y1 = max(0, x), max(0, y), min(width, x + w), min(height, y + h)
    if x1 <= x0 or y1 <= y0:
        return
    src = patch.pixels[y0 - y:y1 - y, x0 - x:x1 - x]
    dst = canvas[y0:y1, x0:x1]
    if patch.opaque:
        dst[:] = src[:, :, :3]
        return
    src = np.ascontiguousarray(src)             # no copy when the whole patch is on the picture (the usual case)
    keep = cv2.cvtColor(cv2.bitwise_not(cv2.extractChannel(src, 3)), cv2.COLOR_GRAY2BGR)
    kept = cv2.multiply(np.ascontiguousarray(dst), keep, scale=1 / 255)
    cv2.add(kept, cv2.cvtColor(src, cv2.COLOR_BGRA2BGR), dst=kept)  # capped: a picture that is not quite
    dst[:] = kept                                                   # premultiplied cannot wrap around


_fonts = {}


def font(size, bold):
    key = (int(size), bool(bold))
    if key not in _fonts:
        found = None
        for folder in FONT_DIRS:
            for name in FONT_FILES[bool(bold)]:
                path = os.path.join(folder, name)
                if os.path.isfile(path):
                    try:
                        found = ImageFont.truetype(path, key[0])
                        break
                    except OSError:
                        continue
            if found is not None:
                break
        if found is None:
            try:
                found = ImageFont.load_default(key[0])
            except TypeError:                   # an older Pillow: one small size only
                found = ImageFont.load_default()
        _fonts[key] = found
    return _fonts[key]


def wrap(draw, text, fnt, width):
    """Text broken into lines no wider than `width` pixels (a word too long for a line is cut)."""
    lines = []
    for paragraph in str(text).split("\n"):
        line = ""
        for word in paragraph.split():
            trial = f"{line} {word}" if line else word
            if draw.textlength(trial, font=fnt) <= width:
                line = trial
                continue
            if line:
                lines.append(line)
            while draw.textlength(word, font=fnt) > width and len(word) > 1:
                cut = len(word) - 1
                while cut > 1 and draw.textlength(word[:cut], font=fnt) > width:
                    cut -= 1
                lines.append(word[:cut])
                word = word[cut:]
            line = word
        lines.append(line)
    return lines


def _canvas(w, h):
    img = Image.new("RGBA", (int(w), int(h)), (0, 0, 0, 0))
    return img, ImageDraw.Draw(img)


def text_block(text, w, h, size, color, outline, bold, align, box="#000000", box_opacity=0.0):
    """Words in a box of w x h pixels, centred up and down; a see-through backing when box_opacity > 0."""
    img, draw = _canvas(w, h)
    fnt = font(size, bold)
    pad = max(4, size // 4)
    line_h = max(1, int(size * 1.25))
    lines = wrap(draw, text, fnt, max(8, w - 2 * pad - 2 * outline))
    most = max(1, (h - 2 * pad) // line_h)
    if len(lines) > most:
        lines = lines[:most]
        lines[-1] = lines[-1].rstrip() + "..."
    widths = [draw.textlength(line, font=fnt) for line in lines]
    top = (h - len(lines) * line_h) // 2
    lefts = [pad + outline if align == "left" else w - pad - outline - lw if align == "right" else (w - lw) / 2
             for lw in widths]
    if box_opacity > 0 and any(line.strip() for line in lines):
        left = max(0, min(lefts) - pad)
        right = min(w - 1, max(lft + lw for lft, lw in zip(lefts, widths)) + pad)
        draw.rounded_rectangle([left, max(0, top - pad // 2), right, min(h - 1, top + len(lines) * line_h + pad // 2)],
                               radius=max(4, size // 3), fill=hex_rgb(box) + (round(255 * box_opacity),))
    for i, line in enumerate(lines):
        draw.text((lefts[i], top + i * line_h), line, font=fnt, fill=hex_rgb(color) + (255,),
                  stroke_width=int(outline), stroke_fill=OUTLINE)
    return Patch(premultiplied_bgra(img))


# Platform badges in the chat layer: each platform's name on its colour (as the platforms' own brand pages give
# their colours), or a picture you chose for it. PostHawk ships no logos: a logo belongs to its platform, so you
# download it yourself from the platform's brand page and choose it in the chat layer's settings.
BADGE_NAMES = {"kick": ("Kick", (83, 252, 24), (0, 0, 0)), "twitch": ("Twitch", (145, 70, 255), (255, 255, 255)),
               "youtube": ("YouTube", (255, 0, 0), (255, 255, 255))}
_badge_pictures = {}                    # (path, height) -> the picture at that height (RGBA), or None


def badge_picture(path, height):
    """A badge picture fitted to `height` pixels tall, its shape kept (kept after the first time), or None."""
    key = (str(path), int(height))
    if key not in _badge_pictures:
        try:
            with Image.open(path) as img:
                img = img.convert("RGBA")
                width = max(1, round(img.width * height / max(1, img.height)))
                _badge_pictures[key] = img.resize((min(width, height * 4), int(height)), Image.LANCZOS)
        except (OSError, ValueError, Image.DecompressionBombError):
            _badge_pictures[key] = None
        if len(_badge_pictures) > 64:
            _badge_pictures.pop(next(iter(_badge_pictures)))
    return _badge_pictures[key]


def _badge(draw, img, platform, x, y, size, line_h, mode, pictures, small_font, measure_only=False):
    """Draws a message's platform badge at x, y (the top of its first line); gives its width (0: none)."""
    if mode == "off" or platform not in BADGE_NAMES:
        return 0
    tall = max(8, int(line_h * 0.82))
    top = y + (line_h - tall) // 2
    pic = badge_picture(pictures[platform], tall) if mode == "pictures" and pictures.get(platform) else None
    if pic is not None:
        if not measure_only:
            img.alpha_composite(pic, (int(x), int(top)))
        return pic.width
    name, back, ink = BADGE_NAMES[platform]
    width = int(draw.textlength(name, font=small_font)) + max(6, size // 2)
    if not measure_only:
        draw.rounded_rectangle([x, top, x + width, top + tall], radius=max(3, tall // 4), fill=back + (255,))
        bbox = draw.textbbox((0, 0), name, font=small_font)
        draw.text((x + (width - (bbox[2] - bbox[0])) / 2 - bbox[0], top + (tall - (bbox[3] - bbox[1])) / 2 - bbox[1]),
                  name, font=small_font, fill=ink + (255,))
    return width


def chat_block(messages, w, h, size, color, highlight, outline, bold, most_lines, box="#000000", box_opacity=0.0,
               badges="names", pictures=None):
    """The newest chat messages, newest at the bottom; priority ones (donations, subs...) highlighted. Each message
    can start with its platform's badge (badges: "off", "names" or "pictures"; pictures: platform -> picture file,
    a platform without one shows its name)."""
    img, draw = _canvas(w, h)
    if not messages:
        return Patch(premultiplied_bgra(img))
    pictures = pictures or {}
    fnt = font(size, bold)
    small = font(max(8, int(size * 0.62)), True)
    pad = max(6, size // 3)
    line_h = max(1, int(size * 1.25))
    gap = max(4, size // 4)
    placed, used, bottom = [], 0, h - pad
    for message in reversed(messages):
        text, priority = message[0], message[1]
        platform = message[2] if len(message) > 2 else ""
        indent = _badge(draw, img, platform, 0, 0, size, line_h, badges, pictures, small, measure_only=True)
        indent = indent + gap if indent else 0
        lines = wrap(draw, text, fnt, max(8, w - 2 * pad - 2 * outline - indent))
        need = len(lines) * line_h
        if bottom - need < pad or used + len(lines) > most_lines:
            break
        bottom -= need
        placed.append((bottom, lines, priority, platform, indent))
        used += len(lines)
    if box_opacity > 0 and placed:
        draw.rounded_rectangle([0, max(0, bottom - pad), w - 1, h - 1], radius=max(6, size // 2),
                               fill=hex_rgb(box) + (round(255 * box_opacity),))
    for top, lines, priority, platform, indent in placed:
        fill = hex_rgb(highlight if priority else color) + (255,)
        if indent:
            _badge(draw, img, platform, pad, top, size, line_h, badges, pictures, small)
        for i, line in enumerate(lines):
            draw.text((pad + outline + indent, top + i * line_h), line, font=fnt, fill=fill,
                      stroke_width=int(outline), stroke_fill=OUTLINE)
    return Patch(premultiplied_bgra(img))


def solid(color, w, h):
    pixels = np.empty((int(h), int(w), 4), np.uint8)
    r, g, b = hex_rgb(color)
    pixels[:, :] = (b, g, r, 255)
    return Patch(pixels, opaque=True)


def picture(path, w, h):
    """A picture file fitted to w x h, or None if it cannot be read."""
    try:
        with Image.open(path) as img:
            img = img.convert("RGBA").resize((int(w), int(h)), Image.LANCZOS)
    except (OSError, ValueError, Image.DecompressionBombError):
        return None
    return Patch(premultiplied_bgra(img))


def fitted(path, w, h):
    """A picture file as big as fits in w x h, keeping its shape and standing at the bottom middle (premultiplied
    BGRA, h x w), or None if it cannot be read."""
    w, h = int(w), int(h)
    try:
        with Image.open(path) as img:
            img = img.convert("RGBA")
            scale = min(w / img.width, h / img.height)
            size = (max(1, min(w, round(img.width * scale))), max(1, min(h, round(img.height * scale))))
            img = img.resize(size, Image.LANCZOS)
    except (OSError, ValueError, ZeroDivisionError, Image.DecompressionBombError):
        return None
    out = np.zeros((h, w, 4), np.uint8)
    x, y = (w - size[0]) // 2, h - size[1]
    out[y:y + size[1], x:x + size[0]] = premultiplied_bgra(img)
    return out


def darker(pixels, factor):
    """The same premultiplied picture with its colours darker (factor 0 to 1); how see-through it is stays."""
    out = pixels.copy()
    out[:, :, :3] = (pixels[:, :, :3].astype(np.float32) * float(factor) + 0.5).astype(np.uint8)
    return out


class Talker:
    """Whether a PNGtuber layer is talking, and how far along its change it is: 0 quiet .. 1 speaking."""

    def __init__(self):
        self.p, self.talking, self.loud_at, self.at = 0.0, False, None, None

    def update(self, now, loudness, threshold, change):
        """loudness: its sound's level now, in dB (None: silent or not known). change: seconds to light up."""
        if loudness is not None and loudness >= threshold:
            self.talking, self.loud_at = True, now
        elif self.loud_at is None or now - self.loud_at > TALK_HOLD:
            self.talking = False
        step = 0.0 if self.at is None else min(0.25, max(0.0, now - self.at))
        self.at = now
        if self.talking:
            self.p = min(1.0, self.p + step / max(change, 0.001))
        else:
            self.p = max(0.0, self.p - step / max(change * TALK_BACK, 0.001))
        return self.p


class TalkingPicture:
    """A PNGtuber layer's two pictures at its size, and how it looks at any point of its change: brighter as it
    turns from the quiet picture into the speaking one, blurred up and down and lifted most halfway through.
    Without a speaking picture, the quiet one lights up."""

    def __init__(self, layer, w, h, opacity=1.0):
        self.w, self.h, self.opacity, self.problem = int(w), int(h), float(opacity), ""
        quiet, speaking = str(layer.get("quiet") or ""), str(layer.get("speaking") or "")
        self.quiet = fitted(quiet, w, h) if quiet else None
        loaded = fitted(speaking, w, h) if speaking else None
        self.speaking = loaded if loaded is not None else self.quiet
        if not quiet:
            self.problem = "PNGtuber: no quiet picture chosen yet."
        elif self.quiet is None:
            self.problem = f"PNGtuber: the picture \"{os.path.basename(quiet)}\" could not be read."
        elif speaking and loaded is None:
            self.problem = f"PNGtuber: the picture \"{os.path.basename(speaking)}\" could not be read."
        self.dim = min(max(float(layer.get("dim", 45)) / 100, 0.0), 1.0)
        self.blur = max(0, round(self.h * float(layer.get("blur", 5)) / 100))
        self.hop = max(0, round(self.h * float(layer.get("hop", 2)) / 100))
        self._steady = {}
        if self.quiet is not None:
            self._parts = [(np.ascontiguousarray(pic[:, :, :3]), np.ascontiguousarray(pic[:, :, 3]))
                           for pic in (self.quiet, self.speaking)]

    def pixels(self, p):
        """(premultiplied BGRA pixels, how far above the layer's top edge they begin) at point p of the change."""
        if p <= 0 or p >= 1:
            lit = p >= 1
            if lit not in self._steady:
                self._steady[lit] = fade(self.speaking if lit else darker(self.quiet, self.dim), self.opacity)
            return self._steady[lit], 0
        e = p * p * (3 - 2 * p)                                 # eased: it starts and ends gently
        bright = self.dim + (1 - self.dim) * e
        (qc, qa), (sc, sa) = self._parts
        mixed = np.dstack((cv2.addWeighted(qc, (1 - e) * bright, sc, e * bright, 0),
                           cv2.addWeighted(qa, 1 - e, sa, e, 0)))
        s = math.sin(math.pi * p)                               # the blur and the hop are strongest halfway
        n, lift = 1 + round(s * self.blur), round(s * self.hop)
        top = self.hop + self.blur // 2 + 1                     # room above for the hop and the blur
        out = np.zeros((self.h + top + self.blur // 2 + 1, self.w, 4), np.uint8)
        out[top - lift:top - lift + self.h] = mixed
        if n > 1:
            out = cv2.blur(out, (1, n))                         # up and down only: a motion blur
        return fade(out, self.opacity), top


def vtube_view(frame, layer):
    """VTube Studio's picture (premultiplied BGRA), cropped as the layer says; and how to fit it to the layer."""
    fh, fw = frame.shape[:2]
    left = min(int(layer.get("crop_left", 0)), fw - 1)
    top = min(int(layer.get("crop_top", 0)), fh - 1)
    right = max(left + 1, fw - int(layer.get("crop_right", 0)))
    bottom = max(top + 1, fh - int(layer.get("crop_bottom", 0)))
    view = frame[top:bottom, left:right]
    w, h = int(layer["w"]), int(layer["h"])
    much_smaller = w < view.shape[1] / 2 or h < view.shape[0] / 2            # AREA is slow but needed then
    return view, cv2.INTER_AREA if much_smaller else cv2.INTER_LINEAR


def fitted_visible(frame, w, h, how):
    """The same as visible_part(the picture resized to w x h), but only the part that holds something is resized.
    An avatar's picture is mostly empty around it (VTube Studio and KaliburOfKuda send a whole window), so most
    of a full resize is spent on nothing.

    The part is cut along lines where the big picture's and the small picture's pixels meet exactly (every
    fw/gcd(fw, w) columns, and the same for rows), with a spare step of empty pixels on each side. Each pixel
    of the result is then worked out from exactly the same pixels as in a full resize, so the avatar does
    not shimmer as it moves. A picture that is mostly filled, or whose sizes share no such lines, is resized
    whole as before."""
    fh, fw = frame.shape[:2]
    if (fw, fh) == (w, h):
        return visible_part(frame)
    frame = np.ascontiguousarray(frame)
    x, y, bw, bh = cv2.boundingRect(cv2.extractChannel(frame, 3))
    if bw == 0 or bh == 0:
        return None
    gx, gy = math.gcd(fw, w), math.gcd(fh, h)
    sx, sy = fw // gx, fh // gy                 # this many columns (rows) of the big picture...
    tx, ty = w // gx, h // gy                   # ...are this many of the small one
    x0, x1 = max(0, (x // sx - 1) * sx), min(fw, (-(-(x + bw) // sx) + 1) * sx)
    y0, y1 = max(0, (y // sy - 1) * sy), min(fh, (-(-(y + bh) // sy) + 1) * sy)
    if (x1 - x0) * (y1 - y0) > 0.7 * fw * fh:
        return visible_part(cv2.resize(frame, (w, h), interpolation=how))
    small = cv2.resize(np.ascontiguousarray(frame[y0:y1, x0:x1]), ((x1 - x0) // sx * tx, (y1 - y0) // sy * ty),
                       interpolation=how)
    part = visible_part(small)
    if part is None:
        return None
    pixels, px, py = part
    return pixels, px + x0 // sx * tx, py + y0 // sy * ty


def is_solid(pixels):
    """True when no pixel of the picture is see-through at all."""
    return cv2.minMaxLoc(cv2.extractChannel(np.ascontiguousarray(pixels), 3))[0] >= 255


def visible_part(pixels):
    """The smallest box holding everything not fully see-through: (pixels in it, its x, its y), or None.
    VTube Studio's picture is mostly empty around the avatar, so only that box needs drawing."""
    x, y, w, h = cv2.boundingRect(cv2.extractChannel(np.ascontiguousarray(pixels), 3))
    if w == 0 or h == 0:
        return None
    return pixels[y:y + h, x:x + w], x, y


class Compositor:
    """Draws one scene. Only the drawing thread calls draw(); the rest is set between pictures."""

    def __init__(self, width, height):
        self.width, self.height = int(width), int(height)
        self.layers = []
        self.caption = ""
        self.chat = []                          # (text, priority), oldest first
        self.problems = {}                      # layer id -> what is wrong with it, in plain words
        self._kept = {}                         # layer id -> (what it was drawn from, Patch)
        self.loudness = {}                      # PNGtuber layers: sound -> (its level in dB or None, when it came)
        self.speaking = False                   # the AI is saying a sentence (for a voice that is not in the mix)
        self.clock = time.monotonic
        self._talk = {}                         # PNGtuber layer id -> (what it was drawn from, TalkingPicture, Talker)
        self._links = {}                        # KaliburOfKuda: port -> KaliburLink (one per port in use)
        self.make_link = None                   # tests: port -> a stand-in link
        self.thinking = False                   # the AI's brain is working on a turn, before its first sentence
        self.mouth = (0.0, None)                # the AI's voice's own loudness (0 to 1) and when it came
        self.reactions = []                     # [(number, "curious" | "happy")], the newest few
        self._reaction_n = 0
        self.mood = ""                          # the mood her own words gave her ("" for none), for KaliburOfKuda

    def set_size(self, width, height):
        self.width, self.height = int(width), int(height)

    def set_layers(self, layers):
        self.layers = [dict(layer) for layer in layers if isinstance(layer, dict)]
        ids = {layer.get("id") for layer in self.layers}
        self._kept = {k: v for k, v in self._kept.items() if k in ids}
        self._talk = {k: v for k, v in self._talk.items() if k in ids}
        self.problems = {k: v for k, v in self.problems.items() if k in ids}
        ports = {int(layer.get("port", 47821)) for layer in self.layers if layer.get("kind") == "kalibur"}
        for port in [p for p in self._links if p not in ports]:       # no layer drives this one any more
            self._links.pop(port).close()

    def close(self):
        """Stop talking to KaliburOfKuda."""
        for link in self._links.values():
            link.close()
        self._links = {}

    def set_loudness(self, levels):
        """The sound mixer's newest levels: sound -> its average in dB, or None while it is switched off."""
        now = self.clock()
        for sound, value in (levels or {}).items():
            try:
                level = None if value is None else float(value)
            except (TypeError, ValueError):
                level = None
            self.loudness[str(sound)] = (level, now)

    def level(self, sound, now):
        """How loud a PNGtuber layer's sound is now (dB), or None. The AI's voice, when the voice in use plays it
        itself (so it is not in the mix), counts as loud while a sentence is being said."""
        level, at = self.loudness.get(sound, (None, None))
        if at is None or now - at > TALK_STALE:
            level = None
        if level is None and sound == "voice" and self.speaking:
            return 0.0
        return level

    def set_mouth(self, level):
        """The AI's voice's own loudness now (0 to 1, from the voice plugin, 30 times a second)."""
        try:
            self.mouth = (min(max(float(level), 0.0), 1.0), self.clock())
        except (TypeError, ValueError):
            pass

    def react(self, what):
        """A one-off reaction for KaliburOfKuda layers that follow the AI: "curious" or "happy"."""
        if what in ("curious", "happy", "flutter", "twitch", "blink", "wink"):
            self._reaction_n += 1
            self.reactions = (self.reactions + [(self._reaction_n, what)])[-8:]

    def set_mood(self, name):
        """The mood for KaliburOfKuda layers that follow the AI ("" or "none" for no mood)."""
        name = str(name or "").strip().lower()
        self.mood = name if name in ("calm", "cheerful", "shy", "curious", "sleepy", "excited") else ""

    def add_chat(self, text, priority=False, platform=""):
        text = " ".join(str(text).split())[:300]
        if text:
            self.chat.append((text, bool(priority), str(platform or "")[:20]))
            del self.chat[:-CHAT_KEEP]

    def draw(self, vtube=None, capture=None):
        """The picture (BGR, height x width x 3). vtube(sender) gives that Spout sender's newest picture
        (premultiplied BGRA) or None; capture(layer) the newest picture of a screen or window layer
        (premultiplied BGRA, normally already the layer's size) or None."""
        canvas = np.zeros((self.height, self.width, 3), np.uint8)
        for layer in self.layers:
            if not layer.get("visible", True) or float(layer.get("opacity", 1)) <= 0:
                continue
            patch = self._patch(layer, vtube, capture)
            if patch is not None:
                blend(canvas, patch, int(layer["x"]), int(layer["y"]))
        return canvas

    def _patch(self, layer, vtube, capture=None):
        kind, w, h, opacity = layer["kind"], int(layer["w"]), int(layer["h"]), float(layer.get("opacity", 1))
        if kind == "pngtuber":
            return self._talking(layer, w, h, opacity)
        if kind == "kalibur":
            return self._kalibur(layer, w, h, opacity, vtube)
        if kind == "capture":
            frame = capture(layer) if capture is not None else None
            if frame is None:
                return None
            if frame.shape[0] != h or frame.shape[1] != w:          # resized a moment ago: its new capture is starting
                frame = cv2.resize(np.ascontiguousarray(frame), (w, h), interpolation=cv2.INTER_LINEAR)
            if opacity >= 1 and is_solid(frame):                    # a screen or a game: nothing shows through,
                return Patch(frame, opaque=True)                    # so it is copied, not mixed
            part = visible_part(frame)
            if part is None:
                return None
            pixels, dx, dy = part
            return Patch(fade(pixels, opacity), opaque=False, dx=dx, dy=dy)
        if kind == "vtube":
            frame = vtube(layer.get("sender", "")) if vtube is not None else None
            if frame is None:
                return None
            view, how = vtube_view(frame, layer)
            part = fitted_visible(view, w, h, how)
            if part is None:
                return None
            pixels, dx, dy = part
            return Patch(fade(pixels, opacity), opaque=False, dx=dx, dy=dy)
        content = ""
        if kind == "captions":
            content = self.caption.strip()
            if not content:
                return None
        elif kind == "chat":
            content = json.dumps(self.chat[-int(layer.get("lines", 8)) * 2:])
        key = json.dumps({k: v for k, v in layer.items() if k not in ("x", "y", "name", "visible")}, sort_keys=True)
        key += "\n" + content
        kept = self._kept.get(layer["id"])
        if kept is not None and kept[0] == key:
            return kept[1]
        patch = self._render(layer, kind, w, h)
        if patch is not None and opacity < 1:
            patch = Patch(fade(patch.pixels, opacity), opaque=False)
        self._kept[layer["id"]] = (key, patch)
        return patch

    def _talking(self, layer, w, h, opacity):
        """A PNGtuber layer, as it looks right now (its pictures are read again only when they or its size change)."""
        key = json.dumps({k: layer.get(k) for k in ("quiet", "speaking", "dim", "blur", "hop")}, sort_keys=True)
        key += f"\n{w}x{h} {opacity}"
        kept = self._talk.get(layer["id"])
        if kept is None or kept[0] != key:
            picture = TalkingPicture(layer, w, h, opacity)
            kept = self._talk[layer["id"]] = (key, picture, kept[2] if kept is not None else Talker())
            if picture.problem:
                self.problems[layer["id"]] = picture.problem
            else:
                self.problems.pop(layer["id"], None)
        _, picture, talker = kept
        if picture.quiet is None:
            return None
        now = self.clock()
        p = talker.update(now, self.level(str(layer.get("sound", "voice")), now), float(layer.get("threshold_db", -40)),
                          float(layer.get("change_ms", 150)) / 1000)
        pixels, top = picture.pixels(p)
        return Patch(pixels, opaque=False, dy=-top)

    def _kalibur(self, layer, w, h, opacity, vtube):
        """A KaliburOfKuda layer: her picture from Spout2, fitted into the box and standing on its bottom edge; and
        what she should do now, handed to her link."""
        now = self.clock()
        sound = str(layer.get("sound", "voice"))
        db = self.level(sound, now)
        heard = db is not None and db >= float(layer.get("threshold_db", -40))
        from_db = 0.0 if db is None else min(max((db - RIG_FLOOR_DB) / RIG_SPAN_DB, 0.0), 1.0)
        if sound == "voice":
            level, at = self.mouth
            fresh = at is not None and now - at <= MOUTH_STALE
            speaking = self.speaking or heard or (fresh and level > 0.05)
            level = level if fresh else from_db
            thinking, reactions, mood = self.thinking, self.reactions, self.mood
        else:
            speaking, level, thinking, reactions, mood = heard, from_db if heard else 0.0, False, (), None
        look = (float(layer.get("look_x", 0)) / 100, float(layer.get("look_y", 0)) / 100)
        link = self._link(int(layer.get("port", 47821)))
        if layer.get("visible", True):
            link.tell(speaking, level if speaking else 0.0, thinking, look, reactions, mood)
        sender = str(layer.get("sender") or "KaliburOfKuda")
        frame = vtube(sender) if vtube is not None else None
        if frame is None:
            self.problems[layer["id"]] = link.problem or (
                f"Nothing from KaliburOfKuda over Spout2 (\"{sender}\") yet: press Open KaliburOfKuda on the Studio "
                f"page, or switch Spout2 on in it.")
            return None
        if link.problem:
            self.problems[layer["id"]] = link.problem
        else:
            self.problems.pop(layer["id"], None)
        fh, fw = frame.shape[:2]
        scale = min(w / fw, h / fh)
        size = (max(1, round(fw * scale)), max(1, round(fh * scale)))
        part = fitted_visible(frame, size[0], size[1], cv2.INTER_AREA if scale < 0.5 else cv2.INTER_LINEAR)
        if part is None:
            return None
        pixels, dx, dy = part
        return Patch(fade(pixels, opacity), opaque=False, dx=(w - size[0]) // 2 + dx, dy=h - size[1] + dy)

    def _link(self, port):
        link = self._links.get(port)
        if link is None:
            import kalibur_link
            link = self._links[port] = self.make_link(port) if self.make_link else kalibur_link.KaliburLink(port)
        return link

    def _render(self, layer, kind, w, h):
        if kind == "color":
            return solid(layer["color"], w, h)
        if kind == "image":
            path = str(layer.get("path", ""))
            patch = picture(path, w, h) if path else None
            if patch is None:
                self.problems[layer["id"]] = (f"The picture \"{os.path.basename(path)}\" could not be read."
                                              if path else "No picture file chosen yet.")
            else:
                self.problems.pop(layer["id"], None)
            return patch
        if kind == "text":
            return text_block(layer["text"], w, h, layer["size"], layer["color"], layer["outline"], layer["bold"],
                              layer["align"])
        if kind == "captions":
            return text_block(self.caption, w, h, layer["size"], layer["color"], layer["outline"], layer["bold"],
                              layer["align"], layer["box"], layer["box_opacity"])
        if kind == "chat":
            badges = {p: layer.get(f"badge_{p}", "") for p in BADGE_NAMES} if layer.get("badges") == "pictures" else {}
            return chat_block(self.chat, w, h, layer["size"], layer["color"], layer["highlight"], layer["outline"],
                              layer["bold"], layer["lines"], layer["box"], layer["box_opacity"],
                              layer.get("badges", "names"), badges)
        return None


def preview_png(canvas, width):
    """A small PNG of the picture, `width` pixels wide, for the preview in PostHawk's window."""
    height = max(1, round(canvas.shape[0] * width / canvas.shape[1]))
    small = cv2.resize(canvas, (int(width), height), interpolation=cv2.INTER_AREA)
    ok, data = cv2.imencode(".png", small, [cv2.IMWRITE_PNG_COMPRESSION, 1])
    return bytes(data) if ok else b"", int(width), height


def versions():
    import PIL
    return {"numpy": np.__version__, "opencv": cv2.__version__, "pillow": PIL.__version__}
