// C-90, the cassette mascot (vision3 item 14, vision4 item 2). A 48x48
// Aseprite sprite shown at 2x; each mood is one row of the sheet, stepped
// through with CSS steps(4). Moods follow the app: idle, syncing, searching,
// success, error, rant (five quick pokes), plus talk / talk_angry while a
// bubble is typed out and explain while it reads a (?) help text.
//
// Talking: text is typed out letter by letter with a cassette-style blip
// (voice.js); long texts come in pages (click for the next). The bubble stays
// while the pointer or keyboard focus is on it. Theme → Snark level sets what
// it says on its own (Off / Tips only / Full edgy); help is always answered.
//
// Character: it remembers how you treat it (affection, stored on the server),
// greets you by that, and unlocks short lore entries at milestones.
//
// v4.1 (vision5): long texts wait for a click on C-90 (an animated arrow says
// so); the tape has two sides (A: tips and status, B: jokes, lore, sharing);
// while a sync runs it rides in a cassette deck; it now and then loves the song
// that just arrived, and reminds you of unread Soulseek messages in slskd.
//
// Place: on wide screens the free bottom-left corner of the bar; on small
// screens it stays tucked in a tab and pops out for a while when something
// happens. It never covers the bar's controls. "–" tucks it away for good.
import { $, api, esc, getTheme, toast } from "./core.js";
import { openDialog, openMenu } from "./ui.js";
import { showHelp } from "./help.js";
import * as voice from "./voice.js";

const SCALE = 2;
const AUTO_COOLDOWN_MS = 90_000;   // automatic lines at most this often
const TIP_EVERY_MS = 6 * 60_000;   // a tip now and then while idle
const BUBBLE_MS = 9_000;
const POKES = 5;
const POKE_WINDOW_MS = 3_000;
const HOLD = { success: 8_000, error: 15_000, rant: 4_000 };
const POP_MS = 12_000;             // small screens: how long it stays out
const PAGE_CHARS = 120;
const PAGE_WAIT_MS = 60_000;      // a page waiting for a click hides after this
const LOVE_EVERY = 6;              // "I love this song" after about 1 in 6 downloads
const LOVE_COOLDOWN_MS = 4 * 60_000;
const MSG_POLL_MS = 10 * 60_000;   // unread slskd messages
const MSG_REMIND_MS = 75 * 60_000; // a gentle "check slskd" now and then
const FLIP_MS = 340;
const CPS = 34;                    // typing speed, characters per second

let meta = null;
let lines = {};
let el = null;
let base = "idle";        // from the sync progress
let temp = null;          // { mood, until }
let speaking = null;      // the talking pose while text is typed out
let lastAuto = 0;
let lastTip = Date.now();
let bubbleTimer = null;
let bubbleHeld = false;   // pointer or keyboard focus is on the bubble
let bubbleSticky = false; // has buttons: stays until dismissed
let pokes = [];
let progress = {};
let pref = null;          // "min" after the "–" button, "open" after the tab
let tuckTimer = null;
let forcedOut = false;    // brought out by a (?) while tucked
let state = null;         // server-side character state
let greeted = false;
let talk = null;          // the bubble being typed: { seq, pages, page, typing, finish }
let seq = 0;
let flipping = null;      // "fwd" | "back" while the tape turns over
let lastLoved = 0;
let lastActivity = "";
let unread = null;        // { unread, url } from slskd
let lastRemind = Date.now();
let deckMeta = null;

const snark = () => getTheme("snark") || "full";
const motionOff = () => getTheme("motion") === "reduced";
const mood = () => speaking || (temp && Date.now() < temp.until ? temp.mood : base);
const side = () => (state?.state?.side === "B" ? "B" : "A");

function pick(context, sub = null) {
  const level = snark();
  if (level === "off") return null;
  const set = sub ? (lines[context] || {})[sub] : lines[context] || {};
  const pool = Array.isArray(set) ? set : [...(set?.calm || []), ...(level === "full" ? set?.edgy || [] : [])];
  return pool.length ? pool[Math.floor(Math.random() * pool.length)] : null;
}

function render() {
  const m = mood();
  const name = flipping ? "flip" : side() === "B" && meta.tags[`${m}_b`] ? `${m}_b` : m;
  const tag = meta.tags[name] || meta.tags.idle;
  const s = el.querySelector(".m-frames");
  s.style.setProperty("--row", tag.row);
  s.style.setProperty("--fps", tag.fps);
  s.style.setProperty("--n", tag.frames);
  s.dataset.dir = flipping === "back" ? "reverse" : "normal";
  if (flipping) { s.style.animation = "none"; void s.offsetWidth; s.style.animation = ""; }  // from the first frame
  el.dataset.mood = m;
  el.dataset.side = side();
  drawDeck();
  el.querySelector(".m-sprite").setAttribute("aria-label",
    m === "error" ? "C-90: something failed, click for help" : "C-90, the mascot: click to talk");
}

function setTemp(m) {
  temp = { mood: m, until: Date.now() + HOLD[m] };
  popOut(Math.max(POP_MS, HOLD[m]));
  render();
  setTimeout(render, HOLD[m] + 50);
}

// ---- the speech bubble -------------------------------------------------------------

function hideBubble() {
  bubbleHeld = false;
  if (talk) { talk.seq = -1; talk = null; }
  if (speaking) { speaking = null; render(); }
  el.querySelector(".m-bubble").hidden = true;
  clearTimeout(bubbleTimer);
  if (forcedOut) {
    forcedOut = false;
    if (pref === "min" || el.dataset.place === "perch") tuck(true);
  }
}

// Hide after `ms`, but never while the bubble is being read (pointer or focus on it).
function armBubble(ms) {
  clearTimeout(bubbleTimer);
  if (bubbleSticky) return;
  bubbleTimer = setTimeout(() => { if (!bubbleHeld) hideBubble(); }, ms);
}

// Split into pages at sentence ends, each at most PAGE_CHARS long. A
// sentence longer than a page is split at a comma, else between words, so a
// page never cuts a word (vision5: long lines were cut off mid-sentence).
function splitLong(sentence) {
  const out = [];
  let rest = sentence;
  while (rest.length > PAGE_CHARS) {
    const head = rest.slice(0, PAGE_CHARS);
    let cut = Math.max(head.lastIndexOf(", "), head.lastIndexOf("; "), head.lastIndexOf(": "), head.lastIndexOf(" – "));
    cut = cut > PAGE_CHARS * 0.45 ? cut + 1 : head.lastIndexOf(" ");
    if (cut <= 0) cut = PAGE_CHARS;
    out.push(`${rest.slice(0, cut).trim()}…`);
    rest = rest.slice(cut).trim();
  }
  if (rest) out.push(rest);
  return out;
}
export function paginate(text) {
  const parts = (text.match(/[^.!?…]+[.!?…]+["”’)]*\s*|[^.!?…]+$/g) || [text]).flatMap((p) => splitLong(p.trim()).map((x) => `${x} `));
  const pages = [];
  let cur = "";
  for (const p of parts) {
    if (cur && (cur + p).length > PAGE_CHARS) { pages.push(cur.trim()); cur = ""; }
    cur += p;
  }
  if (cur.trim()) pages.push(cur.trim());
  return pages;
}

function typePage(t) {
  const textEl = el.querySelector(".m-text");
  const more = el.querySelector(".m-more");
  const page = t.pages[t.page];
  more.hidden = true;
  const talkMood = t.mood;
  const voiceMood = { talk_angry: "rant", explain: "explain" }[talkMood] || (temp?.mood ?? base);
  const done = () => {
    if (t.seq !== seq) return;
    t.typing = false;
    textEl.textContent = page;
    voice.end(voiceMood);
    const last = t.page >= t.pages.length - 1;
    more.hidden = last;
    if (last) {
      speaking = null;
      render();
      armBubble(Math.max(BUBBLE_MS, t.full.length * 55));
    } else {
      // More to come: wait for a click on C-90 (or the bubble), however long
      // the reader needs; the arrow shows it. Only an abandoned bubble hides.
      speaking = null;
      render();
      armBubble(PAGE_WAIT_MS);
    }
  };
  t.finish = done;
  speaking = talkMood;
  render();
  if (motionOff()) { textEl.textContent = page; voice.begin(voiceMood); done(); return; }
  t.typing = true;
  textEl.textContent = "";
  voice.begin(voiceMood);
  const rate = voice.moodRate(voiceMood);
  let i = 0;
  const step = () => {
    if (t.seq !== seq || !t.typing) return;
    if (i >= page.length) { done(); return; }
    const ch = page[i++];
    textEl.textContent = page.slice(0, i);
    voice.blip(ch, voiceMood);
    const pause = /[.!?…]/.test(ch) ? 260 : /[,;:]/.test(ch) ? 110 : 0;
    setTimeout(step, 1000 / (CPS * rate) + pause);
  };
  step();
}

function nextPage(t) {
  clearTimeout(t.next);
  if (t.page < t.pages.length - 1) { t.page += 1; typePage(t); }
}

// Say something. `title` puts a heading over it (help), `talkMood` picks the pose.
function say(text, { actions = [], sticky = false, title = "", talkMood = null, force = false } = {}) {
  if (!text || (el.dataset.min === "true" && !force)) return false;
  const b = el.querySelector(".m-bubble");
  b.innerHTML = `<div class="m-name">${esc(title || lines.name || "C-90")}</div><p class="m-text" aria-live="polite"></p>
    <span class="m-more" hidden><span class="m-next" aria-hidden="true"></span><span class="m-more-t">click me</span></span>
    ${actions.length ? `<div class="m-actions">${actions.map((a, i) => `<button class="chip" data-act="${i}">${esc(a.label)}</button>`).join("")}</div>` : ""}
    <button class="m-close" aria-label="Dismiss">×</button>`;
  b.hidden = false;
  b.querySelector(".m-close").onclick = (e) => { e.stopPropagation(); hideBubble(); };
  b.querySelectorAll("[data-act]").forEach((btn) => {
    btn.onclick = (e) => { e.stopPropagation(); hideBubble(); actions[Number(btn.dataset.act)].run(); };
  });
  bubbleSticky = sticky;
  clearTimeout(bubbleTimer);
  seq += 1;
  talk = { seq, pages: paginate(text), page: 0, full: text, help: talkMood === "explain",
    mood: talkMood || (mood() === "rant" ? "talk_angry" : "talk") };
  typePage(talk);
  // UI plugins can listen (a second mascot answering, say). Help texts are not shared.
  if (talkMood !== "explain") document.dispatchEvent(new CustomEvent("c90said", { detail: { text, title } }));
  return true;
}

// Vision 9: C-90 against leeching. The server decides when (at most once a day,
// only while you take far more than you give); from the third time on the bubble
// offers "Don't show again". It shows even with Snark Off: it's about the network.
const PROTEST_MS = 15_000;
let ready = false;        // start() finished: sprites and lines are loaded
let pendingLeech = null;  // a protest that arrived before that
function leechProtest(detail) {
  if (!detail?.text) return;
  if (!ready) { pendingLeech = detail; return; }
  window.plsyncPendingLeech = null;
  if (el.dataset.protest === "true") return;
  el.dataset.protest = "true";
  const sign = document.createElement("div");
  sign.className = "m-sign";
  sign.setAttribute("aria-hidden", "true");
  sign.innerHTML = "<span>SHARE</span><span>BACK!</span>";
  el.appendChild(sign);
  temp = { mood: "rant", until: Date.now() + PROTEST_MS };
  forcedOut = el.dataset.min === "true";
  popOut(PROTEST_MS);
  render();
  api("/api/mascot/event", { method: "POST", body: { kind: "leech_seen" } }).catch(() => {});
  const actions = [{ label: "Show me how to share", run: () => { location.hash = "#/settings?jump=g-sharing"; } }];
  if (detail.can_silence) actions.push({ label: "Don't show again", run: () => {
    api("/api/mascot/event", { method: "POST", body: { kind: "leech_off" } })
      .then(() => toast("C-90 keeps its protest to itself from now on. The network still needs you.")).catch(() => {});
  } });
  say(detail.text, { actions, sticky: true, title: "C-90 · on strike", talkMood: "talk_angry", force: true });
  setTimeout(() => { el.dataset.protest = ""; sign.remove(); render(); }, PROTEST_MS);
}
document.addEventListener("c90:leech", (e) => leechProtest(e.detail));

// Unprompted lines: rare, never while tucked away or in a background tab.
function sayAuto(context, sub = null) {
  if (document.hidden || Date.now() - lastAuto < AUTO_COOLDOWN_MS) return;
  const text = pick(context, sub);
  if (!text) return;
  lastAuto = Date.now();
  say(text);
}

// A (?) was pressed: always answered, whatever the snark level.
function explain(title, text) {
  if (!el || el.hidden) return false;
  if (el.dataset.min === "true") { forcedOut = true; tuck(false); }
  clearTimeout(tuckTimer);
  say(text, { title, talkMood: "explain", force: true });
  event("help");
  return true;
}

// ---- character state (server) ---------------------------------------------------------

async function loadState() {
  try { state = await api("/api/mascot"); } catch { state = null; }
}

async function event(kind) {
  try {
    const r = await api("/api/mascot/event", { method: "POST", body: { kind } });
    state = { ...state, ...r };
    for (const id of r.new_lore || []) unlockNotice(id);
  } catch { /* the character is a nicety */ }
}

// Lore unlocks: the server checks the milestones (the same "when" rules as
// mascot-lines.json) and says what is new.
const checkLore = () => event("check");

function unlockNotice(id) {
  const l = (lines.lore || []).find((x) => x.id === id);
  if (l && id !== "side_a") toast(`C-90 unlocked a memory: “${l.title}” (click C-90 → Lore)`);
}

function affectionLevel() {
  const a = state?.state?.affection ?? 0;
  return a < 0 ? "cold" : a < 30 ? "neutral" : a < 70 ? "warm" : "bestie";
}

function showLore() {
  const have = new Set(state?.state?.unlocked || []);
  const all = lines.lore || [];
  const got = all.filter((l) => have.has(l.id));
  openDialog({
    eyebrow: "C-90's memories", title: `${got.length} of ${all.length} unlocked`, submit: "Close", cancel: "Back",
    body: `<div class="lore">${all.map((l) => have.has(l.id)
      ? `<div class="lore-item"><b>${esc(l.title)}</b><p>${esc(l.text)}</p></div>`
      : `<div class="lore-item locked"><b>???</b><p>${esc(loreHint(l))}</p></div>`).join("")}</div>`,
    onSubmit: () => undefined,
  });
}

function loreHint(l) {
  const [k, v] = Object.entries(l.when || {})[0] || [];
  return { syncs: "After a sync.", songs: `At ${v} songs.`, upgrades: "When a better copy replaces a worse one.",
    weekly: "With a weekly playlist.", discovery: "With a Discovery playlist.", days: `After ${v} days together.`,
    rants: "If you keep poking.", helps: "If you ask enough questions." }[k] || "Keep going.";
}

async function shareTalk() {
  let r = null;
  try { r = await api("/api/slskd/shares"); } catch { /* unknown */ }
  const kind = !r || r.files == null ? "unknown" : r.files > 0 ? "some" : "none";
  const set = (lines.share || {})[kind] || [];
  const text = (set[Math.floor(Math.random() * set.length)] || "")
    .replace("{files}", r?.files?.toLocaleString() ?? "?").replace("{dirs}", r?.directories?.toLocaleString() ?? "?");
  say(text, { force: true });
}

// ---- v4.1: the two sides of the tape ----------------------------------------------------

// Turn the tape over: a quick squeeze to its edge, then the other side.
async function flipTape() {
  if (flipping) return;
  const toB = side() === "A";
  hideBubble();
  flipping = toB ? "fwd" : "back";
  render();
  await new Promise((r) => setTimeout(r, motionOff() ? 0 : FLIP_MS));
  state = { ...(state || {}), state: { ...(state?.state || {}), side: toB ? "B" : "A" } };
  flipping = null;
  render();
  event("flip");
  say(pickAny("sides", toB ? "B" : "A") || (toB ? "Side B." : "Side A."), { force: true });
}

// What C-90 says on its own depends on the side: A is useful, B is fun.
function sideContext(m) {
  if (side() === "A") return m === "idle" ? (Math.random() < 0.7 ? "tip" : "idle") : m;
  if (m !== "idle") return m;
  return ["idle", "sharing", "sharing", "rant"][Math.floor(Math.random() * 4)];
}

// "Tell me something about sharing" (menu, the Home button).
function sharingTalk() {
  if (el.dataset.min === "true") { forcedOut = true; tuck(false); }
  say(pickAny("sharing") || "Sharing is caring.", { force: true, title: "C-90 on sharing" });
}

// Like pick(), but for something the user asked for: answered even with Snark Off.
function pickAny(context, sub = null) {
  const set = sub ? (lines[context] || {})[sub] : lines[context] || {};
  const pool = Array.isArray(set) ? set : [...(set?.calm || []), ...(snark() === "full" ? set?.edgy || [] : [])];
  return pool.length ? pool[Math.floor(Math.random() * pool.length)] : null;
}

// ---- v4.1: unread Soulseek messages in slskd --------------------------------------------

const slskdUrl = () => unread?.url || `${location.protocol}//${location.hostname}:5030`;

async function checkMessages(remind = false) {
  let r = null;
  try { r = await api("/api/slskd/messages"); } catch { return; }
  const before = unread?.unread ?? 0;
  unread = r;
  if (r.unread && r.unread > before) {
    const text = (pickAny("messages", "unread") || "Check on slskd! You have {n} unread message{s}.")
      .replace("{n}", String(r.unread)).replace("{s}", r.unread === 1 ? "" : "s");
    if (snark() !== "off" && !document.hidden) {
      say(text, { force: true, actions: [{ label: "Open slskd", run: () => window.open(slskdUrl(), "_blank", "noopener") }] });
      popOut();
    }
  } else if (remind && Date.now() - lastRemind > MSG_REMIND_MS && mood() === "idle") {
    lastRemind = Date.now();
    sayAuto("messages", "reminder");
  }
}

// ---- v4.1: the cassette deck (C-90 rides in it while a sync runs) -----------------------

function drawDeck() {
  const d = el?.querySelector(".m-deck");
  if (!d || !deckMeta) return;
  const room = el.dataset.place === "corner" && el.dataset.min !== "true";
  const want = room && progress.running ? "in" : "out";
  if (d.dataset.state === want) return;
  d.dataset.state = want;
  el.dataset.deck = want === "in" ? "in" : (base === "idle" && temp?.mood === "error" ? "eject" : "out");
}

function deckClick() {
  const p = progress;
  const what = p.current ? `Now: ${p.current}` : "Rewinding…";
  const count = p.total ? ` (${p.done}/${p.total})` : "";
  say(`${what}${count}`, { force: true, title: "C-90 deck" });
}

// ---- v4.1: a song just arrived ---------------------------------------------------------

function maybeLove(p) {
  const acts = p.activity || [];
  if (!acts.length) return;
  const newest = acts[acts.length - 1];
  const key = `${newest.at}|${newest.msg}`;
  if (!lastActivity) { lastActivity = key; return; }  // nothing new on the first look
  if (key === lastActivity) return;
  const fresh = [];
  for (let i = acts.length - 1; i >= 0 && `${acts[i].at}|${acts[i].msg}` !== lastActivity; i--) fresh.push(acts[i]);
  lastActivity = key;
  const got = fresh.map((a) => /^✓ (.+?) \(/.exec(a.msg || "")).find(Boolean);
  if (!got || Date.now() - lastLoved < LOVE_COOLDOWN_MS || Math.random() * LOVE_EVERY >= 1) return;
  if (snark() === "off" || document.hidden || el.dataset.min === "true" || talk) return;
  const [artist, song] = got[1].includes(" – ") ? got[1].split(" – ") : ["", got[1]];
  const set = (lines.loved || []).filter((l) => artist || !l.includes("{artist}"));
  const line = set[Math.floor(Math.random() * set.length)];
  if (!line) return;
  lastLoved = Date.now();
  setTemp("success");
  say(line.replace("{song}", song.trim()).replace("{artist}", artist.trim()));
}

function openC90Menu(anchor) {
  openMenu(anchor, [
    { id: "talk", label: "Talk", icon: "discover" },
    { id: "flip", label: `Flip the tape (now Side ${side()})`, icon: "sync",
      hint: side() === "A" ? "Side B: jokes, stories, sharing" : "Side A: tips and status" },
    { id: "sharing", label: "Tell me something about sharing", icon: "playlist" },
    { id: "lore", label: `Lore (${(state?.state?.unlocked || []).length}/${(lines.lore || []).length})`, icon: "logs" },
    { id: "help", label: "What's on this page?", icon: "search" },
    { id: "share", label: "Am I sharing on Soulseek?", icon: "playlist" },
    { id: "messages", label: "Any Soulseek messages?", icon: "review" },
    "-",
    { id: "hide", label: "Hide C-90", icon: "x" },
  ], (id) => {
    if (id === "talk") greetOrQuip(true);
    else if (id === "flip") flipTape();
    else if (id === "sharing") sharingTalk();
    else if (id === "messages") {
      const had = unread?.unread ?? 0;
      checkMessages().then(() => {
        if (unread?.unread && unread.unread > had) return;  // already said
        const n = unread?.unread;
        say(n ? `${n} unread message${n === 1 ? "" : "s"} in slskd.` : n === 0
          ? "No unread messages in slskd. Peers are quiet today." : "I can't reach slskd's messages right now.",
        { force: true, actions: [{ label: "Open slskd", run: () => window.open(slskdUrl(), "_blank", "noopener") }] });
      });
    }
    else if (id === "lore") showLore();
    else if (id === "help") {
      const q = document.querySelector('.help-q[data-help^="page."]');
      if (q) showHelp(q.dataset.help, q);
      else say("This page has no explanation yet. Press any ? you see.", { force: true });
    } else if (id === "share") shareTalk();
    else if (id === "hide") { setPref("min"); tuck(true); }
  });
}

// ---- clicks ------------------------------------------------------------------------

const ERROR_ACTIONS = [
  { label: "Show failed songs", run: () => { location.hash = "#/review?view=missing"; } },
  { label: "Open logs", run: () => { location.hash = "#/logs"; } },
  { label: "Retry them", run: async () => {
    try {
      const r = await api("/api/attention/retry-failed", { method: "POST" });
      await api("/sync", { method: "POST" }).catch(() => null);  // already running is fine
      document.dispatchEvent(new CustomEvent("syncrequested"));
      toast(r.message || "Retrying the failed songs");
    } catch (err) { toast(err.message, "error"); }
  } },
];

function greetOrQuip(forceTalk = false) {
  if (!greeted && state) {
    greeted = true;
    const g = pick("greet", affectionLevel()) || (lines.greet?.neutral || [])[0];
    if (say(g, { force: forceTalk })) return;
  }
  const m = mood();
  const context = m === "explain" ? "tip" : sideContext(m);
  say(pick(context) || pick("tip") || "Press any ? and I'll explain it.", { force: forceTalk });
}

function onClick() {
  if (talk?.typing) { talk.finish(); return; }  // a click finishes the sentence
  if (talk && talk.page < talk.pages.length - 1) { nextPage(talk); return; }
  const now = Date.now();
  pokes = pokes.filter((t) => now - t < POKE_WINDOW_MS).concat(now);
  el.classList.remove("poked");
  void el.offsetWidth;  // restart the little shake
  el.classList.add("poked");
  if (pokes.length >= POKES) {
    pokes = [];
    setTemp("rant");
    say(pick("rant"), { talkMood: "talk_angry" });
    event("rant");
    return;
  }
  event(pokes.length >= 3 ? "poke" : "pet");
  if (mood() === "error") {
    say(pick("error") || "Something failed.", { actions: ERROR_ACTIONS, sticky: true });
    return;
  }
  greetOrQuip();
}

function hoverHint() {
  if (snark() === "off" || !el.querySelector(".m-bubble").hidden) return;
  const m = mood();
  const p = progress;
  const text = m === "error" ? "Something failed. Click me for help."
    : m === "syncing" || m === "searching" ? `Syncing${p.total ? ` ${p.done}/${p.total}` : ""}. Click me for a quip.`
      : m === "rant" ? "…" : "Click me to talk. Right-click for more.";
  say(text);
}

// Pixel confetti when a sync brings new songs (Motion: Full only).
function confetti() {
  if (getTheme("motion") !== "full" || el.dataset.min === "true") return;
  const r = el.querySelector(".m-sprite").getBoundingClientRect();
  const box = document.createElement("div");
  box.className = "confetti";
  box.style.left = `${r.left + r.width / 2}px`;
  box.style.top = `${r.top + 10}px`;
  for (let i = 0; i < 24; i++) {
    const p = document.createElement("i");
    p.style.setProperty("--dx", `${Math.round((Math.random() - 0.3) * 260)}px`);
    p.style.setProperty("--dy", `${Math.round(-60 - Math.random() * 160)}px`);
    p.style.setProperty("--c", `var(--${["primary", "chart-2", "chart-3", "chart-4"][i % 4]}, var(--primary))`);
    p.style.animationDelay = `${Math.random() * 120}ms`;
    box.append(p);
  }
  document.body.append(box);
  setTimeout(() => box.remove(), 1600);
}

function onProgress(e) {
  const p = e.detail || {};
  const was = progress.running;
  progress = p;
  if (p.running) maybeLove(p);
  if (p.running) drawDeck();
  const d = p.download;
  const next = !p.running ? "idle"
    : (p.phase === "downloading" && d && (d.phase === "searching" || d.phase === "queued")) ? "searching" : "syncing";
  if (next !== base) {
    const started = !was && p.running;
    base = next;
    render();
    if (started) { popOut(); sayAuto("syncing"); drawDeck(); }
    else if (next === "searching") sayAuto("searching");
  }
  if (was && !p.running) {  // a sync just ended: how did it go?
    const s = p.summary || "";
    const n = (re) => Number((s.match(re) || [])[1] || 0);
    const downloaded = n(/(\d+) downloaded/);
    const failed = n(/(\d+) failed/);
    if (!p.stopped && (/downloads waited|downloads paused|error/i.test(s) || (failed && !downloaded))) {
      setTemp("error");
      sayAuto("error");
    } else if (downloaded) {
      setTemp("success");
      sayAuto("success");
      confetti();
    }
    loadState().then(checkLore);
    drawDeck();
  }
}

// ---- place ---------------------------------------------------------------------------

function layout() {
  // In the bar's bottom-left corner when that space is free; otherwise just
  // above the bar, tucked away (it never covers the bar's own buttons).
  const size = meta.frameWidth * SCALE;
  const first = [$("#drawer-toggle"), $(".dock")].find((x) => x && x.offsetParent !== null);
  const free = first ? first.getBoundingClientRect().left : 0;
  const place = free >= size + 16 ? "corner" : "perch";
  if (place === el.dataset.place) return;
  el.dataset.place = place;
  tuck(pref === "min" || place === "perch");
}

function tuck(min) {
  el.dataset.min = String(min);
  clearTimeout(tuckTimer);
  if (min && !forcedOut) {
    el.querySelector(".m-bubble").hidden = true;
    if (talk) { talk.seq = -1; talk = null; }
    speaking = null;
  }
}

// Small screens: come out for a while, then tuck away again unless the
// pointer is on it. Nothing happens after the "–" button.
function popOut(ms = POP_MS) {
  if (el.dataset.place !== "perch" || pref === "min") return;
  tuck(false);
  tuckTimer = setTimeout(function again() {
    if (el.matches(":hover, :focus-within") || talk) { tuckTimer = setTimeout(again, 3_000); return; }
    tuck(true);
  }, ms);
}

function setPref(value) {
  pref = value;
  try { localStorage.setItem("ss.mascot", value); } catch { /* private mode */ }
}

export async function start() {
  el = $("#mascot");
  if (!el) return;
  try {
    [meta, lines] = await Promise.all([
      fetch("/static/sprites/mascot.json", { credentials: "same-origin" }).then((r) => r.json()),
      fetch("/static/js/mascot-lines.json", { credentials: "same-origin" }).then((r) => r.json()),
    ]);
  } catch { return; }  // no sprite: no mascot
  const sheetW = meta.frameWidth * meta.columns * SCALE;
  const rows = Object.keys(meta.tags).length;
  el.style.setProperty("--m-size", `${meta.frameWidth * SCALE}px`);
  el.style.setProperty("--m-sheet", `url('/static/sprites/${meta.sheet}')`);
  el.style.setProperty("--m-sheet-size", `${sheetW}px ${meta.frameHeight * rows * SCALE}px`);
  try { pref = localStorage.getItem("ss.mascot") === "min" ? "min" : null; } catch { /* */ }
  layout();
  el.hidden = false;
  render();
  window.plsyncMascot = {
    explain, sharing: () => sharingTalk(), flip: () => flipTape(),
    // for UI plugins: C-90 says something (not when tucked away or Snark is Off)
    say: (text) => snark() !== "off" && !talk?.typing && say(String(text || "").slice(0, 400)),
    side, mood,
  };
  ready = true;
  const early = pendingLeech || window.plsyncPendingLeech;
  if (early) { pendingLeech = null; setTimeout(() => leechProtest(early), 1200); }
  try { deckMeta = await fetch("/static/sprites/deck.json", { credentials: "same-origin" }).then((r) => r.json()); } catch { deckMeta = null; }
  if (deckMeta) {
    const deck = document.createElement("button");
    deck.type = "button";
    deck.className = "m-deck";
    deck.dataset.state = "out";
    deck.setAttribute("aria-label", "C-90's cassette deck: what is playing now");
    deck.style.setProperty("--d-w", `${deckMeta.frameWidth * SCALE}px`);
    deck.style.setProperty("--d-h", `${deckMeta.frameHeight * SCALE}px`);
    deck.style.setProperty("--d-n", deckMeta.frames);
    deck.style.setProperty("--d-fps", deckMeta.fps);
    deck.addEventListener("click", deckClick);
    el.prepend(deck);
  }

  const bubble = el.querySelector(".m-bubble");
  const hold = () => { bubbleHeld = true; clearTimeout(bubbleTimer); };
  const release = () => {
    bubbleHeld = false;
    if (bubble.hidden) return;
    if (talk && talk.page < talk.pages.length - 1) armBubble(PAGE_WAIT_MS);
    else if (!talk?.typing) armBubble(3_000);
  };
  bubble.addEventListener("pointerenter", hold);
  bubble.addEventListener("pointerleave", release);
  // (release no longer turns the page: the next page waits for a click)
  bubble.addEventListener("focusin", hold);
  bubble.addEventListener("focusout", (e) => { if (!bubble.contains(e.relatedTarget)) release(); });
  bubble.addEventListener("click", (e) => {  // click the text: finish it, or the next page
    if (e.target.closest("button")) return;
    if (talk?.typing) talk.finish();
    else if (talk && talk.page < talk.pages.length - 1) nextPage(talk);
  });
  const sprite = el.querySelector(".m-sprite");
  sprite.addEventListener("click", onClick);
  sprite.addEventListener("pointerenter", hoverHint);
  sprite.addEventListener("contextmenu", (e) => { e.preventDefault(); openC90Menu(sprite); });
  el.querySelector(".m-menu").addEventListener("click", (e) => openC90Menu(e.currentTarget));
  el.querySelector(".m-min").addEventListener("click", () => { setPref("min"); tuck(true); });
  el.querySelector(".m-tab").addEventListener("click", () => {
    setPref("open");
    if (el.dataset.place === "perch") popOut(POP_MS * 2); else tuck(false);
    greetOrQuip(true);
  });
  document.addEventListener("syncprogress", onProgress);
  // The Wrapped page hands over its numbers; C-90 picks a line it can fill in.
  document.addEventListener("c90wrapped", (e) => {
    if (snark() === "off") return;
    const facts = e.detail || {};
    const set = ((lines.wrapped || {})[snark() === "full" ? "edgy" : "calm"] || [])
      .filter((l) => [...l.matchAll(/\{(\w+)\}/g)].every((m) => facts[m[1]] != null && facts[m[1]] !== ""));
    if (!set.length) return;
    const line = set[Math.floor(Math.random() * set.length)].replace(/\{(\w+)\}/g, (_, k) => String(facts[k]));
    say(line, { title: "Wrapped" });
  });
  document.addEventListener("toast", (e) => { if (e.detail?.kind === "error" && mood() !== "rant") setTemp("error"); });
  document.addEventListener("themechange", () => { if (snark() === "off" && !talk?.help) hideBubble(); });
  addEventListener("resize", () => { layout(); drawDeck(); });
  el.querySelector(".m-side")?.addEventListener("click", (e) => { e.stopPropagation(); flipTape(); });
  setTimeout(() => checkMessages(), 20_000);
  setInterval(() => checkMessages(true), MSG_POLL_MS);
  setInterval(() => {  // an occasional tip while nothing happens
    if (mood() === "idle" && Date.now() - lastTip > TIP_EVERY_MS) {
      lastTip = Date.now();
      sayAuto("tip");
    }
  }, 30_000);
  await loadState();
  await checkLore();
}
