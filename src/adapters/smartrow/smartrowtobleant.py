import logging
import os
import struct

import gatt
import threading
from time import sleep
import time
from copy import deepcopy

from adapters import btadapters
from adapters import connstatus
from . import smartrowreader

logger = logging.getLogger(__name__)


class DataLogger():

    # "a" was read as distance plus energy, but it is distance plus elapsed time: the SmartRow
    # sends no energy at all (checked with a btmon capture), so the kcal are calculated here.
    DISTANCE_TIME_MESSAGE = "a"
    WORK_STROKE_LENGTH_MESSAGE = "b"
    POWER_MESSAGE = "c"
    STROKE_RATE_STROKE_COUNT_MESSAGE = "d"
    PACE_MESSAGE = "e"
    FORCE_MESSAGE = "f"
    FIRST_PART_FORCE_CURVE_MESSAGE = "x"
    SECOND_PART_FORCE_CURVE_MESSAGE = "y"
    THIRD_PARD_FORCE_CURVE_MESSAGE = "z"

    def __init__(self, rower_interface=None):
        self._rower_interface = None
        if rower_interface is not None:
            self.attach(rower_interface)

        self.WRValues_rst = None
        self.WRValues = None
        self.WRValues_standstill = None
        self.SmartRowHalt = None
        self.SmartRowV3 = False
        self.bad_events = 0
        self.kcal = None
        self.last_elapsed = None

        self._reset_state()

    def _reset_state(self):
        self.WRValues_rst = {
            'stroke_rate': 0,
            'total_strokes': 0,
            'total_distance_m': 0,
            'instantaneous pace': 0,
            'speed': 0,
            'watts': 0,
            'total_kcal': 0,
            'total_kcal_hour': 0,
            'total_kcal_min': 0,
            'heart_rate': 0,
            'elapsedtime': 0.0,
            'work': 0,
            'stroke_length': 0,
            'force': 0,
            'force_curve': [],
            'watts_avg':0,
            'pace_avg':0
        }
        self.WRValues = deepcopy(self.WRValues_rst)
        self.WRValues_standstill = deepcopy(self.WRValues_rst)
        self.SmartRowHalt = False
        self.kcal = 0.0
        self.last_elapsed = 0
        self.last_active = time.time()  # last time the distance changed (see rest_due)
        self.last_stroke_time = time.time()  # last time the stroke count changed (see values)

    def attach(self, rower_interface):
        """Take the messages of this (new) SmartRow connection; replies go back to it."""
        self._rower_interface = rower_interface
        rower_interface.register_callback(self.on_row_event)

    def rest_due(self, rest_s):
        """True after rest_s seconds without rowing (0: never)."""
        return rest_s > 0 and time.time() - self.last_active >= rest_s

    def values(self):
        """A copy of the values to hand out. After STANDSTILL_S without a new stroke the rowing
        values are 0, as for the S4 and FTMS inputs. The SmartRow sets them to 0 itself at a
        halt, but not when the connection is lost: then no message comes at all."""
        values = deepcopy(self.WRValues)
        if time.time() - self.last_stroke_time >= STANDSTILL_S:
            values.update({'stroke_rate': 0, 'instantaneous pace': 0, 'speed': 0, 'watts': 0})
        return values

    def update_time_and_kcal(self, elapsed):
        # The SmartRow's own timer: it starts at the first stroke after a reset and runs on at
        # a standstill, like the timer PiRowFlo kept itself before.
        if elapsed < self.last_elapsed:  # the SmartRow was reset
            self.kcal = 0.0
        elif not self.SmartRowHalt and elapsed - self.last_elapsed <= 5:
            # Concept2's formula for a rower: kcal per hour = watts x 4 x 0.8604 + 300. Only
            # while rowing, so the kcal no longer rise at a standstill (the SmartRow app does
            # the same).
            self.kcal += (elapsed - self.last_elapsed) * (self.WRValues['watts'] * 4 * 0.8604 + 300) / 3600
        self.last_elapsed = elapsed
        self.WRValues.update({'elapsedtime': elapsed})
        self.WRValues.update({'total_kcal': int(round(self.kcal))})

    # SmartRow V3 support, restored from inonoob/pirowflo#52 (dan06, tested with firmware V3.00).
    # It was lost when 1fa932d put back the version from before that PR. Two changes, as in
    # SmartRowBridge and qdomyos-zwift (tested with V3.10): any "V3." version asks for the
    # KEYLOCK challenge (not only "V3.00"), and a challenge with a bad checksum is asked for again.
    # Pulleys before V3 (e.g. V2.00) never send either, so for them nothing changes.

    def keylock_response(self, event):
        """Answer to a "KEYLOCK=<6 hex><2 hex checksum>" challenge, or "#" to ask for a new one."""
        try:
            challenge = event[event.index("KEYLOCK="):]
            key = challenge[0:14]
            checksum = challenge[14:16]
            if f'{(sum(ord(ch) for ch in key)):0>4X}'[-2:] != checksum.upper():
                logger.warning("SmartRow V3 KEYLOCK checksum bad, asking again: %r", event)
                return "#"
            a = (int(challenge[10:14], 16) * 17923) // 256
            return "\r" + f'{a:0>6x}'[2:] + "\r"
        except ValueError:
            logger.warning("SmartRow V3 KEYLOCK not understood, asking again: %r", event)
            return "#"

    def send_to_smartrow(self, text):
        for ch in text:
            self._rower_interface.characteristic_write_value(struct.pack("<b", ord(ch)))
            sleep(0.1)

    @staticmethod
    def v3_decrypt(event):
        # SmartRow V3 obfuscates the distance digits (characters 1-5): keep only the low nibble.
        return event[0] + ''.join(chr(ord(c) & 15 | 0x30) for c in event[1:6]) + event[6:]

    # Force curve of the last stroke, in N.
    FORCE_CURVE_STEP_N = 16

    def parse_force_curve(self, event):
        part = "xyz".index(event[0])
        points = [max(0, ord(c) - 33) * self.FORCE_CURVE_STEP_N for c in event[6:14]]
        if len(points) != 8:
            return
        if part == 0:
            self._curve = [points]
        elif getattr(self, "_curve", None) is not None and len(self._curve) == part:
            self._curve.append(points)
        else:
            self._curve = None
            return
        if part == 2:
            curve = self._curve[0] + self._curve[1] + self._curve[2]
            self._curve = None
            self.WRValues.update({'force_curve': curve, 'force': max(curve)})

    # Drop corrupted or cut-off data messages. Checking is switched off if it keeps failing.
    CHECKSUM_GIVE_UP = 50

    def checksum_ok(self, event):
        event = event.rstrip("\r\n")
        if not event or event[0] not in "abcdefxyz":
            return True
        if len(event) < 16:
            return False
        if getattr(self, "_checksum_off", False):
            return True
        wanted = event[14:16].upper()
        candidates = [event] + ([self.v3_decrypt(event)] if self.SmartRowV3 else [])
        if any('%02X' % (sum(ord(c) for c in e[:14]) & 0xff) == wanted for e in candidates):
            self._checksum_fails = 0
            return True
        self._checksum_fails = getattr(self, "_checksum_fails", 0) + 1
        if self._checksum_fails <= 5:
            logger.warning("SmartRow message with a bad checksum dropped: %r", event)
        if self._checksum_fails >= self.CHECKSUM_GIVE_UP:
            logger.warning("SmartRow checksums keep failing, checking switched off")
            self._checksum_off = True
            return True
        return False

    def on_row_event(self, event):
        connstatus.input_data()
        if "V3." in event:
            logger.info("SmartRow V3 (%s): asking for the KEYLOCK challenge", event.strip())
            self.SmartRowV3 = True
            self.send_to_smartrow("#")
            return
        if "KEYLOCK" in event:
            self.SmartRowV3 = True
            logger.info("Answering the SmartRow V3 KEYLOCK challenge")
            self.send_to_smartrow(self.keylock_response(event))
            return
        if not event:
            return
        if not self.checksum_ok(event):
            return
        if self.SmartRowV3:
            event = self.v3_decrypt(event)
        distance = self.WRValues['total_distance_m']
        strokes = self.WRValues['total_strokes']
        try:
            self.parse_event(event)
            if self.WRValues['total_distance_m'] != distance:
                self.last_active = time.time()
            if self.WRValues['total_strokes'] != strokes:
                self.last_stroke_time = time.time()
        except (ValueError, IndexError) as e:
            self.bad_events += 1
            if self.bad_events <= 10:
                logger.warning("SmartRow message not understood (%s): %r", e, event)

    def parse_event(self, event):
        if event[0] == self.DISTANCE_TIME_MESSAGE:
            # "a0015800306": 158 m, 3:06 (minutes [6:9], seconds [9:11])
            event = event.replace(" ", "0")
            self.WRValues.update({'total_distance_m': int((event[1:6]))})
            self.update_time_and_kcal(int(event[6:9]) * 60 + int(event[9:11]))

        if event[0] == self.WORK_STROKE_LENGTH_MESSAGE:
            event = event.replace(" ", "0")
            #print(event)
            self.WRValues.update({'total_distance_m': int((event[1:6]))})
            self.WRValues.update({'work': float(event[7:11])/10})
            self.WRValues.update({'stroke_length': int((event[11:14]))})

        if event[0] == self.POWER_MESSAGE:
            event = event.replace(" ", "0")
            self.WRValues.update({'total_distance_m': int((event[1:6]))})
            if self.SmartRowHalt == True:
                self.WRValues.update({'watts': 0})
            else:
                self.WRValues.update({'watts': int((event[6:9]))})
            self.WRValues.update({'watts_avg': float((event[9:14]))/10})

        if event[0] == self.STROKE_RATE_STROKE_COUNT_MESSAGE:
            event = event.replace(" ", "0")
            self.WRValues.update({'total_distance_m': int((event[1:6]))})
            if self.SmartRowHalt == True:
                self.WRValues.update({'stroke_rate': 0})
            else:
                self.WRValues.update({'stroke_rate': int(round(int(event[6:9]) / 5))})
            self.WRValues.update({'total_strokes':int((event[9:13]))})

        if event[0] == self.PACE_MESSAGE:
            event = event.replace(" ", "0")
            self.WRValues.update({'total_distance_m': int((event[1:6]))})
            pace_inst = int(event[6])*60 + int(event[7:9])
            # At a halt both pace and speed are 0. Before, the speed was calculated from the
            # pace after it had been set to 0, so a halted rower reported a speed but no pace.
            if self.SmartRowHalt == True or pace_inst == 0:
                self.WRValues.update({'instantaneous pace': 0})
                self.WRValues.update({'speed': 0})
            else:
                self.WRValues.update({'instantaneous pace': pace_inst})
                self.WRValues.update({'speed': int(500 * 100 / pace_inst)}) # speed in cm/s
            pace_avg = int(event[9])*60 + int(event[10:12])
            self.WRValues.update({'pace_avg': pace_avg})

        if event[0] == self.FORCE_MESSAGE:
            event = event.replace(" ", "0")
            self.WRValues.update({'total_distance_m': int((event[1:6]))})
            self.SmartRowHalt = event[11] == "!"

        if event[0] in (self.FIRST_PART_FORCE_CURVE_MESSAGE, self.SECOND_PART_FORCE_CURVE_MESSAGE,
                        self.THIRD_PARD_FORCE_CURVE_MESSAGE):
            self.parse_force_curve(event)

        logger.debug(self.WRValues)


def connectSR(manager,smartrow):
    smartrow.connect()
    manager.run()

def reset(smartrow):
    smartrow.characteristic_write_value(struct.pack("<b", 13))
    sleep(0.002)
    smartrow.characteristic_write_value(struct.pack("<b", 86))
    sleep(0.002)
    smartrow.characteristic_write_value(struct.pack("<b", 64))
    sleep(0.002)
    smartrow.characteristic_write_value(struct.pack("<b", 13))

def heartbeat(sr, stop):
    while not stop.is_set():
        try:
            sr.characteristic_write_value(struct.pack("<b", 36))
        except Exception as e:  # the connection is gone; the main loop notices and reconnects
            logger.debug("SmartRow poll failed: %s", e)
            return
        sleep(1)


# Pulley rest, as in SmartRowBridge: after this long without rowing, let go of the SmartRow.
# Without the "$" every second it switches itself off about a minute later, which saves its
# batteries; before, it stayed on as long as PiRowFlo ran. It is not looked for again during
# REST_HOLD_S, while it switches off; after that a pull of the handle wakes it and PiRowFlo
# connects again. 0 keeps it connected.
REST_S = float(os.environ.get("PIROWFLO_SMARTROW_REST_S", "600"))
REST_HOLD_S = 90
CONNECT_TIMEOUT_S = 30  # from finding the SmartRow to its services being resolved
RETRY_DELAY_S = 5       # before searching again after a lost or failed connection
SEARCH_RETRY_S = 30     # after the search itself failed (e.g. Bluetooth adapter off)
EXT_HR_TIMEOUT_S = 30   # an ANT+ strap heart rate older than this is not reported
STANDSTILL_S = 10       # s without a new stroke before the rowing values are 0 (as for the S4)


class Publisher():
    """Hands the values to the BLE and ANT+ threads and handles their messages, also while the
    SmartRow is not connected, so the apps connected to PiRowFlo keep their connection."""

    def __init__(self, data, in_q, ble_out_q, ant_out_q):
        self.data = data
        self.in_q = in_q
        self.ble_out_q = ble_out_q
        self.ant_out_q = ant_out_q
        self.ext_hr_time = None
        self.reset_requested = False

    def step(self):
        while not self.in_q.empty():
            # The queue carries reset requests from the BLE thread ("reset_ble") and heart
            # rate from an ANT+ strap ("hr <bpm>", from the ANT thread). Only the first is a
            # reset; treating every message as one reset the SmartRow with each heartbeat.
            parts = self.in_q.get().split()
            if parts and parts[0] == "hr":
                self.data.WRValues.update({'heart_rate': int(parts[1])})
                self.ext_hr_time = time.time()
                connstatus.hr_source("ant")
            elif parts:
                logger.info("Reset requested: %s", parts[0])
                self.reset_requested = True
        if self.ext_hr_time is not None and time.time() - self.ext_hr_time > EXT_HR_TIMEOUT_S:
            self.data.WRValues.update({'heart_rate': 0})
            self.ext_hr_time = None
            connstatus.hr_source(None)
        # Hand out copies: the BLE thread converts the values it gets in place (to int), which
        # changed this thread's own values while it was still updating them.
        self.ble_out_q.append(self.data.values())
        self.ant_out_q.append(self.data.values())

    def wait(self, condition=lambda: False, timeout=None):
        """Keep publishing until condition() is true (True) or timeout seconds have passed (False)."""
        start = time.time()
        while not condition():
            if timeout is not None and time.time() - start >= timeout:
                return False
            self.step()
            sleep(0.1)
        return True


def close(manager, smartrow):
    try:
        if smartrow.link_up():
            smartrow.disconnect()
    except Exception as e:
        logger.debug("Disconnecting from the SmartRow failed: %s", e)
    manager.stop()  # ends manager.run() in the connection thread


def main(in_q, ble_out_q, ant_out_q):
    adapter_name = btadapters.smartrow_adapter()
    SRtoBLEANT = DataLogger()
    publisher = Publisher(SRtoBLEANT, in_q, ble_out_q, ant_out_q)
    # The SmartRow is reset once, at the first connection, to start a session at 0. Not after a
    # reconnect: after a lost connection that would wipe the session, and after a rest the
    # SmartRow has switched itself off and starts at 0 anyway (a reset would only wipe the
    # first strokes rowed to wake it). An app can still ask for a reset.
    first_connection = True

    while True:
        # Search in a thread so the values keep going out meanwhile (the search only ends
        # when the SmartRow advertises, e.g. after a pull of the handle).
        found = {}
        connstatus.set_input("searching", name=None, address=None)
        finder = threading.Thread(target=btadapters.search,
                                  args=(found, smartrowreader.connecttosmartrow, adapter_name, found))
        finder.daemon = True
        finder.start()
        publisher.wait(lambda: 'mac' in found or 'error' in found)
        if 'error' in found:
            logger.warning("Search for the SmartRow failed: %s; trying again in %d s",
                           found['error'], SEARCH_RETRY_S)
            publisher.wait(timeout=SEARCH_RETRY_S)
            continue

        manager = gatt.DeviceManager(adapter_name=adapter_name)
        connstatus.set_input("connecting", name=found.get('name') or "SmartRow", address=found['mac'])
        smartrow = smartrowreader.SmartRow(mac_address=found['mac'], manager=manager)
        SRtoBLEANT.attach(smartrow)
        BC = threading.Thread(target=connectSR, args=(manager, smartrow))
        BC.daemon = True
        BC.start()
        publisher.wait(lambda: smartrow.ready() or smartrow.connection_lost(), CONNECT_TIMEOUT_S)
        if not smartrow.ready():
            logger.warning("Could not connect to the SmartRow; searching again in %d s", RETRY_DELAY_S)
            connstatus.set_input("lost")
            close(manager, smartrow)
            publisher.wait(timeout=RETRY_DELAY_S)
            continue

        connstatus.set_input("connected")
        logger.info("SmartRow Ready and sending data to BLE and ANT Thread")
        stop_heartbeat = threading.Event()
        HB = threading.Thread(target=heartbeat, args=(smartrow, stop_heartbeat))
        HB.daemon = True
        HB.start()
        if first_connection:
            first_connection = False
            # Give the user time to put back the handle after pulling it to wake the SmartRow:
            # it is very sensitive to touches, which easily count 1 m right after the reset.
            publisher.wait(timeout=3)
            reset(smartrow)
            publisher.wait(timeout=1)
            publisher.reset_requested = False

        SRtoBLEANT.last_active = time.time()
        rest = False
        while True:
            if smartrow.connection_lost():
                if smartrow.link_up():
                    # BlueZ can report a disconnect right after connecting while the link stays
                    # up (SmartRowBridge saw this at a cold boot); only a link that is down counts.
                    logger.info("Ignoring a disconnect event: the SmartRow is still connected")
                    smartrow.clear_lost()
                else:
                    break
            if SRtoBLEANT.rest_due(REST_S):
                rest = True
                break
            if publisher.reset_requested:
                publisher.reset_requested = False
                reset(smartrow)
            publisher.step()
            sleep(0.1)

        stop_heartbeat.set()
        close(manager, smartrow)
        connstatus.set_input("resting" if rest else "lost")
        if rest:
            logger.info("No rowing for %d min: let go of the SmartRow so it switches itself off. "
                        "Pull the handle to wake it; PiRowFlo looks for it again in %d s.",
                        REST_S // 60, REST_HOLD_S)
            publisher.wait(timeout=REST_HOLD_S)
        else:
            logger.warning("Lost the connection to the SmartRow; searching again in %d s", RETRY_DELAY_S)
            publisher.wait(timeout=RETRY_DELAY_S)


if __name__ == '__main__':
    main()
