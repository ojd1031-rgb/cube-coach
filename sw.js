// Keeps everything on the phone, so Cube Coach opens offline: the app's own files (kept per VERSION: bump it whenever
// they change, so phones pick up the new copy) and Python/OpenCV from the CDN (kept across versions: they never change).
const VERSION = "cube-coach-24";
const CDN = "cube-coach-cdn";
const SHELL = ["./", "index.html", "app.css", "app.js", "coach.js", "cards.js", "cards.json", "manifest.json", "icon-192.png", "icon-512.png",
  "fonts/PlusJakartaSans-Regular.ttf", "fonts/PlusJakartaSans-SemiBold.ttf", "fonts/PlusJakartaSans-Bold.ttf",
  "fonts/PlusJakartaSans-ExtraBold.ttf", "cfop.py", "vision.py", "timer_core.py", "coach_app.py", "web_main.py", "chunks.py",
  "algs.json", "sheet.json", "puzzles.json", "zbll.json", "start-settings.json", "start-vault.json"];
const PY = "https://cdn.jsdelivr.net/pyodide/v0.27.7/full/";
const PY_FILES = ["pyodide.js", "pyodide.asm.js", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json",
  "numpy-2.0.2-cp312-cp312-pyodide_2024_0_wasm32.whl", "opencv_python-4.10.0.84-cp312-cp312-pyodide_2024_0_wasm32.whl",
  "pillow-10.2.0-cp312-cp312-pyodide_2024_0_wasm32.whl"];  // what the Coach tab loads, fetched ahead so it works offline even if never opened online

self.addEventListener("install", e => e.waitUntil(  // fresh copies from the site, never the phone's own web cache
  caches.open(VERSION).then(c => c.addAll(SHELL.map(u => new Request(u, { cache: "reload" })))).then(() => self.skipWaiting())));
self.addEventListener("activate", e => e.waitUntil((async () => {
  const cdn = await caches.open(CDN);
  for (const key of await caches.keys()) {  // older versions: keep the Python they already downloaded, drop the rest
    if (key === VERSION || key === CDN) continue;
    const old = await caches.open(key);
    for (const req of await old.keys()) {  // one at a time, so the phone never holds two copies of Python at once
      try {
        const u = new URL(req.url), k = u.origin + u.pathname;
        if (u.hostname === "cdn.jsdelivr.net" && !(await cdn.match(k))) {
          const res = await old.match(req);
          if (res && res.ok) await cdn.put(k, res);
        }
        await old.delete(req);
      } catch (err) {}
    }
    await caches.delete(key);
  }
  await self.clients.claim();
})()));
self.addEventListener("message", e => { if (e.data === "warm") e.waitUntil(warm()); });
async function warm() {  // download what the Coach tab needs, if it isn't kept yet
  const cdn = await caches.open(CDN);
  for (const name of PY_FILES) {
    const url = PY + name;
    if (await cdn.match(url)) continue;
    try { const res = await fetch(url, { mode: "cors", credentials: "omit" }); if (res.ok) await cdn.put(url, res); } catch (err) { return; }
  }
}
self.addEventListener("fetch", e => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.hostname.includes("youtube")) return;  // clips always stream
  if (url.hostname === "api.github.com" || url.hostname.endsWith("githubusercontent.com")) return;  // sync: always fresh
  if (url.hostname === "cdn.jsdelivr.net") {
    e.respondWith(caches.open(CDN).then(async cache => {
      const key = url.origin + url.pathname;
      const hit = await cache.match(key);
      if (hit) return hit;
      const res = await fetch(key, { mode: "cors", credentials: "omit" });  // a CORS copy can be kept and reused
      if (res.ok) cache.put(key, res.clone());
      return res;
    }));
    return;
  }
  e.respondWith(caches.open(VERSION).then(async cache => {
    const hit = await cache.match(e.request, { ignoreSearch: url.origin === location.origin });
    if (hit) return hit;
    const res = await fetch(e.request);
    if (res.ok) cache.put(e.request, res.clone());
    return res;
  }));
});
