"""Tests for the tap on Ready: nothing counts before the rower was set back to 0.

Run with: pytest src/testing/test_ready.py. All rower messages are made up.
"""

import os
import queue
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

from test_s4_values import FakeRower, _smartrow_logger, wri, wrtobleant  # noqa: E402
from adapters import connstatus, ready, workout  # noqa: E402
from adapters.livestatus import LatestDeque, rower_state  # noqa: E402
from adapters.trainings import recorder, session  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


@pytest.fixture(autouse=True)
def rower(monkeypatch):
    r = ready.Ready()
    monkeypatch.setattr(ready, "current", r)
    return r


# --- SmartRow -----------------------------------------------------------------------------------

def smartrow():
    data = _smartrow_logger()
    from adapters.smartrow import smartrowtobleant as module
    data.checksum_ok = lambda event: True
    return module, data


def pulled(data, metres=3, strokes=1):
    data.on_row_event("a%05d00002ZZZZZ" % metres)
    data.on_row_event("d%05d 100%3d  ZZ" % (metres, strokes))


def test_smartrow_waits_for_its_own_zero():
    module, data = smartrow()
    clock, sent = Clock(), []
    pulled(data)
    zero = module.BackToZero(data, lambda: sent.append(1), clock)
    assert not zero.done()
    pulled(data)                       # still the numbers from before the reset
    assert not zero.done() and len(sent) == 1
    clock.t += 3
    assert not zero.done() and len(sent) == 2      # sent again
    data.on_row_event("a0000000000ZZZZZ")
    assert not zero.done()             # the stroke count is still the old one
    data.on_row_event("d00000 000  0  ZZ")
    assert zero.done()


def test_smartrow_without_a_stroke_message():
    module, data = smartrow()
    clock = Clock()
    pulled(data)
    zero = module.BackToZero(data, lambda: None, clock)
    for _ in range(3):
        clock.t += 3
        zero.done()
    data.on_row_event("a0000000000ZZZZZ")
    assert zero.done() and data.WRValues["total_strokes"] == 0


def test_smartrow_rowed_during_the_reset():
    module, data = smartrow()
    clock = Clock()
    pulled(data, 40, 6)
    zero = module.BackToZero(data, lambda: None, clock)
    pulled(data, 5, 1)
    assert not zero.done()
    clock.t += 2
    assert zero.done()


def test_the_wake_up_pull_does_not_count(rower):
    module, data = smartrow()
    q = LatestDeque(maxlen=1)
    publisher = module.Publisher(data, queue.Queue(), q, LatestDeque(maxlen=1))
    rec = recorder.Recorder([q], "sr", [], live=lambda: True, maintenance_path=False)
    rower.arm()
    data.on_row_event("a0000300002ZZZZZ")
    data.WRValues["heart_rate"] = 90
    publisher.step()
    assert q.latest["total_distance_m"] == 0 and q.latest["heart_rate"] == 90
    rec.tracker.feed(rec.latest(), 1)
    pulled(data)
    publisher.step()
    rec.tracker.feed(rec.latest(), 2)
    assert not rec.tracker.active
    rower.resetting()
    data.WRValues["force_curve"] = [1] * 24
    data.on_row_event("a0000000000ZZZZZ")
    data.on_row_event("d00000 000  0  ZZ")
    data.forget_strokes()
    rower.open()
    publisher.step()
    assert q.latest["force_curve"] == []
    rec.tracker.feed(rec.latest(), 3)
    assert not rec.tracker.active
    pulled(data)                       # the first real pull
    publisher.step()
    rec.tracker.feed(rec.latest(), 4)
    assert rec.tracker.active and rec.tracker.records[-1]["distance_m"] == 3


# --- S4 -----------------------------------------------------------------------------------------

class FakeS4(FakeRower):
    def __init__(self):
        super().__init__()
        self.sent = []

    def request_address(self, address):
        self.sent.append(address)

    def reset_request(self):
        self.sent.append("RESET")
        for cb in self.callbacks:
            cb(wri.build_event("reset"))


def s4(rower):
    dev, clock = FakeS4(), Clock()
    data = wrtobleant.DataLogger(dev)
    rower.arm()
    return dev, clock, data, wrtobleant.Reset(dev, data, rower, clock)


def test_s4_is_reset_without_a_workout(rower):
    dev, clock, data, r = s4(rower)
    dev.send(b"IDD055000C\r\n")
    data.SendToBLE()
    assert data.BLEvalues["total_distance_m"] == 0
    r.start_ready()
    r.step()
    assert dev.sent == ["03E"] and rower.state == ready.RESETTING
    dev.send(b"IDS03E00\r\n")
    r.step()
    assert dev.sent == ["03E", "RESET"]
    dev.send(b"IDD0550000\r\n")
    r.step()
    assert rower.state == ready.RESETTING
    dev.send(b"IDD1400000\r\n")
    r.step()
    assert rower.state == ready.READY and rower.monitor is None


def test_s4_programmed_workout_is_left_alone(rower):
    for flags, name in ((b"10", "distance"), (b"20", "time"), (b"40", "distance intervals"), (b"81", "time intervals")):
        dev, clock, data, r = s4(rower)
        r.start_ready()
        dev.send(b"IDS03E" + flags + b"\r\n")
        r.step()
        assert rower.state == ready.RESETTING      # its totals are not known yet
        dev.send(b"IDD0550064\r\n")
        dev.send(b"IDD140000A\r\n")
        r.step()
        assert dev.sent == ["03E"]
        assert rower.snapshot() == {"ready": "ready", "monitor_workout": name}
        data.SendToBLE()
        assert data.BLEvalues["total_distance_m"] == 100       # what the S4 shows is where it starts
        r.start()                                  # an app asks for a reset
        dev.send(b"IDS03E" + flags + b"\r\n")
        r.step()
        assert "RESET" not in dev.sent and rower.state == ready.READY


def test_s4_that_does_not_answer(rower):
    dev, clock, data, r = s4(rower)
    r.start_ready()
    for _ in range(2):
        clock.t += 1
        r.step()
    assert dev.sent == ["03E", "03E", "RESET"]
    dev.send(b"IDD055000C\r\n")        # the old number stays until the first stroke
    clock.t += 3
    r.step()
    assert rower.state == ready.READY
    data.SendToBLE()
    assert data.BLEvalues["total_distance_m"] == 0


def test_s4_app_reset(rower):
    dev, clock, data, r = s4(rower)
    r.start()
    assert dev.sent == []              # waits for Ready
    rower.open()
    r.start()
    dev.send(b"IDS03E01\r\n")          # a heart rate zone is no workout
    r.step()
    assert dev.sent == ["03E", "RESET"] and rower.state == ready.READY
    clock.t += 9
    r.step()
    assert r.phase is None


def test_s4_water_still_turning_is_no_pull(rower):
    dev, clock, data, r = s4(rower)
    rower.open()
    data._reset_state()
    dev.send(b"IDD0550003\r\n")
    dev.send(b"P0A\r\n")
    data.SendToBLE()
    assert data.BLEvalues["total_distance_m"] == 0
    dev.send(b"SS\r\n")
    data.SendToBLE()
    assert data.BLEvalues["total_distance_m"] == 3


# --- the rest -----------------------------------------------------------------------------------

def test_ftms_needs_no_tap(rower):
    assert not rower.holds() and rower.snapshot()["ready"] is None
    t = session.Tracker()
    t.feed({"total_distance_m": 500, "total_strokes": 60, "totals_known": True}, 1)
    t.feed({"total_distance_m": 500, "total_strokes": 60, "totals_known": True}, 2)
    assert not t.active                # an old total that stands still
    t.feed({"total_distance_m": 504, "total_strokes": 61, "totals_known": True}, 3)
    assert t.active


def test_web_page_taps_ready():
    sys.path.insert(0, os.path.join(HERE, "..", "adapters", "web"))
    import server

    class Rpc:
        signals = []

        def getAllProcessInfo(self):
            return [{"name": "pirowflo_S4_Monitor_Bluetooth_only", "statename": "RUNNING"}]

        def signalProcess(self, name, sig):
            self.signals.append(sig)

    rpc = Rpc()
    rpc.supervisor = rpc
    server.rower_ready(rpc, {"rower": {"state": "connected", "ready": "tap"}})
    assert rpc.signals == ["USR2"]
    server.rower_ready(rpc, {"rower": {"state": "connected", "ready": None}})      # FTMS
    assert rpc.signals == ["USR2"]
    for live in (None, {}, {"rower": {"state": "lost", "ready": "tap"}}):
        with pytest.raises(ValueError):
            server.rower_ready(rpc, live)


def test_stop_session_needs_a_new_tap(rower):
    w = workout.Workout()
    w.subscribe(rower.workout_changed)
    for reason, state in (("end", "tap"), ("done", "tap"), ("idle", "ready"), ("reset", "ready")):
        rower.open()
        w.started()
        w.ended(reason)
        assert rower.state == state, reason
    rower.open()
    w.started()
    rower.request()                    # Ready tapped on the Rowing page during a session
    w.ended("end")
    assert rower.state == ready.READY and rower.take_request()
    ftms = ready.Ready()
    ftms.workout_changed(workout.ENDED, "end")
    assert ftms.state is None


def test_totals_stay_until_the_rower_is_back_at_zero(rower):
    empty = {"total_distance_m": 0, "watts": 0, "heart_rate": 0}
    rower.arm()
    assert ready.hide({"total_distance_m": 3, "watts": 9}, empty)["total_distance_m"] == 0
    rower.open()
    ready.hide({"total_distance_m": 500, "watts": 150}, empty)
    rower.arm()
    out = ready.hide({"total_distance_m": 502, "watts": 90, "heart_rate": 120}, empty)
    assert out == {"total_distance_m": 500, "watts": 0, "heart_rate": 120}
    rower.open()
    assert ready.hide(dict(empty), empty)["total_distance_m"] == 0


def test_the_wheel_after_stop_session_starts_nothing():
    t = session.Tracker()
    for i in range(60):
        t.feed({"total_distance_m": i * 4, "total_strokes": i // 2}, i)
    assert t.finish("end")["summary"]["duration_s"] == 59
    for i in range(8):
        t.feed({"total_distance_m": 237 + min(i, 5), "total_strokes": 29}, 60 + i)
    assert not t.active
    t.feed({"total_distance_m": 246, "total_strokes": 30}, 75)
    assert t.active                    # FTMS: rowing on after a rest needs no tap
