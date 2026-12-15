"use strict";
/* The Coach tab: the PC app's own Python (camera reader, coach panel, Algorithms sheet) run by Pyodide. It loads the
   first time the tab opens, so the timer tabs never wait for it, and it only runs while the tab is showing. */
(() => {
  let W = 900, H = 1740, CAM = [20, 132, 880, 792];  // the layout's size and camera box (read from Python at start)
  const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v0.27.7/full/";
  const FILES = ["cfop.py", "vision.py", "timer_core.py", "coach_app.py", "web_main.py", "chunks.py", "algs.json", "sheet.json", "puzzles.json",
                 "zbll.json", "fonts/PlusJakartaSans-Regular.ttf", "fonts/PlusJakartaSans-SemiBold.ttf",
                 "fonts/PlusJakartaSans-Bold.ttf", "fonts/PlusJakartaSans-ExtraBold.ttf"];
  const SAVED = ["settings.json", "vault.json"];  // the coach's own files, kept on the phone between visits
  const $ = id => document.getElementById(id);
  const stage = $("stage"), cam = $("cam"), ui = $("ui"), clipFrame = $("clip"), ctx = ui.getContext("2d"), msg = $("cmsg");
  const grab = document.createElement("canvas"), gctx = grab.getContext("2d", { willReadFrequently: true });
  const test = new URLSearchParams(location.search).get("test");  // ?test=picture.jpg: a still picture as the camera
  let py = null, loading = null, active = false, running = false, shape = null;
  let kc = 1, kpx = 1, source = null, playing = null, stream = null, starting = false, camFailed = false;

  function status(text, frac) { $("cstatus").textContent = text; if (frac != null) $("cbar").firstChild.style.width = frac * 100 + "%"; }

  // the phone's safe area: what the Dynamic Island, rounded corners and home bar leave free
  const probe = document.createElement("div");
  probe.style.cssText = "position:fixed;left:0;top:0;visibility:hidden;pointer-events:none;padding:" +
    "env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left)";
  document.body.appendChild(probe);
  function insets() {
    const cs = getComputedStyle(probe), inset = n => parseFloat(cs["padding" + n]) || 0;
    return { l: inset("Left"), r: inset("Right"), t: inset("Top"), b: inset("Bottom") };
  }
  function screenShape() {  // the layout height that fills this phone exactly, and the room kept for the home bar
    const { l, r, t, b } = insets(), k0 = (innerWidth - l - r) / W;
    return { h: Math.round((innerHeight - t) / k0), bottom: Math.max(0, b - 26) / k0 };
  }
  function fit() {  // layout units -> CSS pixels (kc) and canvas pixels (kpx), bottom-aligned under the top inset
    const { l, r, t } = insets(), aw = innerWidth - l - r, ah = innerHeight - t;
    kc = Math.min(aw / W, ah / H);
    kpx = Math.min(1, Math.round(kc * devicePixelRatio * 100) / 100);
    Object.assign(stage.style, { width: W * kc + "px", height: H * kc + "px",
      left: l + (aw - W * kc) / 2 + "px", top: t + Math.max(0, ah - H * kc) + "px" });
    Object.assign(cam.style, { left: CAM[0] * kc + "px", top: CAM[1] * kc + "px", width: (CAM[2] - CAM[0]) * kc + "px",
      height: (CAM[3] - CAM[1]) * kc + "px", borderRadius: 26 * kc + "px" });
    if (py) document.documentElement.style.setProperty("--u", kc + "px");  // the tab bar where this layout keeps it
  }
  let reshapeTimer = 0;
  function reshape() {  // the usable screen changed shape since the layout was made: lay out again to fill it
    if (!py || !shape) { fit(); return; }
    const now = screenShape();
    if (Math.abs(now.h - shape.h) > 6 || Math.abs(now.bottom - shape.bottom) > 4) {
      shape = now;
      [W, H, ...CAM] = py.globals.get("relayout")(now.h, now.bottom).toJs();
    }
    fit();
  }
  addEventListener("resize", () => { if (!active) return; clearTimeout(reshapeTimer); reshapeTimer = setTimeout(reshape, 250); fit(); });
  addEventListener("orientationchange", () => setTimeout(() => active && reshape(), 300));

  async function startCamera() {
    if (test) {
      const img = new Image(); img.src = test; await img.decode();
      source = { el: img, w: img.naturalWidth, h: img.naturalHeight };
      cam.poster = test;
      return;
    }
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: false,
        video: { facingMode: "user", width: { ideal: 1280 }, height: { ideal: 720 } } });
      if (!active) { stream.getTracks().forEach(tr => tr.stop()); stream = null; return; }  // left the tab meanwhile
      cam.srcObject = stream;
      await cam.play();
      source = { el: cam };
    } catch (e) {
      camFailed = true;  // don't ask again every frame; try again next time the Coach tab opens
      if (py) py.globals.get("camera_failed")(String(e.name || e.message));
    }
  }
  async function setCamera(on) {  // the camera only runs on the camera screen
    if (test) { if (on && !source) await startCamera(); return; }
    if (!on) camFailed = false;
    if (on && !stream && !starting && !camFailed) {
      starting = true; await startCamera(); starting = false;
    } else if (!on && stream) {
      stream.getTracks().forEach(tr => tr.stop());
      stream = null; cam.srcObject = null; source = null;
    }
  }

  function frame() {  // the newest camera picture, at most 960 wide (the reader works at 640 anyway)
    if (!source) return null;
    const vw = source.w || cam.videoWidth, vh = source.h || cam.videoHeight;
    if (!vw || !vh) return null;
    const s = Math.min(1, 960 / Math.max(vw, vh)), w = Math.round(vw * s), h = Math.round(vh * s);
    if (grab.width !== w || grab.height !== h) { grab.width = w; grab.height = h; }
    gctx.drawImage(source.el, 0, 0, w, h);
    return { data: gctx.getImageData(0, 0, w, h).data, w, h };
  }
  function save() {  // copy the coach's settings and vault out of Python's files into the phone's storage
    for (const name of SAVED) {
      try { localStorage.setItem("cc:" + name, py.FS.readFile(name, { encoding: "utf8" })); } catch (e) {}
    }
  }
  function showClip(clip) {
    const key = clip ? clip.get("id") + ":" + clip.get("start") : null;
    if (clip) {
      const b = clip.get("box").toJs();
      Object.assign(clipFrame.style, { display: "block", left: b[0] * kc + "px", top: b[1] * kc + "px",
        width: (b[2] - b[0]) * kc + "px", height: (b[3] - b[1]) * kc + "px", borderRadius: 14 * kc + "px" });
    } else clipFrame.style.display = "none";
    if (key !== playing) {
      clipFrame.src = clip ? `https://www.youtube-nocookie.com/embed/${clip.get("id")}?start=${clip.get("start")}` +
        "&autoplay=1&playsinline=1&rel=0&modestbranding=1" : "about:blank";
      playing = key;
    }
  }

  let saved = -1, wake = null;  // wake(): a touch ends the idle wait at once, so the screen answers straight away
  async function loop() {
    const step = py.globals.get("step");
    while (active) {
      const f = frame();
      let r;
      try {
        r = step(f ? f.data : null, f ? f.w : 0, f ? f.h : 0, kpx, performance.now());
      } catch (e) {
        console.error(e); status("Something went wrong: " + e.message); msg.style.display = "flex"; return;
      }
      const img = r.get("img");
      if (img) {  // the whole picture, or just a band of it (the camera part)
        const w = r.get("w"), h = r.get("h"), buf = img.getBuffer("u8clamped");
        if (!r.get("part") && (ui.width !== w || ui.height !== h)) { ui.width = w; ui.height = h; }
        let data;
        try { data = new ImageData(buf.data, w, h); } catch (e) { data = new ImageData(new Uint8ClampedArray(buf.data), w, h); }
        ctx.putImageData(data, r.get("x"), r.get("y"));
        buf.release(); img.destroy();
      }
      const clip = r.get("clip");
      showClip(active ? clip : null);
      if (clip) clip.destroy();
      const cards = r.get("cards");
      if (cards != null) window.openCards?.(cards);
      cam.style.visibility = active && r.get("camera") ? "visible" : "hidden";
      const camOn = r.get("camera_on") && active, rev = r.get("saved");
      r.destroy();
      setCamera(camOn);
      if (rev !== saved) { saved = rev; save(); }
      await new Promise(res => {  // in step with the screen while the camera runs; a gentle pace otherwise
        if (camOn && f) requestAnimationFrame(() => res());
        else { const id = setTimeout(res, 40); wake = () => { clearTimeout(id); wake = null; res(); }; }
      });
    }
  }
  function run() { if (!running && py && active) { running = true; loop().finally(() => { running = false; }); } }

  function loadScript(src) {
    return new Promise((res, rej) => {
      const s = document.createElement("script");
      s.src = src; s.crossOrigin = "anonymous";  // a CORS copy, so the offline cache can keep it
      s.onload = res; s.onerror = () => rej(new Error("Python didn't download. Check the internet and open Coach again."));
      document.head.appendChild(s);
    });
  }
  async function load() {
    msg.style.display = "flex";
    status("Starting Python…", 0.05);
    if (!window.loadPyodide) await loadScript(PYODIDE + "pyodide.js");
    const p = await loadPyodide({ indexURL: PYODIDE });
    status("Loading the cube reader (OpenCV)…", 0.25);
    await p.loadPackage(["numpy", "opencv-python", "pillow"]);
    status("Loading algorithms…", 0.8);
    p.FS.mkdirTree("/app/fonts");
    await Promise.all(FILES.map(async name => {
      const r = await fetch(name);
      if (!r.ok) throw new Error("missing " + name);
      p.FS.writeFile("/app/" + name, new Uint8Array(await r.arrayBuffer()));
    }));
    for (const name of SAVED) {  // what this phone saved last time, or what came over from the PC
      let text = localStorage.getItem("cc:" + name);
      if (text == null) { const r = await fetch("start-" + name); text = r.ok ? await r.text() : null; }
      if (text != null) p.FS.writeFile("/app/" + name, text);
    }
    p.FS.chdir("/app");
    shape = screenShape();
    p.FS.writeFile("/app/screen.json", JSON.stringify(shape));  // so the layout matches this phone's shape
    await p.runPythonAsync("import sys; sys.path.insert(0, '/app'); from web_main import *");
    [W, H, ...CAM] = p.runPython("[app.W, app.H, *app.CAM_BOX]").toJs();
    py = p;
    fit();
    setTimeout(reshape, 800); setTimeout(reshape, 2500);  // the safe area can settle after the first paint
    msg.style.display = "none";
  }

  window.coachShow = () => {
    active = true;
    fit();
    if (py) { py.globals.get("arrive")(); run(); return; }
    if (!loading) loading = load().then(run).catch(e => {
      console.error(e); status("Couldn't start the coach. " + (e.message || e)); loading = null;
    });
  };
  window.coachHide = () => {
    active = false;
    cam.style.visibility = "hidden";
    if (wake) wake();
    setCamera(false);
    showClip(null);
    units();  // the timer tabs' own layout unit again
  };
  window.coachBack = () => !!(py && active && py.globals.get("back")());

  // taps and drags on the coach, in layout units
  let down = null, flingId = 0;
  const layout = e => { const rect = ui.getBoundingClientRect(); return [(e.clientX - rect.left) / kc, (e.clientY - rect.top) / kc]; };
  function fling(v) {  // v: layout units per ms; slows down the way iPhone lists do
    const id = ++flingId;
    let last = performance.now();
    const go = now => {
      if (id !== flingId || !active) return;
      const dt = Math.min(40, now - last); last = now;
      py.globals.get("drag")(v * dt);
      v *= Math.pow(0.998, dt);
      if (wake) wake();
      if (Math.abs(v) > 0.02) requestAnimationFrame(go);
    };
    requestAnimationFrame(go);
  }
  ui.addEventListener("pointerdown", e => {
    if (!py || !active) return;
    flingId++;  // a touch stops a fling
    setTimeout(() => wake && wake(), 0);
    const [x, y] = layout(e);
    py.globals.get("press")(x, y, performance.now());
    down = { x: e.clientX, y: e.clientY, last: e.clientY, moved: false, acc: 0 };
  });
  ui.addEventListener("pointermove", e => {
    if (!down || !py) return;
    if (Math.hypot(e.clientX - down.x, e.clientY - down.y) > 10) down.moved = true;
    if (!down.moved) return;
    const now = performance.now(), step = (e.clientY - down.last) / kc;
    down.v = 0.7 * (down.v || 0) + 0.3 * step / Math.max(1, now - (down.t || now - 16)); down.t = now;
    down.acc += step; down.last = e.clientY;
    if (py.globals.get("drag")(down.acc)) down.acc = 0;
    if (wake) wake();  // show the scroll on the next frame, not after the idle wait
  });
  ui.addEventListener("pointercancel", () => { if (down && py) py.globals.get("unpress")(); down = null; });
  ui.addEventListener("pointerup", e => {
    if (!down || !py) return;
    setTimeout(() => wake && wake(), 0);
    const dx = e.clientX - down.x;
    if (Math.abs(dx) > 60 && Math.abs(dx) > 2 * Math.abs(e.clientY - down.y) && py.runPython("bool(coach.sheet.get('puzzles'))"))
      window.coachBack();  // a sideways swipe closes a group's puzzles
    else if (down.moved && Math.abs(down.v || 0) > 0.15 && performance.now() - down.t < 80 && py.globals.get("can_fling")())
      fling(down.v);  // a flick keeps going and slows down, like any phone list
    if (!down.moved) {
      const [x, y] = layout(e);
      if (py.globals.get("click")(x, y) === "full")
        document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen?.();
      py.globals.get("take_effects")();
    } else py.globals.get("unpress")();
    down = null;
  });
})();
