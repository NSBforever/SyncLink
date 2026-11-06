# Installation

## Requirements

- Windows 10 or 11 with Python 3.10+ (`py -3 --version`). Get it from python.org if missing.
- An iPhone (Safari) or an Android phone (Chrome) on the **same Wi-Fi** as the PC, or the PC joined to the phone's hotspot. On Android, scan the code with the camera or Google Lens; the page adapts its wording and offers the HTTP Shortcuts recipe instead of Apple Shortcuts.

## 1. Start SyncLink on Windows

Double-click **`start.bat`**. On first run it creates `.venv`, installs `fastapi`, `uvicorn`,
`websockets`, `qrcode`, `pillow` and `pystray`, and turns on **Start with Windows**. Then:

- the SyncLink engine runs in the background with a tray icon (no window),
- the dashboard opens at `http://localhost:8765/desktop`. You can close it, or the whole browser, at any
  time; the engine keeps syncing.

`start.bat --console` runs it in a console window instead (Ctrl+C to stop).

### Automatic start at sign-in

"Start with Windows" adds `SyncLink` under `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`
(current user only, no administrator rights). At sign-in Windows runs
`.venv\Scripts\pythonw.exe windows\launcher.py --no-browser`: no console window, no browser tab, just the
tray icon. Turn it on or off from the tray menu, the dashboard's Settings, Task Manager → Startup apps, or:

```
.venv\Scripts\python.exe -m windows.autostart on|off|status
```

Each start refreshes the command, so if you move the SyncLink folder, start it once from the new place.

### Tray icon: status and controls

The dot on the icon and its tooltip show the engine state:

| State | Meaning |
|---|---|
| Connected (blue) | An iPhone SyncLink page is live |
| Disconnected (grey) | Engine running, but no iPhone page is open right now (iOS suspended it or it's closed) |
| Running (white) | Engine running, nothing paired yet |
| Reconnecting (lavender) | The PC has no Wi-Fi network yet, or the engine is restarting |
| Error (pink) | The engine couldn't run (for example, port 8765 is taken); it retries by itself |
| Stopped (no dot, dimmed) | You stopped sync |

Right-click menu: **Open dashboard**, **Start sync**, **Stop sync**, **Restart sync**, **Start with Windows**,
**Exit SyncLink**. Stop keeps the tray icon so you can start again; Exit ends the process until you run
start.bat or sign in again. Starting SyncLink twice just opens the dashboard: only one engine runs.

### Run it from a terminal (manual / developer mode)

For development, or to watch the server's logs live, run SyncLink in a terminal instead of the tray.
Open **Windows Terminal** or PowerShell, then:

```powershell
cd C:\Users\nagir\SyncLink
.\start.bat --console
```

This runs the real backend (FastAPI + Uvicorn + WebSockets + clipboard monitor + QR pairing) in **this
window**. It prints a banner with the dashboard and phone addresses, then streams logs, errors and
connection status (for example `Status: connected (iPhone)`) as they happen.

- **Stop it:** press **Ctrl+C** in that window. SyncLink shuts down gracefully — it closes WebSocket
  connections and background threads, releases port 8765, and exits. **Ctrl+Break** works the same way.
- **Only one instance runs at a time.** If the tray copy (or another terminal) is already running,
  `--console` prints `Already running on port 8765...` and does nothing. Quit that copy first: right-click
  the tray icon and choose **Exit SyncLink**, or close its terminal with Ctrl+C.
- **It won't disturb the tray setup.** Console mode and tray mode are the same program; your pairings,
  settings and "Start with Windows" are unchanged either way.
- Closing the terminal window (the X) also stops the server, though Ctrl+C is the clean way.

The normal tray launch is unchanged: double-click `start.bat` (or the desktop shortcut), or just sign in
to Windows.

### Windows Firewall (one time)

The first time, Windows may ask whether **Python** (`python.exe`) may accept connections. The engine
always runs as `python.exe`, so you answer this once. The iPhone can only connect if you allow it
**for the network type your Wi-Fi uses**:

- Check Settings → Network & internet → Wi-Fi → (your network). If it says **Public network**, either switch
  it to **Private network** (recommended for home Wi-Fi) or tick **Public networks** in the firewall prompt.
- SyncLink never changes firewall rules itself.

## 2. Pair the iPhone

1. Open the Camera and point it at the QR code on the dashboard.
2. Tap the Safari banner, check the PC name, tap **Pair this iPhone**.
3. The dashboard switches to the connected-device card.

Codes expire after 5 minutes and work once. Use **Regenerate QR** for a fresh one.

**Recommended:** on the iPhone page tap **Add to Home Screen**, follow the 3 steps, then open SyncLink from
the Home Screen once. It opens full-screen and stays paired. iOS deletes website data that hasn't been
used for a while; Home Screen apps are exempt.

## 3. Daily use

- **PC → iPhone:** copy on Windows. The SyncLink page on the iPhone updates live; tap **Copy to iPhone**.
- **iPhone → PC:** copy on the iPhone, open SyncLink, touch and hold the paste box → **Paste**. Then press
  Ctrl+V on Windows.
- **One gesture, page closed:** set up the Shortcuts in [`shortcuts/README.md`](../shortcuts/README.md) and put them on
  Back Tap or the Action Button.

### One-tap Paste button (optional)

Browsers only let a page read the clipboard over HTTPS, so on the plain local address the phone page uses the
paste box (touch and hold, then Paste). A **Paste from clipboard** button appears by itself wherever the
browser allows clipboard reading:

- **Android (Chrome):** open `chrome://flags`, find **Insecure origins treated as secure**, add the address the
  page shows (for example `http://172.20.10.6:8765`), set it to **Enabled**, tap **Relaunch**. The page shows
  this tip with the right address filled in. Redo it if the PC's address changes.
- **iPhone:** Safari has no such setting; it needs SyncLink served over HTTPS with a trusted certificate (not set up yet).

## Settings (dashboard → gear icon)

| Setting | Effect |
|---|---|
| Automatically sync Windows clipboard | Off = nothing is read from the Windows clipboard; a "Send clipboard now" button appears |
| Image sync | PNG/JPEG/GIF/WebP up to 20 MB, both directions |
| Show content previews | Snippets in activity lists (memory only) |
| Start with Windows | Adds/removes `HKCU\…\Run\SyncLink`. Only changed when you flip it |
| Clear clipboard activity | Empties history **and** forgets the content SyncLink is holding |
| Disconnect all devices | Revokes every pairing and Shortcut key |

## Configuration (environment variables)

| Variable | Default | Use |
|---|---|---|
| `SYNCLINK_PORT` | `8765` | Port |
| `SYNCLINK_IP` | auto | Force the address in the QR code (several network adapters) |
| `SYNCLINK_BIND` | `0.0.0.0` | `127.0.0.1` = this PC only (phones can't connect) |
| `SYNCLINK_DATA_DIR` | `%LOCALAPPDATA%\SyncLink` | Where `state.json` (devices, settings) and `synclink.log` live |

## Troubleshooting

- **iPhone says it can't reach the PC:** same Wi-Fi? Firewall allowed for this network type (see above)?
  Some guest/office networks block device-to-device traffic ("client isolation"); use your hotspot instead.
- **The PC's address changed** (new network or DHCP): the dashboard shows a new QR automatically. The
  iPhone's saved page points at the old address, so scan once more. A DHCP reservation for the PC in your
  router keeps the address fixed.
- **Logs:** `%LOCALAPPDATA%\SyncLink\synclink.log` (status and errors only, never clipboard content).

## Uninstall

Turn off *Start with Windows* (tray menu), choose **Exit SyncLink**, then delete this folder and
`%LOCALAPPDATA%\SyncLink`.
