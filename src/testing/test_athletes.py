"""Tests for athlete settings (adapters/athletes.py) and the training load in the FIT file
(adapters/trainings/load.py). Run with: python -m pytest src/testing/test_athletes.py
"""

import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "adapters", "web"))
sys.path.insert(0, HERE)

from adapters import athletes, connstatus  # noqa: E402
from adapters.livestatus import LatestDeque  # noqa: E402
from adapters.trainings import fitfile, load, recorder, store  # noqa: E402
from test_trainings import a_session, read_fit, rows  # noqa: E402


def tmp():
    return os.path.join(tempfile.mkdtemp(), "athletes.json")


ALEX = {"name": "Alex", "max_hr": 190, "ftp": 200, "hr_strap": 12345}


# --- athletes store ------------------------------------------------------------------------

def test_add_edit_pick_remove():
    p = tmp()
    assert athletes.load(p) == athletes.empty()
    data = athletes.add(ALEX, p)
    a1 = data["athletes"][0]
    assert a1["id"] == "a1" and data["current"] == "a1" and a1["hr_zones"] is None
    data = athletes.add({"name": "Sam"}, p)
    assert data["current"] == "a2" and data["athletes"][1]["max_hr"] is None
    athletes.update("a1", dict(ALEX, ftp=210, hr_zones=[100, 120, 140, 160, 175]), p)
    assert athletes.load(p)["athletes"][0]["ftp"] == 210
    athletes.set_current("guest", p)
    assert athletes.load(p)["current"] == "guest"
    athletes.set_current("a1", p)
    athletes.remove("a1", p)
    assert athletes.load(p)["current"] == "guest" and len(athletes.load(p)["athletes"]) == 1


def test_bad_settings_are_refused():
    p = tmp()
    athletes.add(ALEX, p)
    for body in ({"name": ""}, {"name": "x", "max_hr": 20}, {"name": "x", "ftp": "lots"},
                 {"name": "x", "max_hr": 190, "hr_zones": [100, 90, 140, 160, 175]},
                 {"name": "x", "hr_zones": [100, 120, 140, 160, 175]},          # zones need the max
                 {"name": "x", "max_hr": 170, "hr_zones": [100, 120, 140, 160, 175]},
                 {"name": "x", "hr_strap": 12345}):                              # Alex's strap
        try:
            athletes.add(body, p)
        except ValueError:
            continue
        raise AssertionError(body)
    for fn in (lambda: athletes.update("guest", {"name": "x"}, p), lambda: athletes.remove("a9", p),
               lambda: athletes.set_current("a9", p)):
        try:
            fn()
        except ValueError:
            continue
        raise AssertionError("accepted")


def test_broken_file_is_empty():
    p = tmp()
    with open(p, "w") as f:
        f.write("{nope")
    assert athletes.load(p) == athletes.empty()


def test_strap_picks_its_athlete_once():
    p = tmp()
    athletes.add(ALEX, p)
    athletes.add({"name": "Sam"}, p)                       # Sam picked
    strap = athletes.StrapFollower(p)
    strap.follow(None)
    strap.follow(111)                                      # nobody's strap
    assert athletes.picked(p)["name"] == "Sam"
    strap.follow(12345)
    assert athletes.picked(p)["name"] == "Alex"            # and that is what the pages show
    athletes.set_current("a2", p)                          # picked by hand while the strap is paired
    strap.follow(12345)
    assert athletes.picked(p)["name"] == "Sam"
    athletes.update("a1", ALEX, p)                         # another change doesn't pick Alex again
    strap.follow(12345)
    assert athletes.picked(p)["name"] == "Sam"
    athletes.set_current("guest", p)
    assert athletes.picked(p)["id"] == "guest"
    athletes.StrapFollower(p).follow(12345)                # the next start of PiRowFlo
    assert athletes.picked(p)["name"] == "Alex"
    athletes.StrapFollower(p + ".none").follow(12345)      # no athletes: no file, no error


def test_zones():
    assert athletes.hr_zone_highs({"max_hr": 200}) == [99, 119, 149, 169, 189, 200]   # Garmin: 50/60/75/85/95 %
    assert athletes.hr_zone_highs({"max_hr": 190}) == [94, 113, 142, 161, 180, 190]
    assert athletes.hr_zone_highs({"max_hr": 190, "hr_zones": [100, 120, 140, 160, 175]}) == [99, 119, 139, 159, 174, 190]
    assert athletes.hr_zone_highs({"max_hr": None}) is None
    assert athletes.power_zone_highs({"ftp": 200})[:6] == [98, 136, 164, 188, 216, 270]   # Garmin: 49/68/82/94/108/135 %
    assert athletes.power_zone_highs({}) is None


# --- training load -------------------------------------------------------------------------

def test_normalized_power_if_tss():
    assert load.normalized_power([200] * 3600) == 200
    assert load.normalized_power([200] * 10) is None
    assert load.normalized_power([100, 300] * 600) == 200       # 30 s average smooths it
    p = load._power([200] * 3600, 200, 3600)
    assert p == {"np": 200, "if": 1.0, "tss": 100.0}            # 1 h at FTP = 100 TSS
    assert load.zone_times([50, 100, 150, 999], [100, 200]) == [2, 2]


def test_no_settings_no_load():
    s = a_session()
    assert load.analyze(s, None) == {}
    assert load.analyze(s, dict(athletes.GUEST)) == {}


def test_fit_with_zones_ftp_np_tss():
    s = a_session()                                              # 140 bpm, 170 W throughout
    ld = load.analyze(s, {"max_hr": 190, "ftp": 200})
    assert ld["hr"]["session"][2] == len(s["records"])           # 140 bpm: zone 2 (114-142)
    assert ld["power"]["session"]["np"] == 170
    msgs = read_fit(fitfile.activity(s["summary"], s["records"], s["laps"], load=ld))
    target = [v for m, v in msgs if m == fitfile.ZONES_TARGET][0]
    assert target[1] == 190 and target[3] == 200
    assert len([1 for m, _ in msgs if m == fitfile.HR_ZONE]) == 6
    assert len([1 for m, _ in msgs if m == fitfile.POWER_ZONE]) == 7
    sess = [v for m, v in msgs if m == fitfile.SESSION][0]
    assert sess[65][2] == len(s["records"]) * 1000 and len(sess[68]) == 7
    assert sess[34] == 170 and sess[45] == 200 and sess[36] == 850   # IF 0.85, scale 1000
    lap = [v for m, v in msgs if m == fitfile.LAP][0]
    assert sum(lap[57]) == 125 * 1000 and lap[33] == 170


def test_a_rower_without_power(tmp_path):
    """It sends no watts: unknown, not 0 W all the time in zone 1."""
    s = a_session()
    for r in s["records"]:
        r["watts"] = 0
    for x in [s["summary"]] + s["laps"]:
        x.update(avg_watts=0, max_watts=0, work_j=0)
    who = dict(ALEX, id="a1")
    ld = load.analyze(s, who)
    assert "power" not in ld and ld["hr"]
    msgs = read_fit(fitfile.activity(s["summary"], s["records"], s["laps"], load=ld))
    for kind, field in ((fitfile.RECORD, 7), (fitfile.SESSION, 20), (fitfile.LAP, 19)):
        assert {v.get(field, 0xFFFF) for m, v in msgs if m == kind} == {0xFFFF}
    tid = store.save(s, "ftms", ["ble"], str(tmp_path), athlete=who)
    file = tmp_path / (tid + ".json")                            # one that was saved before: 0 W in zone 1
    old = json.loads(file.read_text())
    old["load"].update(power_zones={"highs": [1], "time_s": [900]}, ftp=200, np=0, intensity=None, tss=None)
    file.write_text(json.dumps(old))
    assert list(store.load(tid, str(tmp_path))["load"]) == ["hr_zones"]


def test_fit_without_settings_has_no_extra_fields():
    s = a_session()
    msgs = read_fit(fitfile.activity(s["summary"], s["records"], s["laps"], load={}))
    assert not [m for m, _ in msgs if m in (fitfile.ZONES_TARGET, fitfile.HR_ZONE, fitfile.POWER_ZONE)]
    sess = [v for m, v in msgs if m == fitfile.SESSION][0]
    assert 65 not in sess and 34 not in sess


def test_garmin_sdk_reads_the_load():
    try:
        from garmin_fit_sdk import Decoder, Stream
    except ImportError:
        return
    s = a_session()
    ld = load.analyze(s, {"max_hr": 190, "ftp": 200})
    data = fitfile.activity(s["summary"], s["records"], s["laps"], load=ld)
    msgs, errors = Decoder(Stream.from_byte_array(bytearray(data))).read()
    assert not errors
    sess = msgs["session_mesgs"][0]
    assert sess["normalized_power"] == 170 and sess["threshold_power"] == 200
    assert abs(sess["intensity_factor"] - 0.85) < 0.001 and sess["training_stress_score"] > 0
    assert msgs["zones_target_mesgs"][0]["hr_calc_type"] == "percent_max_hr"


# --- saving: summary, totals per athlete, recorder --------------------------------------------

def test_store_keeps_athlete_and_totals_per_athlete():
    d = tempfile.mkdtemp()
    alex = dict(athletes.make_athlete("a1", **ALEX))
    tid = store.save(a_session(), "s4", [], path=d, athlete=alex)
    store.save(a_session(), "s4", [], path=d, athlete=dict(athletes.GUEST))
    s = store.load(tid, d)
    assert s["athlete"] == {"id": "a1", "name": "Alex"}
    assert s["load"]["np"] == 170 and s["load"]["ftp"] == 200 and len(s["load"]["hr_zones"]["time_s"]) == 6
    t = store.totals(d)
    assert t["sessions"] == 2 and t["athletes"]["a1"]["sessions"] == 1 and t["athletes"]["guest"]["sessions"] == 1
    store.reset_totals(d, athlete="a1")
    t = store.totals(d)
    assert t["athletes"]["a1"]["sessions"] == 0 and t["sessions"] == 2 and t["athletes"]["guest"]["sessions"] == 1
    store.reset_totals(d)
    t = store.totals(d)
    assert t["sessions"] == 0 and t["athletes"]["guest"]["sessions"] == 1
    assert store.listing(d)["trainings"][0]["athlete"]["id"] in ("a1", "guest")


def test_recorder_tags_the_strap_owner():
    d, p = tempfile.mkdtemp(), tmp()
    athletes.add(ALEX, p)
    athletes.add({"name": "Sam"}, p)
    connstatus.ant_hr(hr_number=12345)
    try:
        q = LatestDeque(maxlen=1)
        rec = recorder.Recorder([q], "s4", [], path=d, athletes_path=p, live=lambda: True,
                                maintenance_path=False)
        for t, v in rows(seconds=150):
            q.append(v)
            rec.tick(now=t)
        rec.stop()
    finally:
        connstatus.ant_hr(hr_number=None)
    s = store.load(store.ids(d)[0], d)
    assert s["athlete"]["name"] == "Alex" and s["load"]["ftp"] == 200


# --- web API -------------------------------------------------------------------------------

def test_web_api():
    import server
    p = tmp()
    old = athletes.ATHLETES_FILE
    athletes.ATHLETES_FILE = p
    httpd = server.Server(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % httpd.server_address[1]

    def post(path, body):
        req = urllib.request.Request(base + path, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        return json.load(urllib.request.urlopen(req, timeout=5))

    try:
        data = post("/api/athletes/add", ALEX)
        assert data["athletes"]["current"] == "a1"
        post("/api/athletes/update", dict(ALEX, id="a1", ftp=250))
        assert athletes.load(p)["athletes"][0]["ftp"] == 250
        post("/api/athletes/current", {"id": "guest"})
        assert athletes.load(p)["current"] == "guest"
        for path, body, code in (("/api/athletes/add", {"name": ""}, 400), ("/api/athletes/nope", {}, 404)):
            try:
                post(path, body)
                raise AssertionError(path)
            except urllib.error.HTTPError as e:
                assert e.code == code
        post("/api/athletes/remove", {"id": "a1"})
        assert athletes.load(p)["athletes"] == []
    finally:
        httpd.shutdown()
        athletes.ATHLETES_FILE = old


if __name__ == "__main__":
    import pytest
    sys.exit(pytest.main([__file__, "-q"]))
