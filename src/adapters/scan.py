"""Scan for rowers (Bluetooth) and heart rate straps (ANT+) from the web page.

Only while PiRowFlo is stopped: the rower program needs the Bluetooth adapter and the ANT+
stick for itself. Each scan takes a few seconds and returns a list of devices that the
web page offers to save (see devices.py).

Bluetooth: BlueZ discovery over D-Bus, no main loop needed: discovery runs for SCAN_S, then
the devices BlueZ saw with a signal (RSSI) are read. FTMS rowers are recognised by the FTMS
service (0x1826, machine type rower), SmartRow pulleys by their name ("SmartRow...") or, when
BlueZ has no name for them yet, by their service 0x1234 or manufacturer id 0x1234 in the
advertisement. Every device heard is logged, so a scan that finds nothing can be checked in the
web page's log card or with `journalctl -u pirowflo-web`. A rower with a changing (private)
address, like a tablet rebroadcasting FTMS, is listed once per name (see devices.py).

LED controllers (LED add-on) are recognised by their own service in the advertisement; they are
scanned with the radio the LED add-on uses (btadapters.leds_adapter()).

ANT+: the stick's continuous scan mode with the channel id in each message (extended
messages), so every heart rate strap in range shows up with its device number, not just the
first one as on a normal channel.
"""

import logging
import struct
import time

from adapters import devices

logger = logging.getLogger(__name__)

SCAN_S = 30
LED_SCAN_S = 30
LED_SERVICE_UUID = "5fc36514-a2a1-4fd5-a240-43b399e31348"   # adapters/leds/protocol.py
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
    """"sr", "ftms", "led" or None for a Bluetooth device."""
    from adapters.ftms.rowerdata import is_rower
    if LED_SERVICE_UUID in uuids:
        return "led"
    if name.startswith("SmartRow") or SMARTROW_SERVICE_UUID in uuids \
            or SMARTROW_COMPANY_ID in [int(k) for k in (manufacturer_data or {})]:
        return "sr"
    if FTMS_SERVICE_UUID in uuids and name != OWN_NAME:
        data = next((bytes(v) for k, v in service_data.items() if str(k).lower() == FTMS_SERVICE_UUID), None)
        if is_rower(data):
            return "ftms"
    return None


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


def scan_bluetooth(seconds=SCAN_S, adapter=None, kinds=("sr", "ftms")):
    """adapter: one adapter name or a list of them, scanned at the same time."""
    import dbus
    from adapters import btadapters
    adapters = [adapter] if isinstance(adapter, str) else list(adapter or [btadapters.ftms_adapter()])
    bus = dbus.SystemBus()
    if release_rowers(bus):
        time.sleep(1)  # give the pulley a moment to advertise again
    manager = dbus.Interface(bus.get_object("org.bluez", "/"), "org.freedesktop.DBus.ObjectManager")
    local = {str(p["org.bluez.Adapter1"]["Address"]).upper()
             for p in manager.GetManagedObjects().values() if "org.bluez.Adapter1" in p}
    started = []
    for name in adapters:
        try:
            ad = dbus.Interface(bus.get_object("org.bluez", "/org/bluez/" + name), "org.bluez.Adapter1")
            btadapters.power_on(name)
            try:
                ad.SetDiscoveryFilter({"Transport": "le", "DuplicateData": dbus.Boolean(False)})
            except dbus.exceptions.DBusException as e:
                logger.info("Scan: no discovery filter on %s: %s", name, e)
            ad.StartDiscovery()
            started.append((name, ad))
        except (dbus.exceptions.DBusException, btadapters.AdapterError) as e:
            if len(adapters) == 1:
                raise
            logger.warning("Scan: %s not used: %s", name, e)
    if not started:
        raise RuntimeError("no Bluetooth adapter could scan")
    logger.info("Scan: Bluetooth on %s for %d s", " + ".join(n for n, _ in started), seconds)
    try:
        time.sleep(seconds)
        objects = manager.GetManagedObjects()
    finally:
        for _name, ad in started:
            try:
                ad.StopDiscovery()
            except dbus.exceptions.DBusException:
                pass
    paths = {"/org/bluez/" + n + "/": n for n, _ in started}
    found, heard, cached = [], 0, 0
    for obj_path, interfaces in objects.items():
        dev = interfaces.get("org.bluez.Device1")
        radio = next((n for prefix, n in paths.items() if str(obj_path).startswith(prefix)), None)
        if not dev or not radio:
            continue
        address = str(dev.get("Address", "")).upper()
        name = str(dev.get("Name") or dev.get("Alias") or address)
        uuids = [str(u).lower() for u in dev.get("UUIDs", [])]
        manufacturer = dev.get("ManufacturerData", {})
        kind = classify(name, uuids, dev.get("ServiceData", {}), manufacturer)
        if "RSSI" not in dev:
            # cached from earlier and not heard in this scan (out of range, asleep, or
            # connected to another phone or tablet: then it stops advertising)
            cached += 1
            if kind:
                logger.info("Scan: %s %s [%s] is known but was not heard now: is it awake and "
                            "not connected to an app?", kind, name, address)
            continue
        heard += 1
        logger.info("Scan: %sheard %s [%s] %s dBm%s%s", radio + " " if len(started) > 1 else "",
                    name, address, int(dev["RSSI"]),
                    " services " + ",".join(u[4:8] for u in uuids) if uuids else "",
                    " -> " + kind if kind else "")
        if kind in kinds and address not in local:
            address_type = str(dev.get("AddressType", "")) or None
            found.append({"kind": kind, "name": name, "address": address, "rssi": int(dev["RSSI"]),
                          "radio": radio,
                          "changing": devices.changing_address(address, address_type)
                          and name != address})
    found = one_per_name(merge_radios(found))
    logger.info("Scan: %d devices heard (%d more known but silent), %d %s", heard, cached, len(found),
                "LED controllers" if kinds == ("led",) else "rowers")
    return found  # (a released rower is heard again by now)


def merge_radios(found):
    """One entry per device when several radios heard it: the strongest signal, and in
    "radios" the signal each radio got, e.g. {"hci0": -82, "hci2": -61}."""
    out = {}
    for d in sorted(found, key=lambda d: -d["rssi"]):
        key = (d["kind"], d["address"])
        if key in out:
            out[key]["radios"][d["radio"]] = d["rssi"]
        else:
            out[key] = dict(d, radios={d["radio"]: d["rssi"]})
    return list(out.values())


def scan_leds(seconds=LED_SCAN_S):
    """LED controllers (LED add-on) nearby, on every radio at once: shows which radio hears the
    controller best (the web page doesn't see the rower program's PIROWFLO_LED_ADAPTER)."""
    from adapters import btadapters
    return scan_bluetooth(seconds, btadapters._adapters() or ["hci0"], kinds=("led",))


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


def _scan_mode(dongle, seconds, straps):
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
    no_id = 0
    end = time.time() + seconds
    while time.time() < end:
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
        if not straps and time.time() > end - seconds + SCAN_MODE_TRY_S:
            break   # nothing with a device id: let the normal channel try
        time.sleep(0.05)
    return no_id


def _pair_mode(dongle, seconds, straps):
    """A normal heart rate channel open for any strap (like a session does): finds the
    strap the stick pairs with first, and asks the stick for its number."""
    ch = dongle.channel_HRM_s
    dongle.SlaveHRM_ChannelConfig(0)
    number, asked = None, 0.0
    bpm, maker = 0, None
    heard = {}   # message id -> count, for the log: does the stick answer at all?
    end = time.time() + seconds
    while time.time() < end:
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


def scan_ant(seconds=SCAN_S):
    from adapters.ant import antdongle as ant
    dongle = ant.clsAntDongle()
    if not dongle.OK:
        raise RuntimeError("ANT+ stick not ready: %s" % dongle.Message)
    straps = {}
    started = time.time()
    try:
        dongle.Calibrate()
        logger.info("Scan: ANT+ for %d s", seconds)
        no_id = _scan_mode(dongle, seconds, straps)
        if not straps:
            logger.info("Scan: ANT+ scan mode found no strap (%d broadcasts without a device id), "
                        "listening on a normal heart rate channel", no_id)
            dongle.Calibrate()
            _pair_mode(dongle, max(5, seconds - (time.time() - started)), straps)
        logger.info("Scan: ANT+ found %d strap(s)", len(straps))
    finally:
        try:
            dongle.ResetDongle()
            import usb.util
            usb.util.dispose_resources(dongle.devAntDongle)
        except Exception as e:  # the stick is freed when the process ends anyway
            logger.debug("Scan: releasing the ANT+ stick: %s", e)
    for s in straps.values():
        s["name"] = (s["maker"] + " " if s["maker"] else "") + "HR strap #%d" % s["ant_number"]
    return sorted(straps.values(), key=lambda s: -(s["rssi"] if s["rssi"] is not None else -999))
