# SyncLink: one clipboard, two worlds

Cross-device clipboard between a Windows 10/11 PC and an iPhone or Android phone, over your own Wi-Fi.
No iPhone app, no cloud, no account. Pair once by scanning a QR code.

## Start

```
start.bat
```

First run creates `.venv`, installs dependencies and turns on *Start with Windows*. From then on the
SyncLink engine runs in the background (tray icon, no window) from every sign-in, whether or not any
browser is open. The dashboard at `http://localhost:8765/desktop` is optional. Scan the QR code with the iPhone Camera, tap the Safari banner, tap
**Pair this iPhone**. Details: [docs/INSTALLATION.md](docs/INSTALLATION.md).

## What happens automatically, and what takes a tap

| Direction | Automatic | Needs you |
|---|---|---|
| Windows → iPhone | SyncLink sees every Windows copy (text and images) and pushes it to the open SyncLink page in ~0.2 s | One tap on **Copy to iPhone** (iOS only lets a web page write the clipboard inside a tap). Images: touch and hold → Copy / Save. |
| iPhone → Windows | Content lands on the Windows clipboard the moment it arrives, so **Ctrl+V just works** | Touch and hold the paste box → **Paste** (sends instantly), or **Send photo**, or run the "Send to PC" Shortcut (one gesture with Back Tap / Action Button). |
| Background | The Windows side runs all the time in the tray | iOS suspends web pages in the background. Shortcuts work without opening the page; nothing on iOS can watch the clipboard by itself. See [docs/IOS_LIMITATIONS.md](docs/IOS_LIMITATIONS.md). |

## Layout

```
backend/    FastAPI app: pairing, auth, sync engine, WebSockets
  main.py               routes + guards (create_app)
  clipboard_sync.py     the sync engine (ordering, dedupe, loop prevention, history)
  pairing.py            single-use expiring codes, QR matrix, LAN address
  security.py           tokens, LAN-only / Host / Origin checks, headers
  store.py              paired devices + settings (token hashes only)
  websocket_manager.py  live phone and dashboard sockets
  config.py             limits and env overrides
windows/    native side
  clipboard_monitor.py  Win32 clipboard via ctypes + monitor thread
  launcher.py           the background engine: single instance, supervisor, start/stop/restart
  tray.py               tray icon: live status + controls, clean Windows sign-out handling
  autostart.py          "Start with Windows" (HKCU Run key; on by default after start.bat's first run)
frontend/   no-framework HTML/CSS/JS: desktop dashboard + iPhone web app
shortcuts/  Apple Shortcuts recipes
tests/      pytest: pairing, security, sync (fake clipboard) + real Win32 clipboard tests
docs/       ARCHITECTURE, INSTALLATION, IOS_LIMITATIONS
```

## Tests

```
.venv\Scripts\python.exe -m pytest -q
```

`tests/test_windows_clipboard.py` uses the real Windows clipboard (it restores your text afterwards).


## Privacy & security

- Clipboard data stays on your local network and in memory. Nothing is written to disk, uploaded, or sent to any third party.
- No account, no cloud. Only paired devices can exchange content; pairing uses single-use, expiring codes.
- Password-manager copies marked secret are never synced, and clipboard contents are never logged.
- The server binds to your LAN only (never the public internet) and checks the origin/host of every request.

## Limitations

iOS and Android do not let a web page read the clipboard in the background, so sending *from* the phone is
always one tap (Paste, or an optional Shortcut). See [docs/IOS_LIMITATIONS.md](docs/IOS_LIMITATIONS.md).
Traffic on the LAN is plain HTTP, so use SyncLink on networks you trust.

## License

MIT (see [LICENSE](LICENSE)). Bundled fonts are under the SIL Open Font License 1.1
(see [frontend/fonts/LICENSES.md](frontend/fonts/LICENSES.md)).

> Note: "SyncLink" is a name already used by existing software/trademarks. Fine as a personal project;
> pick a different name before publishing it as a product.