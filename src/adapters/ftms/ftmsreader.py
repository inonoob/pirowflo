"""Connect to an FTMS rower (Fitness Machine Service, 0x1826) as a client.

The rower is found by the FTMS service UUID in its advertisement, not by name, so any FTMS
rower works (for example a WaterRower S4 with the Bluetooth ComModule, or a CityRow).
Devices that announce another machine type (bike, treadmill) are skipped, and so is
PiRowFlo's own advertisement. Which rower is taken follows the saved devices and the rower
mode from the web page (Auto, Favourites, Manual; see adapters/devices.py). Set
PIROWFLO_FTMS_DEVICE to a MAC address or name to use only that rower, whatever is saved.

Some devices offer more than one Fitness Machine service with Rower Data (the SmartRow app,
for example, has one that only ever sends zeros and one with the real data). Notifications are
enabled on all of them, and the first one that sends a non-zero value is used from then on.
Set PIROWFLO_FTMS_SERVICE to 1, 2, ... to always use that Rower Data characteristic instead.

Rower Data (0x2AD1) is read, and the Heart Rate Measurement (0x2A37) when the rower has a
Heart Rate service (the ComModule advertises one). Nothing is written to the Fitness Machine
Control Point: some rowers (like the ComModule) only send data and cannot be controlled.
"""

import logging
import os
import threading

import dbus
import gatt

from adapters import btadapters, connstatus, devices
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
        self._rower_chars = []    # every Rower Data characteristic, in service order
        self._active = None       # the one whose data is passed on
        self._service_pin = os.environ.get("PIROWFLO_FTMS_SERVICE", "").strip()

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
        rower_chars = []
        heart_rate = None
        for service in self.services:
            logger.info("[%s] Service [%s]", self.mac_address, service.uuid)
            for characteristic in service.characteristics:
                logger.info("[%s]     Characteristic [%s]", self.mac_address, characteristic.uuid)
                if service.uuid == FTMS_SERVICE_UUID and characteristic.uuid == ROWER_DATA_UUID:
                    rower_chars.append(characteristic)
                if characteristic.uuid == HEART_RATE_MEASUREMENT_UUID:
                    heart_rate = characteristic
        if not rower_chars:
            logger.error("[%s] has no FTMS Rower Data characteristic", self.mac_address)
            self._set_lost()
            return
        active = None
        if len(rower_chars) == 1:
            active = rower_chars[0]
        else:
            logger.info("[%s] has %d Rower Data characteristics", self.mac_address, len(rower_chars))
            if self._service_pin:
                try:
                    active = rower_chars[int(self._service_pin) - 1]
                    logger.info("Using Rower Data %s (PIROWFLO_FTMS_SERVICE)", self._service_pin)
                except (ValueError, IndexError):
                    logger.error("PIROWFLO_FTMS_SERVICE=%s is not between 1 and %d; choosing automatically",
                                 self._service_pin, len(rower_chars))
            if active is None:
                logger.info("Using the first one that sends a non-zero value")
        with self.lock:
            self._rower_chars = rower_chars
            self._active = active
        for characteristic in rower_chars if active is None else [active]:
            characteristic.enable_notifications()
        if heart_rate is not None:
            heart_rate.enable_notifications()
        with self.lock:
            self.is_ready = True

    def _pass_on(self, characteristic, value):
        """Whether Rower Data from this characteristic is passed on; picks the active one."""
        with self.lock:
            if self._active is not None:
                return characteristic is self._active
            # Not decided yet: pass zeros on from any of them (harmless), and take the first
            # characteristic whose message has a non-zero byte after the flags.
            if any(value[2:]):
                self._active = characteristic
                number = next((i + 1 for i, c in enumerate(self._rower_chars) if c is characteristic), "?")
                logger.info("[%s] Using Rower Data %s of %d (it sends data)",
                            self.mac_address, number, len(self._rower_chars))
            return True

    def characteristic_value_updated(self, characteristic, value):
        super().characteristic_value_updated(characteristic, value)
        if characteristic.uuid == ROWER_DATA_UUID:
            value = bytes(value)
            if not self._pass_on(characteristic, value):
                return
            for cb in list(self._callbacks):
                cb(value)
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
        self.chooser = devices.RowerChooser("ftms")
        self.fallback_name = None
        if self.pin:
            connstatus.rower_mode("pinned", [self.pin])
        else:
            connstatus.rower_mode(self.chooser.configured, self.chooser.wanted)
            if self.chooser.mode != "auto":
                logger.info("Devices: %s, looking for %s", self.chooser.mode,
                            ", ".join(self.chooser.wanted) or "any rower")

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
            address_type = str(_device_property(device, "AddressType", "") or "") or None
            connstatus.seen("ftms", name, device.mac_address, _device_property(device, "RSSI"),
                            address_type)
            if not self.chooser.offer(device.mac_address, name):
                if self.chooser.fallback == device.mac_address.upper():
                    self.fallback_name = name
                self._skip(device, "not a saved rower (%s mode)" % self.chooser.mode)
                return
        self._take(device.mac_address, name)

    def _take(self, address, name):
        with self.lock:
            if self.found:
                return
            self.found = address
        logger.info("Found FTMS rower %s [%s]", name, address)
        connstatus.set_input("connecting", name=name, address=address)
        self.stop()

    def check_fallback(self):
        """Called every second by find_rower: Favourites gives up waiting for a saved rower."""
        if not self.found and self.chooser.fallback_due():
            logger.info("Devices: no saved rower found in %d s, taking the first one found",
                        self.chooser.wait_s)
            self._take(self.chooser.fallback, self.fallback_name or self.chooser.fallback)
        return not self.found


def find_rower(adapter_name):
    """Block until an FTMS rower is found; return its MAC address."""
    manager = FTMSRowerManager(adapter_name=adapter_name)
    logger.info("Searching for an FTMS rower on %s%s", adapter_name,
                " (PIROWFLO_FTMS_DEVICE=%s)" % manager.pin if manager.pin else "")
    btadapters.power_on(adapter_name)
    manager.start_discovery(service_uuids=[FTMS_SERVICE_UUID])
    ticker = devices.Ticker(manager.check_fallback)
    ticker.start()
    manager.run()  # returns when device_discovered or check_fallback calls stop()
    ticker.stop_event.set()
    try:
        manager.stop_discovery()
    except Exception:  # discovery may already have ended
        pass
    return manager.found
