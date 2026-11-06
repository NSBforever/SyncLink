"""Real Windows clipboard tests (no fakes). They borrow the clipboard and put your text back afterwards."""
import asyncio
import ctypes
import subprocess
import sys
import time
import uuid

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="needs the Windows clipboard")

if sys.platform == "win32":
    from ctypes import wintypes

    from backend.clipboard_sync import inspect_image
    from windows import clipboard_monitor as cm

from conftest import png

PS = ["powershell", "-NoProfile", "-NonInteractive", "-Command"]


def ps(script: str) -> str:
    out = subprocess.run(PS + ["[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + script], capture_output=True, timeout=30)
    return out.stdout.decode("utf-8").rstrip("\r\n")


@pytest.fixture(scope="module", autouse=True)
def restore_user_clipboard():
    try:
        saved = cm.read_clipboard(images=False)
    except OSError:
        saved = None
    yield
    if saved and saved[0] == "text":
        cm.write_text(saved[1])


@pytest.fixture
def monitor():
    events = []
    m = cm.ClipboardMonitor(interval=0.05)
    m.start(lambda *a: events.append(a), {"auto_sync": True, "images": True})
    time.sleep(0.2)
    yield m, events
    m.stop()


def wait_for(events, pred, timeout=4.0):
    end = time.time() + timeout
    while time.time() < end:
        for e in list(events):
            if pred(e):
                return e
        time.sleep(0.02)
    return None


def test_copy_in_another_app_is_detected(monitor):  # TEST 1, real clipboard
    m, events = monitor
    value = f"synclink-external-{uuid.uuid4().hex[:8]}"
    ps(f"Set-Clipboard -Value '{value}'")
    assert wait_for(events, lambda e: e[:2] == ("text", value)), events


def test_write_reaches_other_apps_and_ctrl_v(monitor):  # TEST 2 + 3, real clipboard
    m, events = monitor
    text = "héllo from iPhone ✨ — SyncLink\nline two"
    asyncio.run(m.write("text", text))
    assert ps("Get-Clipboard -Raw").replace("\r\n", "\n") == text  # another process reads it
    # Ctrl+V in a standard Windows text box is WM_PASTE; do exactly that in a real EDIT control.
    edit = cm.CreateWindowEx(0, "EDIT", "", 0x0004 | 0x0040, 0, 0, 300, 100, None, None, None, None)  # ES_MULTILINE|ES_AUTOVSCROLL
    send = ctypes.windll.user32.SendMessageW
    send.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    send(edit, 0x0302, 0, 0)  # WM_PASTE
    buf = ctypes.create_unicode_buffer(1000)
    ctypes.windll.user32.GetWindowTextW(wintypes.HWND(edit), buf, 1000)
    cm.DestroyWindow(edit)
    assert buf.value.replace("\r\n", "\n") == text
    time.sleep(0.3)
    assert not [e for e in events if e[:2] == ("text", text)], "our own write must not echo back"


def test_synclink_never_lingers_as_clipboard_owner(monitor):
    # Regression: a lingering owner window that doesn't pump messages stalls other apps' next copy.
    m, _ = monitor
    asyncio.run(m.write("text", "owner check"))
    get_owner = ctypes.windll.user32.GetClipboardOwner
    get_owner.restype = wintypes.HWND
    assert not get_owner()
    t0 = time.perf_counter()
    cm.write_text("next copy by another app")
    assert time.perf_counter() - t0 < 0.5


def test_copy_made_while_clipboard_is_busy_is_not_lost(monitor):
    # Regression: the change used to be marked as seen before reading, so a busy clipboard dropped it.
    m, events = monitor
    value = f"held-open-{uuid.uuid4().hex[:8]}"
    with cm.writing():
        cm._set(cm.CF_UNICODETEXT, (value + "\0").encode("utf-16-le"))
        time.sleep(1.0)  # keep it open: the monitor's reads fail for a while
    assert wait_for(events, lambda e: e[:2] == ("text", value)), events


def test_password_manager_copies_are_skipped(monitor):
    m, events = monitor
    with cm.writing():
        cm._set(cm.CF_UNICODETEXT, "p@ssw0rd!\0".encode("utf-16-le"))
        cm._set(cm.CF_EXCLUDE[0], b"\0\0\0\0")
    assert wait_for(events, lambda e: e[:2] == ("skipped", "sensitive"))
    assert not [e for e in events if e[0] == "text"]


def test_oversized_text_is_skipped(monitor):
    m, events = monitor
    cm.write_text("z" * (cm.config.MAX_TEXT_CHARS + 5))
    assert wait_for(events, lambda e: e[:2] == ("skipped", "too_large"))


def test_images_roundtrip(monitor):  # TEST 11, real clipboard
    m, events = monitor
    img = png((56, 189, 248), (120, 80))
    asyncio.run(m.write("image", img))
    assert ps("Add-Type -AssemblyName System.Windows.Forms; [Windows.Forms.Clipboard]::ContainsImage()") == "True"
    kind, data = cm.read_clipboard()
    assert kind == "image" and inspect_image(data)[0] == inspect_image(img)[0]
    other = png((167, 139, 250), (64, 64))
    cm.write_image(other)  # an image copied by some other app
    hit = wait_for(events, lambda e: e[0] == "image")
    assert hit and inspect_image(hit[1])[0] == inspect_image(other)[0]
