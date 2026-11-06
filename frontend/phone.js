import { $, el, api, live, ago, size, copyText, toast, renderActivity } from "/static/common.js";

const MAX_IMAGE = 20 * 1024 * 1024;

// The same page serves iPhone and Android: wording and the platform-only blocks follow the browser.
const ANDROID = /Android/i.test(navigator.userAgent);
const PHONE = ANDROID ? "phone" : "iPhone";
document.documentElement.dataset.os = ANDROID ? "android" : "ios";
if (ANDROID) {
  document.querySelectorAll("[data-android]").forEach((e) => { e.textContent = e.dataset.android; });
  $("#pair-name").value = "Android phone";
}
let me = null;        // hello payload: device, pc name, settings
let latest = null;    // the shared clip
let conn = null;      // live WebSocket controller
let retryTimer;

const VIEWS = ["loading", "pair", "unpaired", "app"];
const show = (v, title) => {
  VIEWS.forEach((n) => { $(`#v-${n}`).hidden = n !== v; });
  setTitle(title);
};

// One h1 for the page, worded for the view; [lead, outlined, tail] sets one word in the poster outline.
function setTitle(title) {
  const [lead, outlined, tail] = Array.isArray(title) ? title : [title];
  const h = $("#title");
  h.replaceChildren(document.createTextNode(lead));
  if (outlined) h.append(el("span", "outline", outlined), document.createTextNode(tail || ""));
}

function setStatus(kind, text) {
  const pill = $("#status");
  pill.firstElementChild.className = `dot ${kind}`;
  pill.lastElementChild.textContent = text;
}

boot();
// Scanning a new QR into the same tab only changes the #fragment, which doesn't reload the page.
addEventListener("hashchange", () => { if (location.pathname === "/pair") { show("loading", "Connecting…"); pairFlow(); } });
setInterval(() => { if (latest) $("#app-sync").textContent = `Last sync ${ago(latest.ts)}`; }, 15000);

// ------------------------------------------------------------------ boot / pairing
async function boot() {
  clearTimeout(retryTimer);
  if (location.pathname === "/pair") return pairFlow();
  try {
    startApp(await api("/api/me"));
  } catch (e) {
    e.status === 401 ? unpaired() : offline();
  }
}

function offline() {
  unpaired("Can't reach your PC. Make sure SyncLink is running there and both devices are on the same Wi-Fi. Retrying…");
  setStatus("off", "PC offline");
  retryTimer = setTimeout(boot, 5000);
}

function unpaired(msg) {
  show("unpaired", ["Scan to ", "link", ` this ${PHONE}.`]);
  setStatus("wait", "Not paired");
  if (msg) $("#unpaired-msg").textContent = msg;
  $("#to-desk").hidden = !["localhost", "127.0.0.1"].includes(location.hostname);
}

async function pairFlow() {
  const code = new URLSearchParams(location.search).get("c") || decodeURIComponent(location.hash.slice(1));
  try {
    await api("/api/me");
    return location.replace("/"); // already paired (e.g. Home Screen app relaunch)
  } catch (e) {
    if (e.status !== 401) return offline();
  }
  if (!code) return unpaired();
  let info;
  try {
    info = await api("/api/pair/info", { method: "POST", body: { code } });
  } catch (e) {
    return unpaired(e.status === 410
      ? "This pairing code has expired or was already used. Generate a new QR code on your PC and scan it again."
      : "That pairing link didn't work. Scan the QR code on your PC again.");
  }
  $("#pair-pc2").textContent = info.pc_name;
  if (info.link_device) {
    $("#pair-name-field").hidden = true;
    $("#pair-go").textContent = `Link ${info.link_device}`;
  }
  show("pair", info.link_device ? ["Link this app to ", info.pc_name, "?"] : ["Pair with ", info.pc_name, "?"]);
  setStatus("wait", "Pairing");
  $("#pair-go").onclick = async () => {
    $("#pair-go").disabled = true;
    try {
      await api("/api/pair/confirm", { method: "POST", body: { code, name: $("#pair-name").value.trim() || (ANDROID ? "Android phone" : "iPhone") } });
      location.replace("/");
    } catch (e) {
      unpaired(e.status === 410 ? "This pairing code expired. Generate a new QR code on your PC." : `Pairing failed: ${e.message}`);
    }
  };
}

// ------------------------------------------------------------------ main app
function startApp(hello) {
  apply(hello);
  show("app", ["Linked to ", hello.pc_name, "."]);
  if (navigator.standalone || matchMedia("(display-mode: standalone)").matches) $("#home").hidden = true;
  if (!conn) conn = live("/ws", { onMessage, onState });
}

let pageVersion; // the page files this tab is running
function apply(hello) {
  // iOS often restores a tab from memory without reloading it; if SyncLink was updated meanwhile, reload now.
  if (pageVersion === undefined) pageVersion = hello.version;
  else if (hello.version && hello.version !== pageVersion) return location.reload();
  me = hello;
  if (!$("#v-app").hidden) setTitle(["Linked to ", hello.pc_name, "."]);
  document.title = `SyncLink · ${hello.pc_name}`;
  $("#photo-btn").hidden = !hello.settings.images;
  setLatest(hello.latest, false);
  renderHist(hello.history);
}

function onMessage(m) {
  if (m.type === "hello") apply(m);
  else if (m.type === "clip") setLatest(m.clip, true);
  else if (m.type === "history") renderHist(m.history);
  else if (m.type === "revoked") revoked();
}

let wasLive = false;
function onState(s, code) {
  if (s === "open") { wasLive = true; setStatus("live", "Live"); }
  else if (s === "connecting") setStatus(wasLive ? "off" : "wait", wasLive ? "Reconnecting" : "Connecting");
  else if (code === 4001) revoked();
  else setStatus("off", "Reconnecting");
}

function revoked() {
  if (conn) conn.stop();
  conn = null;
  unpaired(`This ${PHONE} was disconnected from the PC. Scan a new QR code to pair again.`);
}

function renderHist(history) {
  renderActivity($("#acts"), history, 5);
  $("#acts-empty").hidden = history.length > 0;
  $("#hist-n").textContent = history.length > 5 ? `5 of ${history.length}` : "";
}

function setLatest(clip, announce) {
  const isNew = clip && (!latest || clip.id !== latest.id);
  latest = clip;
  const body = $("#clip-body"), copy = $("#copy"), hint = $("#copy-hint");
  if (!clip) {
    body.replaceChildren(el("p", "clip-empty", "Nothing shared yet."));
    $("#clip-src").textContent = "Shared clipboard";
    $("#clip-meta").textContent = "";
    $("#app-sync").textContent = "Waiting for the first copy";
    copy.disabled = true;
    copy.hidden = false;
    hint.textContent = "Copy something on your PC: it appears here while this page is open.";
    return;
  }
  const mine = me && clip.source === me.device.id;
  $("#clip-src").textContent = mine ? `Sent from this ${PHONE}` : `From ${clip.source_name}`;
  $("#clip-meta").textContent = `${size(clip)} · ${new Date(clip.ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`;
  $("#app-sync").textContent = `Last sync ${ago(clip.ts)}`;
  if (clip.kind === "text") {
    const LIMIT = 4000;
    body.replaceChildren(document.createTextNode(clip.text.length > LIMIT ? clip.text.slice(0, LIMIT) + "…" : clip.text));
    if (clip.text.length > LIMIT) body.append(el("p", "clip-more",`+${(clip.text.length - LIMIT).toLocaleString()} more characters. Copy takes all of it.`));
    copy.hidden = false;
    copy.disabled = false;
    $("#copy-label").textContent = `Copy to ${PHONE}`;
    hint.textContent = mine ? "Already on your PC clipboard: press Ctrl+V on Windows." : `One tap puts it on your ${PHONE} clipboard.`;
  } else {
    const img = el("img");
    img.src = `/api/clip/${clip.id}`;
    img.alt = `Image from ${clip.source_name}, ${clip.width} by ${clip.height}`;
    body.replaceChildren(img);
    copy.hidden = true; // Safari can't write images to the clipboard over plain http; the native menu can
    hint.textContent = "Touch and hold the image, then tap Copy or Save to Photos.";
  }
  if (announce && isNew && !mine) {
    const card = $("#clip-card");
    card.classList.add("arrived");
    setTimeout(() => card.classList.remove("arrived"), 1500);
  }
}

$("#copy").onclick = async () => {
  if (!latest || latest.kind !== "text") return;
  const ok = await copyText(latest.text); // synchronous execCommand inside the tap on iOS
  if (ok) {
    $("#copy-label").textContent = "Copied";
    toast(`Copied. Paste anywhere on your ${PHONE}.`);
    setTimeout(() => { $("#copy-label").textContent = `Copy to ${PHONE}`; }, 1800);
  } else {
    toast("The browser blocked the copy. Touch and hold the text above to copy it.", true);
  }
};

// ------------------------------------------------------------------ send to Windows
const paste = $("#paste");
const typed = () => paste.innerText.replace(/\n$/, "");

// One-tap Paste: browsers only let a page read the clipboard over HTTPS (or an origin the user marked
// as secure, e.g. Chrome's "insecure origins treated as secure" flag), so the button appears only then.
const pasteBtn = $("#paste-btn");
if (window.isSecureContext && navigator.clipboard && navigator.clipboard.readText) pasteBtn.hidden = false;
else if (ANDROID) { // Chrome on Android can be told to trust this one address, which enables the button
  const tip = $("#paste-tip");
  tip.textContent = `Want a one-tap Paste button? In Chrome, open chrome://flags, find "Insecure origins treated as secure", add ${location.origin}, set it to Enabled, then tap Relaunch.`;
  tip.hidden = false;
}
pasteBtn.onclick = async () => {
  try {
    let text = "";
    if (navigator.clipboard.read) { // one read (iOS asks once per read): an image if there is one, else the text
      for (const item of await navigator.clipboard.read()) {
        const type = item.types.find((t) => t.startsWith("image/"));
        if (type) return sendImage(new File([await item.getType(type)], "clipboard", { type }));
        if (item.types.includes("text/plain")) text = await (await item.getType("text/plain")).text();
      }
    } else {
      text = await navigator.clipboard.readText();
    }
    if (text) sendText(text);
    else toast(`Your ${PHONE} clipboard is empty.`, true);
  } catch {
    toast("The browser didn't allow reading the clipboard. Use the box below instead.", true);
  }
};

paste.addEventListener("paste", (e) => {
  e.preventDefault();
  const dt = e.clipboardData;
  const file = dt && [...dt.files].find((f) => f.type.startsWith("image/"));
  if (file) return sendImage(file);
  const text = dt && dt.getData("text/plain");
  if (text) {
    paste.textContent = text;
    sendText(text);
  } else {
    toast(`Nothing to paste: your ${PHONE} clipboard is empty or holds a file type SyncLink can't send.`, true);
  }
});
paste.addEventListener("input", () => { $("#send").disabled = !typed().trim(); });
$("#send").onclick = () => sendText(typed());
$("#photo").addEventListener("change", (e) => {
  const f = e.target.files[0];
  e.target.value = "";
  if (f) sendImage(f);
});

function sendText(text) {
  if (text.trim()) send({ text }, "Text");
}

function sendImage(file) {
  if (file.size > MAX_IMAGE) return toast("That image is larger than 20 MB.", true);
  send(file, "Image");
}

async function send(body, label) {
  const card = paste.closest(".card"); // the Send card, found from the paste box so markup changes can't break sending
  card.classList.add("busy");
  try {
    const r = await api("/api/clip", { method: "POST", body });
    paste.textContent = "";
    paste.blur();
    $("#send").disabled = true;
    toast(r.status === "duplicate" ? "Already on Windows. Press Ctrl+V." : `${label} sent. Press Ctrl+V on Windows.`);
  } catch (e) {
    if (e.status === 401) return revoked();
    toast(e.status ? e.message : "Couldn't reach your PC. Check the Wi-Fi.", true);
  } finally {
    card.classList.remove("busy");
  }
}

// ------------------------------------------------------------------ Shortcuts, Home Screen, disconnect
$("#mk-short").onclick = async () => {
  if (me.device.shortcut && !confirm("A new key replaces the old one: Shortcuts using the old key stop working until you update them. Continue?")) return;
  try {
    const r = await api("/api/device/shortcut", { method: "POST" });
    me.device.shortcut = true;
    const rows = [["Send URL", `${r.base}/api/clip`], ["Get URL", `${r.base}/api/clip/latest`], ["Header name", "Authorization"], ["Header value", `Bearer ${r.token}`]];
    $("#short-out").replaceChildren(...rows.map(([k, v]) => {
      const row = el("div");
      const text = el("div");
      text.append(el("dt", null, k), el("dd", null, v));
      const b = el("button", "btn btn-chrome btn-sm", "Copy");
      b.onclick = async () => toast((await copyText(v)) ? `${k} copied` : "Copy blocked: touch and hold to select", false);
      row.append(text, b);
      return row;
    }));
    $("#short-out").hidden = false;
    $("#mk-short").textContent = "Create a new key";
  } catch (e) {
    toast(e.message, true);
  }
};

$("#home").onclick = async () => {
  try {
    // A Home Screen app may get its own cookie jar, so hand it a one-time link code in its start URL.
    const r = await api("/api/device/link", { method: "POST" });
    history.replaceState(null, "", `/pair?c=${encodeURIComponent(r.code)}`);
    $("#home-sheet").hidden = false;
  } catch (e) {
    toast(e.message, true);
  }
};
$("#home-done").onclick = () => {
  $("#home-sheet").hidden = true;
  history.replaceState(null, "", "/");
};

$("#disconnect").onclick = async () => {
  if (!confirm(`Disconnect from ${me.pc_name}? You'll need to scan a new QR code to pair again.`)) return;
  try {
    await api("/api/device/disconnect", { method: "POST" });
  } catch {}
  revoked();
  $("#unpaired-msg").textContent = "Disconnected. Scan the QR code on your PC to pair again.";
};
