"""Whether the rower is ready: connected, back at 0 and told so by the user.

The SmartRow has to be pulled to wake up, and that pull must not count. So with the SmartRow and
the S4 nothing counts until the user taps Ready (Connections page, Rowing page, or KEY1 on the
screen). The adapter then resets the monitor, waits until it shows 0, and only the next pull starts
the session. FTMS rowers can't be reset: for them there is no tap (state None).

    state None         no tap needed
          "tap"        waits for the user's tap; nothing counts
          "resetting"  tapped: the monitor goes back to 0; nothing counts
          "ready"      the next pull starts the session

When the user stops the session, or the set training is done, the next one needs a new tap: the
wheel still turns and the handle is put back, which would start another session at once. After 5
minutes without rowing it stays "ready", so a long break doesn't lose what is rowed after it.

SIGUSR2 to the rower program is the tap: supervisorctl signal USR2 <program>, or POST /api/ready.
"""

import logging
import threading

from adapters import workout

logger = logging.getLogger(__name__)

TAP = "tap"
RESETTING = "resetting"
READY = "ready"


class Ready:

    def __init__(self):
        self.state = None
        self.monitor = None       # the workout programmed on the S4 itself, e.g. "distance", or None
        self.requested = threading.Event()
        self.counted = None       # the last values the outputs got while it was ready

    # --- the tap ---

    def request(self):
        """The user is ready. Safe from any thread and from a signal handler."""
        self.requested.set()

    def take_request(self):
        """The adapter: whether there was a tap (and clear it)."""
        if not self.requested.is_set():
            return False
        self.requested.clear()
        return True

    # --- the adapter ---

    def arm(self):
        """Wait for a tap: the rower was just connected, or went to sleep."""
        self.requested.clear()
        self._set(TAP)

    def resetting(self):
        self._set(RESETTING)

    def open(self, monitor=None):
        """The monitor shows 0, or has a workout of its own (monitor) and is left alone."""
        self._set(READY, monitor)

    def _set(self, state, monitor=None):
        self.monitor = monitor
        if state != self.state:
            self.state = state
            logger.info("Rower: %s", {TAP: "waiting for a tap on Ready", RESETTING: "going back to 0",
                                      READY: "ready, the first pull starts the session"}[state])

    def workout_changed(self, state, reason):
        """Listens to adapters/workout.py."""
        if state == workout.ENDED and reason in ("end", "done") and self.state == READY \
                and not self.requested.is_set():      # Ready was tapped during a session: go on with that
            self.arm()

    # --- everyone else ---

    def holds(self):
        """True while nothing the rower sends counts."""
        return self.state in (TAP, RESETTING)

    def snapshot(self):
        return {"ready": self.state, "monitor_workout": self.monitor}


# The one rower of this program
current = Ready()
workout.current.subscribe(current.workout_changed)

TOTALS = ("total_strokes", "total_distance_m", "total_kcal", "elapsedtime", "watts_avg", "pace_avg")


def hide(values, empty):
    """What the outputs get. Until the rower is ready: the heart rate, and the totals of the last
    session, so a watch that still records doesn't see them jump. They go to 0 with the rower."""
    if not current.holds():
        current.counted = values
        return values
    last = current.counted or {}
    return dict(empty, heart_rate=values.get("heart_rate", 0), **{k: last[k] for k in TOTALS if k in last})
