"""Tests for adapters/ftms/rowerdata.py. Run with: python src/testing/test_ftms_rowerdata.py (or pytest)."""

import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from adapters.ftms import rowerdata  # noqa: E402


def test_pirowflo_frame_at_rest():
    # Sent by PiRowFlo itself (S4), captured with btmon: flags 0x0b2c.
    v = rowerdata.parse(bytes.fromhex("2c0b0017000d0100000000000b00ffffff64ab00"))
    assert v == {"stroke_rate": 0, "stroke_count": 23, "total_distance": 269, "pace": 0,
                 "power": 0, "total_energy": 11, "heart_rate": 100, "elapsed_time": 171}


def test_pirowflo_frame_rowing():
    v = rowerdata.parse(bytes.fromhex("2c0b000200110000970000000000ffffff470400"))
    assert v["stroke_count"] == 2 and v["total_distance"] == 17 and v["pace"] == 151
    assert v["heart_rate"] == 71 and v["elapsed_time"] == 4
    assert "energy_per_hour" not in v and "energy_per_minute" not in v  # 0xFFFF / 0xFF


def test_waterrower_commodule_frame():
    # Sent by a WaterRower ComModule ("S4 Comm"), captured on the Pi: flags 0x0f2c,
    # 23 strokes/min (46 half strokes), 319 m, 2:47/500 m, 12 kcal, 675 kcal/h, MET 2.9, 126 s.
    v = rowerdata.parse(bytes.fromhex("2c0f2e1d003f0100a70000000c00a30200001d7e00"))
    assert v == {"stroke_rate": 46, "stroke_count": 29, "total_distance": 319, "pace": 167, "power": 0,
                 "total_energy": 12, "energy_per_hour": 675, "energy_per_minute": 0, "heart_rate": 0,
                 "metabolic_equivalent": 29, "elapsed_time": 126}


def test_cityrow_layout_from_pr83():
    # PR #83 read fixed offsets for flags 0x012c: rate@2, count@3, distance@5, pace@8,
    # power@10, energy@12, per hour@14, per minute@16.
    data = struct.pack("<HBH", 0x012C, 44, 120) + (2500).to_bytes(3, "little") + struct.pack("<HhHHB", 125, 180, 210, 900, 15)
    v = rowerdata.parse(data)
    assert v == {"stroke_rate": 44, "stroke_count": 120, "total_distance": 2500, "pace": 125, "power": 180,
                 "total_energy": 210, "energy_per_hour": 900, "energy_per_minute": 15}


def test_more_data_bit_leaves_out_stroke_fields():
    v = rowerdata.parse(struct.pack("<H", 0x0005) + (321).to_bytes(3, "little"))
    assert v == {"total_distance": 321}


def test_all_fields():
    data = (struct.pack("<HBH", 0x1FFE, 46, 77) + struct.pack("<B", 44) + (1234).to_bytes(3, "little")
            + struct.pack("<HHhhh", 110, 115, 210, 200, 5)
            + struct.pack("<HHB", 50, 800, 13) + struct.pack("<BBHH", 150, 85, 300, 900))
    v = rowerdata.parse(data)
    assert v == {"stroke_rate": 46, "stroke_count": 77, "avg_stroke_rate": 44, "total_distance": 1234,
                 "pace": 110, "avg_pace": 115, "power": 210, "avg_power": 200, "resistance": 5,
                 "total_energy": 50, "energy_per_hour": 800, "energy_per_minute": 13, "heart_rate": 150,
                 "metabolic_equivalent": 85, "elapsed_time": 300, "remaining_time": 900}


def test_negative_power_is_signed():
    v = rowerdata.parse(struct.pack("<HBHh", 0x0020, 0, 0, -3))
    assert v["power"] == -3


def test_short_message_raises():
    for data in (b"\x00", struct.pack("<HB", 0x0000, 10), struct.pack("<HBH", 0x0004, 0, 0) + b"\x01\x02"):
        try:
            rowerdata.parse(data)
        except ValueError:
            continue
        raise AssertionError("no ValueError for %s" % data.hex())


def test_is_rower():
    assert rowerdata.is_rower(bytes.fromhex("011000"))      # rower (PiRowFlo's own service data)
    assert not rowerdata.is_rower(bytes.fromhex("012000"))  # indoor bike
    assert rowerdata.is_rower(b"")                          # no service data: accept
    assert rowerdata.is_rower(None)


if __name__ == "__main__":
    failed = 0
    for name, test in sorted(globals().items()):
        if name.startswith("test_") and callable(test):
            try:
                test()
                print("PASS", name)
            except AssertionError as e:
                failed += 1
                print("FAIL", name, e)
    print("%d failed" % failed)
    sys.exit(1 if failed else 0)


def _ble_module():
    """adapters.ble.waterrowerble with dbus/GLib stubbed, for its pure helper functions."""
    import types
    from unittest import mock
    stubs = {}
    for name in ("dbus", "dbus.exceptions", "dbus.mainloop", "dbus.mainloop.glib", "dbus.service",
                 "gi", "gi.repository"):
        stubs[name] = mock.MagicMock()
    stubs["dbus.exceptions"].DBusException = Exception
    stubs["dbus"].exceptions = stubs["dbus.exceptions"]
    stubs["dbus"].service = stubs["dbus.service"]
    stubs["dbus.service"].Object = object
    with mock.patch.dict(sys.modules, stubs):
        sys.modules.pop("adapters.ble.waterrowerble", None)
        sys.modules.pop("adapters.ble.ble", None)
        from adapters.ble import waterrowerble
    return waterrowerble


def test_average_packet_parses():
    ble = _ble_module()
    packet = bytes(ble.average_rower_data({"avg_pace": 126, "avg_watts": 187}))
    v = rowerdata.parse(packet)
    assert v.get("avg_pace", v.get("average_pace")) == 126
    assert v.get("avg_power", v.get("average_power")) == 187
    assert "stroke_rate" not in v


def test_averages_from_time_and_distance():
    ble = _ble_module()
    values = {"elapsedtime": 252, "total_distance_m": 1000, "stroke_rate": 50, "watts": 200}
    ble.update_averages(values)
    assert values["avg_pace"] == 126 and values["avg_watts"] == 200
    values = {"elapsedtime": 10, "total_distance_m": 40, "pace_avg": 130, "watts_avg": 150}
    ble.update_averages(values)  # an input's own averages win
    assert values["avg_pace"] == 130 and values["avg_watts"] == 150


def test_heart_rate_does_not_freeze():
    import types
    for name in ("gatt", "dbus"):  # only needed on the Pi, for the Bluetooth connection
        sys.modules.setdefault(name, types.ModuleType(name))
    sys.modules["gatt"].Device = sys.modules["gatt"].DeviceManager = object
    from adapters.ftms import ftmstobleant
    t = [100.0]
    log = ftmstobleant.DataLogger(clock=lambda: t[0])
    log.rower_hr, log.rower_hr_time = 139, 100.0        # one Rower Data message with 139 bpm
    assert log.values()["heart_rate"] == 139
    t[0] = 100 + ftmstobleant.ROWER_HR_TIMEOUT + 1              # no heart rate since: not frozen at 139
    assert log.values()["heart_rate"] == 0
    log.ble_hr, log.ble_hr_time = 151, t[0]                # the Heart Rate service comes first
    log.rower_hr, log.rower_hr_time = 139, t[0]
    assert log.values()["heart_rate"] == 151
