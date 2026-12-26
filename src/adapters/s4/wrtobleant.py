# ---------------------------------------------------------------------------
# Original code from the bfritscher Repo waterrower
# https://github.com/bfritscher/waterrower
# ---------------------------------------------------------------------------

import threading
import time
import datetime
import logging
from copy import deepcopy

from adapters import connstatus, devices, ready
from . import waterrowerinterface

logger = logging.getLogger(__name__)
'''
We register 3 callback function to the WaterrowerInterface with the event as input. Those function get exectuted 
as soon as an event is register from "capturing". 
We create 3 differnt dict with 3 different value sets. 
- first case: rowing has been reseted so only 0 value should be send even if in the WR memory old values persists 
- second case: we do HIIT training and the rower is at standstill. The value are not set to 0 in the WR memory. therfore set all instantaneous value to 0 e.g power, pace, stroke rate 
- last case: Normal rowing get data from WR memory without touching it 

Depeding on thoses cases send to the bluetooth module only the value dict with the correct numbers. 
'''

IGNORE_LIST = ['graph', 'tank_volume', 'display_sec_dec', 'workout_flags']
POWER_AVG_STROKES = 4
# The S4 stroke timers (avg_time_stroke_whole / _pull) count in 25 ms steps.
S4_TIMER_S = 0.025
# No paddle pulse for this long means the rower stands still. It was 300 ms, which a slow
# recovery already exceeds: the power average was cleared every stroke and stayed 0.
STANDSTILL_MS = 2000
# No new stroke for this long is a standstill too, also while the paddle wheel still coasts
# (10 s is 6 strokes per minute). The same for all three inputs (S4, SmartRow, FTMS).
NO_STROKE_MS = 10000
ext_hr = 0
ext_hr_time = -1

class DataLogger(object):
    def __init__(self, rower_interface):
        self._rower_interface = rower_interface
        self._rower_interface.register_callback(self.reset_requested)
        self._rower_interface.register_callback(self.pulse)
        self._rower_interface.register_callback(self.on_rower_event)
        self._stop_event = threading.Event()
        self.hr_choice = devices.hr_source()   # Devices tab: auto, rower (the S4's) or ant

        self._InstaPowerStroke = None
        self.maxpowerStroke = None
        self._StrokeStart = None
        self._StrokeTotal = None
        self.Watts = None
        self.AvgInstaPower = None
        self.Lastcheckforpulse = None
        self.PulseEventTime = None
        self.InstantaneousPace = None
        self.DeltaPulse = None
        self.PaddleTurning = None
        self.Standstill = None
        self.StrokeStartTime = None
        self.rowerreset = None
        self.WRValues_rst = None
        self.WRValues = None
        self.WRValues_standstill = None
        self.BLEvalues = None
        self.ANTvalues = None
        self.secondsWR = None
        self.minutesWR = None
        self.hoursWR = None
        self.elapsetime = None
        self.elapsetimeprevious = None

        self.clock = time.monotonic
        self.heard = {}           # the last value of each kind since the last heard.clear()
        self._reset_state()

    def _reset_state(self):
        self._InstaPowerStroke = []
        self.maxpowerStroke = 0
        self._StrokeStart = False
        self._StrokeTotal = 0
        self.Watts = 0
        self.AvgInstaPower = 0
        self.Lastcheckforpulse = 0
        self.PulseEventTime = 0
        self.InstantaneousPace = 0
        self.DeltaPulse = 0
        self.PaddleTurning = False
        self.Standstill = True
        self.StrokeStartTime = 0
        self.rowerreset = True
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
                'drive_time': 0.0,      # s, average drive (pull) of the last strokes
                'recovery_time': 0.0,   # s, average recovery
                'stroke_ratio': 0.0,    # recovery / drive, e.g. 2.0 for 1 : 2
                # the last strokes: (stroke, time.monotonic() at the end of the pull, metres, drive s, recovery s)
                'stroke_ends': (),
            }
        self._stroke_whole = 0
        self._stroke_pull = 0
        self._pull_start = self._pull_end = self._pull = None      # see stroke_moment()
        self.WRValues = deepcopy(self.WRValues_rst)
        self.WRValues_standstill = deepcopy(self.WRValues_rst)
        self.BLEvalues = deepcopy(self.WRValues_rst)
        self.ANTvalues = deepcopy(self.WRValues_rst)
        self.secondsWR = 0
        self.minutesWR = 0
        self.hoursWR = 0
        self.elapsetime = 0
        self.elapsetimeprevious = 0

    def on_rower_event(self, event):
        connstatus.input_data()
        self.heard[event['type']] = event['value']
        self.stroke_moment(event['type'])
        if event['type'] in IGNORE_LIST:
            return
        if event['type'] == 'stroke_start':
            self._StrokeStart = True
        if event['type'] == 'stroke_end':
            self._StrokeStart = False
        if event['type'] == 'stroke_rate':
            self.WRValues.update({'stroke_rate': (event['value']*2)})
        if event['type'] == 'total_strokes':
            self._StrokeTotal = event['value']
            self.WRValues.update({'total_strokes': event['value']})
        if event['type'] == 'total_distance_m':
            self.WRValues.update({'total_distance_m': (event['value'])})
        if event['type'] == 'avg_distance_cmps':
            if event['value'] == 0:
                self.WRValues.update({'instantaneous pace': 0})
                self.WRValues.update({'speed':0})
            else:
                self.InstantaneousPace = (500 * 100) / event['value']
                #print(self.InstantaneousPace)
                self.WRValues.update({'instantaneous pace': self.InstantaneousPace})
                self.WRValues.update({'speed':event['value']})
        if event['type'] == 'watts':
            self.Watts = event['value']
            self.avgInstaPowercalc(self.Watts)
        if event['type'] == 'total_kcal':
            self.WRValues.update({'total_kcal': (event['value']/1000)})  # in cal now in kcal
        if event['type'] == 'heart_rate':
            # The S4 heart rate register has bit 8 set (seen: 256 without a heart rate,
            # 387/388 with a strap at 131/132 bpm); the heart rate is the low byte.
            # Without masking, 256 also blocked the ANT+ strap heart rate (only used at 0).
            self.WRValues.update({'heart_rate': event['value'] & 0xff})
        if event['type'] == 'avg_time_stroke_whole':
            self._stroke_whole = event['value']
            self.StrokeTimes()
        if event['type'] == 'avg_time_stroke_pull':
            self._stroke_pull = event['value']
            self.StrokeTimes()
        if event['type'] == 'display_sec':
            self.secondsWR = event['value']
        if event['type'] == 'display_min':
            self.minutesWR = event['value']
        if event['type'] == 'display_hr':
            self.hoursWR = event['value']
        self.TimeElapsedcreator()


    # The S4 says when the paddle starts to speed up (pull) and to slow down (recovery), also for small
    # movements that it doesn't count as strokes. Its stroke count is read separately and can come a bit
    # later, so a pull gets its number when the next one starts, or after COUNT_S.
    COUNT_S = 1.0
    MAX_RECOVERY_S = 10
    KEEP_ENDS = 8

    def stroke_moment(self, kind):
        now = self.clock()
        ends, stroke = self.WRValues['stroke_ends'], self.WRValues['total_strokes']
        if ends and stroke < ends[-1][0]:                # the S4 was reset
            ends = ()
            self.WRValues.update({'stroke_ends': ends})
        if self._pull and (kind == 'stroke_start' or now - self._pull[0] >= self.COUNT_S):
            if stroke > (ends[-1][0] if ends else 0):
                self.WRValues.update({'stroke_ends': (ends + ((stroke,) + self._pull,))[-self.KEEP_ENDS:]})
            self._pull = None
        if kind == 'stroke_start':
            self._pull_start = now
        elif kind == 'stroke_end' and self._pull_start is not None:
            recovery = None if self._pull_end is None else self._pull_start - self._pull_end
            if recovery is not None and recovery > self.MAX_RECOVERY_S:        # that was a rest
                recovery = None
            self._pull = (now, self.WRValues['total_distance_m'], now - self._pull_start, recovery)
            self._pull_start, self._pull_end = None, now

    def pulse(self,event):
        # Called for every S4 event, so it also notices when the pulses stop.
        self.Lastcheckforpulse = int(round(time.time() * 1000))
        if event['type'] == 'pulse':
            self.PulseEventTime = event['at']
        elif event['type'] == 'stroke_start':
            # Only a new stroke ends a standstill. The paddle wheel keeps turning for a while
            # after the last stroke; its pulses alone used to switch back to the S4 values,
            # which still hold the stroke rate and pace from before the stop, so apps kept
            # showing those.
            # The same after a reset: the water still turns from before it, only a pull counts.
            self.rowerreset = False
            self.PulseEventTime = event['at']
            self.StrokeStartTime = event['at']
            if self.Standstill:
                self.Standstill = False
                logger.info("rowing")
        self.DeltaPulse = self.Lastcheckforpulse - self.PulseEventTime
        no_stroke = self.Lastcheckforpulse - self.StrokeStartTime > NO_STROKE_MS
        if (self.DeltaPulse > STANDSTILL_MS or no_stroke) and not self.Standstill:
            self.Standstill = True
            logger.info("standstill")
            self._StrokeStart = False
            self._InstaPowerStroke = []
            self.maxpowerStroke = 0
            self.AvgInstaPower = 0
            # The power average restarts after a pause; don't show the power from before
            # the pause during the first strokes after it.
            self.WRValues.update({'watts': 0})
        self.PaddleTurning = not self.Standstill
        if self.Standstill:
            self.WRValuesStandstill()

    def reset_requested(self,event):
        if event['type'] == 'reset':
            self._reset_state()
            logger.info("value reseted")

    def keep_totals(self):
        """Show what is on the S4 without a reset (it has a workout of its own)."""
        self.rowerreset = False

    def TimeElapsedcreator(self):
        self.elapsetime = datetime.timedelta(seconds=self.secondsWR, minutes=self.minutesWR, hours=self.hoursWR)
        self.elapsetime = int(self.elapsetime.total_seconds())
        # print('sec:{0};min:{1};hr:{2}'.format(self.secondsWR,self.minutesWR,self.hoursWR))
        # The S4 seconds, minutes and hours are separate registers, read one after the other.
        # Around a rollover one of them can already be updated while another is not, which gave
        # e.g. 59 -> 0 -> 60 or 119 -> 179 -> 120. Near a rollover, correct such a half-updated
        # reading by the minute or hour that makes it follow on from the previous time again.
        previous = self.elapsetimeprevious
        if (previous and not 0 <= self.elapsetime - previous <= 2
                and (self.secondsWR >= 58 or self.secondsWR <= 1)):
            for correction in (60, -60, 3600, -3600):
                if 0 <= self.elapsetime + correction - previous <= 2:
                    self.elapsetime += correction
                    break
        self.WRValues.update({'elapsedtime': self.elapsetime})
        self.elapsetimeprevious = self.elapsetime

    def StrokeTimes(self):
        # Drive time, recovery time and their ratio from the S4's average stroke and drive
        # times. Before the first stroke both are 0; a drive as long as the whole stroke
        # would give no recovery, so only use pairs that make sense.
        whole, pull = self._stroke_whole, self._stroke_pull
        if pull > 0 and whole > pull:
            drive = pull * S4_TIMER_S
            recovery = (whole - pull) * S4_TIMER_S
            self.WRValues.update({'drive_time': round(drive, 2),
                                  'recovery_time': round(recovery, 2),
                                  'stroke_ratio': round(recovery / drive, 1)})
        else:
            self.WRValues.update({'drive_time': 0.0, 'recovery_time': 0.0, 'stroke_ratio': 0.0})

    def WRValuesStandstill(self):
        self.WRValues_standstill = deepcopy(self.WRValues)
        self.WRValues_standstill.update({'stroke_rate': 0})
        self.WRValues_standstill.update({'instantaneous pace': 0})
        # The heart rate is not a rowing value: the S4 keeps measuring it at a standstill, so
        # keep sending it. Setting it to 0 here switched to the ANT+ heart rate at every
        # standstill (a jump, as the S4 lags behind the strap) and lost the heart rate without
        # an ANT+ dongle. The ANT+ heart rate is still used when the S4 has none (0).
        self.WRValues_standstill.update({'speed': 0})
        self.WRValues_standstill.update({'watts': 0})
        self.WRValues_standstill.update({'drive_time': 0.0, 'recovery_time': 0.0,
                                         'stroke_ratio': 0.0})

    def avgInstaPowercalc(self,watts):
        if self._StrokeStart:
            self.maxpowerStroke = max(self.maxpowerStroke, watts)
        else:
            if self.maxpowerStroke:
                self._InstaPowerStroke.append(self.maxpowerStroke)
                self.maxpowerStroke = 0
            while len(self._InstaPowerStroke) > POWER_AVG_STROKES:
                self._InstaPowerStroke.pop(0)
            # Average over the strokes so far (up to POWER_AVG_STROKES), so the power shows
            # from the first stroke on instead of after the fourth.
            if self._InstaPowerStroke:
                self.AvgInstaPower = int(sum(self._InstaPowerStroke) / len(self._InstaPowerStroke))
                self.WRValues.update({'watts': self.AvgInstaPower})


    def get_WRValues(self):                
        if self.rowerreset:
            values = deepcopy(self.WRValues_rst)
            # The S4 measures the heart rate before the first stroke too.
            values['heart_rate'] = self.WRValues['heart_rate']
        elif self.PaddleTurning:
            values = deepcopy(self.WRValues)
        else:
            values = deepcopy(self.WRValues_standstill)
        strap = ext_hr if ext_hr != 0 and time.time() - ext_hr_time < 30 else 0  # don't report stale values
        source = "rower" if values['heart_rate'] else None
        if self.hr_choice == "ant":
            values['heart_rate'], source = strap, "ant" if strap else None
        elif values['heart_rate'] == 0 and self.hr_choice != "rower" and strap:
            values['heart_rate'], source = strap, "ant"
        connstatus.hr_source(source, self.hr_choice)
        return values

    def SendToBLE(self):
        self.BLEvalues = ready.hide(self.get_WRValues(), deepcopy(self.WRValues_rst))
        #logger.debug("Watts: %4.1f Strokes: %5d Strokes/s: %5f Dist: %5g", self.BLEvalues['watts'], self.BLEvalues['total_strokes'], self.BLEvalues['stroke_rate'], self.BLEvalues['total_distance_m'])

    def SendToANT(self):
        self.ANTvalues = ready.hide(self.get_WRValues(), deepcopy(self.WRValues_rst))

class Reset:
    """Resets the S4, unless a workout is programmed on it: a reset does the same as its power
    button and would wipe the workout. start_ready() is the user's tap on Ready, start() an app
    that asks for a reset. step() is called all the time and never waits."""

    ASK_S = 1.0        # for the answer whether a workout is programmed; asked twice
    ZERO_S = 3.0       # for the 0 after the reset: some keep the old numbers until the first stroke

    def __init__(self, s4, data, rower, clock=time.monotonic):
        self.s4, self.data, self.rower, self.clock = s4, data, rower, clock
        self.phase = None      # None, "ask" or "zero"
        self.tap = False
        self.tries = 0

    def start_ready(self):
        self.rower.resetting()
        self._ask(True)

    def start(self):
        if not self.rower.holds() and self.phase is None:     # it goes back to 0 at Ready anyway
            self._ask(False)

    def _ask(self, tap):
        self.tap, self.phase, self.tries, self.since = tap, "ask", 1, self.clock()
        self.data.heard.clear()
        self.s4.request_address('03E')

    def _heard(self):
        return self.data.heard.get('total_distance_m'), self.data.heard.get('total_strokes')

    def step(self):
        waited = self.clock() - self.since if self.phase else 0
        if self.phase == "ask":
            flags = self.data.heard.get('workout_flags')
            workout = waterrowerinterface.programmed_workout(flags) if flags is not None else None
            if workout:
                if not self.tap:
                    logger.info("No reset: a workout is programmed on the S4 (%s)", workout)
                    self.phase = None
                elif None not in self._heard():
                    logger.info("No reset: a workout is programmed on the S4 (%s)", workout)
                    self.data.keep_totals()
                    self._open(workout)
            elif flags is not None or waited >= self.ASK_S and self.tries > 1:
                if flags is None:
                    logger.warning("The S4 doesn't say whether a workout is programmed: resetting it")
                self._reset()
            elif waited >= self.ASK_S:
                self.tries, self.since = 2, self.clock()
                self.s4.request_address('03E')
        elif self.phase == "zero":
            if self._heard() == (0, 0):
                self._open()
            elif waited >= self.ZERO_S:
                logger.info("The S4 still sends its old numbers after the reset (%s m, %s strokes)", *self._heard())
                self._open()

    def _reset(self):
        self.s4.reset_request()
        self.data.heard.clear()
        self.phase, self.since = "zero" if self.tap else None, self.clock()

    def _open(self, workout=None):
        self.phase = None
        self.rower.open(workout)


def main(in_q, ble_out_q,ant_out_q):
    global ext_hr
    global ext_hr_time
    S4 = waterrowerinterface.Rower()
    rower = ready.current
    rower.arm()
    S4.open()
    WRtoBLEANT = DataLogger(S4)
    s4_reset = Reset(S4, WRtoBLEANT, rower)
    logger.info("Waterrower Ready and sending data to BLE and ANT Thread")
    while True:
        if not in_q.empty():
            ResetRequest_ble = in_q.get()
            #print(ResetRequest_ble)
            parts = ResetRequest_ble.split()
            cmd = parts[0]
            if cmd == "reset_ble":
                s4_reset.start()
            elif cmd == "hr":
                new_hr = int(parts[1])
                # Refresh the time on every message, not only on a change: a steady
                # heart rate otherwise counted as stale after 30 s and was sent as 0.
                ext_hr_time = time.time()
                if new_hr != ext_hr:
                    ext_hr = new_hr
                    print("ext_hr", ext_hr)
        else:
            pass
        if rower.take_request():
            s4_reset.start_ready()
        s4_reset.step()
        WRtoBLEANT.SendToBLE()
        WRtoBLEANT.SendToANT()
        ble_out_q.append(WRtoBLEANT.BLEvalues)
        ant_out_q.append(WRtoBLEANT.ANTvalues) # here it is a class deque
        #print(type(ant_out_q))
        #print(ant_out_q)
        #logger.info(WRtoBLEANT.BLEvalues)
        #ant_out_q.append(WRtoBLEANT.ANTvalues)
        time.sleep(0.1)


# def maintest():
#     S4 = WaterrowerInterface.Rower()
#     S4.open()
#     S4.reset_request()
#     WRtoBLEANT = DataLogger(S4)
#
#     def MainthreadWaterrower():
#         while True:
#         #print(WRtoBLEANT.BLEvalues)
#             #ant_out_q.append(WRtoBLEANT.ANTvalues)
#             #print("Rowering_value  {0}".format(WRtoBLEANT.WRValues))
#             #print("Rowering_value_rst  {0}".format(WRtoBLEANT.WRValues_rst))
#             #print("Rowering_value_standstill  {0}".format(WRtoBLEANT.WRValues_standstill))
#             print("Reset  {0}".format(WRtoBLEANT.rowerreset))
#             #print("Paddleturning  {0}".format(WRtoBLEANT.PaddleTurning))
#             #print("Lastcheck {0}".format(WRtoBLEANT.Lastcheckforpulse))
#             #print("last pulse {0}".format(WRtoBLEANT.PulseEventTime))
#             #print("is connected {}".format(S4.is_connected()))
#             time.sleep(0.1)
#
#
#     t1 = threading.Thread(target=MainthreadWaterrower)
#     t1.start()
#
#
# if __name__ == '__main__':
#     maintest()
