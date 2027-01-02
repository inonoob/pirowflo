# ---------------------------------------------------------------------------
# Original code from the FortiusANT Repo
# https://github.com/WouterJD/FortiusANT
# ---------------------------------------------------------------------------
#

from adapters import connstatus, workout
from adapters.ftms import c3sensor, sportstech
from adapters.trainings import fitfile


def fe_state(state=None):
    """ANT+ FE state for the workout state (adapters/workout.py), as the FE profile (Rev 5.0,
    6.1 and 6.3) describes it: READY until the first stroke, IN_USE while rowing, FINISHED once
    the session was saved. A display "should" start its timer on IN_USE and stop it on FINISHED;
    it can only see those changes if the rower starts in READY (PiRowFlo used to send IN_USE
    from the start)."""
    state = workout.current.state if state is None else state
    return {workout.IDLE: 2, workout.ACTIVE: 3, workout.ENDED: 4}.get(state, 3)


def maker(name=None):
    """The maker to tell the watch (page 80), by the Bluetooth name of the rower. WaterRower, unless the
    rower is known to be another one."""
    name = connstatus.input_info().get("name") if name is None else name
    if sportstech.is_name(name) or c3sensor.is_name(name):
        return fitfile.MANUFACTURER_DEVELOPMENT
    if fitfile.manufacturer_for(None, None, name) == fitfile.MANUFACTURER_CONCEPT2:
        return fitfile.MANUFACTURER_CONCEPT2
    return fitfile.MANUFACTURER_WATERROWER


class FinishLast:
    """Sends the last distance before FINISHED: a Garmin watch stops counting metres once it hears
    FINISHED, so a distance that goes out together with it is lost. After the end of a session the
    state stays IN_USE until the stick has transmitted the last distance TIMES times."""

    TIMES = 3        # some messages don't reach the watch
    MAX_S = 2.0      # a stick that doesn't report its transmissions, or a distance that keeps growing

    def __init__(self, state=None):
        self.workout = workout.current if state is None else state
        self._clear()

    def _clear(self):
        self.since = self.metres = None
        self.count = 0
        self.holding = self.done = False

    def fe_state(self, metres, now):
        """The state for the next message, which has this distance."""
        state = self.workout.state
        if state != workout.ENDED:
            self._clear()
            return fe_state(state)
        if self.since is None:
            self.since = now
        if metres != self.metres:
            self.metres, self.count = metres, 0
        self.done = self.done or self.count >= self.TIMES or now - self.since >= self.MAX_S
        self.holding = not self.done
        return fe_state(workout.ACTIVE if self.holding else state)

    def transmitted(self):
        """The stick reported that it transmitted the distance."""
        if self.holding:
            self.count += 1


class RunningTotal:
    """A total that never steps back. The pages carry it as one rolling byte and a watch adds up the
    differences modulo 256, so a rower set back to 0 at 150 m during a session read as 106 m more
    (a Garmin Fenix counted 356 m for 250 m). After a reset the total goes on from where it was."""

    def __init__(self):
        self.before = 0     # rowed before the last reset
        self.last = 0

    def update(self, value):
        if value < self.last / 2:       # the rower was set back
            self.before += self.last
            self.last = value
        self.last = max(self.last, value)   # a small step back is no reset: hold the total
        return self.before + self.last


class antFE(object):
    def __init__(self, ant_dongle):
        self._ant_dongle = ant_dongle
        self.EventCounter = 0
        self.DistanceTravelled = 0
        self.info = []
        self.fedata = []
        self.WaterrowerValueRaw ={}
        self.InstPower = 0
        self.Cadence = 0
        self.AccumlatedStrokecount = 0
        self.Rollovercount = 0
        self.AccumlatedElapsedTime = 0
        self.AccumlatedDistanceTravelled = 0
        self.distance = RunningTotal()
        self.time = RunningTotal()
        self.strokes = RunningTotal()

    def BroadcastTrainerDataMessage(self,WaterrowerValuesRaw, state=None, distance_only=False):
        """state: the FE state, else that of the workout. distance_only: page 16 whatever its turn."""
        state = fe_state() if state is None else state
        self.WaterrowerValueRaw = WaterrowerValuesRaw
        self.ElapsedTime = WaterrowerValuesRaw['elapsedtime'] * 4 # the unit for ant+ is 1 equals to 0.25 sec therfore I need to multipli the elapsedtime by 4.
        self.DistanceTravelled = WaterrowerValuesRaw['total_distance_m']
        self.Speed = (WaterrowerValuesRaw['speed'] * 1000 / 100) #  cm/s to m/s (/100) and multiply by 1000 cause ant+ 0.001 m/s
        self.Heart = 0
        self.StrokeCount = WaterrowerValuesRaw['total_strokes']
        self.Cadence = WaterrowerValuesRaw['stroke_rate']/2
        self.Cadence = min(253, self.Cadence)  # Limit to 253
        self.InstPower = WaterrowerValuesRaw['watts']
        self.InstPower = max(0, self.InstPower)  # Not negative
        self.InstPower = min(65533, self.InstPower)  # Limit to 4093
        # every message, not only when its page is sent: a reset between two pages counts too
        distance = self.distance.update(self.DistanceTravelled)
        elapsed = self.time.update(self.ElapsedTime)
        strokes = self.strokes.update(self.StrokeCount)



        if not distance_only and self.EventCounter % 64 in (30, 31):  # After 10 blocks of three messages, then 2 = 32 messages
            self.info = self._ant_dongle.msgPage80_ManufacturerInfo(self._ant_dongle.channel_FE, 0xff, 0xff, self._ant_dongle.HWrevision_FE, maker(), self._ant_dongle.ModelNumber_FE)
            self.fedata = self._ant_dongle.ComposeMessage(self._ant_dongle.msgID_BroadcastData, self.info)

        elif not distance_only and self.EventCounter % 64 in (62, 63):  # After 10 blocks of three messages, then 2 = 32 messages
            self.info = self._ant_dongle.msgPage81_ProductInformation(self._ant_dongle.channel_FE, 0xff, self._ant_dongle.SWrevisionSupp_FE, self._ant_dongle.SWrevisionMain_FE, self._ant_dongle.SerialNumber_FE)
            self.fedata = self._ant_dongle.ComposeMessage(self._ant_dongle.msgID_BroadcastData, self.info)

        elif not distance_only and (self.EventCounter % 3 == 0 or self.EventCounter % 4 == 0):

            self.AccumlatedStrokecount = self.Rollovercalc(strokes,256)
            self.info = self._ant_dongle.msgPage22_RowingData(self._ant_dongle.channel_FE, self.AccumlatedStrokecount, self.Cadence, self.InstPower, state)
            self.fedata = self._ant_dongle.ComposeMessage(self._ant_dongle.msgID_BroadcastData, self.info)

        else:
            self.AccumlatedElapsedTime = self.Rollovercalc(elapsed,256)
            self.AccumlatedDistanceTravelled = self.Rollovercalc(distance,256)
            self.info = self._ant_dongle.msgPage16_GeneralFEdata(self._ant_dongle.channel_FE, self.AccumlatedElapsedTime, self.AccumlatedDistanceTravelled, self.Speed, self.Heart, state)
            self.fedata = self._ant_dongle.ComposeMessage(self._ant_dongle.msgID_BroadcastData, self.info)


    def Rollovercalc(self,rollovervar, limit):
        # ANT+ accumulated values are one byte and roll over at 256: the receiver adds up the
        # differences modulo 256. Rolling over at 254, or sending 256 itself (clamped to 255),
        # made a receiver count 2 strokes too many per 254 strokes.
        return int(rollovervar) % limit