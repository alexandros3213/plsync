// plsync service worker (served at /sw.js). It lets the installed phone app
// open quickly and shows a page when the server can't be reached.
// The page and static files: network first, the saved copy only when offline.
// API calls, the login, the live stream and downloads always go to the server
// and are never saved on the device.
const CACHE = "plsync-__PLSYNC_VERSION__";
const OFFLINE = "/static/pwa/offline.html";
const PRECACHE = [OFFLINE, "/static/pwa/icon-192.png", "/static/sprites/favicon.png"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((c) => c.addAll(PRECACHE)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((k) => k.startsWith("plsync-") && k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

const saved = (url) => url.origin === self.location.origin && (url.pathname === "/" || url.pathname.startsWith("/static/"));

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (!saved(url)) return; // straight to the network
  event.respondWith((async () => {
    try {
      const res = await fetch(req);
      // Only real pages and files (not a redirect to the login page or an error).
      if (res.ok && res.type === "basic" && !res.redirected) {
        const copy = res.clone();
        caches.open(CACHE).then((c) => c.put(url.pathname === "/" ? "/" : req, copy)).catch(() => {});
      }
      return res;
    } catch {
      const hit = await caches.match(url.pathname === "/" ? "/" : req);
      if (hit) return hit;
      if (req.mode === "navigate") return (await caches.match(OFFLINE)) || Response.error();
      return Response.error();
    }
  })());
});
