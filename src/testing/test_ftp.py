"""The FTP estimated from the trainings (adapters/trainings/ftp.py) and how the Progress page uses it."""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from adapters import athletes  # noqa: E402
from adapters.trainings import ftp, rowing, session, store  # noqa: E402
from adapters.web import server  # noqa: E402

ALEX = athletes.make_athlete("a1", "Alex", ftp=200, weight_kg=80, sex="m")
START = 1797000000
DAY = 86400
TEST_PLAN = {"type": "time", "parts": [{"k": "work", "s": 300}] * 4, "test": "ftp"}


def rowed(*blocks, start=START):
    """A session from (seconds, watts), ..."""
    records, t, d = [], start, 0.0
    for seconds, watts in blocks:
        for _ in range(seconds):
            t, d = t + 1, d + 4
            records.append({"t": t, "distance_m": d, "strokes": (t - start) // 3, "kcal": 1, "spm": 20, "watts": watts, "hr": 0,
                            "speed": 4, "stroke_length": 0, "work": 0, "force": 0, "curve": []})
    return session.build(records, start)


def effort(*blocks, details=None):
    return ftp.effort(rowed(*blocks)["records"], START, details)


def short(day, value, s=1200, used=200, test=False):
    return {"id": "x%d" % day, "start": START + day * DAY, "ftp": used, "test": test, "effort": {"ftp": value, "watts": value, "s": s}}


def counted(*rows):
    return [p["ftp"] for p in ftp.points(rows)]


def test_estimate():
    assert effort((1200, 220)) == {"ftp": 209, "watts": 220, "s": 1200}
    assert effort((600, 100), (1200, 220), (600, 100)) == {"ftp": 209, "watts": 220, "s": 1200}      # inside a longer row
    assert effort((1800, 200))["ftp"] == 204 and effort((600, 200))["ftp"] == 169
    assert effort((520, 200))["s"] == 520                   # 2.000 m: all of it
    assert effort((359, 400)) is None and effort((900, 0)) is None


def test_only_the_20_minutes_of_a_test():
    details = {"type": "time", "done": True, "time_s": 1200, "test": "ftp"}
    assert effort((400, 300), (800, 180), (300, 400), details=details) == {"ftp": 209, "watts": 220, "s": 1200}
    assert effort((400, 300), (800, 180))["s"] < 1200       # a fast start counts in another row
    # rowed on after the end of a set time
    assert effort((1200, 150), (600, 300), details=dict(details, test=None))["watts"] == 150


def test_what_counts():
    assert counted(short(0, 150), short(1, 200)) == []              # easy rows, and not more than the FTP in use
    assert counted(short(0, 150, used=None)) == []                  # nothing to compare it with
    assert counted(short(0, 150, used=None, test=True)) == [150]    # a test always counts, a lower one too
    assert counted(short(0, 210), short(5, 205), short(9, 215)) == [210, 215]
    assert counted(short(0, 210), short(5, 205, test=True)) == [210, 205]
    assert counted(short(0, 210), short(91, 205)) == [210, 205]     # the first one is too old by then
    assert counted(short(0, 210), short(5, 218, s=480)) == [210]    # a short one is less exact
    assert counted(short(0, 210), short(5, 221, s=480)) == [210, 221]


def test_forecast():
    rows = [short(d, v, test=True) for d, v in ((0, 186), (38, 192), (73, 196), (112, 202), (165, 209))]
    now = START + 172 * DAY
    v = ftp.view(rows, ALEX, now)
    assert v["now"]["ftp"] == 209 and v["used"] == [[START, 200]]
    low, high = v["forecast"]
    assert 209 <= low < 213 < high <= 220
    assert ftp.view(rows[-2:], ALEX, now)["forecast"] is None                 # two are not enough
    close = [short(d, 200 + d, test=True) for d in (0, 5, 10)]
    assert ftp.view(close, ALEX, START + 12 * DAY)["forecast"] is None        # too close together
    old = ftp.view(rows, ALEX, now + 90 * DAY)
    assert old["now"] is None and old["forecast"] is None and len(old["points"]) == 5
    wild = [short(d, v, test=True) for d, v in ((0, 100), (20, 200), (40, 300))]
    assert ftp.view(wild, ALEX, START + 41 * DAY)["forecast"][0] <= 330
    assert ftp.view([], athletes.GUEST, now) is None


def test_plan_of_the_test():
    assert rowing.clean_plan(TEST_PLAN)["test"] == "ftp"
    assert "test" not in rowing.clean_plan(dict(TEST_PLAN, test=None))
    for wrong in (dict(TEST_PLAN, test="x"), dict(TEST_PLAN, parts=TEST_PLAN["parts"][:3]), {"type": "free", "parts": [], "test": "ftp"}):
        with pytest.raises(ValueError):
            rowing.clean_plan(wrong)


def test_saved_and_brought_up_to_date(tmp_path):
    path = str(tmp_path)
    s = rowed((1201, 220))
    tid = store.save(s, "sr", path=path, athlete=ALEX, rowing=rowing.analyze(s, TEST_PLAN, ALEX))
    row = rowing.row(store.load(tid, path))
    assert row["test"] and row["effort"]["ftp"] == 209 and row["ftp"] == 200 and row["kg"] == 80
    assert row["about"] == "FTP test, FTP 209 W"
    early = rowed((900, 220))
    assert "test" not in rowing.analyze(early, TEST_PLAN, ALEX)               # stopped before the end: a row like any other
    name = os.path.join(path, tid + ".json")
    old = store.load(tid, path)
    del old["ftp_effort"]
    with open(name, "w") as f:
        json.dump(old, f)
    store.bring_up_to_date(path)
    assert store.load(tid, path)["ftp_effort"] == {"ftp": 209, "watts": 220, "s": 1200}
    del old["rowing"]
    with open(name, "w") as f:
        json.dump(old, f)
    os.remove(os.path.join(path, tid + ".data.gz"))                           # without its seconds: none, asked once
    assert store.add_effort(tid, path) and not store.add_effort(tid, path)
    assert store.load(tid, path)["ftp_effort"] is None


def test_use_the_new_ftp(tmp_path):
    path = str(tmp_path / "athletes.json")
    aid = athletes.add({"name": "Alex", "ftp": 200, "weight_kg": 80, "max_hr": 180}, path)["athletes"][0]["id"]
    a = athletes.set_ftp(aid, 209, path)["athletes"][0]
    assert (a["ftp"], a["weight_kg"], a["max_hr"]) == (209, 80, 180)          # the rest stays
    for who, value in (("guest", 209), ("a99", 209), (aid, None), (aid, 5)):
        with pytest.raises(ValueError):
            athletes.set_ftp(who, value, path)


def test_page_data(monkeypatch):
    monkeypatch.setattr(server.trainings, "rows", lambda: [])
    monkeypatch.setattr(server.athletes, "load", lambda: {"current": "a1", "athletes": [ALEX]})
    assert server.rowing_data()["ftp"] == {"points": [], "now": None, "used": [], "forecast": None}
