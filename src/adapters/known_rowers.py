"""The rowers PiRowFlo knows and what each can do (known_rowers.json, which explains its fields).

A name is only a hint: what a rower really sends shows once it is connected.
"""

import functools
import json
import os
import re

FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "known_rowers.json")

with open(FILE, encoding="utf-8") as _f:
    _data = json.load(_f)
ROWERS, FAMILIES = _data["rowers"], _data["families"]

STARTS = tuple(s for r in ROWERS for s in r.get("starts", ()))
WHOLE = re.compile("|".join("(?:%s)" % m for r in ROWERS for m in r.get("match", ())))


@functools.lru_cache(maxsize=512)
def find(kind, name=None):
    """The entry of a rower, by its input or its Bluetooth name, or None. ("model", id): the model that was chosen."""
    if kind == "model":
        return next((r for r in ROWERS if r.get("id") == name), None)
    name = str(name or "").upper()
    return (next((r for r in ROWERS if kind in r.get("kinds", ())), None)
            or next((r for r in ROWERS if name.startswith(tuple(r.get("starts", ())))
                     or any(re.fullmatch(m, name.strip()) for m in r.get("match", ()))), None)
            or next((r for r in ROWERS if r.get("hint") and re.search(r["hint"], name)), None))


DRAWINGS = {"waterrower": "water", "water": "wp1500", "air": "fan"}      # of a rower that isn't known


def drawing(rower_type, sensors):
    """The picture of a rower: of the first sensor (kind, name) that is known, unless its type was set to
    another one, else of its type. "" without one."""
    for kind, name in sensors:
        r = find(kind, name) or {}
        if r.get("drawing") and rower_type in (None, r.get("type")):
            return r["drawing"]
    return DRAWINGS.get(rower_type, "")


def _which(rower_type, clues):
    """The entry of a rower, by the first of its clues (kind, name) that is known and agrees with its type.
    A WaterRower or Concept2 stays one, also with the Bluetooth of another rower on it by mistake."""
    known = [(c[0], r) for c, r in ((c, find(*c)) for c in clues)
             if r and not r.get("later") and rower_type in (None, r.get("type"), r.get("family"))]
    if known and known[0][0] != "model":
        known.sort(key=lambda x: not FAMILIES.get(x[1].get("family"), {}).get("passed_on"))
    return known[0][1] if known else None


def _family(rower_type, clues):
    own = _which(rower_type, clues)
    return own.get("family") if own else rower_type if rower_type in FAMILIES else None


def fits(rower_type, clues, kind, name=None):
    """Whether an input (its kind and Bluetooth name) can be on a rower: a WaterRower takes no PM5, and the
    Bluetooth of another maker's rower is built in. clues: (kind, name) of what is on it already."""
    r, own, family = find(kind, name) or {}, _which(rower_type, clues), _family(rower_type, clues)
    if family:
        return r["family"] == family if r.get("family") else not r and kind == FAMILIES[family].get("passed_on")
    if own:
        return r is own
    return not rower_type or r.get("type", None if r.get("family") is None else "") in (None, rower_type)


INPUTS = ("s4", "sr", "pmble", "pmusb", "ftms", "fec")


def takes(rower_type, clues):
    """What the Devices page says about the inputs of a rower: kinds, text, own (it only has its own connection),
    hand (the kinds that can be added without having been found), later (names of what PiRowFlo can't use yet), several,
    names and scan (known_rowers.json)."""
    own, family = _which(rower_type, clues), _family(rower_type, clues)
    several = bool(family and FAMILIES[family].get("several"))
    hand = own["connect"] if own and not family else FAMILIES[family]["takes"] if several else [k for k in INPUTS if fits(rower_type, clues, k)]
    if family:
        return {"kinds": FAMILIES[family]["takes"], "text": FAMILIES[family]["text"], "own": False, "hand": hand, "later": FAMILIES[family].get("later", []),
                "several": several, "names": FAMILIES[family].get("names", {}), "scan": FAMILIES[family].get("scan", [])}
    return {"kinds": [], "text": "This rower only has its own Bluetooth, there is nothing else to add." if own else "", "own": bool(own), "hand": hand, "later": [],
            "several": False, "names": {}, "scan": []}


def models():
    """The models to choose from when a rower is added by hand; the last one is for every other rower."""
    known = sorted((r for r in ROWERS if r.get("model")), key=lambda r: (not (r.get("family") or r["tested"]), r["model"].lower() if not r.get("family") else ""))
    out = []
    for r in known:
        t = takes(None, [("model", r["id"])])
        out.append(dict(about("model", r["id"]), id=r["id"], model=r["model"], hand=t["hand"], later=t["later"]))
    for m in out:
        m["text"] = ""
        if m["id"] == "waterrower":      # what it sends depends on the sensor
            m.update(sends=[], lacks=[], text=FAMILIES["waterrower"]["text"])
    return out + [dict(about("ftms"), id="", model="Another model", hand=takes(None, [])["hand"], later=[])]


def about(kind, name=None, changing=False):
    """What the Devices page says about a rower that was found: name (to call it), connect, sends, lacks, text, note, drawing."""
    r = find(kind, name) or {}
    if r.get("rower"):
        what = r["rower"][0].upper() + r["rower"][1:] if r.get("sure") else "Probably " + r["rower"]
    elif changing:
        what = "Probably a phone or tablet with an app that passes a rower on"
    elif kind == "fec":
        what = "A rower that sends over ANT+"
    else:
        what = "A rower that sends the standard data"
    return {"name": r.get("name"), "connect": r.get("connect") or [kind], "sends": r.get("sends", []), "lacks": r.get("lacks", []),
            "text": what + ".", "note": r.get("note"), "tested": r.get("tested"), "drawing": r.get("drawing"), "later": bool(r.get("later"))}
