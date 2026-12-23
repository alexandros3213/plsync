// C-90's voice (vision4 item 2): text is typed out with a short blip per
// letter, like many story games do. Every sound is made here with WebAudio:
// no audio files, nothing taken from any game. It is made to sound like a
// cassette, unlike the square-wave UI sounds (sfx.js):
//   * wow (0.6 Hz) and flutter (9 Hz): the slow and fast pitch wobble of tape;
//   * a muffled band (180 Hz to 2.8 kHz) and soft saturation;
//   * tape hiss while it talks;
//   * a play-button clunk before, and the tape slowing to a stop after.
// Theme → Voice switches it (on by default) and sets the volume. Browsers stay
// silent until the first click on the page; nothing plays before that.
import { getTheme } from "./core.js";

let ctx = null;
let master = null;
let input = null;      // where blips go: saturation -> band -> master
let wow = null;        // LFO gain nodes, connected to every blip's detune
let flutter = null;
let hiss = null;       // { src, gain }

const MOODS = {
  idle: { base: 196, rate: 1 }, talk: { base: 196, rate: 1 }, syncing: { base: 208, rate: 1.1 },
  searching: { base: 174, rate: 0.95 }, success: { base: 233, rate: 1.1 }, error: { base: 131, rate: 0.85 },
  rant: { base: 262, rate: 1.4 }, explain: { base: 185, rate: 0.95 },
};

export const voiceOn = () => getTheme("voice") !== "off";
export function volume() {
  try { const v = Number(localStorage.getItem("ss.voiceVol")); return Number.isFinite(v) && localStorage.getItem("ss.voiceVol") !== null ? v : 0.6; }
  catch { return 0.6; }
}
export function setVolume(v) {
  try { localStorage.setItem("ss.voiceVol", String(v)); } catch { /* private mode */ }
  if (master) master.gain.value = 0.3 * v;
}
export const moodRate = (mood) => (MOODS[mood] || MOODS.talk).rate;

function setup() {
  if (ctx) return ctx;
  const AC = window.AudioContext || window.webkitAudioContext;
  if (!AC) return null;
  ctx = new AC();
  master = ctx.createGain();
  master.gain.value = 0.3 * volume();
  const hp = ctx.createBiquadFilter();
  hp.type = "highpass"; hp.frequency.value = 180;
  const lp = ctx.createBiquadFilter();
  lp.type = "lowpass"; lp.frequency.value = 2800; lp.Q.value = 0.9;
  const sat = ctx.createWaveShaper();
  const curve = new Float32Array(1024);
  for (let i = 0; i < curve.length; i++) { const x = (i / 512) - 1; curve[i] = Math.tanh(2.2 * x); }
  sat.curve = curve;
  sat.connect(hp).connect(lp).connect(master).connect(ctx.destination);
  input = sat;
  const lfo = (freq, cents) => {
    const o = ctx.createOscillator();
    const g = ctx.createGain();
    o.frequency.value = freq; g.gain.value = cents;
    o.connect(g); o.start();
    return g;
  };
  wow = lfo(0.6, 14);
  flutter = lfo(9.3, 5);
  return ctx;
}

function ready() {
  if (!voiceOn() || !setup()) return null;
  if (ctx.state === "suspended") ctx.resume().catch(() => { /* waits for a click */ });
  return ctx.state === "running" ? ctx : null;
}

function noiseBuffer(seconds) {
  const b = ctx.createBuffer(1, Math.floor(ctx.sampleRate * seconds), ctx.sampleRate);
  const d = b.getChannelData(0);
  for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
  return b;
}

// The play button going down: a short mechanical click and a low thump.
function clunk(t) {
  const n = ctx.createBufferSource();
  n.buffer = noiseBuffer(0.03);
  const nf = ctx.createBiquadFilter();
  nf.type = "lowpass"; nf.frequency.value = 1400;
  const ng = ctx.createGain();
  ng.gain.setValueAtTime(0.45, t); ng.gain.exponentialRampToValueAtTime(0.001, t + 0.03);
  n.connect(nf).connect(ng).connect(master);
  n.start(t);
  const o = ctx.createOscillator();
  const og = ctx.createGain();
  o.frequency.setValueAtTime(95, t); o.frequency.exponentialRampToValueAtTime(48, t + 0.06);
  og.gain.setValueAtTime(0.5, t); og.gain.exponentialRampToValueAtTime(0.001, t + 0.07);
  o.connect(og).connect(master);
  o.start(t); o.stop(t + 0.08);
}

export function begin(mood = "talk") {
  const a = ready();
  if (!a) return;
  const t = a.currentTime + 0.01;
  clunk(t);
  if (!hiss) {
    const src = a.createBufferSource();
    src.buffer = noiseBuffer(2);
    src.loop = true;
    const bp = a.createBiquadFilter();
    bp.type = "bandpass"; bp.frequency.value = 5200; bp.Q.value = 0.7;
    const gain = a.createGain();
    gain.gain.value = 0;
    src.connect(bp).connect(gain).connect(master);
    src.start();
    hiss = { src, gain };
  }
  hiss.gain.gain.setTargetAtTime(mood === "rant" ? 0.05 : 0.03, t + 0.05, 0.05);
}

const VOWELS = /[aeiouyαεηιουωάέήίόύώ]/i;
let last = 0;
// One blip for one typed character (spaces and punctuation are silent).
export function blip(ch, mood = "talk") {
  if (!/[\p{L}\p{N}]/u.test(ch)) return;
  const a = ready();
  if (!a) return;
  const now = a.currentTime;
  if (now - last < 0.035) return;  // fast typing: not every letter gets a blip
  last = now;
  const m = MOODS[mood] || MOODS.talk;
  const jitter = 1 + (((ch.codePointAt(0) * 7919) % 9) - 4) * 0.012;
  const f = m.base * (VOWELS.test(ch) ? 1 : 1.122) * jitter;
  const env = a.createGain();
  env.gain.setValueAtTime(0, now);
  env.gain.linearRampToValueAtTime(0.55, now + 0.004);
  env.gain.exponentialRampToValueAtTime(0.001, now + 0.045);
  env.connect(input);
  for (const [type, mult, level] of [["square", 1, 1], ["triangle", 2, 0.35]]) {
    const o = a.createOscillator();
    const g = a.createGain();
    o.type = type; o.frequency.value = f * mult; g.gain.value = level;
    wow.connect(o.detune); flutter.connect(o.detune);
    o.connect(g).connect(env);
    o.start(now); o.stop(now + 0.05);
  }
}

// The tape slowing to a stop, and the hiss fading out.
export function end(mood = "talk") {
  const a = ready();
  if (!a) return;
  const t = a.currentTime + 0.02;
  const m = MOODS[mood] || MOODS.talk;
  const o = a.createOscillator();
  const g = a.createGain();
  o.type = "sawtooth";
  o.frequency.setValueAtTime(m.base * 0.9, t);
  o.frequency.exponentialRampToValueAtTime(m.base * 0.28, t + 0.3);
  g.gain.setValueAtTime(0.18, t);
  g.gain.exponentialRampToValueAtTime(0.001, t + 0.32);
  o.connect(g).connect(input);
  o.start(t); o.stop(t + 0.34);
  if (hiss) hiss.gain.gain.setTargetAtTime(0, t + 0.1, 0.08);
}
