"""Tests for the rowing page: adapters/trainings/rowing.py, its web API and the countdown in
adapters/web/static/rowing-engine.js (needs node, skipped without it). All values are made up.
Run with: python src/testing/test_rowing.py (or pytest)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "adapters", "web"))

import server  # noqa: E402
from adapters import athletes  # noqa: E402
from adapters.trainings import recorder, rowing, session, store  # noqa: E402

ALEX = athletes.make_athlete("a1", "Alex", max_hr=200, ftp=200, weight_kg=80, sex="m")
START = 1797000000
CURVE = [0, 100, 300, 500, 600, 500, 400, 300, 200, 150, 100, 80, 60, 40, 20, 10] + [0] * 8


def tmp(name="plan.json"):
    return os.path.join(tempfile.mkdtemp(), name)


def refused(fn, *args):
    try:
        fn(*args)
    except ValueError:
        return True
    return False


def rowed(blocks, start=START):
    """A session from [(seconds, m/s, watts, heart rate), ...]."""
    records, t, d = [], start, 0.0
    for n, (seconds, speed, watts, hr) in enumerate(blocks):
        for _ in range(seconds):
            t += 1
            d += speed
            stroke = (t - start) // 3
            records.append({"t": t, "distance_m": d, "strokes": stroke, "kcal": (t - start) / 5, "spm": 20,
                            "watts": watts, "hr": hr, "speed": speed, "stroke_length": 100, "work": watts * 3,
                            "force": 600, "curve": [x * watts / 200 + (stroke % 2) for x in CURVE]})
    return session.build(records, start)


# --- the plan ---

def test_plan_is_checked():
    ok = {"type": "distance", "parts": [{"k": "work", "m": 500, "name": "x"}] * 4}
    assert rowing.clean_plan(ok)["parts"][0] == {"k": "work", "m": 500.0}
    for bad in (None, {}, {"type": "x", "parts": []}, {"type": "distance", "parts": []}, {"type": "free", "parts": [{"k": "work", "s": 5}]},
                {"type": "hiit", "parts": [{"k": "work"}]}, {"type": "hiit", "parts": [{"k": "work", "s": 5, "m": 5}]},
                {"type": "hiit", "parts": [{"k": "jump", "s": 5}]}, {"type": "hiit", "parts": [{"k": "work", "s": -5}]},
                {"type": "hiit", "parts": [{"k": "work", "s": 5}] * 201}):
        assert refused(rowing.clean_plan, bad), bad


def test_plan_belongs_to_the_next_session():
    path, body = tmp(), {"type": "time", "parts": [{"k": "work", "s": 300}]}
    rowing.save_plan(body, path, now=1000)
    assert rowing.take_plan(900, path) is None           # that session was running before the plan
    assert rowing.take_plan(1010, path)["type"] == "time"
    assert rowing.take_plan(1010, path) is None          # only once
    rowing.save_plan(body, path, now=1000)
    assert rowing.take_plan(1000 + 4000, path) is None   # forgotten
    assert not os.path.exists(path)


def test_progress():
    path = tmp()
    rowing.save_plan({"type": "hiit", "parts": [{"k": "work", "s": 60}, {"k": "rest", "s": 30}]}, path, now=1000)
    assert not rowing.progress({"time": 999, "marks": []}, path)        # another plan
    assert rowing.progress({"time": 1000, "marks": [[60, 250]], "result": None}, path)
    assert refused(rowing.progress, {"time": 1000, "marks": [[60, 250], [50, 300]]}, path)
    assert refused(rowing.progress, {"time": 1000, "marks": [[1, 1], [2, 2], [3, 3]]}, path)
    assert rowing.take_plan(1001, path)["marks"] == [[60, 250]]


# --- the analysis ---

def test_distance_stops_at_the_finish():
    s = rowed([(400, 5, 200, 150), (60, 2, 50, 120)])       # 2.000 m in 400 s, then easy
    r = rowing.analyze(s, {"type": "distance", "parts": [{"k": "work", "m": 500.0}] * 4, "marks": []}, ALEX)
    assert (r["done"], r["target"], r["distance_m"], r["time_s"], r["pace_s"]) == (True, 2000, 2000, 400, 100)
    assert (r["watts"], r["max_watts"], r["hr"], r["max_hr"], r["spm"]) == (200, 200, 150, 150, 20)
    assert r["paces"] == [100.0] * 4
    assert r["best_watts"] == [[10, 200], [60, 200], [300, 200]]
    assert sum(r["hr_zones"]["time_s"]) == 400 and r["hr_zones"]["time_s"][2] == 400       # 150 of 200 = zone 3
    assert r["power_zones"]["ftp"] == 200 and sum(r["power_zones"]["time_s"]) == 400


def test_the_time_on_the_page_wins():
    s = rowed([(401, 5, 200, 150)])
    plan = {"type": "distance", "parts": [{"k": "work", "m": 2000.0}], "marks": [[399.6, 2000]], "result": [399.6, 2000]}
    assert rowing.analyze(s, plan)["time_s"] == 399.6


def test_stopped_early():
    r = rowing.analyze(rowed([(200, 5, 200, 150)]), {"type": "distance", "parts": [{"k": "work", "m": 500.0}] * 4})
    assert not r["done"] and r["distance_m"] == 1000 and r["target"] == 2000


def test_time_training():
    r = rowing.analyze(rowed([(605, 4, 150, 0)]), {"type": "time", "parts": [{"k": "work", "s": 300.0}] * 2}, ALEX)
    assert (r["done"], r["time_s"], r["distance_m"], r["target"]) == (True, 600, 2400, 600)
    assert r["hr_line"] == [] and "hr_zones" not in r


def test_hard_blocks():
    parts = [{"k": "warm", "s": 60.0}, {"k": "work", "m": 500.0}, {"k": "rest", "s": 60.0}, {"k": "work", "m": 500.0}]
    s = rowed([(60, 2, 40, 100), (100, 5, 200, 160), (60, 1, 20, 130), (100, 5, 240, 170)])
    r = rowing.analyze(s, {"type": "pyramid", "parts": parts}, ALEX)
    assert r["done"] and r["paces"] == [100.0, 100.0] and r["same"] == "w60s,w500m,r60s,w500m"
    assert r["force"]["best"]["peak"] in (720, 721) and 640 <= r["force"]["avg"]["peak"] <= 680   # without the easy parts
    assert r["force"]["best"]["at"] == 25                    # 4 x 6.25 cm of 100 cm


def test_skipped_part():
    parts = [{"k": "work", "s": 100.0}, {"k": "rest", "s": 100.0}, {"k": "work", "s": 100.0}]
    s = rowed([(100, 5, 200, 0), (20, 1, 20, 0), (100, 5, 200, 0)])
    r = rowing.analyze(s, {"type": "hiit", "parts": parts, "marks": [[100, 500], [120, 520]]})
    assert r["done"] and r["paces"] == [100.0, 100.0]


def test_without_a_plan_or_pulley():
    s = rowed([(200, 5, 200, 0)])
    for rec in s["records"]:
        rec["curve"] = None
    r = rowing.analyze(s)
    assert r["type"] == "free" and not r["done"] and r["force"] is None and r["target"] is None and not r["planned"]
    assert rowing.analyze(s, {"type": "free", "parts": [], "marks": []})["planned"]        # "Just row" on the page


def test_vo2max():
    assert rowing.vo2max(420, 2000, ALEX) == round((10.96 * 2.8 * (2000 / 420) ** 3 + 1168) / 80, 1)
    assert rowing.vo2max(420, 2000, dict(ALEX, weight_kg=None)) is None
    assert rowing.vo2max(100, 500, ALEX) is None               # too short
    done = {"type": "distance", "done": True, "t": 420, "m": 2000}
    assert rowing.vo2max_of(done, ALEX) == (rowing.vo2max(420, 2000, ALEX), None)
    for r, who, why in ((done, athletes.GUEST, "Not for Guest"), (done, None, "The athlete was removed"),
                        (done, dict(ALEX, sex=None), "Needs your weight and sex"),
                        (dict(done, type="hiit"), ALEX, "Only for Distance and Time"),
                        (dict(done, done=False), ALEX, "Stopped before the end"),
                        (dict(done, t=100, m=500), ALEX, "Needs 4 min and 1.000 m")):
        assert rowing.vo2max_of(r, who) == (None, why)


def test_started_on_the_page_or_not():
    def planned(**saved):
        return rowing.row(dict({"id": "x", "start": START, "distance_m": 4321}, **saved))["planned"]
    assert not planned() and not planned(rowing=None)                    # from before the rowing page
    assert planned(rowing={"type": "free"})                              # not saved yet
    assert planned(rowing={"type": "free", "planned": True}) and not planned(rowing={"type": "free", "planned": False})


def test_history():
    def saved(day, **rowing_part):
        return dict(id="x%d" % day, start=START + day * 86400, athlete={"id": "a1"}, duration_s=1300, distance_m=5030,
                    splits=[{"distance_m": 5000, "full": True, "total_s": 1290}], rowing=rowing_part or None)
    full = dict(type="distance", target=5000, done=True, distance_m=5000)
    rows = [rowing.row(x) for x in (saved(0), saved(10, time_s=1200, **full), saved(20, time_s=1260, **full), saved(150, time_s=1260, **full))]
    assert (rows[0]["type"], rows[0]["target"], rows[0]["t"]) == ("distance", 5000, 1290)      # rowed before this page
    h = rowing.history(rows, ALEX)
    assert h[1]["vo2max"] == h[2]["vo2max"] > h[3]["vo2max"]     # the best of 90 days
    assert h[1]["vo2max_row"] > h[2]["vo2max_row"] == h[3]["vo2max_row"]      # each row its own, for the Progress page
    assert h[2]["vo2max_row"] < h[2]["vo2max"]
    assert rowing.history(rows, athletes.GUEST) == []


# --- recorder and web API ---

def test_only_one_training_is_the_record():
    def r(tid, kind, target, seconds, metres, done=True, athlete="a1"):
        return {"id": tid, "start": int(tid[1:]), "athlete": athlete, "type": kind, "target": target, "done": done, "t": seconds, "m": metres}
    rows = [r("t1", "distance", 3000, 740, 3000), r("t2", "distance", 3000, 720, 3000), r("t3", "distance", 3000, 760, 3000),
            r("t4", "distance", 3000, 720, 3000),                     # as good as t2, which was first
            r("t5", "distance", 3000, 300, 1200, done=False),         # stopped early
            r("t6", "distance", 3000, 900, 3000, athlete="a2"), r("t7", "time", 1800, 1800, 6500), r("t8", "time", 1800, 1800, 6700),
            r("t9", "free", None, 600, 2500), r("t10", "hiit", None, 600, 2500)]
    assert rowing.record_ids(rows) == rowing.record_ids(rows[::-1]) == {"t2", "t6", "t8"}
    assert rowing.record_ids([]) == set()


def test_recorder_uses_the_plan():
    from adapters.livestatus import LatestDeque
    folder, plan = tempfile.mkdtemp(), tmp()
    src = LatestDeque()
    rec = recorder.Recorder([src], "s4", ["ble"], path=folder, live=lambda: True, maintenance_path=False, athletes_path=tmp("a.json"), plan_path=plan)
    rowing.save_plan({"type": "distance", "parts": [{"k": "work", "m": 500}]}, plan, now=1)
    data = json.load(open(plan))
    values = lambda n: {"total_distance_m": 1000 + n * 5, "total_strokes": 50 + n // 3, "instantaneous pace": 100, "watts": 200, "stroke_rate": 40}
    import time
    data["time"] = time.time() - 200
    json.dump(data, open(plan, "w"))
    for n in range(0, 121):
        src.append(values(n))
        rec.tick(now=1000 + n)
    assert rec.end("end")
    r = store.load(store.ids(folder)[0], folder)["rowing"]
    assert r["type"] == "distance" and r["done"] and r["distance_m"] == 500 and 99 <= r["time_s"] <= 101
    assert store.rows(folder)[0]["target"] == 500


def saved_as(done, plan):
    """The training as saved, and as the Trainings page shows it (list, details)."""
    folder = tempfile.mkdtemp()
    tid = store.save(done, "sr", rowing=rowing.analyze(done, plan), path=folder)
    raw = store.load(tid, folder)
    return raw, store.listing(folder)["trainings"][0], store.shown(raw)


def test_trainings_page_shows_the_set_distance():
    plan = {"type": "distance", "parts": [{"k": "work", "m": 200}]}
    raw, row, full = saved_as(rowed([(51, 4, 150, 140)]), plan)           # the last value is past the end
    assert raw["distance_m"] == 204 and raw["splits"][-1]["distance_m"] == 204
    for x in (row, full):
        assert (x["distance_m"], x["duration_s"], x["pace_s"]) == (200, 50, 125)
    last = full["splits"][-1]
    assert (last["distance_m"], last["lap_m"], last["total_s"], last["pace_s"]) == (200, 200, 50, 125)
    # a split that is full: 503 m
    _raw, _row, full = saved_as(rowed([(126, 4, 150, 140)]), {"type": "distance", "parts": [{"k": "work", "m": 500}]})
    assert [(x["distance_m"], x["total_s"], x["full"]) for x in full["splits"]] == [(500, 125, True)]
    # a set time
    _raw, row, _full = saved_as(rowed([(62, 4, 150, 140)]), {"type": "time", "parts": [{"k": "work", "s": 60}]})
    assert (row["distance_m"], row["duration_s"]) == (240, 60)


def test_the_list_knows_the_record():
    plan = {"type": "distance", "parts": [{"k": "work", "m": 200}]}
    assert saved_as(rowed([(51, 4, 150, 140)]), plan)[1]["record"] is True
    assert saved_as(rowed([(45, 4, 150, 140)]), plan)[1]["record"] is False           # stopped early


def test_trainings_page_shows_what_was_rowed_otherwise():
    done = rowed([(45, 4, 150, 140)])
    for plan in (None, {"type": "distance", "parts": [{"k": "work", "m": 200}]}, {"type": "hiit", "parts": [{"k": "work", "s": 20}]}):
        raw, row, full = saved_as(done, plan)                            # free, stopped early, hard blocks
        assert row["distance_m"] == 180 and row["duration_s"] == 45 and full == raw


def test_api_data():
    was = server.trainings.rows, server.athletes.load
    try:
        server.trainings.rows = lambda: [{"id": "1", "start": 5, "athlete": "a1", "type": "free", "done": False, "t": 1, "m": 1}]
        server.athletes.load = lambda: {"current": "guest", "athletes": [ALEX]}
        d = server.rowing_data()
        assert d["athlete"]["id"] == "guest" and d["rows"] == [] and d["newest"] == {"id": "1", "start": 5}
        d = server.rowing_data("1")
        assert d["athlete"]["id"] == "a1" and len(d["rows"]) == 1 and d["hr_highs"][-1] == 200
    finally:
        server.trainings.rows, server.athletes.load = was


# --- the countdown (JavaScript) ---

JS = r"""
const E = require(process.argv[1]), A = require("assert");
// rows at a speed (m/s), a value every second, from start values that are not zero
function row(run, seconds, speed, from) {
  const s = from || { t: 0, d: 3000 };
  if (!from) E.feed(run, { distance_m: 3000, strokes: 70, kcal: 10 }, 0);
  for (let i = 0; i < seconds; i++) { s.t++; s.d += speed; E.feed(run, { distance_m: s.d, strokes: 70 + s.t, kcal: 10 + s.t, heart_rate: 140 }, s.t * 1000); E.tick(run, s.t * 1000 + 500); }
  return s;
}
A.equal(E.metres(12345.6), "12.346 m"); A.equal(E.clock(3725), "1:02:05"); A.equal(E.span(90), "1:30 min");
// plans
let p = E.build("distance", { m: 1200, pace: 120 });
A.deepEqual(p.map(x => x.m), [500, 500, 200]); A.equal(E.planSeconds(p), 288);
p = E.build("pyramid", { unit: "time", lo: 60, hi: 180, rest: 0, rule: "half", warm: 5, cool: 0, pace: 120, own: { p2: { len: 200 } } });
A.deepEqual(p.map(x => x.s), [300, 60, 30, 120, 200, 180, 90, 120, 60, 60]); A.ok(p[4].own);
p = E.build("hiit", { hard: 40, easy: 20, rounds: 3, warm: 0, cool: 0, pace: 110 });
A.deepEqual(p.map(x => x.k), ["work", "rest", "work", "rest", "work"]);
// distance: waits, starts from the rower's own totals, finishes between two values
let run = E.newRun("distance", E.build("distance", { m: 1000, pace: 100 }), 210, 1);
E.feed(run, { distance_m: 3000, strokes: 70, kcal: 0 }, -5000); E.tick(run, -1000);
A.ok(!run.started && run.t === 0);
let s = row(run, 100, 4.9);
A.equal(run.marks.length, 0); let b = E.band(run, 5);
A.equal(b.big, "510 m"); A.ok(/^Finish in 3:2\d, \d+ s ahead of your record$/.test(b.line), b.line); A.ok(!b.hard);
row(run, 60, 4.9, s); b = E.band(run, 5); A.ok(b.hard); A.equal(b.line2, "Empty the tank, 3 s behind the target");
A.ok(!b.three);
s = row(run, 42, 4.9, s); b = E.band(run, 4.9); A.ok(b.three, b.big); A.equal(b.countName, "Stop watch in");
{ const at = Math.max(0, Math.ceil(1000 / 4.9 - run.t)); A.equal(b.count, at); }
E.tick(run, 1000 * (s.t + 60)); b = E.band(run, 4.9); A.ok(b.count > 0 && !run.fin);      // stopped just before the end
row(run, 18, 4.9, s); A.ok(Math.abs(run.fin.t - 1000 / 4.9) < 0.6, run.fin.t); A.equal(run.fin.d, 1000);
A.equal(E.band(run, 5).head, "New record"); A.ok(Math.abs(run.split - 500 / 4.9) < 0.6);
// a marathon: 85 parts, differences from a minute on in minutes
A.equal(E.gap(59.4), "59 s"); A.equal(E.gap(-126), "2:06"); A.equal(E.gap(3700), "1:01:40");
run = E.newRun("distance", E.build("distance", { m: 42195, pace: 125 }), 0, 1); A.equal(run.parts.length, 85); A.equal(run.parts[84].m, 195);
row(run, 600, 3); A.equal(E.band(run, 3).line2, "2:30 behind the target");
// time: ends by the clock, also between two values
run = E.newRun("time", E.build("time", { min: 5, pace: 120 }), 0, 1); s = row(run, 297, 4);
b = E.band(run, 4); A.equal(b.count, 3); A.equal(b.countName, "Stop watch in"); row(run, 6, 4, s);
A.equal(run.fin.t, 300); A.ok(Math.abs(run.fin.d - 1200) < 6, run.fin.d);
// parts with a pause, the 3-2-1 and skipping
run = E.newRun("hiit", E.build("hiit", { hard: 10, easy: 8, rounds: 2, warm: 0, cool: 0, pace: 110 }), 0, 1);
s = row(run, 15, 4); b = E.band(run, 4); A.equal(b.head, "Pause"); A.equal(b.big, "0:03"); A.ok(b.three && b.count === 3 && b.countName === "Get ready");
A.equal(b.line, "Next: hard 2 of 2, 10 s"); E.skip(run); A.equal(E.band(run, 4).head, "Hard 2 of 2");
row(run, 12, 4, s); A.equal(E.band(run, 4).head, "Training done"); A.equal(run.marks.length, 3);
// parts in metres count down by the pace
run = E.newRun("pyramid", E.build("pyramid", { unit: "dist", lo: 250, hi: 250, rest: 0, rule: "fixed", warm: 0, cool: 0, pace: 110 }), 0, 1);
row(run, 48, 5); b = E.band(run, 5); A.equal(b.big, "10 m"); A.equal(b.count, 2); A.ok(b.three);
// the race against the target pace: behind it, with a slow and a fast 500 m, then in front
run = E.newRun("distance", E.build("distance", { m: 2000, pace: 125 }), 0, 1);      // target 4 m/s
A.equal(E.race(run).ahead, null);
s = row(run, 150, 3.5); let r = E.race(run);
A.deepEqual(r.parts.map(x => x.won), [false, null, null, null]); A.ok(r.behind); A.ok(Math.abs(r.ahead.lead + 75) < 4, r.ahead.lead);
A.ok(r.parts[1].boat > r.parts[1].me && r.parts[1].boat < 0.25); A.equal(r.parts[0].boat, 1); A.equal(E.band(run, 4).gap, "19 s behind the target");
s = row(run, 160, 5, s); r = E.race(run);
A.deepEqual(r.parts.map(x => x.won), [false, true, null, null]); A.ok(!r.behind && r.ahead.lead > 70);
A.ok(r.parts[2].boat < r.parts[2].me && r.parts[2].boat > 0); A.ok(/ ahead of the target$/.test(E.band(run, 5).line2));
s.t += 60; E.feed(run, { distance_m: s.d, strokes: 400, kcal: 0 }, s.t * 1000); A.ok(run.behind);      // it rows on while you rest
// exactly at the target pace: level and green, although the metres come in steps
run = E.newRun("time", E.build("time", { min: 20, pace: 125 }), 0, 1); row(run, 330, 4); r = E.race(run);
A.ok(!run.behind); A.equal(r.parts[0].won, true); A.ok(Math.abs(r.parts[1].boat - r.parts[1].me) < 0.01); A.equal(E.band(run, 4).line2, "Level with the target");
// against your best: 500 s for 2.000 m, so at 125 on average
run = E.newRun("distance", E.build("distance", { m: 2000, pace: 500 / 2000 * 500 }), 500, 1); run.best = true;
row(run, 150, 3.5); b = E.band(run, 4); A.equal(b.line2, "19 s behind your record"); A.ok(/^Finish in [\d:]+$/.test(b.line), b.line);
run.alone = true; A.equal(E.race(run), null); b = E.band(run, 4); A.equal(b.line2, ""); A.ok(!b.gap);      // switched off
// every hard block is a race of its own, pauses and Just row have none
run = E.newRun("hiit", E.build("hiit", { hard: 20, easy: 10, rounds: 3, warm: 0, cool: 0, pace: 125 }), 0, 1);
s = row(run, 25, 5); A.equal(E.race(run).ahead, null); s = row(run, 15, 3, s); r = E.race(run);
A.deepEqual(r.parts.map(x => x.won), [true, null, null, null, null]); A.ok(r.behind && r.ahead.lead > -15);
A.equal(E.race(E.newRun("free", [], 0, 1)), null);
// a reset monitor doesn't take metres away; a page opened late starts at the right time
run = E.newRun("free", [], 0, 1); s = row(run, 10, 4); E.feed(run, { distance_m: 0, strokes: 0, kcal: 0 }, 11000); E.feed(run, { distance_m: 4, strokes: 1, kcal: 0 }, 12000); A.equal(run.d, 44);
run = E.newRun("free", [], 0, 1); E.feed(run, { distance_m: 0, strokes: 0, kcal: 0 }, 0); E.feed(run, { distance_m: 200, strokes: 20, kcal: 0 }, 60000, 40); A.equal(run.t, 41);
// a kept training goes on after a reload
run = E.newRun("distance", E.build("distance", { m: 1000, pace: 100 }), 0, 1); s = row(run, 20, 5); run = JSON.parse(JSON.stringify(run)); s.t = 100; s.d = 3500; row(run, 1, 5, s); A.equal(run.i, 1); A.ok(run.marks[0][0] > 95);
// strokes: one curve per stroke, the last six
run = E.newRun("free", [], 0, 1); E.feed(run, { distance_m: 0, strokes: 0, kcal: 0 }, 0);
for (let i = 1; i < 20; i++) E.feed(run, { distance_m: i * 5, strokes: i, kcal: 0, force_curve: [0, 100 + (i >> 1), 0], stroke_length_cm: 100, work_j: 300 }, i * 1000);
A.equal(run.strokes.length, 6); A.equal(run.strokes[5].peak, 109);
// the strongest stroke of the session is kept after it left the last six (it sets the force axis)
run = E.newRun("free", [], 0, 1); E.feed(run, { distance_m: 0, strokes: 0, kcal: 0 }, 0);
for (let i = 1; i < 12; i++) E.feed(run, { distance_m: i * 5, strokes: i, kcal: 0, force_curve: [0, i === 2 ? 1100 : 900 + i, 0], stroke_length_cm: 100, work_j: 300 }, i * 1000);
A.ok(run.strokes.every(s => s.peak < 1000)); A.equal(run.peak, 1100);
"""


def test_countdown_engine():
    node = shutil.which("node")
    if not node:
        print("no node, skipped")
        return
    engine = os.path.join(HERE, "..", "adapters", "web", "static", "rowing-engine.js")
    r = subprocess.run([node, "-e", JS, os.path.abspath(engine)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)


def test_vo2max_names_its_formula(monkeypatch):
    from adapters.web import server
    done = {"id": "20261229-090000", "start": 1, "athlete": {"id": "a1"},
            "rowing": {"type": "distance", "target": 2000, "done": True, "distance_m": 2000, "time_s": 420}}
    monkeypatch.setattr(server.trainings, "load", lambda tid: json.loads(json.dumps(done)))
    monkeypatch.setattr(server.trainings, "shown", lambda data: data)
    monkeypatch.setattr(server.trainings, "has_rowing_fit", lambda tid: False)
    monkeypatch.setattr(server.athletes, "with_weight", lambda data: data)
    for sex, litres in (("m", 10.96 * 302.3 + 1168), ("f", 8.8 * 302.3 + 1631)):
        monkeypatch.setattr(server.athletes, "load", lambda: {"current": "a1", "athletes": [dict(ALEX, sex=sex)]})
        d = server.training_data(done["id"])
        assert d["vo2max_sex"] == sex and abs(d["vo2max"] - litres / 80) < 0.1
    done["rowing"]["done"] = False
    assert not server.training_data(done["id"])["vo2max_sex"]
