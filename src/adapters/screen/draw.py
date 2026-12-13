"""Drawing of the screens (128 x 64 pixels, 1 bit). Each function draws on a PIL ImageDraw."""

from PIL import ImageFont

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

def home(d, fonts, status_text, route, ip, sub=None):
    """Home while PiRowFlo is not rowing: status, input > outputs, IP, key icons."""
    title_bar(d, fonts, "PiRowFlo", "wifi" if ip else None)
    ctext(d, 15, status_text, fit(d, status_text, fonts, (14, 12, 10), 110), x1=114)
    ctext(d, 33, sub or route, fonts.px(), x1=114)
    d.line((0, 46, 113, 46), fill=1)
    ip_line(d, fonts, 51, ip)
    key_rail(d, fonts)


def waiting(d, fonts, route, ip, text):
    """PiRowFlo runs, no strokes yet; text says what the input does (e.g. "start rowing")."""
    d.text((1, 0), route, font=fonts.px(8), fill=1)
    if ip:
        d.text((117, 0), ICON["wifi"], font=fonts.fa(8), fill=1)
    d.line((0, 9, 127, 9), fill=1)
    ctext(d, 14, "-:--", fonts.big(20))
    ctext(d, 36, text, fonts.px())
    d.line((0, 48, 127, 48), fill=1)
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


def live(d, fonts, route, v, paused, note=None):
    """Live workout: pace big (with drive time and ratio from an S4, or stroke length, work and
    peak force from a SmartRow), then strokes/min, metres and watts."""
    d.text((1, 0), route, font=fonts.px(8), fill=1)
    rtext(d, 127, 0, mmss(v.get("elapsed_s")), fonts.px(8))
    d.line((0, 9, 127, 9), fill=1)
    ctext(d, 12, pace_text(v.get("pace_s")), fonts.big(20))
    if note:
        ctext(d, 31, note, fonts.px(8))
    elif paused:
        ctext(d, 31, "paused", fonts.px(8))
    elif v.get("ratio"):
        # S4 only: drive time and recovery:drive ratio next to the pace unit
        ctext(d, 31, "/500m  %.1fs 1:%.1f" % (v.get("drive_s") or 0, v["ratio"]), fonts.px(8))
    elif v.get("work_j") or v.get("stroke_length_cm"):
        # SmartRow only: stroke length, work and peak force of the last stroke
        ctext(d, 31, smartrow_text(v), fonts.px(8))
    else:
        ctext(d, 31, "/500m", fonts.px(8))
    d.line((0, 40, 127, 40), fill=1)
    d.line((42, 40, 42, 63), fill=1)
    d.line((85, 40, 85, 63), fill=1)
    spm = v.get("spm") or 0
    cells = [("%d" % round(spm), "spm"), (distance_text(v.get("distance_m")), "m"),
             ("%d" % (v.get("watts") or 0), "W")]
    for i, (value, unit) in enumerate(cells):
        x0 = i * 43
        ctext(d, 43, value, fonts.px(12), x0=x0, x1=x0 + 42)
        ctext(d, 55, unit, fonts.px(8), x0=x0, x1=x0 + 42)


def summary(d, fonts, s):
    d.rectangle((0, 0, 127, 10), fill=1)
    ctext(d, 1, "Workout done", fonts.px(), fill=0)
    rows = [("Time", mmss(s["elapsed_s"])), ("Distance", "%d m" % s["distance_m"]),
            ("Avg pace", pace_text(s["avg_pace_s"])), ("Avg power", "%d W" % s["avg_watts"])]
    for i, (k, value) in enumerate(rows):
        y = 14 + i * 12
        d.text((3, y), k, font=fonts.px(), fill=1)
        rtext(d, 125, y, value, fonts.px())


SETTINGS_ROWS = [  # (kind, key, label)
    ("input", "sr", "SmartRow"),
    ("input", "s4", "S4 Monitor"),
    ("input", "ftms", "FTMS rower"),
    ("output", "ble", "Bluetooth LE"),
    ("output", "ant", "ANT+"),
]


def settings_screen(d, fonts, settings, cursor, locked):
    d.rectangle((0, 0, 127, 10), fill=1)
    d.text((2, 1), "Input / Output", font=fonts.px(), fill=0)
    if locked:
        d.text((117, 1), ICON["lock"], font=fonts.fa(9), fill=0)
    y = 11
    for i, (kind, key, label) in enumerate(SETTINGS_ROWS):
        if i == 3:
            d.line((4, y + 1, 123, y + 1), fill=1)
            y += 3
        if kind == "input":
            icon = "dot" if settings.interface == key else "ring"
        else:
            on = settings.BluetoothOn if key == "ble" else settings.AntplusOn
            icon = "cbox" if on else "box"
        fg = 1
        if i == cursor:
            d.rectangle((0, y, 127, y + 9), fill=1)
            fg = 0
        d.text((3, y), ICON[icon], font=fonts.fa(9), fill=fg)
        d.text((16, y + 1), label, font=fonts.px(), fill=fg)
        y += 10


INPUT_STATES = {"searching": "searching", "connecting": "connecting", "connected": "connected",
                "lost": "lost", "resting": "asleep"}
INPUT_NAMES = {"sr": "SmartRow", "s4": "S4", "ftms": "FTMS"}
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


def saver(d, fonts, line1, line2, step):
    """Screensaver: two small lines that move every minute, so no pixel burns in."""
    f = fonts.px()
    w = max(d.textlength(line1, font=f), d.textlength(line2, font=f))
    xs = max(1, int(W - w))
    x = (step * 37) % xs
    y = (step * 11) % (H - 20)
    d.text((x, y), line1, font=f, fill=1)
    d.text((x, y + 10), line2, font=f, fill=1)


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
