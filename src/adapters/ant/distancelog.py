"""Log when the last metres of a row left the ANT+ stick.

ANT+ is a broadcast: the watch never confirms what it received. The stick does tell when it has
transmitted a message (channel event EVENT_TX), so for each distance three times are known:

    from the rower   the rower's value reached PiRowFlo
    to the stick     the first message with it (data page 16) was handed to the stick over USB
    sent             the stick reported that it transmitted such a message

Once the distance has stood still for SETTLE_S, the last few distances are written to the log.
That needs no set training: the last distance is simply the last one that came from the rower.

The result also goes to connstatus.ant_last(), from where the training recorder saves it with the
training, as "ant" in its .json file. Only for debugging, the web page doesn't show it.

    grep -oH '"ant": {[^}]*}' trainings/*.json | tail -5
    grep -ah "ANT+ distance" src/pirowflo.log* | sort | tail -8
"""

import logging
import time
from collections import deque

from adapters import connstatus, workout

logger = logging.getLogger(__name__)

SETTLE_S = 3.0      # the distance hasn't changed for this long: the rower has stopped
KEEP = 6            # how many distances are logged
# The stick picks up the message for a time slot shortly before it. A transmission reported this
# soon after the hand-over may still have carried the message before, so it is not counted.
MARGIN_S = 0.01


def clock_text(t):
    ms = int(round(t * 1000))
    return "%s.%03d" % (time.strftime("%H:%M:%S", time.localtime(ms // 1000)), ms % 1000)


def metres_text(metres):
    return "{:,} m".format(metres).replace(",", ".")


class Entry:
    def __init__(self, metres, rower):
        self.metres = metres
        self.rower = rower     # when it came from the rower
        self.stick = None      # when it was first handed to the stick
        self.sent = None       # when the stick reported it as transmitted


class DistanceLog:

    def __init__(self, state=None):
        self.workout = workout.current if state is None else state
        self.entries = deque(maxlen=KEEP)
        self.metres = None
        self.on_stick = None       # (entry, when) of the message the stick holds now
        self.tx_seen = False       # the stick reports its transmissions at all
        self.reported = True

    def rower(self, metres, at):
        """The newest distance, and when it came from the rower."""
        metres = int(metres)
        if metres == self.metres:
            return
        if self.metres is None or metres < self.metres:      # start, or the rower went back to 0
            if not self.reported and self.entries:
                self.finish()
            self.entries.clear()
            self.on_stick = None
            self.reported = True
        else:
            self.reported = False
            connstatus.ant_last(None)
        self.metres = metres
        self.entries.append(Entry(metres, at))

    def written(self, has_distance, ok, at):
        """A message was handed to the stick; it replaces the one before."""
        self.on_stick = None
        if has_distance and ok and self.entries:
            entry = self.entries[-1]
            if entry.stick is None:
                entry.stick = at
            self.on_stick = (entry, at)

    def transmitted(self, at):
        """The stick reported a transmission on the rower channel. True if it was a distance."""
        self.tx_seen = True
        if not self.on_stick:
            return False
        entry, since = self.on_stick
        if at - since < MARGIN_S:
            return False
        if entry.sent is None:
            entry.sent = at
        return True

    def tick(self, now):
        """Write the log once the rower has stopped."""
        if self.reported or not self.entries:
            return
        last = self.entries[-1]
        stopping = self.workout.state == workout.ENDED and self.workout.reason == "stop"
        # PiRowFlo is being stopped: it ends in about 2 s, so don't wait
        if now - last.rower >= SETTLE_S or (stopping and last.sent is not None):
            self.finish()

    def finish(self):
        self.reported = True
        self.report()
        connstatus.ant_last(self.result())

    def result(self):
        """The last distance as it is saved with the training; times are unix times."""
        last = self.entries[-1]

        def ms(t):
            return None if t is None else round(t, 3)
        return {"distance_m": last.metres, "from_rower": ms(last.rower), "to_stick": ms(last.stick),
                "sent": ms(last.sent), "delay_s": None if last.sent is None else round(last.sent - last.rower, 2),
                "stick_reports": self.tx_seen}

    def report(self):
        for entry in self.entries:
            logger.info("ANT+ distance: %s", self.line(entry))
        if (self.workout.state == workout.ENDED and self.workout.since is not None
                and self.workout.since >= self.entries[0].rower):
            logger.info("ANT+ distance: training ended %s (%s)", clock_text(self.workout.since),
                        workout.REASONS.get(self.workout.reason, self.workout.reason))
        last = self.entries[-1]
        if last.sent is not None:
            logger.info("ANT+ distance: LAST ONE %s left the stick at %s, %.2f s after it came from the rower",
                        metres_text(last.metres), clock_text(last.sent), last.sent - last.rower)
        elif not self.tx_seen:
            logger.warning("ANT+ distance: this stick doesn't report its transmissions, so the log only "
                           "shows when %s was handed to it", metres_text(last.metres))
        else:
            logger.warning("ANT+ distance: LAST ONE %s, no transmission reported by the stick",
                           metres_text(last.metres))

    @staticmethod
    def line(entry):
        def at(t):
            return clock_text(t) if t is not None else "-"
        return "%s | from the rower %s | to the stick %s | sent %s" % (
            metres_text(entry.metres), at(entry.rower), at(entry.stick), at(entry.sent))
