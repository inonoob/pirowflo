"""Tests for adapters/devices.py and the ANT+ heart rate channel choice.

Run with: python src/testing/test_devices.py (or pytest).
"""

import os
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
    devices.add("ftms", A.lower(), name="Fire Tablet", path=path)
    data = devices.add("ftms", B, name="WRX", path=path)
    first, second = data["saved"]
    assert first["address"] == A and first["default"] and not second["default"]
    assert devices.add("ftms", A, path=path)["saved"] == data["saved"]  # no duplicate
    data = devices.rename(first["id"], "  My tablet\n", path=path)
    assert data["saved"][0]["nick"] == "My tablet"
    data = devices.rename(first["id"], "", path=path)
    assert data["saved"][0]["nick"] == "Fire Tablet"  # empty name -> device name
    data = devices.set_default(second["id"], path=path)
    assert [d["default"] for d in data["saved"]] == [False, True]
    data = devices.remove(second["id"], path=path)
    assert len(data["saved"]) == 1 and data["saved"][0]["default"]  # default moves on
    assert devices.forget_all(path=path)["saved"] == []


def test_one_default_per_kind():
    path = tmpfile()
    devices.add("ftms", A, path=path)
    data = devices.add("hr", ant_number=20817, path=path)
    assert all(d["default"] for d in data["saved"])
    assert data["saved"][1]["name"] == "HR strap #20817"


def test_bad_input():
    path = tmpfile()
    for args in (("ftms", "nope"), ("hr", None, 0), ("hr", None, 70000), ("bike", A)):
        try:
            devices.add(*args, path=path)
        except (ValueError, TypeError):
            continue
        raise AssertionError(args)
    try:
        devices.set_mode("rower", "sometimes", path=path)
        raise AssertionError("bad mode accepted")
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
    assert devices.hr_plan(store("fav", ("hr", 20817))) == ("fav", 20817)
    assert devices.hr_plan(store("manual", ("hr", 20817))) == ("manual", 20817)
    assert devices.hr_plan(store("auto", ("hr", 20817))) == ("auto", 0)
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


def test_hr_favourites_falls_back_to_any_strap():
    hr, dongle, clock = hr_channel(store("fav", ("hr", 20817)))
    assert dongle.opened == [20817]
    hr.tick()
    clock.t = devices.HR_FALLBACK_S + 1
    hr.tick()
    assert dongle.opened == [20817, 0]
    assert ("unassign", 1) in dongle.written


def test_hr_reads_paired_number_and_maker():
    hr, dongle, clock = hr_channel(store("auto"))
    assert dongle.opened == [0]
    page2 = bytes([1, 0x82, 123, 0, 0, 0, 0, 0, 70])  # manufacturer page, Polar
    assert hr.message(0x4E, 1, 0x82, page2)
    hr.tick()
    assert ("request", 0x51) in dongle.written
    assert not hr.message(0x51, 1, 0, bytes([1, 0x51, 0x51, 0x78, 0x01]))  # #20817
    snap = connstatus.snapshot("ftms", False, True)["ant"]
    assert snap["hr_number"] == 20817 and snap["hr_maker"] == "Polar"
    clock.t = 1000
    hr.tick()
    assert dongle.opened == [0]  # Auto never reopens


def test_seen_list_newest_first():
    connstatus.seen("ftms", "Old", A, -80)
    connstatus._seen[A]["time"] -= 5
    connstatus.seen("sr", "SmartRow 4821", B, -50)
    seen = connstatus.snapshot("sr", False, False)["seen"]
    assert [d["address"] for d in seen[:2]] == [B, A]
    assert "time" not in seen[0] and seen[1]["age_s"] >= 5


# --- scans ---------------------------------------------------------------------------------

def test_parse_ant_scan_message():
    from adapters import scan
    # channel 0, HR page 2 (manufacturer 123 = Polar), 70 bpm, flag channel id + rssi,
    # device #20817 type 120 trans 1, rssi -60
    info = bytes([0, 0x82, 123, 0, 0, 0, 0, 0, 70, 0xC0, 0x51, 0x51, 120, 1, 0x20, 0xC4, 0x80])
    number, dev_type, data, rssi = scan.parse_scan_message(info)
    assert (number, dev_type, data[7], rssi) == (20817, 120, 70, -60)
    assert scan.parse_scan_message(info[:9]) is None


def test_classify_bluetooth():
    from adapters import scan
    assert scan.classify("SmartRow 4821", [], {}) == "sr"
    assert scan.classify("Fire Tablet", [scan.FTMS_SERVICE_UUID], {}) == "ftms"  # no service data
    bike = {scan.FTMS_SERVICE_UUID: bytes([1, 0x20, 0])}  # machine type: indoor bike
    assert scan.classify("Bike", [scan.FTMS_SERVICE_UUID], bike) is None
    assert scan.classify(scan.OWN_NAME, [scan.FTMS_SERVICE_UUID], {}) is None
    assert scan.classify("Phone", [], {}) is None
    # pulley before BlueZ has its name: service 0x1234 or manufacturer id 0x1234
    assert scan.classify("CC-97-87-C7-A2-DA", [scan.SMARTROW_SERVICE_UUID], {}) == "sr"
    assert scan.classify("CC-97-87-C7-A2-DA", [], {}, {0x1234: b"\x31\x45"}) == "sr"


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
