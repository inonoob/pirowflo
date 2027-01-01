"""Tests for adapters/devices.py and the ANT+ heart rate channel choice.

Run with: python src/testing/test_devices.py (or pytest).
"""

import os
import struct
import sys
import tempfile
import types

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from adapters import connstatus, devices  # noqa: E402

A = "AA:BB:CC:DD:EE:01"
B = "AA:BB:CC:DD:EE:02"
C = "AA:BB:CC:DD:EE:03"


def tmpfile():
    return os.path.join(tempfile.mkdtemp(), "devices.json")


def test_missing_or_broken_file_is_empty():
    path = tmpfile()
    assert devices.load(path) == devices.empty()
    with open(path, "w") as f:
        f.write("{not json")
    assert devices.load(path) == devices.empty()


def test_save_rename_default_remove():
    path = tmpfile()
    devices.add("ftms", A.lower(), name="Android Tablet", path=path)
    data = devices.add("ftms", B, name="WRX", path=path)
    first, second = data["saved"]
    assert first["address"] == A and first["default"] and not second["default"]
    assert devices.add("ftms", A, path=path)["saved"] == data["saved"]  # no duplicate
    data = devices.rename(first["id"], "  My tablet\n", path=path)
    assert data["saved"][0]["nick"] == "My tablet"
    data = devices.rename(first["id"], "", path=path)
    assert data["saved"][0]["nick"] == "Android Tablet"  # empty name -> device name
    data = devices._change(lambda data: [d.update(default=d["id"] == second["id"]) for d in data["saved"]], path)
    assert [d["default"] for d in data["saved"]] == [False, True]
    data = devices.remove(second["id"], path=path)
    assert len(data["saved"]) == 1 and data["saved"][0]["default"]  # default moves on
    devices.add("hr", ant_number=12345, path=path)
    assert [d["kind"] for d in devices.remove("hr-12345", path=path)["saved"]] == ["ftms"]


def test_one_default_per_kind():
    path = tmpfile()
    devices.add("ftms", A, path=path)
    data = devices.add("hr", ant_number=12345, path=path)
    assert all(d["default"] for d in data["saved"])
    assert data["saved"][1]["name"] == "HR strap #12345"


def test_bad_input():
    path = tmpfile()
    for args in (("ftms", "nope"), ("hr", None, 0), ("hr", None, 70000), ("bike", A)):
        try:
            devices.add(*args, path=path)
        except (ValueError, TypeError):
            continue
        raise AssertionError(args)
    try:
        devices.choose("rower", None, path=path)
        raise AssertionError("the rower is chosen in maintenance.json")
    except ValueError:
        pass
    try:
        devices.rename("ftms-000000000000", "x", path=path)
        raise AssertionError("unknown id accepted")
    except ValueError:
        pass


def store(mode, *saved):
    data = devices.empty()
    data["modes"] = {"rower": mode, "hr": mode}
    for i, (kind, value) in enumerate(saved):
        d = devices.make_device(kind, value if kind != "hr" else None, value if kind == "hr" else None)
        d["default"] = i == 0 or kind == "hr"
        data["saved"].append(d)
    return devices._clean(data)


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_chooser_auto_takes_first():
    ch = devices.RowerChooser("ftms", store("auto", ("ftms", A)))
    assert ch.offer(C)


def test_chooser_favourites():
    clock = Clock()
    ch = devices.RowerChooser("ftms", store("fav", ("ftms", A), ("ftms", B)), clock=clock)
    assert not ch.offer(C)          # unsaved: kept as fallback
    assert not ch.fallback_due()
    assert ch.offer(B)              # any saved one is taken
    clock.t = devices.FAV_WAIT_S
    assert ch.fallback_due() and ch.fallback == C


def test_chooser_favourites_without_saved_is_auto():
    ch = devices.RowerChooser("sr", store("fav", ("ftms", A)))  # nothing saved of kind sr
    assert ch.offer(C)


def test_chooser_manual():
    clock = Clock()
    ch = devices.RowerChooser("ftms", store("manual", ("ftms", A), ("ftms", B)), clock=clock)
    assert ch.mode == "manual" and ch.addresses == [A]
    assert not ch.offer(B) and not ch.offer(C)
    clock.t = 1000
    assert not ch.fallback_due()    # Manual waits for ever
    assert ch.offer(A.lower())


def test_chooser_manual_without_default_is_auto():
    ch = devices.RowerChooser("ftms", store("manual"))
    assert ch.mode == "auto" and ch.configured == "manual" and ch.offer(C)


def test_hr_plan():
    assert devices.hr_plan(store("fav", ("hr", 12345))) == ("manual", 12345)      # a file from before
    assert devices.hr_plan(store("manual", ("hr", 12345))) == ("manual", 12345)
    assert devices.hr_plan(store("auto", ("hr", 12345))) == ("auto", 0)
    assert devices.hr_plan(store("manual")) == ("manual", 0)


# --- ANT+ heart rate channel (with a stand-in for the ANT stick) ---------------------------

def fake_dongle():
    d = types.SimpleNamespace(channel_HRM_s=1, msgID_ChannelID=0x51, msgID_BroadcastData=0x4E,
                              opened=[], written=[])
    d.SlaveHRM_ChannelConfig = lambda number: d.opened.append(number)
    d.Write = lambda msgs, *a: d.written.extend(msgs)
    d.ComposeMessage = lambda msg_id, info: ("compose", msg_id)
    d.msg41_UnassignChannel = lambda ch: ("unassign", ch)
    d.msg4D_RequestMessage = lambda ch, msg_id: ("request", msg_id)
    import struct
    d.unmsg51_ChannelID = lambda info: struct.unpack("<BHBB", info)
    return d


def hr_channel(data):
    sys.modules.setdefault("usb", types.ModuleType("usb"))  # antdongle imports pyusb
    sys.modules.setdefault("usb.core", types.ModuleType("usb.core"))
    from adapters.ant import waterrowerant
    waterrowerant.sleep = lambda s: None
    clock = Clock()
    dongle = fake_dongle()
    os.environ.pop("PIROWFLO_ANT_HRM_DEVICE", None)
    hr = waterrowerant.HrChannel(dongle, clock=clock, data=data)
    hr.open()
    return hr, dongle, clock


def test_hr_waits_for_the_chosen_strap():
    hr, dongle, clock = hr_channel(store("manual", ("hr", 12345)))
    hr.tick()
    clock.t = 1000
    hr.tick()
    assert dongle.opened == [12345] and not dongle.written


def test_strap_is_chosen_like_a_rower():
    path = tmpfile()
    data = devices.add_chosen("hr", ant_number=12345, name="Strap one", path=path)
    data = devices.add_chosen("hr", ant_number=12346, name="Strap two", path=path)
    assert devices.hr_plan(data) == ("manual", 12346)
    data = devices.choose("hr", "hr-12345", path)
    assert devices.hr_plan(data) == ("manual", 12345) and [d["default"] for d in data["saved"]] == [True, False]
    data = devices.choose("hr", None, path)                    # "First strap found"
    assert devices.hr_plan(data) == ("auto", 0) and len(data["saved"]) == 2
    for which, dev_id in (("rower", "hr-12345"), ("hr", "hr-1")):
        try:
            devices.choose(which, dev_id, path)
        except ValueError:
            continue
        raise AssertionError(dev_id)
    data = devices.remove("hr-12346", devices.choose("hr", "hr-12346", path) and path)
    assert devices.hr_plan(data) == ("manual", 12345)          # the other one is left


def test_the_first_strap_is_remembered(monkeypatch):
    from adapters.trainings import recorder
    path = tmpfile()
    monkeypatch.setattr(devices, "DEVICES_FILE", path)
    monkeypatch.setattr(connstatus, "_ant", dict(connstatus._ant, hr_mode="manual", hr_number=12345, hr_maker="Garmin"))
    rec = recorder.Recorder([], "s4", [])
    rec.remember_devices()
    assert [(d["id"], d["name"], d["default"]) for d in devices.load()["saved"]] == [
        ("hr-12345", "Garmin HR strap #12345", True)]
    connstatus._ant["hr_number"] = 12346                       # there is one now: another isn't added
    rec.remember_devices()
    assert len(devices.load()["saved"]) == 1


def test_hr_reads_paired_number_and_maker():
    hr, dongle, clock = hr_channel(store("auto"))
    assert dongle.opened == [0]
    page2 = bytes([1, 0x82, 123, 0, 0, 0, 0, 0, 70])  # manufacturer page, Polar
    assert hr.message(0x4E, 1, 0x82, page2)
    hr.tick()
    assert ("request", 0x51) in dongle.written
    assert not hr.message(0x51, 1, 0, bytes([1, 0x39, 0x30, 0x78, 0x01]))  # #12345
    snap = connstatus.snapshot("ftms", False, True)["ant"]
    assert snap["hr_number"] == 12345 and snap["hr_maker"] == "Polar"
    clock.t = 1000
    hr.tick()
    assert dongle.opened == [0]


def test_seen_list_newest_first():
    connstatus.seen("ftms", "Old", A, -80, "public")
    connstatus._seen[A]["time"] -= 5
    connstatus.seen("sr", "SmartRow 4821", B, -50, "public")
    seen = connstatus.snapshot("sr", False, False)["seen"]
    assert [d["address"] for d in seen[:2]] == [B, A]
    assert "time" not in seen[0] and seen[1]["age_s"] >= 5


# --- rowers whose address changes (tablets, phones) -----------------------------------------

TAB1 = "5A:00:00:00:00:01"   # resolvable private addresses (top bits 01)
TAB2 = "5A:22:00:00:00:02"
PULLEY = "CC:11:22:33:44:55"  # random static (top bits 11): stays


def test_changing_address():
    assert devices.changing_address(TAB1, "random") and devices.changing_address(TAB2, "random")
    assert devices.changing_address("3A:00:00:00:00:01", "random")  # non-resolvable
    assert not devices.changing_address(PULLEY, "random")
    assert not devices.changing_address(TAB1, "public")
    assert devices.changing_address(TAB1) and not devices.changing_address(PULLEY)  # no type: by bits
    assert not devices.changing_address("nope")


def test_tablet_saved_by_name_and_found_under_a_new_address():
    path = tmpfile()
    data = devices.add("ftms", TAB1, name="Android Tablet", address_type="random", path=path)
    tab = data["saved"][0]
    assert tab["match"] == "name" and tab["id"] == "ftms-name-android-tablet" and tab["default"]
    data = devices.add("ftms", TAB2, name="Android Tablet", address_type="random", path=path)
    assert len(data["saved"]) == 1 and data["saved"][0]["address"] == TAB2  # same one, newest address
    data = devices.add("sr", PULLEY, name="SmartRow", address_type="random", path=path)
    assert data["saved"][1]["match"] == "address" and data["saved"][1]["id"] == "sr-cc1122334455"
    for mode in ("fav", "manual"):
        devices._change(lambda data: data["modes"].__setitem__("rower", mode), path)
        ch = devices.RowerChooser("ftms", devices.load(path))
        assert ch.offer("71:00:00:00:00:09", "Android Tablet")          # new address, same name
        assert not ch.offer("71:00:00:00:00:0A", "Other Tablet")
        assert ch.wanted == ["Android Tablet"]
    assert devices.nick_for("ftms", "44:00:00:00:00:01", name="Android Tablet",
                            data=devices.load(path)) == "Android Tablet"


def test_name_match_needs_a_real_name():
    d = devices.make_device("ftms", TAB1, name="", match="name")
    assert d["match"] == "address"
    d = devices.make_device("ftms", TAB1, name=TAB1, match="name")
    assert d["match"] == "address"
    sr = devices.make_device("sr", TAB1, name="SmartRow", match="name")
    assert sr["match"] == "address"  # every pulley is called that


def test_address_matched_rower_ignores_name():
    data = devices.empty()
    data["saved"].append(devices.make_device("ftms", A, name="WRX", default=True))
    ch = devices.RowerChooser("ftms", data)
    assert not ch.offer(B, "WRX") and ch.offer(A, "Renamed")


def test_old_file_is_migrated():
    path = tmpfile()
    import json
    with open(path, "w") as f:
        json.dump({"modes": {"rower": "fav", "hr": "fav"}, "saved": [
            {"id": "ftms-5a0000000001", "kind": "ftms", "address": TAB1, "name": "Android Tablet",
             "nick": "Android Tablet", "default": False},
            {"id": "ftms-5a2200000002", "kind": "ftms", "address": TAB2, "name": "Android Tablet",
             "nick": "Android Tablet", "default": True},
            {"id": "sr-cc1122334455", "kind": "sr", "address": PULLEY, "name": "SmartRow",
             "nick": "SmartRow", "default": True},
            {"id": "hr-12345", "kind": "hr", "ant_number": 12345, "name": "HR strap #12345",
             "nick": "My strap", "default": True}]}, f)
    data = devices.load(path)
    tabs = [d for d in data["saved"] if d["kind"] == "ftms"]
    assert len(tabs) == 1 and tabs[0]["match"] == "name" and tabs[0]["default"]
    sr = [d for d in data["saved"] if d["kind"] == "sr"][0]
    assert sr["match"] == "address" and sr["id"] == "sr-cc1122334455"
    assert [d["nick"] for d in data["saved"] if d["kind"] == "hr"] == ["My strap"]
    assert devices.RowerChooser("ftms", data).offer("77:00:00:00:00:01", "Android Tablet")


def test_seen_lists_a_tablet_once():
    connstatus._seen.clear()
    connstatus.seen("ftms", "Android Tablet", TAB1, -60, "random")
    connstatus.seen("ftms", "Android Tablet", TAB2, -61, "random")
    connstatus.seen("sr", "SmartRow", PULLEY, -50, "random")
    seen = connstatus.snapshot("ftms", False, False)["seen"]
    assert sorted((d["name"], d["changing"]) for d in seen) == [("Android Tablet", True), ("SmartRow", False)]


def test_scan_lists_a_tablet_once():
    from adapters import scan
    found = scan.one_per_name([
        {"kind": "ftms", "name": "Android Tablet", "address": TAB1, "rssi": -70, "changing": True},
        {"kind": "ftms", "name": "Android Tablet", "address": TAB2, "rssi": -60, "changing": True},
        {"kind": "sr", "name": "SmartRow", "address": PULLEY, "rssi": -80, "changing": False},
        {"kind": "sr", "name": "SmartRow", "address": "CC:00:00:00:00:01", "rssi": -90, "changing": False}])
    assert [d["address"] for d in found] == [TAB2, PULLEY, "CC:00:00:00:00:01"]


# --- scans ---------------------------------------------------------------------------------

def test_parse_ant_scan_message():
    from adapters import scan
    # channel 0, HR page 2 (manufacturer 123 = Polar), 70 bpm, flag channel id + rssi,
    # device #12345 type 120 trans 1, rssi -60
    info = bytes([0, 0x82, 123, 0, 0, 0, 0, 0, 70, 0xC0, 0x39, 0x30, 120, 1, 0x20, 0xC4, 0x80])
    number, dev_type, data, rssi = scan.parse_scan_message(info)
    assert (number, dev_type, data[7], rssi) == (12345, 120, 70, -60)
    assert scan.parse_scan_message(info[:9]) is None


def test_classify_bluetooth():
    from adapters import scan
    assert scan.classify("SmartRow 4821", [], {}) == "sr"
    assert scan.classify("Android Tablet", [scan.FTMS_SERVICE_UUID], {}) == "ftms"  # no service data
    bike = {scan.FTMS_SERVICE_UUID: bytes([1, 0x20, 0])}  # machine type: indoor bike
    assert scan.classify("Bike", [scan.FTMS_SERVICE_UUID], bike) is None
    assert scan.classify(scan.OWN_NAME, [scan.FTMS_SERVICE_UUID], {}) is None
    assert scan.classify("Phone", [], {}) is None
    # known FTMS rowers that leave the service out of their advertisement
    assert scan.classify("SR500 - 1A2B", [], {}) == "ftms"
    assert scan.classify("SmartRower", [], {}) == "ftms"
    # the SmartRow handle is an FTMS rower, also when it shows the pulley's service or maker id
    handle = {scan.FTMS_SERVICE_UUID: bytes([1, 0x10, 0])}
    both = [scan.FTMS_SERVICE_UUID, scan.SMARTROW_SERVICE_UUID]
    for name in ("SmartRowFTMS 01", "AA-BB-CC-DD-EE-02"):
        assert scan.classify(name, both, handle, {0x1234: b"\x30\x31"}) == "ftms"
    assert scan.classify("SmartRowFTMS 01", [scan.SMARTROW_SERVICE_UUID], {}) == "ftms"
    assert scan.classify("SmartRow", both, {}) == "sr"
    assert scan.classify("Xebex", [scan.FTMS_SERVICE_UUID], bike) is None  # the service data wins
    # pulley before BlueZ has its name: service 0x1234 or manufacturer id 0x1234
    assert scan.classify("AA-BB-CC-DD-EE-01", [scan.SMARTROW_SERVICE_UUID], {}) == "sr"
    assert scan.classify("AA-BB-CC-DD-EE-01", [], {}, {0x1234: b"\x30\x31"}) == "sr"


def test_scan_runs_in_background_and_blocks_a_second_one():
    import time
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "adapters", "web"))
    import server
    server.supervisor = lambda timeout=15: (_ for _ in ()).throw(OSError("no supervisor"))
    gate = []
    scanners = {"bt": lambda: (gate.append(1), time.sleep(0.2), [{"kind": "sr"}])[2],
                "ant": lambda: (_ for _ in ()).throw(RuntimeError("ANT+ stick not ready"))}
    server.start_scan("bt", scanners)
    try:
        server.start_scan("ant", scanners)
        raise AssertionError("second scan started")
    except ValueError:
        pass
    time.sleep(0.4)
    assert server.scan_status()["bt"]["found"] == [{"kind": "sr"}]
    server.start_scan("ant", scanners)
    time.sleep(0.1)
    st = server.scan_status()["ant"]
    assert st["state"] == "error" and "not ready" in st["error"]



def test_scan_can_be_cancelled():
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "adapters", "web"))
    import server
    server.supervisor = lambda timeout=15: (_ for _ in ()).throw(OSError("no supervisor"))

    def until_cancelled(found):
        return lambda: (server._scan_stop["bt"][0].wait(5), found)[1]
    server.start_scan("bt", {"bt": until_cancelled([{"kind": "sr"}])})
    server.cancel_scan("bt")
    st = server.scan_status()["bt"]
    assert (st["state"], st["cancelled"], st["found"]) == ("done", True, [{"kind": "sr"}])
    server.start_scan("bt", {"bt": until_cancelled([])})    # nothing found: as if there was no scan
    server.cancel_scan("bt")
    assert server.scan_status()["bt"]["state"] == "idle"
    server.cancel_scan("bt")                                 # finished already: nothing happens
    assert server.scan_status()["bt"]["state"] == "idle"
    try:
        server.cancel_scan("nothing")
        raise AssertionError("unknown scan cancelled")
    except ValueError:
        pass


def test_bluetooth_scan_tells_what_it_finds_at_once():
    """A rower that is heard after a moment is told before the scan ends, and a cancel ends it early."""
    import threading
    import types
    from adapters import btadapters, scan
    stop, told = threading.Event(), []
    adapter = "/org/bluez/hci0"
    rower = {"org.bluez.Device1": {"Address": "AA:BB:CC:00:00:01", "Name": "SmartRow", "RSSI": -60}}

    class Bus:
        looks, stopped = 0, False

        def get_object(self, *a): return self
        def SetDiscoveryFilter(self, f): pass
        def StartDiscovery(self): pass
        def StopDiscovery(self): Bus.stopped = True

        def GetManagedObjects(self):
            Bus.looks += 1
            objects = {adapter: {"org.bluez.Adapter1": {"Address": "AA:BB:CC:00:00:99"}}}
            return dict(objects, **{adapter + "/dev_1": rower}) if Bus.looks > 4 else objects

    fake = types.SimpleNamespace(SystemBus=Bus, Interface=lambda obj, name: obj, Boolean=bool,
                                 exceptions=types.SimpleNamespace(DBusException=OSError))
    before = sys.modules.get("dbus"), btadapters.power_on, scan.LOOK_S
    sys.modules["dbus"], btadapters.power_on, scan.LOOK_S = fake, lambda name: None, 0.01

    def heard(found):
        told.append(found)
        if found:
            stop.set()
    try:
        found = scan.scan_bluetooth(20, "hci0", stop=stop, heard=heard)
    finally:
        btadapters.power_on, scan.LOOK_S = before[1:]
        if before[0]:
            sys.modules["dbus"] = before[0]
        else:
            del sys.modules["dbus"]
    assert Bus.stopped and [d["address"] for d in found] == ["AA:BB:CC:00:00:01"]
    assert told == [[], found]           # only told when something changed


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)


def test_s4_can_be_saved():
    from adapters import devices
    d = devices.make_device("s4", "A1B2C3", name="S4 Monitor")
    assert (d["id"], d["kind"], d["nick"]) == ("s4-a1b2c3", "s4", "S4 Monitor")
    assert devices.make_device("s4")["id"] == "s4-usb"
    try:
        devices.make_device("s4", "../etc")
        assert False, "path-like id accepted"
    except ValueError:
        pass


def test_heart_rate_source():
    path = tmpfile()
    assert devices.load(path)["hr_source"] == "auto"
    assert devices.set_hr_source("ant", path)["hr_source"] == "ant"
    assert devices.hr_source(path) == "ant"
    try:
        devices.set_hr_source("watch", path)
        assert False, "bad source accepted"
    except ValueError:
        pass


def test_ftms_heart_rate_follows_the_source(monkeypatch):
    import types
    for name in ("gatt", "dbus"):
        sys.modules.setdefault(name, types.ModuleType(name))
    sys.modules["gatt"].Device = sys.modules["gatt"].DeviceManager = object
    from adapters.ftms import ftmstobleant
    for choice, expected in (("auto", 120), ("rower", 120), ("ant", 95)):
        monkeypatch.setattr(devices, "hr_source", lambda path=None, c=choice: c)
        log = ftmstobleant.DataLogger(clock=lambda: 100.0)
        log.rower_hr, log.rower_hr_time = 120, 100.0
        log.ext_hr, log.ext_hr_time = 95, 100.0
        assert log.values()["heart_rate"] == expected, choice


def test_ant_scan_falls_back_to_a_normal_channel(monkeypatch):
    """Clone sticks send scan mode broadcasts without a device id: the scan then pairs a
    normal heart rate channel and asks the stick for the strap's number."""
    import sys
    import types
    from adapters import scan

    BROADCAST, CHANNEL_ID = 0x4E, 0x51

    class FakeDongle:
        OK, Message = True, "fake"
        msgID_BroadcastData, msgID_ChannelID = BROADCAST, CHANNEL_ID
        ChannelType_BidirectionalReceive, RfFrequency_2457Mhz = 0, 57
        channel_HRM_s = 3
        devAntDongle = None

        def __init__(self):
            self.paired = False
            self.asked = False

        def Calibrate(self): pass
        def ResetDongle(self): pass
        def msg42_AssignChannel(self, *a, **k): return b""
        def msg51_ChannelID(self, *a): return b""
        def msg45_ChannelRfFrequency(self, *a): return b""
        def msg4D_RequestMessage(self, ch, msg_id): return b"ask"
        def ComposeMessage(self, *a): return b""
        def SlaveHRM_ChannelConfig(self, number): self.paired = True

        def Write(self, messages, *a):
            if b"ask" in messages:
                self.asked = True

        def Read(self, drop):
            if not self.paired:   # scan mode: a broadcast without the extended data
                return [(0, 9, BROADCAST, bytes([0, 0x04, 0, 0, 0, 0, 0, 0, 70]))]
            out = [(0, 9, BROADCAST, bytes([3, 0x82, 123, 0, 0, 0, 0, 0, 72]), 3)]
            if self.asked:
                out.append((0, 5, CHANNEL_ID, bytes([3]) + struct.pack("<HBB", 4321, 120, 1), 3))
            return out

        def DecomposeMessage(self, m):
            ch = m[4] if len(m) > 4 else m[3][0]
            return 0, m[1], m[2], m[3], 0, b"", ch, m[3][1]

    fake = types.ModuleType("adapters.ant.antdongle")
    fake.clsAntDongle = FakeDongle
    monkeypatch.setitem(sys.modules, "adapters.ant.antdongle", fake)
    import adapters.ant
    monkeypatch.setattr(adapters.ant, "antdongle", fake, raising=False)
    clock = [1000.0]
    monkeypatch.setattr(scan.time, "time", lambda: clock[0])
    monkeypatch.setattr(scan.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + 0.5))
    found = scan.scan_ant(seconds=30)
    assert [(s["ant_number"], s["bpm"], s["maker"]) for s in found] == [(4321, 72, "Polar")]
    assert found[0]["name"] == "Polar HR strap #4321"
