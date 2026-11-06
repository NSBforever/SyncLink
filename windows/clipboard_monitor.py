"""Native Windows clipboard access (ctypes, no pywin32) and a monitor thread.

All clipboard I/O happens on one thread, so a pending local copy is always read *before* a
remote write lands, and the write's sequence number is remembered to suppress echo loops.
"""
import asyncio
import ctypes
import io
import logging
import queue
import threading
import time
from concurrent.futures import Future
from contextlib import contextmanager
from ctypes import wintypes

from backend import config

log = logging.getLogger("synclink")

CF_BITMAP, CF_DIB, CF_UNICODETEXT = 2, 8, 13
GMEM_MOVEABLE = 0x0002
HWND_MESSAGE = wintypes.HWND(-3)

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


def _fn(f, res, *args):
    f.restype, f.argtypes = res, list(args)
    return f


GetSeq = _fn(user32.GetClipboardSequenceNumber, wintypes.DWORD)
OpenClipboard = _fn(user32.OpenClipboard, wintypes.BOOL, wintypes.HWND)
CloseClipboard = _fn(user32.CloseClipboard, wintypes.BOOL)
EmptyClipboard = _fn(user32.EmptyClipboard, wintypes.BOOL)
GetClipboardData = _fn(user32.GetClipboardData, wintypes.HANDLE, wintypes.UINT)
SetClipboardData = _fn(user32.SetClipboardData, wintypes.HANDLE, wintypes.UINT, wintypes.HANDLE)
IsFormatAvailable = _fn(user32.IsClipboardFormatAvailable, wintypes.BOOL, wintypes.UINT)
RegisterFormat = _fn(user32.RegisterClipboardFormatW, wintypes.UINT, wintypes.LPCWSTR)
CreateWindowEx = _fn(user32.CreateWindowExW, wintypes.HWND, wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                     ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID)
DestroyWindow = _fn(user32.DestroyWindow, wintypes.BOOL, wintypes.HWND)
GlobalAlloc = _fn(kernel32.GlobalAlloc, wintypes.HGLOBAL, wintypes.UINT, ctypes.c_size_t)
GlobalLock = _fn(kernel32.GlobalLock, ctypes.c_void_p, wintypes.HGLOBAL)
GlobalUnlock = _fn(kernel32.GlobalUnlock, wintypes.BOOL, wintypes.HGLOBAL)
GlobalSize = _fn(kernel32.GlobalSize, ctypes.c_size_t, wintypes.HGLOBAL)
GlobalFree = _fn(kernel32.GlobalFree, wintypes.HGLOBAL, wintypes.HGLOBAL)

CF_PNG = RegisterFormat("PNG")
# Password managers mark secrets with these; a clipboard sync tool must not ship them to a phone.
CF_EXCLUDE = [RegisterFormat("ExcludeClipboardContentFromMonitorProcessing"), RegisterFormat("Clipboard Viewer Ignore")]
CF_FLAGS = [RegisterFormat("CanUploadToCloudClipboard"), RegisterFormat("CanIncludeInClipboardHistory")]


@contextmanager
def opened(hwnd=None):
    for _ in range(25):  # another app may hold the clipboard for a moment
        if OpenClipboard(hwnd):
            break
        time.sleep(0.02)
    else:
        raise OSError("clipboard is busy")
    try:
        yield
    finally:
        CloseClipboard()


@contextmanager
def writing():
    """Open the clipboard for writing with a throwaway owner window.
    Writes need an owner window, but an owner that lingers without pumping messages makes every
    other app's next copy stall (Windows sends it WM_DESTROYCLIPBOARD). Destroying it right away
    leaves the data on the clipboard with no owner to notify."""
    hwnd = CreateWindowEx(0, "STATIC", None, 0, 0, 0, 0, 0, HWND_MESSAGE, None, None, None)
    try:
        with opened(hwnd):
            EmptyClipboard()
            yield
    finally:
        DestroyWindow(hwnd)


def _get(fmt: int) -> bytes | None:
    h = GetClipboardData(fmt)
    if not h:
        return None
    p = GlobalLock(h)
    if not p:
        return None
    try:
        return ctypes.string_at(p, GlobalSize(h))
    finally:
        GlobalUnlock(h)


def _set(fmt: int, data: bytes) -> None:
    h = GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not h:
        raise MemoryError("GlobalAlloc failed")
    p = GlobalLock(h)
    ctypes.memmove(p, data, len(data))
    GlobalUnlock(h)
    if not SetClipboardData(fmt, h):
        GlobalFree(h)  # ownership only passes to Windows on success
        raise ctypes.WinError(ctypes.get_last_error())


def _is_sensitive() -> bool:
    if any(IsFormatAvailable(f) for f in CF_EXCLUDE):
        return True
    for f in CF_FLAGS:
        if IsFormatAvailable(f):
            raw = _get(f)
            if raw and len(raw) >= 4 and int.from_bytes(raw[:4], "little") == 0:
                return True
    return False


def read_clipboard(images: bool = True, max_chars: int = config.MAX_TEXT_CHARS, max_image: int = config.MAX_IMAGE_BYTES):
    """Returns ("text", str) | ("image", png_bytes) | ("skipped", reason) | None."""
    with opened():
        if _is_sensitive():
            return ("skipped", "sensitive")
        if IsFormatAvailable(CF_UNICODETEXT):
            h = GetClipboardData(CF_UNICODETEXT)
            size = GlobalSize(h) if h else 0
            if size // 2 > max_chars + 1:
                return ("skipped", "too_large")
            raw = _get(CF_UNICODETEXT) or b""
            text = raw.decode("utf-16-le", "replace").split("\0", 1)[0]
            return ("text", text) if text else None
        has_image = images and any(IsFormatAvailable(f) for f in (CF_PNG, CF_DIB, CF_BITMAP))
    if not has_image:
        return None
    from PIL import Image, ImageGrab
    img = ImageGrab.grabclipboard()  # opens the clipboard itself, so outside our `opened()`
    if not isinstance(img, Image.Image):  # e.g. a list of copied files: not synced
        return None
    buf = io.BytesIO()
    img.save(buf, "PNG", compress_level=3)
    data = buf.getvalue()
    return ("image", data) if len(data) <= max_image else ("skipped", "too_large")


def write_text(text: str) -> None:
    with writing():
        _set(CF_UNICODETEXT, (text + "\0").encode("utf-16-le", "surrogatepass"))


def write_image(data: bytes) -> None:
    from PIL import Image, ImageOps
    with Image.open(io.BytesIO(data)) as img:
        rgba = ImageOps.exif_transpose(img).convert("RGBA")
    png, bmp = io.BytesIO(), io.BytesIO()
    rgba.save(png, "PNG", compress_level=3)
    rgba.convert("RGB").save(bmp, "BMP")
    with writing():
        _set(CF_DIB, bmp.getvalue()[14:])  # a DIB is a .bmp without its 14-byte file header
        _set(CF_PNG, png.getvalue())       # keeps transparency for apps that read PNG


class ClipboardMonitor:
    # ponytail: polls GetClipboardSequenceNumber (a cheap counter read, no clipboard open) every 250 ms.
    # Switch to AddClipboardFormatListener + a message loop if sub-250 ms latency ever matters.
    def __init__(self, interval: float = config.POLL_INTERVAL):
        self.interval = interval
        self._jobs: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last = 0
        self._failed = None
        self.settings: dict = {}

    def start(self, on_change, settings: dict) -> None:
        self._on_change, self.settings = on_change, settings
        self._thread = threading.Thread(target=self._run, name="clipboard-monitor", daemon=True)
        self._thread.start()

    @property
    def alive(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def stop(self) -> None:
        self._stop.set()
        self._jobs.put(None)
        if self._thread:
            self._thread.join(timeout=2)

    def _run(self) -> None:
        self._last = GetSeq()  # whatever was copied before launch is not pushed
        while not self._stop.is_set():
            try:
                job = self._jobs.get(timeout=self.interval)
            except queue.Empty:
                job = None
            try:
                self._poll()
            except Exception as e:  # e.g. another app holds the clipboard: retried on the next poll
                if self._failed != GetSeq():
                    self._failed = GetSeq()
                    log.warning("clipboard read failed (%s); retrying", type(e).__name__)
            if job:
                fn, fut = job
                if fut.set_running_or_notify_cancel():
                    try:
                        fut.set_result(fn())
                    except Exception as e:
                        fut.set_exception(e)

    def _poll(self) -> None:
        seq = GetSeq()
        if seq == self._last:
            return
        if not self.settings.get("auto_sync", True):
            self._last = seq
            return
        content = read_clipboard(images=self.settings.get("images", True))  # raises if the clipboard is busy
        self._last = seq  # only once read, so a busy clipboard never drops a copy
        if content:
            self._on_change(*content, seq)

    def _submit(self, fn) -> Future:
        fut: Future = Future()
        self._jobs.put((fn, fut))
        return fut

    async def write(self, kind: str, payload) -> int:
        """Puts content on the Windows clipboard; returns the new sequence number (which the monitor will ignore)."""
        def job():
            (write_text if kind == "text" else write_image)(payload)
            self._last = GetSeq()
            return self._last
        return await asyncio.wrap_future(self._submit(job))

    async def read_now(self):
        """Manual "send clipboard now": returns (kind, payload, seq) or None."""
        def job():
            content = read_clipboard(images=self.settings.get("images", True))
            return (*content, GetSeq()) if content else None
        return await asyncio.wrap_future(self._submit(job))
