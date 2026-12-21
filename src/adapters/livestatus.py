"""Share the live rowing values with the OLED screen.

The rower adapters (S4, SmartRow, FTMS) hand their values to the BLE and ANT+ threads through
deques that those threads empty. LatestDeque remembers the last value appended, and LiveStatus
writes it every 0.5 s to a small JSON file that the screen process reads. The file is written
to a temporary name and renamed, so the screen never reads half a file.
"""

import json
import logging
import os
import threading
import time
from collections import deque

from adapters import connstatus, leds, workout

logger = logging.getLogger(__name__)

LIVE_FILE = os.environ.get("PIROWFLO_LIVE_FILE", "/tmp/pirowflo-live.json")
INTERVAL_S = 0.5


class LatestDeque(deque):
    """A deque that also keeps the last value appended, even after a reader popped it."""

    latest = None

    def append(self, value):
        self.latest = value
        super().append(value)


def snapshot(values):
    """The values the screen shows, in plain units."""
    if not values:
        return {}
    return {
        "spm": values.get("stroke_rate", 0) / 2,            # adapters send 0.5/min units
        "strokes": values.get("total_strokes", 0),
        "distance_m": values.get("total_distance_m", 0),
        "pace_s": values.get("instantaneous pace", 0),      # s per 500 m, 0 = standing still
        "watts": values.get("watts", 0),
        "watts_avg": values.get("watts_avg", 0),
        "heart_rate": values.get("heart_rate", 0),
        "elapsed_s": values.get("elapsedtime", 0),
        "kcal": values.get("total_kcal", 0),
        "drive_s": values.get("drive_time", 0),             # S4 only, 0 = unknown
        "ratio": values.get("stroke_ratio", 0),             # recovery / drive, S4 only
        "stroke_length_cm": values.get("stroke_length", 0),  # SmartRow only, 0 = unknown
        "work_j": values.get("work", 0),                     # per stroke, SmartRow only
        "force_n": values.get("force", 0),                   # peak force of the last stroke, N
    }


class LiveStatus(threading.Thread):

    def __init__(self, sources, interface, outputs, path=LIVE_FILE):
        super().__init__(name="LiveStatus", daemon=True)
        self.sources = sources        # LatestDeques; the first one with a value is used
        self.interface = interface
        self.outputs = outputs
        self.path = path
        self.stop_event = threading.Event()
        self.ble_clients = None
        if "BLE" in outputs:
            from adapters import btadapters
            self.ble_clients = connstatus.BleClients(btadapters.server_adapter())

    def write_once(self):
        values = next((s.latest for s in self.sources if s.latest is not None), None)
        data = {"time": time.time(), "interface": self.interface, "outputs": self.outputs,
                "values": snapshot(values),
                "workout": workout.current.snapshot(),
                "connections": connstatus.snapshot(self.interface, "BLE" in self.outputs,
                                                   "ANT+" in self.outputs, self.ble_clients),
                "leds": leds.status()}
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.replace(tmp, self.path)

    def run(self):
        errors = 0
        while not self.stop_event.wait(INTERVAL_S):
            try:
                self.write_once()
            except Exception as e:  # the screen is optional: never stop the rower for it
                errors += 1
                if errors <= 3:
                    logger.warning("Could not write live data for the screen: %s", e)

    def stop(self):
        self.stop_event.set()
        try:
            os.remove(self.path)
        except OSError:
            pass
