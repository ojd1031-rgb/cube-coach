"""Cube Coach on a phone: the PC app's own code (cfop, vision, cube_coach) run in the browser by Pyodide.
This file only stands in for the Tk window and the camera thread; index.html shows the picture and the camera."""
import sys, time, types

import numpy as np
import cv2

# the window parts of cube_coach aren't used here, and don't exist in the browser
sys.modules.setdefault("tkinter", types.ModuleType("tkinter"))
sys.modules["PIL.ImageTk"] = types.ModuleType("PIL.ImageTk")

import coach_app as app  # cube_coach.pyw, copied under an importable name
import vision


class _Now:  # the full-cube read runs in a thread on the PC; the browser has none, so it just runs
    def __init__(self, target, args=(), daemon=None):
        self.target, self.args = target, args

    def start(self):
        self.target(*self.args)


app.threading = types.SimpleNamespace(Thread=_Now)

coach, screen, steady = app.Coach(), app.Screen(), vision.Steady()
state = {"frame": None, "det": None, "dark": False, "last_found": time.time(), "n": 0}
FILES = ("settings.json", "vault.json")


def files():
    out = {}
    for name in FILES:
        try:
            with open(name, encoding="utf-8") as f:
                out[name] = f.read()
        except OSError:
            pass
    return out


def step(rgba, w, h, k):
    """One go round the PC app's loop. rgba: the camera picture (or None), k: screen pixels per layout unit.
    Returns the picture to show (RGBA bytes) and where a clip should play."""
    now = time.time()
    frame = None
    if rgba is not None:
        rgba = rgba.to_py() if hasattr(rgba, "to_py") else rgba
        frame = cv2.cvtColor(np.frombuffer(rgba, np.uint8).reshape(h, w, 4), cv2.COLOR_RGBA2BGR)
    det = None
    if frame is not None and not coach.sheet["open"]:  # no need to look for the cube under the sheet
        allow = coach.calibrating or coach.settings.get("step") == "F2L" or \
            (coach.mode == "full" and coach.settings.get("step") == "Auto")
        det = vision.find_face(frame, allow)
        if det is not None and not steady.check(det, frame, now):
            det = None
        if det is not None:
            det = (app.frame_colors(frame, det), det[1], det[2], det[3])
            state["last_found"] = now
        state["n"] += 1
        if state["n"] % 5 == 0:
            state["dark"] = float(frame[::16, ::16].mean()) < 30
        coach.see(det, now)
    coach.tick(now)
    screen.dim = state["dark"] and now - state["last_found"] > 3
    im = screen.compose(coach, frame, det, now, k, web=True).convert("RGBA")
    clip = None
    if coach.sheet["open"] and coach.sheet.get("clip") is not None and not coach.sheet.get("puzzles"):
        clip = dict(app.SHEET[coach.sheet["clip"]]["video"], box=list(coach.sheet["video_box"]))
    return {"img": im.tobytes(), "w": im.width, "h": im.height, "clip": clip,
            "camera": not coach.sheet["open"]}


def click(x, y):
    """A tap at (x, y) in layout units: the same buttons as a mouse click on the PC."""
    for name, (bx0, by0, bx1, by1) in list(screen.buttons.items()):
        if bx0 <= x <= bx1 and by0 <= y <= by1:
            if name == "reset":
                coach.reset()
            elif name == "debug":
                coach.note = "Bad-scan reports only save on the PC version."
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
                coach.toggle_mastered(app.SHEET[name[1]])
            elif name[0] == "clip":
                coach.sheet.update(clip=name[1], clip_error=None)
            elif name == "clipclose":
                coach.sheet["clip"] = None
            elif name[0] == "puzzles":
                coach.sheet["puzzles"] = name[1]
            elif name == "puzzleclose":
                coach.sheet["puzzles"] = None
            elif name == "full":
                return "full"  # the page does this one
            else:
                coach.set_step(name[1])
            return
    for name, (bx0, by0, bx1, by1) in ([] if coach.sheet["open"] else list(coach.buttons.items())):
        if app.PX + bx0 <= x <= app.PX + bx1 and app.PY + by0 <= y <= app.PY + by1:
            if name == "adv":
                coach.toggle_advanced()
            elif name == "vault":
                coach.toggle_vault()
            elif name == "save":
                coach.save_to_vault()
            elif name[0] == "del":
                coach.delete_from_vault(name[1])
            return


def drag(dy):
    """A finger drag of dy layout units (up is negative): scrolls the sheet, or the vault a card at a time."""
    if coach.sheet["open"]:
        if coach.sheet.get("clip") is None and not coach.sheet.get("puzzles"):
            coach.sheet["scroll"] = max(0, min(coach.sheet["max"], coach.sheet["scroll"] - dy))
        return 1
    if coach.vault_open and coach.vault and abs(dy) > 60:
        coach.vault_scroll = max(0, min(len(coach.vault) - 1, coach.vault_scroll + (1 if dy < 0 else -1)))
        return 1  # used up: the page starts counting again
    return 0


def back():
    """The phone's back gesture: close whatever is open on top, like Esc on the PC."""
    if coach.sheet.get("puzzles"):
        coach.sheet["puzzles"] = None
    elif coach.sheet.get("clip") is not None:
        coach.sheet["clip"] = None
    elif coach.sheet["open"]:
        coach.sheet["open"] = False
    else:
        return False
    screen.key = None
    return True
