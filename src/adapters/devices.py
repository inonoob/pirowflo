"""Saved devices and how PiRowFlo picks the rower and the ANT+ heart rate strap.

The web page saves devices in devices.json at the top of the repository (not in git, kept by
updates). The rower process reads it when it starts, so changes apply at the next start.

    {"modes": {"rower": "fav", "hr": "fav"},
     "saved": [{"id": "ftms-aabbccddeeff", "kind": "ftms", "address": "AA:BB:CC:DD:EE:FF",
                "name": "Fire Tablet", "nick": "My tablet", "default": true},
               {"id": "hr-20817", "kind": "hr", "ant_number": 20817, "name": "HR strap #20817",
                "nick": "My H9", "default": true}]}

kind: "ftms" or "sr" (Bluetooth, by address), "hr" (ANT+ heart rate, by device number) or
"s4" (WaterRower S4 on USB, by its USB serial number, or "USB" without one).
One default per kind.

Modes, separately for the rower and the heart rate strap:
    auto    the first device found (PiRowFlo's behaviour before saved devices).
    fav     saved devices first; any device found after FAV_WAIT_S (rower) without a saved
            one in sight. For the strap: the default saved strap, then any strap after
            HR_FALLBACK_S without a beat. The default mode.
    manual  only the default saved device; PiRowFlo waits for it. With none saved: auto.

PIROWFLO_FTMS_DEVICE and PIROWFLO_ANT_HRM_DEVICE still win over all of this.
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
KINDS = ("ftms", "sr", "hr", "s4")
FAV_WAIT_S = 10        # Favourites: wait this long for a saved rower before taking any rower
HR_FALLBACK_S = 20     # Favourites: no beat from the saved strap for this long -> any strap
MAX_SAVED = 50
MAX_TEXT = 40

_lock = threading.Lock()


def empty():
    return {"modes": {"rower": "fav", "hr": "fav"}, "saved": []}


def _clean(data):
    """A valid store from whatever was read; drops what doesn't fit."""
    out = empty()
    if not isinstance(data, dict):
        return out
    modes = data.get("modes") if isinstance(data.get("modes"), dict) else {}
    for key in ("rower", "hr"):
        if modes.get(key) in MODES:
            out["modes"][key] = modes[key]
    seen = set()
    for d in data.get("saved") or []:
        try:
            d = make_device(d.get("kind"), d.get("address"), d.get("ant_number"),
                            d.get("name"), d.get("nick"), bool(d.get("default")))
        except (ValueError, AttributeError, TypeError):
            continue
        if d["id"] not in seen:
            seen.add(d["id"])
            out["saved"].append(d)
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


def make_device(kind, address=None, ant_number=None, name=None, nick=None, default=False):
    if kind in ("ftms", "sr"):
        address = str(address or "").upper()
        if not re.fullmatch(r"([0-9A-F]{2}:){5}[0-9A-F]{2}", address):
            raise ValueError("bad Bluetooth address: %r" % (address,))
        dev = {"id": kind + "-" + address.replace(":", "").lower(), "kind": kind, "address": address}
        fallback = "SmartRow" if kind == "sr" else "FTMS rower"
    elif kind == "s4":
        address = str(address or "USB")
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,40}", address):
            raise ValueError("bad S4 USB id: %r" % (address,))
        dev = {"id": "s4-" + address.lower(), "kind": "s4", "address": address}
        fallback = "S4 Monitor"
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


def set_mode(which, mode, path=None):
    if which not in ("rower", "hr") or mode not in MODES:
        raise ValueError("bad mode: %r %r" % (which, mode))
    return _change(lambda data: data["modes"].__setitem__(which, mode), path)


def add(kind, address=None, ant_number=None, name=None, nick=None, path=None):
    dev = make_device(kind, address, ant_number, name, nick)

    def fn(data):
        if any(d["id"] == dev["id"] for d in data["saved"]):
            return  # already saved
        if len(data["saved"]) >= MAX_SAVED:
            raise ValueError("too many saved devices")
        # the first one of its kind becomes the default
        dev["default"] = not any(d["kind"] == kind for d in data["saved"])
        data["saved"].append(dev)
    return _change(fn, path)


def rename(dev_id, nick, path=None):
    def fn(data):
        d = _find(data, dev_id)
        d["nick"] = _text(nick, d["name"])
    return _change(fn, path)


def set_default(dev_id, path=None):
    def fn(data):
        target = _find(data, dev_id)
        for d in data["saved"]:
            if d["kind"] == target["kind"]:
                d["default"] = d is target
    return _change(fn, path)


def remove(dev_id, path=None):
    def fn(data):
        target = _find(data, dev_id)
        data["saved"].remove(target)
        rest = [d for d in data["saved"] if d["kind"] == target["kind"]]
        if target["default"] and rest:
            rest[0]["default"] = True
    return _change(fn, path)


def forget_all(path=None):
    return _change(lambda data: data.__setitem__("saved", []), path)


# --- used by the rower process ------------------------------------------------------------

def rower_plan(kind, data=None):
    """How to pick a Bluetooth rower of this kind ("ftms" or "sr").

    Returns (mode, addresses): addresses are the saved ones in order of preference (default
    first), upper case. mode is "auto", "fav" or "manual"; manual without a saved default
    of this kind is auto.
    """
    data = data if data is not None else load()
    mode = data["modes"]["rower"]
    saved = sorted((d for d in data["saved"] if d["kind"] == kind), key=lambda d: not d["default"])
    addresses = [d["address"] for d in saved]
    if mode == "manual":
        default = [d["address"] for d in saved if d["default"]]
        if not default:
            logger.info("Devices: Manual mode but no saved %s rower, taking the first found", kind)
            return "auto", []
        return "manual", default
    if mode == "auto":
        return "auto", []
    return "fav", addresses


def hr_plan(data=None):
    """(mode, ant_number) for the ANT+ heart rate channel; ant_number 0 = any strap.

    mode is the one set on the web page; without a saved default strap every mode pairs with
    any strap.
    """
    data = data if data is not None else load()
    mode = data["modes"]["hr"]
    default = next((d["ant_number"] for d in data["saved"] if d["kind"] == "hr" and d["default"]), 0)
    return mode, (0 if mode == "auto" else default)


def nick_for(kind, address=None, ant_number=None, data=None):
    """The nickname of a saved device, or None."""
    data = data if data is not None else load()
    for d in data["saved"]:
        if d["kind"] != kind:
            continue
        if address and d.get("address", "").upper() == str(address).upper():
            return d["nick"]
        if ant_number and d.get("ant_number") == ant_number:
            return d["nick"]
    return None


class RowerChooser:
    """Decides, device by device during a Bluetooth search, whether to take a rower.

    offer(address) is True when the rower should be taken now. In Favourites an unsaved rower
    is kept as the fallback; fallback_due() turns True once FAV_WAIT_S passed without a saved
    one, and the search then takes the fallback.
    """

    def __init__(self, kind, data=None, wait_s=FAV_WAIT_S, clock=time.monotonic):
        data = data if data is not None else load()
        self.mode, self.addresses = rower_plan(kind, data)
        self.configured = data["modes"]["rower"]   # as set on the web page, for the status
        self.wanted = [nick_for(kind, a, data=data) or a for a in self.addresses]
        self.wait_s = wait_s
        self.clock = clock
        self.start = clock()
        self.fallback = None

    def offer(self, address):
        address = str(address).upper()
        if self.mode == "auto" or address in self.addresses:
            return True
        if self.mode == "manual":
            return False
        if not self.addresses:  # Favourites with nothing saved: like Auto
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
