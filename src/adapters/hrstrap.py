"""Heart rate from a Bluetooth strap: the standard Heart Rate service (0x180D), also from an armband or a
watch that broadcasts it. ANT+ straps are read by the ANT+ stick (ant/waterrowerant.py).

BleStrap is a thread of the rower program. Which strap, from the Devices page (devices.py):
    a Bluetooth strap is chosen     only that one
    an ANT+ strap is chosen, or the heart rate only comes from the rower    the thread isn't started
    the first one found             looks now and then, while there is no other heart rate and nobody is rowing

It uses the radio of the rower connection. The rower comes first: as long as it is looked for on that
radio there is no search. The heart rate goes to the input adapter as "hr <bpm>", as from the ANT+ thread.
Problems with the strap never stop the rowing.
"""

import logging
import threading
import time

from adapters import btadapters, connstatus, devices, workout

logger = logging.getLogger(__name__)

SERVICE_UUID = "0000180d-0000-1000-8000-00805f9b34fb"
MEASUREMENT_UUID = "00002a37-0000-1000-8000-00805f9b34fb"
SEARCH_S = 30
CONNECT_TIMEOUT_S = 30
RETRY_S = 10            # pause before the chosen strap is looked for again
MAX_PAUSE_S = 300       # the first one found: the pause doubles up to this
ANT_FIRST_S = 15        # the first one found: an ANT+ strap has this long to be heard
SILENT_S = 60           # connected without a message for so long: connect again


def parse(value):
    """bpm of a Heart Rate Measurement, 0 if there is none (also when the strap says it isn't worn)."""
    value = bytes(value)
    if len(value) < 2:
        return 0
    flags = value[0]
    if flags & 0x06 == 0x04:            # it can tell whether it is worn, and it isn't
        return 0
    if flags & 0x01:
        bpm = int.from_bytes(value[1:3], "little") if len(value) >= 3 else 0
    else:
        bpm = value[1]
    return bpm if bpm < 0xFF else 0           # a byte is enough for the outputs


def plan(data=None):
    """(look for a Bluetooth strap, the chosen one or None for the first one found)."""
    data = data if data is not None else devices.load()
    if data["hr_source"] == "rower":
        return False, None
    chosen = devices.chosen_strap(data)
    return (True, chosen) if not chosen or "address" in chosen else (False, None)


def wanted(props, chosen=None):
    """The strap in BlueZ's properties of a device as (address, name, changing), or None if it is no strap
    or not the chosen one."""
    from adapters import scan
    address, name = str(props.get("Address", "")).upper(), str(props.get("Name") or props.get("Alias") or "")
    if "RSSI" not in props or not address:      # without: known from before, not heard now
        return None
    uuids = [str(u).lower() for u in props.get("UUIDs", [])]
    if scan.classify(name, uuids, props.get("ServiceData", {}), props.get("ManufacturerData", {})) != "hr":
        return None
    if chosen and not devices.matches(chosen, address, name):
        return None
    changing = devices.changing_address(address, str(props.get("AddressType", "")) or None)
    return address, name or address, changing


def _gatt():
    import gatt             # only on the Pi
    return gatt


def _make_finder(gatt):

    class Finder(gatt.DeviceManager):

        def __init__(self, *args, chosen=None, **kwargs):
            super().__init__(*args, **kwargs)
            self.chosen = chosen
            self.found = None

        def device_discovered(self, device):
            if self.found:
                return
            try:
                strap = wanted(device._properties.GetAll("org.bluez.Device1"), self.chosen)
            except Exception as e:      # it is gone already
                logger.debug("Heart rate strap: %s", e)
                return
            if strap:
                self.found = strap
                self.stop()

    return Finder


def _make_device(gatt):

    class Strap(gatt.Device):

        def __init__(self, mac_address, manager, on_value):
            super().__init__(mac_address=mac_address, manager=manager)
            self.on_value = on_value
            self.ready = threading.Event()
            self.lost = threading.Event()

        def connect_failed(self, error):
            super().connect_failed(error)
            logger.warning("Connection to the heart rate strap failed: %s", error)
            self.lost.set()

        def disconnect_succeeded(self):
            super().disconnect_succeeded()
            self.lost.set()

        def services_resolved(self):
            super().services_resolved()
            for service in self.services:
                for c in service.characteristics if service.uuid == SERVICE_UUID else ():
                    if c.uuid == MEASUREMENT_UUID:
                        c.enable_notifications()
                        self.ready.set()
                        return
            logger.warning("The strap sends no heart rate over Bluetooth")
            self.lost.set()

        def characteristic_enable_notifications_failed(self, characteristic, error):
            logger.warning("The strap refuses to send the heart rate: %s", error)
            self.lost.set()

        def characteristic_value_updated(self, characteristic, value):
            if characteristic.uuid == MEASUREMENT_UUID:
                self.on_value(value)

    return Strap


class BleStrap(threading.Thread):

    def __init__(self, out_q, interface, chosen=None, ant=False, clock=time.monotonic):
        super().__init__(name="Heart rate strap", daemon=True)
        self.out_q = out_q
        self.interface = interface
        self.chosen = chosen            # None: the first one found, from then on that one
        self.any = chosen is None
        self.ant = ant                  # the ANT+ stick listens for a strap too
        self.clock = clock
        self.stop_event = threading.Event()
        self.heard = None               # when the last message came
        self.device = self.manager = None

    def value(self, value):
        self.heard = self.clock()
        bpm = parse(value)
        if bpm:
            connstatus.ble_beat()
            self.out_q.put("hr %d" % bpm)

    def not_now(self, shared):
        """Why there is no search now, or None."""
        if shared and connstatus.input_info().get("state") != "connected":
            return "the rower comes first"
        if self.any and workout.current.state == workout.ACTIVE:
            return "rowing"
        if self.any and connstatus.has_heart_rate():
            return "there is a heart rate"
        return None

    def _search(self, adapter, shared):
        lock = btadapters.search_lock(adapter)
        while not lock.acquire(timeout=0.5):        # another search on this radio
            if self.stop_event.is_set():
                return None
        try:
            btadapters.power_on(adapter)
            finder = _make_finder(_gatt())(adapter_name=adapter, chosen=self.chosen)
            finder.start_discovery(service_uuids=[SERVICE_UUID])
            loop = threading.Thread(target=finder.run, name="Heart rate strap search", daemon=True)
            loop.start()
            end = self.clock() + SEARCH_S
            while loop.is_alive() and self.clock() < end and not self.not_now(shared):
                if self.stop_event.wait(0.25):
                    break
            try:
                finder.stop_discovery()
            finally:
                finder.stop()
                loop.join(2)
            return finder.found
        finally:
            lock.release()

    def _connect(self, adapter, address):
        gatt = _gatt()
        self.manager = gatt.DeviceManager(adapter_name=adapter)
        self.device = _make_device(gatt)(address, self.manager, self.value)

        def run():
            try:
                self.device.connect()
                self.manager.run()
            except Exception as e:
                logger.warning("Heart rate strap: %s", e)
                self.device and self.device.lost.set()

        threading.Thread(target=run, name="Heart rate strap connection", daemon=True).start()
        end = self.clock() + CONNECT_TIMEOUT_S
        while self.clock() < end and not (self.device.ready.is_set() or self.device.lost.is_set()):
            if self.stop_event.wait(0.1):
                break
        return self.device.ready.is_set() and not self.device.lost.is_set()

    def _close(self):
        device, manager = self.device, self.manager
        self.device = self.manager = None
        try:
            if device is not None:
                device.disconnect()
                device.lost.wait(1)
        except Exception as e:
            logger.debug("Disconnecting from the strap failed: %s", e)
        if manager is not None:
            manager.stop()

    def _serve(self):
        """Until the connection is lost or PiRowFlo stops."""
        self.heard = self.clock()
        while not self.stop_event.wait(0.5):
            if self.device.lost.is_set():
                logger.warning("Heart rate strap: connection lost")
                return
            if self.clock() - self.heard > SILENT_S:
                logger.warning("Heart rate strap: nothing received for %d s", SILENT_S)
                return

    def once(self, adapter, shared):
        """Look for the strap and read it. True if it was connected."""
        connstatus.ble_strap(state="searching")
        found = self._search(adapter, shared)
        if not found or self.stop_event.is_set():
            return False
        address, name, changing = found
        strap = self.chosen or devices.make_device("hr", address, name=name, match="name" if changing else "address")
        connstatus.ble_strap(state="connecting", id=strap["id"], name=name, address=address, changing=changing)
        logger.info("Heart rate strap found over Bluetooth: %s", strap["nick"])
        try:
            if not self._connect(adapter, address):
                return False
            self.chosen = strap             # after a lost connection the same one again
            connstatus.ble_strap(state="connected")
            logger.info("Heart rate strap connected over Bluetooth: %s", strap["nick"])
            self._serve()
            return True
        finally:
            self._close()

    def run(self):
        try:
            adapter = btadapters.hr_adapter()
            shared = adapter == btadapters.rower_adapter(self.interface)
        except Exception as e:
            logger.error("Heart rate strap: no Bluetooth adapter: %s", e)
            return
        logger.info("Looking for %s over Bluetooth", self.chosen["nick"] if self.chosen else "a heart rate strap")
        connstatus.ble_strap(state="searching", wanted=self.chosen and self.chosen["nick"])
        pause = RETRY_S
        if self.any and self.ant:
            self.stop_event.wait(ANT_FIRST_S)
        while not self.stop_event.is_set():
            if self.not_now(shared):
                self.stop_event.wait(1)
                continue
            connected = False
            try:
                connected = self.once(adapter, shared)
            except Exception as e:              # never stop the rower for the strap
                logger.warning("Heart rate strap: %s", e)
            if self.stop_event.is_set():
                break
            connstatus.ble_strap(state="lost" if self.chosen and connected else "searching")
            if connected:
                self.any = False                # it is this person's strap: look for it while rowing too
            pause = min(pause * 2, MAX_PAUSE_S) if self.any else RETRY_S
            self.stop_event.wait(pause)
        connstatus.ble_strap(state="off")

    def stop(self, timeout=3):
        self.stop_event.set()
        if self.is_alive():
            self.join(timeout)


def start(out_q, interface, ant=False):
    """Start the thread if a Bluetooth strap can be used; returns it, or None."""
    look, chosen = plan()
    if not look:
        return None
    strap = BleStrap(out_q, interface, chosen, ant)
    strap.start()
    return strap
