"""The timer's logic, with no window code: scrambles, the stopwatch, averages, the solve store and sync merging.
Shared by the PC app and the phone (which runs the same file). Run this file to check it: it prints "ok"."""
import json, math, os, random, statistics, string, time

DNF = "DNF"
FACES = "URFDLB"
AXIS = {"U": 0, "D": 0, "R": 1, "L": 1, "F": 2, "B": 2}
AVERAGES = (5, 12, 25, 50, 100)
KINDS = {"normal": "Normal", "compsim": "Comp Sim", "playground": "Playground"}
KEEP_DELETED = 60 * 86400  # how long a delete is remembered, so the other device hears about it
MAIN, MAIN_NAME = "main", "Main session"  # every device starts in this same session, so they never split


def scramble(rng=random, n=25):
    """n random turns: never the same face twice in a row, never three in a row on one axis (R L R)."""
    out = []
    while len(out) < n:
        f = rng.choice(FACES)
        if out and f == out[-1][0]:
            continue
        if len(out) >= 2 and AXIS[f] == AXIS[out[-1][0]] == AXIS[out[-2][0]]:
            continue
        out.append(f + rng.choice(("", "'", "2")))
    return " ".join(out)


def new_id():
    return "".join(random.choice(string.ascii_letters + string.digits) for _ in range(12))


# ---- times and averages (all in milliseconds) ----

def value(s):
    """A solve's time with its penalty: ms, or None for a DNF."""
    if s.get("penalty") == "DNF":
        return None
    return s["ms"] + (2000 if s.get("penalty") == "+2" else 0)


def fmt(v):
    """12.34, 1:02.34, DNF, or - when there's nothing yet. Hundredths are cut, not rounded, like the WCA."""
    if v is None:
        return "-"
    if v == DNF:
        return DNF
    cs = int(v) // 10
    m, s = divmod(cs // 100, 60)
    return f"{m}:{s:02d}.{cs % 100:02d}" if m else f"{s}.{cs % 100:02d}"


def fmt_solve(s):
    v = value(s)
    return DNF if v is None else fmt(v) + ("+" if s.get("penalty") == "+2" else "")


def trim(n):
    return 1 if n < 12 else math.ceil(n * 5 / 100)


def avg_of(vals):
    """Average of these values (None = DNF), dropping the best and worst as the WCA / csTimer do."""
    n, d = len(vals), trim(len(vals))
    if sum(v is None for v in vals) > d:
        return DNF
    keep = sorted(vals, key=lambda v: math.inf if v is None else v)[d:n - d]
    return round(sum(keep) / len(keep)) if keep else None  # too few to trim: no average yet


def average(solves, n):
    """Average of the last n solves, None if there aren't n yet."""
    if len(solves) < n:
        return None
    return avg_of([value(s) for s in solves[-n:]])


def best_avg(solves, n):
    best = None
    vals = [value(s) for s in solves]
    for i in range(n, len(vals) + 1):
        a = avg_of(vals[i - n:i])
        if a != DNF and (best is None or a < best):
            best = a
    if best is None and len(vals) >= n:
        return DNF
    return best


def best_avg_at(solves, n):
    """Where the best average of n ends (index of its last solve), or None."""
    vals, best, at = [value(s) for s in solves], None, None
    for i in range(n, len(vals) + 1):
        a = avg_of(vals[i - n:i])
        if a != DNF and (best is None or a < best):
            best, at = a, i - 1
    return at


def done(solves):
    return [v for v in (value(s) for s in solves) if v is not None]


def mean(solves):
    v = done(solves)
    return round(sum(v) / len(v)) if v else None


def median(solves):
    v = done(solves)
    return round(statistics.median(v)) if v else None


def stdev(solves):
    v = done(solves)
    return round(statistics.pstdev(v)) if len(v) > 1 else None


def best_single(solves):
    v = done(solves)
    return min(v) if v else None


def worst_single(solves):
    v = done(solves)
    return max(v) if v else None


def rounds(solves):
    """Comp sim: the solves in rounds of 5, in the order they were done."""
    return [solves[i:i + 5] for i in range(0, len(solves), 5)]


def bpa_wpa(four):
    """Best and worst possible average when 4 of 5 are done."""
    v = sorted((value(s) for s in four), key=lambda x: math.inf if x is None else x)
    bpa = DNF if v[2] is None else round(sum(v[:3]) / 3)  # 5th is the best: the 4th done is dropped
    wpa = DNF if v[3] is None else round(sum(v[1:]) / 3)  # 5th is the worst: the best done is dropped
    return bpa, wpa


def need_for(four, target):
    """The time the 5th solve needs for an average of at most target: ms, "any" or None if it can't be done."""
    bpa, wpa = bpa_wpa(four)
    if bpa == DNF or target < bpa:
        return None
    if wpa != DNF and target >= wpa:
        return "any"
    v = sorted(value(s) for s in four)
    return 3 * target - v[1] - v[2]


# ---- the stopwatch ----

class Timer:
    """Hold to get ready, let go to start, press to stop. Times are passed in (ms), so the PC and the phone
    can both give the exact moment of the key or finger, never the drawing loop's."""

    def __init__(self):
        self.state = "idle"     # idle, holding, inspect, inspect_hold, running, stopped (key still down)
        self.hold = 300
        self.inspection = False
        self.t0 = self.start = self.insp0 = 0.0
        self.penalty = ""
        self.last = None        # the time to show when idle: the last solve, or None for 0.00
        self.alerts = set()

    def phase(self, t):
        """The state as it should show now: holding turns into ready once held long enough."""
        if self.state in ("holding", "inspect_hold") and t - self.t0 >= self.hold:
            return "ready"
        return self.state

    def press(self, t):
        if self.state == "running":
            ms = round(t - self.start)
            self.state, self.last = "stopped", ms
            return {"ms": ms, "penalty": self.penalty}
        if self.state == "idle":
            self.state, self.t0 = "holding", t
        elif self.state == "inspect":
            self.state, self.t0 = "inspect_hold", t
        return None  # a held key repeating, or a press while waiting: nothing changes

    def release(self, t):
        ready = self.phase(t) == "ready"
        if self.state == "stopped":
            self.state = "idle"
        elif self.state == "holding":
            if ready:
                self._go(t, "")
            elif self.inspection:
                self.state, self.insp0, self.alerts = "inspect", t, set()
            else:
                self.state = "idle"
        elif self.state == "inspect_hold":
            if ready:
                over = t - self.insp0
                self._go(t, "DNF" if over > 17000 else "+2" if over > 15000 else "")
            else:
                self.state = "inspect"

    def _go(self, t, penalty):
        self.state, self.start, self.penalty = "running", t, penalty

    def cancel(self):
        self.state = "idle"

    def shown(self, t):
        """What the big number shows: elapsed ms while running, inspection seconds left, or the last time."""
        if self.state == "running":
            return round(t - self.start)
        return self.last

    def inspect_left(self, t):
        return 15 - int((t - self.insp0) // 1000)

    def beeps(self, t):
        """8 and 12 second inspection warnings, each once."""
        if self.state not in ("inspect", "inspect_hold"):
            return []
        out = [s for s in (8, 12) if t - self.insp0 >= s * 1000 and s not in self.alerts]
        self.alerts.update(out)
        return out


# ---- the solve store and sync ----

def fresh_session(name="Main session", kind="normal", now=None):
    now = now or time.time()
    return {"name": name, "kind": kind, "pinned": False, "created": now, "updated": now, "deleted": False}


def merge(a, b):
    """Combine two copies of the times (this device's and the other's): for each solve and session the copy
    changed most recently wins, so edits and deletes travel both ways. Nothing else is ever dropped."""
    out = {"v": 1, "current": a.get("current"), "sessions": {}, "solves": {}}
    for part in ("sessions", "solves"):
        pa, pb = a.get(part, {}), b.get(part, {})
        for k in set(pa) | set(pb):
            x, y = pa.get(k), pb.get(k)
            out[part][k] = dict(x if y is None or (x is not None and x["updated"] >= y["updated"]) else y)
    return out


def prune(data, now=None):
    now = now or time.time()
    for part in ("sessions", "solves"):
        for k in [k for k, v in data[part].items() if v.get("deleted") and v["updated"] < now - KEEP_DELETED]:
            del data[part][k]


class Store:
    """All sessions and solves, saved to times.json after every change."""

    def __init__(self, path):
        self.path, self.rev = path, 0
        try:
            with open(path, encoding="utf-8") as f:
                self.data = json.load(f)
        except (OSError, ValueError):
            self.data = {"v": 1, "current": None, "sessions": {}, "solves": {}}
        if self.ensure():
            self.save()

    # -- reading
    def sessions(self):
        """Live sessions: pinned first, then oldest first."""
        live = [(k, v) for k, v in self.data["sessions"].items() if not v.get("deleted")]
        return sorted(live, key=lambda kv: (not kv[1].get("pinned"), kv[1]["created"]))

    def session(self, sid=None):
        return self.data["sessions"][sid or self.data["current"]]

    def solves(self, sid=None):
        """Live solves of a session (the current one by default), oldest first, each with its "id"."""
        sid = sid or self.data["current"]
        out = [dict(v, id=k) for k, v in self.data["solves"].items() if v["session"] == sid and not v.get("deleted")]
        return sorted(out, key=lambda s: s["date"])

    def text(self):
        return json.dumps(self.data, separators=(",", ":"))

    # -- changing
    def ensure(self):
        """Keep the times tidy: one shared Main session (older copies made one per device: their solves move
        into it), at least one session, and a current one that exists. True if anything changed."""
        ses, now, changed = self.data["sessions"], time.time(), False
        dupes = [k for k, v in ses.items() if k != MAIN and not v.get("deleted") and v["name"] == MAIN_NAME
                 and v.get("kind", "normal") == "normal"]
        if dupes:
            if MAIN not in ses or ses[MAIN].get("deleted"):
                ses[MAIN] = fresh_session(now=min(ses[k]["created"] for k in dupes))
            for v in self.data["solves"].values():
                if v["session"] in dupes:
                    v.update(session=MAIN, updated=now)
            for k in dupes:
                ses[k].update(deleted=True, updated=now)
                if self.data.get("current") == k:
                    self.data["current"] = MAIN
            changed = True
        live = self.sessions()
        if not live:
            sid = MAIN if MAIN not in ses else new_id()
            ses[sid] = fresh_session()
            live, changed = self.sessions(), True
        cur = ses.get(self.data.get("current"))
        if cur is None or cur.get("deleted"):
            self.data["current"] = live[0][0]
            changed = True
        return changed

    def save(self):
        self.ensure()
        self.rev += 1
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(self.text())
            os.replace(tmp, self.path)  # never a half-written file
        except OSError:
            pass

    def add(self, ms, scr, penalty="", now=None):
        now = now or time.time()
        sid = new_id()
        self.data["solves"][sid] = {"session": self.data["current"], "ms": int(ms), "penalty": penalty,
                                    "scramble": scr, "date": now, "comment": "", "updated": now, "deleted": False}
        self.save()
        return sid

    def set(self, solve_id, **fields):
        self.data["solves"][solve_id].update(fields, updated=time.time())
        self.save()

    def delete(self, solve_id):
        self.set(solve_id, deleted=True)

    def new_session(self, name, kind="normal"):
        sid = new_id()
        self.data["sessions"][sid] = fresh_session(name, kind)
        self.data["current"] = sid
        self.save()
        return sid

    def edit_session(self, sid, **fields):
        self.data["sessions"][sid].update(fields, updated=time.time())
        self.save()

    def delete_session(self, sid):
        now = time.time()
        for k, v in self.data["solves"].items():
            if v["session"] == sid and not v.get("deleted"):
                v.update(deleted=True, updated=now)
        self.edit_session(sid, deleted=True)

    def use(self, sid):
        self.data["current"] = sid
        self.save()

    def take(self, other):
        """Merge in the other device's copy; True if anything here changed."""
        before = self.text()
        self.data = merge(self.data, other)
        prune(self.data)
        self.ensure()
        if self.text() != before:
            self.save()
            return True
        return False


def _check():
    import tempfile
    s = lambda sec, p="": {"ms": int(sec * 1000), "penalty": p}
    five = [s(10), s(11), s(12), s(13), s(14)]
    assert average(five, 5) == 12000
    assert average(five[:4], 5) is None
    assert average([s(10), s(11, "DNF"), s(12), s(13), s(14)], 5) == 13000
    assert average([s(10, "DNF"), s(11, "DNF"), s(12), s(13), s(14)], 5) == DNF
    assert value(s(10, "+2")) == 12000
    twelve = [s(t) for t in (5, 10, 10, 10, 10, 10, 10, 10, 10, 10, 10, 30)]
    assert average(twelve, 12) == 10000  # drops the 5 and the 30
    assert trim(100) == 5 and trim(25) == 2 and trim(50) == 3
    assert avg_of([1000]) is None and avg_of([]) is None
    assert mean([]) is None and median([]) is None and best_single([]) is None and stdev([s(3)]) is None
    assert best_avg(five + [s(20)], 5) == 12000
    assert fmt(None) == "-" and fmt(12349) == "12.34" and fmt(62340) == "1:02.34" and fmt(DNF) == DNF
    assert fmt_solve(s(10, "+2")) == "12.00+"
    four = [s(10), s(11), s(12), s(13)]
    assert bpa_wpa(four) == (11000, 12000)
    assert need_for(four, 11500) == 34500 - 11000 - 12000 and need_for(four, 10000) is None and need_for(four, 13000) == "any"
    rng = random.Random(1)
    for _ in range(200):
        m = scramble(rng).split()
        assert len(m) == 25
        for i in range(1, 25):
            assert m[i][0] != m[i - 1][0]
            if i >= 2:
                assert not (AXIS[m[i][0]] == AXIS[m[i - 1][0]] == AXIS[m[i - 2][0]])
    # stopwatch: short holds don't start, held-key repeats don't stop, the stop press doesn't re-arm
    t = Timer()
    t.press(0); t.release(100); assert t.state == "idle"
    t.press(1000); t.press(1100); t.press(1400); assert t.phase(1400) == "ready"
    t.release(1500); assert t.state == "running"
    r = t.press(13500); assert r == {"ms": 12000, "penalty": ""}
    assert t.press(13600) is None and t.state == "stopped"
    t.release(13700); assert t.state == "idle" and t.shown(20000) == 12000
    t.inspection = True
    t.press(0); t.release(50); assert t.state == "inspect"
    t.press(16000); t.release(16400); assert t.state == "running" and t.penalty == "+2"
    # store + merge
    d = tempfile.mkdtemp()
    a, b = Store(os.path.join(d, "a.json")), Store(os.path.join(d, "b.json"))
    b.data = json.loads(a.text())  # same start, like after a first sync
    x = a.add(10000, "R U")
    y = b.add(12000, "F D")
    assert a.take(b.data) and {v["ms"] for v in a.solves()} == {10000, 12000}
    b.take(a.data)
    b.data["solves"][x].update(penalty="+2", updated=time.time() + 5)   # later edit on b
    a.data["solves"][x].update(penalty="DNF", updated=time.time() - 5)  # earlier edit on a
    a.take(b.data)
    assert a.data["solves"][x]["penalty"] == "+2"
    b.delete(y)
    a.take(b.data)
    assert [v["ms"] for v in a.solves()] == [10000]
    only = a.data["current"]
    a.delete_session(only)
    assert len(a.sessions()) == 1 and a.data["current"] != only and a.solves() == []
    old = {"v": 1, "current": "x1", "sessions": {"x1": fresh_session(now=100), "x2": fresh_session(now=200)},
           "solves": {"a": {"session": "x1", "ms": 1000, "penalty": "", "scramble": "", "date": 1, "comment": "",
                            "updated": 1, "deleted": False},
                      "b": {"session": "x2", "ms": 2000, "penalty": "", "scramble": "", "date": 2, "comment": "",
                            "updated": 2, "deleted": False}}}
    with open(os.path.join(d, "old.json"), "w") as f:
        json.dump(old, f)
    c = Store(os.path.join(d, "old.json"))
    assert [k for k, _ in c.sessions()] == [MAIN] and c.data["current"] == MAIN
    assert sorted(v["ms"] for v in c.solves()) == [1000, 2000]
    fresh = Store(os.path.join(d, "new.json"))
    assert [k for k, _ in fresh.sessions()] == [MAIN]  # a new device joins the same session
    data = {"sessions": {"s": dict(fresh_session(), deleted=True, updated=0)}, "solves": {}}
    prune(data)
    assert data["sessions"] == {}
    print("ok")


if __name__ == "__main__":
    _check()
