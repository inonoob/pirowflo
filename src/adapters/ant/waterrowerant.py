import hashlib
import logging
import os
from os import _exit
from time import sleep

from . import antdongle as ant
from . import antfe as fe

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
        _exit(-1)
    logger.info(Antdongle.Message)
    Antdongle.Calibrate()   # reset the dongle and defines it as node
    sleep(0.25)
    Antdongle.DeviceNumber_FE = fe_device_number()
    logger.info("ANT+ rower device number: %d", Antdongle.DeviceNumber_FE)
    Antdongle.Trainer_ChannelConfig() # define the channel needed for fitness equipements
    sleep(0.25)
    # 0 = pair with the first heart rate strap found (it stays paired while the program runs).
    # Set PIROWFLO_ANT_HRM_DEVICE to the strap's device number to use only that strap, e.g.
    # in a room with more straps.
    Antdongle.SlaveHRM_ChannelConfig(int(os.environ.get("PIROWFLO_ANT_HRM_DEVICE", "0")))
    sleep(0.25)

    Waterrower = fe.antFE(Antdongle) # hand over the class to antfe to give acces to the dongle

    while True:
        if len(ant_in_q) != 0: #as long as the deque data from WR are not empty
            WaterrowerValuesRaw = ant_in_q.pop() # remove it from the deque and put in variable

            if EventCounter < 255:  # This is important as after 256 message the counter must set to zero as a rollover occures for ant+ data
                Waterrower.EventCounter = EventCounter # set the eventcounter of the instance
                Waterrower.BroadcastTrainerDataMessage(WaterrowerValuesRaw) # insert data into instance
                messages.append(Waterrower.fedata) # depending on the event counter value load the message arrey with the either Fitness equipement, rowerdata, manu data or product data
                if len(messages) > 0:
                    Antdongle.Write(messages, False, False) # check if length of array is greater than 0 if yes then send data over Ant+
                EventCounter += 1
                #print(EventCounter)
                messages = []
                events = Antdongle.Read(False)
                for evt in events:
                    synch, length, id, info, checksum, _rest, Channel, DataPageNumber = Antdongle.DecomposeMessage(evt)
                    if id == Antdongle.msgID_BroadcastData:
                        if Channel == Antdongle.channel_HRM_s:
                            if DataPageNumber & 0x7f in (0,1,2,3,4,5,6,7,89):
                                Channel, DataPageNumber, Spec1, Spec2, Spec3, HeartBeatEventTime, HeartBeatCount, HRM_HeartRate = Antdongle.msgUnpage_Hrm(info)
                                #print("hr: %d" % HRM_HeartRate)
                                out_q_hr.put("hr %d" % HRM_HeartRate)
            else:
                 EventCounter = 0
                 messages = []
        else:
            pass

        sleep(0.25) # one message every 0.25 s (4 Hz, the ANT+ FE broadcast rate)
                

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