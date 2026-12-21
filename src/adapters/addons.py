"""Add-ons: optional extras that stay off until they are turned on in the System tab.

Saved in addons.json at the top of the repository (not in git, kept by updates), shared by the
web page and the rower program:

    {"leds": {"enabled": false, "brightness": "medium", "pulse": true, "colour": "hr",
              "own_colour": "#0078ff", "waiting": "breath", "waiting_colour": "#8c00ff",
              "session_end": true}}

The rower program reads the file when it starts, so a change applies at the next start.

leds: addressable LEDs (an LED strip) driven by a small Bluetooth LED controller, see
adapters/leds/ and the LEDs tab of the web page.
    brightness      "low", "medium" or "high"
    pulse           the light brightens a little on every stroke
    colour          while rowing: "hr" (heart rate zone, else power zone, else own colour),
                    "power" (power zone, else own colour) or "own" (always own_colour)
    waiting         look while connected without a session: "breath", "steady" or "off"
    session_end     a short sweep when the session is saved
"""

import json
import logging
import os
import re
import threading

logger = logging.getLogger(__name__)

REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
ADDONS_FILE = os.environ.get("PIROWFLO_ADDONS_FILE", os.path.join(REPO_DIR, "addons.json"))

BRIGHTNESS = ("low", "medium", "high")
COLOUR = ("hr", "power", "own")
WAITING = ("breath", "steady", "off")
DEFAULT_LEDS = {"enabled": False, "brightness": "medium", "pulse": True, "colour": "hr",
                "own_colour": "#0078ff", "waiting": "breath", "waiting_colour": "#8c00ff",
                "session_end": True}
BOOLS = ("enabled", "pulse", "session_end")
CHOICES = {"brightness": BRIGHTNESS, "colour": COLOUR, "waiting": WAITING}
COLOURS = ("own_colour", "waiting_colour")


def _hex(v):
    return isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v) is not None

_lock = threading.Lock()


def empty():
    return {"leds": dict(DEFAULT_LEDS)}


def _clean(data):
    out = empty()
    leds = data.get("leds") if isinstance(data, dict) else None
    if isinstance(leds, dict):
        for key in BOOLS:
            if isinstance(leds.get(key), bool):
                out["leds"][key] = leds[key]
        for key, allowed in CHOICES.items():
            if leds.get(key) in allowed:
                out["leds"][key] = leds[key]
        for key in COLOURS:
            if _hex(leds.get(key)):
                out["leds"][key] = leds[key].lower()
    return out


def load(path=None):
    path = path or ADDONS_FILE
    try:
        with open(path) as f:
            return _clean(json.load(f))
    except FileNotFoundError:
        return empty()
    except (OSError, ValueError) as e:
        logger.warning("Could not read %s: %s", path, e)
        return empty()


def save(data, path=None):
    path = path or ADDONS_FILE
    data = _clean(data)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)
    return data


def set_leds(body, path=None):
    """Change the LED settings from the web page; only the fields given change."""
    if not isinstance(body, dict):
        raise ValueError("settings expected")
    with _lock:
        data = load(path)
        leds = data["leds"]
        for key in BOOLS:
            if key in body:
                if not isinstance(body[key], bool):
                    raise ValueError("%s must be true or false" % key)
                leds[key] = body[key]
        for key, allowed in CHOICES.items():
            if key in body:
                if body[key] not in allowed:
                    raise ValueError("%s must be one of %s" % (key, ", ".join(allowed)))
                leds[key] = body[key]
        for key in COLOURS:
            if key in body:
                if not _hex(body[key]):
                    raise ValueError("%s must be a colour like #0078ff" % key)
                leds[key] = body[key].lower()
        return save(data, path)


def leds(path=None):
    """The LED settings."""
    return load(path)["leds"]
