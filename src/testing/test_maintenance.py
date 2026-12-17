"""Tests for adapters/maintenance (Maintenance tab: checks, water, lifetime km per rower).

Run with: python -m pytest src/testing/test_maintenance.py
"""

import json
import os
import sys
import tempfile

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from adapters import maintenance as m  # noqa: E402
from adapters.livestatus import LatestDeque  # noqa: E402
from adapters.trainings import recorder, store  # noqa: E402

DAY = 86400
T0 = 1797148320  # 2026-12-13


@pytest.fixture(autouse=True)
def no_saved_devices(tmp_path, monkeypatch):
    monkeypatch.setattr(m, "DEVICES_PATH", str(tmp_path / "devices.json"))


@pytest.fixture
def path(tmp_path):
    return str(tmp_path / "maintenance.json")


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
    sr = data["rowers"]["sr-aabbccddee01"]
    assert sr["counted_m"] == 7000 and sr["sessions"] == 2 and sr["strokes"] == 720
    assert data["current"] == "sr-aabbccddee01"
    assert m.count_session("s4", None, None, 0, path=path) == {}   # nothing rowed: not counted
    assert m.load(path)["rowers"]["sr-aabbccddee01"]["sessions"] == 2


def test_one_rower_by_default(path):
    """Most people have one rower: a new input counts on it, whatever the input."""
    m.count_session("sr", "AA:BB:CC:DD:EE:01", "SmartRow", 5000, 1260, 520, path=path, now=T0)
    m.count_session("s4", None, "WaterRower S4", 1000, 240, 100, path=path, now=T0 + 20)
    v = m.view(path, now=T0)
    assert len(v["rowers"]) == 1
    r = v["rowers"][0]
    assert r["id"] == "sr-aabbccddee01" and r["odometer_m"] == 6000
    assert r["inputs"] == [{"id": "s4", "name": "WaterRower S4"}]
    assert r["suggested"] == "waterrower" and r["has_s4"]       # an S4 among the inputs: a WaterRower
    # a second rower: separate the input, it counts on its own from then on
    m.link("s4", None, path=path)
    m.count_session("s4", None, None, 1000, 240, 100, path=path, now=T0 + 30)
    ids = {x["id"]: x["odometer_m"] for x in m.view(path, now=T0)["rowers"]}
    assert ids == {"sr-aabbccddee01": 6000, "s4": 1000}
    # and stays separate (not joined again as "unused")
    m.set_settings(enabled=True, path=path)
    assert len(m.view(path, now=T0)["rowers"]) == 2


def setup_waterrower(path, now=T0):
    m.count_session("s4", None, None, 3000, 720, 300, path=path, now=now)
    m.set_settings(enabled=True, path=path)
    m.set_rower("s4", {"type": "waterrower", "model": "original"}, path=path, now=now)


def test_type_gives_checks(path):
    setup_waterrower(path)
    r = m.load(path)["rowers"]["s4"]
    assert set(r["checks"]) == {"chlorine", "bolts", "seat", "strap", "rail"}
    assert r["water_l"] == 17
    m.set_rower("s4", {"type": "air"}, path=path, now=T0)
    v = m.view(path, now=T0)["rowers"][0]
    assert [c["id"] for c in v["checks"]] == ["bolts", "seat", "strap", "rail", "fan", "chain"]
    assert v["parts_url"] is None


def test_states_by_km_and_months(path):
    setup_waterrower(path)
    assert m.due_note(path, now=T0 + DAY) == []
    # 1 900 km later: strap (1 500 km) overdue, listed first, bolts (2 000 km) due soon
    m.count_session("s4", None, None, 1900000, 0, 0, path=path, now=T0 + 2 * DAY)
    note = m.due_note(path, now=T0 + 2 * DAY)
    assert note == [{"id": "strap", "state": "overdue", "text": "Strap and bungee: 1 900 km since last time"},
                    {"id": "bolts", "state": "soon", "text": "Tighten frame bolts: 1 900 km since last time"}]
    # 6 months later: chlorine overdue, listed first
    later = T0 + 190 * DAY
    m.count_session("s4", None, None, 200000, 0, 0, path=path, now=later)
    note = m.due_note(path, now=later)
    assert note[0] == {"id": "chlorine", "state": "overdue", "text": "Chlorine tablet due"}
    assert {"id": "bolts", "state": "overdue", "text": "Tighten frame bolts: 2 100 km since last time"} in note
    # Done resets it
    m.done("s4", "bolts", path=path, now=later)
    assert "bolts" not in [n["id"] for n in m.due_note(path, now=later)]


def test_chlorine_tablets_water_change_and_dye(path):
    setup_waterrower(path)
    m.done("s4", "chlorine", path=path, now=T0 + DAY)
    m.done("s4", "chlorine", path=path, now=T0 + 2 * DAY)
    assert m.load(path)["rowers"]["s4"]["tablets"] == 2
    m.water_change("s4", at=T0 + 10 * DAY, water_l=17.5, path=path, now=T0 + 20 * DAY)
    r = m.load(path)["rowers"]["s4"]
    assert r["tablets"] == 0 and r["water_changed"] == T0 + 10 * DAY and r["water_l"] == 17.5
    assert r["checks"]["chlorine"]["done_at"] == T0 + 10 * DAY
    v = m.view(path, now=T0 + 20 * DAY)["rowers"][0]
    assert v["days_in_tank"] == 10
    # dyed water: chlorine paused, never in the note
    m.set_rower("s4", {"dyed": True}, path=path)
    later = T0 + 400 * DAY
    st = m.check_state(m.load(path)["rowers"]["s4"], "chlorine", later)
    assert st["state"] == "paused"
    assert "chlorine" not in [n["id"] for n in m.due_note(path, now=later)]


def test_future_date_is_today(path):
    setup_waterrower(path)
    m.water_change("s4", at=T0 + 999 * DAY, path=path, now=T0)
    assert m.load(path)["rowers"]["s4"]["water_changed"] == T0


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
    r = m.load(path)["rowers"]["s4"]
    assert r["checks"]["rail"]["on"] is False and r["checks"]["bolts"]["km"] == 1000
    with pytest.raises(ValueError):
        m.set_check("s4", "bolts", km=0, months=0, path=path)
    with pytest.raises(ValueError):
        m.set_check("s4", "fan", on=True, path=path)
    # an off check never shows in the note
    assert "rail" not in [n["id"] for n in m.due_note(path, now=T0 + 400 * DAY)]


def test_note_off(path):
    setup_waterrower(path)
    m.set_settings(note=False, path=path)
    assert m.due_note(path, now=T0 + 400 * DAY) == []
    m.set_settings(note=True, enabled=False, path=path)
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
    r = m.load(mpath)["rowers"]["s4"]
    assert r["sessions"] == 2 and r["counted_m"] > 3000 + 1000


def test_web_actions(path, monkeypatch):
    sys.path.insert(0, os.path.join(HERE, "..", "adapters", "web"))
    import server
    monkeypatch.setattr(m, "MAINTENANCE_FILE", path)
    assert server.maintenance_summary() == {"enabled": False, "note": True, "due": []}
    m.count_session("sr", "AA:BB:CC:DD:EE:01", "SmartRow", 2000000, 0, 0, path=path, now=T0)
    v = server.maintenance_action("settings", {"enabled": True})
    assert v["enabled"] and v["rowers"][0]["suggested"] is None and v["rowers"][0]["checks"] == []
    v = server.maintenance_action("rower", {"rower": "sr-aabbccddee01", "type": "magnetic", "evil": 1})
    assert [c["id"] for c in v["rowers"][0]["checks"]] == ["bolts", "seat", "strap", "rail"]
    v = server.maintenance_action("done", {"rower": "sr-aabbccddee01", "check": "bolts"})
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
    # shown before any session, as inputs of one rower; the kind chosen on the Session page first
    assert len(v["rowers"]) == 1 and v["rowers"][0]["id"] == "ftms-name-android-tablet"
    assert v["rowers"][0]["name"] == "My tablet" and v["rowers"][0]["odometer_m"] == 0
    assert {x["id"] for x in v["rowers"][0]["inputs"]} == {"sr-cc1122334455", "s4"}
    assert v["current"] == "ftms-name-android-tablet"
    # a session over any of them counts on that one rower
    m.set_rower("ftms-name-android-tablet", {"type": "waterrower"}, path=path, now=T0)
    m.count_session("sr", "CC:11:22:33:44:55", "SmartRow", 2000, 600, 200, path=path, now=T0)
    assert m.view(path, now=T0, prefer_kind="ftms")["rowers"][0]["odometer_m"] == 2000


def test_same_rower_two_inputs(path):
    """A SmartRow and the tablet rebroadcasting it are one WaterRower."""
    setup = dict(path=path, now=T0)
    m.count_session("sr", "CC:11:22:33:44:55", "SmartRow", 3000, 600, 300, **setup)
    m.count_session("ftms", "5A:00:00:00:00:11", "Android Tablet", 2000, 400, 200, changing=True, **setup)
    m.set_settings(enabled=True, path=path)
    m.set_rower("sr-cc1122334455", {"type": "waterrower", "water_l": 18}, **setup)
    m.link("ftms-name-android-tablet", "sr-cc1122334455", path=path)
    v = m.view(path, now=T0)
    assert [r["id"] for r in v["rowers"]] == ["sr-cc1122334455"]
    r = v["rowers"][0]
    assert r["odometer_m"] == 5000 and r["inputs"] == [{"id": "ftms-name-android-tablet", "name": "Android Tablet"}]
    assert v["current"] == "sr-cc1122334455"
    # later sessions over the tablet count on the SmartRow's rower, with its water level
    tags = m.count_session("ftms", "5A:00:00:00:00:12", "Android Tablet", 1000, 200, 100, changing=True, **setup)
    assert tags == {"water_l": 18}
    assert m.view(path, now=T0)["rowers"][0]["odometer_m"] == 6000
    with pytest.raises(ValueError):
        m.link("sr-cc1122334455", "ftms-name-android-tablet", path=path)   # would point at itself
    # unlink: the tablet is its own rower again, the km stay
    m.link("ftms-name-android-tablet", None, path=path)
    ids = {r["id"]: r["odometer_m"] for r in m.view(path, now=T0)["rowers"]}
    assert ids == {"sr-cc1122334455": 6000, "ftms-name-android-tablet": 0}


def test_old_file_with_a_rower_per_input_becomes_one(path):
    """Older versions kept a rower per input (SmartRow and the tablet's FTMS rebroadcast on
    the same rower showed twice): they join the set-up rower, with their km."""
    data = m.load(path)
    for rid, kind, name, km in (("sr-aabbccddee01", "sr", "SmartRow", 5000), ("ftms-name-android-tablet", "ftms", "Android Tablet", 2000)):
        r = data["rowers"][rid] = m.new_rower(kind, name, T0)
        r["counted_m"], r["sessions"] = km, 1
    data["rowers"]["ftms-name-android-tablet"]["type"] = "waterrower"
    data["current"] = "sr-aabbccddee01"
    m.save(data, path)
    v = m.view(path, now=T0)
    assert len(v["rowers"]) == 1
    r = v["rowers"][0]
    assert r["id"] == "ftms-name-android-tablet" and r["odometer_m"] == 7000 and r["type"] == "waterrower"
    assert r["inputs"] == [{"id": "sr-aabbccddee01", "name": "SmartRow"}]
