"""Tests for the pull to recovery ratio: for a SmartRow (smartrow/rhythm.py),
saved with a training and shown. All values are made up.
Run with: python -m pytest src/testing/test_rhythm.py
"""

import gzip
import json
import os
import random
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))

from adapters.screen import draw  # noqa: E402
from adapters.smartrow.rhythm import LATE_S, Rhythm  # noqa: E402
from adapters.trainings import graphs, journal, recorder, store  # noqa: E402
from test_journal import Rig, values  # noqa: E402
from test_s4_values import _with_checksum  # noqa: E402
from test_stroke_times import smartrow  # noqa: E402


def row(spm, pull, strokes=16, seed=1, start=1000.0):
    """Made-up strokes: [(moment, metres, whether a pull ended)]."""
    dice, whole = random.Random(seed), 60 / spm
    slow = 2.5
    fast = (4.2 * whole - slow * (whole - pull)) / pull
    out, t, metres = [], start, 0.0
    for _ in range(strokes):
        end, over, sent = t + pull, t + whole, False
        while t < over:
            step = min(dice.uniform(0.05, 0.15), over - t)
            in_pull = max(0, min(t + step, end) - t)
            metres += in_pull * fast + (step - in_pull) * slow
            t += step
            curve = t >= end + LATE_S and not sent
            sent = sent or curve
            out.append((t, int(metres), curve))
    return out


def last(messages, rhythm=None):
    rhythm, arrived, got = rhythm or Rhythm(), None, []
    for t, metres, curve in messages:
        rhythm.note(t, metres)
        if curve:
            arrived = t
        if arrived and t - arrived >= 0.25:
            got.append(rhythm.pull(arrived))
            arrived = None
    return got


def test_pull_and_recovery():
    for spm, pull in ((18, 1.1), (20, 1.0), (24, 0.9), (28, 0.8), (34, 0.75), (20, 1.4)):
        for seed in range(4):
            got = last(row(spm, pull, seed=seed))
            assert got[:4] == [None] * 4 and got[-1]
            assert abs(got[-1][0] - pull) <= 0.16, (spm, pull, got[-1])
            assert abs(sum(got[-1]) - 60 / spm) < 0.1


def test_a_rest_and_a_reset_start_again():
    rhythm = Rhythm()
    assert last(row(20, 1.0), rhythm)[-1]
    later = [(t + 60, metres + 200, curve) for t, metres, curve in row(20, 1.0)]
    got = last(later, rhythm)
    assert got[:4] == [None] * 4 and got[-1]
    got = last(row(20, 1.0, start=1200.0), rhythm)
    assert got[:4] == [None] * 4 and got[-1]


def test_an_even_wheel_has_no_pull():
    assert last([(1000 + i / 10, int(i * 0.42), i % 30 == 29) for i in range(600)])[-1] is None


def test_smartrow_values():
    d = smartrow()
    stroke, count_at = 0, None
    for t, metres, curve in row(20, 1.0):
        d.clock.now = t
        d.on_row_event(_with_checksum("c%05d150 1500" % metres))
        if curve:
            stroke, count_at = stroke + 1, t + 0.3
            for part in "xyz":
                d.on_row_event(_with_checksum("%s%05d#%%')+-/1" % (part, metres)))
        if count_at and t >= count_at:
            d.on_row_event(_with_checksum("d%05d100%4d " % (metres, stroke)))
            count_at = None
    v = d.values()
    assert abs(v["drive_time"] - 1.0) <= 0.16 and abs(v["drive_time"] + v["recovery_time"] - 3) < 0.1
    assert v["stroke_ratio"] == round(v["recovery_time"] / v["drive_time"], 1)
    assert all(e[3] is None for e in v["stroke_ends"])         # an average is not the time of one stroke
    d.last_stroke_time -= 60
    assert d.values()["stroke_ratio"] == 0                      # nobody rows
    d.forget_strokes()
    assert d.WRValues["drive_time"] == 0


class RhythmRig(Rig):
    def row(self, seconds, moving=True, drive=1.0, recovery=2.0):
        for _ in range(seconds):
            self.src.append(dict(values(self.n), drive_time=drive, recovery_time=recovery))
            self.rec.tick(now=self.now)
            self.n, self.now = self.n + moving, self.now + 1


def test_saved_with_the_training():
    for cut in (False, True):
        r = RhythmRig()
        r.row(20, drive=0.0, recovery=0.0)
        r.row(110)
        r.row(105, drive=0.8, recovery=2.0)
        if cut:
            r.power_cut()
            assert recorder.recover(**r.args) == 1
        else:
            r.rec.end("end")
        tid = store.ids(r.folder)[0]
        records, extras = store.records(tid, r.folder), store.load(tid, r.folder)["extras"]
        assert {(x["drive"], x["recovery"]) for x in records} == {(0, 0), (1, 2), (0.8, 2)}
        assert 0.85 < extras["drive_s"] < 0.95 and extras["recovery_s"] == 2
        g = graphs.lines(records)
        assert g["pull"][5] is None and (g["pull"][60], g["recovery"][60]) == (1, 2) and g["pull"][160] == 0.8
        assert [r[0] for r in g["rhythm"]][:1] == [500] and g["rhythm"][0][1:] == [1, 2, 20]
        assert [x[0] for x in g["strokes"]] == list(range(1, records[-1]["strokes"] + 1))        # one for every stroke
        assert {x[2] for x in g["strokes"]} == {12.0}


def test_trainings_of_before_are_corrected_once():
    """Only for a SmartRow, and however often it is asked for."""
    for interface, want in (("sr", (0.87, 2.13)), ("s4", (1.0, 2.0))):
        r = RhythmRig()
        r.row(120)
        r.rec.end("end")
        tid = store.ids(r.folder)[0]
        name = os.path.join(r.folder, tid)
        with open(name + ".data.gz", "rb") as f:
            text = gzip.decompress(f.read()).decode()
        assert '{"pulls":[1,2]}' in text
        with open(name + ".data.gz", "wb") as f:
            f.write(gzip.compress(text.replace('"pulls"', '"rhythm"').encode()))
        s = dict(store.load(tid, r.folder), interface=interface)
        s.pop("pull_on_time", None)
        with open(name + ".json", "w") as f:
            json.dump(s, f)
        for _ in range(3):
            store.bring_up_to_date(r.folder)
            extras = store.load(tid, r.folder)["extras"]
            assert (extras["drive_s"], extras["recovery_s"]) == want
            assert {(x["drive"], x["recovery"]) for x in store.records(tid, r.folder)} == {want}
        assert store.add(tid, "note", 1, r.folder)              # saved again: still once
        assert {x["drive"] for x in store.records(tid, r.folder)} == {want[0]}
        back = store.put(tid, store.load(tid, r.folder), {".data.gz": open(name + ".data.gz", "rb").read()}, r.folder)
        assert back != tid and store.load(back, r.folder)["extras"]["drive_s"] == want[0]
        assert {x["drive"] for x in store.records(back, r.folder)} == {want[0]}


def test_a_session_of_before_that_was_never_saved():
    text = journal.header({}) + '{"interface":"sr"}\n[1,4,1,0,20,150,0,4,0,0,0]\n{"rhythm":[1,2]}\n'
    with tempfile.TemporaryDirectory() as folder:
        with open(os.path.join(folder, "running-1.jsonl"), "w") as f:
            f.write(text)
        (_, facts, records), = journal.left_over(folder)
    assert (records[0]["drive"], records[0]["recovery"]) == (0.87, 2.13) and "old_pulls" not in facts


def test_500_m_with_a_short_rest():
    def rows(metres):
        return [{"distance_m": 4.0 * i, "drive": 1.0, "recovery": 2.0, "spm": 20} for i in range(1, metres // 4 + 1)]
    assert [r[0] for r in graphs.rhythm(rows(1000))] == [500, 1000]
    assert [r[0] for r in graphs.rhythm(rows(1048))] == [500, 1000]                # 48 m are too few
    assert [r[0] for r in graphs.rhythm(rows(1200))] == [500, 1000, 1200]


def test_without_a_ratio():
    r = Rig()
    r.row(120)
    r.rec.end("end")
    tid = store.ids(r.folder)[0]
    assert "drive_s" not in store.load(tid, r.folder)["extras"]
    records = store.records(tid, r.folder)
    assert set(graphs.lines(records)["pull"]) == {None} and graphs.lines(records)["rhythm"] == []
    assert "pulls" not in journal.encode(records, 0)[0]
    for x in records:                                     # as from a file of before
        del x["drive"], x["recovery"]
    assert set(graphs.lines(records)["pull"]) == {None} and graphs.lines(records)["rhythm"] == []


def test_small_screen():
    assert draw.small_line({"ratio": 2.0, "drive_s": 1.0}).endswith("1.0s 1:2.0")          # S4
    smart = {"stroke_length_cm": 140, "work_j": 400, "force_n": 500}
    assert draw.small_line(dict(smart, ratio=2.0, drive_s=1.0)) == draw.small_line(smart)
