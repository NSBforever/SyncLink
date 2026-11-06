"""SyncLink background engine: local server + clipboard monitor + tray icon. One per Windows user.

    pythonw windows/launcher.py [--no-browser] [--no-tray]

Runs on its own: the dashboard and the iPhone page are only clients. A supervisor restarts the
engine if a thread dies, and a named mutex keeps it to a single instance.
"""
import argparse
import ctypes
import logging
import signal
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from ctypes import wintypes
from logging.handlers import RotatingFileHandler
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import uvicorn  # noqa: E402

from backend import config  # noqa: E402
from backend.main import create_app  # noqa: E402
from windows import autostart  # noqa: E402

log = logging.getLogger("synclink")
CREATE_NO_WINDOW = 0x08000000
ERROR_ALREADY_EXISTS = 183
DASHBOARD = f"http://localhost:{config.PORT}/desktop"


def setup_logging() -> None:
    # Clipboard content is never logged anywhere; this file holds only status and errors.
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [RotatingFileHandler(config.DATA_DIR / "synclink.log", maxBytes=256_000, backupCount=1, encoding="utf-8")]
    if sys.stderr:  # pythonw has no console
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", handlers=handlers)
    # A crash in a worker thread would otherwise vanish into a console nobody can see.
    threading.excepthook = lambda a: log.error("Unhandled error in thread %s", a.thread.name if a.thread else "?",
                                               exc_info=(a.exc_type, a.exc_value, a.exc_traceback))


def single_instance():
    """Returns a mutex handle, or None if SyncLink already runs for this user."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = wintypes.HANDLE
    k32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    handle = k32.CreateMutexW(None, False, f"Local\\SyncLink-{config.PORT}")
    return None if ctypes.get_last_error() == ERROR_ALREADY_EXISTS else handle


def port_busy(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


class Engine:
    """The local service (FastAPI + WebSockets + clipboard monitor) in a thread, so it can be
    started, stopped, restarted and supervised while the tray icon stays up."""

    def __init__(self):
        self.app = self.server = self.thread = None
        self.wanted = False            # what the user asked for: Start (True) or Stop (False)
        self.error: str | None = None
        self.failures = 0
        self._next_try = 0.0
        self._lock = threading.RLock()

    def alive(self) -> bool:
        if not (self.thread and self.thread.is_alive() and self.server and self.server.started):
            return False
        return getattr(self.app.state.hub.clipboard, "alive", True)

    def start(self) -> bool:
        with self._lock:
            self.wanted = True
            if self.alive():
                return True
            self._shutdown()
            if port_busy(config.PORT):
                return self._fail(f"Port {config.PORT} is used by another program")
            try:
                app = create_app()
            except Exception:
                log.exception("Could not create the SyncLink service")
                return self._fail("SyncLink could not start (see synclink.log)")
            server = uvicorn.Server(uvicorn.Config(
                app, host=config.BIND, port=config.PORT, log_config=None, access_log=False,
                ws_ping_interval=10, ws_ping_timeout=10, ws_max_size=64 * 1024, timeout_graceful_shutdown=2,
            ))
            thread = threading.Thread(target=server.run, name="server", daemon=True)
            thread.start()
            for _ in range(100):
                if server.started or not thread.is_alive():
                    break
                time.sleep(0.1)
            self.app, self.server, self.thread = app, server, thread
            if not server.started:
                self._shutdown()
                return self._fail("The local service failed to start (see synclink.log)")
            self.error, self.failures = None, 0
            log.info("Sync engine running. Dashboard: %s  Phone address: http://%s:%s", DASHBOARD, app.state.hub.ip or "?", config.PORT)
            return True

    def stop(self) -> None:
        with self._lock:
            self.wanted = False
            self.error = None
            self._shutdown()
            log.info("Sync engine stopped")

    def restart(self) -> bool:
        with self._lock:
            self._shutdown()
            return self.start()

    def _shutdown(self) -> None:
        if self.server:
            self.server.should_exit = True
        if self.thread:
            self.thread.join(timeout=6)
        self.app = self.server = self.thread = None

    def _fail(self, message: str) -> bool:
        self.error = message
        self.failures += 1
        self._next_try = time.time() + min(60, 5 * 2 ** (self.failures - 1))
        log.error("%s (retry %d)", message, self.failures)
        return False

    def supervise(self) -> None:
        """Called every couple of seconds: restarts a crashed engine, with backoff."""
        if not self.wanted or self.alive() or time.time() < self._next_try:
            return
        if self.thread and not self.error:
            log.error("Sync engine stopped unexpectedly; restarting")
        self.start()

    def status(self) -> tuple[str, str]:
        """Honest state for the tray: running / connected / disconnected / reconnecting / error / stopped."""
        with self._lock:
            if not self.wanted:
                return "stopped", "Sync is stopped"
            if self.error:
                return "error", self.error
            if not self.alive():
                return "reconnecting", "Restarting the sync engine"
            hub = self.app.state.hub
        if not hub.ip:
            return "reconnecting", "Waiting for a Wi-Fi network"
        devices = list(hub.store.devices.values())
        live = [d.name for d in devices if hub.conns.connected_since(d.id)]
        if live:
            return "connected", ", ".join(live)
        if devices:
            return "disconnected", "No iPhone page open (engine running)"
        return "running", "Waiting to pair an iPhone"


def console_banner(engine: "Engine") -> None:
    ip = engine.app.state.hub.ip if engine.alive() else None
    line = "=" * 56
    print("\n" + line, flush=True)
    print("  SyncLink is running (console mode)", flush=True)
    print(f"  Dashboard on this PC : {DASHBOARD}", flush=True)
    print(f"  Phone address (Wi-Fi): http://{ip or '<no network yet>'}:{config.PORT}", flush=True)
    print("  Logs stream below. Press Ctrl+C to stop.", flush=True)
    print(line + "\n", flush=True)


def watch(engine: Engine, on_change, stop: threading.Event) -> None:
    last = None
    while not stop.wait(2):
        try:
            engine.supervise()
            state = engine.status()
        except Exception:
            log.exception("Supervisor error")
            continue
        if state != last:
            log.info("Status: %s (%s)", *state)
            last = state
            on_change(*state)


def main() -> int:
    p = argparse.ArgumentParser(description="SyncLink: one clipboard, two worlds.")
    p.add_argument("--no-tray", action="store_true", help="run in this console instead of the system tray")
    p.add_argument("--no-browser", action="store_true", help="don't open the dashboard on start")
    args = p.parse_args()

    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        # Re-launch as python.exe with no console window, so every way of starting SyncLink
        # (start.bat, sign-in, --console) is the same program for Windows Firewall to allow once.
        subprocess.Popen([str(exe.with_name("python.exe")), str(Path(__file__).resolve()), *sys.argv[1:]],
                         creationflags=CREATE_NO_WINDOW, close_fds=True)
        return 0

    setup_logging()
    mutex = single_instance()  # noqa: F841 (held for the life of the process)
    if not mutex:
        if args.no_tray:
            print(f"[SyncLink] Already running on port {config.PORT} (tray icon or another terminal). "
                  "Quit that instance first, then run start.bat --console again.", flush=True)
        else:
            log.info("SyncLink is already running")
        if not args.no_browser:
            webbrowser.open(DASHBOARD)
        return 0

    if autostart.is_enabled():
        autostart.set_enabled(True)  # refresh the sign-in command in case this folder moved

    engine = Engine()
    engine.start()
    if engine.alive() and not args.no_browser:
        webbrowser.open(DASHBOARD)

    stop = threading.Event()
    if args.no_tray:
        threading.Thread(target=watch, args=(engine, lambda *s: None, stop), name="supervisor", daemon=True).start()
        console_banner(engine)
        # Ctrl+C (SIGINT) and Ctrl+Break (SIGBREAK) both ask for a clean shutdown. A handler is cleaner
        # than relying on KeyboardInterrupt alone: on Windows a bare Event.wait() isn't interrupted by
        # signals, and SIGBREAK would otherwise kill the process without closing WebSockets and threads.
        for name in ("SIGINT", "SIGBREAK"):
            sig = getattr(signal, name, None)
            if sig is not None:
                signal.signal(sig, lambda *_: stop.set())
        try:
            while not stop.wait(0.4):
                pass
        except KeyboardInterrupt:  # fallback if the signal handler didn't take
            pass
        print("\n[SyncLink] Stopping. Closing connections and background threads...", flush=True)
    else:
        from windows.tray import Tray
        tray = Tray(engine, lambda: webbrowser.open(DASHBOARD))
        threading.Thread(target=watch, args=(engine, tray.show, stop), name="supervisor", daemon=True).start()
        tray.run()  # blocks until Exit or Windows ends the session
    stop.set()
    engine.stop()
    log.info("SyncLink exited")
    return 0


if __name__ == "__main__":
    sys.exit(main())
