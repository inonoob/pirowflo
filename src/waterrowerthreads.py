"""
Python script to broadcast waterrower data over BLE and ANT

      PiRowFlo for Waterrower
                                                                 +-+
                                               XX+-----------------+
                  +-------+                 XXXX    |----|       | |
                   +-----+                XXX +----------------+ | |
                   |     |             XXX    |XXXXXXXXXXXXXXXX| | |
    +--------------X-----X----------+XXX+------------------------+-+
    |                                                              |
    +--------------------------------------------------------------+

To begin choose an interface from where the data will be taken from either the S4 Monitor connected via USB or
the Smartrow pulley via bluetooth low energy

Then select which broadcast methode will be used. Bluetooth low energy or Ant+ or both.

e.g. use the S4 connected via USB and broadcast data over bluetooth and Ant+

python3 waterrowerthreads.py -i s4 -b -a
"""

import logging
import logging.config
import threading
import argparse
from queue import Queue

from adapters.ble import waterrowerble
from adapters.s4 import wrtobleant
from adapters.ant import waterrowerant
from adapters.smartrow import smartrowtobleant
from adapters.ftms import ftmstobleant
from adapters.ant import antrower
from adapters.pm5 import blerower, usbrower
from adapters.livestatus import LatestDeque, LiveStatus
from adapters.trainings.recorder import Recorder
from adapters import workout
from adapters import hrstrap
from adapters import ready
import pathlib
import signal
import sys
import time

loggerconfigpath = str(pathlib.Path(__file__).parent.absolute()) +'/' +'logging.conf'

logger = logging.getLogger(__name__)
Mainlock = threading.Lock()

# After the workout ended on stop, keep broadcasting this long so the apps and the watch get the
# "stopped" / FINISHED state before the Bluetooth and ANT+ signals go away.
END_LINGER_S = 2.0


class Graceful:

    def __init__(self):
        self.run = True
        signal.signal(signal.SIGINT, self.exit_gracefully)
        signal.signal(signal.SIGTERM, self.exit_gracefully)
        # End workout without stopping PiRowFlo: the web page's button, or any hardware button
        # (supervisorctl signal USR1 <program>). See adapters/workout.py.
        signal.signal(signal.SIGUSR1, self.end_workout)
        # The user is ready to row (adapters/ready.py): the rower goes back to 0.
        signal.signal(signal.SIGUSR2, self.ready)

    def end_workout(self, signum, frame):
        workout.current.request_end("end")

    def ready(self, signum, frame):
        ready.current.request()
        if workout.current.state == workout.ACTIVE:
            workout.current.request_end("end")     # saved before the rower goes back to 0

    def exit_gracefully(self,signum, frame):
        Mainlock.acquire()
        self.run = False
        logger.info("Quit gracefully program has been interrupt externally - exiting")
        Mainlock.release()


def main(args=None):
    logging.config.fileConfig(loggerconfigpath, disable_existing_loggers=False)
    grace = Graceful()

    def BleService(out_q, ble_in_q):
        logger.info("Start BLE Advertise and BLE GATT Server")
        waterrowerble.main(out_q, ble_in_q)


    def Waterrower(in_q, ble_out_q, ant_out_q):
        logger.info("Waterrower Interface started")
        wrtobleant.main(in_q, ble_out_q, ant_out_q)


    def Smartrow(in_q, ble_out_q, ant_out_q):
        logger.info("Smartrow Interface started")
        smartrowtobleant.main(in_q, ble_out_q, ant_out_q)

    def FTMSRower(in_q, ble_out_q, ant_out_q):
        logger.info("FTMS rower interface started")
        ftmstobleant.main(in_q, ble_out_q, ant_out_q)

    def ANTRower(in_q, ble_out_q, ant_out_q):
        logger.info("ANT+ rower interface started")
        antrower.main(in_q, ble_out_q, ant_out_q)

    def PM5(in_q, ble_out_q, ant_out_q):
        logger.info("PM5 interface started")
        (usbrower if args.interface == "pmusb" else blerower).main(in_q, ble_out_q, ant_out_q)

    def ANTService(in_q, ant_in_q):
        logger.info("Start Ant and start broadcast data")
        waterrowerant.main(in_q, ant_in_q)


    # TODO: Switch from queue to deque
    q = Queue()
    # LatestDeque: like deque, but also keeps the last values for the OLED screen
    ble_q = LatestDeque(maxlen=1)
    ant_q = LatestDeque(maxlen=1)
    threads = []
    if args.interface == "s4":
        logger.info("inferface S4 monitor will be used for data input")
        t = threading.Thread(target=Waterrower, args=(q, ble_q, ant_q))
        t.daemon = True
        t.start()
        threads.append(t)
    else:
        logger.info("S4 not selected")

    if args.interface == "sr":
        logger.info("inferface smartrow will be used for data input")
        t = threading.Thread(target=Smartrow, args=(q, ble_q, ant_q))
        t.daemon = True
        t.start()
        threads.append(t)
    else:
        logger.info("sr not selected")

    if args.interface == "ftms":
        logger.info("interface FTMS rower (Bluetooth) will be used for data input")
        t = threading.Thread(target=FTMSRower, args=(q, ble_q, ant_q))
        t.daemon = True
        t.start()
        threads.append(t)

    if args.interface == "fec":
        logger.info("interface ANT+ rower will be used for data input")
        if args.antfe:
            # the watch takes the rower itself; it would see two of them
            logger.info("The rower sends ANT+ itself, so PiRowFlo doesn't")
            args.antfe = False
        t = threading.Thread(target=ANTRower, args=(q, ble_q, ant_q))
        t.daemon = True
        t.start()
        threads.append(t)

    if args.interface in ("pmusb", "pmble"):
        logger.info("interface Concept2 PM5 (%s) will be used for data input",
                    "USB" if args.interface == "pmusb" else "Bluetooth")
        t = threading.Thread(target=PM5, args=(q, ble_q, ant_q))
        t.daemon = True
        t.start()
        threads.append(t)

    if args.blue == True:
        t = threading.Thread(target=BleService, args=(q, ble_q))
        t.daemon = True
        t.start()
        threads.append(t)
    else:
        logger.info("Bluetooth service not used")
    if args.antfe == True:
        t = threading.Thread(target=ANTService, args=(q, ant_q))
        t.daemon = True
        t.start()
        threads.append(t)
    else:
        logger.info("Ant service not used")

    outputs = [name for name, on in (("BLE", args.blue), ("ANT+", args.antfe)) if on]
    live = LiveStatus([ble_q, ant_q], args.interface, outputs)
    live.start()
    # Past trainings: saves each session as a FIT file (web page, Trainings tab). Read-only on the values.
    recorder = Recorder([ble_q, ant_q], args.interface, outputs)
    recorder.start()

    strap = None
    try:
        strap = hrstrap.start(q, args.interface, ant=args.antfe or args.interface == "fec")
    except Exception as e:  # never stop the rower for the strap
        logger.warning("Bluetooth heart rate strap not started: %s", e)

    try:
        return wait_for_threads(threads, grace)
    finally:
        # End the workout everywhere first (FIT saved, FTMS and ANT+ say "stopped"), then give
        # the outputs a moment to send that before the program and its radios go away.
        if recorder.stop() and outputs:
            time.sleep(END_LINGER_S)
            recorder.add_ant()      # when the last metres left the ANT+ stick
        if strap:
            strap.stop()
        live.stop()
        if args.interface in ("sr", "ftms", "pmble"):
            release_rower()


def release_rower():
    """Let go of the SmartRow / FTMS rower: BlueZ keeps the connection after this program
    ends, and a connected pulley doesn't advertise (Scan didn't find it, the SmartRow app
    couldn't connect)."""
    try:
        from adapters import scan
        scan.release_rowers()
    except Exception as e:
        logger.warning("Could not release the rower: %s", e)


def wait_for_threads(threads, grace):
    # Check often, so a stop request (SIGTERM from supervisord) is handled within a second
    # instead of after up to 10 s per thread, which made supervisord kill the program.
    while grace.run:
        for thread in threads:
            if grace.run == True:
                thread.join(timeout=0.5)
                if not thread.is_alive():
                    # Exit with an error code: with exit code 0 supervisord treats the stop as
                    # expected, so a crashed program just showed EXITED and was not restarted.
                    logger.error("Thread %s died - exiting", thread.name)
                    return 1
    return 0

if __name__ == '__main__':
    try:
        parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter, )
        parser.add_argument("-i", "--interface", choices=["s4","sr","ftms","fec","pmusb","pmble"], default="s4", help="choose  Waterrower interface S4 monitor: s4, Smartrow: sr, an FTMS rower over Bluetooth: ftms or a rower over ANT+, e.g. a Concept2 PM5: fec (never sends ANT+ itself), a PM5 on a USB cable: pmusb or over its own Bluetooth: pmble")
        parser.add_argument("-b", "--blue", action='store_true', default=False,help="Broadcast Waterrower data over bluetooth low energy")
        parser.add_argument("-a", "--antfe", action='store_true', default=False,help="Broadcast Waterrower data over Ant+")
        args = parser.parse_args()
        logger.info(args)
        sys.exit(main(args))
    except KeyboardInterrupt:
        print("code has been shutdown")

