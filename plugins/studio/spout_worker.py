"""VTube Studio's picture over Spout2, for studio_worker.py. Windows only; runs in the AI Python with SpoutGL.

Spout2 shares a picture between programs on the same graphics card, see-through parts and all. Once
Spout2 is switched on in VTube Studio's settings, it sends as "VTubeStudioSpout" (VTube Studio's wiki,
"Recording/Streaming with OBS", checked 2026-11-15; "On Windows, using Spout2 is recommended").
SpoutGL (BSD license, pip install SpoutGL) wraps the Spout SDK. Receiving works through OpenGL, so this
thread gets a hidden OpenGL window of its own first, made with Windows' own opengl32 (nothing to install).
"""
import ctypes
import os

import numpy as np


class HiddenGL:
    """A hidden window with an OpenGL context, made current on the thread that creates it (Windows)."""

    def __init__(self):
        from ctypes import wintypes as wt

        class PFD(ctypes.Structure):
            _fields_ = [("nSize", wt.WORD), ("nVersion", wt.WORD), ("dwFlags", wt.DWORD)] + \
                       [(name, wt.BYTE) for name in ("iPixelType", "cColorBits", "cRedBits", "cRedShift",
                                                     "cGreenBits", "cGreenShift", "cBlueBits", "cBlueShift",
                                                     "cAlphaBits", "cAlphaShift", "cAccumBits", "cAccumRedBits",
                                                     "cAccumGreenBits", "cAccumBlueBits", "cAccumAlphaBits",
                                                     "cDepthBits", "cStencilBits", "cAuxBuffers", "iLayerType",
                                                     "bReserved")] + \
                       [("dwLayerMask", wt.DWORD), ("dwVisibleMask", wt.DWORD), ("dwDamageMask", wt.DWORD)]

        self.user32, gdi32, self.gl = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32"), ctypes.WinDLL("opengl32")
        u = self.user32
        u.CreateWindowExW.restype = wt.HWND
        u.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int,
                                      ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
        u.GetDC.restype, u.GetDC.argtypes = wt.HDC, [wt.HWND]
        u.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
        u.DestroyWindow.argtypes = [wt.HWND]
        gdi32.ChoosePixelFormat.argtypes = [wt.HDC, ctypes.POINTER(PFD)]
        gdi32.SetPixelFormat.argtypes = [wt.HDC, ctypes.c_int, ctypes.POINTER(PFD)]
        self.gl.wglCreateContext.restype, self.gl.wglCreateContext.argtypes = ctypes.c_void_p, [wt.HDC]
        self.gl.wglMakeCurrent.argtypes = [wt.HDC, ctypes.c_void_p]
        self.gl.wglDeleteContext.argtypes = [ctypes.c_void_p]
        self.hwnd = u.CreateWindowExW(0, "STATIC", "PostHawk Studio", 0, 0, 0, 16, 16, None, None, None, None)
        if not self.hwnd:
            raise OSError("Windows could not make the hidden window that receiving Spout2 needs")
        self.hdc = u.GetDC(self.hwnd)
        pfd = PFD()
        pfd.nSize, pfd.nVersion = ctypes.sizeof(PFD), 1
        pfd.dwFlags = 0x04 | 0x20 | 0x01        # draw to a window, OpenGL, double buffered
        pfd.cColorBits, pfd.cDepthBits = 32, 24
        number = gdi32.ChoosePixelFormat(self.hdc, ctypes.byref(pfd))
        if not number or not gdi32.SetPixelFormat(self.hdc, number, ctypes.byref(pfd)):
            self.close()
            raise OSError("Windows had no OpenGL picture format for receiving Spout2")
        self.ctx = self.gl.wglCreateContext(self.hdc)
        if not self.ctx or not self.gl.wglMakeCurrent(self.hdc, self.ctx):
            self.close()
            raise OSError("Windows could not start OpenGL for receiving Spout2 (is the graphics driver installed?)")

    def close(self):
        if getattr(self, "ctx", None):
            self.gl.wglMakeCurrent(None, None)
            self.gl.wglDeleteContext(self.ctx)
            self.ctx = None
        if getattr(self, "hdc", None):
            self.user32.ReleaseDC(self.hwnd, self.hdc)
            self.hdc = None
        if getattr(self, "hwnd", None):
            self.user32.DestroyWindow(self.hwnd)
            self.hwnd = None


class Receiver:
    """Receives one Spout2 sender's picture. Use it only on the thread that made it (OpenGL's rule)."""

    def __init__(self, sender, flip=False):
        import SpoutGL
        self.spout = SpoutGL
        self.gl = HiddenGL() if os.name == "nt" else None
        self.rx = SpoutGL.SpoutReceiver()
        self.rx.setReceiverName(str(sender))
        self.sender, self.flip = str(sender), bool(flip)
        self.buffer = None
        self.size = (0, 0)
        self.state = "waiting"

    def read(self):
        """The sender's newest picture (premultiplied BGRA, height x width x 4), or None if there is none."""
        got = self.rx.receiveImage(self.buffer, self.spout.enums.GL_BGRA_EXT, self.flip, 0)
        if self.rx.isUpdated():                 # connected, or the picture size changed: make room, read next time
            w, h = int(self.rx.getSenderWidth()), int(self.rx.getSenderHeight())
            self.buffer = np.zeros((h, w, 4), np.uint8) if w > 0 and h > 0 else None
            self.size = (w, h)
            return None
        if got and self.buffer is not None:
            self.state = f"connected ({self.size[0]}x{self.size[1]})"
            return self.buffer
        self.state = "waiting"
        return None

    def close(self):
        try:
            self.rx.releaseReceiver()
        except Exception:
            pass
        if self.gl is not None:
            self.gl.close()
            self.gl = None


def version():
    import SpoutGL
    return getattr(SpoutGL, "__version__", "installed")
