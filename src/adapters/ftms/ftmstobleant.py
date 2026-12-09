"""FTMS rower as data source: read its Rower Data and hand the values to the BLE and ANT+ threads."""

import logging
import threading
import time
from copy import deepcopy

import gatt

from adapters import btadapters
from . import ftmsreader
from . import rowerdata

logger = logging.getLogger(__name__)

EXT_HR_TIMEOUT = 30  # s without a strap message before the ANT+ heart rate counts as stale


class DataLogger():

    def __init__(self, rower_interface=None):
        if rower_interface is not None:
            rower_interface.register_callback(self.on_rower_data)
        self.lock = threading.Lock()
        self.fields = {}          # last value of every Rower Data field received
        self.ext_hr = 0           # heart rate from an ANT+ strap
        self.ext_hr_time = None
        self.start_time = None    # own timer, for rowers that do not send the elapsed time
        self.bad_messages = 0

    def on_rower_data(self, data):
        try:
            values = rowerdata.parse(data)
        except ValueError as e:
            self.bad_messages += 1
            if self.bad_messages <= 10:
                logger.warning("%s: %s", e, bytes(data).hex())
            return
        logger.debug("Rower Data %s: %s", bytes(data).hex(), values)
        with self.lock:
            self.fields.update(values)
            if self.start_time is None and self.fields.get("stroke_count", 0) > 0:
                self.start_time = time.time()

    def external_heart_rate(self, bpm):
        with self.lock:
            self.ext_hr = bpm
            self.ext_hr_time = time.time()

    def reset(self):
        # The rower is not reset (nothing is written to it); only the own timer starts over.
        with self.lock:
            self.start_time = None

    def values(self):
        """The values in PiRowFlo's units, as the S4 and SmartRow adapters hand them out."""
        with self.lock:
            f = dict(self.fields)
            ext_hr = self.ext_hr if self.ext_hr_time and time.time() - self.ext_hr_time < EXT_HR_TIMEOUT else 0
            start_time = self.start_time
        pace = f.get("pace", 0)
        if pace == 0xFFFF:  # no pace (the WaterRower ComModule sends this at a standstill)
            pace = 0
        if "elapsed_time" in f:
            elapsed = f["elapsed_time"]
        else:
            elapsed = int(time.time() - start_time) if start_time else 0
        return {
            'stroke_rate': f.get("stroke_rate", 0),          # 0.5/min, as FTMS sends it
            'total_strokes': f.get("stroke_count", 0),
            'total_distance_m': f.get("total_distance", 0),
            'instantaneous pace': pace,
            'speed': int(500 * 100 / pace) if pace else 0,   # cm/s
            'watts': max(0, f.get("power", 0)),
            'total_kcal': f.get("total_energy", 0),
            'total_kcal_hour': f.get("energy_per_hour", 0),
            'total_kcal_min': f.get("energy_per_minute", 0),
            'heart_rate': f.get("heart_rate", 0) or ext_hr,  # the rower's own, else an ANT+ strap
            'elapsedtime': elapsed,
            'work': 0,
            'stroke_length': 0,
            'force': 0,
            'watts_avg': max(0, f.get("avg_power", 0)),
            'pace_avg': f.get("avg_pace", 0),
        }


def main(in_q, ble_out_q, ant_out_q):
    adapter_name = btadapters.ftms_adapter()
    mac_address = ftmsreader.find_rower(adapter_name)
    manager = gatt.DeviceManager(adapter_name=adapter_name)
    rower = ftmsreader.FTMSRower(mac_address=mac_address, manager=manager)
    data_logger = DataLogger(rower)

    def connect():
        rower.connect()
        manager.run()

    connection = threading.Thread(target=connect)
    connection.daemon = True
    connection.start()

    while not rower.ready():
        if rower.connection_lost():
            raise ConnectionError("Could not connect to the FTMS rower %s" % mac_address)
        time.sleep(0.2)
    logger.info("FTMS rower ready and sending data to BLE and ANT thread")

    while True:
        if rower.connection_lost():
            # Exit so the program stops with an error and supervisord starts it again,
            # which searches for the rower anew.
            raise ConnectionError("Lost the connection to the FTMS rower %s" % mac_address)
        while not in_q.empty():
            # Reset requests from the BLE thread ("reset_ble") and heart rate from an ANT+
            # strap ("hr <bpm>", from the ANT thread).
            parts = in_q.get().split()
            if parts and parts[0] == "hr":
                data_logger.external_heart_rate(int(parts[1]))
            elif parts and parts[0] == "reset_ble":
                data_logger.reset()
        values = data_logger.values()
        ble_out_q.append(deepcopy(values))
        ant_out_q.append(values)
        time.sleep(0.1)
