"""Concept2 monitor (PM5, and most likely PM3 and PM4) over its USB cable as data source.

The monitor is asked about ten times a second for its time, distance, stroke rate, power, calories, heart
rate and state, and after every pull for the numbers of that stroke and its force curve. Nothing on the
monitor is changed. Its Bluetooth and ANT+ stay free for other apps and the watch.

The cable goes from the square USB socket of the monitor to the Pi. install.sh lets PiRowFlo use it (a udev
rule). Written from Concept2's documents and tested with made-up answers only, not on a real PM5 yet.
"""

import logging
import threading
import time

from adapters import connstatus
from adapters.ftms.ftmstobleant import Publisher
from . import csafe
from .monitor import DRIVING, Monitor

logger = logging.getLogger(__name__)

VENDOR = 0x17A4               # Concept2
MODELS = {1: "Concept2 PM3", 2: "Concept2 PM4", 3: "Concept2 PM5"}      # by USB product number
NAME = "Concept2 monitor"
REPORT, REPORT_SIZE = 2, 120  # the report that a frame is sent in
READ_SIZE = 512
ANSWER_S = 0.5                # an answer has to come within this
GAP_S = 0.05                  # between two questions, as the document asks
GIVE_UP = 5                   # questions without an answer: open it again
RETRY_S = 3                   # before looking for the monitor again
RECOVERY_WAIT_S = 0.5         # after a pull, for the state in which its curve is complete
CURVE_BYTES = 32              # as many as one answer can hold
CURVE_READS = 12
NO_STATS_AFTER = 3

STATUS = csafe.frame(csafe.GET_CALORIES, csafe.GET_CADENCE, csafe.GET_POWER, csafe.GET_HEART_RATE,
                     csafe.wrap(csafe.PM, csafe.PM_WORKOUT_STATE, csafe.PM_WORK_TIME,
                                csafe.PM_WORK_DISTANCE, csafe.PM_STROKE_STATE))
CURVE = csafe.frame(csafe.wrap(csafe.PM, [csafe.PM_FORCE_PLOT, 1, CURVE_BYTES]))
STATS = csafe.frame(csafe.wrap(csafe.PM_DATA, [csafe.PM_STROKE_STATS, 1, 0]))


class Lost(Exception):
    """The monitor is not there (any more)."""


class Cable:
    """The USB side: frames out and in."""

    def __init__(self):
        import usb.core
        import usb.util
        self.usb = usb
        self.device = usb.core.find(idVendor=VENDOR)
        if self.device is None:
            raise Lost("no Concept2 monitor on USB")
        self.name = MODELS.get(self.device.idProduct, NAME)
        try:
            if self.device.is_kernel_driver_active(0):
                self.device.detach_kernel_driver(0)
        except (NotImplementedError, usb.core.USBError) as e:
            logger.debug("PM5: kernel driver: %s", e)
        try:
            try:
                config = self.device.get_active_configuration()
            except usb.core.USBError:
                self.device.set_configuration()
                config = self.device.get_active_configuration()
            usb.util.claim_interface(self.device, 0)
        except usb.core.USBError as e:
            raise Lost("the monitor can't be opened (%s); run install.sh once if it says access denied" % e)

        def endpoint(direction):
            return usb.util.find_descriptor(config[(0, 0)], custom_match=lambda x:
                                            usb.util.endpoint_direction(x.bEndpointAddress) == direction)
        self.into, self.out = endpoint(usb.util.ENDPOINT_IN), endpoint(usb.util.ENDPOINT_OUT)
        if self.into is None or self.out is None:
            raise Lost("the monitor has no way in or out")

    def send(self, frame):
        self.out.write(bytes([REPORT]) + frame.ljust(REPORT_SIZE, b"\x00"), int(ANSWER_S * 1000))

    def receive(self, timeout_s):
        """One report, without its number."""
        return bytes(self.into.read(READ_SIZE, max(1, int(timeout_s * 1000))))[1:]

    def close(self):
        try:
            self.usb.util.dispose_resources(self.device)
        except Exception as e:  # it is unplugged
            logger.debug("PM5: closing: %s", e)


class Reader:
    """Asks the monitor and hands the answers to a Monitor."""

    def __init__(self, cable, monitor, clock=time.monotonic, sleep=time.sleep):
        self.cable = cable
        self.monitor = monitor
        self.clock = clock
        self.sleep = sleep
        self.silent = 0               # questions in a row without an answer
        self.pull_at = None           # a pull ended then, and its curve is still to be read
        self.stats_missing = 0
        self.phase = None

    def ask(self, frame, wanted):
        """The answers, or {} without a good one. wanted: a command that must be in it, as an answer to an
        earlier question can still be on its way."""
        self.sleep(GAP_S)
        end = self.clock() + ANSWER_S
        try:
            self.cable.send(frame)
            while self.clock() < end:
                try:
                    found = csafe.answers(self.cable.receive(end - self.clock()))
                except ValueError as e:
                    logger.debug("PM5: %s", e)
                    continue
                if wanted in found:
                    self.silent = 0
                    return found
        except OSError as e:          # usb.core.USBError is one
            logger.debug("PM5: %s", e)
        self.silent += 1
        if self.silent >= GIVE_UP:
            raise Lost("the monitor doesn't answer")
        return {}

    def begin(self):
        """After connecting: the stroke count, and the curve of a pull from before is thrown away."""
        self.curve()
        self.stats()

    def status(self):
        a = self.ask(STATUS, (csafe.PM, csafe.PM_STROKE_STATE))
        if not a:
            return
        connstatus.input_data()
        m = self.monitor

        def number(key, size, factor=1):
            v = a.get(key, b"")
            return int.from_bytes(v[:size], "little") * factor if len(v) >= size else None
        state = number((csafe.PM, csafe.PM_WORKOUT_STATE), 1)
        if state is not None:
            m.workout(state)
        m.totals(metres=number((csafe.PM, csafe.PM_WORK_DISTANCE), 4, 0.1),
                 seconds=number((csafe.PM, csafe.PM_WORK_TIME), 4, 0.01), kcal=number(csafe.GET_CALORIES, 2))
        m.rowing(rate=number(csafe.GET_CADENCE, 2), watts=number(csafe.GET_POWER, 2))
        m.rower_heart_rate(number(csafe.GET_HEART_RATE, 1) or 0)
        self.phase = number((csafe.PM, csafe.PM_STROKE_STATE), 1)
        if m.stroke_phase(self.phase):
            self.pull_at = self.clock()

    def stats(self):
        v = self.ask(STATS, (csafe.PM_DATA, csafe.PM_STROKE_STATS)).get((csafe.PM_DATA, csafe.PM_STROKE_STATS), b"")
        if len(v) < 16:
            self.stats_missing += 1
            if self.stats_missing == NO_STATS_AFTER and not self.monitor.stats_known:
                logger.warning("PM5: no numbers per stroke, so no force curve either (an old firmware?)")
                self.monitor.no_stats = True
            return
        self.stats_missing = 0

        def number(i):
            return int.from_bytes(v[i:i + 2], "big")
        self.monitor.stroke_stats(number(6), length_m=v[5] / 100, drive_s=v[2] / 100, peak_lbs=number(8) / 10,
                                  work_j=number(14) / 10)

    def curve(self):
        """The force curve: every answer holds up to 16 points, until there are none left."""
        out = []
        for _ in range(CURVE_READS):
            v = self.ask(CURVE, (csafe.PM, csafe.PM_FORCE_PLOT)).get((csafe.PM, csafe.PM_FORCE_PLOT), b"")
            size = min(v[0], len(v) - 1) if v else 0
            if size < 2:
                break
            out += [int.from_bytes(v[i:i + 2], "little") for i in range(1, size, 2)]
        return out

    def step(self):
        self.status()
        if self.pull_at is None:
            return
        # the curve is complete in the recovery
        if self.phase in (DRIVING, 3) and self.clock() - self.pull_at < RECOVERY_WAIT_S:
            return
        self.pull_at = None
        self.stats()
        points = self.curve()
        if points:
            self.monitor.curve(points)


def listen(monitor):
    """Finds the monitor and reads it, for as long as PiRowFlo runs."""
    said = None
    while True:
        cable = None
        try:
            cable = Cable()
            connstatus.set_input("connecting", name=cable.name, port="USB")
            reader = Reader(cable, monitor)
            reader.begin()
            connstatus.set_input("connected", name=cable.name, port="USB")
            said = None
            while True:
                reader.step()
        except Lost as e:
            if str(e) != said:
                said = str(e)
                logger.warning("PM5 over USB: %s; looking again every %d s", said, RETRY_S)
            if connstatus.input_info()["state"] != "searching":
                connstatus.set_input("lost")
        finally:
            if cable:
                cable.close()
        time.sleep(RETRY_S)


def main(in_q, ble_out_q, ant_out_q):
    connstatus.set_input("searching", name=None, address=None)
    monitor = Monitor()
    publisher = Publisher(monitor, in_q, ble_out_q, ant_out_q)
    reader = threading.Thread(target=listen, args=(monitor,), daemon=True)
    reader.start()
    publisher.wait(lambda: not reader.is_alive())
    raise RuntimeError("reading the PM5 stopped")
