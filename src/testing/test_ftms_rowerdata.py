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
