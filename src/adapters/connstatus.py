"""Connection status of PiRowFlo's input and outputs, for the OLED screen and the web page.

The adapters report what they know (searching, connected to which device, data arriving,
ANT+ messages heard); LiveStatus adds snapshot() to /tmp/pirowflo-live.json as
"connections":

    "input": {"kind": "ftms", "state": "connected", "name": "WRX-1234",
              "address": "AA:BB:CC:DD:EE:FF", "port": null, "since": 1797000000.0,
              "drops": 0, "data_age_s": 0.4}
        state: "searching" (looking for the rower), "connecting", "connected", "lost"
        (connection dropped, searching again shortly) or "resting" (SmartRow let go after a
        rest so it can switch itself off). port is set for the S4 (USB).
        data_age_s: seconds since the last message from the rower, null before the first.
    "ble": {"enabled": true, "clients": ["Forerunner 970"]}
        clients: devices connected to PiRowFlo's BLE server, as BlueZ names them.
    "ant": {"enabled": true, "state": "broadcasting", "hr_strap": true, "watch_heard": false}
        ANT+ FE is a broadcast: a watch receives without answering, so there is no "connected".
        watch_heard: a device sent something on the rower channel in the last 30 s (only some
        watches do, so false does not mean no watch listens). hr_strap: an ANT+ heart rate
        strap sent data in the last 30 s.
        Also "hr_mode" (auto / manual / pinned), "hr_number" (ANT+ device number of the
        paired strap, null until known), "hr_maker" (from the strap's manufacturer page) and
        "hr_wanted" (the saved strap PiRowFlo looks for, null with none chosen).
        With an ANT+ rower as input the stick only listens: "enabled": false, "state": "listening".
    "hr": {"source": "ant", "choice": "auto", "strap": {"state": "connected", "id": ..., "name": ...}, "beat": true}
        where the heart rate shown comes from: "rower" (the rower's own), "ant" (ANT+ strap) or
        null (none now); choice: Auto / Rower / ANT+ strap from the Devices tab.
    "rower_mode": {"mode": "fav", "wanted": ["My tablet"]}
        how the rower is picked (see devices.py) and the saved rowers it looks for.
    "seen": [{"kind": "ftms", "name": "Android Tablet", "address": "5A:..", "rssi": -63,
              "changing": true, "age_s": 4.0}]
        rowers found during this run's Bluetooth searches, so the web page can offer to save
        them. Newest first. changing: the address changes (phone or tablet), so it is listed
        and saved by name.
"""

import logging
import threading
import time

logger = logging.getLogger(__name__)

HEARD_S = 30          # how long an ANT+ message counts as recent
BLE_POLL_S = 3        # how often the BLE clients are read from BlueZ

_lock = threading.Lock()
_input = {"kind": None, "state": "searching", "name": None, "address": None, "port": None,
          "since": time.time(), "drops": 0}
_last_data = None
_ant = {"state": "starting", "hr_time": None, "watch_time": None, "hr_mode": "auto",
        "hr_number": None, "hr_maker": None, "hr_wanted": None}
_ant_last = None      # when the last distance left the ANT+ stick, once the rower stands still
_rower_mode = {"mode": "auto", "wanted": []}
_ble_hr = {"state": "off", "id": None, "name": None, "address": None, "changing": False, "wanted": None, "time": None}   # a Bluetooth strap (hrstrap.py)
_hr = {"source": None, "choice": "auto"}   # where the heart rate comes from now: "rower", "ant" or None
_seen = {}            # address (or kind+name) -> {"kind", "name", "address", "rssi", "changing", "time"}
SEEN_MAX = 20


def set_input(state, **info):
    """Report the input state; info may set name, address and port."""
    global _last_data
    with _lock:
        if state == "lost" and _input["state"] == "connected":
            _input["drops"] += 1
        if state != _input["state"]:
            _input["since"] = time.time()
            logger.info("Input %s%s", state, " (%s)" % (info.get("name") or info.get("address")
                                                        or info.get("port")) if info else "")
        if state in ("searching", "lost"):
            _last_data = None
        _input["state"] = state
        _input.update(info)


def input_info():
    """A copy of what is known about the input (kind, name, address, port)."""
    with _lock:
        return dict(_input)


def address_changing(address):
    """Whether the search saw this address as a changing one (phone or tablet); None if unknown."""
    if not address:
        return None
    with _lock:
        for d in _seen.values():
            if d["address"] == str(address).upper():
                return d.get("changing")
    return None


def input_live():
    """True once the connected rower has sent data. Before that the adapters hand out
    placeholder zeros, not the rower's totals."""
    with _lock:
        return _input["state"] == "connected" and _last_data is not None


def input_data():
    """Call on every message from the rower."""
    global _last_data
    _last_data = time.time()


def ant_state(state):
    with _lock:
        _ant["state"] = state


def ant_heard(hr=False, watch=False):
    now = time.time()
    with _lock:
        if hr:
            _ant["hr_time"] = now
        if watch:
            if not _ant["watch_time"] or now - _ant["watch_time"] > HEARD_S:
                logger.info("ANT+: a device sent a message on the rower channel")
            _ant["watch_time"] = now


def ant_last(result):
    """Report when the last distance left the ANT+ stick (ant/distancelog.py); None: rowing on."""
    global _ant_last
    _ant_last = result


def ant_last_distance():
    return _ant_last


def ant_hr(**info):
    """Report the heart rate channel: hr_mode, hr_number, hr_maker, hr_wanted."""
    with _lock:
        if info.get("hr_number") and info["hr_number"] != _ant["hr_number"]:
            logger.info("ANT+ heart rate strap #%d paired", info["hr_number"])
        _ant.update(info)


def ant_strap():
    """The heart rate strap: hr_mode, hr_number (None until paired) and hr_maker."""
    with _lock:
        return {k: _ant[k] for k in ("hr_mode", "hr_number", "hr_maker")}


def ble_strap(**info):
    """Report the Bluetooth heart rate strap: state ("off", "searching", "connecting", "connected", "lost"), id (as
    in devices.json), name, address, changing (the address does) and wanted (the chosen one)."""
    with _lock:
        _ble_hr.update(info)


def ble_strap_address():
    with _lock:
        return _ble_hr["address"]


def ble_beat():
    """Call on every heart rate from the Bluetooth strap."""
    with _lock:
        _ble_hr["time"] = time.time()


def ble_strap_used():
    """The Bluetooth strap whose heart rate is used now, or None; the ANT+ one waits as long."""
    with _lock:
        return dict(_ble_hr) if _ble_hr["state"] == "connected" and _recent(_ble_hr["time"], time.time()) else None


def has_heart_rate():
    """An ANT+ strap is heard, or the rower sends the heart rate."""
    with _lock:
        return _recent(_ant["hr_time"], time.time()) or _hr["source"] == "rower"


def strap_key():
    """The strap that is used, as an athlete has it: its ANT+ number, or the id of a Bluetooth one. None without."""
    ble = ble_strap_used()
    with _lock:
        return ble["id"] if ble else _ant["hr_number"]


def hr_source(source, choice=None):
    """The input adapters: which heart rate is used ("rower", "ant" or None), and the choice
    from the Devices tab."""
    with _lock:
        _hr["source"] = source
        if choice:
            _hr["choice"] = choice


def rower_mode(mode, wanted=()):
    with _lock:
        _rower_mode["mode"] = mode
        _rower_mode["wanted"] = list(wanted)


def seen(kind, name, address, rssi=None, address_type=None):
    """A rower found by a Bluetooth search (whether or not it was taken).

    A rower whose address changes (phone or tablet, see devices.changing_address) is listed
    once under its name, with the address it used last."""
    from adapters import devices
    if not address:
        return
    changing = devices.changing_address(address, address_type) and bool(name)
    key = (kind, "name", name) if changing else address.upper()
    with _lock:
        _seen[key] = {"kind": kind, "name": name, "address": address.upper(),
                      "rssi": int(rssi) if rssi is not None else None,
                      "changing": changing, "time": time.time()}
        if len(_seen) > SEEN_MAX:
            del _seen[min(_seen, key=lambda a: _seen[a]["time"])]


def _recent(t, now):
    return bool(t) and now - t < HEARD_S


_apps = []        # what BleClients read last


class BleClients:
    """Names of the devices connected to the BLE server, read from BlueZ every few seconds."""

    def __init__(self, adapter=None, poll_s=BLE_POLL_S):
        self.adapter = adapter
        self.poll_s = poll_s
        self.names = []
        self.next_poll = 0
        self.errors = 0

    def get(self, exclude=()):
        global _apps
        now = time.time()
        if now >= self.next_poll:
            self.next_poll = now + self.poll_s
            try:
                self.names = connected_devices(self.adapter, exclude)
            except Exception as e:  # no D-Bus/BlueZ: show no clients rather than fail
                self.errors += 1
                if self.errors <= 3:
                    logger.warning("Could not read the BLE clients: %s", e)
                self.names = []
            _apps = list(self.names)
        return self.names


def apps():
    """Names of the apps and watches connected over Bluetooth now, for the training (recorder.py)."""
    return list(_apps)


def connected_devices(adapter, exclude=()):
    """Names of the devices BlueZ shows as connected to the adapter (e.g. "hci0")."""
    import dbus
    bus = dbus.SystemBus()
    manager = dbus.Interface(bus.get_object("org.bluez", "/"), "org.freedesktop.DBus.ObjectManager")
    prefix = "/org/bluez/%s/" % adapter if adapter else "/org/bluez/"
    exclude = {a.lower() for a in exclude if a}
    names = []
    for path, interfaces in manager.GetManagedObjects().items():
        device = interfaces.get("org.bluez.Device1")
        if not device or not str(path).startswith(prefix) or not device.get("Connected"):
            continue
        address = str(device.get("Address", ""))
        if address.lower() in exclude:
            continue  # our own connection to the rower (with only one radio)
        names.append(str(device.get("Alias") or device.get("Name") or address))
    return sorted(names)


def snapshot(kind, ble_enabled, ant_enabled, ble_clients=None, ours=()):
    """ours: addresses PiRowFlo connected to itself, besides the rower; they are no apps."""
    now = time.time()
    with _lock:
        inp = dict(_input)
        ant = dict(_ant)
        mode = dict(_rower_mode)
        hr = dict(_hr, strap={k: v for k, v in _ble_hr.items() if k != "time"}, beat=_recent(_ble_hr["time"], now))
        found = [dict(d) for d in _seen.values()]
    inp["kind"] = kind
    inp["data_age_s"] = round(now - _last_data, 1) if _last_data else None
    clients = []
    if ble_enabled and ble_clients is not None:
        clients = ble_clients.get(exclude=[inp.get("address"), *ours])
    return {
        "input": inp,
        "ble": {"enabled": ble_enabled, "clients": clients},
        "ant": {"enabled": ant_enabled, "state": ant["state"] if ant_enabled or kind == "fec" else "off",
                "hr_strap": _recent(ant["hr_time"], now),
                "watch_heard": _recent(ant["watch_time"], now),
                "hr_mode": ant["hr_mode"], "hr_number": ant["hr_number"],
                "hr_maker": ant["hr_maker"], "hr_wanted": ant["hr_wanted"]},
        "rower_mode": mode,
        "hr": dict(hr),
        "seen": [{k: v for k, v in d.items() if k != "time"} | {"age_s": round(now - d["time"], 1)}
                 for d in sorted(found, key=lambda d: -d["time"])],
    }
