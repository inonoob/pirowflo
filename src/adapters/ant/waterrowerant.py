import hashlib
import logging
import os
import struct
import time
from os import _exit
from time import sleep

from . import antdongle as ant
from . import antfe as fe
from . import distancelog
from adapters import connstatus, devices

from collections import deque

logger = logging.getLogger(__name__)


def fe_device_number():
    """ANT+ device number of the rower (1-65535).

    It used to be fixed (57591, the number FortiusANT uses), so two PiRowFlos, or a PiRowFlo
    and a FortiusANT, could not be told apart by a watch. Derive it from this Pi's machine id
    instead: stable across restarts, different per Pi. PIROWFLO_ANT_DEVICE_NUMBER overrides it.
    """
    number = os.environ.get("PIROWFLO_ANT_DEVICE_NUMBER")
    if number:
        return int(number)
    try:
        with open("/etc/machine-id") as f:
            machine_id = f.read().strip()
    except OSError:
        return 57591
    return int(hashlib.sha256(machine_id.encode()).hexdigest(), 16) % 65535 + 1


# ANT+ manufacturer ids seen on heart rate straps (from the strap's manufacturer page 2)
HR_MAKERS = {1: "Garmin", 15: "Garmin", 23: "Suunto", 32: "Wahoo", 123: "Polar"}
ROUND_S = 0.27       # one message per round. The stick transmits every 0.25 s, so each one goes out
ID_REQUEST_S = 5     # ask the stick for the paired strap's number this often until known
MSG_CLOSE_CHANNEL = 0x4C


class HrChannel:
    """The ANT+ heart rate channel: which strap to pair with, and which one it paired with.

    The strap comes from the saved devices and the heart rate mode on the web page (see
    adapters/devices.py); PIROWFLO_ANT_HRM_DEVICE still wins. Device number 0 pairs with the
    first strap the stick hears. In Favourites the saved strap is tried first, and the channel
    is reopened for any strap when no beat came in HR_FALLBACK_S.
    """

    def __init__(self, dongle, clock=time.monotonic, data=None):
        self.dongle = dongle
        self.clock = clock
        pin = os.environ.get("PIROWFLO_ANT_HRM_DEVICE", "").strip()
        if pin:
            self.mode, self.number = "pinned", int(pin)
        else:
            self.mode, self.number = devices.hr_plan(data)
        self.listening = None
        self.last_beat = None
        self.last_request = None
        self.paired = None
        self.maker = None
        wanted = None
        if self.number:
            wanted = devices.nick_for("hr", ant_number=self.number, data=data) or "#%d" % self.number
        connstatus.ant_hr(hr_mode=self.mode, hr_wanted=wanted, hr_number=None, hr_maker=None)

    def open(self):
        self.dongle.SlaveHRM_ChannelConfig(self.number)
        self.listening = None   # set by the first tick()
        self.last_beat = None

    def reopen_any(self):
        logger.info("ANT+: no beat from heart rate strap #%d in %d s, pairing with any strap",
                    self.number, devices.HR_FALLBACK_S)
        ch = self.dongle.channel_HRM_s
        self.dongle.Write([self.dongle.ComposeMessage(MSG_CLOSE_CHANNEL, struct.pack("<B", ch))], False, False)
        sleep(0.5)
        self.dongle.Write([self.dongle.msg41_UnassignChannel(ch)], False, False)
        sleep(0.2)
        self.number = 0
        connstatus.ant_hr(hr_wanted=None)
        self.open()

    def message(self, msg_id, channel, page, info):
        """Handle a message from the stick; True if it was a heart beat page."""
        if channel != self.dongle.channel_HRM_s:
            return False
        if msg_id == self.dongle.msgID_ChannelID and len(info) >= 5:
            _ch, number, _type, _trans = self.dongle.unmsg51_ChannelID(bytes(info[:5]))
            if number and number != self.paired:
                self.paired = number
                connstatus.ant_hr(hr_number=number)
            return False
        if msg_id != self.dongle.msgID_BroadcastData:
            return False
        self.last_beat = self.clock()
        if self.number and self.paired is None:
            self.paired = self.number
            connstatus.ant_hr(hr_number=self.number)
        if page & 0x7f == 2 and len(info) >= 3 and self.maker is None:
            self.maker = HR_MAKERS.get(info[2], "maker %d" % info[2])
            connstatus.ant_hr(hr_maker=self.maker)
        return True

    def tick(self):
        """Call regularly from the ANT loop."""
        now = self.clock()
        if self.listening is None:
            self.listening = now
        if (self.last_beat is not None and self.paired is None
                and (self.last_request is None or now - self.last_request > ID_REQUEST_S)):
            self.last_request = now
            self.dongle.Write([self.dongle.msg4D_RequestMessage(self.dongle.channel_HRM_s,
                                                                self.dongle.msgID_ChannelID)], False, False)
        if (self.mode == "fav" and self.number and self.last_beat is None
                and now - self.listening > devices.HR_FALLBACK_S):
            self.reopen_any()


def main(out_q, ant_in_q):
    global out_q_hr
    out_q_hr = out_q
    EventCounter = 0
    messages = []       # messages to be sent to
    Antdongle = ant.clsAntDongle() # define the ANt+ dongle
    if not Antdongle.OK:
        # Log, not print: _exit() skips flushing stdout, so a printed reason never reached
        # the supervisord log and the program just showed FATAL without one.
        logger.error("ANT+ dongle not ready, exiting: %s", Antdongle.Message)
        connstatus.ant_state("error")
        _exit(-1)
    logger.info(Antdongle.Message)
    Antdongle.Calibrate()   # reset the dongle and defines it as node
    sleep(0.25)
    Antdongle.DeviceNumber_FE = fe_device_number()
    logger.info("ANT+ rower device number: %d", Antdongle.DeviceNumber_FE)
    Antdongle.Trainer_ChannelConfig() # define the channel needed for fitness equipements
    sleep(0.25)
    # Pairs with the saved strap or the first one found (it stays paired while the program
    # runs); see HrChannel. PIROWFLO_ANT_HRM_DEVICE=<number> uses only that strap.
    hr = HrChannel(Antdongle)
    hr.open()
    sleep(0.25)

    Waterrower = fe.antFE(Antdongle) # hand over the class to antfe to give acces to the dongle
    connstatus.ant_state("broadcasting")
    distances = distancelog.DistanceLog()   # when the last metres left the stick
    finish = fe.FinishLast()                # FINISHED only after the last distance
    fe_messages = (Antdongle.msgID_BroadcastData, Antdongle.msgID_AcknowledgedData, Antdongle.msgID_BurstData)

    while True:
        if len(ant_in_q) != 0: #as long as the deque data from WR are not empty
            WaterrowerValuesRaw = ant_in_q.pop() # remove it from the deque and put in variable

            Waterrower.EventCounter = EventCounter # set the eventcounter of the instance
            state = finish.fe_state(WaterrowerValuesRaw['total_distance_m'], time.monotonic())
            Waterrower.BroadcastTrainerDataMessage(WaterrowerValuesRaw, state, finish.holding) # insert data into instance
            messages.append(Waterrower.fedata) # depending on the event counter value load the message arrey with the either Fitness equipement, rowerdata, manu data or product data
            # the rower's own distance can be past what is sent: a set distance can be held at its end
            metres, came = getattr(ant_in_q, "distance_at", (None, None))
            known = metres is not None and metres >= Waterrower.DistanceTravelled
            distances.rower(Waterrower.DistanceTravelled, came if known else time.time())
            Antdongle.Write(messages, False, False)
            distances.written(Waterrower.info[1] == 16, not Antdongle.WriteFailures, time.time())
            # Count 0-255 and start over without a gap. It used to skip a message at 255 and
            # restart at 0, which also broke the 64-message page rhythm once per cycle.
            EventCounter = (EventCounter + 1) % 256
            messages = []
        # Read the stick every round, also before the first stroke (no rower data yet), so the
        # heart rate strap pairs and its heart rate is known as soon as the session starts.
        for came, evt in Antdongle.Listen(ROUND_S):
            synch, length, id, info, checksum, _rest, Channel, DataPageNumber = Antdongle.DecomposeMessage(evt)
            if Antdongle.IsTransmitted(Antdongle.channel_FE, id, info):
                if distances.transmitted(came):
                    finish.transmitted()
            if Channel == Antdongle.channel_FE and id in fe_messages:
                # FE is a broadcast; only some watches send anything back (e.g. a page
                # request). Seen: a device listens. Not seen: says nothing either way.
                connstatus.ant_heard(watch=True)
            if hr.message(id, Channel, DataPageNumber, info):
                connstatus.ant_heard(hr=True)
                if DataPageNumber & 0x7f in (0,1,2,3,4,5,6,7,89):
                    Channel, DataPageNumber, Spec1, Spec2, Spec3, HeartBeatEventTime, HeartBeatCount, HRM_HeartRate = Antdongle.msgUnpage_Hrm(info)
                    out_q_hr.put("hr %d" % HRM_HeartRate)
        hr.tick()
        distances.tick(time.time())


def FakeRower(WRValues_test):
    WRValues_test_updated = {}
    WRValues_test_updated.update({'stroke_rate': 23})
    WRValues_test_updated.update({'total_strokes': WRValues_test['total_strokes'] + 1})
    WRValues_test_updated.update({'total_distance_m': WRValues_test['total_distance_m'] + 1})
    WRValues_test_updated.update({'speed': 500000 })
    WRValues_test_updated.update({'watts': 150})
    WRValues_test_updated.update({'total_kcal': WRValues_test['total_kcal'] + 1})
    WRValues_test_updated.update({'elapsedtime': WRValues_test['elapsedtime'] +1})
    return WRValues_test_updated

if __name__ == '__main__':

    # WRValues_test = {
    #             'stroke_rate': 23,
    #             'total_strokes': 10,
    #             'total_distance_m': 10,
    #             'instantaneous pace': 0,
    #             'speed': 10,
    #             'watts': 50,
    #             'total_kcal': 0,
    #             'total_kcal_hour': 0,
    #             'total_kcal_min': 0,
    #             'heart_rate': 120,
    #             'elapsedtime': 25,
    #         }
    main()