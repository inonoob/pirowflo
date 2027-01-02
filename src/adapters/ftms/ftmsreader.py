"""Connect to an FTMS rower (Fitness Machine Service, 0x1826) as a client.

The rower is found by the FTMS service UUID in its advertisement, so any FTMS rower works (for
example a WaterRower S4 with the Bluetooth ComModule, or a CityRow). Some rowers speak FTMS but
leave the service out of the advertisement. When no rower was found after NAME_SEARCH_AFTER_S,
the search therefore also takes rowers with a known name (rowernames.py), and the one whose
address is set in PIROWFLO_FTMS_DEVICE. One that turns out to have no Rower Data is let go and
left alone for NO_ROWER_S.

Devices that announce another machine type (bike, treadmill) are skipped, and so is
PiRowFlo's own advertisement. Which rower is taken follows the saved devices and the rower
mode from the web page (Auto, Favourites, Manual; see adapters/devices.py). Set
PIROWFLO_FTMS_DEVICE to a MAC address or name to use only that rower, whatever is saved.

Some devices offer more than one Fitness Machine service with Rower Data (the SmartRow app,
for example, has one that only ever sends zeros and one with the real data). Notifications are
enabled on all of them, and the first one that sends a non-zero value is used from then on.
Set PIROWFLO_FTMS_SERVICE to 1, 2, ... to always use that Rower Data characteristic instead.

Rower Data (0x2AD1) is read, and the Heart Rate Measurement (0x2A37) when the rower has a
Heart Rate service (the ComModule advertises one). Normally nothing is written to the rower. Some
rowers send nothing until they are told to start: when no Rower Data came for START_AFTER_S after
connecting, "request control" and "start or resume" are written once to the Fitness Machine
Control Point (0x2AD9), if the rower has one.

Rowers with the Sportstech protocol ("EW-ST-...") have no FTMS at all. They are found by name too,
and sportstech.py turns their own messages into Rower Data.
"""

import logging
import os
import threading
import time

import dbus
import gatt

from adapters import btadapters, connstatus, devices, maintenance
from . import c3sensor
from . import sportstech
from .rowerdata import is_rower
from .rowernames import is_known_rower

logger = logging.getLogger(__name__)

FTMS_SERVICE_UUID = "00001826-0000-1000-8000-00805f9b34fb"
ROWER_DATA_UUID = "00002ad1-0000-1000-8000-00805f9b34fb"
HEART_RATE_MEASUREMENT_UUID = "00002a37-0000-1000-8000-00805f9b34fb"
CONTROL_POINT_UUID = "00002ad9-0000-1000-8000-00805f9b34fb"
OWN_NAME = "PiRowFlo"

NAME_SEARCH_AFTER_S = 10   # search for the FTMS service only for this long, then by name too
NO_ROWER_S = 600           # leave a device found by name alone this long if it is no FTMS rower
START_AFTER_S = 5          # a rower that sent nothing for this long gets the start command
START_STEP_S = 1           # between the steps of the start command

REQUEST_CONTROL = b"\x00"
START_OR_RESUME = b"\x07"
RESPONSE_CODE = 0x80
RESULTS = {1: "OK", 2: "not supported", 3: "invalid parameter", 4: "failed", 5: "control not permitted"}

_found_by_name = set()     # addresses taken without the FTMS service in the advertisement
_no_rower = {}             # address -> when it turned out not to be an FTMS rower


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

    LABEL = "FTMS rower"

    def __init__(self, mac_address, manager):
        super().__init__(mac_address=mac_address, manager=manager)
        self._callbacks = set()
        self._hr_callbacks = set()
        self._stroke_callbacks = set()    # of c3sensor.py
        self.lock = threading.Lock()
        self.is_ready = False
        self.lost = False
        self._rower_chars = []    # every Rower Data characteristic, in service order
        self._active = None       # the one whose data is passed on
        self._service_pin = os.environ.get("PIROWFLO_FTMS_SERVICE", "").strip()
        self._control_point = None
        self._got_data = False    # any Rower Data message since connecting
        self._start_step = 0      # of start_if_silent
        self._start_due = None
        self._sportstech = None   # sportstech.Session, for a rower with that protocol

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
            session, self._sportstech = self._sportstech, None
        if session:
            session.close()

    def connect_succeeded(self):
        super().connect_succeeded()
        logger.info("Connected to %s [%s]", self.LABEL, self.mac_address)

    def connect_failed(self, error):
        super().connect_failed(error)
        logger.error("Connection to %s failed [%s]: %s", self.LABEL, self.mac_address, error)
        self._set_lost()

    def disconnect_succeeded(self):
        super().disconnect_succeeded()
        logger.error("%s disconnected [%s]", self.LABEL, self.mac_address)
        self._set_lost()

    def services_resolved(self):
        super().services_resolved()
        rower_chars = []
        heart_rate = None
        control_point = None
        strokes = water = None    # c3sensor.py
        own = {}                  # the Sportstech protocol
        for service in self.services:
            logger.info("[%s] Service [%s]", self.mac_address, service.uuid)
            for characteristic in service.characteristics:
                logger.info("[%s]     Characteristic [%s]", self.mac_address, characteristic.uuid)
                if service.uuid == FTMS_SERVICE_UUID and characteristic.uuid == ROWER_DATA_UUID:
                    rower_chars.append(characteristic)
                if (service.uuid == FTMS_SERVICE_UUID and characteristic.uuid == CONTROL_POINT_UUID
                        and control_point is None):
                    control_point = characteristic
                if characteristic.uuid == HEART_RATE_MEASUREMENT_UUID:
                    heart_rate = characteristic
                if characteristic.uuid == c3sensor.STROKE_UUID:
                    strokes = characteristic
                if characteristic.uuid == c3sensor.WATER_UUID:
                    water = characteristic
                if service.uuid == sportstech.SERVICE_UUID:
                    own[characteristic.uuid] = characteristic
        if not rower_chars and self._start_sportstech(own):
            return
        if not rower_chars:
            logger.error("[%s] has no FTMS Rower Data characteristic", self.mac_address)
            if self.mac_address.lower() in _found_by_name:
                _no_rower[self.mac_address.lower()] = time.monotonic()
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
            self._control_point = control_point
            self._got_data = False
            self._start_step = 0
            self._start_due = time.monotonic() + START_AFTER_S
        for characteristic in rower_chars if active is None else [active]:
            characteristic.enable_notifications()
        if heart_rate is not None:
            heart_rate.enable_notifications()
        if strokes is not None:
            strokes.enable_notifications()
        if water is not None:
            self._send_water(water)
        with self.lock:
            self.is_ready = True

    def _send_water(self, characteristic):
        """Tell the C3 sensor how much water is in the tank, if that is known."""
        try:
            litres = maintenance.water_level("ftms")
            if litres:
                characteristic.write_value(c3sensor.water_message(litres))
                logger.info("[%s] Water level sent: %s L", self.mac_address, litres)
        except Exception as e:  # never lose the connection for this
            logger.warning("[%s] Sending the water level failed: %s", self.mac_address, e)

    def _start_sportstech(self, own):
        """Whether the rower has the Sportstech protocol; starts it. Other makers use the same
        service number for something else, so nothing is written unless the name fits."""
        try:
            name = str(self.alias())
        except Exception:
            name = ""
        if not (sportstech.ANSWER_UUID in own and sportstech.ASK_UUID in own and sportstech.is_name(name)):
            return False
        logger.info("[%s] Using the Sportstech protocol (experimental)", self.mac_address)
        own[sportstech.ANSWER_UUID].enable_notifications()
        with self.lock:
            self._sportstech = sportstech.Session(own[sportstech.ASK_UUID])
            self.is_ready = True
        return True

    def start_if_silent(self):
        """Called again and again while connected: starts a rower that sends no Rower Data.

        One step per call, START_STEP_S apart: the answers of the control point are switched on
        (the FTMS spec asks for that first), then "request control", then "start or resume".
        Done once per connection, and stopped as soon as the rower sends something."""
        session = self._sportstech
        if session:
            session.tick()
            return
        with self.lock:
            if (not self.is_ready or self._got_data or self._start_step > 2
                    or time.monotonic() < self._start_due):
                return
            step = self._start_step
            control_point = self._control_point
            self._start_step = 3 if control_point is None else step + 1
            self._start_due = time.monotonic() + START_STEP_S
        if control_point is None:
            logger.info("[%s] No Rower Data yet, and the rower has no control point to start it",
                        self.mac_address)
            return
        try:
            if step == 0:
                logger.info("[%s] No Rower Data yet, sending the start command", self.mac_address)
                control_point.enable_notifications()
            else:
                control_point.write_value(REQUEST_CONTROL if step == 1 else START_OR_RESUME)
        except Exception as e:  # never lose the connection for this
            logger.warning("[%s] Start command failed: %s", self.mac_address, e)

    def characteristic_write_value_succeeded(self, characteristic):
        session = self._sportstech
        if session:
            session.written()

    def characteristic_write_value_failed(self, characteristic, error):
        session = self._sportstech
        if session:
            session.written()
            if session.answered:     # one question of many
                logger.debug("[%s] Asking for the values failed: %s", self.mac_address, error)
                return
        logger.warning("[%s] Writing to %s failed: %s", self.mac_address, characteristic.uuid, error)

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
            self._got_data = True
            if not self._pass_on(characteristic, value):
                return
            for cb in list(self._callbacks):
                cb(value)
        elif characteristic.uuid == sportstech.ANSWER_UUID:
            session = self._sportstech
            value = session.answer(bytes(value)) if session else None
            for cb in list(self._callbacks) if value else ():
                cb(value)
        elif characteristic.uuid == HEART_RATE_MEASUREMENT_UUID:
            for cb in list(self._hr_callbacks):
                cb(bytes(value))
        elif characteristic.uuid == c3sensor.STROKE_UUID:
            for cb in list(self._stroke_callbacks):
                cb(bytes(value))
        elif characteristic.uuid == CONTROL_POINT_UUID:
            value = bytes(value)
            if len(value) >= 3 and value[0] == RESPONSE_CODE:
                logger.info("[%s] The rower answered command 0x%02x: %s", self.mac_address, value[1],
                            RESULTS.get(value[2], "result %d" % value[2]))

    def register_callback(self, cb):
        self._callbacks.add(cb)

    def register_hr_callback(self, cb):
        self._hr_callbacks.add(cb)

    def register_stroke_callback(self, cb):
        self._stroke_callbacks.add(cb)


class FTMSRowerManager(gatt.DeviceManager):
    """Discovers devices that advertise the FTMS service, later also known rowers by name, and
    picks the first rower."""

    KIND, LABEL, PIN = "ftms", FTMSRower.LABEL, "PIROWFLO_FTMS_DEVICE"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.lock = threading.Lock()
        self.found = None
        self.pin = os.environ.get(self.PIN, "").strip()
        self.local = _local_addresses()
        self.skipped = set()
        self.chooser = devices.RowerChooser(self.KIND)
        self.fallback_name = None
        self.by_name = False        # also take rowers that don't advertise the FTMS service
        self.search_start = time.monotonic()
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
        advertised = FTMS_SERVICE_UUID in uuids
        if not advertised and not self.by_name:
            return
        address = device.mac_address.lower()
        if address in _no_rower:
            if time.monotonic() - _no_rower[address] < NO_ROWER_S:
                self._skip(device, "no FTMS rower when it was tried")
                return
            del _no_rower[address]
        name = str(device.alias())
        if not advertised:
            if address != self.pin.lower() and not is_known_rower(name):
                return
            if _device_property(device, "RSSI") is None:   # known from earlier, not heard now
                return
            _found_by_name.add(address)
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
        logger.info("Found %s %s [%s]", self.LABEL, name, address)
        connstatus.set_input("connecting", name=name, address=address)
        self.stop()

    def _search_by_name(self):
        """Drop the discovery filter, so rowers without the FTMS service are reported too."""
        self.by_name = True
        logger.info("No FTMS rower announced itself in %d s, looking for known names too",
                    NAME_SEARCH_AFTER_S)
        try:
            self.stop_discovery()
            self.start_discovery()
        except Exception as e:
            logger.warning("Restarting the search failed: %s; trying again in %d s", e, NAME_SEARCH_AFTER_S)
            self.by_name = False
            self.search_start = time.monotonic()

    def check_fallback(self):
        """Called every second by find_rower: the search by name starts, and Favourites gives up
        waiting for a saved rower."""
        if (not self.found and not self.by_name
                and time.monotonic() - self.search_start >= NAME_SEARCH_AFTER_S):
            self._search_by_name()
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
    ticker.join(5)  # it may be restarting the discovery right now
    try:
        manager.stop_discovery()
    except Exception:  # discovery may already have ended
        pass
    return manager.found
