"""Tests for the second FIT file, with one record per stroke (adapters/trainings/rowingfit.py).

Run with: python -m pytest src/testing/test_rowingfit.py
"""

import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "adapters", "web"))

from adapters.trainings import fitfile, rowing, rowingfit, session, store  # noqa: E402

T0 = 1797000000
BASE = {0x00: "B", 0x01: "b", 0x02: "B", 0x07: "s", 0x0D: "B", 0x83: "h", 0x84: "H", 0x85: "i", 0x86: "I", 0x8C: "I"}
INVALID = {0x00: 0xFF, 0x01: 0x7F, 0x02: 0xFF, 0x0D: 0xFF, 0x83: 0x7FFF, 0x84: 0xFFFF, 0x85: 0x7FFFFFFF,
           0x86: 0xFFFFFFFF, 0x8C: 0}


def read(data):
    """A small FIT reader with developer fields: [(message number, {field number or name: value})].
    Developer values are scaled as the file itself says. Invalid values are left out."""
    head = data[0]
    size, = struct.unpack("<I", data[4:8])
    assert data[8:12] == b".FIT" and len(data) == head + size + 2
    assert fitfile.crc16(data[:-2]) == struct.unpack("<H", data[-2:])[0]
    pos, defs, described, out = head, {}, {}, []

    def value(raw, base):
        if base == 0x07:
            return raw.split(b"\0")[0].decode()
        vals = struct.unpack("<%d%s" % (len(raw) // struct.calcsize(BASE[base]), BASE[base]), raw)
        if all(v == INVALID[base] for v in vals):
            return None
        return vals[0] if len(vals) == 1 else list(vals)

    while pos < head + size:
        h = data[pos]
        pos += 1
        if h & 0x40:
            _res, arch, mesg, n = struct.unpack("<BBHB", data[pos:pos + 5])
            assert arch == 0
            pos += 5
            fields = [struct.unpack("<BBB", data[pos + 3 * i:pos + 3 * i + 3]) for i in range(n)]
            pos += 3 * n
            dev = []
            if h & 0x20:
                n = data[pos]
                dev = [struct.unpack("<BBB", data[pos + 1 + 3 * i:pos + 4 + 3 * i]) for i in range(n)]
                pos += 1 + 3 * n
            defs[h & 0x0F] = (mesg, fields, dev)
            continue
        mesg, fields, dev = defs[h & 0x0F]
        values = {}
        for num, n, base in fields:
            v = value(data[pos:pos + n], base)
            pos += n
            if v is not None:
                values[num] = v
        for num, n, index in dev:
            d = described[index, num]             # must have been described before
            v = value(data[pos:pos + n], d[2])
            pos += n
            if v is not None:
                scale = d.get(6, 1)
                values[d[3]] = [x / scale for x in v] if isinstance(v, list) else v / scale
        if mesg == rowingfit.FIELD_DESCRIPTION:
            described[values[0], values[1]] = values
        out.append((mesg, values))
    return out


def of(msgs, mesg):
    return [v for m, v in msgs if m == mesg]


def curve(stroke):
    top = 480 + 16 * (stroke % 7)
    return [0, 160, 320, top, 400, 320, 240, 160, 80] + [0] * 15


def feed(seconds=600, smartrow=True, pause=(300, 360), **more):
    """2:05 /500 m, a stroke every 3 s; what a stroke gave arrives 1 s after it was counted."""
    tr = session.Tracker(wall=lambda: T0)
    moving = 0
    for i in range(seconds):
        rest = pause and pause[0] <= i < pause[1]
        moving += 0 if rest else 1
        n = moving // 3
        k = n if moving % 3 else n - 1
        v = {"total_distance_m": moving * 4, "total_strokes": n, "total_kcal": moving * 0.25,
             "stroke_rate": 0 if rest else 40, "watts": 0 if rest else 150 + n % 5, "heart_rate": 140,
             "instantaneous pace": 0 if rest else 125}
        if smartrow and k > 0:
            v.update(stroke_length=50 + k % 3, work=200 + k, force=max(curve(k)), force_curve=curve(k))
        v.update(more)
        tr.feed(v, 1000 + i)
    return tr.finish()


def make(s, parts=None):
    return read(rowingfit.activity(s["summary"], s["records"], parts))


def test_header_messages():
    msgs = make(feed())
    assert msgs[0][0] == fitfile.FILE_ID
    dev, = of(msgs, rowingfit.DEVELOPER_DATA_ID)
    assert bytes(dev[1]).hex() == "89e861586d475c989d467d29437f27b9" and dev[3] == 0 and dev[4] == 1
    fields = {f[1]: (f[3], f[2], f[6], f.get(8)) for f in of(msgs, rowingfit.FIELD_DESCRIPTION)}
    assert fields == {10: ("RecordingStrategy", 2, 1, ""), 0: ("DriveLength", 0x84, 1, "mm"),
                      6: ("AverageDriveForce", 0x84, 10, "N"), 7: ("PeakDriveForce", 0x84, 10, "N"),
                      17: ("PeakForcePositionNorm", 0x84, 100, "%"), 18: ("PeakForcePositionAbs", 0x84, 1, "mm"),
                      19: ("StrokeWork", 0x84, 1, "J"), 60: ("HandleForceCurve", 0x84, 10, "N"),
                      90: ("InstrokeAbscissaType", 2, 1, ""), 91: ("InstrokeSampleInterval", 0x84, 1, "mm"),
                      92: ("InstrokePointCount", 2, 1, "")}
    sess, = of(msgs, fitfile.SESSION)
    assert sess["RecordingStrategy"] == 1 and (sess[5], sess[6]) == (4, 14)


def test_one_record_per_stroke():
    s = feed()
    rs = of(make(s), fitfile.RECORD)
    # the first stroke is not known yet when the session starts from the monitor's totals
    assert [r[19] for r in rs] == list(range(1, s["summary"]["strokes"] + 1))
    assert all(b[253] >= a[253] and b[5] > a[5] for a, b in zip(rs, rs[1:]))
    for r in rs:
        k = r[19]
        assert (r[4], r[52], r[73], r[87], r[3]) == (20, 20 * 256, 4000, 1200, 140)
        assert r[7] == 150 + k % 5                        # its own power, also before the pause
        if "HandleForceCurve" not in r:
            assert k == s["summary"]["strokes"]           # the end came before its values
            continue
        cm = 50 + k % 3
        assert r["DriveLength"] == cm * 10 and r["StrokeWork"] == 200 + k
        assert abs(r["AverageDriveForce"] - (200 + k) / cm * 100) < 0.06
        assert r["PeakDriveForce"] == max(curve(k))
        assert r["PeakForcePositionAbs"] == 188 and abs(r["PeakForcePositionNorm"] - 1875 / cm) < 0.01
        assert len(r["HandleForceCurve"]) == r["InstrokePointCount"] == 24 and r["InstrokeAbscissaType"] == 2
        assert abs(r["InstrokeSampleInterval"] * 23 - r["DriveLength"]) <= 12
        assert r["HandleForceCurve"][0] == 0 and 0.9 < max(r["HandleForceCurve"]) / max(curve(k)) <= 1


def test_curve_past_its_end_is_missing():
    curve24 = [100] * 24                                  # reaches 24 x 6.25 cm = 150 cm
    assert None not in rowingfit._resample(curve24, 1.5)
    out = rowingfit._resample(curve24, 1.6)               # 23 steps of 6.96 cm, last value at 143.75 cm
    assert out[:21] == [100] * 21 and out[21:] == [None] * 3
    s = feed(60, pause=None, stroke_length=160)
    r = of(make(s), fitfile.RECORD)[5]
    assert r["DriveLength"] == 1600 and r["InstrokePointCount"] == 24
    assert [x == 6553.5 for x in r["HandleForceCurve"]] == [False] * 21 + [True] * 3     # 65535: no value


def test_curve_keeps_its_shape():
    line = [16 * i for i in range(24)]                    # rises 16 N every 6.25 cm
    out = rowingfit._resample(line, 1.15)
    assert out[0] == 0 and abs(out[-1] - 1.15 / 0.0625 * 16) < 1e-6
    assert all(abs((b - a) - out[1]) < 1e-6 for a, b in zip(out, out[1:]))


def test_lost_values_are_left_out():
    s = feed(pause=None)
    old = next(r for r in s["records"] if r["strokes"] == 50 and r["work"] == 250)
    for r in s["records"]:
        if r["strokes"] == 51 or (r["strokes"] == 52 and r["work"] == 251):
            r.update({k: old[k] for k in ("curve", "work", "force", "stroke_length")})
    rs = {r[19]: r for r in of(make(s), fitfile.RECORD)}
    assert "HandleForceCurve" in rs[50] and "HandleForceCurve" in rs[52]
    assert not any(isinstance(k, str) for k in rs[51]) and rs[51][7] == 151


def test_other_rowers():
    msgs = make(feed(smartrow=False, heart_rate=0))
    assert [f[3] for f in of(msgs, rowingfit.FIELD_DESCRIPTION)] == ["RecordingStrategy"]
    assert all(3 not in r and not any(isinstance(k, str) for k in r) for r in of(msgs, fitfile.RECORD))
    msgs = make(feed(smartrow=False, watts=0))            # doesn't send power: unknown, not 0 W
    assert all(7 not in r for r in of(msgs, fitfile.RECORD))
    assert not {20, 21, 48} & set(of(msgs, fitfile.SESSION)[0])
    assert all(not {19, 20, 41} & set(lap) for lap in of(msgs, fitfile.LAP))
    s = feed(smartrow=False, total_strokes=0)
    assert rowingfit.activity(s["summary"], s["records"]) is None


def test_laps():
    s = feed()
    laps = of(make(s), fitfile.LAP)
    assert len(laps) == len(s["laps"]) == 5 and all(lap[23] == 0 for lap in laps)
    parts = [{"k": "warm", "m": 400}, {"k": "work", "s": 200}, {"k": "rest", "s": 60}, {"k": "work", "s": 100},
             {"k": "cool", "s": 900}]
    kept = rowing.analyze(s, {"type": "hiit", "parts": parts})["parts"]
    assert [p[0] for p in kept] == ["warm", "work", "rest", "work", "cool"]
    laps = of(make(s, kept), fitfile.LAP)
    assert [lap[23] for lap in laps] == [2, 0, 1, 0, 3] and all(lap[24] == 0 for lap in laps)
    assert [lap[254] for lap in laps] == [0, 1, 2, 3, 4]
    assert [lap[7] for lap in laps[:4]] == [100000, 200000, 60000, 100000]
    assert sum(lap[9] for lap in laps) == of(make(s), fitfile.SESSION)[0][9]
    assert sum(lap[10] for lap in laps) == s["summary"]["strokes"]
    # rowing on after the last part is a lap too
    assert [lap[23] for lap in of(make(s, kept[:3]), fitfile.LAP)] == [2, 0, 1, 0]


def test_from_the_saved_training(tmp_path):
    folder = str(tmp_path)
    s = feed()
    tid = store.save(s, "sr", ["ble"], path=folder, tags={"rower_type": "air"})
    with open(store.fit_path(tid, folder), "rb") as f:
        normal = f.read()
    assert store.has_rowing_fit(tid, folder)
    data = store.rowing_fit(tid, folder)
    assert data == rowingfit.activity(s["summary"], s["records"], manufacturer=fitfile.MANUFACTURER_DEVELOPMENT)
    assert of(read(data), fitfile.FILE_ID)[0][1] == fitfile.MANUFACTURER_DEVELOPMENT
    with open(store.fit_path(tid, folder), "rb") as f:
        assert f.read() == normal
    os.remove(os.path.join(folder, tid + ".data.gz"))     # a training from before every second was kept
    assert not store.has_rowing_fit(tid, folder) and store.rowing_fit(tid, folder) is None
    assert store.rowing_fit("../x", folder) is None


def test_garmin_sdk_reads_it():
    try:
        from garmin_fit_sdk import Decoder, Stream
    except ImportError:
        return  # optional: pip install garmin-fit-sdk
    s = feed()
    msgs, errors = Decoder(Stream.from_byte_array(bytearray(rowingfit.activity(s["summary"], s["records"])))).read()
    assert not errors and len(msgs["record_mesgs"]) == s["summary"]["strokes"]
