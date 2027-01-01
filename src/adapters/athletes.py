"""Athletes: who is rowing, and their optional heart rate zones and FTP.

Saved in athletes.json at the top of the repository (not in git, kept by updates), shared by
the web page and the rower program:

    {"current": "a1",
     "athletes": [{"id": "a1", "name": "Alex", "max_hr": 190, "hr_zones": [95, 114, 133, 152, 171],
                   "ftp": 210, "hr_strap": 12345, "hr_strap_bt": "hr-aabbcc000001",
                   "weight_kg": 80, "sex": "m"}]}

Everything except the name is optional. Without max_hr there are no heart rate zones, without
ftp no power zones / normalized power / IF / TSS: the FIT file is then the basic one. Weight
and sex are only for the VO2max on the rowing page. hr_strap is an ANT+ strap by its number, hr_strap_bt
a Bluetooth one by its id in devices.json: a strap that sends both ways has both.

"guest" is a built-in athlete with no settings; it is used when nobody is picked.

Which athlete a training belongs to (picked()): the athlete whose saved heart rate strap
is connected, otherwise the one picked on the web page. Both are "current": a strap that gets paired
picks its athlete there (see StrapFollower), so every page shows the one who is saved.
"""

import json
import logging
import os
import re
import threading

logger = logging.getLogger(__name__)

REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
ATHLETES_FILE = os.environ.get("PIROWFLO_ATHLETES_FILE", os.path.join(REPO_DIR, "athletes.json"))

GUEST = {"id": "guest", "name": "Guest", "max_hr": None, "hr_zones": None, "ftp": None, "hr_strap": None,
         "hr_strap_bt": None,
         "weight_kg": None, "height_cm": None, "sex": None}
MAX_ATHLETES = 20
MAX_NAME = 30
# heart rate zones from the max heart rate (Garmin's default): zone 1 starts at 50 %, 2 at 60 % ...
HR_ZONE_PCT = (50, 60, 75, 85, 95)   # Garmin default (% of max HR): Z1 50-59, Z2 60-74, Z3 75-84, Z4 85-94, Z5 95-100
# power zones from FTP (Garmin's default split): upper limits of zones 1-6 in % of FTP, zone 7 is above;
# web/static/shared.js has them too
POWER_ZONE_PCT = (49, 68, 82, 94, 108, 135)   # Garmin default (% of FTP): Z1 0-49, Z2 49-68, Z3 68-82, Z4 82-94, Z5 94-108, Z6 108-135, Z7 >135

_lock = threading.Lock()


def empty():
    return {"current": "guest", "athletes": []}


def _int(v, lo, hi):
    if v in (None, ""):
        return None
    try:
        v = int(round(float(v)))
    except (TypeError, ValueError):
        raise ValueError("not a number: %r" % (v,))
    if not lo <= v <= hi:
        raise ValueError("%d is out of range (%d-%d)" % (v, lo, hi))
    return v


def _strap_bt(v):
    if v in (None, ""):
        return None
    if not isinstance(v, str) or not re.fullmatch(r"hr-[a-z0-9-]{1,60}", v):
        raise ValueError("not a Bluetooth strap: %r" % (v,))
    return v


def straps(a):
    """The heart rate straps of an athlete, as in connstatus.strap_key()."""
    return [s for s in (a["hr_strap"], a["hr_strap_bt"]) if s]


def _name(v):
    v = re.sub(r"[\x00-\x1f]", "", str(v or "")).strip()[:MAX_NAME]
    if not v:
        raise ValueError("a name is needed")
    return v


def make_athlete(aid, name, max_hr=None, hr_zones=None, ftp=None, hr_strap=None, weight_kg=None, sex=None, height_cm=None,
                 hr_strap_bt=None):
    a = {"id": aid, "name": _name(name), "max_hr": _int(max_hr, 100, 240), "hr_zones": None,
         "ftp": _int(ftp, 30, 1000), "hr_strap": _int(hr_strap, 1, 65535), "hr_strap_bt": _strap_bt(hr_strap_bt),
         "weight_kg": _int(weight_kg, 20, 300), "height_cm": _int(height_cm, 100, 230), "sex": sex or None}
    if a["sex"] not in (None, "m", "f"):
        raise ValueError("sex is m or f")
    if hr_zones:
        zones = [_int(z, 40, 240) for z in hr_zones]
        if len(zones) != 5 or None in zones or zones != sorted(set(zones)):
            raise ValueError("give 5 rising heart rates, where zones 1 to 5 start")
        if not a["max_hr"]:
            raise ValueError("custom zones need the max heart rate")
        if zones[-1] >= a["max_hr"]:
            raise ValueError("zone 5 must start below the max heart rate")
        a["hr_zones"] = zones
    return a


def _clean(data):
    out = empty()
    if not isinstance(data, dict):
        return out
    seen = set()
    for a in data.get("athletes") or []:
        try:
            if str(a.get("hr_strap")).startswith("hr-"):      # one field for both kinds, for a short time
                a = dict(a, hr_strap=None, hr_strap_bt=a["hr_strap"])
            a = make_athlete(a.get("id"), a.get("name"), a.get("max_hr"), a.get("hr_zones"), a.get("ftp"),
                             a.get("hr_strap"), a.get("weight_kg"), a.get("sex"), a.get("height_cm"),
                             a.get("hr_strap_bt"))
        except (ValueError, AttributeError, TypeError):
            continue
        if isinstance(a["id"], str) and re.fullmatch(r"a\d{1,4}", a["id"]) and a["id"] not in seen:
            seen.add(a["id"])
            out["athletes"].append(a)
    cur = data.get("current")
    out["current"] = cur if cur in seen else "guest"
    return out


def load(path=None):
    path = path or ATHLETES_FILE
    try:
        with open(path) as f:
            return _clean(json.load(f))
    except FileNotFoundError:
        return empty()
    except (OSError, ValueError) as e:
        logger.warning("Could not read %s: %s", path, e)
        return empty()


def save(data, path=None):
    path = path or ATHLETES_FILE
    data = _clean(data)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)
    return data


def get(data, aid):
    if aid == "guest":
        return dict(GUEST)
    for a in data["athletes"]:
        if a["id"] == aid:
            return a
    return None


def with_weight(training, path=None):
    """A saved training with the athlete's weight, for W/kg. Trainings saved before the weight was
    kept with them get today's weight."""
    if not training or training.get("weight_kg") or not training.get("athlete"):
        return training
    a = get(load(path), training["athlete"].get("id")) or {}
    return dict(training, weight_kg=a.get("weight_kg"))


def _change(fn, path=None):
    with _lock:
        data = load(path)
        fn(data)
        return save(data, path)


def _fields(body):
    return {k: body.get(k) for k in ("name", "max_hr", "hr_zones", "ftp", "hr_strap", "hr_strap_bt", "weight_kg",
                                    "height_cm", "sex")}


def _straps_free(data, mine):
    for a in data["athletes"]:
        for strap in straps(mine):
            if strap in straps(a) and a["id"] != mine["id"]:
                raise ValueError("this strap already belongs to %s" % a["name"])


def add(body, path=None):
    def fn(data):
        if len(data["athletes"]) >= MAX_ATHLETES:
            raise ValueError("at most %d athletes" % MAX_ATHLETES)
        n = max([int(a["id"][1:]) for a in data["athletes"]] + [0]) + 1
        a = make_athlete("a%d" % n, **_fields(body))
        _straps_free(data, a)
        data["athletes"].append(a)
        data["current"] = a["id"]
    return _change(fn, path)


def update(aid, body, path=None):
    def fn(data):
        old = get(data, aid)
        if not old or aid == "guest":
            raise ValueError("unknown athlete")
        a = make_athlete(aid, **_fields(body))
        _straps_free(data, a)
        data["athletes"][data["athletes"].index(old)] = a
    return _change(fn, path)


def set_ftp(aid, ftp, path=None):
    """Only the FTP, from the Progress page."""
    def fn(data):
        a = get(data, aid)
        if not a or aid == "guest":
            raise ValueError("unknown athlete")
        value = _int(ftp, 30, 1000)
        if not value:
            raise ValueError("an FTP is needed")
        a["ftp"] = value
    return _change(fn, path)


def remove(aid, path=None):
    def fn(data):
        old = get(data, aid)
        if not old or aid == "guest":
            raise ValueError("unknown athlete")
        data["athletes"].remove(old)
        if data["current"] == aid:
            data["current"] = "guest"
    return _change(fn, path)


def set_current(aid, path=None):
    def fn(data):
        if not get(data, aid):
            raise ValueError("unknown athlete")
        data["current"] = aid
    return _change(fn, path)


def picked(path=None):
    """The athlete of this session, as every page shows it."""
    data = load(path)
    return dict(get(data, data["current"]) or GUEST)


class StrapFollower:
    """Picks the athlete of the paired heart rate strap, once: a pick by hand after that stays."""

    def __init__(self, path=None):
        self.path = path or ATHLETES_FILE
        self.seen = self.applied = None

    def follow(self, hr_strap):
        """hr_strap: ANT+ number of the paired strap or the id of a Bluetooth one, or None. Called every second."""
        if not hr_strap:
            return
        try:
            seen = (hr_strap, os.stat(self.path).st_mtime_ns)
        except OSError:                         # no athletes yet
            return
        if seen == self.seen:
            return
        self.seen = seen
        data = load(self.path)
        owner = next((a for a in data["athletes"] if hr_strap in straps(a)), None)
        now = (hr_strap, owner and owner["id"])
        if now == self.applied:
            return
        self.applied = now
        if owner and owner["id"] != data["current"]:
            set_current(owner["id"], self.path)
            logger.info("The heart rate strap picked its athlete")


# --- zones -----------------------------------------------------------------------------------

def hr_zone_highs(a):
    """Upper heart rate of zone 0 (below zone 1) to zone 5, or None without a max heart rate."""
    mx = a.get("max_hr")
    if not mx:
        return None
    starts = a.get("hr_zones") or [int(mx * p / 100 + 0.5) for p in HR_ZONE_PCT]   # half up, as Garmin shows them
    return [s - 1 for s in starts] + [mx]


def power_zone_highs(a):
    """Upper power of zones 1 to 7 (7 = open end), or None without FTP."""
    ftp = a.get("ftp")
    if not ftp:
        return None
    return [int(ftp * p / 100 + 0.5) for p in POWER_ZONE_PCT] + [65535 - 1]
