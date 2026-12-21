"""Connect to the LED controller and keep its light in step with the rowing (LED add-on).

LedOutput is a thread of the rower program, started when the add-on is on (System tab). It
  1. searches for a controller that advertises the LED service. Which one follows the Devices
     tab like the rower: Auto (first found), Favourites (saved first, any after 10 s), Manual
     (only the default saved one). PIROWFLO_LED_DEVICE (MAC address or name) wins over that.
  2. connects, sends "connected" (short green glow),
  3. four times a second works out the look (effects.py) and sends it when it changed, and at
     least once a second so the controller knows PiRowFlo is still there,
  4. sends "session end" when a session is saved (unless turned off), and "release" when PiRowFlo stops, so the
     controller goes back to its own idle look at once,
  5. searches again after a lost connection.

The radio is chosen in btadapters.leds_adapter(). When it is the rower's radio, the search
waits until the rower is connected: one program can only run one search per radio, and the
rower comes first.

LED problems never stop the rowing: every error is logged and the thread tries again later.
"""

import logging
import os
import queue
import threading
import time

from adapters import addons, athletes, btadapters, connstatus, devices, workout
from . import effects, protocol, set_status

logger = logging.getLogger(__name__)

TICK_S = 0.25           # how often the look is worked out
KEEPALIVE_S = 1.0       # resend the look at least this often (the controller lets go after 5 s)
SEARCH_S = 30           # one search; then a pause and the next one
RETRY_S = 10            # pause after a failed search or a lost connection
CONNECT_TIMEOUT_S = 30
ATHLETE_RELOAD_S = 10   # the athlete (zones) can change on the web page or by the paired strap
SETTINGS_CHECK_S = 1    # LEDs tab changes apply at once: addons.json is checked this often
ROWER_BUSY = ("searching", "connecting", "lost")


def _gatt():
    import gatt  # only on the Pi, and only when the add-on is on
    return gatt


def _make_device_class(gatt):

    class LedDevice(gatt.Device):

        def __init__(self, mac_address, manager):
            super().__init__(mac_address=mac_address, manager=manager)
            self.lock = threading.Lock()
            self.is_ready = False
            self.lost = False
            self.command = None
            self.write_errors = 0

        def ready(self):
            with self.lock:
                return self.is_ready

        def connection_lost(self):
            with self.lock:
                return self.lost

        def link_up(self):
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
            logger.info("Connected to the LED controller [%s]", self.mac_address)

        def connect_failed(self, error):
            super().connect_failed(error)
            logger.warning("Connection to the LED controller failed [%s]: %s", self.mac_address, error)
            self._set_lost()

        def disconnect_succeeded(self):
            super().disconnect_succeeded()
            logger.warning("LED controller disconnected [%s]", self.mac_address)
            self._set_lost()

        def services_resolved(self):
            super().services_resolved()
            command = status = None
            for service in self.services:
                if service.uuid != protocol.SERVICE_UUID:
                    continue
                for characteristic in service.characteristics:
                    if characteristic.uuid == protocol.COMMAND_UUID:
                        command = characteristic
                    elif characteristic.uuid == protocol.STATUS_UUID:
                        status = characteristic
            if command is None:
                logger.error("[%s] has no LED command characteristic", self.mac_address)
                self._set_lost()
                return
            if status is not None:
                status.read_value()
            with self.lock:
                self.command = command
                self.is_ready = True

        def characteristic_value_updated(self, characteristic, value):
            super().characteristic_value_updated(characteristic, value)
            if characteristic.uuid == protocol.STATUS_UUID:
                logger.info("LED controller: %s", bytes(value).decode("utf-8", "replace"))

        def send(self, packet):
            """Write without response: the next look follows a moment later anyway."""
            import dbus
            with self.lock:
                command = self.command
            if command is None:
                return
            command._object.WriteValue(
                dbus.Array([dbus.Byte(b) for b in packet], signature="y"),
                {"type": dbus.String("command", variant_level=1)},
                reply_handler=self._sent, error_handler=self._not_sent,
                dbus_interface="org.bluez.GattCharacteristic1")

        def _sent(self):
            pass

        def _not_sent(self, error):
            self.write_errors += 1
            if self.write_errors <= 3:
                logger.warning("Could not send to the LED controller: %s", error)

    return LedDevice


def _make_manager_class(gatt):

    class LedFinder(gatt.DeviceManager):
        """Discovers devices that advertise the LED service and takes the first one."""

        def __init__(self, *args, pin="", chooser=None, **kwargs):
            super().__init__(*args, **kwargs)
            self.lock = threading.Lock()
            self.found = None
            self.pin = pin.lower()
            self.chooser = chooser
            self.fallback_name = None
            self.skipped = set()

        def device_discovered(self, device):
            if self.found:
                return
            try:
                uuids = [str(u).lower() for u in device._properties.Get("org.bluez.Device1", "UUIDs")]
            except Exception:
                return
            if protocol.SERVICE_UUID not in uuids:
                return
            name = str(device.alias())
            if self.pin:
                if self.pin not in (device.mac_address.lower(), name.lower()):
                    return
            elif self.chooser and not self.chooser.offer(device.mac_address, name):
                if self.chooser.fallback == device.mac_address.upper():
                    self.fallback_name = name
                if device.mac_address not in self.skipped:
                    self.skipped.add(device.mac_address)
                    logger.info("Skipping LED controller %s [%s]: not a saved one (%s mode)",
                                name, device.mac_address, self.chooser.mode)
                return
            self.take(device.mac_address, name)

        def take(self, address, name):
            with self.lock:
                if self.found:
                    return
                self.found = (address, name)
            logger.info("Found LED controller %s [%s]", name, address)
            self.stop()

        def check_fallback(self):
            """Every second: Favourites takes an unsaved controller after waiting for a saved one."""
            if not self.found and self.chooser and self.chooser.fallback_due():
                logger.info("Devices: no saved LED controller found in %d s, taking the first one found",
                            self.chooser.wait_s)
                self.take(self.chooser.fallback, self.fallback_name or self.chooser.fallback)
            return not self.found

    return LedFinder


def find_controller(adapter, pin="", timeout=SEARCH_S):
    """Search for timeout seconds; (address, name) of the controller to use, or None."""
    gatt = _gatt()
    chooser = None if pin else devices.RowerChooser("led")
    manager = _make_manager_class(gatt)(adapter_name=adapter, pin=pin, chooser=chooser)
    btadapters.power_on(adapter)
    manager.start_discovery(service_uuids=[protocol.SERVICE_UUID])
    timer = threading.Timer(timeout, manager.stop)
    timer.daemon = True
    timer.start()
    ticker = devices.Ticker(manager.check_fallback)
    ticker.start()
    manager.run()
    timer.cancel()
    ticker.stop_event.set()
    try:
        manager.stop_discovery()
    except Exception:
        pass
    return manager.found


class LedOutput(threading.Thread):

    def __init__(self, sources, interface, settings, clock=time.time):
        super().__init__(name="LEDs", daemon=True)
        self.sources = sources          # LatestDeques of the rower values, like LiveStatus
        self.interface = interface
        self.look = effects.Look(settings)
        self.session_end = settings.get("session_end", True)
        self.clock = clock
        self.settings_checked = 0
        self.settings_mtime = self._settings_mtime()
        self.pin = os.environ.get("PIROWFLO_LED_DEVICE", "").strip()
        self.stop_event = threading.Event()
        self.events = queue.Queue()
        self.athlete = None
        self.athlete_time = 0
        self.device = None
        self.manager = None
        workout.current.subscribe(self._workout_changed)

    # --- what to show ---

    def _workout_changed(self, state, reason):
        if state == workout.ENDED and self.session_end:
            self.events.put(protocol.EV_SESSION_END)

    def values(self):
        return next((s.latest for s in self.sources if s.latest is not None), None)

    def current_athlete(self, now):
        if self.athlete is None or now - self.athlete_time > ATHLETE_RELOAD_S:
            try:
                self.athlete = athletes.resolve(connstatus.ant_hr_number())
            except Exception as e:
                logger.debug("LEDs: could not read the athletes: %s", e)
                self.athlete = self.athlete or dict(athletes.GUEST)
            self.athlete_time = now
        return self.athlete

    @staticmethod
    def _settings_mtime():
        try:
            return os.path.getmtime(addons.ADDONS_FILE)
        except OSError:
            return None

    def reload_settings(self, now):
        """Take changes from the LEDs tab without a restart."""
        if now - self.settings_checked < SETTINGS_CHECK_S:
            return
        self.settings_checked = now
        mtime = self._settings_mtime()
        if mtime == self.settings_mtime:
            return
        self.settings_mtime = mtime
        settings = addons.leds()
        self.look = effects.Look(settings)
        self.session_end = settings.get("session_end", True)
        logger.info("LEDs: settings changed on the LEDs tab, using them now")

    def packet(self, now):
        self.reload_settings(now)
        values = self.values() if connstatus.input_live() else None
        return self.look.packet(values, self.current_athlete(now), workout.current.state, now)

    # --- the connection ---

    def _wait(self, seconds):
        """Sleep, but wake up for stop(). True if stopped."""
        return self.stop_event.wait(seconds)

    def _rower_busy(self, shared):
        return shared and connstatus.input_info().get("state") in ROWER_BUSY

    def _search(self, adapter):
        found = {}
        finder = threading.Thread(target=btadapters.search, name="LED search",
                                  args=(found, find_controller, adapter, self.pin), daemon=True)
        finder.start()
        while finder.is_alive():
            if self._wait(0.5):
                return None
        if "error" in found:
            logger.warning("Search for the LED controller failed: %s", found["error"])
        return found.get("mac")

    def _connect(self, adapter, address):
        gatt = _gatt()
        self.manager = gatt.DeviceManager(adapter_name=adapter)
        self.device = _make_device_class(gatt)(mac_address=address, manager=self.manager)

        def run():
            self.device.connect()
            self.manager.run()

        threading.Thread(target=run, name="LED connection", daemon=True).start()
        end = time.time() + CONNECT_TIMEOUT_S
        while time.time() < end and not (self.device.ready() or self.device.connection_lost()):
            if self._wait(0.1):
                break
        return self.device.ready()

    def _close(self):
        device, manager = self.device, self.manager
        self.device = self.manager = None
        try:
            if device is not None and device.link_up():
                device.disconnect()
        except Exception as e:
            logger.debug("Disconnecting from the LED controller failed: %s", e)
        if manager is not None:
            manager.stop()

    def _serve(self):
        """Send the looks until the connection is lost or PiRowFlo stops."""
        device = self.device
        device.send(protocol.event(protocol.EV_CONNECTED))
        last, last_time, why, sent, start = None, 0, None, 0, time.time()
        while not self._wait(TICK_S):
            if device.connection_lost() and not device.link_up():
                logger.warning("LEDs: link lost after %d s, %d looks sent, %d write errors, last look %s",
                               time.time() - start, sent, device.write_errors, why)
                return
            while not self.events.empty():
                ev = self.events.get_nowait()
                logger.info("LEDs: event %d", ev)
                device.send(protocol.event(ev))
            now = self.clock()
            packet = self.packet(now)
            if self.look.why != why:
                why = self.look.why
                logger.info("LEDs: look %s (%s)", why, packet.hex())
            if packet != last or now - last_time >= KEEPALIVE_S:
                device.send(packet)
                sent += 1
                last, last_time = packet, now
        # stopping: hand the light back at once instead of after the controller's timeout
        try:
            device.send(protocol.event(protocol.EV_RELEASE))
            time.sleep(0.3)
        except Exception as e:
            logger.debug("LEDs: release not sent: %s", e)

    def run(self):
        try:
            adapter = btadapters.leds_adapter()
            shared = adapter == btadapters.rower_adapter(self.interface)
        except Exception as e:
            logger.error("LEDs: no Bluetooth adapter: %s", e)
            set_status("lost")
            return
        if self.pin:
            mode, wanted = "pinned", [self.pin]
        else:
            chooser = devices.RowerChooser("led")
            mode, wanted = chooser.configured, chooser.wanted
        set_status("searching", adapter=adapter, name=None, address=None, mode=mode, wanted=wanted)
        logger.info("LED add-on on, looking for the LED controller on %s (%s%s)", adapter, mode,
                    ": " + ", ".join(wanted) if wanted else "")
        while not self.stop_event.is_set():
            if self._rower_busy(shared):
                self._wait(1)
                continue
            try:
                set_status("searching", name=None, address=None)
                found = self._search(adapter)
                if self.stop_event.is_set():
                    break
                if not found:
                    self._wait(RETRY_S)
                    continue
                address, name = found
                set_status("connecting", name=name, address=address)
                if not self._connect(adapter, address):
                    logger.warning("Could not connect to the LED controller; trying again in %d s", RETRY_S)
                    set_status("lost")
                    self._close()
                    self._wait(RETRY_S)
                    continue
                set_status("connected")
                self._serve()
            except Exception:  # never stop the rower for the LEDs
                logger.exception("LEDs: error, reconnecting")
            set_status("lost")
            self._close()
            if not self.stop_event.is_set():
                logger.warning("Lost the LED controller; searching again in %d s", RETRY_S)
                self._wait(RETRY_S)
        set_status("off")

    def stop(self, timeout=2):
        self.stop_event.set()
        if self.is_alive():
            self.join(timeout)


def start(sources, interface, settings):
    """Start the LED thread if the add-on is on; returns it (or None)."""
    if not settings.get("enabled"):
        return None
    output = LedOutput(sources, interface, settings)
    output.start()
    return output
