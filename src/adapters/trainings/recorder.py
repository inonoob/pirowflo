"""Record each rowing session and save it as a FIT file when it ends.

Runs as one more thread in the rower program, next to LiveStatus: it only reads the latest values
the adapters hand to the BLE / ANT+ threads (LatestDeque.latest), once a second. It never writes
to the queues and catches its own errors, so the S4 / SmartRow / FTMS inputs and the BLE / ANT+
outputs work the same with or without it.

It also owns the workout state (adapters/workout.py): it tells the outputs when a session starts
and ends, and ends the session when a trigger asks (End workout, KEY2, a button).
"""

import logging
import threading
import time

from adapters import athletes, connstatus, workout
from adapters.trainings import session, store

logger = logging.getLogger(__name__)

INTERVAL_S = 1.0


class Recorder(threading.Thread):

    def __init__(self, sources, interface, outputs, path=None, live=connstatus.input_live,
                 maintenance_path=None, state=None, athletes_path=None):
        super().__init__(name="TrainingRecorder", daemon=True)
        self.maintenance_path = maintenance_path   # None: maintenance.json, False: don't count
        self.sources = sources
        self.interface = interface
        self.outputs = outputs
        self.path = path
        self.live = live          # False while no rower is connected: its values are placeholders
        self.athletes_path = athletes_path
        self.tracker = session.Tracker()
        self.workout = workout.current if state is None else state
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.errors = 0

    def latest(self):
        if not self.live():
            return None
        return next((s.latest for s in self.sources if s.latest is not None), None)

    def tick(self, now=None):
        reason = self.workout.take_request()
        if reason:
            self.end(reason)
            return
        with self.lock:
            was_active = self.tracker.active
            done = self.tracker.feed(self.latest(), time.monotonic() if now is None else now)
            is_active = self.tracker.active
        # the outputs first: writing a long session's FIT file takes a moment on a Pi Zero
        if was_active and not is_active:
            self.workout.ended(self.tracker.end_reason)
        elif is_active and not was_active:
            self.workout.started()
        if done:
            self.save(done)

    def athlete(self):
        """Who rowed: the athlete of the paired ANT+ strap, else the one picked on the web page."""
        try:
            return athletes.resolve(connstatus.ant_hr_number(), path=self.athletes_path)
        except Exception as e:
            logger.warning("Could not read the athletes: %s", e)
            return None

    def end(self, reason):
        """End the running session now: save it and tell the outputs. Nothing if none runs."""
        with self.lock:
            was_active = self.tracker.active
            done = self.tracker.finish(reason)
        if was_active:
            self.workout.ended(reason)
        else:
            logger.info("End workout (%s): no session running", reason)
        if done:
            self.save(done)
        return was_active

    def save(self, done):
        tags = dict(self.count(done))
        try:
            tags["input_name"] = connstatus.input_info().get("name")   # e.g. "PM5 ..." for a Concept2
        except Exception:
            pass
        try:
            store.save(done, self.interface, self.outputs, path=self.path, tags=tags,
                       athlete=self.athlete())
        except Exception as e:
            logger.warning("Could not save the training: %s", e)

    def count(self, done):
        """Add the session to the rower's lifetime odometer (Maintenance tab); returns the
        training's tags (water level). Never stops the training from being saved."""
        if self.maintenance_path is False:
            return {}
        try:
            from adapters import maintenance
            info = connstatus.input_info()
            s = done["summary"]
            return maintenance.count_session(self.interface, info.get("address"), info.get("name"),
                                             s.get("distance_m"), s.get("duration_s"), s.get("strokes"),
                                             path=self.maintenance_path,
                                             changing=connstatus.address_changing(info.get("address")))
        except Exception as e:
            logger.warning("Could not count the session for maintenance: %s", e)
            return {}

    def run(self):
        while not self.stop_event.is_set():
            # wake early for an end request, so the outputs hear it at once
            self.workout.end_requested.wait(INTERVAL_S)
            if self.stop_event.is_set():
                break
            try:
                self.tick()
            except Exception as e:  # never stop the rower for the training log
                self.errors += 1
                if self.errors <= 3:
                    logger.warning("Training recorder: %s", e)

    def stop(self):
        """PiRowFlo stops: end the running session (saved, outputs told). True if one was running."""
        self.stop_event.set()                # the loop ends within a second
        try:
            return self.end("stop")
        except Exception as e:
            logger.warning("Could not save the training: %s", e)
            return False
