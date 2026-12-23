// Disc, the CD mascot: a plsync UI plugin (static/ui.js). Read this file as the
// worked example in the plugin guide (docs/plugins.md, "A plugin on every page").
//
// Disc lives on the right edge: a CD tower, a tall wall-mounted six-disc player
// with a glass front, and Disc itself. While plsync syncs, Disc flies into the
// player's free slot and spins; afterwards it goes back to the tower. Click it
// and it talks; now and then it chats with C-90.

const SIZES = { large: 2, small: 1 };
const REPLY_CHANCE = 0.3;
const REPLY_COOLDOWN_MS = 90_000;

export default async function start(host) {
  const [cd, player, tower, lines] = await Promise.all(
    ["cd.json", "player.json", "tower.json", "lines.json"].map((f) => fetch(host.asset(f), { credentials: "same-origin" }).then((r) => r.json())));
  const css = document.createElement("style");
  css.textContent = STYLE;
  document.head.append(css);

  const root = document.createElement("div");
  root.className = "cdm";
  root.innerHTML = `
    <span class="cdm-tower" role="img" aria-label="A CD tower"></span>
    <span class="cdm-player" role="img" aria-label="A wall-mounted six-disc CD player"></span>
    <button type="button" class="cdm-disc" aria-label="Disc, the CD mascot: click to talk"><span class="cdm-frames"></span></button>
    <div class="cdm-bubble card chrome" role="status" aria-live="polite" hidden></div>
    <button type="button" class="cdm-min" aria-label="Hide Disc" title="Hide Disc">–</button>`;
  host.layer.append(root);
  const disc = root.querySelector(".cdm-disc");
  const frames = root.querySelector(".cdm-frames");
  const bubble = root.querySelector(".cdm-bubble");

  let scale = 2;
  let mood = "idle";
  let place = "tower";
  let bubbleTimer = null;
  let lastReply = 0;
  let lastChat = Date.now();
  let hidden = false;
  try { hidden = localStorage.getItem("ss.cdm") === "min"; } catch { /* private mode */ }

  const pick = (list) => list[Math.floor(Math.random() * list.length)];
  const reduced = () => host.motion() === "reduced";

  // ---- layout: sizes in screen pixels, from the sprites' own sizes ----------------------
  function layout() {
    const want = host.settings.size || "auto";
    // It lives in the free margin right of the page, so only where there is one.
    scale = SIZES[want] || (innerWidth >= 1760 ? 2 : innerWidth >= 1400 ? 1 : 0);
    root.hidden = hidden || scale === 0;
    root.dataset.min = String(hidden);
    if (!scale) return;
    const s = (n) => `${n * scale}px`;
    root.style.setProperty("--cd", s(cd.frameWidth));
    root.style.setProperty("--pw", s(player.frameWidth));
    root.style.setProperty("--ph", s(player.frameHeight));
    root.style.setProperty("--tw", s(tower.frameWidth));
    root.style.setProperty("--th", s(tower.frameHeight));
    for (const [cls, meta] of [[".cdm-frames", cd], [".cdm-player", player], [".cdm-tower", tower]]) {
      const el = root.querySelector(cls);
      const rows = Object.keys(meta.tags).length;
      el.style.backgroundImage = `url('${host.asset(meta.sheet)}')`;
      el.style.backgroundSize = `${meta.frameWidth * 4 * scale}px ${meta.frameHeight * rows * scale}px`;
      el.style.setProperty("--fw", s(meta.frameWidth));
      el.style.setProperty("--fh", s(meta.frameHeight));
      const t = Object.values(meta.tags)[0];
      el.style.setProperty("--n", t.frames);
      el.style.setProperty("--fps", t.fps);
    }
    position();
  }

  // Where Disc is: on top of the tower, or in the player's free slot (slot 4).
  function position() {
    const p = place === "player";
    root.dataset.place = place;
    const slotY = 14 + 3 * 21;  // the empty slot's centre in the player sprite (cd_mascot_src.py)
    const discSize = cd.frameWidth * scale;
    if (p) {
      const cx = player.frameWidth * scale / 2;
      const cy = (player.frameHeight - slotY) * scale;
      disc.style.right = `${cx - discSize / 2 + 1 * scale}px`;
      disc.style.bottom = `${cy - discSize / 2}px`;
      disc.style.setProperty("--k", (17 / 27).toFixed(3));  // its disc to the slot's disc size
    } else {
      disc.style.right = `${player.frameWidth * scale + 10 * scale + (tower.frameWidth * scale - discSize) / 2}px`;
      disc.style.bottom = `${tower.frameHeight * scale - 2 * scale}px`;
      disc.style.setProperty("--k", "1");
    }
  }

  function setMood(m) {
    mood = m;
    const t = cd.tags[m] || cd.tags.idle;
    frames.style.setProperty("--row", t.row);
    frames.style.setProperty("--n", t.frames);
    frames.style.setProperty("--fps", t.fps);
    root.dataset.mood = m;
  }

  // ---- talking ------------------------------------------------------------------------------
  function say(text, ms = 7000) {
    if (!text || root.hidden) return;
    bubble.innerHTML = `<div class="m-name">${host.esc(lines.name || "Disc")}</div><p>${host.esc(text)}</p>`;
    bubble.hidden = false;
    if (mood === "idle") setMood("talk");
    clearTimeout(bubbleTimer);
    bubbleTimer = setTimeout(() => { bubble.hidden = true; if (mood === "talk") setMood("idle"); }, Math.max(ms, text.length * 60));
  }

  // ---- what happens ----------------------------------------------------------------------
  const offs = [];
  offs.push(host.on("sync_started", () => {
    place = "player";
    position();
    setMood("spin");
    say(pick(lines.sync_start), 4000);
  }));
  offs.push(host.on("sync_finished", () => {
    place = "tower";
    position();
    setMood("happy");
    say(pick(lines.sync_end), 5000);
    setTimeout(() => { if (mood === "happy") setMood("idle"); }, 4000);
  }));
  offs.push(host.on("progress", (p) => {
    if (p.running && place !== "player") { place = "player"; position(); setMood("spin"); }
  }));
  // C-90 said something: sometimes Disc answers (not to its own chat lines).
  offs.push(host.on("c90said", ({ text }) => {
    if (!host.settings.talk_to_c90 || root.hidden || lines.c90_answers.includes(text)) return;
    if (Date.now() - lastReply < REPLY_COOLDOWN_MS || Math.random() > REPLY_CHANCE) return;
    lastReply = Date.now();
    setTimeout(() => say(pick(lines.replies)), 2500);
  }));
  // Now and then Disc starts a chat, and C-90 answers.
  const chat = setInterval(() => {
    const every = Math.max(2, Number(host.settings.chat_minutes) || 10) * 60_000;
    if (!host.settings.talk_to_c90 || root.hidden || document.hidden || place !== "tower") return;
    if (Date.now() - lastChat < every) return;
    lastChat = Date.now();
    lastReply = Date.now();
    say(pick(lines.openers));
    setTimeout(() => host.c90.say(pick(lines.c90_answers)), 4500);
  }, 30_000);

  disc.addEventListener("click", () => {
    disc.classList.remove("hop");
    void disc.offsetWidth;
    disc.classList.add("hop");
    if (place === "player") say("Busy spinning! Ask me after the sync.", 3500);
    else say(pick(lines.self));
  });
  root.querySelector(".cdm-min").addEventListener("click", () => {
    hidden = true;
    try { localStorage.setItem("ss.cdm", "min"); } catch { /* */ }
    layout();
    host.toast("Disc is hidden. Switch the plugin off and on again to bring it back.");
  });
  addEventListener("resize", layout);
  if (reduced()) root.classList.add("still");

  setMood("idle");
  layout();
  return () => {
    offs.forEach((off) => off());
    clearInterval(chat);
    clearTimeout(bubbleTimer);
    removeEventListener("resize", layout);
    try { localStorage.removeItem("ss.cdm"); } catch { /* */ }
    css.remove();
    root.remove();
  };
}

const STYLE = `
.cdm { position: fixed; right: 14px; top: 50%; transform: translateY(-40%); width: calc(var(--pw) + var(--tw) + 30px);
  height: calc(var(--ph) + var(--cd)); pointer-events: none; z-index: 44; }
.cdm[hidden] { display: none; }
.cdm > * { pointer-events: auto; }
.cdm-player, .cdm-tower, .cdm-frames { display: block; image-rendering: pixelated; background-repeat: no-repeat;
  background-position: 0 calc(var(--row, 0) * -1 * var(--fh));
  animation: cdm-play calc(var(--n, 4) * 1s / var(--fps, 4)) steps(var(--n, 4)) infinite; }
@keyframes cdm-play { to { background-position-x: calc(var(--n, 4) * -1 * var(--fw)); } }
.cdm-player { position: absolute; right: 0; bottom: 0; width: var(--pw); height: var(--ph); }
.cdm-tower { position: absolute; right: calc(var(--pw) + 10px); bottom: 0; width: var(--tw); height: var(--th); }
.cdm-disc { position: absolute; width: var(--cd); height: var(--cd); padding: 0; border: 0; background: none; cursor: pointer;
  transform: scale(var(--k, 1)); transform-origin: 50% 50%;
  transition: right .7s steps(7), bottom .7s steps(7), transform .7s steps(7); }
.cdm-disc:hover, .cdm-disc:focus-visible { background: none; }
.cdm-frames { width: 100%; height: 100%; }
.cdm-disc.hop .cdm-frames { animation: cdm-play calc(var(--n, 4) * 1s / var(--fps, 4)) steps(var(--n, 4)) infinite, cdm-hop .35s steps(4) 1; }
@keyframes cdm-hop { 50% { transform: translateY(-10px); } }
.cdm-bubble { position: absolute; right: 0; bottom: calc(var(--ph) + 6px); width: max-content; max-width: min(260px, 60vw);
  padding: 9px 12px; font-size: 12.5px; line-height: 1.45; background: var(--card); color: var(--foreground);
  border: 1px solid var(--border); box-shadow: 0 8px 24px rgb(0 0 0 / .35); }
.cdm-bubble p { margin: 0; }
.cdm[data-place="tower"] .cdm-bubble { right: calc(var(--pw) + 4px); bottom: calc(var(--th) + var(--cd) + 2px); }
.cdm-min { position: absolute; right: -8px; top: calc(var(--cd) - 8px); width: 24px; height: 24px; min-height: 0; padding: 0;
  display: inline-flex; align-items: center; justify-content: center; border-radius: 50%; font-size: 12px; opacity: 0; transition: opacity .15s; }
.cdm:hover .cdm-min, .cdm-min:focus-visible { opacity: 1; }
.cdm.still .cdm-player, .cdm.still .cdm-tower, .cdm.still .cdm-frames { animation: none; }
.cdm.still .cdm-disc { transition: none; }
`;
