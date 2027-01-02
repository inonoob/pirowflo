"""Maintenance reminders and the lifetime odometer of each rower (web page, Maintenance tab).

Everything here is optional and off by default: until a rower's switch on the Devices tab is turned
on ("maint"), the web page shows nothing of it. Only the odometer counts in the background, so the
kilometres are there when someone turns it on. "enabled" is true when it is on for any rower.

Stored in maintenance.json at the top of the repository (not in git, kept by updates):

    {"enabled": true, "note": true, "current": "rower-1",
     "rowers": {"rower-1": {
         "kind": "rower", "name": "My rower", "maint": true, "type": "waterrower", "model": "original",
         "start_m": 1850000, "counted_m": 2368000, "duration_s": 1123200, "strokes": 1060000,
         "sessions": 412, "since": 1709370000,
         "readings": [{"at": 1773000000, "m": 4210000}, ...],
         "water_l": 17, "dyed": false, "water_changed": 1773100000, "water_log": [1773100000], "tablets": 1,
         "checks": {"strap": {"on": true, "km": 0, "months": 6, "weeks": 0,
                              "start_at": 1709370000, "start_m": 1850000,
                              "log": [{"at": 1767400000, "m": 2158000}],
                              "done_at": 1767400000, "done_m": 2158000}, ...}},
                "s4": {"kind": "s4", "name": "S4 Monitor", "same_as": "rower-1", ...},
                "sr-aabbccddeeff": {"kind": "sr", "name": "SmartRow", "same_as": "rower-1", ...}}}

Rowers ("rower-<n>", kind "rower") are what the user owns; "My rower" is always there and
more can be added. Sensors are the inputs PiRowFlo reads: "s4" for the S4 Monitor,
"sr-<address>" / "ftms-<address>" for Bluetooth rowers, "ftms-name-<name>" for phones and
tablets whose address changes (the same ids as devices.json). Each sensor belongs to one
rower (same_as); an S4, a SmartRow and a tablet's rebroadcast on the same WaterRower all
belong to that one rower. New sensors and the Devices tab's favourites go to the current
rower. Each check keeps a log of the times it was done (at) and the rower's metres then (m).
It counts from the newest one (done_at, done_m), or from start_at, start_m when it was not done
yet: the day it was set up, for chlorine the last water change. All of it goes by the odometer
(start_m + counted_m); readings has its value after the last session of each day.

The training recorder calls count_session() after each saved session; it never
touches the rowing data.
"""

import json
import logging
import os
import re
import threading
import time

from adapters import known_rowers

logger = logging.getLogger(__name__)

REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
MAINTENANCE_FILE = os.environ.get("PIROWFLO_MAINTENANCE_FILE", os.path.join(REPO_DIR, "maintenance.json"))

CABLES = ("s4", "pmusb")                  # one of each, on USB
KINDS = CABLES + ("sr", "ftms", "fec", "pmble")

DAY = 86400
WEEK = 7 * DAY
MONTH = 30.44 * DAY
SOON = 0.9                 # "due soon" from 90 % of the interval
MAX_ROWERS = 20
MAX_TEXT = 40
MAX_LOG = 100              # dates kept per check, the oldest go first
MAX_READINGS = 400         # odometer values kept per rower, one a day

TYPES = {
    "waterrower": "WaterRower",
    "water": "Water-based rower",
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
WATER_L = {"waterrower": (10, 19),     # manual: 16 to 19 L, 17 L standard; never above 19 L
           "water": (5, 25)}           # other makers' tanks, optional: None when it isn't known

ALL = tuple(TYPES)
# id: label, rower types, km, months, weeks (defaults; each can be changed or turned off per rower)
CHECKS = {
    "chlorine": ("Chlorine tablet", WATER_TYPES, 0, 6, 0),
    "bolts": ("Tighten frame bolts", ALL, 2000, 12, 0),
    "battery": ("Monitor batteries", ("waterrower",), 0, 24, 0),
    "seat": ("Seat rollers", ALL, 0, 12, 0),
    "strap": ("Strap and bungee", ALL, 1500, 12, 0),
    "belt": ("Belt and monitor test", WATER_TYPES, 0, 0, 1),
    "recoil": ("Recoil tension", WATER_TYPES, 0, 3, 0),
    "bungee": ("Replace the bungee", WATER_TYPES, 0, 24, 0),
    "rail": ("Clean the rail", ALL, 0, 3, 0),
    "fan": ("Clean the fan", ("air",), 0, 12, 0),
    "chain": ("Clean and oil the chain", ("air",), 600, 6, 0),
}
# Water rowers follow the times in WaterRower's maintenance guide (GUIDE). It gives no metres, and
# "1 to 2 years" is 24 months here. The strap has the bungee as a check of its own.
GUIDE = "WaterRower M1 Preventative Maintenance and Troubleshooting Guide (WRM7074)"
GUIDE_URL = "https://waterrowerservice.com/wp-content/uploads/2026/09/WRM7074-M1-Maintenance-and-Troubleshooting-Guide.pdf"
WATER_CHECKS = {
    "bolts": ("Tighten frame bolts", 0, 0, 1),
    "seat": ("Seat rollers", 0, 0, 1),
    "rail": ("Clean the rail", 0, 0, 1),
    "strap": ("Handle strap", 0, 6, 0),
}
DYED_MONTHS = 12           # dyed water gets no tablets, so it is changed every year
NOTE_WEEKS = 4             # checks due more often than this are not in the Connections page's note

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


def _label(kind, cid):
    return WATER_CHECKS[cid][0] if kind in WATER_TYPES and cid in WATER_CHECKS else CHECKS[cid][0]


def _interval(kind, cid):
    """The default km, months and weeks of a check on a type of rower."""
    km, months, weeks = WATER_CHECKS[cid][1:] if kind in WATER_TYPES and cid in WATER_CHECKS else CHECKS[cid][2:]
    return {"km": km, "months": months, "weeks": weeks}


def empty():
    return {"enabled": False, "note": True, "current": None, "rowers": {}}


def _clean_check(c):
    c = c if isinstance(c, dict) else {}
    return {"on": bool(c.get("on", True)),
            "km": int(_num(c.get("km"), 0, 100000)),
            "months": int(_num(c.get("months"), 0, 120)),
            "weeks": int(_num(c.get("weeks"), 0, 100)),
            "done_at": _num(c.get("done_at"), 0, 4e9, None),
            "done_m": _num(c.get("done_m"), -1e10, 1e10, None),  # below 0 after Reset lifetime
            "start_at": _num(c.get("start_at"), 0, 4e9, None),
            "start_m": _num(c.get("start_m"), -1e10, 1e10, None),
            "log": _clean_log(c.get("log"))}


def _clean_log(log, most=MAX_LOG):
    """Times with the rower's metres then, oldest first, no two at the same second. None: a file
    from before the log."""
    if not isinstance(log, list):
        return None
    out = {}
    for x in log:
        x = x if isinstance(x, dict) else {}
        at, m = _num(x.get("at"), 0, 4e9, None), _num(x.get("m"), -1e10, 1e10, None)
        if at is not None and m is not None:
            out[at] = {"at": at, "m": m}
    return [out[at] for at in sorted(out)][-most:]


def _clean_dates(dates, last):
    """The days of new water, oldest first. A file from before this list only has the last one."""
    dates = [_num(x, 0, 4e9, None) for x in (dates if isinstance(dates, list) else [last])]
    return sorted({x for x in dates if x})[-MAX_LOG:]


def _start_logs(r):
    """Files from before the log only know when each check started or was last done. Checks that
    share one time were set up together; any other time is a Done, and becomes the first one logged."""
    old = [cid for cid, c in r["checks"].items() if c["log"] is None]
    times = [r["checks"][cid]["done_at"] for cid in old]
    setup = min((c for c in r["checks"].values() if c["done_at"] and times.count(c["done_at"]) > 1),
                key=lambda c: c["done_at"], default=None)
    for cid in old:
        c = r["checks"][cid]
        at, m = c["done_at"], c["done_m"]
        c["log"] = []
        water = r["water_changed"] if cid == "chlorine" else None
        if at is None or m is None or at == water or times.count(at) > 1:
            c.update(start_at=at, start_m=m)
            continue
        c["log"].append({"at": at, "m": m})
        if water and water < at:
            c.update(start_at=water, start_m=m)
        elif setup and setup["done_at"] < at:
            c.update(start_at=setup["done_at"], start_m=setup["done_m"])
        else:
            c.update(start_at=min(r["since"], at), start_m=min(r["start_m"], m))


def _new_intervals(r, before, after):
    """The rower's type goes from before to after: checks still on the default interval get that of
    the new type, those the user changed stay."""
    for cid, c in r["checks"].items():
        if {k: c[k] for k in ("km", "months", "weeks")} == _interval(before, cid):
            c.update(_interval(after, cid))


def _follow_guide(r):
    """Water rowers from before WaterRower's guide was followed had the same defaults as the other
    rowers, and one check for the strap and the bungee. The checks split off it start where it was."""
    checks = r["checks"]
    strap = checks.get("strap")
    if r["type"] in WATER_TYPES and strap:
        changed = {k: strap[k] for k in ("km", "months", "weeks")} != _interval("other", "strap")
        for cid in ("battery", "belt", "recoil", "bungee"):
            if cid in checks or r["type"] not in CHECKS[cid][1]:
                continue
            c = checks[cid] = dict(strap, log=[dict(x) for x in strap["log"]])
            if cid == "bungee" and changed:
                continue                      # the interval the user gave the two together
            c.update(_interval(r["type"], cid))
            if cid in ("belt", "recoil"):
                c.update(log=[], start_at=c["done_at"], start_m=c["done_m"])
            elif cid != "bungee":
                c.update(log=[], on=True, done_at=c["start_at"], done_m=c["start_m"])
        _new_intervals(r, "other", r["type"])


def _settle(r, cid):
    """done_at and done_m, which a check counts from: the last time it was done, else its start. A
    chlorine tablet from before the last water change went out with the old water."""
    c = r["checks"][cid]
    log = [x for x in c["log"] if cid != "chlorine" or _in_tank(r, x["at"])]
    if log:
        c.update(done_at=log[-1]["at"], done_m=log[-1]["m"])
    else:
        c.update(done_at=c["start_at"], done_m=c["start_m"])


def _in_tank(r, at):
    return not r["water_changed"] or at >= r["water_changed"]


def _clean_rower(r):
    r = r if isinstance(r, dict) else {}
    out = {
        "kind": r.get("kind") if r.get("kind") in ("rower",) + KINDS else "s4",
        "name": _text(r.get("name"), "Rower"),
        "type": r.get("type") if r.get("type") in TYPES else None,
        "model": r.get("model") if r.get("model") in MODELS else None,
        "place": _text(r.get("place")),      # where it is, free text
        "known": r.get("known") if known_rowers.find("model", r.get("known")) else None,      # chosen on the Devices page
        "start_m": _num(r.get("start_m"), 0, 1e10),
        "counted_m": _num(r.get("counted_m"), 0, 1e10),
        "duration_s": _num(r.get("duration_s"), 0, 1e10),
        "strokes": int(_num(r.get("strokes"), 0, 1e10)),
        "sessions": int(_num(r.get("sessions"), 0, 1e7)),
        "since": _num(r.get("since"), 0, 4e9, time.time()),
        # before "level" another maker's rower got a WaterRower's 17 L without being asked
        "water_l": None if r.get("type") == "water" and not r.get("level") and r.get("water_l") == 17 else _num(r.get("water_l"), 5, 25, None),
        "level": True,
        "dyed": bool(r.get("dyed")),
        "water_changed": _num(r.get("water_changed"), 0, 4e9, None),
        "water_log": _clean_dates(r.get("water_log"), r.get("water_changed")),
        "tablets": int(_num(r.get("tablets"), 0, 1000)),
        "readings": _clean_log(r.get("readings"), MAX_READINGS) or [],
        "checks": {},
        "guide": True,             # its checks have the intervals of WaterRower's guide, or changed ones
        "same_as": r.get("same_as") if valid_id(r.get("same_as")) else None,
        "picked": _num(r.get("picked"), 0, 4e9),      # a sensor: when it was chosen from those of its kind on the rower
        "maint": r.get("maint") if isinstance(r.get("maint"), bool) else None,      # None: from before it was set per rower
    }
    checks = r.get("checks") if isinstance(r.get("checks"), dict) else {}
    for cid in CHECKS:
        if cid in checks:
            out["checks"][cid] = _clean_check(checks[cid])
    _start_logs(out)
    if not r.get("guide"):
        _follow_guide(out)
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
    return isinstance(rid, str) and bool(re.fullmatch(r"rower-[0-9]{1,2}|(s4|sr|ftms|fec|pmusb|pmble)(-[a-z0-9._-]{1,50})?", rid))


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
        if d.get("kind") not in KINDS:
            continue
        rid = d["kind"] if d["kind"] in CABLES else d["id"]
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
    if _rowers(data):
        r["maint"] = False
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
    # one switch for all of them before: on for the rowers that were set up
    only = len(_rowers(data)) == 1
    for rid in _rowers(data):
        r = data["rowers"][rid]
        if r["maint"] is None:
            r["maint"] = data["enabled"] and (only or bool(r["type"]))
    data["enabled"] = any(data["rowers"][rid]["maint"] for rid in _rowers(data))
    return data


def _change(fn, path=None):
    with _lock:
        data = _with_saved(load(path))
        fn(data)
        data["enabled"] = any(data["rowers"][rid]["maint"] for rid in _rowers(data))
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
    if kind not in KINDS:
        return None
    if kind in CABLES:
        return kind
    if kind == "fec":                 # address: the ANT+ device number
        return "fec-%s" % address if re.fullmatch(r"[0-9]{1,5}", str(address)) else "fec"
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
    return (known_rowers.find(kind, name) or {}).get("type")      # None, as for a SmartRow: it fits many rowers


def _clues(name, sensors, known=None):
    """What tells which rower it is, as (kind, name), the best first: the Bluetooth names of its sensors, what
    they were called on the Devices page, and the rower's own name. Before all: the model that was chosen."""
    try:
        from adapters import devices
        real = {devices.rower_key(d): d.get("name") for d in devices.load(DEVICES_PATH)["saved"]}
    except Exception as e:
        logger.debug("saved devices: %s", e)
        real = {}
    return ([("model", known)] if known else []) + [(x["kind"], real[x["id"]]) for x in sensors if real.get(x["id"])] + [(x["kind"], x["name"]) for x in sensors] + [(None, name)]


def _looks(clues):
    return next((t for t in (suggest_type(*c) for c in clues) if t), None)


def _default_name(kind, name):
    return _text(name, {"rower": "My rower", "s4": "S4 Monitor", "sr": "SmartRow", "ftms": "FTMS rower", "fec": "ANT+ rower",
                        "pmusb": "Concept2 PM5", "pmble": "Concept2 PM5"}[kind])


def new_rower(kind, name=None, now=None):
    r = _clean_rower({"kind": kind, "name": _default_name(kind, name), "since": now or time.time()})
    return r


def odometer_m(r):
    return r["start_m"] + r["counted_m"]


def _init_checks(r, now):
    """Give the rower the checks of its type (new ones start counting now)."""
    for cid, check in CHECKS.items():
        if r["type"] in check[1] and cid not in r["checks"]:
            at = r["water_changed"] if cid == "chlorine" and r["water_changed"] else now
            r["checks"][cid] = dict(_interval(r["type"], cid), on=True, log=[], start_at=at, start_m=odometer_m(r),
                                    done_at=at, done_m=odometer_m(r))


def _second_rower(rid, name):
    """Whether this input can't be a sensor of the main rower: it is kept out of Progress, or it is a rower
    with a computer of its own (ftms/sportstech.py, ftms/c3sensor.py). It gets its own odometer."""
    from adapters import devices
    from adapters.ftms import c3sensor, sportstech
    return rid in devices.apart() or rid.startswith("ftms-") and (sportstech.is_name(name) or c3sensor.is_name(name))


def count_session(kind, address=None, name=None, distance_m=0, duration_s=0, strokes=0, path=None, now=None,
                  changing=None):
    """Add a saved session to the rower's odometer (creates the rower the first time).
    Returns the rower's tags for the training (water level), or {}."""
    rid = rower_id(kind, address, name, changing)
    if not rid or not distance_m or distance_m <= 0:
        return {}
    now = now or time.time()
    tags = {}

    learned = []

    def fn(data):
        hand = hand_id(kind, _primary(data))
        if rid not in data["rowers"] and hand in data["rowers"]:      # the rower added by hand: now it is known
            learned.append(hand)
            data["rowers"][rid] = dict(data["rowers"].pop(hand), name=_default_name(kind, name))
        if rid not in data["rowers"]:
            if len(data["rowers"]) >= MAX_ROWERS:
                return
            r = _add_input(data, rid, kind, name, now)
            if _second_rower(rid, name) and len(data["rowers"]) < MAX_ROWERS:
                r["same_as"] = _add_rower(data, r["name"], now=now)
        target = resolve(data, rid)
        if not is_rower(data["rowers"][target]):
            return
        r = data["rowers"][target]
        before = odometer_m(r)
        r["counted_m"] += float(distance_m)
        r["duration_s"] += float(duration_s or 0)
        r["strokes"] += int(strokes or 0)
        r["sessions"] += 1
        r["since"] = min(r["since"], now)
        _read(r, before, now - float(duration_s or 0) - 1, now)
        data["current"] = target
        if r["type"] in WATER_TYPES + (None,) and r["water_l"]:
            tags["water_l"] = r["water_l"]
        if r["type"]:
            tags["rower_type"] = r["type"]   # for the FIT file's manufacturer
    _change(fn, path)
    if learned:
        _remember(learned[0], rid, kind, address, name, changing)
    return tags


def hand_id(kind, rower):
    """The input of a rower that was added by hand, without having been found: until it was rowed with once,
    the first of its kind counts as this one."""
    return kind if kind in CABLES else "%s-hand-%s" % (kind, rower)


def _remember(hand, rid, kind, address, name, changing):
    """Save the device of a rower that was added by hand, so that only this one is taken from now on."""
    from adapters import devices
    try:
        if hand in devices.apart():
            devices.set_apart([hand], False)
            devices.set_apart([rid], True)
        devices.add(kind, address, None, name, match="name" if "-name-" in rid else "address")
    except (OSError, ValueError) as e:       # the session counts all the same
        logger.warning("Could not save %s: %s", rid, e)


# --- states for the web page -----------------------------------------------------------------

def _state(frac):
    return "overdue" if frac >= 1 else ("soon" if frac >= SOON else "ok")


def water_state(r, now):
    """Dyed water is changed every year; other water when it turns cloudy, so that has no reminder."""
    if r["type"] not in WATER_TYPES or not r["dyed"] or not r["water_changed"]:
        return "ok"
    return _state((now - r["water_changed"]) / (DYED_MONTHS * MONTH))


def check_state(r, cid, now=None):
    now = now or time.time()
    c = r["checks"][cid]
    since_m = max(0.0, odometer_m(r) - (c["done_m"] if c["done_m"] is not None else odometer_m(r)))
    since_s = max(0.0, now - (c["done_at"] or now))
    every_s = c["weeks"] * WEEK or c["months"] * MONTH
    by_m = since_m / (c["km"] * 1000.0) if c["km"] else 0.0
    by_s = since_s / every_s if every_s else 0.0
    frac = max(by_m, by_s)
    state = _state(frac)
    if cid == "chlorine" and r["dyed"]:
        state = "paused"              # chlorine and blue dye cancel each other out
    # what the note says: the part that is furthest along
    if c["km"] and by_m >= by_s:
        progress = "%s m since last time" % _thousands(since_m)
    else:
        progress = _ago(since_s) + " since last time"
    return {"id": cid, "label": _label(r["type"], cid), "on": c["on"], "km": c["km"], "months": c["months"],
            "weeks": c["weeks"], "every_s": round(every_s),
            "done_at": c["done_at"], "done_m": c["done_m"], "since_m": round(since_m),
            "since_s": round(since_s), "frac": round(min(frac, 9.99), 3), "state": state,
            "progress": progress, "log": c["log"][::-1]}   # newest first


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
        rowers.append(dict({k: v for k, v in r.items() if k != "readings"}, id=rid, sensors=[{"id": x["id"], "name": x["name"]} for x in mine],
                           checks=checks, odometer_m=round(odometer_m(r)),
                           suggested=_looks(_clues(r["name"], mine, r["known"])),
                           drawing=known_rowers.drawing(r["type"], _clues(r["name"], mine, r["known"])) if r["type"] else "",
                           has_s4=any(x["kind"] == "s4" for x in mine),
                           parts_url=model[1] if model else None,
                           water_state=water_state(r, now), water_range=WATER_L.get(r["type"]),
                           days_in_tank=int((now - r["water_changed"]) // DAY) if r["water_changed"] else None))
    return {"enabled": data["enabled"], "note": data["note"], "current": data["current"], "rowers": rowers,
            "sensors": sensors, "types": TYPES, "models": {k: v[0] for k, v in MODELS.items()},
            "water_help": WATER_HELP, "guide": GUIDE, "guide_url": GUIDE_URL}


def rowers(data):
    """The rowers for the Connections page: name, type, series and the sensors on each. A device
    saved on the Devices tab that is on no rower yet counts as one of an only rower; with more
    rowers it has to be added to one."""
    main, out = _primary(data), {}
    for rid in _rowers(data):
        r = data["rowers"][rid]
        model = MODELS.get(r["model"]) if r["type"] == "waterrower" else None
        out[rid] = {"id": rid, "name": r["name"], "type": r["type"], "known": r["known"], "place": r["place"], "water_l": r["water_l"], "sensors": [],
                    "maint": r["maint"], "about": ", ".join(x for x in (TYPES.get(r["type"]), model and model[0].split(" (")[0]) if x)}
    for x, o in data["rowers"].items():
        if not is_rower(o) and resolve(data, x) in out:
            out[resolve(data, x)]["sensors"].append({"id": x, "kind": o["kind"], "name": o["name"]})
    for x, kind, nick in saved_rowers():
        if x not in data["rowers"] and main in out and len(out) == 1:
            out[main]["sensors"].append({"id": x, "kind": kind, "name": nick})
    for r in out.values():
        _pick(data, r["sensors"])
        # for the drawing, until the kind is set
        clues = _clues(r["name"], r["sensors"], r["known"])
        r["looks"] = r["type"] or _looks(clues)
        r["water_range"] = WATER_L.get(r["looks"])      # None: no water in it
        r["drawing"] = known_rowers.drawing(r["type"], clues)
        r["takes"] = known_rowers.takes(r["type"], clues)
    return list(out.values())


def _pick(data, sensors):
    """Of several sensors of one kind on a rower only one is used: the one that was chosen last, else the newest."""
    for kind in {x["kind"] for x in sensors}:
        same = [x for x in sensors if x["kind"] == kind]
        if len(same) < 2:
            continue
        # one added by hand has no address: it is only used when it was chosen
        use = max(enumerate(same), key=lambda e: (data["rowers"].get(e[1]["id"], {}).get("picked", 0), e[1]["id"].find("-hand-") < 0, e[0]))[1]
        for x in same:
            x["picked"] = x is use
            what = (known_rowers.find(kind, x["name"]) or {}).get("sensor") or x["name"]
            x["label"] = what[:1].upper() + what[1:]


def pick_sensor(sensor, path=None, now=None):
    """Use this sensor, and not the others of its kind on the same rower."""
    def fn(data):
        if sensor not in data["rowers"] or is_rower(data["rowers"][sensor]):
            raise ValueError("sensor not found")
        others = [r["picked"] for r in data["rowers"].values()]
        data["rowers"][sensor]["picked"] = max([now or time.time()] + [x + 1 for x in others if x])      # also after the clock went back
    return _change(fn, path)


def misfits(found=(), path=None):
    """{rower: ids of the inputs that can't be on it}, for the Devices page. found: (id, kind, Bluetooth name) of what
    is nearby, besides the sensors and the saved devices."""
    from adapters import devices
    data = _with_saved(load(path))
    names = {x: (o["kind"], o["name"]) for x, o in data["rowers"].items() if not is_rower(o)}
    names.update((devices.rower_key(d), (d["kind"], d.get("name"))) for d in devices.load(DEVICES_PATH)["saved"] if d["kind"] in KINDS)
    names.update((x, (kind, name)) for x, kind, name in found)
    return {r["id"]: [x for x, (kind, name) in names.items() if not known_rowers.fits(r["type"], _clues(r["name"], r["sensors"], r["known"]), kind, name)]
            for r in rowers(data)}


def rower_names(path=None):
    """{sensor id: name of its rower}, for the Trainings page. For trainings from before they kept their rower
    there is also "sr", if only one rower has a SmartRow; the S4 has no other id than "s4"."""
    out, smartrows = {}, set()
    for r in rowers(_with_saved(load(path))):
        name = "" if r["name"] == "My rower" else r["name"]
        for x in r["sensors"]:
            out[x["id"]] = name
            if x["kind"] == "sr":
                smartrows.add(name)
    if len(smartrows) == 1:
        out["sr"] = smartrows.pop()
    return out


def inputs_of(r, only):
    """What a rower of rowers() can be connected with; only: there is no other one. The web page's
    inputsOf() does the same."""
    own = [x["kind"] for x in r["sensors"]]
    if not r["type"] and only:
        return KINDS
    return own + list({"waterrower": ("s4", "sr"), "air": ("ftms", "fec", "pmusb", "pmble")}.get(r["type"], () if own else ("ftms", "fec")))


def _chosen(data, kind):
    """The chosen rower, for the rower program that looks for an input of this kind. A rower that can't have
    this kind isn't the one meant: then the first that can."""
    every = rowers(data)
    fits = [r for r in every if kind in inputs_of(r, len(every) == 1)]
    return next((r for r in fits if r["id"] == data["current"]), fits[0] if fits else None)


def water_level(kind, path=None):
    """The litres in the tank of the chosen rower, or None."""
    now = _chosen(_with_saved(load(path)), kind)
    return now["water_l"] if now and now["water_range"] else None


def chosen_sensors(kind, path=None):
    """The inputs on the chosen rower that are used."""
    now = _chosen(_with_saved(load(path)), kind)
    return {x["id"] for x in now["sensors"] if x.get("picked", True)} if now else set()


def summary(path=None, now=None):
    """What every page needs, asked for once a second: is the Maintenance tab on, the Connections
    page's note, and the rowers to choose from there."""
    data = _with_saved(load(path), now)
    return {"enabled": data["enabled"], "note": data["note"], "due": due_note(now=now, data=data),
            "current": resolve(data, data["current"]), "rowers": rowers(data)}


def due_note(path=None, now=None, data=None):
    """The Connections page's note: what is due on the current rower, [] when nothing is (or off)."""
    data = data or _with_saved(load(path), now)
    if not data["note"] or not data["current"]:
        return []
    r = data["rowers"][resolve(data, data["current"])]
    if not r["maint"]:
        return []
    if not is_rower(r):
        return []
    out = []
    for cid in CHECKS:
        if cid in r["checks"] and r["checks"][cid]["on"] and r["type"] in CHECKS[cid][1]:
            st = check_state(r, cid, now)
            if 0 < st["weeks"] < NOTE_WEEKS:
                continue                      # it would be there all the time
            if st["state"] in ("overdue", "soon"):
                out.append({"id": cid, "state": st["state"], "text": note_text(st)})
    if water_state(r, now) != "ok":
        out.append({"id": "water", "state": water_state(r, now), "text": "Change the dyed water"})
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


def _shift(r, delta):
    """The rower's lifetime metres change by delta: the checks keep their own distance since last time."""
    for x in r["readings"]:
        x["m"] += delta
    for c in r["checks"].values():
        for x in c["log"]:
            x["m"] += delta
        for k in ("start_m", "done_m"):
            if c[k] is not None:
                c[k] += delta


def odometer_at(r, at, now=None):
    """The odometer's value at a time in the past: the reading before it. From before the readings
    were kept, a value in between those that are known; None from before the first one."""
    now = now or time.time()
    points = [(r["since"], r["start_m"]), (now, odometer_m(r))] + [(x["at"], x["m"]) for x in r["readings"]]
    points += [(c["start_at"], c["start_m"]) for cid, c in r["checks"].items()
               if cid != "chlorine" and c["start_at"] and c["start_m"] is not None]
    points.sort()
    before = [p for p in points if p[0] <= at]
    if not before:
        return None
    (t0, m0), later = before[-1], points[len(before):]
    if not later or (r["readings"] and at >= r["readings"][0]["at"]):
        return m0
    t1, m1 = later[0]
    return m0 + (m1 - m0) * (at - t0) / (t1 - t0)


def _read(r, before_m, start, now):
    """Keep the odometer's value after a session, the last one of each day (the first time also the
    value before it), so a check can be put on another day."""
    log = r["readings"] or [{"at": start, "m": before_m}]
    if len(log) > 1 and time.localtime(log[-1]["at"])[:3] == time.localtime(now)[:3]:
        log = log[:-1]
    r["readings"] = (log + [{"at": now, "m": odometer_m(r)}])[-MAX_READINGS:]


def _log(r, cid, at, m):
    """Add a time the check was done. Two on one day are kept apart by a second."""
    c = r["checks"][cid]
    while any(x["at"] == at for x in c["log"]):
        at -= 1
    c["log"] = sorted(c["log"] + [{"at": at, "m": m}], key=lambda x: x["at"])[-MAX_LOG:]
    if cid == "chlorine" and _in_tank(r, at):
        r["tablets"] += 1
    _settle(r, cid)


def _unlog(r, cid, at):
    """Take a time out of the log again; returns it."""
    if cid not in r["checks"]:
        raise ValueError("unknown check")
    c = r["checks"][cid]
    entry = next((x for x in c["log"] if x["at"] == at), None)
    if entry is None:
        raise ValueError("date not found, load the page again")
    c["log"].remove(entry)
    if cid == "chlorine" and _in_tank(r, at):
        r["tablets"] = max(0, r["tablets"] - 1)
    _settle(r, cid)
    return entry


def set_note(on, path=None):
    return _change(lambda data: data.__setitem__("note", bool(on)), path)


def set_maint(rid, on, path=None):
    """Maintenance on or off for one rower. Its checks and dates stay when it is off."""
    return _change(lambda data: _rower(data, rid).__setitem__("maint", on is True), path)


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
            _new_intervals(r, r["type"], body["type"])
            r["type"] = body["type"]
            if r["type"] == "waterrower" and r["water_l"] is None:
                r["water_l"] = 17
        if "model" in body:
            if body["model"] not in MODELS and body["model"] not in (None, ""):
                raise ValueError("unknown model")
            r["model"] = body["model"] or None
        if "name" in body:
            r["name"] = _text(body["name"], r["name"])
        if "place" in body:
            r["place"] = _text(body["place"])
        if "water_l" in body:
            r["water_l"] = _level(body["water_l"], r["type"])
        if "dyed" in body:
            r["dyed"] = bool(body["dyed"])
        if "start_km" in body:
            km = _num(body["start_km"], 0, 1e7, None)
            if km is None:
                raise ValueError("bad starting distance")
            delta = km * 1000.0 - r["start_m"]
            r["start_m"] = km * 1000.0
            _shift(r, delta)
        if r["type"]:
            _init_checks(r, now)
    return _change(fn, path)


def _level(value, kind):
    """A water level in litres; "" or None, for another maker's rower: not known."""
    if value in (None, "") and kind != "waterrower":
        return None
    low, high = WATER_L.get(kind, WATER_L["water"])
    w = _num(str(value).replace(",", "."), low, high, None)
    if w is None:
        raise ValueError("water level must be %d to %d L" % (low, high))
    return round(w, 1)


def set_water(rid, litres, path=None):
    """The water level from the Devices page, also for a rower whose kind isn't set but known."""
    def fn(data):
        r = _rower(data, rid)
        looks = next(x["looks"] for x in rowers(data) if x["id"] == rid)
        if looks not in WATER_TYPES:
            raise ValueError("that rower has no water")
        r["water_l"] = _level(litres, looks)
    return _change(fn, path)


def reset_odometer(rid, path=None, now=None):
    """Reset lifetime: distance, time, strokes and sessions back to zero, counting starts again
    today. The checks keep the distance rowed since they were last done."""
    now = now or time.time()

    def fn(data):
        r = _rower(data, rid)
        _shift(r, -odometer_m(r))
        r.update(start_m=0.0, counted_m=0.0, duration_s=0.0, strokes=0, sessions=0, since=now)
    return _change(fn, path)


def set_check(rid, cid, on=None, km=None, months=None, weeks=None, path=None):
    """on, and the interval: km, and months or weeks (weeks count when both are given)."""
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
            c.update(months=int(_num(months, 0, 120)), weeks=0)
        if weeks is not None and int(_num(weeks, 0, 100)):
            c.update(months=0, weeks=int(_num(weeks, 0, 100)))
        if not c["km"] and not c["months"] and not c["weeks"]:
            raise ValueError("give metres, months or weeks")
    return _change(fn, path)


def _metres(r, m, day, now):
    """The rower's metres when a check was done: m as filled in, else the odometer's value that day."""
    if m in (None, ""):
        metres = odometer_at(r, day, now)
        if metres is None:
            raise ValueError("fill in the metres, that day is from before PiRowFlo")
        return metres
    metres = _num(m, 0, 1e10, None)
    if metres is None or metres > odometer_m(r) + 1:
        raise ValueError("the metres can't be more than the rower has now")
    return min(metres, odometer_m(r))


def done(rid, cid, at=None, m=None, path=None, now=None):
    """Log a check as done (for chlorine: a tablet was added), today or on the day at. m: the
    rower's metres then, None: the odometer's value on that day."""
    now = now or time.time()

    def fn(data):
        r = _rower(data, rid)
        if cid not in r["checks"]:
            raise ValueError("unknown check")
        day = _date(at, now)
        _log(r, cid, day, _metres(r, m, day, now))
    return _change(fn, path)


def change_done(rid, cid, was, at, m=None, path=None, now=None):
    """Correct a date in the log: was becomes at. m: the rower's metres then, None: the odometer's
    value on that day."""
    now = now or time.time()

    def fn(data):
        r = _rower(data, rid)
        if at in (None, ""):
            raise ValueError("choose a date")
        day = _date(at, now)
        metres = _metres(r, m, day, now)
        _unlog(r, cid, was)
        _log(r, cid, day, metres)
    return _change(fn, path)


def metres_on(rid, at, path=None, now=None):
    """The odometer's value at a time, to fill in on the page; None when it is not known."""
    now = now or time.time()
    m = odometer_at(_rower(_with_saved(load(path), now), rid), _date(at, now), now)
    return round(m) if m is not None and m >= 0 else None


def remove_done(rid, cid, at, path=None):
    """Remove a date from the log (Done by mistake): the check counts from the time before it again."""
    return _change(lambda data: _unlog(_rower(data, rid), cid, at), path)


def _set_water(r, dates, now, new=False):
    """The days the water was changed. The newest one counts: the days in the tank and the chlorine
    interval start there, and only the tablets since then are in the water. new: other water now."""
    c = r["checks"].get("chlorine")
    before = 0 if new else r["tablets"] - _tablets_logged(r)    # from before the dates were kept
    r["water_log"] = sorted(set(dates))[-MAX_LOG:]
    at = r["water_changed"] = r["water_log"][-1] if r["water_log"] else None
    r["tablets"] = max(0, before + _tablets_logged(r))
    if c:
        m = odometer_at(r, at, now) if at else None
        c.update(start_at=at or r["since"], start_m=r["start_m"] if m is None else m)
        _settle(r, "chlorine")


def _tablets_logged(r):
    c = r["checks"].get("chlorine")
    return sum(_in_tank(r, x["at"]) for x in c["log"]) if c else 0


def _other_days(dates, day):
    return [x for x in dates if time.localtime(x)[:3] != time.localtime(day)[:3]]


def water_change(rid, at=None, water_l=None, dyed=None, path=None, now=None):
    """New water in the tank: its date is logged; days in tank and tablets start again."""
    now = now or time.time()

    def fn(data):
        r = _rower(data, rid)
        day = _date(at, now)
        _set_water(r, _other_days(r["water_log"], day) + [day], now, new=day >= (r["water_changed"] or 0))
        if water_l is not None:
            r["water_l"] = _level(water_l, r["type"])
        if dyed is not None:
            r["dyed"] = bool(dyed)
    return _change(fn, path)


def change_water(rid, was, at, path=None, now=None):
    """Correct the date of a water change: was becomes at, None: it was a mistake and goes."""
    now = now or time.time()

    def fn(data):
        r = _rower(data, rid)
        if was not in r["water_log"]:
            raise ValueError("date not found, load the page again")
        dates = [x for x in r["water_log"] if x != was]
        if at is not None:
            if at == "":
                raise ValueError("choose a date")
            day = _date(at, now)
            dates = _other_days(dates, day) + [day]
        _set_water(r, dates, now)
    return _change(fn, path)


def add_sensor(sensor, name=None, rower=None, path=None, now=None):
    """Put an input on a rower (sensor: its id, see rower_id()), also before rowing
    with it. rower None: the current rower."""
    rid = sensor
    if not valid_id(rid) or rid.startswith("rower-") or rid in ("sr", "ftms", "fec", "pmble"):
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


def add_rower(name=None, path=None, now=None, known=None, place=None):
    """A new rower (known: its model, an id of known_rowers.json; place: where it is), which becomes the current one; returns its id. Its sensors are added to it next. The first
    one takes the place of the empty "My rower"."""
    new = []

    def fn(data):
        only = _rowers(data)
        if len(only) == 1:            # devices saved without a rower count as the only one's (rowers()): they stay there
            for rid, kind, nick in saved_rowers():
                if rid not in data["rowers"] and len(data["rowers"]) < MAX_ROWERS:
                    data["rowers"][rid] = dict(new_rower(kind, nick, now), same_as=only[0])
        if len(data["rowers"]) >= MAX_ROWERS:
            raise ValueError("too many rowers")
        r = data["rowers"][only[0]]
        if len(data["rowers"]) == 1 and r["name"] == "My rower" and not (r["type"] or odometer_m(r) or r["sessions"]):
            r["name"] = _text(name, r["name"])
            new.append(only[0])
        else:
            names, n = {data["rowers"][x]["name"] for x in only}, 2
            label = first = _text(name)
            while label and label in names:             # a second WaterRower: "WaterRower 2"
                label, n = "%s %d" % (first[:MAX_TEXT - 3], n), n + 1
            new.append(_add_rower(data, label, now=now))
        data["current"] = new[0]
        data["rowers"][new[0]].update(known=known or None, place=_text(place))
    _change(fn, path)
    return new[0]


def remove(rid, path=None):
    """Remove a rower with its sensors (the last rower stays), or a sensor. Rowing with the sensor adds it
    again."""
    def fn(data):
        if rid not in data["rowers"]:
            raise ValueError("rower not found")
        if is_rower(data["rowers"][rid]):
            others = [x for x in _rowers(data) if x != rid]
            if not others:
                raise ValueError("the last rower can't be removed")
            for x in [x for x, o in data["rowers"].items() if o["same_as"] == rid]:
                del data["rowers"][x]
            if data["current"] == rid:
                data["current"] = others[0]
        del data["rowers"][rid]
    return _change(fn, path)
