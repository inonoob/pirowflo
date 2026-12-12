"""Tests for the S4 values: heart rate read as one byte, stroke drive time and ratio.

Run with: python src/testing/test_s4_values.py (or pytest).
"""

import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

# pyserial is not needed for these tests
if "serial" not in sys.modules:
    try:
        import serial  # noqa: F401
        import serial.tools.list_ports  # noqa: F401
    except ImportError:
        fake = types.ModuleType("serial")
        fake.tools = types.ModuleType("serial.tools")
        fake.tools.list_ports = types.ModuleType("serial.tools.list_ports")
        fake.SerialException = Exception
        sys.modules.update({"serial": fake, "serial.tools": fake.tools,
                            "serial.tools.list_ports": fake.tools.list_ports})

from adapters.livestatus import snapshot  # noqa: E402
from adapters.s4 import waterrowerinterface as wri  # noqa: E402
from adapters.s4 import wrtobleant  # noqa: E402


class FakeRower:
    def __init__(self):
        self.callbacks = []

    def register_callback(self, cb):
        self.callbacks.append(cb)

    def send(self, line):
        event = wri.event_from(line)
        for cb in self.callbacks:
            cb(event)
        return event


def test_heart_rate_is_one_byte():
    assert wri.MEMORY_MAP["1A0"]["size"] == "single"
    event = wri.event_from(b"IDS1A083\r\n")   # 0x83 = 131 bpm
    assert event["type"] == "heart_rate" and event["value"] == 131


def test_unused_addresses_not_polled():
    for address in ("1E0", "148", "1A6"):
        assert address not in wri.MEMORY_MAP
    polled = [a for a, m in wri.MEMORY_MAP.items() if "not_in_loop" not in m]
    assert len(polled) == 12


def test_drive_time_and_ratio():
    rower = FakeRower()
    logger = wrtobleant.DataLogger(rower)
    rower.send(b"IDS14264\r\n")   # whole stroke 0x64 = 100 x 25 ms = 2.5 s
    rower.send(b"IDS14320\r\n")   # drive 0x20 = 32 x 25 ms = 0.8 s
    v = logger.WRValues
    assert v["drive_time"] == 0.8
    assert v["recovery_time"] == 1.7
    assert v["stroke_ratio"] == 2.1
    live = snapshot(v)
    assert live["drive_s"] == 0.8 and live["ratio"] == 2.1


def test_no_ratio_before_first_stroke():
    rower = FakeRower()
    logger = wrtobleant.DataLogger(rower)
    rower.send(b"IDS14200\r\n")
    rower.send(b"IDS14300\r\n")
    assert logger.WRValues["stroke_ratio"] == 0.0
    assert logger.WRValues["drive_time"] == 0.0


def test_standstill_clears_ratio():
    rower = FakeRower()
    logger = wrtobleant.DataLogger(rower)
    rower.send(b"IDS14264\r\n")
    rower.send(b"IDS14320\r\n")
    logger.WRValuesStandstill()
    assert logger.WRValues_standstill["stroke_ratio"] == 0.0
    assert logger.WRValues_standstill["drive_time"] == 0.0


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
