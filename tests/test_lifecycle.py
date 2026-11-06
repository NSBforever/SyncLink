"""The background engine's lifecycle: start / stop / restart / crash recovery / single instance,
the tray's Windows-shutdown handling, the heartbeat, and safe state persistence."""
import ctypes
import socket
import sys
import threading
import time

import pytest

from backend.store import Store
from conftest import LAN, WS, pair

win = pytest.mark.skipif(sys.platform != "win32", reason="Windows engine")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def engine(tmp_path, monkeypatch):
    from backend import config
    from windows import launcher
    port = free_port()
    monkeypatch.setattr(config, "PORT", port)
    monkeypatch.setattr(config, "BIND", "127.0.0.1")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    e = launcher.Engine()
    yield e, port
    e.stop()


def up(port) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


@win
def test_engine_start_stop_restart(engine):
    e, port = engine
    assert e.start() and up(port)
    assert e.status() == ("running", "Waiting to pair an iPhone")
    e.stop()
    assert not up(port) and e.status()[0] == "stopped"
    assert e.start() and up(port)
    first = e.thread
    assert e.restart() and up(port) and e.thread is not first


@win
def test_engine_recovers_from_a_crash(engine):
    e, port = engine
    e.start()
    e.server.should_exit = True  # the server thread dies without the engine being told
    e.thread.join(5)
    assert not e.alive() and e.status()[0] == "reconnecting"
    e.supervise()
    assert e.alive() and up(port)


@win
def test_engine_reports_port_conflict(engine):
    e, port = engine
    with socket.socket() as blocker:
        blocker.bind(("127.0.0.1", port))
        blocker.listen()
        assert not e.start()
        state, detail = e.status()
        assert state == "error" and str(port) in detail
    e._next_try = 0
    e.supervise()  # the other program went away: the supervisor recovers on its own
    assert e.alive()


@win
def test_single_instance(monkeypatch):
    from backend import config
    from windows import launcher
    monkeypatch.setattr(config, "PORT", free_port())
    first = launcher.single_instance()
    assert first
    assert launcher.single_instance() is None
    ctypes.windll.kernel32.CloseHandle(first)


@win
def test_tray_allows_windows_shutdown_and_stops_cleanly():
    from ctypes import wintypes

    from windows.tray import WM_ENDSESSION, WM_QUERYENDSESSION, Tray

    class FakeEngine:
        wanted, error, stopped = True, None, False
        def alive(self): return True
        def start(self): pass
        def restart(self): pass
        def stop(self): self.stopped = True

    eng = FakeEngine()
    tray = Tray(eng, lambda: None)
    t = threading.Thread(target=tray.run, daemon=True)  # the real tray window and message loop
    t.start()
    for _ in range(50):
        if tray.icon._hwnd:
            break
        time.sleep(0.1)
    send = ctypes.windll.user32.SendMessageW
    send.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    send.restype = ctypes.c_ssize_t
    tray.show("connected", "NSB")
    assert tray.icon.title == "SyncLink: Connected. NSB"
    assert send(tray.icon._hwnd, WM_QUERYENDSESSION, 0, 0) == 1  # pystray's default 0 would block shutdown
    send(tray.icon._hwnd, WM_ENDSESSION, 1, 0)  # Windows is signing out / restarting
    t.join(5)
    assert eng.stopped and not t.is_alive()


def test_heartbeat_pong(pc, phone):
    pair(pc, phone)
    with phone.websocket_connect(WS, headers={"origin": LAN}) as ws:
        assert ws.receive_json()["type"] == "hello"
        ws.send_text("ping")
        while (m := ws.receive_json())["type"] != "pong":
            pass


def test_corrupt_state_is_kept_not_overwritten(tmp_path):
    (tmp_path / "state.json").write_text("{ not json", "utf-8")
    s = Store(tmp_path)
    assert s.devices == {}
    kept = list(tmp_path.glob("state.corrupt-*.json"))
    assert len(kept) == 1 and kept[0].read_text("utf-8") == "{ not json"


def test_pairing_survives_engine_restart(tmp_path):
    s = Store(tmp_path)
    dev = s.add_device("NSB", "hash")
    again = Store(tmp_path)
    assert again.by_token("hash").id == dev.id
