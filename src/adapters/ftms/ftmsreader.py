"""Connect to an FTMS rower (Fitness Machine Service, 0x1826) as a client.

The rower is found by the FTMS service UUID in its advertisement, not by name, so any FTMS
rower works (for example a WaterRower S4 with the Bluetooth ComModule, or a CityRow).
Devices that announce another machine type (bike, treadmill) are skipped, and so is
PiRowFlo's own advertisement. Set PIROWFLO_FTMS_DEVICE to a MAC address or name to use
only that rower.

Rower Data (0x2AD1) is read, and the Heart Rate Measurement (0x2A37) when the rower has a
Heart Rate service (the ComModule advertises one). Nothing is written to the Fitness Machine
Control Point: some rowers (like the ComModule) only send data and cannot be controlled.
"""

import logging
import os
import threading

import dbus
import gatt

from .rowerdata import is_rower

logger = logging.getLogger(__name__)

FTMS_SERVICE_UUID = "00001826-0000-1000-8000-00805f9b34fb"
ROWER_DATA_UUID = "00002ad1-0000-1000-8000-00805f9b34fb"
HEART_RATE_MEASUREMENT_UUID = "00002a37-0000-1000-8000-00805f9b34fb"
OWN_NAME = "PiRowFlo"


def _local_addresses():
    """Addresses of this Pi's own Bluetooth adapters, so the BLE server is never picked."""
    try:
        bus = dbus.SystemBus()
        manager = dbus.Interface(bus.get_object("org.bluez", "/"), "org.freedesktop.DBus.ObjectManager")
        return {str(props["org.bluez.Adapter1"]["Address"]).lower()
                for props in manager.GetManagedObjects().values() if "org.bluez.Adapter1" in props}
    except dbus.exceptions.DBusException as e:
        logger.warning("Could not read the local adapter addresses: %s", e)
        return set()


def _device_property(device, name, default=None):
    try:
        return device._properties.Get("org.bluez.Device1", name)
    except dbus.exceptions.DBusException:
        return default


class FTMSRower(gatt.Device):

    def __init__(self, mac_address, manager):
        super().__init__(mac_address=mac_address, manager=manager)
        self._callbacks = set()
        self._hr_callbacks = set()
        self.lock = threading.Lock()
        self.is_ready = False
        self.lost = False

    def ready(self):
        with self.lock:
            return self.is_ready

    def connection_lost(self):
        with self.lock:
            return self.lost

    def clear_lost(self):
        with self.lock:
            self.lost = False

    def link_up(self):
        """Whether BlueZ reports the link as up (the is_connected attribute hides the method)."""
        try:
            return bool(gatt.Device.is_connected(self))
        except Exception:
            return False

    def _set_lost(self):
        with self.lock:
            self.is_ready = False
            self.lost = True

    def connect_succeeded(self):
        super().connect_succeeded()
        logger.info("Connected to FTMS rower [%s]", self.mac_address)

    def connect_failed(self, error):
        super().connect_failed(error)
        logger.error("Connection to FTMS rower failed [%s]: %s", self.mac_address, error)
        self._set_lost()

    def disconnect_succeeded(self):
        super().disconnect_succeeded()
        logger.error("FTMS rower disconnected [%s]", self.mac_address)
        self._set_lost()

    def services_resolved(self):
        super().services_resolved()
        rower_data = None
        heart_rate = None
        for service in self.services:
            logger.info("[%s] Service [%s]", self.mac_address, service.uuid)
            for characteristic in service.characteristics:
                logger.info("[%s]     Characteristic [%s]", self.mac_address, characteristic.uuid)
                if service.uuid == FTMS_SERVICE_UUID and characteristic.uuid == ROWER_DATA_UUID:
                    rower_data = characteristic
                if characteristic.uuid == HEART_RATE_MEASUREMENT_UUID:
                    heart_rate = characteristic
        if rower_data is None:
            logger.error("[%s] has no FTMS Rower Data characteristic", self.mac_address)
            self._set_lost()
            return
        rower_data.enable_notifications()
        if heart_rate is not None:
            heart_rate.enable_notifications()
        with self.lock:
            self.is_ready = True

    def characteristic_value_updated(self, characteristic, value):
        super().characteristic_value_updated(characteristic, value)
        if characteristic.uuid == ROWER_DATA_UUID:
            for cb in list(self._callbacks):
                cb(bytes(value))
        elif characteristic.uuid == HEART_RATE_MEASUREMENT_UUID:
            for cb in list(self._hr_callbacks):
                cb(bytes(value))

    def register_callback(self, cb):
        self._callbacks.add(cb)

    def register_hr_callback(self, cb):
        self._hr_callbacks.add(cb)


class FTMSRowerManager(gatt.DeviceManager):
    """Discovers devices that advertise the FTMS service and picks the first rower."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.lock = threading.Lock()
        self.found = None
        self.pin = os.environ.get("PIROWFLO_FTMS_DEVICE", "").strip()
        self.local = _local_addresses()
        self.skipped = set()

    def _skip(self, device, reason):
        if device.mac_address not in self.skipped:
            self.skipped.add(device.mac_address)
            logger.info("Skipping %s [%s]: %s", device.alias(), device.mac_address, reason)

    def device_discovered(self, device):
        if self.found:
            return
        uuids = [str(u).lower() for u in _device_property(device, "UUIDs", [])]
        if FTMS_SERVICE_UUID not in uuids:
            return
        name = str(device.alias())
        if self.pin:
            if self.pin.lower() not in (device.mac_address.lower(), name.lower()):
                self._skip(device, "not PIROWFLO_FTMS_DEVICE")
                return
        else:
            if device.mac_address.lower() in self.local or name == OWN_NAME:
                self._skip(device, "this Pi's own BLE server")
                return
            service_data = _device_property(device, "ServiceData", {})
            ftms_data = next((bytes(v) for k, v in service_data.items() if str(k).lower() == FTMS_SERVICE_UUID), None)
            if not is_rower(ftms_data):
                self._skip(device, "not a rower (FTMS service data %s)" % ftms_data.hex())
                return
        logger.info("Found FTMS rower %s [%s]", name, device.mac_address)
        with self.lock:
            self.found = device.mac_address
        self.stop()


def find_rower(adapter_name):
    """Block until an FTMS rower is found; return its MAC address."""
    manager = FTMSRowerManager(adapter_name=adapter_name)
    logger.info("Searching for an FTMS rower on %s%s", adapter_name,
                " (PIROWFLO_FTMS_DEVICE=%s)" % manager.pin if manager.pin else "")
    manager.start_discovery(service_uuids=[FTMS_SERVICE_UUID])
    manager.run()  # returns when device_discovered calls stop()
    try:
        manager.stop_discovery()
    except Exception:  # discovery may already have ended
        pass
    return manager.found
