"""Tests for the exact moment of each stroke: from the SmartRow and the S4 through the saved training to the
Rowing FIT. All values are made up.
Run with: python -m pytest src/testing/test_stroke_times.py
"""

import gzip
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))

from adapters.trainings import fitfile, journal, recorder, rowing, rowingfit, store  # noqa: E402
from test_journal import Rig, values  # noqa: E402
from test_rowingfit import of, read  # noqa: E402
from test_s4_values import FakeRower, _smartrow_logger, _with_checksum  # noqa: E402
from adapters.s4 import wrtobleant  # noqa: E402

MS, DRIVE, RECOVERY = "TimestampMs", "StrokeDriveTime", "StrokeRecoveryTime"


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def smartrow():
    d = _smartrow_logger()
    d.clock = Clock()
    return d


def pull(d, count, metres=10, parts="xyz", counts=1):
    """One made-up stroke (counts 0: its count is lost)."""
    d.clock.now += 0.5
    for p in parts:
        d.on_row_event(_with_checksum("%s%05d#%%')+-/1" % (p, metres)))
        d.clock.now += 0.1
    d.clock.now += 0.3
    for _ in range(counts):
        d.on_row_event(_with_checksum("d%05d205%4d " % (metres, count)))
        d.clock.now += 0.5
    d.clock.now += 1.4 - 0.5 * counts


def ends(d):
    return [(e[0], round(e[1] - 1000, 3), e[2]) for e in d.WRValues["stroke_ends"]]


def test_smartrow_times():
    d = smartrow()
    for n in range(1, 4):
        pull(d, n, n * 10)
    assert ends(d) == [(1, 0.5, 10), (2, 3.0, 20), (3, 5.5, 30)]


def test_smartrow_lost_messages_and_reset():
    d = smartrow()
    pull(d, 1)
    pull(d, 2, parts="xz")              # its curve is not complete
    pull(d, 3, counts=2)
    pull(d, 4, counts=0)
    d.on_row_event(_with_checksum("d00010205   5 "))        # that is the next stroke already
    pull(d, 5)
    assert [e[0] for e in ends(d)] == [1, 3, 5]
    d.clock.now -= 2
    pull(d, 5)                          # the same curve once more
    pull(d, 6)
    assert ends(d)[2][1] == 10.4 and [e[0] for e in ends(d)] == [1, 3, 5, 6]
    pull(d, 1)                          # reset
    pull(d, 2)
    assert [e[0] for e in ends(d)] == [1, 2]
    d.forget_strokes()
    assert not ends(d)
    for n in range(1, 30):
        pull(d, n)
    assert [e[0] for e in ends(d)] == list(range(22, 30))


def test_smartrow_reset_after_one_stroke():
    d = smartrow()
    pull(d, 1)
    d.on_row_event(_with_checksum("d00000000   0 "))
    pull(d, 1)
    assert ends(d) == [(1, 3.0, 10)]


def s4():
    rower = FakeRower()
    d = wrtobleant.DataLogger(rower)
    d.clock = Clock()

    def at(t, line):
        d.clock.now = 1000 + t
        rower.send(line)
    return d, at


def test_s4_times():
    for counted_at in (0.1, 1.2):       # the count goes up during the pull or after it
        d, at = s4()
        for n in range(4):
            at(n * 3, b"SS\r\n")
            at(n * 3 + 1, b"SE\r\n") if counted_at > 1 else None
            at(n * 3 + counted_at, b"IDD140%04X\r\n" % (n + 1))
            at(n * 3 + 1, b"SE\r\n") if counted_at < 1 else None
            at(n * 3 + 2.5, b"PING\r\n")
        got = d.get_WRValues()["stroke_ends"]
        assert [(e[0], e[1] - 1000, e[3], e[4]) for e in got] == [(1, 1, 1, None), (2, 4, 1, 2), (3, 7, 1, 2), (4, 10, 1, 2)]


def test_s4_small_movements_are_no_strokes():
    d, at = s4()
    at(0, b"SS\r\n")
    at(0.5, b"IDD1400001\r\n")
    at(1, b"SE\r\n")
    at(2.2, b"SS\r\n")                  # not counted by the S4
    at(2.3, b"SE\r\n")
    at(4, b"PING\r\n")
    at(20, b"SS\r\n")
    at(20.5, b"IDD1400002\r\n")
    at(21, b"SE\r\n")
    at(23, b"PING\r\n")
    assert [(e[0], e[1] - 1000, e[4]) for e in d.WRValues["stroke_ends"]] == [(1, 1, None), (2, 21, None)]
    at(24, b"IDD1400000\r\n")          # reset on the S4 itself
    at(25, b"SS\r\n")
    at(25.5, b"IDD1400001\r\n")
    at(26, b"SE\r\n")
    at(28, b"PING\r\n")
    assert [e[0] for e in d.WRValues["stroke_ends"]] == [1]
    d._reset_state()
    assert d.WRValues["stroke_ends"] == ()


def timed(n, drive=None, recovery=None, lost=()):
    """values() of test_journal.py with the end of each pull, 0.35 s before the second it is seen in. The monitor
    counts on from 90 strokes and 700 m."""
    last = 90 + n // 3
    return dict(values(n), stroke_ends=tuple((s, 1000 + (s - 90) * 3 - 0.35, 700 + (s - 90) * 12 - 1, drive, recovery)
                                             for s in range(last - 7, last + 1) if s not in lost))


class TimedRig(Rig):
    more = {}

    def row(self, seconds, moving=True):
        for _ in range(seconds):
            self.src.append(timed(self.n, **self.more))
            self.rec.tick(now=self.now)
            self.n, self.now = self.n + moving, self.now + 1


def rowing_fit(r):
    tid = store.ids(r.folder)[0]
    return store.load(tid, r.folder), read(store.rowing_fit(tid, r.folder))


def check(msgs, start, lost=()):
    rs = of(msgs, fitfile.RECORD)
    assert [x[19] for x in rs] == list(range(1, len(rs) + 1))
    for x in rs:
        if x[19] + 90 in lost:
            assert MS not in x                      # not known: whole seconds, as before
            continue
        at = start + 3 * x[19] - 0.35
        assert abs(x[253] + fitfile.FIT_EPOCH + x[MS] / 1000 - at) < 0.002 and 0 <= x[MS] <= 999
        assert x[5] == (x[19] * 12 - 1) * 100
    assert all(b[253] > a[253] and b[5] > a[5] for a, b in zip(rs, rs[1:]))
    return rs


def test_rowing_fit_has_the_times():
    r = TimedRig()
    r.more = {"drive": 0.9, "recovery": 2.1, "lost": (100, 101)}
    r.row(200)
    r.rec.end("end")
    s, msgs = rowing_fit(r)
    rs = check(msgs, s["start"], (100, 101))
    assert len(rs) == 66 and rs[0][DRIVE] == 900 and rs[0][RECOVERY] == 2100 and DRIVE not in rs[10 - 1]


def test_the_normal_fit_does_not_change():
    files = []
    for rig in (Rig, TimedRig):
        r = rig()
        r.row(200)
        r.rec.end("end")
        tid = store.ids(r.folder)[0]
        s = store.load(tid, r.folder)
        files.append((store.fit_file(tid, path=r.folder), {k: v for k, v in s.items()}))
    assert files[0] == files[1]


def test_times_survive_a_power_cut():
    r = TimedRig()
    r.row(245)
    r.power_cut()
    assert recorder.recover(**r.args) == 1
    s, msgs = rowing_fit(r)
    assert len(check(msgs, s["start"])) >= 70


def test_set_distance_done_in_the_middle_of_a_pull():
    r = TimedRig()
    rowing.save_plan({"type": "distance", "parts": [{"k": "work", "m": 502}]}, r.plan, now=1797000990)
    r.row(140)
    s, msgs = rowing_fit(r)
    assert s["distance_m"] == 502
    rs, end = of(msgs, fitfile.RECORD), of(msgs, fitfile.SESSION)[0]
    assert max(x[5] for x in rs) <= 50200 and all(x[253] <= end[253] for x in rs)
    assert all(a[253] <= b[253] and a[5] <= b[5] for a, b in zip(rs, rs[1:]))


def test_times_from_before_a_reset_are_not_used():
    r = TimedRig()
    r.row(60)
    old = r.src.latest["stroke_ends"]
    r.src.append(dict(values(0), total_strokes=0, total_distance_m=0, stroke_ends=old))
    r.rec.tick(now=r.now)
    for n in range(1, 60):
        r.now += 1
        r.src.append(dict(values(n), total_strokes=n // 3, total_distance_m=n * 4, stroke_ends=old))
        r.rec.tick(now=r.now)
    assert not any(x.get("ends") for x in r.rec.tracker.records)


def test_older_versions_read_the_file():
    """The extra lines are {...} lines, which every version takes as facts."""
    session = {"summary": {"start": 1000}, "records": [
        dict({c: 1 for c in journal.COLUMNS}, t=1001 + i, curve=None, ends=[[i + 1, 1001.25 + i, 4.0, None, None]])
        for i in range(3)]}
    lines = gzip.decompress(journal.pack(session)).decode().splitlines()
    assert [isinstance(json.loads(x), dict) for x in lines] == [True] + [False, True] * 3
    facts, records = journal.unpack(journal.pack(session))
    assert "strokes" not in facts and [r["ends"] for r in records] == [[[i + 1, 1.25 + i, 4, None, None]] for i in range(3)]
