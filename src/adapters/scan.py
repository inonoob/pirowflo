"""Scan for rowers (Bluetooth) and heart rate straps (ANT+) from the web page.

Only while PiRowFlo is stopped: the rower program needs the Bluetooth adapter and the ANT+
stick for itself. Each scan takes a few seconds and returns a list of devices that the
web page offers to save (see devices.py).

A scan can be cancelled (stop, a threading.Event) and tells what it has found so far (heard, a
function that gets the list), so the page shows a device at once and not after 30 s.

Bluetooth: BlueZ discovery over D-Bus, no main loop needed: discovery runs for SCAN_S and the
devices BlueZ saw with a signal (RSSI) are read, every LOOK_S and at the end. FTMS rowers are recognised by the FTMS
service (0x1826, machine type rower) or, without it, by a known rower name (ftms/rowernames.py),
a PM5 by its own service or its name (pm5/), SmartRow pulleys by their name ("SmartRow...") or, when
BlueZ has no name for them yet, by their service 0x1234 or manufacturer id 0x1234 in the
advertisement. Every device heard is logged, so a scan that finds nothing can be checked in the
web page's log card or with `journalctl -u pirowflo-web`. A rower with a changing (private)
address, like a tablet rebroadcasting FTMS, is listed once per name (see devices.py).

ANT+: the stick's continuous scan mode with the channel id in each message (extended
messages), so every heart rate strap in range shows up with its device number, not just the
first one as on a normal channel.
"""

import logging
import struct
import threading
import time

from adapters import devices

logger = logging.getLogger(__name__)

SCAN_S = 30
LOOK_S = 2                  # how often a running scan looks at what it has found
HR_SERVICE_UUID = "0000180d-0000-1000-8000-00805f9b34fb"      # hrstrap.py
FTMS_SERVICE_UUID = "00001826-0000-1000-8000-00805f9b34fb"
SMARTROW_SERVICE_UUID = "00001234-0000-1000-8000-00805f9b34fb"
SMARTROW_COMPANY_ID = 0x1234
OWN_NAME = "PiRowFlo"
HR_DEVICE_TYPE = 120
HR_MAKERS = {1: "Garmin", 15: "Garmin", 23: "Suunto", 32: "Wahoo", 123: "Polar"}

# ANT message ids not in antdongle.py
MSG_LIB_CONFIG = 0x6E
MSG_OPEN_RX_SCAN = 0x5B
EXT_CHANNEL_ID = 0x80
EXT_RSSI = 0x40


# --- Bluetooth ------------------------------------------------------------------------------

def classify(name, uuids, service_data, manufacturer_data=None):
    """"sr", "ftms", "pmble" (a PM5's own service), "hr" (a strap) or None for a Bluetooth device."""
    from adapters.ftms.rowerdata import is_rower
    from adapters.ftms.rowernames import is_known_rower, is_pulley_name
    from adapters.pm5 import BASE_SERVICE_UUID, is_pm5
    if is_pulley_name(name):
        return "sr"
    # The SmartRow handle is an FTMS rower, not a pulley.
    if FTMS_SERVICE_UUID not in uuids and not is_known_rower(name) and (
            SMARTROW_SERVICE_UUID in uuids
            or SMARTROW_COMPANY_ID in [int(k) for k in (manufacturer_data or {})]):
        return "sr"
    if is_pm5(name, uuids) and (BASE_SERVICE_UUID in uuids or FTMS_SERVICE_UUID not in uuids):
        return "pmble"
    if FTMS_SERVICE_UUID in uuids and name != OWN_NAME:
        data = next((bytes(v) for k, v in service_data.items() if str(k).lower() == FTMS_SERVICE_UUID), None)
        return "ftms" if is_rower(data) else None
    if is_known_rower(name):
        return "ftms"
    return "hr" if HR_SERVICE_UUID in uuids and name != OWN_NAME else None


def release_rowers(bus=None):
    """Disconnect SmartRow pulleys and FTMS rowers that BlueZ is still connected to.

    The Bluetooth connection belongs to bluetoothd, not to PiRowFlo: when PiRowFlo stops, the
    Pi stayed connected to the pulley, which then no longer advertises. A scan could not find it
    and the SmartRow app could not connect to it. Returns the names that were released."""
    import dbus
    bus = bus or dbus.SystemBus()
    manager = dbus.Interface(bus.get_object("org.bluez", "/"), "org.freedesktop.DBus.ObjectManager")
    released = []
    for obj_path, interfaces in manager.GetManagedObjects().items():
        dev = interfaces.get("org.bluez.Device1")
        if not dev or not dev.get("Connected"):
            continue
        name = str(dev.get("Name") or dev.get("Alias") or dev.get("Address", ""))
        uuids = [str(u).lower() for u in dev.get("UUIDs", [])]
        if not classify(name, uuids, dev.get("ServiceData", {}), dev.get("ManufacturerData", {})):
            continue
        try:
            dbus.Interface(bus.get_object("org.bluez", obj_path), "org.bluez.Device1").Disconnect(timeout=5)
            logger.info("Disconnected %s [%s], still connected from the last run", name, dev.get("Address"))
            released.append(name)
        except dbus.exceptions.DBusException as e:
            logger.warning("Could not disconnect %s: %s", name, e)
    return released


def _wait(seconds, stop):
    """Sleep, or less when the scan is cancelled. Returns whether it was."""
    if stop:
        return stop.wait(seconds)
    time.sleep(seconds)
    return False


def scan_bluetooth(seconds=SCAN_S, adapter=None, kinds=("sr", "ftms", "pmble"), stop=None, heard=None):
    import dbus
    from adapters import btadapters
    adapter = adapter or btadapters.ftms_adapter()
    bus = dbus.SystemBus()
    if release_rowers(bus):
        _wait(1, stop)  # give the pulley a moment to advertise again
    path = "/org/bluez/" + adapter
    ad = dbus.Interface(bus.get_object("org.bluez", path), "org.bluez.Adapter1")
    manager = dbus.Interface(bus.get_object("org.bluez", "/"), "org.freedesktop.DBus.ObjectManager")
    local = {str(p["org.bluez.Adapter1"]["Address"]).upper()
             for p in manager.GetManagedObjects().values() if "org.bluez.Adapter1" in p}
    btadapters.power_on(adapter)
    try:
        ad.SetDiscoveryFilter({"Transport": "le", "DuplicateData": dbus.Boolean(False)})
    except dbus.exceptions.DBusException as e:
        logger.info("Scan: no discovery filter: %s", e)
    logger.info("Scan: Bluetooth on %s for %d s", adapter, seconds)
    ad.StartDiscovery()
    end, last = time.time() + seconds, None
    try:
        while not _wait(max(0, min(LOOK_S if heard else seconds, end - time.time())), stop) and time.time() < end:
            now = _found(manager.GetManagedObjects(), path, kinds, local) if heard else last
            if now != last:
                heard(now)
                last = now
        objects = manager.GetManagedObjects()
    finally:
        try:
            ad.StopDiscovery()
        except dbus.exceptions.DBusException:
            pass
    return _found(objects, path, kinds, local, log=True)  # (a released rower is heard again by now)


def _found(objects, path, kinds, local, log=False):
    """The rowers or straps (kinds) among the devices BlueZ knows and has heard in this scan. log: write down
    every device, for a scan that found nothing."""
    found, heard, cached = [], 0, 0
    for obj_path, interfaces in objects.items():
        dev = interfaces.get("org.bluez.Device1")
        if not dev or not str(obj_path).startswith(path + "/"):
            continue
        address = str(dev.get("Address", "")).upper()
        name = str(dev.get("Name") or dev.get("Alias") or address)
        uuids = [str(u).lower() for u in dev.get("UUIDs", [])]
        kind = classify(name, uuids, dev.get("ServiceData", {}), dev.get("ManufacturerData", {}))
        if "RSSI" not in dev:
            # cached from earlier and not heard in this scan (out of range, asleep, or
            # connected to another phone or tablet: then it stops advertising)
            cached += 1
            if kind and log:
                logger.info("Scan: %s %s [%s] is known but was not heard now: is it awake and "
                            "not connected to an app?", kind, name, address)
            continue
        heard += 1
        if log:
            logger.info("Scan: heard %s [%s] %s dBm%s%s", name, address, int(dev["RSSI"]),
                        " services " + ",".join(u[4:8] for u in uuids) if uuids else "",
                        " -> " + kind if kind else "")
        if kind in kinds and address not in local:
            address_type = str(dev.get("AddressType", "")) or None
            found.append({"kind": kind, "name": name, "address": address, "rssi": int(dev["RSSI"]),
                          "changing": devices.changing_address(address, address_type)
                          and name != address})
    found = one_per_name(found)
    if log:
        logger.info("Scan: %d devices heard (%d more known but silent), %d %s", heard, cached, len(found),
                    "heart rate straps" if kinds == ("hr",) else "rowers")
    return found


def one_per_name(found):
    """Strongest first, and a rower whose address changes (a tablet rebroadcasting, often under
    two addresses at once) only once per name: it is saved and found by its name anyway."""
    out, names = [], set()
    for d in sorted(found, key=lambda d: -d["rssi"]):
        if d.get("changing"):
            if (d["kind"], d["name"]) in names:
                continue
            names.add((d["kind"], d["name"]))
        out.append(d)
    return out


# --- ANT+ -----------------------------------------------------------------------------------

def parse_scan_message(info):
    """(device number, device type, heart rate page bytes, rssi) of a scan mode broadcast.

    info: channel, 8 data bytes, flag byte, then the extended data the flag announces
    (channel id: number 2 bytes, type, transmission type; rssi: measurement type, rssi,
    threshold). None if the message carries no channel id.
    """
    if len(info) < 14 or not info[9] & EXT_CHANNEL_ID:
        return None
    number, dev_type, _trans = struct.unpack("<HBB", bytes(info[10:14]))
    rssi = None
    if info[9] & EXT_RSSI and len(info) >= 17:
        rssi = struct.unpack("<b", bytes(info[15:16]))[0]
    return number, dev_type & 0x7F, bytes(info[1:9]), rssi


SCAN_MODE_TRY_S = 10   # no strap with a device id in this time: the stick may not do scan mode


def _new_strap(straps, number):
    return straps.setdefault(number, {"kind": "hr", "ant_number": number, "maker": None,
                                      "rssi": None, "bpm": 0})


def _named(straps):
    """The straps with a name, the strongest signal first."""
    out = [dict(s, name=(s["maker"] + " " if s["maker"] else "") + "HR strap #%d" % s["ant_number"])
           for s in straps.values()]
    return sorted(out, key=lambda s: -(s["rssi"] if s["rssi"] is not None else -999))


def _scan_mode(dongle, seconds, straps, stop=None, heard=None):
    """Continuous scan mode: every strap in range, with its signal strength.

    Returns how many broadcasts came without a device id (clone sticks often ignore the
    extended data setting, then nothing can be listed this way).
    """
    ch = 0
    dongle.Write([
        dongle.msg42_AssignChannel(ch, dongle.ChannelType_BidirectionalReceive, NetworkNumber=0x00),
        dongle.msg51_ChannelID(ch, 0, 0, 0),   # any device, any type
        dongle.msg45_ChannelRfFrequency(ch, dongle.RfFrequency_2457Mhz),
        dongle.ComposeMessage(MSG_LIB_CONFIG, struct.pack("<BB", 0, EXT_CHANNEL_ID | EXT_RSSI)),
        dongle.ComposeMessage(MSG_OPEN_RX_SCAN, struct.pack("<B", 0)),
    ])
    no_id, known = 0, 0
    end = time.time() + seconds
    while time.time() < end and not (stop and stop.is_set()):
        for msg in dongle.Read(False):
            _s, _l, msg_id, info, _c, _r, _ch, _page = dongle.DecomposeMessage(msg)
            if msg_id != dongle.msgID_BroadcastData:
                continue
            parsed = parse_scan_message(info)
            if not parsed:
                no_id += 1
                continue
            if parsed[1] != HR_DEVICE_TYPE or not parsed[0]:
                continue
            number, _type, data, rssi = parsed
            s = _new_strap(straps, number)
            s["bpm"] = data[7]
            if rssi is not None:
                s["rssi"] = rssi
            if data[0] & 0x7F == 2:
                s["maker"] = HR_MAKERS.get(data[1], "maker %d" % data[1])
        if heard and len(straps) != known:
            known = len(straps)
            heard(_named(straps))
        if not straps and time.time() > end - seconds + SCAN_MODE_TRY_S:
            break   # nothing with a device id: let the normal channel try
        time.sleep(0.05)
    return no_id


def _pair_mode(dongle, seconds, straps, stop=None):
    """A normal heart rate channel open for any strap (like a session does): finds the
    strap the stick pairs with first, and asks the stick for its number."""
    ch = dongle.channel_HRM_s
    dongle.SlaveHRM_ChannelConfig(0)
    number, asked = None, 0.0
    bpm, maker = 0, None
    heard = {}   # message id -> count, for the log: does the stick answer at all?
    end = time.time() + seconds
    while time.time() < end and not (stop and stop.is_set()):
        for msg in dongle.Read(False):
            _s, _l, msg_id, info, _c, _r, channel, _page = dongle.DecomposeMessage(msg)
            heard["0x%02X" % msg_id] = heard.get("0x%02X" % msg_id, 0) + 1
            if channel != ch:
                continue
            if msg_id == dongle.msgID_ChannelID and len(info) >= 5:
                n = struct.unpack("<H", bytes(info[1:3]))[0]
                if n and number is None:
                    number = n
                    logger.info("Scan: ANT+ paired with heart rate strap #%d", n)
            elif msg_id == dongle.msgID_BroadcastData and len(info) >= 9:
                bpm = info[8]
                if info[1] & 0x7F == 2:
                    maker = HR_MAKERS.get(info[2], "maker %d" % info[2])
                if number is None and time.time() - asked > 2:
                    asked = time.time()
                    dongle.Write([dongle.msg4D_RequestMessage(ch, dongle.msgID_ChannelID)], False, False)
        if number:
            s = _new_strap(straps, number)
            s["bpm"], s["maker"] = bpm, maker or s["maker"]
            if maker:
                break   # number, beat and maker known: done
        time.sleep(0.05)
    logger.info("Scan: ANT+ stick messages on the heart rate channel: %s",
                ", ".join("%s x%d" % kv for kv in sorted(heard.items())) or "none")


def scan_straps(stop=None, heard=None, ant=None, bluetooth=None):
    """Heart rate straps over ANT+ and Bluetooth, both at the same time. Fails only when neither can be scanned."""
    from adapters import btadapters
    found, errors, lock = {"ant": [], "bt": []}, [], threading.Lock()

    def both():
        return sorted(found["ant"] + found["bt"], key=lambda s: -(s["rssi"] if s["rssi"] is not None else -999))

    def run(what, scan):
        def now(some):
            with lock:
                found[what] = some
                if heard:
                    heard(both())
        try:
            result = scan(stop=stop, heard=now)
            with lock:
                found[what] = result
        except Exception as e:
            logger.warning("Scan: no straps over %s: %s", {"ant": "ANT+", "bt": "Bluetooth"}[what], e)
            errors.append(e)

    ant = ant or scan_ant
    bluetooth = bluetooth or (lambda stop, heard: scan_bluetooth(adapter=btadapters.hr_adapter(), kinds=("hr",), stop=stop, heard=heard))
    threads = [threading.Thread(target=run, args=a, daemon=True) for a in (("ant", ant), ("bt", bluetooth))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if len(errors) == 2:
        raise RuntimeError("; ".join(str(e) for e in errors))
    return both()


def scan_ant(seconds=SCAN_S, stop=None, heard=None):
    from adapters.ant import antdongle as ant
    dongle = ant.clsAntDongle()
    if not dongle.OK:
        raise RuntimeError("ANT+ stick not ready: %s" % dongle.Message)
    straps = {}
    started = time.time()
    try:
        dongle.Calibrate()
        logger.info("Scan: ANT+ for %d s", seconds)
        no_id = _scan_mode(dongle, seconds, straps, stop, heard)
        if not straps and not (stop and stop.is_set()):
            logger.info("Scan: ANT+ scan mode found no strap (%d broadcasts without a device id), "
                        "listening on a normal heart rate channel", no_id)
            dongle.Calibrate()
            _pair_mode(dongle, max(5, seconds - (time.time() - started)), straps, stop)
        logger.info("Scan: ANT+ found %d strap(s)", len(straps))
    finally:
        try:
            dongle.ResetDongle()
            import usb.util
            usb.util.dispose_resources(dongle.devAntDongle)
        except Exception as e:  # the stick is freed when the process ends anyway
            logger.debug("Scan: releasing the ANT+ stick: %s", e)
    return _named(straps)
