"""Record each rowing session and save it as a FIT file when it ends.

Runs as one more thread in the rower program, next to LiveStatus: it only reads the latest values
the adapters hand to the BLE / ANT+ threads (LatestDeque.latest), once a second. It never writes
to the queues and catches its own errors, so the S4 / SmartRow / FTMS inputs and the BLE / ANT+
outputs work the same with or without it.
"""

import logging
import threading
import time

from adapters import athletes, connstatus
from adapters.trainings import session, store

logger = logging.getLogger(__name__)

INTERVAL_S = 1.0


class Recorder(threading.Thread):

    def __init__(self, sources, interface, outputs, path=None, live=connstatus.input_live,
                 maintenance_path=None, athletes_path=None):
        super().__init__(name="TrainingRecorder", daemon=True)
        self.maintenance_path = maintenance_path   # None: maintenance.json, False: don't count
        self.sources = sources
        self.interface = interface
        self.outputs = outputs
        self.path = path
        self.live = live          # False while no rower is connected: its values are placeholders
        self.athletes_path = athletes_path
        self.tracker = session.Tracker()
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.errors = 0

    def latest(self):
        if not self.live():
            return None
        return next((s.latest for s in self.sources if s.latest is not None), None)

    def tick(self, now=None):
        with self.lock:
            done = self.tracker.feed(self.latest(), time.monotonic() if now is None else now)
        if done:
            self.save(done)

    def athlete(self):
        """Who rowed: the athlete of the paired ANT+ strap, else the one picked on the web page."""
        try:
            return athletes.resolve(connstatus.ant_hr_number(), path=self.athletes_path)
        except Exception as e:
            logger.warning("Could not read the athletes: %s", e)
            return None

    def save(self, done):
        tags = self.count(done)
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
        while not self.stop_event.wait(INTERVAL_S):
            try:
                self.tick()
            except Exception as e:  # never stop the rower for the training log
                self.errors += 1
                if self.errors <= 3:
                    logger.warning("Training recorder: %s", e)

    def stop(self):
        """PiRowFlo stops: save the running session."""
        self.stop_event.set()
        try:
            with self.lock:
                done = self.tracker.finish()
            if done:
                self.save(done)
        except Exception as e:
            logger.warning("Could not save the training: %s", e)
