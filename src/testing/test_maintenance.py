"""Tests for adapters/maintenance (Maintenance tab: checks, water, lifetime km per rower).

Run with: python -m pytest src/testing/test_maintenance.py
"""

import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from adapters import maintenance as m  # noqa: E402
from adapters.livestatus import LatestDeque  # noqa: E402
from adapters.trainings import recorder, store  # noqa: E402

DAY = 86400
T0 = 1797000000  # 2026-12-11


@pytest.fixture(autouse=True)
def no_saved_devices(tmp_path, monkeypatch):
    monkeypatch.setattr(m, "DEVICES_PATH", str(tmp_path / "devices.json"))


@pytest.fixture
def path(tmp_path):
    return str(tmp_path / "maintenance.json")


def rower_of(path, rid):
    """The stored rower that rower or sensor rid counts on."""
    data = m.load(path)
    return data["rowers"][m.resolve(data, rid)]


def test_off_by_default_and_no_file(path):
    data = m.load(path)
    assert data["enabled"] is False and data["rowers"] == {}
    assert m.due_note(path) == []
    assert not os.path.exists(path)


def test_rower_ids():
    assert m.rower_id("s4") == "s4"
    assert m.rower_id("sr", "CC:BB:CC:DD:EE:01") == "sr-ccbbccddee01"
    assert m.rower_id("ftms", None) == "ftms"
    assert m.rower_id("ftms", "junk") == "ftms"
    assert m.rower_id("other") is None
    # tablets / phones (SmartRow app rebroadcast): changing address, known by name like devices.json
    assert m.rower_id("ftms", "5A:00:00:00:00:0F", "Android Tablet") == "ftms-name-android-tablet"
    assert m.rower_id("ftms", "5A:00:00:00:00:0F", "Android Tablet", changing=False) == "ftms-5a000000000f"
    assert m.rower_id("sr", "CC:11:22:33:44:55", "SmartRow") == "sr-cc1122334455"


def test_type_suggestion():
    assert m.suggest_type("s4") == "waterrower"
    assert m.suggest_type("sr", "SmartRow") is None
    assert m.suggest_type("ftms", "WRX-1234") == "waterrower"
    assert m.suggest_type("ftms", "PM5 431234567") == "air"
    assert m.suggest_type("ftms", "Android Tablet") is None


def test_odometer_counts_even_when_off(path):
    assert m.count_session("sr", "AA:BB:CC:DD:EE:01", "SmartRow", 5000, 1260, 520, path=path, now=T0) == {}
    m.count_session("sr", "AA:BB:CC:DD:EE:01", "SmartRow", 2000, 480, 200, path=path, now=T0 + 10)
    data = m.load(path)
    sr = rower_of(path, "sr-aabbccddee01")
    assert sr["counted_m"] == 7000 and sr["sessions"] == 2 and sr["strokes"] == 720
    assert data["current"] == "rower-1" and data["rowers"]["sr-aabbccddee01"]["same_as"] == "rower-1"
    assert m.count_session("s4", None, None, 0, path=path) == {}   # nothing rowed: not counted
    assert rower_of(path, "sr-aabbccddee01")["sessions"] == 2


def test_one_rower_by_default(path):
    """Most people have one rower: every sensor counts on "My rower", whatever the input."""
    m.count_session("sr", "AA:BB:CC:DD:EE:01", "SmartRow", 5000, 1260, 520, path=path, now=T0)
    m.count_session("s4", None, "WaterRower S4", 1000, 240, 100, path=path, now=T0 + 20)
    v = m.view(path, now=T0)
    assert len(v["rowers"]) == 1
    r = v["rowers"][0]
    assert r["id"] == "rower-1" and r["name"] == "My rower" and r["odometer_m"] == 6000
    assert r["sensors"] == [{"id": "sr-aabbccddee01", "name": "SmartRow"}, {"id": "s4", "name": "WaterRower S4"}]
    assert r["suggested"] == "waterrower" and r["has_s4"]       # an S4 among the sensors: a WaterRower
    # a second rower, with the sensor that is on it
    m.add_sensor("s4", "Concept2", m.add_rower("Concept2", path), path=path)
    m.count_session("s4", None, None, 1000, 240, 100, path=path, now=T0 + 30)
    v = m.view(path, now=T0)
    assert {x["id"]: x["odometer_m"] for x in v["rowers"]} == {"rower-1": 6000, "rower-2": 1000}
    assert {x["id"]: x["rower"] for x in v["sensors"]} == {"sr-aabbccddee01": "rower-1", "s4": "rower-2"}
    # a new sensor goes to the current rower (the one rowed last)
    m.select("rower-1", path=path)
    m.count_session("ftms", "CC:00:00:00:00:09", "FTMS rower", 500, 100, 50, path=path, now=T0 + 40)
    assert rower_of(path, "ftms-cc0000000009")["name"] == "My rower"
    # a rower goes with its sensors; the last rower stays
    m.remove("rower-2", path=path)
    assert "s4" not in m.load(path)["rowers"]
    with pytest.raises(ValueError):
        m.remove("rower-1", path=path)
    with pytest.raises(ValueError):
        m.add_sensor("s4", rower="s4", path=path)


def setup_waterrower(path, now=T0):
    m.count_session("s4", None, None, 3000, 720, 300, path=path, now=now)
    m.set_maint("s4", True, path=path)
    m.set_rower("s4", {"type": "waterrower", "model": "original"}, path=path, now=now)


def test_type_gives_checks(path):
    setup_waterrower(path)
    r = rower_of(path, "s4")
    assert set(r["checks"]) == {"chlorine", "bolts", "battery", "seat", "strap", "belt", "recoil", "bungee", "rail"}
    assert r["water_l"] == 17
    m.set_rower("s4", {"type": "air"}, path=path, now=T0)
    v = m.view(path, now=T0)["rowers"][0]
    assert [c["id"] for c in v["checks"]] == ["bolts", "seat", "strap", "rail", "fan", "chain"]
    assert v["parts_url"] is None


def test_reset_odometer(path):
    setup_waterrower(path)
    m.set_rower("s4", {"start_km": 1000}, path=path, now=T0)
    m.count_session("s4", None, None, 500, 120, 50, path=path, now=T0 + DAY)
    before = rower_of(path, "s4")
    assert m.odometer_m(before) == 1003500 and before["checks"]["bolts"]["done_m"] == 1003000
    m.reset_odometer("s4", path=path, now=T0 + 2 * DAY)
    r = rower_of(path, "s4")
    assert m.odometer_m(r) == 0 and r["duration_s"] == 0 and r["strokes"] == 0 and r["sessions"] == 0
    assert r["since"] == T0 + 2 * DAY and r["type"] == "waterrower"
    assert r["checks"]["bolts"]["done_m"] == -500   # the 500 m since last done are kept
    assert m.check_state(r, "bolts", now=T0 + 2 * DAY)["since_m"] == 500
    m.count_session("s4", None, None, 700, 0, 0, path=path, now=T0 + 3 * DAY)
    assert m.odometer_m(rower_of(path, "s4")) == 700


def test_states_by_km_and_months(path):
    setup_waterrower(path)
    assert m.due_note(path, now=T0 + DAY) == []
    # 1 400 km later: a strap set to 1 500 km is due soon; the weekly bolts are due, but not in the note
    m.set_check("s4", "strap", km=1500, path=path)
    m.count_session("s4", None, None, 1400000, 0, 0, path=path, now=T0 + 8 * DAY)
    assert m.due_note(path, now=T0 + 8 * DAY) == [
        {"id": "strap", "state": "soon", "text": "Handle strap: 1.400.000 m since last time"}]
    assert m.check_state(rower_of(path, "s4"), "bolts", T0 + 8 * DAY)["state"] == "overdue"
    # 6 months later: chlorine overdue, listed first
    later = T0 + 190 * DAY
    m.count_session("s4", None, None, 200000, 0, 0, path=path, now=later)
    m.set_check("s4", "bolts", km=1500, months=12, path=path)
    note = m.due_note(path, now=later)
    assert note[0] == {"id": "chlorine", "state": "overdue", "text": "Chlorine tablet due"}
    assert {"id": "bolts", "state": "overdue", "text": "Tighten frame bolts: 1.600.000 m since last time"} in note
    # Done resets it
    m.done("s4", "bolts", path=path, now=later)
    assert "bolts" not in [n["id"] for n in m.due_note(path, now=later)]


def test_chlorine_tablets_water_change_and_dye(path):
    setup_waterrower(path)
    m.done("s4", "chlorine", path=path, now=T0 + DAY)
    m.done("s4", "chlorine", path=path, now=T0 + 2 * DAY)
    assert rower_of(path, "s4")["tablets"] == 2
    m.water_change("s4", at=T0 + 10 * DAY, water_l=17.5, path=path, now=T0 + 20 * DAY)
    r = rower_of(path, "s4")
    assert r["tablets"] == 0 and r["water_changed"] == T0 + 10 * DAY and r["water_l"] == 17.5
    assert r["checks"]["chlorine"]["done_at"] == T0 + 10 * DAY
    v = m.view(path, now=T0 + 20 * DAY)["rowers"][0]
    assert v["days_in_tank"] == 10
    # dyed water: chlorine paused, never in the note
    m.set_rower("s4", {"dyed": True}, path=path)
    later = T0 + 400 * DAY
    st = m.check_state(rower_of(path, "s4"), "chlorine", later)
    assert st["state"] == "paused"
    assert "chlorine" not in [n["id"] for n in m.due_note(path, now=later)]


def days(c):
    return [x["at"] for x in c["log"]]


def bolts(path, now):
    return [c for c in m.view(path, now=now)["rowers"][0]["checks"] if c["id"] == "bolts"][0]


def test_done_dates_are_logged_changed_and_removed(path):
    setup_waterrower(path)                                     # 3000 m, checks count from here
    m.count_session("s4", None, None, 5000, 0, 0, path=path, now=T0 + 2 * DAY)
    m.done("s4", "bolts", path=path, now=T0 + 3 * DAY)
    m.count_session("s4", None, None, 2000, 0, 0, path=path, now=T0 + 6 * DAY)
    m.done("s4", "bolts", path=path, now=T0 + 7 * DAY)
    c = bolts(path, T0 + 7 * DAY)
    assert c["log"] == [{"at": T0 + 7 * DAY, "m": 10000}, {"at": T0 + 3 * DAY, "m": 8000}] and c["since_m"] == 0
    # the second one was a mistake: back to the first one, with its metres
    m.remove_done("s4", "bolts", T0 + 7 * DAY, path=path)
    c = bolts(path, T0 + 7 * DAY)
    assert c["done_at"] == T0 + 3 * DAY and c["since_m"] == 2000 and days(c) == [T0 + 3 * DAY]
    # the first one was really a day before the first training: its metres count too
    m.change_done("s4", "bolts", T0 + 3 * DAY, T0 + DAY, path=path, now=T0 + 7 * DAY)
    c = bolts(path, T0 + 7 * DAY)
    assert days(c) == [T0 + DAY] and c["since_m"] == 7000 and c["since_s"] == 6 * DAY
    # none left: it counts from the day it was set up
    m.remove_done("s4", "bolts", T0 + DAY, path=path)
    c = bolts(path, T0 + 7 * DAY)
    assert c["log"] == [] and c["done_at"] == T0 and c["since_m"] == 7000
    for was, at in ((T0 + DAY, T0), (None, T0)):
        with pytest.raises(ValueError):
            m.change_done("s4", "bolts", was, at, path=path)
    with pytest.raises(ValueError):
        m.remove_done("s4", "fan", T0, path=path)


def test_done_before_pirowflo(path):
    """New parts years ago: the date and the metres are filled in by hand."""
    setup_waterrower(path)
    m.set_rower("s4", {"start_km": 497}, path=path, now=T0)                 # 500.000 m now
    then = T0 - 3 * 365 * DAY
    m.done("s4", "strap", at=then, m=100000, path=path, now=T0)
    c = [c for c in m.view(path, now=T0)["rowers"][0]["checks"] if c["id"] == "strap"][0]
    assert c["log"] == [{"at": then, "m": 100000}] and c["done_at"] == then and c["since_m"] == 400000
    assert m.metres_on("s4", then - 9 * 365 * DAY, path=path, now=T0) is None
    with pytest.raises(ValueError):
        m.done("s4", "strap", at=then - DAY, path=path, now=T0)             # not known: must be filled in


def test_two_dates_on_one_day_and_the_future(path):
    setup_waterrower(path)
    m.done("s4", "bolts", at=T0 + DAY, path=path, now=T0 + 2 * DAY)
    m.done("s4", "bolts", at=T0 + DAY, path=path, now=T0 + 2 * DAY)
    assert days(bolts(path, T0 + 2 * DAY)) == [T0 + DAY, T0 + DAY - 1]
    m.change_done("s4", "bolts", T0 + DAY, T0 + 99 * DAY, path=path, now=T0 + 2 * DAY)
    assert days(bolts(path, T0 + 2 * DAY)) == [T0 + 2 * DAY, T0 + DAY - 1]


def test_metres_on_a_day_come_from_the_odometer(path):
    setup_waterrower(path)                                                  # 3000 m on T0
    data = m.load(path)
    data["rowers"]["rower-1"]["readings"] = []                              # a file from before the readings
    m.save(data, path)
    m.count_session("s4", None, None, 1000, 600, 0, path=path, now=T0 + 10 * DAY)
    m.count_session("s4", None, None, 500, 100, 0, path=path, now=T0 + 10 * DAY + 900)
    m.count_session("s4", None, None, 2000, 600, 0, path=path, now=T0 + 12 * DAY)
    assert [x["m"] for x in rower_of(path, "s4")["readings"]] == [3000, 4500, 6500]     # the last one of each day
    now = T0 + 13 * DAY
    assert [m.metres_on("s4", T0 + d * DAY, path=path, now=now) for d in (-5, 5, 11, 12.5, 99)] == [None, 3000, 4500, 6500, 6500]
    # not known, but between two known values: in between them
    data = m.load(path)
    data["rowers"]["rower-1"]["readings"] = []
    m.save(data, path)
    assert m.metres_on("s4", T0 + 13 * DAY / 2, path=path, now=now) == 4750
    assert "readings" not in m.view(path, now=now)["rowers"][0]
    # by hand, also without another date
    m.done("s4", "bolts", path=path, now=now)
    m.change_done("s4", "bolts", now, now, 5000, path=path, now=now)
    c = bolts(path, now)
    assert c["log"] == [{"at": now, "m": 5000}] and c["since_m"] == 1500
    for wrong in (7000, -1, "lots"):
        with pytest.raises(ValueError):
            m.change_done("s4", "bolts", now, now, wrong, path=path, now=now)
    assert bolts(path, now)["log"] == [{"at": now, "m": 5000}]


def test_log_keeps_its_distance_when_the_lifetime_changes(path):
    setup_waterrower(path)
    m.done("s4", "bolts", path=path, now=T0 + DAY)
    m.count_session("s4", None, None, 700, 0, 0, path=path, now=T0 + 2 * DAY)
    m.done("s4", "bolts", path=path, now=T0 + 3 * DAY)
    m.set_rower("s4", {"start_km": 1000}, path=path, now=T0 + 3 * DAY)
    m.reset_odometer("s4", path=path, now=T0 + 4 * DAY)
    m.remove_done("s4", "bolts", T0 + 3 * DAY, path=path)
    assert bolts(path, T0 + 4 * DAY)["since_m"] == 700
    m.remove_done("s4", "bolts", T0 + DAY, path=path)
    assert bolts(path, T0 + 4 * DAY)["since_m"] == 700


def test_chlorine_dates_and_tablets(path):
    setup_waterrower(path)
    m.done("s4", "chlorine", path=path, now=T0 + 5 * DAY)
    m.done("s4", "chlorine", path=path, now=T0 + 20 * DAY)
    m.remove_done("s4", "chlorine", T0 + 20 * DAY, path=path)
    assert rower_of(path, "s4")["tablets"] == 1
    m.done("s4", "chlorine", path=path, now=T0 + 20 * DAY)
    m.water_change("s4", at=T0 + 10 * DAY, path=path, now=T0 + 21 * DAY)     # noted later than the tablet
    r = rower_of(path, "s4")
    assert r["tablets"] == 1 and r["checks"]["chlorine"]["done_at"] == T0 + 20 * DAY
    # moved to before the water change: that tablet is in the old water
    m.change_done("s4", "chlorine", T0 + 20 * DAY, T0 + 8 * DAY, path=path, now=T0 + 21 * DAY)
    r = rower_of(path, "s4")
    assert r["tablets"] == 0 and r["checks"]["chlorine"]["done_at"] == T0 + 10 * DAY
    assert [x["at"] for x in r["checks"]["chlorine"]["log"]] == [T0 + 5 * DAY, T0 + 8 * DAY]


def test_water_dates_are_logged_changed_and_removed(path):
    setup_waterrower(path)
    m.water_change("s4", at=T0 + DAY, path=path, now=T0 + DAY)
    m.done("s4", "chlorine", path=path, now=T0 + 4 * DAY)
    m.water_change("s4", at=T0 + 10 * DAY, path=path, now=T0 + 10 * DAY)
    r = rower_of(path, "s4")
    assert r["water_log"] == [T0 + DAY, T0 + 10 * DAY] and r["tablets"] == 0
    # a mistake: the water before it is still in the tank, with its tablet
    m.change_water("s4", T0 + 10 * DAY, None, path=path, now=T0 + 11 * DAY)
    r = rower_of(path, "s4")
    assert r["water_changed"] == T0 + DAY and r["tablets"] == 1 and r["checks"]["chlorine"]["done_at"] == T0 + 4 * DAY
    # the other one on another day, after the tablet
    m.change_water("s4", T0 + DAY, T0 + 6 * DAY, path=path, now=T0 + 11 * DAY)
    r = rower_of(path, "s4")
    assert r["water_log"] == [T0 + 6 * DAY] and r["tablets"] == 0 and r["checks"]["chlorine"]["done_at"] == T0 + 6 * DAY
    # an older one added afterwards changes nothing in the tank
    m.water_change("s4", at=T0 - 900 * DAY, path=path, now=T0 + 11 * DAY)
    assert m.view(path, now=T0 + 11 * DAY)["rowers"][0]["days_in_tank"] == 5
    for was, at in ((T0, T0 + DAY), (T0 + 6 * DAY, "")):
        with pytest.raises(ValueError):
            m.change_water("s4", was, at, path=path)
    m.change_water("s4", T0 + 6 * DAY, None, path=path, now=T0 + 11 * DAY)
    m.change_water("s4", T0 - 900 * DAY, None, path=path, now=T0 + 11 * DAY)
    r = rower_of(path, "s4")
    assert r["water_changed"] is None and r["water_log"] == [] and r["tablets"] == 1


def test_water_date_from_before_the_list(path):
    setup_waterrower(path)
    data = m.load(path)
    r = data["rowers"]["rower-1"]
    r.update(water_changed=T0 - 9 * DAY, tablets=2)       # two tablets counted, their dates not kept
    del r["water_log"]
    m.save(data, path)
    assert rower_of(path, "s4")["water_log"] == [T0 - 9 * DAY]
    m.change_water("s4", T0 - 9 * DAY, T0 - 20 * DAY, path=path, now=T0)
    assert rower_of(path, "s4")["tablets"] == 2 and rower_of(path, "s4")["water_changed"] == T0 - 20 * DAY


def test_file_from_before_the_log(path):
    """The last Done of an older version is in the log, and can be taken back too."""
    setup_waterrower(path)
    data = m.load(path)
    checks = data["rowers"]["rower-1"]["checks"]
    for c in checks.values():
        for k in ("log", "start_at", "start_m"):
            del c[k]
    checks["bolts"].update(done_at=T0 + 9 * DAY, done_m=8000)
    data["rowers"]["rower-1"]["counted_m"] = 8000
    m.save(data, path)
    now = T0 + 10 * DAY
    assert {c["id"]: days(c) for c in m.view(path, now=now)["rowers"][0]["checks"]} == {
        "chlorine": [], "bolts": [T0 + 9 * DAY], "battery": [], "seat": [], "strap": [], "belt": [],
        "recoil": [], "bungee": [], "rail": []}
    m.remove_done("s4", "bolts", T0 + 9 * DAY, path=path)
    c = bolts(path, now)
    assert c["done_at"] == T0 and c["since_m"] == 5000 and c["log"] == []


def test_future_date_is_today(path):
    setup_waterrower(path)
    m.water_change("s4", at=T0 + 999 * DAY, path=path, now=T0)
    assert rower_of(path, "s4")["water_changed"] == T0


def test_water_level_limits(path):
    setup_waterrower(path)
    with pytest.raises(ValueError):
        m.set_rower("s4", {"water_l": 25}, path=path)
    with pytest.raises(ValueError):
        m.water_change("s4", water_l="lots", path=path)


def test_start_value_keeps_check_distance(path):
    setup_waterrower(path)
    m.count_session("s4", None, None, 500000, 0, 0, path=path, now=T0)
    m.set_rower("s4", {"start_km": 1850}, path=path, now=T0)
    v = m.view(path, now=T0)["rowers"][0]
    assert v["odometer_m"] == 1850000 + 503000
    bolts = [c for c in v["checks"] if c["id"] == "bolts"][0]
    assert bolts["since_m"] == 500000


def test_check_settings(path):
    setup_waterrower(path)
    m.set_check("s4", "rail", on=False, path=path)
    m.set_check("s4", "bolts", km=1000, months=0, path=path)
    r = rower_of(path, "s4")
    assert r["checks"]["rail"]["on"] is False and r["checks"]["bolts"]["km"] == 1000
    with pytest.raises(ValueError):
        m.set_check("s4", "bolts", km=0, months=0, path=path)
    with pytest.raises(ValueError):
        m.set_check("s4", "fan", on=True, path=path)
    # an off check never shows in the note
    assert "rail" not in [n["id"] for n in m.due_note(path, now=T0 + 400 * DAY)]


def every(r, cid):
    return tuple(r["checks"][cid][k] for k in ("km", "months", "weeks"))


def test_intervals_follow_the_rower_type(path):
    setup_waterrower(path)
    r = rower_of(path, "s4")
    assert {c: every(r, c) for c in r["checks"]} == {
        "chlorine": (0, 6, 0), "bolts": (0, 0, 1), "battery": (0, 24, 0), "seat": (0, 0, 1),
        "strap": (0, 6, 0), "belt": (0, 0, 1), "recoil": (0, 3, 0), "bungee": (0, 24, 0), "rail": (0, 0, 1)}
    m.set_check("s4", "seat", km=0, months=2, weeks=0, path=path)
    m.set_rower("s4", {"type": "air"}, path=path, now=T0)
    r = rower_of(path, "s4")
    assert every(r, "bolts") == (2000, 12, 0) and every(r, "seat") == (0, 2, 0)      # a changed one stays
    m.set_rower("s4", {"type": "water"}, path=path, now=T0)
    assert every(rower_of(path, "s4"), "bolts") == (0, 0, 1)
    assert "battery" not in [c["id"] for c in m.view(path, now=T0)["rowers"][0]["checks"]]


def test_weeks_and_months(path):
    setup_waterrower(path)
    m.set_check("s4", "bolts", km=0, months=0, weeks=5, path=path)
    st = m.check_state(rower_of(path, "s4"), "bolts", T0 + 35 * DAY)
    assert (st["weeks"], st["months"], st["state"]) == (5, 0, "overdue")
    assert "bolts" in [n["id"] for n in m.due_note(path, now=T0 + 35 * DAY)]         # not that often: in the note
    m.set_check("s4", "bolts", months=3, path=path)
    assert every(rower_of(path, "s4"), "bolts") == (0, 3, 0)
    with pytest.raises(ValueError):
        m.set_check("s4", "bolts", km=0, months=0, weeks=0, path=path)


def old_file(path, **changed):
    """A water rower as saved before WaterRower's guide was followed."""
    setup_waterrower(path)
    data = m.load(path)
    r = data["rowers"]["rower-1"]
    old = {"chlorine": (0, 6), "bolts": (2000, 12), "seat": (0, 12), "strap": (1500, 12), "rail": (0, 3)}
    old.update(changed)
    r["checks"] = {cid: dict(r["checks"][cid], km=km, months=months) for cid, (km, months) in old.items()}
    for c in r["checks"].values():
        del c["weeks"]
    r["checks"]["strap"].update(log=[{"at": T0 + DAY, "m": 3000}])
    r["checks"]["strap"].update(done_at=T0 + DAY, done_m=3000)
    del r["guide"]
    m.save(data, path)


def test_file_from_before_the_guide(path):
    old_file(path, rail=(0, 4))
    r = rower_of(path, "s4")
    assert every(r, "bolts") == (0, 0, 1) and every(r, "strap") == (0, 6, 0) and every(r, "bungee") == (0, 24, 0)
    assert every(r, "rail") == (0, 4, 0)                                             # changed by the user
    # the strap's dates were for the bungee too; the other new checks start without dates
    assert days(r["checks"]["strap"]) == days(r["checks"]["bungee"]) == [T0 + DAY]
    assert r["checks"]["belt"]["log"] == [] and r["checks"]["belt"]["done_at"] == T0 + DAY
    assert r["checks"]["battery"]["done_at"] == T0
    # only once: the old values, chosen later, stay
    m.set_check("s4", "bolts", km=2000, months=12, weeks=0, path=path)
    m.remove_done("s4", "bungee", T0 + DAY, path=path)
    r = rower_of(path, "s4")
    assert every(r, "bolts") == (2000, 12, 0) and days(r["checks"]["strap"]) == [T0 + DAY] and days(r["checks"]["bungee"]) == []


def test_changed_strap_interval_stays_for_the_bungee_too(path):
    old_file(path, strap=(1000, 0))
    r = rower_of(path, "s4")
    assert every(r, "strap") == every(r, "bungee") == (1000, 0, 0)


def test_dyed_water_is_changed_every_year(path):
    setup_waterrower(path)
    m.water_change("s4", at=T0, dyed=True, path=path, now=T0)
    note = {"id": "water", "state": "overdue", "text": "Change the dyed water"}
    assert note not in m.due_note(path, now=T0 + 300 * DAY) and note in m.due_note(path, now=T0 + 366 * DAY)
    assert m.view(path, now=T0 + 340 * DAY)["rowers"][0]["water_state"] == "soon"
    m.set_rower("s4", {"dyed": False}, path=path)
    assert note not in m.due_note(path, now=T0 + 366 * DAY)


def test_note_off(path):
    setup_waterrower(path)
    m.set_note(False, path=path)
    assert m.due_note(path, now=T0 + 400 * DAY) == []
    assert m.view(path)["enabled"]
    m.set_note(True, path=path)
    m.set_maint("rower-1", False, path=path)
    assert not m.view(path)["enabled"]
    assert m.due_note(path, now=T0 + 400 * DAY) == []


def test_bad_file_and_ids(path):
    with open(path, "w") as f:
        f.write('{"enabled": true, "rowers": {"../x": {}, "sr-ab": {"type": "boat", "checks": {"bolts": "x"}}}}')
    data = m.load(path)
    assert list(data["rowers"]) == ["sr-ab"] and data["rowers"]["sr-ab"]["type"] is None
    with open(path, "w") as f:
        f.write("not json")
    assert m.load(path) == m.empty()
    with pytest.raises(ValueError):
        m.select("nope", path=path)


def test_recorder_counts_and_tags_water_level(tmp_path):
    mpath = str(tmp_path / "m.json")
    tdir = str(tmp_path / "trainings")
    setup_waterrower(mpath)
    m.set_rower("s4", {"water_l": 18}, path=mpath)
    q = LatestDeque(maxlen=1)
    rec = recorder.Recorder([q], "s4", ["BLE"], path=tdir, live=lambda: True, maintenance_path=mpath)
    t = 0.0
    for i in range(300):
        q.append({"total_distance_m": i * 4, "total_strokes": i // 2, "stroke_rate": 48, "watts": 150,
                  "instantaneous pace": 125, "total_kcal": i, "heart_rate": 0})
        rec.tick(now=t)
        t += 1.0
    rec.stop()
    saved = store.listing(tdir)["trainings"]
    assert len(saved) == 1 and saved[0]["water_l"] == 18
    r = rower_of(mpath, "s4")
    assert r["sessions"] == 2 and r["counted_m"] > 3000 + 1000


def test_web_actions(path, monkeypatch):
    sys.path.insert(0, os.path.join(HERE, "..", "adapters", "web"))
    import server
    monkeypatch.setattr(m, "MAINTENANCE_FILE", path)
    s = server.maintenance_summary()
    assert (s["enabled"], s["note"], s["due"]) == (False, True, [])
    m.count_session("sr", "AA:BB:CC:DD:EE:01", "SmartRow", 2000000, 0, 0, path=path, now=T0)
    server.devices_action("rower_maint", {"rower": "rower-1", "on": True})
    v = server.maintenance_action("settings", {"note": True})
    assert v["enabled"] and v["rowers"][0]["suggested"] is None and v["rowers"][0]["checks"] == []
    v = server.maintenance_action("rower", {"rower": "sr-aabbccddee01", "type": "magnetic", "evil": 1})
    assert [c["id"] for c in v["rowers"][0]["checks"]] == ["bolts", "seat", "strap", "rail"]
    v = server.maintenance_action("done", {"rower": "sr-aabbccddee01", "check": "bolts"})
    was = [c["log"] for c in v["rowers"][0]["checks"] if c["id"] == "bolts"][0][0]["at"]
    v = server.maintenance_action("change_done", {"rower": "rower-1", "check": "bolts", "was": was, "at": T0})
    assert [days(c) for c in v["rowers"][0]["checks"] if c["id"] == "bolts"] == [[T0]]
    v = server.maintenance_action("remove_done", {"rower": "rower-1", "check": "bolts", "was": T0})
    assert [c["log"] for c in v["rowers"][0]["checks"] if c["id"] == "bolts"] == [[]]
    with pytest.raises(ValueError):
        server.maintenance_action("rower", {"rower": "sr-aabbccddee01", "type": "boat"})
    with pytest.raises(ValueError):
        server.maintenance_action("nope", {})
    assert server.maintenance_summary()["enabled"] is True


def test_saved_rowers_from_devices_tab(path, tmp_path):
    from adapters import devices
    dpath = str(tmp_path / "devices.json")
    devices.add("sr", "CC:11:22:33:44:55", name="SmartRow", nick="Club rower", path=dpath)
    devices.add("ftms", "5A:00:00:00:00:0F", name="Android Tablet", nick="My tablet", path=dpath, match="name")
    devices.add("s4", "ABC123", name="S4 Monitor", path=dpath)
    v = m.view(path, now=T0, prefer_kind="ftms")
    assert v["sensors"] == [] and v["rowers"][0]["id"] == "rower-1"
    # saved devices become sensors when added to a rower, before any session, with their nicknames
    m.add_sensor("ftms-name-android-tablet", path=path)
    m.add_sensor("sr-cc1122334455", path=path)
    m.add_sensor("ftms-cc0000000009", "FTMS rower", m.add_rower("FTMS rower", path), path=path)
    v = m.view(path, now=T0, prefer_kind="ftms")
    assert [x["name"] for x in v["rowers"][0]["sensors"]] == ["My tablet", "Club rower", "S4 Monitor"]
    assert v["rowers"][1]["sensors"] == [{"id": "ftms-cc0000000009", "name": "FTMS rower"}]
    with pytest.raises(ValueError):
        m.add_sensor("rower-1", path=path)
    # a session over a sensor counts on its rower; its metres stay when the sensor goes
    m.count_session("sr", "CC:11:22:33:44:55", "SmartRow", 2000, 600, 200, path=path, now=T0)
    assert m.view(path, now=T0)["rowers"][0]["odometer_m"] == 2000
    m.remove("sr-cc1122334455", path=path)
    assert m.view(path, now=T0)["rowers"][0]["odometer_m"] == 2000


def test_on_for_the_rowers_that_were_set_up(path):
    """Files from before each rower had its own switch: nothing that was in use goes off."""
    setup_waterrower(path)
    m.add_sensor("ftms-aabbcc000002", "Hotel", m.add_rower("Hotel", path), path=path)
    data = m.load(path)
    for r in data["rowers"].values():
        del r["maint"]
    m.save(data, path)
    assert {r["name"]: r["maint"] for r in m.view(path)["rowers"]} == {"My rower": True, "Hotel": False}
    data["enabled"] = False
    m.save(data, path)
    assert not any(r["maint"] for r in m.view(path)["rowers"])


def test_old_file_with_a_rower_per_input_becomes_one(path):
    """Older versions kept a rower per input (SmartRow and the tablet's FTMS rebroadcast on
    the same rower showed twice): they become one rower, "My rower", with the set-up one's
    settings and all their km."""
    data = m.load(path)
    for rid, kind, name, km in (("sr-aabbccddee01", "sr", "SmartRow", 5000), ("ftms-name-android-tablet", "ftms", "Android Tablet", 2000)):
        r = data["rowers"][rid] = m.new_rower(kind, name, T0)
        r["counted_m"], r["sessions"] = km, 1
    data["rowers"]["ftms-name-android-tablet"]["type"] = "waterrower"
    data["rowers"]["s4"] = dict(m.new_rower("s4", None, T0), counted_m=1000, sessions=1, separate=True, start_m=0)
    data["current"] = "sr-aabbccddee01"
    m.save(data, path)
    v = m.view(path, now=T0)
    assert [(r["id"], r["name"], r["odometer_m"], r["type"]) for r in v["rowers"]] == [("rower-1", "My rower", 8000, "waterrower")]
    assert {x["id"]: x["rower"] for x in v["sensors"]} == {
        "sr-aabbccddee01": "rower-1", "ftms-name-android-tablet": "rower-1", "s4": "rower-1"}
    m.set_note(True, path=path)                    # the change is kept, and stays the same
    assert m.load(path)["rowers"]["rower-1"]["counted_m"] == 8000 and len(m.view(path, now=T0)["rowers"]) == 1


def test_rowers_for_the_connections_page(path, tmp_path):
    """The rowers with the sensors on each; a saved device on no rower yet is with an only rower,
    with more rowers it has to be added to one."""
    now = T0
    s = m.summary(path, now)
    assert s["enabled"] is False and s["due"] == []
    assert s["rowers"] == [{"id": "rower-1", "name": "My rower", "type": None, "about": "", "sensors": [], "maint": False, "known": None, "place": "", "looks": None, "drawing": "", "water_l": None, "water_range": None,
                            "takes": {"kinds": [], "text": "", "own": False, "hand": ["s4", "sr", "pmble", "pmusb", "ftms", "fec"], "later": [],
                                      "several": False, "names": {}, "scan": []}}]
    assert not os.path.exists(path)
    m.set_rower("rower-1", {"type": "waterrower", "model": "original"}, path)
    m.add_sensor("s4", path=path)
    m.add_sensor("ftms-aabbcc000002", "Fan rower", m.add_rower("Fan rower", path), path=path)
    m.set_rower("rower-2", {"type": "air"}, path)
    from adapters import devices
    devices.add("sr", "AA:BB:CC:00:00:01", name="SmartRow", path=m.DEVICES_PATH)
    m.select("rower-1", path)
    assert [[x["kind"] for x in r["sensors"]] for r in m.summary(path, now)["rowers"]] == [["s4"], ["ftms"]]
    m.add_sensor("s4", rower="rower-2", path=path)          # moves it
    assert [[x["kind"] for x in r["sensors"]] for r in m.summary(path, now)["rowers"]] == [[], ["s4", "ftms"]]
    m.add_sensor("s4", rower="rower-1", path=path)
    m.add_sensor("sr-aabbcc000001", rower="rower-1", path=path)
    s = m.summary(path, now)
    assert s["current"] == "rower-1"
    assert [(r["name"], r["about"], [x["kind"] for x in r["sensors"]]) for r in s["rowers"]] == [
        ("My rower", "WaterRower, Original series", ["s4", "sr"]), ("Fan rower", "Air / fan rower", ["ftms"])]
    assert s["rowers"][0]["sensors"][1]["id"] == "sr-aabbcc000001"
