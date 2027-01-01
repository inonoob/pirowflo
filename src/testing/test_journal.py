"""Tests for adapters/trainings/journal.py: every second of a session, and saving one after a power
cut. All values are made up. Run with: python src/testing/test_journal.py (or pytest)."""

import glob
import os
import signal
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from adapters import athletes  # noqa: E402
from adapters.livestatus import LatestDeque  # noqa: E402
from adapters.trainings import graphs, journal, recorder, rowing, store  # noqa: E402


def values(n):
    """The rower's values after n seconds: 4 m/s, a stroke with its own force curve every 3 s."""
    stroke = n // 3
    return {"total_distance_m": 700 + n * 4, "total_strokes": 90 + stroke, "total_kcal": n / 6, "instantaneous pace": 125,
            "watts": 150 + stroke % 7, "stroke_rate": 40, "heart_rate": 120 + n // 20, "stroke_length": 100 + stroke % 5,
            "work": 400, "force": 600, "force_curve": [0, 100 + stroke, 600, 300, 0] + [0] * 19}


class Rig:
    """A recorder in its own folder; row(n) feeds it n seconds."""

    def __init__(self, folder=None):
        self.folder = folder or tempfile.mkdtemp()
        self.src, self.n, self.now = LatestDeque(), 0, 1000.0
        self.plan = os.path.join(self.folder, "plan.tmpfile")
        self.athletes = os.path.join(self.folder, "athletes.tmpfile")
        self.args = dict(path=self.folder, athletes_path=self.athletes, plan_path=self.plan, maintenance_path=False)
        self.rec = recorder.Recorder([self.src], "s4", ["BLE"], live=lambda: True, **self.args)
        self.rec.tracker.wall = lambda: 1797000000 + self.now

    def row(self, seconds, moving=True):
        for _ in range(seconds):
            self.src.append(values(self.n))
            self.rec.tick(now=self.now)
            self.n, self.now = self.n + moving, self.now + 1

    def running(self):
        return glob.glob(self.folder + "/running-*")

    def power_cut(self):
        self.rec.journal.close()     # what the kernel does when the program is gone


def test_every_second_and_stroke_is_kept():
    r = Rig()
    r.row(200)
    assert r.running()
    r.rec.end("end")
    assert not r.running()
    tid = store.ids(r.folder)[0]
    rows = store.records(tid, r.folder)
    assert [x["t"] for x in rows] == list(range(1, 200))
    assert rows[-1]["distance_m"] == 796 and rows[-1]["watts"] == values(199)["watts"]
    assert all(x["curve"] == values(x["t"])["force_curve"] for x in rows)
    assert len({tuple(x["curve"]) for x in rows}) == 67
    store.delete(tid, r.folder)
    assert not glob.glob(r.folder + "/2*")
    assert store.records(tid, r.folder) is None


def test_the_connected_apps_are_saved(monkeypatch):
    r, now = Rig(), []
    monkeypatch.setattr(recorder.connstatus, "apps", lambda: list(now))
    r.row(60)
    now[:] = ["Tablet"]                      # it connects later and is gone again before the end
    r.row(60)
    now[:] = ["Watch"]
    r.row(60)
    now[:] = []
    r.row(60)
    r.rec.end("end")
    tid = store.ids(r.folder)[0]
    assert store.load(tid, r.folder)["apps"] == ["Tablet", "Watch"]
    assert store.listing(r.folder)["trainings"][0]["what"] == "app"
    r.now += 100
    r.row(200)                               # the next one, without an app
    r.rec.end("end")
    assert store.load(store.ids(r.folder)[0], r.folder)["apps"] == []
    assert store.listing(r.folder)["trainings"][0]["what"] == "free"


def test_the_connected_apps_after_a_power_cut(monkeypatch):
    r = Rig()
    monkeypatch.setattr(recorder.connstatus, "apps", lambda: ["Tablet"])
    r.row(200)
    r.power_cut()
    assert recorder.recover(r.folder, False, r.athletes, r.plan) == 1
    assert store.load(store.ids(r.folder)[0], r.folder)["apps"] == ["Tablet"]


def test_power_cut():
    r = Rig()
    athletes.save({"current": "a1", "athletes": [athletes.make_athlete("a1", "Alex", max_hr=190)]}, r.athletes)
    rowing.save_plan({"type": "distance", "parts": [{"k": "work", "m": 1000}]}, r.plan, now=1797000990)
    r.row(100)
    rowing.progress({"time": 1797000990, "marks": []}, r.plan)
    r.row(145)
    r.power_cut()
    os.remove(r.plan)                # it was in memory
    with open(r.running()[0], "a") as f:
        f.write('[999,12')           # the line that was being written
    assert recorder.recover(**r.args) == 1
    assert not r.running()
    t = store.load(store.ids(r.folder)[0], r.folder)
    assert 215 <= t["duration_s"] <= 245 and t["start"] == 1797001000
    assert t["athlete"] == {"id": "a1", "name": "Alex"} and t["interface"] == "s4" and t["outputs"] == ["BLE"]
    assert t["rowing"]["type"] == "distance" and not t["rowing"]["done"] and t["rowing"]["target"] == 1000
    assert store.fit_path(t["id"], r.folder) and len(store.records(t["id"], r.folder)) == t["duration_s"]
    assert recorder.recover(**r.args) == 0


def test_a_running_session_is_left_alone():
    r = Rig()
    r.row(100)
    assert recorder.recover(**r.args) == 0 and r.running()
    r.row(100)
    r.rec.end("end")
    assert len(store.ids(r.folder)) == 1 and not r.running()


def test_saved_just_before_the_power_cut():
    r = Rig()
    r.row(130)
    kept = open(r.running()[0]).read()
    r.rec.end("end")
    with open(r.folder + "/running-1.jsonl", "w") as f:
        f.write(kept)
    assert recorder.recover(**r.args) == 0
    assert len(store.ids(r.folder)) == 1 and not r.running()


def test_short_and_empty_files_go():
    r = Rig()
    r.row(1)
    r.row(20)
    r.row(25, moving=False)          # 80 m, then nothing
    assert r.running()
    r.power_cut()
    open(r.folder + "/running-2.jsonl", "w").close()
    assert recorder.recover(**r.args) == 0 and not r.running() and not store.ids(r.folder)


def test_too_short_when_it_ends():
    r = Rig()
    r.row(21)
    r.row(40, moving=False)
    assert r.running()
    r.rec.end("end")
    assert not r.running() and not store.ids(r.folder)


def test_a_failed_save_is_tried_again():
    r, real = Rig(), store._write
    r.row(100)

    def full(*_args):
        raise OSError("no space left")
    store._write = full
    try:
        r.rec.end("end")
    finally:
        store._write = real
    assert r.running() and not store.ids(r.folder)
    assert recorder.recover(**r.args) == 1 and not r.running()


def test_a_failed_write_starts_a_new_file():
    r, real = Rig(), journal.os.fsync
    r.row(80)

    def full(_fd):
        raise OSError("no space left")
    journal.os.fsync = full
    try:
        r.row(30)
    finally:
        journal.os.fsync = real
    r.row(60)
    assert len(r.running()) == 1
    r.power_cut()
    assert recorder.recover(**r.args) == 1
    assert len(store.records(store.ids(r.folder)[0], r.folder)) >= 139


def test_switched_off():
    r = Rig()
    assert store.protect(r.folder)               # on by default
    store.set_protect(False, r.folder)
    r.row(100)
    assert not r.running()
    store.set_protect(True, r.folder)            # works in the middle of a session
    r.row(40)
    assert r.running()
    store.set_protect(False, r.folder)
    r.row(40)
    assert not r.running()
    r.rec.end("end")
    assert len(store.ids(r.folder)) == 1         # saved as always at the end
    assert not store.listing(r.folder)["protect"]


def test_idle_end_and_the_next_session():
    r = Rig()
    r.row(100)
    r.row(310, moving=False)
    assert not r.running() and len(store.ids(r.folder)) == 1
    r.row(100)
    assert len(r.running()) == 1
    r.rec.end("end")
    assert len(store.ids(r.folder)) == 2


KILLED = """
import sys, time
sys.path.insert(0, %r)
import test_journal
r = test_journal.Rig(sys.argv[1])
r.row(150)
print("rowing", flush=True)
time.sleep(60)
"""


def test_killed_program():
    folder = tempfile.mkdtemp()
    p = subprocess.Popen([sys.executable, "-c", KILLED % HERE, folder], stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline() == "rowing\n"
    args = dict(path=folder, maintenance_path=False, athletes_path=folder + "/a", plan_path=folder + "/p")
    assert recorder.recover(**args) == 0         # another program holds it
    p.send_signal(signal.SIGKILL)
    p.wait()
    assert recorder.recover(**args) == 1
    assert store.load(store.ids(folder)[0], folder)["distance_m"] >= 119 * 4


def test_graphs():
    def second(t, **more):
        return dict({"t": t, "speed": 4.0, "watts": 180, "hr": 140, "spm": 24.0, "work": 420, "stroke_length": 120,
                     "distance_m": t * 4.0}, **more)
    g = graphs.lines([second(t) for t in range(1, 11)])
    assert (g["step"], g["seconds"]) == (1, 10) and g["pace_s"] == [125.0] * 10 and g["watts"] == [180] * 10
    assert g["metres"] == [t * 4.0 for t in range(1, 11)]
    assert g["stroke_m"] == [10.0] * 10 and g["spm"] == [24.0] * 10 and g["hr"] == [140] * 10
    assert g["force"] == [350] * 10 and graphs.lines([second(1, work=0, stroke_length=0)])["force"] == [None]
    assert g["curve"] == [[5, g["watts"][0]], [10, g["watts"][0]]]
    # resting is 0 W but has no pace; a missing second is bridged, a long hole is not
    g = graphs.lines([second(1), second(3, speed=0, spm=0, watts=0, hr=0), second(20)])
    assert g["watts"][:3] == [180, 180, 0] and g["pace_s"][:3] == [125.0, 125.0, None] and g["hr"][2] is None
    assert g["watts"][7:19] == [None] * 12 and g["watts"][19] == 180
    assert g["metres"][:3] == [4.0, 4.0, 12.0] and g["metres"][18:] == [12.0, 80.0]      # a hole keeps the distance
    g = graphs.lines([second(t) for t in range(1, 5401)])
    assert g["step"] == 9 and len(g["watts"]) == 600
    assert graphs.lines([]) is None and graphs.lines(None) is None


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
