# One-tap shortcuts for SyncLink (optional)

iPhone: Apple Shortcuts (below). Android: the HTTP Shortcuts app ([jump to Android](#android-http-shortcuts)).

## iPhone: Apple Shortcuts

Two Shortcuts give you a one-gesture clipboard without opening the SyncLink page. They run when you
trigger them; iOS doesn't allow anything to watch the clipboard in the background.

> Signed `.shortcut` files can only be produced on a Mac signed into iCloud, so build these by hand on
> the iPhone. It takes about 3 minutes.

## 0. Get your key

On the iPhone, open SyncLink → **One-tap Shortcuts** → **Create Shortcut key**. You'll see four values
with Copy buttons:

- **Send URL**: `http://<PC-IP>:8765/api/clip`
- **Get URL**: `http://<PC-IP>:8765/api/clip/latest`
- **Header name**: `Authorization`
- **Header value**: `Bearer <your key>` (treat it like a password; making a new key revokes the old one)

## 1. "Send to PC"

1. Shortcuts app → **+** → name it *Send to PC*.
2. Add **Get Clipboard**.
3. Add **Get Contents of URL**. Set URL = *Send URL*, then tap **Show More**:
   - Method: **POST**
   - Headers: add `Authorization` = `Bearer <your key>`
   - Request Body: **File**, File = **Clipboard** (works for text and images)
4. Optional: add **Show Notification** "Sent to PC".

Then press Ctrl+V on Windows.

## 2. "Get from PC"

1. New Shortcut *Get from PC*.
2. **Get Contents of URL**: URL = *Get URL*, Method **GET**, header `Authorization` = `Bearer <your key>`.
3. **Copy to Clipboard** (input: Contents of URL).
4. Optional: **Show Notification** "Copied from PC".

## 3. Make them one gesture

- **Back Tap:** Settings → Accessibility → Touch → Back Tap → Double Tap = *Send to PC*, Triple Tap = *Get from PC*.
- **Action Button** (iPhone 15 Pro and later): Settings → Action Button → Shortcut → choose one.
- **Home Screen:** in Shortcuts, long-press the Shortcut → Share → Add to Home Screen.

## First-run prompts (expected)

- *"Allow 'Send to PC' to connect to 192.168.x.x?"* → **Always Allow**.
- iOS may ask to let Shortcuts find devices on your **Local Network** → Allow.
- To stop the "Shortcuts would like to paste" prompt each time: Settings → Apps → Shortcuts →
  **Paste from Other Apps** → **Allow**.

## Notes

- If the PC's IP address changes, update both URLs (or reserve the PC's IP in your router).
- An empty PC clipboard returns nothing, so "Get from PC" leaves your iPhone clipboard unchanged.
- HEIC images aren't accepted by the PC; Photos usually copies as JPEG/PNG, which works.

## Android: HTTP Shortcuts

Android has no built-in Shortcuts app; the free, open-source **HTTP Shortcuts** app (Google Play or
F-Droid) calls the same two links. Get your key first: open SyncLink on the phone, **One-tap Shortcuts**,
**Create Shortcut key**.

**Send to PC**
1. HTTP Shortcuts, **+**, Regular Shortcut, name it *Send to PC*.
2. Method **POST**, URL = *Send URL*.
3. Request Headers: `Authorization` = `Bearer <your key>`.
4. Request Body: **Custom Text**, Content Type `text/plain`; insert a variable of type
   **Clipboard Content** as the text.

**Get from PC**
1. New Regular Shortcut *Get from PC*: method **GET**, URL = *Get URL*, the same header.
2. Scripting, **Run after execution**: `copyToClipboard(response.body);`

**Make them one tap:** long-press a shortcut, **Place on Home Screen**; or HTTP Shortcuts settings,
**Quick Settings Tiles**, then add the tile from the pull-down panel.

Notes:
- Android 10 and later only let the app on screen read the clipboard. Starting the shortcut from the
  home screen brings HTTP Shortcuts forward for a moment, which is what makes reading it allowed. If
  *Send to PC* sends an empty body from a Quick Settings tile, use the home-screen button instead.
- Android may ask HTTP Shortcuts for permission to reach devices on your local network: allow it.
- These steps follow HTTP Shortcuts' documented features but were not tested on a real Android phone.