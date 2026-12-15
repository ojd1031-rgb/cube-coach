"""Cube Coach on a phone: the PC app's own code (cfop, vision, cube_coach) run in the browser by Pyodide.
This file only stands in for the Tk window and the camera thread; index.html shows the picture and the camera."""
import json, sys, time, types

import numpy as np
import cv2

# the window parts of cube_coach aren't used here, and don't exist in the browser
sys.modules.setdefault("tkinter", types.ModuleType("tkinter"))
sys.modules["PIL.ImageTk"] = types.ModuleType("PIL.ImageTk")

import coach_app as app  # cube_coach.pyw, copied under an importable name
import timer_core as tc
import vision


class _Now:  # the full-cube read runs in a thread on the PC; the browser has none, so it just runs
    def __init__(self, target, args=(), daemon=None):
        self.target, self.args = target, args

    def start(self):
        self.target(*self.args)


app.threading = types.SimpleNamespace(Thread=_Now)
app.SUPER = 1  # draw at the final size: the phone's screen is dense enough, and shrinking big pictures is slow here

# count every write to the saved files, so the page copies them to the phone's storage only when they change
_rev = [0]


def _counted(f):
    def wrapped(*a, **kw):
        out = f(*a, **kw)
        _rev[0] += 1
        return out
    return wrapped


app.save_settings = _counted(app.save_settings)
app.Coach._write_vault = _counted(app.Coach._write_vault)
tc.Store.save = _counted(tc.Store.save)

try:  # the page measured this phone: lay out to its exact shape, so the screen is filled to the bottom
    with open("screen.json") as _f:
        _shape = json.load(_f)
except (OSError, ValueError):
    _shape = {}
app.use_portrait(_shape.get("h", 1740), _shape.get("bottom", 0))  # the phone is held upright, on every tab
coach, screen, steady = app.Coach(), app.Screen(), vision.Steady()
practice = coach.practice
practice.phone = True
practice.tab = "Coach"  # the page draws the timer tabs itself (app.js): Python only runs the coach
app.Screen.paste_tabbar = lambda self, im, k: {}  # and the page's own tab bar sits on top
app.CARD_TAP = "Cards"  # a tap on a case opens its flashcards (cards.js), with the video one tap further
state = {"frame": None, "det": None, "dark": False, "last_found": time.time(), "n": 0, "shown": None,
         "live": False, "coach_key": None, "tab": None}
FILES = ("settings.json", "vault.json", "times.json")


def files():
    out = {}
    for name in FILES:
        try:
            with open(name, encoding="utf-8") as f:
                out[name] = f.read()
        except OSError:
            pass
    return out


def take_effects():
    out = []
    while practice.effects:
        out.append(list(practice.effects.pop(0)))
    return json.dumps(out)


def _picture(im, k, band=None):
    """What the page gets: nothing if the picture is the one it already shows, else its bytes, or only a band of
    rows (y0, y1 in layout units) when nothing outside that band can have changed. Moving fewer bytes is most of
    what keeps the phone smooth."""
    if im is state["shown"]:
        return {"img": None, "w": 0, "h": 0, "x": 0, "y": 0, "part": False}
    state["shown"] = im
    y = 0
    if band is not None:
        y = max(0, round(band[0] * k))
        im = im.crop((0, y, im.width, min(im.height, round(band[1] * k))))
    if im.mode != "RGBA":
        im = im.convert("RGBA")
    return {"img": im.tobytes(), "w": im.width, "h": im.height, "x": 0, "y": y, "part": band is not None}


def step(rgba, w, h, k, t=None):
    """One go round the PC app's loop. rgba: the camera picture (or None), k: screen pixels per layout unit,
    t: performance.now(), the clock the finger presses use. Returns the picture to show (RGBA bytes, or None
    when it hasn't changed), which case's flashcards to open, and what the page should do."""
    now = time.time()
    t = time.perf_counter() * 1000 if t is None else t
    new_tab = practice.tab != state["tab"]
    state["tab"] = practice.tab
    if practice.tab != "Coach":
        live = practice.tab == "Timer" and practice.showing_live(t)
        im = screen.compose(coach, None, None, now, k, web=True, t=t)
        # while the timer runs only the number changes: send just its band after the first frame
        band = (app.LIVE_Y - 160, app.LIVE_Y + 240) if live and state["live"] and not new_tab else None
        state["live"] = live
        return dict(_picture(im, k, band), clip=None, camera=False, camera_on=False, live=live, saved=_rev[0],
                    effects=take_effects())
    state["live"] = False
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
    cards = None
    if coach.sheet["open"] and coach.sheet.get("clip") is not None and not coach.sheet.get("puzzles"):
        cards, coach.sheet["clip"] = coach.sheet["clip"], None  # on the phone a case opens its flashcards (cards.js)
    im = screen.compose(coach, frame, det, now, k, web=True)
    band = None
    if not coach.sheet["open"]:  # the panel and tab bar only change when the screen's base does: send the top part
        if not new_tab and screen.key == state["coach_key"] and screen.pressed is None:
            band = (0, app.CAM_BOX[3] + 84)
        state["coach_key"] = screen.key
    else:
        state["coach_key"] = None
    return dict(_picture(im, k, band), clip=None, cards=cards, camera=not coach.sheet["open"], camera_on=not coach.sheet["open"],
                live=False,
                saved=_rev[0], effects=take_effects())


def arrive():
    """The Coach tab was opened again: it opens on the Algorithms, as it always has."""
    coach.sheet["open"] = True
    screen.key = None
    state["shown"] = state["coach_key"] = None


def relayout(h, bottom):
    """The phone's usable screen changed shape (it settles a moment after opening, or after turning): lay out again
    to fit it exactly, and forget every picture drawn for the old shape."""
    app.use_portrait(h, bottom)
    practice.key = practice._strip = screen.key = None
    screen._tb = None
    state["shown"] = state["coach_key"] = None
    return [app.W, app.H, *app.CAM_BOX]


def camera_failed(reason):
    """The phone said no to the camera: say how to allow it, on the coach's panel."""
    coach.note = ("Cube Coach can't use the camera. Allow it when it asks, or turn it on in Settings > Apps > Safari > "
                  "Camera, then open the Coach tab again." if "NotAllowed" in reason or "ermission" in reason else
                  f"The camera didn't start ({reason}). Open the Coach tab again to retry.")
    coach.panel_rev += 1


def unpress():
    """The finger lifted or slid off: no button is held down any more."""
    practice.pressed = screen.pressed = None


def click(x, y):
    """A tap at (x, y) in layout units: the same buttons as a mouse click on the PC."""
    unpress()
    if practice.tab != "Coach":
        practice.click(x, y)
        return
    near = app.hit_test(screen.buttons, x, y, app.SLOP)  # a near miss counts, as on the other tabs
    if near is not None:
        bx0, by0, bx1, by1 = screen.buttons[near]
        x, y = (bx0 + bx1) / 2, (by0 + by1) / 2
    for name, (bx0, by0, bx1, by1) in list(screen.buttons.items()):
        if bx0 <= x <= bx1 and by0 <= y <= by1:
            if name[0] == "apptab":
                practice.act(name)
            elif name == "reset":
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
        z = app.PANEL_ZOOM  # the panel is drawn zoomed: its buttons are in its own units
        if app.PX + bx0 * z <= x <= app.PX + bx1 * z and app.PY + by0 * z <= y <= app.PY + by1 * z:
            if name == "adv":
                coach.toggle_advanced()
            elif name == "vault":
                coach.toggle_vault()
            elif name == "save":
                coach.save_to_vault()
            elif name[0] == "del":
                coach.delete_from_vault(name[1])
            return


def press(x, y, t):
    """A finger goes down. True if the timer takes it (hold to start, or a stop); False for a tap on a button."""
    tm = practice.timer
    state["swiping"] = False
    if practice.tab != "Timer":
        if practice.tab == "Coach":
            if not coach.sheet["open"]:
                screen.pressed = app.hit_test(screen.buttons, x, y, app.SLOP)
        else:
            practice.pressed = practice.hit(x, y)
        return False
    if tm.state == "running":
        practice.press(t)
        return True
    name = practice.hit(x, y)
    state["on_scramble"] = name == "scramble"  # the scramble isn't a button: holding there starts the timer too
    if name is not None and name != "scramble":
        practice.pressed = name  # shade the button under the finger straight away, until it lifts
        return False
    if practice.ui["modal"] or practice.ui["detail"]:
        return False
    practice.press(t)
    return True


def finger_moved(dx, dy):
    """The finger the timer took is moving: once it's clearly a swipe, stop holding (no red flash, no start)."""
    tm = practice.timer
    if tm.state in ("holding", "inspect_hold") and max(abs(dx), abs(dy)) > 40:
        tm.state = "idle" if tm.state == "holding" else "inspect"
        state["swiping"] = True
        practice.rev += 1


def lift(dx, dy, t):
    """The finger the timer took comes up after moving (dx, dy) layout units: a swipe, or let go to start."""
    tm = practice.timer
    far = max(abs(dx), abs(dy)) > 80
    swiping = state.pop("swiping", False)
    if swiping and not far:
        return  # moved a little, then let go: nothing
    if swiping or (tm.state in ("holding", "inspect_hold") and far):
        if tm.state in ("holding", "inspect_hold"):
            tm.state = "idle" if tm.state == "holding" else "inspect"
        horizontal = abs(dx) > abs(dy)
        practice.swipe(("left" if dx < 0 else "right") if horizontal else ("down" if dy > 0 else "up"))
    else:
        quick_tap = tm.state == "holding" and tm.phase(t) != "ready" and max(abs(dx), abs(dy)) < 30
        practice.release(t)
        if quick_tap and state.get("on_scramble"):
            practice.tap_scramble(t)


def cancel_hold():
    """The phone took the touch away (a call, a system gesture): don't start the timer."""
    unpress()
    tm = practice.timer
    if tm.state in ("holding", "inspect_hold"):
        tm.state = "idle" if tm.state == "holding" else "inspect"


def answer(kind, text):
    practice.answer(kind, text)


def sync_info():
    return {"key": practice.settings.get("sync_key") or "", "gist": practice.settings.get("gist_id") or ""}


def sync_merge(remote_text):
    """Merge the gist's times into this phone's, and give back what the gist should hold now."""
    if remote_text:
        try:
            practice.store.take(json.loads(remote_text))
        except ValueError:
            pass
    return practice.store.text()


def sync_done(gist_id, error):
    practice.synced(gist_id or None, None, error or None)


def can_fling():
    """Whether a flick should keep scrolling after the finger lifts (lists and the Algorithms sheet)."""
    if practice.tab == "Coach":
        return bool(coach.sheet["open"] and coach.sheet.get("clip") is None and not coach.sheet.get("puzzles"))
    return practice.tab in ("Times", "Sessions") and not practice.ui["modal"] and not practice.ui["detail"]


def drag(dy):
    """A finger drag of dy layout units (up is negative): scrolls the sheet, or the vault a card at a time."""
    unpress()
    if practice.tab != "Coach":
        practice.scroll(-dy)
        return 1
    if coach.sheet["open"]:
        if coach.sheet.get("clip") is None and not coach.sheet.get("puzzles"):
            coach.sheet["scroll"] = max(0, min(coach.sheet["max"], coach.sheet["scroll"] - dy / app.SHEET_ZOOM))
        return 1
    if coach.vault_open and coach.vault and abs(dy) > 60:
        coach.vault_scroll = max(0, min(len(coach.vault) - 1, coach.vault_scroll + (1 if dy < 0 else -1)))
        return 1  # used up: the page starts counting again
    return 0


def back():
    """The phone's back gesture: close whatever is open on top, like Esc on the PC."""
    if practice.tab != "Coach":
        return practice.back()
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
