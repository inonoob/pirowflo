"""Tests for the trainer: adapters/trainings/trainer.py, its web API and
adapters/web/static/rowing-trainer.js (needs node, skipped without it). All strokes are made up."""

import json
import math
import os
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "..", "adapters", "web", "static")
sys.path.insert(0, os.path.join(HERE, ".."))

from adapters.trainings import rowing, session, store, trainer  # noqa: E402

START = 1797000000
SPM = 24


def curve(n, peak=440, at=0.36, tail=1.0, length=1.36, dip=0):
    """A force curve; at: where its peak is, tail: above 1 it fades early, dip: how deep behind the peak."""
    out = []
    for i in range(24):
        u = i * 0.0625 / length
        v = 0 if u >= 1 else math.sin(math.pi / 2 * u / at) ** 0.75 if u < at else math.cos(math.pi / 2 * (u - at) / (1 - at)) ** tail
        out.append(round(peak * v * (1 - dip * math.exp(-((u - 0.52) / 0.09) ** 2))) + (n % 3 if v else 0))
    return out


def save(path, plan, style, start=START, speed=3.8, athlete=None, times=None):
    """Row a plan and save it. style(second, metres) -> (stroke rate, how curve() differs), rate 0: a pause.
    times(metres) -> seconds of the pull and of the recovery."""
    tracker = session.Tracker(wall=lambda: start)
    values = {"total_distance_m": 0, "total_strokes": 0, "total_kcal": 0}
    tracker.feed(values, 0)
    metres, seconds = sum(p.get("m", 0) for p in plan["parts"]), sum(p.get("s", 0) for p in plan["parts"])
    t = d = n = pulled = 0
    f, kw = [], {}
    while d < metres if metres else t < seconds:
        t += 1
        spm, kw = style(t, d)
        d += speed if spm else 0.3
        if spm and t - pulled >= 60 / spm:
            n, pulled, f = n + 1, t, curve(n, **kw)
        values = {"total_distance_m": int(d), "total_strokes": n, "total_kcal": t // 5, "stroke_rate": spm * 2, "spm": spm,
                  "watts": 150, "instantaneous pace": 500 / speed, "stroke_length": kw.get("length", 1.36) * 100,
                  "work": sum(f) * 0.0625, "force": max(f or [0]), "force_curve": f}
        if times:
            values["drive_time"], values["recovery_time"] = times(d)
        tracker.feed(values, t)
    done = tracker.finish()
    details = rowing.analyze(done, plan, athlete)
    done.update(rowing.cut(done, details))
    return store.save(done, "sr", ["ble"], rowing=details, path=path, athlete=athlete)


def distance(m):
    return {"type": "distance", "parts": [{"k": "work", "m": min(500, m - i)} for i in range(0, m, 500)]}


def calm(_t, _d):
    return SPM, {}


def page(data, at=-1):
    """The page rowing-trainer.js makes of it."""
    node = shutil.which("node")
    if not node:
        pytest.skip("needs node")
    code = "console.log(JSON.stringify(require(%s).page(JSON.parse(require('fs').readFileSync(0)), %d)))"
    r = subprocess.run([node, "-e", code % (json.dumps(os.path.abspath(os.path.join(STATIC, "rowing-trainer.js"))), at)],
                       input=json.dumps(data), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def words(p):
    return [b["word"] for b in p["boxes"]]


def test_setting(tmp_path):
    path = str(tmp_path)
    assert store.trainer(path) == "off"
    store.set_dates("12", path=path)
    store.set_trainer("live", path)
    assert store.trainer(path) == "live" and store.dates(path)["clock"] == "12"
    for bad in ("on", None, True, 1, ["off"]):
        with pytest.raises(ValueError):
            store.set_trainer(bad, path)
    assert store.trainer(path) == "live"


def test_the_rower_is_a_setting_of_its_own(tmp_path):
    path = str(tmp_path)
    assert store.figure(path=path) == "off"
    store.set_trainer("live", path=path)
    store.set_figure("tip", path=path)
    assert (store.trainer(path=path), store.figure(path=path)) == ("live", "tip")
    with pytest.raises(ValueError):
        store.set_figure("dance", path=path)


def test_the_rower_follows_the_handle():
    node = shutil.which("node")
    if not node:
        pytest.skip("needs node")
    code = """const F = require(%s), out = { x: [], bones: [] };
      for (let i = 0; i <= 20; i++) {
        const b = F.pose(i / 20), d = (a, c) => Math.hypot(a[0] - c[0], a[1] - c[1]);
        out.x.push(b.hand[0]); out.bones.push([d(b.hip, b.knee), d(b.hip, b.sh), d(b.sh, b.elbow), d(b.elbow, b.hand)]);
      }
      const s = { f: Array(24).fill(100), len: 1.3 };
      out.force = [F.force(s, 0), F.force(s, 0.6), F.force(s, 1.3)];
      out.faults = F.FAULTS.map(f => [0, 0.2, 0.5, 0.8, 1].every(q => [true, false].every(d => f.body(d, q).hand.concat(f.body(d, q).elbow).every(isFinite))));
      const tip = q => q && [q[0][1], Math.max(...q.map(x => x[1])), Math.min(...q.map(x => x[1])), q[q.length - 1][1], q[q.length - 1][0]];
      out.good = tip(F.example(0, true)); out.curves = F.FAULTS.map((f, i) => [f.name, tip(F.example(i, false))]);
      console.log(JSON.stringify(out));""" % json.dumps(os.path.abspath(os.path.join(STATIC, "rowing-figure.js")))
    r = subprocess.run([node, "-e", code], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    steps = [b - a for a, b in zip(out["x"], out["x"][1:])]
    assert min(steps) > 0 and max(steps) - min(steps) < 0.5          # the same way for every centimetre of the handle
    for bones in out["bones"]:
        assert bones == pytest.approx([45, 50, 29, 32], abs=0.1)     # nothing stretches
    assert out["force"] == [0, 100, 0]
    assert all(out["faults"])
    assert out["good"][1] == pytest.approx(440, abs=1) and out["good"][4] == 136
    assert [name for name, c in out["curves"] if c is None] == ["Too far forward"]                      # no source for that one
    assert all(c[0] == c[3] == 0 and c[2] >= 0 and 350 < c[1] < 500 for _name, c in out["curves"] if c)


def test_the_easy_stroke_is_your_own(tmp_path):
    path = str(tmp_path)
    alex, sam = ({"id": i, "name": n} for i, n in (("a1", "Alex"), ("a2", "Sam")))
    save(path, distance(2000), lambda t, d: (SPM, {"length": 1.5}), START - 9000, athlete=alex)
    save(path, distance(2000), lambda t, d: (SPM, {"length": 1.2}), START - 5000, athlete=sam)
    for who, length in (("a1", 1.5), ("a2", 1.2)):
        easy = trainer.easy(who, path=path)
        assert easy and all(e["len"] == length for e in easy) and {e["spm"] for e in easy} == {SPM}
    assert trainer.easy("a1", before=START - 30000, path=path) == [] and trainer.easy("guest", path=path) == []
    # tired strokes in the second half of a row are not the easy stroke
    save(path, distance(2000), lambda t, d: (SPM, {} if d < 1100 else {"length": 1.0}), START - 1000)
    assert {e["len"] for e in trainer.easy("guest", path=path)} == {1.36}


def test_today_counts_for_half():
    def some(length):
        return [{"f": curve(i, length=length), "len": length, "work": 300, "spm": SPM, "t": i, "d": i} for i in range(80)]
    assert {e["len"] for e in trainer.easy_strokes(some(1.4))} == {1.4}
    assert {e["len"] for e in trainer.easy_strokes(some(1.4), some(1.3))} == {1.35}
    assert {e["len"] for e in trainer.easy_strokes(some(1.4), some(1.3)[:10])} == {1.4}       # too few of today
    assert trainer.easy_strokes(some(1.4)[:50]) == []             # a short test row before is no example to follow
    assert trainer.easy_strokes([]) == []


def test_what_goes_wrong_is_found_where_it_happened(tmp_path):
    path = str(tmp_path)
    save(path, distance(3000), calm, START - 90000)

    def tired(_t, d):
        faults = ((1000, 2000, {"at": 0.5}), (2500, 3000, {"dip": 0.35}), (3500, 4000, {"tail": 2.4}), (4500, 9000, {"length": 1.27}))
        return SPM, next((kw for a, b, kw in faults if a <= d < b), {})
    data = trainer.analyze(save(path, distance(5000), tired), path)
    assert [(p["start"], p["end"]) for p in data["pieces"]] == [(i, i + 500) for i in range(0, 5000, 500)]
    p = page(data)
    assert words(p) == ["Good", "Good", "Legs", "Legs", "Good", "Back", "Good", "Finish", "Good", "Length"]
    assert p["head"] == "Good stroke in 5 of 10 parts" and p["found"][0][0] == "Legs first, from 1.000 to 2.000 m"
    assert [x[0] for x in p["found"][-2:]] == ["To practise", "Compared with"]
    one = page(data, 9)
    assert one["head"] == "Longer strokes, from 4.500 to 5.000 m" and "127 cm instead of 136 cm" in one["found"][0][1]


def test_always_short_strokes_are_not_good(tmp_path):
    path = str(tmp_path)
    save(path, distance(3000), lambda t, d: (SPM, {"length": 0.74}), START - 90000)
    tid = save(path, distance(2000), lambda t, d: (SPM, {"length": 0.74}))
    data = trainer.analyze(tid, path)
    assert data["easy"] == []                                     # nothing to follow
    p = page(data)
    assert words(p) == ["Length"] * 4 and p["head"] == "Your strokes are too short" and p.get("easy") is None
    assert p["found"][0][1].startswith("74 cm is too short. For an average adult of 165 cm it should be at least 107 cm. The arms")
    assert page(data, 1)["found"][0][1].startswith("74 cm is too short.") and page(data, 1)["short"]
    assert "an average adult" in p["note"] and p["short"] and p["tiny"] and p["want"] == 1.07
    # with a height of its own nothing is assumed
    p = page(trainer.analyze(tid, path, athlete=lambda who: {"id": who, "height_cm": 180}))
    assert "At your height of 180 cm it should be at least 117 cm" in p["found"][0][1] and "note" not in p
    # and a proper row before it is not spoilt by it
    save(path, distance(3000), calm, START - 190000)
    assert {e["len"] for e in trainer.analyze(tid, path)["easy"]} == {1.36}
    assert page(trainer.analyze(tid, path))["want"] == 1.36


def test_a_box_says_the_numbers_behind_it(tmp_path):
    path = str(tmp_path)
    save(path, distance(3000), calm, START - 90000)
    p = page(trainer.analyze(save(path, distance(2000), lambda t, d: (SPM, {"tail": 2.4} if d > 1500 else {})), path), 3)
    assert p["word"] == "Finish" and "% less force than your easy stroke, our own limit is 18 %." in p["found"][0][1]
    assert "calm strokes at 24.0 spm, 136 cm" in p["found"][3][1]
    assert [x[0] for x in p["found"][:3]] == ["What happened", "What to do", "To practise"]
    assert p["found"][0][2] == [] and all(url.startswith("https://") for x in p["found"][1:3] for _name, url in x[2]) and p["found"][1][2] and p["found"][2][2]


def test_every_part_has_its_own_rhythm(tmp_path):
    path = str(tmp_path)
    new = save(path, distance(1000), calm, times=lambda d: (0.9, 2.1) if d <= 500 else (1.0, 1.5))
    data = trainer.analyze(new, path)
    first, second, whole = (page(data, at)["stroke"] for at in (0, 1, -1))
    assert (first["pull"], first["rec"]) == pytest.approx((0.9, 2.1), abs=0.02)
    assert (second["pull"], second["rec"]) == pytest.approx((1.0, 1.5), abs=0.02)
    assert 0.9 < whole["pull"] < 1.0 and 1.5 < whole["rec"] < 2.1

    old = trainer.analyze(save(path, distance(1000), calm, START + 9000), path)          # from before it was measured
    assert "pull" not in page(old)["stroke"]

    node = shutil.which("node")
    code = """const F = require(%s), s = { f: Array(24).fill(100), len: 1.3, spm: 20 };
      const of = o => { const d = JSON.parse(F.html(o, 250).match(/data-rower="([^"]*)"/)[1].replace(/&quot;/g, '"')); return [d.pull, d.roll]; };
      console.log(JSON.stringify([of({ stroke: Object.assign({ pull: 0.9, rec: 2.1 }, s) }), of({ stroke: Object.assign({ pull: 0.9, rec: 2.1 }, s), slow: true }), of({ stroke: s, back: 1.5 }), of({ stroke: s })]));
    """ % json.dumps(os.path.abspath(os.path.join(STATIC, "rowing-figure.js")))
    r = subprocess.run([node, "-e", code], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == [[0.9, 2.1], [0.9, 2.1], [1.2, 1.8], [1, 2]]


def test_every_page_says_what_it_compares_with(tmp_path):
    path = str(tmp_path)

    def says(data, at=-1):
        return {x[0]: x[1] for x in page(data, at)["found"]}["Compared with"]
    assert says(trainer.analyze(save(path, distance(2000), calm, START - 90000), path)).endswith("They are from the start of this row.")
    save(path, distance(2000), calm, START - 50000)
    data = trainer.analyze(save(path, distance(2000), calm), path)
    e = data["easy"][0]
    assert e["rows"] == 2 and 0 < e["today"] < e["n"]
    for at in (-1, 0):
        assert says(data, at).endswith("%d are from your last 2 rows with this rate, %d from the start of this one." % (e["n"] - e["today"], e["today"]))
    late = trainer.analyze(save(path, distance(2000), lambda t, d: (34, {"at": 0.7}), START + 9000), path)
    late["easy"] = data["easy"]
    assert says(late, 1).startswith("Only with a good curve in general")


def test_the_end_of_a_long_stroke_is_not_measured(tmp_path):
    # the curve of the pulley ends before 150 cm; that isn't a weak finish against a shorter easy stroke
    path = str(tmp_path)
    data = trainer.analyze(save(path, distance(2000), lambda t, d: (SPM, {"length": 1.6, "tail": 1.2})), path)
    data["easy"] = [dict(data["easy"][0], len=1.45, f=curve(0, length=1.45, tail=1.0))]
    assert words(page(data)) == ["Good"] * 4


def test_the_shortest_good_stroke():
    assert trainer.shortest({"height_cm": 180, "sex": "f"}) == {"len": 1.17, "height": 180, "guess": ""}
    assert trainer.shortest({"height_cm": None, "sex": "f"}) == {"len": 1.03, "height": 159, "guess": "an average woman"}
    assert trainer.shortest({"sex": "m"})["len"] == 1.11 and trainer.shortest(None)["height"] == 165


def test_only_the_shape_counts_not_the_strength(tmp_path):
    path = str(tmp_path)
    save(path, distance(3000), calm, START - 90000)
    tid = save(path, distance(3000), lambda t, d: (SPM, {"peak": 440 + d / 10}))
    p = page(trainer.analyze(tid, path))
    assert words(p) == ["Good"] * 6 and p["found"][0][0] == "Nothing to change"


def test_long_rows_have_at_most_ten_boxes(tmp_path):
    path = str(tmp_path)
    tid = save(path, distance(21097), lambda t, d: (SPM, {"at": 0.5} if 12500 <= d < 13000 else {}))
    data = trainer.analyze(tid, path)
    assert data["pieces"][-1]["end"] == 21097 and data["pieces"][-1]["start"] == 20500      # the last 97 m belong to it
    p = page(data)
    assert len(p["boxes"]) <= 10 and p["boxes"][0]["name"] == "5.000" and p["boxes"][-1]["name"] == "21.097"
    assert words(p) == ["Good", "Good", "Legs", "Good", "Good"][:len(p["boxes"])]
    box = page(data, 2)
    assert box["head"] == "Legs first, from 12.500 to 13.000 m"
    assert [x["name"] for x in box["inside"] if x["word"] == "Legs"] == ["13.000"]


def test_hard_blocks_without_the_pauses(tmp_path):
    path = str(tmp_path)
    parts = [{"k": "warm", "s": 180}] + [p for _ in range(6) for p in ({"k": "work", "s": 120}, {"k": "rest", "s": 60})]

    def style(t, _d):
        t -= 181
        return (20, {"at": 0.6}) if t < 0 else (0, {}) if t % 180 >= 120 else (SPM, {"tail": 2.4} if t // 180 == 4 else {})
    data = trainer.analyze(save(path, {"type": "hiit", "parts": parts}, style), path)
    assert [p["block"] for p in data["pieces"]] == [1, 2, 3, 4, 5, 6]
    p = page(data)
    assert p["blocks"] and words(p) == ["Good", "Good", "Good", "Good", "Finish", "Good"]
    assert page(data, 4)["head"] == "Strong finish, in block 5"


def test_a_sprint_without_strokes_to_compare_with(tmp_path):
    path = str(tmp_path)

    def row(sprint, start, athlete=None):
        def style(_t, d):
            return (20, {}) if d < 2500 else (30, sprint)
        return trainer.analyze(save(path, distance(3000), style, start, athlete=athlete), path)
    for i, sprint in enumerate(({}, {"length": 1.27}, {"at": 0.45})):
        data = row(sprint, START + i * 9000, {"id": "a%d" % i, "name": "Alex"})
        assert words(page(data)) == ["Good"] * 5 + ["Curve OK"]
    p, one = page(data), page(data, 5)
    assert p["head"] == "Good stroke in 5 of 5 parts" and p["found"][0][0] == "1 part not compared"
    assert one["unsure"] and one["easy"]["spm"] < 22 and "30.0 spm" in one["found"][1][1] and "about 30 spm" in one["found"][2][1]
    # a clear mistake is found without them, and strokes that are too short
    one = page(row({"at": 0.7}, START + 30000, {"id": "a7", "name": "Alex"}), 5)
    assert one["word"] == "Legs" and one["unsure"] and "of the pull. About 40 % is good" in one["found"][0][1]
    assert words(page(row({"length": 0.9}, START + 40000, {"id": "a8", "name": "Alex"})))[-1] == "Length"
    far = page({"pieces": data["pieces"], "easy": [dict(data["easy"][0], spm=17.5)]}, 5)
    assert far["word"] == "Curve OK" and "no easy strokes at anything like" in far["found"][1][1]


def test_the_usual_sprint_is_learnt(tmp_path):
    path = str(tmp_path)
    for i in range(3):
        save(path, distance(3000), lambda t, d: (20, {}) if d < 2500 else (30, {"length": 1.3}), START - 90000 + i * 9000)
    easy = trainer.easy("guest", path=path)
    assert [(e["spm"], e["len"]) for e in easy if e.get("late")] and all(e["len"] == 1.36 for e in easy if not e.get("late"))
    assert all(e["spm"] == 30 and e["len"] == 1.3 for e in easy if e.get("late"))
    data = trainer.analyze(save(path, distance(3000), lambda t, d: (20, {}) if d < 2500 else (30, {"length": 1.3})), path)
    assert words(page(data)) == ["Good"] * 6 and "your usual sprint" in page(data, 5)["found"][0][1]


def test_an_older_training_fills_a_missing_rate(tmp_path):
    path, day = str(tmp_path), 86400
    old = save(path, distance(2000), lambda t, d: (28, {"length": 1.4}), START - 200 * day)
    older = save(path, distance(2000), lambda t, d: (28, {"length": 1.2}), START - 300 * day)
    save(path, distance(2000), lambda t, d: (21, {"length": 1.25}), START - 100 * day)
    for i in range(7):
        save(path, distance(2000), lambda t, d: (20, {}), START - (9 - i) * day)
    easy = trainer.easy("guest", path=path)
    assert [e["len"] for e in easy if e["spm"] < 24] and all(e["len"] == 1.36 and "since" not in e for e in easy if e["spm"] < 24)
    fast = [e for e in easy if e["spm"] >= 24]
    assert {(e["spm"], e["len"]) for e in fast} == {(28, 1.4)}                  # the newest of the old ones
    when = trainer.datetime.fromtimestamp(START - 200 * day)
    assert {e["since"] for e in fast} == {"%s %d" % (trainer.MONTHS[when.month - 1], when.year)}
    data = trainer.analyze(save(path, distance(3000), lambda t, d: (20, {}) if d < 2500 else (28, {"length": 1.4})), path)
    assert words(page(data)) == ["Good"] * 6 and "your easy stroke from " in page(data, 5)["found"][0][1]
    # the counts are kept, follow what is deleted, and a broken file is made again
    name = tmp_path / "trainer.json"
    assert old in json.loads(name.read_text()) and "trainer" not in store.ids(path)
    store.delete(old, path)
    trainer._kept.clear()
    assert {e["len"] for e in trainer.easy("guest", path=path) if e["spm"] >= 24} == {1.2}
    name.write_text("{oops")
    assert {e["len"] for e in trainer.easy("guest", path=path) if e["spm"] >= 24} == {1.2}
    assert older in json.loads(name.read_text()) and old not in json.loads(name.read_text())


def test_a_mistake_in_every_stroke_is_found(tmp_path):
    def always(kw, start):
        path = str(tmp_path / str(start))
        style = kw if callable(kw) else lambda t, d: (SPM, kw)
        for back in (90000, 50000):
            save(path, distance(2000), style, start - back)
        return trainer.analyze(save(path, distance(2000), style, start), path)
    p = page(always({"dip": 0.35}, START))
    assert words(p) == ["Back"] * 4 and "then comes back by" in page(always({"dip": 0.3}, START + 1000000), 1)["found"][0][1]
    assert words(page(always({"at": 0.7}, START + 2000000))) == ["Legs"] * 4
    assert words(page(always({"at": 0.45, "tail": 1.5}, START + 3000000))) == ["Good"] * 4
    # every stroke another one, about like the easy stroke on average
    wild = always(lambda t, d: (SPM, {"at": (0.2, 0.36, 0.55)[t // 3 % 3]}), START + 4000000)
    assert all(x["vary"] > 7 for x in wild["pieces"]) and words(page(wild)) == ["Steady"] * 4
    assert page(wild, 0)["head"].startswith("Same strokes, from 0")


def test_a_first_row_without_an_easy_stroke(tmp_path):
    data = trainer.analyze(save(str(tmp_path), distance(1000), calm), str(tmp_path))
    data["easy"] = []
    p = page(data)
    assert words(p) == ["Curve OK"] * 2 and p["head"] == "Your curve looks OK" and p.get("easy") is None
    assert "none" in page({"pieces": [{"n": 0, "start": 0, "end": 500}], "easy": []})


def test_without_force_curves(tmp_path):
    tracker = session.Tracker(wall=lambda: START)
    for t in range(200):
        tracker.feed({"total_distance_m": t * 4, "total_strokes": t // 3, "total_kcal": 0, "stroke_rate": 40}, t)
    done = tracker.finish()
    tid = store.save(done, "s4", [], rowing=rowing.analyze(done), path=str(tmp_path))
    assert trainer.analyze(tid, str(tmp_path)) is None and trainer.analyze("../x", str(tmp_path)) is None


JS = r"""
const E = require(process.argv[1]), T = require(process.argv[2]), A = require("assert"), input = JSON.parse(require("fs").readFileSync(0));
let easy = input.easy.map(f => ({ f: f, len: 1.36, spm: 24, n: 40 }));
// rows some strokes, returns the tips that were shown
function row(run, count, f, len, spm) {
  const tips = [];
  for (let i = 0; i < count; i++) {
    run.at = (run.at || 0) + 1;
    E.feed(run, { distance_m: run.at * 9, strokes: run.at, kcal: 0, spm: spm || 24, force_curve: f.map(x => x && x + run.at % 3), stroke_length_cm: len || 136, work_j: 300 }, run.at * 2500);
    T.follow(run);
    const now = T.now(run), tip = now && now.tip ? now.tip.name : "";
    if (tip && tip !== tips[tips.length - 1]) tips.push(tip);
  }
  return tips;
}
function begin(e, parts) { const run = E.newRun("free", parts || [], 0, 1); run.coach = T.coach(e); E.feed(run, { distance_m: 0, strokes: 0, kcal: 0 }, 0); return run; }
let run = begin(easy);
A.deepEqual(row(run, 44, input.late), []);                       // getting to know the stroke of today
run = begin(easy);
A.deepEqual(row(run, 70, input.good), ["Looks good"]);
A.equal(T.now(run).tip, null); A.ok(T.now(run).easy);             // said once, then quiet
A.deepEqual(row(run, 30, input.late), ["Legs first"]);
A.equal(T.now(run).tip, null);                                    // shown for a while only
A.deepEqual(row(run, 40, input.late), ["Legs first"]);            // and again if nothing changes
run = JSON.parse(JSON.stringify(run));                            // the page was loaded again
A.deepEqual(row(run, 30, input.good), ["Looks good"]);
A.deepEqual(row(run, 25, input.short, 127), ["Longer strokes"]);
A.deepEqual(row(run, 25, input.fades), ["Strong finish"]);
A.deepEqual(row(run, 25, input.dip), ["More back"]);
// a sprint may be a bit shorter, and still has the easy stroke behind it
row(run, 25, input.good); A.deepEqual(row(run, 60, input.short, 127, 32), ["Looks good"].slice(1)); A.ok(T.now(run).easy);
// no saved rows: the first strokes of today are the easy stroke
run = begin([]); row(run, 30, input.good); A.ok(T.now(run).learning); A.equal(T.now(run).easy, null);
row(run, 40, input.good); A.equal(run.coach.easy.length, 1); A.deepEqual(row(run, 20, input.late), ["Legs first"]);
// a clear mistake in every stroke, also in those that became the easy stroke
run = begin([]); A.deepEqual(row(run, 70, input.dip), ["More back"]);
// strokes that are always very short are not good either
run = begin(easy.map(e => Object.assign({}, e, { f: input.tiny, len: 0.9 }))); run.coach.shortest = { len: 1.07 }; A.deepEqual(row(run, 60, input.tiny, 90), ["Longer strokes"]);
run = begin([]); run.coach.shortest = { len: 1.07 }; A.deepEqual(row(run, 20, input.tiny, 90), ["Longer strokes"]);
A.equal(T.now(run).easy, null); A.equal(T.now(run).want, 1.07);     // and never become the easy stroke
row(run, 45, input.good); A.equal(run.coach.easy[0].len.toFixed(2), "1.36");
// no tips in a pause, and none without the trainer
run = begin(easy, [{ k: "rest", s: 9999, est: 1 }]); A.deepEqual(row(run, 80, input.late), []);
run = E.newRun("free", [], 0, 1); E.feed(run, { distance_m: 0, strokes: 0, kcal: 0 }, 0); row(run, 9, input.good); A.equal(T.now(run), null);
"""


def test_tips_while_rowing():
    node = shutil.which("node")
    if not node:
        pytest.skip("needs node")
    strokes = {"easy": [curve(0)], "good": curve(0), "late": curve(0, at=0.5), "short": curve(0, length=1.27), "tiny": curve(0, length=0.9),
               "fades": curve(0, tail=2.6), "dip": curve(0, dip=0.4)}
    files = [os.path.abspath(os.path.join(STATIC, n)) for n in ("rowing-engine.js", "rowing-trainer.js")]
    r = subprocess.run([node, "-e", JS] + files, input=json.dumps(strokes), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
