"""Share the live rowing values with the OLED screen.

The rower adapters (S4, SmartRow, FTMS) hand their values to the BLE and ANT+ threads through
deques that those threads empty. LatestDeque remembers the last value appended, and LiveStatus
writes it to a small JSON file that the screen process and the web page read: right after a value
changed (checked 10 times a second) and at least every 0.5 s. Where /tmp is on the SD card
instead of in memory, only every 0.5 s, to spare the card. The file is written to a temporary
name and renamed, so nobody reads half a file.
"""

import json
import logging
import os
import threading
import time
from collections import deque

from adapters import connstatus, ready, workout

logger = logging.getLogger(__name__)

LIVE_FILE = os.environ.get("PIROWFLO_LIVE_FILE", "/tmp/pirowflo-live.json")
INTERVAL_S = 0.5   # the file is rewritten at least this often, so readers know it is live
FAST_S = 0.1       # how often a changed value is looked for (the adapters hand them out as often)


class LatestDeque(deque):
    """A deque that also keeps the last value appended, even after a reader popped it, and when
    its distance came in (distance_at: metres, unix time)."""

    latest = None
    distance_at = (None, None)

    def pop(self):
        """For the watch and the apps; latest keeps the rower's own distance (the finish time of a
        set distance is worked out from it)."""
        return workout.current.limited(super().pop())

    def append(self, value):
        self.latest = value
        metres = value.get("total_distance_m") if isinstance(value, dict) else None
        if metres != self.distance_at[0]:
            self.distance_at = (metres, time.time())
        super().append(value)


def snapshot(values):
    """The values the screen shows, in plain units."""
    if not values:
        return {}
    return {
        "spm": values.get("spm", values.get("stroke_rate", 0) / 2),     # stroke_rate: 0.5/min units
        "strokes": values.get("total_strokes", 0),
        "distance_m": values.get("total_distance_m", 0),
        "pace_s": values.get("instantaneous pace", 0),      # s per 500 m, 0 = standing still
        "watts": values.get("watts", 0),
        "watts_avg": values.get("watts_avg", 0),
        "heart_rate": values.get("heart_rate", 0),
        "elapsed_s": values.get("elapsedtime", 0),
        "kcal": values.get("total_kcal", 0),
        "drive_s": values.get("drive_time", 0),             # S4, SmartRow and PM5, average, 0 = unknown
        "ratio": values.get("stroke_ratio", 0),             # recovery / drive
        "stroke_length_cm": values.get("stroke_length", 0),  # SmartRow and PM5, 0 = unknown
        "work_j": values.get("work", 0),                     # per stroke, SmartRow and PM5
        "force_n": values.get("force", 0),                   # peak force of the last stroke, N
        "force_curve": values.get("force_curve") or [],      # its 24 points in N, SmartRow and PM5
    }


def rower_state():
    """Whether rowing can start: the connection and the tap on Ready (adapters/ready.py)."""
    return dict(ready.current.snapshot(), state=connstatus.input_info().get("state"))


def in_memory(path, mounts="/proc/mounts"):
    """Whether path is on a file system in memory (tmpfs), so writing often costs no SD card wear."""
    path = os.path.realpath(path)
    best, kind = "", None
    try:
        with open(mounts) as f:
            for line in f:
                _device, mount, fstype = line.split()[:3]
                if (path + "/").startswith(mount.rstrip("/") + "/") and len(mount) >= len(best):
                    best, kind = mount, fstype
    except (OSError, ValueError):
        return False
    return kind in ("tmpfs", "ramfs")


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

    def latest(self):
        return next((s.latest for s in self.sources if s.latest is not None), None)

    def shown(self):
        """The latest values. Once a set distance is done they stop at its end, not before: the
        rowing page needs the value past it for the finish time."""
        values = self.latest()
        return workout.current.limited(values) if workout.current.state == workout.ENDED else values

    def write_once(self):
        values = self.shown()
        data = {"time": time.time(), "interface": self.interface, "outputs": self.outputs,
                "values": snapshot(values),
                "workout": workout.current.snapshot(),
                "goal": workout.current.goal,
                "rower": rower_state(),
                "connections": connstatus.snapshot(self.interface, "BLE" in self.outputs,
                                                   "ANT+" in self.outputs, self.ble_clients,
                                                   ours=[connstatus.ble_strap_address()])}
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.replace(tmp, self.path)

    def run(self):
        errors = 0
        fast = in_memory(os.path.dirname(self.path))
        logger.info("Live values for the web page and the screen: up to %d times per second",
                    round(1 / (FAST_S if fast else INTERVAL_S)))
        written, written_at = None, 0
        while not self.stop_event.wait(FAST_S if fast else INTERVAL_S):
            try:
                now = time.monotonic()
                state = (snapshot(self.shown()), workout.current.snapshot(), workout.current.goal, rower_state())
                if state != written or now - written_at >= INTERVAL_S:
                    self.write_once()
                    written, written_at = state, now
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
