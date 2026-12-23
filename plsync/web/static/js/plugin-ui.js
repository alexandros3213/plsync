// UI plugins (v4.1): a plugin with static/ui.js adds something to the whole
// app, not just its card on the Plugins page (e.g. the CD-mascot plugin).
// Each switched-on one is imported once and called with a small host API:
//
//   export default function start(host) { ...; return () => { /* cleanup */ }; }
//
// host.layer      a <div> of its own in a fixed layer over the page (pointer
//                 events only where the plugin sets them)
// host.asset(p)   URL of a file in the plugin's static/ folder
// host.on(e, fn)  "progress" (the sync progress), "sync_started",
//                 "sync_finished", "c90said" ({ text }), "song" ({ artist,
//                 title }, a download that just arrived); returns an "off" function
// host.c90        { say(text), side(), mood() } to talk to the C-90 mascot
// host.call(path) the plugin's own routes (/api/plugins/<id>/r/<path>)
// host.settings   its settings; host.motion() "full" | "default" | "reduced"
// host.esc, host.toast
import { $, api, esc, getTheme, toast } from "./core.js";

const started = new Map();

function makeHost(p, layer) {
  const offs = [];
  let running = null;
  let lastAct = "";
  const listeners = { progress: [], sync_started: [], sync_finished: [], c90said: [], song: [] };
  const emit = (name, detail) => listeners[name].forEach((fn) => { try { fn(detail); } catch (err) { console.warn(`[${p.id}]`, err); } });
  const onProgress = (e) => {
    const d = e.detail || {};
    emit("progress", d);
    if (running !== null && d.running !== running) emit(d.running ? "sync_started" : "sync_finished", d);
    running = !!d.running;
    const last = (d.activity || []).at(-1);
    const key = last ? `${last.at}|${last.msg}` : "";
    if (key && key !== lastAct && lastAct) {
      const m = /^✓ (.+?) \(/.exec(last.msg || "");
      if (m) {
        const [artist, title] = m[1].includes(" – ") ? m[1].split(" – ") : ["", m[1]];
        emit("song", { artist, title });
      }
    }
    lastAct = key || lastAct;
  };
  const onSaid = (e) => emit("c90said", e.detail || {});
  document.addEventListener("syncprogress", onProgress);
  document.addEventListener("c90said", onSaid);
  offs.push(() => document.removeEventListener("syncprogress", onProgress),
    () => document.removeEventListener("c90said", onSaid));
  const host = {
    id: p.id, name: p.name, version: p.version, settings: p.settings || {}, layer, esc, toast,
    asset: (path) => `/api/plugins/${encodeURIComponent(p.id)}/static/${path}`,
    call: (path, opts = {}) => api(`/api/plugins/${encodeURIComponent(p.id)}/r/${path}`, opts),
    motion: () => getTheme("motion") || "default",
    on(name, fn) {
      if (!listeners[name]) throw new Error(`unknown event ${name}`);
      listeners[name].push(fn);
      return () => { listeners[name] = listeners[name].filter((x) => x !== fn); };
    },
    c90: {
      say: (text) => window.plsyncMascot?.say?.(text) || false,
      side: () => window.plsyncMascot?.side?.() || "A",
      mood: () => window.plsyncMascot?.mood?.() || "idle",
    },
  };
  return { host, offs };
}

export async function start() {
  let list = [];
  try { list = await api("/api/plugins/ui"); } catch { return; }
  if (!list.length) return;
  let root = $("#plugin-layer");
  if (!root) {
    root = document.createElement("div");
    root.id = "plugin-layer";
    root.className = "plugin-layer";
    document.body.append(root);
  }
  for (const p of list) {
    if (started.has(p.id)) continue;
    const layer = document.createElement("div");
    layer.className = "plugin-ui";
    layer.dataset.plugin = p.id;
    root.append(layer);
    const { host, offs } = makeHost(p, layer);
    try {
      const mod = await import(`${host.asset("ui.js")}?v=${encodeURIComponent(p.version || "")}`);
      const stop = await mod.default(host);
      started.set(p.id, () => { offs.forEach((f) => f()); if (typeof stop === "function") stop(); layer.remove(); });
    } catch (err) {
      offs.forEach((f) => f());
      layer.remove();
      console.warn(`plugin ${p.id}: its ui.js didn't load`, err);
      toast(`The plugin “${esc(p.name)}” couldn't start its part of the UI: ${err.message}`, "error");
    }
  }
}

// Switching a plugin off on the Plugins page removes its UI right away.
export function stop(id) {
  started.get(id)?.();
  started.delete(id);
}
document.addEventListener("pluginschanged", () => {
  [...started.keys()].forEach(stop);
  start();
});
