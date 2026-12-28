"""The trainings that can be picked on the small screen, and what the screen asks the web server on this Pi.

A training is (type, amount): ("free", 0), ("distance", metres), ("time", seconds), or ("pyramid",
"hiit" or "steps", its parts), a part being (kind, "s" or "m", size). It is set like Start on the rowing page: the web
server checks for a connected rower, ends a running session, keeps the plan and taps Ready.
"""

import json
import logging
import os
import threading
import urllib.error
import urllib.request

logger = logging.getLogger(__name__)

FREE = ("free", 0)
NAMES = {"free": "Just row", "distance": "Distance", "time": "Time", "hiit": "HIIT", "pyramid": "Pyramid"}
STEP = {"distance": 500, "time": 300}      # the rowing page's parts: 500 m or 5 min
WARM = COOL = 5 * 60
STEPS = "Own steps"                        # made on the rowing page; here only to row the last one again


def hiit(hard, easy, rounds):
    out = [("warm", "s", WARM)]
    for i in range(rounds):
        out += [("rest", "s", easy)] * (i > 0) + [("work", "s", hard)]
    return tuple(out + [("cool", "s", COOL)])


def pyramid(unit, low, high, pace=125):
    """Up in steps of low and down again. A pause is half as long as the step before it (estimated with
    pace, in s per 500 m), in steps of 5 s and at least 10 s, as on the rowing page."""
    up = list(range(low, high + 1, low))
    steps, out = up + up[-2::-1], [("warm", "s", WARM)]
    for i, size in enumerate(steps):
        out.append(("work", unit, size))
        if i < len(steps) - 1:
            seconds = size if unit == "s" else size * pace / 500
            out.append(("rest", "s", max(10, int(seconds * 0.5 / 5 + 0.5) * 5)))
    return tuple(out + [("cool", "s", COOL)])


# the same presets as on the rowing page (static/rowing.js), without what was changed there
PRESETS = {
    "hiit": [("30 / 30", hiit(30, 30, 10)), ("40 / 20", hiit(40, 20, 10)), ("Tabata 20 / 10", hiit(20, 10, 8)),
             ("4 x 4 min", hiit(240, 180, 4))],
    "pyramid": [("1-4 min", pyramid("s", 60, 240)), ("1-5 min", pyramid("s", 60, 300)),
                ("250-1.000 m", pyramid("m", 250, 1000)), ("500-2.000 m", pyramid("m", 500, 2000))],
}
AMOUNTS = {
    "distance": [500, 1000, 2000, 3000, 5000, 6000, 10000, 15000, 21097, 42195],
    "time": [m * 60 for m in (5, 10, 15, 20, 30, 45, 60)],
    "hiit": [parts for _name, parts in PRESETS["hiit"]],
    "pyramid": [parts for _name, parts in PRESETS["pyramid"]],
}


def dots(n):
    return format(int(n), ",").replace(",", ".")


def size_text(unit, size):
    """"250 m", "30 s" or "4 min"."""
    if unit == "m":
        return dots(size) + " m"
    return "%d min" % (size // 60) if size >= 60 and size % 60 == 0 else "%d s" % size


def label(kind, amount=0):
    if kind == "distance":
        return dots(amount) + " m"
    if kind == "time":
        return "%d min" % round(amount / 60)
    return next((name for name, parts in PRESETS.get(kind, ()) if parts == amount), STEPS if kind == "steps" else NAMES.get(kind, ""))


def full_label(kind, amount=0):
    """With the kind in front where the label alone doesn't say it, e.g. "HIIT 40 / 20"."""
    text = label(kind, amount)
    return NAMES[kind] + " " + text if kind in PRESETS and text != NAMES[kind] else text


def plan(kind, amount):
    """What the rowing page would send for this training."""
    if kind in PRESETS or kind == "steps":
        return {"type": kind, "parts": [{"k": k, unit: size} for k, unit, size in amount]}
    key, parts = "m" if kind == "distance" else "s", []
    while amount > 0:
        parts.append({"k": "work", key: min(STEP[kind], amount)})
        amount -= STEP[kind]
    return {"type": kind, "parts": parts}


def from_plan(found):
    """The web server's {"type", "amount"} or {"type", "parts"} as a training; None for None."""
    if not found:
        return None
    if "parts" in found:
        parts = [(p["k"], "s" if "s" in p else "m", p.get("s") or p.get("m")) for p in found["parts"]]
        return found["type"], tuple((k, unit, int(size)) for k, unit, size in parts)
    return found["type"], found["amount"]


# --- the web server ---

def ask(path, body=None):
    """The answer of the web server, as JSON; OSError or ValueError if that didn't work."""
    url = "http://127.0.0.1:%s%s" % (os.environ.get("PIROWFLO_WEB_PORT", 80), path)
    request = urllib.request.Request(url, None if body is None else json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=15) as answer:
            return json.loads(answer.read())
    except urllib.error.HTTPError as e:
        raise OSError("%s %s" % (e, e.read(300).decode(errors="replace"))) from e


def send(kind, amount):
    """Set the training and say that the user is ready. Returns when it was set, the plan's "set"."""
    return ask("/api/rowing/start", plan(kind, amount))["plan"]["time"]


def pick_athlete(aid):
    ask("/api/athletes/current", {"id": aid})


def shut_down():
    ask("/api/shutdown", {})


class Info(threading.Thread):
    """The athletes, the last training and the records, asked in the background when refresh() is called."""

    RETRY_S = 20

    def __init__(self):
        super().__init__(name="Info", daemon=True)
        self.data = {}
        self.wanted = threading.Event()
        self.wanted.set()

    def refresh(self):
        self.wanted.set()

    def fetch(self):
        try:
            self.data = ask("/api/rowing/menu")
            return True
        except (OSError, ValueError) as e:       # the web server starts later than the screen
            logger.info("No menu from the web server yet: %s", e)
            return False

    def run(self):
        ok = True
        while True:
            self.wanted.wait(None if ok else self.RETRY_S)
            self.wanted.clear()
            ok = self.fetch()
