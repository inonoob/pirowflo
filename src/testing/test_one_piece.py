"""Tests for a training that stays in one piece: the SmartRow was off for a moment, or an app sends Reset.
And for a SmartRow that is connected but sends nothing.

Run with: pytest src/testing/test_one_piece.py. All rower messages are made up.
"""

import os
import queue
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

from test_ftms_rowerdata import _ble_module  # noqa: E402
from test_ready import Clock, smartrow  # noqa: E402
from adapters import ready, workout  # noqa: E402
from adapters.ble.apptotals import AppTotals  # noqa: E402
from adapters.livestatus import LatestDeque  # noqa: E402
from adapters.trainings import recorder, store  # noqa: E402


class Pulley:
    def __init__(self):
        self.no_data = False

    def register_callback(self, callback):
        self.send = callback


class Rig:
    """The SmartRow adapter and the training recorder, a second at a time: 4 m/s, a stroke every 2 s."""

    def __init__(self, path):
        self.module, self.data = smartrow()
        self.q = LatestDeque(maxlen=1)
        self.publisher = self.module.Publisher(self.data, queue.Queue(), self.q, LatestDeque(maxlen=1))
        self.connected = True
        self.rec = recorder.Recorder([self.q], "sr", [], path=str(path), live=lambda: self.connected,
                                     maintenance_path=False, athletes_path=str(path / "athletes.json"),
                                     plan_path=str(path / "plan.json"))
        self.now, self.path, self.shown = 100.0, str(path), []
        self.on()

    def on(self, seconds=0):
        """The SmartRow connects; it counts from 0, or goes on."""
        self.pulley, self.s, self.connected = Pulley(), seconds, True
        self.data.attach(self.pulley)

    def message(self, kind):
        m, s = self.s * 4, self.s
        self.pulley.send({"a": "a%05d%03d%02d   ZZ" % (m, s // 60, s % 60), "c": "c%05d150 1500ZZ" % m,
                          "d": "d%05d300%4d ZZ" % (m, s // 2)}[kind])
        self.publisher.step()
        self.shown.append(self.q.latest)

    def tick(self):
        self.rec.tick(self.now)
        self.now += 1

    def row(self, seconds, kinds="cda"):
        for _ in range(seconds):
            for kind in kinds:
                self.message(kind)
            self.tick()
            self.s += 1

    def off(self, seconds):
        self.connected = False
        for _ in range(seconds):
            self.publisher.step()
            self.shown.append(self.q.latest)
            self.tick()

    def trainings(self):
        self.rec.end("end")
        return [store.load(tid, self.path)["distance_m"] for tid in store.ids(self.path)]


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setattr(ready, "current", ready.Ready())
    monkeypatch.setattr(workout, "current", workout.Workout())
    return Rig(tmp_path)


def never_down(shown):
    for key in ("total_distance_m", "total_strokes", "elapsedtime", "total_kcal"):
        values = [v[key] for v in shown]
        assert values == sorted(values), key


@pytest.mark.parametrize("kinds", ["cda", "acd", "dac"])
def test_smartrow_that_was_off_goes_on(rig, kinds):
    rig.row(101)
    rig.off(20)
    rig.on()
    rig.row(51, kinds)
    never_down(rig.shown)
    v = rig.q.latest
    assert (v["total_distance_m"], v["total_strokes"], v["elapsedtime"]) == (600, 75, 150)
    assert v["watts_avg"] == 150 and v["pace_avg"] == 125
    assert rig.trainings() == [600]


def test_twice_and_only_a_few_metres_after_it(rig):
    rig.row(101)
    for _ in range(2):
        rig.off(5)
        rig.on()
        rig.row(11)
    never_down(rig.shown)
    assert rig.q.latest["total_distance_m"] == 480
    assert rig.trainings() == [480]


def test_smartrow_that_stayed_on(rig):
    rig.row(101)
    rig.off(5)
    rig.on(110)                            # it went on counting without the connection
    rig.row(11)
    assert rig.q.latest["total_distance_m"] == 480
    assert rig.trainings() == [480]


def test_the_ends_of_the_strokes_go_on_too(rig):
    rig.data.WRValues["stroke_ends"] = ((49, 1.0, 392, None, None),)
    rig.row(101)
    rig.off(5)
    rig.on()
    rig.row(5)
    assert rig.data.values()["stroke_ends"] == ()
    rig.data.WRValues["stroke_ends"] = ((2, 9.0, 16, None, None),)
    assert rig.data.values()["stroke_ends"] == ((52, 9.0, 416, None, None),)


def test_a_new_session_starts_at_0(rig):
    rig.row(101)
    rig.off(5)
    rig.on()
    rig.row(51)
    assert rig.trainings() == [600]
    ready.current.resetting()
    rig.s = 0
    for kind in "cda":
        rig.message(kind)
    rig.data.forget_strokes()
    ready.current.open()
    rig.row(41)
    assert rig.q.latest["total_distance_m"] == 160
    assert sorted(rig.trainings()) == [160, 600]


def test_off_without_a_session(rig):
    rig.row(101)
    rig.rec.end("end")
    rig.off(5)
    rig.on()
    rig.row(3)
    assert rig.q.latest["total_distance_m"] == 8


def test_a_garbled_message_is_no_new_start(rig):
    rig.row(101)
    rig.data.carry.message("c", dict(rig.data.WRValues, total_distance_m=1))
    assert not any(rig.data.carry.base.values())


# --- Reset by an app ----------------------------------------------------------------------------

def totals(metres):
    return {"total_distance_m": metres, "total_strokes": metres // 10, "total_kcal": metres // 20,
            "elapsedtime": metres // 4, "watts": 150, "watts_avg": 140, "pace_avg": 126}


@pytest.fixture
def state(monkeypatch):
    w = workout.Workout()
    monkeypatch.setattr(workout, "current", w)
    return w


def test_reset_during_a_session_is_only_for_the_apps(state):
    apps = AppTotals()
    state.started()
    state.short = False
    assert apps.view(totals(1000)) == totals(1000)
    assert apps.reset() is True
    v = apps.view(totals(1000))
    assert [v[k] for k in ("total_distance_m", "total_strokes", "total_kcal", "elapsedtime")] == [0, 0, 0, 0]
    v = apps.view(totals(1400))
    assert v["total_distance_m"] == 400 and v["elapsedtime"] == 100 and v["watts"] == 150
    assert v["watts_avg"] == v["pace_avg"] == 0            # not those of the whole session
    assert apps.view(totals(0)) == totals(0)               # the rower was reset
    assert apps.view(totals(1400)) == totals(1400)


def test_the_rower_is_reset_without_a_session_worth_saving(state):
    apps = AppTotals()
    assert apps.reset() is False                           # no values yet
    apps.view(totals(1000))
    assert apps.reset() is False                           # no session
    state.started()
    assert apps.reset() is False                           # under 100 m
    state.short = False
    state.ended("end")
    assert apps.reset() is False


def test_the_control_point(state):
    ble = _ble_module()
    ble.out_q_reset = queue.Queue()
    ble.workout.current = state
    ble.request_reset_ble()
    assert ble.out_q_reset.get_nowait() == "reset_ble"
    state.started()
    state.short = False
    ble.ble_in_q_value = [totals(1000)]
    ble.Waterrower_poll()
    ble.request_reset_ble()
    ble.ble_in_q_value = [dict(totals(1500), stroke_rate=50)]
    ble.Waterrower_poll()
    assert ble.out_q_reset.empty()
    assert ble.WaterrowerValuesRaw["total_distance_m"] == 500
    assert ble.WaterrowerValuesRaw["avg_pace"] == 125 and ble.WaterrowerValuesRaw["avg_watts"] == 150


# --- connected without data ---------------------------------------------------------------------

def quiet():
    module, data = smartrow()
    pulley, clock, asked = Pulley(), Clock(), []
    data.attach(pulley)
    return data, pulley, clock, asked, module.Silence(data, pulley, lambda: asked.append(clock.t), clock)


def test_no_data_asks_once_and_then_connects_again():
    data, pulley, clock, asked, silence = quiet()
    gone = []
    for _ in range(20):
        gone.append(silence.give_up())
        clock.t += 1
    assert asked == [105.0] and gone.index(True) == 15


def test_data_after_asking():
    data, pulley, clock, asked, silence = quiet()
    clock.t += 6
    assert not silence.give_up() and asked
    pulley.send("a0000000000   ZZ")
    clock.t += 600
    assert not silence.give_up()
    data.attach(Pulley())                  # the next connection has to prove itself again
    assert silence.give_up()


def test_messages_that_can_not_be_switched_on():
    data, pulley, clock, asked, silence = quiet()
    pulley.no_data = True
    assert silence.give_up()
