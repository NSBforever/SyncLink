// Shared helpers for the dashboard and the phone page. No framework, no dependencies.
export const $ = (sel, root = document) => root.querySelector(sel);

export function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text; // never innerHTML with clipboard data
  return node;
}

export async function api(path, { method = "GET", body } = {}) {
  const opts = { method, headers: {}, credentials: "same-origin" };
  if (body instanceof Blob) {
    opts.body = body;
    opts.headers["Content-Type"] = body.type || "application/octet-stream";
  } else if (body !== undefined) {
    opts.body = JSON.stringify(body);
    opts.headers["Content-Type"] = "application/json";
  }
  const res = await fetch(path, opts);
  if (!res.ok) {
    let msg = res.statusText || "Request failed";
    try { msg = (await res.json()).detail || msg; } catch {}
    const err = new Error(msg);
    err.status = res.status;
    throw err;
  }
  return res.status === 204 ? null : res.json();
}

// Auto-reconnecting WebSocket. Reconnects immediately when the page becomes visible or the network returns.
// A heartbeat (every 25 s, and right after iOS resumes the page) catches sockets that look open but died
// while Safari was suspended, so the page never shows "Live" over a dead connection.
export function live(path, { onMessage, onState }) {
  let ws, timer, beat, pongTimer, retry = 0, stopped = false;
  const closed = (sock, code) => {
    if (sock !== ws) return;
    clearInterval(beat);
    clearTimeout(pongTimer);
    ws = null;
    onState("closed", code);
    if (stopped || code === 4001) return;
    timer = setTimeout(open, Math.min(10000, 600 * 2 ** retry++));
  };
  const ping = () => {
    if (!ws || ws.readyState !== 1) return;
    const sock = ws;
    try { sock.send("ping"); } catch { return closed(sock, 1006); }
    clearTimeout(pongTimer);
    pongTimer = setTimeout(() => { // no answer: drop the zombie socket and reconnect now
      sock.onclose = null;
      try { sock.close(); } catch {}
      retry = 0;
      closed(sock, 1006);
    }, 4000);
  };
  const open = () => {
    clearTimeout(timer);
    if (stopped || (ws && ws.readyState <= 1)) return;
    onState("connecting");
    const sock = (ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}${path}`));
    sock.onopen = () => { retry = 0; onState("open"); clearInterval(beat); beat = setInterval(ping, 25000); };
    sock.onmessage = (e) => {
      try {
        const m = JSON.parse(e.data);
        if (m.type === "pong") return clearTimeout(pongTimer);
        onMessage(m);
      } catch (err) { console.error(err); }
    };
    sock.onclose = (e) => closed(sock, e.code);
  };
  const wake = () => {
    if (document.hidden) return;
    if (ws && ws.readyState === 1) ping();
    else { retry = 0; open(); }
  };
  document.addEventListener("visibilitychange", wake);
  addEventListener("online", wake);
  addEventListener("pageshow", wake);
  open();
  return { stop() { stopped = true; clearTimeout(timer); clearInterval(beat); clearTimeout(pongTimer); if (ws) { ws.onclose = null; ws.close(); ws = null; } } };
}

export function ago(ts) {
  if (!ts) return "never";
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 10) return "just now";
  if (s < 60) return `${s | 0}s ago`;
  if (s < 3600) return `${(s / 60) | 0} min ago`;
  if (s < 86400) return `${(s / 3600) | 0} h ago`;
  return new Date(ts * 1000).toLocaleDateString();
}

export const clock = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });

export function duration(sec) {
  sec = Math.max(0, sec | 0);
  const h = (sec / 3600) | 0, m = ((sec % 3600) / 60) | 0, s = sec % 60;
  const pad = (n) => String(n).padStart(2, "0");
  return h ? `${h}h ${pad(m)}m` : `${m}m ${pad(s)}s`;
}

export function size(clip) {
  if (!clip) return "";
  if (clip.kind === "text") return `${clip.size.toLocaleString()} char${clip.size === 1 ? "" : "s"}`;
  const kb = clip.size / 1024;
  return kb > 1024 ? `${(kb / 1024).toFixed(1)} MB` : `${Math.max(1, kb | 0)} KB`;
}

// iOS Safari over plain-http LAN has no async Clipboard API (secure contexts only), but the
// legacy execCommand("copy") works inside a tap handler. Use the modern API when it exists.
export function copyText(text) {
  if (window.isSecureContext && navigator.clipboard && navigator.clipboard.writeText) {
    return navigator.clipboard.writeText(text).then(() => true, () => legacyCopy(text));
  }
  return Promise.resolve(legacyCopy(text));
}

function legacyCopy(text) {
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.setAttribute("readonly", "");
  ta.style.position = "fixed";
  ta.style.top = "0";
  ta.style.opacity = "0";
  ta.style.fontSize = "16px"; // stops iOS zooming
  document.body.appendChild(ta);
  ta.select();
  ta.setSelectionRange(0, text.length);
  let ok = false;
  try { ok = document.execCommand("copy"); } catch {}
  ta.remove();
  return ok;
}

let toastTimer;
export function toast(msg, bad = false) {
  let t = $(".toast");
  if (!t) { t = el("div", "toast"); t.setAttribute("role", "status"); document.body.append(t); }
  t.textContent = msg;
  t.classList.toggle("bad", bad);
  t.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("show"), 2600);
}

// ------------------------------------------------------------------ activity rows
const ICONS = {
  text: '<svg viewBox="0 0 24 24"><path d="M5 6h14M12 6v13M9 19h6"/></svg>',
  image: '<svg viewBox="0 0 24 24"><rect x="3.5" y="5" width="17" height="14" rx="3"/><circle cx="9" cy="10" r="1.6"/><path d="M4 17l5-4.5 4 3.5 3-2.5 4 3.5"/></svg>',
  device: '<svg viewBox="0 0 24 24"><rect x="7" y="2.8" width="10" height="18.4" rx="2.6"/><path d="M10.5 18h3"/></svg>',
  shield: '<svg viewBox="0 0 24 24"><path d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6z"/><path d="M9.5 12l2 2 3.5-4"/></svg>',
  net: '<svg viewBox="0 0 24 24"><path d="M3 9.5a13 13 0 0118 0M6 13a8.5 8.5 0 0112 0M9 16.5a4 4 0 016 0"/><circle cx="12" cy="19.5" r=".8"/></svg>',
};

// Words of the trade per event, with the icon tile and status chip for each row.
export function describe(e) {
  const kind = e.kind === "image" ? "Image" : "Text";
  const quoted = e.preview && e.kind === "text" ? `“${e.preview}”` : null;
  switch (e.event) {
    case "from_pc": return e.detail === "waiting for iPhone"
      ? { title: `${kind} copied on this PC`, sub: quoted || "Waits for the phone page to open", icon: e.kind, chip: ["Waiting", "info"] }
      : { title: `${kind} copied on this PC`, sub: quoted || (e.preview ? `${e.preview} image` : "Sent to the phone"), icon: e.kind, chip: ["Synced", ""] };
    case "to_pc": return e.status === "failed"
      ? { title: `${kind} from ${e.source} not placed`, sub: e.detail || "The Windows clipboard was busy", icon: e.kind, cls: "warn", chip: ["Failed", "bad"] }
      : { title: `${kind} from ${e.source}`, sub: quoted || (e.preview ? `${e.preview} image` : "On the Windows clipboard"), icon: e.kind, cls: "in", chip: ["Synced", ""] };
    case "skipped": return e.detail === "sensitive"
      ? { title: "Password kept on this PC", sub: "A password manager marked the copy as secret", icon: "shield", cls: "warn", chip: ["Skipped", "warn"] }
      : { title: "Copy too large to sync", sub: "Over 1,000,000 characters or 20 MB", icon: "shield", cls: "warn", chip: ["Skipped", "warn"] };
    case "paired": return { title: `${e.source} paired`, sub: "Scanned the code on this PC", icon: "device", chip: ["Paired", ""] };
    case "linked": return { title: `${e.source} added its Home Screen app`, sub: "Same phone, a second way in", icon: "device", chip: ["Linked", ""] };
    case "connected": return { title: e.detail === "restored" ? `${e.source} came back` : `${e.source} connected`, sub: e.detail === "restored" ? "Reconnected without pairing again" : "SyncLink page opened", icon: "net", chip: ["Live", ""] };
    case "removed": return { title: `${e.source} disconnected`, sub: "Its pairing and Shortcut key no longer work", icon: "device", cls: "warn", chip: ["Removed", "info"] };
    case "network": return e.detail === "offline"
      ? { title: "This PC lost its network", sub: "Waiting for Wi-Fi", icon: "net", cls: "warn", chip: ["Offline", "warn"] }
      : { title: "This PC changed network", sub: `New address ${e.detail}. Scan a new code on the phone.`, icon: "net", cls: "warn", chip: ["Network", "info"] };
    default: return { title: e.event, sub: "", icon: "device", chip: ["Info", "info"] };
  }
}

export const hhmm = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

export function activityRow(e) {
  const d = describe(e);
  const li = el("li", "act");
  const ico = el("span", `act-ico ${d.cls || ""}`);
  ico.innerHTML = ICONS[d.icon] || ICONS.device; // static markup only
  const main = el("div");
  main.append(el("span", "act-title", d.title), el("span", "act-sub", d.sub || ""));
  const side = el("div", "act-side");
  const t = el("time", "num", hhmm(e.ts));
  t.dateTime = new Date(e.ts * 1000).toISOString();
  side.append(el("span", `chip ${d.chip[1]}`, d.chip[0]), t);
  li.append(ico, main, side);
  return li;
}

export function renderActivity(list, history, limit = 50) {
  list.replaceChildren(...history.slice(0, limit).map(activityRow));
}

// The wireframe globe from the poster, drawn once as decoration.
export function globe(cls = "globe") {
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 400 400");
  svg.setAttribute("class", cls);
  svg.setAttribute("aria-hidden", "true");
  const add = (name, attrs) => { const n = document.createElementNS(NS, name); for (const k in attrs) n.setAttribute(k, attrs[k]); svg.append(n); };
  const R = 190, tilt = 0.28;
  add("circle", { cx: 200, cy: 200, r: R });
  for (let lon = 15; lon < 90; lon += 15) add("ellipse", { cx: 200, cy: 200, rx: (R * Math.sin(lon * Math.PI / 180)) | 0, ry: R });
  add("line", { x1: 200, y1: 10, x2: 200, y2: 390 });
  for (let lat = -75; lat <= 75; lat += 15) {
    const a = lat * Math.PI / 180;
    add("ellipse", { cx: 200, cy: 200 - R * Math.sin(a), rx: R * Math.cos(a), ry: R * Math.cos(a) * tilt });
  }
  return svg;
}