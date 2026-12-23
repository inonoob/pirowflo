"""Maintenance reminders and the lifetime odometer of each rower (web page, Maintenance tab).

Everything here is optional and off by default: until the switch on the System tab is turned
on, the web page shows nothing of it. Only the odometer counts in the background, so the
kilometres are there when someone turns it on.

Stored in maintenance.json at the top of the repository (not in git, kept by updates):

    {"enabled": false, "note": true, "current": "rower-1",
     "rowers": {"rower-1": {
         "kind": "rower", "name": "My rower", "type": "waterrower", "model": "original",
         "start_m": 1850000, "counted_m": 2368000, "duration_s": 1123200, "strokes": 1060000,
         "sessions": 412, "since": 1709370000,
         "water_l": 17, "dyed": false, "water_changed": 1773100000, "tablets": 1,
         "checks": {"bolts": {"on": true, "km": 2000, "months": 12,
                              "done_at": 1767400000, "done_m": 2158000}, ...}},
                "s4": {"kind": "s4", "name": "S4 Monitor", "same_as": "rower-1", ...},
                "sr-aabbccddeeff": {"kind": "sr", "name": "SmartRow", "same_as": "rower-1", ...}}}

Rowers ("rower-<n>", kind "rower") are what the user owns; "My rower" is always there and
more can be added. Sensors are the inputs PiRowFlo reads: "s4" for the S4 Monitor,
"sr-<address>" / "ftms-<address>" for Bluetooth rowers, "ftms-name-<name>" for phones and
tablets whose address changes (the same ids as devices.json). Each sensor belongs to one
rower (same_as); an S4, a SmartRow and a tablet's rebroadcast on the same WaterRower all
belong to that one rower. New sensors and the Devices tab's favourites go to the current
rower. The training recorder calls count_session() after each saved session; it never
touches the rowing data.
"""

import json
import logging
import os
import re
import threading
import time

logger = logging.getLogger(__name__)

REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
MAINTENANCE_FILE = os.environ.get("PIROWFLO_MAINTENANCE_FILE", os.path.join(REPO_DIR, "maintenance.json"))

DAY = 86400
MONTH = 30.44 * DAY
SOON = 0.9                 # "due soon" from 90 % of the interval
MAX_ROWERS = 20
MAX_TEXT = 40

TYPES = {
    "waterrower": "WaterRower",
    "water": "Other water rower",
    "air": "Air / fan rower",
    "magnetic": "Magnetic rower",
    "other": "Other",
}
WATER_TYPES = ("waterrower", "water")

# WaterRower series and their parts drawings (waterrowerservice.com, WaterRower's service site)
MODELS = {
    "original": ("Original series (Oak, Walnut, Club, Natural, ...)",
                 "https://waterrowerservice.com/original-series-drawings-original/"),
    "hybrid": ("Hybrid series", "https://waterrowerservice.com/hybrid-series-drawings/"),
    "metallic": ("Metallic series (S1, M1, A1, ...)", "https://waterrowerservice.com/metallic-series-drawings/"),
    "lite": ("Lite series", "https://waterrowerservice.com/lite-series/"),
}
# Water care advice: WaterRower's own words, not ours
WATER_HELP = "https://waterrowerservice.com/faq/"
WATER_L_MIN, WATER_L_MAX = 10, 19     # manual: 16 to 19 L, 17 L standard; never above 19 L

ALL = tuple(TYPES)
# id: label, rower types, km, months (defaults; each can be changed or turned off per rower)
CHECKS = {
    "chlorine": ("Chlorine tablet", WATER_TYPES, 0, 6),
    "bolts": ("Tighten frame bolts", ALL, 2000, 12),
    "seat": ("Seat rollers", ALL, 0, 12),
    "strap": ("Strap and bungee", ALL, 1500, 12),
    "rail": ("Clean the rail", ALL, 0, 3),
    "fan": ("Clean the fan", ("air",), 0, 12),
    "chain": ("Clean and oil the chain", ("air",), 600, 6),
}

_lock = threading.Lock()


# --- the file -------------------------------------------------------------------------------

def _num(v, lo=0, hi=1e12, default=0):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    if v != v or v < lo or v > hi:
        return default
    return v


def _text(value, fallback=""):
    value = re.sub(r"[\x00-\x1f]", "", str(value or "")).strip()
    return value[:MAX_TEXT] or fallback


def empty():
    return {"enabled": False, "note": True, "current": None, "rowers": {}}


def _clean_check(c):
    c = c if isinstance(c, dict) else {}
    return {"on": bool(c.get("on", True)),
            "km": int(_num(c.get("km"), 0, 100000)),
            "months": int(_num(c.get("months"), 0, 120)),
            "done_at": _num(c.get("done_at"), 0, 4e9, None),
            "done_m": _num(c.get("done_m"), -1e10, 1e10, None)}  # below 0 after Reset lifetime


def _clean_rower(r):
    r = r if isinstance(r, dict) else {}
    out = {
        "kind": r.get("kind") if r.get("kind") in ("rower", "s4", "sr", "ftms") else "s4",
        "name": _text(r.get("name"), "Rower"),
        "type": r.get("type") if r.get("type") in TYPES else None,
        "model": r.get("model") if r.get("model") in MODELS else None,
        "start_m": _num(r.get("start_m"), 0, 1e10),
        "counted_m": _num(r.get("counted_m"), 0, 1e10),
        "duration_s": _num(r.get("duration_s"), 0, 1e10),
        "strokes": int(_num(r.get("strokes"), 0, 1e10)),
        "sessions": int(_num(r.get("sessions"), 0, 1e7)),
        "since": _num(r.get("since"), 0, 4e9, time.time()),
        "water_l": _num(r.get("water_l"), WATER_L_MIN, WATER_L_MAX, None),
        "dyed": bool(r.get("dyed")),
        "water_changed": _num(r.get("water_changed"), 0, 4e9, None),
        "tablets": int(_num(r.get("tablets"), 0, 1000)),
        "checks": {},
        "same_as": r.get("same_as") if valid_id(r.get("same_as")) else None,
    }
    checks = r.get("checks") if isinstance(r.get("checks"), dict) else {}
    for cid in CHECKS:
        if cid in checks:
            out["checks"][cid] = _clean_check(checks[cid])
    return out


def _clean(data):
    out = empty()
    if not isinstance(data, dict):
        return out
    out["enabled"] = bool(data.get("enabled"))
    out["note"] = bool(data.get("note", True))
    rowers = data.get("rowers") if isinstance(data.get("rowers"), dict) else {}
    for rid, r in list(rowers.items())[:MAX_ROWERS]:
        if valid_id(rid):
            out["rowers"][rid] = _clean_rower(r)
    cur = data.get("current")
    out["current"] = cur if cur in out["rowers"] else next(iter(out["rowers"]), None)
    return out


def valid_id(rid):
    return isinstance(rid, str) and bool(re.fullmatch(r"rower-[0-9]{1,2}|(s4|sr|ftms)(-[a-z0-9._-]{1,50})?", rid))


def resolve(data, rid):
    """The rower an input counts on: itself, or the rower it was linked to ("same rower as",
    e.g. an S4 and a SmartRow on the same WaterRower)."""
    for _ in range(5):
        r = data["rowers"].get(rid)
        if not r or not r.get("same_as") or r["same_as"] not in data["rowers"] or r["same_as"] == rid:
            return rid
        rid = r["same_as"]
    return rid


def load(path=None):
    try:
        with open(path or MAINTENANCE_FILE) as f:
            return _clean(json.load(f))
    except (OSError, ValueError):
        return empty()


def save(data, path=None):
    path = path or MAINTENANCE_FILE
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


DEVICES_PATH = None   # devices.json (tests point this elsewhere)


def saved_rowers(prefer_kind=None):
    """The rowers saved on the Devices tab, preferred first: [(id, kind, nick)]. Preferred = the
    kind of rower chosen on the Connections page (prefer_kind), then the default (★) of each kind.
    The S4 is one rower whatever its USB serial."""
    try:
        from adapters import devices
        saved = devices.load(DEVICES_PATH)["saved"]
    except Exception as e:  # the Maintenance tab works without saved devices
        logger.debug("saved devices: %s", e)
        return []
    out, seen = [], set()
    for d in sorted(saved, key=lambda d: (d.get("kind") != prefer_kind, not d.get("default"))):
        if d.get("kind") not in ("s4", "sr", "ftms"):
            continue
        rid = "s4" if d["kind"] == "s4" else d["id"]
        if rid not in seen and valid_id(rid):
            seen.add(rid)
            out.append((rid, d["kind"], d.get("nick") or d.get("name")))
    return out


def is_rower(r):
    return r.get("kind") == "rower"


def _rowers(data):
    return [rid for rid, r in data["rowers"].items() if is_rower(r)]


def _primary(data):
    """The rower new sensors go to: the current rower, else the first one."""
    cur = resolve(data, data["current"]) if data["current"] in data["rowers"] else None
    if cur and is_rower(data["rowers"][cur]):
        return cur
    return next(iter(_rowers(data)), None)


def _new_rower_id(data):
    n = 1
    while "rower-%d" % n in data["rowers"]:
        n += 1
    return "rower-%d" % n


def _add_rower(data, name=None, from_entry=None, now=None):
    """A new rower; from_entry: an old-style entry (a sensor that was its own rower) whose
    settings and km it takes over."""
    rid = _new_rower_id(data)
    r = _clean_rower(dict(from_entry or {}, kind="rower", same_as=None,
                          since=(from_entry or {}).get("since", now or time.time())))
    r["name"] = _text(name, "My rower" if rid == "rower-1" else "Rower %s" % rid.split("-")[1])
    data["rowers"][rid] = r
    return rid


def _join(data, rid, target):
    """Old-style entry rid becomes a sensor of rower target; its km so far move there."""
    r, t = data["rowers"][rid], data["rowers"][target]
    for k in ("counted_m", "duration_s", "strokes", "sessions"):
        t[k] += r[k]
        r[k] = 0
    t["since"] = min(t["since"], r["since"])
    for o in data["rowers"].values():   # sensors that counted on rid follow it
        if o.get("same_as") == rid:
            o["same_as"] = target
    if data["current"] == rid:
        data["current"] = target
    data["rowers"][rid] = dict(new_rower(r["kind"], r["name"], r["since"]), same_as=target)


def _add_input(data, rid, kind, name, now=None):
    """A new sensor (S4, a SmartRow, an FTMS rower or tablet): it belongs to the current
    rower until the user assigns it to another one."""
    if not _rowers(data):
        data["current"] = _add_rower(data, now=now)
    r = data["rowers"][rid] = new_rower(kind, name, now)
    r["same_as"] = _primary(data)
    return r


def _migrate(data, now=None):
    """Files from before rowers and sensors kept a rower per input. They become one rower,
    "My rower": the set-up (or current) entry gives its settings, all of them their km. A
    second rower is added on the page and its sensors assigned to it."""
    old = [rid for rid, r in data["rowers"].items() if not is_rower(r) and resolve(data, rid) == rid]
    if not old:
        return
    cur = resolve(data, data["current"]) if data["current"] in data["rowers"] else None
    first = cur if cur in old and data["rowers"][cur]["type"] else \
        next((x for x in old if data["rowers"][x]["type"]), cur if cur in old else old[0])
    main = _add_rower(data, None, dict(data["rowers"][first], counted_m=0, duration_s=0, strokes=0, sessions=0), now)
    for x in [first] + [x for x in old if x != first]:
        _join(data, x, main)
    data["current"] = main


def _with_saved(data, now=None, prefer_kind=None):
    """Make sure there is a rower ("My rower") and every sensor belongs to one. Sensors that
    are Devices tab favourites show their nicknames. (Favourites become sensors when the user
    adds them to a rower, or when PiRowFlo rows with them.)"""
    _migrate(data, now)
    if not _rowers(data):
        data["current"] = _add_rower(data, now=now)
    for rid, kind, nick in saved_rowers(prefer_kind):
        r = data["rowers"].get(rid)
        if r is not None and nick and not is_rower(r):
            r["name"] = _text(nick, r["name"])
    main = _primary(data)
    for rid, r in data["rowers"].items():
        if not is_rower(r) and not is_rower(data["rowers"].get(r["same_as"]) or {}):
            r["same_as"] = main
    cur = data["current"]
    data["current"] = resolve(data, cur) if cur in data["rowers"] else main
    return data


def _change(fn, path=None):
    with _lock:
        data = _with_saved(load(path))
        fn(data)
        save(data, path)
        return data


# --- rowers ---------------------------------------------------------------------------------

def rower_id(kind, address=None, name=None, changing=None):
    """The rower's id from the input PiRowFlo used, the same as in devices.json.

    address: Bluetooth address for sr / ftms. Phones and tablets (the SmartRow app's FTMS
    rebroadcast, for example) change their address every few minutes, so those are known by
    their name ("ftms-name-android-tablet"). changing: whether the address changes (from the
    search); None = guess from the address.
    """
    if kind not in ("s4", "sr", "ftms"):
        return None
    if kind == "s4":
        return "s4"
    from adapters import devices
    if changing is None:
        changing = devices.changing_address(address)
    if changing and devices._real_name(kind, name):
        return devices.name_id(kind, name)
    if address and re.fullmatch(r"([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}", str(address)):
        return kind + "-" + str(address).replace(":", "").lower()
    return kind


def suggest_type(kind, name=None):
    """What kind of rower it most likely is. The user confirms it on the web page."""
    if kind == "s4":
        return "waterrower"          # the S4 Monitor only comes on WaterRowers
    if kind == "ftms":
        n = (name or "").lower()
        if any(k in n for k in ("waterrower", "wrx", "comms", "s4 ")):
            return "waterrower"
        if any(k in n for k in ("pm5", "concept2", "c2 ")):
            return "air"
    return None                       # SmartRow fits many rowers: ask


def _default_name(kind, name):
    return _text(name, {"rower": "My rower", "s4": "S4 Monitor", "sr": "SmartRow", "ftms": "FTMS rower"}[kind])


def new_rower(kind, name=None, now=None):
    r = _clean_rower({"kind": kind, "name": _default_name(kind, name), "since": now or time.time()})
    return r


def odometer_m(r):
    return r["start_m"] + r["counted_m"]


def _init_checks(r, now):
    """Give the rower the checks of its type (new ones start counting now)."""
    for cid, (_label, types, km, months) in CHECKS.items():
        if r["type"] in types and cid not in r["checks"]:
            r["checks"][cid] = {"on": True, "km": km, "months": months,
                                "done_at": r["water_changed"] if cid == "chlorine" and r["water_changed"] else now,
                                "done_m": odometer_m(r)}


def count_session(kind, address=None, name=None, distance_m=0, duration_s=0, strokes=0, path=None, now=None,
                  changing=None):
    """Add a saved session to the rower's odometer (creates the rower the first time).
    Returns the rower's tags for the training (water level), or {}."""
    rid = rower_id(kind, address, name, changing)
    if not rid or not distance_m or distance_m <= 0:
        return {}
    now = now or time.time()
    tags = {}

    def fn(data):
        if rid not in data["rowers"]:
            if len(data["rowers"]) >= MAX_ROWERS:
                return
            _add_input(data, rid, kind, name, now)
        target = resolve(data, rid)
        if not is_rower(data["rowers"][target]):
            return
        r = data["rowers"][target]
        r["counted_m"] += float(distance_m)
        r["duration_s"] += float(duration_s or 0)
        r["strokes"] += int(strokes or 0)
        r["sessions"] += 1
        r["since"] = min(r["since"], now)
        data["current"] = target
        if r["type"] in WATER_TYPES and r["water_l"]:
            tags["water_l"] = r["water_l"]
        if r["type"]:
            tags["rower_type"] = r["type"]   # for the FIT file's manufacturer
    _change(fn, path)
    return tags


# --- states for the web page -----------------------------------------------------------------

def check_state(r, cid, now=None):
    now = now or time.time()
    c = r["checks"][cid]
    label, _types, _km, _months = CHECKS[cid]
    since_m = max(0.0, odometer_m(r) - (c["done_m"] if c["done_m"] is not None else odometer_m(r)))
    since_s = max(0.0, now - (c["done_at"] or now))
    parts = []
    if c["km"]:
        parts.append(since_m / (c["km"] * 1000.0))
    if c["months"]:
        parts.append(since_s / (c["months"] * MONTH))
    frac = max(parts) if parts else 0.0
    state = "overdue" if frac >= 1 else ("soon" if frac >= SOON else "ok")
    if cid == "chlorine" and r["dyed"]:
        state = "paused"              # chlorine and blue dye cancel each other out
    # what the note says: the part that is furthest along
    km_part = c["km"] and since_m / (c["km"] * 1000.0) >= (since_s / (c["months"] * MONTH) if c["months"] else 0)
    if km_part:
        progress = "%s m since last time" % _thousands(since_m)
    else:
        progress = _ago(since_s) + " since last time"
    return {"id": cid, "label": label, "on": c["on"], "km": c["km"], "months": c["months"],
            "done_at": c["done_at"], "done_m": c["done_m"], "since_m": round(since_m),
            "since_s": round(since_s), "frac": round(min(frac, 9.99), 3), "state": state,
            "progress": progress}


def _thousands(x):
    return "{:,}".format(int(round(x))).replace(",", ".")    # 1.145.969, like the web page


def _ago(s):
    days = int(s // DAY)
    if days < 14:
        return "%d day%s" % (days, "" if days == 1 else "s")
    if days < 60:
        return "%d weeks" % (days // 7)
    return "%d months" % int(s // MONTH)


def note_text(st):
    if st["id"] == "chlorine":
        return "Chlorine tablet due"
    return "%s: %s" % (st["label"], st["progress"])


def view(path=None, now=None, prefer_kind=None):
    """Everything the Maintenance tab shows: the rowers, and the sensors (inputs rowed with
    PiRowFlo and the Devices tab's favourites, preferred first) with the rower each belongs to."""
    now = now or time.time()
    data = _with_saved(load(path), now, prefer_kind)
    order = [rid for rid, _k, _n in saved_rowers(prefer_kind)]
    sensors = [{"id": x, "name": o["name"], "kind": o["kind"], "rower": resolve(data, x)}
               for x, o in sorted(((x, o) for x, o in data["rowers"].items() if not is_rower(o)),
                                  key=lambda e: order.index(e[0]) if e[0] in order else len(order))]
    rowers = []
    for rid in _rowers(data):
        r = data["rowers"][rid]
        mine = [x for x in sensors if x["rower"] == rid]
        checks = [check_state(r, cid, now) for cid in CHECKS if cid in r["checks"] and r["type"] in CHECKS[cid][1]]
        model = MODELS.get(r["model"]) if r["type"] == "waterrower" else None
        rowers.append(dict(r, id=rid, sensors=[{"id": x["id"], "name": x["name"]} for x in mine],
                           checks=checks, odometer_m=round(odometer_m(r)),
                           suggested=next((t for t in (suggest_type(x["kind"], x["name"]) for x in mine) if t), None),
                           has_s4=any(x["kind"] == "s4" for x in mine),
                           parts_url=model[1] if model else None,
                           days_in_tank=int((now - r["water_changed"]) // DAY) if r["water_changed"] else None))
    return {"enabled": data["enabled"], "note": data["note"], "current": data["current"], "rowers": rowers,
            "sensors": sensors, "types": TYPES, "models": {k: v[0] for k, v in MODELS.items()},
            "water_help": WATER_HELP, "water_l": [WATER_L_MIN, WATER_L_MAX]}


def due_note(path=None, now=None):
    """The Connections page's note: what is due on the current rower, [] when nothing is (or off)."""
    data = _with_saved(load(path), now)
    if not data["enabled"] or not data["note"] or not data["current"]:
        return []
    r = data["rowers"][resolve(data, data["current"])]
    if not is_rower(r):
        return []
    out = []
    for cid in CHECKS:
        if cid in r["checks"] and r["checks"][cid]["on"] and r["type"] in CHECKS[cid][1]:
            st = check_state(r, cid, now)
            if st["state"] in ("overdue", "soon"):
                out.append({"id": cid, "state": st["state"], "text": note_text(st)})
    out.sort(key=lambda x: x["state"] != "overdue")
    return out


# --- changes from the web page --------------------------------------------------------------

def _rower(data, rid):
    """The rower rid names, or the rower that sensor rid belongs to."""
    if rid not in data["rowers"]:
        raise ValueError("rower not found")
    return data["rowers"][resolve(data, rid)]


def _date(v, now):
    """A date from the page (Unix seconds); not in the future."""
    if v in (None, ""):
        return now
    t = _num(v, 0, 4e9, None)
    if t is None:
        raise ValueError("bad date")
    return min(t, now)


def set_settings(enabled=None, note=None, path=None):
    def fn(data):
        if enabled is not None:
            data["enabled"] = bool(enabled)
        if note is not None:
            data["note"] = bool(note)
    return _change(fn, path)


def select(rid, path=None):
    def fn(data):
        _rower(data, rid)
        data["current"] = resolve(data, rid)
    return _change(fn, path)


def set_rower(rid, body, path=None, now=None):
    """type, model, name, water_l, dyed, start_km: whatever is in body."""
    now = now or time.time()

    def fn(data):
        r = _rower(data, rid)
        if "type" in body:
            if body["type"] not in TYPES:
                raise ValueError("unknown rower type")
            r["type"] = body["type"]
            if r["type"] in WATER_TYPES and r["water_l"] is None:
                r["water_l"] = 17
        if "model" in body:
            if body["model"] not in MODELS and body["model"] not in (None, ""):
                raise ValueError("unknown model")
            r["model"] = body["model"] or None
        if "name" in body:
            r["name"] = _text(body["name"], r["name"])
        if "water_l" in body:
            w = _num(body["water_l"], WATER_L_MIN, WATER_L_MAX, None)
            if w is None:
                raise ValueError("water level must be %d to %d L" % (WATER_L_MIN, WATER_L_MAX))
            r["water_l"] = round(w, 1)
        if "dyed" in body:
            r["dyed"] = bool(body["dyed"])
        if "start_km" in body:
            km = _num(body["start_km"], 0, 1e7, None)
            if km is None:
                raise ValueError("bad starting distance")
            delta = km * 1000.0 - r["start_m"]
            r["start_m"] = km * 1000.0
            for c in r["checks"].values():     # the checks keep their own distance since last time
                if c["done_m"] is not None:
                    c["done_m"] = max(0.0, c["done_m"] + delta)
        if r["type"]:
            _init_checks(r, now)
    return _change(fn, path)


def reset_odometer(rid, path=None, now=None):
    """Reset lifetime: distance, time, strokes and sessions back to zero, counting starts again
    today. The checks keep the distance rowed since they were last done."""
    now = now or time.time()

    def fn(data):
        r = _rower(data, rid)
        old = odometer_m(r)
        for c in r["checks"].values():
            if c["done_m"] is not None:
                c["done_m"] -= old
        r.update(start_m=0.0, counted_m=0.0, duration_s=0.0, strokes=0, sessions=0, since=now)
    return _change(fn, path)


def set_check(rid, cid, on=None, km=None, months=None, path=None):
    def fn(data):
        r = _rower(data, rid)
        if cid not in r["checks"]:
            raise ValueError("unknown check")
        c = r["checks"][cid]
        if on is not None:
            c["on"] = bool(on)
        if km is not None:
            c["km"] = int(_num(km, 0, 100000))
        if months is not None:
            c["months"] = int(_num(months, 0, 120))
        if not c["km"] and not c["months"]:
            raise ValueError("give km or months")
    return _change(fn, path)


def done(rid, cid, at=None, path=None, now=None):
    """Mark a check as done (for chlorine: a tablet was added)."""
    now = now or time.time()

    def fn(data):
        r = _rower(data, rid)
        if cid not in r["checks"]:
            raise ValueError("unknown check")
        c = r["checks"][cid]
        c["done_at"] = _date(at, now)
        c["done_m"] = odometer_m(r)
        if cid == "chlorine":
            r["tablets"] += 1
    return _change(fn, path)


def water_change(rid, at=None, water_l=None, dyed=None, path=None, now=None):
    """New water in the tank: days in tank and tablets start again."""
    now = now or time.time()

    def fn(data):
        r = _rower(data, rid)
        r["water_changed"] = _date(at, now)
        r["tablets"] = 0
        if water_l is not None:
            w = _num(water_l, WATER_L_MIN, WATER_L_MAX, None)
            if w is None:
                raise ValueError("water level must be %d to %d L" % (WATER_L_MIN, WATER_L_MAX))
            r["water_l"] = round(w, 1)
        if dyed is not None:
            r["dyed"] = bool(dyed)
        if "chlorine" in r["checks"]:
            # the chlorine interval starts with the new water
            r["checks"]["chlorine"]["done_at"] = r["water_changed"]
            r["checks"]["chlorine"]["done_m"] = odometer_m(r)
    return _change(fn, path)


def add_rower(name=None, path=None, now=None):
    """A second (third...) rower; it becomes the current one. Sensors are assigned to it."""
    def fn(data):
        if len(data["rowers"]) >= MAX_ROWERS:
            raise ValueError("too many rowers")
        data["current"] = _add_rower(data, name, now=now)
    return _change(fn, path)


def assign(sensor, rower, path=None):
    """Sensor counts on rower from now on (the km so far stay where they were counted)."""
    def fn(data):
        s = data["rowers"].get(sensor)
        r = data["rowers"].get(rower)
        if not s or is_rower(s):
            raise ValueError("sensor not found")
        if not r or not is_rower(r):
            raise ValueError("rower not found")
        s["same_as"] = rower
    return _change(fn, path)


def available(prefer_kind=None, path=None, extra=()):
    """What can be added to a rower as a sensor: the Devices tab's favourites that are on no
    rower yet, then extra ({"id", "kind", "name", "source"}: the S4 on USB, Scan results)."""
    data = load(path)
    out, seen = [], set(data["rowers"])
    for rid, kind, nick in saved_rowers(prefer_kind):
        if rid not in seen:
            seen.add(rid)
            out.append({"id": rid, "kind": kind, "name": _default_name(kind, nick), "source": "favourite"})
    for x in extra:
        if x.get("id") and x["id"] not in seen:
            seen.add(x["id"])
            out.append(x)
    return out


def add_sensor(sensor, name=None, rower=None, path=None, now=None):
    """Put an input on a rower (sensor: its id, as available() lists it), also before rowing
    with it. rower None: the current rower."""
    rid = sensor
    if not valid_id(rid) or rid.startswith("rower-") or rid in ("sr", "ftms"):
        raise ValueError("unknown sensor")
    kind = rid.split("-")[0]

    def fn(data):
        target = rower or _primary(data)
        if target not in data["rowers"] or not is_rower(data["rowers"][target]):
            raise ValueError("rower not found")
        if rid not in data["rowers"]:
            if len(data["rowers"]) >= MAX_ROWERS:
                raise ValueError("too many sensors")
            nick = next((n for x, _k, n in saved_rowers() if x == rid), None)
            data["rowers"][rid] = new_rower(kind, nick or name, now)
        data["rowers"][rid]["same_as"] = target
    return _change(fn, path)


def remove(rid, path=None):
    """Remove a rower (its sensors go to the first other rower; the last rower stays) or a
    sensor (back in the Add sensor list if it is a favourite; rowing with it adds it again)."""
    def fn(data):
        if rid not in data["rowers"]:
            raise ValueError("rower not found")
        if is_rower(data["rowers"][rid]):
            others = [x for x in _rowers(data) if x != rid]
            if not others:
                raise ValueError("the last rower can't be removed")
            for o in data["rowers"].values():
                if o.get("same_as") == rid:
                    o["same_as"] = others[0]
            if data["current"] == rid:
                data["current"] = others[0]
        del data["rowers"][rid]
    return _change(fn, path)
