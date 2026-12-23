// Page renderers. Each takes (root, params) and returns an optional cleanup.
import {
  $, $$, activityBars, api, badge, blocks, esc, fmtAgo, fmtDate, fmtDur, fmtNum, fmtTime, heatmap,
  icon, kpiStrip, pie, playlistParts, segBar, segKey, PL_PARTS, statusLabel, statusTag, syncActivity, syncNow, syncSteps, toast, wireBars,
  cover, playButton, playToggle, trackCover, uploadFile,
  downloadDetails, pctBar, queueTag, triggerLabel, QUEUE_STATE, sprites,
} from "./core.js";
import { guessFromFilename, kebab, matchesAll, openDialog, openMenu, uploadRaw } from "./ui.js";
import { helpTip } from "./help.js";

const view = () => { try { return localStorage.getItem("ss.view") || "table"; } catch { return "table"; } };
const OUTCOMES = ["downloaded", "owned", "uploaded", "fallback", "upgraded", "held", "not_found", "mismatch",
  "failed", "skipped", "deferred", "unchanged", "removed"];

const songs = (n) => `${n} song${n === 1 ? "" : "s"}`;
const artists = (t) => { try { return JSON.parse(t.artists_json).join(", "); } catch { return ""; } };
const isHires = (text) => /\b(24|32)-bit\b|\b(88\.2|96|176\.4|192) kHz\b/.test(text || "");

function header(eyebrow, title, sub = "", actions = "") {
  const id = `page.${eyebrow.toLowerCase().split(" ")[0]}`;
  return `<div class="spread" style="margin-bottom:16px">
    <div><div class="eyebrow">${esc(eyebrow)}</div><h1 class="page-title">${esc(title)} ${helpTip(id)}</h1>
    ${sub ? `<div class="muted">${sub}</div>` : ""}</div><div class="row">${actions}</div></div>`;
}

// ===========================================================================
// HOME
// ===========================================================================
export async function home(root) {
  const [stats, status, progress, att, disc] = await Promise.all([api("/api/stats"), api("/api/status"),
    api("/api/sync/progress"), api("/api/attention").catch(() => null), api("/api/discovery").catch(() => null)]);
  const c = stats.counts || {};
  const total = Object.values(c).reduce((a, b) => a + b, 0);
  if (!stats.playlists) return welcome(root);
  const waiting = (c.pending || 0) + (c.searching || 0) + (c.downloading || 0);
  const kpis = [
    { label: "Songs", value: total, detail: `in ${stats.playlists} playlist${stats.playlists === 1 ? "" : "s"}` },
    { label: "Downloaded", value: c.done || 0, detail: "by plsync" },
    { label: "Your own files", value: c.owned || 0, detail: stats.review ? `${stats.review} of them to check` : "all checked" },
    { label: "Not found", value: c.failed || 0, detail: "see Review" },
    { label: "Waiting", value: waiting, detail: "for the next sync" },
    { label: "Library files", value: stats.library?.files || 0, detail: stats.library?.last_scan ? `scanned ${fmtAgo(stats.library.last_scan)}` : "not scanned yet" },
  ];
  const pieEntries = [
    { label: "In library", value: c.done || 0 }, { label: "Owned", value: c.owned || 0 },
    { label: "Waiting", value: waiting }, { label: "Failed", value: c.failed || 0 },
    { label: "Removed", value: c.removed || 0 },
  ];
  root.innerHTML = `
    ${header("Overview", "Library sync", status.next_scheduled_run ? `Next scheduled sync ${fmtTime(status.next_scheduled_run)}` : "",
      `<button type="button" class="ghost" data-c90="sharing" data-tooltip="C-90 says something about sharing and peer-to-peer">${icon("playlist")}P2P wisdom</button>`)}
    <div class="stack">
      <div><div class="eyebrow" style="margin-bottom:8px">At a glance ${helpTip("home.kpis")}</div>${kpiStrip(kpis)}</div>
      ${healthNotes(status)}
      ${nextSteps(att, disc)}
      <div class="card" id="slsk-card"><div class="eyebrow">Soulseek · you and the network</div><div class="faint" style="margin-top:8px">Reading slskd…</div></div>
      <div class="card" id="progress-card">${progressBlock(progress)}</div>
      <div class="card"><div class="spread" style="margin-bottom:10px"><div class="eyebrow">Added · last 30 days ${helpTip("home.activity")}</div>
        <div class="row faint" style="font-size:11px"><span class="legend"><span class="li" style="grid-template-columns:12px auto"><span class="sw"></span>downloaded</span></span>
        <span class="legend"><span class="li" style="grid-template-columns:12px auto"><span class="sw" style="opacity:.44"></span>owned</span></span></div></div>
        ${activityBars(stats.per_day || [])}</div>
      <div class="grid-2">
        <div class="card"><div class="eyebrow" style="margin-bottom:10px">Downloads by hour (UTC, 90 days) ${helpTip("home.heatmap")}</div>${heatmap(stats.heatmap || [])}</div>
        <div class="card"><div class="eyebrow" style="margin-bottom:10px">Track status ${helpTip("home.status")}</div>${pie(pieEntries)}</div>
      </div>
    </div>`;
  wireBars(root);
  countUp(root);
  api("/api/stats/soulseek").then((st) => {
    const card = $("#slsk-card", root);
    if (card) card.innerHTML = soulseekCard(st);
    // C-90 loads lazily: leave the protest where it looks once it is up, and tell it if it already is.
    if (st.mascot?.leech) {
      window.plsyncPendingLeech = st.mascot.leech;
      document.dispatchEvent(new CustomEvent("c90:leech", { detail: st.mascot.leech }));
    }
  }).catch(() => { const card = $("#slsk-card", root); if (card) card.remove(); });
  root.addEventListener("click", (e) => {
    const say = e.target.closest("[data-c90-say]");
    if (say) { window.plsyncMascot?.say?.(say.dataset.c90Say); return; }
    if (!e.target.closest("[data-c90='sharing']")) return;
    if (window.plsyncMascot?.sharing) window.plsyncMascot.sharing();
    else toast("Sharing is caring.");
  });
  const onProgress = (e) => {
    const card = $("#progress-card", root);
    if (card) card.innerHTML = progressBlock(e.detail);
  };
  document.addEventListener("syncprogress", onProgress);
  return () => document.removeEventListener("syncprogress", onProgress);
}

// Soulseek stats (vision 9): what you took, what you gave back, and C-90's verdict.
const VERDICT = { praise: ["ok", "Generous"], fair: ["", "Fair"], nudge: ["warn", "Taking more than giving"],
  leech: ["bad", "Leeching"], new: ["", "Just started"] };
function soulseekCard(st) {
  const gb = (st.uploaded_bytes || 0) / 1e9;
  const [cls, word] = VERDICT[st.verdict] || VERDICT.new;
  const top = (st.top_shared || [])[0];
  const kpis = [
    { label: "Downloaded", value: st.downloaded, detail: "songs from Soulseek" },
    { label: "Shared back", value: st.uploaded, detail: gb >= 0.1 ? `${gb.toFixed(1)} GB uploaded` : "songs uploaded" },
    { label: "People served", value: st.people_served, detail: "got music from you" },
    { label: "Files you share", value: st.shared_files ?? "?", detail: st.shared_folders != null ? `in ${st.shared_folders} folders` : "slskd not reachable" },
    { label: "Ratio", value: st.ratio ?? "–", detail: "shared ÷ downloaded" },
  ];
  const line = st.mascot?.text || "";
  return `<div class="spread" style="margin-bottom:10px"><div class="eyebrow">Soulseek · you and the network ${helpTip("home.soulseek")}</div>
      <span class="tag ${cls}">${esc(word)}</span></div>
    ${kpiStrip(kpis)}
    ${top ? `<div class="muted" style="margin-top:10px">Most shared: <b>${esc(top.name)}</b> · ${top.times}×${st.since ? ` <span class="faint">(counted since ${fmtDate(st.since)})</span>` : ""}</div>` : ""}
    ${line ? `<div class="row" style="margin-top:10px;gap:8px"><span class="c90-quote">“${esc(line)}”</span>
      <button type="button" class="ghost" data-c90-say="${esc(line)}">C-90, say it</button></div>` : ""}`;
}

// KPI numbers count up when the page opens (Motion: Full).
function countUp(root) {
  if (document.documentElement.dataset.motion !== "full") return;
  $$(".kpi .v", root).forEach((el) => {
    const end = Number(el.textContent.replace(/[^0-9]/g, ""));
    if (!end) return;
    const t0 = performance.now();
    const tick = (t) => {
      const k = Math.min(1, (t - t0) / 700);
      el.textContent = fmtNum(Math.round(end * (1 - (1 - k) ** 3)));
      if (k < 1) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  });
}

// Things that need fixing on the machine itself: disk space, the key backup.
function healthNotes(status) {
  const notes = [];
  const d = status.disk || {};
  if (d.low?.length) {
    const free = Math.min(...d.low.map((k) => d[k].free_gb));
    notes.push(`<div class="note warn">${icon("mismatch")} <span><b>Downloads are paused: only ${free.toFixed(1)} GB free</b>
      (minimum ${d.floor_gb} GB). Free some space, or lower the minimum in <a href="#/settings?jump=g-sync">Settings → Sync</a>.</span></div>`);
  }
  if (status.key_backup_confirmed === false) {
    notes.push(`<div class="note">${icon("key")} <span><b>Save your encryption key.</b> Your stored logins can only be read with
      <code>secrets/master.key</code>. Copy it somewhere safe (not on the same disk), then
      <a href="#/settings?jump=g-backups">confirm in Settings → Backups</a>.</span></div>`);
  }
  return notes.join("");
}

// What needs the user, in one card: review items and Discover.
function nextSteps(att, disc) {
  const items = [];
  if (att) {
    const held = att.counts.held || 0, own = att.counts.owned || 0, decide = held + own;
    const why = [held ? `${held} near match${held === 1 ? "" : "es"} found` : "", own ? `${own} of your own files` : ""].filter(Boolean).join(", ");
    if (decide) items.push(`<a class="step" href="#/review?view=decide">${icon("review")}<span><b>${decide} song${decide === 1 ? "" : "s"} to check</b><span class="sub">${esc(why)}. A quick listen decides.</span></span></a>`);
    if (att.counts.failed) items.push(`<a class="step" href="#/review?view=missing">${icon("notfound")}<span><b>${att.counts.failed} not found yet</b><span class="sub">plsync keeps trying. You can upload your own file.</span></span></a>`);
    if (att.counts.fallback) items.push(`<a class="step" href="#/review?view=lower">${icon("download")}<span><b>${att.counts.fallback} at lower quality</b><span class="sub">Replaced automatically when a better copy turns up.</span></span></a>`);
  }
  if (disc) {
    const n = disc.candidates.length;
    const st = disc.status;
    items.push(`<a class="step" href="#/discover">${icon("discover")}<span><b>${n ? `${n} suggestion${n === 1 ? "" : "s"} waiting` : "Discover new music"}</b>
      <span class="sub">${st.enabled ? `Next Discovery playlist ${st.next_batch_at ? fmtDate(st.next_batch_at) : "soon"}.` : "Songs like the ones you play, as a playlist."}</span></span></a>`);
  }
  if (!items.length) return "";
  return `<div class="card"><div class="eyebrow" style="margin-bottom:8px">Next steps ${helpTip("home.next")}</div><div class="steps-grid">${items.join("")}</div></div>`;
}

// First run: nothing to show yet, so explain and offer the one thing to do.
// First run (Phase 11): what has to be in place before the first download.
async function setupChecklist(box) {
  let creds = null;
  try { creds = await api("/api/credentials"); } catch { /* no vault: shown as unknown */ }
  const ck = (id) => (creds?.checks || {})[id];
  const mark = (c) => (c == null ? icon("clock", "not checked yet") : c.ok ? icon("check", "works") : icon("x", "doesn't work"));
  const steps = [
    { id: "slskd", title: "Your slskd", check: ck("slskd"),
      text: "Run slskd in its own container (docs/slskd in the plsync folder shows how), then give plsync its address and API key under Credentials → slskd. Test also checks its downloads folder." },
    { id: "soulseek", title: "Soulseek login (in slskd)", check: ck("soulseek"),
      text: "Set your Soulseek account (free; any name) in slskd's own settings. Test asks slskd whether it is logged in." },
    { id: "navidrome", title: "Navidrome login", check: ck("navidrome"),
      text: "So plsync can ask Navidrome to rescan, read stars and play counts. Optional, but recommended." },
    { id: "playlist", title: "Your first playlist", check: null, text: "Paste its link above." },
  ];
  $("ol", box).innerHTML = steps.map((st) => `<li data-step="${st.id}"><b>${mark(st.check)} ${esc(st.title)}</b>
      ${st.check && !st.check.ok ? `<span class="faint"> · ${esc(st.check.message || "")}</span>` : ""}<br><span class="sub">${esc(st.text)}</span>
      ${st.id !== "playlist" ? `<div class="row" style="gap:6px;margin-top:4px">
        <button type="button" data-test="${st.id}">${icon("sync")}Test</button>
        <a class="btn" href="#/settings?jump=g-creds">${icon("key")}Credentials</a></div>` : ""}</li>`).join("");
  box.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-test]");
    if (!b) return;
    b.disabled = true;
    try { const r = await api(`/api/credentials/${b.dataset.test}/test`, { method: "POST" }); toast(r.message, r.ok ? "" : "error"); }
    catch (err) { toast(err.message, "error"); }
    setupChecklist(box);
  }, { once: true });
}

function welcome(root) {
  root.innerHTML = `
    ${header("Welcome", "Let's mirror your first playlist", "")}
    <div class="card welcome">
      <ol class="how">
        <li><b>Paste a Spotify or Deezer playlist link.</b> It must be public; no account or key is needed.</li>
        <li><b>plsync finds each song on Soulseek</b> in the quality you choose (FLAC by default), or uses the file if you already have it.</li>
        <li><b>The songs appear in Navidrome</b> as a playlist, and stay in sync when the playlist changes.</li>
      </ol>
      <form class="row" id="welcome-form" style="margin-top:14px">
        <input type="text" id="welcome-url" placeholder="Spotify or Deezer playlist link" style="flex:1;min-width:220px" required aria-label="Playlist link (Spotify or Deezer)">
        <button class="primary">${icon("plus")}Add and start</button>
      </form>
    </div>
    <section class="card" style="margin-top:14px" id="setup"><div class="eyebrow">Setup ${helpTip("page.setup")}</div>
      <ol class="how setup-steps" style="margin-top:8px"><li class="faint">Checking…</li></ol></section>`;
  setupChecklist($("#setup", root));
  $("#welcome-form", root).addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const r = await api("/api/playlists", { method: "POST", body: { url: $("#welcome-url", root).value } });
      toast(`Added. Reading it from ${serviceOf(r.id)} now; the bar at the top shows each step.`);
      document.dispatchEvent(new CustomEvent("syncrequested"));
      location.hash = `#/playlists?id=${r.id}`;
    } catch (err) { toast(err.message, "error"); }
  });
}

function progressBlock(p) {
  if (!p.running) {
    return `<div class="spread"><div><div class="eyebrow">Sync</div><div style="margin-top:4px">Idle</div></div>
      <button class="primary" data-action="sync">${icon("sync")}Sync all</button></div>`;
  }
  return `<div class="spread" style="margin-bottom:8px"><div class="eyebrow">${esc(triggerLabel(p))} running</div>
      <a class="btn" href="#/queue">${icon("queue")}Open queue</a></div>${syncNow(p)}${downloadDetails(p)}
    <div class="grid-2 sync-detail">${syncSteps(p)}${syncActivity(p, 8)}</div>`;
}

// ===========================================================================
// QUEUE: every song of the current run (or the next one) and what is happening to it
// ===========================================================================
export async function queue(root) {
  let data = await api("/api/sync/queue");
  let status = data.running ? null : await api("/api/status").catch(() => null);
  let filter = "";
  const row = (it, i) => {
    const extra = it.state === "later" && it.next_attempt_at ? `next try ${fmtTime(it.next_attempt_at)}`
      : it.state === "gave_up" ? "stopped trying; retry it under Review" : (it.detail || it.reason || "");
    return `<tr data-state="${esc(it.state)}">
      <td class="num faint">${i + 1}</td>
      <td><div style="font-weight:700">${esc(it.title)}</div><div class="sub">${esc(it.artist)}${it.upgrade ? " · looking for a better copy" : ""}</div></td>
      <td style="min-width:150px">${queueTag(it.state)}${it.state === "downloading" ? pctBar(it.percent ?? 0) : it.state === "searching" ? pctBar(null) : ""}</td>
      <td class="num">${it.attempts}/${it.max_attempts}</td>
      <td class="sub" style="max-width:420px">${esc(extra)}${it.quality ? `<div class="faint">${esc(it.quality)}</div>` : ""}</td></tr>`;
  };
  const table = (items) => `<div class="table-wrap"><table class="qtable"><thead><tr><th class="num">#</th><th>Song</th><th>State</th><th class="num">Attempts</th><th>What is happening</th></tr></thead>
    <tbody>${items.map(row).join("")}</tbody></table></div>`;
  const draw = () => {
    const items = data.items || [];
    const counts = {};
    items.forEach((it) => { counts[it.state] = (counts[it.state] || 0) + 1; });
    const rows = filter ? items.filter((it) => it.state === filter) : items;
    const handled = items.filter((it) => !["waiting", "searching", "downloading"].includes(it.state)).length;
    const sub = data.running ? `${triggerLabel(data)}: ${handled} of ${items.length} songs handled. Updates live.`
      : items.length ? `No sync is running. ${[
        counts.waiting ? `${songs(counts.waiting)} will be tried on the next sync${status?.next_scheduled_run ? ` (${fmtTime(status.next_scheduled_run)})` : ""}` : "",
        counts.later ? `${songs(counts.later)} wait for their next try (times below)` : "",
        counts.gave_up ? `${counts.gave_up} stopped trying (retry them under Review)` : ""].filter(Boolean).join("; ")}.`
        : "Nothing is waiting: every song has a file, is under Review, or was skipped.";
    root.innerHTML = `
      ${header("Queue", data.running ? "Downloading now" : "Next up", `${esc(sub)} ${helpTip("queue.states")}`,
        data.running ? "" : `<button class="primary" data-action="sync">${icon("sync")}Sync all</button>`)}
      ${items.length ? `<div class="row chips" style="gap:6px;margin-bottom:12px">
        <button class="chip" data-f="" aria-pressed="${!filter}">All ${items.length}</button>
        ${Object.keys(QUEUE_STATE).filter((k) => counts[k]).map((k) => `<button class="chip" data-f="${k}" aria-pressed="${filter === k}">${esc(QUEUE_STATE[k][1])} ${counts[k]}</button>`).join("")}</div>` : ""}
      <div class="card flush">${rows.length ? table(rows) : `<div class="empty">${icon("check")} Nothing here.</div>`}</div>
      ${!data.running && data.last_run?.length ? `<details class="card" style="margin-top:14px"><summary class="eyebrow" style="cursor:pointer">Last run in this session: ${songs(data.last_run.length)}</summary>${table(data.last_run)}</details>` : ""}`;
    $$("[data-f]", root).forEach((b) => b.addEventListener("click", () => { filter = b.dataset.f; draw(); }));
  };
  draw();
  let was = data.running;
  const onProgress = async (e) => {
    if (!e.detail.running && !was) return;  // idle and still idle: nothing to refresh
    was = e.detail.running;
    data = await api("/api/sync/queue");
    if (!data.running) status = await api("/api/status").catch(() => null);
    draw();
  };
  document.addEventListener("syncprogress", onProgress);
  return () => document.removeEventListener("syncprogress", onProgress);
}

// ===========================================================================
// PLAYLISTS
// ===========================================================================
export async function playlists(root, params) {
  const list = await api("/api/playlists");
  const selected = params.get("id") || list.find((p) => p.kind !== "weekly")?.id || list[0]?.id;
  root.innerHTML = `
    ${header("Playlists", "Mirrored playlists", "Spotify and Deezer playlists kept in sync with your library.",
      `<button class="primary" data-action="sync" data-tooltip="Read every playlist again and download what is missing">${icon("sync")}Sync all</button>`)}
    <div class="stack">
      <form class="card row" id="add-form">
        <input type="text" id="add-url" placeholder="Spotify or Deezer playlist link" style="flex:1;min-width:200px" required aria-label="Playlist link (Spotify or Deezer)">
        <button class="primary">${icon("plus")}Add playlist</button>${helpTip("pl.add")}
      </form>
      <div class="card flush"><div class="table-wrap"><table class="pltable">
        <thead><tr><th>Playlist</th><th>Progress ${segKey(PL_PARTS)}</th><th class="num">Songs</th><th>Last sync</th><th><span class="sr-only">Actions</span></th></tr></thead>
        <tbody>${list.length ? list.filter((p) => p.kind !== "weekly").map((p) => playlistRow(p, p.id === selected,
          list.filter((c) => c.kind === "weekly" && c.parent_id === p.id), selected)).join("") :
          '<tr><td colspan="5" class="empty">No playlists yet. Paste a Spotify or Deezer playlist link above.</td></tr>'}</tbody>
      </table></div></div>
      <div id="tracks"></div>
    </div>`;

  $("#add-form", root).addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const r = await api("/api/playlists", { method: "POST", body: { url: $("#add-url", root).value } });
      toast(r.sync === "queued"
        ? "Playlist added. It will be read as soon as the current sync finishes."
        : `Playlist added. Reading it from ${serviceOf(r.id)} now; the bar at the top shows each step.`);
      document.dispatchEvent(new CustomEvent("syncrequested"));
      location.hash = `#/playlists?id=${r.id}`;
    } catch (err) { toast(err.message, "error"); }
  });
  const act = async (id, what) => {
    const p = list.find((x) => x.id === id);
    if (what === "logs") location.hash = `#/logs?playlist=${encodeURIComponent(id)}`;
    else if (what === "remove") {
      if (!confirm("Remove this playlist? Files are only deleted if 'Delete files of removed tracks' is on, and your own files never are.")) return;
      await api(`/api/playlists/${encodeURIComponent(id)}`, { method: "DELETE" });
      toast("Playlist removed");
      location.hash = "#/playlists";
    } else if (what === "pause" || what === "resume") {
      try {
        await api(`/api/playlists/${encodeURIComponent(id)}/pause`, { method: "POST", body: { paused: what === "pause" } });
        toast(what === "pause" ? `Paused. Its songs stay; it isn't read from ${serviceOf(id)} until you resume.` : "Resumed");
        location.hash = `#/playlists?id=${id}&t=${Date.now()}`;
      } catch (err) { toast(err.message, "error"); }
    } else if (what === "discover") {
      const on = !p.discover_use;
      try {
        await api(`/api/playlists/${encodeURIComponent(id)}/discover`, { method: "POST", body: { use: on } });
        p.discover_use = on ? 1 : 0;
        toast(on ? "Discover will use this playlist's artists" : "Discover won't use this playlist");
        root.querySelector(`tr[data-pid="${CSS.escape(id)}"] .dc-flag`)?.toggleAttribute("hidden", !on);
      } catch (err) { toast(err.message, "error"); }
    } else if (what === "sister") {
      sisterDialog(p);
    } else if (what === "mixtape") {
      mixtapeDialog(p);
    } else if (what === "zip") {
      downloadPlaylistZip(p);
    } else if (what === "fast") {
      const on = !p.fast;
      try {
        await api(`/api/playlists/${encodeURIComponent(id)}/fast`, { method: "POST", body: { fast: on } });
        p.fast = on ? 1 : 0;
        toast(on ? "Fast: its songs come as MP3 320 first and are upgraded to lossless later"
          : "Full quality: its new songs are searched with your usual rules");
        root.querySelector(`tr[data-pid="${CSS.escape(id)}"] .fast-tag`)?.toggleAttribute("hidden", !on);
      } catch (err) { toast(err.message, "error"); }
    } else if (what === "changes") {
      changesDialog(p);
    } else if (what === "neverforget") {
      const on = !list.some((x) => x.kind === "never_forget" && x.parent_id === id);
      if (!on && !confirm("Stop keeping every song this playlist has held? Its “never forget” playlist is removed; songs that are in no other playlist follow the usual removal rules.")) return;
      try {
        const r = await api(`/api/playlists/${encodeURIComponent(id)}/never-forget`, { method: "POST", body: { on } });
        toast(r.message);
        location.hash = `#/playlists?id=${encodeURIComponent(id)}&t=${Date.now()}`;
      } catch (err) { toast(err.message, "error"); }
    } else if (what === "sync") {
      try {
        await api(`/sync?playlist_id=${encodeURIComponent(id)}`, { method: "POST" });
        toast("Sync started");
        document.dispatchEvent(new CustomEvent("syncrequested"));
      } catch (err) { toast(err.message, "error"); }
    }
  };
  root.addEventListener("click", (e) => {
    const b = e.target.closest("[data-pl]");
    if (!b) return;
    const id = b.dataset.pl;
    if (b.dataset.do !== "menu") { act(id, b.dataset.do); return; }
    const p = list.find((x) => x.id === id);
    const spotify = p.kind === "spotify" || p.kind === "deezer";
    const from = p.kind === "deezer" ? "Deezer" : "Spotify";
    const nf = list.some((x) => x.kind === "never_forget" && x.parent_id === p.id);
    openMenu(b, [
      { id: "sync", label: "Sync this playlist now", icon: "sync" },
      { id: "logs", label: "Logs", icon: "logs" },
      ...(spotify ? [{ id: "changes", label: "Changes over time", icon: "clock", hint: `What ${from} added and removed, read by read` }] : []),
      ...(p.kind !== "never_forget" ? [{ id: "sister", label: "Make a sister mix…", icon: "discover", hint: "New songs found from this playlist's artists" }] : []),
      { id: "zip", label: "Download playlist (.zip)", icon: "download", hint: "Every song as it is, with the .m3u8 playlist file" },
      { id: "mixtape", label: "Export as a mixtape…", icon: "export", hint: "Smaller files (Opus or MP3) for another player" },
      ...(spotify ? [{ id: "neverforget", label: "Never forget", icon: "check", checked: nf,
        hint: "Keep every song it has ever held, in its own playlist" }] : []),
      { id: "fast", label: "Fast (lower quality first)", icon: "download", checked: !!p.fast,
        hint: "MP3 320 now, upgraded to lossless later. A song also in a normal playlist stays full quality." },
      ...(spotify ? [{ id: "discover", label: "Use for Discover", icon: "discover", checked: !!p.discover_use,
        hint: "Discover learns from this playlist's artists" }] : []),
      ...(spotify ? [{ id: p.paused ? "resume" : "pause", label: p.paused ? "Resume" : "Pause", icon: p.paused ? "play" : "pause",
        hint: p.paused ? `Read it from ${from} again` : `Stop reading it from ${from}, keep its songs` }] : []),
      "-",
      { id: "remove", label: "Remove playlist", icon: "trash", danger: true },
    ], (what) => act(id, what));
  });
  const tracksDone = selected ? await renderTracks($("#tracks", root), list.find((p) => p.id === selected), list,
    params.get("q") || "") : null;
  return () => tracksDone?.();
}

const ROTATION_LABEL = { keep: "Weekly · keeps copies", replace: "Weekly · replaces" };
const KIND_TAG = { sister: "Sister mix", album: "Album", never_forget: "Never forget", kept: "Kept", inbox: "Inbox" };
const KIND_STATUS = {
  sister: "made by Discover from another playlist", album: "the whole album (track list from Deezer)",
  never_forget: "every song its playlist has ever held",
  kept: "Discover and weekly songs you starred or rated 5★ in Navidrome",
  inbox: "songs you dropped in with Ctrl K (Add to Inbox)",
};
const RECIPE_HELP = {
  deep: "Leaves out each artist's 3 most popular songs.",
  era: "Only songs released in the years most of this playlist comes from.",
  new_artists: "Only artists you have no songs by yet.",
};

// "Make a sister mix" (Phase 7): Discover, started only from one playlist's artists.
async function sisterDialog(p) {
  let recipes = {};
  try { recipes = (await api("/api/discovery")).status.recipes || {}; } catch { /* defaults below */ }
  openDialog({
    eyebrow: p.name || p.id, title: "Make a sister mix", submit: "Make it",
    body: `<p class="muted" style="margin:0 0 10px">New songs you don't have yet, found from this playlist's artists only.
        The result is its own playlist, “${esc(p.name || p.id)} · sister mix A”, that downloads like the others.</p>
      <div class="eyebrow" style="margin-bottom:6px">Recipes (any, or none)</div>
      ${Object.entries(recipes).map(([k, label]) => `<label class="row" style="gap:8px;align-items:flex-start;margin-bottom:8px">
        <input type="checkbox" name="recipe" value="${esc(k)}"><span><b>${esc(label)}</b><br><span class="sub">${esc(RECIPE_HELP[k] || "")}</span></span></label>`).join("")}
      <label class="row" style="gap:8px;margin-top:6px">Songs <input type="number" name="size" min="1" max="200" value="20" class="num" style="width:90px"></label>`,
    onSubmit: async (form) => {
      const chosen = [...form.querySelectorAll('[name="recipe"]:checked')].map((i) => i.value);
      const r = await api(`/api/playlists/${encodeURIComponent(p.id)}/sister-mix`, {
        method: "POST", body: { recipes: chosen, size: Number(form.size.value) || 20 } });
      toast(r.message);
      if (!r.started) return;
      // Discover runs in the background: report when it is done.
      const started = Date.now();
      const check = async () => {
        let st;
        try { st = (await api("/api/discovery")).status; } catch { return; }
        if (st.running && Date.now() - started < 10 * 60 * 1000) { setTimeout(check, 2500); return; }
        const res = st.sister;
        if (res && res.of === p.id) {
          toast(res.message, res.created ? "" : "error", 7000);
          if (res.created) { document.dispatchEvent(new CustomEvent("syncrequested")); if (location.hash.startsWith("#/playlists")) location.hash = `#/playlists?id=${encodeURIComponent(res.playlist_id)}`; }
        }
      };
      setTimeout(check, 2500);
    },
  });
}

// "Changes over time" (Phase 7): what each read of the playlist added and removed.
async function changesDialog(p) {
  let data;
  try { data = await api(`/api/playlists/${encodeURIComponent(p.id)}/changes?limit=60`); } catch (err) { toast(err.message, "error"); return; }
  const names = (list) => list.map((s) => `<li>${esc(s.artist)}${s.artist ? " – " : ""}${esc(s.title)}</li>`).join("");
  const row = (c) => {
    const day = fmtDate(c.at);
    const head = c.first ? `Started with ${c.added_n} song${c.added_n === 1 ? "" : "s"}`
      : [c.added_n ? `<span style="color:var(--success, inherit)">+${c.added_n}</span>` : "", c.removed_n ? `<span style="color:var(--warning)">−${c.removed_n}</span>` : ""].filter(Boolean).join(" ");
    const more = (n, shown) => (n > shown ? `<li class="faint">and ${n - shown} more</li>` : "");
    return `<details class="change"><summary><b class="num">${head}</b> <span class="faint">on ${esc(day)}</span></summary>
      ${c.added.length && !c.first ? `<div class="sub">Added</div><ul style="margin:2px 0 6px;padding-left:18px">${names(c.added)}${more(c.added_n, c.added.length)}</ul>` : ""}
      ${c.first ? `<ul style="margin:2px 0 6px;padding-left:18px">${names(c.added)}${more(c.added_n, c.added.length)}</ul>` : ""}
      ${c.removed.length ? `<div class="sub">Removed</div><ul style="margin:2px 0 6px;padding-left:18px">${names(c.removed)}${more(c.removed_n, c.removed.length)}</ul>` : ""}</details>`;
  };
  openDialog({
    eyebrow: p.name || p.id, title: "Changes over time", submit: "Close", cancel: "Back", wide: true,
    body: `${data.never_forget ? `<p class="muted" style="margin:0 0 10px">${icon("check")} Never forget is on: <a href="#/playlists?id=${encodeURIComponent(data.never_forget.id)}">${esc(data.never_forget.name)}</a> keeps every song.</p>` : ""}
      ${data.changes.length ? `<div style="max-height:60vh;overflow:auto">${data.changes.map(row).join("")}</div>`
        : '<p class="muted">No changes recorded yet. They are recorded from now on, at each read of the playlist.</p>'}`,
    onSubmit: () => {},
  });
}

// The last read of a playlist, as a tag + text. "ok" with a warning (e.g. the
// source cut the list short) is a warning, not "ok".
const SYNC_STATUS = {
  ok: ["ok", "Synced"], partial: ["warn", "Partly read"], incomplete: ["warn", "Not applied"],
  scrape_failed: ["warn", "Couldn't read"], aborted_threshold: ["warn", "Stopped: too many removals"],
};
function syncStatus(p) {
  if (!p.last_status) return esc("not synced yet");
  const [lvl, word] = SYNC_STATUS[p.last_status] || ["", p.last_status];
  const level = lvl === "ok" && p.last_error ? "warn" : lvl;
  const text = (p.last_error || "").replace(/^(partial list applied \(adds only\)|incomplete scrape, not applied): /, "");
  return `<span class="tag ${level}">${esc(level === "warn" && lvl === "ok" ? "Warning" : word)}</span>${text ? ` ${esc(text)}` : ""}`;
}
// Playlists without a picture (Discover Weekly, discovery batches...) get a
// placeholder of the same size, so every row's text starts at the same place.
const coverOrPlaceholder = (p, size) => (p.image_url ? cover(`/api/playlists/${encodeURIComponent(p.id)}/image`, size)
  : `<span class="cover ph" style="width:${size}px;height:${size}px" aria-hidden="true">${icon(p.kind === "discovery" || p.rotation || p.kind === "sister" ? "discover" : "playlist")}</span>`);

function playlistRow(p, active, copies = [], selected = "") {
  const c = p.counts || {};
  const { parts, total, playable: ok } = playlistParts(c);
  const attention = (c.failed || 0) + (c.held || 0) + (p.owned_review || 0);
  const advertised = p.track_count != null && p.track_count !== total ? p.track_count : null;
  const kind = p.kind === "discovery" ? '<span class="tag">Discovery</span>'
    : KIND_TAG[p.kind] ? `<span class="tag">${KIND_TAG[p.kind]}</span>`
    : p.kind === "deezer" ? '<span class="tag" data-tooltip="Read from Deezer\'s public playlist page">Deezer</span>'
    : p.rotation ? `<span class="tag">${ROTATION_LABEL[p.rotation] || "Weekly"}</span>` : "";
  const paused = p.paused ? '<span class="tag">Paused</span>' : "";
  const fast = `<span class="tag fast-tag" data-tooltip="Fast: MP3 320 first, upgraded to lossless later"${p.fast ? "" : " hidden"}>Fast</span>`;
  const dc = p.kind === "spotify" || p.kind === "deezer" ? `<span class="dc-flag" data-tooltip="Used for Discover"${p.discover_use ? "" : " hidden"}>${icon("discover", "Used for Discover")}</span>` : "";
  const status = p.paused ? esc(`paused: not read from ${p.kind === "deezer" ? "Deezer" : "Spotify"}; its songs stay`)
    : p.kind === "discovery" ? esc("made by Discover") : KIND_STATUS[p.kind] ? esc(KIND_STATUS[p.kind]) : syncStatus(p);
  return `<tr data-pid="${esc(p.id)}"${active ? ' aria-current="true"' : ""}>
    <td class="pl-name"><div class="with-cover">${coverOrPlaceholder(p, 36)}<div>
      <a href="#/playlists?id=${esc(p.id)}" style="font-weight:700">${esc(p.name || p.id)}</a> ${kind}${paused}${fast}${dc}
      <div class="sub pl-status">${status}</div>
      ${attention ? `<a class="sub attn" href="#/review?view=${c.held || p.owned_review ? "decide" : "missing"}&playlist=${encodeURIComponent(p.id)}">${icon("review")}${attention} to review</a>` : ""}
      ${copies.length ? `<details class="copies"${copies.some((x) => x.id === selected) ? " open" : ""}><summary class="sub">${copies.length} weekly ${copies.length === 1 ? "copy" : "copies"}</summary>
        ${copies.map((x) => `<a href="#/playlists?id=${encodeURIComponent(x.id)}"${x.id === selected ? ' aria-current="true"' : ""}>${esc(x.name)}</a>`).join("")}</details>` : ""}</div></div></td>
    <td class="pl-progress">${segBar(parts, total, "thin")}<div class="sub num">${ok} / ${total} playable</div></td>
    <td class="num pl-count">${total}${advertised != null ? `<div class="sub faint" data-tooltip="The number ${p.kind === "deezer" ? "Deezer" : "Spotify"} shows for this playlist. The difference is songs it couldn't read (unavailable, local files or cut off by the source).">of ${advertised} listed</div>` : ""}</td>
    <td class="num pl-when">${fmtAgo(p.last_sync_at)}</td>
    <td class="pl-actions"><div class="row">
      <button class="ghost icon-only" data-pl="${esc(p.id)}" data-do="sync" data-tooltip="Sync this playlist now" aria-label="Sync ${esc(p.name || "this playlist")} now">${icon("sync")}</button>
      ${kebab(`data-pl="${esc(p.id)}" data-do="menu"`, `More for ${p.name || "this playlist"}`)}
    </div></td></tr>`;
}

// The Tracks card: filters, search (this playlist or all), table or grid.
async function renderTracks(el, p, lists = [], initialQ = "") {
  if (!p) return null;
  let tracks = await api(`/api/tracks?playlist_id=${encodeURIComponent(p.id)}`);
  let statuses = [...new Set(tracks.map((t) => t.status))];
  const names = Object.fromEntries(lists.map((x) => [x.id, x.name || x.id]));
  let filter = "", q = initialQ, scope = initialQ ? "all" : "here", all = null, seq = 0, debounce = null;
  let mode = view();

  el.innerHTML = `<div class="card flush tracks-card"><div class="card-head"><div class="with-cover">
      ${coverOrPlaceholder(p, 64)}<div><div class="eyebrow">Songs ${helpTip("pl.tracks")}</div><h2>${esc(p.name || p.id)}</h2></div></div>
      <div class="row tr-chips"></div></div>
    <div class="tr-progress" hidden><i></i></div>
    <input type="file" class="tr-file-input" accept=".flac,.wav,.mp3,audio/flac,audio/wav,audio/mpeg" hidden>
    <div class="row tr-tools">
      <label class="tr-search">${icon("search")}<input type="search" id="tr-q" placeholder="Search songs, artists, albums…" aria-label="Search songs" autocomplete="off"><kbd>/</kbd></label>
      <select id="tr-scope" aria-label="Where to search"><option value="here">This playlist</option><option value="all">All playlists</option></select>
      <div class="seg-view" role="group" aria-label="Song view">
        <button type="button" data-view="table" aria-pressed="${mode === "table"}" aria-label="Rows" data-tooltip="Rows">${icon("table")}</button>
        <button type="button" data-view="grid" aria-pressed="${mode === "grid"}" aria-label="Grid" data-tooltip="Grid with covers">${icon("grid")}</button>
      </div>
      <button type="button" class="tr-add" data-tooltip="Add a song that isn't on Spotify (your own file)">${icon("plus")}Song not on Spotify</button>${helpTip("pl.extra")}
      <button type="button" class="tr-zip" data-pl="${esc(p.id)}" data-do="zip" data-tooltip="Every song of this playlist as a .zip, with its .m3u8 playlist file">${icon("download")}Download .zip</button>
    </div>
    <div class="tr-body"></div></div>`;
  const chipsEl = $(".tr-chips", el), body = $(".tr-body", el);

  const drawChips = () => {
    chipsEl.innerHTML = scope === "all" ? "" : `<button class="chip" data-f="" aria-pressed="${!filter}">All ${tracks.length}</button>
      ${statuses.map((s) => `<button class="chip" data-f="${esc(s)}" aria-pressed="${filter === s}">${esc(statusLabel(s))} ${tracks.filter((t) => t.status === s).length}</button>`).join("")}`;
  };
  const hay = (t) => `${t.title} ${artists(t)} ${t.album || ""}`;
  const drawHere = () => {
    let rows = filter ? tracks.filter((t) => t.status === filter) : tracks;
    if (q) rows = rows.filter((t) => matchesAll(hay(t), q));
    if (!rows.length) return `<div class="empty">${q ? `No song matches “${esc(q)}”.` : "No songs."}</div>`;
    if (mode === "grid") {
      return `<div class="track-grid">${rows.map((t) => `<div class="track-tile${t.excluded ? " is-excluded" : ""}">
          ${trackCover(t, 160).replace('class="cover ', 'class="cover tile-cover ')}
          <div class="row" style="justify-content:space-between">${statusTag(t.status)}<span class="row" style="gap:2px"><span class="faint num">#${t.position + 1}</span>${kebab(`data-song="${esc(t.spotify_id)}"`, `More for ${t.title}`)}</span></div>
          <div class="t" title="${esc(t.title)}">${esc(t.title)}</div><div class="sub">${esc(artists(t))}</div>
          <div class="sub faint">${esc(t.album || "")}</div>${songBadges(t)}</div>`).join("")}</div>`;
    }
    return `<div class="table-wrap"><table class="ttable"><thead><tr><th class="num">#</th><th>Title</th><th>Album</th><th>Status</th><th>File / reason</th><th><span class="sr-only">Actions</span></th></tr></thead>
      <tbody>${rows.map((t) => `<tr${t.excluded ? ' class="is-excluded"' : ""}>
        <td class="num faint">${t.position + 1}</td>
        <td><div class="with-cover">${trackCover(t, 36)}<div><div style="font-weight:700">${esc(t.title)}</div>
          <div class="sub">${esc(artists(t))} · ${fmtDur(t.duration_ms)}</div>${songBadges(t)}</div></div></td>
        <td class="sub">${esc(t.album || "")}${t.quality ? `<div class="faint">${esc(t.quality)}${t.quality_tier === "fallback" ? " · lower quality" : ""}</div>` : ""}</td>
        <td>${statusTag(t.status)} ${t.status === "owned" ? badge("shield", "Your own file, never moved or deleted") : ""}</td>
        <td class="sub tr-file">${esc(t.file_path || t.last_error || "")}</td>
        <td class="tr-kebab">${kebab(`data-song="${esc(t.spotify_id)}"`, `More for ${t.title}`)}</td></tr>`).join("")}</tbody></table></div>`;
  };
  const drawAll = () => {
    if (!q) return '<div class="empty">Type to search every playlist.</div>';
    if (!all) return '<div class="empty">Searching…</div>';
    if (!all.length) return `<div class="empty">No song in any playlist matches “${esc(q)}”.</div>`;
    return `<div class="table-wrap"><table class="ttable all"><thead><tr><th>Title</th><th>Playlists</th><th>Status</th><th>File / reason</th></tr></thead>
      <tbody>${all.map((t) => `<tr>
        <td><div class="with-cover">${trackCover(t, 36)}<div><div style="font-weight:700">${esc(t.title)}</div>
          <div class="sub">${esc(artists(t))} · ${fmtDur(t.duration_ms)}</div></div></div></td>
        <td>${t.playlists.map((x) => `<a class="pl-chip" href="#/playlists?id=${encodeURIComponent(x.id)}">${esc(names[x.id] || x.name || x.id)}</a>`).join(" ")}</td>
        <td>${statusTag(t.status)}</td>
        <td class="sub tr-file">${esc(t.file_path || t.last_error || "")}</td></tr>`).join("")}</tbody></table></div>`;
  };
  const draw = () => { drawChips(); body.innerHTML = scope === "all" ? drawAll() : drawHere(); };
  const searchAll = () => {
    const mine = ++seq;
    all = null;
    draw();
    if (!q) return;
    api(`/api/tracks/search?q=${encodeURIComponent(q)}`).then((r) => { if (mine === seq) { all = r; draw(); } })
      .catch((err) => { if (mine === seq) body.innerHTML = `<div class="empty">${esc(err.message)}</div>`; });
  };

  chipsEl.addEventListener("click", (e) => {
    const b = e.target.closest("[data-f]");
    if (b) { filter = b.dataset.f; draw(); }
  });
  const reload = async () => {
    tracks = await api(`/api/tracks?playlist_id=${encodeURIComponent(p.id)}`);
    statuses = [...new Set(tracks.map((t) => t.status))];
    if (filter && !statuses.includes(filter)) filter = "";
    draw();
    document.dispatchEvent(new CustomEvent("reviewchange"));
  };
  const progress = $(".tr-progress", el);
  const fileInput = $(".tr-file-input", el);
  let replaceFor = null;
  const sendFile = async (t, file, force = false) => {
    progress.hidden = false;
    try {
      const url = `/api/tracks/${encodeURIComponent(t.spotify_id)}/upload?${new URLSearchParams({ filename: file.name, force: String(force) })}`;
      const r = await uploadRaw(url, file, (f) => { progress.firstElementChild.style.width = `${Math.round(f * 100)}%`; });
      toast(r?.message === "installed" || r?.done ? `Your file is used for “${t.title}”` : (r?.message || "Uploaded"));
      await reload();
    } catch (err) {
      if (err.status === 422 && /use anyway/i.test(err.message) && confirm(`${err.message}\n\nUse it anyway?`)) return sendFile(t, file, true);
      toast(err.message, "error", 8000);
    } finally { progress.hidden = true; progress.firstElementChild.style.width = "0"; }
  };
  fileInput.addEventListener("change", () => {
    const file = fileInput.files[0];
    fileInput.value = "";
    if (file && replaceFor) sendFile(replaceFor, file);
  });
  const songAction = async (t, what) => {
    const id = encodeURIComponent(t.spotify_id);
    const post = (path, body = {}) => api(path, { method: "POST", body });
    try {
      if (what === "preview" || what === "play") {
        const b = document.createElement("button");
        b.dataset.play = `${t.spotify_id}:${what === "preview" ? "preview" : "file"}`;
        b.dataset.src = what === "preview" ? `/api/tracks/${id}/preview` : `/api/tracks/${id}/audio`;
        playToggle(b);
      } else if (what === "manual") {
        manualDialog(t.spotify_id, `${t.title}`);
      } else if (what === "album") {
        const r = await post(`/api/tracks/${id}/album`);
        toast(r.message, "", 6000);
        document.dispatchEvent(new CustomEvent("syncrequested"));
      } else if (what === "redownload") {
        const own = t.status === "owned";
        if (!confirm(own ? `Download another copy of “${t.title}”? Your own file stays where it is, untouched.`
          : `Delete this file of “${t.title}” and search Soulseek for a different version? The old file won't be used again.`)) return;
        const r = await post(`/api/tracks/${id}/redownload`);
        toast([r.message, r.search].filter(Boolean).join("; "), "", 6000);
        document.dispatchEvent(new CustomEvent("syncrequested"));
        await reload();
      } else if (what === "keep") {
        const r = await post(`/api/tracks/${id}/keep`, {});
        toast(r.message, "", 6000);
        await reload();
      } else if (what === "wrong") {
        wrongDialog(t, p, reload);
      } else if (what === "names") {
        namesDialog(t, reload);
      } else if (what === "search-now") {
        const r = await post(`/api/tracks/${id}/search-now`);
        toast(r.message);
        if (r.done) document.dispatchEvent(new CustomEvent("syncrequested"));
      } else if (what === "replace") {
        replaceFor = t;
        fileInput.click();
      } else if (what === "exclude") {
        const r = await post(`/api/playlists/${encodeURIComponent(p.id)}/tracks/${id}/exclude`, { excluded: !t.excluded });
        toast(r.message);
        await reload();
      } else if (what === "delete") {
        if (!confirm(`Delete the file of “${t.title}”? It moves to Review → Not found and isn't downloaded again until you retry, upload your own file or search with your own names.`)) return;
        await post(`/api/tracks/${id}/delete-file`);
        toast("File deleted");
        await reload();
      } else if (what === "remove-extra") {
        if (!confirm(`Remove “${t.title}” from this playlist?`)) return;
        const r = await api(`/api/playlists/${encodeURIComponent(p.id)}/songs/${id}`, { method: "DELETE" });
        toast(r.message);
        await reload();
      }
    } catch (err) { toast(err.message, "error", 7000); }
  };
  body.addEventListener("click", (e) => {
    const b = e.target.closest("[data-song]");
    if (!b) return;
    const t = tracks.find((x) => x.spotify_id === b.dataset.song);
    if (t) openMenu(b, songMenu(t, p), (what) => songAction(t, what));
  });
  $(".tr-add", el).addEventListener("click", () => addSongDialog(p, tracks, reload));
  $("#tr-q", el).addEventListener("input", (e) => {
    q = e.target.value.trim();
    clearTimeout(debounce);
    if (scope === "all") debounce = setTimeout(searchAll, 250); else draw();
  });
  $("#tr-scope", el).addEventListener("change", (e) => {
    scope = e.target.value;
    if (scope === "all") searchAll(); else draw();
  });
  $(".seg-view", el).addEventListener("click", (e) => {
    const b = e.target.closest("[data-view]");
    if (!b) return;
    mode = b.dataset.view;
    try { localStorage.setItem("ss.view", mode); } catch { /* private mode */ }
    $$("[data-view]", el).forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    draw();
  });
  const onKey = (e) => {
    if (e.key !== "/" || e.ctrlKey || e.metaKey || e.target.closest("input, textarea, select, [contenteditable]")) return;
    e.preventDefault();
    $("#tr-q", el)?.focus();
  };
  document.addEventListener("keydown", onKey);
  if (initialQ) { $("#tr-q", el).value = initialQ; $("#tr-scope", el).value = "all"; searchAll(); } else draw();
  return () => document.removeEventListener("keydown", onKey);
}

// Badges for what the user did to a song.
function songBadges(t) {
  const bits = [];
  if (t.excluded) bits.push('<span class="tag" data-tooltip="Left out of this playlist (⋮ → Never include)">Excluded</span>');
  if (t.extra) bits.push(`<span class="tag" data-tooltip="You added this song; it stays when Spotify changes the playlist">${t.spotify_id.startsWith("up:") ? "Not on Spotify" : "Added by you"}</span>`);
  else if (t.source === "upload") bits.push('<span class="tag" data-tooltip="You uploaded this file; plsync won\'t replace it">Your file</span>');
  let own = [];
  try { own = JSON.parse(t.custom_queries || "[]"); } catch { /* */ }
  if (own.length) bits.push(`<span class="tag" data-tooltip="${esc(`Searched first: ${own.join(" · ")}`)}">Your names</span>`);
  if (t.last_error === "deleted by you") bits.push('<span class="tag">Deleted by you</span>');
  if (t.kept_at) bits.push(`<span class="tag ok" data-tooltip="${esc(`Kept (${t.kept_via || "you"}): in your library for good`)}">Kept</span>`);
  if (t.suspect && t.status === "done") bits.push(`<span class="tag warn" data-tooltip="${esc(`Maybe the wrong song: ${t.suspect}`)}">Maybe wrong</span>`);
  if (t.acoustid === "verified") bits.push('<span class="tag ok" data-tooltip="The audio fingerprint matches the MusicBrainz recording (AcoustID)">Verified</span>');
  if (t.verdict === "lossy") bits.push(`<span class="tag warn" data-tooltip="${esc(`The sound stops at ${(t.cutoff_hz / 1000).toFixed(1)} kHz: this lossless file was made from an MP3. Kept as lower quality; replaced when a real one turns up.`)}">Made from MP3</span>`);
  else if (t.verdict === "upsampled") bits.push(`<span class="tag" data-tooltip="${esc(`Nothing above ${(t.cutoff_hz / 1000).toFixed(1)} kHz: CD quality saved as hi-res`)}">Upsampled</span>`);
  return bits.length ? `<div class="song-tags">${bits.join("")}</div>` : "";
}

const DISCOVER_KINDS = ["discovery", "sister", "weekly"];

function songMenu(t, p = {}) {
  const local = t.spotify_id.startsWith("up:");
  const hasFile = ["done", "owned"].includes(t.status) && !!t.file_path;
  const managed = t.status === "done" && t.managed && t.file_path;
  let own = [];
  try { own = JSON.parse(t.custom_queries || "[]"); } catch { /* */ }
  const items = [];
  if (t.preview_url) items.push({ id: "preview", label: "Play Spotify preview", icon: "play", hint: "30 seconds from Spotify" });
  if (hasFile) items.push({ id: "play", label: "Play the file", icon: "play" });
  if (items.length) items.push("-");
  if (hasFile && !t.kept_at && (DISCOVER_KINDS.includes(p.kind) || p.rotation)) items.push({ id: "keep",
    label: "Keep this song", icon: "star", hint: "Moves it into your library and into “Kept”; Discover never deletes it" });
  if (hasFile && !local) items.push({ id: "wrong", label: "Wrong song…", icon: "skip",
    hint: "Another file of this song, or another song in its place" });
  if (hasFile && !local) items.push({ id: "redownload", label: "Search again for a different version", icon: "sync",
    hint: t.status === "owned" ? "Your own file stays; plsync downloads another copy" : "Deletes this file; it won't be used again" });
  if (!local) items.push({ id: "names", label: "Search with my own names…", icon: "search",
    hint: own.length ? `Now: ${own.join(" · ")}` : "For songs listed under another name on Soulseek" });
  if (!local && ["failed", "pending", "skipped"].includes(t.status)) items.push({ id: "search-now", label: "Search now", icon: "search" });
  if (!local) items.push({ id: "manual", label: "Search Soulseek myself…", icon: "search", hint: "See every file and pick one" });
  items.push({ id: "replace", label: hasFile ? "Replace with my file…" : "Use my file…", icon: "download",
    hint: "FLAC, WAV or MP3; marked as your file" });
  if (!local && (t.album || t.spotify_id.startsWith("dz:"))) items.push({ id: "album", label: "Get the full album", icon: "playlist",
    hint: t.album ? `“${t.album}” as its own playlist` : "As its own playlist" });
  items.push("-");
  items.push({ id: "exclude", label: "Never include in this playlist", icon: "skip", checked: !!t.excluded,
    hint: "Left out of this playlist and not downloaded for it" });
  if (t.extra) items.push({ id: "remove-extra", label: "Remove from this playlist", icon: "trash", danger: true });
  if (managed && !(local && t.extra)) items.push({ id: "delete", label: "Delete file", icon: "trash", danger: true,
    hint: "Waits under Review → Not found until you act" });
  return items;
}

// "Wrong song" (vision 9): another file of the same song, or another song in its place.
export function wrongDialog(t, p, done) {
  openDialog({
    eyebrow: "Wrong song", title: `${t.title} · ${artists(t)}`, submit: "Do it",
    body: `<label class="row" style="gap:8px;align-items:flex-start"><input type="radio" name="action" value="another_file" checked>
        <span><b>Another file of this song</b><br><span class="faint">The file is the wrong version (live, remix, another song).
        It is deleted, never used again, and plsync searches again.</span></span></label>
      <label class="row" style="gap:8px;align-items:flex-start;margin-top:10px"><input type="radio" name="action" value="another_song">
        <span><b>Another song in its place</b><br><span class="faint">This playlist should have had a different song.
        Paste a Spotify or Deezer link, or write <code>Artist - Title</code>.</span></span></label>
      <input name="replacement" placeholder="https://open.spotify.com/track/…  or  Artist - Title" style="margin-top:8px;width:100%">`,
    onSubmit: async (form) => {
      const action = form.action.value;
      const r = await api(`/api/tracks/${encodeURIComponent(t.spotify_id)}/wrong`, { method: "POST",
        body: { action, replacement: form.replacement.value.trim() || null, playlist_id: p?.id || null } });
      toast([r.message, r.search].filter(Boolean).join("; "), "", 7000);
      document.dispatchEvent(new CustomEvent("syncrequested"));
      await done?.();
    },
  });
}

// "Search with my own names" (vision4 item 10): used here and in Review.
export function namesDialog(t, done) {
  let own = [];
  try { own = JSON.parse(t.custom_queries || "[]"); } catch { /* */ }
  openDialog({
    eyebrow: "Search with my own names", title: `${t.title} · ${artists(t)}`, submit: "Save",
    body: `<p class="sub" style="margin-top:0">Some songs are shared under another name: a different spelling, the
        original title, another artist credit. Write one name per line, like <code>Artist - Title</code> or just a title.
        plsync searches with these first and accepts files named this way. The length must still match.</p>
      <textarea name="names" rows="5" placeholder="Vasilis Papakonstantinou - Den Iparho&#10;Den Yparho">${esc(own.join("\n"))}</textarea>
      ${["failed", "pending", "skipped", "held"].includes(t.status) ? '<label class="row" style="gap:8px;margin-top:8px"><input type="checkbox" name="now" checked> Search now</label>' : ""}`,
    onSubmit: async (form) => {
      const names = form.names.value.split("\n").map((x) => x.trim()).filter(Boolean);
      const r = await api(`/api/tracks/${encodeURIComponent(t.spotify_id)}/names`, { method: "PUT",
        body: { names, search: !!form.now?.checked } });
      toast(r.message, "", 6000);
      if (form.now?.checked) document.dispatchEvent(new CustomEvent("syncrequested"));
      await done?.();
    },
  });
}

// Where a mirrored playlist is read from (ids "dz-…" are Deezer playlists).
const serviceOf = (id) => (String(id).startsWith("dz-") ? "Deezer" : "Spotify");

// A song that isn't on Spotify (vision4 item 9): upload a file or use one from the music folder.
function addSongDialog(p, tracks, done) {
  const { dialog: d } = openDialog({
    eyebrow: `Add to ${p.name || p.id}`, title: "A song that isn't on Spotify", submit: "Add song", wide: true,
    body: `<div class="seg-view src-tabs" role="group" aria-label="Where the file comes from">
        <button type="button" data-src="upload" aria-pressed="true">${icon("download")}Upload a file</button>
        <button type="button" data-src="library" aria-pressed="false">${icon("folder")}From my music folder</button></div>
      <div data-pane="upload"><input type="file" name="file" accept=".flac,.wav,.mp3,audio/flac,audio/wav,audio/mpeg"></div>
      <div data-pane="library" hidden><input type="search" name="libq" placeholder="Search your music folder…" autocomplete="off">
        <div class="lib-results"></div><input type="hidden" name="libpath"></div>
      <div class="dlg-grid">
        <label><span>Artist</span><input type="text" name="artist" autocomplete="off"></label>
        <label><span>Title</span><input type="text" name="title" autocomplete="off"></label>
        <label><span>Album <span class="faint">(optional)</span></span><input type="text" name="album" autocomplete="off"></label>
        <label><span>Place it</span><select name="after"><option value="">At the end</option>
          ${tracks.filter((t) => !t.excluded).map((t) => `<option value="${esc(t.spotify_id)}">After ${t.position + 1}. ${esc(t.title)}</option>`).join("")}</select></label>
      </div>
      <p class="faint" style="font-size:12px;margin:8px 0 0">Marked “Not on Spotify”. It stays in this playlist when Spotify changes it,
        and is written into the playlist file for Navidrome. Empty artist or title: taken from the file's tags.</p>
      <div class="up-progress" hidden><i></i></div>`,
    onSubmit: async (form) => {
      const src = d.querySelector(".src-tabs [aria-pressed=true]").dataset.src;
      const meta = { artist: form.artist.value.trim(), title: form.title.value.trim(), album: form.album.value.trim() };
      let r;
      if (src === "upload") {
        const file = form.file.files[0];
        if (!file) throw new Error("Choose a FLAC, WAV or MP3 file.");
        const bar = d.querySelector(".up-progress");
        bar.hidden = false;
        const q = new URLSearchParams({ filename: file.name, ...meta, after: form.after.value });
        r = await uploadRaw(`/api/playlists/${encodeURIComponent(p.id)}/songs?${q}`, file,
          (f) => { bar.firstElementChild.style.width = `${Math.round(f * 100)}%`; });
      } else {
        if (!form.libpath.value) throw new Error("Pick a file from your music folder.");
        r = await api(`/api/playlists/${encodeURIComponent(p.id)}/songs/link`, { method: "POST",
          body: { path: form.libpath.value, ...meta, after: form.after.value || null } });
      }
      toast(r.done ? `Added “${meta.title || "the song"}” to ${p.name || "the playlist"}` : r.message, "", 6000);
      await done();
    },
  });
  const form = d.querySelector("form");
  d.querySelector(".src-tabs").addEventListener("click", (e) => {
    const b = e.target.closest("[data-src]");
    if (!b) return;
    d.querySelectorAll(".src-tabs [data-src]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    d.querySelectorAll("[data-pane]").forEach((x) => { x.hidden = x.dataset.pane !== b.dataset.src; });
  });
  form.file.addEventListener("change", () => {
    const g = guessFromFilename(form.file.files[0]?.name || "");
    if (!form.artist.value) form.artist.value = g.artist;
    if (!form.title.value) form.title.value = g.title;
  });
  let timer = null;
  form.libq.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const q = form.libq.value.trim();
      const box = d.querySelector(".lib-results");
      if (q.length < 2) { box.innerHTML = ""; return; }
      const rows = await api(`/api/library/search?q=${encodeURIComponent(q)}`).catch(() => []);
      box.innerHTML = rows.length ? rows.map((r) => `<button type="button" class="lib-hit" data-path="${esc(r.path)}"
          data-artist="${esc((() => { try { return JSON.parse(r.artists_json || "[]")[0] || ""; } catch { return ""; } })())}"
          data-title="${esc(r.title || "")}" data-album="${esc(r.album || "")}"><b>${esc(r.title || r.path.split("/").pop())}</b>
          <span class="sub">${esc(r.path)}</span></button>`).join("") : '<div class="faint">No file found.</div>';
    }, 250);
  });
  d.querySelector(".lib-results").addEventListener("click", (e) => {
    const b = e.target.closest(".lib-hit");
    if (!b) return;
    d.querySelectorAll(".lib-hit").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    form.libpath.value = b.dataset.path;
    if (!form.artist.value) form.artist.value = b.dataset.artist;
    if (!form.title.value) form.title.value = b.dataset.title;
    if (!form.album.value) form.album.value = b.dataset.album;
  });
}

// ===========================================================================
// REVIEW: one place for every song that needs a decision, in plain words
// ===========================================================================
const VIEWS = [
  { id: "decide", label: "Listen & decide", icon: "review", keys: ["held", "owned"],
    hint: "A file was found or you already had one. Check it's the right song." },
  { id: "missing", label: "Not found", icon: "notfound", keys: ["failed"],
    hint: "No good file yet. plsync keeps trying; you can help." },
  { id: "lower", label: "Lower quality", icon: "download", keys: ["fallback"],
    hint: "Playing now, and plsync looks for a better copy by itself." },
  { id: "skipped", label: "Skipped", icon: "skip", keys: ["skipped"], hint: "Songs you gave up on." },
  { id: "wrong", label: "Maybe wrong", icon: "mismatch", keys: ["suspect"],
    hint: "Downloads that may be another song or version. Listen and say." },
];

// Turn the technical error into something a person can act on.
export function explainFailure(err) {
  const e = (err || "").toLowerCase();
  if (/not logged in|slskd is not|not reachable|could not check slskd/.test(e))
    return "Soulseek wasn't connected, so the song wasn't searched.";
  if (/no acceptable search results/.test(e))
    return "Nobody on Soulseek was sharing it in a format you accept.";
  if (/decoded length|duration/.test(e)) return "Copies were found, but none had the right length.";
  if (/bit|hz|kbps|format/.test(e)) return "Copies were found, but not at the quality you asked for.";
  if (/queued|stalled|exceeded|transfer|slot|errored|rejected|timed out|size mismatch/.test(e))
    return "Copies were found, but the people sharing them were busy or the download stopped.";
  return "The download didn't work.";
}

const secs = (ms) => Math.round((ms || 0) / 1000);
function diffText(a, b) {
  const d = secs(a) - secs(b);
  if (d === 0) return "the same length";
  return `${Math.abs(d)} s ${d > 0 ? "longer" : "shorter"}`;
}

export async function review(root, params) {
  const data = await api("/api/attention");
  const pl = params?.get("playlist") || "";
  const inPl = (t) => !pl || (data.playlists[t.spotify_id] || []).some((p) => p.id === pl);
  const rowsOf = (view) => view.keys.flatMap((k) => (data[k] || []).map((t) => ({ ...t, _kind: k }))).filter(inPl);
  const counts = Object.fromEntries(VIEWS.map((v) => [v.id, rowsOf(v).length]));
  const viewId = params?.get("view") || VIEWS.find((v) => counts[v.id])?.id || "decide";
  const view = VIEWS.find((v) => v.id === viewId) || VIEWS[0];
  const rows = rowsOf(view);
  const plName = pl ? Object.values(data.playlists).flat().find((p) => p.id === pl)?.name : "";

  const bits = [];
  if (counts.decide) bits.push(`${counts.decide} need${counts.decide === 1 ? "s" : ""} a quick check`);
  if (counts.missing) bits.push(`${counts.missing} couldn't be found yet`);
  if (counts.lower) bits.push(`${counts.lower} ${counts.lower === 1 ? "is" : "are"} waiting for a better copy`);
  const summary = bits.length ? `${bits.join(" · ")}.` : "All good: every song has a file.";
  const href = (v) => `#/review?view=${v}${pl ? `&playlist=${encodeURIComponent(pl)}` : ""}`;

  root.innerHTML = `
    ${header("Review", plName ? `Review · ${plName}` : "Review", esc(summary),
      pl ? `<a class="btn" href="#/review?view=${view.id}">${icon("x")}All playlists</a>` : "")}
    <div class="seg-cards" role="tablist">${VIEWS.map((v) => `
      <a class="seg-card${v.id === view.id ? " on" : ""}${counts[v.id] ? "" : " none"}" role="tab" aria-selected="${v.id === view.id}" href="${href(v.id)}">
        <span class="row" style="gap:8px">${icon(v.icon)}<b>${esc(v.label)}</b><span class="num big">${counts[v.id]}</span></span>
        <span class="sub">${esc(v.hint)}</span></a>`).join("")}</div>
    ${data.queued ? `<div class="note" style="margin:12px 0">${icon("clock")} ${data.queued} change${data.queued === 1 ? "" : "s"} will be applied when the running sync finishes.</div>` : ""}
    <div class="toolbar">
      ${helpTip(`review.${view.id}`)}
      <input type="search" id="rv-q" placeholder="Filter by title or artist…" aria-label="Filter songs">
      <label class="row" style="gap:6px;font-size:12.5px"><input type="checkbox" id="rv-all"> Select all</label>
      <div class="row bulk" id="rv-bulk" hidden><span class="faint" id="rv-n"></span>${bulkButtons(view.id)}</div>
    </div>
    <div class="stack" id="att-list">${rows.length ? rows.map((t) => attentionCard(t, data)).join("")
      : `<div class="card empty">${icon("check")} Nothing here${pl ? " for this playlist" : ""}.</div>`}</div>
    <input type="file" id="upload-input" accept=".flac,.wav,.mp3,audio/flac,audio/wav,audio/mpeg" hidden>
    <dialog class="card picker" id="lib-picker" aria-label="Pick a file from your library">
      <div class="spread"><div><div class="eyebrow">Use a file you already have</div><h2 id="lib-for"></h2></div>
        <button class="ghost icon-only" id="lib-close" aria-label="Close">${icon("x")}</button></div>
      <input type="search" id="lib-q" placeholder="Search your music folder (title, artist or folder)…" aria-label="Search your library">
      <div id="lib-results" class="lib-results"></div>
      <p class="faint" style="margin:0;font-size:12px">The file stays where it is and is never changed; the playlist just points to it.</p>
    </dialog>`;

  const post = (path, body = {}) => api(path, { method: "POST", body });
  const reload = () => { document.dispatchEvent(new CustomEvent("reviewchange")); review(root, params); };
  const act = async (fn, okMsg) => {
    try { const r = await fn(); toast(r?.message || okMsg); reload(); } catch (err) { toast(err.message, "error"); }
  };
  const ACTIONS = {
    "suspect-ok": (id) => act(() => post(`/api/tracks/${encodeURIComponent(id)}/suspect/clear`)),
    wrong: (id) => {
      const t = (data.suspect || []).find((x) => x.spotify_id === id);
      if (t) wrongDialog(t, null, reload);
    },
    upload: (id) => { uploadFor = id; $("#upload-input", root).click(); },
    library: (id, b) => openPicker(id, b.dataset.q || ""),
    manual: (id, b) => manualDialog(id, b.closest("[data-id]")?.querySelector("b")?.textContent || "", () => document.dispatchEvent(new CustomEvent("reviewchange"))),
    retry: (id) => act(() => post(`/api/tracks/${encodeURIComponent(id)}/retry`, { lower_quality: false })),
    lower: (id) => act(() => post(`/api/tracks/${encodeURIComponent(id)}/retry`, { lower_quality: true })),
    skip: (id) => {
      const reason = prompt("Why skip this song? (shown in the logs)", "not available");
      if (reason !== null) act(() => post(`/api/tracks/${encodeURIComponent(id)}/skip`, { reason }));
    },
    "accept-held": (id) => act(() => post(`/api/tracks/${encodeURIComponent(id)}/held`, { action: "accept" })),
    "reject-held": (id) => act(() => post(`/api/tracks/${encodeURIComponent(id)}/held`, { action: "reject" })),
    "accept-owned": (id) => act(() => post(`/api/tracks/${encodeURIComponent(id)}/owned`, { action: "accept" }), "Kept your file"),
    "download-owned": (id) => act(() => post(`/api/tracks/${encodeURIComponent(id)}/owned`, { action: "download" }), "Will download a copy on the next sync"),
    "upgrade-now": (id) => act(() => post(`/api/tracks/${encodeURIComponent(id)}/upgrade-now`)),
    names: (id) => { const t = rows.find((r) => r.spotify_id === id); if (t) namesDialog(t, async () => reload()); },
  };
  let uploadFor = null;

  $("#att-list", root).addEventListener("click", (e) => {
    const play = e.target.closest("[data-play]");
    if (play) { playToggle(play); return; }
    const b = e.target.closest("[data-act]");
    if (b && ACTIONS[b.dataset.act]) { ACTIONS[b.dataset.act](b.dataset.id, b); b.closest("details")?.removeAttribute("open"); }
  });

  // filter + selection + bulk
  const cards = () => $$("[data-card]", root);
  const selected = () => cards().filter((c) => !c.hidden && c.querySelector(".sel")?.checked).map((c) => c.dataset.card);
  const updateBulk = () => {
    const n = selected().length;
    $("#rv-bulk", root).hidden = !n;
    $("#rv-n", root).textContent = `${n} selected`;
  };
  $("#rv-q", root).addEventListener("input", (e) => {
    const q = e.target.value.trim().toLowerCase();
    cards().forEach((c) => { c.hidden = q && !c.dataset.text.includes(q); });
    updateBulk();
  });
  $("#rv-all", root).addEventListener("change", (e) => {
    cards().forEach((c) => { if (!c.hidden) c.querySelector(".sel").checked = e.target.checked; });
    updateBulk();
  });
  $("#att-list", root).addEventListener("change", (e) => { if (e.target.classList.contains("sel")) updateBulk(); });
  $("#rv-bulk", root).addEventListener("click", async (e) => {
    const b = e.target.closest("[data-bulk]");
    if (!b) return;
    const ids = selected();
    let reason = "";
    if (b.dataset.bulk === "skip") {
      reason = prompt(`Skip ${songs(ids.length)}? Reason (shown in the logs):`, "not available");
      if (reason === null) return;
    }
    let ok = 0;
    for (const id of ids) {
      const kind = $(`[data-card="${CSS.escape(id)}"]`, root)?.dataset.kind;
      const enc = encodeURIComponent(id);
      try {
        if (b.dataset.bulk === "keep") {
          if (kind === "owned") await post(`/api/tracks/${enc}/owned`, { action: "accept" });
          else if (kind === "held") await post(`/api/tracks/${enc}/held`, { action: "accept" });
          else continue;
        } else if (b.dataset.bulk === "retry") await post(`/api/tracks/${enc}/retry`, { lower_quality: false });
        else if (b.dataset.bulk === "lower") await post(`/api/tracks/${enc}/retry`, { lower_quality: true });
        else if (b.dataset.bulk === "skip") await post(`/api/tracks/${enc}/skip`, { reason });
        else if (b.dataset.bulk === "upgrade") await post(`/api/tracks/${enc}/upgrade-now`);
        ok += 1;
      } catch (err) { toast(`${err.message}`, "error"); }
    }
    toast(`Done for ${songs(ok)}`);
    reload();
  });

  $("#upload-input", root).addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || !uploadFor) return;
    const card = $(`[data-card="${CSS.escape(uploadFor)}"]`, root);
    const bar = card?.querySelector(".up-progress");
    const send = (force) => uploadFile(uploadFor, file, {
      force, onProgress: (f) => { if (bar) { bar.hidden = false; bar.firstElementChild.style.width = `${Math.round(f * 100)}%`; } },
    });
    try {
      toast(`Uploading ${file.name}…`);
      let r;
      try { r = await send(false); } catch (err) {
        if (err.status === 422 && /use anyway/.test(err.message) && confirm(`${err.message}\n\nUse this file anyway?`)) r = await send(true);
        else throw err;
      }
      toast(r.message || "Added to your library");
      reload();
    } catch (err) { if (bar) bar.hidden = true; toast(err.message, "error"); }
  });

  // library picker
  const dlg = $("#lib-picker", root);
  let pickFor = null;
  let timer = null;
  const search = async () => {
    const q = $("#lib-q", root).value.trim();
    const res = $("#lib-results", root);
    if (!q) { res.innerHTML = '<div class="faint">Type to search.</div>'; return; }
    const found = await api(`/api/library/search?q=${encodeURIComponent(q)}`);
    res.innerHTML = found.length ? found.map((f) => {
      let who = "";
      try { who = JSON.parse(f.artists_json || "[]").join(", "); } catch { /* */ }
      return `<button class="lib-row" data-path="${esc(f.path)}"><span><b>${esc(f.title || f.path.split("/").pop())}</b>
        <span class="sub">${esc(who)}${f.duration_ms ? ` · ${fmtDur(f.duration_ms)}` : ""}${f.fmt ? ` · ${esc(f.fmt)}` : ""}</span>
        <span class="sub faint" style="display:block">${esc(f.path)}</span></span><span class="row" style="gap:4px">${icon("check")}Use</span></button>`;
    }).join("") : '<div class="faint">No files match. Try fewer words.</div>';
  };
  function openPicker(id, q) {
    pickFor = id;
    $("#lib-for", root).textContent = rows.find((r) => r.spotify_id === id)?.title || "";
    $("#lib-q", root).value = q;
    dlg.showModal();
    search();
  }
  $("#lib-q", root).addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(search, 250); });
  $("#lib-close", root).addEventListener("click", () => dlg.close());
  $("#lib-results", root).addEventListener("click", (e) => {
    const b = e.target.closest("[data-path]");
    if (!b || !pickFor) return;
    dlg.close();
    act(() => post(`/api/tracks/${encodeURIComponent(pickFor)}/link`, { path: b.dataset.path }));
  });
  document.dispatchEvent(new CustomEvent("reviewchange"));
}

function bulkButtons(view) {
  const b = (k, ic, label) => `<button data-bulk="${k}">${icon(ic)}${label}</button>`;
  if (view === "decide") return b("keep", "check", "Keep / use selected");
  if (view === "missing") return b("retry", "sync", "Search again") + b("lower", "download", "Allow lower quality") + b("skip", "skip", "Skip");
  if (view === "lower") return b("upgrade", "search", "Look for better now");
  return b("retry", "sync", "Search again");
}

function attentionCard(t, data) {
  const id = t.spotify_id;
  const kind = t._kind;
  const pol = data.policy || {};
  const btn = (act, ic, label, cls = "") => `<button class="${cls}" data-act="${act}" data-id="${esc(id)}"${act === "library" ? ` data-q="${esc(t.title)}"` : ""}>${icon(ic)}${esc(label)}</button>`;
  const more = (items) => items.length ? `<details class="more"><summary class="btn">More</summary><div class="menu">${items.join("")}</div></details>` : "";
  const preview = t.preview_url ? playButton(id, "preview", "Spotify preview") : "";
  let what = "";
  let detail = "";
  let compare = "";
  let actions = "";
  if (kind === "held") {
    what = `A file was found, but it is ${diffText(Math.round((t.held_length_s || 0) * 1000), t.duration_ms)} than on Spotify.`;
    detail = "It may be another version (radio edit, live, extra silence). Listen and decide.";
    compare = `<div class="compare">
      <div><span class="eyebrow">Spotify</span><b class="num">${fmtDur(t.duration_ms)}</b>${preview}</div>
      <div><span class="eyebrow">Found file</span><b class="num">${fmtDur((t.held_length_s || 0) * 1000)}</b>
        <span class="sub">${esc(t.held_quality || "")} · shared by ${esc(t.held_user || "?")}</span>${playButton(id, "held", "Play found file")}</div></div>`;
    actions = btn("accept-held", "check", "Use this file", "primary") + btn("reject-held", "x", "Not this one, keep searching")
      + more([btn("upload", "download", "Upload my own file"), btn("library", "folder", "Pick from my library"), btn("skip", "skip", "Skip this song")]);
  } else if (kind === "owned") {
    const diff = t.lib_duration_ms != null ? diffText(t.lib_duration_ms, t.duration_ms) : null;
    what = "You already had this song, so your file is used instead of downloading it.";
    detail = "Your file is never moved, renamed or changed.";
    compare = `<div class="compare">
      <div><span class="eyebrow">Spotify</span><b class="num">${fmtDur(t.duration_ms)}</b>${preview}</div>
      <div><span class="eyebrow">Your file ${badge("shield", "Your own file")}</span><b class="num">${t.lib_duration_ms != null ? fmtDur(t.lib_duration_ms) : "?"}</b>
        <span class="sub" style="word-break:break-all">${esc(t.file_path)}${t.lib_fmt ? ` · ${esc(t.lib_fmt)}` : ""}${diff ? ` · ${diff}` : ""}</span>${playButton(id, "file", "Play my file")}</div></div>`;
    actions = btn("accept-owned", "check", "Looks right", "primary") + btn("download-owned", "download", "Download a new copy instead");
  } else if (kind === "failed") {
    what = explainFailure(t.last_error);
    const gaveUp = !!t.gave_up;
    const next = gaveUp ? `plsync stopped trying after ${t.attempts} attempt${t.attempts === 1 ? "" : "s"}.`
      : `Tried ${t.attempts} time${t.attempts === 1 ? "" : "s"}; next automatic try ${t.next_attempt_at ? fmtWhen(t.next_attempt_at) : "on the next sync"}.`;
    const lower = pol.fallback === "last_resort" && !gaveUp && t.attempts < pol.fallback_after
      ? ` From attempt ${pol.fallback_after} lower quality is allowed automatically.` : "";
    detail = `${next}${lower}`;
    let own = [];
    try { own = JSON.parse(t.custom_queries || "[]"); } catch { /* */ }
    if (own.length) detail += ` Your names: ${own.map((n) => `“${esc(n)}”`).join(", ")}.`;
    actions = btn("upload", "download", "Upload my file", "primary") + btn("names", "search", own.length ? "Change my names" : "Try other names")
      + btn("library", "folder", "Pick from my library")
      + btn("manual", "search", "Search manually")
      + preview + more([btn("retry", "sync", "Search again now"), btn("lower", "download", "Allow lower quality now"), btn("skip", "skip", "Skip this song")]);
    compare = t.last_error ? `<details class="tech"><summary>Technical details</summary><code>${esc(t.last_error)}</code></details>` : "";
  } else if (kind === "fallback") {
    what = `Playing a lower-quality copy (${esc(t.quality || "?")}) because no better one was found.`;
    detail = `plsync keeps looking and replaces it by itself. Next check ${t.upgrade_at ? fmtWhen(t.upgrade_at) : "on the next sync"}.`;
    actions = btn("upgrade-now", "search", "Look for better now", "primary") + btn("upload", "download", "Upload a better file")
      + playButton(id, "file", "Play current file") + preview;
  } else if (kind === "suspect") {
    what = `This download may be the wrong song: ${esc(t.suspect || "it doesn't look like the song")}.`;
    detail = `From ${esc(t.src_user || "a Soulseek peer")}${t.src_file ? `: <code>${esc(t.src_file.split(/[\\/]/).slice(-2).join("/"))}</code>` : ""}.`;
    compare = `<div class="compare">
      <div><span class="eyebrow">Spotify</span><b class="num">${fmtDur(t.duration_ms)}</b>${preview}</div>
      <div><span class="eyebrow">Downloaded file</span><b class="num">${esc(t.quality || "")}</b>${playButton(id, "file", "Play the file")}</div></div>`;
    actions = btn("suspect-ok", "check", "It's the right song", "primary") + btn("wrong", "skip", "Wrong song…");
  } else {
    what = `You skipped this song${t.last_error ? `: ${esc(t.last_error)}` : "."}`;
    detail = "It isn't searched and doesn't count as failed.";
    actions = btn("retry", "sync", "Search again", "primary") + btn("names", "search", "Try other names")
      + btn("upload", "download", "Upload my file") + btn("library", "folder", "Pick from my library");
  }
  const pls = (data.playlists[id] || []).map((p) => `<a class="pl-chip" href="#/playlists?id=${encodeURIComponent(p.id)}">${esc(p.name)}</a>`).join("");
  const text = `${t.title} ${artists(t)}`.toLowerCase();
  return `<div class="card att" data-card="${esc(id)}" data-kind="${esc(kind)}" data-text="${esc(text)}">
    <div class="att-side"><input type="checkbox" class="sel" aria-label="Select ${esc(t.title)}">${trackCover(t, 64)}</div>
    <div class="att-body">
      <div><div style="font-weight:700">${esc(t.title)}</div>
        <div class="sub">${esc(artists(t))}${t.album ? ` · ${esc(t.album)}` : ""} · ${fmtDur(t.duration_ms)}</div>
        <div class="row" style="gap:4px;margin-top:4px">${pls}</div></div>
      <div class="what">${what}</div>
      <div class="sub">${detail}</div>
      ${compare}
      <div class="up-progress" hidden><i></i></div>
      <div class="row att-actions">${actions}</div>
    </div></div>`;
}

// "in 3 h" / "3 h ago" for times in the future or past
function fmtWhen(iso) {
  const t = new Date(iso).getTime() - Date.now();
  if (t <= 0) return "on the next sync";
  const m = Math.round(t / 60000);
  if (m < 60) return `in ${m} min`;
  const h = Math.round(m / 60);
  if (h < 48) return `in ${h} h`;
  return `in ${Math.round(h / 24)} days`;
}

// ===========================================================================
// DISCOVER (Phase 3)
// ===========================================================================
const SIGNAL_LABEL = { "navidrome-plays": "Navidrome play counts", "navidrome-stars": "Navidrome stars",
  listenbrainz: "ListenBrainz", lastfm: "Last.fm" };
const SOURCE_LABEL = { deezer: "Deezer", listenbrainz: "ListenBrainz", lastfm: "Last.fm" };

export async function discover(root) {
  let data = await api("/api/discovery");
  let lists = await api("/api/playlists");
  const draw = () => {
    const st = data.status;
    const weekly = lists.filter((p) => p.rotation);
    const cands = data.candidates;
    const picked = cands.filter((c) => c.state === "picked").length;
    const batches = data.batches;
    const nextSize = Math.min(st.batch_size, cands.length) || st.batch_size;
    const ok = (sig) => (sig.startsWith("navidrome") ? st.navidrome : st[sig]);
    root.innerHTML = `
      ${header("Discover", "New music for you",
        "Suggestions from what you play in Navidrome and what's in your playlists. Nothing is downloaded until you pick a song or a Discovery playlist is made.",
        `<button id="dc-gen"${st.running ? " disabled" : ""}>${icon("search")}${cands.length ? "Refresh suggestions" : "Find suggestions"}</button>
         <button class="primary" id="dc-batch"${cands.length ? "" : " disabled"}>${icon("playlist")}Make a playlist now${cands.length ? ` (${Math.max(picked, nextSize)})` : ""}</button>`)}
      <div class="grid-2 dc-top">
        <section class="card">
          <div class="eyebrow">Automatic playlists ${helpTip("dc.auto")}</div>
          ${st.enabled ? `<p style="margin:6px 0 0"><b>On.</b> Every ${st.schedule_days} days a playlist of ${st.batch_size} songs is made${st.next_batch_at ? `; the next one ${fmtWhenDay(st.next_batch_at)}` : ""}.</p>`
            : `<p style="margin:6px 0 10px"><b>Off.</b> Turn it on to get a Discovery playlist every ${st.schedule_days} days, synced like your Spotify playlists.</p>
               <button class="primary" id="dc-on">${icon("check")}Turn on</button>`}
          <p class="faint" style="margin:10px 0 0;font-size:12px">Files go to <code>Discovery/&lt;playlist&gt;/</code>. Change size, schedule and sources in <a href="#/settings">Settings → Discover</a>.</p>
        </section>
        <section class="card">
          <div class="eyebrow">Learns from ${helpTip("dc.learns")}</div>
          <ul class="checks">${st.signals.map((s) => `<li>${icon(ok(s) ? "check" : "x")}${esc(SIGNAL_LABEL[s] || s)}${ok(s) ? "" : ' <span class="faint">(not connected: <a href="#/settings">Credentials</a>)</span>'}</li>`).join("")}
            <li>${icon(st.playlists_used ? "check" : "x")}Your playlists: <a href="#/playlists">${st.playlists_used} of ${st.playlists_total} switched on</a></li></ul>
          <div class="sub">Similar artists via ${esc(SOURCE_LABEL[st.similar_source] || st.similar_source)} · mix ${Math.round((1 - st.blend) * 100)}% playlists / ${Math.round(st.blend * 100)}% listening</div>
          ${st.running ? `<div class="sync-now" style="margin-top:10px"><div class="headline">${esc(st.step || "Working…")}</div><div class="indeterminate"><i></i></div></div>` : ""}
          ${st.last ? `<div class="sub" style="margin-top:8px">Last run ${fmtAgo(st.last.at)}: ${st.last.found} suggestion${st.last.found === 1 ? "" : "s"}${st.last.seeds?.length ? ` from ${esc(st.last.seeds.slice(0, 5).join(", "))}${st.last.seeds.length > 5 ? "…" : ""}` : ""}.</div>
            ${(st.last.notes || []).length ? `<details class="tech"><summary>${st.last.notes.length} note${st.last.notes.length === 1 ? "" : "s"}</summary>${st.last.notes.map((n) => `<div>${esc(n)}</div>`).join("")}</details>` : ""}` : ""}
        </section>
      </div>
      ${weeklyCard(weekly, lists)}
      ${releasesCard(data.releases || [], st)}
      ${howDiscoverWorks(st)}
      <section class="card flush" style="margin-top:14px"><div class="card-head"><div><div class="eyebrow">Suggestions ${helpTip("dc.suggestions")}</div>
          <h2>${cands.length ? `${cands.length} songs you don't have yet${picked ? ` · ${picked} picked for the next playlist` : ""}` : "No suggestions yet"}</h2></div></div>
        ${cands.length ? `<div class="dc-grid" id="dc-list">${cands.map(candidateCard).join("")}</div>`
          : `<div class="empty">${st.running ? "Looking…" : `Press <b>Find suggestions</b>. It takes a few seconds.`}</div>`}
      </section>
      ${batches.length ? `<section class="card flush" style="margin-top:14px"><div class="card-head"><div><div class="eyebrow">Discovery playlists ${helpTip("dc.batches")}</div><h2>${batches.length} made so far</h2></div></div>
        <div class="table-wrap"><table><thead><tr><th>Playlist</th><th class="num">Songs</th><th>Downloaded</th><th>Made</th><th></th></tr></thead><tbody>
        ${batches.map((b) => { const c = b.counts || {}; const total = Object.values(c).reduce((x, y) => x + y, 0);
          return `<tr><td><a href="#/playlists?id=${encodeURIComponent(b.id)}" style="font-weight:700">${esc(b.name)}</a></td><td class="num">${total}</td>
          <td class="num">${(c.done || 0) + (c.owned || 0)} / ${total}</td><td>${fmtAgo(b.added_at)}</td>
          <td><a class="btn" href="#/playlists?id=${encodeURIComponent(b.id)}">${icon("playlist")}Open</a></td></tr>`; }).join("")}</tbody></table></div></section>` : ""}
      ${data.blocked.length ? `<section class="card" style="margin-top:14px"><div class="eyebrow">Never suggest</div><div class="row" style="gap:6px;margin-top:8px">
        ${data.blocked.map((b) => `<button class="chip" data-unblock="${esc(b.artist_key)}">${esc(b.name)} ${icon("x")}</button>`).join("")}</div></section>` : ""}`;
  };
  draw();

  const refresh = async () => { [data, lists] = await Promise.all([api("/api/discovery"), api("/api/playlists")]); draw(); };
  root.addEventListener("submit", async (e) => {
    if (e.target.id !== "dw-form") return;
    e.preventDefault();
    const f = e.target;
    try {
      const r = await api("/api/playlists", { method: "POST", body: { url: f.url.value, rotation: f.mode.value } });
      toast(r.sync === "queued" ? "Added. It is read as soon as the current sync finishes." : "Added. Reading it from Spotify now.");
      document.dispatchEvent(new CustomEvent("syncrequested"));
      await refresh();
    } catch (err) { toast(err.message, "error"); }
  });
  root.addEventListener("change", async (e) => {
    const r = e.target.closest("[data-rotation]");
    if (!r) return;
    try {
      await api(`/api/playlists/${encodeURIComponent(r.dataset.rotation)}/rotation`, { method: "POST", body: { rotation: r.value } });
      toast(r.value === "keep" ? "Each week's songs will be kept as their own playlist" : "Each week replaces the last one; old files are deleted unless starred or in another playlist");
      await refresh();
    } catch (err) { toast(err.message, "error"); }
  });
  let poller = null;
  const watch = () => {
    clearInterval(poller);
    poller = setInterval(async () => {
      await refresh();
      if (!data.status.running) { clearInterval(poller); toast(data.status.last ? `Found ${data.status.last.found} suggestion${data.status.last.found === 1 ? "" : "s"}` : "Done"); }
    }, 1500);
  };
  if (data.status.running) watch();

  root.addEventListener("click", async (e) => {
    const play = e.target.closest("[data-play]");
    if (play) { playToggle(play); return; }
    if (e.target.closest("#dc-gen")) {
      try { const r = await api("/api/discovery/generate", { method: "POST" }); toast(r.message); await refresh(); watch(); } catch (err) { toast(err.message, "error"); }
    } else if (e.target.closest("#dc-batch")) {
      try { const r = await api("/api/discovery/batch", { method: "POST" }); toast(r.message); document.dispatchEvent(new CustomEvent("syncrequested")); await refresh(); } catch (err) { toast(err.message, "error"); }
    } else if (e.target.closest("#dc-on")) {
      try { await api("/api/settings", { method: "PUT", body: { values: { "recommendations.enabled": true } } }); toast("Automatic Discovery playlists are on"); await refresh(); } catch (err) { toast(err.message, "error"); }
    } else if (e.target.closest("#dc-radar")) {
      try {
        const r = await api("/api/discovery/radar", { method: "POST" });
        toast(r.message);
        const wait = async () => { await refresh(); if (data.status.radar?.running) setTimeout(wait, 2000); else toast(data.status.radar?.last ? `Release Radar: ${data.status.radar.last.new} new` : "Release Radar is done"); };
        setTimeout(wait, 1500);
      } catch (err) { toast(err.message, "error"); }
    } else if (e.target.closest("[data-rel]")) {
      const b = e.target.closest("[data-rel]");
      try {
        const r = await api(`/api/discovery/releases/${encodeURIComponent(b.dataset.rel)}/${b.dataset.do}`, { method: "POST" });
        toast(r.message, "", 6000);
        if (b.dataset.do === "fetch") document.dispatchEvent(new CustomEvent("syncrequested"));
        await refresh();
      } catch (err) { toast(err.message, "error"); }
    } else if (e.target.closest("[data-unblock]")) {
      await api(`/api/discovery/blocked/${encodeURIComponent(e.target.closest("[data-unblock]").dataset.unblock)}`, { method: "DELETE" });
      await refresh();
    } else {
      const b = e.target.closest("[data-cand]");
      if (!b) return;
      try {
        const r = await api(`/api/discovery/candidates/${encodeURIComponent(b.dataset.cand)}/${b.dataset.do}`, { method: "POST" });
        toast(r.message);
        if (b.dataset.do === "now" || b.dataset.do === "album") document.dispatchEvent(new CustomEvent("syncrequested"));
        await refresh();
      } catch (err) { toast(err.message, "error"); }
    }
  });
  return () => clearInterval(poller);
}

// Spotify's Discover Weekly (or any playlist that changes completely every week).
function weeklyCard(weekly, lists) {
  const modes = (name, value, id = "") => `<div class="choice2" role="radiogroup" aria-label="Every Monday">
      <label><input type="radio" name="${name}" value="keep"${value === "keep" ? " checked" : ""}${id ? ` data-rotation="${esc(id)}"` : ""}><span><b>Keep each week</b><br><span class="sub">Last week becomes its own playlist, e.g. “Discover Weekly (week of Nov 16, 2026)”.</span></span></label>
      <label><input type="radio" name="${name}" value="replace"${value === "replace" ? " checked" : ""}${id ? ` data-rotation="${esc(id)}"` : ""}><span><b>Replace</b><br><span class="sub">Only this week. Last week's files are deleted unless you starred them in Navidrome or they are in another playlist.</span></span></label>
    </div>`;
  if (!weekly.length) {
    return `<section class="card dw-card" style="margin-top:14px"><div class="eyebrow">${icon("weekly")} Spotify's Discover Weekly ${helpTip("dc.weekly")}</div>
      <p style="margin:6px 0 10px">Mirror your own Discover Weekly. In Spotify open it, then <b>Share → Copy link to playlist</b>, and paste the link here. Spotify changes it every Monday; plsync notices and follows.</p>
      <form id="dw-form" class="stack" style="gap:10px">
        <input type="text" name="url" placeholder="https://open.spotify.com/playlist/37i9dQZEVXcX…" required aria-label="Your Discover Weekly link">
        ${modes("mode", "keep")}
        <div><button class="primary">${icon("plus")}Add my Discover Weekly</button></div>
      </form>
      <p class="faint" style="margin:10px 0 0;font-size:12px">Files go to <code>Discover Weekly/&lt;year&gt;/</code>.</p></section>`;
  }
  return weekly.map((p) => {
    const c = p.counts || {};
    const total = Object.values(c).reduce((a, b) => a + b, 0);
    const copies = lists.filter((x) => x.kind === "weekly" && x.parent_id === p.id)
      .sort((a, b) => (b.week_of || "").localeCompare(a.week_of || ""));
    return `<section class="card dw-card" style="margin-top:14px">
      <div class="spread"><div><div class="eyebrow">${icon("weekly")} Weekly playlist ${helpTip("dc.weekly")}</div>
        <h2 style="margin:2px 0 0"><a href="#/playlists?id=${encodeURIComponent(p.id)}">${esc(p.name || p.id)}</a></h2>
        <div class="sub">${p.week_of ? `This week's list since ${fmtDate(p.week_of)}` : "Not read yet"} · ${(c.done || 0) + (c.owned || 0)} / ${total} playable</div></div>
        <a class="btn" href="#/playlists?id=${encodeURIComponent(p.id)}">${icon("playlist")}Open</a></div>
      <div style="margin-top:10px">${modes(`rot-${p.id}`, p.rotation, p.id)}</div>
      ${copies.length ? `<div class="sub" style="margin-top:10px">Kept weeks: ${copies.slice(0, 8).map((x) => `<a class="pl-chip" href="#/playlists?id=${encodeURIComponent(x.id)}">${esc(x.name.replace(`${p.name} `, "").replace(/^\((.*)\)$/, "$1"))}</a>`).join(" ")}${copies.length > 8 ? ` and ${copies.length - 8} more` : ""}</div>` : ""}
      <p class="faint" style="margin:10px 0 0;font-size:12px">Files go to <code>${esc(p.name || "Discover Weekly")}/&lt;year&gt;/</code>. Remove it on the Playlists page.</p></section>`;
  }).join("");
}

// The "How Discover works" explainer (the user found the page confusing).
function howDiscoverWorks(st) {
  const src = SOURCE_LABEL[st.similar_source] || st.similar_source;
  const steps = [
    ["seeds", "playlist", "Start from what you like",
      `Artists from your playlists with <b>Use for Discover</b> on (${st.playlists_used} of ${st.playlists_total}), and what you play: Navidrome plays and stars, ListenBrainz, Last.fm, if connected. The mix is now ${Math.round((1 - st.blend) * 100)}% playlists, ${Math.round(st.blend * 100)}% listening.`],
    ["similar", "discover", "Find similar artists",
      `For your top ${st.seed_artists} artists, plsync asks ${esc(src)} who sounds alike. Artists that several of yours lead to come first.`],
    ["songs", "search", "Pick their songs",
      `Their best-known songs, at most ${st.max_per_artist} per artist. Songs you already have, songs you said no to and blocked artists are left out.`],
    ["playlist", "download", "Make a playlist",
      `${st.enabled ? `Every ${st.schedule_days} days` : "When you press <b>Make a playlist now</b>"}, your picks and the best suggestions (${st.batch_size} songs) become a Discovery playlist, downloaded like any other.`],
  ];
  return `<details class="card how" style="margin-top:14px" id="how-discover">
    <summary><span class="eyebrow">Help</span><h2>How Discover works</h2></summary>
    <ol class="how-steps">${steps.map(([art, ic, title, text], i) => {
      const has = sprites().discover?.includes(art);
      const pic = has ? `<span class="art-ink" style="--m:url('/static/sprites/discover/${art}-ink.png')"></span>
        <span class="art-accent" style="--m:url('/static/sprites/discover/${art}-accent.png')"></span>` : icon(ic);
      return `<li>
      <div class="how-art${has ? " has-art" : ""}" data-art="${art}" aria-hidden="true">${pic}</div>
      <div><b><span class="how-num">${i + 1}</span>${title}</b><p>${text}</p></div></li>`; }).join("")}</ol>
    <div class="how-use"><div class="eyebrow">How to use it</div><ul>
      <li><b>Find suggestions</b> builds a fresh list; it takes a few seconds and downloads nothing.</li>
      <li><b>Pick</b> songs you like: they go into the next Discovery playlist. <b>Get now</b> downloads one song right away.</li>
      <li><b>Not for me</b> hides a song; <b>No more …</b> never suggests that artist again.</li>
      <li>Choose which playlists count with the ${icon("discover")} switch on the <a href="#/playlists">Playlists</a> page. New playlists start switched off.</li>
      <li>Discover Weekly is different: it is Spotify's own list for you, copied as it is every week.</li>
    </ul></div></details>`;
}

// Release Radar (Phase 7): new albums and singles by the artists you play.
const RELEASE_TYPE = { album: "Album", ep: "EP", single: "Single", compile: "Compilation" };
function releasesCard(rel, st) {
  const radar = st.radar || {};
  const last = radar.last;
  const lastLine = last ? `Last checked ${fmtAgo(last.at)}: ${last.artists} artist${last.artists === 1 ? "" : "s"}.` : "Not checked yet.";
  return `<section class="card flush" style="margin-top:14px"><div class="card-head"><div>
      <div class="eyebrow">New releases ${helpTip("dc.releases")}</div>
      <h2>${rel.length ? `${rel.length} new from artists you play` : "Nothing new right now"}</h2>
      <div class="sub">${st.release_radar ? "Checked every Friday." : "Release Radar is off (Settings → Discover)."} ${esc(lastLine)}</div></div>
      <button id="dc-radar"${radar.running ? " disabled" : ""}>${icon("search")}${radar.running ? esc(radar.step || "Checking…") : "Check now"}</button></div>
    ${rel.length ? `<div class="dc-grid">${rel.map(releaseCard).join("")}</div>` : ""}
  </section>`;
}

function releaseCard(r) {
  const id = encodeURIComponent(r.id);
  const btn = (act, ic, label, cls = "") => `<button class="${cls}" data-rel="${esc(r.id)}" data-do="${act}">${icon(ic)}${esc(label)}</button>`;
  return `<div class="dc-card">
    ${r.cover_url ? cover(`/api/discovery/releases/${id}/cover`, 160, "dc-cover") : '<span class="cover dc-cover" aria-hidden="true"></span>'}
    <div class="dc-body">
      <div style="font-weight:700" title="${esc(r.title)}">${esc(r.title)}</div>
      <div class="sub">${esc(r.artist)} · ${esc(RELEASE_TYPE[r.record_type] || "Release")}${r.release_date ? ` · ${esc(r.release_date)}` : ""}</div>
      <div class="sub faint dc-why">${esc(r.reason || "")}</div>
      <div class="row dc-actions">${btn("fetch", "download", "Get the album", "primary")}${btn("dismiss", "x", "Not for me")}</div>
    </div></div>`;
}

function candidateCard(c) {
  const id = encodeURIComponent(c.id);
  const btn = (act, ic, label, cls = "") => `<button class="${cls}" data-cand="${esc(c.id)}" data-do="${act}">${icon(ic)}${esc(label)}</button>`;
  const picked = c.state === "picked";
  return `<div class="dc-card${picked ? " picked" : ""}">
    ${c.cover_url ? cover(`/api/discovery/candidates/${id}/cover`, 160, "dc-cover") : '<span class="cover dc-cover" aria-hidden="true"></span>'}
    <div class="dc-body">
      <div style="font-weight:700" title="${esc(c.title)}">${esc(c.title)}</div>
      <div class="sub">${esc(c.artist)}${c.album ? ` · ${esc(c.album)}` : ""}${c.duration_ms ? ` · ${fmtDur(c.duration_ms)}` : ""}</div>
      <div class="sub faint dc-why">${esc(c.reason || "")}</div>
      <div class="row dc-actions">
        ${c.preview_ref ? `<button class="play icon-only" data-play="cand:${esc(c.id)}" data-src="/api/discovery/candidates/${id}/preview" data-label="" aria-pressed="false" aria-label="Play a 30 s preview" data-tooltip="30 s preview">${icon("play")}<span class="pl-label"></span></button>` : ""}
        ${picked ? btn("unpick", "check", "Picked", "primary") : btn("pick", "plus", "Pick")}
        ${btn("now", "download", "Get now")}
        <details class="more"><summary class="btn" aria-label="More options">More</summary><div class="menu">
          ${c.album || c.id.startsWith("dz:") ? btn("album", "playlist", "Get the full album") : ""}${btn("dismiss", "x", "Not for me")}${btn("block", "skip", `No more ${c.artist}`)}</div></details>
      </div>
    </div></div>`;
}

function fmtWhenDay(iso) {
  const d = new Date(iso);
  const days = Math.round((d.getTime() - Date.now()) / 86400000);
  if (days <= 0) return "on the next sync";
  if (days === 1) return "tomorrow";
  return `in ${days} days (${fmtDate(d)})`;
}

// ===========================================================================
// LOGS
// ===========================================================================
export async function logs(root, params) {
  const playlistsList = await api("/api/playlists");
  const pid = params.get("playlist") || "";
  const runs = pid ? await api(`/api/playlists/${pid}/runs`) : await api("/api/runs");
  const runId = Number(params.get("run")) || runs[0]?.id;
  const pl = playlistsList.find((p) => p.id === pid);
  root.innerHTML = `
    ${header("Logs", pl ? `Logs · ${pl.name || pl.id}` : "Run logs", "Every run records what happened to each track, and why.",
      `<select id="log-pl" aria-label="Playlist"><option value="">All playlists</option>${playlistsList.map((p) =>
        `<option value="${esc(p.id)}"${p.id === pid ? " selected" : ""}>${esc(p.name || p.id)}</option>`).join("")}</select>
      ${exportMenu(runId, pid, pl)}`)}
    <div class="grid-2" style="grid-template-columns:minmax(0,320px) minmax(0,1fr);align-items:start" id="logs-grid">
      <div class="card flush"><div class="card-head"><div class="eyebrow">Runs ${helpTip("logs.runs")}</div><span class="faint num">${runs.length}</span></div>
        <div style="max-height:62vh;overflow:auto">${runs.length ? runs.map((r) => runItem(r, r.id === runId, pid)).join("") :
          '<div class="empty">No runs yet.</div>'}</div></div>
      <div id="events"></div>
    </div>`;
  if (matchMedia("(max-width: 899px)").matches) $("#logs-grid", root).style.gridTemplateColumns = "1fr";
  $("#log-pl", root).addEventListener("change", (e) => { location.hash = e.target.value ? `#/logs?playlist=${e.target.value}` : "#/logs"; });
  if (runId) await renderEvents($("#events", root), runId, pid);
}

const EXPORT_FORMATS = [["txt", "Text"], ["md", "Markdown"], ["csv", "CSV"], ["json", "JSON"]];

// Download menu: the selected run, the playlist's history, the raw worker log.
function exportMenu(runId, pid, pl) {
  const links = (base) => `<div class="fmt-row">${EXPORT_FORMATS.map(([f, label]) =>
    `<a class="chip" href="${base}${base.includes("?") ? "&" : "?"}format=${f}" download>${label}</a>`).join("")}</div>`;
  const group = (title, help, base) => `<div class="export-group"><div style="font-weight:700">${title}</div>
    <div class="sub">${help}</div>${links(base)}</div>`;
  return `${helpTip("logs.download")}<details class="more export-menu"><summary class="btn">${icon("export")}Download</summary><div class="menu">
    ${runId ? group(`Run #${runId}`, pid ? "This run, songs of this playlist only." : "Every song this run handled.",
      `/api/runs/${runId}/export${pid ? `?playlist_id=${encodeURIComponent(pid)}` : ""}`) : ""}
    ${pl ? group("Playlist history", `The last 100 runs of ${esc(pl.name || pl.id)}.`,
      `/api/playlists/${encodeURIComponent(pid)}/runs/export`) : ""}
    ${group("Worker log", "The raw log of the worker (last 5000 lines): errors, retries, slskd messages.",
      "/api/logs/worker?lines=5000")}
  </div></details>`;
}

function runItem(r, active, pid) {
  const o = r.outcomes || {};
  const total = Object.values(o).reduce((a, b) => a + b, 0);
  const parts = [{ label: "Downloaded", value: o.downloaded || 0 }, { label: "Owned", value: o.owned || 0 },
    { label: "Problems", value: (o.not_found || 0) + (o.mismatch || 0) + (o.failed || 0) + (o.held || 0) },
    { label: "Other", value: (o.deferred || 0) + (o.unchanged || 0) + (o.removed || 0) + (o.skipped || 0) + (o.upgraded || 0) + (o.fallback || 0) + (o.uploaded || 0) }];
  const href = `#/logs?${pid ? `playlist=${pid}&` : ""}run=${r.id}`;
  return `<a href="${href}" style="display:block;padding:10px 16px;border-bottom:1px solid var(--border);text-decoration:none;${active ? "background:var(--secondary)" : ""}">
    <div class="spread"><span style="font-weight:700" class="num">#${r.id} · ${esc(r.trigger)}</span><span class="faint num" style="font-size:11.5px">${fmtAgo(r.started_at)}</span></div>
    <div class="sub num" style="margin:2px 0 6px">${fmtTime(r.started_at)} · ${esc(r.status)}${o.downloaded ? ` · ${o.downloaded} new` : ""}</div>
    ${segBar(parts, total, "thin")}</a>`;
}

async function renderEvents(el, runId, pid) {
  const data = await api(`/api/runs/${runId}/events${pid ? `?playlist_id=${pid}` : ""}`);
  let filter = "";
  const counts = data.run.outcomes || {};
  const draw = () => {
    const rows = filter ? data.events.filter((e) => e.outcome === filter) : data.events;
    el.innerHTML = `<div class="card flush"><div class="card-head"><div><div class="eyebrow">Run #${data.run.id}</div>
      <h2 class="num">${fmtTime(data.run.started_at)} → ${data.run.finished_at ? fmtTime(data.run.finished_at) : "running"}</h2></div></div>
      <div class="row" style="padding:10px 16px;border-bottom:1px solid var(--border)">
        <button class="chip" data-f="" aria-pressed="${!filter}">All ${data.events.length}</button>
        ${OUTCOMES.filter((o) => counts[o]).map((o) => `<button class="chip" data-f="${o}" aria-pressed="${filter === o}">${esc(statusLabel(o))} ${counts[o]}</button>`).join("")}
      </div>
      ${rows.length ? `<div class="table-wrap"><table><thead><tr><th class="num">#</th><th>Track</th><th>Outcome</th><th>Reason</th></tr></thead><tbody>
        ${rows.map((e) => `<tr><td class="num faint">${e.position != null ? e.position + 1 : "–"}</td>
          <td><div style="font-weight:700">${esc(e.title)}</div><div class="sub">${esc(e.artist)}</div></td>
          <td>${statusTag(e.outcome)} ${e.outcome === "downloaded" && isHires(e.reason) ? badge("gem", "Hi-res") : ""}</td>
          <td class="sub" style="max-width:420px">${esc(e.reason)}</td></tr>`).join("")}</tbody></table></div>` : '<div class="empty">No events for this filter.</div>'}</div>`;
    $$("[data-f]", el).forEach((b) => b.addEventListener("click", () => { filter = b.dataset.f; draw(); }));
  };
  draw();
}

// ===========================================================================
// SETTINGS
// ===========================================================================
export async function settings(root, params) {
  const [schema, creds, profs, lists, bk, nt, peers, sharing, tokens] = await Promise.all([api("/api/settings"), api("/api/credentials").catch(() => null),
    api("/api/profiles").catch(() => null), api("/api/playlists").catch(() => []),
    api("/api/backups").catch(() => null), api("/api/notify").catch(() => null), api("/api/peers").catch(() => null),
    api("/api/sharing").catch(() => null), api("/api/apps/tokens").catch(() => null)]);
  const changes = {};
  root.innerHTML = `
    ${header("Settings", "Settings", "Changes apply from the next sync. Paths, ports and URLs stay in .env.",
      `<input type="search" id="set-q" placeholder="Find a setting…" aria-label="Find a setting" style="width:220px">`)}
    <nav class="row jump" aria-label="Setting groups">${profs ? '<a class="chip" href="#g-profiles" data-jump="g-profiles">Profiles &amp; backup</a>' : ""}<a class="chip" href="#/plugins">Plugins ↗</a><a class="chip" href="#/health">Library health ↗</a>${schema.groups.map((g) => `<a class="chip" href="#g-${g.id}" data-jump="g-${g.id}">${esc(g.title)}</a>`).join("")}
      <a class="chip" href="#g-apps" data-jump="g-apps">Apps</a>
      <a class="chip" href="#g-backups" data-jump="g-backups">Backups</a>
      <a class="chip" href="#g-creds" data-jump="g-creds">Credentials</a></nav>
    <div class="stack">
      ${profs ? profilesCard(profs) : ""}
      ${schema.groups.map((g) => groupCard(g, lists, nt, peers, sharing)).join("")}
      ${tokens ? appsCard(tokens) : ""}
      ${bk ? backupsCard(bk) : ""}
      ${credsCard(creds)}
    </div>
    <div class="savebar card chrome glass" id="savebar" hidden>
      <span id="save-n"></span>
      <button id="discard-settings">${icon("x")}Discard</button>
      <button class="primary" id="save-settings">${icon("check")}Save changes</button>
    </div>`;

  const saveBtn = $("#save-settings", root);
  const mark = (key, value) => {
    changes[key] = value;
    root.querySelector(`[data-key="${CSS.escape(key)}"]`)?.classList.add("changed");
    const n = Object.keys(changes).length;
    $("#savebar", root).hidden = !n;
    $("#save-n", root).textContent = `${n} unsaved change${n === 1 ? "" : "s"}`;
  };
  $("#discard-settings", root).addEventListener("click", () => settings(root));
  $$("[data-jump]", root).forEach((a) => a.addEventListener("click", (e) => {
    e.preventDefault();
    document.getElementById(a.dataset.jump)?.closest("section")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }));
  $("#set-q", root).addEventListener("input", (e) => {
    const q = e.target.value.trim().toLowerCase();
    $$(".setting", root).forEach((row) => { row.hidden = q && !row.textContent.toLowerCase().includes(q); });
    $$("section.card", root).forEach((sec) => {
      const rowsIn = $$(".setting", sec);
      if (rowsIn.length) sec.hidden = rowsIn.every((r) => r.hidden);
    });
  });
  $("#mb-refresh", root)?.addEventListener("click", async () => {
    if (!confirm("Look up album, track number, year and cover again for every song on the next syncs? Downloaded files are retagged (and moved if the album changes); your own files are never touched.")) return;
    try { const r = await api("/api/metadata/refresh", { method: "POST" }); toast(r.message); } catch (err) { toast(err.message, "error"); }
  });
  $$("[data-input]", root).forEach((inp) => {
    inp.addEventListener("change", () => {
      const key = inp.dataset.input, type = inp.dataset.type;
      if (type === "bool") mark(key, inp.checked);
      else if (type === "int" || type === "float") mark(key, inp.value === "" ? null : Number(inp.value));
      else if (type === "multi") mark(key, $$(`[data-input="${CSS.escape(key)}"]`, root).filter((c) => c.checked).map((c) => c.value));
      else mark(key, inp.value);
    });
  });
  $$("[data-reset]", root).forEach((b) => b.addEventListener("click", () => mark(b.dataset.reset, null)));
  // ordered lists (format order): move an item up/down, then mark the new order
  $$("ol.order", root).forEach((ol) => ol.addEventListener("click", (e) => {
    const b = e.target.closest("[data-move]");
    if (!b) return;
    const li = b.closest("li");
    const sib = b.dataset.move === "-1" ? li.previousElementSibling : li.nextElementSibling;
    if (!sib) return;
    if (b.dataset.move === "-1") ol.insertBefore(li, sib); else ol.insertBefore(sib, li);
    $$("li", ol).forEach((x, i) => {
      x.querySelector(".num").textContent = i + 1;
      x.querySelector('[data-move="-1"]').disabled = i === 0;
      x.querySelector('[data-move="1"]').disabled = i === ol.children.length - 1;
    });
    mark(ol.dataset.input, $$("li", ol).map((x) => x.dataset.v));
  }));
  saveBtn.addEventListener("click", async () => {
    try {
      await api("/api/settings", { method: "PUT", body: { values: changes } });
      toast("Settings saved. They apply from the next sync.");
      settings(root);
    } catch (err) { toast(err.message, "error", 8000); }
  });
  wireCreds(root);
  wireProfiles(root, () => Object.keys(changes).length);
  $$("[data-notify]", root).forEach((form) => form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const body = Object.fromEntries([...new FormData(form)].filter(([, v]) => String(v).trim()));
    try {
      await api(`/api/notify/${form.dataset.notify}`, { method: "PUT", body });
      toast("Saved. Send a test message to check it.");
      settings(root, params);
    } catch (err) { toast(err.message, "error", 7000); }
  }));
  $$("[data-notify-del]", root).forEach((b) => b.addEventListener("click", async () => {
    if (!confirm("Remove this notification channel?")) return;
    await api(`/api/notify/${b.dataset.notifyDel}`, { method: "DELETE" });
    settings(root, params);
  }));
  $("#notify-test", root)?.addEventListener("click", async () => {
    try {
      const r = await api("/api/notify/test", { method: "POST" });
      const bits = Object.entries(r.results).map(([ch, x]) => `${ch}: ${x.ok ? "sent" : x.detail}`);
      toast(bits.join(" · "), Object.values(r.results).every((x) => x.ok) ? "" : "error", 7000);
    } catch (err) { toast(err.message, "error"); }
  });
  $("#peers-reset", root)?.addEventListener("click", async () => {
    if (!confirm("Forget every peer's failures? They are all tried again as if new.")) return;
    try { const r = await api("/api/peers", { method: "DELETE" }); toast(`Forgot ${r.reset} peer${r.reset === 1 ? "" : "s"}`); settings(root, params); }
    catch (err) { toast(err.message, "error"); }
  });
  $("#bk-now", root)?.addEventListener("click", async () => {
    try { const r = await api("/api/backups", { method: "POST" }); toast(`Backed up: ${r.name}`); settings(root, params); }
    catch (err) { toast(err.message, "error"); }
  });
  $("#bk-key", root)?.addEventListener("click", async () => {
    await api("/api/backups/key-confirmed", { method: "POST" });
    toast("Thanks. The reminder is gone.");
    settings(root, params);
  });
  $$("[data-dc-use]", root).forEach((box) => box.addEventListener("change", async () => {
    try {
      await api(`/api/playlists/${encodeURIComponent(box.dataset.dcUse)}/discover`, { method: "POST", body: { use: box.checked } });
      toast(box.checked ? "Discover will use this playlist" : "Discover won't use this playlist");
    } catch (err) { box.checked = !box.checked; toast(err.message, "error"); }
  }));
  $$("[data-share-pl]", root).forEach((box) => box.addEventListener("change", async () => {
    try {
      const r = await api(`/api/playlists/${encodeURIComponent(box.dataset.sharePl)}/share`, { method: "POST", body: { share: box.checked } });
      toast(r.message, "", 6000);
    } catch (err) { box.checked = !box.checked; toast(err.message, "error"); }
  }));
  $("#share-refresh", root)?.addEventListener("click", async () => {
    try {
      const r = await api("/api/sharing/refresh", { method: "POST" });
      toast(r.enabled ? `Share folder: ${r.shared} shared, ${r.hidden} hidden${r.errors?.length ? `; ${r.errors[0]}` : ""}`
        : "The share folder is off (switch it on above and save first)", r.errors?.length ? "error" : "", 8000);
    } catch (err) { toast(err.message, "error"); }
  });
  $("#app-new", root)?.addEventListener("click", async () => {
    const name = prompt("Name this app (e.g. “Phone” or “Living-room PC”):", "Phone");
    if (name === null) return;
    try {
      const r = await api("/api/apps/tokens", { method: "POST", body: { name } });
      openDialog({ eyebrow: "App token", title: `For ${r.name}`, submit: "Done",
        body: `<p class="sub" style="margin-top:0">Paste this into the app with plsync's address. ${esc(r.message)}</p>
          <input readonly value="${esc(r.token)}" class="token-out" style="width:100%;font-family:var(--font-mono, monospace)">`,
        onSubmit: async () => settings(root, params) });
      document.querySelector(".token-out")?.select();
    } catch (err) { toast(err.message, "error"); }
  });
  $$("[data-app-revoke]", root).forEach((b) => b.addEventListener("click", async () => {
    if (!confirm("Revoke this app token? The app stops working until you give it a new one.")) return;
    try {
      await api(`/api/apps/tokens/${encodeURIComponent(b.dataset.appRevoke)}`, { method: "DELETE" });
      toast("Revoked");
      settings(root, params);
    } catch (err) { toast(err.message, "error"); }
  }));
  const jump = params?.get?.("jump");
  if (jump) document.getElementById(jump)?.closest("section")?.scrollIntoView({ block: "start" });
}

// ---- vision 9: what is shared on Soulseek, and the apps' tokens ---------------------------
function sharingExtra(sh) {
  const st = sh.status;
  const slskd = sh.slskd?.files != null ? `slskd shares ${fmtNum(sh.slskd.files)} files right now.` : "slskd's shares can't be read right now.";
  const state = !sh.enabled ? `<span class="tag">Off</span> slskd shares whatever its <code>SHARED_PATH</code> points at. ${slskd}`
    : st ? `<span class="tag ${st.errors?.length ? "warn" : "ok"}">On</span> ${fmtNum(st.shared)} files shared, ${fmtNum(st.hidden)} hidden. ${slskd}${st.errors?.length ? `<br><span class="warn-text">${esc(st.errors[0])}</span>` : ""}`
    : `<span class="tag ok">On</span> Refreshed after every sync. ${slskd}`;
  const rows = sh.playlists.map((p) => `<div class="switch-row"><label class="switch"><input type="checkbox" data-share-pl="${esc(p.id)}"${p.share ? " checked" : ""} aria-label="Share ${esc(p.name)} on Soulseek"><span></span></label>
      <span>${esc(p.name)} <span class="faint">· ${p.songs} songs${p.discover && !sh.share_discover ? " · hidden by “Share Discover playlists”" : ""}</span></span></div>`).join("");
  return `<div class="setting"><div><div style="font-weight:700">Share folder</div>
      <div class="help">${state}<br>Folder: <code>${esc(sh.folder)}</code>. In slskd's compose file, set <code>SHARED_PATH</code> to this folder on the host (it sits inside your music folder; hard links need the same disk and mount).</div></div>
      <div class="ctl"><button id="share-refresh">${icon("sync")}Refresh now</button></div></div>
    <div class="setting"><div><div style="font-weight:700">Playlists on Soulseek</div>
      <div class="help">Switch a playlist off to keep its songs off Soulseek. A song in any hidden playlist is hidden, even if another playlist shares it. Saved right away.</div></div>
      <div class="ctl dc-list">${rows || '<span class="faint">No playlists yet.</span>'}</div></div>`;
}

function appsCard(tokens) {
  const rows = tokens.map((t) => `<tr><td>${esc(t.name)}</td><td class="faint">${fmtDate(t.created_at)}</td>
      <td class="faint">${t.last_used_at ? fmtAgo(t.last_used_at) : "never"}</td>
      <td><button class="ghost" data-app-revoke="${esc(t.id)}">${icon("trash")}Revoke</button></td></tr>`).join("");
  return `<section class="card flush" aria-labelledby="g-apps"><div class="card-head"><div>
      <div class="eyebrow">Apps ${helpTip("set.apps")}</div><h2 id="g-apps">The phone and desktop players talk to plsync with their own token.</h2></div>
      <button class="primary" id="app-new">${icon("plus")}New app token</button></div>
    ${tokens.length ? `<table class="tbl"><thead><tr><th>App</th><th>Made</th><th>Last used</th><th></th></tr></thead><tbody>${rows}</tbody></table>`
      : '<div class="setting"><div class="help">No app tokens yet. Make one for each device; you can revoke it any time.</div></div>'}
  </section>`;
}

// ---- profiles (named presets) and the settings file --------------------------------
const fmtVal = (v) => (Array.isArray(v) ? v.join(", ") : v === true ? "on" : v === false ? "off" : v == null ? "default" : String(v));

function profilesCard(view) {
  const item = (p) => {
    const state = p.active ? (p.matches ? '<span class="tag on">active</span>' : '<span class="tag">active · changed since</span>')
      : (p.matches && !p.backup ? '<span class="tag">same as now</span>' : "");
    const about = p.backup ? "Your settings just before the last profile switch or file load. Apply it to undo."
      : p.builtin ? p.about : `${p.count} changed setting${p.count === 1 ? "" : "s"} · saved ${fmtAgo(p.updated_at)}`;
    const how = p.partial ? `Changes only these ${p.count} settings; everything else stays as it is.`
      : p.count ? "Restores exactly these; any other setting goes back to its default." : "Every setting goes back to its default.";
    return `<div class="prof${p.active ? " active" : ""}">
      <div class="prof-main"><div><b>${esc(p.name)}</b></div>
        <div class="prof-tags">${p.builtin ? '<span class="tag">built-in</span>' : ""}${p.backup ? '<span class="tag">undo</span>' : ""}${state}</div>
        <div class="sub">${esc(about)}</div>
        ${p.count ? `<details class="tech"><summary>What it sets</summary><code>${Object.entries(p.values).filter(([k]) => p.labels[k])
          .map(([k, v]) => `${esc(p.labels[k])}: ${esc(p.shown?.[k] ?? fmtVal(v))}`).join("\n")}</code><div class="sub">${how}</div></details>` : `<div class="sub faint">${how}</div>`}
        ${p.skipped?.length ? `<div class="sub faint">${p.skipped.length} old setting${p.skipped.length === 1 ? " in it is" : "s in it are"} ignored.</div>` : ""}</div>
      <div class="row prof-btns"><button data-prof-apply="${esc(p.id)}"${p.active && p.matches ? " disabled" : ""}>${icon("check")}Apply</button>
        ${p.builtin || p.backup ? "" : `<button data-prof-del="${esc(p.name)}" aria-label="Delete profile ${esc(p.name)}" data-tooltip="Delete">${icon("trash")}</button>`}</div>
    </div>`;
  };
  return `<section class="card flush" aria-labelledby="g-profiles"><div class="card-head"><div><div class="eyebrow">Profiles &amp; backup ${helpTip("set.profiles")}</div>
      <h2 id="g-profiles">Saved sets of settings: switch with one click, or move them to another install.</h2></div></div>
    <div class="profiles">${view.profiles.map(item).join("")}</div>
    <form class="row prof-save" id="prof-save">
      <input type="text" name="pname" maxlength="60" required placeholder="Name, e.g. Road trip" aria-label="Profile name">
      <button class="primary">${icon("plus")}Save current settings</button>
      <span class="sub faint">${view.changed} setting${view.changed === 1 ? " differs" : "s differ"} from the defaults now.</span>
    </form>
    <div class="row prof-file">
      <a class="btn" id="exp-link" href="/api/settings/export?playlists=true" download>${icon("export")}Export settings</a>
      <label class="row" style="gap:6px;font-size:12.5px"><input type="checkbox" id="exp-pl" checked> with my playlists</label>
      <label class="btn" for="imp-file" tabindex="0" id="imp-label">${icon("folder")}Load settings file…</label>
      <input type="file" id="imp-file" accept="application/json,.json" hidden>
      <span class="sub faint">Logins are never in the file.</span>
    </div>
    <div id="imp-preview"></div>
  </section>`;
}

function importPreview(plan) {
  const s = plan.settings, n = plan.playlists_new, u = plan.playlists_update;
  const when = plan.exported_at ? ` on ${fmtTime(plan.exported_at)}` : "";
  return `<div class="imp">
    <div><b>Settings file</b> <span class="sub">from plsync ${esc(plan.app_version || "?")}${esc(when)}</span></div>
    ${s.length ? `<div class="sub" style="margin-top:6px">${s.length} setting${s.length === 1 ? "" : "s"} will change:</div>
      <ul class="imp-list">${s.map((c) => `<li><b>${esc(c.label)}</b>: ${esc(c.from_text ?? fmtVal(c.from))} → ${esc(c.to_text ?? fmtVal(c.to))}</li>`).join("")}</ul>`
      : '<div class="sub" style="margin-top:6px">Every setting in the file is the same as yours.</div>'}
    ${plan.has_playlists ? `<div class="sub">${n.length ? `${n.length} new playlist${n.length === 1 ? "" : "s"}: ${n.map((x) => esc(x.name)).join(", ")}. ` : "No new playlists. "}${u.length ? `${u.length} playlist${u.length === 1 ? "'s" : "s'"} switches (pause, weekly, Discover) will be updated.` : ""}</div>` : ""}
    ${plan.skipped.length ? `<div class="sub faint">Ignored (not in this version): ${plan.skipped.map(esc).join(", ")}</div>` : ""}
    ${plan.invalid.length ? `<div class="note" style="margin-top:6px">${icon("mismatch")} Not loaded: ${plan.invalid.map(esc).join("; ")}</div>` : ""}
    <div class="row" style="margin-top:10px">
      <label class="row" style="gap:6px"><input type="checkbox" id="imp-s" ${s.length ? "checked" : "disabled"}> Settings</label>
      ${plan.has_playlists ? `<label class="row" style="gap:6px"><input type="checkbox" id="imp-p" ${n.length || u.length ? "checked" : "disabled"}> Playlists</label>` : ""}
      <button class="primary" id="imp-go"${s.length || n.length || u.length ? "" : " disabled"}>${icon("check")}Load</button>
      <button id="imp-cancel">${icon("x")}Cancel</button>
    </div></div>`;
}

function wireProfiles(root, unsaved) {
  const card = $("#g-profiles", root)?.closest("section");
  if (!card) return;
  const discardOk = () => !unsaved() || confirm("You have unsaved changes on this page. Continue and lose them?");
  card.addEventListener("click", async (e) => {
    const apply = e.target.closest("[data-prof-apply]");
    const del = e.target.closest("[data-prof-del]");
    if (apply) {
      if (!discardOk()) return;
      try {
        const r = await api("/api/profiles/apply", { method: "POST", body: { id: apply.dataset.profApply } });
        toast(`“${r.name}” applied. Your previous settings are saved as “${r.backup}”.`);
        settings(root);
      } catch (err) { toast(err.message, "error"); }
    } else if (del) {
      if (!confirm(`Delete the profile “${del.dataset.profDel}”? Your current settings don't change.`)) return;
      await api(`/api/profiles/${encodeURIComponent(del.dataset.profDel)}`, { method: "DELETE" });
      toast("Profile deleted");
      settings(root);
    } else if (e.target.closest("#imp-cancel")) {
      $("#imp-preview", card).innerHTML = "";
      $("#imp-file", card).value = "";
    }
  });
  $("#prof-save", card).addEventListener("submit", async (e) => {
    e.preventDefault();
    if (unsaved() && !confirm("Unsaved changes on this page are not part of the profile. Save the profile anyway?")) return;
    const name = e.target.elements.pname.value;
    const save = (overwrite) => api("/api/profiles", { method: "POST", body: { name, overwrite } });
    try {
      await save(false);
    } catch (err) {
      if (err.status !== 409 || !confirm(`${err.message}. Replace it with the current settings?`)) { if (err.status !== 409) toast(err.message, "error"); return; }
      await save(true);
    }
    toast(`Saved as “${name.trim()}”`);
    settings(root);
  });
  $("#exp-pl", card).addEventListener("change", (e) => {
    $("#exp-link", card).href = `/api/settings/export?playlists=${e.target.checked}`;
  });
  $("#imp-label", card).addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("#imp-file", card).click(); } });
  let doc = null;
  $("#imp-file", card).addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    try {
      if (file.size > 2_000_000) throw new Error("That file is too big to be a plsync settings file");
      doc = JSON.parse(await file.text());
    } catch (err) { toast(err instanceof SyntaxError ? "That file isn't valid JSON" : err.message, "error"); return; }
    try {
      const { preview } = await api("/api/settings/import", { method: "POST", body: { document: doc } });
      $("#imp-preview", card).innerHTML = importPreview(preview);
      $("#imp-preview", card).scrollIntoView({ behavior: "smooth", block: "nearest" });
    } catch (err) { toast(err.message, "error"); }
  });
  card.addEventListener("click", async (e) => {
    if (!e.target.closest("#imp-go") || !doc) return;
    if (!discardOk()) return;
    const body = { document: doc, apply: true, settings: !!$("#imp-s", card)?.checked, playlists: !!$("#imp-p", card)?.checked };
    try {
      const { loaded: r } = await api("/api/settings/import", { method: "POST", body });
      const bits = [];
      if (r.settings_changed) bits.push(`${r.settings_changed} setting(s) changed (previous ones saved as “${r.backup}”)`);
      if (r.playlists_added) bits.push(`${r.playlists_added} playlist(s) added; they're read on the next sync`);
      if (r.playlists_updated) bits.push(`${r.playlists_updated} playlist(s) updated`);
      toast(bits.length ? `Loaded: ${bits.join("; ")}.` : "Nothing needed changing.", "", 8000);
      settings(root);
    } catch (err) { toast(err.message, "error"); }
  });
}

function groupCard(g, lists = [], nt = null, peers = null, sharing = null) {
  const spotify = lists.filter((p) => p.kind === "spotify" || p.kind === "deezer");
  if (g.id === "notifications") return groupCardBase(g, nt ? notifyChannels(nt) : "");
  if (g.id === "sharing") return groupCardBase(g, sharing ? sharingExtra(sharing) : "");
  if (g.id === "soulseek") return groupCardBase(g, peers ? peersTable(peers) : "");
  const extra = g.id === "sources" ? `<div class="setting"><div><div style="font-weight:700">Look up all songs again</div>
      <div class="help">After changing the source above. Runs over the next syncs (MusicBrainz is slow on purpose).</div></div>
      <div class="ctl"><button id="mb-refresh">${icon("sync")}Look up again</button></div></div>`
    : g.id === "recommendations" ? `<div class="setting"><div><div style="font-weight:700">Playlists Discover learns from</div>
      <div class="help">Discover starts from the artists in the playlists switched on here (also on the Playlists page, ⋮ → Use for Discover). New playlists start switched off. Saved right away.</div></div>
      <div class="ctl dc-list">${spotify.length ? spotify.map((p) => `<div class="switch-row"><label class="switch"><input type="checkbox" data-dc-use="${esc(p.id)}"${p.discover_use ? " checked" : ""} aria-label="Use ${esc(p.name || p.id)} for Discover"><span></span></label>
        <span>${esc(p.name || p.id)}</span></div>`).join("") : '<span class="faint">No Spotify or Deezer playlists yet.</span>'}</div></div>` : "";
  return groupCardBase(g, extra);
}

function groupCardBase(g, extra) {
  return `<section class="card flush" aria-labelledby="g-${g.id}"><div class="card-head"><div>
      <div class="eyebrow">${esc(g.title)} ${helpTip(`set.group.${g.id}`)}</div><h2 id="g-${g.id}">${esc(g.blurb)}</h2></div>
      ${g.items.every((i) => i.planned) ? `<span class="badge-planned">${esc(g.items[0].planned)}</span>` : ""}</div>
    ${g.items.map(settingRow).join("")}${extra}</section>`;
}

// ---- notification channels (write-only, stored encrypted) -----------------------------
const NOTIFY = {
  ntfy: { title: "ntfy", blurb: "Free push notifications (ntfy.sh or your own server). Pick a hard-to-guess topic name.",
    fields: [["url", "Topic address", "https://ntfy.sh/my-plsync-1f7c"], ["token", "Access token (optional)", "tk_…"]] },
  discord: { title: "Discord", blurb: "Server settings → Integrations → Webhooks → New webhook → Copy URL.",
    fields: [["url", "Webhook address", "https://discord.com/api/webhooks/…"]] },
  telegram: { title: "Telegram", blurb: "Create a bot with @BotFather; send it a message; your chat id comes from @userinfobot.",
    fields: [["token", "Bot token", "123456789:ABC…"], ["chat", "Chat id", "123456789"]] },
};
function notifyChannels(nt) {
  const any = Object.values(nt.channels).some((c) => c.set);
  return `<div class="notify-ch">${Object.entries(NOTIFY).map(([id, c]) => {
    const st = nt.channels[id];
    return `<form class="cred" data-notify="${id}">
      <div class="spread"><div><div style="font-weight:700">${esc(c.title)} ${st.set ? icon("key", "set") : ""}</div>
        <div class="help muted" style="font-size:12px">${esc(c.blurb)}</div></div>
        <span class="faint" style="font-size:11.5px">${st.set ? "set" : "not set"}</span></div>
      <div class="fields">${c.fields.map(([f, label, ph]) => `<input type="${f === "token" ? "password" : "text"}" name="${f}"
          placeholder="${st.fields[f] ? `${label} (stored, hidden)` : `${label}: ${ph}`}" aria-label="${esc(c.title)} ${esc(label)}" autocomplete="off">`).join("")}
        <div class="row" style="flex-wrap:nowrap"><button class="primary">${icon("key")}Save</button>
        ${st.set ? `<button type="button" data-notify-del="${id}" aria-label="Remove ${esc(c.title)}" data-tooltip="Remove">${icon("trash")}</button>` : ""}</div>
      </div></form>`;
  }).join("")}
    <div class="row" style="padding:10px 16px 14px"><button type="button" id="notify-test"${any ? "" : " disabled"}>${icon("check")}Send a test message</button>
      <span class="sub faint">Addresses and tokens are stored encrypted and never shown again.</span></div></div>`;
}

// ---- Soulseek peers that failed before (peer reputation) --------------------------------
function peersTable(peers) {
  const paused = (p) => p.cooldown_until && new Date(p.cooldown_until) > new Date();
  const why = (p) => [["transfer", "stalled or failed"], ["corrupt", "broken file"], ["mismatch", "wrong song or quality"],
    ["fake", "made from MP3"]].filter(([k]) => p[k]).map(([k, l]) => `${p[k]}× ${l}`).join(" · ");
  // Hidden by default (vision5): a list of other people's usernames is rarely needed.
  return `<details class="setting peers" style="display:block"><summary class="spread" style="cursor:pointer"><div><div style="font-weight:700">Soulseek peers that failed before (${peers.length}) ${helpTip("set.peers")}</div>
      <div class="help">Peers whose files failed are tried later; after 3 failures in a row a peer is skipped for a day. Click to show the list.</div></div></summary>
      ${peers.length ? `<div class="row" style="justify-content:flex-end;margin-top:8px"><button type="button" id="peers-reset">${icon("x")}Forget all</button></div>` : ""}
    ${peers.length ? `<div class="table-wrap" style="margin-top:10px"><table><thead><tr><th>Peer</th><th class="num">Worked</th><th>Failed</th><th></th></tr></thead><tbody>
      ${peers.map((p) => `<tr><td>${esc(p.username)}</td><td class="num">${p.ok}</td><td><span class="sub">${esc(why(p))}</span></td>
        <td>${paused(p) ? `<span class="tag" data-tooltip="Skipped until ${esc(fmtTime(p.cooldown_until))}">Paused</span>` : ""}</td></tr>`).join("")}
    </tbody></table></div>` : '<p class="faint" style="margin:8px 0 0;font-size:12.5px">No peer has failed yet.</p>'}</details>`;
}

// ---- backups -------------------------------------------------------------------------
function backupsCard(bk) {
  return `<section class="card flush" aria-labelledby="g-backups"><div class="card-head"><div><div class="eyebrow">Backups ${helpTip("set.backups")}</div>
      <h2 id="g-backups">A copy of plsync's database every night (keeps ${bk.keep || 0}; change it under Sync).</h2></div>
      <button type="button" id="bk-now">${icon("download")}Back up now</button></div>
    ${bk.key_confirmed_at ? "" : `<div style="padding:12px 16px 0"><div class="note">${icon("key")} <span>Your stored logins are encrypted with
      <code>secrets/master.key</code>, which is <b>not</b> in these backups. Copy that file somewhere safe (another disk, a password
      manager), then confirm. <button type="button" id="bk-key" class="primary" style="margin-left:6px">I've saved it</button></span></div></div>`}
    <div class="table-wrap"><table><thead><tr><th>Backup</th><th class="num">Size</th><th></th></tr></thead><tbody>
      ${bk.items.length ? bk.items.map((b) => `<tr><td class="num">${fmtTime(b.created)}<div class="sub">${esc(b.name)}</div></td>
        <td class="num">${(b.size / 1048576).toFixed(1)} MB</td>
        <td style="text-align:right"><a class="btn" href="/api/backups/${encodeURIComponent(b.name)}" download>${icon("download")}Download</a></td></tr>`).join("")
        : '<tr><td colspan="3" class="empty">No backup yet. The first one is made tonight, or press Back up now.</td></tr>'}</tbody></table></div>
    <p class="faint" style="font-size:12px;margin:0;padding:10px 16px 14px">Saved in <code>${esc(bk.folder)}</code> on the server.
      To restore: stop the worker, copy a backup over <code>data/worker/state.db</code>, start it again.</p></section>`;
}

function settingRow(s) {
  const dis = s.planned ? " disabled" : "";
  let ctl = "";
  if (s.type === "bool") {
    ctl = `<label class="switch"><input type="checkbox" data-input="${esc(s.key)}" data-type="bool"${s.value ? " checked" : ""}${dis} aria-label="${esc(s.label)}"><span></span></label>`;
  } else if (s.type === "int" || s.type === "float") {
    ctl = `<input type="number" data-input="${esc(s.key)}" data-type="${s.type}" value="${esc(s.value)}" step="${s.type === "int" ? 1 : "any"}"
      ${s.min != null ? `min="${s.min}"` : ""} ${s.max != null ? `max="${s.max}"` : ""} style="width:120px" class="num"${dis} aria-label="${esc(s.label)}">`;
  } else if (s.type === "choice") {
    ctl = `<select data-input="${esc(s.key)}" data-type="choice"${dis} aria-label="${esc(s.label)}">${s.choices.map((c, i) =>
      `<option value="${esc(c)}"${String(c) === String(s.value) ? " selected" : ""}>${esc(s.labels?.[i] || String(c).replaceAll("_", " "))}</option>`).join("")}</select>`;
  } else if (s.type === "order") {
    const label = (c) => s.labels?.[s.choices.indexOf(c)] || c;
    const vals = s.value || s.choices;
    ctl = `<ol class="order" data-input="${esc(s.key)}" data-type="order">${vals.map((c, i) => `
      <li data-v="${esc(c)}"><span class="num faint">${i + 1}</span><span>${esc(label(c))}</span>
        <button type="button" class="ghost icon-only" data-move="-1" aria-label="Move ${esc(label(c))} up"${i === 0 || dis ? " disabled" : ""}>▲</button>
        <button type="button" class="ghost icon-only" data-move="1" aria-label="Move ${esc(label(c))} down"${i === vals.length - 1 || dis ? " disabled" : ""}>▼</button></li>`).join("")}</ol>`;
  } else if (s.type === "multi") {
    ctl = `<div class="multi">${s.choices.map((c, i) => `<label class="row" style="gap:5px;font-size:12.5px"><input type="checkbox" data-input="${esc(s.key)}" data-type="multi" value="${esc(c)}"
      ${(s.value || []).includes(c) ? " checked" : ""}${dis}>${esc(s.labels?.[i] || c)}</label>`).join("")}</div>`;
  }
  const reset = s.overridden && !s.planned ? `<button class="ghost icon-only" data-reset="${esc(s.key)}" data-tooltip="Back to the .env / default value" aria-label="Reset ${esc(s.label)}">${icon("x")}</button>` : "";
  return `<div class="setting${s.planned ? " planned" : ""}" data-key="${esc(s.key)}">
    <div><div style="font-weight:700">${esc(s.label)} ${helpTip(`set.${s.key}`)}${s.planned ? `<span class="badge-planned">${esc(s.planned)}</span>` : ""}${s.overridden ? ' <span class="faint" style="font-size:11px">· set in UI</span>' : ""}</div>
      ${s.help ? `<div class="help">${esc(s.help)}</div>` : ""}</div>
    <div class="ctl">${ctl}${reset}</div></div>`;
}

// ---- Plugins (Phase 6) ---------------------------------------------------------------
// Plugins are folders on the server (data/worker/plugins/). This page switches them
// on and off, edits their settings, shows their log and mounts their own panel.
const MUSIC_ACCESS = {
  none: "No access to your music files",
  read: "Reads your songs, never changes them",
  write: "May change files plsync downloaded, never your own files",
};
const PLUGIN_STATE = {
  on: '<span class="tag ok">On</span>', off: '<span class="tag">Off</span>',
  error: '<span class="tag warn">Switched off</span>', invalid: '<span class="tag warn">Can\'t load</span>',
};

function pluginSetting(s) {
  let ctl;
  const k = esc(s.key), lbl = esc(s.label);
  if (s.type === "bool") {
    ctl = `<label class="switch"><input type="checkbox" data-pset="${k}" data-type="bool"${s.value ? " checked" : ""} aria-label="${lbl}"><span></span></label>`;
  } else if (s.type === "int" || s.type === "float") {
    ctl = `<input type="number" class="num" style="width:120px" data-pset="${k}" data-type="${s.type}" value="${esc(s.value)}"
      step="${s.type === "int" ? 1 : "any"}"${s.min != null ? ` min="${s.min}"` : ""}${s.max != null ? ` max="${s.max}"` : ""} aria-label="${lbl}">`;
  } else if (s.type === "choice") {
    ctl = `<select data-pset="${k}" data-type="choice" aria-label="${lbl}">${s.choices.map((c, i) =>
      `<option value="${esc(c)}"${c === s.value ? " selected" : ""}>${esc(s.labels?.[i] || c)}</option>`).join("")}</select>`;
  } else {
    ctl = `<input type="text" data-pset="${k}" data-type="text" value="${esc(s.value)}" aria-label="${lbl}">`;
  }
  return `<div class="setting"><div><div style="font-weight:700">${lbl}</div>${s.help ? `<div class="help">${esc(s.help)}</div>` : ""}</div>
    <div class="ctl">${ctl}</div></div>`;
}

function pluginCard(p) {
  const perms = p.permissions || {};
  const warn = "color:var(--warning);font-size:13px;margin:8px 0 0";
  return `<section class="card flush" data-plugin="${esc(p.id)}" style="margin-top:14px" aria-labelledby="pl-${esc(p.id)}">
    <div class="card-head"><div style="min-width:0">
        <div class="eyebrow">${esc(p.folder)}${p.version ? ` · v${esc(p.version)}` : ""}${p.author ? ` · ${esc(p.author)}` : ""}</div>
        <h2 id="pl-${esc(p.id)}">${esc(p.name)} ${PLUGIN_STATE[p.state] || ""}</h2></div>
      ${p.state !== "invalid" ? `<label class="switch"><input type="checkbox" data-plugin-on${p.enabled ? " checked" : ""}
        aria-label="${esc(p.name)}: ${p.enabled ? "switch off" : "switch on"}"><span></span></label>` : ""}</div>
    <div style="padding:12px 16px">
      ${p.description ? `<p style="margin:0 0 8px">${esc(p.description)}</p>` : ""}
      ${p.state !== "invalid" ? `<div class="faint" style="font-size:12.5px">${perms.network?.length
        ? `Connects to ${perms.network.map(esc).join(", ")}` : "No internet access"} · ${esc(MUSIC_ACCESS[perms.music] || perms.music)}</div>` : ""}
      ${p.problems?.length ? `<div style="${warn}"><b>plugin.json has problems:</b><ul style="margin:4px 0 0;padding-left:18px">${p.problems.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>` : ""}
      ${p.disabled_reason ? `<p style="${warn}">${esc(p.disabled_reason)}</p>`
        : p.last_error && p.enabled ? `<p class="faint" style="font-size:12.5px;margin:8px 0 0">Last error: ${esc(p.last_error)}</p>` : ""}
    </div>
    ${p.settings?.length ? `<details data-plugin-settings style="border-top:1px solid var(--border)">
      <summary class="eyebrow" style="padding:10px 16px;cursor:pointer">Settings</summary>
      ${p.settings.map(pluginSetting).join("")}
      <div class="row" style="padding:10px 16px"><button class="primary" data-plugin-save>${icon("check")}Save settings</button></div></details>` : ""}
    ${p.enabled && p.has_panel ? '<div data-panel style="padding:12px 16px;border-top:1px solid var(--border)"><span class="faint">Loading…</span></div>' : ""}
    <details data-plugin-log style="border-top:1px solid var(--border)"><summary class="eyebrow" style="padding:10px 16px;cursor:pointer">Log</summary>
      <div data-log style="padding:0 16px 12px"></div></details>
  </section>`;
}

export async function plugins(root) {
  let data = await api("/api/plugins");
  const cleanups = [];
  const stamp = Date.now();  // a fresh panel module after the plugin was switched off and on
  const ctx = (id) => ({
    id, esc, icon, toast, fmtDur,
    call: (path, opts = {}) => api(`/api/plugins/${encodeURIComponent(id)}/r/${path}`, opts),
    audioUrl: (songId) => `/api/tracks/${encodeURIComponent(songId)}/audio`,
  });
  const unmount = () => cleanups.splice(0).forEach((fn) => { try { fn(); } catch { /* plugin's own cleanup */ } });

  const draw = () => {
    unmount();
    root.innerHTML = `${header("Plugins", "Plugins", "Extra features, added by copying a plugin folder to the server.",
      `<button data-rescan>${icon("folder")}Look for new plugins</button>`)}
      ${data.safe_mode ? `<section class="card" style="margin-bottom:14px;color:var(--warning)">Plugins are switched off on this server (<code>PLSYNC_PLUGINS=off</code>): they are listed, not loaded.</section>` : ""}
      <section class="card" style="margin-bottom:14px"><div class="eyebrow">Writing a plugin</div>
        <p style="margin:6px 0">The developer guide explains plugin.json, the events, routes, storage, tags, a panel on this page
          and <code>ui.js</code> for something on every page (like the CD mascot). The template is a working plugin to start from.</p>
        <div class="row" style="gap:8px"><a class="btn" href="/api/plugins/guide.md" download>${icon("download")}Developer guide (.md)</a>
          <a class="btn" href="/api/plugins/template.zip" download>${icon("download")}Plugin template (.zip)</a></div></section>
      <section class="card"><div class="eyebrow">Adding a plugin ${helpTip("page.plugins")}</div>
        <p style="margin:6px 0">Copy the plugin's folder into <code>data/worker/plugins/</code> on the server
          (inside the container: <code>${esc(data.folder)}</code>), press <b>Look for new plugins</b>, then switch it on.
          plsync comes with two: copy <code>plugins/lyrics</code> or <code>plugins/cd-mascot</code> from the plsync folder.</p>
        <p class="faint" style="margin:0;font-size:12.5px">A plugin is code that runs inside plsync with full access to it:
          only use plugins you trust.</p></section>
      ${data.plugins.length ? data.plugins.map(pluginCard).join("")
        : '<section class="card" style="margin-top:14px"><p class="muted" style="margin:0">No plugins in the folder yet.</p></section>'}`;
    for (const p of data.plugins.filter((x) => x.enabled && x.has_panel)) {
      const el = $(`[data-plugin="${CSS.escape(p.id)}"] [data-panel]`, root);
      import(`/api/plugins/${encodeURIComponent(p.id)}/static/panel.js?t=${stamp}`)
        .then((m) => { el.innerHTML = ""; const off = m.default(el, ctx(p.id)); if (typeof off === "function") cleanups.push(off); })
        .catch((err) => { el.innerHTML = `<p style="color:var(--warning);margin:0">The plugin's panel didn't load: ${esc(err.message)}</p>`; });
    }
  };
  const refresh = async () => { data = await api("/api/plugins"); draw(); };
  const cardOf = (el) => el.closest("[data-plugin]");

  root.addEventListener("click", async (e) => {
    const b = e.target.closest("button");
    if (!b || b.closest("[data-panel]")) return;
    try {
      if (b.hasAttribute("data-rescan")) {
        data = await api("/api/plugins/rescan", { method: "POST" });
        draw();
        toast(`${data.plugins.length} plugin(s) in the folder`);
      } else if (b.hasAttribute("data-plugin-save")) {
        const card = cardOf(b);
        const values = {};
        $$("[data-pset]", card).forEach((i) => {
          const t = i.dataset.type;
          values[i.dataset.pset] = t === "bool" ? i.checked : t === "int" ? parseInt(i.value, 10) : t === "float" ? Number(i.value) : i.value;
        });
        await api(`/api/plugins/${encodeURIComponent(card.dataset.plugin)}/settings`, { method: "PUT", body: { values } });
        toast("Plugin settings saved");
      }
    } catch (err) { toast(err.message, "error"); }
  });
  root.addEventListener("change", async (e) => {
    const sw = e.target.closest("[data-plugin-on]");
    if (!sw) return;
    const id = cardOf(sw).dataset.plugin;
    const p = data.plugins.find((x) => x.id === id);
    if (sw.checked && !confirm(`Switch on “${p.name}”? A plugin runs inside plsync with full access to it. Only switch on plugins you trust.`)) {
      sw.checked = false;
      return;
    }
    try {
      await api(`/api/plugins/${encodeURIComponent(id)}/enabled`, { method: "POST", body: { enabled: sw.checked } });
      toast(sw.checked ? `${p.name} is on` : `${p.name} is off`);
    } catch (err) { toast(err.message, "error"); }
    await refresh();
    document.dispatchEvent(new CustomEvent("pluginschanged"));  // UI plugins come and go at once
  });
  root.addEventListener("toggle", async (e) => {
    const d = e.target;
    if (!d.matches?.("[data-plugin-log]") || !d.open) return;
    const box = $("[data-log]", d);
    try {
      const lines = await api(`/api/plugins/${encodeURIComponent(cardOf(d).dataset.plugin)}/log?limit=200`);
      box.innerHTML = lines.length ? `<div style="max-height:260px;overflow:auto;font-size:12px">${lines.map((l) =>
        `<div style="padding:2px 0;${l.level === "error" ? "color:var(--warning)" : ""}"><span class="faint num">${esc(fmtTime(l.at))}</span> ${esc(l.message)}</div>`).join("")}</div>`
        : '<p class="faint" style="margin:0">Nothing logged yet.</p>';
    } catch (err) { box.textContent = err.message; }
  }, true);

  draw();
  return unmount;
}

// ---- Manual Soulseek picker (Phase 9) ----------------------------------------------------
// Every file of a live search, also the ones the rules reject (with the reason).
const fmtSize = (n) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.round(n / 1e3)} kB`);
const fileQuality = (r) => [String(r.ext || "?").toUpperCase(),
  r.bit_depth && r.sample_rate ? `${r.bit_depth}/${r.sample_rate / 1000}` : r.bitrate ? `${r.bitrate} kbps` : "",
  r.length_s ? fmtDur(r.length_s * 1000) : ""].filter(Boolean).join(" · ");

export function manualDialog(id, title = "", done = () => {}) {
  let results = [];
  const rows = () => results.length ? `<div class="table-wrap" style="max-height:52vh;overflow:auto"><table class="manual">
      <thead><tr><th>File</th><th>Quality</th><th>Peer</th><th></th></tr></thead><tbody>${results.map((r, i) => `<tr${r.ok ? "" : ' class="faint"'}>
        <td style="min-width:200px"><b>${esc(r.name)}</b><div class="sub" style="word-break:break-all">${esc(r.folder)}</div>
          ${r.ok ? "" : `<div class="sub" style="color:var(--warning)">${esc(r.reason)}</div>`}</td>
        <td class="num" style="white-space:nowrap">${esc(fileQuality(r))}<div class="sub">${fmtSize(r.size)}</div></td>
        <td style="white-space:nowrap">${esc(r.username)}<div class="sub">${r.free_slot ? "free slot" : `queue ${r.queue}`} · ${fmtSize(r.speed)}/s</div></td>
        <td><button class="${r.ok ? "primary" : ""}" data-use="${i}">${icon("download")}${r.ok ? "Use this" : "Use anyway"}</button></td></tr>`).join("")}</tbody></table></div>`
    : "";
  const dlg = openDialog({
    eyebrow: title || "Search Soulseek", title: "Search manually", submit: "Search", cancel: "Close", wide: true,
    body: `<p class="muted" style="margin:0 0 8px">Every file Soulseek finds, also the ones plsync's rules turn down (and why).
        “Use this” downloads that exact file; the checks still run. “Use anyway” relaxes the format, quality and length rules.</p>
      <input type="text" name="q" placeholder="Leave empty for plsync's own search words" style="width:100%" aria-label="Search words">
      <div class="sub" data-msg style="margin:8px 0"></div><div data-results></div>`,
    onSubmit: async (form) => {
      const msg = $("[data-msg]", form);
      msg.textContent = "Searching… (up to half a minute)";
      const r = await api(`/api/tracks/${encodeURIComponent(id)}/manual-search`, { method: "POST", body: { query: form.q.value || null } });
      results = r.results;
      form.q.placeholder = r.query;
      msg.textContent = `“${r.query}”: ${r.files} file(s) from ${r.peers} peer(s), ${r.results.filter((x) => x.ok).length} pass the rules${r.files > r.results.length ? ` (showing ${r.results.length})` : ""}.`;
      $("[data-results]", form).innerHTML = rows();
      return true;  // keep the dialog open
    },
  });
  dlg.dialog.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-use]");
    if (!b) return;
    const r = results[Number(b.dataset.use)];
    if (!r.ok && !confirm(`plsync's rules turn this file down (${r.reason}). Use it anyway?`)) return;
    const msg = $("[data-msg]", dlg.dialog);
    try {
      await api(`/api/tracks/${encodeURIComponent(id)}/manual-pick`, { method: "POST", body: { username: r.username, filename: r.filename, force: !r.ok } });
      msg.textContent = `Downloading from ${r.username}…`;
      $$("[data-use]", dlg.dialog).forEach((x) => { x.disabled = true; });
      const poll = async () => {
        const st = await api(`/api/tracks/${encodeURIComponent(id)}/manual-pick`);
        if (["downloading", "starting"].includes(st.state)) { msg.textContent = st.message; setTimeout(poll, 1500); return; }
        msg.textContent = st.message;
        toast(st.message, st.state === "failed" ? "error" : "", 6000);
        $$("[data-use]", dlg.dialog).forEach((x) => { x.disabled = false; });
        if (st.state === "done") { dlg.close(); done(); }
      };
      setTimeout(poll, 1500);
    } catch (err) { toast(err.message, "error"); }
  });
  return dlg;
}

// ---- Quick-drop Inbox (Phase 9) -----------------------------------------------------------
export async function addToInbox(text) {
  const r = await api("/api/inbox", { method: "POST", body: { text } });
  toast(r.message + (r.problems.length ? `: ${r.problems.slice(0, 2).join("; ")}${r.problems.length > 2 ? "…" : ""}` : ""),
    r.added ? "" : "error", 8000);
  if (r.added) document.dispatchEvent(new CustomEvent("syncrequested"));
  return r;
}

export function inboxDialog(initial = "") {
  openDialog({
    eyebrow: "Quick drop", title: "Add to the Inbox", submit: "Add",
    body: `<p class="muted" style="margin:0 0 8px">One per line: Spotify song links, Deezer song, album or playlist links,
        Bandcamp album pages, or “Artist - Title”. They go into the <b>Inbox</b> playlist and download like any other.</p>
      <textarea name="text" rows="7" style="width:100%" placeholder="https://open.spotify.com/track/…&#10;https://www.deezer.com/album/…&#10;Artist - Title">${esc(initial)}</textarea>`,
    onSubmit: async (form) => {
      const r = await addToInbox(form.text.value);
      if (r.problems.length) {
        form.text.value = r.problems.map((p) => p.split(": ")[0]).join("\n");
        throw new Error(`Not added: ${r.problems.join(" · ")}`);
      }
    },
  });
}

// ---- Library health (Phase 9) -------------------------------------------------------------
export async function health(root) {
  let data = await api("/api/library/health");
  let clean = await api("/api/library/clean-tags").catch(() => null);
  let poll = null;
  const pct = (x) => (x == null ? "–" : `${Math.round(x * 100)} %`);
  const list = (rows, line, n) => rows.length ? `<ul class="hl-list">${rows.map((r) => `<li>${line(r)}</li>`).join("")}</ul>${n > rows.length ? `<p class="faint">and ${n - rows.length} more</p>` : ""}`
    : '<p class="faint" style="margin:0">None.</p>';
  const song = (r) => `<b>${esc(r.title)}</b> <span class="faint">${esc(r.artist)}</span>`;
  const picks = (kind, rows, line) => rows.length ? `<form data-clean="${kind}"><div class="hl-list" style="max-height:320px;overflow:auto">
      ${rows.map((r) => `<label class="row" style="gap:8px;align-items:flex-start;padding:3px 0"><input type="checkbox" name="p" value="${esc(r.path)}" checked><span>${line(r)}</span></label>`).join("")}</div>
      <div class="row" style="margin-top:8px"><button class="primary">${icon("trash")}Move the ticked files to the trash</button>
      <span class="faint" style="font-size:12px">Deleted after ${data.trash_days} days; until then they are in <code>data/worker/trash/</code>.</span></div></form>`
    : '<p class="faint" style="margin:0">None.</p>';
  const draw = () => {
    const f = Object.entries(data.formats).sort((a, b) => b[1] - a[1]);
    const res = data.resolution;
    root.innerHTML = `${header("Library", "Library health", "How the music plsync manages looks, and leftovers you can clean up.")}
      ${kpiStrip([
        { label: "Files in the music folder", value: fmtNum(data.files) },
        { label: "Lossless", value: pct(data.lossless_share) },
        { label: "Hi-res / CD / MP3", value: `${res.hires} / ${res.cd} / ${res.lossy}` },
        { label: "Downloaded by plsync", value: fmtNum(data.managed) },
      ])}
      <div class="grid-2" style="margin-top:14px">
        <section class="card"><div class="eyebrow">Formats</div>${f.length ? segBar(f.map(([k, v]) => ({ label: k.toUpperCase(), value: v })), data.files) : ""}
          <div class="sub" style="margin-top:6px">${f.map(([k, v]) => `${esc(k.toUpperCase())} ${fmtNum(v)}`).join(" · ") || "No files indexed yet."}</div></section>
        <section class="card"><div class="eyebrow">Probably made from MP3 (${data.fakes_n})</div>
          <p class="sub" style="margin:4px 0 8px">Lossless files whose sound stops at an MP3-like cutoff. Kept as lower quality; plsync replaces them when a real one turns up.</p>
          ${list(data.fakes, (r) => `${song(r)}${r.cutoff_hz ? ` <span class="faint">· cut at ${(r.cutoff_hz / 1000).toFixed(1)} kHz</span>` : ""}`, data.fakes_n)}</section>
        <section class="card"><div class="eyebrow">Without MusicBrainz IDs (${data.no_mbid_n})</div>
          <p class="sub" style="margin:4px 0 8px">Tags and folders are less exact for these; plsync keeps asking MusicBrainz and Deezer.</p>
          ${list(data.no_mbid, song, data.no_mbid_n)}</section>
        <section class="card"><div class="eyebrow">Without a cover (${data.no_cover_n})</div>
          ${list(data.no_cover, song, data.no_cover_n)}</section>
      </div>
      <section class="card" style="margin-top:14px"><div class="eyebrow">Downloaded twice (${data.duplicates_n})</div>
        <p class="sub" style="margin:4px 0 8px">Songs plsync downloaded although your own copy is in the music folder. Moving the downloaded copy to the trash makes the song use your file.</p>
        ${picks("duplicates", data.duplicates, (r) => `${song(r)}<div class="sub">plsync: ${esc(r.path)}<br>yours: ${esc(r.own_path)}</div>`)}</section>
      <section class="card" style="margin-top:14px"><div class="eyebrow">Leftover files (${data.orphans_n})</div>
        <p class="sub" style="margin:4px 0 8px">Audio files in plsync's folder that no song uses any more.</p>
        ${data.orphans_note ? `<p class="faint" style="margin:0">${esc(data.orphans_note)}</p>` : picks("orphans", data.orphans, (r) => `${esc(r.path)} <span class="faint">${fmtSize(r.size)}</span>`)}</section>
      ${cleanCard()}`;
  };
  // Clean tags (v4.1): files plsync downloaded carry the song's metadata only.
  const cleanCard = () => {
    if (!clean) return "";
    const run = clean.running;
    const body = run ? `<p class="sub" style="margin:4px 0 8px">Cleaning: ${clean.done} of ${clean.total}…</p>${pctBar(clean.total ? (clean.done / clean.total) * 100 : 0)}`
      : `<p class="sub" style="margin:4px 0 8px">Downloads keep only the song's own metadata: title, artists, album, track and disc number, year, cover and the Spotify / MusicBrainz IDs.
          Files downloaded before plsync 4.1 may still carry the uploader's comments, encoder notes, lyrics or extra pictures. Your own files are never changed.</p>
        ${clean.message ? `<p class="faint" style="margin:0 0 8px">${esc(clean.message)}</p>` : ""}
        ${clean.todo ? `<button class="primary" id="clean-tags">${icon("check")}Clean ${fmtNum(clean.todo)} file${clean.todo === 1 ? "" : "s"}</button>`
          : '<p class="faint" style="margin:0">Every downloaded file is clean.</p>'}`;
    return `<section class="card" style="margin-top:14px" id="clean-card"><div class="eyebrow">Clean tags (${fmtNum(clean.todo)})</div>${body}</section>`;
  };
  const watchClean = () => {
    clearInterval(poll);
    poll = setInterval(async () => {
      clean = await api("/api/library/clean-tags").catch(() => clean);
      const card = $("#clean-card", root);
      if (card) card.outerHTML = cleanCard();
      if (!clean?.running) { clearInterval(poll); if (clean?.message) toast(clean.message); }
    }, 1500);
  };
  draw();
  if (clean?.running) watchClean();
  root.addEventListener("click", async (e) => {
    if (!e.target.closest("#clean-tags")) return;
    try {
      const r = await api("/api/library/clean-tags", { method: "POST" });
      toast(r.message, r.started ? "" : "error");
      if (r.started) { clean = { ...clean, running: true, done: 0, total: clean.todo }; draw(); watchClean(); }
    } catch (err) { toast(err.message, "error"); }
  });
  root.addEventListener("submit", async (e) => {
    const form = e.target.closest("[data-clean]");
    if (!form) return;
    e.preventDefault();
    const paths = $$('input[name="p"]:checked', form).map((i) => i.value);
    if (!paths.length) { toast("Tick at least one file"); return; }
    if (!confirm(`Move ${paths.length} file${paths.length === 1 ? "" : "s"} to the trash? They are deleted after ${data.trash_days} days.`)) return;
    try {
      const r = await api("/api/library/cleanup", { method: "POST", body: { kind: form.dataset.clean, paths } });
      toast(r.message);
      data = await api("/api/library/health");
      draw();
    } catch (err) { toast(err.message, "error"); }
  });
  return () => clearInterval(poll);
}

// ---- Mixtapes (Phase 10) --------------------------------------------------------------------
async function mixtapeDialog(p) {
  let formats = {};
  try { formats = (await api("/api/mixtapes")).formats; } catch { /* the list below is empty then */ }
  const note = { original: "The files as they are (FLAC stays FLAC). Biggest.", opus128: "Small, very good; plays on phones and most players.",
    opus192: "Small, transparent for most ears.", mp3v0: "Plays everywhere; about 250 kbps.", mp3320: "Plays everywhere; the biggest MP3." };
  openDialog({
    eyebrow: p.name || p.id, title: "Export as a mixtape", submit: "Make it",
    body: `<p class="muted" style="margin:0 0 10px">A .zip with the songs numbered in playlist order, a playlist file, the covers and a
      short README. Built on the server; kept for 24 hours.</p>
      ${Object.entries(formats).map(([k, label], i) => `<label class="row" style="gap:8px;align-items:flex-start;margin-bottom:6px">
        <input type="radio" name="fmt" value="${esc(k)}"${i === 0 ? " checked" : ""}><span><b>${esc(label)}</b><br><span class="sub">${esc(note[k] || "")}</span></span></label>`).join("")}`,
    onSubmit: async (form) => {
      const job = await api(`/api/playlists/${encodeURIComponent(p.id)}/mixtape`, { method: "POST", body: { format: form.fmt.value } });
      mixtapeProgress(job);
    },
  });
}

// "Download playlist (.zip)": the whole playlist, original files plus its
// .m3u8 (the mixtape builder in "original" format), downloaded when ready.
async function downloadPlaylistZip(p) {
  try {
    const job = await api(`/api/playlists/${encodeURIComponent(p.id)}/mixtape`, { method: "POST", body: { format: "original" } });
    mixtapeProgress(job, { title: "Packing the playlist", auto: true });
  } catch (err) { toast(err.message, "error"); }
}

function mixtapeProgress(job, { title = "Making the mixtape", auto = false } = {}) {
  const dlg = openDialog({
    eyebrow: job.name, title, submit: "Close", cancel: "Hide",
    body: `<div data-mx><div class="sub">${esc(job.label)} · ${job.total} songs</div><div style="margin:10px 0">${pctBar(0)}</div><div class="sub" data-msg></div></div>`,
    onSubmit: () => {},
  });
  const poll = async () => {
    if (!dlg.dialog.isConnected) return;
    let j;
    try { j = await api(`/api/mixtapes/${job.id}`); } catch (err) { $("[data-msg]", dlg.dialog).textContent = err.message; return; }
    $(".pbar i", dlg.dialog).style.width = `${Math.round((100 * j.done) / Math.max(1, j.total))}%`;
    $("[data-msg]", dlg.dialog).textContent = j.message;
    if (j.state === "building") { setTimeout(poll, 1200); return; }
    if (j.state === "done") {
      $("[data-mx]", dlg.dialog).insertAdjacentHTML("beforeend", `<a class="btn primary" style="margin-top:10px" href="/api/mixtapes/${j.id}/download">${icon("download")}Download (${(j.size / 1e6).toFixed(0)} MB)</a>`);
      if (auto) location.href = `/api/mixtapes/${j.id}/download`;
    }
  };
  setTimeout(poll, 600);
}

export async function mixtapesDialog() {
  const r = await api("/api/mixtapes");
  openDialog({
    eyebrow: "Downloads", title: "Mixtapes", submit: "Close", cancel: "Back",
    body: r.mixtapes.length ? `<ul class="hl-list">${r.mixtapes.map((j) => `<li style="margin-bottom:6px"><b>${esc(j.name)}</b> <span class="faint">${esc(j.label)} · ${fmtAgo(j.created_at)}</span><br>
        ${j.state === "done" ? `<a href="/api/mixtapes/${j.id}/download">${icon("download")}Download (${(j.size / 1e6).toFixed(0)} MB)</a>` : `<span class="sub">${esc(j.message)}</span>`}</li>`).join("")}</ul>`
      : '<p class="muted">No mixtapes from the last 24 hours. Make one from a playlist\'s ⋮ menu.</p>',
    onSubmit: () => {},
  });
}

// ---- Wrapped (Phase 10) ---------------------------------------------------------------------
export async function wrapped(root, params) {
  const days = Number(params.get("days")) || 365;
  const w = await api(`/api/wrapped?days=${days}`);
  const pct = (x) => (x == null ? "–" : `${Math.round(x * 100)} %`);
  const gb = Object.values(w.formats).reduce((a, f) => a + f.gb, 0);
  const maxDay = Math.max(1, ...w.weekdays.map((d) => d.songs));
  const choice = (n, label) => `<a class="chip" href="#/wrapped?days=${n}"${n === days ? ' aria-current="true"' : ""}>${label}</a>`;
  root.innerHTML = `${header("Wrapped", "Your plsync, wrapped", "Counted on your own server from plsync's history and Navidrome's play counts. Nothing leaves it.",
      `<div class="row" style="gap:6px">${choice(30, "30 days")}${choice(90, "90 days")}${choice(365, "A year")}</div>`)}
    ${w.note ? `<p class="faint" style="margin:-6px 0 12px">${esc(w.note)}</p>` : ""}
    ${kpiStrip([
      { label: "Songs downloaded", value: fmtNum(w.downloaded) },
      { label: "Upgraded to better copies", value: fmtNum(w.upgraded) },
      { label: "Found in your own library", value: fmtNum(w.found_in_library) },
      { label: `Discovery hit rate (${w.hit_plays}+ plays)`, value: pct(w.hit_rate) },
    ])}
    <div class="grid-2" style="margin-top:14px">
      <section class="card"><div class="eyebrow">Top discoveries</div>
        ${w.top_discoveries.length ? `<ol style="margin:6px 0 0;padding-left:20px">${w.top_discoveries.map((s) => `<li><b>${esc(s.title)}</b> <span class="faint">${esc(s.artist)} · ${s.plays} plays</span></li>`).join("")}</ol>`
          : `<p class="faint" style="margin:6px 0 0">${w.plays_known ? "No Discover song played yet." : "Play counts come from Navidrome."}</p>`}</section>
      <section class="card"><div class="eyebrow">Most in your library</div>
        <ol style="margin:6px 0 0;padding-left:20px">${w.top_artists.map((a) => `<li><b>${esc(a.artist)}</b> <span class="faint">${a.songs} songs · ${a.gb} GB</span></li>`).join("")}</ol></section>
      <section class="card"><div class="eyebrow">Storage by format · ${gb.toFixed(1)} GB</div>
        ${segBar(Object.entries(w.formats).map(([k, f]) => ({ label: k.toUpperCase(), value: f.gb })), gb || 1)}
        <div class="sub" style="margin-top:6px">${Object.entries(w.formats).map(([k, f]) => `${esc(k.toUpperCase())} ${f.files} files, ${f.gb} GB`).join(" · ")}</div></section>
      <section class="card"><div class="eyebrow">By decade</div>
        <div class="sub">${Object.entries(w.decades).map(([d, n]) => `${esc(d)}: ${n}`).join(" · ") || "Release years appear as MusicBrainz and Deezer fill them in."}</div></section>
      <section class="card"><div class="eyebrow">Busiest days</div>
        ${w.busiest_days.length ? `<ul class="hl-list">${w.busiest_days.map((d) => `<li>${esc(new Date(d.day).toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" }))}: <b>${d.songs}</b> songs</li>`).join("")}</ul>` : '<p class="faint">Nothing downloaded in this period.</p>'}
        <div style="display:grid;grid-template-columns:repeat(7,1fr);gap:4px;align-items:end;height:70px;margin-top:10px">${w.weekdays.map((d) => `<div title="${esc(d.day)}: ${d.songs}" style="background:var(--primary);opacity:.75;border-radius:3px;height:${Math.max(3, Math.round((64 * d.songs) / maxDay))}px"></div>`).join("")}</div>
        <div style="display:grid;grid-template-columns:repeat(7,1fr);gap:4px" class="sub">${w.weekdays.map((d) => `<span>${esc(d.day.slice(0, 2))}</span>`).join("")}</div></section>
    </div>
    <p class="faint" style="margin-top:12px;font-size:12px">plsync keeps the history of its last runs (Settings → Sync); older runs aren't counted.</p>`;
  const top = w.top_artists[0];
  const busy = w.busiest_days[0];
  document.dispatchEvent(new CustomEvent("c90wrapped", { detail: {
    downloaded: w.downloaded || null, upgraded: w.upgraded || null, hit_rate: w.hit_rate != null ? pct(w.hit_rate) : null,
    top_artist: top ? top.artist : null,
    busiest_day: busy ? new Date(busy.day).toLocaleDateString(undefined, { day: "numeric", month: "long" }) : null,
  } }));
}

function credsCard(creds) {
  if (!creds) return `<section class="card"><div class="eyebrow">Credentials</div><p class="muted">The credential store is not available.</p></section>`;
  const it = creds.items;
  const checks = creds.checks || {};
  const svc = (id, title, blurb, userLabel = "Username", secretLabel = "Password", keyOnly = false) => {
    const set = it[`${id}.username`]?.set && it[`${id}.password`]?.set;
    return `<form class="cred" data-cred="${id}">
      <div class="spread"><div><div style="font-weight:700">${esc(title)} ${set ? icon("key", "stored") : ""}</div>
        <div class="help muted" style="font-size:12px">${blurb}</div></div>
        <span class="faint" style="font-size:11.5px">${set ? `stored ${fmtAgo(it[`${id}.password`].updated_at)}` : "not set"}</span></div>
      <div class="cred-check" data-cred-check="${id}">${credCheck(checks[id], set || id === "soulseek")}</div>
      <div class="fields${keyOnly ? " one" : ""}">
        ${keyOnly ? '<input type="hidden" name="username" value="key">' : `<input type="text" name="username" placeholder="${set ? `${userLabel} (stored, hidden)` : userLabel}" autocomplete="off" required aria-label="${esc(title)} ${esc(userLabel)}">`}
        <input type="password" name="password" placeholder="${set ? `${secretLabel} (stored, hidden)` : secretLabel}" autocomplete="new-password" required aria-label="${esc(title)} ${esc(secretLabel)}">
        <div class="row" style="flex-wrap:nowrap"><button class="primary">${icon("key")}Save</button>
        <button type="button" data-cred-test="${id}" data-tooltip="Try this login now">Test</button>
        ${set ? `<button type="button" data-cred-del="${id}" aria-label="Delete ${esc(title)} login" data-tooltip="Delete">${icon("trash")}</button>` : ""}</div>
      </div><div class="sub" data-cred-result></div></form>`;
  };
  return `<section class="card flush" aria-labelledby="g-creds"><div class="card-head"><div><div class="eyebrow">Credentials ${helpTip("set.creds")}</div>
      <h2 id="g-creds">Stored encrypted; never shown again after saving.</h2></div></div>
    ${creds.key_source !== "docker-secret" ? `<div style="padding:12px 16px 0"><div class="note">${icon("mismatch")} The encryption key is a file next to the database, so anyone with the data folder can decrypt these. Run <code>sh scripts/init-dirs.sh</code> to create a Docker secret instead.</div></div>` : ""}
    ${slskdForm(checks.slskd)}
    <form class="cred" data-cred-status="soulseek">
      <div class="spread"><div><div style="font-weight:700">Soulseek login</div>
        <div class="help muted" style="font-size:12px">Set in slskd itself (its web UI → System → Options, or slskd.yml), not here: plsync never sees it. Test asks slskd whether it is logged in to Soulseek.</div></div></div>
      <div class="cred-check" data-cred-check="soulseek">${credCheck(checks.soulseek, true)}</div>
      <div class="row"><button type="button" data-cred-test="soulseek">Test</button></div><div class="sub" data-cred-result></div></form>
    ${svc("navidrome", "Navidrome admin", "Used to trigger a library scan after each sync, for the Navidrome owned-check, and for Discover (your play counts and stars).")}
    ${svc("listenbrainz", "ListenBrainz (optional)", "For Discover. The user token is on your ListenBrainz settings page; it lets Discover use song popularity and your listening statistics.", "ListenBrainz username", "User token")}
    ${svc("lastfm", "Last.fm (optional)", "For Discover. Get a free API key at last.fm/api; used for similar artists and your top artists.", "Last.fm username", "API key")}
    ${svc("acoustid", "AcoustID (optional)", "Checks each download by its audio fingerprint, so a live version or cover with the same name is caught. Register an application at acoustid.org (free) and paste its API key. Only the fingerprint is sent, never the audio.", "", "API key", true)}
  </section>`;
}

// slskd (v4.2): host, port, API key and, optionally, slskd's web login. The
// values are filled in by wireCreds from /api/slskd/connection.
function slskdForm(check) {
  return `<form class="cred slskd-form" data-slskd-form>
    <div class="spread"><div><div style="font-weight:700">slskd</div>
      <div class="help muted" style="font-size:12px">Your slskd, on this server (in its own container is fine). <b>Host</b>: its container name on a
        shared Docker network (e.g. <code>slskd</code>) or the server's IP. <b>Port</b>: slskd's web/API port, <b>5030</b> by default
        (50300 is the port other Soulseek users connect to, not this one). <b>API key</b>: from slskd.yml (web.authentication.api_keys,
        role readwrite). <b>Web login</b> (optional): slskd's own username and password, so plsync can ask slskd to reconnect to
        Soulseek. Your Soulseek account itself stays in slskd.</div></div>
      <span class="faint" style="font-size:11.5px" data-slskd-source></span></div>
    <div class="cred-check" data-cred-check="slskd">${credCheck(check, true)}</div>
    <div class="slskd-grid">
      <label>Host<input type="text" name="host" required autocomplete="off" placeholder="slskd" aria-label="slskd host"></label>
      <label>Port<input type="number" name="port" min="1" max="65535" value="5030" required class="num" aria-label="slskd web/API port"></label>
      <label class="row" style="gap:6px;align-self:end;padding-bottom:8px"><input type="checkbox" name="https"> HTTPS</label>
      <label class="wide">API key (token)<input type="password" name="api_key" autocomplete="new-password" placeholder="API key" aria-label="slskd API key"></label>
      <label>Web username<input type="text" name="web_user" autocomplete="off" placeholder="optional" aria-label="slskd web username"></label>
      <label>Web password<input type="password" name="web_password" autocomplete="new-password" placeholder="optional" aria-label="slskd web password"></label>
    </div>
    <div class="row" style="gap:6px"><button class="primary">${icon("key")}Save and test</button>
      <button type="button" data-cred-test="slskd">Test</button>
      <button type="button" data-slskd-reset hidden data-tooltip="Forget these values and use SLSKD_URL / SLSKD_API_KEY from .env">Use .env instead</button></div>
    <div class="sub" data-cred-result></div></form>`;
}

async function fillSlskdForm(form) {
  let c;
  try { c = await api("/api/slskd/connection"); } catch { return; }
  form.host.value = c.host || "slskd";
  form.port.value = c.port || 5030;
  form.https.checked = !!c.https;
  form.web_user.value = c.web_user || "";
  form.api_key.placeholder = c.api_key_set ? "API key (stored, hidden; type to change)" : "API key";
  form.web_password.placeholder = c.web_password_set ? "stored, hidden" : "optional";
  $("[data-slskd-source]", form).textContent = c.source === "credentials" ? `saved here · ${c.url}` : `from .env · ${c.url}`;
  $("[data-slskd-reset]", form).hidden = c.source !== "credentials";
}

// ✓ worked / ✕ failed / ? not tried yet, with when it last worked.
function credCheck(c, testable) {
  if (!c) return testable ? `<span class="cc unknown">?</span><span class="sub">Not tested yet. Press Test.</span>` : "";
  const when = c.ok ? `checked ${fmtAgo(c.checked_at)}` :
    `${c.last_ok_at ? `last worked ${fmtAgo(c.last_ok_at)}` : "has not worked yet"} · checked ${fmtAgo(c.checked_at)}`;
  return `<span class="cc ${c.ok ? "ok" : "bad"}" role="img" aria-label="${c.ok ? "Works" : "Failed"}">${c.ok ? "✓" : "✕"}</span>
    <span class="sub"><b>${c.ok ? "Works" : "Failed"}</b>: ${esc(c.message || "")} <span class="faint">(${when})</span></span>`;
}

async function showCheck(form, check) {
  if (!check) return;
  const el = form.querySelector("[data-cred-check]");
  try {  // re-read so "last worked" is the stored time
    const c = await api("/api/credentials");
    el.innerHTML = credCheck(c.checks?.[form.dataset.cred || form.dataset.credStatus || ("slskdForm" in form.dataset ? "slskd" : "")], true);
  } catch { el.innerHTML = credCheck({ ...check, checked_at: new Date().toISOString() }, true); }
}

function wireCreds(root) {
  const sf = $("[data-slskd-form]", root);
  if (sf) {
    fillSlskdForm(sf);
    sf.addEventListener("submit", async (e) => {
      e.preventDefault();
      const out = $("[data-cred-result]", sf);
      out.textContent = "Saving and testing…";
      try {
        const r = await api("/api/slskd/connection", { method: "PUT", body: {
          host: sf.host.value, port: Number(sf.port.value) || 5030, https: sf.https.checked,
          api_key: sf.api_key.value, web_user: sf.web_user.value, web_password: sf.web_password.value } });
        sf.api_key.value = "";
        sf.web_password.value = "";
        out.textContent = r.check ? (r.check.ok ? `Saved: ${r.check.message}` : `Saved, but: ${r.check.message}`) : "Saved.";
        if (r.check) showCheck(sf, r.check);
        fillSlskdForm(sf);
      } catch (err) { out.textContent = err.message; }
    });
    $("[data-slskd-reset]", sf).addEventListener("click", async () => {
      try { await api("/api/slskd/connection", { method: "DELETE" }); toast("Using slskd from .env again"); fillSlskdForm(sf); }
      catch (err) { toast(err.message, "error"); }
    });
  }
  $$("[data-cred-test]", root).forEach((b) => b.addEventListener("click", async () => {
    const form = b.closest("form");
    const out = $("[data-cred-result]", form);
    b.disabled = true;
    out.textContent = "Testing…";
    try {
      const r = await api(`/api/credentials/${b.dataset.credTest}/test`, { method: "POST" });
      out.textContent = "";
      showCheck(form, r);
      toast(r.ok ? "Login works" : `Login failed: ${r.message}`, r.ok ? "" : "error");
    } catch (err) { out.textContent = err.message; } finally { b.disabled = false; }
  }));
  $$("[data-cred]", root).forEach((form) => form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const id = form.dataset.cred;
    const out = $("[data-cred-result]", form);
    out.textContent = "Saving…";
    try {
      const r = await api(`/api/credentials/${id}`, { method: "PUT",
        body: { username: form.username.value, password: form.password.value } });
      form.reset();
      if (r.slskd) out.textContent = r.slskd.ok ? `Saved. slskd: ${r.slskd.detail || r.slskd.state}` : `Saved, but slskd: ${r.slskd.detail}`;
      else out.textContent = r.check ? (r.check.ok ? "Saved and tested: it works." : "Saved, but the test failed (see above).") : "Saved.";
      showCheck(form, r.check);
      const names = { soulseek: "Soulseek", navidrome: "Navidrome", listenbrainz: "ListenBrainz", lastfm: "Last.fm", acoustid: "AcoustID" };
      toast(`${names[id] || id} ${id === "acoustid" ? "key" : "login"} saved`);
    } catch (err) { out.textContent = err.message; toast(err.message, "error"); }
  }));
  $$("[data-cred-del]", root).forEach((b) => b.addEventListener("click", async () => {
    if (!confirm("Delete this stored login?")) return;
    await api(`/api/credentials/${b.dataset.credDel}`, { method: "DELETE" });
    toast("Login deleted");
    settings(root);
  }));
}
