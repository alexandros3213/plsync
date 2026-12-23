// Boot, hash router and the persistent chrome (header, dock, palette, drawer).
import {
  $, $$, THEME_AXES, api, esc, fmtAgo, fmtClock, fmtTime, getTheme, hydrateIcons, icon, loadManifest, setTheme,
  downloadDetails, fmtEta, syncActivity, syncNow, syncSteps, toast, triggerLabel,
} from "./core.js";
import * as pages from "./pages.js";
import { initTooltips, openDialog } from "./ui.js";
import { helpTip, showHelp } from "./help.js";
import * as voice from "./voice.js";

const ROUTES = { "": pages.home, playlists: pages.playlists, queue: pages.queue, discover: pages.discover, review: pages.review, logs: pages.logs, settings: pages.settings, plugins: pages.plugins, health: pages.health, wrapped: pages.wrapped };
let currentRoute = "";
let cleanup = null;
let running = false;

// ---- router -----------------------------------------------------------------
async function route() {
  const [path, query = ""] = location.hash.replace(/^#\/?/, "").split("?");
  const name = ROUTES[path] ? path : "";
  currentRoute = name;
  updateTopBar(liveLast);
  if (typeof cleanup === "function") cleanup();
  cleanup = null;
  $$("dialog[open]").forEach((d) => d.close());  // a dialog belongs to the page it was opened on
  $$(".dock a.nav").forEach((a) => {
    const current = (a.dataset.route === "home" ? "" : a.dataset.route) === name;
    if (current) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  });
  const host = $("#page");
  const root = document.createElement("div");
  root.className = "entering";
  root.innerHTML = '<div class="skeleton" aria-hidden="true"><i></i><i></i><i></i></div>';
  host.replaceChildren(root);
  setTimeout(() => root.classList.remove("entering"), 900);
  try {
    cleanup = await ROUTES[name](root, new URLSearchParams(query));
  } catch (err) {
    root.innerHTML = `<div class="card"><div class="eyebrow">Error</div><p>${esc(err.message)}</p></div>`;
    if (err.status === 401) location.reload();
  }
  document.title = `${name ? name[0].toUpperCase() + name.slice(1) + " · " : ""}plsync`;
}

// ---- sync actions ------------------------------------------------------------
async function startSync(force = false) {
  try {
    await api(`/sync${force ? "?force=true" : ""}`, { method: "POST" });
    toast(force ? "Forced sync started (removal threshold ignored once)" : "Sync started");
    liveOpen = false;
    document.dispatchEvent(new CustomEvent("syncrequested"));
  } catch (err) { toast(err.message, "error"); }
}

function setRunning(on) {
  running = on;
  $("#status-dot").dataset.on = String(on);
  $("#version-badge").dataset.running = String(on);
  document.dispatchEvent(new CustomEvent("syncstate", { detail: { running: on } }));
  if (!on) refreshNextRun();
}

// ---- top bar: sync label and status pill ------------------------------------------------------
let nextRun = null;
async function refreshNextRun() {
  try { nextRun = (await api("/api/status")).next_scheduled_run || null; } catch { /* */ }
  updateTopBar(liveLast);
}
const shortTime = fmtClock;
function updateTopBar(p) {
  const on = !!p?.running;
  const dlPhase = p?.phase === "downloading" || p?.phase === "upgrading";
  const count = on && dlPhase && p.total ? `<span class="num">${p.done}/${p.total}</span> · ` : "";
  const pill = $("#status-pill");
  pill.dataset.running = String(Boolean(on));
  if (on) {
    const d = p.download;
    const what = d?.phase === "searching" ? "searching" : d?.phase === "queued" ? "queued"
      : d?.percent != null ? `${Math.round(d.percent)}%` : (PHASE_WORDS[p.phase] || "working");
    pill.innerHTML = `${icon(d?.phase === "searching" ? "search" : "download")}<span class="pill-text">${count}${esc(what)}${p.current ? ` · ${esc(p.current)}` : ""}</span>`;
    pill.dataset.tooltip = "Show what the sync is doing";
  } else {
    pill.innerHTML = `${icon("clock")}<span class="pill-text">Idle${nextRun ? ` · next sync ${esc(shortTime(nextRun))}` : ""}</span>`;
    pill.dataset.tooltip = "Open the queue";
  }
}
const desktop = () => matchMedia("(min-width: 900px)").matches;
const PHASE_WORDS = { starting: "starting", scraping: "reading Spotify", enriching: "looking up albums",
  library: "checking your library", connecting: "connecting to Soulseek", downloading: "downloading",
  upgrading: "looking for better copies", artwork: "adding covers", playlists: "writing playlists" };
function openStatus() {
  if (desktop()) { popupMin = false; popupDismissed = null; }
  else { liveOpen = true; liveDismissed = null; window.scrollTo({ top: 0, behavior: "smooth" }); }
  if (liveLast) renderLive(liveLast);
}

let liveOpen = false;
let liveDismissed = null;
let popupMin = false;
let popupDismissed = null;
// Desktop: a corner popup with the download details. Phones: the bar under the header.
function renderPopup(p, show) {
  const pop = $("#dl-popup");
  pop.hidden = !show || popupDismissed === p.run_id;
  if (pop.hidden) return;
  pop.classList.toggle("min", popupMin);
  const head = `<div class="pop-head"><span class="eyebrow">${p.running ? esc(triggerLabel(p)) : p.stopped ? "Sync stopped by you" : "Sync finished"}</span>
    <div class="row" style="gap:4px">
      <button class="ghost icon-only pop-btn" id="pop-min" aria-label="${popupMin ? "Expand" : "Minimise"}" data-tooltip="${popupMin ? "Expand" : "Minimise"}">${popupMin ? "+" : "–"}</button>
      <button class="ghost icon-only" id="pop-close" aria-label="Hide until the next sync" data-tooltip="Hide until the next sync">${icon("x")}</button>
    </div></div>`;
  if (!p.running) {
    pop.innerHTML = `${head}<div class="headline">${icon("check")} ${esc(p.summary || "Done")}</div>`;
    return;
  }
  if (popupMin) {
    const d = p.download;
    pop.innerHTML = `${head}<div class="sub pop-mini">${esc(p.current || p.step || "Working")}${d?.percent != null && d.phase === "downloading" ? ` · ${Math.round(d.percent)}%` : ""}${d?.eta_s ? ` · ${fmtEta(d.eta_s)} left` : ""}</div>`;
    return;
  }
  pop.innerHTML = `${head}${syncNow(p)}${downloadDetails(p)}
    <div class="row" style="gap:6px"><a class="btn" href="#/queue">${icon("queue")}Queue</a>
      <button id="pop-more" aria-expanded="${liveOpen}">${liveOpen ? "Less" : "Steps & log"}</button>
      ${stopButton(p)}</div>
    ${liveOpen ? `<div class="live-more single">${syncSteps(p)}${syncActivity(p, 8)}</div>` : ""}`;
}
function renderLive(p) {
  liveLast = p;
  updateTopBar(p);
  const bar = $("#live");
  const recent = !p.running && p.finished_at && Date.now() - new Date(p.finished_at).getTime() < 30_000;
  const show = p.running || (recent && liveDismissed !== p.run_id);
  if (desktop()) {
    bar.hidden = true;
    document.body.classList.remove("live-on");
    renderPopup(p, p.running || recent);
    return;
  }
  $("#dl-popup").hidden = true;
  bar.hidden = !show;
  document.body.classList.toggle("live-on", show);
  if (!show) return;
  const head = p.running ? `<div class="eyebrow" style="margin-bottom:4px">${esc(triggerLabel(p))}</div>${syncNow(p)}${liveOpen ? downloadDetails(p) : ""}`
    : `<div class="sync-now"><div class="headline">${icon("check")} ${esc(p.summary ? `${p.stopped ? "Stopped by you" : "Finished"}: ${p.summary}` : "Sync finished")}</div></div>`;
  bar.innerHTML = `<div class="live-row">${head}
      <div class="live-actions">
        ${p.running ? stopButton(p, "ghost") : ""}
        <button class="ghost" id="live-more" aria-expanded="${liveOpen}">${liveOpen ? "Less" : "Details"}</button>
        ${p.running ? "" : `<button class="ghost icon-only" id="live-close" aria-label="Dismiss">${icon("x")}</button>`}
      </div></div>
    ${liveOpen ? `<div class="live-more">${syncSteps(p)}${syncActivity(p, 10)}</div>` : ""}`;
}
// Stop after the current song (the playlist files are still written).
function stopButton(p, cls = "") {
  return p.stopping ? `<button class="${cls}" disabled>${icon("clock")}Stopping…</button>`
    : `<button class="${cls} js-stop" data-tooltip="Finishes the song it is on, writes the playlists, then stops">${icon("pause")}Stop after this song</button>`;
}
async function stopSync() {
  try {
    const r = await api("/sync/cancel", { method: "POST" });
    toast(r.message);
    poll();
  } catch (err) { toast(err.message, "error"); }
}

let liveLast = null;
function wireLive() {
  document.addEventListener("click", (e) => { if (e.target.closest(".js-stop")) stopSync(); });
  // One delegated handler: the bar is re-rendered on every poll.
  $("#live").addEventListener("click", (e) => {
    if (!liveLast) return;
    if (e.target.closest("#live-more")) { liveOpen = !liveOpen; renderLive(liveLast); }
    else if (e.target.closest("#live-close")) { liveDismissed = liveLast.run_id; renderLive(liveLast); }
  });
  $("#dl-popup").addEventListener("click", (e) => {
    if (!liveLast) return;
    if (e.target.closest("#pop-min")) { popupMin = !popupMin; renderLive(liveLast); }
    else if (e.target.closest("#pop-close")) { popupDismissed = liveLast.run_id; renderLive(liveLast); }
    else if (e.target.closest("#pop-more")) { liveOpen = !liveOpen; renderLive(liveLast); }
  });
  $("#status-pill").addEventListener("click", () => {
    if (running) openStatus();
    else location.hash = "#/queue";
  });
  addEventListener("resize", () => { if (liveLast) renderLive(liveLast); });
  refreshNextRun();
}

function applyProgress(p) {
  renderLive(p);
  document.dispatchEvent(new CustomEvent("syncprogress", { detail: p }));
  if (p.running !== running) {
    setRunning(p.running);
    if (!p.running) { if (!location.hash.includes("settings")) route(); }
  }
}
function applyAttention(a) {
  const n = a.review || 0;
  document.dispatchEvent(new CustomEvent("attention", { detail: n }));
  const rc = $("#review-count");
  rc.hidden = !n;
  rc.textContent = n;
}
async function poll() {
  try {
    const [p, a] = await Promise.all([api("/api/sync/progress"), api("/api/attention/counts")]);
    applyProgress(p);
    applyAttention(a);
  } catch { /* ignore transient errors */ }
}

// Live updates: the server pushes progress as it changes (server-sent events).
// While the stream is down, the loop in boot() polls instead.
let streamUp = false;
function openStream() {
  if (!("EventSource" in window)) return;
  const es = new EventSource("/api/sync/stream");
  const read = (fn) => (e) => { try { fn(JSON.parse(e.data)); } catch { /* bad event: skip it */ } };
  es.addEventListener("open", () => { streamUp = true; });
  es.addEventListener("progress", read(applyProgress));
  es.addEventListener("attention", read(applyAttention));
  es.addEventListener("error", () => {
    streamUp = false;  // EventSource reconnects by itself; if it gave up, try again later
    if (es.readyState === EventSource.CLOSED) setTimeout(openStream, 15000);
  });
}

// ---- phone app (install) and signing out -------------------------------------------
let installEvent = null;
addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); installEvent = e; });
addEventListener("appinstalled", () => { installEvent = null; toast("Installed. Open plsync from your home screen."); });
const standalone = () => matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;

async function installApp() {
  if (standalone()) { toast("This is the installed app already."); return; }
  if (installEvent) {
    installEvent.prompt();
    await installEvent.userChoice.catch(() => null);
    installEvent = null;
    return;
  }
  const ios = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  const body = !isSecureContext
    ? `<p>Installing needs a secure <b>https://</b> address. Open plsync through its Tailscale HTTPS address
        (it looks like <code>https://&lt;server&gt;.&lt;tailnet&gt;.ts.net</code>), sign in, and try again.</p>`
    : ios
      ? `<ol style="margin:0;padding-left:20px;line-height:1.7"><li>Open this page in <b>Safari</b>.</li>
          <li>Tap <b>Share</b> (the square with an arrow).</li><li>Tap <b>Add to Home Screen</b>, then <b>Add</b>.</li></ol>`
      : `<ol style="margin:0;padding-left:20px;line-height:1.7"><li>Open the browser menu (<b>⋮</b>).</li>
          <li>Choose <b>Install app</b> or <b>Add to Home screen</b>.</li></ol>
         <p class="faint" style="margin-top:10px">If neither is there, reload the page once and try again.</p>`;
  openDialog({ eyebrow: "Phone app", title: "Install plsync", body, submit: "OK", cancel: "Close", onSubmit: () => {} });
}

async function signOut(everywhere = false) {
  if (everywhere && !confirm("Sign out on every phone and browser? Each one needs the access token again.")) return;
  try { await api(everywhere ? "/api/sessions/revoke" : "/logout", { method: "POST" }); } catch { /* signed out anyway */ }
  location.href = "/login?signedout=1";
}


// ---- theme switcher --------------------------------------------------------------
const SWATCH = { monochrome: "#ffffff", oled: "#000000", amber: "#ffb000", emerald: "#34d399", nord: "#88c0d0", sepia: "#ead7b7", blossom: "#f6b3c8" };
function drawThemePanel() {
  const opt = (axis, v, label = v) => `<button class="chip" data-axis="${axis}" data-v="${v}" aria-pressed="${(axis === "scheme" ? document.documentElement.dataset.scheme : getTheme(axis)) === v}">${esc(label)}</button>`;
  $("#theme-panel").innerHTML = `
    <div><div class="eyebrow" style="margin-bottom:6px">Scheme</div><div class="opts">
      ${opt("scheme", "system")}${opt("scheme", "dark")}${opt("scheme", "light")}</div></div>
    <div><div class="eyebrow" style="margin-bottom:6px">Palette</div><div class="opts">
      ${THEME_AXES.palette.map((p) => `<button class="swatch" data-axis="palette" data-v="${p}" aria-pressed="${getTheme("palette") === p}"
        style="background:${SWATCH[p]}" aria-label="${p}" data-tooltip="${p}"></button>`).join("")}</div></div>
    <div><div class="eyebrow" style="margin-bottom:6px">Corners</div><div class="opts">${THEME_AXES.radius.map((r) => opt("radius", r)).join("")}</div></div>
    <div><div class="eyebrow" style="margin-bottom:6px">Text font</div><div class="opts">${opt("font", "mono", "Geist Mono")}${opt("font", "departure", "Departure")}${opt("font", "regular", "System")}</div></div>
    <div><div class="eyebrow" style="margin-bottom:6px">Headings &amp; labels</div><div class="opts">${opt("heading", "body", "Same as text")}${opt("heading", "silkscreen", "Silkscreen")}${opt("heading", "press", "Press Start")}</div></div>
    <div class="row" style="justify-content:space-between;align-items:flex-start">
      <div><div class="eyebrow" style="margin-bottom:6px">Icons</div><div class="opts">${opt("icons", "pixel")}${opt("icons", "classic")}</div></div>
      <div><div class="eyebrow" style="margin-bottom:6px">Sounds</div><div class="opts">${opt("sound", "off")}${opt("sound", "on")}</div></div>
    </div>
    <div><div class="eyebrow" style="margin-bottom:6px">Motion ${helpTip("theme.motion")}</div><div class="opts">${opt("motion", "full", "Full")}${opt("motion", "default", "Standard")}${opt("motion", "reduced", "Off")}</div></div>
    <div><div class="eyebrow" style="margin-bottom:6px">C-90's voice ${helpTip("theme.voice")}</div><div class="opts">${opt("voice", "on")}${opt("voice", "off")}
      <input type="range" id="voice-vol" min="0" max="1" step="0.05" value="${voice.volume()}" aria-label="Voice volume" style="flex:1;min-width:90px"${getTheme("voice") === "off" ? " disabled" : ""}></div></div>
    <div><div class="eyebrow" style="margin-bottom:6px">Snark level ${helpTip("theme.snark")}</div><div class="opts">${opt("snark", "full", "Full edgy")}${opt("snark", "tips", "Tips only")}${opt("snark", "off", "Off")}</div></div>
    ${standalone() ? "" : `<div><div class="eyebrow" style="margin-bottom:6px">Phone app ${helpTip("theme.install")}</div><div class="opts">
      <button class="chip" id="install-app">${icon("download")}Install plsync</button></div></div>`}`;
}

// ---- command palette ----------------------------------------------------------------
let paletteItems = [];
let paletteSel = 0;
let trackCache = null;

function baseCommands() {
  const go = (h) => () => { location.hash = h; };
  return [
    { label: "Sync now", hint: "action", icon: "sync", run: () => startSync() },
    { label: "Stop the sync after this song", hint: "action", icon: "pause", run: () => stopSync() },
    { label: "Force sync (ignore removal threshold once)", hint: "action", icon: "sync", run: () => confirm("Ignore the removal safety threshold for this run?") && startSync(true) },
    { label: "Rescan library folder", hint: "action", icon: "folder", run: async () => { try { await api("/api/library/rescan", { method: "POST" }); toast("Library rescan started"); } catch (e) { toast(e.message, "error"); } } },
    { label: "Accept all owned tracks", hint: "action", icon: "check", run: async () => { const r = await api("/api/review/accept-all", { method: "POST" }); toast(`Accepted ${r.accepted}`); } },
    { label: "System info", hint: "action", icon: "monitor", run: () => toggleDrawer() },
    { label: "Home", hint: "page", icon: "home", run: go("#/") },
    { label: "Playlists", hint: "page", icon: "playlist", run: go("#/playlists") },
    { label: "Review: listen & decide", hint: "page", icon: "review", run: go("#/review?view=decide") },
    { label: "Review: not found", hint: "page", icon: "notfound", run: go("#/review?view=missing") },
    { label: "Review: lower quality", hint: "page", icon: "download", run: go("#/review?view=lower") },
    { label: "Discover new music", hint: "page", icon: "discover", run: go("#/discover") },
    { label: "Queue: what the sync is doing", hint: "page", icon: "queue", run: go("#/queue") },
    { label: "Discover: find suggestions", hint: "action", icon: "discover", run: async () => { const r = await api("/api/discovery/generate", { method: "POST" }); toast(r.message); location.hash = "#/discover"; } },
    { label: "Logs", hint: "page", icon: "logs", run: go("#/logs") },
    { label: "Download logs (run, history, worker log)", hint: "page", icon: "export", run: go("#/logs") },
    { label: "Discover Weekly: add or change", hint: "page", icon: "weekly", run: go("#/discover") },
    { label: "Settings: profiles & backup", hint: "page", icon: "settings", run: go("#/settings?jump=g-profiles") },
    { label: "Export settings file (with playlists)", hint: "action", icon: "export", run: () => { location.href = "/api/settings/export?playlists=true"; } },
    { label: "Load settings file", hint: "action", icon: "folder", run: go("#/settings?jump=g-profiles") },
    { label: "Settings: logins (credentials)", hint: "page", icon: "key", run: go("#/settings?jump=g-creds") },
    { label: "Settings", hint: "page", icon: "settings", run: go("#/settings") },
    { label: "Plugins (lyrics and more)", hint: "page", icon: "folder", run: go("#/plugins") },
    { label: "Library health (formats, fakes, duplicates, leftovers)", hint: "page", icon: "monitor", run: go("#/health") },
    { label: "Add to the Inbox… (links or Artist - Title)", hint: "action", icon: "plus", run: () => pages.inboxDialog() },
    { label: "Wrapped: your year in plsync", hint: "page", icon: "palette", run: go("#/wrapped") },
    { label: "Mixtapes: downloads of the last 24 hours", hint: "action", icon: "export", run: () => pages.mixtapesDialog().catch((e) => toast(e.message, "error")) },
    { label: "Install the phone app", hint: "action", icon: "download", run: () => installApp() },
    { label: "Sign out on this device", hint: "action", icon: "key", run: () => signOut() },
    { label: "Sign out on every device", hint: "action", icon: "key", run: () => signOut(true) },
    { label: "Toggle dark / light", hint: "theme", icon: "moon", run: () => setTheme("scheme", document.documentElement.classList.contains("dark") ? "light" : "dark") },
    { label: "Toggle pixel / classic icons", hint: "theme", icon: "palette", run: () => setTheme("icons", getTheme("icons") === "pixel" ? "classic" : "pixel") },
    { label: "Toggle motion (full / off)", hint: "theme", icon: "palette", run: () => setTheme("motion", getTheme("motion") === "reduced" ? "full" : "reduced") },
    { label: "Toggle C-90's voice", hint: "theme", icon: "palette", run: () => setTheme("voice", getTheme("voice") === "off" ? "on" : "off") },
  ];
}

async function openPalette() {
  $("#palette-overlay").dataset.open = "true";
  const input = $("#palette-input");
  input.value = "";
  input.focus();
  renderPalette("");
  if (!trackCache) {
    try {
      const [tracks, lists, prof] = await Promise.all([api("/api/tracks"), api("/api/playlists"),
        api("/api/profiles").catch(() => ({ profiles: [] }))]);
      trackCache = { tracks, lists, profiles: prof.profiles };
      renderPalette(input.value);
    } catch { trackCache = { tracks: [], lists: [], profiles: [] }; }
  }
}
function closePalette() { $("#palette-overlay").dataset.open = "false"; }

function renderPalette(q) {
  const needle = q.trim().toLowerCase();
  let items = baseCommands();
  if (trackCache) {
    items = items.concat(trackCache.lists.map((p) => ({ label: p.name || p.id, hint: "playlist", icon: "playlist", run: () => { location.hash = `#/playlists?id=${p.id}`; } })));
    items = items.concat((trackCache.profiles || []).map((pr) => ({ label: `Apply profile: ${pr.name}`, hint: pr.builtin ? "built-in profile" : "profile", icon: "check",
      run: async () => {
        try {
          const r = await api("/api/profiles/apply", { method: "POST", body: { id: pr.id } });
          toast(`“${r.name}” applied. Undo: apply “${r.backup}”.`);
          if (currentRoute === "settings") route();
        } catch (e) { toast(e.message, "error"); }
      } })));
    if (needle.length >= 2) {
      items = items.concat(trackCache.tracks.filter((t) => `${t.title} ${t.artists_json}`.toLowerCase().includes(needle)).slice(0, 30)
        .map((t) => ({ label: `${t.title} — ${JSON.parse(t.artists_json).join(", ")}`, hint: t.status, icon: "search", run: () => { location.hash = `#/playlists?q=${encodeURIComponent(t.title)}`; } })));
    }
  }
  paletteItems = needle ? items.filter((i) => i.label.toLowerCase().includes(needle)) : items;
  // Quick drop: a pasted link or "Artist - Title" can go straight into the Inbox.
  const raw = q.trim();
  if (/^https?:\/\/\S+/.test(raw) || /\S\s+[-–—]\s+\S/.test(raw)) {
    paletteItems.unshift({ label: `Add to the Inbox: ${raw.length > 70 ? `${raw.slice(0, 70)}…` : raw}`, hint: "quick drop", icon: "plus",
      run: () => pages.addToInbox(raw).catch((e) => toast(e.message, "error")) });
  }
  paletteSel = 0;
  $("#palette-list").innerHTML = paletteItems.length ? paletteItems.map((it, i) => `<li role="option" data-i="${i}" aria-selected="${i === 0}">${icon(it.icon)}<span>${esc(it.label)}</span><span class="hint">${esc(it.hint)}</span></li>`).join("")
    : '<li class="faint">No matches</li>';
}
function movePalette(d) {
  if (!paletteItems.length) return;
  paletteSel = (paletteSel + d + paletteItems.length) % paletteItems.length;
  $$("#palette-list li").forEach((li, i) => li.setAttribute("aria-selected", String(i === paletteSel)));
  $(`#palette-list li[data-i="${paletteSel}"]`)?.scrollIntoView({ block: "nearest" });
}
function runPalette(i) {
  const it = paletteItems[i];
  closePalette();
  if (it) it.run();
}

// ---- drawer (system info) ---------------------------------------------------------------
async function toggleDrawer() {
  const d = $("#drawer");
  const open = d.dataset.open !== "true";
  d.dataset.open = String(open);
  $("#drawer-toggle").setAttribute("aria-expanded", String(open));
  if (!open) return;
  d.innerHTML = '<div class="eyebrow">System</div><p class="muted">Loading…</p>';
  try {
    const [v, lib, st] = await Promise.all([api("/api/version"), api("/api/library"), api("/api/status")]);
    d.innerHTML = `<div class="spread"><div class="eyebrow">System</div><span class="drawer-brand"><img src="/static/pwa/icon-192.png" alt="" width="28" height="28"><span class="display">PL//</span></span></div>
      <dl class="num"><dt>Version</dt><dd>${esc(v.version)} (schema ${v.schema})</dd>
      <dt>Music folder</dt><dd>${esc(lib.music_dir)}</dd>
      <dt>Library index</dt><dd>${lib.files ?? 0} files${lib.untagged ? `, ${lib.untagged} without tags` : ""} · scanned ${fmtAgo(lib.last_scan)}</dd>
      <dt>Owned tracks</dt><dd>${lib.owned_tracks}</dd>
      <dt>Next sync</dt><dd>${st.next_scheduled_run ? fmtTime(st.next_scheduled_run) : "not scheduled"}</dd>
      <dt>Health</dt><dd><a href="/health" target="_blank" rel="noopener">/health</a></dd></dl>
      <p class="faint" style="font-size:11.5px;margin:10px 0 0">Free software (GPL-3.0), provided as is, without warranty.
        You alone are responsible for how you use plsync and for following copyright law and the terms of the services it uses;
        it does not endorse piracy, and its author is not liable for any damage or misuse. Not affiliated with Spotify, Deezer,
        Soulseek, slskd or Navidrome.</p>`;
  } catch (err) { d.innerHTML = `<p>${esc(err.message)}</p>`; }
}

// ---- boot ---------------------------------------------------------------------------------
async function boot() {
  await loadManifest();
  hydrateIcons();
  drawThemePanel();
  api("/api/version").then((v) => { $("#version-text").textContent = `v${v.version}`; }).catch(() => {});

  initTooltips();
  document.addEventListener("click", (e) => {
    const q = e.target.closest("[data-help]");
    if (!q) return;
    e.preventDefault();
    e.stopPropagation();
    showHelp(q.dataset.help, q);
  });
  $("#theme-panel").addEventListener("input", (e) => { if (e.target.id === "voice-vol") voice.setVolume(Number(e.target.value)); });

  document.addEventListener("click", (e) => {
    if (!e.target.closest("[data-action='sync']")) return;
    if (running) openStatus(); else startSync();
  });

  $("#theme-panel").addEventListener("click", (e) => {
    if (e.target.closest("#install-app")) { installApp(); return; }
    const b = e.target.closest("[data-axis]");
    if (!b) return;
    setTheme(b.dataset.axis, b.dataset.v);
    drawThemePanel();
  });
  const setThemePanel = (open) => {
    const p = $("#theme-panel"), t = $("#theme-toggle");
    if (open) {
      // anchor above the toggle, kept inside the viewport
      const r = t.getBoundingClientRect();
      p.style.bottom = `${Math.max(16, innerHeight - r.top + 12)}px`;
      p.style.right = `${Math.max(16, Math.min(innerWidth - r.right, innerWidth - 16 - Math.min(330, innerWidth - 32)))}px`;
    }
    p.dataset.open = String(open);
    t.setAttribute("aria-expanded", String(open));
  };
  $("#theme-toggle").addEventListener("click", (e) => {
    e.stopPropagation();
    setThemePanel($("#theme-panel").dataset.open !== "true");
  });
  document.addEventListener("click", (e) => {
    if ($("#theme-panel").dataset.open === "true" && !e.composedPath().some((n) => n.id === "theme-panel" || n.id === "theme-toggle")) setThemePanel(false);
  });
  addEventListener("resize", () => { if ($("#theme-panel").dataset.open === "true") setThemePanel(true); });
  // Hover-expandable on devices with a mouse, as the UI spec asks; click/tap still toggles.
  if (matchMedia("(hover: hover) and (pointer: fine)").matches) {
    let hideTimer = null;
    let openedByHover = false;
    const keep = () => clearTimeout(hideTimer);
    const leave = () => {
      if (!openedByHover) return;
      hideTimer = setTimeout(() => { setThemePanel(false); openedByHover = false; }, 250);
    };
    $("#theme-toggle").addEventListener("pointerenter", () => {
      keep();
      if ($("#theme-panel").dataset.open !== "true") { setThemePanel(true); openedByHover = true; }
    });
    $("#theme-toggle").addEventListener("pointerleave", leave);
    $("#theme-panel").addEventListener("pointerenter", keep);
    $("#theme-panel").addEventListener("pointerleave", leave);
    // A click while it is hover-open pins it open instead of closing it.
    $("#theme-toggle").addEventListener("click", (e) => {
      if (openedByHover) { openedByHover = false; keep(); e.stopImmediatePropagation(); }
    }, true);
  }
  document.addEventListener("themechange", () => hydrateIcons());

  $("#open-palette").addEventListener("click", openPalette);
  $("#palette-overlay").addEventListener("click", (e) => { if (e.target.id === "palette-overlay") closePalette(); });
  $("#palette-input").addEventListener("input", (e) => renderPalette(e.target.value));
  $("#palette-list").addEventListener("click", (e) => { const li = e.target.closest("li[data-i]"); if (li) runPalette(Number(li.dataset.i)); });
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); openPalette(); return; }
    if ($("#palette-overlay").dataset.open === "true") {
      if (e.key === "Escape") closePalette();
      else if (e.key === "ArrowDown") { e.preventDefault(); movePalette(1); }
      else if (e.key === "ArrowUp") { e.preventDefault(); movePalette(-1); }
      else if (e.key === "Enter") { e.preventDefault(); runPalette(paletteSel); }
    } else if (e.key === "Escape") {
      setThemePanel(false);
      $("#drawer").dataset.open = "false";
      $("#ctx").dataset.open = "false";
    }
  });

  $("#drawer-toggle").addEventListener("click", toggleDrawer);
  $("#version-badge").addEventListener("click", toggleDrawer);
  document.addEventListener("reviewchange", poll);

  // keep page content clear of the floating dock
  const ro = new ResizeObserver(() => {
    const h = $(".bottom-chrome").getBoundingClientRect().height;
    document.documentElement.style.setProperty("--chrome-h", `${Math.ceil(h + 24)}px`);
  });
  ro.observe($(".bottom-chrome"));

  window.addEventListener("hashchange", route);
  await route();
  await poll();
  wireLive();
  openStream();
  const loop = async () => { if (!streamUp) await poll(); setTimeout(loop, running ? 1500 : 4000); };
  setTimeout(loop, 1500);
  if (new URLSearchParams(location.search).get("do") === "sync") {  // the app's "Sync now" shortcut
    history.replaceState(null, "", `/${location.hash}`);
    if (!running) startSync();
  }
  if ("serviceWorker" in navigator && isSecureContext) {
    navigator.serviceWorker.register("/sw.js").catch(() => { /* the app still works without it */ });
  }
  document.addEventListener("syncrequested", () => { setRunning(true); poll(); });

  const lazy = window.requestIdleCallback || ((fn) => setTimeout(fn, 600));
  lazy(() => import("./mascot.js").then((m) => m.start()).catch(() => { /* optional */ })
    .finally(() => import("./plugin-ui.js").then((m) => m.start()).catch(() => { /* no UI plugins */ })));
  import("./sfx.js").then((m) => m.start()).catch(() => { /* no WebAudio: silent */ });
}

boot();
