"""Tests for your own trainings: adapters/trainings/own.py, their names and records in rowing.py, and
the web API. All values are made up."""

import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "adapters", "web"))
sys.path.insert(0, HERE)

import server  # noqa: E402
from adapters import athletes  # noqa: E402
from adapters.screen import training  # noqa: E402
from adapters.trainings import own, recorder, rowing, rowingfit, store  # noqa: E402
from test_rowing import ALEX, START, rowed  # noqa: E402

HIIT = {"hard": 45, "easy": 15, "rounds": 12, "warm": 5, "cool": 5, "pace": 115, "own": {}, "by": "pace"}
PYRAMID = {"unit": "time", "lo": 60, "hi": 240, "rule": "fixed", "rest": 60, "warm": 5, "cool": 3, "pace": 126, "own": {}, "by": "pace"}
STEPS = {"by": "power", "list": [{"s": 300, "pct": 20}, {"s": 600, "pct": 80}, {"m": 2000, "pct": 80}]}


@pytest.fixture(autouse=True)
def pi(tmp_path, monkeypatch):
    monkeypatch.setattr(own, "OWN_FILE", str(tmp_path / "own-trainings.json"))
    monkeypatch.setattr(store, "TRAININGS_DIR", str(tmp_path / "trainings"))
    monkeypatch.setattr(athletes, "ATHLETES_FILE", str(tmp_path / "athletes.json"))
    os.mkdir(store.TRAININGS_DIR)
    athletes.save({"current": "a1", "athletes": [ALEX]})


def names():
    return [t["name"] for t in own.load()["trainings"]]


# --- the list ---

def test_save_replace_rename_delete():
    assert own.load() == own.empty()
    _all, first = own.keep({"type": "hiit", "name": "  Tuesday\n intervals ", "cfg": HIIT})
    _all, second = own.keep({"type": "steps", "name": "Monday", "cfg": STEPS})
    assert names() == ["Monday", "Tuesday intervals"]                    # the newest first
    data, again = own.keep({"type": "hiit", "name": "tuesday INTERVALS", "cfg": dict(HIIT, rounds=8)})
    assert again == first and data["trainings"][1]["cfg"]["rounds"] == 8 and len(data["trainings"]) == 2
    own.keep({"type": "pyramid", "name": "Monday", "cfg": PYRAMID})       # another kind can have the same name
    assert names() == ["Monday", "Monday", "Tuesday intervals"]
    own.rename(second, "Sunday")
    assert names() == ["Monday", "Sunday", "Tuesday intervals"]
    own.keep({"type": "steps", "name": "Friday", "cfg": STEPS})
    with pytest.raises(ValueError):
        own.rename(second, "friday")                                      # taken
    with pytest.raises(ValueError):
        own.rename(second, "  ")
    own.rename(second, "SUNDAY")                                          # only other letters
    own.delete(second)
    own.delete(second)                                                    # gone already, on another tablet
    assert names() == ["Friday", "Monday", "Tuesday intervals"]
    with pytest.raises(ValueError):
        own.rename(second, "Late")


def test_what_is_kept():
    c = own.clean_cfg("hiit", dict(HIIT, extra=1, against="best", own={"w5": {"len": 60, "pace": 110, "x": 1}, "p1": {}}))
    assert c == dict(HIIT, own={"w5": {"len": 60, "pace": 110}})
    assert own.clean_cfg("pyramid", PYRAMID) == PYRAMID
    c = own.clean_cfg("steps", {"by": "power", "list": [{"s": 0, "m": 500, "pct": 110, "pace": 100}]})
    assert c["list"] == [{"m": 500, "pct": 110, "pace": 100}]


@pytest.mark.parametrize("kind, cfg", [
    ("hiit", None), ("hiit", {}), ("free", {}), (["hiit"], HIIT), ("hiit", dict(HIIT, hard="45")), ("hiit", dict(HIIT, rounds=0)),
    ("hiit", dict(HIIT, by="power")), ("hiit", dict(HIIT, own={"<b>": {"len": 5}})), ("hiit", dict(HIIT, hard=float("nan"))), ("hiit", dict(HIIT, own=[5])), ("steps", {"list": [5]}),
    ("pyramid", dict(PYRAMID, rule="none")), ("pyramid", dict(PYRAMID, hi=30)),
    ("steps", {"list": []}), ("steps", {"by": "power", "list": [{"s": 60, "m": 60, "pct": 80}]}),
    ("steps", {"by": "pace", "list": [{"s": 60, "pct": 80}]}), ("steps", {"by": "power", "list": [{"s": 60, "pct": 80}] * 31})])
def test_nonsense_is_refused(kind, cfg):
    with pytest.raises(ValueError):
        own.keep({"type": kind, "name": "x", "cfg": cfg})
    assert not names()


def test_a_damaged_file_keeps_the_good_ones():
    own.keep({"type": "hiit", "name": "Good", "cfg": HIIT})
    data = json.load(open(own.OWN_FILE))
    data["trainings"] += [None, {"id": "x"}, dict(data["trainings"][0], id="12345678", cfg={}), data["trainings"][0]]
    json.dump(data, open(own.OWN_FILE, "w"))
    assert names() == ["Good"]
    open(own.OWN_FILE, "w").write("{")
    assert names() == []


def test_there_is_a_limit(monkeypatch):
    monkeypatch.setattr(own, "MAX_TRAININGS", 2)
    for name in "ab":
        own.keep({"type": "hiit", "name": name, "cfg": HIIT})
    with pytest.raises(ValueError):
        own.keep({"type": "hiit", "name": "c", "cfg": HIIT})
    own.keep({"type": "hiit", "name": "a", "cfg": HIIT})                 # replacing still works


# --- a row of one ---

def plan(kind, parts, **more):
    return dict(rowing.clean_plan(dict({"type": kind, "parts": [{"k": k, u: n} for k, u, n in parts]}, **more)), marks=[], result=None)


def row(p, speeds, start=START):
    """The saved training of a plan of times and metres, each part rowed at its speed in m/s."""
    done = rowed([(round(x.get("s") or x["m"] / v), v, 150, 0) for x, v in zip(p["parts"], speeds)], start)
    assert recorder.save(done, "s4", ["BLE"], {}, ALEX, p, maintenance_path=False)
    return next(r for r in store.rows() if r["start"] == start)


BLOCKS = [("warm", "s", 60), ("work", "s", 100), ("rest", "s", 50), ("work", "s", 100), ("cool", "s", 60)]


def test_name_and_blocks_of_a_row():
    r = row(plan("hiit", BLOCKS, name=" Short <b>one</b>\n"), (2, 5, 2, 4, 2))
    assert r["name"] == "Short <b>one</b>"                                # the pages show it as text
    assert (r["about"], r["blocks"], r["rests"]) == ("2 x 1:40 min, pause 50 s", "100s,100s", "50s")
    assert r["paces"] == [100, 125] and r["average"] == round(200 / 900 * 500, 1)
    listed = store.listing()["trainings"][0]
    assert (listed["name"], listed["about"], listed["what"]) == (r["name"], r["about"], "hiit")
    shown = server.training_data(r["id"])
    assert (shown["name"], shown["about"]) == (r["name"], r["about"])


def test_only_a_whole_row_counts_for_the_record():
    r = row(plan("hiit", BLOCKS), (2, 5, 2))                              # stopped in the pause
    assert not r["done"] and "average" not in r and r["about"] and r["name"] == ""
    p = dict(plan("hiit", BLOCKS), marks=[[60, 120], [70, 170], [120, 270], [220, 770], [280, 890]])
    r = row(p, (2, 5, 2, 5, 2), START + 3600)
    assert r["done"] and "average" not in r                               # the first block was skipped after 10 s


def test_own_steps():
    parts = [("easy", "s", 100), ("work", "m", 500), ("easy", "s", 60)]
    r = row(plan("steps", parts, name="Monday"), (2, 5, 2))
    assert (r["type"], r["about"], r["blocks"], r["rests"]) == ("steps", "3 steps", "100s,500m,60s", "")
    assert r["paces"] == [250, 100, 250] and r["average"] == round(260 / 820 * 500, 1)      # every step counts
    saved = store.load(r["id"])
    assert saved["rowing"]["paces"] == [100] and saved["rowing"]["same"] == "e100s,w500m,e60s"
    assert store.what(r) == "steps"
    same = row(plan("steps", [("work",) + x[1:] for x in parts]), (2, 5, 2), START + 3600)      # other targets
    assert same["blocks"] == r["blocks"]
    assert rowing.plan_of(r, "easy") == {"type": "steps", "parts": [{"k": k, u: n} for k, u, n in parts]}
    again = training.from_plan(rowing.plan_of(r, "easy"))                 # "Again" on the small screen
    assert training.full_label(*again) == "Own steps" and rowing.clean_plan(training.plan(*again))["type"] == "steps"
    assert all(k in rowingfit.INTENSITY for k in rowing.KINDS)


def test_steps_on_the_small_screen(tmp_path):
    from adapters.livestatus import LatestDeque
    path = str(tmp_path / "plan.json")
    rowing.save_plan({"type": "steps", "parts": [{"k": "easy", "s": 60}, {"k": "work", "s": 60}]}, path)
    goal = recorder.Recorder([LatestDeque()], "s4", [], path=store.TRAININGS_DIR, live=lambda: True, maintenance_path=False, plan_path=path).goal()
    assert goal["type"] == "steps" and (goal["part"]["k"], goal["part"]["n"], goal["part"]["of"]) == ("easy", 1, 2)


@pytest.mark.parametrize("kind, parts, text", [
    ("hiit", [("work", "s", 60)] * 8, "8 x 1 min"),
    ("hiit", [("work", "s", 30), ("rest", "s", 30), ("work", "s", 90)], "2 blocks, 30 s to 1:30 min, pause 30 s"),
    ("pyramid", [("work", "s", 60), ("rest", "s", 30), ("work", "s", 240), ("rest", "s", 120), ("work", "s", 60)], "1 to 4 min"),
    ("pyramid", [("work", "m", 250), ("rest", "s", 60), ("work", "m", 1000)], "250 to 1.000 m, pause 1 min"),
    ("steps", [("work", "s", 60)], "1 step"), ("hiit", [("warm", "s", 60)], "")])
def test_about(kind, parts, text):
    assert rowing.about(kind, parts) == text


def test_older_rows_without_the_end_of_each_part():
    r = {"type": "hiit", "done": True, "same": "w300s,w60s,r30s,w60s,c300s"}
    out = rowing.row({"id": "x", "start": START, "rowing": r})
    assert out["about"] == "2 x 1 min, pause 30 s" and out["blocks"] == "60s,60s" and "average" not in out


# --- the web API ---

def test_web_api():
    httpd = server.Server(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def post(action, body):
        req = urllib.request.Request("http://127.0.0.1:%d/api/rowing/own/%s" % (httpd.server_address[1], action),
                                     json.dumps(body).encode(), {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as answer:
                return answer.status, json.load(answer)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)
    try:
        code, d = post("save", {"type": "steps", "name": "Monday", "cfg": STEPS})
        assert code == 200 and d["own"] == [{"id": d["id"], "type": "steps", "name": "Monday", "cfg": STEPS}]
        assert server.rowing_data()["own"] == d["own"]
        assert post("rename", {"id": d["id"], "name": "Friday"})[1]["own"][0]["name"] == "Friday"
        assert post("save", {"type": "steps", "name": "", "cfg": STEPS})[0] == 400
        assert post("else", {})[0] == 404
        assert post("delete", {"id": d["id"]}) == (200, {"ok": True, "own": []})
    finally:
        httpd.shutdown()


# --- easy and hard steps on the page ---

def test_the_effort_follows_the_garmin_zones():
    node = shutil.which("node")
    if not node:
        pytest.skip("needs node")
    static = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "adapters", "web", "static")
    page = open(os.path.join(static, "rowing.js")).read()
    code = """
    globalThis.window = globalThis; require(%s); var E = window.RowingEngine = require(%s), clock = E.clock, data = null;
    function cfg() { return {}; } function between(x, a, b) { return Math.min(b, Math.max(a, x)); }
    %s
    function low(by, list) { return build("steps", { by: by, list: list }).map(function (p) { return [p.low, p.zone]; }); }
    function pct(p) { return { s: 60, pct: p }; } function pace(p) { return { s: 60, pace: p }; }
    var out = { zones: POWER_ZONES, names: POWER_NAMES.length, power: low("power", [45, 65, 70, 80, 85, 110].map(pct)), noFtp: low("pace", [240, 120].map(pace)),
      limits: [207, 210, 233].map(function (f) { return [f, [90, 143, 144, 172, 173, 400].map(function (w) { return powerZone(w, f); })]; }) };
    data = { athlete: { ftp: 200 } };
    out.pace = low("pace", [65, 67.9, 68.1, 81.9, 82.1].map(function (p) { return pace(paceAt(p)); }));
    var run = { t: 0 };
    out.steady = [[0, 100], [0.1, 900], [5, 200], [9, 0], [12, 300], [40, 150]].map(function (x) { run.t = x[0]; return E.steadyPower(run, x[1]); });
    var pl = [0, 144, 173], hl = [94, 113, 141, 160, 179];
    out.room = [[150, 1, pl, 0, "W"], [172.4, 1, pl, 0, "W"], [144, 1, pl, 0, "W"], [300, 2, pl, 0, "W"], [146, 2, hl, 188, "bpm"], [80, 0, hl, 188, "bpm"], [181, 4, hl, 188, "bpm"], [190, 4, hl, 188, "bpm"]]
      .map(function (x) { var r = zoneRoom.apply(null, x); return [r.zone, Math.round(r.used), r.room]; });
    console.log(JSON.stringify(out));
    """ % (json.dumps(os.path.join(static, "shared.js")), json.dumps(os.path.join(static, "rowing-engine.js")),
           page[page.index("  // The rower's own formula between"):page.index("  function stepNow()")])
    out = json.loads(subprocess.run([node, "-e", code], capture_output=True, text=True, check=True).stdout)
    assert out["names"] == len(out["zones"]) + 1
    assert tuple(out["zones"]) == athletes.POWER_ZONE_PCT
    assert out["power"] == [[True, 0], [True, 1], [False, 2], [False, 2], [False, 3], [False, 5]]
    assert out["pace"] == [[True, 1], [True, 1], [False, 2], [False, 2], [False, 3]]
    assert out["noFtp"] == [[False, -1], [False, -1]]
    for ftp, zones in out["limits"]:                                      # the same as in the saved training
        highs = athletes.power_zone_highs({"ftp": ftp})
        assert zones == [next(i for i, high in enumerate(highs) if w <= high) for w in (90, 143, 144, 172, 173, 400)]
    assert out["room"] == [[1, 21, "23 W to zone 3"], [1, 97, "1 W to zone 3"], [1, 0, "29 W to zone 3"], [2, 100, "top zone"],
                           [2, 26, "14 bpm to zone 4"], [0, 0, "33 bpm to zone 2"], [4, 22, "7 bpm to max"], [4, 100, "at your max"]]
    assert out["steady"] == [100, 100, 150, 0, 250, 150]                  # the last 10 s; no power, no zone
