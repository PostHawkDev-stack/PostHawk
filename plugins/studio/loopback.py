"""Windows' per-program sound capture ("process loopback"), with nothing but Python's own ctypes.

Windows can record what one program (and the programs it started) plays, or everything except that.
The Studio's sound mixer (sound_worker.py) uses it twice:
    include   one program's sound, such as a game ("A program" in the mixer)
    exclude   desktop sound without PostHawk itself, whose AI voice goes into the stream directly, so
              the voice is never in the stream twice
These are the steps of Microsoft's "Application Loopback" sample: ActivateAudioInterfaceAsync with
VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK and AUDIOCLIENT_ACTIVATION_PARAMS, then an IAudioClient in
shared, event-driven loopback mode and its IAudioCaptureClient. Microsoft's documentation names Windows 10
build 20348 (Windows 11 and later) as the first with it.

    capture = Capture(process_id, include=True)     # recording starts at once; LoopbackError if it cannot
    sound = capture.read(timeout=0.02)              # bytes: 16-bit stereo at 48000 Hz; b"" if nothing came
    capture.close()
    find_process("game.exe")                        # its process number, or None when it is not running
"""
import ctypes
import os
import threading
from ctypes import POINTER, Structure, byref, c_int, c_int64, c_long, c_size_t, c_ubyte, c_uint16, c_uint32, \
    c_uint64, c_ulong, c_void_p, c_wchar, sizeof

RATE, CHANNELS, FRAME_BYTES = 48000, 2, 4           # 16-bit stereo: four bytes a frame

VAD_PROCESS_LOOPBACK = "VAD\\Process_Loopback"      # VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK
ACTIVATION_PROCESS_LOOPBACK = 1                     # AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK
INCLUDE_TREE, EXCLUDE_TREE = 0, 1                   # PROCESS_LOOPBACK_MODE_...
VT_BLOB = 65
SHARED = 0                                          # AUDCLNT_SHAREMODE_SHARED
LOOPBACK, EVENTCALLBACK = 0x00020000, 0x00040000    # AUDCLNT_STREAMFLAGS_...
AUTOCONVERTPCM, SRC_DEFAULT_QUALITY = 0x80000000, 0x08000000
SILENT = 0x2                                        # AUDCLNT_BUFFERFLAGS_SILENT
E_NOINTERFACE = -2147467262                         # 0x80004002
RPC_E_CHANGED_MODE = -2147417850                    # 0x80010106: this thread's COM was set up another way


class LoopbackError(Exception):
    """Per-program capture is not possible here (not Windows, too old a Windows, or the program is gone)."""


def available():
    return os.name == "nt"


# ---- the shapes Windows wants -------------------------------------------------------------------------------
class GUID(Structure):
    _fields_ = [("Data1", c_uint32), ("Data2", c_uint16), ("Data3", c_uint16), ("Data4", c_ubyte * 8)]


def guid(text):
    raw = bytes.fromhex(text.strip("{}").replace("-", ""))
    g = GUID(int.from_bytes(raw[0:4], "big"), int.from_bytes(raw[4:6], "big"), int.from_bytes(raw[6:8], "big"))
    for i in range(8):
        g.Data4[i] = raw[8 + i]
    return g


IID_IUnknown = guid("00000000-0000-0000-C000-000000000046")
IID_IAgileObject = guid("94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90")
IID_Handler = guid("41D949AB-9862-444A-80F6-C261334DA5EB")         # IActivateAudioInterfaceCompletionHandler
IID_IAudioClient = guid("1CB9AD4C-DBFA-4C32-B178-C2F568A703B2")
IID_IAudioCaptureClient = guid("C8ADBD64-E71E-48A0-A4DE-185C395CD317")
KNOWN = {bytes(IID_IUnknown), bytes(IID_IAgileObject), bytes(IID_Handler)}


class LoopbackParams(Structure):                                    # AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS
    _fields_ = [("TargetProcessId", c_uint32), ("ProcessLoopbackMode", c_int)]


class ActivationParams(Structure):                                  # AUDIOCLIENT_ACTIVATION_PARAMS
    _fields_ = [("ActivationType", c_int), ("ProcessLoopbackParams", LoopbackParams)]


class Blob(Structure):
    _fields_ = [("cbSize", c_ulong), ("pBlobData", c_void_p)]


class PropVariant(Structure):                                       # PROPVARIANT holding a VT_BLOB
    _fields_ = [("vt", c_uint16), ("r1", c_uint16), ("r2", c_uint16), ("r3", c_uint16), ("blob", Blob)]


class WaveFormatEx(Structure):
    _pack_ = 1
    _fields_ = [("wFormatTag", c_uint16), ("nChannels", c_uint16), ("nSamplesPerSec", c_uint32),
                ("nAvgBytesPerSec", c_uint32), ("nBlockAlign", c_uint16), ("wBitsPerSample", c_uint16),
                ("cbSize", c_uint16)]


class ProcessEntry(Structure):                                      # PROCESSENTRY32W
    _fields_ = [("dwSize", c_uint32), ("cntUsage", c_uint32), ("th32ProcessID", c_uint32),
                ("th32DefaultHeapID", c_size_t), ("th32ModuleID", c_uint32), ("cntThreads", c_uint32),
                ("th32ParentProcessID", c_uint32), ("pcPriClassBase", c_long), ("dwFlags", c_uint32),
                ("szExeFile", c_wchar * 260)]


_dlls = {}
_KEEP = []                  # what Windows was handed during activation: kept for good, so it can never be freed early


def _dll(name):
    """A private handle on a Windows library (so the call shapes set here never clash with other code's)."""
    if not available():
        raise LoopbackError("per-program sound works on Windows only")
    if name not in _dlls:
        _dlls[name] = ctypes.WinDLL(name)
    return _dlls[name]


def _functype(restype, *argtypes):
    if not available():
        raise LoopbackError("per-program sound works on Windows only")
    return ctypes.WINFUNCTYPE(restype, *argtypes)


# ---- calling a COM object's methods ------------------------------------------------------------------------
def _method(obj, index, *argtypes):
    """Method number `index` of the COM object at address `obj` (its first field points to its methods)."""
    method = _functype(c_long, c_void_p, *argtypes)(ctypes.cast(obj, POINTER(POINTER(c_void_p)))[0][index])
    return lambda *args: method(obj, *args)


def _ok(hr, what):
    if hr < 0:
        raise LoopbackError(f"{what} failed (0x{hr & 0xFFFFFFFF:08X})")
    return hr


def _release(obj):
    if obj:
        _functype(c_ulong, c_void_p)(ctypes.cast(obj, POINTER(POINTER(c_void_p)))[0][2])(obj)


class _Handler:
    """The small COM object Windows calls once the capture is ready (IActivateAudioInterfaceCompletionHandler).
    It says it is agile (IAgileObject), so Windows may call it from any of its threads."""

    def __init__(self):
        self.done = threading.Event()
        self.refs = 1
        query = _functype(c_long, c_void_p, POINTER(GUID), POINTER(c_void_p))
        count = _functype(c_ulong, c_void_p)
        finished = _functype(c_long, c_void_p, c_void_p)

        class Table(Structure):
            _fields_ = [("QueryInterface", query), ("AddRef", count), ("Release", count),
                        ("ActivateCompleted", finished)]

        class Object(Structure):
            _fields_ = [("table", POINTER(Table))]
        self.table = Table(query(self._query), count(self._add), count(self._drop), finished(self._finished))
        self.object = Object(ctypes.pointer(self.table))
        self.address = ctypes.addressof(self.object)

    def _query(self, this, iid, out):
        if bytes(iid.contents) in KNOWN:
            out[0] = this
            self.refs += 1
            return 0
        out[0] = None
        return E_NOINTERFACE

    def _add(self, this):
        self.refs += 1
        return self.refs

    def _drop(self, this):
        self.refs = max(0, self.refs - 1)
        return self.refs

    def _finished(self, this, operation):
        self.done.set()
        return 0


def com_ready():
    """Set up COM on this thread (each capture thread calls it once)."""
    hr = _dll("ole32").CoInitializeEx(None, 0)                # COINIT_MULTITHREADED
    if hr < 0 and hr != RPC_E_CHANGED_MODE:
        raise LoopbackError(f"COM could not start (0x{hr & 0xFFFFFFFF:08X})")


def _activate(process_id, include):
    """An IAudioClient for the process loopback stream (a raw COM pointer, as an int)."""
    params = ActivationParams(ACTIVATION_PROCESS_LOOPBACK,
                              LoopbackParams(int(process_id), INCLUDE_TREE if include else EXCLUDE_TREE))
    variant = PropVariant()
    variant.vt = VT_BLOB
    variant.blob.cbSize = sizeof(params)
    variant.blob.pBlobData = ctypes.addressof(params)
    handler = _Handler()
    _KEEP.append((handler, params, variant))
    operation = c_void_p()
    activate = _dll("Mmdevapi").ActivateAudioInterfaceAsync
    activate.restype = c_long
    activate.argtypes = [ctypes.c_wchar_p, POINTER(GUID), POINTER(PropVariant), c_void_p, POINTER(c_void_p)]
    _ok(activate(VAD_PROCESS_LOOPBACK, byref(IID_IAudioClient), byref(variant), handler.address, byref(operation)),
        "Asking Windows for per-program sound")
    try:
        if not handler.done.wait(5):
            raise LoopbackError("Windows did not answer the request for per-program sound")
        result, client = c_long(0), c_void_p()
        _ok(_method(operation.value, 3, POINTER(c_long), POINTER(c_void_p))(byref(result), byref(client)),
            "Reading Windows' answer")
        _ok(result.value, "Per-program sound")
        if not client.value:
            raise LoopbackError("Windows gave no sound client")
        return client.value
    finally:
        _release(operation.value)


class Capture:
    """Records one program's sound (include=True) or everything but that program's (include=False), with the
    programs it started. Call com_ready() on the thread first."""

    def __init__(self, process_id, include):
        self.kernel32 = _dll("kernel32")
        self.client = self.capture = None
        self.event = None
        fmt = WaveFormatEx(1, CHANNELS, RATE, RATE * FRAME_BYTES, FRAME_BYTES, 16, 0)       # 16-bit PCM
        problem = None
        for flags, buffer in ((LOOPBACK | EVENTCALLBACK | AUTOCONVERTPCM | SRC_DEFAULT_QUALITY, 2_000_000),
                              (LOOPBACK | EVENTCALLBACK | AUTOCONVERTPCM, 2_000_000),
                              (LOOPBACK | EVENTCALLBACK | AUTOCONVERTPCM, 0)):          # as Microsoft's sample
            client = _activate(process_id, include)
            hr = _method(client, 3, c_int, c_uint32, c_int64, c_int64, POINTER(WaveFormatEx), c_void_p)(
                SHARED, flags, buffer, 0, byref(fmt), None)
            if hr >= 0:
                self.client = client
                break
            _release(client)
            problem = f"Setting up per-program sound failed (0x{hr & 0xFFFFFFFF:08X})"
        if self.client is None:
            raise LoopbackError(problem)
        try:
            self.kernel32.CreateEventW.restype = c_void_p
            self.event = self.kernel32.CreateEventW(None, False, False, None)
            _ok(_method(self.client, 13, c_void_p)(self.event), "Setting up its wake-up")
            out = c_void_p()
            _ok(_method(self.client, 14, POINTER(GUID), POINTER(c_void_p))(byref(IID_IAudioCaptureClient), byref(out)),
                "Getting the capture client")
            self.capture = out.value
            _ok(_method(self.client, 10)(), "Starting the capture")
        except Exception:
            self.close()
            raise
        self.get_buffer = _method(self.capture, 3, POINTER(c_void_p), POINTER(c_uint32), POINTER(c_uint32),
                                  POINTER(c_uint64), POINTER(c_uint64))
        self.release_buffer = _method(self.capture, 4, c_uint32)
        self.next_size = _method(self.capture, 5, POINTER(c_uint32))
        self.kernel32.WaitForSingleObject.argtypes = [c_void_p, c_uint32]

    def read(self, timeout=0.02):
        """Everything recorded since the last read, as bytes (b"" when nothing came within the timeout)."""
        self.kernel32.WaitForSingleObject(self.event, int(timeout * 1000))
        parts = []
        size = c_uint32(0)
        while True:
            _ok(self.next_size(byref(size)), "Reading the sound")
            if size.value == 0:
                break
            data, frames, flags = c_void_p(), c_uint32(0), c_uint32(0)
            _ok(self.get_buffer(byref(data), byref(frames), byref(flags), None, None), "Reading the sound")
            n = frames.value * FRAME_BYTES
            if flags.value & SILENT or not data.value:
                parts.append(bytes(n))
            else:
                parts.append(ctypes.string_at(data.value, n))
            _ok(self.release_buffer(frames.value), "Reading the sound")
        return b"".join(parts)

    def close(self):
        if self.client:
            try:
                _method(self.client, 11)()                  # Stop
            except Exception:
                pass
        for obj in (self.capture, self.client):
            try:
                _release(obj)
            except Exception:
                pass
        self.capture = self.client = None
        if self.event:
            self.kernel32.CloseHandle(c_void_p(self.event))
            self.event = None


def processes():
    """[(process number, parent's number, program file name)] for every running process."""
    k = _dll("kernel32")
    k.CreateToolhelp32Snapshot.restype = c_void_p
    snap = k.CreateToolhelp32Snapshot(0x2, 0)                 # TH32CS_SNAPPROCESS
    if not snap or snap == c_void_p(-1).value:
        return []
    found = []
    try:
        entry = ProcessEntry()
        entry.dwSize = sizeof(ProcessEntry)
        more = k.Process32FirstW(c_void_p(snap), byref(entry))
        while more:
            found.append((int(entry.th32ProcessID), int(entry.th32ParentProcessID), str(entry.szExeFile)))
            more = k.Process32NextW(c_void_p(snap), byref(entry))
    finally:
        k.CloseHandle(c_void_p(snap))
    return found


def find_process(exe, listing=None):
    """The process number of the running program with this file name (for example "game.exe"), or None.
    When it runs as several processes, the first of them (the one the others were started from)."""
    exe = str(exe or "").strip().lower()
    if not exe:
        return None
    every = processes() if listing is None else listing
    mine = [(pid, parent) for pid, parent, name in every if name.lower() == exe]
    ids = {pid for pid, _ in mine}
    roots = [pid for pid, parent in mine if parent not in ids]
    return (roots or [pid for pid, _ in mine] or [None])[0]
