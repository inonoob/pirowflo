"""A second rower that is kept out of Progress, FTP and VO2max (Devices page)."""

import json
import os
import re
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from adapters import devices, known_rowers, maintenance  # noqa: E402
from adapters.trainings import ftp, recorder, rowing, session, store  # noqa: E402
from adapters.web import server  # noqa: E402

MAIN, SECOND = "AA:BB:CC:00:00:01", "CC:BB:CC:00:00:02"
KIM = {"id": "a1", "name": "Kim", "weight_kg": 70, "sex": "m", "ftp": 150}
START = 1900000000


@pytest.fixture
def pi(tmp_path, monkeypatch):
    monkeypatch.setattr(devices, "DEVICES_FILE", str(tmp_path / "devices.json"))
    monkeypatch.setattr(maintenance, "MAINTENANCE_FILE", str(tmp_path / "maintenance.json"))
    monkeypatch.setattr(store, "TRAININGS_DIR", str(tmp_path / "trainings"))
    devices.add("ftms", MAIN, name="Main rower", match="address")
    devices.add("ftms", SECOND, name="EW-ST-0001", match="address")
    return tmp_path


def save(n, address, name, seconds, watts):
    """2.000 m, rowed to the end."""
    start = START + n * 86400
    done = session.build([{"t": start + t, "distance_m": 2000 * t / seconds, "speed": 2000 / seconds, "watts": watts, "spm": 24, "hr": 0,
                           "strokes": t * 24 // 60, "kcal": 0, "stroke_length": 0, "work": 0, "force": 0} for t in range(1, seconds + 1)], start)
    info = {"address": address, "name": name, "changing": False}
    return store.save(done, "ftms", ["ble"], athlete=KIM, tags={"rower": recorder._rower("ftms", info)},
                      rowing={"type": "distance", "target": 2000, "done": True, "time_s": seconds, "distance_m": 2000,
                              "pace_s": seconds / 4, "watts": watts})


def test_the_second_rower_does_not_mix(pi):
    a = save(0, MAIN, "Main rower", 500, 220)
    b = save(1, SECOND, "EW-ST-0001", 400, 300)
    second = devices.load()["saved"][1]["id"]
    # as long as it isn't set, everything counts
    assert [p["id"] for p in ftp.points(rowing.history(store.rows(), KIM))] == [a, b]
    assert rowing.record_ids(store.rows()) == {b}

    devices.set_apart([second], True)                                 # also for what is already saved
    first, other = rowing.history(store.rows(), KIM)
    assert (first["apart"], other["apart"]) == (False, True)
    assert first["vo2max"] and other["vo2max"] is None and other["vo2max_row"] is None
    assert [p["id"] for p in ftp.points([first, other])] == [a]
    assert ftp.view([first, other], KIM, START + 86400)["now"]["id"] == a
    assert rowing.record_ids(store.rows()) == {a}                    # never a record
    listed = {t["id"]: t for t in store.listing()["trainings"]}
    assert listed[b]["apart"] and not listed[b]["record"] and listed[a]["record"] and not listed[a]["apart"]
    page = server.training_data(b)
    assert page["vo2max"] is None and "kept out of Progress" in page["vo2max_why"]

    devices.set_apart([second], False)
    assert rowing.record_ids(store.rows()) == {b}


def test_only_rowers_can_be_kept_out(pi):
    devices.add("hr", ant_number=12345)
    assert not any(d.get("apart") for d in devices.set_apart(["hr-12345"], True)["saved"])
    devices.set_apart(["hr-12345"], False)
    devices.add("s4", "ABC1", name="S4 Monitor")
    devices.set_apart(["s4"], True)
    assert devices.apart() == {maintenance.rower_id("s4", "ABC1")}
    devices.set_apart(["s4"], False)
    assert devices.apart() == set() and "apart_gone" not in devices.load()


def test_records_on_the_small_screen_are_of_the_connected_rower(pi, monkeypatch):
    save(0, MAIN, "Main rower", 500, 220)
    save(1, SECOND, "EW-ST-0001", 400, 300)
    devices.set_apart([devices.load()["saved"][1]["id"]], True)
    monkeypatch.setattr(server.athletes, "load", lambda: {"current": "a1", "athletes": [KIM]})
    monkeypatch.setattr(server.athletes, "get", lambda s, who: KIM)

    def live(address):
        return {"connections": {"input": {"kind": "ftms", "state": "connected", "address": address, "name": "x"}}}
    for address, best in ((MAIN, {"distance:2000": 500}), (SECOND, {})):
        monkeypatch.setattr(server, "read_live", lambda: live(address))
        assert server.rowing_menu()["records"] == best
    monkeypatch.setattr(server, "read_live", lambda: None)
    assert server.rowing_menu()["records"] == {"distance:2000": 500}


def test_it_has_its_own_odometer(pi):
    maintenance.count_session("ftms", MAIN, "Main rower", 1000)
    maintenance.count_session("ftms", SECOND, "EW-ST-0001", 500)
    maintenance.count_session("ftms", SECOND, "EW-ST-0001", 500)
    data = maintenance.load()["rowers"]
    assert sorted(r["counted_m"] for r in data.values() if r["kind"] == "rower") == [1000, 1000]


STATIC = os.path.join(os.path.dirname(server.__file__), "static")


def rowers():
    return {r["name"]: [x["id"] for x in r["sensors"]] for r in maintenance.summary()["rowers"]}


def act(action, **body):
    return server.devices_action("rower_" + action, body)


HOTEL = {"kind": "ftms", "address": "CC:BB:CC:00:00:03", "name": "Hotel", "changing": "false"}


def hotel():
    """The rower first, then its sensor."""
    act("new", name="Hotel")
    act("add", rower=maintenance.summary()["current"], **HOTEL)


def test_a_rower_for_a_trip(pi):
    """Added, chosen and removed on the Devices page, with Maintenance off. Its trainings stay as they were."""
    devices.drop([d["id"] for d in devices.load()["saved"][1:]])
    main = devices.load()["saved"][0]["id"]
    hotel()
    now, trip = maintenance.summary(), devices.load()["saved"][-1]["id"]
    assert rowers() == {"My rower": [main], "Hotel": [trip]}             # what was saved before stays at home
    assert now["current"] == "rower-2" and not now["enabled"]
    act("name", rower="rower-2", name="Gym")
    assert "Gym" in rowers() and devices.load()["saved"][-1]["nick"] == "Gym"

    maintenance.count_session("ftms", HOTEL["address"], "Hotel", 3000, 900, 400)
    assert [r["counted_m"] for r in maintenance.view()["rowers"]] == [0, 3000]
    save(0, MAIN, "Main rower", 500, 220)
    save(1, HOTEL["address"], "Hotel", 400, 300)
    act("apart", rower="rower-2", on=True)
    act("remove", rower="rower-2")
    assert rowers() == {"My rower": [main]} and maintenance.summary()["current"] == "rower-1"
    assert [d["id"] for d in devices.load()["saved"]] == [main]
    assert [r["apart"] for r in store.rows()] == [True, False]           # the newest first: not in Progress all of a sudden
    hotel()                                                              # the next trip
    assert devices.load()["saved"][-1]["apart"] is True and "apart_gone" not in devices.load()


def test_only_the_chosen_rower_is_connected(pi):
    main = devices.load()["saved"][0]["id"]
    devices.drop([devices.load()["saved"][1]["id"]])
    hotel()

    def takes(kind="ftms"):
        c = devices.RowerChooser(kind)
        return c.mode, [a for a in (MAIN, HOTEL["address"], "CC:BB:CC:00:00:09") if c.offer(a, "x")]
    assert takes() == ("manual", [HOTEL["address"]])
    maintenance.select("rower-1")
    assert takes() == ("manual", [MAIN])
    devices.drop([main])                                                 # rowed with, not saved: any but the hotel's
    assert takes() == ("auto", [MAIN, "CC:BB:CC:00:00:09"])
    assert takes("sr")[0] == "auto"                                      # a kind no rower has
    act("drop", rower="rower-1", sensor=main)
    maintenance.set_rower("rower-1", {"type": "waterrower"})
    assert takes() == ("manual", [HOTEL["address"]])                     # a WaterRower has no FTMS: the hotel's is meant


def test_the_first_rower_takes_the_empty_place(pi):
    devices.drop([d["id"] for d in devices.load()["saved"]])
    hotel()
    assert list(rowers()) == ["Hotel"]
    with pytest.raises(ValueError):
        act("remove", rower="rower-1")                                   # the last one stays, with its device
    assert len(devices.load()["saved"]) == 1


def test_sensors_of_a_rower(pi):
    """More than one on a rower, moved between them; a new one counts in Progress like the rest."""
    main, second = (d["id"] for d in devices.load()["saved"])
    data = devices.load()
    data["saved"][1].update(name="Tablet", nick="Tablet")
    devices.save(data)
    act("new", name="Second")
    assert rowers() == {"My rower": [main, second], "Second": []}
    act("add", rower="rower-2", kind="ftms", sensor=second, name="Second")
    assert rowers() == {"My rower": [main], "Second": [second]}
    act("apart", rower="rower-2", on=True)
    act("add", rower="rower-2", kind="sr", address="CC:BB:CC:00:00:04", name="SmartRow", changing="false")
    assert devices.apart() == {second, "sr-ccbbcc000004"}
    act("add", rower="rower-1", kind="sr", sensor="sr-ccbbcc000004", name="SmartRow")
    assert rowers() == {"My rower": [main, "sr-ccbbcc000004"], "Second": [second]} and devices.apart() == {second}
    act("drop", rower="rower-1", sensor=main)
    assert rowers()["My rower"] == ["sr-ccbbcc000004"] and len(devices.load()["saved"]) == 2
    for bad in ({"rower": None, "sensor": main}, {"rower": "rower-9", "sensor": main}, {"sensor": main}, {"rower": "rower-1", "sensor": second}):
        with pytest.raises(ValueError):
            act("drop", **bad)


def test_maintenance_for_one_rower(pi):
    """On for the rower at home, off for the others."""
    act("new", name="Second")
    act("maint", rower="rower-1", on=True)
    for rid in ("rower-1", "rower-2"):
        maintenance.set_rower(rid, {"type": "air"})
        maintenance.select(rid)
        assert bool(maintenance.due_note(now=START * 1.2)) == (rid == "rower-1")
    now = maintenance.summary()
    assert now["enabled"] and [r["maint"] for r in now["rowers"]] == [True, False]
    act("maint", rower="rower-1", on=False)
    assert not maintenance.summary()["enabled"]


def test_known_rowers_file():
    kinds = set(devices.ROWERS)
    for r in known_rowers.ROWERS:
        assert r["connect"] and set(r["connect"]) <= kinds and isinstance(r["tested"], bool)
        assert r.get("type") in (None,) + tuple(maintenance.TYPES)
        assert r.get("starts") or r.get("match") or r.get("kinds")
        for s in r.get("starts", []):
            assert s == s.upper() and known_rowers.find("ftms", s + "01") is r, s
    a = known_rowers.about("ftms", "ew-st-0001")
    assert a["drawing"] == "wp1500" and a["name"] == "Water rower" and "power" in a["lacks"] and a["text"].startswith("Probably a Christopeit WP 1500")
    assert known_rowers.about("pmble", "PM5 430000000")["connect"] == ["pmusb", "pmble", "fec"]
    assert known_rowers.about("ftms", "Tablet 01", True)["text"].startswith("Probably a phone or tablet")
    plain = known_rowers.about("ftms", "Something")
    assert plain["name"] is None and plain["connect"] == ["ftms"] and plain["drawing"] is None and plain["tested"] is None


def test_a_found_rower_is_added_in_one_go(pi):
    act("new", name="WaterRower", sensors=[
        {"kind": "s4", "name": "S4 Monitor"}, {"kind": "sr", "address": "AA:BB:CC:00:00:06", "name": "SmartRow"}])
    assert rowers()["WaterRower"] == ["s4", "sr-aabbcc000006"]
    act("new", name="WaterRower", sensors=[{"kind": "ftms", "address": "AA:BB:CC:00:00:07", "name": "Rower 07"}])
    assert "WaterRower 2" in rowers()
    with pytest.raises(ValueError):
        act("new", name="Bad", sensors=[{"kind": "hr"}])
    assert "Bad" not in rowers()


def test_a_rower_added_by_hand_is_remembered(pi):
    act("new", name="Home", sensors=[{"kind": "ftms", "address": "AA:BB:CC:00:00:07", "name": "Rower 07"}])
    act("new", name="Gym", sensors=[{"kind": "ftms", "hand": True}])
    act("apart", rower=maintenance.summary()["current"], on=True)
    look = devices.RowerChooser("ftms")                       # the first one, but not the one of another rower
    assert not look.offer("AA:BB:CC:00:00:07", "Rower 07") and look.offer("AA:BB:CC:00:00:08", "Rower 08")
    maintenance.count_session("ftms", "AA:BB:CC:00:00:08", "Rower 08", 500, 150, 60, changing=False)
    assert rowers()["Gym"] == ["ftms-aabbcc000008"]
    assert devices.apart() == {"ftms-aabbcc000008"}
    look = devices.RowerChooser("ftms")                       # from now on only this one
    assert look.offer("AA:BB:CC:00:00:08", "Rower 08") and not look.offer("AA:BB:CC:00:00:09", "Rower 09")


def test_every_rower_has_its_picture():
    page = open(os.path.join(STATIC, "app.js"), encoding="utf-8").read()
    parts = re.search(r"var PARTS = \{\n(.*?)\n  \};", page, re.S).group(1)
    pictures = set(re.findall(r"^    (\w+): \{$", parts, re.M))
    assert {r["drawing"] for r in known_rowers.ROWERS if r.get("drawing")} | set(known_rowers.DRAWINGS.values()) == pictures
    assert known_rowers.drawing(None, [("ftms", "EW-ST-0001")]) == "wp1500"
    assert known_rowers.drawing("waterrower", [("ftms", "EW-ST-0001")]) == "water"      # as it was set by hand
    assert known_rowers.drawing("water", [("ftms", "Something")]) == "wp1500"
    assert known_rowers.drawing(None, [("ftms", "Something")]) == known_rowers.drawing("magnetic", []) == ""


def test_the_picture_of_a_rower_with_an_own_name(pi):
    """The name typed for the sensor hid the Bluetooth name that tells which rower it is."""
    devices.rename(devices.load()["saved"][1]["id"], "Holiday")
    rid = maintenance.add_rower("Cellar")
    maintenance.add_sensor("ftms-ccbbcc000002", "Holiday", rid)
    r = next(x for x in maintenance.summary()["rowers"] if x["id"] == rid)
    assert (r["drawing"], r["looks"], r["sensors"][0]["name"]) == ("wp1500", "water", "Holiday")
    rid = maintenance.add_rower("My WP 1500")                          # only its name tells
    maintenance.add_sensor("ftms-aabbcc000009", "FTMS rower", rid)
    assert next(x for x in maintenance.summary()["rowers"] if x["id"] == rid)["drawing"] == "wp1500"


def test_only_what_fits_a_rower(pi):
    fits = known_rowers.fits
    water, pm5, wp = [("s4", "S4 Monitor")], [("pmble", "PM5 430000000")], [("ftms", "EW-ST-0001")]
    inputs = {"s4": ("s4", None), "sr": ("sr", "SmartRow"), "tablet": ("ftms", "Tablet 01"), "handle": ("ftms", "SmartRowFTMS 01"), "wp": ("ftms", "EW-ST-0001"), "c3": ("ftms", "WP1500-C3"),
              "usb": ("pmusb", None), "pm5": ("pmble", "PM5 430000001"), "ant": ("fec", "ANT+ rower")}

    def ok(rower_type, clues):
        return {n for n, x in inputs.items() if fits(rower_type, clues, *x)}
    for rower_type, clues in ((None, water), ("waterrower", []), ("waterrower", wp), (None, [(None, "Waterrower")])):
        assert ok(rower_type, clues) == {"s4", "sr", "tablet", "handle"}
    assert ok(None, pm5) == ok("air", pm5) == {"usb", "pm5", "ant"}
    assert ok(None, wp) == ok("water", wp) == ok(None, [("ftms", "WP1500-C3")]) == {"wp", "c3"}
    assert ok(None, []) == set(inputs)                                   # nothing is known yet
    assert ok(None, wp + water) == ok(None, wp + [(None, "Waterrower")]) == {"s4", "sr", "tablet", "handle"}      # a wrong sensor on it
    assert ok(None, [("model", "wp1500")] + water) == {"wp", "c3"}
    assert ok("magnetic", []) == {"tablet", "ant"} and ok("air", []) == {"tablet", "ant", "usb", "pm5"}


def test_a_sensor_that_does_not_fit_is_refused(pi):
    second = devices.load()["saved"][1]["id"]
    act("new", name="Holiday")
    act("add", rower="rower-2", kind="ftms", sensor=second, name="EW-ST-0001")
    maintenance.set_rower("rower-1", {"type": "waterrower"})
    listed = {r["name"]: r for r in server.maintenance_summary()["rowers"]}
    assert second in listed["My rower"]["misfits"] and {"s4", "pmusb"} <= set(listed["Holiday"]["misfits"])
    assert listed["Holiday"]["takes"]["several"] and "s4" not in listed["My rower"]["misfits"]
    before = rowers()
    for rid, x in (("rower-1", {"kind": "ftms", "sensor": second}), ("rower-2", {"kind": "s4", "name": "S4 Monitor"}),
                   ("rower-1", {"kind": "pmble", "address": "AA:BB:CC:00:00:05", "name": "PM5 430000000", "changing": "false"}),
                   ("rower-1", {"kind": "ftms", "address": "AA:BB:CC:00:00:06", "name": "SmartRowFTMS 01", "changing": "false"})):
        with pytest.raises(ValueError):
            act("add", rower=rid, **x)
    assert rowers() == before
    act("add", rower="rower-1", kind="ftms", address="AA:BB:CC:00:00:07", name="Tablet 01", changing="true")
    act("new", name="Concept2", sensors=[{"kind": "pmble", "address": "AA:BB:CC:00:00:05", "name": "PM5 430000000"}])
    act("add", rower=maintenance.summary()["current"], kind="fec", name="ANT+ rower", hand=True)
    assert [x.split("-")[0] for x in rowers()["Concept2"]] == ["pmble", "fec"]


def test_a_sensor_by_hand_on_a_known_rower(pi):
    hand = lambda t, *clues: set(known_rowers.takes(t, clues)["hand"])
    assert hand("waterrower") == {"s4", "sr", "ftms"} and hand("air", ("pmble", "PM5 430000000")) == {"pmble", "pmusb", "fec"}
    assert hand(None, ("ftms", "EW-ST-0001")) == {"ftms"} and hand(None) == set(known_rowers.INPUTS)
    assert "WaterRower Power Handle" in known_rowers.takes("waterrower", [])["later"] and not known_rowers.takes("air", [])["later"]
    act("new", name="Gym", sensors=[{"kind": "s4"}])
    gym = maintenance.summary()["current"]
    with pytest.raises(ValueError):
        act("add", rower=gym, kind="pmble", name="Concept2", hand=True)
    act("add", rower=gym, kind="ftms", name="FTMS rower", hand=True)
    assert rowers()["Gym"] == ["s4", "ftms-hand-" + gym]
    maintenance.count_session("ftms", "AA:BB:CC:00:00:08", "Tablet 08", 500, 150, 60, changing=False)
    assert rowers()["Gym"] == ["s4", "ftms-aabbcc000008"]             # from now on only this one


def test_the_model_of_a_new_rower(pi):
    models = {m["id"]: m for m in known_rowers.models()}
    assert list(models)[:3] == ["waterrower", "concept2", "wp1500"] and list(models)[-1] == ""
    assert set(models["waterrower"]["hand"]) == {"s4", "sr", "ftms"} and models["wp1500"]["hand"] == ["ftms"]
    act("new", name="Holiday", known="wp1500", sensors=[{"kind": "ftms", "hand": True, "name": "FTMS rower"}])
    act("new", name="Club", known="concept2")
    listed = {r["name"]: r for r in server.maintenance_summary()["rowers"]}
    assert (listed["Holiday"]["looks"], listed["Holiday"]["drawing"], listed["Holiday"]["takes"]["scan"]) == ("water", "wp1500", ["C3 sensor"])
    assert listed["Club"]["drawing"] == "fan" and "s4" in listed["Club"]["misfits"]      # also without a sensor
    with pytest.raises(ValueError):
        act("add", rower=listed["Club"]["id"], kind="s4", name="S4 Monitor")
    before = rowers()
    with pytest.raises(ValueError):
        act("new", name="Other", known="unknown")
    assert rowers() == before


def test_where_a_rower_is(pi):
    act("new", name="Holiday", known="wp1500", place=" Hotel by the sea\n")
    place = lambda: {r["name"]: r["place"] for r in maintenance.summary()["rowers"]}
    assert place() == {"My rower": "", "Holiday": "Hotel by the sea"}
    act("place", rower="rower-1", place="At home")
    act("place", rower="rower-2", place="")
    assert place() == {"My rower": "At home", "Holiday": ""}


def test_the_rower_of_a_training(pi):
    act("name", rower="rower-1", name="At home")
    a = save(0, MAIN, "Main rower", 500, 220)
    b = save(1, "AA:BB:CC:00:00:08", "Unknown", 500, 220)
    on = {t["id"]: t["rowed_on"] for t in store.listing()["trainings"]}
    assert on == {a: "At home", b: ""}
    act("name", rower="rower-1", name="Boat house")                    # a new name, also for the trainings before
    assert server.training_data(a)["rowed_on"] == "Boat house"
    assert store.rowed_on({"rower": "ftms-gone", "rower_name": "Hotel"}, {}) == "Hotel"       # forgotten since
    assert store.rowed_on({"interface": "sr"}, {"sr": "At home"}) == "At home"                # saved before it was kept


def test_the_graph_of_very_different_strokes():
    """A row with strokes of 1 and of 30 m made the page look for its scale without an end."""
    node = shutil.which("node")
    if not node:
        pytest.skip("needs node")
    page = open(os.path.join(STATIC, "app.js"), encoding="utf-8").read()
    graph = re.search(r"  function dotGraph\(x\) \{.*?\n  \}\n", page, re.S).group(0)
    code = """var thousands = String, seen = []; function frame(x, lo, hi, step) { seen.push([lo, hi, step]); }
%s
for (var lo = 0; lo < 30; lo++) for (var hi = lo; hi < 300; hi += 7) dotGraph({ pts: [[1, 1, lo, 1], [2, 2, hi, 2]] });
console.log(JSON.stringify(seen));""" % graph
    seen = json.loads(subprocess.run([node, "-e", code], capture_output=True, text=True, check=True, timeout=20).stdout)
    assert len(seen) > 1000 and all(lo < hi and (hi - lo) / step <= 4 for lo, hi, step in seen)


def test_the_c3_sensor_on_the_rower_with_its_own_bluetooth(pi):
    second = devices.load()["saved"][1]["id"]
    act("new", name="Holiday")
    act("add", rower="rower-2", kind="ftms", sensor=second, name="EW-ST-0001")
    act("add", rower="rower-2", kind="ftms", address="AA:BB:CC:00:00:03", name="WP1500-C3", changing="false")
    assert rowers()["Holiday"] == [second, "ftms-aabbcc000003"]
    c3 = known_rowers.about("ftms", "WP1500-C3")
    assert "power" in c3["sends"] and c3["text"].startswith("The C3 sensor") and c3["drawing"] == "wp1500"
    with pytest.raises(ValueError):                       # not on a WaterRower
        maintenance.set_rower("rower-1", {"type": "waterrower"})
        act("add", rower="rower-1", kind="ftms", sensor="ftms-aabbcc000003", name="WP1500-C3")
    maintenance.count_session("ftms", "AA:BB:CC:00:00:03", "WP1500-C3", 500, 150, 60)
    assert rowers()["Holiday"] == [second, "ftms-aabbcc000003"] and "ftms-aabbcc000003" not in rowers()["My rower"]


def test_a_training_keeps_what_measured_it(pi):
    records = [{"t": START + t, "distance_m": 4.0 * t, "speed": 4.0, "watts": 180, "spm": 24, "hr": 0, "strokes": t * 24 // 60, "kcal": 0,
                "stroke_length": 139, "work": 380, "force": 0} for t in range(1, 301)]
    for name, sensor in (("WP1500-C3", "C3 sensor"), ("EW-ST-0001", "its own Bluetooth"), ("Tablet 01", None)):
        done = session.build(records, START)
        assert recorder.save(done, "ftms", ["ble"], {"name": name, "address": "AA:BB:CC:00:00:03", "changing": False}, KIM, None)
        assert store.load(done["id"]).get("sensor") == sensor


def test_one_of_two_sensors_of_a_kind(tmp_path, monkeypatch):
    """A rower's own Bluetooth and the C3 sensor are both FTMS: only the chosen one is connected."""
    monkeypatch.setattr(maintenance, "MAINTENANCE_FILE", str(tmp_path / "m.json"))
    monkeypatch.setattr(maintenance, "DEVICES_PATH", str(tmp_path / "d.json"))
    monkeypatch.setattr(devices, "DEVICES_FILE", str(tmp_path / "d.json"))
    rid = maintenance.add_rower("Hotel rower")
    own, c3 = {"kind": "ftms", "address": "AA:BB:CC:00:00:02", "name": "EW-ST-0001", "changing": False}, {
        "kind": "ftms", "address": "AA:BB:CC:00:00:04", "name": "WP1500-C3", "changing": False}
    server.rower_action("rower_add", dict(own, rower=rid))
    assert "label" not in maintenance.summary()["rowers"][0]["sensors"][0]
    server.rower_action("rower_add", dict(c3, rower=rid))

    def taken():
        chooser = devices.RowerChooser("ftms")
        return [x["name"] for x in (own, c3) if chooser.offer(x["address"], x["name"])]
    assert taken() == ["WP1500-C3"]           # the one added last
    sensors = maintenance.summary()["rowers"][0]["sensors"]
    assert [(x["label"], x["picked"]) for x in sensors] == [("Its own Bluetooth", False), ("C3 sensor", True)]
    for x in sensors:
        server.rower_action("rower_pick", {"rower": rid, "sensor": x["id"]})
        assert taken() == [x["name"]]
    with pytest.raises(ValueError):
        server.rower_action("rower_pick", {"rower": rid, "sensor": "ftms-aabbcc000009"})
    server.rower_action("rower_drop", {"rower": rid, "sensor": sensors[1]["id"]})
    assert taken() == ["EW-ST-0001"]


def test_water_level_of_another_makers_rower(tmp_path, monkeypatch):
    path = str(tmp_path / "m.json")
    monkeypatch.setattr(maintenance, "MAINTENANCE_FILE", path)
    monkeypatch.setattr(maintenance, "DEVICES_PATH", str(tmp_path / "d.json"))
    monkeypatch.setattr(devices, "DEVICES_FILE", str(tmp_path / "d.json"))
    rid = maintenance.add_rower("Hotel rower", known="wp1500")
    maintenance.add_sensor("ftms-aabbcc000004", "WP1500-C3", rid)
    row = lambda: maintenance.count_session("ftms", "AA:BB:CC:00:00:04", "WP1500-C3", 500, 120, 50, changing=False)
    maintenance.set_rower(rid, {"type": "water"})
    assert maintenance.water_level("ftms") is None and "water_l" not in row()      # optional, no guess
    server.rower_action("rower_water", {"rower": rid, "litres": "11,5"})
    assert maintenance.water_level("ftms") == 11.5 and row()["water_l"] == 11.5
    for bad in ("2", "30", "a lot"):
        with pytest.raises(ValueError):
            server.rower_action("rower_water", {"rower": rid, "litres": bad})
    server.rower_action("rower_water", {"rower": rid, "litres": ""})
    assert maintenance.water_level("ftms") is None
    air = maintenance.add_rower("Concept2", known="concept2")
    with pytest.raises(ValueError):
        server.rower_action("rower_water", {"rower": air, "litres": "11"})
    # the WaterRower's 17 L that such a rower got by itself before
    data = json.load(open(path))
    data["rowers"][rid]["water_l"] = 17
    assert maintenance._clean(data)["rowers"][rid]["water_l"] == 17
    del data["rowers"][rid]["level"]
    assert maintenance._clean(data)["rowers"][rid]["water_l"] is None
