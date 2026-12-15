"""Seeing the cube: find one side anywhere in a webcam frame, and sort sticker colours into the six cube colours."""
import itertools

import math

import cv2
import numpy as np

cv2.setNumThreads(2)  # the pictures are small: more threads only cost CPU switching between them

USE_V1, USE_NEW = False, True  # the two searches (switches for testing)
JUNCTION_BONUS = 0.0  # how much a face found by its four inner junctions is preferred
CALIB = None   # the user's own cube colours, learned by Calibrate: {name: BGR}; anything else is ignored
CAL_TOL = 35   # how close (in colour terms) a square must be to one of those colours
MONO = "gaps"  # one-colour sides: "gaps" = only with every sticker outlined; "strict" = never; "off" = always
WORK = 640          # frames are searched at this width (smaller = faster, bigger = sees a cube farther away)
MIN_HITS = 6        # stickers of the 3x3 that must be found before we trust a side
LIGHT_WEIGHT = 0.2  # how much brightness counts next to colour when sorting (shadows change brightness)
REFERENCE = {"white": (225, 225, 225), "yellow": (40, 210, 230), "red": (45, 40, 190),
             "orange": (30, 120, 245), "green": (70, 175, 40), "blue": (180, 90, 20)}  # BGR, typical webcam


def _squares(contours, side, grow, first_id=0, split=True):
    """Sticker centres and sizes from the filled blobs in a 0/255 mask. Stickers of the same colour often run
    together with no line between them, so strips of 2 or 3 and 2x3 blocks are split back into stickers."""
    out = []
    for blob, c in enumerate(contours, first_id):
        area = cv2.contourArea(c)
        if not (side / 110) ** 2 < area < (side / (2.2 if split else 4)) ** 2:
            continue
        (x, y), (w, h), ang = cv2.minAreaRect(c)
        if area / (w * h) < (0.78 if split else 0.75):
            continue
        r = max(w, h) / min(w, h)
        if not split and r > 1 / 0.6:
            continue
        n_long, n_short = (1, 1) if r < 1.3 or not split else (3, 2) if r < 1.75 else (2, 1) if r < 2.4 else (3, 1) if r < 3.6 else (0, 0)
        if not n_long:
            continue
        unit = min(w, h) / n_short
        if n_long == 1 and unit > side / 4:
            continue
        a = np.radians(ang)
        ax = np.array([np.cos(a), np.sin(a)])
        ay = np.array([-np.sin(a), np.cos(a)])
        long_v, short_v = (ax * w, ay * h) if w >= h else (ay * h, ax * w)
        for i in range(n_long):
            for j in range(n_short):
                p = np.array([x, y]) + ((i + 0.5) / n_long - 0.5) * long_v + ((j + 0.5) / n_short - 0.5) * short_v
                out.append((p[0], p[1], unit + grow, n_long > 1, blob))
    return out


def _cube_coloured(bgr):
    """A colour a sticker could be: strongly coloured, or bright and greyish (white). Not dark, not dull grey."""
    hsv = cv2.cvtColor(np.uint8(np.clip(bgr, 0, 255)).reshape(-1, 1, 3), cv2.COLOR_BGR2HSV).reshape(-1, 3)
    return ((hsv[:, 1] > 80) & (hsv[:, 2] > 60)) | ((hsv[:, 1] <= 80) & (hsv[:, 2] > 105))


def _junction_grids(gray, side, limit=25):
    """Every cube face has 4 dark spots inside it where four pieces meet (the gaps on stickered cubes, the little
    dark stars on stickerless ones), sitting in a square one piece apart. Find such squares; each gives the 9
    piece centres directly. Returns a list of 9x2 point arrays (in the searched picture's pixels)."""
    closed = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15)))
    dark = (closed.astype(np.int16) - gray) > np.maximum(14, 0.12 * closed)
    # where dark lines cross: a seam is dark one way, a junction both ways, so it has the most darkness around it
    dens = cv2.boxFilter(dark.astype(np.float32), -1, (13, 13))
    peak = (dens >= cv2.dilate(dens, np.ones((15, 15), np.uint8))) & (dens > 0.3)
    ys, xs = np.nonzero(peak)
    if len(xs) < 4:
        return []
    order = np.argsort(-dens[ys, xs])
    # one point per dark star: up close a star shows as several dark spots. A coarse grid of cells one spacing wide
    # means each spot is only checked against kept spots in the 9 cells round it (the same result, far fewer checks).
    r2, cell = (side / 30) ** 2, max(1.0, side / 30)
    J, cells = [], {}
    for x, y in zip(xs[order].tolist(), ys[order].tolist()):
        cx, cy = int(x // cell), int(y // cell)
        if all((x - a) ** 2 + (y - b) ** 2 > r2 for gx in (cx - 1, cx, cx + 1) for gy in (cy - 1, cy, cy + 1)
               for a, b in cells.get((gx, gy), ())):
            J.append((x, y))
            cells.setdefault((cx, cy), []).append((x, y))
            if len(J) >= 160:
                break
    if len(J) < 4:
        return []
    J = np.array(J, np.float32)
    d = np.linalg.norm(J[:, None] - J[None], axis=2)
    quads = []
    ref = np.float32([[-0.5, -0.5], [0.5, -0.5], [-0.5, 0.5], [0.5, 0.5]])
    ks = np.float32([[c, r] for r in (-1, 0, 1) for c in (-1, 0, 1)])
    Jx, Jy = J[:, 0].astype(np.float64), J[:, 1].astype(np.float64)
    P = J.tolist()  # plain floats: the small sums below are much quicker without numpy
    for i in range(len(J)):
        cand = np.flatnonzero((d[i] > side / 40) & (d[i] < side / 2.5))
        near = cand[np.argsort(d[i][cand])][:6].tolist()  # a face's junctions are each other's nearest neighbours
        xi, yi = P[i]
        vec = {a: (P[a][0] - xi, P[a][1] - yi) for a in near}
        lens = {a: math.hypot(*vec[a]) for a in near}
        for a in near:
            ux, uy = vec[a]
            lu = lens[a]
            for b in near:
                if b == a:
                    continue
                vx, vy = vec[b]
                lv = lens[b]
                dot = ux * vx + uy * vy
                if not 0.7 < lu / lv < 1.43 or abs(dot) > 0.35 * lu * lv or ux * vy - uy * vx <= 0:
                    continue  # one piece apart both ways, roughly square, and v clockwise from u (never mirrored)
                fx, fy = xi + ux + vx, yi + uy + vy
                dd = (Jx - fx) ** 2 + (Jy - fy) ** 2
                k = int(dd.argmin())
                miss = math.sqrt(dd[k]) / ((lu + lv) / 2)
                if miss > 0.2:
                    continue
                badness = abs(math.log(lu / lv)) + abs(dot) / (lu * lv) + miss
                quads.append((badness, np.float32([J[i], J[a], J[b], J[k]])))
    quads.sort(key=lambda q: q[0])
    out, centres = [], []
    for _, quad in quads:
        c = quad.mean(0)
        if any(np.linalg.norm(c - q) < 8 for q in centres):
            continue  # the same square found from another corner
        centres.append(c)
        g = cv2.perspectiveTransform(ks[None], cv2.getPerspectiveTransform(ref, quad))[0]
        for _ in range(4):  # turn so rows run as close to left-to-right as possible
            step = g[5] - g[3]
            if step[0] >= abs(step[1]):
                break
            g = g.reshape(3, 3, 2)[::-1].transpose(1, 0, 2).reshape(9, 2)
        out.append(g)
        if len(out) >= limit:
            break
    return out


def find_face(frame, allow_white=True, _half=True):
    """See _find_face. If nothing turns up, look again at half size: a cube held close fills half the picture,
    which is bigger than the search expects."""
    got = _find_face(frame, allow_white)
    if got is None and _half and frame.shape[1] > 700:
        small = cv2.resize(frame, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        got = _find_face(small, allow_white)
        if got is not None:
            got = (got[0], got[1] * 2, got[2], got[3])
    return got


def _find_face(frame, allow_white=True):
    """One cube side anywhere in a BGR frame: (9 BGR colours row by row, 3x3x2 sticker centres in frame pixels,
    9 flags: was this sticker really seen, or is it hidden/guessed), or None.
    The grid comes back turned so its rows run as close to left-to-right as possible, never mirrored."""
    scale = min(1.0, WORK / max(frame.shape[:2]))
    small = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else frame
    blur = cv2.GaussianBlur(small, (5, 5), 0)
    gray = cv2.cvtColor(blur, cv2.COLOR_BGR2GRAY)
    sat = cv2.cvtColor(blur, cv2.COLOR_BGR2HSV)[:, :, 1]
    side = min(small.shape[:2])
    one = np.ones((3, 3), np.uint8)
    # outlines: dark gaps (stickered cubes) and colour changes
    outline = 255 - cv2.dilate(cv2.Canny(gray, 20, 60) | cv2.Canny(sat, 30, 90), one, iterations=1)
    # seams: thin lines darker than both sides, which is how pieces of the same colour meet on stickerless cubes
    closed = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
    seam = ((closed.astype(np.int16) - gray) * 100 > 4 * (closed.astype(np.int16) + 40)).astype(np.uint8) * 255
    seam = 255 - cv2.dilate(seam, one, iterations=1)
    c_out = cv2.findContours(outline, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0] if USE_NEW else []
    c_seam = cv2.findContours(seam, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0] if USE_NEW else []
    # the first version's search: a smaller copy of the picture with thicker outlines (better on some cubes/light)
    v1 = []
    if USE_V1:
        k = 640 / max(frame.shape[:2])
        small1 = cv2.resize(frame, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        b1 = cv2.GaussianBlur(small1, (5, 5), 0)
        e1 = cv2.Canny(cv2.cvtColor(b1, cv2.COLOR_BGR2GRAY), 20, 60) |             cv2.Canny(cv2.cvtColor(b1, cv2.COLOR_BGR2HSV)[:, :, 1], 30, 90)
        c1 = cv2.findContours(255 - cv2.dilate(e1, one, iterations=2), cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0]
        up = scale / k
        v1 = [(x * up, y * up, sz * up, piece, blob) for x, y, sz, piece, blob in
              _squares(c1, min(small1.shape[:2]), 6, 200000, False)]
    results = []
    ks9 = np.array([(k, r) for r in (-1, 0, 1) for k in (-1, 0, 1)], float)
    seen_spots = []
    for g in _junction_grids(gray, side):
        c = g[4]
        if any(np.linalg.norm(c - q) < 10 for q in seen_spots):
            continue
        seen_spots.append(c)
        got = _read(frame, g.astype(float), ks9, np.ones(9, bool), np.arange(9), scale, allow_white)
        if got is not None:
            results.append((got[0] + JUNCTION_BONUS, got[1]))  # four junctions in a square: a strong sign of a face
    first = None
    for split in (False, True):  # whole stickers first; also stickers run together if nothing convincing yet
        found = _squares(c_out, side, 4, 0, split) + _squares(c_seam, side, 4, 100000, split) + (v1 if not split else [])
        if split and len(found) == len(first) and not any(f[3] for f in found):
            break  # nothing new to try: the second pass would repeat the first
        first = found
        if len(found) >= 2:
            results += _fit(frame, found, side, scale, split, allow_white)
        if results and max(r[0] for r in results) >= 4.0:
            break  # a clearly cube-like side: no need to dig further
    if not results:
        return None
    best = max(results, key=lambda r: r[0])
    return best[1] + (best[0],) if best[0] >= 2.5 else None  # (colours, grid, seen flags, score)  # nothing cube-like enough: better to see nothing than the door


def _fit(frame, found, side, scale, split, allow_white=True):
    """Fit a 3x3 grid through sticker candidates and read its colours."""
    # a square blob two or three stickers wide is a 2x2 or 3x3 block of one colour: split it, but only when a
    # sticker of the right smaller size sits right beside it (so real stickers are never chopped up)
    more = []
    for x, y, sz, piece, blob in found:
        k = 0
        if split and not piece:
            for k_ in (2, 3):
                unit = sz / k_
                if any(abs(f[2] - unit) < 0.22 * unit and 0.4 * sz < np.hypot(f[0] - x, f[1] - y) < 1.2 * sz
                       for f in found):
                    k = k_
                    break
        if k:
            for i in range(k):
                for j in range(k):  # the block's own tilt isn't known here; the grid fit below handles small errors
                    more.append((x + (i - (k - 1) / 2) * unit, y + (j - (k - 1) / 2) * unit, unit, True, blob))
        else:
            more.append((x, y, sz, piece, blob))
    found = more
    # the two ways often find the same sticker: keep one of each (whole stickers before split-up pieces)
    found.sort(key=lambda f: (f[3], -f[2]))
    arr = np.array([(f[0], f[1], f[2]) for f in found])
    if len(arr) < MIN_HITS - 1:
        return []
    close = np.linalg.norm(arr[:, None, :2] - arr[None, :, :2], axis=2) < 0.35 * arr[:, 2][None]
    keep = np.ones(len(arr), bool)
    for i in range(len(arr)):  # earlier (better) candidates win over later ones on the same spot
        if keep[i]:
            dup = close[i].copy()
            dup[: i + 1] = False
            keep &= ~dup
    pts, sizes = arr[keep, :2], arr[keep, 2]
    blobs = np.array([f[4] for f in found])[keep]
    if len(pts) < MIN_HITS - 1:
        return []
    ks = np.array([(k, r) for r in (-1, 0, 1) for k in (-1, 0, 1)], float)  # (column, row) of each grid cell
    cells = np.array(list(itertools.product((-1, 0, 1), repeat=2)), float)   # which cell the seed sticker is
    alld = np.linalg.norm(pts[:, None] - pts[None], axis=2)
    cands = []
    for i in range(len(pts)):
        d = alld[i]
        near = np.flatnonzero((d > sizes[i] * 0.85) & (d < sizes[i] * 1.8) & (np.abs(sizes - sizes[i]) < 0.4 * sizes[i]))
        if len(near) < 2:
            continue  # a lone square (or a pair) somewhere in the room: not worth a full grid search
        near = near[np.argsort(d[near])][:5]
        local = np.flatnonzero(d < sizes[i] * 4.2)  # only stickers that could be on the same side
        lp = pts[local]
        axes = []
        for j in near:
            u = pts[j] - pts[i]
            for _ in range(4):  # the grid direction that points most to the right
                if u[0] >= abs(u[1]):
                    break
                u = np.array([-u[1], u[0]])
            v = np.array([-u[1], u[0]])  # 90 degrees on: rows go down, so the side is never mirrored
            for k in near:  # a tilted side: use the real neighbour closest to "down" if there is one
                w = pts[k] - pts[i]
                w = w if w @ v > 0 else -w
                if w @ v > 0.85 * np.linalg.norm(w) * np.linalg.norm(v):
                    v = w
                    break
            if not any(np.abs(u - a[0]).max() < 3 and np.abs(v - a[1]).max() < 3 for a in axes):
                axes.append((u, v))
        for u, v in axes:
            basis = np.array([u, v])
            grids = pts[i] + (ks[None] - cells[:, None]) @ basis            # 9 placements x 9 cells x 2
            dist = np.linalg.norm(grids[:, :, None] - lp[None, None], axis=3)  # x nearby points
            hit = dist.min(2) < 0.32 * np.linalg.norm(u)
            n = hit.sum(1)
            g = int(n.argmax())
            if n[g] >= MIN_HITS - 1:
                m = local[dist[g].argmin(1)]
                kinds = len(set(blobs[m[hit[g]]]))
                if split and kinds < 3 and n[g] < 9:
                    continue  # one or two blobs alone could be any rectangle in the room
                err = dist.min(2)[g][hit[g]].sum() / n[g] / np.linalg.norm(u)
                key = (min(kinds, 4) if split else 0, n[g], -err)
                cands.append((key, hit[g], m, pts[m[hit[g]]].mean(0)))
    cands.sort(key=lambda c: c[0], reverse=True)
    out, spots = [], []
    for key, hit, match, ctr in cands:
        if len(out) >= 4:
            break
        if any(np.linalg.norm(ctr - c) < 20 for c in spots):
            continue  # the same grid found from another seed
        spots.append(ctr)
        got = _read(frame, pts, ks, hit, match, scale, allow_white)
        if got is not None:
            out.append(got)
    return out


def _read(frame, pts, ks, hit, match, scale, allow_white):
    """Turn one grid fit into (cube-likeness score, (colours, grid, seen flags)), or None if it isn't a cube side."""
    # fit the side's plane through the stickers we actually found (handles perspective), then pick up any missed
    H, _ = cv2.findHomography(ks[hit].astype(np.float32), pts[match[hit]].astype(np.float32))
    if H is None:
        return None
    grid = cv2.perspectiveTransform(ks[None].astype(np.float32), H)[0]
    pitch = np.linalg.norm(grid[5] - grid[3]) / 2
    if pitch / scale < 10:
        return None  # a whole side under ~30 pixels: a speck in the background, not the cube in your hand
    dist = np.linalg.norm(grid[:, None] - pts[None], axis=2)
    hit = dist.min(1) < 0.25 * pitch
    if hit.sum() < MIN_HITS - 1:
        return None
    grid = grid / scale
    r = max(2, int(pitch / scale * 0.18))
    patches = [frame[max(0, y - r): y + r, max(0, x - r): x + r].reshape(-1, 3) for x, y in grid.astype(int)]
    if any(px.size == 0 for px in patches):
        return None
    if len({px.shape for px in patches}) == 1:  # the usual case: all 9 at once (the same numbers, much quicker)
        P = np.stack(patches).astype(float)
        colors, flat = np.median(P, axis=1), P.std(1).max(1) < 22
    else:  # some cut off by the picture's edge
        colors = np.array([np.median(px.astype(float), axis=0) for px in patches])
        flat = np.array([px.astype(float).std(0).max() < 22 for px in patches])  # one even colour, not an edge
    # each square must be one even colour over most of its width (a real piece); an oversized or misplaced grid
    # straddles gaps and background
    R = max(3, int(pitch / scale * 0.3))
    step = max(1, R // 6)
    wides = [frame[max(0, y - R): y + R: step, max(0, x - R): x + R: step].reshape(-1, 3).astype(float)
             for x, y in grid.astype(int)]
    if len({px.shape for px in wides}) == 1 and wides[0].size:  # all 9 at once
        P = np.stack(wides)
        wide = int((np.percentile(np.abs(P - np.median(P, 1, keepdims=True)).max(2), 80, axis=1) < 30).sum())
    else:
        wide = sum(bool(px.size > 0 and np.percentile(np.abs(px - np.median(px, 0)).max(1), 80) < 30) for px in wides)
    if wide < 8:
        return None
    bright = colors * min(3.0, 220.0 / max(1.0, float(colors.max())))  # judge colours as if the room were well lit
    cube = _cube_coloured(bright)
    if cube.sum() < 7:
        return None  # mostly not cube colours: a keyboard, a shelf, a poster...
    # each square must look like one of the six cube colours (skin, wood, pink... don't)
    ref = features(list(REFERENCE.values()))
    dist = np.linalg.norm(features(bright)[:, None] - ref[None], axis=2)
    near = dist.min(1) < 60  # generous: webcams shift colours a lot (30 rejected a real cube on the user's camera)
    whiteish = near & (dist.argmin(1) == list(REFERENCE).index("white"))
    if near.sum() < 7:
        return None
    if CALIB:  # calibrated: every square must be one of the user's own six cube colours (shirts and walls aren't)
        cal = features(list(CALIB.values()))
        if (np.linalg.norm(features(colors)[:, None] - cal[None], axis=2).min(1) < CAL_TOL).sum() < 8:
            return None
    if not allow_white and (whiteish[4] or whiteish.sum() >= 7):  # white centre = the bottom: never needed then
        return None  # last layer never shows much white: this is a curtain, a wall, a bottle...
    cube &= near
    fb = features(bright)
    if not allow_white and MONO != "off" and np.linalg.norm(fb - fb.mean(0), axis=1).max() < 20             and (MONO == "strict" or hit.sum() < 8):
        return None  # one colour with no sticker outlines: a patch of wall or poster (a solved side shows its gaps)
    # stickers of the same colour can run together with no outline between them: count them as seen when they
    # are one even colour and match a neighbour that was seen
    known = hit & cube
    feat = features(colors)
    for _ in range(2):
        for i in np.flatnonzero(~known & flat & cube):
            r_, c_ = divmod(i, 3)
            nb = [j for j in (i - 3, i + 3, i - 1 if c_ else -1, i + 1 if c_ < 2 else -1) if 0 <= j < 9]
            if any(known[j] and np.linalg.norm(feat[i] - feat[j]) < 16 for j in nb):
                known[i] = True
    if hit.sum() < MIN_HITS and known.sum() < 8:
        return None  # thin evidence: only trust it when nearly the whole side checks out
    # how much this looks like the cube in your hand: big, colourful, all there, near the middle
    hsv = cv2.cvtColor(np.uint8(np.clip(bright, 0, 255)).reshape(-1, 1, 3), cv2.COLOR_BGR2HSV).reshape(-1, 3)
    colourful = ((hsv[:, 1] > 90) & (hsv[:, 2] > 50)).mean()
    h, w = frame.shape[:2]
    off = np.linalg.norm(grid[4] - (w / 2, h / 2)) / (0.5 * np.hypot(w, h))
    # being far from the middle costs a lot (a door or poster in a corner), a little near the middle
    size = 1.5 * np.log2(max(1.0, pitch / scale / 15))  # bigger keeps counting: a close cube beats small clutter
    score = size + 2 * colourful + known.sum() / 9 - 4 * off ** 2
    return score, (colors, grid.reshape(3, 3, 2), known)


class Steady:
    """While a cube is being tracked, a jump to a weaker-looking thing far away (and off-centre) is ignored for a
    second, so the search doesn't flicker over to junk while you hold the cube."""

    def __init__(self):
        self.last = None

    def check(self, det, frame, now):
        g = det[1].reshape(-1, 2)
        c, width = g[4], np.linalg.norm(g[5] - g[3]) * 1.5
        h, w = frame.shape[:2]
        off = np.linalg.norm(c - (w / 2, h / 2)) / (0.5 * np.hypot(w, h))
        if self.last is not None and now - self.last[0] < 1.0:
            lt, lc, lw, ls = self.last
            if off > 0.3 and np.linalg.norm(c - lc) > 1.5 * max(width, lw) and det[3] < ls - 0.3:
                return False
        self.last = (now, c, width, det[3])
        return True


def set_calibration(calib):
    """Use the user's own cube colours: for naming, and to ignore anything that isn't one of them."""
    global CALIB
    CALIB = {k: tuple(float(x) for x in v) for k, v in calib.items()} if calib else None
    if CALIB:
        REFERENCE.update(CALIB)


def features(bgr):
    bgr = np.asarray(bgr, float).reshape(-1, 3).clip(1, 255)
    return np.hstack([bgr / bgr.sum(1, keepdims=True) * 255, bgr.mean(1, keepdims=True) * LIGHT_WEIGHT])


def sort_stickers(sides):
    """sides: six arrays of 9 BGR colours, side k's centre is colour k. Returns six lists of colour ids (0-5),
    each colour used exactly 9 times: closest pairs first, then again against each colour's average."""
    feat = features(np.concatenate(sides))
    refs = feat[4::9]
    for _ in range(3):
        dist = np.linalg.norm(feat[:, None] - refs[None], axis=2)
        dist[4::9] = np.where(np.eye(6, dtype=bool), -1, np.inf)  # centres keep their own colour
        out, left = [None] * 54, [9] * 6
        for i, k in sorted(np.ndindex(dist.shape), key=dist.__getitem__):
            if out[i] is None and left[k]:
                out[i], left[k] = k, left[k] - 1
        refs = np.array([feat[np.array(out) == k].mean(0) for k in range(6)])
    return [out[k * 9:(k + 1) * 9] for k in range(6)]


def name_colors(centres):
    """Name six centre colours (white, yellow, ...) by comparing them with each other: one name each."""
    feat, ref = features(centres), features(list(REFERENCE.values()))
    cost = np.linalg.norm(feat[:, None] - ref[None], axis=2)
    best = min(itertools.permutations(range(6)), key=lambda p: sum(cost[i, p[i]] for i in range(6)))
    names = list(REFERENCE)
    return [names[j] for j in best]


def name_slots(centres):
    """Names for up to six centre colours, compared with each other so each gets a different name."""
    feat, ref = features(centres), features(list(REFERENCE.values()))
    cost = np.linalg.norm(feat[:, None] - ref[None], axis=2)
    best = min(itertools.permutations(range(6), len(centres)), key=lambda p: sum(cost[i, p[i]] for i in range(len(p))))
    return [list(REFERENCE)[j] for j in best]


def name_stickers(colors, seen):
    """Colour name of each sticker. seen: {name: BGR of that centre as the camera saw it}. Colours not seen yet
    are guessed from the reference, corrected by how the camera shifted the ones it has seen (light, white balance)."""
    gain = np.median([np.clip(seen[n], 1, 255) / np.array(REFERENCE[n], float) for n in seen], 0) if seen else 1.0
    keys = list(REFERENCE)
    anchors = features([seen[n] if n in seen else np.array(REFERENCE[n]) * gain for n in keys])
    return [keys[i] for i in np.linalg.norm(features(colors)[:, None] - anchors[None], axis=2).argmin(1)]


def same_colour(a, b, limit=22):
    return np.linalg.norm(features(a) - features(b)) < limit
