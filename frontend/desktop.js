import { $, el, api, live, ago, duration, size, toast, renderActivity, hhmm, globe } from "/static/common.js";

const ICON_PC = '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3.5" y="5" width="17" height="11" rx="1.5"/><path d="M2 19.5h20"/></svg>';
const ICON_PHONE = '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="7" y="2.5" width="10" height="19" rx="2.5"/><path d="M11 18.5h2"/></svg>';
const CAP = 5;
const SEGMENTS = 14;

let state = null;       // the engine's last broadcast
let online = false;     // is the dashboard's socket to the engine open?
let pairMode = false;   // "Pair another phone" was pressed
let selected = null;    // device shown on the link
let known = null;       // device ids seen, to notice a new pairing
let showAll = false;
let lastClip;           // id of the shared clip last drawn, to animate an arrival
let view = { mode: "loading", dev: null };
const qrCanvas = el("canvas");
let qrUrl = null;
let pageVersion;        // the page files this tab is running

$("#view-overview .hero").prepend(globe());
live("/ws/admin", {
  onMessage(m) {
    if (m.type !== "state") return;
    if (pageVersion === undefined) pageVersion = m.version;
    else if (m.version && m.version !== pageVersion) return location.reload(); // SyncLink was updated
    state = m; online = true; render();
  },
  onState(s) { if (s === "closed" && online) { online = false; render(); } },
});
addEventListener("hashchange", route);
route();
setInterval(tick, 1000);

function route() {
  const v = location.hash === "#settings" ? "settings" : "overview";
  $("#view-overview").hidden = v !== "overview";
  $("#view-settings").hidden = v !== "settings";
  document.querySelectorAll(".tabs a").forEach((a) => (a.dataset.view === v ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")));
}

// ------------------------------------------------------------------ render
function render() {
  if (!state) return;
  const devs = state.devices, n = state.network;
  if (known) {
    const fresh = devs.find((d) => !known.has(d.id));
    if (fresh) { toast(`${fresh.name} paired`); pairMode = false; selected = fresh.id; }
  }
  known = new Set(devs.map((d) => d.id));
  if (!devs.some((d) => d.id === selected)) selected = (devs.find((d) => d.connected_since) || devs[0] || {}).id || null;
  const dev = devs.find((d) => d.id === selected) || null;
  // After a network change, phones still hold the old address until they scan the new code.
  const moved = !!n.changed_at && devs.length > 0 && !devs.some((d) => d.connected_since && d.connected_since > n.changed_at);
  const mode = !online ? "offline" : ["127.0.0.1", "localhost"].includes(n.bind) ? "local" : !n.online ? "nonet"
    : !devs.length || pairMode || moved ? "pair" : "link";
  view = { mode, dev, moved: moved && !pairMode };

  const liveDevs = devs.filter((d) => d.connected_since);
  topStatus(!online ? ["off", "SyncLink stopped"] : !n.online ? ["off", "No network"]
    : liveDevs.length ? ["live", liveDevs.length > 1 ? `${liveDevs.length} phones live` : `${liveDevs[0].name} live`]
    : devs.length ? ["wait", "Phone not connected"] : ["wait", "Waiting to pair"]);

  const [lead, outlined, tail] = headline();
  const h = $("#greeting");
  h.replaceChildren(document.createTextNode(lead));
  if (outlined) h.append(el("span", "outline", outlined), document.createTextNode(tail || ""));
  $("#finding").textContent = finding();
  $("#pair-another").hidden = mode !== "link";
  $("#pair-cancel").hidden = !(mode === "pair" && devs.length && !moved);
  $("#disconnect").hidden = mode !== "link";
  $("#link-meta").textContent = n.online ? `Wi-Fi ${n.ip} · port ${n.port}` : "";
  renderTabs(devs, mode);

  const body = $("#link-body");
  if (mode === "pair") renderPair(body);
  else if (mode === "link") renderLink(body, dev);
  else body.replaceChildren(message(...{
    offline: ["SyncLink has stopped on this PC.", "Start it from the tray icon (Start sync) or run start.bat. This page reconnects by itself."],
    local: ["Listening on this PC only.", "SYNCLINK_BIND is set to 127.0.0.1, so no phone can connect. Remove it and restart SyncLink."],
    nonet: ["No network.", "Connect this PC to Wi-Fi. A pairing code appears by itself."],
  }[mode]));
  $("#facts").hidden = mode !== "link";
  if (mode === "link") {
    const f = (id, text, data) => { const e = $(id); e.textContent = text; Object.keys(e.dataset).forEach((k) => delete e.dataset[k]); Object.assign(e.dataset, data || {}); };
    $("#f-connected-label").textContent = dev.connected_since ? "Connected for" : "Last seen";
    f("#f-connected", dev.connected_since ? "" : dev.last_seen ? hhmm(dev.last_seen) : "Never", dev.connected_since ? { since: dev.connected_since } : null);
    f("#f-sync", dev.last_sync ? ago(dev.last_sync) : "Never", dev.last_sync ? { ago: dev.last_sync } : null);
    f("#f-paired", new Date(dev.created * 1000).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" }));
    f("#f-shortcut", dev.shortcut ? "On" : "Off");
  }

  const hist = state.history;
  renderActivity($("#acts"), hist, showAll ? hist.length : CAP);
  $("#acts-empty").hidden = hist.length > 0;
  $("#more").parentElement.hidden = hist.length <= CAP; // no empty footer band under a short list
  $("#more").textContent = showAll ? "Show fewer" : `Show all ${hist.length}`;

  const s = state.settings, onOff = (v) => (v ? "On" : "Off");
  kv($("#pc-facts"), [
    ["Name", state.pc_name], ["Wi-Fi address", n.online ? n.ip : "Not connected"], ["Port", String(n.port)],
    ["Phone address", n.online ? `http://${n.ip}:${n.port}` : "—"],
    ["Starts with Windows", onOff(s.start_with_windows)], ["Sends copies on its own", onOff(s.auto_sync)], ["Images", onOff(s.images)],
  ]);
  $("#push-foot").hidden = s.auto_sync || !online;
  renderSettings();
  tick();
}

function topStatus([kind, text]) {
  const t = $("#top-status");
  t.firstElementChild.className = `dot ${kind}`;
  t.lastElementChild.textContent = text;
}

// The title states the answer; one word is set in the poster's outline style.
function headline() {
  const { mode, dev } = view;
  if (mode === "offline") return ["SyncLink has ", "stopped", "."];
  if (mode === "local") return ["Phones can't ", "reach", " this PC."];
  if (mode === "nonet") return ["This PC is ", "offline", "."];
  if (view.moved) return ["This PC changed ", "network", "."];
  if (mode === "pair") return state.devices.length ? ["Link another ", "phone", "."] : ["Link your ", "phone", "."];
  return dev.connected_since ? ["Linked to ", dev.name, "."] : [`${dev.name} is `, "away", "."];
}

function finding() {
  const { mode, dev } = view;
  if (view.moved) return `It's now at ${state.network.ip}, so your phones' saved SyncLink page can't reach it. Connect each phone to the same Wi-Fi as this PC and scan this code again.`;
  if (mode === "pair") return "Scan the code with your phone's camera (on Android, the camera or Google Lens), then tap Pair this phone. Everything stays on your Wi-Fi.";
  if (mode !== "link") return "";
  const L = state.latest;
  const last = L ? `Last copy ${ago(L.ts)}.` : "Nothing copied yet.";
  if (dev.connected_since) return `Live for ${duration(Date.now() / 1000 - dev.connected_since)} on ${state.network.ip}. ${last}`;
  return `Its SyncLink page is closed${dev.last_seen ? `, last seen ${hhmm(dev.last_seen)}` : ""}. Copies wait here and arrive when you open it. ${last}`;
}

function message(title, text) {
  const m = el("div", "message");
  m.append(el("strong", null, title), el("p", null, text));
  return m;
}

function node(icon, name, sub, isLive) {
  const n = el("div", `node${isLive ? " live" : ""}`);
  const ring = el("div", "ring");
  ring.insertAdjacentHTML("beforeend", icon); // static markup
  n.append(ring, el("p", "node-name", name), el("p", `node-sub${isLive ? " live" : ""}`, sub));
  return n;
}

function chipText(L) {
  return L ? `${L.kind === "image" ? "Image" : "Text"} · ${size(L)} · ${ago(L.ts)}` : "Nothing shared yet";
}

function renderLink(body, dev) {
  const L = state.latest, isLive = !!dev.connected_since;
  const link = el("div", "link");
  const wire = el("div", `wire${isLive ? " live" : ""}`);
  const chip = el("span", "chip-glass num", chipText(L));
  chip.id = "clip-chip";
  wire.append(chip);
  link.append(node(ICON_PC, state.pc_name, "This PC", true), wire, node(ICON_PHONE, dev.name, isLive ? "Live now" : "Page closed", isLive));
  const preview = L && L.preview ? `“${L.preview}”` : L && L.kind === "image" ? `A ${L.width} × ${L.height} image` : L ? "Previews are off in Settings." : "Copy something on this PC and it appears on your phone.";
  body.replaceChildren(link, el("p", `preview${L && (L.preview || L.kind === "image") ? "" : " muted"}`, preview));
  if (L && lastClip !== undefined && L.id !== lastClip && isLive) { // a clip just crossed the link
    requestAnimationFrame(() => {
      const p = el("span", `pulse${L.source === "windows" ? "" : " back"}`);
      p.style.setProperty("--run", `${wire.clientWidth - 12}px`);
      wire.append(p);
    });
  }
  lastClip = L ? L.id : null;
}

function renderTabs(devs, mode) {
  const tabs = $("#dev-tabs");
  tabs.hidden = mode !== "link" || devs.length < 2;
  if (tabs.hidden) return;
  tabs.replaceChildren(...devs.map((d) => {
    const b = el("button", null, d.name);
    b.setAttribute("role", "tab");
    b.setAttribute("aria-selected", String(d.id === selected));
    b.onclick = () => { selected = d.id; render(); };
    return b;
  }));
}

function renderPair(body) {
  const p = state.pairing, n = state.network;
  const fresh = p && p.expires_at > Date.now() / 1000;
  const steps = el("ol", "steps");
  steps.append(el("li", null, "Open the camera on your iPhone or Android phone."), el("li", null, "Point it at this code and tap the link that appears."), el("li", null, "Tap Pair this phone."));
  const qr = el("div", "qr");
  if (fresh) {
    if (p.url !== qrUrl) { drawQR(qrCanvas, p.qr); qrUrl = p.url; }
    qrCanvas.setAttribute("aria-label", "Pairing code for your phone camera");
    qr.append(qrCanvas);
  } else {
    const b = el("button", "btn btn-liquid btn-sm", "New code");
    b.dataset.act = "new-code";
    const box = el("div");
    box.append(el("strong", null, "Code expired"), el("p", null, "Codes last 5 minutes."), b);
    qr.append(box);
  }
  const exp = el("div", "expiry");
  const value = el("p", "exp-value num", fresh ? "" : "0:00");
  const bar = el("div", "segbar");
  bar.append(...Array.from({ length: SEGMENTS }, () => el("i")));
  if (fresh) { value.id = "exp"; bar.id = "exp-bar"; } // only a live code is counted down by tick()
  const again = el("button", "btn btn-chrome btn-sm", "New code");
  again.dataset.act = "new-code";
  exp.append(el("p", "label", fresh ? "Code expires in" : "Code expired"), value, bar, again, el("p", "fine", `Your phone will connect to ${n.ip}:${n.port}`));
  const pair = el("div", "pair");
  pair.append(steps, qr, exp);
  body.replaceChildren(pair);
}

// The pairing code in the app's look: round dots shading from navy to deep blue, rounded "eyes"
// with blue centres, and the logo in the middle (the server encodes at level H, which recovers 30%).
const MARK_PATH = "M34.88 48.60A10.05 10.05 0 0 1 39.90 29.85 M65.12 51.40A10.05 10.05 0 0 1 60.10 70.15";
function drawQR(canvas, rows) {
  const n = rows.length, quiet = 2, cell = 16, px = (n + quiet * 2) * cell;
  canvas.width = canvas.height = px;
  const ctx = canvas.getContext("2d");
  const at = (i) => (i + quiet) * cell;
  const box = (x, y, w, r) => { ctx.beginPath(); ctx.roundRect ? ctx.roundRect(x, y, w, w, r) : ctx.rect(x, y, w, w); ctx.fill(); };
  ctx.fillStyle = "#F8FAFC";
  ctx.fillRect(0, 0, px, px);

  const finder = (r, c) => (r < 7 && c < 7) || (r < 7 && c >= n - 7) || (r >= n - 7 && c < 7);
  const logo = Math.max(5, Math.round(n * 0.22) | 1);          // odd number of modules, about 5% of the area
  const lo = (n - logo) / 2, inLogo = (r, c) => r >= lo - 1 && r < lo + logo + 1 && c >= lo - 1 && c < lo + logo + 1;

  const ink = ctx.createLinearGradient(0, 0, px, px);
  ink.addColorStop(0, "#101426");
  ink.addColorStop(1, "#0B3D6B");
  ctx.fillStyle = ink;
  rows.forEach((row, r) => [...row].forEach((v, c) => {
    if (v !== "1" || finder(r, c) || inLogo(r, c)) return;
    ctx.beginPath();
    ctx.arc(at(c) + cell / 2, at(r) + cell / 2, cell * 0.46, 0, Math.PI * 2);
    ctx.fill();
  }));

  for (const [r, c] of [[0, 0], [0, n - 7], [n - 7, 0]]) {
    ctx.fillStyle = "#101426"; box(at(c), at(r), 7 * cell, 2.2 * cell);
    ctx.fillStyle = "#F8FAFC"; box(at(c) + cell, at(r) + cell, 5 * cell, 1.5 * cell);
    ctx.fillStyle = "#0284C7"; box(at(c) + 2 * cell, at(r) + 2 * cell, 3 * cell, 1.1 * cell);
  }

  const lx = at(lo), lw = logo * cell;                           // the mark on a white tile
  ctx.fillStyle = "#F8FAFC"; box(lx - cell * 0.5, lx - cell * 0.5, lw + cell, cell * 1.6);
  ctx.save();
  ctx.translate(lx, lx);
  ctx.scale(lw / 64, lw / 64);  // the two halves span about 20-80 of the mark's 100-unit box
  ctx.translate(-18, -18);
  ctx.strokeStyle = "#101426";
  ctx.lineWidth = 20.1;
  ctx.lineCap = "round";
  ctx.stroke(new Path2D(MARK_PATH));
  ctx.restore();
}

function kv(dl, rows) {
  dl.replaceChildren(...rows.map(([k, v]) => { const d = el("div"); d.append(el("dt", null, k), el("dd", null, v)); return d; }));
}

function renderSettings() {
  document.querySelectorAll("[data-setting]").forEach((i) => { if (!i.disabled) i.checked = !!state.settings[i.dataset.setting]; });
  const list = $("#set-devices");
  list.replaceChildren(...(state.devices.length ? state.devices.map((d) => {
    const li = el("li"), info = el("div");
    info.append(el("span", null, d.name), el("small", null, `${d.connected_since ? "Connected now" : d.last_seen ? `Last seen ${ago(d.last_seen)}` : "Never connected"}${d.shortcut ? " · Shortcut key on" : ""}`));
    const b = el("button", "btn btn-chrome btn-sm btn-danger", "Remove");
    b.onclick = () => revoke(d);
    li.append(info, b);
    return li;
  }) : [el("li", "fine", "No phone is paired yet.")]));
  $("#revoke-all").disabled = !state.devices.length;
  const n = state.network;
  kv($("#set-info"), [
    ["This PC", state.pc_name], ["Wi-Fi address", n.online ? n.ip : "Not connected"], ["Port", String(n.port)],
    ["Listening on", n.bind === "0.0.0.0" ? "Your local networks" : n.bind], ["Phone address", n.online ? `http://${n.ip}:${n.port}` : "—"],
    ["Data folder", state.data_dir],
  ]);
}

function tick() {
  if (!state) return;
  const now = Date.now() / 1000;
  if (view.mode === "link") $("#finding").textContent = finding();
  document.querySelectorAll("[data-since]").forEach((e) => { e.textContent = duration(now - +e.dataset.since); });
  document.querySelectorAll("[data-ago]").forEach((e) => { e.textContent = ago(+e.dataset.ago); });
  const chip = $("#clip-chip");
  if (chip) chip.textContent = chipText(state.latest);
  const p = state.pairing, exp = $("#exp");
  if (view.mode === "pair" && p && exp) {
    const left = p.expires_at - now;
    if (left <= 0) return render();
    exp.textContent = `${(left / 60) | 0}:${String((left | 0) % 60).padStart(2, "0")}`;
    const on = Math.ceil((left / p.ttl) * SEGMENTS);
    $("#exp-bar").querySelectorAll("i").forEach((s, i) => s.classList.toggle("on", i < on));
  }
}

// ------------------------------------------------------------------ actions
async function act(fn, ok) {
  try { const r = await fn(); if (ok) toast(typeof ok === "function" ? ok(r) : ok); return r || true; }
  catch (e) { toast(e.message, true); return null; }
}
const newCode = () => act(() => api("/api/admin/pairing", { method: "POST" }));

$("#link-body").addEventListener("click", (e) => { if (e.target.closest("[data-act=new-code]")) newCode(); });
$("#pair-another").onclick = async () => { pairMode = true; await newCode(); render(); };
$("#pair-cancel").onclick = () => { pairMode = false; render(); };
$("#disconnect").onclick = () => { const d = view.dev; if (d) revoke(d); };
$("#more").onclick = () => { showAll = !showAll; render(); };

function revoke(d) {
  if (!confirm(`Disconnect ${d.name}? It will need to scan a new code to pair again.`)) return;
  act(() => api(`/api/admin/devices/${encodeURIComponent(d.id)}/revoke`, { method: "POST" }), `${d.name} disconnected`);
}
const clear = () => {
  if (confirm("Clear Recent and forget what SyncLink is holding? Your Windows clipboard is not touched.")) act(() => api("/api/admin/history/clear", { method: "POST" }), "Activity cleared");
};
$("#clear").onclick = clear;
$("#set-clear").onclick = clear;
$("#revoke-all").onclick = () => {
  if (confirm("Disconnect every phone? Each will need to scan a new code.")) act(() => api("/api/admin/devices/revoke-all", { method: "POST" }), "All phones disconnected");
};
$("#push").onclick = () => act(() => api("/api/admin/push", { method: "POST" }),
  (r) => (r.status === "duplicate" ? "Already shared" : r.status === "skipped" ? "Not sent: protected or too large" : "Clipboard sent"));

document.querySelectorAll("[data-setting]").forEach((inp) => inp.addEventListener("change", async () => {
  inp.disabled = true;
  const key = inp.dataset.setting;
  const ok = await act(() => api("/api/admin/settings", { method: "POST", body: { [key]: inp.checked } }));
  inp.disabled = false;
  if (!ok) { inp.checked = !inp.checked; return; }
  const stamp = document.querySelector(`[data-saved="${key}"]`);
  stamp.classList.add("show");
  setTimeout(() => stamp.classList.remove("show"), 1600);
}));
