"""Add-ons: optional extras that stay off until they are turned on in the System tab.

Saved in addons.json at the top of the repository (not in git, kept by updates), shared by the
web page and the rower program:

    {"leds": {"enabled": false, "brightness": "medium", "pulse": true, "colour": "hr",
              "own_colour": "#0078ff", "waiting": "breath", "waiting_colour": "#8c00ff", "pulse_strength": "soft",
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
# What the light does with the strokes: one at a time, since all of them change the brightness.
# pulse / strong = a flash at each of your strokes (strong blends towards white),
# rhythm = a beat at the target stroke rate (rhythm_spm) to row along with.
STROKE = ("off", "pulse", "strong", "rhythm")
RHYTHM_SPM = (14, 40)     # target stroke rate range, strokes per minute
RHYTHM_RATIOS = (15, 20, 25, 30)   # recovery:drive x10, 20 = 1:2 (drive a third of the stroke)
DEFAULT_LEDS = {"enabled": False, "brightness": "medium", "colour": "hr", "stroke": "pulse",
                "rhythm_spm": 24, "rhythm_ratio": 20, "own_colour": "#0078ff", "waiting": "breath",
                "waiting_colour": "#8c00ff", "session_end": True}
BOOLS = ("enabled", "session_end")
CHOICES = {"brightness": BRIGHTNESS, "colour": COLOUR, "waiting": WAITING, "stroke": STROKE}
COLOURS = ("own_colour", "waiting_colour")


def _spm(v):
    return isinstance(v, int) and not isinstance(v, bool) and RHYTHM_SPM[0] <= v <= RHYTHM_SPM[1]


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
        if _spm(leds.get("rhythm_spm")):
            out["leds"]["rhythm_spm"] = leds["rhythm_spm"]
        if leds.get("rhythm_ratio") in RHYTHM_RATIOS:
            out["leds"]["rhythm_ratio"] = leds["rhythm_ratio"]
        if "stroke" not in leds and "pulse" in leds:   # settings from before the stroke choice
            out["leds"]["stroke"] = ("strong" if leds.get("pulse_strength") == "strong" else "pulse") \
                if leds["pulse"] else "off"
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
        if "rhythm_spm" in body:
            if not _spm(body["rhythm_spm"]):
                raise ValueError("rhythm_spm must be %d to %d strokes per minute" % RHYTHM_SPM)
            leds["rhythm_spm"] = body["rhythm_spm"]
        if "rhythm_ratio" in body:
            if body["rhythm_ratio"] not in RHYTHM_RATIOS or isinstance(body["rhythm_ratio"], bool):
                raise ValueError("rhythm_ratio must be one of %s" % ", ".join(map(str, RHYTHM_RATIOS)))
            leds["rhythm_ratio"] = body["rhythm_ratio"]
        for key in COLOURS:
            if key in body:
                if not _hex(body[key]):
                    raise ValueError("%s must be a colour like #0078ff" % key)
                leds[key] = body[key].lower()
        return save(data, path)


def leds(path=None):
    """The LED settings."""
    return load(path)["leds"]
