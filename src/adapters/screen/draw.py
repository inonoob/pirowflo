"""Drawing of the screens (128 x 64 pixels, 1 bit). Each function draws on a PIL ImageDraw."""

import os

from PIL import Image, ImageFont

W, H = 128, 64
ICON = dict(wifi="", play="", stop="", reboot="", dot="",
            ring="", box="", cbox="", warn="", lock="",
            pause="")
ICON.update(check="\uf00c", cross="\uf00d")


class Fonts:
    def __init__(self, text, icons, big):
        self._paths = dict(text=text, icons=icons, big=big)
        self._cache = {}

    def get(self, kind, size):
        key = (kind, size)
        if key not in self._cache:
            self._cache[key] = ImageFont.truetype(self._paths[kind], size)
        return self._cache[key]

    def px(self, size=10):
        return self.get("text", size)

    def fa(self, size=9):
        return self.get("icons", size)

    def big(self, size=14):
        return self.get("big", size)


def ctext(d, y, t, f, fill=1, x0=0, x1=W):
    w = d.textlength(t, font=f)
    d.text((x0 + (x1 - x0 - w) // 2, y), t, font=f, fill=fill)


def rtext(d, x, y, t, f, fill=1):
    d.text((x - d.textlength(t, font=f), y), t, font=f, fill=fill)


def fit(d, t, fonts, sizes, width):
    """The first font (from big to small) in which text t fits the width."""
    for s in sizes:
        f = fonts.big(s)
        if d.textlength(t, font=f) <= width:
            return f
    return fonts.big(sizes[-1])


def mmss(seconds):
    seconds = int(seconds or 0)
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return "%d:%02d:%02d" % (h, m, s) if h else "%d:%02d" % (m, s)


def pace_text(pace_s):
    if not pace_s or pace_s <= 0 or pace_s >= 600:
        return "-:--"
    return mmss(round(pace_s))


def distance_text(m):
    m = int(m or 0)
    return "%.1fk" % (m / 1000) if m >= 100000 else str(m)


def title_bar(d, fonts, title, right_icon=None, width=114):
    d.rectangle((0, 0, width - 1, 10), fill=1)
    d.text((2, 1), title, font=fonts.px(), fill=0)
    if right_icon:
        d.text((width - 13, 1), ICON[right_icon], font=fonts.fa(9), fill=0)


def key_rail(d, fonts, icons=("play", "stop", "reboot")):
    """Icons for the three keys on the right of the HAT."""
    d.line((114, 0, 114, 63), fill=1)
    for i, ic in enumerate(icons):
        d.text((118, 4 + i * 21), ICON[ic], font=fonts.fa(9), fill=1)


def ip_line(d, fonts, y, ip, x1=114):
    if ip:
        ctext(d, y, ip, fonts.px(), x1=x1)
    else:
        text = "No network"
        f = fonts.px()
        w = d.textlength(text, font=f) + 12
        x = (x1 - w) // 2
        d.text((x, y), ICON["warn"], font=fonts.fa(9), fill=1)
        d.text((x + 12, y), text, font=f, fill=1)


# ---- screens -----------------------------------------------------------------------------

def home(d, fonts, status_text, route, ip, sub=None, title="PiRowFlo"):
    """Home while PiRowFlo is not rowing: status, input > outputs, IP, key icons."""
    title_bar(d, fonts, title, "wifi" if ip else None)
    ctext(d, 15, status_text, fit(d, status_text, fonts, (14, 12, 10), 110), x1=114)
    ctext(d, 33, sub or route, fonts.px(), x1=114)
    d.line((0, 46, 113, 46), fill=1)
    ip_line(d, fonts, 51, ip)
    key_rail(d, fonts)


def waiting(d, fonts, route, ip, text, goal=None, record=None):
    """PiRowFlo runs, no strokes yet; text says what the input does (e.g. "start rowing"), goal is the
    training that is set (e.g. "5.000 m") and record the best time or distance for it."""
    d.text((1, 0), route, font=fonts.px(8), fill=1)
    if ip:
        d.text((117, 0), ICON["wifi"], font=fonts.fa(8), fill=1)
    d.line((0, 9, 127, 9), fill=1)
    if goal:
        f = fit(d, goal, fonts, (18, 16, 14, 12), 124)
        if d.textlength(goal, font=f) > 124:
            f = fonts.px()
        ctext(d, 14 + (20 - f.size) // 2, goal, f)
    else:
        ctext(d, 14, "-:--", fonts.big(20))
    ctext(d, 36, text, fonts.px())
    d.line((0, 48, 127, 48), fill=1)
    if record:
        ctext(d, 52, "Record " + record, fonts.px())
    else:
        ip_line(d, fonts, 52, ip, x1=W)


def smartrow_text(v):
    parts = ["/500m "]
    if v.get("stroke_length_cm"):
        parts.append("%.2fm" % (v["stroke_length_cm"] / 100))
    if v.get("work_j"):
        parts.append("%dJ" % round(v["work_j"]))
    if v.get("force_n"):
        parts.append("%dN" % round(v["force_n"]))
    return " ".join(parts)


def small_line(v):
    """The line below the pace: drive time and ratio from an S4, or stroke length, work and peak force
    of the last stroke from a SmartRow."""
    if v.get("work_j") or v.get("stroke_length_cm"):
        return smartrow_text(v)
    if v.get("ratio"):
        return "/500m  %.1fs 1:%.1f" % (v.get("drive_s") or 0, v["ratio"])
    return "/500m"


def cells(d, fonts, v):
    """The bottom row: strokes/min, metres, watts and, when it is known, the heart rate."""
    row = [("%d" % round(v.get("spm") or 0), "spm"), (distance_text(v.get("distance_m")), "m"),
           ("%d" % v["watts"] if v.get("watts") else "-", "W")]
    edges = [0, 43, 86, 129]
    if v.get("heart_rate"):
        row.append(("%d" % v["heart_rate"], "bpm"))
        edges = [0, 25, 66, 97, 129]
    d.line((0, 40, 127, 40), fill=1)
    for i, (value, unit) in enumerate(row):
        x0, x1 = edges[i], edges[i + 1] - 1
        if i:
            d.line((x0 - 1, 40, x0 - 1, 63), fill=1)
        size = next((s for s in (12, 10) if d.textlength(value, font=fonts.px(s)) <= x1 - x0), 8)
        ctext(d, 43 + (12 - size) // 2, value, fonts.px(size), x0=x0, x1=x1)
        ctext(d, 55, unit, fonts.px(8), x0=x0, x1=x1)


def live(d, fonts, top, v, paused, note=None):
    """Live workout: pace big with a line of details, then the bottom row. top: input > outputs, or what
    is left of the training; note replaces the details."""
    d.text((1, 0), top, font=fonts.px(8), fill=1)
    rtext(d, 127, 0, mmss(v.get("elapsed_s")), fonts.px(8))
    d.line((0, 9, 127, 9), fill=1)
    ctext(d, 12, pace_text(v.get("pace_s")), fonts.big(20))
    ctext(d, 31, note or ("paused" if paused else small_line(v)), fonts.px(8))
    cells(d, fonts, v)


def interval(d, fonts, name, left, following, v, hard, note=None):
    """A part of a pyramid or HIIT: what is left of it big, white while it is a hard one, with the pace
    and the next part below."""
    # a text with an f starts one pixel higher, which would be cut off
    d.text((1, max(0, -fonts.px(8).getbbox(name, mode="1")[1])), name, font=fonts.px(8), fill=1)
    rtext(d, 127, 0, mmss(v.get("elapsed_s")), fonts.px(8))
    d.line((0, 9, 127, 9), fill=1)
    if hard:
        d.rectangle((0, 9, 127, 40), fill=1)
    ink = 0 if hard else 1
    ctext(d, 12, left, fit(d, left, fonts, (20, 18, 16), 126), fill=ink)
    if note:
        ctext(d, 31, note, fonts.px(8), fill=ink)
    else:
        d.text((2, 31), pace_text(v.get("pace_s")) + " /500m", font=fonts.px(8), fill=ink)
        rtext(d, 126, 31, following, fonts.px(8), fill=ink)
    cells(d, fonts, v)


def summary(d, fonts, s):
    d.rectangle((0, 0, 127, 10), fill=1)
    ctext(d, 1, "New record!" if s.get("record") else "Workout done", fonts.px(), fill=0)
    rows = [("Time", mmss(s["elapsed_s"])), ("Distance", "%d m" % s["distance_m"]),
            ("Avg pace", pace_text(s["avg_pace_s"])), ("Avg power", "%d W" % s["avg_watts"] if s["avg_watts"] else "-")]
    for i, (k, value) in enumerate(rows):
        y = 14 + i * 12
        d.text((3, y), k, font=fonts.px(), fill=1)
        rtext(d, 125, y, value, fonts.px())


SETTINGS_ROWS = [  # (kind, key, label)
    ("input", "sr", "SmartRow"),
    ("input", "s4", "S4 Monitor"),
    ("input", "ftms", "FTMS rower"),
    ("input", "fec", "ANT+ rower"),
    ("input", "pmusb", "PM5 USB cable"),
    ("input", "pmble", "PM5 Bluetooth"),
    ("output", "ble", "Bluetooth LE"),
    ("output", "ant", "ANT+"),
]


def settings_screen(d, fonts, settings, cursor, locked):
    d.rectangle((0, 0, 127, 10), fill=1)
    d.text((2, 1), "Input / Output", font=fonts.px(), fill=0)
    if locked:
        d.text((117, 1), ICON["lock"], font=fonts.fa(9), fill=0)
    y = 11
    first = min(max(0, cursor - 3), len(SETTINGS_ROWS) - 5)      # five rows fit
    before = SETTINGS_ROWS[first][0]
    outputs = settings.outputs
    for i, (kind, key, label) in list(enumerate(SETTINGS_ROWS))[first:first + 5]:
        if kind != before:
            before = kind
            d.line((4, y + 1, 123, y + 1), fill=1)
            y += 3
        if kind == "input":
            icon = "dot" if settings.interface == key else "ring"
        else:
            on = {"ble": "BLE", "ant": "ANT+"}[key] in outputs
            icon = "cbox" if on else "box"
        fg = 1
        if i == cursor:
            d.rectangle((0, y, 127, y + 9), fill=1)
            fg = 0
        d.text((3, y), ICON[icon], font=fonts.fa(9), fill=fg)
        d.text((16, y + 1), label, font=fonts.px(), fill=fg)
        y += 10


MENU_ROWS = 5       # rows that fit below the title


def menu(d, fonts, title, rows, cursor):
    """A list to pick from: rows = [(label, picked, opens another list), ...]. It scrolls with the
    cursor; the bar on the right shows where you are."""
    d.rectangle((0, 0, 127, 10), fill=1)
    d.text((2, 1), title, font=fonts.px(), fill=0)
    first = min(max(0, cursor - MENU_ROWS // 2), max(0, len(rows) - MENU_ROWS))
    scrolls = len(rows) > MENU_ROWS
    right = 123 if scrolls else 127
    for i, (label, picked, opens) in enumerate(rows[first:first + MENU_ROWS]):
        y = 13 + i * 10
        fg = 1
        if first + i == cursor:
            d.rectangle((0, y, right, y + 9), fill=1)
            fg = 0
        d.text((3, y), ICON["dot" if picked else "ring"], font=fonts.fa(9), fill=fg)
        text, f = fit_text(d, fonts, label, right - 16 - (12 if opens else 2))
        d.text((16, y + 1), text, font=f, fill=fg)
        if opens:
            rtext(d, right - 3, y + 1, ">", fonts.px(), fill=fg)
    if scrolls:
        size = 50 * MENU_ROWS // len(rows)
        top = 13 + (50 - size) * first // (len(rows) - MENU_ROWS)
        d.rectangle((126, top, 127, top + size - 1), fill=1)


INPUT_STATES = {"searching": "searching", "connecting": "connecting", "connected": "connected",
                "lost": "lost", "resting": "asleep"}
INPUT_NAMES = {"sr": "SmartRow", "s4": "S4", "ftms": "FTMS", "fec": "ANT+", "pmusb": "PM5", "pmble": "PM5"}
NO_DATA_S = 5


def input_line(inp):
    """Short state of the input, e.g. "connected" or "no data" (connected, nothing arriving)."""
    state = inp.get("state")
    age = inp.get("data_age_s")
    if state == "connected" and (age is None or age > NO_DATA_S):
        return "no data"
    return INPUT_STATES.get(state, state or "?")


def fit_text(d, fonts, text, width):
    """(text, font): the normal font if the text fits, else the small one, cut if needed."""
    for size in (10, 8):
        if d.textlength(text, font=fonts.px(size)) <= width:
            return text, fonts.px(size)
    f = fonts.px(8)
    while text and d.textlength(text, font=f) > width:
        text = text[:-1]
    return text, f


def status_row(d, fonts, y, label, ok, text, detail=None):
    """One row of the connections page: label, a check or cross, then the state."""
    d.text((1, y), label, font=fonts.px(), fill=1)
    d.text((36, y - 1), ICON["check" if ok else "cross"], font=fonts.fa(9), fill=1)
    for i, t in enumerate([text] + ([detail] if detail else [])):
        t, f = fit_text(d, fonts, t, 127 - 46)
        d.text((46, y + 10 * i + (1 if f.size < 10 else 0)), t, font=f, fill=1)


def connections(d, fonts, conns, running):
    """Input, BLE and ANT+ status (third page)."""
    d.rectangle((0, 0, 127, 10), fill=1)
    d.text((2, 1), "Connections", font=fonts.px(), fill=0)
    if not running:
        ctext(d, 22, "PiRowFlo is", fonts.px())
        ctext(d, 34, "not running", fonts.px())
        # The pixel font draws 1 like I ("KEYI"), so show the key's play icon instead.
        # The pixel font draws 1 like I, so the 1 of KEY1 comes from the other font.
        f, one = fonts.px(), fonts.big(9)
        parts = [("KEY", f, 50), ("1", one, 50), (" starts it", f, 50)]
        x = int(W - sum(d.textlength(t, font=pf) + 1 for t, pf, _ in parts)) // 2
        for t, pf, y in parts:
            d.text((x, y), t, font=pf, fill=1)
            x += d.textlength(t, font=pf) + 1
        return
    if not conns:
        ctext(d, 28, "waiting for data...", fonts.px())
        return
    inp, ble, ant = conns.get("input", {}), conns.get("ble", {}), conns.get("ant", {})
    state = input_line(inp)
    name = inp.get("port") or inp.get("name") or ""
    status_row(d, fonts, 13, INPUT_NAMES.get(inp.get("kind"), "IN"), state == "connected",
               state, name)
    y = 35
    if ble.get("enabled"):
        clients = ble.get("clients") or []
        status_row(d, fonts, y, "BLE", bool(clients),
                   ", ".join(clients) if clients else "no device")
        y += 13
    if ant.get("enabled"):
        if ant.get("state") != "broadcasting":
            text, ok = ant.get("state", "?"), False
        else:
            extras = [t for t, on in (("watch", ant.get("watch_heard")), ("HR", ant.get("hr_strap"))) if on]
            # "on air" alone; with hints just the hints, so "watch + HR" fits the line
            text, ok = " + ".join(extras) if extras else "on air", True
        status_row(d, fonts, y, "ANT+", ok, text)


def access_point(d, fonts, ap, busy, ip):
    """The Pi's own Wi-Fi: what to type on the phone while it is on, else how to turn it on."""
    d.rectangle((0, 0, 127, 10), fill=1)
    d.text((2, 1), "Access point", font=fonts.px(), fill=0)
    if ap:
        d.text((114, 1), ICON["wifi"], font=fonts.fa(9), fill=0)
    if busy:
        ctext(d, 30, busy + "...", fonts.px())
    elif ap:
        for y, label, value in ((14, "Wi-Fi", ap["name"]), (27, "Password", ap["password"]), (40, "Open", ap["ip"])):
            value, f = fit_text(d, fonts, value, 124)       # an own password can need the whole line
            room = 124 - d.textlength(value, font=f)
            if d.textlength(label, font=fonts.px(8)) + 4 <= room:
                d.text((2, y + 1), label, font=fonts.px(8), fill=1)
            rtext(d, 126, y + (1 if f.size < 10 else 0), value, f)
        d.line((0, 52, 127, 52), fill=1)
        ctext(d, 55, "Press joystick: turn off", fonts.px(8))
    else:
        ctext(d, 17, "Press joystick", fonts.px())
        ctext(d, 30, "to turn it on", fonts.px())
        d.line((0, 46, 127, 46), fill=1)
        ip_line(d, fonts, 51, ip, x1=W)


ROWER_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "saver", "rower.png")
ROWER_H = 54            # height of one picture in it, see saver/make_rower.py
_rower = None


def rower_pictures():
    """The pictures of the turning rower, as one strip; an empty one if the file can't be read."""
    global _rower
    if _rower is None:
        try:
            with Image.open(ROWER_FILE) as img:
                _rower = img.convert("1")
        except OSError:
            _rower = Image.new("1", (W, ROWER_H))
    return _rower


def saver(img, d, fonts, text, picture, step):
    """Screensaver: a turning rower and one small line. Every minute they change places and the text
    moves sideways, so no pixel burns in."""
    strip = rower_pictures()
    top = ROWER_H * (picture % (strip.height // ROWER_H))
    text_first = step % 2
    img.paste(strip.crop((0, top, W, top + ROWER_H)), (0, H - ROWER_H if text_first else 0))
    f = fonts.px(8)
    x = 1 + (step * 37) % max(1, int(W - d.textlength(text, font=f) - 1))
    d.text((x, 0 if text_first else H - 8), text, font=f, fill=1)


def message(d, fonts, text):
    """A box over the middle of the screen."""
    f = fonts.px()
    lines = text.split("\n")
    w = max(d.textlength(t, font=f) for t in lines) + 10
    h = 11 * len(lines) + 6
    x0, y0 = (W - w) // 2, (H - h) // 2
    d.rectangle((x0 - 1, y0 - 1, x0 + w + 1, y0 + h + 1), fill=0)
    d.rectangle((x0, y0, x0 + w, y0 + h), fill=1)
    for i, t in enumerate(lines):
        ctext(d, y0 + 4 + i * 11, t, f, fill=0)


def startup(d, fonts):
    ctext(d, 14, "PiRowFlo", fonts.big(14))
    ctext(d, 38, "starting...", fonts.px())
