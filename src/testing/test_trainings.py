"""Tests for adapters/trainings (FIT files of past sessions) and the web page's trainings API.

Run with: python -m pytest src/testing/test_trainings.py
"""

import io
import json
import os
import struct
import sys
import tempfile
import threading
import urllib.request
import urllib.error
import zipfile
from types import SimpleNamespace

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "adapters", "web"))

from adapters import athletes  # noqa: E402
from adapters.livestatus import LatestDeque  # noqa: E402
from adapters.trainings import fitfile, recorder, session, store  # noqa: E402

T0 = 1797000000  # wall clock at the end of the fake sessions below (2026-12-11)


# --- a small FIT reader, enough to check what we write -------------------------------------

def read_fit(data):
    """Check header + CRC and return [(global message number, {field number: value})]."""
    size, proto, profile, data_size, magic = struct.unpack("<BBHI4s", data[:12])
    assert size == 14 and magic == b".FIT" and proto == 0x20
    assert struct.unpack("<H", data[12:14])[0] == fitfile.crc16(data[:12])
    assert data_size == len(data) - 16
    assert fitfile.crc16(data[:-2]) == struct.unpack("<H", data[-2:])[0]
    pos, end, defs, out = 14, len(data) - 2, {}, []
    while pos < end:
        h = data[pos]
        pos += 1
        assert not h & 0x80 and not h & 0x20  # normal headers, no developer fields
        local = h & 0x0F
        if h & 0x40:
            _res, arch, mesg, n = struct.unpack("<BBHB", data[pos:pos + 5])
            assert arch == 0
            pos += 5
            fields = []
            for _ in range(n):
                num, fsize, base = struct.unpack("<BBB", data[pos:pos + 3])
                fields.append((num, fsize, base))
                pos += 3
            defs[local] = (mesg, fields)
        else:
            mesg, fields = defs[local]
            values = {}
            for num, fsize, base in fields:
                bsize = {0x00: 1, 0x02: 1, 0x84: 2, 0x86: 4, 0x8C: 4}[base]
                code = {1: "B", 2: "H", 4: "I"}[bsize]
                vals = struct.unpack("<%d%s" % (fsize // bsize, code), data[pos:pos + fsize])
                values[num] = vals[0] if len(vals) == 1 else list(vals)   # arrays: time in zones
                pos += fsize
            out.append((mesg, values))
    assert pos == end
    return out


def rows(seconds=1300, start_move=5, m_per_s=4.0, extras=False):
    """(monotonic time, values) like the adapters send, a steady 2:05 /500 m."""
    out = []
    for i in range(seconds):
        moving = max(0, i - start_move)
        v = {"total_distance_m": int(moving * m_per_s), "total_strokes": int(moving / 2.5),
             "total_kcal": moving * 0.25, "stroke_rate": 48 if moving else 0, "watts": 170 if moving else 0,
             "heart_rate": 140 if moving else 0, "instantaneous pace": 125 if moving else 0}
        if extras:
            v.update(stroke_length=118, work=390, force=560)
        out.append((1000 + i, v))
    return out


def run(tracker, data):
    done = []
    for t, v in data:
        s = tracker.feed(v, t)
        if s:
            done.append(s)
    return done


def a_session(**kw):
    tr = session.Tracker(wall=lambda: T0)
    run(tr, rows(**kw))
    return tr.finish()


# --- FIT encoding --------------------------------------------------------------------------

def test_crc_is_crc16_arc():
    assert fitfile.crc16(b"123456789") == 0xBB3D


def test_fit_file_structure():
    s = a_session()
    msgs = read_fit(fitfile.activity(s["summary"], s["records"], s["laps"]))
    order = [m for m, _ in msgs]
    assert order[0] == fitfile.FILE_ID
    assert order[-2:] == [fitfile.SESSION, fitfile.ACTIVITY]
    assert order.count(fitfile.SESSION) == 1 and order.count(fitfile.EVENT) == 2
    assert order.count(fitfile.RECORD) == len(s["records"])
    assert order.count(fitfile.LAP) == len(s["laps"]) == 11   # 10 x 500 m + the last 176 m

    file_id = msgs[0][1]
    assert file_id[0] == 4 and file_id[1] == fitfile.MANUFACTURER_WATERROWER
    sess = [v for m, v in msgs if m == fitfile.SESSION][0]
    assert (sess[5], sess[6]) == (4, 14)                     # fitness_equipment / indoor_rowing
    assert sess[9] == 517600                                  # 5176 m, scale 100
    assert sess[10] == s["summary"]["strokes"] > 0            # total strokes, what Garmin Connect shows
    assert sess[7] == s["summary"]["duration_s"] * 1000
    assert sess[16] == 140 and sess[18] == 24 and sess[20] == 170
    assert sess[2] == T0 - s["summary"]["duration_s"] - fitfile.FIT_EPOCH

    laps = [v for m, v in msgs if m == fitfile.LAP]
    assert all(lap[25] == 4 and lap[39] == 14 for lap in laps)
    assert [lap[24] for lap in laps] == [2] * 10 + [7]       # distance, then session_end
    assert laps[0][9] == 50000 and laps[0][7] == 125000      # 500 m in 2:05
    records = [v for m, v in msgs if m == fitfile.RECORD]
    assert records[-1][5] == 517600 and records[-1][4] == 24 and records[-1][7] == 170
    assert records[10][6] == 4000                             # 4 m/s, scale 1000


def test_no_heart_rate_is_left_out():
    tr = session.Tracker(wall=lambda: T0)
    data = [(t, dict(v, heart_rate=0)) for t, v in rows(seconds=200)]
    run(tr, data)
    s = tr.finish()
    msgs = read_fit(fitfile.activity(s["summary"], s["records"], s["laps"]))
    sess = [v for m, v in msgs if m == fitfile.SESSION][0]
    assert sess[16] == 0xFF                                   # invalid = not shown
    assert all(v[3] == 0xFF for m, v in msgs if m == fitfile.RECORD)


def test_garmin_sdk_reads_it():
    try:
        from garmin_fit_sdk import Decoder, Stream
    except ImportError:
        return  # optional: pip install garmin-fit-sdk
    s = a_session()
    data = fitfile.activity(s["summary"], s["records"], s["laps"])
    decoder = Decoder(Stream.from_byte_array(bytearray(data)))
    assert decoder.check_integrity()
    msgs, errors = Decoder(Stream.from_byte_array(bytearray(data))).read()
    assert not errors
    sess = msgs["session_mesgs"][0]
    assert sess["sport"] == "fitness_equipment" and sess["sub_sport"] == "indoor_rowing"
    assert sess["total_cycles"] == s["summary"]["strokes"] and len(msgs["lap_mesgs"]) == 11


# --- sessions ------------------------------------------------------------------------------

def test_session_starts_when_rowing_and_counts_from_there():
    tr = session.Tracker(wall=lambda: T0)
    # PiRowFlo started while the monitor already showed 1500 m
    data = [(t, dict(v, total_distance_m=v["total_distance_m"] + 1500, total_strokes=v["total_strokes"] + 150))
            for t, v in rows(seconds=300)]
    run(tr, data)
    s = tr.finish()["summary"]
    assert s["distance_m"] == 4 * 294 and s["strokes"] == int(294 / 2.5)
    assert s["end"] == T0


def test_idle_ends_the_session_and_cuts_the_rest():
    tr = session.Tracker(idle_end_s=60, wall=lambda: T0)
    data = rows(seconds=200)
    last = data[-1][1]
    data += [(1200 + i, last) for i in range(70)]             # stopped rowing
    done = run(tr, data)
    assert len(done) == 1 and not tr.active
    s = done[0]["summary"]
    assert s["distance_m"] == 4 * 194 and s["duration_s"] == 194


def test_monitor_reset_starts_a_new_session():
    tr = session.Tracker(wall=lambda: T0)
    done = run(tr, rows(seconds=200) + [(t + 300, v) for t, v in rows(seconds=150)])
    assert len(done) == 1 and done[0]["summary"]["distance_m"] == 4 * 194
    second = tr.finish()
    assert second and second["summary"]["distance_m"] == 4 * 144


def test_short_pulls_are_not_kept():
    tr = session.Tracker(wall=lambda: T0)
    run(tr, rows(seconds=20))
    assert tr.finish() is None
    assert session.Tracker().finish() is None


def test_baseline_is_the_first_real_reading():
    # PiRowFlo connected to the SmartRow app's rebroadcast while the app already showed 150 m.
    # Before the rower connects the adapter sends placeholder zeros; the recorder hands those
    # in as None. The 150 m already shown must not count as rowed.
    tr = session.Tracker(wall=lambda: T0)
    data = [(990 + i, None) for i in range(5)]
    data += [(t, dict(v, total_distance_m=v["total_distance_m"] + 150, total_strokes=v["total_strokes"] + 15))
             for t, v in rows(seconds=300)]
    run(tr, data)
    s = tr.finish()["summary"]
    assert s["distance_m"] == 4 * 294 and s["strokes"] == int(294 / 2.5)


def test_app_showing_a_distance_without_rowing_is_no_session():
    tr = session.Tracker(wall=lambda: T0)
    still = dict(rows(seconds=1)[0][1], total_distance_m=150, total_strokes=15)
    run(tr, [(1000, None), (1001, None)] + [(1002 + i, still) for i in range(400)])
    assert not tr.active and tr.finish() is None


def test_ftms_totals_not_arrived_yet_are_not_a_baseline():
    # Rower Data split over two messages: strokes first, the distance a moment later.
    tr = session.Tracker(wall=lambda: T0)
    v = rows(seconds=1)[0][1]
    first = dict(v, total_distance_m=0, total_strokes=15, totals_known=False)
    still = dict(v, total_distance_m=150, total_strokes=15, totals_known=True)
    run(tr, [(1000, first)] + [(1001 + i, still) for i in range(400)])
    assert not tr.active and tr.finish() is None


def test_recorder_ignores_values_while_no_rower_is_connected():
    d = tempfile.mkdtemp()
    q = LatestDeque(maxlen=1)
    live = [False]
    rec = recorder.Recorder([q], "ftms", ["BLE"], path=d, live=lambda: live[0])
    q.append(dict(rows(seconds=1)[0][1]))          # placeholder zeros while searching
    rec.tick(now=999)
    live[0] = True
    for t, v in rows(seconds=200):
        q.append(dict(v, total_distance_m=v["total_distance_m"] + 150))
        rec.tick(now=t)
    rec.stop()
    assert store.load(store.ids(d)[0], d)["distance_m"] == 4 * 194


def test_input_live_needs_data_from_a_connected_rower():
    from adapters import connstatus
    connstatus.set_input("searching")
    assert not connstatus.input_live()
    connstatus.set_input("connected")
    assert not connstatus.input_live()
    connstatus.input_data()
    assert connstatus.input_live()
    connstatus.set_input("lost")
    assert not connstatus.input_live()


def test_ftms_values_say_when_the_distance_has_arrived():
    import sys
    import types
    for name in ("gatt", "dbus"):           # BlueZ bindings, not needed for the values
        sys.modules.setdefault(name, types.ModuleType(name))
    sys.modules["gatt"].DeviceManager = sys.modules["gatt"].Device = object
    from adapters.ftms import ftmstobleant
    dl = ftmstobleant.DataLogger()
    assert dl.values()["totals_known"] is False
    dl.fields.update(total_distance=150)
    assert dl.values()["totals_known"] is True


def test_splits_and_smartrow_extras():
    s = a_session(extras=True)
    laps = s["laps"]
    assert [l["full"] for l in laps] == [True] * 10 + [False]
    assert laps[0]["pace_s"] == 125.0 and laps[0]["strokes"] == 50 and laps[0]["avg_spm"] == 24
    assert s["summary"]["extras"] == {"stroke_length_cm": 118, "work_j": 390, "force_n": 560}
    assert a_session()["summary"]["extras"] == {}


def stepped(metres, step=lambda i: (3, 5, 5)[i % 3]):
    """Records of a rower that sends its distance once a second, in steps of a few metres."""
    out, d, i = [], 0, 0
    while d < metres:
        i, d = i + 1, d + step(i)
        out.append({"t": T0 + i, "distance_m": float(d), "strokes": i // 2, "kcal": i * 0.25, "speed": 4.0, "spm": 24,
                    "watts": 170, "hr": 140, "stroke_length": 0, "work": 0, "force": 0})
    return out


def test_every_split_is_exactly_500_m():
    records = stepped(3000)
    assert not any(r["distance_m"] % 500 == 0 for r in records[:-1])      # the rower never sends the mark itself
    s = session.build(records, T0)
    full = [l for l in s["laps"] if l["full"]]
    assert [l["distance_m"] for l in full] == [500] * 6 and [l["end_distance_m"] for l in full] == [500, 1000, 1500, 2000, 2500, 3000]
    assert all(abs(l["pace_s"] - l["time_s"]) < 0.06 for l in full)       # the time of 500 m is its pace
    assert all(abs(l["pace_s"] - 500 * 3 / 13) < 1 for l in full)
    # nothing is lost or counted twice
    last = records[-1]
    assert abs(sum(l["time_s"] for l in s["laps"]) - (last["t"] - T0)) < 0.05
    assert abs(sum(l["distance_m"] for l in s["laps"]) - last["distance_m"]) < 0.05
    assert sum(l["strokes"] for l in s["laps"]) == last["strokes"]
    assert sum(l["work_j"] for l in s["laps"]) == 170 * len(records)


def test_splits_with_a_gap_and_on_the_mark():
    records = stepped(2000, lambda i: 5)                                  # 5 m steps end on every mark
    laps = session.laps(records, T0)
    assert [l["time_s"] for l in laps] == [100] * 4 and all(l["full"] for l in laps)
    records = [r for r in records if not 400 < r["distance_m"] < 1600]    # no values for a while
    laps = session.laps(records, T0)
    assert [l["distance_m"] for l in laps] == [500] * 4 and abs(sum(l["time_s"] for l in laps) - 400) < 0.05


def test_no_empty_lap_after_the_last_mark():
    """A record after the last 500 m mark with no more metres is not a lap; rowed metres are."""
    def row(seconds, more=()):
        return [dict(session.sample({}), t=T0 + i, distance_m=min(4.0 * i, 3000) + m, strokes=i // 3, kcal=0)
                for i, m in [(i, 0) for i in range(1, seconds + 1)] + list(more)]
    assert [l["distance_m"] for l in session.laps(row(751), T0)] == [500] * 6
    assert [l["distance_m"] for l in session.laps(row(750, [(800, 200)]), T0)] == [500] * 6 + [200]
    assert len(session.laps([dict(r, distance_m=0) for r in row(30)], T0)) == 1       # no distance at all


def test_exact_splits_in_the_files(tmp_path):
    tr = session.Tracker(wall=lambda: T0)
    data = [(1000 + i, dict(v, total_distance_m=v["total_distance_m"] // 7 * 7)) for i, v in rows(seconds=700)]
    run(tr, data)
    s = tr.finish()
    laps = [v for m, v in read_fit(fitfile.activity(s["summary"], s["records"], s["laps"])) if m == fitfile.LAP]
    assert [lap[9] for lap in laps[:5]] == [50000] * 5
    assert abs(sum(lap[7] for lap in laps) - s["summary"]["duration_s"] * 1000) <= 50
    tid = store.save(s, path=str(tmp_path))
    splits = json.loads((tmp_path / (tid + ".json")).read_text())["splits"]
    assert [(x["distance_m"], x["lap_m"]) for x in splits[:5]] == [(500 * n, 500) for n in range(1, 6)]
    assert splits[-1]["total_s"] == s["summary"]["duration_s"]


def test_bad_values_do_not_break_it():
    tr = session.Tracker(wall=lambda: T0)
    for t, v in rows(seconds=150):
        tr.feed(dict(v, watts=None, heart_rate="x", force_curve=[1, 2, 3]), t)
    tr.feed(None, 1150)
    assert tr.finish()["summary"]["distance_m"] > 100


# --- store + recorder ----------------------------------------------------------------------

def test_save_list_load_delete():
    d = tempfile.mkdtemp()
    tid = store.save(a_session(extras=True), "sr", ["ble", "ant"], path=d)
    assert store.valid_id(tid) and store.ids(d) == [tid]
    assert store.fit_path(tid, d).endswith(tid + ".fit")
    lst = store.listing(d)
    assert lst["max_bytes"] == store.MAX_BYTES and lst["used_bytes"] > 0 and lst["trainings"][0]["interface"] == "sr"
    assert "tss" in lst["trainings"][0]          # the list can be sorted by TSS
    assert lst["trainings"][0]["kind"] == "free" and lst["trainings"][0]["target"] is None   # "Just row"
    full = store.load(tid, d)
    assert len(full["splits"]) == 11 and full["splits"][0]["pace_s"] == 125.0 and full["outputs"] == ["ble", "ant"]
    read_fit(open(store.fit_path(tid, d), "rb").read())
    # same start time again: a second id, not an overwrite
    assert store.save(a_session(), "s4", [], path=d) != tid
    store.delete(tid, d)
    assert tid not in store.ids(d) and store.fit_path(tid, d) is None


def test_bad_ids_are_refused():
    d = tempfile.mkdtemp()
    for bad in ("../devices", "20261213-075200.fit", "", None, "x" * 20):
        assert store.load(bad, d) is None and store.fit_path(bad, d) is None
        try:
            store.delete(bad, d)
        except ValueError:
            continue
        raise AssertionError(bad)


def test_only_the_newest_are_kept():
    d = tempfile.mkdtemp()
    made = []
    for i in range(2):
        tr = session.Tracker(wall=lambda i=i: T0 + i * 86400)
        run(tr, rows(seconds=100))
        made.append(store.save(tr.finish(), "s4", [], path=d))
    one = store.used_bytes(d) / 2                         # all test sessions have the same size
    old, store.MAX_BYTES = store.MAX_BYTES, int(one * 3.5)
    try:
        for i in range(2, 5):
            tr = session.Tracker(wall=lambda i=i: T0 + i * 86400)
            run(tr, rows(seconds=100))
            made.append(store.save(tr.finish(), "s4", [], path=d))
        assert store.ids(d) == sorted(made, reverse=True)[:3]    # 3 fit in 3.5 sessions' size
        assert store.used_bytes(d) <= store.MAX_BYTES
        assert len(os.listdir(d)) == 10                      # 3 x (.fit + .json + .data.gz) + totals.json
        t = store.totals(d)                                   # the odometer keeps all 5
        assert t["sessions"] == 5 and t["distance_m"] == 5 * 4 * 94
    finally:
        store.MAX_BYTES = old


def test_the_newest_is_kept_even_if_too_big():
    d = tempfile.mkdtemp()
    old, store.MAX_BYTES = store.MAX_BYTES, 1
    try:
        tr = session.Tracker(wall=lambda: T0)
        run(tr, rows(seconds=100))
        tid = store.save(tr.finish(), "s4", [], path=d)
        assert store.ids(d) == [tid]
    finally:
        store.MAX_BYTES = old


def test_the_limit_follows_the_free_space():
    d = tempfile.mkdtemp()
    real, gb = store.shutil.disk_usage, 1000 ** 3
    mb = gb // 1000

    def card(free):
        store.shutil.disk_usage = lambda _d: SimpleNamespace(free=free)
    try:
        card(20 * gb)
        assert store.limit(0, d) == store.MAX_BYTES == 5 * gb
        card(1 * gb)
        assert store.limit(2 * gb, d) == 2500 * mb     # half a GB stays free
        card(200 * mb)
        assert store.limit(2 * gb, d) == 1700 * mb     # too full: the oldest go
        card(0)
        assert store.limit(50 * mb, d) == store.ALWAYS_BYTES   # filled by something else
        with open(os.path.join(d, store.UPLOAD), "wb") as f:        # a backup being restored
            f.truncate(gb)
        assert store.limit(2 * gb, d) == 2500 * mb
    finally:
        store.shutil.disk_usage = real


def test_totals_odometer():
    d = tempfile.mkdtemp()
    assert store.totals(d)["sessions"] == 0
    tid = store.save(a_session(), "s4", [], path=d)
    store.save(a_session(), "s4", [], path=d)
    t = store.totals(d)
    assert t["sessions"] == 2 and t["distance_m"] == 2 * 5176 and t["strokes"] > 0 and t["duration_s"] > 0
    store.delete(tid, d)                                      # deleting a session keeps the odometer
    assert store.totals(d)["sessions"] == 2
    r = store.reset_totals(d)
    assert r["sessions"] == 0 and store.totals(d)["distance_m"] == 0 and store.totals(d)["since"] == r["since"]
    store.save(a_session(), "s4", [], path=d)
    assert store.totals(d)["sessions"] == 1
    assert store.listing(d)["totals"]["sessions"] == 1


def test_totals_start_from_sessions_saved_before():
    d = tempfile.mkdtemp()
    store.save(a_session(), "s4", [], path=d)
    store.save(a_session(), "sr", [], path=d)
    os.remove(os.path.join(d, "totals.json"))                 # sessions from before totals.json existed
    t = store.totals(d)
    assert t["sessions"] == 2 and t["since"] == a_session()["summary"]["start"]
    with open(os.path.join(d, "totals.json"), "w") as f:
        f.write("{broken")
    assert store.totals(d)["sessions"] == 2


def test_recorder_reads_the_values_and_saves_on_stop():
    d = tempfile.mkdtemp()
    q = LatestDeque(maxlen=1)
    rec = recorder.Recorder([LatestDeque(maxlen=1), q], "ftms", ["BLE"], path=d, live=lambda: True,
                                maintenance_path=False)
    for t, v in rows(seconds=200):
        q.append(v)
        q.popleft()                     # the BLE thread empties the deque: latest stays
        rec.tick(now=t)
    rec.stop()
    assert len(store.ids(d)) == 1
    fit = read_fit(open(store.fit_path(store.ids(d)[0], d), "rb").read())
    assert fit[0][1][1] == fitfile.MANUFACTURER_DEVELOPMENT


def test_recorder_never_raises_on_save_errors():
    path = os.path.join(tempfile.mkdtemp(), "file")
    open(path, "w").close()             # a file where the folder should be
    q = LatestDeque(maxlen=1)
    rec = recorder.Recorder([q], "s4", [], path=path, live=lambda: True,
                                maintenance_path=False)
    for t, v in rows(seconds=150):
        q.append(v)
        rec.tick(now=t)
    rec.stop()                          # logs a warning, no exception


def test_export():
    d = tempfile.mkdtemp()
    alex = {"id": "a1", "name": "Alex"}
    first = 1_790_000_000
    made = []
    for n, who in enumerate((alex, None, alex)):
        s = a_session()
        length = s["summary"]["end"] - s["summary"]["start"]
        s["summary"].update(start=first + n * 86400, end=first + n * 86400 + length)
        made.append(store.save(s, "s4", ["ble"], path=d, athlete=who))

    def names(*args, **kw):
        return [name for name, _when, _data in store.export(*args, path=d, **kw)]

    def fits(*which):
        return [store.fit_name(made[n]) for n in which]

    assert names() == fits(0, 1, 2)                                      # oldest first
    assert names(first + 86400, first + 2 * 86400) == fits(1)            # the end is not in it
    assert names(athlete="a1") == fits(0, 2) and names(athlete="guest") == fits(1)
    assert names(athlete="guest", known=["a2"]) == fits(0, 1, 2)         # Alex was removed
    kinds = [{"type": "distance", "target": 1000, "done": True}, None, {"type": "time", "target": 1800}]
    for tid, kind in zip(made, kinds):                                   # one kind of training
        with open(os.path.join(d, tid + ".json")) as f:
            s = json.load(f)
        if kind:
            s["rowing"] = kind
        else:
            s.update(distance_m=4321, splits=[])
        with open(os.path.join(d, tid + ".json"), "w") as f:
            json.dump(s, f)
    assert [t["what"] for t in store.listing(d)["trainings"]] == ["time-1800", "free", "distance-1000"]
    assert names(rowed="distance-1000") == fits(0) and names(rowed="free") == fits(1)
    assert store.what({"type": "free", "target": None, "planned": True, "app": True}) == "free"        # Just row, with an app beside it
    assert store.what({"type": "free", "target": None, "planned": False, "app": True}) == "app"
    assert store.what({"type": "free", "target": None, "planned": False}) == "free"                    # an older one too
    assert store.what({"type": "distance", "target": 1000, "planned": False, "app": True}) == "distance-1000"
    assert [t["record"] for t in store.listing(d)["trainings"]] == [False, False, True]      # the 30 min were stopped early
    assert names(rowed="records") == fits(0) and names(athlete="guest", rowed="records") == []
    assert names(athlete="a1", rowed="free") == [] and names(rowed="distance-100") == []
    os.remove(os.path.join(d, made[0] + ".data.gz"))                     # an older one: no strokes
    assert names(strokes=True) == [store.fit_name(t, True) for t in made[1:]]
    assert [t["rowing_fit"] for t in store.listing(d)["trainings"]] == [True, True, False]
    files = store.export(path=d)
    next(files)
    store.delete(made[1], d)                                             # deleted during the download
    assert [f[0] for f in files] == fits(2)


# --- web API -------------------------------------------------------------------------------

def test_weight_for_watts_per_kg(tmp_path):
    d, path = str(tmp_path / "t"), str(tmp_path / "athletes.json")
    athletes.add({"name": "Alex", "weight_kg": 80}, path)
    a = athletes.load(path)["athletes"][0]
    kept = store.load(store.save(a_session(), path=d, athlete=a), d)
    assert kept["weight_kg"] == 80
    athletes.update(a["id"], {"name": "Alex", "weight_kg": 75}, path)
    assert athletes.with_weight(kept, path)["weight_kg"] == 80            # as it was that day
    old = {k: v for k, v in kept.items() if k != "weight_kg"}
    assert athletes.with_weight(old, path)["weight_kg"] == 75             # not kept then: today's
    guest = store.load(store.save(a_session(), path=d), d)
    assert athletes.with_weight(guest, path)["weight_kg"] is None
    assert athletes.with_weight(None, path) is None


def test_web_api():
    import server
    d = tempfile.mkdtemp()
    old = store.TRAININGS_DIR
    store.TRAININGS_DIR = d
    httpd = server.Server(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % httpd.server_address[1]

    def get(path):
        return urllib.request.urlopen(base + path, timeout=5)

    def post(path, body):
        req = urllib.request.Request(base + path, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        return urllib.request.urlopen(req, timeout=5)

    try:
        assert json.load(get("/api/trainings"))["trainings"] == []
        tid = store.save(a_session(), "s4", ["ble"])
        assert [t["id"] for t in json.load(get("/api/trainings"))["trainings"]] == [tid]
        assert json.load(get("/api/trainings/" + tid))["distance_m"] == 5176
        r = get("/api/trainings/%s.fit" % tid)
        assert r.headers["Content-Type"] == "application/vnd.ant.fit"
        assert 'filename="%s"' % store.fit_name(tid) in r.headers["Content-Disposition"]
        read_fit(r.read())
        r = get("/api/trainings/%s.rowing.fit" % tid)         # the one with a record per stroke
        assert r.headers["Content-Type"] == "application/vnd.ant.fit" and r.read()[8:12] == b".FIT"
        assert 'filename="%s"' % store.fit_name(tid, True) in r.headers["Content-Disposition"]
        assert json.loads(get("/api/trainings/" + tid).read())["rowing_fit"] is True
        some = json.load(get("/api/trainings/some?ids=%s,nope,20200101-000000" % tid))["trainings"]      # several at once
        assert some == [json.load(get("/api/trainings/" + tid))]
        assert json.load(get("/api/trainings/some")) == {"trainings": []}
        r = get("/api/trainings/export?kind=fit&period=2026-12")
        assert 'filename="pirowflo-2026-12.zip"' in r.headers["Content-Disposition"]
        z = zipfile.ZipFile(io.BytesIO(r.read()))
        assert z.testzip() is None and z.namelist() == [store.fit_name(tid)]
        assert z.read(z.namelist()[0]) == get("/api/trainings/%s.fit" % tid).read()
        r = get("/api/trainings/export?kind=rowing&period=..%2F%22x")
        assert 'filename="pirowflo-trainings-rowing.zip"' in r.headers["Content-Disposition"]
        assert zipfile.ZipFile(io.BytesIO(r.read())).namelist() == [store.fit_name(tid, True)]
        for query, code in (("from=x", 400), ("to=5", 404), ("athlete=a9", 404), ("what=distance-100", 404)):
            try:
                get("/api/trainings/export?" + query)
                raise AssertionError(query)
            except urllib.error.HTTPError as e:
                assert e.code == code
        g = json.load(get("/api/trainings/%s/graphs" % tid))
        assert len(g["watts"]) == -(-g["seconds"] // g["step"]) <= 600 and max(g["watts"]) > 0
        for bad in ("/api/trainings/nope", "/api/trainings/..%2Fdevices.fit"):
            try:
                get(bad)
                raise AssertionError(bad)
            except urllib.error.HTTPError as e:
                assert e.code == 404
        try:
            post("/api/trainings/delete", {"id": "nope"})
            raise AssertionError("deleted nothing")
        except urllib.error.HTTPError as e:
            assert e.code == 400
        assert json.load(get("/api/trainings"))["totals"]["sessions"] == 1
        assert json.load(post("/api/trainings/delete", {"id": tid}))["ok"]
        assert store.ids() == []
        assert json.load(post("/api/trainings/reset-totals", {}))["totals"]["sessions"] == 0
        assert json.load(get("/api/trainings"))["totals"]["sessions"] == 0
    finally:
        httpd.shutdown()
        store.TRAININGS_DIR = old


if __name__ == "__main__":
    import pytest
    sys.exit(pytest.main([__file__, "-q"]))


def test_manufacturer_is_the_real_rower_when_known():
    m = fitfile.manufacturer_for
    assert m("s4") == m("sr") == fitfile.MANUFACTURER_WATERROWER
    assert m("ftms") == m("ftms", name="Some rower") == fitfile.MANUFACTURER_DEVELOPMENT
    assert m("ftms", name="PM5 430000000 Row") == fitfile.MANUFACTURER_CONCEPT2
    assert m("ftms", rower_type="waterrower") == fitfile.MANUFACTURER_WATERROWER      # ComModule, app rebroadcast
    assert m("sr", rower_type="air") == fitfile.MANUFACTURER_DEVELOPMENT             # Maintenance type wins
    assert m("ftms", rower_type="air", name="PM5 Row") == fitfile.MANUFACTURER_CONCEPT2


def test_store_uses_the_tags_for_the_manufacturer():
    d = tempfile.mkdtemp()
    tid = store.save(a_session(), "ftms", [], path=d, tags={"input_name": "PM5 Row", "rower_type": "air"})
    fit = read_fit(open(store.fit_path(tid, d), "rb").read())
    assert fit[0][1][1] == fitfile.MANUFACTURER_CONCEPT2
    assert "input_name" not in store.load(tid, d) and "rower_type" not in store.load(tid, d)


def test_how_times_and_dates_are_written(tmp_path):
    path = str(tmp_path / "trainings")
    tid = "20261223-181500-2"
    assert store.dates(path) == {"clock": "24", "dates": "dmy"}        # unless chosen otherwise
    assert store.fit_name(tid, path=path) == "pirowflo-23-12-2026-181500-2.fit"
    store.set_protect(False, path)
    store.set_dates("12", path=path)
    store.set_dates(dates="mdy", path=path)
    assert store.dates(path) == {"clock": "12", "dates": "mdy"} and store.protect(path) is False
    assert store.fit_name(tid, True, path) == "pirowflo-12-23-2026-181500-2-rowing.fit"
    store.set_protect(True, path)                                       # leaves them alone
    assert store.dates(path) == {"clock": "12", "dates": "mdy"}
    for wrong in ({}, {"clock": 24}, {"dates": "ymd"}, {"dates": ["dmy"]}):
        with pytest.raises(ValueError):
            store.set_dates(path=path, **wrong)


def test_stroke_rate_with_one_decimal(tmp_path):
    path = str(tmp_path)
    def rowed():
        rs = [dict(r, spm=20.5 if i % 4 else 20.0, strokes=i // 3) for i, r in enumerate(stepped(1100))]
        return session.build(rs, T0)
    def change(tid, **new):
        name = os.path.join(path, tid + ".json")
        with open(name) as f:
            s = json.load(f)
        s.update(new, splits=[dict(x, spm=round(x["spm"])) for x in s["splits"]])
        with open(name, "w") as f:
            json.dump(s, f)
    tid = store.save(rowed(), "sr", ["ble"], path=path)
    assert store.load(tid, path)["avg_spm"] == 20.4
    assert not store.fine_rate(tid, path)                       # nothing to do
    change(tid, avg_spm=20)                                     # as it was saved before
    store.bring_up_to_date(path)
    s = store.load(tid, path)
    assert s["avg_spm"] == 20.4 and {x["spm"] for x in s["splits"]} == {20.4}
    change(tid, avg_spm=24)                                     # doesn't fit its seconds: stays
    assert store.fine_rate(tid, path) and store.load(tid, path)["avg_spm"] == 24
    os.remove(os.path.join(path, tid + ".data.gz"))             # an older one without its seconds
    s = store.load(tid, path)
    exact = round(s["strokes"] * 60 / s["duration_s"], 1)
    change(tid, avg_spm=round(exact))
    store.fine_rate(tid, path)
    assert store.load(tid, path)["avg_spm"] == exact
