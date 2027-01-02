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
from adapters import ready
from adapters import workout
from . import rhythm, smartrowreader

logger = logging.getLogger(__name__)


class Carry:
    """Keeps a training in one piece when the SmartRow was off for a moment: it then starts again at 0.
    During a session the totals from before are added to what it sends, for the trainings, the pages, the
    watch and the apps. Metres rowed without a connection are not known.

    Only looked at after a new connection, so a garbled message can't be taken for a new start."""

    FIELDS = {'d': ('total_strokes',), 'a': ('elapsedtime', 'total_kcal')}
    DISTANCE = "abcdef"            # the messages whose distance is read

    def __init__(self):
        self.clear()

    def clear(self):
        """The SmartRow was set back to 0 on purpose."""
        self.base = dict.fromkeys(('total_distance_m', 'total_strokes', 'elapsedtime', 'total_kcal'), 0)
        self.joules = 0            # of the parts before, for the average power
        self.before = None         # what it showed when the connection was lost
        self.to_come = set()       # messages whose totals still are the ones from before

    def connected(self, values):
        if self.to_come:           # lost again before all messages came
            return
        self.before = dict(values)

    def message(self, kind, values):
        """After every message. True when the SmartRow turns out to have started again."""
        started_again = False
        if self.before and not self.to_come and kind in self.DISTANCE:
            if values['total_distance_m'] >= self.before['total_distance_m']:
                self.before = None                       # it was on all the time
            elif workout.current.state != workout.ACTIVE or ready.current.holds():
                self.clear()
            else:
                logger.info("The SmartRow started again at 0: going on from %d m",
                            self.base['total_distance_m'] + self.before['total_distance_m'])
                self.base['total_distance_m'] += self.before['total_distance_m']
                self.joules += self.before['watts_avg'] * self.before['elapsedtime']
                self.to_come = set(self.FIELDS)
                started_again = True
        if kind in self.to_come:
            for field in self.FIELDS[kind]:
                self.base[field] += self.before[field]
            self.to_come.discard(kind)
            if not self.to_come:
                self.before = None
        return started_again

    def add(self, values):
        if not any(self.base.values()):
            return values
        own = values['elapsedtime']
        for field, before in self.base.items():
            values[field] += before
        strokes, metres = self.base['total_strokes'], self.base['total_distance_m']
        values['stroke_ends'] = tuple((e[0] + strokes, e[1], e[2] + metres) + tuple(e[3:]) for e in values['stroke_ends'])
        time_s, far = values['elapsedtime'], values['total_distance_m']
        if 'a' not in self.to_come and time_s and far:
            values['watts_avg'] = round((self.joules + values['watts_avg'] * own) / time_s, 1)
            values['pace_avg'] = round(time_s * 500 / far)
        return values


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

        self.clock = time.monotonic
        self.rhythm = rhythm.Rhythm()
        self._pull = None         # (moment, metres) of a pull that has no number yet
        self._forget_power()

        self.heard = set()        # which messages came since the last reset (see BackToZero)
        self.got_data = False     # a message with values came over this connection
        self.carry = Carry()
        self.lock = threading.Lock()     # a message and the totals from before it belong together

        self._reset_state()

    def _reset_state(self):
        self.WRValues_rst = {
            'stroke_rate': 0,
            'spm': 0.0,             # the same with one decimal, for the trainings and the pages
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
            # the average of the last strokes, see rhythm.py; 0 = not known
            'drive_time': 0.0,
            'recovery_time': 0.0,
            'stroke_ratio': 0.0,
            'stroke_ends': (),      # the last strokes: (stroke, time.monotonic() at the end of the pull, metres, None, None)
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
        self.got_data = False
        self.carry.connected(self.WRValues)
        rower_interface.register_callback(self.on_row_event)

    def rest_due(self, rest_s):
        """True after rest_s seconds without rowing (0: never)."""
        return rest_s > 0 and time.time() - self.last_active >= rest_s

    def values(self):
        """A copy of the values to hand out. After STANDSTILL_S without a new stroke the rowing
        values are 0, as for the S4 and FTMS inputs. The SmartRow sets them to 0 itself at a
        halt, but not when the connection is lost: then no message comes at all."""
        with self.lock:
            values = self.carry.add(deepcopy(self.WRValues))
        if time.time() - self.last_stroke_time >= STANDSTILL_S:
            values.update({'stroke_rate': 0, 'spm': 0.0, 'instantaneous pace': 0, 'speed': 0, 'watts': 0,
                           'drive_time': 0.0, 'recovery_time': 0.0, 'stroke_ratio': 0.0})
        return values

    def forget_strokes(self):
        """Clear what the pull that woke the SmartRow left behind; a reset doesn't send it again."""
        self._curve = self._pull = None
        self._forget_power()
        self.rhythm.forget()
        self.carry.clear()
        self.kcal = 0.0
        self.WRValues.update({k: self.WRValues_rst[k] for k in (
            'stroke_rate', 'spm', 'instantaneous pace', 'speed', 'watts', 'watts_avg', 'pace_avg', 'work',
            'stroke_length', 'force', 'force_curve', 'total_kcal', 'stroke_ends',
            'drive_time', 'recovery_time', 'stroke_ratio')})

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

    # A V3 is one stroke late with power and pace, so both are worked out here for it. A V2 is used as it is.
    # Found by madooroy (SmartRowBridge) and Davidver1 (Oarlink).

    def _forget_power(self):
        self._joules = None       # work of the last stroke
        self._own_watts = None    # its power; None: not known (yet), so the SmartRow's own is shown
        self._stroke_over = False # a force curve came: the next work is that of a new stroke

    def _work_out_power(self, tenths=None):
        """At the end of a stroke, or when its rate comes (tenths of a stroke per minute)."""
        rate = self.WRValues['spm'] if tenths is None else tenths / 10
        if not self.SmartRowV3 or not self._joules or not rate:
            self._own_watts = None
            return
        self._own_watts = self._joules * rate / 60
        self._show_power()
        self._show_pace()

    def _show_power(self):
        if self._own_watts and not self.SmartRowHalt:
            self.WRValues.update({'watts': int(round(self._own_watts))})

    def _show_pace(self):
        if self._own_watts and not self.SmartRowHalt:
            pace = int(500 * (2.8 / self._own_watts) ** (1 / 3))
            self.WRValues.update({'instantaneous pace': pace, 'speed': int(500 * 100 / pace)})

    # Force curve of the last stroke, in N.
    FORCE_CURVE_STEP_N = 16

    def parse_force_curve(self, event):
        part = "xyz".index(event[0])
        points = [max(0, ord(c) - 33) * self.FORCE_CURVE_STEP_N for c in event[6:14]]
        if len(points) != 8:
            return
        if part == 0:
            self._curve = [points]
            self._pull_end = self.clock(), int(event[1:6].replace(" ", "0"))
        elif getattr(self, "_curve", None) is not None and len(self._curve) == part:
            self._curve.append(points)
        else:
            self._curve = None
            return
        if part == 2:
            curve = self._curve[0] + self._curve[1] + self._curve[2]
            self._curve = None
            self.WRValues.update({'force_curve': curve, 'force': max(curve)})
            self._pull = self._pull_end
            self._stroke_over = True

    # A pull gets its number from the next stroke count; without one within COUNT_S the moment is not known.
    COUNT_S = 1.2
    KEEP_ENDS = 8

    def count_pull(self):
        (at, metres), self._pull = self._pull, None
        ends, stroke = self.WRValues['stroke_ends'], self.WRValues['total_strokes']
        if self.clock() - at > self.COUNT_S:
            return
        if stroke > (ends[-1][0] if ends else 0):          # else the same curve once more
            self.WRValues.update({'stroke_ends': (ends + ((stroke, at, metres, None, None),))[-self.KEEP_ENDS:]})
            drive, recovery = self.rhythm.pull(at) or (0.0, 0.0)
            self.WRValues.update({'drive_time': round(drive, 2), 'recovery_time': round(recovery, 2),
                                  'stroke_ratio': round(recovery / drive, 1) if drive else 0.0})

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
            if event[0] in "abcdefxyz":
                self.rhythm.note(self.clock(), int(event[1:6].replace(" ", "0")))
            with self.lock:
                self.parse_event(event)
                if self.carry.message(event[0], self.WRValues):
                    self._pull = None              # its number is one from before
                    self.WRValues.update({'stroke_ends': ()})
            self.heard.add(event[0])
            if event[0] in "abcdefxyz":
                self.got_data = True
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
            # "a0010000200": 100 m, 2:00 (minutes [6:9], seconds [9:11])
            event = event.replace(" ", "0")
            self.WRValues.update({'total_distance_m': int((event[1:6]))})
            self.update_time_and_kcal(int(event[6:9]) * 60 + int(event[9:11]))

        if event[0] == self.WORK_STROKE_LENGTH_MESSAGE:
            event = event.replace(" ", "0")
            #print(event)
            self.WRValues.update({'total_distance_m': int((event[1:6]))})
            self.WRValues.update({'work': float(event[7:11])/10})
            self.WRValues.update({'stroke_length': int((event[11:14]))})
            joules = int(event[6:11]) / 10
            if self._stroke_over or joules != self._joules:
                self._stroke_over, self._joules = False, joules
                self._work_out_power()

        if event[0] == self.POWER_MESSAGE:
            event = event.replace(" ", "0")
            self.WRValues.update({'total_distance_m': int((event[1:6]))})
            if self.SmartRowHalt == True:
                self.WRValues.update({'watts': 0})
            else:
                self.WRValues.update({'watts': int((event[6:9]))})
                self._show_power()
            self.WRValues.update({'watts_avg': float((event[9:14]))/10})

        if event[0] == self.STROKE_RATE_STROKE_COUNT_MESSAGE:
            event = event.replace(" ", "0")
            self.WRValues.update({'total_distance_m': int((event[1:6]))})
            if self.SmartRowHalt == True:
                self.WRValues.update({'stroke_rate': 0, 'spm': 0.0})
            else:
                tenths = int(event[6:9])
                self.WRValues.update({'stroke_rate': int(round(tenths / 5)), 'spm': tenths / 10})
            strokes = int(event[9:13])
            if strokes < self.WRValues['total_strokes']:                   # the SmartRow was reset
                self._forget_power()
            elif self.SmartRowV3 and self._own_watts is None:
                self._work_out_power(int(event[6:9]))
            self.WRValues.update({'total_strokes': strokes})
            ends = self.WRValues['stroke_ends']
            if ends and self.WRValues['total_strokes'] < ends[-1][0]:      # the SmartRow was reset
                self.WRValues.update({'stroke_ends': ()})
            if self._pull:
                self.count_pull()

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
            self._show_pace()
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

class BackToZero:
    """Resets the SmartRow and waits until it shows that itself: 0 metres and 0 strokes. The reset
    is sent again every AGAIN_S until it does, as one can get lost."""

    AGAIN_S = 3
    DROP_S = 2

    def __init__(self, data, send, clock=time.monotonic):
        self.data = data
        self.send = send
        self.clock = clock
        self.tries = 0
        self.reset()

    def totals(self):
        return self.data.WRValues['total_distance_m'], self.data.WRValues['total_strokes']

    def reset(self):
        self.before = self.totals()
        self.data.heard.clear()
        self.send()
        self.sent = self.clock()
        self.tries += 1
        if self.tries > 1:
            logger.info("The SmartRow doesn't show 0 yet (%d m, %d strokes): reset sent again", *self.before)

    def done(self):
        heard, now, waited = self.data.heard, self.totals(), self.clock() - self.sent
        # the distance is in every message, the strokes only in "d"
        if heard and now[0] == 0 and (now[1] == 0 and "d" in heard or self.tries > 2):
            self.data.WRValues['total_strokes'] = 0
            return True
        # rowed during the reset: it never shows 0, but the numbers went down
        if "d" in heard and waited >= self.DROP_S and now != self.before \
                and now[0] <= self.before[0] and now[1] <= self.before[1]:
            return True
        if waited >= self.AGAIN_S:
            self.reset()
        return False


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
NO_DATA_ASK_S = 5       # connected but no message: ask again ...
NO_DATA_S = 15          # ... and connect again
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
        self.ble_out_q.append(ready.hide(self.data.values(), deepcopy(self.data.WRValues_rst)))
        self.ant_out_q.append(ready.hide(self.data.values(), deepcopy(self.data.WRValues_rst)))

    def wait(self, condition=lambda: False, timeout=None):
        """Keep publishing until condition() is true (True) or timeout seconds have passed (False)."""
        start = time.time()
        while not condition():
            if timeout is not None and time.time() - start >= timeout:
                return False
            self.step()
            sleep(0.1)
        return True


class Silence:
    """A SmartRow that is connected but sends nothing. It normally sends all the time, also at a standstill."""

    def __init__(self, data, smartrow, ask, clock=time.monotonic):
        self.data = data
        self.smartrow = smartrow
        self.ask = ask
        self.clock = clock
        self.since = clock()
        self.asked = False

    def give_up(self):
        """Called again and again while connected. True: connect again."""
        if self.data.got_data:
            return False
        waited = self.clock() - self.since
        if self.smartrow.no_data or waited >= NO_DATA_S:
            logger.warning("The SmartRow is connected but sends no data: connecting again")
            return True
        if waited >= NO_DATA_ASK_S and not self.asked:
            self.asked = True
            logger.info("No data from the SmartRow yet: asking again")
            self.ask()
        return False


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
    # The pull that wakes the SmartRow must not count: it is reset when the user taps Ready, and
    # nothing counts before it shows 0. After a rest the user taps again. After a lost connection
    # in the middle of a session there is no reset, that would wipe the session. An app can still
    # ask for a reset.
    rower = ready.current
    rower.arm()
    to_zero = None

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
        SRtoBLEANT.last_active = time.time()
        rest = False
        silence = Silence(SRtoBLEANT, smartrow, lambda: reset(smartrow))
        while True:
            if silence.give_up():
                break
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
            if rower.take_request():
                rower.resetting()
                to_zero = BackToZero(SRtoBLEANT, lambda: reset(smartrow))
            if to_zero and to_zero.done():
                to_zero = None
                SRtoBLEANT.forget_strokes()
                SRtoBLEANT.last_active = time.time()
                rower.open()
            if publisher.reset_requested:
                publisher.reset_requested = False
                if not rower.holds():      # it goes back to 0 at Ready anyway
                    SRtoBLEANT.carry.clear()
                    reset(smartrow)
            publisher.step()
            sleep(0.1)

        stop_heartbeat.set()
        close(manager, smartrow)
        to_zero = None
        if workout.current.state != workout.ACTIVE:
            if rest:
                rower.arm()
            elif rower.state != ready.TAP:
                # it may have to be pulled to wake up again: that pull doesn't count either
                rower.resetting()
                rower.request()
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
