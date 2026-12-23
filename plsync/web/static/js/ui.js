// Floating UI pieces that must never be cut off by a scrolling or
// overflow:hidden box: one tooltip and one pop-up menu, both attached to
// <body> and kept inside the screen.
import { $, esc, icon } from "./core.js";

const GAP = 8;

// Place `box` next to `anchor`: below (or above when `prefer` is "above"),
// flipped when there is no room, then clamped to the viewport.
function place(box, anchor, { prefer = "above", align = "center" } = {}) {
  const r = anchor.getBoundingClientRect();
  const w = box.offsetWidth, h = box.offsetHeight;
  const vw = document.documentElement.clientWidth, vh = window.innerHeight;
  const above = r.top - h - GAP, below = r.bottom + GAP;
  let top = prefer === "above" ? (above >= GAP ? above : below) : (below + h <= vh - GAP ? below : above);
  top = Math.max(GAP, Math.min(top, vh - h - GAP));
  let left = align === "end" ? r.right - w : r.left + r.width / 2 - w / 2;
  left = Math.max(GAP, Math.min(left, vw - w - GAP));
  box.style.left = `${Math.round(left)}px`;
  box.style.top = `${Math.round(top)}px`;
}

// ---- tooltips: any element with data-tooltip="…" -------------------------------
export function initTooltips() {
  const tip = document.createElement("div");
  tip.id = "tip";
  tip.setAttribute("role", "tooltip");
  document.body.append(tip);
  let anchor = null, timer = null, watch = null, touchHide = null;

  const hide = () => {
    clearTimeout(timer); clearTimeout(touchHide); clearInterval(watch);
    anchor = null;
    tip.dataset.open = "false";
  };
  const show = (el) => {
    const text = el.dataset.tooltip;
    if (!text) return;
    anchor = el;
    tip.textContent = text;
    tip.dataset.open = "true";
    place(tip, el);
    clearInterval(watch);
    watch = setInterval(() => {  // the element was redrawn away, or its text changed
      if (!anchor || !anchor.isConnected) { hide(); return; }
      if (anchor.dataset.tooltip !== tip.textContent) {
        if (!anchor.dataset.tooltip) { hide(); return; }
        tip.textContent = anchor.dataset.tooltip;
        place(tip, anchor);
      }
    }, 400);
  };

  document.addEventListener("pointerover", (e) => {
    if (e.pointerType === "touch") return;
    const el = e.target.closest?.("[data-tooltip]");
    if (!el || el === anchor) return;
    clearTimeout(timer);
    timer = setTimeout(() => show(el), anchor ? 0 : 300);
  });
  document.addEventListener("pointerout", (e) => {
    const el = e.target.closest?.("[data-tooltip]");
    if (!el || el.contains(e.relatedTarget)) return;
    clearTimeout(timer);
    if (el === anchor) hide();
  });
  document.addEventListener("focusin", (e) => {
    const el = e.target.closest?.("[data-tooltip]");
    if (el && el.matches(":focus-visible")) show(el);
  });
  document.addEventListener("focusout", (e) => { if (e.target.closest?.("[data-tooltip]") === anchor) hide(); });
  // phones: press and hold
  document.addEventListener("pointerdown", (e) => {
    if (e.pointerType !== "touch") { hide(); return; }  // also cancels one about to appear
    const el = e.target.closest?.("[data-tooltip]");
    clearTimeout(timer);
    if (!el) return;
    timer = setTimeout(() => { show(el); touchHide = setTimeout(hide, 2500); }, 500);
  });
  ["pointerup", "pointercancel"].forEach((ev) => document.addEventListener(ev, (e) => {
    if (e.pointerType === "touch" && !anchor) clearTimeout(timer);
  }));
  addEventListener("scroll", hide, { capture: true, passive: true });
  addEventListener("resize", hide);
  addEventListener("hashchange", hide);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") hide(); });
}

// ---- pop-up menu (⋮) -------------------------------------------------------------------
// items: [{ id, label, icon?, hint?, danger?, disabled?, checked? (true/false) } | "-"]
// onPick(id) runs after the menu closes.
let closeMenu = null;

export function openMenu(anchor, items, onPick) {
  const menu = $("#ctx");
  if (closeMenu) {
    const same = menu.dataset.for === anchor.dataset.menuId;
    closeMenu();
    if (same) return;  // a second click on the same ⋮ closes it
  }
  anchor.dataset.menuId ||= String(Math.random()).slice(2);
  menu.dataset.for = anchor.dataset.menuId;
  menu.innerHTML = items.map((it, i) => {
    if (it === "-") return "<hr>";
    const mark = it.checked === undefined ? "" : `<span class="mi-check" aria-hidden="true">${it.checked ? "✓" : ""}</span>`;
    const role = it.checked === undefined ? "menuitem" : "menuitemcheckbox";
    return `<button type="button" role="${role}"${it.checked !== undefined ? ` aria-checked="${it.checked}"` : ""} data-i="${i}"
      class="${it.danger ? "danger" : ""}"${it.disabled ? " disabled" : ""}>${mark}${it.icon ? icon(it.icon) : ""}<span class="mi-label">${esc(it.label)}
      ${it.hint ? `<span class="mi-hint">${esc(it.hint)}</span>` : ""}</span></button>`;
  }).join("");
  menu.dataset.open = "true";
  anchor.setAttribute("aria-expanded", "true");
  place(menu, anchor, { prefer: "below", align: "end" });
  const buttons = [...menu.querySelectorAll("button:not([disabled])")];
  buttons[0]?.focus({ preventScroll: true });

  const onClick = (e) => {
    const b = e.target.closest("button[data-i]");
    if (b && menu.contains(b)) {
      const it = items[Number(b.dataset.i)];
      close(true);
      onPick(it.id, it);
    } else if (!menu.contains(e.target) && !anchor.contains(e.target)) close();
  };
  const onKey = (e) => {
    if (e.key === "Escape") { close(true); return; }
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    const i = buttons.indexOf(document.activeElement);
    buttons[(i + (e.key === "ArrowDown" ? 1 : -1) + buttons.length) % buttons.length]?.focus();
  };
  const onScroll = (e) => { if (!menu.contains(e.target)) close(); };
  const close = (refocus = false) => {
    menu.dataset.open = "false";
    anchor.setAttribute("aria-expanded", "false");
    document.removeEventListener("click", onClick, true);
    document.removeEventListener("keydown", onKey, true);
    removeEventListener("scroll", onScroll, true);
    removeEventListener("resize", close);
    removeEventListener("hashchange", close);
    closeMenu = null;
    if (refocus && anchor.isConnected) anchor.focus({ preventScroll: true });
  };
  closeMenu = close;
  // Capture listeners added now don't see the click that opened the menu (its
  // capture phase at the document is already over), and see the very next one.
  document.addEventListener("click", onClick, true);
  document.addEventListener("keydown", onKey, true);
  addEventListener("scroll", onScroll, true);
  addEventListener("resize", close);
  addEventListener("hashchange", close);
}

// The ⋮ button that opens a menu.
export const kebab = (attrs, label = "More actions") =>
  `<button type="button" class="ghost icon-only kebab" aria-haspopup="menu" aria-expanded="false" aria-label="${esc(label)}" data-tooltip="${esc(label)}" ${attrs}>⋮</button>`;

// Fold for search: case- and accent-insensitive ("Μπάρμπα" matches "μπαρμπα").
export const fold = (s) => String(s || "").normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
export const matchesAll = (hay, q) => {
  const h = fold(hay);
  return fold(q).split(/\s+/).filter(Boolean).every((w) => h.includes(w));
};

// ---- dialogs -----------------------------------------------------------------------------
// openDialog({ title, eyebrow, body (HTML), submit, onSubmit(form, dialog) }): onSubmit may
// throw (the message is shown in the dialog) or return true to keep it open.
export function openDialog({ title, eyebrow = "", body, submit = "Save", cancel = "Cancel", onSubmit, wide = false }) {
  const d = document.createElement("dialog");
  d.className = `card dlg${wide ? " wide" : ""}`;
  d.setAttribute("aria-label", title);
  d.innerHTML = `<form class="dlg-form" novalidate>
    <div class="spread dlg-head"><div>${eyebrow ? `<div class="eyebrow">${esc(eyebrow)}</div>` : ""}<h2>${esc(title)}</h2></div>
      <button type="button" class="ghost icon-only" data-close aria-label="Close">${icon("x")}</button></div>
    <div class="dlg-body">${body}</div>
    <div class="dlg-err" role="alert"></div>
    <div class="row dlg-actions"><button type="button" data-close>${esc(cancel)}</button>
      <button class="primary" type="submit">${icon("check")}${esc(submit)}</button></div></form>`;
  document.body.append(d);
  const form = d.querySelector("form");
  const close = () => { if (d.open) d.close(); d.remove(); };
  d.addEventListener("click", (e) => { if (e.target.closest("[data-close]")) close(); });
  d.addEventListener("cancel", (e) => { e.preventDefault(); close(); });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = form.querySelector('[type="submit"]');
    const err = d.querySelector(".dlg-err");
    btn.disabled = true;
    err.textContent = "";
    try {
      if ((await onSubmit(form, d)) !== true) close();
    } catch (ex) { err.textContent = ex.message; } finally { btn.disabled = false; }
  });
  d.showModal();
  d.querySelector(".dlg-body input:not([type=hidden]), .dlg-body textarea, .dlg-body select")?.focus();
  return { dialog: d, close };
}

// PUT a file as the raw request body (no multipart), with progress.
export function uploadRaw(url, file, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", url);
    xhr.withCredentials = true;
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress?.(e.loaded / e.total);
    xhr.onload = () => {
      let body = null;
      try { body = JSON.parse(xhr.responseText); } catch { /* not JSON */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body);
      else {
        const err = new Error(body?.detail || `HTTP ${xhr.status}`);
        err.status = xhr.status;
        reject(err);
      }
    };
    xhr.onerror = () => reject(new Error("The upload was interrupted"));
    xhr.send(file);
  });
}

// "Artist - Title.flac" -> { artist, title }
export function guessFromFilename(name) {
  const stem = String(name).replace(/\.[^.]+$/, "").replace(/^\d{1,3}[\s._-]+/, "");
  const i = stem.indexOf(" - ");
  return i > 0 ? { artist: stem.slice(0, i).trim(), title: stem.slice(i + 3).trim() } : { artist: "", title: stem.trim() };
}
