// Flashcards for one case: a card for every move of its algorithm, each showing the real cube just before that move
// (yellow on top, green in front), so every card starts where the one before it ends. Play turns them one after
// another at the speed the slider sets; a tap on a card plays from there. Data: cards.json, made by update_web.py.
(() => {
  const DATA = new URL("cards.json", document.currentScript.src);
  const COL = { U: "#ffd400", D: "#f4f4ee", F: "#14bc62", B: "#266eff", R: "#ff8810", L: "#ea303a" };

  // ---- the cube: cfop.py's sticker model (URFDLB order, x right, y up, z toward you)
  const AX = { U: [0, 1, 0], R: [1, 0, 0], F: [0, 0, 1], D: [0, -1, 0], L: [-1, 0, 0], B: [0, 0, -1] };
  const ST = [];
  for (const f of "URFDLB") for (let r = 0; r < 3; r++) for (let c = 0; c < 3; c++)
    ST.push({ p: { U: [c - 1, 1, r - 1], R: [1, 1 - r, 1 - c], F: [c - 1, 1 - r, 1], D: [c - 1, -1, 1 - r],
                   L: [-1, 1 - r, c - 1], B: [1 - c, 1 - r, -1] }[f], n: AX[f] });
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const add = (a, b, k = 1) => [a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k];
  function rot(v, a, t) {  // v turned t radians about the unit axis a (right-hand rule)
    const c = Math.cos(t), s = Math.sin(t), k = cross(a, v), d = dot(a, v) * (1 - c);
    return [0, 1, 2].map(i => v[i] * c + k[i] * s + a[i] * d);
  }
  const key = (p, n) => p.map(Math.round).join() + "|" + n.map(Math.round).join();
  const IDX = new Map(ST.map((s, i) => [key(s.p, s.n), i]));
  const SLICE = { M: ["L", [0]], E: ["D", [0]], S: ["F", [0]], x: ["R", [1, 0, -1]], y: ["U", [1, 0, -1]], z: ["F", [1, 0, -1]] };
  function parse(tok) {  // "R'" -> the axis it turns about, the layers it takes, and how far (radians, + = anticlockwise)
    const [, f, w, a, p, b] = /^([URFDLBurfdlbMESxyz])(w?)(2?)('?)(2?)$/.exec(tok);
    const [axis, layers] = SLICE[f] || (w || f !== f.toUpperCase() ? [f.toUpperCase(), [1, 0]] : [f, [1]]);
    return { a: AX[axis], layers, half: !!(a || b), t: (a || b ? 2 : 1) * (p ? 1 : -1) * Math.PI / 2 };
  }
  const takes = (mv, s) => mv.layers.includes(Math.round(dot(s.p, mv.a)));
  function apply(state, mv) {
    const out = state.split("");
    ST.forEach((s, i) => { if (takes(mv, s)) out[IDX.get(key(rot(s.p, mv.a, mv.t), rot(s.n, mv.a, mv.t)))] = state[i]; });
    return out.join("");
  }

  // ---- the picture: the cube as you hold it, seen from the front, a little from the right and above
  const view = v => rot(rot(v, [0, 1, 0], -0.6), [1, 0, 0], 0.52);
  const SC = 18.4, P = v => { const w = view(v); return (50 + w[0] * SC).toFixed(1) + "," + (50 - w[1] * SC).toFixed(1); };
  const LIGHT = (() => { const l = [-0.35, 0.75, 0.55], n = Math.hypot(...l); return l.map(v => v / n); })();
  function shade(hex, nv) {  // faces turned from the light a touch darker; gentle, so yellow stays yellow
    const k = 0.86 + 0.14 * Math.max(0, dot(nv, LIGHT)), n = parseInt(hex.slice(1), 16);
    return `rgb(${[n >> 16, (n >> 8) & 255, n & 255].map(c => Math.round(c * k)).join()})`;
  }
  const BODY = "#1c1c1f", INSIDE = "#2c2c31";  // the plastic, and the inside you see while a layer turns
  const others = a => [0, 1, 2].filter(i => !a[i]).map(i => { const e = [0, 0, 0]; e[i] = 1; return e; });
  const rect = (c, e1, h1, e2, h2) => [add(add(c, e1, -h1), e2, -h2), add(add(c, e1, h1), e2, -h2),
                                       add(add(c, e1, h1), e2, h2), add(add(c, e1, -h1), e2, h2)];
  const ARC = [0, 1, 2, 3].map(k => k * Math.PI / 6);
  function sticker(c, [e1, e2]) {  // a sticker: a square with rounded corners, lying on its face
    const h = 0.43, r = 0.11, pts = [];
    [[1, 1], [-1, 1], [-1, -1], [1, -1]].forEach(([sx, sy], q) => {
      const cc = add(add(c, e1, sx * (h - r)), e2, sy * (h - r));
      for (const a of ARC) { const g = a + q * Math.PI / 2; pts.push(add(add(cc, e1, Math.cos(g) * r), e2, Math.sin(g) * r)); }
    });
    return pts;
  }
  const poly = (pts, fill, edge = 0) => `<polygon points="${pts.map(P).join(" ")}" fill="${fill}"` +
    (edge ? ` stroke="${fill}" stroke-width="${edge}" stroke-linejoin="round"/>` : "/>");
  function cubeSvg(state, mv, t, arrow) {
    // the cube as blocks along the move's axis (the part that turns, the parts that don't); each block is a solid
    // box with its stickers on it, and the blocks are drawn far one first
    const a = mv ? mv.a : [0, 1, 0], turning = l => !!mv && t !== 0 && mv.layers.includes(l), blocks = [];
    for (const l of [-1, 0, 1]) {
      const last = blocks[blocks.length - 1];
      if (last && last.turn === turning(l)) last.ls.push(l); else blocks.push({ turn: turning(l), ls: [l] });
    }
    if (dot(view(a), [0, 0, 1]) < 0) blocks.reverse();
    const [s1, s2] = others(a.map(Math.abs));
    let out = "";
    for (const b of blocks) {
      const tf = v => (b.turn ? rot(v, a, t) : v), seen = n => view(tf(n))[2] > 1e-6;
      const lo = Math.min(...b.ls) - 0.5, hi = Math.max(...b.ls) + 0.5, mid = a.map(v => v * (lo + hi) / 2);
      const len = (hi - lo) / 2;
      for (const [n, c, e1, h1, e2, h2, inside] of [  // the box: both ends along the axis, then its four sides
        [a.map(v => -v), a.map(v => v * lo), s1, 1.5, s2, 1.5, lo > -1.5], [a, a.map(v => v * hi), s1, 1.5, s2, 1.5, hi < 1.5],
        [s1, add(mid, s1, 1.5), a, len, s2, 1.5], [s1.map(v => -v), add(mid, s1, -1.5), a, len, s2, 1.5],
        [s2, add(mid, s2, 1.5), a, len, s1, 1.5], [s2.map(v => -v), add(mid, s2, -1.5), a, len, s1, 1.5]])
        if (seen(n)) out += poly(rect(c, e1, h1, e2, h2).map(tf), inside ? INSIDE : BODY, 1.6);
      ST.forEach((s, i) => {
        if (!b.ls.includes(Math.round(dot(s.p, a))) || !seen(s.n)) return;
        out += poly(sticker(add(s.p, s.n, 0.5), others(s.n.map(Math.abs))).map(tf), shade(COL[state[i]], view(tf(s.n))));
      });
    }
    return `<svg viewBox="0 0 100 100">${out}${arrow && mv ? arrowSvg(mv) : ""}</svg>`;
  }
  function arrowSvg(mv) {  // a line over the layer that turns, the way it turns, and a dot where the finger pushes
    const a = mv.a, k = a.findIndex(v => v), u = [0, 0, 0];
    u[(k + 1) % 3] = 1;
    const v = cross(a, u), h = 1.62, mid = mv.layers.reduce((s, l) => s + l, 0) / mv.layers.length;
    const C = [[h, -h], [h, h], [-h, h], [-h, -h]], at = ([x, y]) => add(add(a.map(q => q * mid), u, x), v, y);
    const seen = [u, v, u.map(q => -q), v.map(q => -q)].map(n => dot(view(n), [0, 0, 1]) > 0);
    const i = [0, 1, 2, 3].find(j => seen[j] && seen[(j + 1) % 4]);
    const lerp = (p, q, f) => [p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f];
    const c0 = C[i], c1 = C[(i + 1) % 4], c2 = C[(i + 2) % 4];
    let pts = [lerp(c0, c1, 0.16), lerp(c0, c1, 0.9), lerp(c1, c2, 0.1), lerp(c1, c2, 0.84)].map(at).map(P);
    if (mv.t < 0) pts = pts.reverse();  // that loop runs anticlockwise: a clockwise move goes the other way
    const xy = pts.map(p => p.split(",").map(Number)), [ex, ey] = xy[3], [px, py] = xy[2];
    const g = Math.atan2(ey - py, ex - px), hd = (r, d) => `${(ex + Math.cos(g + r) * d).toFixed(1)},${(ey + Math.sin(g + r) * d).toFixed(1)}`;
    const d = "M" + pts.join(" L"), [sx, sy] = xy[0];
    return `<path d="${d}" fill="none" stroke="#fff" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>` +
      `<path d="${d}" fill="none" stroke="#18181b" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>` +
      `<polygon points="${hd(0, 2.6)} ${hd(2.45, 7)} ${hd(-2.45, 7)}" fill="#18181b" stroke="#fff" stroke-width="1.2" stroke-linejoin="round"/>` +
      `<circle cx="${sx}" cy="${sy}" r="3.8" fill="#6366f1" stroke="#fff" stroke-width="1.5"/>` +
      (mv.half ? `<text x="${(ex + 6).toFixed(1)}" y="${(ey + 10).toFixed(1)}" font-size="10" font-weight="800" fill="#18181b" stroke="#fff" stroke-width="2.4" paint-order="stroke">×2</text>` : "");
  }

  // ---- which finger does each move (a plain default; the video shows the teacher's own way)
  const HOW = {
    R: ["R", "wrist", "Turn your right wrist up, away from you."],
    "R'": ["R", "wrist", "Turn your right wrist down, toward you."],
    R2: ["R", "wrist", "Two right wrist turns, or one big push."],
    L: ["L", "wrist", "Turn your left wrist down, toward you."],
    "L'": ["L", "wrist", "Turn your left wrist up, away from you."],
    L2: ["L", "wrist", "Two left wrist turns."],
    U: ["R", "index", "Flick the top layer to the left with your right index."],
    "U'": ["L", "index", "Flick the top layer to the right with your left index."],
    U2: ["R", "index", "Two quick flicks to the left: right index, then middle."],
    D: ["L", "ring", "Pull the bottom layer toward you with your left ring finger."],
    "D'": ["R", "ring", "Pull the bottom layer toward you with your right ring finger."],
    D2: ["L", "ring", "Two pulls on the bottom layer with your ring fingers."],
    F: ["R", "index", "Pull the front face down on the right with your right index."],
    "F'": ["L", "index", "Pull the front face down on the left with your left index."],
    F2: ["R", "index", "Two pulls down on the front face."],
    B: ["R", "ring", "Push the back face up on the right with your right ring finger."],
    "B'": ["L", "ring", "Push the back face up on the left with your left ring finger."],
    M: ["L", "ring", "Push the middle layer up at the back with your left ring finger."],
    "M'": ["L", "ring", "Push the middle layer down at the back with your left ring finger."],
    M2: ["L", "ring", "Two pushes on the middle layer."],
    S: ["R", "index", "Turn the middle layer between front and back, the way F goes."],
    "S'": ["L", "index", "Turn the middle layer between front and back, the way F' goes."],
    x: ["", "cube", "Turn the whole cube up, the way R goes."],
    "x'": ["", "cube", "Turn the whole cube down, the way R' goes."],
    y: ["", "cube", "Turn the whole cube to the left, the way U goes."],
    "y'": ["", "cube", "Turn the whole cube to the right, the way U' goes."],
    z: ["", "cube", "Tilt the whole cube to the right, the way F goes."],
    "z'": ["", "cube", "Tilt the whole cube to the left, the way F' goes."],
  };
  function how(tok) {  // wide moves (r, Rw) are the same finger as their face, taking two layers
    const plain = tok.replace("w", "").replace(/^[urfdlb]/, c => c.toUpperCase()).replace("2'", "2");
    const h = HOW[plain] || HOW[plain.replace("'", "")] || ["R", "wrist", ""];
    const wide = plain !== tok.replace("2'", "2") && !"MESxyz".includes(tok[0]);
    return { hand: h[0], finger: h[1], text: wide ? h[2].replace(/\.$/, ", two layers at once.") : h[2],
             label: h[1] === "cube" ? "Whole cube" : `${h[0]} ${h[1]}` };
  }
  function handSvg(side, finger) {  // your hand from behind while holding the cube, the finger to use lit
    if (finger === "cube") return `<svg viewBox="0 0 48 48"><path d="M38 24a14 14 0 1 1-4.1-9.9" fill="none" stroke="#6366f1" stroke-width="4.5" stroke-linecap="round"/><polygon points="36,6 37,18 25,16" fill="#6366f1"/></svg>`;
    const lit = "#6366f1", skin = "#f2d3bd", edge = "#c4987a";
    const fill = n => (finger === n ? lit : skin), stroke = n => (finger === n ? "#4338ca" : edge);
    let out = "";
    for (const [n, x, y, w, h] of [["pinky", 147, 62, 21, 60], ["ring", 121, 40, 23, 82], ["middle", 95, 30, 24, 92], ["index", 69, 40, 23, 82]])
      out += `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${w / 2}" fill="${fill(n)}" stroke="${stroke(n)}" stroke-width="5"/>`;
    out += `<rect x="62" y="98" width="110" height="96" rx="34" fill="${fill("wrist")}" stroke="${stroke("wrist")}" stroke-width="5"/>`;
    out += `<rect x="30" y="112" width="24" height="70" rx="12" transform="rotate(-38 42 147)" fill="${fill("thumb")}" stroke="${stroke("thumb")}" stroke-width="5"/>`;
    out += `<rect x="82" y="188" width="70" height="34" rx="10" fill="${skin}" stroke="${edge}" stroke-width="5"/>`;
    return `<svg viewBox="0 20 240 210"><g${side === "L" ? ` transform="translate(240 0) scale(-1 1)"` : ""}>${out}</g></svg>`;
  }

  // ---- the screen
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  const mmss = s => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  let all = null, root = null, cur = null, speed = +(localStorage.getItem("cc:cards-speed") ?? 45);
  const el = (sel) => root.querySelector(sel);
  function build() {
    root = document.createElement("div");
    root.className = "fc";
    root.hidden = true;
    root.innerHTML = `<div class="fc-head"><button class="fc-x" aria-label="Close"><svg viewBox="0 0 24 24" width="18" height="18"><path d="M6 6l12 12M18 6 6 18" stroke="currentColor" stroke-width="2.6" stroke-linecap="round"/></svg></button>` +
      `<div class="fc-title"><b></b><span></span></div><button class="fc-vid" aria-label="Watch the video"></button></div>` +
      `<div class="fc-grid"><div class="fc-in"></div></div>` +
      `<div class="fc-foot"><div class="fc-how"><div class="fc-big"></div><div class="fc-say"><div class="fc-hand"></div><p></p></div></div>` +
      `<div class="fc-ctl"><button class="fc-play"></button><button class="fc-puzb">Puzzle</button><label>Slow<input type="range" min="0" max="100" aria-label="Speed"></label><span>Fast</span></div></div>` +
      `<div class="fc-video" hidden><iframe allow="autoplay; encrypted-media; picture-in-picture" allowfullscreen></iframe><button>Back to the cards</button></div>` +
      `<div class="fc-puz" hidden><div class="fc-head"><button class="fc-x" aria-label="Back to the moves"><svg viewBox="0 0 24 24" width="18" height="18"><path d="M15 5l-7 7 7 7" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg></button>` +
      `<div class="fc-title"><b></b><span></span></div></div><div class="fc-plist"></div></div>`;
    document.body.appendChild(root);
    el(".fc-x").onclick = close;
    el(".fc-play").onclick = () => (cur.playing ? pause() : play(cur.i >= cur.moves.length ? 0 : cur.i));
    const range = el(".fc-ctl input");
    range.value = speed;
    range.oninput = () => { speed = +range.value; localStorage.setItem("cc:cards-speed", speed); };
    el(".fc-in").onclick = e => { const c = e.target.closest(".fc-card"); if (c) play(+c.dataset.i); };
    el(".fc-vid").onclick = video;
    el(".fc-video button").onclick = () => video(false);
    el(".fc-puzb").onclick = () => puzzle();
    el(".fc-puz .fc-x").onclick = () => puzzle(false);
    swipes();
    addEventListener("resize", () => { if (!root.hidden) fit(); });
    document.addEventListener("visibilitychange", () => { if (document.hidden && cur) pause(); });
  }
  function fit() {  // the biggest cards that fit on the screen, all of them; a chunk kept on one line while the
    // cards can stay a fair size (a Sune, 7 moves, has to wrap on a phone)
    const g = el(".fc-grid"), inner = el(".fc-in"), rows = [...root.querySelectorAll(".fc-row")];
    const whole = () => rows.every(r => r.offsetHeight < r.firstElementChild.offsetHeight * 1.5);
    for (const [wrap, least] of [[false, 62], [true, 30]])
      for (let s = Math.min(170, g.clientWidth / 2.3); s > least; s *= 0.96) {
        root.style.setProperty("--s", s.toFixed(1) + "px");
        if (inner.offsetHeight <= g.clientHeight - 12 && (wrap || whole())) return;
      }
  }
  function card(k, label, sub) {
    return `<div class="fc-card" data-i="${k}"><b>${esc(label)}</b><div class="fc-cube">${cubeSvg(cur.states[k], cur.moves[k]?.mv, 0, true)}</div><small>${esc(sub)}</small></div>`;
  }
  async function open(i) {
    if (!all) all = await (await fetch(DATA)).json();
    const e = all[i];
    if (!e) return;
    if (!root) build();
    stop();
    const moves = [];
    for (const [, toks] of e.chunks) for (const tok of toks) moves.push({ tok, mv: parse(tok), how: how(tok) });
    const states = [e.state];
    for (const m of moves) states.push(apply(states[states.length - 1], m.mv));
    cur = { e, moves, states, i: 0, phase: 0, p: 0, playing: false };
    el(".fc-title b").textContent = e.name;
    el(".fc-title span").textContent = `${e.tab} · ${moves.length} moves`;
    const vid = el(".fc-vid");
    vid.hidden = !e.video;
    el(".fc-puzb").hidden = !e.puzzles?.length;
    if (e.video) vid.innerHTML = `<svg viewBox="0 0 12 12" width="10" height="10"><path d="M2 1.2 10.5 6 2 10.8z" fill="currentColor"/></svg>${mmss(e.video.start)}`;
    let html = "", k = 0;
    for (const [name, toks] of e.chunks) {
      html += `<div class="fc-grp"><div class="fc-row">`;
      for (const tok of toks) { html += card(k, tok, moves[k].how.label); k++; }
      html += `</div><div class="fc-name">${esc(name || "")}</div></div>`;
    }
    html += `<div class="fc-grp end"><div class="fc-row">${card(k, "✓", "Result")}</div><div class="fc-name">Done</div></div>`;
    el(".fc-in").innerHTML = html;
    cur.cards = [...root.querySelectorAll(".fc-card")];
    rest();
    root.hidden = false;
    fit();
    document.fonts?.ready.then(() => { if (!root.hidden) fit(); });  // the labels' font can land after the first fit
    say();
  }
  function say() {  // the line under the cards: the move playing (or what to do), with its finger lit
    const m = cur.moves[cur.i], p = el(".fc-how p"), done = cur.i >= cur.moves.length;
    const started = cur.playing || cur.i > 0 || cur.phase > 0 || cur.p > 0;
    el(".fc-hand").innerHTML = m && started ? handSvg(m.how.hand, m.how.finger) : handSvg("R", "");
    p.innerHTML = done ? "<b>Done.</b> That's where the algorithm leaves the cube." :
      started ? `<b>${esc(m.tok)} · ${esc(m.how.label)}</b> ${esc(m.how.text)}` :
      "<b>Press Play</b> to watch the big cube do it, or tap a card to start there.";
    el(".fc-play").textContent = cur.playing ? "Pause" : done ? "Again" : "Play";
  }
  // the player: one bigger cube under the cards does every move; the card for the move playing gets a ring
  function big(state, mv, t, arrow) { el(".fc-big").innerHTML = cubeSvg(state, mv, t, arrow); }
  function rest() {  // the player at rest: the cube before the next move, with its arrow; after the end, back at the start
    const k = cur.i < cur.moves.length ? cur.i : 0;
    big(cur.states[k], cur.moves[k].mv, 0, true);
  }
  function play(from) {
    if (cur.i !== from || cur.i >= cur.moves.length) {
      cur.cards[Math.min(cur.i, cur.moves.length)].classList.remove("on");
      cur.i = from; cur.phase = 0; cur.p = 0;
    }
    cur.cards[cur.i].classList.add("on");
    if (from >= cur.moves.length) { cur.playing = false; rest(); say(); return; }
    cur.playing = true;
    cur.last = performance.now();
    say();
    requestAnimationFrame(tick);
  }
  function pause() { if (cur) { cur.playing = false; say(); } }
  function stop() { if (cur) { cur.playing = false; cur.cards?.forEach(c => c.classList.remove("on")); } }
  function tick(now) {  // a move turns (phase 0), its result shows for a moment (phase 1), then the next move
    if (!cur || !cur.playing || root.hidden) return;
    const turn = 1800 * Math.pow(0.14, speed / 100) * (cur.moves[cur.i].mv.half ? 1.5 : 1);
    cur.p += Math.min(80, now - cur.last) / (cur.phase === 0 ? turn : turn * 0.45);
    cur.last = now;
    if (cur.p >= 1) {
      cur.p = 0;
      if (cur.phase === 0) { cur.phase = 1; big(cur.states[cur.i + 1], null, 0, false); }
      else {
        cur.cards[cur.i].classList.remove("on");
        cur.i++; cur.phase = 0;
        cur.cards[cur.i].classList.add("on");
        if (cur.i >= cur.moves.length) { cur.playing = false; rest(); say(); return; }
        say();
      }
    }
    if (cur.phase === 0) {
      const mv = cur.moves[cur.i].mv, e = cur.p * cur.p * (3 - 2 * cur.p);
      big(cur.states[cur.i], mv, mv.t * e, false);
    }
    requestAnimationFrame(tick);
  }
  function video(show = true) {
    const box = el(".fc-video"), v = cur.e.video;
    if (show && !navigator.onLine) { el(".fc-how p").innerHTML = "<b>The video needs internet.</b> The cards work without it."; return; }
    if (show) pause();
    box.hidden = !show;
    const old = box.querySelector("iframe"), frame = old.cloneNode();  // a new frame each time: changing the old one's
    frame.src = show ? `https://www.youtube-nocookie.com/embed/${v.id}?start=${v.start}&autoplay=1&playsinline=1&rel=0&modestbranding=1` : "about:blank";
    old.replaceWith(frame);  // address would add a page to go back to, and iOS would take over the swipe again
  }
  function puzzle(show = true) {  // this case's own set scrambles (puzzles.json), and no other case's
    const { name, puzzles } = cur.e;
    el(".fc-puz").hidden = !show;
    if (!show) return;
    pause();
    el(".fc-puz .fc-title b").textContent = `${name} puzzle`;
    el(".fc-puz .fc-title span").textContent = "Start solved, yellow on top, green in front";
    el(".fc-plist").innerHTML = puzzles.map(({ scramble, first }) =>
      `<div class="fc-pz"><small>${["Scramble", "One F2L pair out", "Two F2L pairs out"][first.length]}</small><b>${esc(scramble)}</b><ol>` +
      first.map(([n, alg, slot]) => `<li><span>${esc(n)}, ${esc(slot)}</span>${esc(alg)}</li>`).join("") +
      `<li><span>${esc(name)}</span>${first.length ? "Then solve the case you land in." : "Solve the case you land in."}</li></ol></div>`).join("");
  }
  function swipes() {  // a sideways swipe, either way, slides the top screen off: the puzzle first, then the cards
    let s = null;
    root.addEventListener("pointerdown", e => {
      if (e.isPrimary) s = e.target.closest("input, .fc-video") ? null : { x: e.clientX, y: e.clientY };
    });
    root.addEventListener("pointermove", e => {
      if (!s || !e.isPrimary) return;
      const dx = e.clientX - s.x, dy = e.clientY - s.y;
      if (!s.top) {
        if (Math.hypot(dx, dy) < 10) return;
        if (Math.abs(dx) < Math.abs(dy)) { s = null; return; }
        s.top = el(".fc-puz").hidden ? root : el(".fc-puz");
        s.top.style.transition = "none";
        root.setPointerCapture(e.pointerId);  // so letting go on a card doesn't count as a tap on it
      }
      s.top.style.transform = `translateX(${dx}px)`;
    });
    const up = e => {
      if (!s || !e.isPrimary) return;
      const { top, x } = s, dx = e.clientX - x;
      s = null;
      if (!top) return;
      const off = e.type === "pointerup" && Math.abs(dx) > 60;
      top.style.transition = "transform .18s ease-out";
      top.style.transform = off ? `translateX(${dx < 0 ? -100 : 100}%)` : "";
      if (off) setTimeout(() => { if (top === root) close(); else puzzle(false); top.style.transition = top.style.transform = ""; }, 180);
    };
    // the swipe is ours: otherwise the browser thinks the page is still coasting and swallows the next tap
    root.addEventListener("touchmove", e => { if (s?.top && e.cancelable) e.preventDefault(); }, { passive: false });
    root.addEventListener("pointerup", up);
    root.addEventListener("pointercancel", up);
  }
  function close() { if (!root || root.hidden) return false; video(false); puzzle(false); stop(); root.hidden = true; return true; }
  window.openCards = open;
  window.cardsBack = () => {  // Esc or Android's back button: the video first, then the puzzle, then the cards
    if (!root || root.hidden) return false;
    if (!el(".fc-video").hidden) video(false); else if (!el(".fc-puz").hidden) puzzle(false); else close();
    return true;
  };
  window._cards = { parse, apply, cubeSvg };  // for the checks
})();
