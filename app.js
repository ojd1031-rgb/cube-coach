"use strict";
/* Cube Coach's timer screens (Timer, Times, Stats, Sessions) as a normal page: a touch is answered at once and the
   lists scroll the phone's own way. The logic is timer_core.py's, kept line for line so the PC and the phone agree;
   the Coach tab (coach.js) runs the PC app's own Python for the camera and the Algorithms. */

// ============================== the logic (timer_core.py) ==============================
const DNF = "DNF", FACES = "URFDLB", AXIS = { U: 0, D: 0, R: 1, L: 1, F: 2, B: 2 };
const AVERAGES = [5, 12, 25, 50, 100];
const KINDS = { normal: "Normal", compsim: "Comp Sim", playground: "Playground" };
const KEEP_DELETED = 60 * 86400, MAIN = "main", MAIN_NAME = "Main session";
const clock = () => Date.now() / 1000;  // seconds, as the PC's Python saves dates
const pick = a => a[Math.floor(Math.random() * a.length)];
const sum = a => a.reduce((x, y) => x + y, 0);

function scramble(n = 25) {  // never the same face twice in a row, never three in a row on one axis (R L R)
  const out = [];
  while (out.length < n) {
    const f = pick(FACES), k = out.length;
    if (k && f === out[k - 1][0]) continue;
    if (k >= 2 && AXIS[f] === AXIS[out[k - 1][0]] && AXIS[f] === AXIS[out[k - 2][0]]) continue;
    out.push(f + pick(["", "'", "2"]));
  }
  return out.join(" ");
}
const ALNUM = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789";
const newId = () => Array.from({ length: 12 }, () => pick(ALNUM)).join("");

const value = s => s.penalty === DNF ? null : s.ms + (s.penalty === "+2" ? 2000 : 0);  // ms, or null for a DNF
const byVal = (a, b) => a == null ? (b == null ? 0 : 1) : b == null ? -1 : a - b;     // DNFs last
function fmt(v) {  // 12.34, 1:02.34, DNF, or - for nothing yet; hundredths cut, not rounded, like the WCA
  if (v == null) return "-";
  if (v === DNF) return DNF;
  const cs = Math.floor(v / 10), sec = Math.floor(cs / 100), m = Math.floor(sec / 60), c = String(cs % 100).padStart(2, "0");
  return m ? `${m}:${String(sec % 60).padStart(2, "0")}.${c}` : `${sec}.${c}`;
}
const fmtSolve = s => { const v = value(s); return v == null ? DNF : fmt(v) + (s.penalty === "+2" ? "+" : ""); };
const trim = n => n < 12 ? 1 : Math.ceil(n * 5 / 100);
function avgOf(vals) {  // drops the best and worst, as the WCA and csTimer do
  const n = vals.length, d = trim(n);
  if (vals.filter(v => v == null).length > d) return DNF;
  const keep = vals.slice().sort(byVal).slice(d, n - d);
  return keep.length ? Math.round(sum(keep) / keep.length) : null;
}
const average = (solves, n) => solves.length < n ? null : avgOf(solves.slice(-n).map(value));
function bestAvgAt(solves, n) {  // [the best average of n, the index of its last solve]
  const vals = solves.map(v => { const x = value(v); return x == null ? Infinity : x; }), d = trim(n);
  let best = null, at = null;
  if (vals.length < n) return [null, null];
  const win = vals.slice(0, n).sort((a, b) => a - b);  // the last n solves, kept in order as the window slides
  const find = x => { let lo = 0, hi = win.length; while (lo < hi) { const m = (lo + hi) >> 1; if (win[m] < x) lo = m + 1; else hi = m; } return lo; };
  for (let i = n; ; i++) {
    if (win[n - 1 - d] !== Infinity) {  // more DNFs than are dropped: a DNF average, never the best
      let t = 0;
      for (let j = d; j < n - d; j++) t += win[j];
      const a = Math.round(t / (n - 2 * d));
      if (best == null || a < best) { best = a; at = i - 1; }
    }
    if (i === vals.length) break;
    win.splice(find(vals[i - n]), 1);
    win.splice(find(vals[i]), 0, vals[i]);
  }
  return [best == null ? DNF : best, at];
}
const done = s => s.map(value).filter(v => v != null);
const mean = s => { const v = done(s); return v.length ? Math.round(sum(v) / v.length) : null; };
function median(s) {
  const v = done(s).sort((a, b) => a - b), n = v.length;
  return n ? Math.round(n % 2 ? v[(n - 1) / 2] : (v[n / 2 - 1] + v[n / 2]) / 2) : null;
}
function stdev(s) {
  const v = done(s);
  if (v.length < 2) return null;
  const m = sum(v) / v.length;
  return Math.round(Math.sqrt(sum(v.map(x => (x - m) ** 2)) / v.length));
}
const bestSingle = s => done(s).reduce((a, v) => a == null || v < a ? v : a, null);
const worstSingle = s => done(s).reduce((a, v) => a == null || v > a ? v : a, null);
const rounds = s => { const out = []; for (let i = 0; i < s.length; i += 5) out.push(s.slice(i, i + 5)); return out; };
function bpaWpa(four) {  // best and worst possible average when 4 of 5 are done
  const v = four.map(value).sort(byVal);
  return [v[2] == null ? DNF : Math.round((v[0] + v[1] + v[2]) / 3), v[3] == null ? DNF : Math.round((v[1] + v[2] + v[3]) / 3)];
}
function needFor(four, target) {  // what the 5th solve needs for an average of at most target: ms, "any" or null
  const [bpa, wpa] = bpaWpa(four);
  if (bpa === DNF || target < bpa) return null;
  if (wpa !== DNF && target >= wpa) return "any";
  const v = four.map(value).sort(byVal);
  return 3 * target - v[1] - v[2];
}

class Timer {  // hold to get ready, let go to start, press to stop; times come from the touch or key itself
  constructor() {
    this.state = "idle";  // idle, holding, inspect, inspect_hold, running, stopped (finger or key still down)
    this.hold = 300; this.inspection = false;
    this.t0 = this.start = this.insp0 = 0; this.penalty = ""; this.last = null; this.alerts = new Set();
  }
  phase(t) { return (this.state === "holding" || this.state === "inspect_hold") && t - this.t0 >= this.hold ? "ready" : this.state; }
  press(t) {
    if (this.state === "running") {
      const ms = Math.round(t - this.start);
      this.state = "stopped"; this.last = ms;
      return { ms, penalty: this.penalty };
    }
    if (this.state === "idle") { this.state = "holding"; this.t0 = t; }
    else if (this.state === "inspect") { this.state = "inspect_hold"; this.t0 = t; }
    return null;
  }
  release(t) {
    const ready = this.phase(t) === "ready";
    if (this.state === "stopped") this.state = "idle";
    else if (this.state === "holding") {
      if (ready) this.go(t, "");
      else if (this.inspection) { this.state = "inspect"; this.insp0 = t; this.alerts = new Set(); }
      else this.state = "idle";
    } else if (this.state === "inspect_hold") {
      if (ready) { const over = t - this.insp0; this.go(t, over > 17000 ? DNF : over > 15000 ? "+2" : ""); }
      else this.state = "inspect";
    }
  }
  go(t, penalty) { this.state = "running"; this.start = t; this.penalty = penalty; }
  unhold() { if (this.state === "holding") this.state = "idle"; else if (this.state === "inspect_hold") this.state = "inspect"; }
  shown(t) { return this.state === "running" ? Math.round(t - this.start) : this.last; }
  inspectLeft(t) { return 15 - Math.floor((t - this.insp0) / 1000); }
  beeps(t) {  // the 8 and 12 second inspection warnings, each once
    if (this.state !== "inspect" && this.state !== "inspect_hold") return [];
    const out = [8, 12].filter(s => t - this.insp0 >= s * 1000 && !this.alerts.has(s));
    out.forEach(s => this.alerts.add(s));
    return out;
  }
}

const freshSession = (name = MAIN_NAME, kind = "normal", now = clock()) =>
  ({ name, kind, pinned: false, created: now, updated: now, deleted: false });
function merge(a, b) {  // two copies of the times: for each solve and session, the copy changed last wins
  const out = { v: 1, current: a.current, sessions: {}, solves: {} };
  for (const part of ["sessions", "solves"]) {
    const pa = a[part] || {}, pb = b[part] || {};
    for (const k of new Set([...Object.keys(pa), ...Object.keys(pb)])) {
      const x = pa[k], y = pb[k];
      out[part][k] = { ...(y === undefined || (x !== undefined && x.updated >= y.updated) ? x : y) };
    }
  }
  return out;
}
function prune(data, now = clock()) {
  for (const part of ["sessions", "solves"])
    for (const [k, v] of Object.entries(data[part])) if (v.deleted && v.updated < now - KEEP_DELETED) delete data[part][k];
}

const TIMES = "cc:times.json";  // the same place the phone kept them before
class Store {
  constructor() {
    this.rev = 0;
    try { this.data = JSON.parse(localStorage.getItem(TIMES)); } catch (e) { this.data = null; }
    if (!this.data || typeof this.data !== "object") this.data = { v: 1, current: null, sessions: {}, solves: {} };
    this.data.sessions = this.data.sessions || {};
    this.data.solves = this.data.solves || {};
    if (this.ensure()) this.save();
  }
  sessions() {  // pinned first, then oldest first
    return Object.entries(this.data.sessions).filter(([, v]) => !v.deleted)
      .sort((a, b) => (!!b[1].pinned - !!a[1].pinned) || a[1].created - b[1].created);
  }
  session(sid) { return this.data.sessions[sid || this.data.current]; }
  solves(sid) {  // a session's live solves, oldest first, each with its id
    sid = sid || this.data.current;
    const key = this.rev + ":" + sid;
    if (this._cache && this._cache[0] === key) return this._cache[1];
    const out = [];
    for (const [k, v] of Object.entries(this.data.solves)) if (v.session === sid && !v.deleted) out.push({ ...v, id: k });
    out.sort((a, b) => a.date - b.date);
    this._cache = [key, out];
    return out;
  }
  get(id) { const v = id && this.data.solves[id]; return v && !v.deleted ? { ...v, id } : null; }
  text() { return JSON.stringify(this.data); }
  ensure() {  // one shared Main session, at least one session, and a current one that exists
    const ses = this.data.sessions, now = clock();
    let changed = false;
    const dupes = Object.keys(ses).filter(k => k !== MAIN && !ses[k].deleted && ses[k].name === MAIN_NAME &&
      (ses[k].kind || "normal") === "normal");
    if (dupes.length) {
      if (!ses[MAIN] || ses[MAIN].deleted) ses[MAIN] = freshSession(MAIN_NAME, "normal", Math.min(...dupes.map(k => ses[k].created)));
      for (const v of Object.values(this.data.solves)) if (dupes.includes(v.session)) Object.assign(v, { session: MAIN, updated: now });
      for (const k of dupes) {
        Object.assign(ses[k], { deleted: true, updated: now });
        if (this.data.current === k) this.data.current = MAIN;
      }
      changed = true;
    }
    let live = this.sessions();
    if (!live.length) {
      ses[!(MAIN in ses) ? MAIN : newId()] = freshSession();
      live = this.sessions();
      changed = true;
    }
    const cur = ses[this.data.current];
    if (!cur || cur.deleted) { this.data.current = live[0][0]; changed = true; }
    return changed;
  }
  save() {
    this.ensure();
    this.rev++;
    if (!this.pending) this.pending = setTimeout(() => this.flush(), 0);  // written a moment later, off the tap itself
  }
  flush() {
    clearTimeout(this.pending);
    this.pending = 0;
    try { localStorage.setItem(TIMES, this.text()); } catch (e) { toast("Couldn't save: the phone's storage is full."); }
  }
  add(ms, scr, penalty = "") {
    const id = newId(), now = clock();
    this.data.solves[id] = { session: this.data.current, ms: Math.round(ms), penalty, scramble: scr, date: now, comment: "",
      updated: now, deleted: false };
    this.save();
    return id;
  }
  set(id, fields) { Object.assign(this.data.solves[id], fields, { updated: clock() }); this.save(); }
  remove(id) { this.set(id, { deleted: true }); }
  newSession(name, kind = "normal") {
    const id = newId();
    this.data.sessions[id] = freshSession(name, kind);
    this.data.current = id;
    this.save();
    return id;
  }
  editSession(sid, fields) { Object.assign(this.data.sessions[sid], fields, { updated: clock() }); this.save(); }
  deleteSession(sid) {
    const now = clock();
    for (const v of Object.values(this.data.solves)) if (v.session === sid && !v.deleted) Object.assign(v, { deleted: true, updated: now });
    this.editSession(sid, { deleted: true });
  }
  use(sid) { this.data.current = sid; this.save(); }
  take(other) {  // merge in the other device's copy; true if anything here changed
    const before = this.text();
    this.data = merge(this.data, other);
    prune(this.data);
    this.ensure();
    if (this.text() !== before) { this.save(); return true; }
    return false;
  }
}

// the scramble on a flat cube: white on top, green in front, as you hold it to scramble
const MOVES = {"U":[6,3,0,7,4,1,8,5,2,45,46,47,12,13,14,15,16,17,9,10,11,21,22,23,24,25,26,27,28,29,30,31,32,33,34,35,18,19,20,39,40,41,42,43,44,36,37,38,48,49,50,51,52,53],"R":[0,1,20,3,4,23,6,7,26,15,12,9,16,13,10,17,14,11,18,19,29,21,22,32,24,25,35,27,28,51,30,31,48,33,34,45,36,37,38,39,40,41,42,43,44,8,46,47,5,49,50,2,52,53],"F":[0,1,2,3,4,5,44,41,38,6,10,11,7,13,14,8,16,17,24,21,18,25,22,19,26,23,20,15,12,9,30,31,32,33,34,35,36,37,27,39,40,28,42,43,29,45,46,47,48,49,50,51,52,53],"D":[0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,24,25,26,18,19,20,21,22,23,42,43,44,33,30,27,34,31,28,35,32,29,36,37,38,39,40,41,51,52,53,45,46,47,48,49,50,15,16,17],"L":[53,1,2,50,4,5,47,7,8,9,10,11,12,13,14,15,16,17,0,19,20,3,22,23,6,25,26,18,28,29,21,31,32,24,34,35,42,39,36,43,40,37,44,41,38,45,46,33,48,49,30,51,52,27],"B":[11,14,17,3,4,5,6,7,8,9,10,35,12,13,34,15,16,33,18,19,20,21,22,23,24,25,26,27,28,29,30,31,32,36,39,42,2,37,38,1,40,41,0,43,44,51,48,45,52,49,46,53,50,47]};
const SOLVED = [...FACES].map(f => f.repeat(9)).join("");
const NET_COL = { U: "#f4f4ee", R: "#ea303a", F: "#14bc62", D: "#ffd400", L: "#ff8810", B: "#266eff" };
function applyMoves(scr) {
  let total = [...Array(54).keys()];
  for (const tok of scr.split(/\s+/).filter(Boolean)) {
    const m = MOVES[tok[0]];
    if (!m) continue;
    for (let i = tok.includes("2") ? 2 : tok.includes("'") ? 3 : 1; i > 0; i--) total = m.map(j => total[j]);
  }
  return total.map(i => SOLVED[i]).join("");
}
function netSvg(scr) {
  const cube = applyMoves(scr), c = 15, pos = { U: [1, 0], L: [0, 1], F: [1, 1], R: [2, 1], B: [3, 1], D: [1, 2] };
  let out = "";
  [...FACES].forEach((f, fi) => {
    const [gx, gy] = pos[f];
    for (let i = 0; i < 9; i++) {
      const x = gx * (3 * c + 6) + (i % 3) * c, y = gy * (3 * c + 6) + Math.floor(i / 3) * c, col = NET_COL[cube[fi * 9 + i]];
      out += `<rect x="${x + 1}" y="${y + 1}" width="${c - 2}" height="${c - 2}" rx="2.5" fill="${col}"` +
        (col === NET_COL.U ? ' stroke="#c4c6ce" stroke-width="1"' : "") + "/>";
    }
  });
  return `<svg viewBox="0 0 ${4 * (3 * c + 6) - 6} ${3 * (3 * c + 6) - 6}">${out}</svg>`;
}

// ============================== the page ==============================
const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const TABS = ["Timer", "Times", "Stats", "Sessions", "Coach"];
const SORTS = ["Newest", "Oldest", "Fastest", "Slowest"], FILTERS = ["All", "+2", DNF, "Notes"], SHOWS = ["0.01", "Seconds", "Hidden"];
const touchy = matchMedia("(pointer: coarse)").matches;  // a phone: talk about fingers, not keys
const SETTINGS = "cc:timer.json";

function loadSettings() {  // the timer's own settings; the first time, carried over from where the phone kept them
  let s = null;
  try { s = JSON.parse(localStorage.getItem(SETTINGS)); } catch (e) {}
  if (!s || typeof s !== "object") {
    s = {};
    try {
      const old = JSON.parse(localStorage.getItem("cc:settings.json") || "{}");
      for (const k of ["hold", "inspection", "show", "sync_key", "gist_id"]) if (k in old) s[k] = old[k];
    } catch (e) {}
    localStorage.setItem(SETTINGS, JSON.stringify(s));
  }
  return s;
}
const settings = loadSettings(), store = new Store(), tm = new Timer();
function applySettings() {
  tm.hold = Number.isFinite(+settings.hold) ? +settings.hold : 300;
  tm.inspection = !!settings.inspection;
}
function saveSettings() { localStorage.setItem(SETTINGS, JSON.stringify(settings)); applySettings(); }
applySettings();

const ui = { tab: "Timer", sort: "Newest", filter: "All", search: "", select: null, bar: null, layers: [], target: null, confirm: null };
let scr = scramble(), lastId = null;
const dirty = new Set(TABS);

const F_HOUR = new Intl.DateTimeFormat("en-US", { hour: "numeric", minute: "2-digit" });
const F_DAY = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric" });
const F_FULL = new Intl.DateTimeFormat("en-US", { weekday: "long", month: "short", day: "numeric", year: "numeric" });
function when(ts, full = false) {
  const d = new Date(ts * 1000), hour = F_HOUR.format(d).toLowerCase();
  return full ? F_FULL.format(d).replace(/,(?= \d{4})/, "") + "  ·  " + hour : F_DAY.format(d) + " · " + hour;
}
function lastSolve() {  // the solve just done, if it's still there and in this session
  const s = store.get(lastId);
  return s && s.session === store.data.current ? s : null;
}
let toastTimer = 0;
function toast(text, undo) {  // a short note of what just happened; after a delete it offers Undo for a few seconds
  const el = $("toast");
  el.textContent = text;
  el.classList.toggle("undo", !!undo);
  if (undo) {
    const b = document.createElement("button");
    b.textContent = "Undo";
    b.onclick = e => { e.stopPropagation(); el.classList.remove("on"); undo(); };
    el.append(b);
  }
  // on the Timer it sits just over the hint line, clear of the numbers; elsewhere just over the tab bar
  el.style.bottom = ui.tab === "Timer" ? innerHeight - $("hint").getBoundingClientRect().top + 6 + "px" : "";
  el.classList.add("on");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("on"), undo ? 4500 : 2200);
}
function restore(ids, wasLast) {  // Undo: the deleted solves come back
  const now = clock();
  for (const id of ids) if (store.data.solves[id]) Object.assign(store.data.solves[id], { deleted: false, updated: now });
  store.save();
  if (wasLast && !lastId) lastId = wasLast;
  syncSoon(); changed();
  toast(ids.length === 1 ? "Restored" : `Restored ${ids.length} solves`);
}
const ask = (title, value = "") => window.prompt(title, value);  // null when cancelled
const seg = (act, items, cur, label = x => x, val = x => x) =>
  `<div class="seg">${items.map(x => `<button data-act="${act}" data-v="${esc(val(x))}"${val(x) === cur ? ' class="on"' : ""}>${esc(label(x))}</button>`).join("")}</div>`;

// ---- what changed gets drawn again: the Timer at once, the shown tab at once, the others when they're opened
function changed() {
  for (const t of ["Times", "Stats", "Sessions"]) dirty.add(t);
  renderTimer();
  if (ui.tab !== "Timer" && ui.tab !== "Coach") renderTab(ui.tab);
  if (ui.layers.length) renderPop();
}
function renderTab(t) {
  dirty.delete(t);
  if (t === "Times") renderTimes();
  else if (t === "Stats") renderStats();
  else if (t === "Sessions") renderSessions();
}
function showTab(t) {
  if (t === ui.tab) {  // tapping the lit tab again: back to the top, as iPhone apps do
    const el = $(t.toLowerCase());
    if (el.scrollTop) el.scrollTo({ top: 0, behavior: "smooth" });
    return;
  }
  const was = ui.tab;
  ui.tab = t;
  Object.assign(ui, { bar: null, select: null, confirm: null });
  ui.layers = [];
  renderPop();
  if (dirty.has(t)) renderTab(t);
  for (const name of TABS) $(name.toLowerCase()).classList.toggle("on", name === t);
  for (const b of document.querySelectorAll("#tabbar button")) b.classList.toggle("on", b.dataset.tab === t);
  if (was === "Coach") window.coachHide?.();
  if (t === "Coach") window.coachShow?.();
  if (t === "Timer") renderTimer();
}

// ============================== Timer ==============================
const timeEl = $("time"), timerEl = $("timer");
function timerRows() {  // the few numbers under the timer: averages, or the round in a comp sim
  const s = store.solves(), sess = store.session();
  if (sess.kind === "compsim") {
    const rs = rounds(s), cur = rs.length && rs[rs.length - 1].length < 5 ? rs[rs.length - 1] : [];
    const finished = rs.filter(r => r.length === 5);
    const rows = [["round", `${finished.length + 1} · ${cur.length}/5`], ["last ao5", fmt(finished.length ? average(finished[finished.length - 1], 5) : null)]];
    if (cur.length === 4) { const [bpa, wpa] = bpaWpa(cur); rows.push(["BPA", fmt(bpa)], ["WPA", fmt(wpa)]); }
    rows.push(["solves", String(s.length)]);
    return rows;
  }
  return [["ao5", fmt(average(s, 5))], ["ao12", fmt(average(s, 12))], ["ao100", fmt(average(s, 100))],
          ["mean", fmt(mean(s))], ["solves", String(s.length)]];
}
function renderTimer() {
  const sess = store.session();
  $("sess").textContent = sess.name + (sess.kind === "compsim" ? " · Comp Sim" : "");
  const se = $("scr");
  if (se.textContent !== scr) {  // a new scramble: it fades in, so you see it changed
    const first = !se.textContent;
    se.textContent = scr; $("net").innerHTML = netSvg(scr);
    if (!first) { se.classList.remove("new"); void se.offsetWidth; se.classList.add("new"); }
  }
  renderSync();
  const rows = timerRows(), order = [0, 3, 1, 4, 2, 5];  // two columns, read down
  $("rows").innerHTML = order.filter(i => rows[i]).map(i => `<div><span>${rows[i][0]}</span><b>${rows[i][1]}</b></div>`).join("");
  $("hint").textContent = lastSolve()
    ? (touchy ? "Swipe down for +2 or DNF, left to delete" : "P for +2 or DNF  ·  Delete removes it  ·  N new scramble")
    : (touchy ? "Hold anywhere until it turns green, then let go" : "Hold space until it turns green, then let go");
  renderBar();
  paint();
}
function renderBar() {
  const el = $("bar"), last = lastSolve();
  if (!ui.bar || !last) { ui.bar = null; el.classList.remove("on"); return; }
  el.innerHTML = ui.bar === "delete"
    ? `<b>Delete ${fmtSolve(last)}?</b><button class="btn" data-act="bar" data-v="cancel">Cancel</button>` +
      `<button class="btn red" data-act="bar" data-v="delete">Delete</button>`
    : `<b>${fmtSolve(last)}</b>` + seg("bar", ["OK", "+2", DNF], { "": "OK", "+2": "+2", DNF }[last.penalty || ""]);
  el.classList.add("on");
}
let showFrom = 0;  // when a held finger turns the screen bare and red: at once, unless it turns out to be a swipe
// an iPhone can restart the page at any moment (short of memory, or the screen locked). The running solve is written
// down the moment it starts, so the page comes back with the clock still going instead of at 0.00
const RUN = "cc:running";
let kept = false, restarted = false, lock = null;
function keepRunning(on) {
  if (on === kept) return;
  kept = on;
  try {
    if (on) localStorage.setItem(RUN, JSON.stringify({ at: Date.now() - (performance.now() - tm.start), penalty: tm.penalty, scr }));
    else localStorage.removeItem(RUN);
  } catch (e) {}
  stayAwake();
}
function stayAwake() {  // no touch for a whole solve: without this the iPhone dims and locks itself in the middle of one
  if (!kept) { if (lock) lock.release().catch(() => {}); lock = null; return; }
  if (navigator.wakeLock) navigator.wakeLock.request("screen").then(l => {
    if (!kept || (lock && !lock.released)) l.release().catch(() => {}); else lock = l;
  }).catch(() => {});
}
function resumeSolve() {  // the page was restarted during a solve: carry on from when it really started
  let r = null;
  try { r = JSON.parse(localStorage.getItem(RUN)); } catch (e) {}
  const gone = r ? Date.now() - r.at : -1;
  if (!(gone >= 0 && gone < 600000)) { localStorage.removeItem(RUN); return; }  // over 10 minutes: long abandoned
  scr = r.scr;
  tm.go(performance.now() - gone, r.penalty);
  kept = restarted = true;
  stayAwake();
  startLoop();
}
function paint(t = performance.now()) {  // the big number and what it's telling you, as it should look right now
  keepRunning(tm.state === "running");
  const st = tm.state, ph = tm.phase(t), insp = st === "inspect" || st === "inspect_hold";
  const holding = (st === "holding" || st === "inspect_hold") && t >= showFrom;
  document.body.classList.toggle("live", ph === "running" || ph === "ready" || holding || insp);  // only the number shows
  let text, cls = "", note = "", ncls = "";
  if (insp) {
    const left = tm.inspectLeft(t);
    text = left > 0 ? String(left) : left > -2 ? "+2" : DNF;
    cls = ph === "ready" ? "ready" : holding ? "hold" : "insp";
    if (ph !== "ready" && !holding) { note = touchy ? "Inspection · hold to start" : "Inspection · hold space to start"; ncls = "warn"; }
  } else if (ph === "running") {
    const ms = tm.shown(t), show = settings.show || "0.01";
    text = show === "Seconds" ? String(Math.floor(ms / 1000)) : show === "Hidden" ? "Solving" : fmt(ms);
    note = touchy ? "Tap anywhere to stop" : "Any key stops"; ncls = "faint";
  } else if (ph === "ready") {
    text = "0.00"; cls = "ready";  // green: let go and the clock starts
  } else if (holding) {
    text = "0.00"; cls = "hold";  // red: not held long enough yet
  } else {
    const last = lastSolve();
    text = last ? (last.penalty === DNF ? DNF : fmt(value(last))) : st === "stopped" && tm.last != null ? fmt(tm.last) : "0.00";
    if (last && last.penalty === "+2") { note = `+2 penalty · was ${fmt(last.ms)}`; ncls = "warn"; }
    else if (last && last.penalty === DNF) { note = `DNF · was ${fmt(last.ms)}`; ncls = "red"; cls = "dnf"; }
  }
  if (timeEl.textContent !== text) {
    timeEl.textContent = text;
    timeEl.style.fontSize = text.length > 6 ? "min(76px, 19vw)" : "";
  }
  for (const c of ["hold", "ready", "insp", "dnf"]) timeEl.classList.toggle(c, cls === c);
  const ln = $("live-note");
  if (ln.textContent !== note) ln.textContent = note;
  if (ln.className !== ncls) ln.className = ncls;
}
function popTime() {  // the clock just stopped: the time gives a little bump, so you see it took
  timeEl.classList.remove("pop");
  void timeEl.offsetWidth;
  timeEl.classList.add("pop");
}
let looping = false;
function startLoop() {  // keeps the number moving while solving or inspecting
  if (looping) return;
  looping = true;
  const frame = () => {
    const t = performance.now();
    for (const b of tm.beeps(t)) beep(b);
    paint(t);
    if (["running", "inspect", "inspect_hold"].includes(tm.state)) requestAnimationFrame(frame);
    else looping = false;
  };
  requestAnimationFrame(frame);
}
function finish(res) {
  lastId = store.add(res.ms, scr, res.penalty);
  scr = scramble();
  syncSoon();
  changed();
  if (restarted) { restarted = false; toast("The phone restarted the app during that solve. Your time was kept."); }
}
const when_ = e => (e && e.timeStamp > 0 && e.timeStamp < 1e11 ? e.timeStamp : performance.now());  // the touch's own moment
let stoppedAt = -1e9;  // when a touch stopped the clock: that touch must not also press what shows up under it
function stopAt(t) {
  const res = tm.press(t);
  if (res) { finish(res); popTime(); }
  paint();
}

// a finger on the timer: hold until green and let go to start; slide it to swipe (the number follows it)
const SWIPE = 64, MOVE = 12, FAR = 160;  // px: how far a swipe must go, how far a finger may drift before it is one, and
                                         // how far left deletes straight away instead of showing the button
const slides = { left: $("sl-left"), right: $("sl-right"), up: $("sl-up"), down: $("sl-down") };
const LABEL = { newscr: "left", askdel: "right", askpen: "up", showlast: "down" };
let touch = null, showTimer = 0, readyTimer = 0;
const inspecting = () => tm.state === "inspect" || tm.state === "inspect_hold";
function swipeAction(dx, dy, axis) {
  if (inspecting()) return null;
  if (axis === "x") return dx > 0 ? "newscr" : lastSolve() ? "askdel" : null;
  return lastSolve() ? (dy > 0 ? "askpen" : "showlast") : null;
}
function slideTo(dx, dy) {
  const raw = touch.axis === "x" ? dx : dy, act = swipeAction(dx, dy, touch.axis), a = Math.abs(raw);
  const o = !act ? 0 : a > SWIPE ? Math.sign(raw) * (SWIPE + (a - SWIPE) * 0.35) : raw;
  timeEl.style.transform = !act ? "" : touch.axis === "x" ? `translateX(${o}px)` : `translateY(${o}px)`;
  for (const [k, el] of Object.entries(slides)) {
    const on = act && LABEL[act] === k;
    el.style.opacity = on ? Math.min(1, a / SWIPE) : 0;
    el.classList.toggle("go", !!on && a >= (act === "askdel" ? FAR : SWIPE));
  }
}
function slideBack() {
  if (timeEl.style.transform) {
    timeEl.classList.add("back");
    timeEl.style.transform = "";
    setTimeout(() => timeEl.classList.remove("back"), 260);
  }
  for (const el of Object.values(slides)) { el.style.opacity = 0; el.classList.remove("go"); }
}
function hold(t, wait = 0) {  // a finger or space goes down on the timer
  if (ui.bar) { ui.bar = null; renderBar(); }
  tm.press(t);
  showFrom = t + wait;
  clearTimeout(showTimer); clearTimeout(readyTimer);
  showTimer = setTimeout(() => paint(), wait + 5);  // bare and red
  readyTimer = setTimeout(() => paint(), tm.hold + 5);  // turns green once held long enough
  paint(t);
  startLoop();
}
document.addEventListener("pointerdown", e => {  // while solving, a touch anywhere stops the clock at once
  if (tm.inspection) unlockAudio();
  if (tm.state !== "running") return;
  e.preventDefault();
  e.stopPropagation();
  if (performance.now() - tm.start < 500) return;  // a second finger or a palm brushing by as the hands leave: not a stop
  stoppedAt = performance.now();
  stopAt(when_(e));
}, true);
document.addEventListener("pointerup", e => {
  if (tm.state === "stopped" && (!touch || e.pointerId !== touch.id)) { tm.release(when_(e)); paint(); }
}, true);
timerEl.addEventListener("touchstart", e => {  // the iPhone's own long press would take a long hold away from the timer
  if (e.cancelable && !e.target.closest("button")) e.preventDefault();
}, { passive: false });
timerEl.addEventListener("pointerdown", e => {
  if (e.button > 0 || touch || tm.state === "stopped" || ui.layers.length) return;
  if (e.target.closest("button")) return;  // the session pill and the bar's buttons are buttons
  touch = { id: e.pointerId, x: e.clientX, y: e.clientY, onScr: !!e.target.closest("#scr"), swiping: false, axis: null };
  try { timerEl.setPointerCapture(e.pointerId); } catch (err) {}
  hold(when_(e), touch.onScr ? 150 : 0);  // on the scramble it waits a moment: that's where double taps go
});
timerEl.addEventListener("pointermove", e => {
  if (!touch || e.pointerId !== touch.id) return;
  if (!touch.swiping && tm.phase(when_(e)) === "ready") return;  // green is a promise: lifting off to grab the cube always
                                                                 // drags the finger a little, and that must never cancel it
  const dx = e.clientX - touch.x, dy = e.clientY - touch.y;
  if (!touch.swiping && Math.max(Math.abs(dx), Math.abs(dy)) > MOVE) {  // a slide, not a hold: never starts the timer
    touch.swiping = true;
    touch.axis = Math.abs(dx) > Math.abs(dy) ? "x" : "y";
    tm.unhold();
    clearTimeout(readyTimer);
    paint();
  }
  if (touch.swiping) slideTo(dx, dy);
});
timerEl.addEventListener("pointerup", e => {
  if (!touch || e.pointerId !== touch.id) return;
  const t = when_(e), dx = e.clientX - touch.x, dy = e.clientY - touch.y, was = touch;
  touch = null;
  clearTimeout(readyTimer);
  if (was.swiping) {
    const act = swipeAction(dx, dy, was.axis), far = Math.abs(was.axis === "x" ? dx : dy) >= SWIPE;
    slideBack();
    if (act === "askdel" && -dx >= FAR) doAct("bar", "delete");  // all the way: gone (the toast has Undo)
    else if (act && far) doAct(act);
    paint();
    return;
  }
  if (tm.state === "holding" && tm.phase(t) !== "ready" && was.onScr) { tm.unhold(); tapScramble(t); }
  else tm.release(t);  // green: the clock starts now (or inspection starts, if it's on)
  paint(t);
  startLoop();
});
timerEl.addEventListener("pointercancel", e => {  // the phone took the touch away (a palm, a system swipe)
  if (!touch || e.pointerId !== touch.id) return;
  const t = when_(e), green = !touch.swiping && tm.phase(t) === "ready";
  touch = null;
  if (green) { tm.release(t); paint(t); startLoop(); return; }  // it was green: that start counts
  tm.unhold();
  clearTimeout(readyTimer);
  slideBack();
  paint();
});
document.addEventListener("touchend", e => {  // every finger is up but its pointerup never came: don't sit on green forever
  if (!touch || e.touches.length) return;
  const was = touch, t = when_(e);
  setTimeout(() => {
    if (touch !== was) return;
    touch = null;
    if (!was.swiping && tm.phase(t) === "ready") tm.release(t); else tm.unhold();
    slideBack(); paint(); startLoop();
  }, 50);
}, true);
let scrTap = -1e9;
function tapScramble(t) {  // two quick taps on the scramble make a new one
  if (t - scrTap < 400) { scrTap = -1e9; doAct("newscr"); }
  else scrTap = t;
}
$("scr").addEventListener("dblclick", () => { if (!touchy) doAct("newscr"); });

// keys (the PC): space holds and starts, any key stops
document.addEventListener("keydown", e => {
  const t = when_(e), key = e.key.length === 1 ? e.key.toLowerCase() : e.key;
  if (tm.state === "running") { e.preventDefault(); stopAt(t); return; }
  if (tm.state === "stopped") return;
  if (key === "Escape") { if (!window.cardsBack?.()) back(); return; }
  if (ui.layers.length || e.metaKey || e.altKey) return;
  if (/^[1-5]$/.test(key) && !e.ctrlKey && !(key === "2" && ui.tab === "Timer")) { showTab(TABS[+key - 1]); return; }
  if (ui.tab !== "Timer") return;
  if (key === " ") { e.preventDefault(); if (!e.repeat) hold(t); return; }
  if (e.repeat) return;
  if (key === "Enter" && ui.bar === "delete") doAct("bar", "delete");
  else if (key === "n") doAct("newscr");
  else if (key === "Delete" || key === "Backspace" || (key === "z" && e.ctrlKey)) doAct("askdel");
  else if (key === "p" || key === "ArrowDown") doAct("askpen");
  else if (key === "ArrowUp") doAct("showlast");
  else if (key === "2") doAct("+2");
  else if (key === "d" && e.shiftKey) doAct("dnf");
});
document.addEventListener("keyup", e => {
  if (tm.state === "stopped" || (e.key === " " && ui.tab === "Timer")) {
    if (e.key === " ") e.preventDefault();
    tm.release(when_(e));
    paint();
    startLoop();
  }
});

// ============================== Times ==============================
function filtered() {
  let out = store.solves().slice();
  if (ui.filter === "+2") out = out.filter(s => s.penalty === "+2");
  else if (ui.filter === DNF) out = out.filter(s => s.penalty === DNF);
  else if (ui.filter === "Notes") out = out.filter(s => s.comment);
  if (ui.search) { const q = ui.search.toLowerCase(); out = out.filter(s => (s.comment || "").toLowerCase().includes(q)); }
  const key = s => { const v = value(s); return v == null ? Infinity : v; }, cmp = (x, y) => x === y ? 0 : x < y ? -1 : 1;
  if (ui.sort === "Newest") out.reverse();
  else if (ui.sort === "Fastest") out.sort((a, b) => cmp(key(a), key(b)));
  else if (ui.sort === "Slowest") out.sort((a, b) => cmp(key(b), key(a)));
  return out;
}
const cardHtml = s => `<button class="tcard${ui.select && ui.select.has(s.id) ? " sel" : ""}${s.penalty === "+2" ? " p2" :
  s.penalty === DNF ? " dnf" : ""}" data-act="solve" data-v="${s.id}"><b>${fmtSolve(s)}</b><small>${when(s.date)}</small>` +
  (s.comment ? "<i></i>" : "") + "</button>";
function renderTimesHead() {
  const sess = store.session(), n = store.solves().length;
  let h = `<div class="head"><h1>Times</h1><button class="btn ${ui.select ? "blue" : "white"}" data-act="select">` +
    `${ui.select ? "Done" : "Select"}</button></div><p class="sub">${esc(sess.name)} · ${n} solve${n === 1 ? "" : "s"}</p>`;
  if (!ui.select) {
    h += `<div class="controls">${seg("sort", SORTS, ui.sort)}<div class="row">${seg("filter", FILTERS, ui.filter)}` +
      `<button class="btn white" data-act="${ui.search ? "clearsearch" : "search"}">` +
      `${ui.search ? `Clear “${esc(ui.search.slice(0, 10))}”` : "Search notes"}</button></div></div>`;
  } else {
    const k = ui.select.size;
    h += `<div class="controls"><p class="selnote">${k ? `${k} selected` : "Tap times to select them"}</p>` +
      (k ? `<div class="bulk">${[["ok", "OK"], ["+2", "+2"], ["dnf", "DNF"], ["move", "Move"], ["delete", "Delete"]]
        .map(([v, l]) => `<button class="btn ${v === "delete" ? "red" : "white"}" data-act="bulk" data-v="${v}">${l}</button>`).join("")}</div>` : "") +
      "</div>";
  }
  $("thead").innerHTML = h;
}
let timesGen = 0;
function renderTimes() {
  renderTimesHead();
  const items = filtered(), grid = $("tgrid"), gen = ++timesGen;
  if (!items.length) {
    grid.innerHTML = `<p class="empty" style="grid-column:1/-1">${ui.search || ui.filter !== "All" ? "No times match." : "No solves yet. Do one on the Timer tab."}</p>`;
    return;
  }
  grid.innerHTML = items.slice(0, 90).map(cardHtml).join("");  // the first few screens now, the rest just after
  let i = 90;
  const more = () => {
    if (gen !== timesGen || i >= items.length) return;
    grid.insertAdjacentHTML("beforeend", items.slice(i, i + 300).map(cardHtml).join(""));
    i += 300;
    setTimeout(more, 0);
  };
  setTimeout(more, 30);
}

// ============================== Stats ==============================
let statsCache = [null, null];
function stats() {
  const key = store.rev + ":" + store.data.current;
  if (statsCache[0] === key) return statsCache[1];
  const s = store.solves(), out = { count: s.length, mean: mean(s), median: median(s), sd: stdev(s), best: bestSingle(s),
    worst: worstSingle(s), avg: {} };
  for (const n of AVERAGES) out.avg[n] = [average(s, n), bestAvgAt(s, n)[0]];
  const bestOne = s.filter(x => value(x) != null).reduce((a, x) => !a || value(x) < value(a) ? x : a, null);
  out.bestId = bestOne && bestOne.id;
  statsCache = [key, out];
  return out;
}
function distSvg(solves) {  // how many solves land in each second
  const vals = done(solves);
  if (!vals.length) return `<p class="empty" style="padding:34px 0">Do some solves first</p>`;
  const secs = vals.map(v => Math.floor(v / 1000)), lo = Math.min(...secs), hi = Math.max(...secs);
  let step = 1;
  if (hi - lo + 1 > 14) step = Math.ceil((hi - lo + 1) / 14);  // very spread out: wider buckets
  const span = [];
  for (let b = lo; b <= hi; b += step) span.push(b);
  const count = new Map();
  for (const x of secs) { const b = Math.floor((x - lo) / step) * step + lo; count.set(b, (count.get(b) || 0) + 1); }
  const m = Math.max(...count.values()), bw = 320 / span.length;
  let out = "";
  span.forEach((b, i) => {
    const h = (count.get(b) || 0) / m * 104, x = 10 + i * bw;
    if (h) out += `<rect x="${x + 2}" y="${120 - h}" width="${Math.max(1, bw - 4)}" height="${h}" rx="${Math.min(5, bw / 3)}" fill="var(--accent)"/>`;
    if (span.length <= 16 || i % 2 === 0) out += `<text x="${x + bw / 2}" y="140" font-size="12" text-anchor="middle">${b}</text>`;
  });
  return `<svg class="chart" viewBox="0 0 340 146">${out}</svg>`;
}
function trendSvg(solves) {  // every solve as a dot, with the ao12 line through them
  const pts = solves.map((s, i) => [i, s, value(s)]).filter(p => p[2] != null);
  if (pts.length < 2) return `<p class="empty" style="padding:34px 0">The graph starts after two solves</p>`;
  const vs = pts.map(p => p[2]), lo = Math.min(...vs) - 500, hi = Math.max(...vs) + 500, n = solves.length;
  const X = i => 12 + i / Math.max(1, n - 1) * 316, Y = v => 164 - (v - lo) / (hi - lo) * 150;
  const r = n < 300 ? 3.2 : 2;
  let out = pts.map(([i, s, v]) => `<circle cx="${X(i).toFixed(1)}" cy="${Y(v).toFixed(1)}" r="${r}" fill="var(--faint)"` +
    (n <= 600 ? ` data-act="solve" data-v="${s.id}" style="stroke:transparent;stroke-width:12;cursor:pointer"` : "") + "/>").join("");
  const vals = solves.map(value), line = [];
  for (let i = 11; i < n; i++) {
    const a = avgOf(vals.slice(i - 11, i + 1));
    if (a != null && a !== DNF) line.push(`${X(i).toFixed(1)},${Y(a).toFixed(1)}`);
  }
  if (line.length > 1) out += `<polyline points="${line.join(" ")}" fill="none" stroke="var(--accent)" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round" pointer-events="none"/>`;
  return `<svg class="chart" viewBox="0 0 340 172">${out}</svg>`;
}
function renderStats() {
  const s = stats(), solves = store.solves(), sess = store.session();
  const tile = (label, v, id) => id
    ? `<button class="card tile tap" data-act="solve" data-v="${id}"><span>${label}</span><b>${fmt(v)}</b></button>`
    : `<div class="card tile"><span>${label}</span><b>${fmt(v)}</b></div>`;
  let h = `<h1>Stats</h1><p class="sub">${esc(sess.name)} · ${s.count} solve${s.count === 1 ? "" : "s"}${s.sd ? ` · sd ${fmt(s.sd)}` : ""}</p>` +
    `<div class="tiles">${tile("Best single", s.best, s.bestId)}${tile("Session mean", s.mean)}${tile("Median", s.median)}` +
    `${tile("Worst single", s.worst)}</div>`;
  if (sess.kind === "compsim") {
    const rs = rounds(solves), finished = rs.filter(r => r.length === 5), cur = rs.length && rs[rs.length - 1].length < 5 ? rs[rs.length - 1] : [];
    h += `<div class="card panel"><h2>Comp sim rounds</h2>`;
    h += finished.length ? finished.slice(-3).map((r, i) => `<div class="round"><div><b>Round ${finished.length - Math.min(3, finished.length) + i + 1}</b>` +
      `<small>${r.map(fmtSolve).join("  ")}</small></div><span>${fmt(average(r, 5))}</span></div>`).join("")
      : `<p class="sub">Finished rounds of 5 show here.</p>`;
    let txt = `This round: ${cur.length} of 5 done`;
    if (cur.length === 4) {
      const [bpa, wpa] = bpaWpa(cur);
      txt = `BPA ${fmt(bpa)} · WPA ${fmt(wpa)}`;
      if (ui.target) { const need = needFor(cur, ui.target); txt += ` · need ${need === "any" ? "any" : need == null ? "-" : fmt(need)}`; }
    }
    h += `<div class="head" style="margin-top:8px"><b style="font-size:15px">${txt}</b><button class="btn" data-act="target">` +
      `Target ${ui.target ? fmt(ui.target) : "set"}</button></div></div>`;
  } else {
    h += `<div class="card panel"><table class="avgs"><tr><th>AVERAGE</th><th>CURRENT</th><th>BEST</th></tr>` +
      AVERAGES.map(n => {
        const [cur, best] = s.avg[n], bestOk = best != null && best !== DNF;
        return `<tr><td>ao${n}</td><td><button class="tap" data-act="avg" data-v="${n}:cur"${cur == null ? " disabled" : ""}>${fmt(cur)}</button></td>` +
          `<td><button class="tap${bestOk ? " best" : ""}" data-act="avg" data-v="${n}:best"${bestOk ? "" : " disabled"}>${fmt(best)}</button></td></tr>`;
      }).join("") + `</table></div>`;
  }
  h += `<div class="card panel"><h2>Distribution</h2>${distSvg(solves)}</div>` +
    `<div class="card panel"><h2>Time trend</h2><div class="legend"><span><i style="width:8px;height:8px;border-radius:4px;background:var(--faint)"></i>solve</span>` +
    `<span><i style="width:20px;height:3px;border-radius:2px;background:var(--accent)"></i>ao12</span></div>${trendSvg(solves)}</div>`;
  $("stats").innerHTML = h;
}

// ============================== Sessions ==============================
let syncMsg = settings.sync_key ? "Waiting to sync..." : "Not set up yet.";
function renderSessions() {
  const cur = store.data.current;
  let h = `<div class="head"><h1>Sessions</h1><button class="btn blue" data-act="newsession">+ New session</button></div><div style="height:12px"></div>`;
  for (const [sid, s] of store.sessions()) {
    const sv = store.solves(sid), on = sid === cur, confirm = ui.confirm === sid;
    const tag = (KINDS[s.kind] || "Normal") + (s.pinned ? " · Pinned" : "") + (on ? " · Current" : "");
    h += `<div class="scard tap${on ? " cur" : ""}" data-act="use" data-v="${sid}"><b>${esc(s.name)}</b><div class="tag">${tag}</div>` +
      `<div class="info">${sv.length} solve${sv.length === 1 ? "" : "s"} · ao5 ${fmt(average(sv, 5))} · mean ${fmt(mean(sv))}</div>` +
      `<div class="acts"><button class="btn" data-act="pin" data-v="${sid}">${s.pinned ? "Unpin" : "Pin"}</button>` +
      `<button class="btn" data-act="rename" data-v="${sid}">Rename</button>` +
      `<button class="btn${confirm ? " red" : ""}" data-act="sdel" data-v="${sid}">${confirm ? "Tap again to delete" : "Delete"}</button></div></div>`;
  }
  const has = !!settings.sync_key, holdMs = tm.hold;
  h += `<div class="card set"><h2>Settings</h2>` +
    `<div class="srow"><span>Hold time</span><div class="step"><button class="btn" data-act="hold-">−</button>` +
    `<b>${(holdMs / 1000).toFixed(1)} s</b><button class="btn" data-act="hold+">+</button></div></div>` +
    `<div class="srow"><span>Inspection (15 s)</span>${seg("insp", ["Off", "On"], settings.inspection ? "On" : "Off")}</div>` +
    `<div class="srow"><span>While solving</span>${seg("show", SHOWS, settings.show || "0.01")}</div>` +
    `<div class="sync"><div class="head"><h3>Sync</h3><span class="${has ? "ok" : "no"}">${has ? "Key saved" : "No key yet"}</span></div>` +
    `<p>Your PC and phone sync after every solve, through your GitHub account. Offline solves go up later.</p>` +
    `<p class="msg">${esc(syncMsg)}</p><button class="btn big ${has ? "" : "blue"}" data-act="key">${has ? "Change sync key" : "Add sync key"}</button></div></div>` +
    `<p class="foot">${touchy ? "On the timer, slide the time: left deletes, right gives a new scramble, down +2 / DNF, up opens it. Double-tap the scramble for a new one."
      : "Space starts and stops  ·  N new scramble  ·  P +2 / DNF  ·  Delete  ·  1-5 tabs"}</p>`;
  $("sessions").innerHTML = h;
}

// ============================== pop-ups ==============================
const pop = $("pop");
function openLayer(layer) { ui.layers.push(layer); renderPop(); }
function renderPop() {
  let top = ui.layers[ui.layers.length - 1];
  while (top && top.k === "detail" && !store.get(top.id)) { ui.layers.pop(); top = ui.layers[ui.layers.length - 1]; }
  if (!top) { pop.classList.remove("on"); pop.innerHTML = ""; return; }
  const fresh = !pop.classList.contains("on") || pop.dataset.k !== top.k + (top.id || "");
  pop.dataset.k = top.k + (top.id || "");
  const html = top.k === "detail" ? detailHtml(store.get(top.id)) : top.k === "avg" ? avgHtml(top.n, top.which)
    : top.k === "move" ? moveHtml(top.ids) : newHtml();
  if (fresh) { pop.innerHTML = `<div class="sheet card">${html}</div>`; pop.classList.add("on"); }
  else pop.firstChild.innerHTML = html;  // the same card, updated in place (no pop-in again)
}
function detailHtml(s) {
  const pen = s.penalty || "", sname = (store.session(s.session) || {}).name || "";
  return `<div class="dtime${pen === "+2" ? " p2" : pen === DNF ? " dnf" : ""}">${fmtSolve(s)}${pen === "+2" ? `<small>(${fmt(s.ms)} + 2)</small>` : ""}</div>` +
    `<div class="dmeta">${when(s.date, true)}<br>${esc(sname)}</div>` +
    `<div class="label" style="margin-top:16px">Scramble</div><div class="dscr">${esc(s.scramble)}</div>` +
    `<div class="dbox"><div class="net">${netSvg(s.scramble)}</div><button class="note tap${s.comment ? "" : " none"}" data-act="comment">` +
    `${s.comment ? esc(s.comment) : "Tap to add a note"}</button></div>` +
    `<div class="drow">${seg("pen", ["", "+2", DNF], pen, x => x || "OK")}<button class="btn blue" data-act="close" style="flex:0 0 32%">Close</button></div>` +
    `<div class="drow"><button class="btn" data-act="move1">Move to…</button><button class="btn" data-act="copy">Copy</button>` +
    `<button class="btn red" data-act="delete1">Delete</button></div>`;
}
function avgHtml(n, which) {
  const solves = store.solves();
  let part = solves.slice(-n);
  if (which === "best") { const end = bestAvgAt(solves, n)[1]; part = end != null ? solves.slice(end - n + 1, end + 1) : []; }
  const vals = part.map(value), d = trim(n), order = [...vals.keys()].sort((i, j) => byVal(vals[i], vals[j]));
  const dropped = new Set([...order.slice(0, d), ...order.slice(Math.max(d, order.length - d))]);
  const avg = part.length === n ? avgOf(vals) : null;
  return `<h2 class="mtitle">${which === "best" ? "Best" : "Current"} ao${n}: ${fmt(avg)}</h2>` +
    `<p class="sub" style="margin:0">In the order you did them. The ones in brackets are dropped.</p><div class="agrid">` +
    part.map((s, i) => `<button class="tap${dropped.has(i) ? " drop" : ""}" data-act="solve" data-v="${s.id}">` +
      `${dropped.has(i) ? `(${fmtSolve(s)})` : fmtSolve(s)}</button>`).join("") +
    `</div><div class="mfoot"><button class="btn blue" data-act="cancel">Close</button></div>`;
}
function moveHtml(ids) {
  const others = store.sessions().filter(([sid]) => sid !== store.data.current);
  return `<h2 class="mtitle">Move ${ids.length} solve${ids.length === 1 ? "" : "s"} to</h2><div class="mlist">` +
    (others.length ? others.map(([sid, s]) => `<button class="btn" data-act="moveto" data-v="${sid}">${esc(s.name)}</button>`).join("")
      : `<p class="sub">Make another session first (Sessions tab).</p>`) +
    `</div><div class="mfoot"><button class="btn" data-act="cancel">Cancel</button></div>`;
}
function newHtml() {
  return `<h2 class="mtitle">New session</h2><div class="mlist">` +
    [["normal", "Normal", "A regular session: every solve counts."], ["compsim", "Comp Sim", "Rounds of 5, like a competition."],
     ["playground", "Playground", "For messing about; kept apart."]]
      .map(([k, l, d]) => `<button class="btn" data-act="kind" data-v="${k}"><span>${l}<small>${d}</small></span></button>`).join("") +
    `</div><div class="mfoot"><button class="btn" data-act="cancel">Cancel</button></div>`;
}
pop.addEventListener("click", e => { if (e.target === pop) back(); });  // a tap outside the card closes it

function back() {  // Esc, or the phone's back gesture: close the top thing; false if nothing was open
  if (ui.bar) { ui.bar = null; renderBar(); }
  else if (ui.layers.length) { ui.layers.pop(); renderPop(); }
  else if (ui.select) { ui.select = null; renderTimes(); }
  else if (tm.state === "inspect" || tm.state === "holding") { tm.state = "idle"; paint(); }
  else return false;
  return true;
}

// ============================== what the buttons do ==============================
document.addEventListener("click", e => {
  if (performance.now() - stoppedAt < 500) { e.preventDefault(); e.stopPropagation(); return; }
  const b = e.target.closest("[data-act], [data-tab]");
  if (!b || b.disabled) return;
  if (document.activeElement && document.activeElement.blur) document.activeElement.blur();  // so space never presses it again
  if (b.dataset.tab) showTab(b.dataset.tab);
  else doAct(b.dataset.act, b.dataset.v);
});
function doAct(name, v) {
  const last = lastSolve();
  const top = ui.layers[ui.layers.length - 1], detail = top && top.k === "detail" ? store.get(top.id) : null;
  switch (name) {
    case "sessions": showTab("Sessions"); return;
    case "newscr": scr = scramble(); renderTimer(); return;
    case "askdel": case "askpen":
      if (last) { ui.bar = name === "askdel" ? "delete" : "penalty"; renderBar(); }
      return;
    case "showlast": if (last) openLayer({ k: "detail", id: last.id }); return;
    case "bar": {
      ui.bar = null;
      if (last && v === "delete") {
        store.remove(last.id); lastId = null; tm.last = null;
        toast(`Deleted ${fmtSolve(last)}`, () => restore([last.id], last.id)); syncSoon();
      }
      else if (last && v !== "cancel") { store.set(last.id, { penalty: v === "OK" ? "" : v }); syncSoon(); }
      changed();
      return;
    }
    case "+2": case "dnf":
      if (last) {
        const want = name === "+2" ? "+2" : DNF;
        store.set(last.id, { penalty: last.penalty === want ? "" : want });
        syncSoon(); changed();
      }
      return;
    // Times
    case "sort": case "filter":
      ui[name] = v; $("times").scrollTop = 0; renderTimes(); return;
    case "search": { const q = ask("Search your notes", ui.search); if (q != null) { ui.search = q.trim(); renderTimes(); } return; }
    case "clearsearch": ui.search = ""; renderTimes(); return;
    case "select": ui.select = ui.select ? null : new Set(); renderTimes(); return;
    case "solve":
      if (ui.select && ui.tab === "Times" && !ui.layers.length) {
        ui.select.has(v) ? ui.select.delete(v) : ui.select.add(v);
        const card = document.querySelector(`.tcard[data-v="${v}"]`);
        if (card) card.classList.toggle("sel", ui.select.has(v));
        renderTimesHead();
      } else openLayer({ k: "detail", id: v });
      return;
    case "bulk": {
      const ids = [...(ui.select || [])];
      if (v === "move") { openLayer({ k: "move", ids }); return; }
      const now = clock();
      for (const id of ids) Object.assign(store.data.solves[id], v === "delete" ? { deleted: true } : { penalty: { ok: "", "+2": "+2", dnf: DNF }[v] }, { updated: now });
      store.save();
      if (v === "delete") toast(`Deleted ${ids.length} solve${ids.length === 1 ? "" : "s"}`, () => restore(ids, null));
      ui.select = null; syncSoon(); changed();
      return;
    }
    // a solve's card
    case "pen": if (detail) { store.set(detail.id, { penalty: v }); syncSoon(); changed(); } return;
    case "comment":
      if (detail) {
        const t = ask("A note for this solve", detail.comment || "");
        if (t != null) { store.set(detail.id, { comment: t.trim().slice(0, 300) }); syncSoon(); changed(); }
      }
      return;
    case "copy":
      if (detail) {
        const text = `${fmtSolve(detail)}   ${detail.scramble}   (${when(detail.date, true)})`;
        (navigator.clipboard ? navigator.clipboard.writeText(text) : Promise.reject()).then(() => toast("Copied"), () => toast("Couldn't copy"));
      }
      return;
    case "move1": if (detail) openLayer({ k: "move", ids: [detail.id] }); return;
    case "moveto": {
      const ids = (top && top.k === "move" ? top.ids : []).filter(id => store.data.solves[id]), now = clock();
      for (const id of ids) Object.assign(store.data.solves[id], { session: v, updated: now });
      store.save();
      toast(`Moved ${ids.length} solve${ids.length === 1 ? "" : "s"} to ${store.session(v).name}`);
      ui.layers = []; ui.select = null; syncSoon(); changed(); renderPop();
      return;
    }
    case "delete1":
      if (detail) {
        const wasLast = detail.id === lastId ? lastId : null;
        store.remove(detail.id);
        if (wasLast) { lastId = null; tm.last = null; }
        toast(`Deleted ${fmtSolve(detail)}`, () => restore([detail.id], wasLast)); syncSoon();
      }
      ui.layers.pop(); changed(); renderPop();
      return;
    case "close": case "cancel": ui.layers.pop(); renderPop(); return;
    // Stats
    case "avg": { const [n, which] = v.split(":"); openLayer({ k: "avg", n: +n, which }); return; }
    case "target": {
      const t = ask("Target average in seconds (for example 22.5)", ui.target == null ? "" : String(ui.target / 1000));
      if (t != null) {
        const x = parseFloat(t.replace(",", "."));
        if (!t.trim()) ui.target = null; else if (Number.isFinite(x)) ui.target = Math.round(x * 1000); else toast("That target isn't a number.");
        renderStats();
      }
      return;
    }
    // Sessions
    case "use": {
      const moved = v !== store.data.current;
      store.use(v); lastId = null; tm.last = null; ui.confirm = null; changed(); showTab("Timer");
      if (moved) toast(`Now timing in ${store.session(v).name}`);
      return;
    }
    case "pin": store.editSession(v, { pinned: !store.session(v).pinned }); syncSoon(); changed(); return;
    case "rename": {
      const t = ask("New name for this session", store.session(v).name);
      if (t && t.trim()) { store.editSession(v, { name: t.trim().slice(0, 40) }); syncSoon(); changed(); }
      return;
    }
    case "sdel":
      if (ui.confirm === v) {
        const gone = store.session(v).name, ids = store.solves(v).map(x => x.id);
        store.deleteSession(v); ui.confirm = null; syncSoon();
        toast(`Deleted ${gone}`, () => { store.data.sessions[v].deleted = false; store.data.sessions[v].updated = clock(); restore(ids, null); });
      } else ui.confirm = v;
      changed();
      return;
    case "newsession": openLayer({ k: "new" }); return;
    case "kind": {
      ui.layers.pop(); renderPop();
      const t = ask("Name for the new session", `Session ${store.sessions().length + 1}`);
      if (t != null) {
        store.newSession(t.trim().slice(0, 40) || `Session ${store.sessions().length + 1}`, v);
        lastId = null; tm.last = null; syncSoon(); changed(); showTab("Timer");
      }
      return;
    }
    // settings
    case "hold-": case "hold+":
      settings.hold = Math.max(0, Math.min(1000, tm.hold + (name === "hold-" ? -100 : 100))); saveSettings(); renderSessions(); return;
    case "insp": settings.inspection = v === "On"; saveSettings(); renderSessions(); return;
    case "show": settings.show = v; saveSettings(); renderSessions(); return;
    case "key": {
      const t = ask("Paste your GitHub sync key (it starts with github_pat_)", "");
      if (t && t.trim()) {
        settings.sync_key = t.trim(); delete settings.gist_id; saveSettings();
        syncMsg = "Syncing..."; syncState = ""; syncWord = "Sync"; renderSessions(); renderSync(); syncDue = Date.now();
      }
      return;
    }
  }
}

// ============================== sync through a private GitHub gist (the PC does the same) ==============================
const GIST_DESC = "Cube Coach times", GIST_FILE = "times.json";
let syncDue = Date.now() + 1500, syncing = false, lastSync = 0, syncState = "", syncWord = "Sync";
function renderSync() {  // the little pill top right on the Timer: syncing, synced, or offline
  const el = $("sync"), has = !!settings.sync_key;
  el.className = has ? "on " + syncState : "";
  el.lastChild.textContent = syncWord;
}
const syncSoon = () => { syncDue = Date.now(); };
async function gh(method, path, key, body) {
  const url = path.startsWith("http") ? path : "https://api.github.com" + path;
  const r = await fetch(url, { method, cache: "no-store", body: body ? JSON.stringify(body) : undefined,
    headers: { Authorization: "Bearer " + key, Accept: "application/vnd.github+json" } });
  if (r.status === 401) throw new Error("The sync key doesn't work. Make a new one and add it again.");
  if (r.status === 404) { const e = new Error("gone"); e.gone = true; throw e; }
  if (r.status === 403) throw new Error("The sync key can't use gists. Give it Gists: Read and write.");
  if (!r.ok) throw new Error("GitHub said " + r.status + ". Try again later.");
  return path.startsWith("http") ? r.text() : r.json();
}
async function pull(key, id) {
  const g = await gh("GET", "/gists/" + id, key), f = g.files && g.files[GIST_FILE];
  if (!f) return null;
  return f.truncated ? gh("GET", f.raw_url, key) : f.content;
}
async function findGist(key) {
  for (let page = 1; page <= 10; page++) {
    const gs = await gh("GET", `/gists?per_page=100&page=${page}`, key);
    for (const g of gs) if (g.description === GIST_DESC && g.files[GIST_FILE]) return g.id;
    if (gs.length < 100) return null;
  }
  return null;
}
async function sync() {
  const key = settings.sync_key;
  if (!key) return;
  syncing = true; lastSync = Date.now();
  syncState = "busy"; syncWord = "Syncing"; renderSync();
  try {
    let id = settings.gist_id, remote = null;
    if (id) { try { remote = await pull(key, id); } catch (e) { if (!e.gone) throw e; id = null; } }
    if (!id) { id = await findGist(key); if (id) remote = await pull(key, id); }
    let took = false;
    if (remote) { try { took = store.take(JSON.parse(remote)); } catch (e) {} }
    const local = store.text();
    if (!id) id = (await gh("POST", "/gists", key, { description: GIST_DESC, public: false, files: { [GIST_FILE]: { content: local } } })).id;
    else if (local !== remote) await gh("PATCH", "/gists/" + id, key, { files: { [GIST_FILE]: { content: local } } });
    if (settings.gist_id !== id) { settings.gist_id = id; saveSettings(); }
    syncMsg = "Synced at " + new Date().toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" }).toLowerCase();
    syncState = "ok"; syncWord = "Synced";
    if (took) changed();
  } catch (e) {
    syncMsg = e instanceof TypeError ? "No internet. Your times are safe here and will sync later."
      : e.gone ? "The sync key can't use gists. Give it Gists: Read and write." : e.message;
    syncState = "bad"; syncWord = e instanceof TypeError ? "Offline" : "Sync problem";
  }
  renderSync();
  syncing = false;
  if (ui.tab === "Sessions") renderSessions(); else dirty.add("Sessions");
}
setInterval(() => {  // after every solve (once the clock is stopped), every 5 minutes, and when the app comes back
  const live = tm.state !== "idle" || touch;
  if (!syncDue && Date.now() - lastSync > 300000) syncDue = Date.now();
  if (syncDue && !syncing && !live && Date.now() >= syncDue && navigator.onLine !== false) { syncDue = 0; sync(); }
}, 500);
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "hidden") { if (store.pending) store.flush(); if (syncDue && !syncing) { syncDue = 0; sync(); } }
  else { syncDue = Date.now(); if (kept) stayAwake(); }  // back in the app: pick up solves done on the PC
});

// ---- sound: the inspection warnings (phones only allow sound after a touch)
let actx = null;
function unlockAudio() {
  try { actx = actx || new (window.AudioContext || window.webkitAudioContext)(); if (actx.state === "suspended") actx.resume(); } catch (e) {}
}
function beep(n) {
  if (!actx) return;
  const o = actx.createOscillator(), g = actx.createGain();
  o.frequency.value = n === 8 ? 880 : 1175; g.gain.value = 0.25;
  o.connect(g); g.connect(actx.destination); o.start(); o.stop(actx.currentTime + 0.18);
}

// ---- the layout unit the Coach tab's Python layout uses (900 across), so the tab bar lines up with it
function units() { document.documentElement.style.setProperty("--u", Math.min(innerWidth, 640) / 900 + "px"); }
addEventListener("resize", units);
units();
document.addEventListener("touchstart", () => {}, { passive: true });  // lets iPhone show the pressed look at once

// Android's back button closes things first, like Esc on the PC. Never on an iPhone (the only place navigator.standalone
// exists): with a page to go back to, iOS takes the swipe over and shows its own picture of that page, which is blank,
// for up to a few seconds. With nothing to go back to it leaves swipes alone, and cards.js and coach.js handle them.
if (!("standalone" in navigator)) {
  history.pushState(null, "", location.href);
  addEventListener("popstate", () => {
    const closed = window.cardsBack?.() || (ui.tab === "Coach" ? window.coachBack?.() : back());
    if (closed) history.pushState(null, "", location.href); else history.back();
  });
}

addEventListener("pagehide", () => { if (store.pending) store.flush(); });
resumeSolve();
renderTimer();
if ("serviceWorker" in navigator && !new URLSearchParams(location.search).has("test")) {
  // look for a newer version every time the app opens or comes back, never trusting a stale copy of sw.js
  navigator.serviceWorker.register("sw.js", { updateViaCache: "none" }).then(reg => {
    document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") reg.update().catch(() => {}); });
  }).catch(() => {});
  // a newer version just took over: switch to it now (once the clock is idle), instead of on the next open
  let had = !!navigator.serviceWorker.controller, switching = false;
  navigator.serviceWorker.addEventListener("controllerchange", () => {
    if (!had) { had = true; return; }  // the very first install: nothing older is showing
    if (switching) return;
    switching = true;
    const go = () => {
      if (tm.state !== "idle" || touch || ui.layers.length || ui.tab === "Coach") {  // not while reading an algorithm either
        setTimeout(go, 1000); return; }
      if (store.pending) store.flush();
      sessionStorage.setItem("cc:updated", scr);  // keep the scramble on screen across the switch
      location.reload();
    };
    go();
  });
  // a little later, have the Coach tab's Python downloaded too (if it isn't kept yet), so it also works offline
  navigator.serviceWorker.ready.then(reg => setTimeout(() => reg.active && reg.active.postMessage("warm"), 6000));
}
if (sessionStorage.getItem("cc:updated")) {  // just switched to a newer version
  scr = sessionStorage.getItem("cc:updated");
  sessionStorage.removeItem("cc:updated");
  renderTimer();
  setTimeout(() => toast("Updated to the newest version"), 500);
}
