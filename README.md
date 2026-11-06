<p align="center">
  <img src="docs/readme/hero.png" width="880" alt="SyncLink — one clipboard, two worlds">
</p>

<p align="center">
  <a href="#install">Install</a> ·
  <a href="#features">Features</a> ·
  <a href="#performance">Performance</a> ·
  <a href="#how-its-built">How it's built</a> ·
  <a href="#privacy--security">Privacy</a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Windows-10%20%7C%2011-0284C7?style=flat-square&logo=windows&logoColor=white" alt="Windows 10 | 11">
  <img src="https://img.shields.io/badge/status-working%20build-38BDF8?style=flat-square" alt="status">
  <img src="https://img.shields.io/badge/Python-3.10+-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/FastAPI-WebSockets-059669?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI + WebSockets">
  <img src="https://img.shields.io/badge/frontend-vanilla%20JS-A78BFA?style=flat-square" alt="Vanilla JS">
  <img src="https://img.shields.io/badge/tests-43%20passing-16a34a?style=flat-square" alt="43 tests passing">
  <img src="https://img.shields.io/badge/license-MIT-101426?style=flat-square" alt="MIT">
</p>

<p align="center">
  <img src="docs/readme/stats.png" width="880" alt="~0.2s copy to phone · 0 cloud servers · 0 accounts · 43 tests passing">
</p>

---

**SyncLink** gives your Windows PC and your phone one shared clipboard. Copy text or an image on the
PC and it's on your phone; copy on the phone and paste it on the PC with `Ctrl+V`. Everything travels
over your own Wi‑Fi — **no app to install on the phone, no cloud, no account**. You pair once by
scanning a QR code.

<p align="center">
  <img src="docs/readme/dashboard.png" width="840" alt="The SyncLink Windows dashboard">
</p>
<p align="center"><sub>The Windows dashboard — live connection, the shared clip, recent activity. <i>Shown with sample content.</i></sub></p>

<p align="center">
  <img src="docs/readme/phone.png" width="300" alt="The SyncLink phone page">
</p>
<p align="center"><sub>The phone page (iPhone or Android) — just a web page in the browser, nothing installed.</sub></p>

## Install

**Requirements:** Windows 10/11 with Python 3.10+, and a phone on the **same Wi‑Fi** as the PC (or the
PC joined to the phone's hotspot).

```bat
start.bat
```

First run creates a private virtual environment, installs the dependencies, and turns on *Start with
Windows*. After that the engine runs in the background from every sign‑in (a tray icon, no window), so
it's ready whenever you are. The dashboard at `http://localhost:8765/desktop` is optional.

**Pair your phone:** open the dashboard, scan the QR code with the phone's camera, open the link, and
tap **Pair this phone**. Full guide: [docs/INSTALLATION.md](docs/INSTALLATION.md).

To run it in a terminal and watch the logs instead:

```bat
start.bat --console
```

Press `Ctrl+C` to stop it cleanly.

## Features

| | |
|---|---|
| **PC → phone, instantly** | Copy on Windows and it appears on the open phone page in about 0.2 s. One tap to put it on the phone's clipboard. |
| **Phone → PC** | Touch‑and‑hold → Paste (or the one‑tap **Paste** button where the browser allows it), then `Ctrl+V` on Windows. |
| **Text and images** | PNG, JPEG, GIF and WebP up to 20 MB, both directions. |
| **iPhone *and* Android** | The phone page adapts its wording and setup steps to whichever you open it on. |
| **Pair once** | A scanned QR code keeps the phone paired across refreshes, reconnections and PC restarts. |
| **Honest status** | The dashboard shows the real connection state — live, standby, or reconnecting — never a fake indicator. |
| **Background engine** | Runs in the tray; closing the dashboard or your browser never stops syncing. |
| **Optional Shortcuts** | Apple Shortcuts / Android HTTP Shortcuts can send or fetch the clipboard without opening the page. |

## Performance

- **PC → phone:** ~0.2 s over local Wi‑Fi (measured end to end).
- **Phone → PC:** ~20 ms round trip.
- Clipboard changes are detected by polling a cheap Windows sequence counter (no busy‑reading), and
  duplicates are de‑duplicated by content hash so nothing is sent twice.
- Large clips are handled safely: up to 1,000,000 characters of text and 20 MB images.

## How it's built

```
 Phone (Safari / Chrome)                    Windows PC (one background process)
 ┌───────────────────────┐   Wi-Fi (LAN)   ┌──────────────────────────────────────┐
 │ web page  ── HTTP ─────┼────────────────▶│ FastAPI + Uvicorn ─▶ sync engine     │
 │           ◀─ WebSocket─┼─────────────────┤ /ws  ◀── live push ──────────┐       │
 └───────────────────────┘                 │ clipboard monitor ◀▶ Win32 clipboard │
                                           │ dashboard ◀─ /ws/admin (localhost)   │
                                           └──────────────────────────────────────┘
```

- **Backend:** Python — **FastAPI + Uvicorn** (HTTP + WebSockets), **qrcode** for pairing, **Pillow**
  for images, **pystray** for the tray. The clipboard is read/written through the native Win32 API
  (`ctypes`), and the whole thing runs as one supervised background process. No database.
- **Frontend:** plain **HTML / CSS / JavaScript**, no framework — a desktop dashboard and a
  mobile‑first phone page.
- Details in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

```
backend/    FastAPI app, sync engine, pairing, security, storage, WebSockets
windows/    Win32 clipboard engine, background launcher, tray, autostart
frontend/   no-framework dashboard + phone page
tests/      pytest suite (pairing, security, sync, lifecycle, frontend)
docs/       ARCHITECTURE · INSTALLATION · IOS_LIMITATIONS
```

## Privacy & security

- Clipboard data stays on your local network and in memory. **Nothing is written to disk, uploaded, or
  sent to a third party.**
- No account, no cloud. Only paired devices can exchange content; pairing uses single‑use, expiring codes.
- Password‑manager copies marked secret are never synced, and clipboard contents are never logged.
- The server binds to your LAN only (never the public internet) and checks the origin and host of every
  request.

## Limitations

iOS and Android don't let a web page read the clipboard in the background, so sending *from* the phone
is always one tap (Paste, or an optional Shortcut). Traffic on the LAN is plain HTTP, so use SyncLink on
networks you trust. See [docs/IOS_LIMITATIONS.md](docs/IOS_LIMITATIONS.md).

## Tests

```bat
.venv\Scripts\python.exe -m pytest -q
```

`tests/test_windows_clipboard.py` uses the real Windows clipboard (and restores your text afterwards).

## License

MIT — see [LICENSE](LICENSE). Bundled fonts are under the SIL Open Font License 1.1
([frontend/fonts/LICENSES.md](frontend/fonts/LICENSES.md)).

> **Name note:** "SyncLink" is already used by existing software/trademarks. Fine as a personal project;
> pick a different name before publishing it as a product.
