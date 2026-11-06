# iOS limitations, and what SyncLink does instead

SyncLink doesn't try to get around iOS security. These are the platform rules and the closest
legitimate alternative used for each.

| iOS rule | Consequence | SyncLink's approach |
|---|---|---|
| No app or web page can watch the clipboard in the background | Copies on the iPhone can't be sent automatically | You send explicitly: paste box (one long-press + Paste) or a Shortcut (one gesture with Back Tap/Action Button) |
| Web pages are suspended in the background or when the screen locks | The live WebSocket drops, or survives as a dead "zombie" socket | On resume the page sends a heartbeat. A dead socket is replaced within ~4 s and never shown as "Live". It then receives the latest clip held by the PC. The PC shows "Disconnected" meanwhile, and Shortcuts work with the page closed. |
| Writing the clipboard requires a user gesture | Incoming PC content can't be placed on the iPhone clipboard by itself | One tap on **Copy to iPhone** (content is already on the phone, so the copy is instant) |
| The async Clipboard API (`navigator.clipboard`) exists only in secure (HTTPS) contexts | On a LAN `http://` page it's undefined | Copy uses the long-supported `execCommand("copy")` inside the tap; sending uses the native **Paste** menu on a paste box (fires a `paste` event the page can read). The modern API is used automatically when available. |
| Images can't be written to the clipboard from an `http://` page | No one-tap image copy | Touch and hold the image → **Copy** or **Save to Photos** (native menu) |
| HTTPS on a LAN IP needs a certificate the iPhone trusts | Real HTTPS means installing and fully trusting a configuration profile | Not done by default, because it's a heavy, security-sensitive manual step. Consequence: LAN traffic is unencrypted, so use trusted networks. |
| Safari may clear site data after ~7 days without use; Home Screen web apps may have separate storage | Pairing could be forgotten | Pairing uses a server-set HttpOnly cookie, refreshed on every visit. "Add to Home Screen" hands the installed app its own one-time link code. |
| A page's storage is tied to its address | If the PC's IP changes, the saved page is a different "site" | The dashboard regenerates the QR for the new address; scan once more (or reserve the PC's IP in the router) |
| Shortcuts run only when triggered | Not continuous | Back Tap / Action Button / Home Screen icon make each run a single gesture |

## Needs verification on a real iPhone

These were built to Apple's documented behaviour but could only be tested in desktop browsers
(Chromium/Edge with iPhone emulation) during development:

- `execCommand("copy")` from the **Copy to iPhone** tap in iOS Safari (verified in Chromium over plain http with a real click)
- The **Paste** callout on the paste box, and image paste events
- Camera QR scan → Safari banner
- Home Screen hand-off link, and the full-screen standalone mode
- Shortcuts recipes (`shortcuts/README.md`) with **Get Contents of URL** to a LAN `http://` address
- Safe-area padding on notched / Dynamic Island devices
