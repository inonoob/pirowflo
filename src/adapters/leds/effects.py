"""What the LEDs show. Whole-light looks only: one colour, its brightness and its timing.

    waiting  PiRowFlo is connected, no session running: a slow breath (or steady, or off) in
             the waiting colour (purple by default)
    rowing   "hr": the colour of the heart rate zone; without a heart rate (or without a max
             heart rate for the athlete) the power zone (needs FTP); without both the own colour.
             "power": the power zone, else the own colour. "own": always the own colour.
             With "pulse on", the light brightens a little on every stroke.
    events   a short green glow when PiRowFlo connects, a colour sweep when the session is saved
             (can be turned off)

Settings: the LEDs tab of the web page (adapters/addons.py).

Zones are the athlete's zones from the Trainings tab (adapters/athletes.py), colours as on the
Trainings page: zone 1 grey, 2 blue, 3 green, 4 orange, 5 red; power zones 6 and 7 red and
purple.
"""

import collections

from adapters import athletes, workout
from . import protocol

BRIGHTNESS = {"low": 70, "medium": 150, "high": 255}

HR_COLOURS = [(150, 150, 150),   # below zone 1: as zone 1
              (150, 150, 150), (0, 120, 255), (0, 255, 0), (255, 140, 0), (255, 0, 0)]
POWER_COLOURS = [(150, 150, 150), (0, 120, 255), (0, 255, 0), (255, 220, 0), (255, 140, 0),
                 (255, 0, 0), (170, 0, 255)]
STEADY = (0, 120, 255)      # own colour by default
READY = (140, 0, 255)       # waiting colour by default: purple
READY_PERIOD_MS = 4000
STRONG_PULSE = (255, 255, 255)   # "strong" stroke pulse: blend towards white (soft: the colour itself brightens)
POWER_AVG_S = 10     # power changes from stroke to stroke: its zone follows a 10 s average


def rgb(hex_colour, default):
    """"#0078ff" -> (0, 120, 255)."""
    try:
        return tuple(int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))
    except (TypeError, ValueError, IndexError):
        return default


def hr_zone(a, bpm):
    """Heart rate zone 0 (below zone 1) to 5, or None without a heart rate or max heart rate."""
    highs = athletes.hr_zone_highs(a) if a else None
    if not highs or not bpm or bpm <= 0:
        return None
    return next((i for i, high in enumerate(highs) if bpm <= high), len(highs) - 1)


def power_zone(a, watts):
    """Power zone 1 to 7, or None without FTP or power."""
    highs = athletes.power_zone_highs(a) if a else None
    if not highs or not watts or watts <= 0:
        return None
    return next((i + 1 for i, high in enumerate(highs) if watts <= high), len(highs))


class Look:
    """Turns the rowing values into the STATE packet for the controller."""

    def __init__(self, settings):
        self.brightness = BRIGHTNESS.get(settings.get("brightness"), BRIGHTNESS["medium"])
        self.stroke = settings.get("stroke", "pulse")   # off / pulse / strong / rhythm (addons.STROKE)
        self.pulse = self.stroke in ("pulse", "strong")
        self.pulse_rgb = STRONG_PULSE if self.stroke == "strong" else (0, 0, 0)
        self.rhythm_spm = settings.get("rhythm_spm", 24) if self.stroke == "rhythm" else 0
        self.rhythm_ratio = settings.get("rhythm_ratio", 20) if self.stroke == "rhythm" else 0
        self.mode = settings.get("colour", "hr")
        self.own = rgb(settings.get("own_colour"), STEADY)
        self.waiting = settings.get("waiting", "breath")
        self.waiting_rgb = rgb(settings.get("waiting_colour"), READY)
        self.watts = collections.deque()   # (time, watts) of the last POWER_AVG_S seconds
        self.why = None                    # what the last look was, e.g. "waiting", "hr 3", for the log

    def _avg_watts(self, watts, now):
        if watts and watts > 0:
            self.watts.append((now, watts))
        while self.watts and self.watts[0][0] < now - POWER_AVG_S:
            self.watts.popleft()
        return sum(w for _, w in self.watts) / len(self.watts) if self.watts else 0

    def colour(self, values, athlete, now):
        """(colour, why) while rowing; why is e.g. "hr 3", "power 2" or "steady"."""
        avg = self._avg_watts(values.get("watts", 0), now)
        if self.mode == "hr":
            z = hr_zone(athlete, values.get("heart_rate", 0))
            if z is not None:
                return HR_COLOURS[z], "hr %d" % z
        if self.mode in ("hr", "power"):
            z = power_zone(athlete, avg)
            if z is not None:
                return POWER_COLOURS[z - 1], "power %d" % z
        return self.own, "own"

    def packet(self, values, athlete, state, now):
        """The STATE packet: values = the rower's latest values (or None), state = the workout
        state (adapters/workout.py)."""
        if state != workout.ACTIVE or not values:
            self.watts.clear()
            self.why = "waiting"
            if self.waiting == "off":
                return protocol.state(protocol.OFF)
            if self.waiting == "steady":
                return protocol.state(protocol.SOLID, self.waiting_rgb, self.brightness)
            return protocol.state(protocol.BREATH, self.waiting_rgb, self.brightness, period_ms=READY_PERIOD_MS)
        rgb, self.why = self.colour(values, athlete, now)
        stroke = values.get("total_strokes", 0) if self.pulse else 0
        # Stroke rhythm: the controller beats at the target rate by itself (bright at the start
        # of each stroke, fading over the stroke), so a late packet never shifts the beat.
        return protocol.state(protocol.SOLID, rgb, self.brightness, stroke=stroke,
                              pulse_rgb=self.pulse_rgb, spm=self.rhythm_spm,
                              period_ms=self.rhythm_ratio)   # solid base: param = recovery:drive x10
