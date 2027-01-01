"""Tests for adapters/backup.py and its web page API, with made-up data.

Run with: python -m pytest src/testing/test_backup.py
"""

import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "adapters", "web"))

from adapters import athletes, backup, devices, maintenance  # noqa: E402
from adapters.trainings import own, store  # noqa: E402
from adapters.web import zipstream  # noqa: E402

DAY = 86400
T0 = 1797000000
SCREEN = "[Pins]\nbutton1 = %d\n\n[Fonts]\ntext = %s\n\n[PiRowFloSettings]\nSmartRowOn = %d\nS4MonitorOn = %d\n"


@contextlib.contextmanager
def pi():
    """A Pi with nothing on it: all files in a new folder."""
    places = ((store, "TRAININGS_DIR", "trainings"), (athletes, "ATHLETES_FILE", "athletes.json"),
              (devices, "DEVICES_FILE", "devices.json"), (maintenance, "MAINTENANCE_FILE", "maintenance.json"),
              (own, "OWN_FILE", "own-trainings.json"), (backup, "SCREEN_INI", "settings.ini"))
    before = [getattr(m, name) for m, name, _ in places]
    with tempfile.TemporaryDirectory() as d:
        for m, name, file in places:
            setattr(m, name, os.path.join(d, file))
        os.makedirs(store.TRAININGS_DIR)
        backup._set(state="idle")
        store._rows.clear()
        try:
            yield d
        finally:
            for (m, name, _), old in zip(places, before):
                setattr(m, name, old)


def session(start, metres=1000, seconds=250):
    records = [{"t": t, "distance_m": metres * t / seconds, "watts": 150, "spm": 24, "hr": 140, "strokes": t // 3, "kcal": t / 5}
               for t in range(seconds + 1)]
    summary = {"start": start, "end": start + seconds, "duration_s": seconds, "distance_m": metres, "strokes": seconds // 3,
               "kcal": 50, "pace_s": 125, "avg_spm": 24, "max_spm": 26, "avg_watts": 150, "max_watts": 180,
               "avg_hr": 140, "max_hr": 150}
    return {"summary": summary, "records": records, "laps": []}


def row(start, who="a1", metres=1000):
    """Save a training the way the rower program does, without the FIT encoder's needs."""
    s = session(start, metres)["summary"]
    tid = time.strftime("%Y%m%d-%H%M%S", time.localtime(start))
    person = athletes.get(athletes.load(), who)
    totals = store._read_totals(store.TRAININGS_DIR)
    summary = dict(s, interface="s4", outputs=["ble"], splits=[], athlete={"id": who, "name": person["name"]})
    tid = store.put(tid, summary, {".fit": b"\x0e\x20\x00\x00\x00\x00\x00\x00.FIT" + os.urandom(50),
                                   ".data.gz": b"\x1f\x8b" + os.urandom(50)})
    store._add(totals, s)
    mine = totals["athletes"].setdefault(who, store._zero(start))
    store._add(mine, s)
    store._write_totals(store.TRAININGS_DIR, totals)
    return tid


def fill():
    """Two athletes, three trainings and something in every settings file."""
    athletes.add({"name": "Alex", "ftp": 200, "hr_strap": 1001})
    athletes.add({"name": "Robin", "weight_kg": 70, "height_cm": 175})
    ids = [row(T0), row(T0 + DAY, "a2"), row(T0 + 2 * DAY)]
    devices.add("sr", "CC:00:00:00:00:01", None, "SmartRow", "My pulley", match="address")
    maintenance.set_maint("rower-1", True)
    own.keep({"type": "steps", "name": "Monday", "cfg": {"by": "power", "list": [{"s": 600, "pct": 60}, {"m": 2000, "pct": 90}]}})
    store.set_protect(False)
    store.set_dates("12", "mdy")
    store.set_trainer("live")
    store.set_figure("always")
    with open(backup.SCREEN_INI, "w") as f:
        f.write(SCREEN % (5, "/old/font.ttf", 1, 0))
    return ids


def make():
    out = io.BytesIO()
    zipstream.write(out, backup.entries("test"))
    return out.getvalue()


def saved(data):
    with open(backup._upload_path(), "wb") as f:
        f.write(data)
    return backup._upload_path()


def files():
    return {n: open(os.path.join(store.TRAININGS_DIR, n), "rb").read() for n in os.listdir(store.TRAININGS_DIR)
            if store.valid_id(n.split(".")[0])}


def refused(fn, *args):
    try:
        fn(*args)
    except ValueError as e:
        return str(e)
    raise AssertionError("not refused")


def test_everything_comes_back_on_a_new_pi():
    with pi():
        ids = fill()
        data = make()
        before, totals = files(), store.totals()
        people, saved_devices, rowers = athletes.load(), devices.load(), maintenance.load()
        mine = own.load()
        assert backup.info()["new"] == 0 and backup.info()["last"]
    with pi():
        with open(backup.SCREEN_INI, "w") as f:
            f.write(SCREEN % (21, "/new/font.ttf", 0, 1))
        found = backup.look(saved(data))
        assert (found["trainings"], found["add"], found["athletes"], found["left_out"]) == (3, 3, 2, 0)
        assert backup.restore(saved(data))["added"] == 3
        assert files().keys() == before.keys()
        assert all(json.loads(v) == json.loads(before[k]) if k.endswith(".json") else v == before[k] for k, v in files().items())
        assert store.totals() == totals and athletes.load() == people and devices.load() == saved_devices
        assert own.load() == mine and mine["trainings"][0]["name"] == "Monday"
        assert maintenance.load() == rowers and store.protect() is False
        assert store.dates() == {"clock": "12", "dates": "mdy"}
        assert store.trainer() == "live" and store.figure() == "always"
        ini = open(backup.SCREEN_INI).read()
        assert "button1 = 5" in ini and "/new/font.ttf" in ini and "smartrowon = 1" in ini
        assert sorted(store.ids()) == sorted(ids) and len(store.rows()) == 3
        assert backup.info()["new"] == 0           # they are all in that backup


def test_a_damaged_file_with_the_seconds_is_like_none():
    with pi():
        tid = fill()[0]
        with open(os.path.join(store.TRAININGS_DIR, tid + ".data.gz"), "wb") as f:
            f.write(b"\x1f\x8b\x08" + bytes(7) + b"\xff" * 50)        # zlib.error, no OSError
        assert store.records(tid) is None


def test_twice_adds_nothing():
    with pi():
        fill()
        data = make()
        before, totals = files(), store.totals()
        assert backup.look(saved(data))["add"] == 0
        for settings in (True, False):
            assert backup.restore(saved(data), settings)["added"] == 0
            assert files() == before and store.totals() == totals


def test_a_deleted_training_comes_back_and_is_not_counted_twice():
    with pi():
        ids = fill()
        data, totals = make(), store.totals()
        store.delete(ids[0])
        assert backup.restore(saved(data), False)["added"] == 1
        assert sorted(store.ids()) == sorted(ids) and store.totals() == totals


def test_other_people_with_the_same_id():
    with pi():
        fill()
        data = make()
    with pi():
        athletes.add({"name": "Sam", "hr_strap": 1001})        # a1 here, and Alex' strap
        athletes.add({"name": "alex", "ftp": 250})             # a2 here, a1 in the backup
        mine = row(T0 + 50 * DAY, "a1", 2000)
        backup.restore(saved(data), False)
        names = {a["id"]: a["name"] for a in athletes.load()["athletes"]}
        assert names == {"a1": "Sam", "a2": "alex", "a3": "Robin"}
        assert athletes.get(athletes.load(), "a2")["ftp"] == 250
        who = {s["start"]: s["athlete"]["id"] for s in map(store.load, store.ids())}
        assert who == {T0: "a2", T0 + DAY: "a3", T0 + 2 * DAY: "a2", T0 + 50 * DAY: "a1"}
        assert store.load(mine)["distance_m"] == 2000
        assert store.totals()["athletes"]["a3"]["distance_m"] == 1000


def test_replacing_settings_keeps_the_people_and_sessions_of_this_pi():
    with pi():
        fill()
        data = make()
    with pi():
        athletes.add({"name": "Sam", "hr_strap": 1001})
        row(int(time.time()) + 100, "a1", 2000)
        backup.restore(saved(data), True)
        people = athletes.load()
        assert sorted(a["name"] for a in people["athletes"]) == ["Alex", "Robin", "Sam"]
        straps = {a["name"]: a["hr_strap"] for a in people["athletes"]}
        assert straps == {"Alex": 1001, "Robin": None, "Sam": None}
        assert store.totals()["distance_m"] == 5000 and store.totals()["sessions"] == 4
        assert store.totals()["athletes"]["a1"]["distance_m"] == 2000


def test_a_renamed_athlete_is_the_same_one():
    with pi():
        fill()
        data = make()
        athletes.update("a1", {"name": "Alexander"})
        backup.restore(saved(data), False)
        assert [a["name"] for a in athletes.load()["athletes"]] == ["Alexander", "Robin"]


def test_same_id_but_another_training():
    with pi():
        fill()
        data = make()
        tid = store.ids()[0]
    with pi():
        athletes.add({"name": "Alex"})
        store.put(tid, dict(store.load(tid) or session(T0 + 9)["summary"]), {})
        backup.restore(saved(data))
        assert tid in store.ids() and tid + "-2" in store.ids() and len(store.ids()) == 4
        assert store.load(tid + "-2")["id"] == tid + "-2"


def test_no_room_leaves_out_the_oldest():
    limit = store.MAX_BYTES
    with pi():
        ids = fill()
        data = make()
        size = store.used_bytes()
    with pi():
        try:
            store.MAX_BYTES = size - 1
            assert backup.look(saved(data))["left_out"] == 1
            assert backup.restore(saved(data))["left_out"] == 1
            assert store.ids() == [ids[2], ids[1]]
        finally:
            store.MAX_BYTES = limit


def zipped(names):
    out = io.BytesIO()
    zipstream.write(out, [(name, None, data) for name, data in names.items()])
    return out.getvalue()


def test_other_files_are_refused():
    about = json.dumps({"format": backup.FORMAT, "created": T0}).encode()
    with pi():
        fill()
        data = make()
        assert "not a PiRowFlo backup" in refused(backup.look, saved(b"hello"))
        assert "not complete" in refused(backup.look, saved(data[:-100]))
        assert "not a PiRowFlo backup" in refused(backup.look, saved(zipped({"readme.txt": b"x"})))
        newer = json.dumps({"format": backup.FORMAT + 1}).encode()
        assert "newer" in refused(backup.look, saved(zipped({"backup.json": newer})))
        i = data.index(b"\x1f\x8b") + 10                # in a .data.gz, which is not packed again
        assert "damaged" in refused(backup.look, saved(data[:i] + bytes([data[i] ^ 255]) + data[i + 1:]))
        # names that lead elsewhere are never used, summaries that would break the pages neither
        bad = {"id": "20260101-100000", "start": "<b>", "distance_m": 5}
        odd = zipped({"backup.json": about, "../evil.json": b"{}", "trainings/../../evil.json": b"{}",
                      "trainings/20260101-100000.json": json.dumps(bad).encode()})
        assert backup.look(saved(odd))["trainings"] == 0
        devices_before = devices.load()
        assert backup.restore(saved(odd))["added"] == 0
        assert devices.load() == devices_before and len(athletes.load()["athletes"]) == 2


def test_full_reset_is_like_a_new_pi():
    with pi():
        new = athletes.load(), devices.load(), maintenance.load(), own.load(), store.protect()
        assert backup.reset() is None                  # nothing there yet is fine too
        fill()
        for name in ("running-1.jsonl", "restore.upload"):
            open(os.path.join(store.TRAININGS_DIR, name), "w").close()
        make()
        assert store.rows() and backup.info()["last"]
        backup.reset()
        assert os.listdir(store.TRAININGS_DIR) == []
        assert (athletes.load(), devices.load(), maintenance.load(), own.load(), store.protect()) == new
        assert store.rows() == [] and store.totals()["sessions"] == 0 and store.totals()["athletes"] == {}
        assert backup.info()["last"] is None and not backup.busy()
        ini = open(backup.SCREEN_INI).read()           # the screen needs its pins and fonts
        assert "button1 = 5" in ini and "/old/font.ttf" in ini and "smartrowon = 0" in ini and "s4monitoron = 1" in ini
        athletes.add({"name": "Sam"})
        row(T0)
        assert store.totals()["sessions"] == 1


def test_no_reset_while_something_goes_on():
    with pi():
        ids = fill()

        def no():
            assert backup.busy()                       # a start is refused meanwhile
            raise ValueError("connected")
        assert refused(backup.reset, no) == "connected" and not backup.busy()
        with backup.downloading():
            assert backup.info()["sending"] and "download" in refused(backup.reset)
        for state in ("receiving", "restoring"):
            backup._set(state=state)
            assert "restore" in refused(backup.reset)
            assert backup.info()["restore"]["state"] == state
        backup._set(state="idle")
        assert len(store.ids()) == len(ids) and athletes.load()["athletes"]


def request(url, body=None, kind="application/json"):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, body, {"Content-Type": kind} if body is not None else {})) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_web_page():
    import server
    httpd = server.Server(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d/api/backup" % httpd.server_address[1]
    real = server.supervisor
    running = []

    class Rpc:
        class supervisor:
            @staticmethod
            def getAllProcessInfo():
                return [{"name": "pirowflo_S4_Monitor_Bluetooth_only", "statename": "RUNNING"}] if running else []
    server.supervisor = lambda timeout=15: Rpc
    try:
        with pi():
            fill()
            code, data = request(url + "/file")
            assert code == 200 and zipfile.ZipFile(io.BytesIO(data)).testzip() is None
            deadline = time.time() + 5
            while not backup.info()["last"] and time.time() < deadline:
                time.sleep(0.01)
            assert json.loads(request(url)[1])["new"] == 0
        with pi():
            assert request(url + "/upload", b"x" * 300000, "application/zip")[0] == 400
            assert request(url + "/upload", data, "text/plain")[0] == 415
            running.append(1)
            code, answer = request(url + "/upload", data, "application/zip")
            assert code == 400 and b"Stop the connection" in answer
            running.clear()
            code, answer = request(url + "/upload", data, "application/zip")
            found = json.loads(answer)["found"]
            assert code == 200 and found["add"] == 3 and store.ids() == []
            assert request(url + "/restore", json.dumps({"key": "x", "settings": True}).encode())[0] == 400
            running.append(1)
            assert request(url + "/restore", json.dumps({"key": found["key"], "settings": True}).encode())[0] == 400
            running.clear()
            assert request(url + "/restore", json.dumps({"key": found["key"], "settings": True}).encode())[0] == 200
            while json.loads(request(url)[1])["restore"]["state"] == "restoring":
                time.sleep(0.01)
            assert json.loads(request(url)[1])["restore"]["result"]["added"] == 3
            assert len(store.ids()) == 3
            time.sleep(0.05)
            assert not os.path.exists(backup._upload_path())
            found = json.loads(request(url + "/upload", data, "application/zip")[1])["found"]
            request(url + "/cancel", json.dumps({"key": found["key"]}).encode())
            assert not os.path.exists(backup._upload_path()) and json.loads(request(url)[1])["restore"]["state"] == "idle"
    finally:
        server.supervisor = real
        httpd.shutdown()
        httpd.server_close()


def test_reset_from_the_web_page():
    import server
    httpd = server.Server(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d/api/reset" % httpd.server_address[1]
    real, state = server.supervisor, ["RUNNING"]

    class Rpc:
        class supervisor:
            @staticmethod
            def getAllProcessInfo():
                if not state:
                    raise OSError("no supervisord")
                return [{"name": "pirowflo_S4_Monitor_Bluetooth_only", "statename": state[0]}]
    server.supervisor = lambda timeout=15: Rpc
    yes = b'{"confirm": true}'
    try:
        with pi():
            fill()
            for state[:], body, answer in ((["RUNNING"], yes, b"Stop the connection"), (["STOPPING"], yes, b"Stop the connection"),
                                           ([], yes, b"Nothing was deleted"), (["STOPPED"], b"{}", b"confirmed")):
                code, text = request(url, body)
                assert code == 400 and answer in text and len(store.ids()) == 3
            assert request(url, yes, "text/plain")[0] == 415 and len(store.ids()) == 3
            server._scan["bt"] = {"state": "running"}
            assert request(url, yes)[0] == 400
            server._scan["bt"] = {"state": "done", "found": [{"name": "SmartRow"}]}
            assert request(url, yes)[0] == 200
            assert store.ids() == [] and server._scan["bt"] == {"state": "idle"}
    finally:
        server._scan["bt"] = {"state": "idle"}
        server.supervisor = real
        httpd.shutdown()
        httpd.server_close()
