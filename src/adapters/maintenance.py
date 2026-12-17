"""Maintenance reminders and the lifetime odometer of each rower (web page, Maintenance tab).

Everything here is optional and off by default: until the switch on the System tab is turned
on, the web page shows nothing of it. Only the odometer counts in the background, so the
kilometres are there when someone turns it on.

Stored in maintenance.json at the top of the repository (not in git, kept by updates):

    {"enabled": false, "note": true, "current": "sr-aabbccddeeff",
     "rowers": {"sr-aabbccddeeff": {
         "kind": "sr", "name": "SmartRow 4821", "type": "waterrower", "model": "original",
         "start_m": 1850000, "counted_m": 2368000, "duration_s": 1123200, "strokes": 1060000,
         "sessions": 412, "since": 1709370000,
         "water_l": 17, "dyed": false, "water_changed": 1773100000, "tablets": 1,
         "checks": {"bolts": {"on": true, "km": 2000, "months": 12,
                              "done_at": 1767400000, "done_m": 2158000}, ...}}}}

A rower is the input PiRowFlo used: "s4" for the S4 Monitor, "sr-<address>" / "ftms-<address>"
for Bluetooth rowers, "ftms-name-<name>" for phones and tablets whose address changes (the same
ids as devices.json). The training recorder calls
count_session() after each saved session; it never touches the rowing data.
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
            "done_m": _num(c.get("done_m"), 0, 1e10, None)}


def _clean_rower(r):
    r = r if isinstance(r, dict) else {}
    out = {
        "kind": r.get("kind") if r.get("kind") in ("s4", "sr", "ftms") else "s4",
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
        "separate": bool(r.get("separate")),    # the user made it a rower of its own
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
    return isinstance(rid, str) and bool(re.fullmatch(r"(s4|sr|ftms)(-[a-z0-9._-]{1,50})?", rid))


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
    kind of rower chosen on the Session page (prefer_kind), then the default (★) of each kind.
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


def _primary(data):
    """The rower new inputs count on (the main rower): among the rowers of their own (not
    linked, not separated with "other rower?"), the current one if it is set up, else the
    first set-up one, else the current or first one."""
    rowers = data["rowers"]
    own = [rid for rid in rowers if resolve(data, rid) == rid and not rowers[rid].get("separate")]
    cur = resolve(data, data["current"]) if data["current"] in rowers else None
    cur = cur if cur in own else None
    if cur and rowers[cur]["type"]:
        return cur
    return next((rid for rid in own if rowers[rid]["type"]), cur or (own[0] if own else None))


def _join(data, rid, target):
    """rid counts on target from now on; its km so far move there."""
    r, t = data["rowers"][rid], data["rowers"][target]
    for k in ("counted_m", "duration_s", "strokes", "sessions"):
        t[k] += r[k]
        r[k] = 0
    if not t["start_m"] and r["start_m"]:
        t["start_m"] = r["start_m"]
    r["start_m"] = 0
    t["since"] = min(t["since"], r["since"])
    for o in data["rowers"].values():   # inputs already linked to rid follow it
        if o.get("same_as") == rid:
            o["same_as"] = target
    r["same_as"] = target
    r["separate"] = False
    if data["current"] == rid:
        data["current"] = target


def _add_input(data, rid, kind, name, now=None):
    """A new input (S4, a SmartRow, an FTMS rower or tablet). Most people have one rower, so
    it counts on the rower that is already there; a user with two rowers separates it."""
    primary = _primary(data)
    r = data["rowers"][rid] = new_rower(kind, name, now)
    if primary and primary != rid:
        r["same_as"] = primary
    return r


def _with_saved(data, now=None, prefer_kind=None):
    """Add the Devices tab's saved rowers that have no entry yet, as inputs of the one rower,
    and use their nicknames. Entries nobody set up or rowed with yet join that rower too."""
    for rid, kind, nick in saved_rowers(prefer_kind):
        r = data["rowers"].get(rid)
        if r is None:
            if len(data["rowers"]) >= MAX_ROWERS:
                continue
            _add_input(data, rid, kind, nick, now)
        elif nick:
            r["name"] = _text(nick, r["name"])
        if data["current"] is None:
            data["current"] = rid
    primary = _primary(data)
    for rid, r in list(data["rowers"].items()):
        # one rower unless the user said "other rower?": older files had a rower per input
        if primary and rid != primary and not r["same_as"] and not r.get("separate"):
            _join(data, rid, primary)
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
    return _text(name, {"s4": "S4 Monitor", "sr": "SmartRow", "ftms": "FTMS rower"}[kind])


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
        r = data["rowers"][target]
        r["counted_m"] += float(distance_m)
        r["duration_s"] += float(duration_s or 0)
        r["strokes"] += int(strokes or 0)
        r["sessions"] += 1
        data["current"] = target
        if r["type"] in WATER_TYPES and r["water_l"]:
            tags["water_l"] = r["water_l"]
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
        progress = "%s km since last time" % _thousands(since_m / 1000)
    else:
        progress = _ago(since_s) + " since last time"
    return {"id": cid, "label": label, "on": c["on"], "km": c["km"], "months": c["months"],
            "done_at": c["done_at"], "done_m": c["done_m"], "since_m": round(since_m),
            "since_s": round(since_s), "frac": round(min(frac, 9.99), 3), "state": state,
            "progress": progress}


def _thousands(x):
    return "{:,}".format(int(round(x))).replace(",", " ")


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
    """Everything the Maintenance tab shows: the rowers rowed with PiRowFlo and the ones saved on
    the Devices tab, preferred first."""
    now = now or time.time()
    data = _with_saved(load(path), now, prefer_kind)
    order = [rid for rid, _k, _n in saved_rowers(prefer_kind)]
    rowers = []
    for rid, r in sorted(data["rowers"].items(), key=lambda x: order.index(x[0]) if x[0] in order else len(order)):
        if resolve(data, rid) != rid:
            continue                  # linked to another rower: shown there under "inputs"
        inputs = [{"id": x, "name": o["name"]} for x, o in data["rowers"].items() if x != rid and resolve(data, x) == rid]
        checks = [check_state(r, cid, now) for cid in CHECKS if cid in r["checks"] and r["type"] in CHECKS[cid][1]]
        model = MODELS.get(r["model"]) if r["type"] == "waterrower" else None
        rowers.append(dict(r, id=rid, inputs=inputs, checks=checks, odometer_m=round(odometer_m(r)),
                           suggested=next((t for t in [suggest_type(r["kind"], r["name"])] +
                                           [suggest_type(data["rowers"][x["id"]]["kind"], x["name"]) for x in inputs] if t), None),
                           has_s4=r["kind"] == "s4" or any(data["rowers"][x["id"]]["kind"] == "s4" for x in inputs),
                           parts_url=model[1] if model else None,
                           days_in_tank=int((now - r["water_changed"]) // DAY) if r["water_changed"] else None))
    current = resolve(data, data["current"]) if data["current"] else None
    return {"enabled": data["enabled"], "note": data["note"], "current": current, "rowers": rowers,
            "types": TYPES, "models": {k: v[0] for k, v in MODELS.items()}, "water_help": WATER_HELP,
            "water_l": [WATER_L_MIN, WATER_L_MAX]}


def due_note(path=None, now=None):
    """The Session page's note: what is due on the current rower, [] when nothing is (or off)."""
    data = load(path)
    if not data["enabled"] or not data["note"] or not data["current"]:
        return []
    r = data["rowers"][resolve(data, data["current"])]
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
    if rid not in data["rowers"]:
        raise ValueError("rower not found")
    return data["rowers"][rid]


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
        data["current"] = rid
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


def link(rid, same_as, path=None):
    """Count this input on another rower from now on (same_as None: on its own again).
    Its km so far move to that rower; unlinking doesn't move them back."""
    def fn(data):
        r = _rower(data, rid)
        if not same_as:
            r["same_as"] = None
            r["separate"] = True
            data["current"] = rid
            return
        _rower(data, same_as)
        target = resolve(data, same_as)
        if target == rid:
            raise ValueError("a rower can't be the same as itself")
        _join(data, rid, target)
    return _change(fn, path)


def remove(rid, path=None):
    def fn(data):
        _rower(data, rid)
        del data["rowers"][rid]
        if data["current"] == rid:
            data["current"] = next(iter(data["rowers"]), None)
    return _change(fn, path)
