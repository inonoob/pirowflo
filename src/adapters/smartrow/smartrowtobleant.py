import logging
import os
import struct

import gatt
import threading
from time import sleep
import time
from copy import deepcopy

from adapters import btadapters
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

    def __init__(self, rower_interface):
        self._rower_interface = rower_interface
        self._rower_interface.register_callback(self.on_row_event)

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
            'watts_avg':0,
            'pace_avg':0
        }
        self.WRValues = deepcopy(self.WRValues_rst)
        self.WRValues_standstill = deepcopy(self.WRValues_rst)
        self.SmartRowHalt = False
        self.kcal = 0.0
        self.last_elapsed = 0
        self.last_active = time.time()  # last time the distance changed (see rest_due)

    def rest_due(self, rest_s):
        """True after rest_s seconds without rowing (0: never)."""
        return rest_s > 0 and time.time() - self.last_active >= rest_s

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

    def on_row_event(self, event):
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
        if self.SmartRowV3:
            event = self.v3_decrypt(event)
        distance = self.WRValues['total_distance_m']
        try:
            self.parse_event(event)
            if self.WRValues['total_distance_m'] != distance:
                self.last_active = time.time()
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
                self.WRValues.update({'stroke_rate': float((event[6:8]))*2})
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
            # V3 does not seem to send the force here (#52)
            if not self.SmartRowV3:
                self.WRValues.update({'force': int((event[7:11]))})
            self.SmartRowHalt = event[11] == "!"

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
        sr.characteristic_write_value(struct.pack("<b", 36))
        sleep(1)


# Pulley rest, as in SmartRowBridge: after this long without rowing, let go of the SmartRow.
# Without the "$" every second it switches itself off about a minute later, which saves its
# batteries; before, it stayed on as long as PiRowFlo ran. It is not looked for again during
# REST_HOLD_S, while it switches off; after that a pull of the handle wakes it and PiRowFlo
# connects again, as at a start. 0 keeps it connected.
REST_S = float(os.environ.get("PIROWFLO_SMARTROW_REST_S", "600"))
REST_HOLD_S = 90


def main(in_q, ble_out_q,ant_out_q):
    # this starts discovery, calls manager.run() and returns manager.smartrowmac
    # 
    adapter_name = btadapters.smartrow_adapter()
    macaddresssmartrower = smartrowreader.connecttosmartrow(adapter_name)
    manager = gatt.DeviceManager(adapter_name=adapter_name)
    smartrow = smartrowreader.SmartRow(mac_address=macaddresssmartrower, manager=manager)
    SRtoBLEANT = DataLogger(smartrow)

    BC = threading.Thread(target=connectSR, args=(manager,smartrow))
    BC.daemon = True
    BC.start()

    logger.info("SmartRow Ready and sending data to BLE and ANT Thread")
    while not smartrow.ready() :
      sleep(0.2)

    print("starting heart beat")
    stop_heartbeat = threading.Event()
    HB = threading.Thread(target=heartbeat, args=(smartrow, stop_heartbeat))
    HB.daemon = True
    HB.start()
    sleep(3) # this sleep is needed in order give the user time to putt back the handle after pulling it to activate it.
    # The SmartRow device is very sensitive to touches which then triggers 1 m very easy after a reset which then already starts after a restart.
    reset(smartrow)
    sleep(1)

    ext_hr_time = None
    SRtoBLEANT.last_active = time.time()
    while True:
        if SRtoBLEANT.rest_due(REST_S):
            logger.info("No rowing for %d min: letting go of the SmartRow so it switches itself off. "
                        "PiRowFlo starts again in %d s and connects when the handle is pulled.",
                        REST_S // 60, REST_HOLD_S)
            stop_heartbeat.set()
            smartrow.disconnect()
            sleep(REST_HOLD_S)
            # Ending this thread stops the program with an error, so supervisord starts it again
            # and it waits for the SmartRow as at a normal start.
            return
        while not in_q.empty():  # drain: heart rate keeps coming in while we wait for the SmartRow
            # The queue carries reset requests from the BLE thread ("reset_ble") and heart
            # rate from an ANT+ strap ("hr <bpm>", from the ANT thread). Only the first is a
            # reset; treating every message as one reset the SmartRow with each heartbeat.
            message = in_q.get()
            parts = message.split()
            if parts and parts[0] == "hr":
                SRtoBLEANT.WRValues.update({'heart_rate': int(parts[1])})
                ext_hr_time = time.time()
            else:
                print(message)
                reset(smartrow)
        if ext_hr_time is not None and time.time() - ext_hr_time > 30:  # don't report stale values
            SRtoBLEANT.WRValues.update({'heart_rate': 0})
            ext_hr_time = None
        # Hand out copies: the BLE thread converts the values it gets in place (to int), which
        # changed this thread's own values while it was still updating them.
        ble_out_q.append(deepcopy(SRtoBLEANT.WRValues))
        ant_out_q.append(deepcopy(SRtoBLEANT.WRValues))
        sleep(0.1)

if __name__ == '__main__':
    main()
