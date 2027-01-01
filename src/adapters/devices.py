"""Saved devices and how PiRowFlo picks the rower and the ANT+ heart rate strap.

The web page saves devices in devices.json at the top of the repository (not in git, kept by
updates). The rower process reads it when it starts, so changes apply at the next start.

    {"modes": {"hr": "manual"},
     "saved": [{"id": "ftms-name-android-tablet", "kind": "ftms", "address": "5A:00:00:00:00:0F",
                "match": "name", "name": "Android Tablet", "nick": "My tablet", "default": true},
               {"id": "sr-cc1122334455", "kind": "sr", "address": "CC:11:22:33:44:55",
                "match": "address", "name": "SmartRow", "nick": "SmartRow", "default": true},
               {"id": "hr-12345", "kind": "hr", "ant_number": 12345, "name": "HR strap #12345",
                "nick": "My strap", "default": true}]}

kind: "ftms" or "sr" (Bluetooth), "hr" (heart rate: an ANT+ strap by device number, a Bluetooth one by address or name),
"pmble" (a PM5 over its own Bluetooth), "pmusb" (a PM5 on a USB cable, its "address" is "USB"),
"fec" (a rower over ANT+; its "address" is the ANT+ device number, e.g. "12345") or
"s4" (WaterRower S4 on USB, by its USB serial number, or "USB" without one). One default per kind.

Bluetooth rowers are matched by address when it is fixed (a public address, or a random static
one like the SmartRow pulley's). Phones and tablets (the SmartRow app's FTMS rebroadcast, for
example) use private addresses that change every few minutes and at each restart of the
rebroadcast: those are saved with "match": "name" and found by their name (plus the checks the
search does anyway, like the FTMS rower service). "address" is then just the last one seen.
Files saved before "match" existed are migrated when read: a private-looking address with a
real name becomes a name match (see changing_address).

"apart": true on a rower keeps its trainings out of Progress, FTP and VO2max, for a second rower
whose numbers don't compare with the main one's. They are saved as always, but are never a record.
"apart_gone" are such rowers that were removed: their trainings stay, and stay out of Progress.

The rower is the one chosen on the web page (maintenance.py, "current"): PiRowFlo waits for the devices saved
on it and takes no other. With none saved it takes the first it finds that isn't on another rower. "modes"
still has a "rower" from before there was a list of rowers; it is not used any more.

The heart rate strap is chosen in the same way: "modes" has "hr",
    manual  only the chosen one, the saved device that is the default; PiRowFlo waits for it. With none
            saved: the first one found, which is remembered once a training was saved (remember()).
    auto    "First one found": any, also when some are saved.
Files from before have "fav" there (saved ones first, any other after a while): read as manual.

PIROWFLO_FTMS_DEVICE, PIROWFLO_PM5_DEVICE, PIROWFLO_ANT_ROWER_DEVICE and PIROWFLO_ANT_HRM_DEVICE still win over all of this.

"hr_source": where the heart rate comes from when both the rower and an ANT+ strap send one:
    auto    the rower's own heart rate (S4, FTMS rower), else the ANT+ strap (the default)
    rower   only the rower's own heart rate
    ant     only the strap (an ANT+ one needs the ANT+ output on, the stick listens to it)
"""

import json
import logging
import os
import re
import threading
import time

logger = logging.getLogger(__name__)

REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
DEVICES_FILE = os.environ.get("PIROWFLO_DEVICES_FILE", os.path.join(REPO_DIR, "devices.json"))

MODES = ("auto", "fav", "manual")
MATCHES = ("address", "name")
KINDS = ("ftms", "sr", "pmble", "pmusb", "fec", "hr", "s4")
ROWERS = ("ftms", "sr", "pmble", "pmusb", "fec", "s4")
BLUETOOTH = ("ftms", "sr", "pmble")
MODE_KEYS = ("rower", "hr")
CHOICES = {"hr": "hr"}      # what is chosen besides the rower: its mode -> its kind
HR_SOURCES = ("auto", "rower", "ant")
FAV_WAIT_S = 30        # Favourites: wait this long for a saved device before taking any
MAX_SAVED = 50
MAX_TEXT = 40

_lock = threading.Lock()


def empty():
    return {"modes": {"rower": "fav", "hr": "manual"}, "hr_source": "auto", "saved": []}


def _clean(data):
    """A valid store from whatever was read; drops what doesn't fit."""
    out = empty()
    if not isinstance(data, dict):
        return out
    modes = data.get("modes") if isinstance(data.get("modes"), dict) else {}
    for key in MODE_KEYS:
        if modes.get(key) in MODES:
            out["modes"][key] = "manual" if key in CHOICES and modes[key] == "fav" else modes[key]
    if data.get("hr_source") in HR_SOURCES:
        out["hr_source"] = data["hr_source"]
    seen = {}
    for d in data.get("saved") or []:
        try:
            match = d.get("match")
            if match is None and d.get("kind") in ("ftms", "sr"):  # saved before "match" existed
                match = "name" if changing_address(d.get("address")) and _real_name(d.get("kind"), d.get("name")) \
                    else "address"
            d = make_device(d.get("kind"), d.get("address"), d.get("ant_number"),
                            d.get("name"), d.get("nick"), bool(d.get("default")), match=match, apart=d.get("apart") is True)
        except (ValueError, AttributeError, TypeError):
            continue
        if d["id"] in seen:  # e.g. the same tablet saved twice under two old addresses
            seen[d["id"]]["default"] = seen[d["id"]]["default"] or d["default"]
            continue
        seen[d["id"]] = d
        out["saved"].append(d)
    gone = data.get("apart_gone") if isinstance(data.get("apart_gone"), list) else []
    gone = [x for x in gone if isinstance(x, str) and x not in seen][-MAX_SAVED:]
    if gone:
        out["apart_gone"] = gone
    for kind in KINDS:  # at most one default per kind
        defaults = [d for d in out["saved"] if d["kind"] == kind and d["default"]]
        for d in defaults[1:]:
            d["default"] = False
    return out


def load(path=None):
    path = path or DEVICES_FILE
    try:
        with open(path) as f:
            return _clean(json.load(f))
    except FileNotFoundError:
        return empty()
    except (OSError, ValueError) as e:
        logger.warning("Could not read %s: %s", path, e)
        return empty()


def save(data, path=None):
    path = path or DEVICES_FILE
    data = _clean(data)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)
    return data


def _text(value, fallback=""):
    value = re.sub(r"[\x00-\x1f]", "", str(value or "")).strip()
    return value[:MAX_TEXT] or fallback


def changing_address(address, address_type=None):
    """True for a Bluetooth address that changes over time (a private random address).

    address_type is BlueZ's AddressType ("public" or "random"). Random addresses whose two top
    bits are 11 are static (they stay until the device is reset); 01 (resolvable private, what
    phones and tablets use) and 00 (non-resolvable) change. Without an address_type (files
    saved before it was known) the top bits alone decide, so a public address can be taken for
    a changing one: harmless, as a name match still matches the address too.
    """
    address = str(address or "")
    if address_type == "public" or not re.fullmatch(r"[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}", address):
        return False
    return int(address[:2], 16) >> 6 != 0b11


def _real_name(kind, name):
    """A name worth matching on: given by the device, not PiRowFlo's stand-in."""
    name = _text(name)
    return bool(name) and name not in (FALLBACK_NAME.get(kind),) \
        and not re.fullmatch(r"([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}", name)


FALLBACK_NAME = {"sr": "SmartRow", "ftms": "FTMS rower", "pmble": "Concept2 PM5", "hr": "Heart rate strap"}


def name_id(kind, name):
    return kind + "-name-" + (re.sub(r"[^a-z0-9]+", "-", _text(name).lower()).strip("-") or "x")


def make_device(kind, address=None, ant_number=None, name=None, nick=None, default=False, match=None, apart=False):
    """A saved device. For Bluetooth rowers match is "address" (default) or "name"; "name"
    needs a real device name and falls back to "address" without one."""
    if kind in BLUETOOTH or kind == "hr" and address and not ant_number:
        address = str(address or "").upper()
        if not re.fullmatch(r"([0-9A-F]{2}:){5}[0-9A-F]{2}", address):
            raise ValueError("bad Bluetooth address: %r" % (address,))
        if match not in (None,) + MATCHES:
            raise ValueError("bad match: %r" % (match,))
        if match == "name" and _real_name(kind, name):
            dev = {"id": name_id(kind, name), "kind": kind, "address": address, "match": "name"}
        else:
            dev = {"id": kind + "-" + address.replace(":", "").lower(), "kind": kind, "address": address,
                   "match": "address"}
        fallback = FALLBACK_NAME[kind]
    elif kind == "s4":
        address = str(address or "USB")
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,40}", address):
            raise ValueError("bad S4 USB id: %r" % (address,))
        dev = {"id": "s4-" + address.lower(), "kind": "s4", "address": address}
        fallback = "S4 Monitor"
    elif kind == "pmusb":         # there is one cable
        dev = {"id": "pmusb", "kind": "pmusb", "address": "USB"}
        fallback = "Concept2 PM5"
    elif kind == "fec":
        number = int(address)
        if not 1 <= number <= 65535:
            raise ValueError("bad ANT+ device number: %r" % (address,))
        dev = {"id": "fec-%d" % number, "kind": "fec", "address": str(number)}
        fallback = "ANT+ rower"
    elif kind == "hr":
        number = int(ant_number)
        if not 1 <= number <= 65535:
            raise ValueError("bad ANT+ device number: %r" % (ant_number,))
        dev = {"id": "hr-%d" % number, "kind": "hr", "ant_number": number}
        fallback = "HR strap #%d" % number
    else:
        raise ValueError("unknown device kind: %r" % (kind,))
    dev["name"] = _text(name, fallback)
    dev["nick"] = _text(nick, dev["name"])
    dev["default"] = bool(default)
    if apart and kind in ROWERS:
        dev["apart"] = True
    return dev


# --- changes from the web page (each one loads, changes and saves the file) ---------------

def _change(fn, path=None):
    with _lock:
        data = load(path)
        fn(data)
        return save(data, path)


def _find(data, dev_id):
    for d in data["saved"]:
        if d["id"] == dev_id:
            return d
    raise ValueError("no saved device %r" % (dev_id,))


def _choose(data, which, dev_id):
    target = _find(data, dev_id) if dev_id is not None else None
    if target and target["kind"] != CHOICES[which]:
        raise ValueError("bad device: %r" % (dev_id,))
    data["modes"][which] = "manual" if target else "auto"
    for d in data["saved"]:
        if target and d["kind"] == target["kind"]:
            d["default"] = d is target


def choose(which, dev_id, path=None):
    """The strap ("hr") to connect to; None: the first one found."""
    if which not in CHOICES:
        raise ValueError("bad choice: %r" % (which,))
    return _change(lambda data: _choose(data, which, dev_id), path)


def add_chosen(kind, address=None, ant_number=None, name=None, path=None, match=None):
    """Save a strap and choose it."""
    which = next((w for w, k in CHOICES.items() if k == kind), None)
    if not which:
        raise ValueError("bad kind: %r" % (kind,))
    dev_id = make_device(kind, address, ant_number, name, match=match)["id"]
    add(kind, address, ant_number, name, path=path, match=match)
    return choose(which, dev_id, path)


def remember(kind, address=None, ant_number=None, name=None, path=None, match=None):
    """Save the strap of a training when there is none yet, so that only this one is
    taken from now on (unless "First one found" was chosen)."""
    if not any(d["kind"] == kind for d in load(path)["saved"]):
        add(kind, address, ant_number, name, path=path, match=match)
        logger.info("Remembered the first heart rate strap")


def set_hr_source(source, path=None):
    if source not in HR_SOURCES:
        raise ValueError("bad heart rate source: %r" % (source,))
    return _change(lambda data: data.__setitem__("hr_source", source), path)


def hr_source(path=None):
    """The heart rate source for the rower program ("auto", "rower" or "ant")."""
    try:
        source = load(path)["hr_source"]
    except Exception:  # never stop the rower for this
        source = "auto"
    logger.info("Heart rate source: %s", source)
    return source


def add(kind, address=None, ant_number=None, name=None, nick=None, path=None, match=None,
        address_type=None):
    """Save a device. A Bluetooth rower with a changing address (address_type from BlueZ, or
    match="name" from the web page) is saved by its name."""
    if kind in BLUETOOTH and match is None:
        match = "name" if address_type and changing_address(address, address_type) else "address"
    dev = make_device(kind, address, ant_number, name, nick, match=match)

    def fn(data):
        same = next((d for d in data["saved"] if d["id"] == dev["id"]), None)
        if same:  # already saved; a name match keeps the newest address
            same["address"] = dev.get("address", same.get("address"))
            return
        if len(data["saved"]) >= MAX_SAVED:
            raise ValueError("too many saved devices")
        # the first one of its kind becomes the default
        dev["default"] = not any(d["kind"] == kind for d in data["saved"])
        if dev["id"] in data.get("apart_gone", ()):       # back again, as it was
            dev["apart"] = True
        data["saved"].append(dev)
    return _change(fn, path)


def rename(dev_id, nick, path=None):
    def fn(data):
        d = _find(data, dev_id)
        d["nick"] = _text(nick, d["name"])
    return _change(fn, path)


def rower_key(d):
    """A saved rower's id as maintenance.rower_id() has it: one for every S4."""
    return "s4" if d["kind"] == "s4" else d["id"]


def set_apart(ids, on, path=None):
    """Keep the trainings of these inputs (rower_key()) out of Progress, or count them again."""
    def fn(data):
        rest = set(ids)
        for d in data["saved"]:
            if d["kind"] in ROWERS and rower_key(d) in ids:
                d["apart"] = on is True
                rest.discard(d["id"])
        gone = [x for x in data.get("apart_gone", []) if x not in ids]
        data["apart_gone"] = gone + (sorted(rest) if on is True else [])      # rowed with, but not saved
    return _change(fn, path)


def drop(ids, path=None):
    """Remove the saved devices of these inputs (rower_key())."""
    def fn(data):
        out = [d for d in data["saved"] if d["kind"] in ROWERS and rower_key(d) in ids]
        _gone(data, out)
        data["saved"] = [d for d in data["saved"] if d not in out]
    return _change(fn, path)


def saved_as(data, kind, address=None, name=None):
    """The saved device of this kind that this is, or None."""
    return next((d for d in data["saved"] if d["kind"] == kind and (
        kind in ("s4", "pmusb") or str(d.get("address")) == str(address) or kind in BLUETOOTH and matches(d, address, name))), None)


def apart(path=None):
    """The ids of the rowers kept out of Progress, as maintenance.rower_id() has them (one for every S4)."""
    data = load(path)
    return {rower_key(d) for d in data["saved"] if d.get("apart")} | set(data.get("apart_gone", ()))


def remove(dev_id, path=None):
    def fn(data):
        target = _find(data, dev_id)
        data["saved"].remove(target)
        _gone(data, [target])
        rest = [d for d in data["saved"] if d["kind"] == target["kind"]]
        if target["default"] and rest:
            rest[0]["default"] = True
    return _change(fn, path)


def _gone(data, removed):
    data["apart_gone"] = data.get("apart_gone", []) + [d["id"] for d in removed if d.get("apart") and d["kind"] != "s4"]


# --- used by the rower process ------------------------------------------------------------

def matches(d, address=None, name=None):
    """Is this a saved Bluetooth rower d? By address, or by name for a name match."""
    if address and d.get("address", "").upper() == str(address).upper():
        return True
    return d.get("match") == "name" and name is not None and _text(name) == d["name"]


def load_for(kind, path=None):
    """The saved devices as the rower process needs them to look for this kind: of the rowers only those on the
    chosen one; "others" are on another rower."""
    data = load(path)
    if kind not in ROWERS:
        return data
    from adapters import maintenance
    mine = maintenance.chosen_sensors(kind)
    data["others"] = [d for d in data["saved"] if d["kind"] == kind and rower_key(d) not in mine]
    data["saved"] = [d for d in data["saved"] if d not in data["others"]]
    data["modes"]["rower"] = "chosen"
    return data


def rower_targets(kind, data=None):
    """How to pick a Bluetooth rower of this kind ("ftms", "sr" or "pmble").

    Returns (mode, saved): the saved devices to look for in order of preference (default
    first). mode is "auto", "fav" or "manual"; manual without a saved default of this kind is
    auto.
    """
    data = data if data is not None else load_for(kind)
    mode = data["modes"]["rower"]
    saved = sorted((d for d in data["saved"] if d["kind"] == kind), key=lambda d: not d["default"])
    if mode == "chosen":
        return ("manual", saved) if saved else ("auto", [])
    if mode == "manual":
        default = [d for d in saved if d["default"]]
        if not default:
            logger.info("Devices: Manual mode but no saved %s rower, taking the first found", kind)
            return "auto", []
        return "manual", default
    if mode == "auto":
        return "auto", []
    return "fav", saved


def chosen_strap(data):
    """The saved strap that is chosen, None for the first one found."""
    if data["modes"]["hr"] == "auto":
        return None
    return next((d for d in data["saved"] if d["kind"] == "hr" and d["default"]), None)


def hr_plan(data=None):
    """(mode, ant_number) for the ANT+ heart rate channel; ant_number 0 = any strap, None = none, as a
    Bluetooth strap is chosen.

    mode is the one set on the web page; without a saved strap both pair with any strap.
    """
    data = data if data is not None else load()
    chosen = chosen_strap(data)
    return data["modes"]["hr"], chosen.get("ant_number") if chosen else 0


def nick_for(kind, address=None, ant_number=None, data=None, name=None):
    """The nickname of a saved device, or None."""
    data = data if data is not None else load()
    for d in data["saved"]:
        if d["kind"] != kind:
            continue
        if kind in BLUETOOTH and matches(d, address, name):
            return d["nick"]
        if ant_number and d.get("ant_number") == ant_number:
            return d["nick"]
    return None


class RowerChooser:
    """Decides, device by device during a Bluetooth search, whether to take a rower.

    offer(address, name) is True when the rower should be taken now. In Favourites an unsaved
    rower is kept as the fallback; fallback_due() turns True once FAV_WAIT_S passed without a
    saved one, and the search then takes the fallback.
    """

    def __init__(self, kind, data=None, wait_s=FAV_WAIT_S, clock=time.monotonic):
        data = data if data is not None else load_for(kind)
        self.mode, self.targets = rower_targets(kind, data)
        self.others = data.get("others", [])
        self.addresses = [d["address"] for d in self.targets]
        self.configured = data["modes"]["rower"]   # as set on the web page
        self.wanted = [d["nick"] for d in self.targets]
        self.wait_s = wait_s
        self.clock = clock
        self.start = clock()
        self.fallback = None

    def offer(self, address, name=None):
        address = str(address).upper()
        if self.mode == "auto" and any(matches(d, address, name) for d in self.others):
            return False
        if self.mode == "auto" or any(matches(d, address, name) for d in self.targets):
            return True
        if self.mode == "manual":
            return False
        if not self.targets:  # Favourites with nothing saved: like Auto
            return True
        if self.fallback is None:
            self.fallback = address
        return False

    def fallback_due(self):
        return (self.mode == "fav" and self.fallback is not None
                and self.clock() - self.start >= self.wait_s)


class Ticker(threading.Thread):
    """Calls fn every second until it returns False or stop_event is set."""

    def __init__(self, fn, interval_s=1.0):
        super().__init__(daemon=True)
        self.fn = fn
        self.interval_s = interval_s
        self.stop_event = threading.Event()

    def run(self):
        while not self.stop_event.wait(self.interval_s):
            try:
                if not self.fn():
                    return
            except Exception:
                logger.exception("Device choice check failed")
                return
