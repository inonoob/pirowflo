"""FTMS rower as data source: read its Rower Data and hand the values to the BLE and ANT+ threads."""

import logging
import threading
import time
from copy import deepcopy

import gatt

from adapters import btadapters
from adapters import connstatus
from adapters import devices
from . import c3sensor
from . import ftmsreader
from . import rowerdata

logger = logging.getLogger(__name__)

EXT_HR_TIMEOUT = 30    # s without a heart rate message before that heart rate counts as stale
ROWER_HR_TIMEOUT = 5   # s without a heart rate in Rower Data before that one counts as stale
STANDSTILL_S = 10      # s without a new stroke before the rower counts as standing still (as for the S4)
CONNECT_TIMEOUT_S = 30
RETRY_DELAY_S = 5
SEARCH_RETRY_S = 30  # after the search itself failed (e.g. Bluetooth adapter off)
MAX_STROKE_RATE = 120  # 0.5/min units: 60 strokes/min, more than any rower rows
KEEP_TIMES = 10        # strokes in the average pull and recovery
KEEP_ENDS = 20         # strokes kept in stroke_ends
MAX_DISTANCE_STEP = 20  # m between two messages (they come several times a second)


def parse_heart_rate(data):
    """Heart rate in bpm from a Heart Rate Measurement (0x2A37): uint8, or uint16 if bit 0 is set."""
    if len(data) >= 3 and data[0] & 0x01:
        return int.from_bytes(data[1:3], "little")
    if len(data) >= 2:
        return data[1]
    raise ValueError("Heart Rate Measurement too short")


class DataLogger():

    def __init__(self, rower_interface=None, clock=time.time):
        self.clock = clock
        self.lock = threading.Lock()
        self.fields = {}          # last value of every Rower Data field received
        self.ext_hr = 0           # heart rate from an ANT+ strap
        self.ext_hr_time = None
        self.ble_hr = 0           # heart rate from the rower's Heart Rate service (0x2A37)
        self.ble_hr_time = None
        self.rower_hr = 0         # heart rate field of Rower Data
        self.rower_hr_time = None
        self.hr_source = None     # which heart rate is used, logged when it changes
        self.hr_choice = devices.hr_source()   # Devices tab: auto, rower or ant
        self.start_time = None    # own timer, for rowers that do not send the elapsed time
        self.elapsed = None       # last elapsed time handed out, corrected at a minute rollover
        self.last_stroke_count = None
        self.last_stroke_time = None
        self.bad_messages = 0
        self.stroke = {'work': 0, 'stroke_length': 0}   # of the last stroke, from a rower that tells (c3sensor.py)
        self.ends = ()            # the last strokes: (stroke, time.monotonic() at the end of the pull, metres, pull, recovery)
        self.times = []           # pull and recovery of the last strokes
        self.pending_distance = None  # a distance jump that waits for the next message to confirm it
        if rower_interface is not None:
            self.attach(rower_interface)

    def attach(self, rower_interface):
        rower_interface.register_callback(self.on_rower_data)
        if hasattr(rower_interface, "register_hr_callback"):
            rower_interface.register_hr_callback(self.on_heart_rate)
        if hasattr(rower_interface, "register_stroke_callback"):
            rower_interface.register_stroke_callback(self.on_stroke)

    def on_rower_data(self, data):
        try:
            values = rowerdata.parse(data)
        except ValueError as e:
            self._bad(e, data)
            return
        connstatus.input_data()
        logger.debug("Rower Data %s: %s", bytes(data).hex(), values)
        now = self.clock()
        with self.lock:
            if not self._plausible(values):
                self._bad("Implausible Rower Data skipped (%s)" % values, data)
                return
            # The heart rate is kept apart: a rower that stops sending it (the SmartRow app's
            # rebroadcast sent one value and then none) must not leave it frozen.
            if "heart_rate" in values:
                self.rower_hr, self.rower_hr_time = values["heart_rate"], now
            self.fields.update({k: v for k, v in values.items() if k != "heart_rate"})
            count = self.fields.get("stroke_count", 0)
            if count != self.last_stroke_count:
                self.last_stroke_count = count
                self.last_stroke_time = now
            if self.start_time is None and count > 0:
                self.start_time = now
            if "elapsed_time" in values:
                self.elapsed = self._follow_on(values["elapsed_time"], self.elapsed)

    def _plausible(self, values):
        # A WaterRower ComModule sent one message with 127 strokes/min and 1444 m between
        # 476 and 487 m. Skip such a message. A distance jump is accepted when the next message
        # confirms it, e.g. after reconnecting while the S4 counted on.
        if values.get("stroke_rate", 0) > MAX_STROKE_RATE:
            return False
        distance = values.get("total_distance")
        previous = self.fields.get("total_distance")
        if distance is None or previous is None or distance - previous <= MAX_DISTANCE_STEP:
            self.pending_distance = None
            return True
        if self.pending_distance is not None and abs(distance - self.pending_distance) <= MAX_DISTANCE_STEP:
            self.pending_distance = None
            return True
        self.pending_distance = distance
        return False

    @staticmethod
    def _follow_on(elapsed, previous):
        # The WaterRower ComModule reads the S4's seconds and minutes one after the other, so
        # around a rollover it sends e.g. 59 -> 0 -> 60 or 119 -> 179 -> 120 (seen in captures).
        # Near a rollover, correct such a reading by the minute or hour that makes it follow on
        # from the previous time again, as PiRowFlo does for the S4 itself. Resets, pauses and
        # other jumps are left as they are.
        if previous and not 0 <= elapsed - previous <= 2 and (elapsed % 60 >= 58 or elapsed % 60 <= 1):
            for correction in (60, -60, 3600, -3600):
                if 0 <= elapsed + correction - previous <= 2:
                    return elapsed + correction
        return elapsed

    def on_heart_rate(self, data):
        try:
            bpm = parse_heart_rate(data)
        except ValueError as e:
            self._bad(e, data)
            return
        with self.lock:
            if bpm and not self.ble_hr:
                logger.info("Heart rate from the rower's Heart Rate service: %d bpm", bpm)
            self.ble_hr = bpm
            self.ble_hr_time = self.clock()

    def on_stroke(self, data):
        s = c3sensor.decode(data)
        if not s:
            self._bad("Stroke data too short", data)
            return
        drive, recovery = s["drive"], s["recovery"] or None
        with self.lock:
            self.stroke = {'work': s["work"], 'stroke_length': s["length"]}
            self.ends = (self.ends + ((s["number"], time.monotonic(), self.fields.get("total_distance", 0), drive, recovery),))[-KEEP_ENDS:]
            self.times = (self.times + [(drive, recovery)])[-KEEP_TIMES:] if recovery else []

    def _bad(self, error, data):
        self.bad_messages += 1
        if self.bad_messages <= 10:
            logger.warning("%s: %s", error, bytes(data).hex())

    def external_heart_rate(self, bpm):
        with self.lock:
            self.ext_hr = bpm
            self.ext_hr_time = self.clock()

    def reset(self):
        # The rower is not reset (nothing is written to it); only the own timer starts over.
        with self.lock:
            self.start_time = None

    def values(self):
        """The values in PiRowFlo's units, as the S4 and SmartRow adapters hand them out."""
        now = self.clock()
        with self.lock:
            f = dict(self.fields)
            ext_hr = self.ext_hr if self.ext_hr_time and now - self.ext_hr_time < EXT_HR_TIMEOUT else 0
            ble_hr = self.ble_hr if self.ble_hr_time and now - self.ble_hr_time < EXT_HR_TIMEOUT else 0
            rower_hr = self.rower_hr if self.rower_hr_time and now - self.rower_hr_time < ROWER_HR_TIMEOUT else 0
            # The Heart Rate service first (made for it, and live where Rower Data repeated an
            # old value), then the heart rate in Rower Data, then an ANT+ strap.
            candidates = [(ble_hr, "the rower's Heart Rate service"), (rower_hr, "Rower Data"), (ext_hr, "ANT+")]
            if self.hr_choice == "rower":
                candidates = candidates[:2]
            elif self.hr_choice == "ant":
                candidates = candidates[2:]
            heart_rate, source = next(((v, s) for v, s in candidates if v), (0, None))
            if source != self.hr_source:
                self.hr_source = source
                logger.info("Heart rate from %s", source or "nowhere (none received lately)")
                connstatus.hr_source(None if not source else "ant" if source == "ANT+" else "rower",
                                     self.hr_choice)
            start_time = self.start_time
            elapsed = self.elapsed
            stroke, ends, times = self.stroke, self.ends, self.times
            # Standing still: no stroke yet, or no new stroke for STANDSTILL_S. The ComModule
            # then keeps sending the last stroke rate, and a pace that slowly rises while the
            # wheel runs down; the S4 and SmartRow adapters send 0 for both.
            standstill = not self.last_stroke_count or now - self.last_stroke_time >= STANDSTILL_S
        pace = f.get("pace", 0)
        if pace == 0xFFFF:  # no pace (the WaterRower ComModule sends this at a standstill)
            pace = 0
        if elapsed is None:
            elapsed = int(now - start_time) if start_time else 0
        rowing = not standstill
        drive, recovery = (sum(t[i] for t in times) / len(times) if times and rowing else 0.0 for i in (0, 1))
        return {
            'stroke_rate': f.get("stroke_rate", 0) if rowing else 0,   # 0.5/min, as FTMS sends it
            'total_strokes': f.get("stroke_count", 0),
            'total_distance_m': f.get("total_distance", 0),
            'instantaneous pace': pace if rowing else 0,
            'speed': int(500 * 100 / pace) if pace and rowing else 0,  # cm/s
            'watts': max(0, f.get("power", 0)) if rowing else 0,
            'total_kcal': f.get("total_energy", 0),
            'total_kcal_hour': f.get("energy_per_hour", 0),
            'total_kcal_min': f.get("energy_per_minute", 0),
            'heart_rate': heart_rate,
            'elapsedtime': elapsed,
            'work': stroke['work'],
            'stroke_length': stroke['stroke_length'],
            'force': 0,
            'drive_time': round(drive, 2),
            'recovery_time': round(recovery, 2),
            'stroke_ratio': round(recovery / drive, 1) if drive else 0.0,
            'stroke_ends': ends,
            'watts_avg': max(0, f.get("avg_power", 0)),
            'pace_avg': f.get("avg_pace", 0),
            # Rower Data can come split over several messages: the distance may arrive a
            # moment after the strokes. Until it has, total_distance_m is a placeholder 0.
            'totals_known': "total_distance" in f,
        }


class Publisher():
    """Hands the values to the BLE and ANT+ threads, also while (re)connecting."""

    def __init__(self, data_logger, in_q, ble_out_q, ant_out_q):
        self.data_logger = data_logger
        self.in_q = in_q
        self.ble_out_q = ble_out_q
        self.ant_out_q = ant_out_q

    def step(self):
        while not self.in_q.empty():
            # Reset requests from the BLE thread ("reset_ble") and heart rate from an ANT+
            # strap ("hr <bpm>", from the ANT thread).
            parts = self.in_q.get().split()
            if parts and parts[0] == "hr":
                self.data_logger.external_heart_rate(int(parts[1]))
            elif parts and parts[0] == "reset_ble":
                self.data_logger.reset()
        values = self.data_logger.values()
        self.ble_out_q.append(deepcopy(values))
        self.ant_out_q.append(values)

    def wait(self, condition=lambda: False, timeout=None):
        """Publish every 0.1 s until condition() is true or timeout seconds have passed."""
        end = None if timeout is None else time.time() + timeout
        while not condition() and (end is None or time.time() < end):
            self.step()
            time.sleep(0.1)


def close(manager, rower):
    try:
        if rower.link_up():
            rower.disconnect()
    except Exception as e:
        logger.debug("Disconnecting from the FTMS rower failed: %s", e)
    manager.stop()  # ends manager.run() in the connection thread


def connect(manager, rower):
    rower.connect()
    manager.run()


def main(in_q, ble_out_q, ant_out_q):
    run(DataLogger(), ftmsreader.find_rower, ftmsreader.FTMSRower, in_q, ble_out_q, ant_out_q)


def run(data_logger, find, rower_class, in_q, ble_out_q, ant_out_q):
    """Search, connect and pass the data on, for ever. Also used for a PM5 (pm5/blerower.py)."""
    adapter_name, label = btadapters.ftms_adapter(), rower_class.LABEL
    publisher = Publisher(data_logger, in_q, ble_out_q, ant_out_q)

    # As the SmartRow loop: search, connect, pass the data on until the connection is lost,
    # then search again. The values keep going out meanwhile, so the apps stay connected.
    # The first attempt to connect to a ComModule often fails (le-connection-abort-by-local)
    # while the next one works.
    while True:
        found = {}
        connstatus.set_input("searching", name=None, address=None)
        finder = threading.Thread(target=btadapters.search, args=(found, find, adapter_name))
        finder.daemon = True
        finder.start()
        publisher.wait(lambda: 'mac' in found or 'error' in found)
        if 'error' in found:
            logger.warning("Search for the %s failed: %s; trying again in %d s", label,
                           found['error'], SEARCH_RETRY_S)
            publisher.wait(timeout=SEARCH_RETRY_S)
            continue

        manager = gatt.DeviceManager(adapter_name=adapter_name)
        rower = rower_class(mac_address=found['mac'], manager=manager)
        data_logger.attach(rower)
        connection = threading.Thread(target=connect, args=(manager, rower))
        connection.daemon = True
        connection.start()
        publisher.wait(lambda: rower.ready() or rower.connection_lost(), CONNECT_TIMEOUT_S)
        if not rower.ready():
            logger.warning("Could not connect to the %s; searching again in %d s", label, RETRY_DELAY_S)
            connstatus.set_input("lost")
            close(manager, rower)
            publisher.wait(timeout=RETRY_DELAY_S)
            continue

        connstatus.set_input("connected")
        logger.info("%s ready and sending data to BLE and ANT thread", label)
        while True:
            if rower.connection_lost():
                if rower.link_up():
                    logger.info("Ignoring a disconnect event: the %s is still connected", label)
                    rower.clear_lost()
                else:
                    break
            rower.start_if_silent()
            publisher.step()
            time.sleep(0.1)

        connstatus.set_input("lost")
        close(manager, rower)
        logger.warning("Lost the connection to the %s; searching again in %d s", label, RETRY_DELAY_S)
        publisher.wait(timeout=RETRY_DELAY_S)
