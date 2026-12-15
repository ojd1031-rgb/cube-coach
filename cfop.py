"""Cube logic for Cube Coach: a sticker simulator, putting six scanned sides together, and CFOP case lookup.

A cube is a 54-letter string in the usual URFDLB order (U1..U9, R1..R9, F1..F9, D1..D9, L1..L9, B1..B9);
each letter names the colour by the centre it matches. Run `python cfop.py` to check every algorithm.
"""
import itertools, json, os, re

import numpy as np

FACES = "URFDLB"
SOLVED = "".join(f * 9 for f in FACES)
AXES = {"U": (0, 1, 0), "R": (1, 0, 0), "F": (0, 0, 1), "D": (0, -1, 0), "L": (-1, 0, 0), "B": (0, 0, -1)}


def _sticker(f, r, c):  # (position, outward normal) of a sticker, x right, y up, z toward the front
    return {"U": (c - 1, 1, r - 1), "R": (1, 1 - r, 1 - c), "F": (c - 1, 1 - r, 1),
            "D": (c - 1, -1, 1 - r), "L": (-1, 1 - r, c - 1), "B": (1 - c, 1 - r, -1)}[f], AXES[f]


STICKERS = [_sticker(f, r, c) for f in FACES for r in range(3) for c in range(3)]
INDEX = {s: i for i, s in enumerate(STICKERS)}


def _turn(v, n):  # quarter turn clockwise seen from the tip of axis n
    cross = (n[1] * v[2] - n[2] * v[1], n[2] * v[0] - n[0] * v[2], n[0] * v[1] - n[1] * v[0])
    d = sum(a * b for a, b in zip(n, v))
    return tuple(-cross[i] + n[i] * d for i in range(3))


def _perm(axis, layers):
    p = list(range(54))
    for i, (pos, nrm) in enumerate(STICKERS):
        if sum(a * b for a, b in zip(pos, axis)) in layers:
            p[INDEX[(_turn(pos, axis), _turn(nrm, axis))]] = i
    return np.array(p)


MOVES = {f: _perm(AXES[f], {1}) for f in FACES}
MOVES.update({f.lower(): _perm(AXES[f], {1, 0}) for f in FACES})  # wide moves: r = Rw
MOVES.update({"M": _perm(AXES["L"], {0}), "E": _perm(AXES["D"], {0}), "S": _perm(AXES["F"], {0}),
              "x": _perm(AXES["R"], {1, 0, -1}), "y": _perm(AXES["U"], {1, 0, -1}), "z": _perm(AXES["F"], {1, 0, -1})})
TO_BOTTOM = {"D": "", "U": "x2", "F": "x'", "B": "x", "R": "z", "L": "z'"}
TURNS = ["", "y", "y2", "y'"]
TOKEN = re.compile(r"([URFDLBurfdlbMESxyz])(w?)(2?)('?)")


def parse(alg):
    """'(R U R') [U2]' -> [('R',1), ('U',1), ('R',3)]: bracketed [..] parts are dropped."""
    out = []
    for face, wide, two, prime in TOKEN.findall(re.sub(r"\[.*?\]", "", alg)):
        out.append((face.lower() if wide else face, 2 if two else 3 if prime else 1))
    return out


def text(moves):
    return " ".join(m + {1: "", 2: "2", 3: "'"}[n] for m, n in moves)


def perm(moves):
    total = np.arange(54)
    for m, n in moves:
        for _ in range(n):
            total = total[MOVES[m]]
    return total


def apply(cube, moves):
    return "".join(np.array(list(cube))[perm(parse(moves) if isinstance(moves, str) else moves)])


def inverse(moves):
    return [(m, 4 - n if n != 2 else 2) for m, n in reversed(moves)]


# ---------- putting six scanned sides together ----------
CORNERS = [(8, 9, 20), (6, 18, 38), (0, 36, 47), (2, 45, 11), (29, 26, 15), (27, 44, 24), (33, 53, 42), (35, 17, 51)]
EDGES = [(5, 10), (7, 19), (3, 37), (1, 46), (32, 16), (28, 25), (30, 43), (34, 52), (23, 12), (21, 41), (50, 39), (48, 14)]
ROT = [np.arange(9)]
for _ in range(3):
    ROT.append(ROT[-1][[6, 3, 0, 7, 4, 1, 8, 5, 2]])  # a side's 9 stickers turned a quarter
CORNER_LUT = np.full(216, -1)
for j, t in enumerate(CORNERS):
    a = [FACES.index(SOLVED[i]) for i in t]
    for o in range(3):
        x = [0] * 3
        for i in range(3):
            x[(o + i) % 3] = a[i]
        CORNER_LUT[x[0] * 36 + x[1] * 6 + x[2]] = j * 3 + o
EDGE_LUT = np.full(36, -1)
for j, (a, b) in enumerate(EDGES):
    a, b = FACES.index(SOLVED[a]), FACES.index(SOLVED[b])
    EDGE_LUT[a * 6 + b], EDGE_LUT[b * 6 + a] = j * 2, j * 2 + 1
COMBOS = np.array(list(itertools.product(range(4), repeat=6)))  # every way the six sides could be turned


def _parity(p):
    p, seen, odd = list(p), set(), 0
    for i in range(len(p)):
        n = 0
        while i not in seen:
            seen.add(i)
            i, n = p[i], n + 1
        odd ^= n > 0 and (n - 1) % 2
    return odd


def assemble(sides):
    """sides: six lists of 9 colour ids (0-5), side k has centre colour k, each seen from outside but turned
    any way and in any order. Returns {(URFDLB string, letter of each colour id): set of turn tuples}: every real
    cube they can make, and how far each side had to be turned (quarter turns clockwise per position) to make it."""
    sides = np.asarray(sides)
    found = {}
    for d in range(1, 6):  # colour 0 goes on top; try each colour opposite it and each order around the middle
        rest = [c for c in range(1, 6) if c != d]
        for r, b, l in itertools.permutations(rest[1:]):
            place = [0, r, rest[0], d, l, b]  # colour at U, R, F, D, L, B
            letter = np.empty(6, int)
            letter[place] = range(6)
            stack = np.array([[letter[sides[c]][ROT[k]] for k in range(4)] for c in place])  # 6 x 4 x 9
            cand = stack[np.arange(6), COMBOS].reshape(-1, 54)
            cp = CORNER_LUT[(cand[:, [c[0] for c in CORNERS]] * 36 + cand[:, [c[1] for c in CORNERS]] * 6
                             + cand[:, [c[2] for c in CORNERS]])]
            ep = EDGE_LUT[cand[:, [e[0] for e in EDGES]] * 6 + cand[:, [e[1] for e in EDGES]]]
            ok = ((cp >= 0).all(1) & (ep >= 0).all(1)
                  & (np.sort(cp // 3, 1) == np.arange(8)).all(1) & (np.sort(ep // 2, 1) == np.arange(12)).all(1)
                  & ((cp % 3).sum(1) % 3 == 0) & ((ep % 2).sum(1) % 2 == 0))
            for i in np.flatnonzero(ok):
                if _parity(cp[i] // 3) == _parity(ep[i] // 2):
                    key = ("".join(FACES[k] for k in cand[i]), "".join(FACES[k] for k in letter))
                    found.setdefault(key, set()).add(tuple(COMBOS[i]))
    return found


def _neighbour(p, r, c):
    pos, n = STICKERS[p * 9 + r * 3 + c]
    return next(i for i, f in enumerate(FACES) if AXES[f] == tuple(a - b for a, b in zip(pos, n)))


EDGE_NB = [[_neighbour(p, r, c) for r, c in ((0, 1), (1, 2), (2, 1), (1, 0))] for p in range(6)]  # top right bottom left
OPP = [3, 4, 5, 0, 1, 2]


STANDARD = {"U": "white", "R": "red", "F": "green", "D": "yellow", "L": "orange", "B": "blue"}
SCHEMES = {tuple(STANDARD[c[p * 9 + 4]] for p in range(6))
           for c in (apply(apply(SOLVED, a), b) for a in TO_BOTTOM.values() for b in TURNS)}


def read_cube(sides, names=None, top_name="yellow"):
    """Best reading of six scanned sides: (analysis, cube string, letter of each colour id), or None.
    names: colour name of each colour id. With the first two layers solved a cube can also read as its mirror
    colour scheme, or with every side upside-down, so we prefer: the standard colour scheme, then first two layers
    solved, then your last-layer colour on top (top and bottom can swap when both are one colour), then sides
    captured upright with the last layer on top (how you hold it to show the sides)."""
    best = None
    for (cube, letters), turns in assemble(sides).items():
        a = analyse(cube)
        odd = bool(names) and tuple(names[letters.index(f)] for f in FACES) not in SCHEMES
        rank = 0 if a["stage"] in ("OLL", "PLL", "AUF", "solved") else 5 - a.get("pairs", -1)
        top = FACES.index(a.get("top", "U"))
        tilt = min(sum(EDGE_NB[p][k[p]] != top for p in range(6) if p not in (top, OPP[top])) for k in turns)
        other_top = bool(names) and "top" in a and names[letters.index(a["top"])] != top_name
        if best is None or (odd, rank, other_top, tilt) < best[0]:
            best = ((odd, rank, other_top, tilt), a, cube, letters)
    return best and best[1:]


# ---------- CFOP ----------
CROSS = [EDGES[i] for i in (4, 5, 6, 7)]
PAIRS = [(EDGES[8], CORNERS[4]), (EDGES[9], CORNERS[5]), (EDGES[10], CORNERS[6]), (EDGES[11], CORNERS[7])]


def _ok(cube, idx):
    return all(cube[i] == cube[i // 9 * 9 + 4] for i in idx)


def _moves(alg):
    moves = parse(alg)
    while moves and moves[0][0] == "y":  # a starting y just means "hold it another way"; we pick the hold
        moves = moves[1:]
    return moves


def _load():
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "algs.json"), encoding="utf-8") as f:
        algs = json.load(f)
    for a in algs:
        a["moves"] = _moves(a["alg"])
        a["perm"] = perm(a["moves"])
    return algs


ALGS = _load()
LL_ALGS = [a for a in ALGS if a["set"] in ("OLL", "PLL")]
F2L_ALGS = [a for a in ALGS if a["set"] == "F2L"]
AUFS = ["", "U", "U2", "U'"]
CROSS_IDX = sum(CROSS, ())


def next_pair(c):
    """c has the cross on the bottom. Finds an F2L algorithm that solves one more pair: the hold, any U turn
    to do first, and the algorithm."""
    before = sum(_ok(c, e + k) for e, k in PAIRS)
    for turn in TURNS:
        held = apply(c, turn)
        for pre in AUFS:
            arr = np.array(list(apply(held, pre) if pre else held))
            for a in F2L_ALGS:
                after = "".join(arr[a["perm"]])
                if _ok(after, CROSS_IDX) and sum(_ok(after, e + k) for e, k in PAIRS) > before:
                    moves = parse(pre) + a["moves"]
                    turns = 0
                    while moves and moves[0][0] == "U":  # fold the lining-up turn into the algorithm's own U turns
                        turns, moves = turns + moves[0][1], moves[1:]
                    moves = ([("U", turns % 4)] if turns % 4 else []) + moves
                    alg = a["alg"] if not pre else text(moves)
                    return {"case": a, "front": held[22], "pre": "", "alg": alg, "view": held}
    return None


def analyse(cube):
    """What to do next. Returns a dict with 'stage' and, for OLL/PLL, the case, the hold and the moves."""
    best = None
    for face, rot in TO_BOTTOM.items():
        c = apply(cube, rot)
        cross = _ok(c, CROSS_IDX)
        pairs = sum(_ok(c, e + k) for e, k in PAIRS) if cross else 0
        if best is None or (cross, pairs) > best[:2]:
            best = (cross, pairs, c)
    cross, pairs, c = best
    if _ok(c, range(54)):
        return {"stage": "solved"}
    if pairs < 4:
        out = {"stage": "f2l", "cross": cross, "pairs": pairs, "top": c[4]}
        if cross:
            out.update(next_pair(c) or {})
        return out
    for turn in TURNS:
        held = apply(c, turn)
        arr = np.array(list(held))
        top_done = _ok(held, range(9))
        for a in LL_ALGS:
            if (a["set"] == "PLL") != top_done:
                continue
            after = "".join(arr[a["perm"]])
            if a["set"] == "OLL" and _ok(after, range(9)):
                return {"stage": "OLL", "case": a, "front": held[22], "top": held[4], "view": held, "auf": ""}
            for auf in AUFS:
                if a["set"] == "PLL" and _ok(apply(after, auf), range(54)):
                    return {"stage": "PLL", "case": a, "front": held[22], "top": held[4], "view": held, "auf": auf}
    for auf in AUFS[1:]:
        if _ok(apply(c, auf), range(54)):
            return {"stage": "AUF", "auf": auf, "front": c[22], "top": c[4], "view": c}
    return {"stage": "unknown"}


# ---------- last layer from a few sides ----------
# With the first two layers solved, the top face and the top row of each side are all that can differ.
# Every OLL/PLL/ZBLL case, in every hold, is turned into what those 21 stickers would look like; what the camera
# has seen so far rules cases out, until one is left.
SOLID = np.array([FACES.index(ch) for ch in SOLVED])
LL_IDX = np.array(list(range(9)) + [9, 10, 11, 18, 19, 20, 36, 37, 38, 45, 46, 47])
SIDE_COLS = {"R": slice(9, 12), "F": slice(12, 15), "L": slice(15, 18), "B": slice(18, 21)}
F2L_IDX = np.array([27 + i for i in range(9)] + [f * 9 + i for f in (1, 2, 4, 5) for i in range(3, 9)])
YROT = []
for _t in range(4):
    _p = perm([("y", 4 - _t)]) if _t else np.arange(54)
    _rel = np.empty(6, int)
    _rel[SOLID[_p][4::9]] = np.arange(6)  # rename colours so the centres read U R F D L B again
    YROT.append((_p, _rel))
AUF_CASE = {"id": "AUF", "set": "AUF", "name": "", "alg": ""}


def frame(top):
    """Colour names at U R F D L B for a standard cube with `top` up."""
    return next(s for s in sorted(SCHEMES) if s[0] == top)


def side_view(names, top, bottom):
    """One scanned side, as colour names with None for stickers that were hidden.
    Returns (kind, data, wrong): ('top', names, 0) / ('bottom', None, wrong) / ('side', rows or None, wrong).
    rows: what its top row could be, usually one; two when a lone odd corner could belong to either of two edges.
    wrong = visible stickers that say the first two layers aren't finished there."""
    c = names[4]
    if c == top:
        return "top", list(names), 0
    if c == bottom:
        return "bottom", None, sum(n not in (c, None) for n in names)
    bad = [sum(names[i] not in (c, None) for i in ROT[k][3:]) for k in range(4)]
    wrong = min(bad)
    rows = list(dict.fromkeys(tuple(names[i] for i in ROT[k][:3]) for k in range(4) if bad[k] == wrong))
    # keep both readings and let the other sides decide; more than two says too little to be worth anything
    return "side", [list(r) for r in rows] if len(rows) <= 2 and wrong <= 2 else None, wrong


def _upright(h):
    """Rename colours so the centres read U R F D L B (algorithms with a y in them end the cube turned)."""
    rel = np.empty(6, int)
    rel[h[4::9]] = np.arange(6)
    return rel[h]


def _table(items, aufs, check=False):
    rows, meta = [], []
    for case, alg, moves in items:
        for auf in aufs:
            h = _upright(SOLID[perm(inverse(moves + ([("U", auf)] if auf else [])))])
            if check and not ((h[F2L_IDX] == SOLID[F2L_IDX]).all() and (h[[1, 3, 5, 7]] == 0).all()):
                break  # not a real ZBLL (would break F2L or flip an edge): leave it out
            for t, (p, rel) in enumerate(YROT):
                rows.append(rel[h[p]][LL_IDX])
                meta.append((case, alg, t, auf))
    return np.array(rows, np.int8), meta


OLL_T = _table([(a, a["alg"], a["moves"]) for a in LL_ALGS if a["set"] == "OLL"], [0])
def _top_is_enough():
    """OLL cases where turning the cube until the TOP matches always lines the whole case up."""
    rows, meta = OLL_T
    out = set()
    for case in {m[0]["id"] for m in meta}:
        seen = {}
        for row, m in zip(rows, meta):
            if m[0]["id"] == case:
                seen.setdefault(tuple(row[:9] == 0), set()).add(tuple(row == 0))
        if all(len(v) == 1 for v in seen.values()):
            out.add(case)
    return out


TOP_IS_ENOUGH = _top_is_enough()
PLL_T = _table([(a, a["alg"], a["moves"]) for a in LL_ALGS if a["set"] == "PLL"] + [(AUF_CASE, "", [])], range(4))
_ZBLL = []


def zbll_table():
    """ZBLL (one algorithm for the whole last layer once the top edges form a cross); built on first use."""
    if not _ZBLL:
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, "zbll.json"), encoding="utf-8") as f:
            cases = json.load(f)
        items = [(c, alg, _moves(alg)) for c in cases for alg in c["algs"]]
        _ZBLL.append(_table(items, range(4), check=True))
    return _ZBLL[0]


_LABELS = {}


def _label_index(table):
    """Case names of a table and, for each of its rows, which name it is."""
    if id(table) not in _LABELS:
        names = list(dict.fromkeys(m[0]["id"] for m in table[1]))
        pos = {n: i for i, n in enumerate(names)}
        _LABELS[id(table)] = (names, np.array([pos[m[0]["id"]] for m in table[1]]))
    return _LABELS[id(table)]


def ll_read(top, seen_top=None, seen_sides=None, zbll=False, only=None):
    """What the last layer could be. seen_top: 9 colour names of the top face (any turn); seen_sides: {centre
    colour name: [what its top row could be, each 3 names left to right]}. Returns {'labels': possible case names, 'best': mismatched
    stickers, 'answer': (case, alg, hold, auf) once only one case and one way of holding it is left, ...}."""
    names = frame(top)
    lid = {n: i for i, n in enumerate(names)}

    def score(rows, binary):
        r = rows == 0 if binary else rows
        sc = np.zeros(len(rows), int)
        if seen_top is not None:
            o = np.array([lid.get(n, -1) for n in seen_top])
            known = np.array([n is not None for n in seen_top])
            o = o == 0 if binary else o
            sc += np.min([((r[:, :9] != o[ROT[k]]) & known[ROT[k]]).sum(1) for k in range(4)], 0)
        for n, options in (seen_sides or {}).items():
            col = SIDE_COLS.get(FACES[lid[n]]) if n in lid else None
            if col is not None:
                misses = []
                for row in options:
                    o = np.array([lid.get(x, -1) for x in row])
                    known = np.array([x is not None for x in row])
                    misses.append(((r[:, col] != (o == 0 if binary else o)) & known).sum(1))
                sc += np.min(misses, 0)
        return sc

    tables = [(OLL_T, True), (PLL_T, False)]
    if only in ("OLL", "PLL"):  # you told it which step you're on
        tables = [tables[0]] if only == "OLL" else [tables[1]]
    scores = [score(t[0], b) for t, b in tables]
    best = int(min(s.min() for s in scores))
    cands = [(t[1][i], (t[0][i] == 0) if b else t[0][i]) for (t, b), s in zip(tables, scores) for i in np.flatnonzero(s == best)]
    labels = list(dict.fromkeys(m[0]["id"] for m, _ in cands))
    # how close the runner-up case comes: one misread sticker must never be enough to change the answer
    runner_up = 99
    for (t, b), sc in zip(tables, scores):
        names, idx = _label_index(t)
        per = np.full(len(names), 99)
        np.minimum.at(per, idx, sc)
        runner_up = min([runner_up] + [int(v) for n, v in zip(names, per) if n not in labels])
    out = {"labels": labels, "best": best, "answer": None, "margin": runner_up - best}
    # one wrong sticker is only forgiven once there's plenty else to go on
    if len(labels) == 1 and runner_up - best >= 2 and (best == 0 or (best == 1 and len(seen_sides or {}) >= 3)):
        same = all((row == cands[0][1]).all() for _, row in cands)
        if same:
            out["answer"] = cands[0][0]
        elif cands[0][0][0]["set"] == "OLL" and cands[0][0][0]["id"] in TOP_IS_ENOUGH:
            # OLL only cares how the top looks, and the picture shows that: no need to know the side colours
            out["answer"], out["any_hold"] = cands[0][0], True
        else:
            out["need_hold"] = True
    if out["answer"] and out["answer"][0]["set"] == "OLL" and seen_top is None:
        out["likely"] = out["answer"]
        out["answer"], out["need_top"] = None, True  # OLL is about the top: side stickers alone fooled it in testing
        out.pop("any_hold", None)
    # only one case fits but another is a single sticker away: show it as likely until one more side confirms it
    if not out["answer"] and "likely" not in out and len(labels) == 1 and best <= 1             and all((row == cands[0][1]).all() for _, row in cands):
        out["likely"] = cands[0][0]
    ans = out["answer"]
    if zbll and ans and ans[0]["set"] == "OLL" and (ans[0]["id"] in {f"OLL {n}" for n in range(21, 28)}):
        rows, meta = zbll_table()
        sc = score(rows, False)
        zb = int(sc.min())
        zc = np.flatnonzero(sc == zb)
        if zb <= 1 and len({meta[i][0]["id"] for i in zc}) == 1 and all((rows[i] == rows[zc[0]]).all() for i in zc):
            out["zbll"] = meta[zc[0]]
        else:
            out["zbll_need"] = True
    return out


def ll_answer(meta, top):
    """Turn a matched (case, alg, hold, auf) into what to show: hold colours, top-layer picture, moves."""
    case, alg, t, auf = meta
    names = frame(top)
    held = "".join(FACES[k] for k in _upright(SOLID[perm(inverse(_moves(alg) + ([("U", auf)] if auf else [])))]))
    rot = apply(SOLVED, [("y", t)] if t else [])
    name_of = {FACES[p]: names[FACES.index(rot[p * 9 + 4])] for p in range(6)}
    stage = case["set"] if case["set"] != "AUF" else ("AUF" if auf else "solved")
    return {"stage": stage, "case": case, "alg": alg, "front": "F", "top": "U", "view": held, "name_of": name_of,
            "auf": AUFS[auf]}


def _check():
    import random
    rnd = random.Random(3)
    # the simulator matches the Kociemba solver's conventions: its solutions solve its example cubes
    assert apply("DRLUUBFBRBLURRLRUBLRDDFDLFUFUFFDBRDUBRUFLLFDDBFLUBLRBD",
                 "D2 R' D' F2 B D R2 D2 R' F2 D' F2 U' B2 L2 U2 D R2 U") == SOLVED
    assert apply(SOLVED, "R U R' U' " * 6) == SOLVED and apply(SOLVED, "R")[2] == "F"
    for f, rot in TO_BOTTOM.items():
        assert apply(SOLVED, rot)[31] == f
    # every algorithm keeps the first two layers and solves its own case, and no two share a case
    for a in ALGS:
        case = "".join(np.array(list(SOLVED))[perm(inverse(a["moves"]))])
        got = analyse(case)
        if a["set"] == "F2L":
            assert got["stage"] == "f2l" and got.get("case"), (a["id"], got)  # an F2L algorithm for the open slot
            continue
        assert got["stage"] == a["set"] and got["case"]["id"] == a["id"], (a["id"], got.get("case", {}).get("id"))
    # random last layers are always recognised; random whole cubes always reassemble from shuffled turned sides
    for n in range(300):
        moves = []
        for _ in range(4):
            moves += rnd.choice(LL_ALGS)["moves"] + [("U", rnd.randint(1, 3)), ("y", rnd.randint(0, 3))]
        case = apply(SOLVED, moves)
        assert analyse(case)["stage"] in ("OLL", "PLL", "AUF", "solved"), text(moves)
    for n in range(30):
        cube = apply(SOLVED, [(rnd.choice("URFDLB"), rnd.randint(1, 3)) for _ in range(25)])
        order = rnd.sample(range(6), 6)
        sides = [None] * 6
        for k, f in enumerate(order):
            stickers = [order.index(FACES.index(ch)) for ch in cube[f * 9: f * 9 + 9]]
            sides[k] = list(np.array(stickers)[ROT[rnd.randint(0, 3)]])
        got = assemble(sides)
        assert len(got) == 1, len(got)
        ((found, letter), _), = got.items()
        ids = "".join(str(letter.index(ch)) for ch in found)  # back to colour ids...
        want = "".join(str(order.index(FACES.index(ch))) for ch in cube)
        assert any(apply(apply(ids, a), b) == want for a in TO_BOTTOM.values() for b in TURNS)  # ...same cube
    # last layers rebuilt from sides shown upright in any order, any top/bottom turn: the right case every time
    for n in range(150):
        a = LL_ALGS[n % len(LL_ALGS)]
        cube = apply(apply(SOLVED, inverse(a["moves"])), [("U", rnd.randint(0, 3)), ("y", rnd.randint(0, 3))])
        order = rnd.sample(range(6), 6)  # colour id of each face
        sides = [None] * 6
        for f in range(6):
            turn = rnd.randint(0, 3) if FACES[f] in "UD" else 0
            sides[order[FACES.index(cube[f * 9 + 4])]] = list(np.array([order[FACES.index(ch)] for ch in cube[f * 9: f * 9 + 9]])[ROT[turn]])
        names = [None] * 6
        for f in FACES:
            names[order[FACES.index(f)]] = STANDARD[f]
        got = read_cube(sides, names, "white")[0]  # these test cubes finish on the white face
        assert got.get("case", {}).get("id") == a["id"], (a["id"], got)
    _check_ll(rnd)
    print(f"ok: {len(ALGS)} algorithms verified, {len(zbll_table()[1]) // 16} ZBLL algorithms kept")


def _check_ll(rnd):
    """The few-sides reader: every hold it suggests really works, and real last layers are named right."""
    for rows, meta in (OLL_T, PLL_T, zbll_table()):
        for i in rnd.sample(range(len(meta)), 60):
            case, alg, t, auf = meta[i]
            s = "".join(FACES[k] for k in SOLID)  # rebuild the scanned cube from the hypothesis row
            full = list(s)
            for j, k in zip(LL_IDX, rows[i]):
                full[j] = FACES[k]
            held = apply("".join(full), [("y", t)] if t else [])
            done = apply(held, _moves(alg) + ([("U", auf)] if auf else []))
            assert (_ok(done, range(9)) if case["set"] == "OLL" else _ok(done, range(54))), (case["id"], alg, t, auf)
    top, sides_needed = "yellow", []
    names = frame(top)
    for n in range(300):
        a = rnd.choice(LL_ALGS)
        cube = apply(apply(SOLVED, inverse(a["moves"])), [("U", rnd.randint(0, 3))])  # the frame: yellow on U
        cube = "".join(FACES[k] for k in _upright(np.array([FACES.index(ch) for ch in cube])))
        seen_top = [names[FACES.index(ch)] for ch in np.array(list(cube[:9]))[ROT[rnd.randint(0, 3)]]]
        sides = {}
        order = rnd.sample("RFLB", 4)
        for k in range(5):
            r = ll_read(top, seen_top, sides)
            if r["answer"]:
                break
            if k < 4:
                f = order[k]
                sides[names[FACES.index(f)]] = [[names[FACES.index(ch)] for ch in cube[FACES.index(f) * 9:][:3]]]
        assert r["answer"], (a["id"], r)
        got = ll_answer(r["answer"], top)
        turns = [r["answer"][2]]
        if r.get("any_hold"):  # you turn the cube until the top matches the picture
            want = [ch == "U" for ch in got["view"][:9]]
            turns = [t for t in range(4) if [ch == "U" for ch in apply(cube, [("y", t)] if t else [])[:9]] == want]
            assert turns, a["id"]
        for t in turns:
            held = apply(cube, [("y", t)] if t else [])
            done = apply(held, _moves(got["alg"]) + ([("U", r["answer"][3])] if r["answer"][3] else []))
            assert _ok(done, range(9) if got["stage"] == "OLL" else range(54)), (a["id"], got["case"]["id"], t)
        sides_needed.append(len(sides))
    print("few-sides reader: answered every case, average sides needed besides the top:",
          round(sum(sides_needed) / len(sides_needed), 2))
    # sides as the camera gets them: nine stickers at any angle, some readable two ways. Never a wrong answer.
    unanswered = []
    for n in range(300):
        a = LL_ALGS[n % len(LL_ALGS)]
        cube = apply(apply(SOLVED, inverse(a["moves"])), [("U", rnd.randint(0, 3))])
        cube = "".join(FACES[k] for k in _upright(np.array([FACES.index(ch) for ch in cube])))
        seen_top = [names[FACES.index(ch)] for ch in cube[:9]]
        sides = {}
        for f in rnd.sample("RFLB", 4):
            face = [names[FACES.index(ch)] for ch in np.array(list(cube[FACES.index(f) * 9:][:9]))[ROT[rnd.randint(0, 3)]]]
            data = side_view(face, top, names[3])[1]
            assert data, (a["id"], face)
            sides[face[4]] = data
            r = ll_read(top, seen_top, sides)
            if r["answer"]:
                break
        if not r["answer"]:
            unanswered.append(a["id"])
            continue
        case, alg, turn, auf = r["answer"]
        want = [ch == "U" for ch in ll_answer(r["answer"], top)["view"][:9]]
        turns = [turn] if not r.get("any_hold") else [
            t for t in range(4) if [ch == "U" for ch in apply(cube, [("y", t)] if t else [])[:9]] == want]
        for t in turns:
            done = apply(apply(cube, [("y", t)] if t else []), _moves(alg) + ([("U", auf)] if auf else []))
            assert _ok(done, range(9) if case["set"] == "OLL" else range(54)), (a["id"], case["id"])
    print(f"whole-side reading: {300 - len(unanswered)} of 300 answered, none wrong", sorted(set(unanswered)))
    ids = [a["id"] for a in LL_ALGS if a["set"] == "OLL"]
    alone = 0
    for a in LL_ALGS:
        if a["set"] != "OLL":
            continue
        cube = apply(SOLVED, inverse(a["moves"]))
        cube = "".join(FACES[k] for k in _upright(np.array([FACES.index(ch) for ch in cube])))
        alone += bool(ll_read(top, [names[FACES.index(ch)] for ch in cube[:9]], {})["answer"])
    print(f"OLL answered from the top face alone: {alone} of {len(ids)}")


if __name__ == "__main__":
    _check()
