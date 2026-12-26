"""One "end workout" event for the whole rower program.

Every way to end a workout fires the same event, and every output reacts to it:

  triggers                                  outputs
  - End workout on the web page (SIGUSR1)   - FIT file: the session is closed and saved now
  - Stop on the web page / KEY2 (SIGTERM)   - FTMS: Fitness Machine Status "stopped by the user"
  - 5 min without rowing                      and Training Status "post-workout"
  - the monitor's totals reset              - ANT+ FE: FE state FINISHED
  - the set training is done (its last
    metre or second, trainings/rowing.py)
  - request_end() from a future button

The training recorder owns the session: it decides when one starts (the first stroke) and ends
it. Triggers only ask for the end with request_end(); the recorder picks that up within a second,
saves the session and calls ended(). Outputs either read `state` (the ANT+ loop, 4 times a
second) or subscribe() to be told about each change (the BLE server).

A hardware button (GPIO, Bluetooth remote) only has to do one of these:
  - call workout.current.request_end("end") from a thread inside the rower program
  - send SIGUSR1 to the rower program: supervisorctl signal USR1 <program>
  - POST /api/end-workout to the web page (port 80), with a JSON body
"""

import logging
import threading
import time

logger = logging.getLogger(__name__)

IDLE = "idle"        # no session yet since PiRowFlo started
ACTIVE = "active"    # rowing (short pauses included)
ENDED = "ended"      # the last session ended; the next stroke starts a new one

# Why a workout ended, as shown on the web page
REASONS = {
    "end": "End workout (web page or button)",
    "stop": "PiRowFlo stopped",
    "idle": "no rowing for 5 minutes",
    "reset": "the monitor was reset",
    "done": "the training is done",
}


class Workout:

    def __init__(self, clock=time.time):
        self.clock = clock
        self.lock = threading.Lock()
        self.state = IDLE
        self.reason = None
        self.since = None
        self.short = False   # the session has not reached the metres it needs to be saved
        self.result = None   # of the last session, as it was saved: the small screen shows it
        self.limit_m = None  # the rower's total at the end of a set distance: the outputs stop there
        self.goal = None     # the training that is set and what is left of it, for the small screen
        self.listeners = []
        self.end_requested = threading.Event()
        self.requested_reason = None

    # --- outputs ---

    def subscribe(self, listener):
        """listener(state, reason) is called on every change, from the recorder's thread: keep it
        short and hand the work to your own thread (the BLE server uses GLib.idle_add)."""
        self.listeners.append(listener)

    # --- triggers ---

    def request_end(self, reason):
        """Ask for the running workout to end. Safe from any thread and from a signal handler:
        it only sets a flag."""
        self.requested_reason = reason
        self.end_requested.set()

    def take_request(self):
        """The recorder: the reason of a pending end request (and clear it), or None."""
        if not self.end_requested.is_set():
            return None
        self.end_requested.clear()
        return self.requested_reason or "end"

    # --- the recorder ---

    def started(self, limit_m=None):
        self.short = True
        self.limit_m = limit_m
        self.result = None
        self._set(ACTIVE, None)

    def ended(self, reason, short=False):
        """short: too short to be saved, so the web page doesn't say that it was."""
        self.short = short
        if reason != "done":
            self.limit_m = None
        self._set(ENDED, reason)

    def limited(self, values):
        """The values for the watch and the apps. A set 200 m stops at 200 m, although the rower's
        value goes on to 201 or 203 m; until the next session starts it stays there."""
        limit = self.limit_m
        if limit is None or not values or (values.get("total_distance_m") or 0) <= limit:
            return values
        return dict(values, total_distance_m=limit)

    def _set(self, state, reason):
        with self.lock:
            if self.state == state:
                return
            self.state, self.reason, self.since = state, reason, self.clock()
        if state == ENDED:
            logger.info("Workout ended: %s", REASONS.get(reason, reason))
        else:
            logger.info("Workout started")
        for listener in list(self.listeners):
            try:
                listener(state, reason)
            except Exception as e:  # one output must not keep the others from hearing it
                logger.warning("Workout listener failed: %s", e)

    def snapshot(self):
        return {"state": self.state, "reason": self.reason, "since": self.since, "short": self.short,
                "result": self.result}


# The one workout of this rower program
current = Workout()
