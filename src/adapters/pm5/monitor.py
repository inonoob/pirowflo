"""What a Concept2 PM5 tells, over the USB cable (usbrower.py) or its own Bluetooth (blerower.py), in
PiRowFlo's values. Both hand over the same things here: the totals, the state and the pulls.

The force curve comes in lbs, one point after the other in time and as many as the pull took. The pages
want 24 points in N over the travel of the handle, 0.0625 m apart (as a SmartRow sends them). How fast the
handle went during the pull is not known, so the points are spread evenly over the length of the pull: the
place of the peak is a close guess, its height is the PM5's own.

Written from Concept2's documents ("PM CSAFE Communication Definition") and tested with made-up data only,
not on a real PM5 yet.
"""

import logging
import threading
import time

from adapters import heartrate

logger = logging.getLogger(__name__)

LBS = 4.44822                 # N
POINTS = 24                   # of the force curve on the pages ...
STEP_M = 0.0625               # ... and the travel between them
# Which workout states count (enum OBJ_WORKOUTSTATE_T)
WAIT = 0                      # nothing rowed yet, all totals are 0
RESTS = (2, 3, 6, 7)          # countdowns and rests: time and distance are not the rowed ones
DRIVING = 2                   # stroke state: the handle is being pulled
NOT_ROWERS = tuple(range(128, 224)) + (225, 226)      # machine types: SkiErg and BikeErg

STANDSTILL_S = 10             # without a new stroke (as for the other rowers)
CURVE_S = 0.3                 # after the curve of a pull, until its other numbers are in too
SETTLE_S = 1.0                # after a pull without a curve
KEEP_ENDS = 8
KEEP_TIMES = 5                # strokes in the average pull and recovery
MAX_RECOVERY_S = 6            # longer is a rest
JOINED_M = 20                 # a workout that is further than this was going on already


def watts_to_pace(watts):
    """s per 500 m, with Concept2's formula."""
    return 500 * (2.8 / watts) ** (1 / 3) if watts > 0 else 0


def pace_to_watts(pace):
    return 2.8 / (pace / 500) ** 3 if pace > 0 else 0


def curve_points(lbs, length_m):
    """The PM5's curve as the 24 points in N of the pages; [] if there is no curve."""
    if len(lbs) < 3 or max(lbs) <= 0 or length_m <= 0:
        return []
    out = []
    for i in range(POINTS):
        x = i * STEP_M / length_m * (len(lbs) - 1)
        k = int(x)
        if x > len(lbs) - 1:
            out.append(0)
            continue
        a, b = lbs[k], lbs[k + 1] if k + 1 < len(lbs) else lbs[k]
        out.append(round((a + (b - a) * (x - k)) * LBS))
    return out


class Total:
    """A total of the whole workout. The PM5 starts the time and the distance again at 0 with every
    interval, so what was there before is added."""

    def __init__(self):
        self.before = self.shown = 0

    def update(self, value):
        if value < self.shown:
            if self.shown - value < 1:         # rounding
                return
            self.before += self.shown
        self.shown = value

    @property
    def value(self):
        return self.before + self.shown


class Monitor:

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.heart_rate = heartrate.HeartRate()
        self.workout_state = None
        self.stroke_state = None
        self.stats_known = False      # the PM5 has told its stroke count
        self.no_stats = False         # it never will (an old firmware)
        self._clear()

    def _clear(self):
        """A new workout."""
        self.metres, self.seconds, self.kcal, self.reported = Total(), Total(), Total(), Total()
        self.known = False            # the distance has been heard
        self.joined = False           # ... and the workout was going on already
        self.strokes = 0
        self.rate = self.watts = self.pace = 0
        self.moved = None             # the last stroke
        self.stats = {}               # the newest numbers of a stroke
        self.pending_curve = None     # in lbs, not in stroke yet
        self.settled = None           # when the last pull's numbers are complete
        self.stroke = {'work': 0, 'stroke_length': 0, 'force': 0, 'force_curve': []}
        self.ends = ()
        self.times = []               # [(drive, recovery)] of the last strokes
        self.last_end = self.gap = None

    # --- from the PM5 ---

    def workout(self, state):
        with self.lock:
            if state == WAIT and self.workout_state not in (None, WAIT):
                logger.info("PM5: back to 0, a new workout")
                self._clear()
                self.stroke_state = None      # a pull that was going on belongs to the last one
            self.workout_state = state

    def totals(self, metres=None, seconds=None, kcal=None):
        """What the PM5 shows now."""
        with self.lock:
            if self.workout_state in RESTS:
                return
            if metres is not None:
                if not self.known:
                    self.known, self.joined = True, metres > JOINED_M
                self.metres.update(metres)
            if seconds is not None:
                self.seconds.update(seconds)
            if kcal is not None:
                self.kcal.update(kcal)

    def rowing(self, rate=None, watts=None, pace=None):
        """watts or pace (s per 500 m) can be left out, one follows from the other."""
        with self.lock:
            if rate is not None:
                self.rate = rate if rate < 0xFF else 0
            if watts is not None:
                self.watts = watts
                self.pace = watts_to_pace(watts) if pace is None else self.pace
            if pace is not None:
                self.pace = pace
                self.watts = pace_to_watts(pace) if watts is None else self.watts

    def rower_heart_rate(self, bpm):
        with self.lock:
            self.heart_rate.rower(bpm, self.clock())

    def stroke_phase(self, state):
        """The stroke state. True when a pull has just ended."""
        with self.lock:
            was, self.stroke_state = self.stroke_state, state
            now = self.clock()
            if state == DRIVING:
                self.moved = now
            if was != DRIVING or state == DRIVING:
                return False
            self.settled = now + SETTLE_S
            # The document doesn't say if the PM5 counts a stroke at its start or at its end, so a pull is
            # one more than the last one, or what the PM5 says if that is more
            number = max(self.reported.value, self.strokes + 1)
            if self.stats_known and number > self.reported.value + 1:
                return True                   # counted already
            self.strokes = number
            self.last_end, before = now, self.last_end
            self.gap = now - before if before is not None else None
            self.ends = (self.ends + ((number, now, self.metres.value, None, None),))[-KEEP_ENDS:]
            return True

    def stroke_stats(self, count, length_m=0, drive_s=0, peak_lbs=0, work_j=0):
        """The numbers of the last stroke."""
        with self.lock:
            self.stats_known, now = True, self.clock()
            self.reported.update(count)
            if self.reported.value > self.strokes:
                self.strokes, self.moved = self.reported.value, now
            self.stats = {"length": length_m, "drive": drive_s, "peak": peak_lbs, "work": work_j}

    def curve(self, lbs):
        """The force curve of the last pull."""
        with self.lock:
            self.pending_curve = list(lbs)
            self.settled = self.clock() + CURVE_S

    def _settle(self, now):
        """The last pull, once everything about it is in: the pages then see one change per stroke."""
        if self.settled is None or now < self.settled:
            return
        self.settled = None
        s, curve = self.stats, self.pending_curve
        self.pending_curve = None
        if not s:
            return
        points = curve_points(curve, s["length"]) if curve else []
        work = s["work"] or round(sum(points) * STEP_M, 1)
        self.stroke = {'work': work, 'stroke_length': round(s["length"] * 100),
                       'force': round((s["peak"] or max(curve or [0])) * LBS), 'force_curve': points}
        drive = s["drive"]
        if not drive or not self.ends or self.ends[-1][3] is not None:
            return
        recovery = self.gap - drive if self.gap is not None else None
        if recovery is not None and not 0 < recovery <= MAX_RECOVERY_S:
            recovery = None
        self.ends = self.ends[:-1] + (self.ends[-1][:3] + (drive, recovery),)
        if recovery is None:
            self.times = []
        else:
            self.times = (self.times + [(drive, recovery)])[-KEEP_TIMES:]

    # --- for everyone else ---

    def external_heart_rate(self, bpm):
        with self.lock:
            self.heart_rate.strap(bpm, self.clock())

    def reset(self):
        """An app asks to start at 0. PiRowFlo changes nothing on the PM5, so there is nothing to do."""

    def values(self):
        """The values in PiRowFlo's units, as the other adapters hand them out."""
        with self.lock:
            now = self.clock()
            self._settle(now)
            rowing = self.moved is not None and now - self.moved < STANDSTILL_S
            metres, seconds = self.metres.value, self.seconds.value
            watts, pace = (round(self.watts), self.pace) if rowing else (0, 0)
            hour = watts * 4 * 0.8604 + 300 if watts else 0
            pace_avg = 500 * seconds / metres if metres >= 1 else 0
            drive, recovery = 0.0, 0.0
            if self.times and rowing:
                drive, recovery = (sum(t[i] for t in self.times) / len(self.times) for i in (0, 1))
            values = {
                'stroke_rate': self.rate * 2 if rowing else 0,         # 0.5/min
                'total_strokes': self.strokes,
                'total_distance_m': int(metres),
                'instantaneous pace': round(pace),
                'speed': round(50000 / pace) if pace else 0,           # cm/s
                'watts': watts,
                'total_kcal': int(self.kcal.value),
                'total_kcal_hour': round(hour),
                'total_kcal_min': round(hour / 60),
                'heart_rate': self.heart_rate.now(now),
                'elapsedtime': int(seconds),
                'drive_time': round(drive, 2),
                'recovery_time': round(recovery, 2),
                'stroke_ratio': round(recovery / drive, 1) if drive else 0.0,
                'stroke_ends': self.ends,
                'watts_avg': round(pace_to_watts(pace_avg)),
                'pace_avg': round(pace_avg),
                # joined in the middle of a workout: wait for the PM5's own stroke count
                'totals_known': self.known and (self.stats_known or self.no_stats or not self.joined),
            }
            values.update(self.stroke, force_curve=list(self.stroke['force_curve']))
            return values
