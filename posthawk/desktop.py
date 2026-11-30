"""What is on this computer's screens: its screens (monitors) and its open windows, for the Studio's
"Screen or window" layers. Windows only, through Windows' own user32 and dwmapi (with ctypes, which comes
with Python). On other systems both lists are empty and `available()` is False.

    screens()   [Screen(number, x, y, w, h, main, handle)], in the order Windows lists them; number 1 first
    windows()   [Window(handle, title, exe, w, h)] for the windows a person would recognise: visible,
                with a title, not a tool window, not hidden by Windows ("cloaked"), not tiny
    find_window(windows, words)   the window whose title holds these words (case does not matter)
    process_id(handle)  the process number of the program that owns a window (None if unknown)
    in_front(screen_handle, leave_out)  the title of the window in front, if it is on that screen and not
                one of the programs left out (PostHawk itself), else ""
"""
import ctypes
import os
from collections import namedtuple

Screen = namedtuple("Screen", "number x y w h main handle")
Window = namedtuple("Window", "handle title exe w h")


def available():
    return os.name == "nt"


if available():
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    try:
        _dwmapi = ctypes.WinDLL("dwmapi")
    except OSError:
        _dwmapi = None

    class _MONITORINFOEXW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]

    _MONITORENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                                          ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    _WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    _user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.POINTER(wintypes.RECT), _MONITORENUMPROC,
                                            wintypes.LPARAM]
    _user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFOEXW)]
    _user32.EnumWindows.argtypes = [_WNDENUMPROC, wintypes.LPARAM]
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    _user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.GetWindowLongW.restype = ctypes.c_long
    _user32.GetForegroundWindow.argtypes = []
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    _user32.MonitorFromWindow.restype = wintypes.HMONITOR
    _user32.GetWindow.argtypes = [wintypes.HWND, ctypes.c_uint]
    _user32.GetWindow.restype = wintypes.HWND
    _user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                     ctypes.POINTER(wintypes.DWORD)]
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    if _dwmapi is not None:
        _dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]

GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
GW_OWNER = 4
DWMWA_CLOAKED = 14
MONITORINFOF_PRIMARY = 1
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SMALLEST = 80                           # windows smaller than this (in pixels) are left out


def make_dpi_aware():
    """Count real pixels on screens scaled above 100% (call it once, before screens(), in a helper program)."""
    if not available():
        return
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))     # per monitor, version 2
    except (AttributeError, OSError):
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass


def screens():
    if not available():
        return []
    found = []

    def one(handle, hdc, rect, data):
        try:
            info = _MONITORINFOEXW()
            info.cbSize = ctypes.sizeof(_MONITORINFOEXW)
            if _user32.GetMonitorInfoW(handle, ctypes.byref(info)):
                r = info.rcMonitor
                found.append((r.left, r.top, r.right - r.left, r.bottom - r.top,
                              bool(info.dwFlags & MONITORINFOF_PRIMARY), int(handle or 0)))
        except Exception:
            pass
        return True
    _user32.EnumDisplayMonitors(None, None, _MONITORENUMPROC(one), 0)
    return [Screen(i + 1, *values) for i, values in enumerate(found)]


def _title(handle):
    n = _user32.GetWindowTextLengthW(handle)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    _user32.GetWindowTextW(handle, buf, n + 1)
    return buf.value.strip()


def _cloaked(handle):
    if _dwmapi is None:
        return False
    value = ctypes.c_int(0)
    try:
        _dwmapi.DwmGetWindowAttribute(handle, DWMWA_CLOAKED, ctypes.byref(value), ctypes.sizeof(value))
    except OSError:
        return False
    return value.value != 0


def _exe(handle):
    pid = wintypes.DWORD(0)
    _user32.GetWindowThreadProcessId(handle, ctypes.byref(pid))
    process = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not process:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        if _kernel32.QueryFullProcessImageNameW(process, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value)
        return ""
    finally:
        _kernel32.CloseHandle(process)


def process_id(handle):
    """The process number of the program that owns this window, or None (unknown, or not on Windows)."""
    if not available():
        return None
    pid = wintypes.DWORD(0)
    try:
        _user32.GetWindowThreadProcessId(handle, ctypes.byref(pid))
    except Exception:
        return None
    return int(pid.value) or None


MONITOR_DEFAULTTONULL = 0


def in_front(screen_handle=None, leave_out=()):
    """The title of the window in front (the one you are using), or "": when it is on another screen than
    screen_handle (a Screen's handle), when it belongs to one of the process numbers in leave_out (PostHawk), or
    off Windows. Screen vision tells its model this title as a hint of what is on that screen."""
    if not available():
        return ""
    try:
        handle = _user32.GetForegroundWindow()
        if not handle:
            return ""
        if screen_handle and int(_user32.MonitorFromWindow(handle, MONITOR_DEFAULTTONULL) or 0) != int(screen_handle):
            return ""
        if leave_out and process_id(handle) in set(leave_out):
            return ""
        return _title(handle)[:120]
    except Exception:
        return ""


def windows():
    if not available():
        return []
    found = []

    def one(handle, data):
        try:
            if not _user32.IsWindowVisible(handle) or _user32.GetWindow(handle, GW_OWNER):
                return True
            if _user32.GetWindowLongW(handle, GWL_EXSTYLE) & WS_EX_TOOLWINDOW or _cloaked(handle):
                return True
            title = _title(handle)
            rect = wintypes.RECT()
            _user32.GetClientRect(handle, ctypes.byref(rect))
            w, h = rect.right - rect.left, rect.bottom - rect.top
            if title and w >= SMALLEST and h >= SMALLEST:
                found.append(Window(int(handle), title, _exe(handle), w, h))
        except Exception:
            pass
        return True
    _user32.EnumWindows(_WNDENUMPROC(one), 0)
    return found


def find_window(found, words):
    """The window whose title is these words, or else the first whose title holds them (case does not
    matter); None if none does."""
    words = " ".join(str(words or "").split()).lower()
    if not words:
        return None
    titles = [(" ".join(w.title.split()).lower(), w) for w in found]
    for title, w in titles:
        if title == words:
            return w
    for title, w in titles:
        if words in title:
            return w
    return None


def screen_label(s):
    return f"Screen {s.number}: {s.w}x{s.h}" + (" (main)" if s.main else "")


def window_label(w):
    title = w.title if len(w.title) <= 70 else w.title[:67] + "..."
    return f"{title}   ({w.exe})" if w.exe else title
