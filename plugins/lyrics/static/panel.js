// Lyrics plugin panel: status per song, and a karaoke-style timing editor.
// The Plugins page calls mount(el, ctx); ctx.call(path, opts) talks to this
// plugin's routes, ctx.audioUrl(id) plays a song's file.

const LABEL = {
  synced: "Synced", needs_check: "Needs check", plain: "Plain text", instrumental: "Instrumental",
  not_found: "Not found", own_file: "Your file", waiting: "Waiting",
};
const STYLE = `
.lyr-filters { display:flex; flex-wrap:wrap; gap:6px; align-items:center; margin-bottom:10px }
.lyr-filters .chip[aria-pressed="true"] { color: var(--foreground); border-color: var(--foreground) }
.lyr-table td { vertical-align: middle }
.lyr-ed { margin-top:14px; padding:14px; border:1px solid var(--border); border-radius:var(--radius, 14px); background: var(--secondary) }
.lyr-ed audio { width:100%; margin:10px 0 }
.lyr-ctl { display:flex; flex-wrap:wrap; gap:8px 18px; align-items:center; margin-bottom:10px }
.lyr-ctl .grp { display:flex; gap:6px; align-items:center }
.lyr-ctl .num { min-width:72px; text-align:center }
.lyr-lines { max-height:340px; overflow:auto; padding:4px 0; border-top:1px solid var(--border); border-bottom:1px solid var(--border) }
.lyr-line { display:flex; gap:12px; padding:3px 6px; border-radius:6px; color:var(--muted-foreground); cursor:pointer }
.lyr-line .t { font-variant-numeric: tabular-nums; color: var(--faint-foreground); min-width:58px }
.lyr-line.now { color: var(--foreground); background: var(--card); font-weight:700 }
.lyr-line:hover { background: var(--card) }
.lyr-search { display:flex; align-items:center; gap:8px; margin-bottom:10px }
.lyr-search input { flex:1; min-width:0 }
.lyr-group { border:1px solid var(--border); border-radius: calc(var(--ui-radius-box, 14px) / 2); margin-bottom:8px }
.lyr-group > summary { display:flex; flex-wrap:wrap; gap:6px 10px; align-items:center; padding:9px 12px; cursor:pointer; list-style:none }
.lyr-group > summary::-webkit-details-marker { display:none }
.lyr-group > summary::before { content:"▸"; color: var(--muted-foreground) }
.lyr-group[open] > summary::before { content:"▾" }
.lyr-group > .table-wrap { border-top:1px solid var(--border) }
mark.lyr-hit { background: var(--primary); color: var(--primary-foreground); border-radius:3px; padding:0 2px }
`;

const mmss = (t) => {
  const s = Math.max(0, t);
  return `${Math.floor(s / 60)}:${(s % 60).toFixed(2).padStart(5, "0")}`;
};

export default function mount(el, ctx) {
  const { esc, icon, toast } = ctx;
  let filter = "";
  let q = "";
  let data = null;               // the last /songs answer
  const openGroups = new Set();  // playlists the user unfolded
  let editing = null; // { data, shift, stretch }
  let raf = 0;
  if (!document.getElementById("lyr-style")) {
    const st = document.createElement("style");
    st.id = "lyr-style";
    st.textContent = STYLE;
    document.head.append(st);
  }

  const timed = () => editing.data.lines.map(([t, w]) => [editing.shift + editing.stretch * t, w]);

  // Songs come grouped by playlist (folded), with a search over titles and
  // artists; a song in two playlists shows in both. Status chips filter.
  const fold = (t) => String(t || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const hit = (s) => !q || fold(`${s.title} ${s.artist}`).includes(fold(q));
  const mark = (text) => {
    if (!q || fold(text).length !== String(text).length) return esc(text);  // accents: positions would shift
    const i = fold(text).indexOf(fold(q));
    return i < 0 ? esc(text) : `${esc(text.slice(0, i))}<mark class="lyr-hit">${esc(text.slice(i, i + q.length))}</mark>${esc(text.slice(i + q.length))}`;
  };
  const row = (s) => `<tr><td><b>${mark(s.title)}</b><div class="faint" style="font-size:12px">${mark(s.artist)}</div></td>
      <td><span class="tag${s.status === "synced" ? " ok" : s.status === "needs_check" ? " warn" : ""}">${esc(LABEL[s.status] || s.status)}</span>${s.checked ? ' <span class="faint" style="font-size:11px">checked by you</span>' : ""}</td>
      <td class="num faint">${s.confidence != null ? `×${s.confidence}` : ""}</td>
      <td style="text-align:right"><button class="ghost" data-edit="${esc(s.id)}">${icon("play")}Open</button></td></tr>`;

  function drawGroups() {
    const box = el.querySelector("[data-groups]");
    if (!box || !data) return;
    const songs = data.songs.filter(hit);
    const groups = (data.playlists || []).map((p) => ({ ...p, songs: songs.filter((s) => s.playlists.includes(p.id)) }));
    const loose = songs.filter((s) => !s.playlists.length);
    if (loose.length) groups.push({ id: "_none", name: "Not in a playlist", songs: loose });
    const shown = groups.filter((g) => g.songs.length);
    box.innerHTML = shown.length ? shown.map((g) => {
      const check = g.songs.filter((s) => s.status === "needs_check").length;
      const open = q ? shown.length <= 6 || g.songs.length <= 25 : openGroups.has(g.id);
      return `<details class="lyr-group" data-group="${esc(g.id)}"${open ? " open" : ""}>
        <summary><b>${esc(g.name)}</b><span class="faint num">${g.songs.length} song${g.songs.length === 1 ? "" : "s"}</span>
          ${check ? `<span class="tag warn">${check} to check</span>` : ""}</summary>
        <div class="table-wrap"><table class="lyr-table"><thead><tr><th>Song</th><th>Lyrics</th><th>Fit</th><th><span class="sr-only">Open</span></th></tr></thead>
          <tbody>${g.songs.map(row).join("")}</tbody></table></div></details>`;
    }).join("") : `<p class="muted">${q ? `No song matches “${esc(q)}”.` : "No songs here yet."}</p>`;
    const n = songs.length;
    el.querySelector("[data-count]").textContent = q ? `${n} match${n === 1 ? "" : "es"}` : "";
  }

  async function drawList() {
    const r = await ctx.call(`songs${filter ? `?status=${encodeURIComponent(filter)}` : ""}`);
    data = r;
    const total = Object.values(r.counts).reduce((a, b) => a + b, 0);
    const chip = (k, n) => `<button class="chip" data-filter="${k}" aria-pressed="${filter === k}">${esc(k ? LABEL[k] || k : "All")} <span class="num">${n}</span></button>`;
    el.innerHTML = `
      <div class="lyr-filters">${chip("", total)}${Object.entries(r.counts).sort().map(([k, n]) => chip(k, n)).join("")}
        <span style="flex:1"></span><button data-backfill>${icon("sync")}Look up songs now</button></div>
      <label class="lyr-search">${icon("search")}<input type="search" data-q placeholder="Search songs or artists…" aria-label="Search songs" autocomplete="off" value="${esc(q)}"><span class="faint" data-count style="font-size:12px"></span></label>
      <div data-groups></div>
      ${r.total > r.songs.length ? `<p class="faint">Showing ${r.songs.length} of ${r.total}.</p>` : ""}
      <div data-editor></div>`;
    drawGroups();
    if (editing) drawEditor();
  }

  el.addEventListener("input", (e) => {
    if (!e.target.matches("[data-q]")) return;
    q = e.target.value.trim();
    drawGroups();
  });
  el.addEventListener("toggle", (e) => {
    const d = e.target;
    if (!d.matches?.(".lyr-group") || q) return;
    if (d.open) openGroups.add(d.dataset.group); else openGroups.delete(d.dataset.group);
  }, true);
  const onKey = (e) => {
    if (e.key !== "/" || e.target.closest?.("input, textarea, select") || !el.isConnected) return;
    e.preventDefault();
    el.querySelector("[data-q]")?.focus();
  };
  document.addEventListener("keydown", onKey);

  function drawEditor() {
    const box = el.querySelector("[data-editor]");
    if (!box || !editing) return;
    const d = editing.data;
    const src = d.source;
    const canEdit = d.lines.length && d.song.managed;
    box.innerHTML = `<div class="lyr-ed">
      <div class="spread"><div><b>${esc(d.song.artist)} – ${esc(d.song.title)}</b>
        <div class="faint" style="font-size:12px">${esc(LABEL[d.status] || d.status)}${d.confidence != null ? ` · fit ×${d.confidence}` : ""}${src ? ` · LRCLIB: ${esc(src.artist || "")} – ${esc(src.title || "")}${src.duration ? ` (${mmss(src.duration).replace(/\.\d+$/, "")})` : ""}` : ""}${d.written.length ? ` · saved as ${esc(d.written.join(" + "))}` : ""}</div></div>
        <button class="ghost icon-only" data-close aria-label="Close">${icon("x")}</button></div>
      <audio controls preload="none" src="${esc(ctx.audioUrl(d.song.id))}"></audio>
      ${canEdit ? `<div class="lyr-ctl">
        <div class="grp">Shift <button data-shift="-0.1" aria-label="0.1 s earlier">−</button><span class="num" data-v="shift"></span><button data-shift="0.1" aria-label="0.1 s later">+</button></div>
        <div class="grp">Stretch <button data-stretch="-0.001" aria-label="0.1 % faster">−</button><span class="num" data-v="stretch"></span><button data-stretch="0.001" aria-label="0.1 % slower">+</button></div>
        <button class="primary" data-save>${icon("check")}Save timing</button></div>` : ""}
      ${d.lines.length ? `<div class="lyr-lines" data-lines></div>`
        : d.plain ? `<pre style="white-space:pre-wrap;max-height:340px;overflow:auto">${esc(d.plain)}</pre>`
        : '<p class="muted">LRCLIB has no lyrics for this song.</p>'}
      <div class="row" style="margin-top:10px"><button data-fetch>${icon("sync")}Fetch again</button>
        ${d.song.managed ? "" : '<span class="faint" style="font-size:12px">Your own file: plsync never changes it.</span>'}</div></div>`;
    drawLines();
    const audio = box.querySelector("audio");
    const tick = () => { highlight(audio.currentTime); raf = audio.paused ? 0 : requestAnimationFrame(tick); };
    audio.addEventListener("play", () => { cancelAnimationFrame(raf); raf = requestAnimationFrame(tick); });
    audio.addEventListener("seeked", () => highlight(audio.currentTime));
  }

  function drawLines() {
    const list = el.querySelector("[data-lines]");
    if (!list) return;
    const v = (k) => el.querySelector(`[data-v="${k}"]`);
    if (v("shift")) v("shift").textContent = `${editing.shift >= 0 ? "+" : ""}${editing.shift.toFixed(2)} s`;
    if (v("stretch")) v("stretch").textContent = `${(editing.stretch * 100).toFixed(2)} %`;
    list.innerHTML = timed().map(([t, w], i) => `<div class="lyr-line" data-i="${i}" data-t="${t}"><span class="t">${mmss(t)}</span><span>${esc(w) || "♪"}</span></div>`).join("");
  }

  let current = -1;
  function highlight(now) {
    const rows = el.querySelectorAll(".lyr-line");
    let idx = -1;
    rows.forEach((r, i) => { if (Number(r.dataset.t) <= now + 0.05) idx = i; });
    if (idx === current) return;
    rows[current]?.classList.remove("now");
    current = idx;
    const row = rows[idx];
    if (row) {
      row.classList.add("now");
      const box = row.parentElement;
      box.scrollTop = row.offsetTop - box.offsetTop - box.clientHeight / 3;
    }
  }

  async function open(id) {
    const data = await ctx.call(`song?id=${encodeURIComponent(id)}`);
    editing = { data, shift: data.shift ?? 0, stretch: data.stretch ?? data.ratio ?? 1 };
    current = -1;
    drawEditor();
    el.querySelector("[data-editor]")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  el.addEventListener("click", async (e) => {
    const b = e.target.closest("button, .lyr-line");
    if (!b) return;
    try {
      if (b.dataset.filter !== undefined) { filter = b.dataset.filter; await drawList(); }
      else if (b.dataset.edit) await open(b.dataset.edit);
      else if (b.hasAttribute("data-close")) { editing = null; cancelAnimationFrame(raf); el.querySelector("[data-editor]").innerHTML = ""; }
      else if (b.dataset.shift) { editing.shift = Math.round((editing.shift + Number(b.dataset.shift)) * 100) / 100; current = -1; drawLines(); }
      else if (b.dataset.stretch) { editing.stretch = Math.round((editing.stretch + Number(b.dataset.stretch)) * 100000) / 100000; current = -1; drawLines(); }
      else if (b.classList.contains("lyr-line")) { const a = el.querySelector(".lyr-ed audio"); a.currentTime = Number(b.dataset.t); a.play().catch(() => {}); }
      else if (b.hasAttribute("data-save")) {
        b.disabled = true;
        const data = await ctx.call("save", { method: "POST", body: { id: editing.data.song.id, shift: editing.shift, stretch: editing.stretch } });
        editing.data = data;
        toast("Timing saved to the file");
        await drawList();
      } else if (b.hasAttribute("data-fetch")) {
        b.disabled = true;
        const data = await ctx.call("fetch", { method: "POST", body: { id: editing.data.song.id } });
        editing = { data, shift: data.shift ?? 0, stretch: data.stretch ?? data.ratio ?? 1 };
        toast(`Fetched again: ${LABEL[data.status] || data.status}`);
        await drawList();
      } else if (b.hasAttribute("data-backfill")) {
        await ctx.call("backfill", { method: "POST" });
        toast("Looking up lyrics in the background; this list updates as they come in");
        setTimeout(() => drawList().catch(() => {}), 8000);
      }
    } catch (err) { toast(err.message, "error"); b.disabled = false; }
  });

  drawList().catch((err) => { el.innerHTML = `<p class="muted">${esc(err.message)}</p>`; });
  return () => { cancelAnimationFrame(raf); editing = null; document.removeEventListener("keydown", onKey); };
}
