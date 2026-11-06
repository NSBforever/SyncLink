# Architecture

```
 iPhone (Safari / Home Screen app / Shortcuts)            Windows PC (one Python process)
 ┌──────────────────────────────┐   Wi-Fi (LAN only)   ┌──────────────────────────────────────┐
 │ phone.html  ── HTTP POST ────┼─────────────────────▶│ FastAPI  /api/clip ─▶ SyncHub ─┐     │
 │             ◀─ WebSocket ────┼──────────────────────┤ /ws  ◀── broadcast ◀──────────┤     │
 │ Shortcuts  ── Bearer HTTP ───┼─────────────────────▶│                               ▼     │
 └──────────────────────────────┘                      │ ClipboardMonitor thread ◀▶ Win32 clipboard
                                                       │ desktop.html ◀─ /ws/admin (localhost only)
                                                       └──────────────────────────────────────┘
```

## Process model and lifecycle

The **engine** is one per-user background process. The dashboard and the iPhone page are only
clients of it. Closing either never affects it.

```
pythonw launcher.py ──(re-launches itself, no console)──▶ python.exe launcher.py   ← the engine
   main thread ......... tray icon (pystray message loop): status, Start/Stop/Restart/Exit
   "server" thread ..... uvicorn: FastAPI, WebSockets, pairing, transfers
   "clipboard-monitor" . Win32 clipboard watcher (started/stopped with the server)
   "supervisor" ........ every 2 s: restarts a dead server/monitor (backoff 5 s → 60 s), updates tray status
```

| Event | What happens |
|---|---|
| Dashboard tab or whole browser closed | Only its `/ws/admin` socket closes. Engine, monitor and phone sockets are untouched |
| iPhone Safari suspended | Its socket drops; the PC shows "Disconnected"; Windows copies are held as the latest clip and delivered on resume |
| A worker thread crashes | Logged (threads' exceptions go to `synclink.log`), tray shows Reconnecting/Error, supervisor restarts it |
| Port 8765 taken by another program | Tray shows Error with the reason; retried with backoff |
| Started twice | A per-user named mutex (`Local\SyncLink-8765`) makes the second copy exit (it opens the dashboard instead) |
| Sign-out / restart / shutdown | Tray window answers `WM_QUERYENDSESSION` = allow (pystray's default would block it), stops the engine on `WM_ENDSESSION`. Devices are saved atomically on every change, so even a hard power-off loses no pairing |
| Next sign-in | `HKCU\…\Run\SyncLink` runs `pythonw launcher.py --no-browser`; iPhone pages reconnect by themselves with their existing pairing |
| Modern Standby / sleep | The process is paused with the system and continues on wake (verified: survived several standby cycles) |

Why `python.exe` with no console instead of `pythonw.exe`: Windows Firewall permission is per program.
Running the engine as the same executable however it's started (start.bat, sign-in, `--console`) means
you allow it once.

## Why a Windows helper process is required

A web page cannot watch the OS clipboard: browsers expose no clipboard-change event, and reading
requires focus plus a user gesture. To notice every Ctrl+C on Windows and to write incoming text so
that Ctrl+V works in *any* app, something native has to run. SyncLink's helper is the same Python
process that hosts the local web server, so there's one thing to start (tray icon, no window).

## Clipboard engine (Windows)

- `GetClipboardSequenceNumber` is polled every 250 ms. It's a counter read that doesn't open the
  clipboard, so the cost is negligible. Content is read only when the counter changes.
- Text first (`CF_UNICODETEXT`); otherwise images (`PNG` / `CF_DIB` via Pillow). Copied *files* are ignored.
- Copies marked by password managers (`ExcludeClipboardContentFromMonitorProcessing`,
  `CanUploadToCloudClipboard = 0`, `CanIncludeInClipboardHistory = 0`) are **never synced**.
- All clipboard I/O happens on one thread. Before a remote write, the thread first reads any pending
  local copy, so nothing is dropped and the order is preserved.
- Writes use a throwaway owner window that is destroyed immediately. A lingering owner window that
  doesn't pump messages makes other apps' next copy stall; live testing caught this, and a
  regression test now covers it.

## Sync rules (backend/clipboard_sync.py)

1. **One shared slot** (`latest`), held in memory only. History stores metadata plus optional short previews.
2. **Ordering**: the Windows sequence number is the clock. A Windows change older than SyncLink's
   last write is `superseded`, so stale data never overwrites newer content, and the shared slot always
   equals the real Windows clipboard. An `asyncio.Lock` serialises ingestion: arrival order is final order.
3. **Loop prevention**: the monitor records the sequence number of its own write and ignores it.
4. **Dedupe**: SHA-256 of text, or of decoded pixels for images (so a PNG from the phone matches the DIB
   Windows hands back). Same content is not re-broadcast.
5. **Reconnect**: every WebSocket (re)connection receives a `hello` with the current slot and history, so a
   phone that was asleep is never shown stale data.
6. **Heartbeat**: pages send `ping` every 25 s and whenever iOS resumes them. No `pong` within 4 s means the
   socket died while Safari was suspended; the page drops it and reconnects instead of showing "Live". The
   server also pings every 10 s, so the PC notices a vanished phone within about 20 s.

## Pairing and authentication

- The dashboard QR holds `http://<LAN-IP>:8765/pair#<code>`: a 192-bit, single-use code that expires
  after 5 minutes. It sits in the URL *fragment*, which browsers never send to the server.
- Confirming creates a device and sets an `HttpOnly; SameSite=Strict` cookie holding a 256-bit token. The
  server stores only its SHA-256. The cookie slides forward a year on each visit.
- Home Screen hand-off: iOS may give a Home Screen web app its own cookie jar, so "Add to Home Screen"
  first puts a 10-minute single-use link code in the page URL. The installed app redeems it for its own
  token on the same device.
- Shortcuts use a separate Bearer key (`Authorization: Bearer …`). Creating a new one revokes the old one.

## Security layers (backend/security.py)

| Threat | Defence |
|---|---|
| Internet exposure | Every request from a non-private/non-loopback IP is refused (403) |
| DNS rebinding | `Host` must be an IP literal, `localhost` or this PC's name |
| CSRF / cross-site WebSocket hijack | `Origin` must match `Host` on every non-GET and WebSocket; cookie is `SameSite=Strict` |
| Dashboard abuse from the LAN | `/desktop`, `/api/admin/*`, `/ws/admin` require a loopback client *and* a `localhost` Host |
| Guessing codes or tokens | 192/256-bit secrets; codes are single-use and expire |
| Oversized payloads | Content-Length checked up front, bodies streamed with a hard cap; 1 M chars of text, 20 MB images; Pillow decompression-bomb limit |
| XSS / clickjacking | Strict CSP (`script-src 'self'`), clipboard text is only ever set with `textContent`, `frame-ancestors 'none'` |
| Leaks | Clipboard content is never logged or written to disk; `Cache-Control: no-store`; access log off |

Known trade-off: traffic is plain HTTP on your LAN (see IOS_LIMITATIONS.md for why). Use SyncLink on
networks you trust (home Wi-Fi, your own hotspot), not on public Wi-Fi.
