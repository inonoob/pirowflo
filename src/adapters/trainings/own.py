"""Your own trainings: a HIIT, a pyramid or a list of steps that was saved under a name on the rowing
page, to row it again.

Saved in own-trainings.json at the top of the repository (not in git, kept by updates), one list for
every tablet and phone, newest first:

    {"trainings": [{"id": "3f9a1c07", "type": "hiit", "name": "Tuesday intervals",
                    "cfg": {"hard": 45, "easy": 15, "rounds": 12, "warm": 5, "cool": 5, "pace": 115}}]}

cfg is what is set on the page (E.DEFAULTS in web/static/rowing-engine.js). "by" is "power" when the
targets are in % of the athlete's FTP ("pct") and not a pace, so a training fits everyone who rows it.
"""

import json
import logging
import os
import re
import secrets
import threading

from adapters import athletes

logger = logging.getLogger(__name__)

OWN_FILE = os.environ.get("PIROWFLO_OWN_TRAININGS_FILE", os.path.join(athletes.REPO_DIR, "own-trainings.json"))
MAX_TRAININGS = 100
MAX_NAME = 40
MAX_STEPS = 30

PACE, PCT = (60, 300), (20, 150)          # s per 500 m, % of FTP
# the settings of each kind and what they can be; the same limits as on the page, or a little wider
SETTINGS = {
    "hiit": {"hard": (5, 1800), "easy": (0, 600), "rounds": (1, 30), "warm": (0, 60), "cool": (0, 60)},
    "pyramid": {"lo": (10, 5000), "hi": (10, 5000), "rest": (0, 600), "warm": (0, 60), "cool": (0, 60)},
    "steps": {},
}
CHOICES = {"hiit": {}, "steps": {}, "pyramid": {"unit": ("time", "dist"), "rule": ("half", "same", "fixed")}}
PART_RE = re.compile(r"^(warm|cool|[wp]\d{1,2})$")      # the parts that can be changed one by one

_lock = threading.Lock()


def empty():
    return {"trainings": []}


def _number(v, limits):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not limits[0] <= v <= limits[1]:
        raise ValueError("%r is out of range" % (v,))
    return v


def name_of(v):
    """A name as it is kept, "" without one."""
    return re.sub(r"[\x00-\x1f\x7f]", "", v).strip()[:MAX_NAME].strip() if isinstance(v, str) else ""


def _targets(x):
    return {k: _number(x[k], limits) for k, limits in (("pace", PACE), ("pct", PCT)) if x.get(k) is not None}


def _step(x, by):
    s, m = x.get("s") or 0, x.get("m") or 0
    if bool(s) == bool(m):
        raise ValueError("a step needs a time or a distance")
    out = {"s": _number(s, (1, 36000))} if s else {"m": _number(m, (1, 100000))}
    out.update(_targets(x))
    if ("pct" if by == "power" else "pace") not in out:
        raise ValueError("a step needs a target")
    return out


def clean_cfg(kind, cfg):
    """The settings of a training that are kept; ValueError if they make no sense."""
    if not isinstance(kind, str) or kind not in SETTINGS or not isinstance(cfg, dict):
        raise ValueError("unknown training")
    out = {"by": "power" if cfg.get("by") == "power" else "pace"}
    if kind == "steps":
        steps = cfg.get("list")
        if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
            raise ValueError("this training needs 1 to %d steps" % MAX_STEPS)
        out["list"] = [_step(x, out["by"]) for x in steps]
        return out
    for key, limits in SETTINGS[kind].items():
        out[key] = _number(cfg.get(key), limits)
    for key, known in CHOICES[kind].items():
        if cfg.get(key) not in known:
            raise ValueError("unknown %s" % key)
        out[key] = cfg[key]
    if kind == "pyramid" and not out["lo"] <= out["hi"] <= out["lo"] * 10:
        raise ValueError("the top step doesn't fit the first one")
    out.update(_targets(cfg))
    if ("pct" if out["by"] == "power" else "pace") not in out:
        raise ValueError("a training needs a target")
    out["own"] = {}
    for key, x in (cfg.get("own") or {}).items():
        if not PART_RE.match(key):
            raise ValueError("unknown part")
        part = _targets(x)
        if x.get("len") is not None:
            part["len"] = _number(x["len"], (1, 36000))
        if part:
            out["own"][key] = part
    return out


def _clean(data):
    out, seen = empty(), set()
    for t in (data.get("trainings") or []) if isinstance(data, dict) else []:
        try:
            t = {"id": t.get("id"), "type": t.get("type"), "name": name_of(t.get("name")), "cfg": clean_cfg(t.get("type"), t.get("cfg"))}
        except (ValueError, AttributeError, TypeError):
            continue
        if t["name"] and isinstance(t["id"], str) and re.fullmatch(r"[0-9a-f]{8}", t["id"]) and t["id"] not in seen:
            seen.add(t["id"])
            out["trainings"].append(t)
    del out["trainings"][MAX_TRAININGS:]
    return out


def load(path=None):
    path = path or OWN_FILE
    try:
        with open(path) as f:
            return _clean(json.load(f))
    except FileNotFoundError:
        return empty()
    except (OSError, ValueError) as e:
        logger.warning("Could not read %s: %s", path, e)
        return empty()


def save(data, path=None):
    path = path or OWN_FILE
    data = _clean(data)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)
    return data


def _named(data, kind, name):
    return next((t for t in data["trainings"] if t["type"] == kind and t["name"].casefold() == name.casefold()), None)


def _get(data, tid):
    found = next((t for t in data["trainings"] if t["id"] == tid), None)
    if not found:
        raise ValueError("This training is not on the Pi any more.")
    return found


def keep(body, path=None):
    """Save a training under a name; one of the same kind with that name gets the new settings.
    Returns (all of them, the id of this one)."""
    kind, name = body.get("type"), name_of(body.get("name"))
    try:
        cfg = clean_cfg(kind, body.get("cfg"))
    except (AttributeError, TypeError):          # a list where settings should be, and the like
        raise ValueError("unknown training")
    if not name:
        raise ValueError("a name is needed")
    with _lock:
        data = load(path)
        t = _named(data, kind, name)
        if t:
            t["cfg"] = cfg
        elif len(data["trainings"]) >= MAX_TRAININGS:
            raise ValueError("There is room for %d trainings. Delete one first." % MAX_TRAININGS)
        else:
            t = {"id": secrets.token_hex(4), "type": kind, "name": name, "cfg": cfg}
            data["trainings"].insert(0, t)
        return save(data, path), t["id"]


def rename(tid, name, path=None):
    name = name_of(name)
    if not name:
        raise ValueError("a name is needed")
    with _lock:
        data = load(path)
        t = _get(data, tid)
        if _named(data, t["type"], name) not in (None, t):
            raise ValueError("There is one with that name already.")
        t["name"] = name
        return save(data, path)


def delete(tid, path=None):
    with _lock:
        data = load(path)
        data["trainings"] = [t for t in data["trainings"] if t["id"] != tid]
        return save(data, path)
