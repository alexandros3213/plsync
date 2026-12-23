// 8-bit sound effects, made in the browser with WebAudio (no audio files).
// Off by default; the "Sounds" switch in the theme panel turns them on
// (stored as data-sound on <html>, like the other theme choices).
import { getTheme } from "./core.js";

let ctx = null;
let master = null;
const last = {};

function audio() {
  if (!ctx) {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    ctx = new AC();
    master = ctx.createGain();
    master.gain.value = 0.12;
    master.connect(ctx.destination);
  }
  if (ctx.state === "suspended") ctx.resume().catch(() => { /* needs a gesture */ });
  return ctx;
}

const on = () => getTheme("sound") === "on";

// One square/triangle note with a short attack and decay.
function note(freq, start, dur, type = "square", vol = 1) {
  const o = ctx.createOscillator();
  const g = ctx.createGain();
  o.type = type;
  o.frequency.setValueAtTime(freq, start);
  g.gain.setValueAtTime(0, start);
  g.gain.linearRampToValueAtTime(vol, start + 0.005);
  g.gain.exponentialRampToValueAtTime(0.001, start + dur);
  o.connect(g).connect(master);
  o.start(start);
  o.stop(start + dur + 0.02);
}

function slide(from, to, start, dur, type = "sawtooth", vol = 0.8) {
  const o = ctx.createOscillator();
  const g = ctx.createGain();
  o.type = type;
  o.frequency.setValueAtTime(from, start);
  o.frequency.exponentialRampToValueAtTime(to, start + dur);
  g.gain.setValueAtTime(vol, start);
  g.gain.exponentialRampToValueAtTime(0.001, start + dur);
  o.connect(g).connect(master);
  o.start(start);
  o.stop(start + dur + 0.02);
}

const C5 = 523.25, E5 = 659.25, G5 = 783.99, C6 = 1046.5, A5 = 880;

export const SOUNDS = {
  click: (t) => note(1600, t, 0.025, "square", 0.25),
  start: (t) => [C5, E5, G5].forEach((f, i) => note(f, t + i * 0.07, 0.09)),
  done: (t) => { note(G5, t, 0.08, "triangle"); note(C6, t + 0.08, 0.14, "triangle"); },
  finish: (t) => [C5, E5, G5, C6].forEach((f, i) => note(f, t + i * 0.08, i === 3 ? 0.25 : 0.09)),
  error: (t) => slide(330, 110, t, 0.35),
  attention: (t) => { note(E5, t, 0.1, "square", 0.7); note(A5, t + 0.12, 0.16, "square", 0.7); },
};

// Play a sound if sounds are on, at most once per `gap` ms for that sound.
export function play(name, gap = 120) {
  if (!on() || !SOUNDS[name]) return;
  const now = performance.now();
  if (last[name] && now - last[name] < gap) return;
  last[name] = now;
  const a = audio();
  if (!a) return;
  try { SOUNDS[name](a.currentTime + 0.01); } catch { /* audio not allowed yet */ }
}

// Hook the app's events once.
export function start() {
  let wasRunning = null;
  let done = null;
  let attention = null;
  document.addEventListener("click", (e) => {
    if (e.target.closest("button, .btn, .chip, [data-axis]")) play("click", 40);
  }, true);
  document.addEventListener("syncprogress", (e) => {
    const p = e.detail || {};
    if (wasRunning === false && p.running) play("start");
    if (wasRunning && !p.running) play(/stopped|error/i.test(p.summary || "") ? "error" : "finish");
    if (p.running && p.phase === "downloading" && done !== null && p.done > done) play("done", 1500);
    done = p.running ? p.done : null;
    wasRunning = !!p.running;
  });
  document.addEventListener("attention", (e) => {
    if (attention !== null && e.detail > attention) play("attention", 5000);
    attention = e.detail;
  });
  document.addEventListener("toast", (e) => { if (e.detail?.kind === "error") play("error", 800); });
}
