"""Cube Coach: turn your cube in front of the webcam and it tells you the OLL or PLL algorithm to do.

Keys: A advanced on/off, R start over, D save what the camera saw (for fixing colour trouble), Esc quit.
"""
import collections, ctypes, functools, json, os, threading, time, tkinter as tk

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageTk

import cfop, vision

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS = os.path.join(HERE, "settings.json")
CAMERA = 0           # try 1 if the wrong camera opens
STEADY = 2           # matching frames in a row before a side counts (about 1/15 s)
W, H = 1800, 906
CAM_BOX = (24, 80, 1376, 840)      # camera card, 1352 x 760: the same shape as the webcam, so nothing is cut off
PX, PY, PW, PH = 1396, 24, 380, 858  # right panel: 24 px from the right edge, like the left

# Style (from UI/UX Pro Max): dark slate, chunky rounded shapes, one indigo accent that is no cube colour,
# green only for "done". Every text colour clears WCAG 4.5:1 on BG, CARD and CARD2 (measured 2026-12-09).
BG, CARD, CARD2 = (15, 23, 42), (27, 35, 54), (42, 52, 73)
LINE = (51, 65, 85)  # the thin edge round each card
TEXT, MUTED, FAINT = (248, 250, 252), (182, 194, 212), (148, 163, 184)
GOOD, WARN, ACCENT = (34, 197, 94), (245, 158, 11), (142, 154, 251)
SWATCH = {"white": (244, 244, 238), "yellow": (255, 212, 0), "red": (234, 48, 58),
          "orange": (255, 136, 16), "green": (20, 188, 98), "blue": (38, 110, 255)}
OFF = (56, 68, 92)  # a sticker that isn't the top colour, in OLL pictures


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
def rounded_mask(size, radius, scale=3):
    m = Image.new("L", (size[0] * scale, size[1] * scale), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, m.width - 1, m.height - 1], radius * scale, fill=255)
    return m.resize(size, Image.LANCZOS)


@functools.lru_cache(4)
def cam_mask(size, k):
    return rounded_mask(size, round(26 * k))


class Pen:
    """Draws at twice the final size and shrinks, so rounded shapes and text come out smooth at any window size.
    Everything is given in layout units; k is how many screen pixels one unit is."""

    def __init__(self, size, bg, k=1.0):
        self.k, self.S, self.size = k, 2 * k, size
        self.im = Image.new("RGB", (round(size[0] * self.S), round(size[1] * self.S)), bg)
        self.d = ImageDraw.Draw(self.im)

    def _w(self, width):
        return max(1, round(width * self.S))

    def box(self, b, r, fill, outline=None, width=1):
        r = min(r * 1.2, (b[2] - b[0]) / 2, (b[3] - b[1]) / 2)  # chunkier, softer corners everywhere
        if outline is None and fill == CARD and b[3] - b[1] > 40:  # cards get a thin edge so they lift off the ground
            outline, width = LINE, 1.5
        self.d.rounded_rectangle([v * self.S for v in b], round(r * self.S), fill=fill, outline=outline,
                                 width=self._w(width))

    def dot(self, x, y, r, fill, outline=None, width=1):
        self.d.ellipse([(x - r) * self.S, (y - r) * self.S, (x + r) * self.S, (y + r) * self.S], fill=fill,
                       outline=outline, width=self._w(width))

    def text(self, xy, s, size, weight="regular", fill=TEXT, anchor="la"):
        self.d.text((xy[0] * self.S, xy[1] * self.S), s, font=font(round(size * self.S), weight), fill=fill,
                    anchor=anchor)

    def width(self, s, size, weight="regular"):
        return self.d.textlength(s, font=font(round(size * self.S), weight)) / self.S

    def poly(self, pts, fill):
        self.d.polygon([(x * self.S, y * self.S) for x, y in pts], fill=fill)

    def line(self, pts, fill, width):
        self.d.line([(x * self.S, y * self.S) for x, y in pts], fill=fill, width=self._w(width), joint="curve")

    def done(self):
        return self.im.resize((round(self.size[0] * self.k), round(self.size[1] * self.k)), Image.LANCZOS)


_scaled_fonts = {}


class SDraw:
    """ImageDraw that takes layout units and draws them k times bigger (fonts and line widths too)."""

    def __init__(self, img, k, size):
        self.d, self.k, self.size = ImageDraw.Draw(img), k, size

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
        self.d.rounded_rectangle(self._xy(box), round(radius * self.k), **self._kw(kw))

    def ellipse(self, box, **kw):
        self.d.ellipse(self._xy(box), **self._kw(kw))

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


def wrap(p, words, size, weight, maxw):
    lines, cur = [], ""
    for w in words.split():
        if cur and p.width(cur + " " + w, size, weight) > maxw:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    return lines + [cur] if cur else lines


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
    p.text((6, 44), "Turn the cube in front", 15, fill=MUTED)
    p.text((6, 63), "of the camera", 15, fill=MUTED)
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
    cols = 4 if tab != "F2L" else 5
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


def _card_rows(items, tab, cols, w, gap, probe, cards, y):
    if True:
        for r0 in range(0, len(items), cols):
            row, hmax = items[r0:r0 + cols], 0
            for j, e in enumerate(row):
                pic = 132 if tab == "F2L" else 98
                lines = wrap(probe, e["alg"], 17, "semi", w - pic - 48) + ([f"then {e['auf']}"] if e.get("auf") else [])
                h = max(pic + 28, 58 + 24 * len(lines))
                cards.append([e, j * (w + gap), y, w, h, lines])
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
            pw_ = p.width("Watch", 13, "bold") + 40
            bx0, cy_ = x + w - 14 - pw_, y + h - 25
            p.box((bx0, y + h - 38, x + w - 14, y + h - 12), 13, CARD2)
            p.poly([(bx0 + 12, cy_ - 5), (bx0 + 12, cy_ + 5), (bx0 + 20, cy_)], ACCENT)
            p.text((bx0 + 26, cy_), "Watch", 13, "bold", ACCENT, "lm")
        if tab == "F2L":
            pw, _ = sheet_iso(p, e, x + 16, y + 14)
        else:
            pw = sheet_top(p, e, x + 16, y + 14)
        tx = x + 16 + pw + 18
        p.text((tx, y + 16), e["name"], 19, "black")
        if e.get("odds"):
            p.text((x + w - 26 - CHECK, y + 18), f"1 in {e['odds']}", 13, "bold", MUTED, "ra")
        for j, line in enumerate(lines):
            p.text((tx, y + 48 + j * 24), line, 17, "semi", MUTED if line.startswith("then ") else TEXT)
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


def draw_sheet(coach, k):
    """The algorithm sheet: fills the window; returns the picture and its clickable areas."""
    tab = coach.sheet["tab"]
    mastered = frozenset(n.split("|", 1)[1] for n in coach.settings.get("mastered", []) if n.startswith(tab + "|"))
    page, heads, total, cards, pills = sheet_page(tab, k, mastered)
    view_h = H - SHEET_HEAD - 16
    coach.sheet["max"] = max(0, total - view_h)
    coach.sheet["scroll"] = max(0, min(coach.sheet["scroll"], coach.sheet["max"]))
    im = Image.new("RGB", (round(W * k), round(H * k)), BG)
    top = round(coach.sheet["scroll"] * k)
    im.paste(page.crop((0, top, page.width, min(page.height, top + round(view_h * k)))),
             (round(24 * k), round(SHEET_HEAD * k)))
    head = Pen((W, SHEET_HEAD), BG, k)
    buttons = {}
    head.text((24, 14), "Algorithms", 34, "black")
    lvl = next((e.get("level") for e in SHEET if e["tab"] == tab and e.get("level")), "")
    head.text((26 + head.width("Algorithms", 34, "black") + 14, 32),
              f"{tab}: {lvl}.   Most common cases first.   Algorithms from cube.academy, every one checked.",
              15, "semi", MUTED)
    x = 24
    for t in SHEET_TABS:
        w = head.width(t, 16, "bold") + 34
        on = t == tab
        head.box((x, 64, x + w, 100), 18, ACCENT if on else CARD)
        head.text((x + w / 2, 82), t, 16, "bold", BG if on else TEXT, "mm")
        buttons[("tab", t)] = (x, 64, x + w, 100)
        x += w + 8
    x += 18
    head.text((x, 82), "Jump to", 14, "semi", FAINT, "lm")
    x += head.width("Jump to", 14, "semi") + 10
    yy = 64
    for sec, y in heads:
        w = head.width(sec.replace("  ·  ", "   "), 13, "semi") + 22
        if x + w > W - 24:
            x, yy = x - 0, yy  # out of room: the rest are reached by scrolling
            break
        head.box((x, yy + 6, x + w, yy + 30), 12, CARD2)
        head.text((x + w / 2, yy + 18), sec.replace("  ·  ", "   "), 13, "semi", MUTED, "mm")
        buttons[("jump", y)] = (x, yy + 6, x + w, yy + 30)
        x += w + 6
    cw = head.width("Close  Esc", 15, "bold") + 32
    head.box((W - 24 - cw, 16, W - 24, 52), 18, CARD2)
    head.text((W - 24 - cw / 2, 34), "Close  Esc", 15, "bold", TEXT, "mm")
    buttons["sheet"] = (W - 24 - cw, 16, W - 24, 52)
    if coach.sheet["max"]:
        frac = coach.sheet["scroll"] / coach.sheet["max"]
        th = max(40, view_h * view_h / total)
        ty = SHEET_HEAD + (view_h - th) * frac
    im.paste(head.done(), (0, 0))
    if coach.sheet["max"]:
        d = SDraw(im, k, (W, H))
        d.rounded_rectangle([W - 14, ty, W - 8, ty + th], 3, fill=CARD2)
    for e, x, y, w, h in cards:
        y0 = y - coach.sheet["scroll"] + SHEET_HEAD
        cx0, cy0, cx1, cy1 = check_rect(24 + x, y0, w)
        if cy0 >= SHEET_HEAD and cy1 <= H:  # the tick box comes first so a click on it doesn't open the video
            buttons[("master", SHEET.index(e))] = (cx0 - 6, cy0 - 6, cx1 + 6, cy1 + 6)
    for e, x, y, w, h in cards:
        y0 = y - coach.sheet["scroll"] + SHEET_HEAD
        if e.get("video") and y0 + h > SHEET_HEAD and y0 < H:
            buttons[("clip", SHEET.index(e))] = (24 + x, max(SHEET_HEAD, y0), 24 + x + w, min(H, y0 + h))
    for key, x0, y0, x1, y1 in pills:
        y0, y1 = y0 - coach.sheet["scroll"] + SHEET_HEAD, y1 - coach.sheet["scroll"] + SHEET_HEAD
        if y0 >= SHEET_HEAD and y1 <= H:
            buttons[("puzzles", key)] = (24 + x0, y0, 24 + x1, y1)
    if coach.sheet.get("puzzles"):
        return draw_puzzles(im, coach.sheet["puzzles"], k)
    clip = coach.sheet.get("clip")
    if clip is not None:
        e = SHEET[clip]
        im = Image.blend(im, Image.new("RGB", im.size, BG), 0.82)
        mw, vh = 1240, 1240 * 9 / 16 * 0.86
        vw = vh * 16 / 9
        mx, my = (W - mw) / 2, 40
        mh = 120 + vh + 24
        m = Pen((mw, mh), CARD, k)
        m.text((28, 24), e["name"], 28, "black")
        m.text((30 + m.width(e["name"], 28, "black") + 14, 36), f"{e['tab']}   finger tricks from cube.academy",
               14, "semi", MUTED)
        m.text((28, 70), e["alg"] + (f"   then {e['auf']}" if e.get("auf") else ""), 20, "bold", TEXT)
        bw = m.width("Back  Esc", 15, "bold") + 32
        m.box((mw - 24 - bw, 22, mw - 24, 58), 18, CARD2)
        m.text((mw - 24 - bw / 2, 40), "Back  Esc", 15, "bold", TEXT, "mm")
        m.box(((mw - vw) / 2, 116, (mw + vw) / 2, 116 + vh), 14, BG)
        if coach.sheet.get("clip_error"):
            m.text((mw / 2, 116 + vh / 2), coach.sheet["clip_error"], 16, "semi", WARN, "mm")
        mask = Image.new("L", (round(mw * k), round(mh * k)), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, mask.width - 1, mask.height - 1], round(24 * k), fill=255)
        im.paste(m.done(), (round(mx * k), round(my * k)), mask)
        buttons = {"clipclose": (mx + mw - 24 - bw, my + 22, mx + mw - 24, my + 58)}
        coach.sheet["video_box"] = (mx + (mw - vw) / 2, my + 116, mx + (mw + vw) / 2, my + 116 + vh)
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


class Screen:
    def __init__(self):
        self.base, self.key = None, None
        self.buttons = {}   # clickable areas under the camera, in window coordinates
        self.dim = False    # set by the window when the picture is dark and nothing has been found lately
        self.track = None   # last face position on screen, kept briefly so the overlay doesn't flicker
        self.cards = {}     # case name -> {"born", "gone"} for fading cases in and out

    def compose(self, coach, frame, det, now, k=1.0, web=False):
        """web: the phone version shows the live camera itself under this picture, so the camera card is left
        see-through (only the overlay is drawn there)."""
        if coach.sheet["open"]:
            key = ("sheet", coach.sheet["tab"], coach.sheet["scroll"], k, coach.sheet.get("clip"), coach.sheet.get("puzzles"),
                   len(coach.settings.get("mastered", [])), coach.panel_rev,
                   coach.sheet.get("clip_error"))
            if key != self.key:
                self.key = key
                self.base, self.buttons = draw_sheet(coach, k)
            return self.base
        key = (coach.result and coach.result["version"], coach.note, coach.settings.get("advanced"), coach.guide(),
               coach.panel_rev, coach.vault_open, coach.vault_scroll, k)
        if key != self.key:
            self.key = key
            self.base = Image.new("RGBA" if web else "RGB", (round(W * k), round(H * k)), BG)
            self.base.paste(draw_panel(coach, k), (round(PX * k), round(PY * k)))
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
        pill(d, x, y, f"STEP  {coach.step()}", 14, ACCENT, BG, "black")
        # step picker and buttons for every keyboard shortcut
        self.buttons = {}
        yr = CAM_BOX[3] + 14
        d.text((CAM_BOX[0] + 4, yr + 18), "Step", font=font(15, "bold"), fill=MUTED, anchor="lm")
        sx, sh = CAM_BOX[0] + 52, 36
        pinned = coach.settings.get("step", "Auto")
        steps = (("Auto", "Auto", 64), ("F2L", "First layers", 120), ("LL", "Last layer", 110))
        d.rounded_rectangle([sx, yr, sx + sum(w for *_, w in steps), yr + sh], 18, fill=CARD)
        for name, label, sw in steps:
            box = (sx, yr, sx + sw, yr + sh)
            sx += sw
            if name == pinned:
                d.rounded_rectangle([box[0] + 3, yr + 3, box[2] - 3, yr + sh - 3], 15, fill=ACCENT)
            d.text(((box[0] + box[2]) / 2, yr + sh / 2), label, font=font(15, "bold"),
                   fill=BG if name == pinned else TEXT, anchor="mm")
            self.buttons[("step", name)] = box
        bx = CAM_BOX[2]
        for key_, label in (("debug", "Report bad scan  D"), ("reset", "Start over  R"), ("full", "Full screen  F11"),
                            ("calib", "Stop calibrating" if coach.calibrating else "Calibrate  C"),
                            ("sheet", "Algorithms  L")):
            w = d.textlength(label, font=font(14, "semi")) + 28
            box = (bx - w, yr, bx, yr + sh)
            d.rounded_rectangle(box, 18, fill=CARD)
            d.text(((box[0] + box[2]) / 2, yr + sh / 2), label, font=font(14, "semi"), fill=TEXT, anchor="mm")
            self.buttons[key_] = box
            bx -= w + 10
        # top band: what to do next, and which sides have been seen
        fresh = coach.fresh()
        answered = bool(coach.live and coach.live["answer"])
        msg = coach.guide()
        if answered and coach.result and coach.result.get("case"):
            msg = f"{coach.result['case']['id']}: the algorithm is on the right"
        f = font(20, "bold")
        while d.textlength(msg, font=f) > 590 and f.size > 14:
            f = font(f.size - 1, "bold")
        d.text((CAM_BOX[0] + 4, 52), msg, font=f, fill=GOOD if answered else TEXT, anchor="lm")
        if coach.mode == "full":
            text = f"{len(fresh)}/6 sides"
        elif coach.settings.get("step") == "PLL":
            text = f"{coach.seen_sides} side{'s' if coach.seen_sides != 1 else ''}"
        else:
            text = f"Top {'seen' if coach.seen_top else 'not yet'}   {coach.seen_sides} side{'s' if coach.seen_sides != 1 else ''}"
        dots_x = CAM_BOX[2] - 6 * 30 + 15
        d.text((dots_x - 22, 52), text, font=font(14, "semi"), fill=MUTED, anchor="rm")
        for i in range(6):
            cx = dots_x + i * 30
            if i < len(fresh):
                nm = coach.named[i][1] if i < len(coach.named) else None
            if coach.calibrating:  # show progress through the six sides
                nm = vision.name_slots(coach.cal)[i] if i < len(coach.cal) else None
                col = SWATCH.get(nm, FAINT)
            if coach.calibrating or i < len(fresh):
                col = SWATCH.get(nm, FAINT)  # one of the six cube colours, never the camera's shade
                d.ellipse([cx - 10, 42, cx + 10, 62], fill=col, outline=(255, 255, 255), width=2)
            else:
                d.ellipse([cx - 10, 42, cx + 10, 62], outline=FAINT, width=2)
        return im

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
            d.line([(x, y), (x - sx * 40, y)], fill=rgba(TEXT, a), width=4)
            d.line([(x, y), (x, y - sy * 40)], fill=rgba(TEXT, a), width=4)
        msg = coach.guide() if coach.slots else "Hold your cube anywhere in view"
        if self.dim:
            msg = "It's quite dark: more light makes the cube much easier to read"
        f = font(17, "semi")
        w = d.textlength(msg, font=f) + 30
        d.rounded_rectangle([cw / 2 - w / 2, ch - 62, cw / 2 + w / 2, ch - 24], 19, fill=(12, 14, 19, 205))
        d.text((cw / 2, ch - 43), msg, font=f, fill=rgba(TEXT, 0.95), anchor="mm")

    def _overlay(self, coach, ov, now, tr, alpha):
        d = ov
        cw, ch = ov.size
        P, pitch, info = tr["pts"], tr["pitch"], tr["info"]
        u, v, c = (P[5] - P[3]) / 2, (P[7] - P[1]) / 2, P[4]  # one sticker along a row / down a column

        def quad(centre, a, b):
            return [tuple(centre + sa * a + sb * b) for sa, sb in ((-1, -1), (1, -1), (1, 1), (-1, 1))]

        answered = bool(coach.live and coach.live["answer"])
        hot = GOOD if (now - coach.flash < 0.35 or answered) else TEXT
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
                d.line([a, b], fill=rgba(ACCENT, al * alpha), width=wdt)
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
                tag, tc = f"TOP   {n}/9 {top}", SWATCH.get(top, TEXT)
            elif info["kind"] == "bottom":
                tag, tc = f"BOTTOM   {info['name']}" + ("   cross side" if info["ok"] else "   not solid"), MUTED
            else:
                tag, tc = f"SIDE   {info['name']}" + ("   F2L done" if info["ok"] else "   F2L not done"), \
                    SWATCH.get(info["name"], TEXT)
        else:
            tag, tc = "READING COLOURS…", MUTED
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
            d.polygon(box, outline=rgba(ACCENT, alpha), width=3)
            tip = rc + 0.6 * n
            self._callout(d, tuple(tip), tuple(tip + n / np.linalg.norm(n) * 70), "LAST-LAYER ROW", ACCENT, alpha)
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
        d.text((x1 + w / 2, ey), text, font=f, fill=rgba(TEXT, alpha), anchor="mm")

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
            colr = GOOD if this_big else (MUTED if cd["gone"] else TEXT)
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
            d.text((tx, y), text, font=f, fill=rgba(colr if this_big else TEXT, a), anchor="lm")
            if cd["gone"] is not None:
                d.line([(tx, y), (tx + d.textlength(text, font=f), y)], fill=rgba(MUTED, a), width=2)
        if not big and len(live_labels) > 1:
            d.text((col_x if right else col_x - 4, y0 - step / 2 - 14), f"{len(live_labels)} POSSIBLE",
                   font=font(12, "black"), fill=rgba(MUTED, alpha), anchor="la" if right else "ra")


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
        threading.Thread(target=self.detect, daemon=True).start()

    def run(self):
        cap, fails = None, 0
        while self.running:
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

    def key(e):
        k = e.keysym.lower()
        if k == "f11":
            toggle_full()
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

    def click(e):
        x, y = (e.x - view["ox"]) / view["k"], (e.y - view["oy"]) / view["k"]  # back to layout units
        for name, (bx0, by0, bx1, by1) in list(screen.buttons.items()):
            if bx0 <= x <= bx1 and by0 <= y <= by1:
                if name == "reset":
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
            if PX + bx0 <= x <= PX + bx1 and PY + by0 <= y <= PY + by1:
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
        if coach.sheet["open"] and (coach.sheet.get("clip") is not None or coach.sheet.get("puzzles")):
            return
        if coach.sheet["open"]:
            coach.sheet["scroll"] = max(0, min(coach.sheet["max"], coach.sheet["scroll"] - e.delta / 120 * 90))
            seen[2] = 0.0
            return
        if coach.vault_open and coach.vault:
            coach.vault_scroll = max(0, min(len(coach.vault) - 1, coach.vault_scroll + (1 if e.delta < 0 else -1)))
            seen[2] = 0.0

    label.bind("<Button-1>", click)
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
        photo = ImageTk.PhotoImage(screen.compose(coach, frame, det, now, view["k"]))
        label.configure(image=photo)
        label.image = photo
        clip_player()
        root.after(8, loop)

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
