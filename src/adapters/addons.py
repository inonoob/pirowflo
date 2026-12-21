"""Add-ons: optional extras that stay off until they are turned on in the System tab.

Saved in addons.json at the top of the repository (not in git, kept by updates), shared by the
web page and the rower program:

    {"leds": {"enabled": false, "brightness": "medium", "pulse": true}}

The rower program reads the file when it starts, so a change applies at the next start.

leds: addressable LEDs (an LED strip) driven by a small Bluetooth LED controller, see
adapters/leds/. brightness is "low", "medium" or "high"; pulse: the light brightens a little on
every stroke.
"""

import json
import logging
import os
import threading

logger = logging.getLogger(__name__)

REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
ADDONS_FILE = os.environ.get("PIROWFLO_ADDONS_FILE", os.path.join(REPO_DIR, "addons.json"))

BRIGHTNESS = ("low", "medium", "high")
DEFAULT_LEDS = {"enabled": False, "brightness": "medium", "pulse": True}

_lock = threading.Lock()


def empty():
    return {"leds": dict(DEFAULT_LEDS)}


def _clean(data):
    out = empty()
    leds = data.get("leds") if isinstance(data, dict) else None
    if isinstance(leds, dict):
        if isinstance(leds.get("enabled"), bool):
            out["leds"]["enabled"] = leds["enabled"]
        if leds.get("brightness") in BRIGHTNESS:
            out["leds"]["brightness"] = leds["brightness"]
        if isinstance(leds.get("pulse"), bool):
            out["leds"]["pulse"] = leds["pulse"]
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
        for key in ("enabled", "pulse"):
            if key in body:
                if not isinstance(body[key], bool):
                    raise ValueError("%s must be true or false" % key)
                leds[key] = body[key]
        if "brightness" in body:
            if body["brightness"] not in BRIGHTNESS:
                raise ValueError("brightness must be one of %s" % ", ".join(BRIGHTNESS))
            leds["brightness"] = body["brightness"]
        return save(data, path)


def leds(path=None):
    """The LED settings."""
    return load(path)["leds"]
