// Shared helpers: API client, icons, toasts, theme state, small DOM utilities,
// and hand-built charts (no chart library; everything uses var(--primary)).
import { LUCIDE } from "./lucide.js";

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

export const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => (
  { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

export const fmtNum = (n) => (n ?? 0).toLocaleString("en-US");

// One date style everywhere: "Nov 22, 2026, 07:03" (24 h), "Nov 16, 2026" for days, "07:03" for clock times.
const toDate = (v) => {
  if (v instanceof Date) return v;
  const s = String(v);
  // "2026-11-16" is a calendar day: read it as local midnight, not UTC.
  if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return new Date(`${s}T00:00:00`);
  return new Date(s.endsWith("Z") || s.includes("+") ? s : s + "Z");
};
const DAY_FMT = { year: "numeric", month: "short", day: "numeric" };
const CLOCK_FMT = { hour: "2-digit", minute: "2-digit", hourCycle: "h23" };

export function fmtTime(iso) {
  if (!iso) return "never";
  const d = toDate(iso);
  if (Number.isNaN(d.getTime())) return esc(iso);
  return d.toLocaleString("en-US", { ...DAY_FMT, ...CLOCK_FMT });
}

export function fmtDate(iso) {
  if (!iso) return "";
  const d = toDate(iso);
  if (Number.isNaN(d.getTime())) return esc(iso);
  return d.toLocaleDateString("en-US", DAY_FMT);
}

export function fmtClock(iso) {
  const d = toDate(iso);
  if (Number.isNaN(d.getTime())) return "";
  const sameDay = d.toDateString() === new Date().toDateString();
  return sameDay ? d.toLocaleTimeString("en-US", CLOCK_FMT)
    : d.toLocaleString("en-US", { weekday: "short", ...CLOCK_FMT });
}

export function fmtAgo(iso) {
  if (!iso) return "never";
  const d = new Date(iso.endsWith("Z") || iso.includes("+") ? iso : iso + "Z");
  const s = Math.round((Date.now() - d.getTime()) / 1000);
  if (Number.isNaN(s)) return iso;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} d ago`;
}

export const fmtDur = (ms) => {
  if (!ms && ms !== 0) return "";
  const s = Math.round(ms / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
};

// ---- API ------------------------------------------------------------------
let toLogin = false;
export async function api(path, opts = {}) {
  // The header tells the server not to answer 401 with the browser's sign-in box.
  const init = { credentials: "same-origin", ...opts, headers: { "X-Requested-With": "plsync", ...(opts.headers || {}) } };
  if (opts.body !== undefined && typeof opts.body !== "string") {
    init.body = JSON.stringify(opts.body);
    init.headers["Content-Type"] = "application/json";
  }
  const r = await fetch(path, init);
  if (r.status === 401 && !toLogin) {  // signed out (or the token changed): show the login page
    toLogin = true;
    location.href = `/login?next=${encodeURIComponent("/" + location.hash)}`;
  }
  if (!r.ok) {
    let detail = r.statusText;
    try { const j = await r.json(); detail = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* not json */ }
    const err = new Error(detail || `HTTP ${r.status}`);
    err.status = r.status;
    throw err;
  }
  return r.status === 204 ? null : r.json();
}

// ---- icons ----------------------------------------------------------------
// Pixel icons come from sprites/manifest.json (exported with Aseprite). The
// classic Lucide icon is always rendered too and CSS shows exactly one of the
// two; icons without a pixel version fall back to classic in pixel mode.
let manifest = { icons: [], mascot: null, badges: {} };
export async function loadManifest() {
  try {
    const r = await fetch("/static/sprites/manifest.json", { credentials: "same-origin" });
    if (r.ok) manifest = await r.json();
  } catch { /* no sprites yet: classic icons only */ }
  return manifest;
}
export const sprites = () => manifest;

export function icon(name, label = "") {
  const aria = label ? `role="img" aria-label="${esc(label)}"` : 'aria-hidden="true"';
  const svg = LUCIDE[name] ? `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${LUCIDE[name]}</svg>` : "";
  const hasPx = manifest.icons?.includes(name);
  const px = hasPx ? `<span class="icon px" style="--src:url('/static/sprites/icons/${name}.png')"></span>` : "";
  return `<span class="iconset" ${aria}>${px}<span class="icon lc${hasPx ? " has-px" : ""}">${svg}</span></span>`;
}

export function hydrateIcons(root = document) {
  $$("[data-icon]", root).forEach((el) => { el.innerHTML = icon(el.dataset.icon); });
}

// Status / outcome -> icon + label
const STATUS = {
  done: ["download", "In library"], owned: ["owned", "Owned"], pending: ["clock", "Pending"],
  searching: ["search", "Searching"], downloading: ["sync", "Downloading"], failed: ["failed", "Failed"],
  removed: ["skip", "Removed"], downloaded: ["download", "Downloaded"], not_found: ["notfound", "Not found"],
  mismatch: ["mismatch", "Mismatch"], deferred: ["clock", "Deferred"], unchanged: ["check", "Unchanged"],
  held: ["review", "Near match"], skipped: ["skip", "Skipped"], uploaded: ["download", "Your upload"],
  fallback: ["download", "Lower quality"], upgraded: ["check", "Upgraded"],
};
export const statusLabel = (s) => (STATUS[s] || ["clock", s])[1];
export function statusTag(s) {
  const [ic, label] = STATUS[s] || ["clock", s];
  return `<span class="status" data-s="${esc(s)}">${icon(ic)}${esc(label)}</span>`;
}

// Pixel badges: a gem for hi-res, a shield whose check draws pixel by pixel.
const CHECK_PIXELS = [[2, 4], [3, 5], [4, 6], [5, 5], [6, 4], [7, 3]];
export function badge(kind, tip) {
  const b = manifest.badges?.[kind];
  if (!b) return "";
  if (kind === "shield") {
    const px = CHECK_PIXELS.map(([x, y], i) => `<i style="grid-column:${x};grid-row:${y};--i:${i}"></i>`).join("");
    return `<span class="pbadge shield" data-tooltip="${esc(tip)}"><img src="/static/sprites/${b}" alt=""><span class="chk">${px}</span></span>`;
  }
  return `<span class="pbadge gem" data-tooltip="${esc(tip)}"><img src="/static/sprites/${b}" alt=""></span>`;
}

// ---- toasts ---------------------------------------------------------------
export function toast(message, kind = "info", ms = 4200) {
  const el = document.createElement("div");
  el.className = `toast card chrome${kind === "error" ? " err" : ""}`;
  el.innerHTML = `${kind === "error" ? icon("mismatch") + " " : ""}${esc(message)}`;
  $("#toasts").append(el);
  document.dispatchEvent(new CustomEvent("toast", { detail: { kind } }));
  setTimeout(() => { el.classList.add("out"); setTimeout(() => el.remove(), 220); }, ms);
}

// ---- theme state ----------------------------------------------------------
export const THEME_AXES = {
  scheme: ["system", "dark", "light"],
  palette: ["monochrome", "oled", "amber", "emerald", "nord", "sepia", "blossom"],
  radius: ["sharp", "soft", "rounded", "round", "pill"],
  font: ["mono", "departure", "regular"],
  heading: ["body", "silkscreen", "press"],
  sound: ["off", "on"],
  snark: ["full", "tips", "off"],
  icons: ["pixel", "classic"],
  motion: ["full", "default", "reduced"],
  voice: ["on", "off"],
};

export function setTheme(axis, value) {
  try { localStorage.setItem("ss." + axis, value); } catch { /* private mode */ }
  const d = document.documentElement;
  if (axis === "scheme") {
    const dark = value === "dark" || (value === "system" && matchMedia("(prefers-color-scheme: dark)").matches);
    d.classList.remove("dark", "light");
    d.classList.add(dark ? "dark" : "light");
    d.dataset.scheme = value;
  } else {
    d.dataset[axis] = value;
  }
  document.dispatchEvent(new CustomEvent("themechange"));
}
export const getTheme = (axis) => document.documentElement.dataset[axis];

matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
  if (getTheme("scheme") === "system") setTheme("scheme", "system");
});

// ---- charts -------------------------------------------------------------------
export function kpiStrip(items) {
  return `<div class="kpis">${items.map((k) => `
    <div class="kpi">
      <div class="eyebrow">${esc(k.label)}</div>
      <div class="v">${fmtNum(k.value)}</div>
      <div class="d">${esc(k.detail || "")}</div>
    </div>`).join("")}</div>`;
}

// 30-day activity: one column per day, downloads solid, owned at lower opacity.
export function activityBars(perDay, days = 30) {
  const byDay = {};
  for (const r of perDay) {
    byDay[r.day] ??= { downloaded: 0, owned: 0 };
    byDay[r.day][r.outcome] = r.n;
  }
  const cols = [];
  const today = new Date();
  for (let i = days - 1; i >= 0; i--) {
    const d = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate() - i));
    const key = d.toISOString().slice(0, 10);
    cols.push({ key, ...(byDay[key] || { downloaded: 0, owned: 0 }) });
  }
  const max = Math.max(1, ...cols.map((c) => c.downloaded + c.owned));
  return `<div class="readout num" id="bars-readout" aria-live="polite">Hover a day for details</div>
    <div class="bars" role="group" aria-label="Tracks added per day, last ${days} days">${cols.map((c, i) => `
      <button style="--i:${i}" data-day="${c.key}" data-d="${c.downloaded}" data-o="${c.owned}"
        aria-label="${c.key}: ${c.downloaded} downloaded, ${c.owned} owned">
        <span class="b o" style="height:${(c.owned / max) * 100}%"></span>
        <span class="b" style="height:${(c.downloaded / max) * 100}%"></span>
      </button>`).join("")}</div>
    <div class="spread faint" style="font-size:11px;margin-top:6px"><span>${cols[0].key}</span><span>today</span></div>`;
}

export function wireBars(root) {
  const out = $("#bars-readout", root);
  $$(".bars button", root).forEach((b) => {
    const show = () => { out.textContent = `${b.dataset.day} · ${b.dataset.d} downloaded · ${b.dataset.o} owned`; };
    b.addEventListener("mouseenter", show);
    b.addEventListener("focus", show);
  });
}

// 7x24 heatmap of downloads by weekday and hour (UTC), 4 opacity steps.
export function heatmap(rows) {
  const grid = Array.from({ length: 7 }, () => Array(24).fill(0));
  for (const r of rows) grid[r.dow][r.hour] = r.n;
  const max = Math.max(1, ...grid.flat());
  const level = (n) => (n === 0 ? 0 : Math.min(4, Math.ceil((n / max) * 4)));
  const days = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  let html = `<div class="heat" role="img" aria-label="Downloads by weekday and hour">`;
  html += `<span></span>${Array.from({ length: 24 }, (_, h) => `<span class="num" style="text-align:center">${h % 6 === 0 ? h : ""}</span>`).join("")}`;
  for (let d = 0; d < 7; d++) {
    html += `<span class="lbl">${days[d]}</span>`;
    for (let h = 0; h < 24; h++) {
      html += `<span class="c" data-l="${level(grid[d][h])}" data-tooltip="${days[d]} ${String(h).padStart(2, "0")}:00 · ${grid[d][h]}"></span>`;
    }
  }
  return html + "</div>";
}

// Monochrome pie: slices told apart by stepped opacity, with a tabular legend.
export function pie(entries) {
  const total = entries.reduce((s, e) => s + e.value, 0);
  const steps = [1, 0.78, 0.6, 0.45, 0.33, 0.22];
  let angle = -Math.PI / 2;
  const slices = [];
  entries.forEach((e, i) => {
    if (!e.value) return;
    const a = (e.value / total) * Math.PI * 2;
    const large = a > Math.PI ? 1 : 0;
    const [x1, y1] = [100 + 90 * Math.cos(angle), 100 + 90 * Math.sin(angle)];
    angle += a;
    const [x2, y2] = [100 + 90 * Math.cos(angle), 100 + 90 * Math.sin(angle)];
    const path = e.value === total
      ? `<circle cx="100" cy="100" r="90" fill="var(--primary)" fill-opacity="${steps[i % steps.length]}"/>`
      : `<path d="M100,100 L${x1.toFixed(2)},${y1.toFixed(2)} A90,90 0 ${large} 1 ${x2.toFixed(2)},${y2.toFixed(2)} Z" fill="var(--primary)" fill-opacity="${steps[i % steps.length]}" stroke="var(--card)" stroke-width="2"/>`;
    slices.push(path);
  });
  const legend = entries.map((e, i) => `<div class="li"><span class="sw" style="opacity:${steps[i % steps.length]}"></span>
      <span>${esc(e.label)}</span><span class="num muted">${total ? Math.round((e.value / total) * 100) : 0}%</span><span class="num">${fmtNum(e.value)}</span></div>`).join("");
  return `<div class="pie-wrap"><div class="pie-grid">
    <svg viewBox="0 0 200 200" role="img" aria-label="Status distribution">${total ? slices.join("") : '<circle cx="100" cy="100" r="90" fill="var(--secondary)"/>'}</svg>
    <div class="legend">${legend}</div></div></div>`;
}

// A stacked bar. Each part: { label, value, op? (opacity), tip? (tooltip) }.
// The parts should add up to ``total`` so the bar's widths match the labels.
const SEG_OP = [1, 0.6, 0.35, 0.18];
export function segBar(parts, total, cls = "") {
  if (!total) return `<div class="seg ${cls}"></div>`;
  return `<div class="seg ${cls}" role="img" aria-label="${esc(parts.filter((p) => p.value).map((p) => `${p.label} ${p.value}`).join(", "))}">${parts.map((p, i) =>
    p.value ? `<span style="width:${(p.value / total) * 100}%;opacity:${p.op ?? SEG_OP[i % SEG_OP.length]}" data-tooltip="${esc(p.tip || `${p.label}: ${p.value}`)}"></span>` : "").join("")}</div>`;
}
// The key for segBar: one swatch per part, at the same opacity.
export function segKey(parts) {
  return `<div class="seg-key" aria-hidden="true">${parts.map((p, i) =>
    `<span><i style="opacity:${p.op ?? SEG_OP[i % SEG_OP.length]}"></i>${esc(p.label)}</span>`).join("")}</div>`;
}

// Progress parts for a playlist's songs (playlist rows and the Tracks card use the same).
export const PL_PARTS = [
  { key: "playable", label: "Playable", op: 1 },
  { key: "review", label: "To review", op: 0.55 },
  { key: "waiting", label: "Waiting", op: 0.32 },
  { key: "failed", label: "Not found", op: 0.16 },
];
export function playlistParts(c) {
  const v = {
    playable: (c.done || 0) + (c.owned || 0), review: c.held || 0,
    waiting: (c.pending || 0) + (c.searching || 0) + (c.downloading || 0), failed: c.failed || 0,
  };
  const total = Object.values(c).reduce((a, b) => a + b, 0);
  const parts = PL_PARTS.map((p) => ({ ...p, value: v[p.key] }));
  parts[0].tip = `Playable: ${v.playable} (${c.done || 0} downloaded, ${c.owned || 0} your own files)`;
  const other = total - Object.values(v).reduce((a, b) => a + b, 0);
  if (other > 0) {
    parts.push({ label: "Skipped or left out", value: other, op: 0, tip: `Skipped or left out: ${other}` });
  }
  return { parts, total, playable: v.playable };
}

export function blocks(done, total, n = 40) {
  const on = total ? Math.floor((done / total) * n) : 0;
  return `<div class="blocks" aria-hidden="true">${Array.from({ length: n }, (_, i) =>
    `<i data-on="${i < on}"${i === on && done < total ? ' data-now="true"' : ""}></i>`).join("")}</div>`;
}

// ---- live sync view (status bar + Home card) -------------------------------------
const since = (iso) => {
  if (!iso) return "";
  const s = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
};
const STEP_MARK = { done: "check", active: "sync", pending: "clock", skipped: "skip" };

export function syncSteps(p) {
  return `<ol class="steps">${(p.steps || []).map((st) => `
    <li data-state="${esc(st.state)}">${icon(STEP_MARK[st.state] || "clock")}<span>${esc(st.label)}</span>
      <span class="num faint">${st.total ? `${fmtNum(st.done)}/${fmtNum(st.total)}` : ""}</span></li>`).join("")}</ol>`;
}

export function syncActivity(p, n = 8) {
  const lines = (p.activity || []).slice(-n).reverse();
  return lines.length ? `<ul class="activity">${lines.map((a) =>
    `<li><span class="num faint">${esc(new Date(a.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }))}</span><span>${esc(a.msg)}</span></li>`).join("")}</ul>` : "";
}

// One block: headline step, the track/detail line, a bar (or an indeterminate
// strip when the step has no count) and the elapsed time.
export function syncNow(p) {
  const pct = p.total ? Math.round((p.done / p.total) * 100) : null;
  const sub = [p.current, p.detail].filter(Boolean).join(" · ");
  return `<div class="sync-now">
    <div class="spread"><div class="headline">${esc(p.step || "Working")}</div>
      <span class="num faint">${pct === null ? "" : `${fmtNum(p.done)} / ${fmtNum(p.total)} · ${pct}% · `}${since(p.started_at)}</span></div>
    ${sub ? `<div class="faint sub">${esc(sub)}</div>` : ""}
    ${pct === null ? '<div class="indeterminate" aria-hidden="true"><i></i></div>' : blocks(p.done || 0, p.total || 0)}
  </div>`;
}

// ---- covers (banners) ------------------------------------------------------------
// Served by the worker from its cache, so the UI never calls Spotify itself.
// A missing cover just hides the <img>.
export function cover(src, size = 40, cls = "") {
  return `<img class="cover ${cls}" src="${esc(src)}" alt="" loading="lazy" width="${size}" height="${size}"
    onerror="this.style.visibility='hidden'">`;
}
// ``t`` is a track row; no cover URL known -> an empty placeholder (no request).
export const trackCover = (t, size) => (t.cover_url
  ? cover(`/api/tracks/${encodeURIComponent(t.spotify_id)}/cover`, size)
  : `<span class="cover" style="width:${size}px;height:${size}px" aria-hidden="true"></span>`);

// ---- one shared audio player (listen before deciding) -------------------------------
let player = null;
let playingKey = null;
let seeking = false;
export function playToggle(btn) {
  const key = btn.dataset.play;
  if (!player) {
    player = new Audio();
    player.preload = "metadata";
    player.addEventListener("ended", () => markPlaying(null));
    player.addEventListener("error", () => {
      toast(playingKey?.endsWith(":preview") ? "Spotify has no preview for this track" : "This file can't be played here", "error");
      markPlaying(null);
    });
    player.addEventListener("timeupdate", drawSeek);
    player.addEventListener("loadedmetadata", drawSeek);
  }
  if (playingKey === key && !player.paused) { player.pause(); markPlaying(null); return; }
  player.src = btn.dataset.src;
  player.play().catch(() => { /* reported by the error event */ });
  markPlaying(key);
}
function markPlaying(key) {
  playingKey = key;
  $$("[data-play]").forEach((b) => {
    const on = b.dataset.play === key;
    b.setAttribute("aria-pressed", String(on));
    b.querySelector(".pl-label") && (b.querySelector(".pl-label").textContent = on ? "Stop" : b.dataset.label);
  });
  $$("[data-seek]").forEach((s) => { s.hidden = s.dataset.seek !== key; });
  drawSeek();
}
// The seek bar under a Play button (Review: jump to the chorus or the end
// before deciding). Click or drag; the arrow keys move 5 s.
const clock = (s) => (Number.isFinite(s) ? `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}` : "–:––");
function drawSeek() {
  if (!player || !playingKey) return;
  const d = player.duration, t = player.currentTime;
  $$("[data-seek]").forEach((s) => {
    if (s.dataset.seek !== playingKey) return;
    const r = $("input", s);
    if (!seeking) r.value = Number.isFinite(d) && d ? String(Math.round((t / d) * 1000)) : "0";
    r.style.setProperty("--p", `${r.value / 10}%`);
    r.setAttribute("aria-valuetext", `${clock(t)} of ${clock(d)}`);
    $(".seek-t", s).textContent = `${clock(t)} / ${clock(d)}`;
  });
}
document.addEventListener("input", (e) => {
  const r = e.target.closest?.("[data-seek] input");
  if (!r || !player || r.closest("[data-seek]").dataset.seek !== playingKey) return;
  seeking = true;
  r.style.setProperty("--p", `${r.value / 10}%`);
  if (Number.isFinite(player.duration)) $(".seek-t", r.parentElement).textContent = `${clock((r.value / 1000) * player.duration)} / ${clock(player.duration)}`;
});
document.addEventListener("change", (e) => {
  const r = e.target.closest?.("[data-seek] input");
  if (!r || !player || r.closest("[data-seek]").dataset.seek !== playingKey) return;
  if (Number.isFinite(player.duration)) player.currentTime = (r.value / 1000) * player.duration;
  seeking = false;
  drawSeek();
});
export function playButton(id, kind, label) {
  const src = kind === "preview" ? `/api/tracks/${encodeURIComponent(id)}/preview`
    : `/api/tracks/${encodeURIComponent(id)}/audio${kind === "held" ? "?src=held" : ""}`;
  const key = `${id}:${kind}`;
  return `<span class="play-wrap"><button class="play" data-play="${esc(key)}" data-src="${esc(src)}" data-label="${esc(label)}"
    aria-pressed="false">${icon("play")}<span class="pl-label">${esc(label)}</span></button>
    <span class="seek" data-seek="${esc(key)}" hidden><input type="range" min="0" max="1000" step="1" value="0" aria-label="Position in ${esc(label)}">
    <span class="seek-t num">0:00 / –:––</span></span></span>`;
}

// ---- upload with progress (raw body PUT; no multipart) -------------------------------
export function uploadFile(id, file, { force = false, onProgress } = {}) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const q = new URLSearchParams({ filename: file.name, force: String(force) });
    xhr.open("PUT", `/api/tracks/${encodeURIComponent(id)}/upload?${q}`);
    xhr.withCredentials = true;
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress?.(e.loaded / e.total);
    xhr.onload = () => {
      let body = null;
      try { body = JSON.parse(xhr.responseText); } catch { /* */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body);
      else {
        const err = new Error(body?.detail || `HTTP ${xhr.status}`);
        err.status = xhr.status;
        reject(err);
      }
    };
    xhr.onerror = () => reject(new Error("upload failed (network)"));
    xhr.send(file);
  });
}

// ---- download details (popup, Home, Queue) ----------------------------------------------
export function fmtBytes(n) {
  if (n == null) return "?";
  const u = ["B", "KB", "MB", "GB"];
  let i = 0;
  let v = Number(n);
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i += 1; }
  return `${v.toFixed(v >= 100 || i === 0 ? 0 : 1)} ${u[i]}`;
}
export const fmtSpeed = (bps) => (bps ? `${fmtBytes(bps)}/s` : "–");
export function fmtEta(s) {
  if (s == null) return "–";
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60);
  return m < 60 ? `${m}:${String(s % 60).padStart(2, "0")}` : `${Math.floor(m / 60)} h ${m % 60} min`;
}
export const triggerLabel = (p) => (p?.trigger === "scheduled" ? "Scheduled sync" : "Manual sync");

export const QUEUE_STATE = {
  waiting: ["clock", "Waiting"], searching: ["search", "Searching"], downloading: ["download", "Downloading"],
  done: ["check", "Downloaded"], fallback: ["download", "Lower quality"], failed: ["failed", "Not found yet"],
  held: ["review", "Near match"], upgraded: ["check", "Upgraded"], no_upgrade: ["clock", "No better copy yet"],
  later: ["clock", "Later"], gave_up: ["skip", "Stopped trying"],
};
export function queueTag(state) {
  const [ic, label] = QUEUE_STATE[state] || ["clock", state];
  return `<span class="status" data-s="${esc(state)}">${icon(ic)}${esc(label)}</span>`;
}
export function pctBar(pct) {
  return pct == null ? '<div class="indeterminate" aria-hidden="true"><i></i></div>'
    : `<div class="pbar" role="progressbar" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100"><i style="width:${Math.min(100, pct)}%"></i></div>`;
}

// What Soulseek is doing for the current song: search counts, or the transfer.
export function downloadDetails(p) {
  const d = p?.download;
  if (!d) return "";
  const cell = (label, value) => `<div><span class="eyebrow">${esc(label)}</span><span class="num">${esc(value ?? "–")}</span></div>`;
  if (d.phase === "searching") {
    return `<div class="dl-details">
      ${cell("Search", `query ${d.query_index} of ${d.queries}`)}
      ${cell("Results", d.files == null ? "waiting…" : `${d.files} files · ${d.peers} peers`)}
      ${cell("Passed filters", d.passed ?? "…")}
      <div class="wide"><span class="eyebrow">Query</span><span>${esc(d.query || "")}</span></div></div>`;
  }
  const queued = d.phase === "queued";
  return `<div class="dl-details">
    ${pctBar(queued ? null : d.percent ?? 0)}
    ${cell(queued ? "Waiting in queue" : "Progress", queued ? (d.queue ? `place ${d.queue}` : d.state) : `${d.percent ?? 0} %`)}
    ${cell("Speed", fmtSpeed(d.speed))}
    ${cell("Time left", fmtEta(d.eta_s))}
    ${cell("Peer", `${d.peer || "?"}${d.attempts > 1 ? ` (file ${d.attempt}/${d.attempts})` : ""}`)}
    ${cell("Quality", d.quality)}
    ${cell("Size", d.size ? `${fmtBytes(d.bytes || 0)} / ${fmtBytes(d.size)}` : "–")}
    <div class="wide"><span class="eyebrow">File</span><span class="sub">${esc(d.file || "")}</span></div></div>`;
}
