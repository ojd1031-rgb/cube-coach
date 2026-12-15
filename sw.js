// Keeps everything (the app and Python/OpenCV from the CDN) on the phone, so it opens offline.
// Bump VERSION whenever the app files change, so phones pick up the new copy.
const VERSION = "cube-coach-16";
self.addEventListener("install", e => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(
  caches.keys().then(keys => Promise.all(keys.filter(k => k !== VERSION).map(k => caches.delete(k))))
    .then(() => self.clients.claim())));
self.addEventListener("fetch", e => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.hostname.includes("youtube")) return;  // clips always stream
  if (url.hostname === "api.github.com" || url.hostname.endsWith("githubusercontent.com")) return;  // sync: always fresh
  e.respondWith(caches.open(VERSION).then(async cache => {
    const hit = await cache.match(e.request);
    if (hit) return hit;
    const res = await fetch(e.request);
    if (res.ok) cache.put(e.request, res.clone());
    return res;
  }));
});
