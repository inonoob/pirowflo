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
from collections import deque

# The input and output adapters are imported where they are used: each pulls in its own
# libraries (D-Bus/GLib, gatt, pyusb, pyserial), and loading all of them for every set-up made
# the start noticeably slower on a Pi Zero.
from adapters.livestatus import LatestDeque, LiveStatus
import pathlib
import os
import signal
import sys

loggerconfigpath = str(pathlib.Path(__file__).parent.absolute()) +'/' +'logging.conf'

logger = logging.getLogger(__name__)
Mainlock = threading.Lock()


class Graceful:

    def __init__(self):
        self.run = True
        signal.signal(signal.SIGINT, self.exit_gracefully)
        signal.signal(signal.SIGTERM, self.exit_gracefully)

    def exit_gracefully(self,signum, frame):
        Mainlock.acquire()
        self.run = False
        logger.info("Quit gracefully program has been interrupt externally - exiting")
        Mainlock.release()


def main(args=None):
    logging.config.fileConfig(loggerconfigpath, disable_existing_loggers=False)
    grace = Graceful()

    def BleService(out_q, ble_in_q):
        from adapters.ble import waterrowerble
        logger.info("Start BLE Advertise and BLE GATT Server")
        waterrowerble.main(out_q, ble_in_q)


    def Waterrower(in_q, ble_out_q, ant_out_q):
        from adapters.s4 import wrtobleant
        logger.info("Waterrower Interface started")
        wrtobleant.main(in_q, ble_out_q, ant_out_q)


    def Smartrow(in_q, ble_out_q, ant_out_q):
        from adapters.smartrow import smartrowtobleant
        logger.info("Smartrow Interface started")
        smartrowtobleant.main(in_q, ble_out_q, ant_out_q)

    def FTMSRower(in_q, ble_out_q, ant_out_q):
        from adapters.ftms import ftmstobleant
        logger.info("FTMS rower interface started")
        ftmstobleant.main(in_q, ble_out_q, ant_out_q)

    def ANTService(in_q, ant_in_q):
        from adapters.ant import waterrowerant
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

    try:
        return wait_for_threads(threads, grace)
    finally:
        live.stop()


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
        parser.add_argument("-i", "--interface", choices=["s4","sr","ftms"], default="s4", help="choose  Waterrower interface S4 monitor: s4, Smartrow: sr or an FTMS rower over Bluetooth: ftms")
        parser.add_argument("-b", "--blue", action='store_true', default=False,help="Broadcast Waterrower data over bluetooth low energy")
        parser.add_argument("-a", "--antfe", action='store_true', default=False,help="Broadcast Waterrower data over Ant+")
        args = parser.parse_args()
        logger.info(args)
        code = main(args)
    except KeyboardInterrupt:
        print("code has been shutdown")
        code = 0
    # Leave at once: a normal exit waits for Python to shut down with the Bluetooth (GLib/D-Bus)
    # and ANT+ threads still inside C code, which can hang until supervisord kills the program
    # after 10 s; switching between set-ups then took that long. The threads hold nothing that
    # needs saving, and the live file is already removed.
    # Let go of the SmartRow / FTMS rower: BlueZ keeps the connection after we exit, and a
    # connected pulley doesn't advertise (Scan didn't find it, the SmartRow app couldn't connect).
    if getattr(globals().get("args"), "interface", None) in ("sr", "ftms"):
        try:
            from adapters import scan
            scan.release_rowers()
        except Exception as e:
            logger.warning("Could not release the rower: %s", e)
    logger.info("Exiting (code %d)", code)
    logging.shutdown()
    os._exit(code)

