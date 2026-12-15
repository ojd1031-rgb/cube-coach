"""Algorithms in chunks, for memorizing: each algorithm split into a few short pieces, the well-known ones named
(Sexy move, Sledgehammer, Sune ...), plus a one-line hook that describes its shape ("F ... F' around a Sexy move").
Pure text, no drawing. Run this file to check it: it prints "ok"."""
import re

# the triggers every cuber learns, by name (a piece matches exactly, as written in the algorithm)
NAMES = {
    "R U R' U'": "Sexy move", "L' U' L U": "Left sexy", "U R U' R'": "Reverse sexy", "U' L' U L": "Left reverse sexy",
    "R' F R F'": "Sledgehammer", "F R' F' R": "Hedgeslammer", "L F' L' F": "Left sledgehammer",
    "r U r' U'": "Wide sexy", "r' F r F'": "Wide sledge", "l' U' l U": "Wide left sexy",
    "R U R' U R U2 R'": "Sune", "R U2 R' U' R U' R'": "Anti-Sune", "L' U' L U' L' U2 L": "Left Sune",
    "L' U2 L U L' U L": "Left anti-Sune", "R' U' R U' R' U2 R": "Back Sune", "R' U2 R U R' U R": "Back anti-Sune",
}
TOKEN = re.compile(r"\(|\)|\[[^\]]*\]|[URFDLBurfdlbMESxyz]w?2?'?2?")
LONGEST = max(len(k.split()) for k in NAMES)


def tokens(alg):
    return TOKEN.findall(alg)


def inverse(move):
    if move.endswith("2"):
        return move
    return move[:-1] if move.endswith("'") else move + "'"


def _split_free(moves):
    """Moves outside brackets: named triggers where they are, the rest kept together in runs of up to 4."""
    out, pending, i = [], [], 0
    while i < len(moves):
        hit = None
        for n in range(min(LONGEST, len(moves) - i), 2, -1):
            if " ".join(moves[i:i + n]) in NAMES:
                hit = n
                break
        if hit:
            if pending:
                out.append(pending)
                pending = []
            out.append(moves[i:i + hit])
            i += hit
            continue
        pending.append(moves[i])
        if len(pending) == 4:
            out.append(pending)
            pending = []
        i += 1
    if pending:
        out.append(pending)
    return out


def chunks(alg):
    """[{"moves": [...], "name": str or None}] in order. Brackets in the source are its own groups: kept whole."""
    groups, cur = [], []
    for t in tokens(alg):
        if t == "(":
            if cur:
                groups.append(("free", cur))
            cur = []
        elif t == ")":
            if cur:
                groups.append(("group", cur))
            cur = []
        else:
            cur.append(t)
    if cur:
        groups.append(("free", cur))
    out = []
    for kind, moves in groups:
        out += [moves] if kind == "group" and len(moves) <= 8 else _split_free(moves)
    # one lone move between two pieces joins the piece after it, so there are fewer, fuller chunks
    merged = []
    for k, m in enumerate(out):
        if merged and len(merged[-1]) == 1 and 0 < k < len(out) and " ".join(m) not in NAMES and len(m) < 4 \
                and len(merged) > 1:
            merged[-1] = merged[-1] + m
        else:
            merged.append(m)
    # two pieces next to each other that together make a named trigger (a Sune split across brackets) become one
    joined = True
    while joined:
        joined = False
        for k in range(len(merged) - 1):
            if " ".join(merged[k] + merged[k + 1]) in NAMES:
                merged[k:k + 2] = [merged[k] + merged[k + 1]]
                joined = True
                break
    return [{"moves": m, "name": NAMES.get(" ".join(m))} for m in merged]


def _names(ch):
    """The named pieces in order, repeats folded (Sexy move x2), unnamed ones left out."""
    out = []
    for c in ch:
        if not c["name"]:
            continue
        if out and out[-1][0] == c["name"]:
            out[-1][1] += 1
        else:
            out.append([c["name"], 1])
    return [n if k == 1 else f"{n} x{k}" for n, k in out]


def _recipe(ch):
    """Named pieces by name, and any piece done twice in a row folded (R2 U' x2); None if neither happens."""
    out, useful = [], False
    for c in ch:
        label = c["name"] or " ".join(c["moves"])
        if out and out[-1][0] == label:
            out[-1][1] += 1
            useful = True
        else:
            out.append([label, 1])
        useful = useful or bool(c["name"])
    return [n if k == 1 else f"{n} x{k}" for n, k in out] if useful else None


def hook(alg):
    """One line on the algorithm's shape, to remember it by; None when there's nothing useful to say.
    A setup that's undone at the end comes first: "F ... F' around Sexy move"."""
    moves = [t for t in tokens(alg) if t not in "()" and not t.startswith("[")]
    ch = chunks(alg)
    if not ch:
        return None
    if len(ch) == 1:  # one piece: its name already says it all
        return None
    for k in (3, 2, 1):  # a setup of up to 3 moves, undone at the end (one move only if it's F, f, S or a cube turn:
        # plenty of algorithms just start with R and end with R', which says nothing)
        if k == 1 and moves[0][0] not in "FfBbSxyz":
            continue
        if len(moves) > 2 * k and [inverse(m) for m in reversed(moves[:k])] == moves[-k:]:
            setup, undo = " ".join(moves[:k]), " ".join(moves[-k:])
            inner = [c for c in ch if c["name"]]
            names = _recipe(inner) if inner else None
            return f"{setup} … {undo} around " + (", then ".join(names) if names else "the middle")
    named = [(i, c["name"]) for i, c in enumerate(ch) if c["name"]]
    if len(named) == 1:  # one trigger: say where it is
        i, n = named[0]
        art = "an" if n[0] in "AEIOU" else "a"
        return f"Starts with {art} {n}" if i == 0 else f"Ends with {art} {n}" if i == len(ch) - 1 else f"{n} in the middle"
    if named:
        return ", then ".join(_recipe([c for c in ch if c["name"]]))
    r = _recipe(ch)  # no triggers: worth saying only when a piece repeats
    return ", then ".join(r) if r and len(r) <= 4 else None


def _check():
    t = chunks("R U R' U' R' F R2 U' R' U' R U R' F'")
    assert t[0] == {"moves": ["R", "U", "R'", "U'"], "name": "Sexy move"}, t
    assert sum(len(c["moves"]) for c in t) == 14
    f = chunks("F (R U R' U') F'")
    assert [c["moves"] for c in f] == [["F"], ["R", "U", "R'", "U'"], ["F'"]], f
    assert hook("F (R U R' U') F'") == "F … F' around Sexy move"
    assert hook("f (R U R' U') f'") == "f … f' around Sexy move"
    assert hook("R U R' U R U2 R'") is None and chunks("R U R' U R U2 R'")[0]["name"] == "Sune"
    assert hook("F (R U R' U') (R U R' U') F'") == "F … F' around Sexy move x2"
    assert len(chunks("R U R' U (R U2 R')")) == 1 and chunks("R U R' U (R U2 R')")[0]["name"] == "Sune"
    assert hook("R U2 (R2 U') (R2 U') R2 U2 R") == "R U2, then R2 U' x2, then R2 U2 R"
    assert hook("R' F' R L' U' L U R' F R") == "R' F' R … R' F R around Left sexy"
    assert hook("(R U R' U') R' F (R2 U' R') U' (R U R' F')") == "Starts with a Sexy move"
    for alg in ("x (R' U R') D2 (R U' R') D2 R2 x'", "R2 U (R U R' U') R' U' (R' U R')", "M2 U M2 U2 M2 U M2"):
        assert sum(len(c["moves"]) for c in chunks(alg)) == len([m for m in tokens(alg) if m not in "()"])
    print("ok")


if __name__ == "__main__":
    _check()
