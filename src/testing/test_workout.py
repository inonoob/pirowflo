"""End workout: one event, every trigger ends the session, every output hears it.

Run: python3 -m pytest src/testing/test_workout.py
"""

import os
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

from adapters import workout  # noqa: E402
from adapters.livestatus import LatestDeque  # noqa: E402
from adapters.trainings import recorder, rowing, store  # noqa: E402
from adapters.ant import antfe  # noqa: E402
from test_trainings import rows  # noqa: E402


def setup(seconds=200):
    d = tempfile.mkdtemp()
    q = LatestDeque(maxlen=1)
    state = workout.Workout(clock=lambda: 1000)
    heard = []
    state.subscribe(lambda new, reason: heard.append((new, reason)))
    rec = recorder.Recorder([q], "s4", ["BLE", "ANT+"], path=d, live=lambda: True, state=state,
                            maintenance_path=False)
    data = rows(seconds=seconds)
    return d, q, state, heard, rec, data


def row(q, rec, data):
    for t, v in data:
        q.append(v)
        rec.tick(now=t)


def test_first_stroke_starts_the_workout():
    d, q, state, heard, rec, data = setup()
    assert state.state == workout.IDLE
    row(q, rec, data)
    assert state.state == workout.ACTIVE and heard == [(workout.ACTIVE, None)]


def test_end_request_saves_now_and_tells_the_outputs():
    d, q, state, heard, rec, data = setup()
    row(q, rec, data)
    state.request_end("end")
    rec.tick(now=data[-1][0] + 1)
    assert state.state == workout.ENDED and heard[-1] == (workout.ENDED, "end")
    assert len(store.ids(d)) == 1 and store.load(store.ids(d)[0], d)["distance_m"] == 4 * 194
    assert state.snapshot() == {"state": "ended", "reason": "end", "since": 1000, "short": False}


def test_rowing_again_starts_a_new_workout():
    d, q, state, heard, rec, data = setup()
    row(q, rec, data)
    state.request_end("end")
    rec.tick(now=data[-1][0] + 1)
    last = data[-1][1]
    more = [(data[-1][0] + 2 + i, dict(last, total_distance_m=last["total_distance_m"] + 4 * (i + 1),
                                       total_strokes=last["total_strokes"] + i // 2 + 1))
            for i in range(60)]
    row(q, rec, more)
    assert state.state == workout.ACTIVE
    rec.stop()
    assert len(store.ids(d)) == 2 and heard[-1] == (workout.ENDED, "stop")


def test_end_with_nothing_running_does_nothing():
    d, q, state, heard, rec, data = setup()
    state.request_end("end")
    rec.tick(now=1)
    assert state.state == workout.IDLE and heard == [] and store.ids(d) == []
    assert rec.stop() is False


def test_stop_ends_the_workout_and_says_so():
    d, q, state, heard, rec, data = setup()
    row(q, rec, data)
    assert rec.stop() is True
    assert heard[-1] == (workout.ENDED, "stop") and len(store.ids(d)) == 1


def test_short_workout_still_ends_everywhere():
    # under 100 m no FIT file is kept, but the apps and the watch are still told
    d, q, state, heard, rec, data = setup(seconds=20)
    row(q, rec, data)
    state.request_end("end")
    rec.tick(now=data[-1][0] + 1)
    assert state.state == workout.ENDED and store.ids(d) == []
    assert state.snapshot()["short"] is True         # the web page says that it was not saved


def test_short_until_there_are_100_metres():
    # Stop connection: the web page only has what it heard while the session was still running
    d, q, state, heard, rec, data = setup()
    for t, v in data:
        q.append(v)
        rec.tick(now=t)
        if state.state == workout.ACTIVE:
            assert state.short is (rec.tracker.records[-1]["distance_m"] < 100)
    assert state.short is False


def test_idle_and_monitor_reset_end_the_workout():
    d, q, state, heard, rec, data = setup()
    rec.tracker.idle_end_s = 60
    row(q, rec, data)
    last = data[-1][1]
    row(q, rec, [(data[-1][0] + 1 + i, last) for i in range(70)])
    assert heard[-1] == (workout.ENDED, "idle")

    d, q, state, heard, rec, data = setup()
    row(q, rec, data + [(t + 300, v) for t, v in rows(seconds=150)])
    assert (workout.ENDED, "reset") in heard and state.state == workout.ACTIVE


def test_a_failing_listener_does_not_stop_the_others():
    state = workout.Workout()
    heard = []
    state.subscribe(lambda new, reason: 1 / 0)
    state.subscribe(lambda new, reason: heard.append(new))
    state.started()
    assert heard == [workout.ACTIVE]


# --- a training set on the rowing page ends by itself -----------------------------------------

def planned(kind, parts, wall=5000.0):
    """A recorder with a plan; go(seconds, m_per_s, strokes per s) rows on."""
    d, q, state, heard, _, _ = setup()
    path = os.path.join(tempfile.mkdtemp(), "plan.json")
    rec = recorder.Recorder([q], "s4", ["BLE", "ANT+"], path=d, live=lambda: True, state=state,
                            maintenance_path=False, plan_path=path, athletes_path=path + ".athletes")
    clock = {"t": 0, "m": 300.0, "s": 40.0}          # the monitor already shows something
    rec.tracker.wall = lambda: wall + clock["t"]
    plan = rowing.save_plan({"type": kind, "parts": parts}, path, now=wall)

    def go(seconds, speed=4.0, rate=0.4):
        for _ in range(seconds):
            clock["t"] += 1
            clock["m"] += speed
            clock["s"] += rate
            q.append({"total_distance_m": int(clock["m"]), "total_strokes": int(clock["s"]), "total_kcal": 0,
                      "stroke_rate": 48 if rate else 0, "watts": 170, "heart_rate": 140,
                      "instantaneous pace": 125})
            rec.tick(now=clock["t"])
    go(3, 0, 0)
    return d, state, heard, rec, plan, path, go


def saved(d):
    return [store.load(i, d) for i in sorted(store.ids(d))]


def test_every_kind_of_training_ends_by_itself():
    work, rest = {"k": "work", "s": 60}, {"k": "rest", "s": 30}
    for kind, parts, seconds in (
            ("distance", [{"k": "work", "m": 500}, {"k": "work", "m": 500}], 250),
            ("time", [{"k": "work", "s": 120}, {"k": "work", "s": 60}], 180),
            ("hiit", [work, rest, work, rest, work], 240),
            ("pyramid", [{"k": "work", "m": 200}, rest, {"k": "work", "m": 400}, {"k": "cool", "s": 60}], 240)):
        d, state, heard, rec, plan, path, go = planned(kind, parts)
        go(seconds - 2)
        assert state.state == workout.ACTIVE, kind
        go(5)
        assert heard == [(workout.ACTIVE, None), (workout.ENDED, "done")], kind
        assert antfe.fe_state(state.state) == 4
        r = saved(d)[0]["rowing"]
        assert r["type"] == kind and r["done"], kind
        assert not os.path.exists(path)
        if kind in ("distance", "time"):
            assert abs(r["time_s"] - seconds) <= 1.5 and abs(r["distance_m"] - seconds * 4) <= 8


def test_short_distances_are_saved():
    for metres in (100, 200, 300, 400):
        for speed in (2.3, 3.7, 4.9):
            d, state, heard, rec, plan, path, go = planned("distance", [{"k": "work", "m": metres}])
            go(int(metres / speed) + 6, speed)
            assert heard[-1] == (workout.ENDED, "done"), (metres, speed)
            r = saved(d)[0]["rowing"]
            assert r["done"] and r["target"] == metres, (metres, speed)
            assert abs(r["time_s"] - metres / speed) <= 1.5, (metres, speed, r["time_s"])


def test_free_rowing_does_not_end_by_itself():
    d, state, heard, rec, plan, path, go = planned("free", [])
    go(900)
    assert state.state == workout.ACTIVE


def test_the_times_of_the_page_count():
    d, state, heard, rec, plan, path, go = planned("distance", [{"k": "work", "m": 500}])
    go(125)
    assert state.state == workout.ACTIVE
    rowing.progress({"time": plan["time"], "marks": [[124.4, 500]], "result": [124.4, 500]}, path)
    go(1)
    assert heard[-1] == (workout.ENDED, "done") and saved(d)[0]["rowing"]["time_s"] == 124.4


def test_a_pause_at_the_end_belongs_to_the_training():
    d, state, heard, rec, plan, path, go = planned("hiit", [{"k": "work", "s": 60}, {"k": "cool", "s": 60}])
    go(60)
    go(55, 0, 0)
    assert state.state == workout.ACTIVE
    go(8, 0, 0)
    assert heard[-1] == (workout.ENDED, "done") and saved(d)[0]["rowing"]["done"]


def test_the_wheel_and_last_strokes_after_the_finish_start_nothing():
    d, state, heard, rec, plan, path, go = planned("distance", [{"k": "work", "m": 500}])
    go(130)
    go(5, 3, 0.4)                # two strokes more
    go(40, 2, 0)                 # the wheel runs out
    go(20, 0, 0)
    assert state.state == workout.ENDED and len(heard) == 2 and len(saved(d)) == 1
    go(60)                       # the next stroke counts at once
    assert state.state == workout.ACTIVE
    rec.stop()
    assert 230 <= saved(d)[1]["distance_m"] <= 242 and saved(d)[1]["rowing"]["type"] == "free"


def test_rowing_after_a_rest_while_the_wheel_turns():
    d, state, heard, rec, plan, path, go = planned("distance", [{"k": "work", "m": 500}])
    go(130)
    go(10, 2, 0)
    rowing.save_plan({"type": "time", "parts": [{"k": "work", "s": 60}]}, path, now=rec.tracker.wall())
    go(65)
    assert [s for s, _ in heard] == [workout.ACTIVE, workout.ENDED] * 2
    assert saved(d)[1]["rowing"]["type"] == "time" and saved(d)[1]["rowing"]["done"]


def test_rowing_on_is_a_new_session_from_the_finish():
    d, state, heard, rec, plan, path, go = planned("distance", [{"k": "work", "m": 500}])
    go(127)
    first = [h for h in heard]
    go(100)
    rec.stop()
    assert first[-1] == (workout.ENDED, "done") and [s for s, _ in heard[2:]] == [workout.ACTIVE, workout.ENDED]
    second = saved(d)[1]
    assert 385 <= second["distance_m"] <= 402 and second["rowing"]["type"] == "free" and second["duration_s"] >= 95


def test_a_very_short_training_does_not_end_the_next_one():
    d, state, heard, rec, plan, path, go = planned("time", [{"k": "work", "s": 10}])
    go(14)
    assert heard[-1] == (workout.ENDED, "done") and store.ids(d) == []
    go(10, 0, 0)
    go(60)
    assert state.state == workout.ACTIVE


# --- ANT+ FE state -------------------------------------------------------------------------

def test_ant_fe_state_follows_the_workout():
    # FE profile 6.1: READY before the session, IN_USE while rowing, FINISHED at the end
    assert antfe.fe_state(workout.IDLE) == 2 and antfe.fe_state(workout.ACTIVE) == 3
    assert antfe.fe_state(workout.ENDED) == 4


def test_ant_pages_carry_the_fe_state():
    import pytest
    pytest.importorskip("usb")
    from adapters.ant.antdongle import clsAntDongle
    dongle = clsAntDongle.__new__(clsAntDongle)       # page builders only, no USB stick
    p16 = dongle.msgPage16_GeneralFEdata(0, 10, 20, 3000, 0)
    assert p16[-1] == 0x34                             # unchanged while in use
    p16 = dongle.msgPage16_GeneralFEdata(0, 10, 20, 3000, 0, dongle.FE_STATE_FINISHED)
    assert p16[-1] == 0x44 and (p16[-1] >> 4) & 0x07 == 4
    p22 = dongle.msgPage22_RowingData(0, 5, 24, 150)
    assert p22[-1] == 0x31
    p22 = dongle.msgPage22_RowingData(0, 5, 24, 150, dongle.FE_STATE_FINISHED)
    assert p22[-1] == 0x41
    assert struct.unpack("<H", p22[6:8])[0] == 150


# --- web page -------------------------------------------------------------------------------

def test_web_end_workout_signals_the_running_program():
    sys.path.insert(0, os.path.join(HERE, "..", "adapters", "web"))
    import server

    class Rpc:
        def __init__(self, procs):
            self.procs, self.signals = procs, []
            self.supervisor = self

        def getAllProcessInfo(self):
            return self.procs

        def signalProcess(self, name, sig):
            self.signals.append((name, sig))

    rpc = Rpc([{"name": "update_PiRowFlo", "statename": "RUNNING"},
               {"name": "pirowflo_S4_Monitor_Bluetooth_AntPlus", "statename": "RUNNING"}])
    assert server.end_workout(rpc) == "pirowflo_S4_Monitor_Bluetooth_AntPlus"
    assert rpc.signals == [("pirowflo_S4_Monitor_Bluetooth_AntPlus", "USR1")]

    import pytest
    with pytest.raises(ValueError):
        server.end_workout(Rpc([{"name": "pirowflo_S4_Monitor_Bluetooth_only", "statename": "STOPPED"}]))
