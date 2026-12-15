"""Cube Coach: turn your cube in front of the webcam and it tells you the OLL or PLL algorithm to do.

Keys: A advanced on/off, R start over, D save what the camera saw (for fixing colour trouble), Esc quit.
"""
import collections, ctypes, functools, json, math, os, threading, time, tkinter as tk

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageTk

import cfop, chunks as ck, timer_core as tc, vision

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS = os.path.join(HERE, "settings.json")
CAMERA = 0           # try 1 if the wrong camera opens
STEADY = 2           # matching frames in a row before a side counts (about 1/15 s)
W, H = 1800, 906
CAM_BOX = (24, 80, 1376, 840)      # camera card, 1352 x 760: the same shape as the webcam, so nothing is cut off
PX, PY, PW, PH = 1396, 24, 380, 858  # right panel: 24 px from the right edge, like the left

# Style (DESIGN.md, "Ink"): a warm off-white ground, flat white cards with a hairline edge, ink (near-black) for
# what's chosen or pressed, green only for "done" or "ready". Text colours clear WCAG 4.5:1 on BG, CARD and CARD2.
BG, CARD, CARD2 = (244, 244, 241), (255, 255, 255), (238, 237, 233)
LINE = (228, 227, 222)  # the hairline edge round each card
TEXT, MUTED, FAINT = (24, 24, 27), (92, 92, 99), (108, 108, 115)
GOOD, WARN, ACCENT = (21, 128, 61), (194, 65, 12), (24, 24, 27)
CAM_ACCENT = (129, 140, 248)  # marks drawn over the camera picture: ink wouldn't show on a dark room
WHITE, SHADOW = (255, 255, 255), (20, 20, 24)
ON_CAM, ON_CAM_MUTED, CAM_GOOD = (248, 250, 252), (196, 204, 218), (34, 197, 94)  # over the camera: always light
PORTRAIT = False  # the phone held upright: a tall canvas (see use_portrait)
LIVE_Y = 410  # where the big number sits (lower and bigger room upright, see use_portrait)
CB = 800  # where the content ends, just above the tab bar (upright, use_portrait sets it from the phone's height)
PANEL_ZOOM, SHEET_ZOOM = 1.12, 1.2  # the coach's panel and the Algorithms sheet are drawn this much bigger (more
                                    # upright on the phone, see use_portrait), so their text is easy to read
PW, PH = round(PW / PANEL_ZOOM), round(PH / PANEL_ZOOM)  # the panel in its own (zoomed) units
SWATCH = {"white": (244, 244, 238), "yellow": (255, 212, 0), "red": (234, 48, 58),
          "orange": (255, 136, 16), "green": (20, 188, 98), "blue": (38, 110, 255)}
OFF = (214, 216, 224)  # a sticker that isn't the top colour, in OLL pictures


@functools.lru_cache(None)
def font(size, weight="regular"):
    name = {"regular": "Regular", "semi": "SemiBold", "bold": "Bold", "black": "ExtraBold"}[weight]
    try:  # Plus Jakarta Sans (SIL Open Font License), shipped in the fonts folder
        return ImageFont.truetype(os.path.join(HERE, "fonts", f"PlusJakartaSans-{name}.ttf"), size)
    except OSError:  # fonts folder missing: fall back to Windows' Segoe UI
        win = {"Regular": "segoeui.ttf", "SemiBold": "seguisb.ttf", "Bold": "segoeuib.ttf", "ExtraBold": "seguibl.ttf"}
        try:
            return ImageFont.truetype(os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", win[name]), size)
        except OSError:
            return ImageFont.load_default(size)


def load_settings():
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"top": "yellow"}


def turn_between(old, old_known, new, new_known):
    """How the same side was turned between two sightings: the quarter turn k (old[ROT[k]] lines up with new)
    and how many stickers visible both times still differ."""
    fo, fn = vision.features(old), vision.features(new)
    best = None
    for k in range(4):
        r = cfop.ROT[k]
        far = np.linalg.norm(fo[r] - fn, axis=1)
        both = old_known[r] & new_known
        score = (int(((far > 30) & both).sum()), float(far[both].sum()))
        if best is None or score < best[0]:
            best = (score, k)
    return best[1], best[0][0]


def save_settings(settings):
    try:
        with open(SETTINGS, "w", encoding="utf-8") as f:
            json.dump(settings, f)
    except OSError:
        pass


VAULT = os.path.join(HERE, "vault.json")
STRIPS = [18, 19, 20, 9, 10, 11, 45, 46, 47, 36, 37, 38]  # side stickers of the top layer: front, right, back, left


def load_vault():
    try:
        with open(VAULT, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def piece_arrows(alg, auf):
    """Where each top-layer sticker goes when you do the algorithm: [(from, to)] over the 9 top squares."""
    moves = cfop._moves(alg) + ([("U", cfop.AUFS.index(auf))] if auf else [])
    idx = np.arange(54)[cfop.perm(moves)]
    for k in range(1, 4):  # algorithms with a y in them end turned: turn back so the centres line up
        if (idx[4::9] == np.arange(4, 54, 9)).all():
            break
        idx = np.arange(54)[cfop.perm(moves + [("y", k)])]
    return [(int(idx[i]), i) for i in range(9) if idx[i] != i and idx[i] < 9]


def vault_entry(res):
    view = res["view"]
    top = view[4]
    e = {"id": res["case"]["id"], "set": res["stage"], "name": res["case"].get("name", ""), "alg": res["alg"],
         "auf": res.get("auf", ""), "top": [view[i] == top for i in range(9)], "sides": [view[i] == top for i in STRIPS],
         "saved": time.strftime("%b %d")}
    if res["stage"] == "PLL":
        e["arrows"] = piece_arrows(res["alg"], e["auf"])
    if res.get("adv"):
        e["adv"] = {"id": res["adv"]["case"]["id"], "alg": res["adv"]["alg"], "auf": res["adv"].get("auf", "")}
    return e


def from_full(a, names, letters):
    """A whole-cube reading (all six sides) in the same shape as a last-layer answer."""
    d = dict(a)
    d["name_of"] = {L: names[letters.index(L)] for L in cfop.FACES}
    if a.get("case") and not a.get("alg"):
        d["alg"] = a["case"]["alg"]
    return d


class Coach:
    """Everything except the window: collects sides as they go past and works out what to do."""

    def __init__(self):
        self.settings = {"top": "yellow", "advanced": False, "step": "Auto"}
        self.settings.update(load_settings())
        self.settings["top"] = "yellow"  # always a white cross, so the last layer is always yellow
        self.vault, self.vault_open, self.vault_scroll, self.panel_rev = load_vault(), False, 0, 0
        self.calibrating, self.cal = False, []
        self.sheet = {"open": False, "tab": SHEET_TABS[0] if SHEET_TABS else "OLL", "scroll": 0, "max": 0}
        vision.set_calibration(self.settings.get("calib"))
        if self.settings.get("step") in ("OLL", "PLL"):
            self.settings["step"] = "LL"  # old OLL/PLL pins are now one "Last layer" step
        self.buttons = {}  # clickable areas on the panel, filled in when it's drawn
        self.practice = Practice(self.settings)  # the timer, times, stats and sessions tabs
        self.reset()

    def reset(self):
        self.slots = []      # one per side seen since the cube last changed
        self.prev, self.steady, self.prev_t = None, 0, 0.0
        self.result, self.note, self.shown = None, "", 0
        self.waiting = None  # (answer, since): a different answer must hold before it replaces the one on screen
        self.version, self.asked, self.pending, self.flash = 0, 0, None, 0.0
        self.mode, self.live, self.seen_top, self.seen_sides = "ll", None, False, 0
        self.named, self.seen_bgr = [], {}  # centre colours seen so far, and their names

    def fresh(self):
        return self.slots

    def see(self, det, now):
        if det is None:
            if now - self.prev_t > 0.5:  # a missed frame or two doesn't break a steady view; half a second does
                self.prev, self.steady = None, 0
            return
        colors, known = det[0], det[2]
        g = det[1].reshape(-1, 2)
        centre, width = g[4], np.linalg.norm(g[5] - g[3]) * 1.5
        same = self.prev is not None and turn_between(self.prev[0], self.prev[1], colors, known)[1] < 2             and np.linalg.norm(centre - self.prev[2]) < 0.6 * max(width, self.prev[3])  # same place, not just same colours
        self.steady = self.steady + 1 if same else 1
        self.prev, self.prev_t = (colors, known, centre, width), now
        if self.calibrating:
            f = vision.features(colors)
            big = np.linalg.norm(det[1].reshape(-1, 2)[2] - det[1].reshape(-1, 2)[0]) * 1.5 > 200  # held close, not a shirt
            if big and self.steady >= 5 and known.sum() == 9 and np.linalg.norm(f - f.mean(0), axis=1).max() < 20:
                self.calibrate_with(colors)
            return
        if self.steady >= STEADY and known.sum() >= 6:
            self.capture(colors, known, now)

    def capture(self, colors, known, now):
        f = vision.features(colors[4])
        dist = [np.linalg.norm(f - vision.features(s["centre"])) for s in self.slots]
        k = int(np.argmin(dist)) if dist else -1
        new = {"centre": colors[4], "colors": colors.copy(), "known": known.copy(), "t": now}
        if k < 0 or (dist[k] > 30 and len(self.slots) < 6):
            self.slots.append(new)
            self.flash = now
        else:
            old = self.slots[k]
            turn, differ = turn_between(old["colors"], old["known"], colors, known)
            if differ >= 3:
                # this side looks different now (the cube was turned): replace it. Never two sides of one colour;
                # evaluate() then drops any older side that no longer fits.
                self.slots[k] = new
                self.flash = now
            else:  # same side again: fill in anything hidden this time from what we saw before
                r = cfop.ROT[turn]
                fill = ~known & old["known"][r]
                new["colors"][fill] = old["colors"][r][fill]
                new["known"] = known | old["known"][r]
                if differ == 0 and (new["known"] == old["known"][r]).all():
                    self.slots[k] = dict(new, t=old["t"])
                    return  # nothing new: don't redo the work every frame
                self.slots[k] = new
        self.version += 1
        self.evaluate(now)

    def _look(self, slots):
        """Read a set of sides as a last layer: (reading or None if F2L isn't finished, top seen?, side rows)."""
        top = self.settings["top"]
        bottom = cfop.frame(top)[3]
        names = vision.name_slots([s["centre"] for s in slots])
        seen = {n: s["centre"] for n, s in zip(names, slots)}
        tries = [names]
        swap = {"red": "orange", "orange": "red"}
        if sum(n in swap for n in names) == 1:  # only one of red/orange seen: easy to mix up, so try both
            tries.append([swap.get(n, n) for n in names])
        best = None
        for names in tries:
            seen = {n: s["centre"] for n, s in zip(names, slots)}
            seen_top, rows, wrong = None, {}, []
            for n, s in zip(names, slots):
                stickers = vision.name_stickers(s["colors"], seen)
                stickers = [x if k else None for x, k in zip(stickers, s["known"])]
                stickers[4] = n
                kind, data, bad = cfop.side_view(stickers, top, bottom)
                if kind == "top":
                    seen_top = data
                elif kind == "side" and data is not None:
                    rows[n] = data
                if bad and kind == "side":  # only real sides can say F2L isn't done; a "white side" never counts
                    wrong.append(bad)
            # F2L counts as unfinished only on solid evidence, not one finger or glare spot
            # last layer is the default: only switch to the full F2L scan when two sides are clearly scrambled
            pin = self.settings.get("step", "Auto")
            unfinished = pin == "F2L" or (pin == "Auto" and sum(b >= 3 for b in wrong) >= 2)
            r = None if unfinished else cfop.ll_read(top, seen_top, rows, zbll=self.settings.get("advanced"),
                                                     only=pin if pin in ("OLL", "PLL") else None)
            score = 99 if r is None else r["best"]
            if best is None or score < best[0]:
                best = (score, r, seen_top, rows, names, seen)
        return best[1:]

    def evaluate(self, now=0.0):
        """Which step is this, and what could the case be, from the sides seen so far."""
        self.live, self.seen_top, self.seen_sides = None, False, 0
        if not self.slots:
            self.mode = "ll"
            return
        r, seen_top, rows, names, seen = self._look(self.slots)
        # sides that contradict each other mean the cube moved on (or one was misread): drop the oldest
        while r is not None and r["best"] > 1 and len(self.slots) > 1:
            oldest = min(self.slots, key=lambda s: s["t"])
            self.slots = [s for s in self.slots if s is not oldest]  # by identity: they hold arrays
            r, seen_top, rows, names, seen = self._look(self.slots)
        self.named = [(vision.features(s["centre"][None])[0], n) for n, s in zip(names, self.slots)]
        self.seen_bgr = seen
        if r is None:
            self.mode, self.waiting = "full", None  # F2L isn't finished: read the whole cube from all six sides
            return
        self.mode, self.live = "ll", r
        self.seen_top, self.seen_sides = seen_top is not None, len(rows)
        if not r["answer"]:
            self.waiting = None
            if r.get("likely"):  # the algorithm now, marked "likely" until one more side confirms it
                res = cfop.ll_answer(r["likely"], self.settings["top"])
                res["likely"] = True
                res["adv_note"] = "Confirm the case with one more side first."
                self.show(res)
            return
        top = self.settings["top"]
        res = cfop.ll_answer(r["answer"], top)
        if r.get("any_hold"):
            res["front"] = None
        if "zbll" in r:
            res["adv"] = cfop.ll_answer(r["zbll"], top)
        elif r.get("zbll_need"):
            res["adv_note"] = "Show me all four sides and I'll find the one-look ZBLL."
        elif res["stage"] == "OLL":
            res["adv_note"] = ("Show me all four sides and I'll check for a one-look ZBLL."
                               if r.get("any_hold") else
                               "The one-look ZBLL needs the top edges to make a cross first; this OLL doesn't.")
        elif res["stage"] == "PLL":
            res["adv_note"] = "PLL is already the last step: nothing further to skip."
        # Replacing an algorithm you may be in the middle of doing needs the new answer to hold for a moment
        different = self.result and (res["stage"], res.get("case", {}).get("id")) != \
            (self.result["stage"], self.result.get("case", {}).get("id"))
        if different:
            if not self.waiting or self.waiting[0].get("case", {}).get("id") != res.get("case", {}).get("id"):
                self.waiting = (res, now)
            else:
                self.waiting = (res, self.waiting[1])
        else:
            self.waiting = None
            self.show(res)

    def show(self, res):
        key = (res["stage"], res.get("case", {}).get("id"), res.get("alg"), res.get("front"), res.get("auf"),
               res.get("pre"), (res.get("adv") or {}).get("alg"), res.get("adv_note"), res.get("likely"))
        if self.result is None or key != self.result["key"]:
            self.shown += 1
            res["key"], res["version"] = key, self.shown
            self.result = res
        self.note = ""

    def save_to_vault(self):
        r = self.result
        if not r or r["stage"] not in ("OLL", "PLL"):
            self.note = "Scan an OLL or PLL first, then save it."
            return
        if r.get("likely"):
            self.note = "Show one more side to confirm it, then save."
            return
        e = vault_entry(r)
        if not self.is_saved(e):
            self.vault.insert(0, e)
            self._write_vault()
        self.note = ""

    def is_saved(self, e=None):
        r = self.result
        if e is None:
            if not r or r["stage"] not in ("OLL", "PLL") or r.get("likely"):
                return False
            e = vault_entry(r)
        return any(v["id"] == e["id"] and v["alg"] == e["alg"] and v["top"] == e["top"] and v["sides"] == e["sides"]
                   for v in self.vault)

    def delete_from_vault(self, i):
        if 0 <= i < len(self.vault):
            del self.vault[i]
            self.vault_scroll = max(0, min(self.vault_scroll, len(self.vault) - 1))
            self._write_vault()

    def _write_vault(self):
        self.panel_rev += 1
        try:
            with open(VAULT, "w", encoding="utf-8") as f:
                json.dump(self.vault, f, indent=1)
        except OSError:
            self.note = "Couldn't save the vault file."

    def toggle_vault(self):
        self.vault_open = not self.vault_open
        self.vault_scroll = 0
        self.panel_rev += 1

    def toggle_advanced(self):
        self.settings["advanced"] = not self.settings.get("advanced")
        save_settings(self.settings)
        self.evaluate()

    def toggle_calibration(self):
        """Start (or cancel) calibrating: show the 6 sides of a solved cube, one at a time."""
        self.calibrating = not self.calibrating
        self.cal = []
        self.reset_scan()
        if self.calibrating:
            vision.set_calibration(None)  # don't filter by old colours while learning new ones
        else:
            vision.set_calibration(self.settings.get("calib"))
        self.panel_rev += 1

    def calibrate_with(self, colors):
        c = np.median(colors, 0)
        f = vision.features(c[None])[0]
        for i, old in enumerate(self.cal):
            if np.linalg.norm(vision.features(old[None])[0] - f) < 25:
                self.cal[i] = (old + c) / 2  # the same side again
                return
        self.cal.append(c)
        self.flash = time.time()
        if len(self.cal) == 6:
            names = vision.name_slots(self.cal)
            if len(set(names)) == 6:
                self.settings["calib"] = {n: [float(x) for x in c] for n, c in zip(names, self.cal)}
                save_settings(self.settings)
                vision.set_calibration(self.settings["calib"])
                self.note = "Calibrated: from now on only your cube's six colours count."
            else:
                self.note = "Calibration didn't work: show each of the 6 sides once, steady, in good light."
            self.calibrating, self.cal = False, []
            self.panel_rev += 1

    def toggle_mastered(self, e):
        """Tick (or untick) a case as learned: it fades on the sheet, and stays that way next time."""
        key = f"{e['tab']}|{e['name']}"
        done = self.settings.setdefault("mastered", [])
        done.remove(key) if key in done else done.append(key)
        save_settings(self.settings)
        self.panel_rev += 1

    def reset_scan(self):
        keep = (self.settings, self.vault, self.vault_open, self.vault_scroll, self.panel_rev, self.calibrating, self.cal)
        self.reset()
        (self.settings, self.vault, self.vault_open, self.vault_scroll, self.panel_rev, self.calibrating,
         self.cal) = keep

    def guide(self):
        """What to do next, in a few words."""
        if self.calibrating:
            return f"Calibrating: show each side of your solved cube, one at a time, steady ({len(self.cal)}/6)"
        pin = self.settings.get("step", "Auto")
        if self.mode == "full":
            if pin == "F2L":
                return f"F2L: show me all six sides ({len(self.slots)}/6)."
            return f"F2L doesn't look finished: show all six sides ({len(self.slots)}/6), or pick OLL or PLL below."
        r = self.live
        if pin == "PLL" and not (r and (r["answer"] or r.get("need_hold"))):
            return "PLL: show me two sides next to each other."
        if not r:
            return "Show me the cube: top face first."
        if r["answer"]:
            return "Got it."
        n = len(r["labels"])
        if r.get("need_top"):
            return f"Looks like {r['labels'][0]}: show me the top to be sure."
        if r.get("likely"):
            return f"Probably {r['likely'][0]['id']}: show one more side to confirm."
        if r.get("need_hold"):
            return f"It's {r['labels'][0]}. Show one more side so I know which way to hold it."
        if r["best"] > 1:
            return "Those colours don't fit. Show that side again."
        if not self.seen_top:
            return f"{n} possible. Show me the top face."
        if self.step() == "PLL":
            return "Top is done: show me two sides next to each other."
        return f"{n} possible. Tip it to show one side."

    def tick(self, now):
        """Show a held-back answer; in a full scan, read the cube once all six sides are seen."""
        if self.waiting and now - self.waiting[1] > 0.8:
            res, self.waiting = self.waiting[0], None
            self.show(res)
        if self.pending:
            version, got, names = self.pending
            self.pending = None
            if got is None:
                self.reset()
                self.note = "That didn't add up. Show me every side again, in good light."
            else:
                a, cube, letters = got
                res = from_full(a, names, letters)
                if a["stage"] == "f2l":
                    res["adv_note"] = "Advanced last-slot sets (ZBLS, Winter Variation) aren't in yet."
                self.show(res)
        fresh = self.fresh()
        if self.mode == "full" and len(fresh) == 6 and self.version != self.asked:
            self.asked = self.version
            sides = [dict(s) for s in fresh]
            threading.Thread(target=self._read, args=(self.version, sides), daemon=True).start()

    def _read(self, version, sides):
        names = None
        try:
            ids = vision.sort_stickers([s["colors"] for s in sides])
            names = vision.name_colors([s["centre"] for s in sides])
            got = cfop.read_cube(ids, names, self.settings.get("top", "yellow"))
        except Exception:
            got = None
        self.pending = (version, got, names)

    def describe(self, colors, known):
        """The side in view right now: {'kind': top/side/bottom, 'name', 'ok' (F2L rows solid), 'row' (sticker
        indices of its last-layer row), 'names'}, or None while its colour isn't known yet."""
        if not self.named:
            return None
        f = vision.features(colors[4:5])[0]
        feat, name = min(self.named, key=lambda nc: np.linalg.norm(nc[0] - f))
        if np.linalg.norm(feat - f) > 30:
            return None
        stick = vision.name_stickers(colors, self.seen_bgr)
        stick = [x if k else None for x, k in zip(stick, known)]
        stick[4] = name
        top = self.settings["top"]
        out = {"name": name, "names": stick, "row": None}
        kind, data, wrong = cfop.side_view(stick, top, cfop.frame(top)[3])
        if kind == "side" and data and len(data) == 1 and not wrong:  # only point at a row we're sure of
            k = min(range(4), key=lambda k: sum(stick[i] not in (name, None) for i in cfop.ROT[k][3:]))
            out["row"] = [int(i) for i in cfop.ROT[k][:3]]
        return dict(out, kind=kind, ok=not wrong)

    def colour(self, letter, res=None):
        return (res or self.result)["name_of"][letter]

    def set_step(self, step):
        """Pin the step (F2L = first layers, LL = last layer: OLL or PLL, never white) or Auto."""
        self.settings["step"] = step
        save_settings(self.settings)
        self.evaluate()
        self.panel_rev += 1

    def step(self):
        """Short name of the step we think you're on, for the badge on the camera."""
        if self.settings.get("step", "Auto") == "F2L":
            return "F2L"
        if self.mode == "full":
            return "F2L"
        labels = self.live["labels"] if self.live else []
        if labels and all(l.startswith("OLL") for l in labels):
            return "OLL"
        if labels and all(not l.startswith("OLL") for l in labels):
            return "PLL"
        return "Last layer"


# ---------------- drawing ----------------
@functools.lru_cache(4096)
def _rr(w, h, r):
    """A smooth-edged rounded-rectangle mask, w x h pixels, corner radius r (cached: most shapes repeat)."""
    return Image.new("L", (w, h), 255) if r <= 0 else rounded_mask((w, h), r)


@functools.lru_cache(4096)
def _ring(w, h, r, lw):
    """The outline of _rr(w, h, r), lw pixels thick."""
    m = _rr(w, h, r).copy()
    iw, ih = w - 2 * lw, h - 2 * lw
    if iw > 0 and ih > 0:
        m.paste(0, (lw, lw, lw + iw, lw + ih), _rr(iw, ih, max(0, r - lw)))
    return m


def _col(im, c):
    return tuple(c) + (255,) if im.mode == "RGBA" and len(c) == 3 else tuple(c)


def aa_round(im, x0, y0, x1, y1, r, fill=None, outline=None, lw=1):
    """A rounded rectangle (or, square with r = half, a circle) with smooth edges, in pixels."""
    x0, y0, x1, y1 = round(x0), round(y0), round(x1), round(y1)
    w, h = x1 - x0, y1 - y0
    if w <= 0 or h <= 0:
        return
    r = max(0, min(round(r), w // 2, h // 2))
    if fill is not None:
        im.paste(_col(im, fill), (x0, y0, x1, y1), _rr(w, h, r))
    if outline is not None:
        im.paste(_col(im, outline), (x0, y0, x1, y1), _ring(w, h, r, max(1, round(lw))))


def aa_shape(im, pts, color, draw, ss=3):
    """Lines and polygons with smooth edges: drawn 3x bigger on a mask round their points, shrunk, then the colour
    laid through it. draw(d, pts) does the drawing on the mask, with pts already moved and scaled."""
    pad = 8
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    x0, y0 = int(math.floor(min(xs))) - pad, int(math.floor(min(ys))) - pad
    x1, y1 = int(math.ceil(max(xs))) + pad, int(math.ceil(max(ys))) + pad
    w, h = x1 - x0, y1 - y0
    if w <= 0 or h <= 0:
        return
    m = Image.new("L", (w * ss, h * ss), 0)
    draw(ImageDraw.Draw(m), [((x - x0) * ss, (y - y0) * ss) for x, y in pts], ss)
    im.paste(_col(im, color), (x0, y0, x1, y1), m.resize((w, h), Image.BOX))


def rounded_mask(size, radius, scale=3):
    m = Image.new("L", (size[0] * scale, size[1] * scale), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, m.width - 1, m.height - 1], radius * scale, fill=255)
    return m.resize(size, Image.LANCZOS)


@functools.lru_cache(4)
def cam_mask(size, k):
    return rounded_mask(size, round(26 * k))


SUPER = 1  # Pen draws at the final size: text comes out sharp (drawing big and shrinking made it soft); shapes get
           # smooth edges from the cached masks below instead


@functools.lru_cache(512)
def _shadow_mask(w, h, r, lift, blur, strength):
    """A soft card shadow as a mask (all in pixels), worked out at a quarter size; cards of one size share it."""
    q, pad = 4, blur * 2 + lift
    sw, sh = int((w + 2 * pad) / q) + 1, int((h + 2 * pad) / q) + 1
    m = Image.new("L", (sw, sh), 0)
    ImageDraw.Draw(m).rounded_rectangle([pad / q, (pad + lift) / q, (w + pad) / q, (h + pad + lift) / q], r / q,
                                        fill=strength)
    return m.filter(ImageFilter.GaussianBlur(blur / q)).resize((sw * q, sh * q), Image.BILINEAR), pad


class Pen:
    """Draws at SUPER times the final size and shrinks, so rounded shapes and text come out smooth at any window size.
    Everything is given in layout units; k is how many screen pixels one unit is."""

    def __init__(self, size, bg, k=1.0):
        self.k, self.S, self.size = k, SUPER * k, size
        self.im = Image.new("RGB", (round(size[0] * self.S), round(size[1] * self.S)), bg)
        self.d = ImageDraw.Draw(self.im)

    def _w(self, width):
        return max(1, round(width * self.S))

    def box(self, b, r, fill, outline=None, width=1, shadow=True):
        r = min(r * 1.2, (b[2] - b[0]) / 2, (b[3] - b[1]) / 2)  # chunkier, softer corners everywhere
        if fill == CARD and b[3] - b[1] > 40:  # glass cards float: a soft shadow under, a hairline edge round
            if shadow:
                self.shadow(b, r)
            if outline is None:
                outline, width = LINE, 1
        S = self.S
        aa_round(self.im, b[0] * S, b[1] * S, b[2] * S, b[3] * S, r * S, fill, outline, self._w(width))

    def shadow(self, b, r, lift=3, blur=10, strength=14):
        """A soft drop shadow under a card, worked out at a quarter size so it stays cheap on the phone."""
        S = self.S
        x0, y0 = round(b[0] * S), round(b[1] * S)
        m, pad = _shadow_mask(round((b[2] - b[0]) * S), round((b[3] - b[1]) * S), round(r * S), round(lift * S),
                              max(1, round(blur * S)), strength)
        self.im.paste(SHADOW, (x0 - pad, y0 - pad, x0 - pad + m.width, y0 - pad + m.height), m)

    def dot(self, x, y, r, fill, outline=None, width=1):
        S = self.S
        aa_round(self.im, (x - r) * S, (y - r) * S, (x + r) * S, (y + r) * S, r * S, fill, outline, self._w(width))

    def text(self, xy, s, size, weight="regular", fill=TEXT, anchor="la"):
        self.d.text((xy[0] * self.S, xy[1] * self.S), s, font=font(round(size * self.S), weight), fill=fill,
                    anchor=anchor)

    def width(self, s, size, weight="regular"):
        return self.d.textlength(s, font=font(round(size * self.S), weight)) / self.S

    def poly(self, pts, fill):
        aa_shape(self.im, [(x * self.S, y * self.S) for x, y in pts], fill, lambda d, q, ss: d.polygon(q, fill=255))

    def line(self, pts, fill, width):
        w = width * self.S
        aa_shape(self.im, [(x * self.S, y * self.S) for x, y in pts], fill,
                 lambda d, q, ss: d.line(q, fill=255, width=max(1, round(w * ss)), joint="curve"))

    def done(self):
        size = (round(self.size[0] * self.k), round(self.size[1] * self.k))
        return self.im if self.im.size == size else self.im.resize(size, Image.LANCZOS)


_scaled_fonts = {}


class SDraw:
    """ImageDraw that takes layout units and draws them k times bigger (fonts and line widths too)."""

    def __init__(self, img, k, size):
        self.d, self.k, self.size, self.im = ImageDraw.Draw(img), k, size, img

    def _xy(self, v):
        if len(v) and isinstance(v[0], (tuple, list, np.ndarray)):
            return [(float(p[0]) * self.k, float(p[1]) * self.k) for p in v]
        return [float(a) * self.k for a in v]

    def _f(self, f):
        key = (id(f), self.k)
        if key not in _scaled_fonts:
            _scaled_fonts[key] = f.font_variant(size=max(1, round(f.size * self.k)))
        return _scaled_fonts[key]

    def _kw(self, kw):
        if "width" in kw:
            kw["width"] = max(1, round(kw["width"] * self.k))
        if "font" in kw:
            kw["font"] = self._f(kw["font"])
        return kw

    def rounded_rectangle(self, box, radius, **kw):
        x0, y0, x1, y1 = self._xy(box)
        aa_round(self.im, x0, y0, x1, y1, radius * self.k, kw.get("fill"), kw.get("outline"),
                 max(1, kw.get("width", 1) * self.k))

    def ellipse(self, box, **kw):
        x0, y0, x1, y1 = self._xy(box)
        if abs((x1 - x0) - (y1 - y0)) < 1:  # a circle: smooth edges
            aa_round(self.im, x0, y0, x1, y1, (x1 - x0) / 2, kw.get("fill"), kw.get("outline"),
                     max(1, kw.get("width", 1) * self.k))
        else:
            self.d.ellipse([x0, y0, x1, y1], **self._kw(kw))

    def rectangle(self, box, **kw):
        self.d.rectangle(self._xy(box), **self._kw(kw))

    def line(self, pts, **kw):
        self.d.line(self._xy(pts), **self._kw(kw))

    def polygon(self, pts, **kw):
        self.d.polygon(self._xy(pts), **self._kw(kw))

    def text(self, xy, text, **kw):
        self.d.text(self._xy(xy), text, **self._kw(kw))

    def textlength(self, text, font):
        return self.d.textlength(text, font=self._f(font)) / self.k


_wraps = {}


def wrap(p, words, size, weight, maxw):
    """Split words into lines that fit maxw (remembered: the same text at the same size always splits the same)."""
    key = (words, size, weight, round(maxw, 1), p.S)
    if key not in _wraps:
        if len(_wraps) > 4000:
            _wraps.clear()
        _wraps[key] = _wrap(p, words, size, weight, maxw)
    return list(_wraps[key])


@functools.lru_cache(8192)
def _word_w(word, size, weight, S):
    return ImageDraw.Draw(Image.new("L", (1, 1))).textlength(word, font=font(round(size * S), weight)) / S


def _wrap(p, words, size, weight, maxw):
    """Each word is measured once (and remembered); a line's width is its words plus the spaces between."""
    space = _word_w(" ", size, weight, p.S)
    lines, cur, cw = [], [], 0.0
    for w in words.split():
        ww = _word_w(w, size, weight, p.S)
        if cur and cw + space + ww > maxw:
            lines.append(" ".join(cur))
            cur, cw = [w], ww
        else:
            cw = cw + space + ww if cur else ww
            cur.append(w)
    return lines + [" ".join(cur)] if cur else lines


def even_wrap(p, words, size, weight, maxw):
    """Like wrap, but with lines of even length (no single move left alone on the last line)."""
    lines = wrap(p, words, size, weight, maxw)
    if len(lines) < 2:
        return lines
    lo, hi = maxw / len(lines), maxw
    for _ in range(14):  # the narrowest width that still needs no more lines
        mid = (lo + hi) / 2
        if len(wrap(p, words, size, weight, mid)) <= len(lines):
            hi = mid
        else:
            lo = mid
    return wrap(p, words, size, weight, hi + 1)


def draw_case(p, coach, res, x, y, cell=26):
    """Top-layer picture as you hold it: front at the bottom, with the side stickers around it."""
    view = res["view"]
    oll = res["stage"] == "OLL"

    def fill(i):
        return SWATCH[coach.colour(view[i], res)] if not oll or view[i] == view[4] else OFF

    gap, strip = 4, 8
    ox, oy = x + strip + gap, y + strip + gap
    for r in range(3):
        for c in range(3):
            p.box((ox + c * (cell + gap), oy + r * (cell + gap), ox + c * (cell + gap) + cell,
                   oy + r * (cell + gap) + cell), 6, fill(r * 3 + c))
    span = 3 * cell + 2 * gap
    for k in range(3):  # side stickers of the top layer: front, right, back, left
        a0 = k * (cell + gap)
        p.box((ox + a0, oy + span + gap, ox + a0 + cell, oy + span + gap + strip), 4, fill(18 + k))
        p.box((ox + span + gap, oy + span - a0 - cell, ox + span + gap + strip, oy + span - a0), 4, fill(9 + k))
        p.box((ox + span - a0 - cell, y, ox + span - a0, y + strip), 4, fill(45 + k))
        p.box((x, oy + a0, x + strip, oy + a0 + cell), 4, fill(36 + k))
    return span + 2 * (strip + gap)


def chips(p, groups, x, y, maxw, size=26, extra=None, bg=CARD2):
    """Moves as rounded chips, one per finger-trick group, wrapping onto new lines."""
    cx, cy, h = x, y, size + 22
    items = [(g, bg, TEXT) for g in groups] + ([(extra, None, MUTED)] if extra else [])
    for g, bg, fg in items:
        w = p.width(g, size, "bold") + 26
        if cx > x and cx + w > x + maxw:
            cx, cy = x, cy + h + 8
        if bg:
            p.box((cx, cy, cx + w, cy + h), 14, bg)
        p.text((cx + w / 2, cy + h / 2 + 1), g, size, "bold" if bg else "semi", fg, "mm")
        cx += w + 8
    return cy + h


def groups_of(alg):
    """Split an algorithm into the groups written in brackets; long runs get cut into chunks of four."""
    out, cur = [], []
    for tok in alg.replace("(", " ( ").replace(")", " ) ").split() + ["("]:
        if tok in "()":
            out += [" ".join(cur[i:i + 4]) for i in range(0, len(cur), 4)] if len(cur) > 5 else ([" ".join(cur)] if cur else [])
            cur = []
        else:
            cur.append(tok)
    return out


def hold(p, coach, res, x, y, gap=40):
    rows = ((res["front"], "facing you"), (res["top"], "on top"))
    if res["front"] is None:  # any way round: the picture is the instruction
        for j, line in enumerate(("Turn the cube until", "your top matches", "the picture.")):
            p.text((x, y - 10 + j * 22), line, 15, "bold")
        return
    for i, (letter, words) in enumerate(rows):
        name = coach.colour(letter, res)
        yy = y + i * gap
        p.dot(x + 11, yy, 11, SWATCH[name], outline=(255, 255, 255), width=2)
        p.text((x + 31, yy - 7), name.capitalize(), 17, "bold", anchor="lm")
        p.text((x + 31, yy + 12), words, 12, fill=MUTED, anchor="lm")


def advanced_block(p, coach, res, x, y, inner):
    p.box((x, y, x + inner, y + 2), 1, CARD2)
    p.text((x, y + 14), "ADVANCED", 12, "black", ACCENT)
    adv = res.get("adv")
    if adv:
        p.text((x, y + 34), adv["case"]["id"].replace("ZBLL ", "ZBLL  "), 17, "bold")
        front, top = coach.colour(adv["front"], adv), coach.colour(adv["top"], adv)
        for j, line in enumerate(wrap(p, f"Skips PLL: one algorithm solves the whole last layer. Hold {front} "
                                         f"facing you, {top} on top.", 13, "regular", inner)):
            p.text((x, y + 60 + j * 18), line, 13, fill=MUTED)
        extra = f"then {adv['auf']}" if adv.get("auf") else None
        return chips(p, groups_of(adv["alg"]), x, y + 102, inner, size=19, extra=extra)
    lines = wrap(p, res.get("adv_note") or "Nothing extra for this step.", 14, "regular", inner)
    for j, line in enumerate(lines):
        p.text((x, y + 36 + j * 20), line, 14, fill=MUTED)
    return y + 36 + len(lines) * 20


ADV_BTN = (PW - 136, 8, PW, 44)  # in panel coordinates
VAULT_BTN = (PW - 136, 50, PW, 80)
LIGHT = (100, 116, 139)  # a top sticker in a vault PLL picture: its colour doesn't matter, only where it goes


def draw_simple(p, e, x, y, cell=17):
    """Vault picture: OLL = which stickers are yellow; PLL = a plain top with arrows for where pieces go."""
    gap, strip = 3, 6
    ox, oy = x + strip + gap, y + strip + gap
    span = 3 * cell + 2 * gap
    pll = e["set"] == "PLL"
    ctr = {}
    for i in range(9):
        r, c = divmod(i, 3)
        bx, by = ox + c * (cell + gap), oy + r * (cell + gap)
        ctr[i] = (bx + cell / 2, by + cell / 2)
        p.box((bx, by, bx + cell, by + cell), 4, LIGHT if pll else (SWATCH["yellow"] if e["top"][i] else OFF))
    if not pll:
        for k in range(3):
            a0 = k * (cell + gap)
            f, rr, b, l = (SWATCH["yellow"] if e["sides"][n] else OFF for n in (k, 3 + k, 6 + k, 9 + k))
            p.box((ox + a0, oy + span + gap, ox + a0 + cell, oy + span + gap + strip), 2, f)
            p.box((ox + span + gap, oy + span - a0 - cell, ox + span + gap + strip, oy + span - a0), 2, rr)
            p.box((ox + span - a0 - cell, y, ox + span - a0, y + strip), 2, b)
            p.box((x, oy + a0, x + strip, oy + a0 + cell), 2, l)
    for a, b in e.get("arrows", []):
        (x0, y0), (x1, y1) = ctr[a], ctr[b]
        dx, dy = x1 - x0, y1 - y0
        n = max(1e-6, (dx * dx + dy * dy) ** 0.5)
        ux, uy = dx / n, dy / n
        sx, sy, ex, ey = x0 + ux * 4, y0 + uy * 4, x1 - ux * 4, y1 - uy * 4
        p.line([(sx, sy), (ex, ey)], ACCENT, 2)
        h = 6
        p.poly([(ex, ey), (ex - ux * h - uy * h * 0.6, ey - uy * h + ux * h * 0.6),
                (ex - ux * h + uy * h * 0.6, ey - uy * h - ux * h * 0.6)], ACCENT)
    return span + 2 * (strip + gap)


def draw_vault(p, coach, x, y, inner):
    p.text((x, y - 4), "Vault", 34, "black")
    n = len(coach.vault)
    p.text((x + inner, y + 14), f"{n} saved", 14, "semi", MUTED, "rm")
    if not n:
        for j, line in enumerate(("Nothing saved yet.", "When I give you an algorithm, press", "Save (or the S key) to keep it here.")):
            p.text((x, y + 60 + j * 24), line, 16, "semi" if j == 0 else "regular", TEXT if j == 0 else MUTED)
        return
    yy = y + 52
    shown = 0
    for i in range(coach.vault_scroll, n):
        e = coach.vault[i]
        if yy > PH - 90:
            break
        pic = 3 * 17 + 2 * 3 + 2 * 9
        tx = x + pic + 16
        title_end = yy + 26
        groups = groups_of(e["alg"])
        # measure the card first so its background fits
        probe = Pen((1, 1), BG)
        h_chips = chips(probe, groups, 0, 0, inner - pic - 30, size=15,
                        extra=f"then {e['auf']}" if e.get("auf") else None)
        h = max(pic + 20, 30 + h_chips + (22 if e.get("adv") else 0) + 16)
        p.box((x - 12, yy - 10, x + inner + 12, yy - 10 + h), 16, CARD2)
        draw_simple(p, e, x, yy)
        p.text((tx, yy), e["id"], 17, "black")
        if e.get("name"):
            p.text((tx + p.width(e["id"], 17, "black") + 8, yy + 3), e["name"], 13, "semi", MUTED)
        end = chips(p, groups, tx, title_end, inner - pic - 30, size=15,
                    extra=f"then {e['auf']}" if e.get("auf") else None, bg=CARD2)
        if e.get("adv"):
            p.text((tx, end + 6), f"Advanced: {e['adv']['id']}", 12, "semi", ACCENT)
        bx = x + inner - 12
        p.text((bx + 6, yy + 4), "×", 20, "bold", FAINT, "mm")
        coach.buttons[("del", i)] = (bx - 6, yy - 8, bx + 18, yy + 16)
        yy += h + 10
        shown += 1
    rest = n - coach.vault_scroll - shown
    if rest > 0 or coach.vault_scroll:
        p.text((x, PH - 30), f"Scroll for more ({coach.vault_scroll + 1}–{coach.vault_scroll + shown} of {n})",
               13, "semi", FAINT)


def draw_panel(coach, k=1.0):
    p = Pen((PW, PH), BG, k)
    p.text((4, 0), "Cube Coach", 30, "black")
    adv = coach.settings.get("advanced")
    bx0, by0, bx1, by1 = ADV_BTN
    p.box(ADV_BTN, 18, ACCENT if adv else CARD2)
    p.text((bx0 + 18, (by0 + by1) / 2), "Advanced", 15, "bold", BG if adv else MUTED, "lm")
    p.dot(bx1 - 20, (by0 + by1) / 2, 8, BG if adv else FAINT)
    coach.buttons = {"adv": ADV_BTN, "vault": VAULT_BTN}
    vx0, vy0, vx1, vy1 = VAULT_BTN
    p.box(VAULT_BTN, 15, ACCENT if coach.vault_open else CARD2)
    label = "Back to scan" if coach.vault_open else f"Vault  {len(coach.vault)}"
    p.text(((vx0 + vx1) / 2, (vy0 + vy1) / 2), label, 14, "bold", BG if coach.vault_open else MUTED, "mm")
    p.box((0, 84, PW, PH), 24, CARD)
    x, y, inner = 28, 108, PW - 56
    if coach.vault_open:
        draw_vault(p, coach, x, y, inner)
        return p.done()
    r = coach.result
    stage = r and r["stage"]
    bottom = None
    if stage in ("OLL", "PLL"):
        case = r["case"]
        tag_w = p.width(stage, 13, "bold") + 22
        p.box((x, y, x + tag_w, y + 26), 13, ACCENT)
        p.text((x + tag_w / 2, y + 13), stage, 13, "bold", BG, "mm")
        if r.get("likely"):
            p.text((x + tag_w + 10, y + 13), "Likely: one more side confirms", 15, "bold", WARN, "lm")
        elif case["name"]:
            p.text((x + tag_w + 10, y + 13), case["name"], 15, "semi", MUTED, "lm")
        p.text((x, y + 32), case["id"], 38, "black")
        if not r.get("likely"):
            saved = coach.is_saved()
            sb = (x + inner - 96, y - 2, x + inner, y + 30)
            p.box(sb, 16, GOOD if saved else CARD2)
            p.text(((sb[0] + sb[2]) / 2, (sb[1] + sb[3]) / 2), "Saved" if saved else "Save", 14, "bold",
                   BG if saved else TEXT, "mm")
            coach.buttons["save"] = sb
        dy = y + 92
        size = draw_case(p, coach, r, x, dy)
        p.text((x + size + 24, dy + 2), "Hold it like this", 13, "semi", MUTED)
        hold(p, coach, r, x + size + 24, dy + 40)
        my = dy + size + 20
        p.text((x, my), "Do this", 13, "semi", MUTED)
        bottom = chips(p, groups_of(r["alg"]), x, my + 22, inner, extra=f"then {r['auf']}" if r.get("auf") else None)
        if adv:
            bottom = advanced_block(p, coach, r, x, bottom + 20, inner)
    elif stage == "AUF":
        p.text((x, y), "Almost!", 40, "black")
        p.text((x, y + 60), "Just turn the top layer:", 17, fill=MUTED)
        chips(p, [r["auf"]], x, y + 96, inner, size=44)
    elif stage == "solved":
        cx, cy = x + 44, y + 54
        p.dot(cx, cy, 44, GOOD)
        p.line([(cx - 20, cy + 2), (cx - 6, cy + 16), (cx + 22, cy - 14)], BG, 9)
        p.text((x, y + 120), "Solved!", 44, "black")
        p.text((x, y + 182), "Scramble it and go again.", 17, fill=MUTED)
    elif stage == "f2l":
        tag_w = p.width("F2L", 13, "bold") + 22
        p.box((x, y, x + tag_w, y + 26), 13, ACCENT)
        p.text((x + tag_w / 2, y + 13), "F2L", 13, "bold", BG, "mm")
        rows = [("Cross", 1, int(r["cross"])), ("Pairs", 4, r["pairs"])]
        for i, (label, total, done) in enumerate(rows):
            yy = y + 40 + i * 50
            p.text((x, yy), label, 16, "semi")
            p.text((x + inner, yy), f"{done}/{total}", 16, "semi", GOOD if done == total else MUTED, "ra")
            seg = (inner - (total - 1) * 8) / total
            for k in range(total):
                p.box((x + k * (seg + 8), yy + 28, x + k * (seg + 8) + seg, yy + 36), 4, GOOD if k < done else CARD2)
        yy = y + 150
        if r.get("case"):
            p.text((x, yy), "Next pair", 24, "black")
            p.text((x + inner, yy + 14), r["case"]["id"], 14, "semi", MUTED, "rm")
            hold(p, coach, r, x, yy + 56)
            p.text((x, yy + 126), "Do this", 13, "semi", MUTED)
            bottom = chips(p, groups_of(r["alg"]), x, yy + 148, inner)
        else:
            msg = ("Make the cross first." if not r["cross"] else
                   "No pair is ready: bring a corner and its edge into the top layer.")
            for j, line in enumerate(wrap(p, msg, 16, "semi", inner)):
                p.text((x, yy + j * 24), line, 16, "semi")
            bottom = yy + 50
        if adv:
            bottom = advanced_block(p, coach, r, x, bottom + 20, inner)
    else:
        p.text((x, y), "Show me the cube", 30, "black")
        steps = ["Hold it anywhere in the picture. No need to aim.",
                 "OLL: show the top. I may ask for one or two sides.",
                 "PLL: show two sides next to each other.",
                 "The white side is never needed for either."]
        yy = y + 64
        for i, st in enumerate(steps):
            p.dot(x + 13, yy + 13, 13, CARD2)
            p.text((x + 13, yy + 13), str(i + 1), 14, "bold", TEXT, "mm")
            lines = wrap(p, st, 16, "regular", inner - 40)
            for j, line in enumerate(lines):
                p.text((x + 40, yy + 2 + j * 22), line, 16)
            yy += 30 + 22 * len(lines)
    if coach.note:
        lines = wrap(p, coach.note, 15, "semi", inner)
        for j, line in enumerate(lines):
            p.text((x, PH - 40 - (len(lines) - 1 - j) * 22), line, 15, "semi", WARN)
    elif stage in ("OLL", "PLL", "AUF", "f2l") and (bottom is None or bottom < PH - 60):
        text = coach.guide()
        if text in ("Got it.", "Show me the cube: top face first."):
            text = "Done? Just show the cube again."
        for j, line in enumerate(wrap(p, text, 14, "semi", inner)[:2]):
            p.text((x, PH - 44 + j * 19), line, 14, "semi", MUTED)
    return p.done()


def pill(d, x, y, text, size=15, fill=BG, fg=TEXT, weight="semi"):
    f = font(size, weight)
    w = d.textlength(text, font=f) + 24
    d.rounded_rectangle([x, y, x + w, y + size + 18], (size + 18) // 2, fill=fill)
    d.text((x + 12, y + (size + 18) / 2), text, font=f, fill=fg, anchor="lm")
    return x + w


PATTERNS = {}  # OLL case -> which of the 9 top stickers are the top colour, for the little pictures
for _row, _m in zip(*cfop.OLL_T):
    if _m[2] == 0:
        PATTERNS.setdefault(_m[0]["id"], _row[:9] == 0)


def rgba(c, a):
    return (int(c[0]), int(c[1]), int(c[2]), int(max(0, min(1, a)) * 255))


# ---------------- algorithm sheet (all 3x3 cases, from cube.academy, checked in the simulator) ----------------
def load_sheet():
    try:
        with open(os.path.join(HERE, "sheet.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


SHEET = load_sheet()
try:  # set scrambles for each group of cases ("tab|section|group" -> list), made by puzzles.py
    with open(os.path.join(HERE, "puzzles.json"), encoding="utf-8") as f:
        PUZZLES = json.load(f)
except (OSError, ValueError):
    PUZZLES = {}
SHEET_TABS = list(dict.fromkeys(e["tab"] for e in SHEET))  # learning order: 2-look first, full OLL last
FACE_COL = {"U": SWATCH["yellow"], "F": SWATCH["green"], "R": SWATCH["orange"], "L": SWATCH["red"],
            "B": SWATCH["blue"], "D": SWATCH["white"]}  # yellow on top, green in front (white cross)
TOP_PIECES = [(8, 9, 20), (6, 18, 38), (0, 36, 47), (2, 45, 11), (5, 10), (7, 19), (3, 37), (1, 46)]
PIECE_OF = {i: pc for pc in list(cfop.CORNERS) + list(cfop.EDGES) for i in pc}
SHEET_HEAD = 150  # title, tabs and jump links stay on top while the cards scroll under them


def sheet_arrows(st):
    """Where each top piece has to go, read straight from the case's side colours."""
    out = []
    for pc in TOP_PIECES:
        have = {st[i] for i in pc[1:]}
        for home in TOP_PIECES:
            if len(home) == len(pc) and {cfop.SOLVED[i] for i in home[1:]} == have and home != pc:
                out.append((pc[0], home[0]))
    return out


def sheet_top(p, e, x, y, cell=22):
    """Top view with the side stickers around it: OLL = yellow or not; PLL = colours plus arrows."""
    st, oll = e["state"], "OLL" in e["tab"]
    gap, strip = 3, 8
    ox, oy = x + strip + gap, y + strip + gap
    span = 3 * cell + 2 * gap

    def col(i):
        return (SWATCH["yellow"] if st[i] == "U" else OFF) if oll else FACE_COL[st[i]]
    ctr = {}
    for i in range(9):
        r, c = divmod(i, 3)
        bx, by = ox + c * (cell + gap), oy + r * (cell + gap)
        ctr[i] = (bx + cell / 2, by + cell / 2)
        p.box((bx, by, bx + cell, by + cell), 5, col(i))
    for k in range(3):
        a0 = k * (cell + gap)
        p.box((ox + a0, oy + span + gap, ox + a0 + cell, oy + span + gap + strip), 3, col(18 + k))
        p.box((ox + span + gap, oy + a0, ox + span + gap + strip, oy + a0 + cell), 3, col(11 - k))
        p.box((ox + a0, y, ox + a0 + cell, y + strip), 3, col(47 - k))
        p.box((x, oy + a0, x + strip, oy + a0 + cell), 3, col(36 + k))
    if not oll:
        for a, b in sheet_arrows(st):
            (x0, y0), (x1, y1) = ctr[a], ctr[b]
            dx, dy = x1 - x0, y1 - y0
            n = max(1e-6, (dx * dx + dy * dy) ** 0.5)
            ux, uy = dx / n, dy / n
            ex, ey = x1 - ux * 5, y1 - uy * 5
            p.line([(x0 + ux * 5, y0 + uy * 5), (ex, ey)], BG, 3)
            h = 8
            p.poly([(ex + ux * 2, ey + uy * 2), (ex - ux * h - uy * h * 0.6, ey - uy * h + ux * h * 0.6),
                    (ex - ux * h + uy * h * 0.6, ey - uy * h - ux * h * 0.6)], BG)
    return span + 2 * (strip + gap)


def sheet_iso(p, e, x, y, s=20):
    """F2L: the cube from the front corner (front-right, or front-left for a left-hand pair), top layer greyed."""
    st, left = e["state"], "L" in e["alg"] and "R" not in e["alg"]
    c30, s30 = 0.866 * s, 0.5 * s

    def pt(X, Y, Z):
        if left:
            return x + (X + Z) * c30, y + 3 * s + ((Z - X) * s30 + 1.5 * s) - Y * s
        return x + (X - Z + 3) * c30, y + 3 * s + (X + Z) * s30 - Y * s

    def col(i):
        return OFF if any(st[j] == "U" for j in PIECE_OF.get(i, (i,))) else FACE_COL[st[i]]
    quads = []
    for r in range(3):
        for c in range(3):
            quads.append((r * 3 + c, [(c, 3, r), (c + 1, 3, r), (c + 1, 3, r + 1), (c, 3, r + 1)]))      # U
            quads.append((18 + r * 3 + c, [(c, 3 - r, 3), (c + 1, 3 - r, 3), (c + 1, 2 - r, 3), (c, 2 - r, 3)]))  # F
            if left:
                quads.append((36 + r * 3 + c, [(0, 3 - r, c), (0, 3 - r, c + 1), (0, 2 - r, c + 1), (0, 2 - r, c)]))
            else:
                quads.append((9 + r * 3 + c, [(3, 3 - r, 3 - c), (3, 3 - r, 2 - c), (3, 2 - r, 2 - c), (3, 2 - r, 3 - c)]))
    for i, q in quads:
        pts = [pt(*v) for v in q]
        cx, cy = sum(a for a, _ in pts) / 4, sum(b for _, b in pts) / 4
        p.poly([(cx + (a - cx) * 0.86, cy + (b - cy) * 0.86) for a, b in pts], col(i))
    return round(6 * c30), round(6 * s)


def sheet_layout(tab, width):
    """Cards for one tab: [(section, y)], [(entry, x, y, w, h)], total height. Layout units, top = 0."""
    cols = (4 if tab != "F2L" else 5) if width > 1200 else (2 if width > 760 else 1)  # one wide column upright
    gap = 16
    w = (width - (cols - 1) * gap) / cols
    probe = Pen((1, 1), BG)
    heads, cards, subs, y = [], [], [], 0
    sections = []
    for e in SHEET:
        if e["tab"] == tab and e["section"] not in sections:
            sections.append(e["section"])
    for sec in sections:
        heads.append((sec, y))
        y += 54
        tier = [e for e in SHEET if e["tab"] == tab and e["section"] == sec]
        groups = list(dict.fromkeys(e.get("group", sec) for e in tier))  # in order of their most useful case
        for g in groups:
            items = [e for e in tier if e.get("group", sec) == g]
            if g != sec:  # a smaller heading for each kind of case inside the tier (Edges Only, G Perms, ...)
                subs.append((g, y, sec))
                y += 36
            y = _card_rows(items, tab, cols, w, gap, probe, cards, y)
        y += 18
    return heads, cards, y, subs


CH_SIZE, CH_H, CH_GAP, CH_LABEL = 16, 30, 6, 15  # an algorithm's chunks: text size, pill height, gap, name under it
CARD_TAP = "Watch"  # what a tap on a case opens (the phone opens its flashcards instead: web_main.py)


def chunk_rows(probe, ch, maxw):
    """An algorithm's chunks as pills in rows that fit maxw: [[(chunk, x, width)]], and the rows' height."""
    rows, cur, x = [], [], 0
    for c in ch:
        cw = probe.width(" ".join(c["moves"]), CH_SIZE, "semi") + 18
        if c["name"]:
            cw = max(cw, probe.width(c["name"], 11, "bold") + 10)
        if cur and x + cw > maxw:
            rows.append(cur)
            cur, x = [], 0
        cur.append((c, x, cw))
        x += cw + CH_GAP
    if cur:
        rows.append(cur)
    return rows, sum(CH_H + (CH_LABEL if any(c["name"] for c, *_ in r) else 0) + 8 for r in rows)


def _card_rows(items, tab, cols, w, gap, probe, cards, y):
    if True:
        for r0 in range(0, len(items), cols):
            row, hmax = items[r0:r0 + cols], 0
            for j, e in enumerate(row):
                pic = 132 if tab == "F2L" else 98
                tw = w - pic - 48
                rows, ch_h = chunk_rows(probe, ck.chunks(e["alg"]), tw)  # the algorithm in chunks, to remember it by
                hk = ck.hook(e["alg"])
                hk_lines = wrap(probe, hk, 14, "bold", tw) if hk else []
                extra = [f"then {e['auf']}"] if e.get("auf") else []
                h = max(pic + 28, 48 + ch_h + 22 * len(extra) + 20 * len(hk_lines) + (36 if e.get("video") else 12))
                cards.append([e, j * (w + gap), y, w, h, (rows, hk_lines, extra)])
                hmax = max(hmax, h)
            for c in cards[-len(row):]:
                c[4] = hmax
            y += hmax + gap
    return y


CHECK = 24  # size of the "mastered" box in a card's top-right corner


def check_box(on, k):
    """The "mastered" tick box, drawn on its own so it stays bright on a dimmed card."""
    p = Pen((CHECK, CHECK), CARD, k)
    if on:
        p.box((0, 0, CHECK, CHECK), 7, GOOD)
        p.line([(6, 12.5), (10.5, 17), (18, 8)], BG, 3)
    else:
        p.box((0, 0, CHECK, CHECK), 7, CARD2, outline=FAINT, width=2)
    return p.done()


def check_rect(x, y, w):
    return (x + w - 16 - CHECK, y + 14, x + w - 16, y + 14 + CHECK)


@functools.lru_cache(8)
def sheet_page(tab, k, mastered=frozenset()):
    """The whole scrolling part of a tab, drawn once (per window size) so scrolling is just a crop."""
    width = W - 48
    heads, cards, total, subs = sheet_layout(tab, width)
    p = Pen((width, max(1, total)), BG, k)
    pills = []  # (puzzle key, x0, y0, x1, y1): the "Puzzles" button beside each group's heading

    def pill(key, x, y):
        if key in PUZZLES:
            w = p.width("Puzzles", 13, "bold") + 40
            p.box((x, y, x + w, y + 26), 13, CARD2)
            p.box((x + 12, y + 8, x + 22, y + 18), 3, ACCENT)
            p.text((x + 28, y + 13), "Puzzles", 13, "bold", ACCENT, "lm")
            pills.append((key, x, y, x + w, y + 26))
    for sec, y in heads:
        p.text((4, y + 12), sec.replace("  ·  ", "   "), 24, "black")
        if not any(s_ == sec for *_, s_ in subs):  # no smaller groups: the whole tier is one group
            pill(f"{tab}|{sec}|{sec}", 4 + p.width(sec.replace("  ·  ", "   "), 24, "black") + 16, y + 14)
    for g, y, sec in subs:
        p.text((6, y + 6), g, 17, "bold", ACCENT)
        n = sum(1 for e, *_ in cards if e.get("group") == g and e["section"] == sec)
        cnt = f"{n} case{'s' if n != 1 else ''}"
        p.text((10 + p.width(g, 17, "bold"), y + 9), cnt, 13, "semi", FAINT)
        pill(f"{tab}|{sec}|{g}", 10 + p.width(g, 17, "bold") + p.width(cnt, 13, "semi") + 14, y + 2)
    for e, x, y, w, h, lines in cards:
        p.box((x, y, x + w, y + h), 18, CARD)
        if e.get("video"):
            pw_ = p.width(CARD_TAP, 13, "bold") + 40
            bx0, cy_ = x + w - 14 - pw_, y + h - 25
            p.box((bx0, y + h - 38, x + w - 14, y + h - 12), 13, CARD2)
            p.poly([(bx0 + 12, cy_ - 5), (bx0 + 12, cy_ + 5), (bx0 + 20, cy_)], ACCENT)
            p.text((bx0 + 26, cy_), CARD_TAP, 13, "bold", ACCENT, "lm")
        if tab == "F2L":
            pw, _ = sheet_iso(p, e, x + 16, y + 14)
        else:
            pw = sheet_top(p, e, x + 16, y + 14)
        tx = x + 16 + pw + 18
        p.text((tx, y + 16), e["name"], 19, "black")
        if e.get("odds"):
            p.text((x + w - 26 - CHECK, y + 18), f"1 in {e['odds']}", 13, "bold", MUTED, "ra")
        rows, hk_lines, extra = lines
        yy = y + 46
        for row in rows:  # each chunk a pill; the well-known ones outlined, with their name under them
            for c, cx, cw in row:
                bx = tx + cx
                if c["name"]:
                    p.box((bx, yy, bx + cw, yy + CH_H), 10, CARD, outline=TEXT, width=1.5)
                    p.text((bx + cw / 2, yy + CH_H + 8), c["name"], 11, "bold", ACCENT, "mm")
                else:
                    p.box((bx, yy, bx + cw, yy + CH_H), 10, CARD2)
                p.text((bx + cw / 2, yy + CH_H / 2), " ".join(c["moves"]), CH_SIZE, "semi", TEXT, "mm")
            yy += CH_H + (CH_LABEL if any(c["name"] for c, *_ in row) else 0) + 8
        for line in extra:
            p.text((tx, yy), line, 15, "semi", MUTED, "la")
            yy += 22
        for line in hk_lines:  # the memory hook: the algorithm's shape in a few words
            p.text((tx, yy + 2), line, 14, "bold", MUTED, "la")
            yy += 20
    im = p.done()
    boxes = {on: check_box(on, k) for on in (False, True)}
    for e, x, y, w, h, lines in cards:
        on = e["name"] in mastered
        if on:  # mastered: fade the whole card so the ones still to learn stand out
            b = tuple(round(v * k) for v in (x, y, x + w, y + h))
            part = im.crop(b)
            im.paste(Image.blend(part, Image.new("RGB", part.size, BG), 0.62), b[:2])
        cx0, cy0, _, _ = check_rect(x, y, w)
        im.paste(boxes[on], (round(cx0 * k), round(cy0 * k)))
    return im, [(sec, y) for sec, y in heads], total, [(c[0], c[1], c[2], c[3], c[4]) for c in cards], pills


@functools.lru_cache(32)
def _sheet_head(tab, k, w_):
    """The sheet's top: title, the tabs and the Camera button. Drawn once per tab and size, so scrolling is cheap."""
    head = Pen((W, SHEET_HEAD), BG, k)
    buttons = {}
    head.text((24, 14), "Algorithms", 34, "black")
    x = 24
    for t in SHEET_TABS:
        w = head.width(t, 16, "bold") + 34
        on = t == tab
        head.box((x, 64, x + w, 100), 18, ACCENT if on else CARD)
        head.text((x + w / 2, 82), t, 16, "bold", WHITE if on else TEXT, "mm")
        buttons[("tab", t)] = (x, 64, x + w, 100)
        x += w + 8
    cw = head.width("Camera", 16, "bold") + 64
    head.box((W - 24 - cw, 12, W - 24, 56), 22, ACCENT)
    draw_icon(head, "Coach", W - 24 - cw + 26, 34, 22, WHITE, 2)
    head.text((W - 24 - cw + 42, 34), "Camera", 16, "bold", WHITE, "lm")
    buttons["sheet"] = (W - 24 - cw, 12, W - 24, 56)
    return head.done(), buttons


def draw_sheet(coach, k, foot=0):
    """The algorithm sheet: fills the window above the tab bar (foot units high); returns the picture and its
    clickable areas. It is the Coach tab's first screen; its corner button opens the camera."""
    tab = coach.sheet["tab"]
    mastered = frozenset(n.split("|", 1)[1] for n in coach.settings.get("mastered", []) if n.startswith(tab + "|"))
    page, heads, total, cards, pills = sheet_page(tab, k, mastered)
    view_h = H - SHEET_HEAD - 16 - foot
    vb = H - foot  # the bottom of the visible part
    coach.sheet["max"] = max(0, total - view_h)
    coach.sheet["scroll"] = max(0, min(coach.sheet["scroll"], coach.sheet["max"]))
    im = Image.new("RGB", (round(W * k), round(H * k)), BG)
    top = round(coach.sheet["scroll"] * k)
    im.paste(page.crop((0, top, page.width, min(page.height, top + round(view_h * k)))),
             (round(24 * k), round(SHEET_HEAD * k)))
    head_img, head_b = _sheet_head(tab, k, W)
    buttons = dict(head_b)
    if coach.sheet["max"]:
        frac = coach.sheet["scroll"] / coach.sheet["max"]
        th = max(40, view_h * view_h / total)
        ty = SHEET_HEAD + (view_h - th) * frac
    im.paste(head_img, (0, 0))
    if coach.sheet["max"]:
        d = SDraw(im, k, (W, H))
        d.rounded_rectangle([W - 14, ty, W - 8, ty + th], 3, fill=CARD2)
    for e, x, y, w, h in cards:
        y0 = y - coach.sheet["scroll"] + SHEET_HEAD
        cx0, cy0, cx1, cy1 = check_rect(24 + x, y0, w)
        if cy0 >= SHEET_HEAD and cy1 <= vb:  # the tick box comes first so a click on it doesn't open the video
            buttons[("master", SHEET.index(e))] = (cx0 - 6, cy0 - 6, cx1 + 6, cy1 + 6)
    for e, x, y, w, h in cards:
        y0 = y - coach.sheet["scroll"] + SHEET_HEAD
        if e.get("video") and y0 + h > SHEET_HEAD and y0 < vb:
            buttons[("clip", SHEET.index(e))] = (24 + x, max(SHEET_HEAD, y0), 24 + x + w, min(vb, y0 + h))
    for key, x0, y0, x1, y1 in pills:
        y0, y1 = y0 - coach.sheet["scroll"] + SHEET_HEAD, y1 - coach.sheet["scroll"] + SHEET_HEAD
        if y0 >= SHEET_HEAD and y1 <= vb:
            buttons[("puzzles", key)] = (24 + x0, y0, 24 + x1, y1)
    if coach.sheet.get("puzzles"):
        return draw_puzzles(im, coach.sheet["puzzles"], k)
    clip = coach.sheet.get("clip")
    if clip is not None:
        e = SHEET[clip]
        im = Image.blend(im, Image.new("RGB", im.size, BG), 0.82)
        mw = min(1240, W - 40)  # upright the window is narrow: the video fills the card's width
        vw = min(1240 * 9 / 16 * 0.86 * 16 / 9, mw - 40)
        vh = vw * 9 / 16
        mx, my = (W - mw) / 2, 40
        probe = Pen((1, 1), CARD)
        alg_lines = wrap(probe, e["alg"] + (f"   then {e['auf']}" if e.get("auf") else ""), 20, "bold", mw - 56)
        vtop = 116 + 28 * (len(alg_lines) - 1)
        mh = vtop + vh + 24
        m = Pen((mw, mh), CARD, k)
        m.text((28, 24), e["name"], 28, "black")
        if W > 1000:
            m.text((30 + m.width(e["name"], 28, "black") + 14, 36), f"{e['tab']}   finger tricks from cube.academy",
                   14, "semi", MUTED)
        for i, line in enumerate(alg_lines):
            m.text((28, 70 + i * 28), line, 20, "bold", TEXT)
        bw = m.width("Back  Esc", 15, "bold") + 32
        m.box((mw - 24 - bw, 22, mw - 24, 58), 18, CARD2)
        m.text((mw - 24 - bw / 2, 40), "Back  Esc", 15, "bold", TEXT, "mm")
        m.box(((mw - vw) / 2, vtop, (mw + vw) / 2, vtop + vh), 14, BG)
        if coach.sheet.get("clip_error"):
            m.text((mw / 2, vtop + vh / 2), coach.sheet["clip_error"], 16, "semi", WARN, "mm")
        mask = Image.new("L", (round(mw * k), round(mh * k)), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, mask.width - 1, mask.height - 1], round(24 * k), fill=255)
        im.paste(m.done(), (round(mx * k), round(my * k)), mask)
        buttons = {"clipclose": (mx + mw - 24 - bw, my + 22, mx + mw - 24, my + 58)}
        coach.sheet["video_box"] = (mx + (mw - vw) / 2, my + vtop, mx + (mw + vw) / 2, my + vtop + vh)
    return im, buttons


def draw_puzzles(im, key, k):
    """Set scrambles for one group, over the dimmed sheet: two columns, each with its answer underneath."""
    tab, _, group = key.split("|")
    items = PUZZLES[key]
    mw, gap = W - 80, 20
    cw = (mw - 56 - gap) / 2
    probe = Pen((1, 1), CARD)
    for size in (19, 18, 17, 16, 15):  # the biggest scramble text that still fits the window
        lead = size + 9
        rows = []
        for j, z in enumerate(items):
            lines = wrap(probe, z["scramble"], size, "bold", cw - 64)
            rows.append((j, z, lines, 30 + lead * len(lines) + 14))
        lines_ = [rows[i:i + 2] for i in range(0, len(rows), 2)]  # one line per case: its two puzzles side by side
        mh = 132 + sum(max(r[3] for r in ln) + 10 for ln in lines_) + 20
        if mh <= H - 32:
            break
    m = Pen((mw, mh), CARD, k)
    m.text((28, 24), f"{group}: puzzles", 28, "black")
    m.text((30, 72), "Start from a solved cube, yellow on top and green in front. Do the scramble, "
           "then solve the case you land in.", 15, "semi", MUTED)
    m.text((30, 96), ("Each line is one case: on the left one F2L pair is out, on the right two. Solve the pairs with "
                      "the cases named, then the last layer. " if any(z.get("first") for z in items) else "")
           + "Same scrambles every time.",
           13, "semi", FAINT)
    bw = m.width("Back  Esc", 15, "bold") + 32
    m.box((mw - 24 - bw, 22, mw - 24, 58), 18, CARD2)
    m.text((mw - 24 - bw / 2, 40), "Back  Esc", 15, "bold", TEXT, "mm")
    y = 132
    for ln in lines_:
        h = max(r[3] for r in ln)
        for c, (j, z, lines, _) in enumerate(ln):
            x = 28 + c * (cw + gap)
            m.box((x, y, x + cw, y + h), 14, CARD2)
            m.box((x + 14, y + 14, x + 42, y + 42), 9, BG)
            m.text((x + 28, y + 28), str(j + 1), 14, "black", ACCENT, "mm")
            for i, line in enumerate(lines):
                m.text((x + 54, y + 16 + lead * i), line, size, "bold", TEXT)
            pairs = ",  then ".join(f"{n} {slot}: {a}" for n, a, slot in z.get("first", []))
            note = z["case"] + (f"     first {pairs}" if pairs else "")
            m.text((x + 54, y + 20 + lead * len(lines)), note, 13, "semi", FAINT)
        y += h + 10
    im = Image.blend(im, Image.new("RGB", im.size, BG), 0.82)
    mx, my = (W - mw) / 2, max(24, (H - mh) / 2)
    mask = Image.new("L", (round(mw * k), round(mh * k)), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, mask.width - 1, mask.height - 1], round(24 * k), fill=255)
    im.paste(m.done(), (round(mx * k), round(my * k)), mask)
    return im, {"puzzleclose": (mx + mw - 24 - bw, my + 22, mx + mw - 24, my + 58)}


# ---------------- the timer, times, stats and sessions tabs ----------------

APP_TABS = ("Timer", "Times", "Stats", "Sessions", "Coach")
RED = (220, 38, 38)
BAR = (550, 814, 1250, 898)  # the tab bar at the bottom of every tab but the coach
NET_COL = {"U": SWATCH["white"], "R": SWATCH["red"], "F": SWATCH["green"], "D": SWATCH["yellow"],
           "L": SWATCH["orange"], "B": SWATCH["blue"]}
SORTS = ("Newest", "Oldest", "Fastest", "Slowest")
FILTERS = ("All", "+2", "DNF", "Notes")
SHOWS = ("0.01", "Seconds", "Hidden")
LIVE = ("holding", "ready", "inspect", "inspect_hold", "running")
HOLD_SHOW = 150  # ms a finger must rest before the timer screen shows it's holding



SLOP = 28  # on the phone a tap this close to a button (layout units, about 12 px) still counts as that button
BAR_PHONE = (500, 816, 1300, 900)  # bigger there: a fingertip is about 100 layout units


def hit_test(buttons, x, y, slop=0):
    """Which button (x, y) is on; with slop, the nearest one within that distance (insertion order breaks ties)."""
    best, bd = None, None
    for name, (x0, y0, x1, y1) in list(buttons.items()):
        if x0 <= x <= x1 and y0 <= y <= y1:
            return name
        if slop:
            dist = math.hypot(max(x0 - x, 0, x - x1), max(y0 - y, 0, y - y1))
            if dist <= slop and (bd is None or dist < bd):
                best, bd = name, dist
    return best


PRESS_SHADE = (24, 24, 48)  # pressed buttons darken a little, like iOS controls


def shade_pressed(im, buttons, k, which):
    """Darken the buttons being pressed (or just used) so a tap is seen. which: [(button name, alpha)]."""
    which = [(n, a) for n, a in which if n is not None and n in buttons]
    if not which:
        return im
    im = im.copy()
    d = ImageDraw.Draw(im, "RGBA")
    for n, a in which:
        x0, y0, x1, y1 = buttons[n]
        r = min(28, (y1 - y0) / 2, (x1 - x0) / 2)
        d.rounded_rectangle([x0 * k, y0 * k, x1 * k, y1 * k], max(0, round(r * k)), fill=PRESS_SHADE + (a,))
    return im


@functools.lru_cache(4096)
def card_face(label, date, penalty, on, noted, cw, ch, tsize, dsize, S):
    """One Times card (no shadow), drawn once and reused: scrolling and new solves only draw what's new.
    S: the pixels per layout unit of the strip it goes on (it is drawn straight at that size)."""
    g = Pen((cw, ch), CARD, S / SUPER)
    g.box((0, 0, cw, ch), 16, CARD, outline=ACCENT if on else None, width=3 if on else 1, shadow=False)
    col = WARN if penalty == "+2" else RED if penalty == "DNF" else TEXT
    g.text((cw / 2, ch * .4), label, tsize, "black", col, "mm")
    g.text((cw / 2, ch * .74), date, dsize, "semi", FAINT, "mm")
    if noted:
        g.dot(cw - 14, 14, 4, ACCENT)
    face = g.im  # already at the strip's own (drawing) size: no shrinking needed
    return face, rounded_mask(face.size, round(min(16 * 1.2, cw / 2, ch / 2) * S))


def steady_text(width, put, cx, s):
    """Lay out s with every digit in the same width cell, so a running time doesn't wiggle as it counts."""
    dw = max(width(c) for c in "0123456789")
    ws = [dw if c.isdigit() else width(c) for c in s]
    x = cx - sum(ws) / 2
    for c, w in zip(s, ws):
        put(x + w / 2, c)
        x += w


TAB_TINT = (255, 255, 255)  # the lit tab: a white pill on the ink bar
TAB_OFF = (161, 161, 170)  # the other tabs' icons and names


def use_portrait(h=1740, bottom=0):
    """The phone held upright: everything is laid out on a tall canvas 900 wide and h high, h matching the phone's own
    shape so the screen is filled top to bottom. bottom: layout units kept free under the tab bar for the home bar.
    Call before drawing anything."""
    global W, H, CAM_BOX, PX, PY, PW, PH, ADV_BTN, VAULT_BTN, BAR, PORTRAIT, PANEL_ZOOM, SHEET_ZOOM, LIVE_Y, CB
    PORTRAIT, PANEL_ZOOM, SHEET_ZOOM = True, 1.5, 1.6
    W, H = 900, max(1500, round(h))
    end = H - max(0, bottom)               # the lowest point anything is drawn: just above the home bar
    BAR = (40, end - 100, 860, end - 6)
    CB = BAR[1] - 18                       # the content's bottom edge, over the tab bar
    LIVE_Y = round((250 + CB - 200) / 2) - 70  # the big number, in the middle of the open area
    CAM_BOX = (20, 132, 880, 792)          # the camera, 860 x 660
    PX, PY = 20, 884                       # the coach's answer panel, under the camera and its buttons
    PW, PH = round(860 / PANEL_ZOOM), round((CB + 2 - PY) / PANEL_ZOOM)  # in the panel's own (zoomed) units
    ADV_BTN, VAULT_BTN = (PW - 130, 4, PW, 44), (PW - 130, 50, PW, 80)


def zoomed(z, k, fn):
    """Draw a full-window screen (the Algorithms sheet) z times bigger: on a canvas z times smaller, at k * z."""
    global W, H
    ow, oh = W, H
    W, H = round(ow / z), round(oh / z)
    try:
        im, buttons = fn(k * z)
    finally:
        W, H = ow, oh
    return im, {n: tuple(v * z for v in box) for n, box in buttons.items()}


def draw_icon(p, name, cx, cy, s, col, w):
    """The tab bar's line icons: one stroke weight, drawn, never text glyphs."""
    if name == "Timer":
        p.dot(cx, cy + s * .08, s * .38, None, col, w)
        p.line([(cx, cy + s * .08), (cx, cy - s * .14)], col, w)
        p.line([(cx, cy + s * .08), (cx + s * .15, cy + s * .2)], col, w)
        p.line([(cx - s * .14, cy - s * .46), (cx + s * .14, cy - s * .46)], col, w)
    elif name == "Times":
        for dy, right in ((-.3, .42), (0, .42), (.3, .12)):
            p.line([(cx - s * .42, cy + dy * s), (cx + right * s, cy + dy * s)], col, w)
    elif name == "Stats":
        for dx, top in ((-.32, .04), (0, -.4), (.32, -.14)):
            p.line([(cx + dx * s, cy + .4 * s), (cx + dx * s, cy + top * s)], col, w)
    elif name == "Sessions":
        p.box((cx - .44 * s, cy - .36 * s, cx + .44 * s, cy + .38 * s), .1 * s, None, col, w)
        p.line([(cx - .44 * s, cy - .1 * s), (cx + .44 * s, cy - .1 * s)], col, w)
    else:  # Coach: a camera
        p.box((cx - .46 * s, cy - .22 * s, cx + .46 * s, cy + .4 * s), .1 * s, None, col, w)
        p.dot(cx, cy + .09 * s, .17 * s, None, col, w)
        p.line([(cx - .17 * s, cy - .22 * s), (cx - .08 * s, cy - .38 * s), (cx + .08 * s, cy - .38 * s),
                (cx + .17 * s, cy - .22 * s)], col, w)


def draw_tabbar(p, active, box, size=13):
    """A floating glass capsule: icon over label for each tab, the current one tinted."""
    x0, y0, x1, y1 = box
    hh = y1 - y0
    p.shadow(box, hh / 2, lift=6, blur=14, strength=40)
    p.box(box, hh / 2, TEXT)  # an ink capsule
    tw, out = (x1 - x0 - 12) / len(APP_TABS), {}
    for i, t in enumerate(APP_TABS):
        bx, on = x0 + 6 + tw * i, t == active
        col = TEXT if on else TAB_OFF
        if on:
            p.box((bx + 3, y0 + 6, bx + tw - 3, y1 - 6), (hh - 12) / 2, TAB_TINT)
        sz = hh * .3
        draw_icon(p, t, bx + tw / 2, y0 + hh * .38, sz, col, max(1.6, sz * .085))
        p.text((bx + tw / 2, y0 + hh * .76), t, size, "bold", col, "mm")
        out[("apptab", t)] = (bx, y0, bx + tw, y1)
    return out


def draw_net(p, scr, x, y, c=17):
    """The scrambled cube laid flat, white on top and green in front, as you hold it to scramble."""
    cube = cfop.apply(cfop.SOLVED, scr)
    pos = {"U": (1, 0), "L": (0, 1), "F": (1, 1), "R": (2, 1), "B": (3, 1), "D": (1, 2)}
    for fi, f in enumerate(cfop.FACES):
        gx, gy = pos[f]
        for i in range(9):
            sx, sy = x + gx * (3 * c + 6) + i % 3 * c, y + gy * (3 * c + 6) + i // 3 * c
            col = NET_COL[cube[fi * 9 + i]]
            p.box((sx + 1, sy + 1, sx + c - 1, sy + c - 1), max(2, c / 6), col,
                  outline=(196, 198, 206) if col == NET_COL["U"] else None)  # white stickers need an edge on white


def segmented(p, x, y, items, current, h=40, size=15, w=None, key=None):
    """A row of choices with the current one lit, like the coach's step picker. Returns its buttons and right edge."""
    ws = [w or p.width(str(s), size, "bold") + 32 for s in items]
    p.box((x, y, x + sum(ws), y + h), h / 2, CARD)
    out = {}
    for s, sw in zip(items, ws):
        if s == current:
            p.box((x + 3, y + 3, x + sw - 3, y + h - 3), (h - 6) / 2, ACCENT)
        p.text((x + sw / 2, y + h / 2), str(s), size, "bold", BG if s == current else TEXT, "mm")
        out[(key, s)] = (x, y, x + sw, y + h)
        x += sw
    return out, x


def button(p, buttons, name, x, y, label, size=15, fill=CARD2, fg=TEXT, h=40, w=None):
    if fill == RED and fg == TEXT:
        fg = WHITE
    w = w or p.width(label, size, "bold") + 36
    p.box((x, y, x + w, y + h), h / 2, fill)
    p.text((x + w / 2, y + h / 2), label, size, "bold", fg, "mm")
    buttons[name] = (x, y, x + w, y + h)
    return x + w


def when(ts, full=False):
    t = time.localtime(ts)
    hour = time.strftime("%I:%M %p", t).lstrip("0").lower()
    if full:
        return time.strftime("%A, %b %d %Y", t).replace(" 0", " ") + "  ·  " + hour
    return time.strftime("%b %d", t).replace(" 0", " ") + "  ·  " + hour


def modal_paste(im, m, mw, mh, k):
    """Dim what's behind and put a card on top, centred; returns its top-left corner in layout units."""
    im = Image.blend(im, Image.new("RGB", im.size, BG), 0.82)
    mx, my = (W - mw) / 2, (H - mh) / 2
    im.paste(m.done(), (round(mx * k), round(my * k)), rounded_mask((round(mw * k), round(mh * k)), round(24 * k)))
    return im, mx, my


class Practice:
    """The timer side of the app: what each tab shows, what its buttons do, and the times behind it.
    No window code: the PC window and the phone page both drive it."""

    def __init__(self, settings):
        self.settings = settings
        self.store = tc.Store(os.path.join(HERE, "times.json"))
        self.timer = tc.Timer()
        self.tab = "Timer"
        self.phone = False
        self.scr = tc.scramble()
        self.buttons, self.effects = {}, []
        self.note, self.note_t = "", 0.0
        self.last_id = None
        self.ui = {"sort": "Newest", "filter": "All", "search": "", "select": None, "scroll": 0, "max": 0,
                   "detail": None, "modal": None, "confirm": None, "target": None, "sscroll": 0, "bar": None}
        self.sync_msg = "Not set up yet." if not settings.get("sync_key") else "Waiting to sync..."
        self.key, self.base, self.rev = None, None, 0
        self._ckey = self._skey = self._grid_args = self._strip = None  # caches for draw()
        self.flash = None  # (button, until): the button just used, shaded briefly
        self.pressed = None  # the button under a finger right now (phone), shaded darker until it lifts
        self._stats = (None, None)
        self.apply_settings()

    # ---- small helpers
    def apply_settings(self):
        self.timer.hold = int(self.settings.get("hold", 300))
        self.timer.inspection = bool(self.settings.get("inspection", False))

    def save(self):
        save_settings(self.settings)
        self.apply_settings()
        self.rev += 1

    def say(self, text):
        self.note, self.note_t = text, time.time()
        self.rev += 1

    def live(self, t):
        return self.timer.phase(t) in LIVE

    def showing_live(self, t):
        """Whether the screen should switch to the bare number. A fresh hold waits a moment first (0.15 s), so a tap
        or the start of a swipe doesn't flash the screen red."""
        tm = self.timer
        if tm.state in ("holding", "inspect_hold") and t - tm.t0 < HOLD_SHOW and tm.phase(t) != "ready":
            return tm.state == "inspect_hold"  # inspection is already showing its countdown
        return self.live(t)

    def solves(self):
        return self.store.solves()

    def stats(self):
        rev = (self.store.rev, self.store.data["current"])
        if self._stats[0] != rev:
            s = self.solves()
            out = {"count": len(s), "mean": tc.mean(s), "median": tc.median(s), "sd": tc.stdev(s),
                   "best": tc.best_single(s), "worst": tc.worst_single(s)}
            for n in tc.AVERAGES:
                out[n] = (tc.average(s, n), tc.best_avg(s, n))
            self._stats = (rev, out)
        return self._stats[1]

    def get(self, sid):
        v = self.store.data["solves"].get(sid)
        return None if v is None or v.get("deleted") else dict(v, id=sid)

    def ask(self, kind, title, value=""):
        self.effects.append(("ask", kind, title, value))

    # ---- input
    def finish(self, res):
        self.last_id = self.store.add(res["ms"], self.scr, res["penalty"])
        self.scr = tc.scramble()
        self.effects.append(("sync_soon",))
        self.rev += 1

    def press(self, t):
        """Space down, or a finger down on the timer."""
        if self.ui["bar"] and self.timer.state == "idle":
            self.ui["bar"] = None
        res = self.timer.press(t)
        if res:
            self.finish(res)
        self.rev += 1

    def release(self, t):
        self.timer.release(t)
        self.rev += 1

    def key_down(self, key, t, ctrl=False, shift=False):
        if self.timer.state == "running":
            self.press(t)  # any key stops the timer
            return
        if self.timer.state == "stopped":
            return
        if key == "escape":
            self.back()
            return
        if self.ui["detail"] or self.ui["modal"]:
            return
        if key in "12345" and len(key) == 1 and not ctrl and not (key == "2" and self.tab == "Timer"):
            self.act(("apptab", APP_TABS[int(key) - 1]))
            return
        if self.tab != "Timer":
            return
        if key in ("return", "kp_enter") and self.ui["bar"] == "delete":
            self.act(("bar", "delete"))
        elif key == "space":
            self.press(t)
        elif key == "n":
            self.act("newscr")
        elif key in ("delete", "backspace") or (key == "z" and ctrl):
            self.act("askdel")
        elif key in ("p", "down"):
            self.act("askpen")
        elif key == "up":
            self.act("showlast")
        elif key == "2":
            self.act("+2")
        elif key == "d" and shift:
            self.act("dnf")

    def key_up(self, key, t):
        if self.timer.state == "stopped" or key == "space":
            self.release(t)

    def back(self):
        """Esc or the phone's back gesture: close the top thing. False if nothing was open."""
        if self.ui["bar"]:
            self.ui["bar"] = None
        elif self.ui["detail"]:
            self.ui["detail"] = None
        elif self.ui["modal"]:
            self.ui["modal"] = None
        elif self.ui["select"] is not None:
            self.ui["select"] = None
        elif self.timer.state in ("inspect", "holding"):
            self.timer.cancel()
        else:
            return False
        self.rev += 1
        return True

    def scroll(self, dy):
        if self.ui["detail"] or self.ui["modal"]:
            return
        if self.tab == "Times":
            self.ui["scroll"] = max(0, min(self.ui["max"], self.ui["scroll"] + dy))
            return  # only the grid moves: draw() redoes just that part
        elif self.tab == "Sessions":
            self.ui["sscroll"] = max(0, min(self.ui.get("smax", 0), self.ui["sscroll"] + dy))
        else:
            return
        self.rev += 1

    def hit(self, x, y):
        return hit_test(self.buttons, x, y, SLOP if self.phone else 0)

    def grid(self):
        """The scrolling part of the Times tab."""
        return (40, 300, W - 40, CB) if PORTRAIT else (40, 176, W - 40, CB)

    def tap_h(self):
        """Button height: taller on the phone, where the whole layout is shrunk to fit the screen."""
        return 56 if self.phone else 40

    def click(self, x, y):
        name = self.hit(x, y)
        if name is not None:
            self.act(name)
        elif self.ui["modal"] or self.ui["detail"]:  # a tap outside the card closes it
            self.back()

    def swipe(self, direction):
        """Phone gestures on the timer: left asks to delete the last solve, down offers +2 / DNF, right gives a new
        scramble, up opens the last solve's card."""
        if self.tab != "Timer" or self.ui["modal"]:
            return
        self.act({"left": "askdel", "right": "newscr", "down": "askpen", "up": "showlast"}.get(direction))

    def tap_scramble(self, t):
        """A quick tap on the scramble (phone): two within 0.4 s make a new one."""
        if t - getattr(self, "_scr_tap", -1e9) < 400:
            self._scr_tap = -1e9
            self.act("newscr")
        else:
            self._scr_tap = t

    def act(self, name):
        u, st = self.ui, self.store
        self.rev += 1
        self.flash = (name, time.time() + 0.15)
        if name is None:
            return
        if isinstance(name, tuple) and name[0] == "apptab":
            self.tab = name[1]
            u.update(detail=None, modal=None, select=None, confirm=None, bar=None)
            if name[1] == "Coach":
                self.effects.append(("coach",))
            return
        last = self.get(self.last_id) if self.last_id else None
        if name == "newscr":
            self.scr = tc.scramble()
        elif name == "scramble":
            pass  # one tap on the scramble does nothing: a double tap (double-click) makes a new one
        elif name in ("askdel", "askpen") and self.last_solve():
            u["bar"] = "delete" if name == "askdel" else "penalty"
        elif name == "showlast" and self.last_solve():
            u["detail"] = self.last_id
        elif isinstance(name, tuple) and name[0] == "bar":
            u["bar"] = None
            last = self.last_solve()
            if last and name[1] == "delete":
                st.delete(last["id"])
                self.last_id, self.timer.last = None, None
                self.say(f"Deleted {tc.fmt_solve(last)}")
                self.effects.append(("sync_soon",))
            elif last and name[1] in ("ok", "+2", "dnf"):
                st.set(last["id"], penalty={"ok": "", "+2": "+2", "dnf": "DNF"}[name[1]])
                self.effects.append(("sync_soon",))
        elif name in ("+2", "dnf", "cycle", "del") and last:
            if name == "del":
                st.delete(last["id"])
                self.last_id, self.timer.last = None, None
                self.say(f"Deleted {tc.fmt_solve(last)}")
            else:
                if name == "cycle":
                    new = {"": "+2", "+2": "DNF", "DNF": ""}[last.get("penalty", "")]
                else:
                    want = "+2" if name == "+2" else "DNF"
                    new = "" if last.get("penalty") == want else want
                st.set(last["id"], penalty=new)
            self.effects.append(("sync_soon",))
        elif isinstance(name, tuple) and name[0] in ("sort", "filter"):
            u[name[0]], u["scroll"] = name[1], 0
        elif name == "search":
            self.ask("search", "Search your notes", u["search"])
        elif name == "clearsearch":
            u["search"] = ""
        elif name == "select":
            u["select"] = set() if u["select"] is None else None
        elif isinstance(name, tuple) and name[0] == "solve":
            if u["select"] is not None and self.tab == "Times":
                u["select"] ^= {name[1]}
            else:
                u["detail"] = name[1]
        elif isinstance(name, tuple) and name[0] == "bulk":
            ids = list(u["select"] or [])
            if name[1] == "move":
                u["modal"] = ("move", ids)
                return
            for sid in ids:
                if name[1] == "delete":
                    st.data["solves"][sid].update(deleted=True, updated=time.time())
                else:
                    st.data["solves"][sid].update(penalty={"ok": "", "+2": "+2", "dnf": "DNF"}[name[1]],
                                                  updated=time.time())
            st.save()
            if name[1] == "delete":
                self.say(f"Deleted {len(ids)} solve{'s' if len(ids) != 1 else ''}")
            u["select"] = None
            self.effects.append(("sync_soon",))
        elif isinstance(name, tuple) and name[0] == "pen":  # in a solve's card
            st.set(u["detail"], penalty=name[1])
            self.effects.append(("sync_soon",))
        elif name == "comment":
            s = self.get(u["detail"])
            self.ask("comment", "A note for this solve", s.get("comment", "") if s else "")
        elif name == "copy":
            s = self.get(u["detail"])
            if s:
                self.effects.append(("copy", f"{tc.fmt_solve(s)}   {s['scramble']}   ({when(s['date'], True)})"))
                self.say("Copied")
        elif name == "move1":
            u["modal"] = ("move", [u["detail"]])
        elif isinstance(name, tuple) and name[0] == "moveto":
            ids = u["modal"][1] if u["modal"] else []
            for sid in ids:
                st.data["solves"][sid].update(session=name[1], updated=time.time())
            st.save()
            self.say(f"Moved {len(ids)} solve{'s' if len(ids) != 1 else ''} to {st.session(name[1])['name']}")
            u.update(modal=None, detail=None, select=None)
            self.effects.append(("sync_soon",))
        elif name == "delete1":
            s = self.get(u["detail"])
            if s:
                st.delete(s["id"])
                self.say(f"Deleted {tc.fmt_solve(s)}")
            u["detail"] = None
            self.effects.append(("sync_soon",))
        elif name == "close":
            u["detail"] = None
        elif name == "cancel":
            u["modal"] = None
        elif name == "stats":
            self.tab = "Stats"
        elif name == "session":
            self.tab = "Sessions"
        elif isinstance(name, tuple) and name[0] == "avg":
            u["modal"] = ("avg", name[1], name[2])
        elif name == "target":
            self.ask("target", "Target average in seconds (for example 22.5)",
                     "" if u["target"] is None else f"{u['target'] / 1000:g}")
        # sessions
        elif isinstance(name, tuple) and name[0] == "use":
            st.use(name[1])
            self.last_id, self.timer.last, u["confirm"] = None, None, None
            self.tab = "Timer"
        elif isinstance(name, tuple) and name[0] == "pin":
            st.edit_session(name[1], pinned=not st.session(name[1]).get("pinned"))
            self.effects.append(("sync_soon",))
        elif isinstance(name, tuple) and name[0] == "rename":
            self.ask("rename:" + name[1], "New name for this session", st.session(name[1])["name"])
        elif isinstance(name, tuple) and name[0] == "sdel":
            if u["confirm"] == name[1]:
                gone = st.session(name[1])["name"]
                st.delete_session(name[1])
                u["confirm"] = None
                self.say(f"Deleted {gone}")
                self.effects.append(("sync_soon",))
            else:
                u["confirm"] = name[1]
        elif name == "newsession":
            u["modal"] = ("new",)
        elif isinstance(name, tuple) and name[0] == "kind":
            u["modal"] = None
            self.ask("new:" + name[1], "Name for the new session", f"Session {len(st.sessions()) + 1}")
        # settings
        elif name in ("hold-", "hold+"):
            h = int(self.settings.get("hold", 300)) + (-100 if name == "hold-" else 100)
            self.settings["hold"] = max(0, min(1000, h))
            self.save()
        elif isinstance(name, tuple) and name[0] == "insp":
            self.settings["inspection"] = name[1] == "On"
            self.save()
        elif isinstance(name, tuple) and name[0] == "show":
            self.settings["show"] = name[1]
            self.save()
        elif name == "key":
            self.ask("key", "Paste your GitHub sync key (it starts with github_pat_)", "")
        elif name == "syncnow":
            if self.settings.get("sync_key"):
                self.sync_msg = "Syncing..."
                self.effects.append(("sync",))
            else:
                self.sync_msg = "Add a sync key first."

    def answer(self, kind, text):
        """The words typed into a box the app asked for (None if it was cancelled)."""
        self.rev += 1
        if text is None:
            return
        u, st = self.ui, self.store
        text = text.strip()
        if kind == "search":
            u["search"], u["scroll"] = text, 0
        elif kind == "comment" and self.get(u["detail"]):
            st.set(u["detail"], comment=text[:300])
            self.effects.append(("sync_soon",))
        elif kind == "target":
            try:
                u["target"] = round(float(text.replace(",", ".")) * 1000) if text else None
            except ValueError:
                self.say("That target isn't a number.")
        elif kind.startswith("rename:") and text:
            st.edit_session(kind[7:], name=text[:40])
            self.effects.append(("sync_soon",))
        elif kind.startswith("new:"):
            st.new_session(text[:40] or f"Session {len(st.sessions()) + 1}", kind[4:])
            self.last_id, self.timer.last = None, None
            self.tab = "Timer"
            self.effects.append(("sync_soon",))
        elif kind == "key" and text:
            self.settings["sync_key"] = text
            self.settings.pop("gist_id", None)
            self.save()
            self.sync_msg = "Syncing..."
            self.effects.append(("sync",))

    def synced(self, gist_id=None, data=None, error=None):
        """A sync finished: take in the merged times, or say what went wrong (local times are never touched)."""
        if error:
            self.sync_msg = error
        else:
            if gist_id and self.settings.get("gist_id") != gist_id:
                self.settings["gist_id"] = gist_id
                save_settings(self.settings)
            if data:
                self.store.take(data)
            self.sync_msg = "Synced at " + time.strftime("%I:%M %p").lstrip("0").lower()
        self.rev += 1

    # ---- drawing
    def draw(self, k, t):
        """The picture for the current tab and where its buttons are. Returns the same picture object when
        nothing changed, so the window can skip showing it again."""
        if self.tab == "Timer" and self.showing_live(t):
            for b in self.timer.beeps(t):
                self.effects.append(("beep", b))
            self.key, self.buttons = None, {}
            return self.draw_live(k, t)
        note = self.note if time.time() - self.note_t < 3 else ""
        fl = self.flash if self.flash and time.time() < self.flash[1] else None
        key = (self.tab, self.store.rev, self.rev, k, note)
        if key != self.key:  # the content changed: draw the tab (the Times grid is laid over it below)
            self.key, self._ckey = key, None
            p = Pen((W, H), BG, k)
            b = {}
            self._grid_args = None
            if self.tab == "Timer":
                (self.draw_timer_p if PORTRAIT else self.draw_timer)(p, b, note)
            elif self.tab == "Times":
                (self.draw_times_p if PORTRAIT else self.draw_times)(p, b, k, note)
            elif self.tab == "Stats":
                (self.draw_stats_p if PORTRAIT else self.draw_stats)(p, b)
            else:
                (self.draw_sessions_p if PORTRAIT else self.draw_sessions)(p, b, note)
            b.update(draw_tabbar(p, self.tab, BAR, 19 if PORTRAIT else 15))
            self._head, self._head_b = p.done(), b
        ckey = (key, self.ui["scroll"] if self._grid_args else None)
        if ckey != self._ckey:  # scrolling only redoes this part: the grid strip is reused while it covers the view
            self._ckey, self._skey = ckey, None
            im, b = self._head, dict(self._head_b)
            if self._grid_args:
                im = im.copy()
                self.grid_layer(im, b, k)
            if self.ui["detail"] and self.get(self.ui["detail"]):
                im, b = self.draw_detail(im, k)
            elif self.ui["modal"]:
                im, b = self.draw_modal(im, k)
            self._clean, self.buttons = im, b
        skey = (ckey, fl and fl[0], self.pressed)
        if skey != self._skey:  # a press only shades a button on the finished picture
            self._skey = skey
            self.base = shade_pressed(self._clean, self.buttons, k, [(fl and fl[0], 26), (self.pressed, 42)])
        return self.base

    def draw_live(self, k, t):
        """While holding, inspecting or solving: only the big number, drawn plainly so it keeps up."""
        im = Image.new("RGB", (round(W * k), round(H * k)), BG)
        d = ImageDraw.Draw(im)
        ph, tm = self.timer.phase(t), self.timer
        inspecting = tm.state in ("inspect", "inspect_hold")
        if inspecting:
            left = tm.inspect_left(t)
            text = str(left) if left > 0 else ("+2" if left > -2 else "DNF")
            col = GOOD if ph == "ready" else RED if ph == "holding" or tm.state == "inspect_hold" else WARN
        elif ph == "running":
            ms, show = tm.shown(t), self.settings.get("show", "0.01")
            text = tc.fmt(ms) if show == "0.01" else (str(ms // 1000) if show == "Seconds" else "Solving")
            col = TEXT
        else:
            text, col = "0.00", GOOD if ph == "ready" else RED
        f = font(max(8, round((210 if PORTRAIT else 230) * k)), "black")
        cy = LIVE_Y
        steady_text(lambda c: d.textlength(c, font=f),
                    lambda x, c: d.text((x, cy * k), c, font=f, fill=col, anchor="mm"), W / 2 * k, text)
        if ph == "ready":
            hint, hcol = "Let go to start", GOOD
        elif ph in ("holding", "inspect_hold"):
            hint, hcol = "Keep holding...", FAINT
        elif inspecting:
            hint, hcol = ("Hold your finger down" if self.phone else "Hold space") + " to get ready, let go to start", FAINT
        else:
            hint, hcol = ("Tap anywhere to stop" if self.phone else "Any key stops"), FAINT
        d.text((W / 2 * k, (cy + (190 if PORTRAIT else 180)) * k), hint,
               font=font(max(6, round((24 if PORTRAIT else 19) * k)), "semi"), fill=hcol, anchor="mm")
        return im

    def last_solve(self):
        """The solve just done, if it's still there and in this session."""
        last = self.get(self.last_id) if self.last_id else None
        return last if last and last["session"] == self.store.data["current"] else None

    def timer_hint(self, note):
        if note:
            return note
        if self.last_solve():
            return ("Swipe down for +2 or DNF, left to delete" if self.phone else
                    "P for +2 or DNF   ·   Delete to remove   ·   double-click the scramble for a new one")
        return ("Hold anywhere until it turns green, then let go" if self.phone else
                "Hold space until it turns green, then let go")

    def draw_bar(self, p, b, cx, y, w):
        """The small bar a swipe (or key) asks for: confirm a delete, or pick a penalty. Centred on cx, top at y."""
        last, kind = self.last_solve(), self.ui["bar"]
        if not last or not kind:
            return
        h, bh = (116, 76) if PORTRAIT else (92, 58)
        fs = 24 if PORTRAIT else 20
        x0 = cx - w / 2
        p.box((x0, y, x0 + w, y + h), 30, CARD)
        if kind == "delete":
            p.text((x0 + 30, y + h / 2), f"Delete {tc.fmt_solve(last)}?", fs + 2, "bold", TEXT, "lm")
            bw = 150 if PORTRAIT else 130
            button(p, b, ("bar", "delete"), x0 + w - 20 - bw, y + (h - bh) / 2, "Delete", size=fs, fill=RED, w=bw, h=bh)
            button(p, b, ("bar", "cancel"), x0 + w - 20 - 2 * bw - 14, y + (h - bh) / 2, "Cancel", size=fs, w=bw, h=bh)
        else:
            p.text((x0 + 30, y + h / 2), tc.fmt_solve(last), fs + 2, "bold", TEXT, "lm")
            cur = {"": "OK", "+2": "+2", "DNF": "DNF"}.get(last.get("penalty", ""), "OK")
            sw = 130 if PORTRAIT else 110
            bb, _ = segmented(p, x0 + w - 20 - 3 * sw, y + (h - bh) / 2, ("OK", "+2", "DNF"), cur, h=bh, size=fs, w=sw,
                              key="bar")
            b.update({("bar", n[1].lower()): v for n, v in bb.items()})

    def draw_timer(self, p, b, note):
        sess = self.store.session()
        label = sess["name"] + ("  ·  Comp Sim" if sess["kind"] == "compsim" else "")
        w = p.width(label, 22, "bold") + 56
        p.box((40, 30, 40 + w, 88), 29, CARD)
        p.text((68, 59), label, 22, "bold", TEXT, "lm")
        b["session"] = (40, 30, 40 + w, 88)
        lines = even_wrap(p, self.scr, 38, "semi", 1300)
        for i, line in enumerate(lines):
            p.text((W / 2, 140 + i * 52), line, 38, "semi", TEXT, "mm")
        b["scramble"] = (220, 108, W - 220, 172 + 52 * (len(lines) - 1))
        last = self.last_solve()
        steady_text(lambda c: p.width(c, 240, "black"), lambda x, c: p.text((x, LIVE_Y), c, 240, "black", TEXT, "mm"),
                    W / 2, tc.fmt_solve(last) if last else "0.00")
        self.draw_bar(p, b, W / 2, 548, 720)
        p.text((W / 2, 690), self.timer_hint(note), 20, "semi", TEXT if note else FAINT, "mm")
        p.box((40, 578, 330, CB), 26, CARD)
        draw_net(p, self.scr, 40 + (290 - 240) / 2, 578 + (CB - 578 - 174) / 2, 18)
        rows = self.timer_rows()
        p.box((W - 400, 578, W - 40, CB), 26, CARD)
        gap = (CB - 578 - 22) / max(5, len(rows))
        for i, (a, v) in enumerate(rows):
            y = 578 + 11 + gap / 2 + i * gap
            p.text((W - 370, y), a, 22, "semi", MUTED, "lm")
            p.text((W - 70, y), v, 25, "bold", TEXT, "rm")
        b["stats"] = (W - 400, 578, W - 40, CB)

    def timer_rows(self):
        """The few numbers under the timer: averages, or the round in a comp sim."""
        s, solves, sess = self.stats(), self.solves(), self.store.session()
        if sess["kind"] == "compsim":
            rs = tc.rounds(solves)
            cur = rs[-1] if rs and len(rs[-1]) < 5 else []
            finished = [r for r in rs if len(r) == 5]
            rows = [("round", f"{len(finished) + 1}  ·  {len(cur)}/5 done"),
                    ("last ao5", tc.fmt(tc.average(finished[-1], 5) if finished else None))]
            if len(cur) == 4:
                bpa, wpa = tc.bpa_wpa(cur)
                rows += [("BPA", tc.fmt(bpa)), ("WPA", tc.fmt(wpa))]
            rows += [("solves", str(s["count"]))]
        else:
            rows = [("ao5", tc.fmt(s[5][0])), ("ao12", tc.fmt(s[12][0])), ("ao100", tc.fmt(s[100][0])),
                    ("mean", tc.fmt(s["mean"])), ("solves", str(s["count"]))]
        return rows

    def filtered(self):
        u = self.ui
        out = self.solves()
        if u["filter"] == "+2":
            out = [s for s in out if s.get("penalty") == "+2"]
        elif u["filter"] == "DNF":
            out = [s for s in out if s.get("penalty") == "DNF"]
        elif u["filter"] == "Notes":
            out = [s for s in out if s.get("comment")]
        if u["search"]:
            q = u["search"].lower()
            out = [s for s in out if q in s.get("comment", "").lower()]
        v = lambda s: math.inf if tc.value(s) is None else tc.value(s)
        if u["sort"] == "Newest":
            out.reverse()
        elif u["sort"] == "Fastest":
            out.sort(key=v)
        elif u["sort"] == "Slowest":
            out.sort(key=lambda s: -v(s))
        return out

    def draw_times(self, p, b, k, note):
        u, sess = self.ui, self.store.session()
        items = self.filtered()
        p.text((40, 56), "Times", 42, "black", TEXT, "lm")
        p.text((40 + p.width("Times", 42, "black") + 24, 60),
               note or f"{sess['name']}  ·  {len(self.solves())} solves", 21, "semi", TEXT if note else MUTED, "lm")
        h, fs = 54, 18
        if u["select"] is None:
            bb, x = segmented(p, 40, 104, SORTS, u["sort"], key="sort", h=h, size=fs)
            b.update(bb)
            bb, x = segmented(p, x + 20, 104, FILTERS, u["filter"], key="filter", h=h, size=fs)
            b.update(bb)
            label = f'Notes with "{u["search"]}"' if u["search"] else "Search notes"
            x = button(p, b, "search", x + 20, 104, label, size=fs, fill=CARD, h=h)
            if u["search"]:
                button(p, b, "clearsearch", x + 10, 104, "Clear", size=fs, fill=CARD, h=h)
            button(p, b, "select", W - 40 - 130, 104, "Select", size=fs, fill=CARD, w=130, h=h)
        else:
            n = len(u["select"])
            p.text((40, 131), f"{n} selected" if n else "Click times to select them", 22, "bold", TEXT, "lm")
            x = W - 40
            for name, lbl in reversed((("delete", "Delete"), ("+2", "+2"), ("dnf", "DNF"), ("ok", "OK"),
                                       ("move", "Move to..."))):
                w = p.width(lbl, fs, "bold") + 40
                x -= w
                if n:
                    button(p, b, ("bulk", name), x, 104, lbl, size=fs, fill=CARD2 if name != "delete" else RED, w=w, h=h)
                x -= 12
            button(p, b, "select", x - 120, 104, "Done", size=fs, fill=ACCENT, fg=WHITE, w=120, h=h)
        self.times_grid(p, b, k, items, 7, 118, 32, 16)

    def times_grid(self, p, b, k, items, cols, ch, tsize, dsize):
        """The solves as a scrolling grid of cards, drawn on their own strip and pasted under the header."""
        u = self.ui
        gw, gh = self.grid()[2] - self.grid()[0], self.grid()[3] - self.grid()[1]
        gap = 12 if not PORTRAIT else 16
        cw = (gw - 4 - gap * (cols - 1)) / cols  # 2 px spare each side so the outer cards' edges show
        rows = math.ceil(len(items) / cols)
        total = rows * (ch + gap)
        u["max"] = max(0, total - gh)
        u["scroll"] = min(u["scroll"], u["max"])
        top = u["scroll"]
        if not items:
            p.text((W / 2, self.grid()[1] + 200), "No solves yet. Do one on the Timer tab."
                   if not u["search"] and u["filter"] == "All" else "No times match.", 22, "semi", MUTED, "mm")
            self._grid_args = None
            return
        self._grid_args = (items, cols, ch, tsize, dsize, gap, cw, rows)

    def grid_layer(self, im, b, k):
        """Paste the visible part of the Times grid onto im and add its cards' buttons. The cards are drawn on a strip
        a few screens tall and reused while scrolling stays inside it, so a scroll is just a crop and a paste."""
        items, cols, ch, tsize, dsize, gap, cw, rows = self._grid_args
        u, (gx0, gy0, gx1, gy1) = self.ui, self.grid()
        gw, gh, top, pitch, pad = gx1 - gx0, gy1 - gy0, u["scroll"], ch + gap, 40
        r0, r1 = int(top // pitch), min(rows, int((top + gh) // pitch) + 1)
        st = getattr(self, "_strip", None)
        if st is None or st[0] != self.key or not (st[1] <= r0 and r1 <= st[2]):
            c0, c1 = max(0, r0 - 6), min(rows, r1 + 14)
            g = Pen((gw + 2 * pad, (c1 - c0) * pitch + 4 + pad), BG, k)
            sel = u["select"] or set()
            for i in range(c0 * cols, min(len(items), c1 * cols)):
                s = items[i]
                r, c = divmod(i, cols)
                x, y = pad + 2 + c * (cw + gap), 2 + (r - c0) * pitch
                g.shadow((x, y, x + cw, y + ch), min(16 * 1.2, cw / 2, ch / 2))
                face, mask = card_face(tc.fmt_solve(s), when(s["date"]), s.get("penalty", ""), s["id"] in sel,
                                       bool(s.get("comment")), round(cw, 2), ch, tsize, dsize, g.S)
                g.im.paste(face, (round(x * g.S), round(y * g.S)), mask)
            st = self._strip = (self.key, c0, c1, g.done())
        _, c0, _, img = st
        y0 = round((top - c0 * pitch) * k)
        im.paste(img.crop((0, y0, img.width, min(img.height, y0 + round(gh * k)))), (round((gx0 - pad) * k), round(gy0 * k)))
        for i in range(r0 * cols, min(len(items), r1 * cols)):
            r, c = divmod(i, cols)
            x, sy = 2 + c * (cw + gap), gy0 + r * pitch - top
            vy0, vy1 = max(gy0, sy), min(gy1, sy + ch)
            if vy1 > vy0:
                b[("solve", items[i]["id"])] = (gx0 + x, vy0, gx0 + x + cw, vy1)

    def draw_stats(self, p, b):
        s, solves, sess = self.stats(), self.solves(), self.store.session()
        p.text((40, 56), "Stats", 42, "black", TEXT, "lm")
        p.text((40 + p.width("Stats", 42, "black") + 24, 60), f"{sess['name']}  ·  {s['count']} solves", 21, "semi",
               MUTED, "lm")
        best_id = None
        if s["best"] is not None:
            best_id = min((x_ for x_ in solves if tc.value(x_) is not None), key=tc.value)["id"]
        cw = (W - 80 - 3 * 20) / 4
        for i, (a, v, sid) in enumerate((("Best single", s["best"], best_id), ("Session mean", s["mean"], None),
                                         ("Median", s["median"], None), ("Worst single", s["worst"], None))):
            x = 40 + i * (cw + 20)
            p.box((x, 100, x + cw, 222), 26, CARD)
            p.text((x + 28, 136), a, 21, "semi", MUTED, "lm")
            p.text((x + 28, 186), tc.fmt(v), 44, "black", TEXT, "lm")
            if sid:
                b[("solve", sid)] = (x, 100, x + cw, 222)
        p.box((40, 240, 900, 560), 26, CARD)
        if sess["kind"] == "compsim":
            self.draw_rounds(p, b, solves)
        else:
            p.text((72, 278), "Average", 20, "bold", FAINT, "lm")
            p.text((560, 278), "Current", 20, "bold", FAINT, "rm")
            p.text((860, 278), "Best", 20, "bold", FAINT, "rm")
            for i, n in enumerate(tc.AVERAGES):
                y = 326 + i * 46
                cur, best = s[n]
                p.text((72, y), f"ao{n}", 25, "bold", TEXT, "lm")
                p.text((560, y), tc.fmt(cur), 26, "semi", TEXT, "rm")
                p.text((860, y), tc.fmt(best), 26, "bold", GOOD if best not in (None, tc.DNF) else TEXT, "rm")
                if cur is not None:
                    b[("avg", n, "cur")] = (60, y - 22, 580, y + 22)
                if best not in (None, tc.DNF):
                    b[("avg", n, "best")] = (600, y - 22, 880, y + 22)
        self.draw_dist(p, (920, 240, W - 40, 560), solves, size=16)
        self.draw_trend(p, b, (40, 578, W - 40, CB), solves, size=16)

    def draw_dist(self, p, box, solves, size=13):
        """How many solves land in each second, as bars."""
        x0b, y0b, x1b, y1b = box
        p.box(box, 22, CARD)
        p.text((x0b + 26, y0b + 32), "Distribution", size + 6, "bold", TEXT, "lm")
        vals = tc.done(solves)
        if not vals:
            p.text(((x0b + x1b) / 2, (y0b + y1b) / 2), "Do some solves first", size + 4, "semi", FAINT, "mm")
            return
        buckets = collections.Counter(v // 1000 for v in vals)
        lo, hi = min(buckets), max(buckets)
        span = list(range(lo, hi + 1))
        most = 24 if not PORTRAIT else 14
        if len(span) > most:  # very spread out: group into wider buckets
            step = math.ceil(len(span) / most)
            buckets = collections.Counter((v // 1000 - lo) // step * step + lo for v in vals)
            span = list(range(lo, hi + 1, step))
        m, bw = max(buckets.values()), (x1b - x0b - 60) / len(span)
        base, tall = y1b - 50, y1b - y0b - 130
        for i, key in enumerate(span):
            h = buckets.get(key, 0) / m * tall
            bx = x0b + 30 + i * bw
            if h:
                p.box((bx + 3, base - h, bx + bw - 3, base), min(6, bw / 3), ACCENT)
            if len(span) <= 16 or i % 2 == 0:
                p.text((bx + bw / 2, y1b - 26), str(key), size, "semi", FAINT, "mm")

    def draw_trend(self, p, b, box, solves, size=13):
        """Every solve as a dot, with the ao12 line through them."""
        x0b, y0b, x1b, y1b = box
        p.box(box, 22, CARD)
        ty = y0b + 32
        p.text((x0b + 26, ty), "Time trend", size + 6, "bold", TEXT, "lm")
        lx = x0b + 26 + p.width("Time trend", size + 6, "bold") + 34
        p.dot(lx, ty, 6, FAINT)
        p.text((lx + 12, ty), "solve", size + 2, "semi", MUTED, "lm")
        lx += 12 + p.width("solve", size + 2, "semi") + 22
        p.line([(lx, ty), (lx + 26, ty)], ACCENT, 3)
        p.text((lx + 34, ty), "ao12", size + 2, "semi", MUTED, "lm")
        pts = [(i, sv, tc.value(sv)) for i, sv in enumerate(solves) if tc.value(sv) is not None]
        if len(pts) < 2:
            p.text(((x0b + x1b) / 2, (ty + y1b) / 2), "The graph starts after two solves", size + 4, "semi", FAINT, "mm")
            return
        lo, hi = min(v for *_, v in pts) - 500, max(v for *_, v in pts) + 500
        n = len(solves)
        X = lambda i: x0b + 40 + i / max(1, n - 1) * (x1b - x0b - 80)
        Y = lambda v: y1b - 23 - (v - lo) / (hi - lo) * (y1b - y0b - 85)
        if not PORTRAIT:
            p.text((x1b - 26, ty), f"{tc.fmt(hi - 500)} slowest   {tc.fmt(lo + 500)} fastest", size, "semi", FAINT, "rm")
        r = 3.5 if n < 300 else 2.2
        for i, sv, v in pts:
            p.dot(X(i), Y(v), r, FAINT)
            if n <= 600:
                b[("solve", sv["id"])] = (X(i) - 6, Y(v) - 6, X(i) + 6, Y(v) + 6)
        line, vals12 = [], [tc.value(sv) for sv in solves]
        for i in range(11, n):
            a = tc.avg_of(vals12[i - 11:i + 1])
            if a not in (None, tc.DNF):
                line.append((X(i), Y(a)))
        if len(line) > 1:
            p.line(line, ACCENT, 3)

    def draw_rounds(self, p, b, solves):
        u = self.ui
        rs = tc.rounds(solves)
        p.text((72, 278), "Comp sim rounds", 20, "bold", FAINT, "lm")
        done_rounds = [r for r in rs if len(r) == 5]
        for i, r in enumerate(done_rounds[-3:]):
            y = 326 + i * 48
            n = len(done_rounds) - min(3, len(done_rounds)) + i + 1
            p.text((72, y), f"Round {n}", 23, "bold", TEXT, "lm")
            p.text((330, y), tc.fmt(tc.average(r, 5)), 26, "black", TEXT, "rm")
            p.text((360, y), "  ".join(tc.fmt_solve(s) for s in r), 18, "semi", MUTED, "lm")
        if not done_rounds:
            p.text((72, 330), "Finished rounds of 5 show here.", 21, "semi", FAINT, "lm")
        cur = rs[-1] if rs and len(rs[-1]) < 5 else []
        y = 520
        if len(cur) == 4:
            bpa, wpa = tc.bpa_wpa(cur)
            txt = f"BPA {tc.fmt(bpa)}   WPA {tc.fmt(wpa)}"
            if u["target"]:
                need = tc.need_for(cur, u["target"])
                txt += "   need " + ("any time" if need == "any" else "-" if need is None else tc.fmt(need))
            p.text((72, y), txt, 21, "bold", TEXT, "lm")
        else:
            p.text((72, y), f"This round: {len(cur)} of 5 done", 20, "semi", MUTED, "lm")
        button(p, b, "target", 900 - 32 - 200, y - 26, "Target " + (tc.fmt(u["target"]) if u["target"] else "set"),
               size=18, h=52, w=200)

    def draw_sessions(self, p, b, note):
        u, st = self.ui, self.store
        p.text((40, 56), "Sessions", 42, "black", TEXT, "lm")
        if note:
            p.text((40 + p.width("Sessions", 42, "black") + 24, 60), note, 21, "semi", TEXT, "lm")
        button(p, b, "newsession", 1150 - 230, 28, "+  New session", size=19, fill=ACCENT, fg=WHITE, w=230, h=56)
        # session cards, two to a row
        live = st.sessions()
        cw, chh, gap, top = 545, 180, 20, 104
        view = CB - top
        rows = math.ceil(len(live) / 2)
        u["smax"] = max(0, rows * (chh + gap) - view)
        u["sscroll"] = min(u["sscroll"], u["smax"])
        for i, (sid, s) in enumerate(live):
            r, c = divmod(i, 2)
            x0, y0 = 40 + c * (cw + gap), top + r * (chh + gap) - u["sscroll"]
            if y0 < top or y0 + chh > CB + 10:  # half scrolled off: skip it rather than draw over the title
                continue
            cur = sid == st.data["current"]
            p.box((x0, y0, x0 + cw, y0 + chh), 26, CARD, outline=ACCENT if cur else None, width=3 if cur else 1)
            name = s["name"] if p.width(s["name"], 28, "black") < cw - 56 else s["name"][:22] + "..."
            p.text((x0 + 28, y0 + 38), name, 28, "black", TEXT, "lm")
            tag = tc.KINDS.get(s["kind"], "Normal") + ("  ·  Pinned" if s.get("pinned") else "") + \
                ("  ·  Current" if cur else "")
            p.text((x0 + 28, y0 + 74), tag, 17, "bold", ACCENT if cur else FAINT, "lm")
            sv = st.solves(sid)
            p.text((x0 + 28, y0 + 106), f"{len(sv)} solves  ·  ao5 {tc.fmt(tc.average(sv, 5))}", 19, "semi", MUTED, "lm")
            bx = x0 + cw - 22
            confirm = u["confirm"] == sid
            for name_, lbl in ((("sdel", sid), "Click again to delete" if confirm else "Delete"),
                               (("rename", sid), "Rename"), (("pin", sid), "Unpin" if s.get("pinned") else "Pin")):
                w = p.width(lbl, 16, "bold") + 36
                bx -= w
                button(p, b, name_, bx, y0 + chh - 18 - 42, lbl, size=16, h=42, w=w,
                       fill=RED if name_[0] == "sdel" and confirm else CARD2)
                bx -= 10
            b[("use", sid)] = (x0, y0, x0 + cw, y0 + chh)
        # settings
        sx = 1170
        p.box((sx, 104, W - 40, CB), 26, CARD)
        p.text((sx + 32, 148), "Settings", 28, "black", TEXT, "lm")
        hold, bh = int(self.settings.get("hold", 300)), 50
        p.text((sx + 32, 214), "Hold time", 21, "bold", TEXT, "lm")
        button(p, b, "hold-", W - 40 - 32 - 216, 214 - bh / 2, "\u2212", size=24, w=62, h=bh)
        p.text((W - 40 - 32 - 108, 214), f"{hold / 1000:.1f} s", 21, "bold", TEXT, "mm")
        button(p, b, "hold+", W - 40 - 32 - 62, 214 - bh / 2, "+", size=24, w=62, h=bh)
        p.text((sx + 32, 286), "Inspection", 21, "bold", TEXT, "lm")
        bb, _ = segmented(p, W - 40 - 32 - 190, 286 - bh / 2, ("Off", "On"),
                          "On" if self.settings.get("inspection") else "Off", w=95, key="insp", h=bh, size=18)
        b.update(bb)
        p.text((sx + 32, 358), "While solving", 21, "bold", TEXT, "lm")
        bb, _ = segmented(p, W - 40 - 32 - 318, 358 - bh / 2, SHOWS, self.settings.get("show", "0.01"), w=106,
                          key="show", size=17, h=bh)
        b.update(bb)
        p.line([(sx + 32, 412), (W - 72, 412)], LINE, 1.5)
        p.text((sx + 32, 454), "Sync", 26, "black", TEXT, "lm")
        has = bool(self.settings.get("sync_key"))
        p.text((W - 72, 454), "Key saved" if has else "No key yet", 18, "bold", GOOD if has else WARN, "rm")
        for i, line in enumerate(wrap(p, "Your PC and phone sync after every solve, through your GitHub account.",
                                      18, "semi", W - 72 - sx - 32)):
            p.text((sx + 32, 498 + i * 27), line, 18, "semi", MUTED, "lm")
        for i, line in enumerate(wrap(p, self.sync_msg, 18, "semi", W - 72 - sx - 32)[:2]):
            p.text((sx + 32, 572 + i * 27), line, 18, "semi", TEXT, "lm")
        button(p, b, "key", sx + 32, 636, "Change sync key" if has else "Add sync key", size=19,
               fill=CARD2 if has else ACCENT, fg=TEXT if has else WHITE, h=56, w=W - 72 - sx - 32)
        keys = "Space start / stop  ·  N or double-click: new scramble  ·  P: +2 / DNF  ·  Delete  ·  1-5: tabs"
        for i, line in enumerate(wrap(p, keys, 16, "semi", W - 72 - sx - 32)):
            p.text((sx + 32, 726 + i * 24), line, 16, "semi", FAINT, "lm")

    # ---- the phone held upright: the same tabs laid out on a tall 900 x 1740 canvas

    def draw_timer_p(self, p, b, note):
        """Upright timer: the scramble at the top, the numbers in one slim card at the bottom, and everything between
        open, so almost the whole screen takes a finger to start and stop."""
        sess = self.store.session()
        label = sess["name"] + ("  ·  Comp Sim" if sess["kind"] == "compsim" else "")
        if p.width(label, 21, "bold") + 52 > 600:
            label = label[:24] + "..."
        w = p.width(label, 21, "bold") + 52
        p.box((40, 28, 40 + w, 90), 31, CARD)
        p.text((66, 59), label, 21, "bold", TEXT, "lm")
        b["session"] = (40, 28, 40 + w, 90)
        lines = even_wrap(p, self.scr, 33, "semi", W - 130)
        sh = 44 + 46 * len(lines)
        p.box((40, 108, W - 40, 108 + sh), 30, CARD)
        for i, line in enumerate(lines):
            p.text((W / 2, 108 + 22 + 23 + i * 46), line, 33, "semi", TEXT, "mm")
        b["scramble"] = (40, 108, W - 40, 108 + sh)  # double-tap for a new one; holding here still starts the timer
        last = self.last_solve()
        steady_text(lambda c: p.width(c, 215, "black"), lambda x, c: p.text((x, LIVE_Y), c, 215, "black", TEXT, "mm"),
                    W / 2, tc.fmt_solve(last) if last else "0.00")
        self.draw_bar(p, b, W / 2, LIVE_Y + 160, W - 80)
        p.text((W / 2, CB - 196), self.timer_hint(note), 21, "semi", TEXT if note else FAINT, "mm")
        # the numbers: one slim card, not a button, so touching it starts the timer like anywhere else
        y0, y1 = CB - 162, CB
        p.box((40, y0, W - 40, y1), 30, CARD)
        draw_net(p, self.scr, 40 + 22, y0 + (y1 - y0 - 147) / 2, 15)
        rows = self.timer_rows()
        cx0, cols = 40 + 22 + 204 + 26, 2
        cwid = (W - 40 - 24 - cx0) / cols
        for i, (a, v) in enumerate(rows[:6]):
            c, r = divmod(i, 3)
            x, y = cx0 + c * cwid, y0 + 33 + r * 48
            p.text((x, y), a, 20, "semi", MUTED, "lm")
            p.text((x + cwid - 24, y), v, 25, "bold", TEXT, "rm")
            if c == 0:
                p.line([(cx0 + cwid - 6, y0 + 24), (cx0 + cwid - 6, y1 - 24)], LINE, 1.5)

    def draw_times_p(self, p, b, k, note):
        u, sess = self.ui, self.store.session()
        items = self.filtered()
        p.text((40, 66), "Times", 44, "black", TEXT, "lm")
        p.text((40, 116), note or f"{sess['name']}  ·  {len(self.solves())} solves", 21, "semi",
               TEXT if note else MUTED, "lm")
        h = 64
        if u["select"] is None:
            button(p, b, "select", W - 40 - 150, 34, "Select", size=20, fill=CARD, w=150, h=h)
            bb, x = segmented(p, 40, 150, SORTS, u["sort"], key="sort", h=h, size=19, w=205)
            b.update(bb)
            bb, x = segmented(p, 40, 226, FILTERS, u["filter"], key="filter", h=h, size=19, w=104)
            b.update(bb)
            label = f'Clear "{u["search"][:10]}"' if u["search"] else "Search notes"
            button(p, b, "clearsearch" if u["search"] else "search", x + 16, 226, label, size=19, fill=CARD,
                   w=W - 40 - x - 16, h=h)
        else:
            n = len(u["select"])
            button(p, b, "select", W - 40 - 150, 34, "Done", size=20, fill=ACCENT, fg=WHITE, w=150, h=h)
            p.text((40, 182), f"{n} selected" if n else "Tap times to select them", 24, "bold", TEXT, "lm")
            if n:
                x = 40
                for name, lbl in (("ok", "OK"), ("+2", "+2"), ("dnf", "DNF"), ("move", "Move"), ("delete", "Delete")):
                    w = (W - 80 - 4 * 12) / 5
                    button(p, b, ("bulk", name), x, 226, lbl, size=19, fill=RED if name == "delete" else CARD, w=w, h=h)
                    x += w + 12
        self.times_grid(p, b, k, items, 3, 142, 40, 19)

    def draw_stats_p(self, p, b):
        s, solves, sess = self.stats(), self.solves(), self.store.session()
        p.text((40, 66), "Stats", 44, "black", TEXT, "lm")
        p.text((40, 116), f"{sess['name']}  ·  {s['count']} solves" +
               (f"  ·  sd {tc.fmt(s['sd'])}" if s["sd"] else ""), 21, "semi", MUTED, "lm")
        best_id = None
        if s["best"] is not None:
            best_id = min((x_ for x_ in solves if tc.value(x_) is not None), key=tc.value)["id"]
        for i, (a, v, sid) in enumerate((("Best single", s["best"], best_id), ("Session mean", s["mean"], None),
                                         ("Median", s["median"], None), ("Worst single", s["worst"], None))):
            x, y = 40 + i % 2 * 420, 150 + i // 2 * 140
            p.box((x, y, x + 400, y + 124), 30, CARD)
            p.text((x + 28, y + 38), a, 21, "semi", MUTED, "lm")
            p.text((x + 28, y + 86), tc.fmt(v), 44, "black", TEXT, "lm")
            if sid:
                b[("solve", sid)] = (x, y, x + 400, y + 124)
        p.box((40, 440, W - 40, 760), 30, CARD)
        if sess["kind"] == "compsim":
            rs = tc.rounds(solves)
            finished = [r for r in rs if len(r) == 5]
            cur = rs[-1] if rs and len(rs[-1]) < 5 else []
            p.text((72, 478), "Comp sim rounds", 20, "bold", FAINT, "lm")
            for i, r in enumerate(finished[-3:]):
                y = 526 + i * 52
                n = len(finished) - min(3, len(finished)) + i + 1
                p.text((72, y), f"Round {n}", 24, "bold", TEXT, "lm")
                p.text((W - 72, y), tc.fmt(tc.average(r, 5)), 28, "black", TEXT, "rm")
            if not finished:
                p.text((72, 530), "Finished rounds of 5 show here.", 21, "semi", FAINT, "lm")
            if len(cur) == 4:
                bpa, wpa = tc.bpa_wpa(cur)
                txt = f"BPA {tc.fmt(bpa)}   WPA {tc.fmt(wpa)}"
                if self.ui["target"]:
                    need = tc.need_for(cur, self.ui["target"])
                    txt += "   need " + ("any" if need == "any" else "-" if need is None else tc.fmt(need))
            else:
                txt = f"This round: {len(cur)} of 5 done"
            p.text((72, 712), txt, 21, "bold", TEXT, "lm")
            button(p, b, "target", W - 72 - 200, 684, "Target " + (tc.fmt(self.ui["target"]) if self.ui["target"]
                                                                  else "set"), size=18, h=56, w=200)
        else:
            p.text((72, 478), "Average", 20, "bold", FAINT, "lm")
            p.text((560, 478), "Current", 20, "bold", FAINT, "rm")
            p.text((W - 72, 478), "Best", 20, "bold", FAINT, "rm")
            for i, n in enumerate(tc.AVERAGES):
                y = 530 + i * 50
                cur, best = s[n]
                p.text((72, y), f"ao{n}", 26, "bold", TEXT, "lm")
                p.text((560, y), tc.fmt(cur), 27, "semi", TEXT, "rm")
                p.text((W - 72, y), tc.fmt(best), 27, "bold", GOOD if best not in (None, tc.DNF) else TEXT, "rm")
                if cur is not None:
                    b[("avg", n, "cur")] = (60, y - 24, 580, y + 24)
                if best not in (None, tc.DNF):
                    b[("avg", n, "best")] = (600, y - 24, W - 60, y + 24)
        self.draw_dist(p, (40, 780, W - 40, 1150), solves, size=16)
        self.draw_trend(p, b, (40, 1170, W - 40, CB), solves, size=16)

    def draw_sessions_p(self, p, b, note):
        u, st = self.ui, self.store
        p.text((40, 66), "Sessions", 44, "black", TEXT, "lm")
        if note:
            p.text((40, 116), note, 21, "semi", TEXT, "lm")
        button(p, b, "newsession", W - 40 - 250, 34, "+  New session", size=20, fill=ACCENT, fg=WHITE, w=250, h=64)
        live = st.sessions()
        chh, gap, top, bottom = 196, 20, 150, CB - 822
        u["smax"] = max(0, len(live) * (chh + gap) - (bottom - top))
        u["sscroll"] = min(u["sscroll"], u["smax"])
        for i, (sid, s) in enumerate(live):
            y0 = top + i * (chh + gap) - u["sscroll"]
            if y0 < top or y0 + chh > bottom + 10:
                continue
            cur = sid == st.data["current"]
            p.box((40, y0, W - 40, y0 + chh), 30, CARD, outline=ACCENT if cur else None, width=3 if cur else 1)
            p.text((72, y0 + 42), s["name"], 30, "black", TEXT, "lm")
            tag = tc.KINDS.get(s["kind"], "Normal") + ("  ·  Pinned" if s.get("pinned") else "") + \
                ("  ·  Current" if cur else "")
            p.text((72, y0 + 80), tag, 18, "bold", ACCENT if cur else FAINT, "lm")
            sv = st.solves(sid)
            p.text((72, y0 + 114), f"{len(sv)} solves  ·  ao5 {tc.fmt(tc.average(sv, 5))}  ·  mean {tc.fmt(tc.mean(sv))}",
                   20, "semi", MUTED, "lm")
            bx, confirm = W - 64, u["confirm"] == sid
            for name, lbl in ((("sdel", sid), "Tap again to delete" if confirm else "Delete"),
                              (("rename", sid), "Rename"), (("pin", sid), "Unpin" if s.get("pinned") else "Pin")):
                w = p.width(lbl, 18, "bold") + 44
                bx -= w
                button(p, b, name, bx, y0 + chh - 20 - 56, lbl, size=18, h=56, w=w,
                       fill=RED if name[0] == "sdel" and confirm else CARD2)
                bx -= 12
            b[("use", sid)] = (40, y0, W - 40, y0 + chh)
        # settings
        y = CB - 792  # the settings card keeps its size; the session list gets whatever height is left above it
        p.box((40, y, W - 40, CB), 34, CARD)
        p.text((72, y + 52), "Settings", 32, "black", TEXT, "lm")
        hold, bh = int(self.settings.get("hold", 300)), 64
        p.text((72, y + 128), "Hold time", 23, "bold", TEXT, "lm")
        button(p, b, "hold-", W - 72 - 236, y + 128 - bh / 2, "−", size=28, w=72, h=bh)
        p.text((W - 72 - 118, y + 128), f"{hold / 1000:.1f} s", 23, "bold", TEXT, "mm")
        button(p, b, "hold+", W - 72 - 72, y + 128 - bh / 2, "+", size=28, w=72, h=bh)
        p.text((72, y + 216), "Inspection (15 s)", 23, "bold", TEXT, "lm")
        bb, _ = segmented(p, W - 72 - 220, y + 216 - bh / 2, ("Off", "On"),
                          "On" if self.settings.get("inspection") else "Off", w=110, key="insp", h=bh, size=20)
        b.update(bb)
        p.text((72, y + 304), "While solving", 23, "bold", TEXT, "lm")
        bb, _ = segmented(p, W - 72 - 390, y + 304 - bh / 2, SHOWS, self.settings.get("show", "0.01"), w=130,
                          key="show", size=19, h=bh)
        b.update(bb)
        p.line([(72, y + 370), (W - 72, y + 370)], LINE, 1.5)
        p.text((72, y + 420), "Sync", 30, "black", TEXT, "lm")
        has = bool(self.settings.get("sync_key"))
        p.text((W - 72, y + 420), "Key saved" if has else "No key yet", 20, "bold", GOOD if has else WARN, "rm")
        desc = "Your PC and phone sync after every solve, through your GitHub account. Offline solves go up later."
        for i, line in enumerate(wrap(p, desc, 20, "semi", W - 144)):
            p.text((72, y + 470 + i * 30), line, 20, "semi", MUTED, "lm")
        for i, line in enumerate(wrap(p, self.sync_msg, 20, "semi", W - 144)[:2]):
            p.text((72, y + 550 + i * 30), line, 20, "semi", TEXT, "lm")
        button(p, b, "key", 72, y + 620, "Change sync key" if has else "Add sync key", size=21,
               fill=CARD2 if has else ACCENT, fg=TEXT if has else WHITE, h=72, w=W - 144)
        p.text((W / 2, y + 742), "Swipe on the timer: left deletes, right new scramble, down +2 / DNF", 17, "semi",
               FAINT, "mm")

    def draw_detail_p(self, im, k):
        s = self.get(self.ui["detail"])
        mw, mh = W - 60, 1060
        m = Pen((mw, mh), CARD, k)
        b = {}
        col = WARN if s.get("penalty") == "+2" else RED if s.get("penalty") == "DNF" else TEXT
        m.text((44, 84), tc.fmt_solve(s), 84, "black", col, "lm")
        if s.get("penalty") == "+2":
            m.text((48 + m.width(tc.fmt_solve(s), 84, "black") + 12, 98), f"({tc.fmt(s['ms'])} + 2)", 22, "semi",
                   MUTED, "lm")
        m.text((46, 158), when(s["date"], True), 20, "semi", MUTED, "lm")
        m.text((46, 190), self.store.session(s["session"])["name"], 20, "semi", MUTED, "lm")
        m.text((46, 250), "SCRAMBLE", 17, "bold", FAINT, "lm")
        lines = even_wrap(m, s["scramble"], 25, "semi", mw - 92)
        for i, line in enumerate(lines):
            m.text((46, 290 + i * 38), line, 25, "semi", TEXT, "lm")
        y = 290 + len(lines) * 38 + 10
        m.box((40, y, 400, y + 250), 26, CARD2)
        draw_net(m, s["scramble"], 40 + (360 - 276) / 2, y + (250 - 201) / 2, 21)
        m.text((430, y + 22), "NOTE", 17, "bold", FAINT, "lm")
        m.box((424, y + 44, mw - 40, y + 250), 26, CARD2)
        note = s.get("comment") or "Tap to add a note"
        for i, line in enumerate(wrap(m, note, 21, "semi", mw - 40 - 424 - 40)[:5]):
            m.text((446, y + 78 + i * 32), line, 21, "semi", TEXT if s.get("comment") else FAINT, "lm")
        b["comment"] = (424, y + 44, mw - 40, y + 250)
        y += 290
        bb, x = segmented(m, 40, y, ("OK", "+2", "DNF"), {"": "OK"}.get(s.get("penalty", ""), s.get("penalty")),
                          w=130, h=76, size=22, key="pen")
        b.update({("pen", "" if n[1] == "OK" else n[1]): v for n, v in bb.items()})
        button(m, b, "close", mw - 40 - 200, y, "Close", size=22, h=76, w=200, fill=ACCENT, fg=WHITE)
        y += 96
        bw = (mw - 80 - 2 * 16) / 3
        for i, (name, lbl) in enumerate((("move1", "Move to..."), ("copy", "Copy"), ("delete1", "Delete"))):
            button(m, b, name, 40 + i * (bw + 16), y, lbl, size=22, h=76, w=bw, fill=RED if name == "delete1" else CARD2)
        mh = y + 76 + 40
        m.im = m.im.crop((0, 0, m.im.width, round(mh * m.S)))
        m.size = (mw, mh)
        im, mx, my = modal_paste(im, m, mw, mh, k)
        return im, {n: (x0 + mx, y0 + my, x1 + mx, y1 + my) for n, (x0, y0, x1, y1) in b.items()}

    def draw_detail(self, im, k):
        if PORTRAIT:
            return self.draw_detail_p(im, k)
        s = self.get(self.ui["detail"])
        mw, mh = 1000, 560
        m = Pen((mw, mh), CARD, k)
        b = {}
        col = WARN if s.get("penalty") == "+2" else RED if s.get("penalty") == "DNF" else TEXT
        m.text((40, 64), tc.fmt_solve(s), 64, "black", col, "lm")
        if s.get("penalty") == "+2":
            m.text((44 + m.width(tc.fmt_solve(s), 64, "black") + 10, 76), f"({tc.fmt(s['ms'])} + 2)", 18, "semi",
                   MUTED, "lm")
        m.text((42, 118), when(s["date"], True) + "   ·   " + self.store.session(s["session"])["name"], 16, "semi",
               MUTED, "lm")
        m.text((42, 166), "Scramble", 15, "bold", FAINT, "lm")
        for i, line in enumerate(even_wrap(m, s["scramble"], 20, "semi", 630)):
            m.text((42, 198 + i * 30), line, 21, "semi", TEXT, "lm")
        m.box((mw - 300, 150, mw - 36, 360), 18, CARD2)
        draw_net(m, s["scramble"], mw - 282, 175, 16)
        m.text((42, 300), "Note", 15, "bold", FAINT, "lm")
        m.box((40, 318, mw - 330, 378), 16, CARD2)
        note = s.get("comment") or "Tap to add a note"
        m.text((60, 348), note if len(note) < 60 else note[:57] + "...", 17, "semi", TEXT if s.get("comment") else FAINT,
               "lm")
        b["comment"] = (40, 318, mw - 330, 378)
        bb, x = segmented(m, 40, 420, ("OK", "+2", "DNF"), {"": "OK"}.get(s.get("penalty", ""), s.get("penalty")),
                          w=80, h=46, size=16, key="pen")
        b.update({("pen", "" if n[1] == "OK" else n[1]): v for n, v in bb.items()})
        x = button(m, b, "move1", x + 20, 420, "Move to...", h=46)
        x = button(m, b, "copy", x + 12, 420, "Copy", h=46)
        x = button(m, b, "delete1", x + 12, 420, "Delete", h=46, fill=RED)
        button(m, b, "close", mw - 40 - 120, 420, "Close", h=46, w=120, fill=ACCENT, fg=BG)
        m.text((42, 510), "Esc or tap outside to close" if not self.phone else "Tap outside to close", 13, "semi",
               FAINT, "lm")
        im, mx, my = modal_paste(im, m, mw, mh, k)
        return im, {n: (x0 + mx, y0 + my, x1 + mx, y1 + my) for n, (x0, y0, x1, y1) in b.items()}

    def draw_modal(self, im, k):
        u, st = self.ui, self.store
        kind = u["modal"][0]
        b = {}
        if kind == "move":
            others = [(sid, s) for sid, s in st.sessions() if sid != st.data["current"]]
            mw, mh = min(640, W - 60), 150 + 64 * max(1, len(others)) + 60
            m = Pen((mw, mh), CARD, k)
            m.text((36, 50), f"Move {len(u['modal'][1])} solve{'s' if len(u['modal'][1]) != 1 else ''} to", 26,
                   "black", TEXT, "lm")
            if not others:
                m.text((36, 120), "Make another session first (Sessions tab).", 17, "semi", MUTED, "lm")
            for i, (sid, s) in enumerate(others[:8]):
                button(m, b, ("moveto", sid), 36, 96 + i * 64, s["name"], size=17, h=52, w=mw - 72)
            button(m, b, "cancel", mw - 36 - 130, mh - 70, "Cancel", w=130, h=46)
        elif kind == "new":
            mw, mh = min(760, W - 60), 420
            m = Pen((mw, mh), CARD, k)
            m.text((36, 50), "New session", 28, "black", TEXT, "lm")
            for i, (kk, lbl, desc) in enumerate((("normal", "Normal", "A regular session: every solve counts."),
                                                 ("compsim", "Comp Sim", "Rounds of 5, like a competition."),
                                                 ("playground", "Playground", "For messing about; kept apart."))):
                y = 96 + i * 82
                m.box((36, y, mw - 36, y + 68), 18, CARD2)
                m.text((60, y + 24), lbl, 19, "black", TEXT, "lm")
                m.text((60, y + 48), desc, 15, "semi", MUTED, "lm")
                b[("kind", kk)] = (36, y, mw - 36, y + 68)
            button(m, b, "cancel", mw - 36 - 130, mh - 66, "Cancel", w=130, h=46)
        else:  # the solves in one average
            _, n, which = u["modal"]
            solves = self.solves()
            if which == "best":
                end = tc.best_avg_at(solves, n)
                part = solves[end - n + 1:end + 1] if end is not None else []
            else:
                part = solves[-n:]
            vals = [tc.value(s) for s in part]
            d = tc.trim(n)
            order = sorted(range(len(vals)), key=lambda i: math.inf if vals[i] is None else vals[i])
            dropped = set(order[:d] + order[len(order) - d:])
            cols = (4 if n <= 12 else 5) if PORTRAIT else (5 if n <= 25 else 10)
            rows = math.ceil(len(part) / cols)
            mw = W - 60 if PORTRAIT else (1100 if n > 5 else 760)
            mh = min(H - 40, 170 + rows * 50 + 40)
            m = Pen((mw, mh), CARD, k)
            avg = tc.avg_of(vals) if len(part) == n else None
            m.text((36, 50), f"{'Best' if which == 'best' else 'Current'} ao{n}:  {tc.fmt(avg)}", 28, "black", TEXT,
                   "lm")
            m.text((38, 92), "In the order you did them. The ones in brackets are dropped.", 15, "semi", MUTED, "lm")
            cw_ = (mw - 72) / cols
            for i, s in enumerate(part):
                r, c = divmod(i, cols)
                t = tc.fmt_solve(s)
                m.text((36 + c * cw_ + cw_ / 2, 150 + r * 50), f"({t})" if i in dropped else t, 20,
                       "semi" if i in dropped else "black", FAINT if i in dropped else TEXT, "mm")
                b[("solve", s["id"])] = (36 + c * cw_, 128 + r * 50, 36 + (c + 1) * cw_, 172 + r * 50)
            button(m, b, "cancel", mw - 36 - 120, 28, "Close", w=120, h=44, fill=ACCENT, fg=BG)
        im, mx, my = modal_paste(im, m, mw, mh, k)
        out = {n: (x0 + mx, y0 + my, x1 + mx, y1 + my) for n, (x0, y0, x1, y1) in b.items()}
        if kind == "avg":  # a solve tapped in here opens its card on top
            out = {(("solve", n[1]) if n[0] == "solve" else n): v for n, v in out.items()}
        return im, out


class Screen:
    def __init__(self):
        self.base, self.key = None, None
        self.buttons = {}   # clickable areas under the camera, in window coordinates
        self.dim = False    # set by the window when the picture is dark and nothing has been found lately
        self.track = None   # last face position on screen, kept briefly so the overlay doesn't flicker
        self.cards = {}     # case name -> {"born", "gone"} for fading cases in and out
        self.pressed = None  # a coach button under a finger (phone) or just clicked (PC, with its end time)

    def compose(self, coach, frame, det, now, k=1.0, web=False, t=None):
        """web: the phone version shows the live camera itself under this picture, so the camera card is left
        see-through (only the overlay is drawn there). t: now in ms on the timer's clock."""
        pr = coach.practice
        if pr.tab == "Coach" and getattr(self, "_was_tab", None) != "Coach":
            coach.sheet["open"], self.key = True, None  # the Coach tab opens on the Algorithms; Camera is a button
        self._was_tab = pr.tab
        if pr.tab != "Coach":
            im = pr.draw(k, time.perf_counter() * 1000 if t is None else t)
            self.buttons, self.key = pr.buttons, None
            return im
        if coach.sheet["open"]:
            key = ("sheet", coach.sheet["tab"], coach.sheet["scroll"], k, coach.sheet.get("clip"), coach.sheet.get("puzzles"),
                   len(coach.settings.get("mastered", [])), coach.panel_rev,
                   coach.sheet.get("clip_error"))
            if key != self.key:
                self.key = key
                coach.sheet["video_box"] = None
                foot = (H - BAR[1] + 14) / SHEET_ZOOM
                im, self.buttons = zoomed(SHEET_ZOOM, k, lambda kk: draw_sheet(coach, kk, foot))
                if coach.sheet.get("video_box"):
                    coach.sheet["video_box"] = tuple(v * SHEET_ZOOM for v in coach.sheet["video_box"])
                if im.mode != ("RGBA" if web else "RGB"):
                    im = im.convert("RGBA" if web else "RGB")
                self.base = im
                self.buttons.update(self.paste_tabbar(im, k))
            return self.base
        answered = bool(coach.live and coach.live["answer"])
        msg = coach.guide()
        if answered and coach.result and coach.result.get("case"):
            msg = f"{coach.result['case']['id']}: the algorithm is " + ("below" if PORTRAIT else "on the right")
        key = (coach.result and coach.result["version"], coach.note, coach.settings.get("advanced"), coach.guide(),
               coach.panel_rev, coach.vault_open, coach.vault_scroll, k, msg, answered, coach.settings.get("step"),
               coach.calibrating)
        if key != self.key:  # everything that doesn't move with the camera is drawn here, once, not every frame
            self.key = key
            self.base = Image.new("RGBA" if web else "RGB", (round(W * k), round(H * k)), BG)
            self.base.paste(draw_panel(coach, k * PANEL_ZOOM), (round(PX * k), round(PY * k)))
            d_ = SDraw(self.base, k, (W, H))
            sb = {}
            # step picker and buttons for every keyboard shortcut
            yr = CAM_BOX[3] + 14
            if not PORTRAIT:
                d_.text((CAM_BOX[0] + 4, yr + 18), "Step", font=font(15, "bold"), fill=MUTED, anchor="lm")
            big = PORTRAIT  # upright on the phone: bigger controls, no keyboard hints, no PC-only buttons
            fs = 19 if big else 15
            sx, sh = CAM_BOX[0] + (0 if big else 52), 60 if big else 36
            pinned = coach.settings.get("step", "Auto")
            steps = (("Auto", "Auto", 86), ("F2L", "First layers", 150), ("LL", "Last layer", 140)) if big else \
                (("Auto", "Auto", 64), ("F2L", "First layers", 120), ("LL", "Last layer", 110))
            d_.rounded_rectangle([sx, yr, sx + sum(w for *_, w in steps), yr + sh], sh / 2, fill=CARD)
            for name, label, sw in steps:
                box = (sx, yr, sx + sw, yr + sh)
                sx += sw
                if name == pinned:
                    d_.rounded_rectangle([box[0] + 3, yr + 3, box[2] - 3, yr + sh - 3], sh / 2 - 3, fill=ACCENT)
                d_.text(((box[0] + box[2]) / 2, yr + sh / 2), label, font=font(fs, "bold"),
                       fill=WHITE if name == pinned else TEXT, anchor="mm")
                sb[("step", name)] = box
            bx = CAM_BOX[2]
            items = ((("reset", "Start over"), ("calib", "Stop" if coach.calibrating else "Calibrate"),
                      ("sheet", "Algorithms")) if big else
                     (("debug", "Report bad scan  D"), ("reset", "Start over  R"), ("full", "Full screen  F11"),
                      ("calib", "Stop calibrating" if coach.calibrating else "Calibrate  C"), ("sheet", "Algorithms  L")))
            for key_, label in items:
                w = d_.textlength(label, font=font(fs - 1, "semi")) + (34 if big else 28)
                box = (bx - w, yr, bx, yr + sh)
                d_.rounded_rectangle(box, sh / 2, fill=CARD, outline=LINE, width=1)
                d_.text(((box[0] + box[2]) / 2, yr + sh / 2), label, font=font(fs - 1, "semi"), fill=TEXT, anchor="mm")
                sb[key_] = box
                bx -= w + 10
            # top band: what to do next
            f = font(26 if PORTRAIT else 20, "bold")
            while d_.textlength(msg, font=f) > (840 if PORTRAIT else 590) and f.size > 14:
                f = font(f.size - 1, "bold")
            d_.text((CAM_BOX[0] + 4, 52), msg, font=f, fill=GOOD if answered else TEXT, anchor="lm")
            dy = 50 if PORTRAIT else 0  # upright, the side dots get their own line under the message
            if PORTRAIT:  # the tab bar sits at the bottom, as on the other tabs
                sb.update(self.paste_tabbar(self.base, k))
            tx0, tx1, ty0, ty1 = (630, 1030, 22, 78) if coach.practice.phone else (640, 1020, 30, 72)
            tw = (tx1 - tx0) / len(APP_TABS)
            if not PORTRAIT:
                d_.rounded_rectangle([tx0, ty0, tx1, ty1], 21, fill=CARD, outline=LINE, width=1)
            for i, name in ([] if PORTRAIT else enumerate(APP_TABS)):
                bx = tx0 + tw * i
                if name == "Coach":
                    d_.rounded_rectangle([bx + 4, ty0 + 4, bx + tw - 4, ty1 - 4], 17, fill=ACCENT)
                d_.text((bx + tw / 2, (ty0 + ty1) / 2), name, font=font(16 if coach.practice.phone else 14, "bold"),
                       fill=WHITE if name == "Coach" else MUTED,
                       anchor="mm")
                sb[("apptab", name)] = (bx, ty0, bx + tw, ty1)
            self._static_buttons = sb
        im = self.base.copy()
        cw, ch = CAM_BOX[2] - CAM_BOX[0], CAM_BOX[3] - CAM_BOX[1]
        cws, chs = round(cw * k), round(ch * k)
        d = SDraw(im, k, (W, H))
        if frame is None:
            d.rounded_rectangle(CAM_BOX, 26, fill=CARD)
            d.text(((CAM_BOX[0] + CAM_BOX[2]) / 2, 300), "Looking for your camera...", font=font(22, "semi"),
                   fill=MUTED, anchor="mm")
        else:
            fh, fw = frame.shape[:2]
            s = max(cw / fw, ch / fh)  # layout units, for placing the overlay
            x0, y0 = (fw * s - cw) / 2, (fh * s - ch) / 2
            ss = max(cws / fw, chs / fh)  # screen pixels, for the picture itself
            sx0, sy0 = int((fw * ss - cws) / 2), int((fh * ss - chs) / 2)
            if web:
                view = Image.new("RGBA", (cws, chs), (0, 0, 0, 0))
            else:
                view = cv2.resize(frame, (round(fw * ss), round(fh * ss)), interpolation=cv2.INTER_AREA)
                view = view[sy0: sy0 + chs, sx0: sx0 + cws]
                view = Image.fromarray(cv2.cvtColor(cv2.flip(view, 1), cv2.COLOR_BGR2RGBA))  # shown like a mirror
            ov_img = Image.new("RGBA", view.size, (0, 0, 0, 0))
            ov = SDraw(ov_img, k, (cw, ch))
            self._update_cards(coach, now)
            if det is not None and coach.steady >= 2:
                pts = np.array([(cw - (gx * s - x0), gy * s - y0) for gx, gy in det[1].reshape(-1, 2)])
                old = self.track
                if old is not None and now - old["t"] < 0.4 and np.linalg.norm(old["pts"][4] - pts[4]) < old["pitch"]:
                    pts = old["pts"] * 0.3 + pts * 0.7  # glide instead of jitter
                pitch = (np.linalg.norm(pts[5] - pts[3]) + np.linalg.norm(pts[7] - pts[1])) / 4
                self.track = {"pts": pts, "colors": det[0], "known": det[2], "t": now, "pitch": pitch,
                              "info": coach.describe(det[0], det[2])}
            tr = self.track
            if tr is not None and now - tr["t"] < 0.45:
                self._overlay(coach, ov, now, tr, 1 - max(0.0, now - tr["t"] - 0.15) / 0.3)
            else:
                self._hint(coach, ov, now)
            view = Image.alpha_composite(view, ov_img)
            view = view if web else view.convert("RGB")
            im.paste(view, (round(CAM_BOX[0] * k), round(CAM_BOX[1] * k)), cam_mask(view.size, k))
        x, y = CAM_BOX[0] + 16, CAM_BOX[1] + 16
        pill(d, x, y, f"STEP  {coach.step()}", 14, ACCENT, WHITE, "black")
        self.buttons = dict(self._static_buttons)
        fresh = coach.fresh()
        dy = 50 if PORTRAIT else 0  # upright, the side dots get their own line under the message
        if coach.mode == "full":
            text = f"{len(fresh)}/6 sides"
        elif coach.settings.get("step") == "PLL":
            text = f"{coach.seen_sides} side{'s' if coach.seen_sides != 1 else ''}"
        else:
            text = f"Top {'seen' if coach.seen_top else 'not yet'}   {coach.seen_sides} side{'s' if coach.seen_sides != 1 else ''}"
        dots_x = CAM_BOX[2] - 6 * 30 + 15
        d.text((dots_x - 22, 52 + dy), text, font=font(18 if PORTRAIT else 14, "semi"), fill=MUTED, anchor="rm")
        for i in range(6):
            cx = dots_x + i * 30
            if i < len(fresh):
                nm = coach.named[i][1] if i < len(coach.named) else None
            if coach.calibrating:  # show progress through the six sides
                nm = vision.name_slots(coach.cal)[i] if i < len(coach.cal) else None
                col = SWATCH.get(nm, FAINT)
            if coach.calibrating or i < len(fresh):
                col = SWATCH.get(nm, FAINT)  # one of the six cube colours, never the camera's shade
                d.ellipse([cx - 10, 42 + dy, cx + 10, 62 + dy], fill=col, outline=LINE, width=2)
            else:
                d.ellipse([cx - 10, 42 + dy, cx + 10, 62 + dy], outline=FAINT, width=2)
        pn = self.pressed
        if isinstance(pn, tuple) and len(pn) == 2 and isinstance(pn[1], float):  # (name, until) from a PC click
            pn = pn[0] if time.time() < pn[1] else None
        return shade_pressed(im, self.buttons, k, [(pn, 42)])

    def paste_tabbar(self, im, k):
        """The app's tab bar (Coach lit) laid on im at the bottom; drawn once per size and reused. Its buttons."""
        if getattr(self, "_tb", (None,))[0] != (k, im.mode, BAR):
            tb = Pen((BAR[2] - BAR[0] + 60, BAR[3] - BAR[1] + 40), BG, k)
            tbb = {n_: (v[0] + BAR[0] - 30, v[1] + BAR[1] - 10, v[2] + BAR[0] - 30, v[3] + BAR[1] - 10) for n_, v in
                   draw_tabbar(tb, "Coach", (30, 10, BAR[2] - BAR[0] + 30, BAR[3] - BAR[1] + 10),
                               19 if PORTRAIT else 15).items()}
            self._tb = ((k, im.mode, BAR), tb.done().convert(im.mode), tbb)
        im.paste(self._tb[1], (round((BAR[0] - 30) * k), round((BAR[1] - 10) * k)))
        return dict(self._tb[2])

    def _update_cards(self, coach, now):
        live = coach.live if coach.mode == "ll" and coach.fresh() else None
        labels = live["labels"] if live else []
        if live and live["answer"]:
            labels = [live["answer"][0]["id"]]
        for lab in labels:
            c = self.cards.setdefault(lab, {"born": now, "gone": None})
            if c["gone"] is not None:
                c.update(born=now, gone=None)
        for lab, c in list(self.cards.items()):
            if lab not in labels and c["gone"] is None:
                c["gone"] = now
            if c["gone"] is not None and now - c["gone"] > 0.7:
                del self.cards[lab]
        self.labels = labels

    def _hint(self, coach, ov, now):
        """No cube in view: corner marks on the whole picture (anywhere works) and what to show."""
        d = ov
        cw, ch = ov.size
        a = 0.35 + 0.15 * np.sin(now * 3)
        for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            x, y = cw / 2 + sx * (cw / 2 - 18), ch / 2 + sy * (ch / 2 - 18)
            d.line([(x, y), (x - sx * 40, y)], fill=rgba(ON_CAM, a), width=4)
            d.line([(x, y), (x, y - sy * 40)], fill=rgba(ON_CAM, a), width=4)
        msg = coach.guide() if coach.slots else "Hold your cube anywhere in view"
        if self.dim:
            msg = "It's quite dark: more light makes the cube much easier to read"
        f = font(17, "semi")
        w = d.textlength(msg, font=f) + 30
        d.rounded_rectangle([cw / 2 - w / 2, ch - 62, cw / 2 + w / 2, ch - 24], 19, fill=(12, 14, 19, 205))
        d.text((cw / 2, ch - 43), msg, font=f, fill=rgba(ON_CAM, 0.95), anchor="mm")

    def _overlay(self, coach, ov, now, tr, alpha):
        d = ov
        cw, ch = ov.size
        P, pitch, info = tr["pts"], tr["pitch"], tr["info"]
        u, v, c = (P[5] - P[3]) / 2, (P[7] - P[1]) / 2, P[4]  # one sticker along a row / down a column

        def quad(centre, a, b):
            return [tuple(centre + sa * a + sb * b) for sa, sb in ((-1, -1), (1, -1), (1, 1), (-1, 1))]

        answered = bool(coach.live and coach.live["answer"])
        hot = CAM_GOOD if (now - coach.flash < 0.35 or answered) else ON_CAM
        # outline and corner brackets that follow the cube's tilt
        corners = quad(c, 1.62 * u, 1.62 * v)
        d.polygon(corners, outline=rgba(hot, 0.25 * alpha), width=2)
        if answered:  # a soft pulse around the face once it's solved
            k = 1.75 + 0.12 * np.sin(now * 5)
            d.polygon(quad(c, k * u, k * v), outline=rgba(GOOD, 0.45 * alpha), width=3)
        for i in range(4):
            p0, pa, pb = np.array(corners[i]), np.array(corners[(i + 1) % 4]), np.array(corners[i - 1])
            for q in (pa, pb):
                e = (q - p0) / np.linalg.norm(q - p0) * pitch * 0.55
                d.line([tuple(p0), tuple(p0 + e)], fill=rgba(hot, alpha), width=5)
        # scan sweep, gliding across the face along its own axes
        if not answered:
            ph = (now * 0.9) % 1
            sv = -1.55 + 3.1 * ph
            a, b = tuple(c + sv * v - 1.55 * u), tuple(c + sv * v + 1.55 * u)
            for wdt, al in ((14, 0.08), (7, 0.18), (2, 0.9)):
                d.line([a, b], fill=rgba(CAM_ACCENT, al * alpha), width=wdt)
        # each sticker, marked with a tilted square in its own colour
        names = info["names"] if info else None
        top = coach.settings["top"]
        for i, (pt, col) in enumerate(zip(P, tr["colors"])):
            if not tr["known"][i]:
                continue  # hidden by a finger: don't pretend we saw it
            sq = quad(pt, 0.36 * u, 0.36 * v)
            rgb = col[::-1]
            d.polygon(sq, fill=rgba(rgb, 0.22 * alpha), outline=rgba((255, 255, 255), 0.75 * alpha), width=2)
            if info and info["kind"] == "top" and names[i] == top:
                d.polygon(quad(pt, 0.2 * u, 0.2 * v), fill=rgba(SWATCH[top], 0.9 * alpha))
        # what this side is
        if info:
            if info["kind"] == "top":
                n = sum(x == top for x in names)
                tag, tc = f"TOP   {n}/9 {top}", SWATCH.get(top, ON_CAM)
            elif info["kind"] == "bottom":
                tag, tc = f"BOTTOM   {info['name']}" + ("   cross side" if info["ok"] else "   not solid"), ON_CAM_MUTED
            else:
                tag, tc = f"SIDE   {info['name']}" + ("   F2L done" if info["ok"] else "   F2L not done"), \
                    SWATCH.get(info["name"], ON_CAM)
        else:
            tag, tc = "READING COLOURS…", ON_CAM_MUTED
        right = cw - P[:, 0].max() > 250 or P[:, 0].min() < 250  # cards go right of the cube if there's room
        if right:  # the side's label goes on the other side from the cards
            tl = min(corners, key=lambda q: q[0] + q[1])
            self._callout(d, tl, (tl[0] - 40, tl[1] - 44), tag, tc, alpha, align="right")
        else:
            tr_ = min(corners, key=lambda q: -q[0] + q[1])
            self._callout(d, tr_, (tr_[0] + 40, tr_[1] - 44), tag, tc, alpha, align="left")
        if info and info["row"]:  # bracket the last-layer row and point at it
            rc = P[info["row"]].mean(0)
            w = (P[info["row"][2]] - P[info["row"][0]]) / 2
            n = rc - c
            box = [tuple(rc + sa * 1.6 * w + sb * 0.55 * n) for sa, sb in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
            d.polygon(box, outline=rgba(CAM_ACCENT, alpha), width=3)
            tip = rc + 0.6 * n
            self._callout(d, tuple(tip), tuple(tip + n / np.linalg.norm(n) * 70), "LAST-LAYER ROW", CAM_ACCENT, alpha)
        self._case_cards(coach, d, now, P, c, pitch, alpha, answered, right)

    def _callout(self, d, anchor, elbow, text, color, alpha, align="left"):
        f = font(14, "black")
        w = d.textlength(text, font=f) + 22
        ex, ey = elbow
        x1 = ex - w if align == "right" else ex
        x1 = max(4, min(x1, d.size[0] - w - 4))
        ey = max(18, min(ey, d.size[1] - 18))
        end = (x1 + w, ey) if align == "right" else (x1, ey)
        d.line([anchor, (ex, ey), end], fill=rgba(color, 0.9 * alpha), width=2)
        d.ellipse([anchor[0] - 4, anchor[1] - 4, anchor[0] + 4, anchor[1] + 4], fill=rgba(color, alpha))
        d.rounded_rectangle([x1, ey - 15, x1 + w, ey + 15], 15, fill=(12, 14, 19, int(215 * alpha)),
                            outline=rgba(color, 0.9 * alpha), width=2)
        d.text((x1 + w / 2, ey), text, font=f, fill=rgba(ON_CAM, alpha), anchor="mm")

    def _case_cards(self, coach, d, now, P, c, pitch, alpha, answered, right):
        """The cases it could still be, as cards beside the cube with lines pointing into it."""
        if not self.cards:
            return
        cw, ch = d.size
        xs = P[:, 0]
        col_x = (xs.max() + 1.9 * pitch + 40) if right else (xs.min() - 1.9 * pitch - 40)
        live_labels = [l for l in self.labels]
        shown = live_labels[:6] if len(live_labels) <= 6 else live_labels[:5]
        extra = len(live_labels) - len(shown)
        gone = [l for l, cd in self.cards.items() if cd["gone"] is not None][:4]
        items = shown + gone + (["+%d more" % extra] if extra else [])
        big = answered
        step = 58 if big else 42
        y0 = c[1] - (len(items) - 1) * step / 2
        for i, lab in enumerate(items):
            cd = self.cards.get(lab, {"born": now - 1, "gone": None})
            a = alpha * min(1, (now - cd["born"]) / 0.25)
            if cd["gone"] is not None:
                a = alpha * max(0, 1 - (now - cd["gone"]) / 0.7)
            if a <= 0.02:
                continue
            y = max(24, min(ch - 24, y0 + i * step))
            this_big = big and cd["gone"] is None
            f = font(22 if this_big else 15, "black" if this_big else "bold")
            text = lab
            if this_big and coach.live["answer"][0].get("name"):
                text = f"{lab}   {coach.live['answer'][0]['name']}"
            pat = PATTERNS.get(lab) if not this_big else None
            w = d.textlength(text, font=f) + 26 + (30 if pat is not None else 0)
            x = col_x if right else col_x - w
            x = max(6, min(x, cw - w - 6))
            h = 46 if this_big else 32
            colr = CAM_GOOD if this_big else (ON_CAM_MUTED if cd["gone"] else ON_CAM)
            # leader line: from just outside the face, out to the card
            direction = np.array([x if right else x + w, y]) - c
            start = c + direction / np.linalg.norm(direction) * pitch * 1.9
            elbow = ((x - 18) if right else (x + w + 18), y)
            d.line([tuple(start), elbow, ((x if right else x + w), y)], fill=rgba(colr, 0.55 * a), width=2)
            d.ellipse([start[0] - 3, start[1] - 3, start[0] + 3, start[1] + 3], fill=rgba(colr, a))
            d.rounded_rectangle([x, y - h / 2, x + w, y + h / 2], h / 2, fill=(12, 14, 19, int(220 * a)),
                                outline=rgba(colr, 0.85 * a), width=2)
            tx = x + 13
            if pat is not None:  # tiny top-face picture of this OLL case
                for k in range(9):
                    r_, c_ = divmod(k, 3)
                    px, py = tx + c_ * 7, y - 10 + r_ * 7
                    d.rectangle([px, py, px + 5, py + 5], fill=rgba(SWATCH["yellow"] if pat[k] else OFF, a))
                tx += 30
            d.text((tx, y), text, font=f, fill=rgba(colr if this_big else ON_CAM, a), anchor="lm")
            if cd["gone"] is not None:
                d.line([(tx, y), (tx + d.textlength(text, font=f), y)], fill=rgba(ON_CAM_MUTED, a), width=2)
        if not big and len(live_labels) > 1:
            d.text((col_x if right else col_x - 4, y0 - step / 2 - 14), f"{len(live_labels)} POSSIBLE",
                   font=font(12, "black"), fill=rgba(ON_CAM_MUTED, alpha), anchor="la" if right else "ra")


def frame_colors(frame, det):
    """Re-read the 9 colours from the untouched frame (the search ran on a copy with the background greyed out)."""
    grid = det[1].reshape(-1, 2)
    r = max(2, int(np.linalg.norm(grid[5] - grid[3]) / 2 * 0.18))
    out = []
    for x, y in grid.astype(int):
        patch = frame[max(0, y - r): y + r, max(0, x - r): x + r]
        out.append(np.median(patch.reshape(-1, 3), axis=0) if patch.size else det[0][len(out)])
    return np.array(out)


class Camera(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.latest, self.running = None, True
        self.recent = collections.deque(maxlen=6)  # a few recent frames for "Report bad scan"
        self.dark, self.last_found, self.n = False, time.time(), 0
        self.frame, self.frame_t = None, 0.0
        self.allow_white = True  # the window turns this off while reading a last layer (white never shows)
        self.active = False  # only the Coach tab uses the camera: off, the webcam is let go (its light goes out)
        threading.Thread(target=self.detect, daemon=True).start()

    def run(self):
        cap, fails = None, 0
        while self.running:
            if not self.active:
                if cap is not None:
                    cap.release()
                    cap = None
                    self.latest, self.frame = None, None
                time.sleep(0.1)
                continue
            if cap is None:
                cap = cv2.VideoCapture(CAMERA, cv2.CAP_DSHOW)
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)  # always the newest frame, never a queue of old ones
            ok, frame = cap.read()
            if not ok:
                fails += 1
                if fails >= 10:  # camera busy or unplugged: let go and try again
                    cap.release()
                    cap, fails = None, 0
                    self.latest, self.frame = None, None
                time.sleep(0.3)
                continue
            fails = 0
            self.frame, self.frame_t = frame, time.time()  # shown straight away, without waiting for detection
        if cap is not None:
            cap.release()

    def detect(self):
        """Second thread: read the newest frame whenever the last one is done, so nothing ever queues up."""
        done, steady = 0.0, vision.Steady()
        while self.running:
            t = self.frame_t
            if t == done:
                time.sleep(0.005)
                continue
            done, frame = t, self.frame
            det = vision.find_face(frame, self.allow_white)
            if det is not None and not steady.check(det, frame, t):
                det = None  # a jump away from the cube in your hand to something less cube-like
            if det is not None:
                det = (frame_colors(frame, det), det[1], det[2], det[3])  # colours from the real picture
            self.n += 1
            if self.n % 5 == 0:
                self.recent.append((frame, det is not None))
                self.dark = float(frame[::16, ::16].mean()) < 30  # only a genuinely dark room
            if det is not None:
                self.last_found = time.time()
            self.latest = (frame, det, time.time())


def monitor_under_cursor():
    """Work area (x0, y0, x1, y1) of the screen the mouse is on: the one you clicked the taskbar on."""
    u32 = ctypes.windll.user32

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", ctypes.c_long * 4), ("rcWork", ctypes.c_long * 4),
                    ("dwFlags", ctypes.c_ulong)]
    pt = (ctypes.c_long * 2)()
    u32.GetCursorPos(pt)
    mon = u32.MonitorFromPoint(ctypes.c_int64((pt[1] << 32) | (pt[0] & 0xFFFFFFFF)), 2)
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    u32.GetMonitorInfoW(mon, ctypes.byref(mi))
    return tuple(mi.rcWork)


def cursor_on_taskbar():
    """True when the mouse is on a screen but outside its work area, i.e. on that screen's taskbar."""
    pt = (ctypes.c_long * 2)()
    ctypes.windll.user32.GetCursorPos(pt)
    x0, y0, x1, y1 = monitor_under_cursor()
    return not (x0 <= pt[0] < x1 and y0 <= pt[1] < y1)


def main():
    k32, u32 = ctypes.windll.kernel32, ctypes.windll.user32
    lock = k32.CreateMutexW(None, False, "CubeCoach.SingleInstance")
    if k32.GetLastError() == 183:  # already open: bring that window forward instead of a second copy
        # ask the open copy to come forward (it can do that properly itself), and let it take the focus
        hwnd = u32.FindWindowW("TkTopLevel", "Cube Coach")
        pid = ctypes.c_ulong()
        if hwnd:
            u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            u32.AllowSetForegroundWindow(pid.value)
        ev = k32.CreateEventW(None, False, False, "CubeCoach.Show")
        k32.SetEvent(ev)
        return
    show_event = k32.CreateEventW(None, False, False, "CubeCoach.Show")
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CubeCoach.App")  # own taskbar icon
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        ctypes.windll.ole32.CoInitializeEx(None, 2)  # single-threaded COM: the in-window video player needs it
    except (AttributeError, OSError):
        pass
    root = tk.Tk()
    root.title("Cube Coach")
    root.configure(bg="#%02x%02x%02x" % BG)
    root.geometry(f"{W}x{H}")
    root.minsize(W // 2, H // 2)
    try:
        root.iconbitmap(os.path.join(HERE, "icon.ico"))
    except tk.TclError:
        pass
    label = tk.Label(root, bd=0, bg="#%02x%02x%02x" % BG)
    label.pack(fill="both", expand=True)
    view = {"k": 1.0, "ox": 0.0, "oy": 0.0}

    def fit():
        """Scale the layout to the window, keeping its shape (bars at the sides or top if needed)."""
        w, h = label.winfo_width(), label.winfo_height()
        if w < 50 or h < 50:
            return
        k = round(min(w / W, h / H), 3)
        view.update(k=k, ox=(w - W * k) / 2, oy=(h - H * k) / 2)

    def toggle_full(force=None):
        on = not root.attributes("-fullscreen") if force is None else force
        root.attributes("-fullscreen", on)
        seen[2] = 0.0
    coach, screen, cam = Coach(), Screen(), Camera()
    cam.start()
    seen = [0.0, None, 0.0, 0.0]  # last detection time, last frame, last drawn, last frame time

    pr = coach.practice
    shown = [None]  # the timer picture on screen now, so an unchanged one isn't sent again
    sync_state = {"due": time.time() + 1, "job": None, "result": None, "last": 0.0}

    def run_effects():
        """Do what the timer tabs asked for that only the window can: text boxes, copying, beeps, syncing."""
        while pr.effects:
            ef = pr.effects.pop(0)
            if ef[0] == "ask":
                from tkinter import simpledialog
                pr.answer(ef[1], simpledialog.askstring("Cube Coach", ef[2], initialvalue=ef[3], parent=root))
            elif ef[0] == "copy":
                root.clipboard_clear()
                root.clipboard_append(ef[1])
            elif ef[0] == "beep":
                import winsound
                threading.Thread(target=winsound.Beep, args=(880 if ef[1] == 8 else 1175, 180), daemon=True).start()
            elif ef[0] == "sync":
                sync_state["due"] = time.time()
            elif ef[0] == "sync_soon":
                sync_state["due"] = time.time()  # right after every solve (it waits while the timer is live)
        seen[2] = 0.0

    def sync_tick():
        """Start a sync in the background when one is due; take in its result when it's back."""
        job = sync_state["job"]
        if job is not None and not job.is_alive():
            sync_state["job"] = None
            pr.synced(*sync_state["result"])
        token, now_ = pr.settings.get("sync_key"), time.time()
        if not token or sync_state["job"] is not None or pr.live(time.perf_counter() * 1000):
            return
        if not sync_state["due"] and now_ - sync_state["last"] > 300:
            sync_state["due"] = now_  # every 5 minutes, to pick up solves done on the phone
        if not sync_state["due"] or now_ < sync_state["due"]:
            return
        sync_state.update(due=0, last=now_)
        text, gid = pr.store.text(), pr.settings.get("gist_id")

        def work():
            import gist_sync
            try:
                g, data = gist_sync.sync(token, gid, text)
                sync_state["result"] = (g, data, None)
            except gist_sync.SyncError as err:
                sync_state["result"] = (None, None, str(err))
            except Exception as err:  # never let a sync problem touch the times
                sync_state["result"] = (None, None, f"Sync didn't work ({type(err).__name__}). Your times are safe.")
        sync_state["job"] = threading.Thread(target=work, daemon=True)
        sync_state["job"].start()

    def close():
        """Closing: send any solves still waiting (a few seconds at most), then go."""
        if pr.settings.get("sync_key") and sync_state["due"] and sync_state["job"] is None:
            try:
                import gist_sync
                gist_sync.sync(pr.settings["sync_key"], pr.settings.get("gist_id"), pr.store.text())
            except Exception:
                pass
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close)

    def key_up(e):
        if pr.tab != "Coach" or pr.timer.state == "stopped":
            pr.key_up(e.keysym.lower(), time.perf_counter() * 1000)
            seen[2] = 0.0

    def key(e):
        k = e.keysym.lower()
        if k == "f11":
            toggle_full()
            return
        if pr.tab != "Coach":
            if k == "escape" and pr.timer.state != "running" and not pr.back():
                toggle_full(False)
            else:
                pr.key_down(k, time.perf_counter() * 1000, ctrl=bool(e.state & 4), shift=bool(e.state & 1))
            run_effects()
            return
        if len(k) == 1 and k in "12345" and not coach.sheet["open"]:
            pr.act(("apptab", APP_TABS[int(k) - 1]))
        elif k == "escape" and coach.sheet.get("puzzles"):
            coach.sheet["puzzles"] = None
            screen.key = None
        elif k == "escape" and coach.sheet.get("clip") is not None:
            coach.sheet["clip"] = None
            screen.key = None
        elif k == "escape" and coach.sheet["open"]:
            coach.sheet["open"] = False
            screen.key = None
        elif k == "escape":
            toggle_full(False)
        elif k == "l":
            coach.sheet["open"] = not coach.sheet["open"]
            screen.key = None
        elif k == "r":
            coach.reset()
        elif k == "a":
            coach.toggle_advanced()
        elif k == "s":
            coach.save_to_vault()
        elif k == "v":
            coach.toggle_vault()
        elif k == "c":
            coach.toggle_calibration()
        elif k == "d":
            report()

    def report():
        """Save what the camera saw, so a bad scan can be looked at later."""
        if seen[1] is None:
            coach.note = "No camera picture to save yet."
            return
        out = os.path.join(HERE, "debug", time.strftime("%Y%m%d-%H%M%S"))
        os.makedirs(out, exist_ok=True)
        clip = list(cam.recent)  # the last couple of seconds, so the problem can be replayed exactly
        for i, (fr, found) in enumerate(clip):
            cv2.imwrite(os.path.join(out, f"frame{i:02d}.jpg"), fr, [cv2.IMWRITE_JPEG_QUALITY, 92])
        with open(os.path.join(out, "scan.json"), "w") as f:
            json.dump({"step": coach.settings.get("step"), "mode": coach.mode,
                       "found_in_frames": [found for _, found in clip],
                       "sides": [{"centre": s["centre"].tolist(), "colors": s["colors"].tolist(),
                                  "known": s["known"].tolist()} for s in coach.slots],
                       "live": coach.live and {"labels": coach.live["labels"], "best": coach.live["best"]}}, f)
        coach.note = f"Saved {len(clip)} frames to {out}. Tell Claude the folder name."

    root.bind("<Key>", key)
    root.bind("<KeyRelease>", key_up)

    def click(e):
        x, y = (e.x - view["ox"]) / view["k"], (e.y - view["oy"]) / view["k"]  # back to layout units
        if pr.tab != "Coach":
            pr.click(x, y)
            run_effects()
            return
        for name, (bx0, by0, bx1, by1) in list(screen.buttons.items()):
            if bx0 <= x <= bx1 and by0 <= y <= by1:
                screen.pressed = (name, time.time() + 0.15)
                if name[0] == "apptab":
                    pr.act(name)
                    run_effects()
                elif name == "reset":
                    coach.reset()
                elif name == "debug":
                    report()
                elif name == "calib":
                    coach.toggle_calibration()
                elif name == "sheet":
                    coach.sheet["open"] = not coach.sheet["open"]
                    screen.key = None
                elif name[0] == "tab":
                    coach.sheet.update(tab=name[1], scroll=0)
                elif name[0] == "jump":
                    coach.sheet["scroll"] = name[1]
                elif name[0] == "master":
                    coach.toggle_mastered(SHEET[name[1]])
                elif name[0] == "clip":
                    coach.sheet.update(clip=name[1], clip_error=None)
                elif name == "clipclose":
                    coach.sheet["clip"] = None
                elif name[0] == "puzzles":
                    coach.sheet["puzzles"] = name[1]
                elif name == "puzzleclose":
                    coach.sheet["puzzles"] = None
                elif name == "full":
                    toggle_full()
                else:
                    coach.set_step(name[1])
                seen[2] = 0.0
                return
        for name, (bx0, by0, bx1, by1) in ([] if coach.sheet["open"] else list(coach.buttons.items())):
            z = PANEL_ZOOM  # the panel is drawn zoomed: its buttons are in its own units
            if PX + bx0 * z <= x <= PX + bx1 * z and PY + by0 * z <= y <= PY + by1 * z:
                if name == "adv":
                    coach.toggle_advanced()
                elif name == "vault":
                    coach.toggle_vault()
                elif name == "save":
                    coach.save_to_vault()
                elif name[0] == "del":
                    coach.delete_from_vault(name[1])
                seen[2] = 0.0
                break

    def wheel(e):
        if pr.tab != "Coach":
            pr.scroll(-e.delta / 120 * 96)
            return
        if coach.sheet["open"] and (coach.sheet.get("clip") is not None or coach.sheet.get("puzzles")):
            return
        if coach.sheet["open"]:
            coach.sheet["scroll"] = max(0, min(coach.sheet["max"], coach.sheet["scroll"] - e.delta / 120 * 90 / SHEET_ZOOM))
            seen[2] = 0.0
            return
        if coach.vault_open and coach.vault:
            coach.vault_scroll = max(0, min(len(coach.vault) - 1, coach.vault_scroll + (1 if e.delta < 0 else -1)))
            seen[2] = 0.0

    label.bind("<Button-1>", click)

    def double_click(e):
        """Double-click the scramble for a new one."""
        x, y = (e.x - view["ox"]) / view["k"], (e.y - view["oy"]) / view["k"]
        if pr.tab == "Timer" and pr.hit(x, y) == "scramble":
            pr.act("newscr")
            seen[2] = 0.0

    label.bind("<Double-Button-1>", double_click)
    root.bind("<MouseWheel>", wheel)

    def come_forward():
        """Someone clicked the taskbar icon while we're open: show this window, on that screen, in front."""
        u32 = ctypes.windll.user32
        top = u32.GetParent(root.winfo_id()) or root.winfo_id()
        x0, y0, x1, y1 = monitor_under_cursor()
        u32.ShowWindow(top, 9)  # un-minimise
        r = (ctypes.c_long * 4)()
        u32.GetWindowRect(top, r)
        cx, cy = (r[0] + r[2]) // 2, (r[1] + r[3]) // 2
        if not (x0 <= cx < x1 and y0 <= cy < y1):  # it's on another screen: move it to this one, full size
            u32.SetWindowPos(top, 0, x0 + 40, y0 + 40, x1 - x0 - 80, y1 - y0 - 80, 0x0004)
            u32.ShowWindow(top, 3)
        u32.BringWindowToTop(top)
        u32.SetForegroundWindow(top)
        root.focus_force()

    was_front = [True]

    def loop():
        if ctypes.windll.kernel32.WaitForSingleObject(show_event, 0) == 0:
            come_forward()
        u32 = ctypes.windll.user32
        front = u32.GetForegroundWindow() == (u32.GetParent(root.winfo_id()) or root.winfo_id())
        if front and not was_front[0] and cursor_on_taskbar():  # taskbar click brought us forward: come to that screen
            come_forward()
        was_front[0] = front
        now = time.time()
        sync_tick()
        cam.active = pr.tab == "Coach" and not coach.sheet["open"]  # the camera screen only, not the Algorithms
        if pr.tab != "Coach":  # the timer tabs: redraw often while the timer is live, gently otherwise
            tms = time.perf_counter() * 1000
            live = pr.live(tms)
            if live or now - seen[2] > 0.05:
                seen[2] = now
                fit()
                im = screen.compose(coach, None, None, now, view["k"], t=tms)
                if pr.effects:
                    run_effects()
                if im is not shown[0]:
                    shown[0] = im
                    photo = ImageTk.PhotoImage(im)
                    label.configure(image=photo)
                    label.image = photo
            clip_player()
            root.after(4 if live else 30, loop)
            return
        latest = cam.latest
        det = None
        if latest:
            _, det, t = latest
            if t != seen[0]:
                seen[0] = t
                coach.see(det, now)
        frame = cam.frame
        new = frame is not None and cam.frame_t != seen[3]
        if new:
            seen[1], seen[3] = frame, cam.frame_t
        coach.tick(now)
        cam.allow_white = coach.calibrating or coach.settings.get("step") == "F2L" or             (coach.mode == "full" and coach.settings.get("step") == "Auto")  # OLL/PLL: never look for white
        if not new and frame is not None and now - seen[2] < 0.25:  # nothing new to show
            root.after(8, loop)
            return
        seen[2] = now
        fit()
        screen.dim = cam.dark and now - cam.last_found > 3
        im = screen.compose(coach, frame, det, now, view["k"])
        if im is not shown[0]:  # the Algorithms sheet is the same picture until something changes
            shown[0] = im
            photo = ImageTk.PhotoImage(im)
            label.configure(image=photo)
            label.image = photo
        clip_player()
        root.after(16 if coach.sheet["open"] else 8, loop)

    player = {"pane": None, "playing": None, "box": None}
    demo = os.environ.get("CUBECOACH_DEMO_CLIP")  # testing: open the sheet on this case's video at start
    if demo:
        coach.sheet.update(open=True, tab="PLL", clip=next(i for i, e in enumerate(SHEET) if e["name"] == demo))

    def clip_player():
        """The finger-trick video: an embedded browser laid over the clip view, only while it's open."""
        clip = coach.sheet.get("clip") if coach.sheet["open"] else None
        if clip is None:
            if player["playing"] is not None and player["pane"]:
                player["pane"].stop()
            player["playing"] = player["box"] = None
            return
        k, ox, oy = view["k"], view["ox"], view["oy"]
        box = tuple(round(v) for v in (ox + coach.sheet["video_box"][0] * k, oy + coach.sheet["video_box"][1] * k,
                                       ox + coach.sheet["video_box"][2] * k, oy + coach.sheet["video_box"][3] * k))
        if player["playing"] == clip and player["box"] == box:
            return
        if player["pane"] is None:
            try:
                import videopane
                player["pane"] = videopane.VideoPane(root)
            except Exception as err:  # no WebView2 on this PC: say so rather than crash
                coach.sheet["clip_error"] = f"Couldn't start the video player ({type(err).__name__})."
                player["playing"] = clip
                return
        v = SHEET[clip]["video"]
        if player["playing"] == clip:
            player["pane"].frame.place(x=box[0], y=box[1], width=box[2] - box[0], height=box[3] - box[1])
        else:
            player["pane"].play(v["id"], v["start"], box)
        player["playing"], player["box"] = clip, box

    # Open on the screen you clicked from, and when the taskbar brings us forward on another screen, follow you there.
    root.update()
    come_forward()
    loop()
    root.mainloop()
    cam.running = False


if __name__ == "__main__":
    try:
        main()
    except Exception:  # pythonw has no console: leave a note instead of vanishing
        import traceback
        with open(os.path.join(HERE, "error.log"), "w", encoding="utf-8") as f:
            traceback.print_exc(file=f)
        ctypes.windll.user32.MessageBoxW(0, f"Cube Coach hit a problem. Details: {HERE}\\error.log", "Cube Coach", 0x10)
