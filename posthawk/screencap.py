"""Capturing a screen or a window with FFmpeg: finding FFmpeg, and the FFmpeg input for a screen or a
window, for the Studio's "Screen or window" layers (plugins/studio/capture_worker.py) and for vision plugins
(plugins/screen_vision). Standard library only; the screen and the window are found with posthawk/desktop.py.

    gfxcapture   Windows' own capture (Windows Graphics Capture, as OBS uses), in newer FFmpeg builds:
                 works for windows drawn by the graphics card (browsers, games), even behind other windows
    gdigrab      the older way, in every FFmpeg for Windows: a screen, or a window by its exact title
                 (windows drawn by the graphics card can come out black this way)

PostHawk asks FFmpeg once whether it has gfxcapture, and otherwise uses gdigrab. The screen and the window
are given to FFmpeg by their Windows handles, so the screen numbers are the ones the Studio page shows.
What to capture is a dictionary like a "Screen or window" layer: source ("screen" or "window"), screen (a
number from 1), window (a part of its title), cursor, crop_left/top/right/bottom, and w and h, the size of
the pictures wanted (the picture is fitted inside, keeping its shape).
"""
import os
import shutil
import subprocess
from pathlib import Path

from . import desktop

NO_WINDOW = 0x08000000 if os.name == "nt" else 0         # CREATE_NO_WINDOW: no black box pops up
WGC = "Windows Graphics Capture"


def find_ffmpeg(where, root):
    """FFmpeg's program: the setting (a file, or a folder holding it, also in bin/ or one level down, as in
    the downloaded zip), or else one the computer already knows. "" if none."""
    names = ("ffmpeg.exe", "ffmpeg") if os.name == "nt" else ("ffmpeg", "ffmpeg.exe")
    where = str(where or "").strip().strip('"').strip("'").strip() or "ffmpeg"      # "Copy as path" adds quotes
    path = Path(where)
    if not path.is_absolute():
        path = Path(root) / path
    if path.is_file():
        return str(path)
    if path.is_dir():
        for pattern in ("{}", "bin/{}", "*/bin/{}", "*/{}"):
            for name in names:
                hits = sorted(p for p in path.glob(pattern.format(name)) if p.is_file())
                if hits:
                    return str(hits[-1])
    return shutil.which(where) or shutil.which("ffmpeg") or ""


def gfxcapture_input(target, layer, fps):
    """FFmpeg's input for Windows Graphics Capture: target is ("screen", handle) or ("window", handle)."""
    kind, handle = target
    w, h = int(layer["w"]), int(layer["h"])
    options = [f"hmonitor={handle}" if kind == "screen" else f"hwnd={handle}", f"max_framerate={int(fps)}",
               f"width={w}", f"height={h}", "resize_mode=scale_aspect", f"capture_cursor={int(bool(layer.get('cursor')))}",
               "premultiplied=1"]
    for side in ("left", "top", "right", "bottom"):
        if int(layer.get(f"crop_{side}", 0)):
            options.append(f"crop_{side}={int(layer[f'crop_{side}'])}")
    return ["-filter_complex", "gfxcapture=" + ":".join(options) + ",hwdownload,format=bgra"]


def gdigrab_input(target, layer, fps):
    """FFmpeg's input for gdigrab: target is ("screen", Screen) or ("window", exact title)."""
    kind, what = target
    w, h = int(layer["w"]), int(layer["h"])
    cl, ct = int(layer.get("crop_left", 0)), int(layer.get("crop_top", 0))
    cr, cb = int(layer.get("crop_right", 0)), int(layer.get("crop_bottom", 0))
    head = ["-f", "gdigrab", "-framerate", str(int(fps)), "-draw_mouse", str(int(bool(layer.get("cursor"))))]
    fit = (f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
           f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black@0")
    if kind == "screen":
        area = ["-offset_x", str(what.x + cl), "-offset_y", str(what.y + ct),
                "-video_size", f"{max(16, what.w - cl - cr)}x{max(16, what.h - ct - cb)}", "-i", "desktop"]
        return head + area + ["-vf", "format=bgra," + fit]
    crop = f"crop=iw-{cl + cr}:ih-{ct + cb}:{cl}:{ct}," if cl or ct or cr or cb else ""
    return head + ["-i", f"title={what}", "-vf", "format=bgra," + crop + fit]


def older_way_why(ffmpeg, failed_with_gfx=False):
    """Why the older way (gdigrab) is used, and what that means, in plain words ("" if it is not used)."""
    blank = ("video players, browsers playing video and many games show up blank or black this way, because "
             "their picture is drawn by the graphics card")
    if failed_with_gfx:
        return f"Windows Graphics Capture did not start for it, so the older way is used: {blank}"
    if ffmpeg and not has_gfxcapture(ffmpeg):
        return (f"this FFmpeg has no Windows Graphics Capture, so the older way is used: {blank}. "
                "Choose a newer FFmpeg (one with \"gfxcapture\", such as 9.0.2) in the Studio's Settings, "
                "\"FFmpeg (folder or file)\"")
    return ""


def has_gfxcapture(ffmpeg):
    """Whether this FFmpeg has Windows Graphics Capture (asked once per FFmpeg)."""
    if ffmpeg in _gfx:
        return _gfx[ffmpeg]
    try:
        out = subprocess.run([ffmpeg, "-hide_banner", "-filters"], capture_output=True, text=True, timeout=20,
                             creationflags=NO_WINDOW).stdout
        _gfx[ffmpeg] = any(line.split()[1:2] == ["gfxcapture"] for line in out.splitlines() if line.strip())
    except (OSError, subprocess.SubprocessError):
        _gfx[ffmpeg] = False
    return _gfx[ffmpeg]


_gfx = {}


def plan(layer, ffmpeg, fps, failed_with_gfx=False, choose="choose a window for it (Layer settings, Choose...)"):
    """(FFmpeg's input arguments, how, what) for capturing this, or a problem in plain words."""
    if not desktop.available():
        return "screen and window capture works on Windows only"
    if not ffmpeg:
        return "FFmpeg was not found: screen and window capture uses it (docs/ASSEMBLY_GUIDE.md, \"FFmpeg\")"
    gfx = has_gfxcapture(ffmpeg) and not failed_with_gfx
    if layer.get("source") == "window":
        words = str(layer.get("window") or "").strip()
        if not words:
            return choose
        found = desktop.find_window(desktop.windows(), words)
        if found is None:
            return f"no open window has \"{words}\" in its title"
        short = found.title[:40]
        if gfx:
            return gfxcapture_input(("window", found.handle), layer, fps), WGC, short
        return gdigrab_input(("window", found.title), layer, fps), "gdigrab", short
    number = int(layer.get("screen", 1))
    screens = desktop.screens()
    if not 1 <= number <= len(screens):
        return f"there is no screen {number} (this computer has {len(screens)})"
    screen = screens[number - 1]
    if gfx:
        return gfxcapture_input(("screen", screen.handle), layer, fps), WGC, f"screen {number}"
    return gdigrab_input(("screen", screen), layer, fps), "gdigrab", f"screen {number}"
