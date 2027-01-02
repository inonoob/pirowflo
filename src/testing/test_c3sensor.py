"""The C3 sensor of a WP 1500: what it sends besides Rower Data."""
import struct
import sys
from unittest import mock

from adapters.ant import antfe
from adapters.ftms import c3sensor
from adapters.trainings import fitfile


def stroke(number, drive=900, recovery=980, length=139, work=380):
    return struct.pack("<5H", number, drive, recovery, length, work)


def rower_data(strokes, metres, watts):
    return struct.pack("<HBH", 1 << 2 | 1 << 5, 40, strokes) + metres.to_bytes(3, "little") + struct.pack("<h", watts)


def test_a_stroke_reaches_the_values():
    with mock.patch.dict(sys.modules, {"gatt": mock.Mock(), "dbus": mock.Mock(), "adapters.ftms.ftmsreader": mock.Mock()}):
        from adapters.ftms import ftmstobleant
    clock = [1000.0]
    d = ftmstobleant.DataLogger(clock=lambda: clock[0])
    assert d.values()["stroke_length"] == 0 and d.values()["stroke_ends"] == ()
    d.on_rower_data(rower_data(1, 8, 200))
    d.on_stroke(stroke(1, recovery=0))           # the first one: no recovery yet
    v = d.values()
    assert (v["watts"], v["stroke_length"], v["work"], v["drive_time"]) == (200, 139, 380, 0)
    assert v["stroke_ends"][0][0] == 1 and v["stroke_ends"][0][2:] == (8, 0.9, None)
    for n in (2, 3):
        d.on_rower_data(rower_data(n, 8 * n, 200))
        d.on_stroke(stroke(n, drive=1000, recovery=2000))
    v = d.values()
    assert (v["drive_time"], v["recovery_time"], v["stroke_ratio"]) == (1.0, 2.0, 2.0) and len(v["stroke_ends"]) == 3
    d.on_stroke(stroke(4, recovery=0))           # after a pause the average starts again
    assert d.values()["drive_time"] == 0
    d.on_stroke(b"\x01")
    assert d.bad_messages == 1 and d.values()["stroke_ends"][-1][0] == 4


def test_name():
    assert c3sensor.is_name("WP1500-C3") and not c3sensor.is_name("EW-ST-0001") and not c3sensor.is_name(None)
    assert antfe.maker("WP1500-C3") == fitfile.MANUFACTURER_DEVELOPMENT


def test_water_level_message():
    assert c3sensor.water_message(11.5) == b"\x73\x00"
