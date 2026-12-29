"""Concept2 PM5 over its own Bluetooth service as data source, with stroke length and force curve.

The PM5 also speaks FTMS (input "ftms"), but that leaves out what one stroke looks like. Its own service
tells more: 0x0031 to 0x0033 the time, distance, stroke rate, pace, calories and heart rate, 0x0035 and
0x0036 the numbers of every stroke, 0x003D the force curve. Only how often they come is written (0x0034).

The PM5 is found by its name ("PM5 ...") or its service. SkiErgs and BikeErgs have the same monitor and are
let go again. PIROWFLO_PM5_DEVICE=<address or name> uses only that one. While PiRowFlo is connected, ErgData
probably can't be, as the PM5 is made for one connection of this kind.

Written from Concept2's documents and tested with made-up messages only, not on a real PM5 yet.
"""

import logging
import time

from adapters import btadapters, connstatus, devices
from adapters.ftms import ftmsreader, ftmstobleant
from . import ROWING_SERVICE_UUID, is_pm5
from .monitor import NOT_ROWERS, Monitor

logger = logging.getLogger(__name__)


def uuid(short):
    return "ce06%04x-43e5-11e4-916c-0800200c9a66" % short


GENERAL, STATUS_1, STATUS_2, SAMPLE_RATE = (uuid(n) for n in (0x0031, 0x0032, 0x0033, 0x0034))
STROKE, STROKE_2, CURVE = (uuid(n) for n in (0x0035, 0x0036, 0x003D))
READ = (GENERAL, STATUS_1, STATUS_2, STROKE, STROKE_2, CURVE)
EVERY_100_MS = b"\x03"
CURVE_GAP_S = 1                      # between the parts of one curve

_not_usable = {}                     # address -> when it turned out to be no rower


class Decoder:
    """The PM5's messages in, a Monitor filled."""

    def __init__(self, monitor):
        self.monitor = monitor
        self.machine = None           # type of machine, once known
        self.parts = {}               # of the curve: number -> points
        self.part_at = None

    def message(self, characteristic, d):
        """True if it was understood. All numbers have their low byte first."""
        def number(i, size=2):
            return int.from_bytes(d[i:i + size], "little")
        m, size = self.monitor, len(d)
        if characteristic == GENERAL and size >= 11:
            m.workout(d[8])
            m.totals(metres=number(3, 3) / 10, seconds=number(0, 3) / 100)
            m.stroke_phase(d[10])
        elif characteristic == STATUS_1 and size >= 9:
            if size >= 17:
                self.machine = d[16]
            m.rowing(rate=d[5], pace=number(7) / 100)
            m.rower_heart_rate(d[6])
        elif characteristic == STATUS_2 and size >= 8:
            m.totals(kcal=number(6))
        elif characteristic == STROKE and size >= 20:
            m.stroke_stats(number(18), length_m=d[6] / 100, drive_s=d[7] / 100, peak_lbs=number(12) / 10,
                           work_j=number(16) / 10)
        elif characteristic == CURVE and size >= 2:
            self._curve(d)
        elif characteristic != STROKE_2:
            return False
        return True

    def _curve(self, d):
        """One part of a curve: how many parts there are, how many points are in it, its number."""
        now, count, points = self.monitor.clock(), d[0] >> 4, min(d[0] & 0x0F, (len(d) - 2) // 2)
        if d[1] in self.parts or self.part_at is not None and now - self.part_at > CURVE_GAP_S:
            self.parts = {}                       # a new curve, a part of the last one was lost
        self.part_at = now
        self.parts[d[1]] = [int.from_bytes(d[i:i + 2], "little") for i in range(2, 2 + 2 * points, 2)]
        if len(self.parts) >= count:
            curve = [p for _n, part in sorted(self.parts.items()) for p in part]
            self.parts = {}
            self.monitor.curve(curve)


class PM5(ftmsreader.FTMSRower):

    LABEL = "Concept2 PM5"

    def __init__(self, mac_address, manager):
        super().__init__(mac_address=mac_address, manager=manager)
        self.given_up = False

    def link_up(self):
        return not self.given_up and super().link_up()

    def services_resolved(self):
        super(ftmsreader.FTMSRower, self).services_resolved()
        found = {c.uuid: c for s in self.services if s.uuid == ROWING_SERVICE_UUID for c in s.characteristics}
        if GENERAL not in found:
            logger.error("[%s] has no Concept2 rowing service", self.mac_address)
            self.not_usable()
            return
        for characteristic in READ:
            if characteristic in found:
                found[characteristic].enable_notifications()
        if SAMPLE_RATE in found:
            found[SAMPLE_RATE].write_value(EVERY_100_MS)
        with self.lock:
            self.is_ready = True

    def not_usable(self):
        """Let go of it; the next search leaves it alone for a while."""
        _not_usable[self.mac_address.lower()] = time.monotonic()
        self.given_up = True
        try:
            self.disconnect()
        except Exception as e:
            logger.debug("Letting go of the PM5: %s", e)
        self._set_lost()

    def start_if_silent(self):
        """Nothing to start: a PM5 sends by itself."""

    def characteristic_value_updated(self, characteristic, value):
        for cb in list(self._callbacks):
            cb(self, characteristic.uuid, bytes(value))


class BleMonitor(Monitor):
    """A Monitor that listens to a PM5 device."""

    def __init__(self, clock=time.monotonic):
        super().__init__(clock)
        self.decoder = Decoder(self)
        self.bad = 0

    def attach(self, rower):
        self.decoder = Decoder(self)
        rower.register_callback(self.message)

    def message(self, rower, characteristic, data):
        if self.decoder.message(characteristic, data):
            connstatus.input_data()
        else:
            self.bad += 1
            if self.bad <= 10:
                logger.warning("PM5 message not understood: %s %s", characteristic[4:8], data.hex())
        if self.decoder.machine in NOT_ROWERS:
            logger.info("[%s] is a SkiErg or a BikeErg (type %d), letting go of it", rower.mac_address,
                        self.decoder.machine)
            self.decoder = Decoder(self)
            with self.lock:
                self.workout_state, self.stats_known = None, False
                self._clear()             # nothing of it counts
            rower.not_usable()


class PM5Manager(ftmsreader.FTMSRowerManager):
    """Picks the PM5 during a search, as for the other Bluetooth rowers."""

    KIND, LABEL, PIN = "pmble", PM5.LABEL, "PIROWFLO_PM5_DEVICE"

    def device_discovered(self, device):
        if self.found:
            return
        name, address = str(device.alias()), device.mac_address
        uuids = [str(u).lower() for u in ftmsreader._device_property(device, "UUIDs", [])]
        rssi = ftmsreader._device_property(device, "RSSI")
        if rssi is None:                               # known from earlier, not heard now
            return
        if self.pin:
            if self.pin.lower() in (address.lower(), name.lower()):
                self._take(address, name)
            return
        if not is_pm5(name, uuids) or address.lower() in self.local:
            return
        tried = _not_usable.get(address.lower())
        if tried is not None and time.monotonic() - tried < ftmsreader.NO_ROWER_S:
            self._skip(device, "no rower when it was tried")
            return
        address_type = str(ftmsreader._device_property(device, "AddressType", "") or "") or None
        connstatus.seen(self.KIND, name, address, rssi, address_type)
        if self.chooser.offer(address, name):
            self._take(address, name)
            return
        if self.chooser.fallback == address.upper():
            self.fallback_name = name
        self._skip(device, "not a saved rower (%s mode)" % self.chooser.mode)

    def _search_by_name(self):
        """It looks at the names all the time."""
        self.by_name = True


def find_pm5(adapter_name):
    """Block until a PM5 is found; return its address."""
    manager = PM5Manager(adapter_name=adapter_name)
    logger.info("Searching for a PM5 on %s", adapter_name)
    btadapters.power_on(adapter_name)
    manager.start_discovery()
    ticker = devices.Ticker(manager.check_fallback)
    ticker.start()
    manager.run()                                      # until one is taken
    ticker.stop_event.set()
    ticker.join(5)
    try:
        manager.stop_discovery()
    except Exception:  # discovery may already have ended
        pass
    return manager.found


def main(in_q, ble_out_q, ant_out_q):
    ftmstobleant.run(BleMonitor(), find_pm5, PM5, in_q, ble_out_q, ant_out_q)
