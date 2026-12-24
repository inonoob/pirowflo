"""Tests for the log that shows when the last metres left the ANT+ stick.

Run with: pytest src/testing/test_distancelog.py. All values are made up. The stick is simulated,
with its own transmit slots and a clock that only runs while the program waits.
"""

import logging
import os
import re
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.modules.setdefault("usb", types.ModuleType("usb"))
sys.modules.setdefault("usb.core", types.ModuleType("usb.core"))

from adapters import connstatus, livestatus, workout  # noqa: E402
from adapters.ant import antdongle, distancelog, waterrowerant  # noqa: E402
from adapters.trainings import recorder, store  # noqa: E402

T0 = 1_800_000_000.0


class Done(BaseException):
    """Ends the endless ANT+ loop."""


class Stick:
    """Transmits the message it holds every 0.25 s, takes it 5 ms before the slot, and reports it."""

    def __init__(self, rows, end, reports=True, fail=(0, 0), offset=0.1):
        self.t = T0
        self.rows = rows            # [(seconds, metres), ...]
        self.end, self.reports, self.fail = end, reports, fail
        self.slot = T0 + offset
        self.held, self.taken = None, None
        self.sent = []              # (time, message): what really went out
        self.queue = livestatus.LatestDeque(maxlen=1)
        self.metres = 0

    # the clock
    def time(self):
        return self.t

    monotonic = time

    def sleep(self, s):
        self.run(self.t + s, wait_for_event=False)

    def run(self, until, wait_for_event):
        while True:
            now_rows = [r for r in self.rows if T0 + r[0] > self.t]
            steps = [until, self.slot if self.taken else self.slot - 0.005, self.t + 0.1]
            steps += [T0 + now_rows[0][0]] if now_rows else []
            self.t = max(self.t, min(steps))
            if self.t > T0 + self.end:
                raise Done
            self.metres = max([m for s, m in self.rows if T0 + s <= self.t], default=0)
            self.queue.append(values(self.metres))
            if self.t >= self.slot:
                sent, self.taken = self.taken, None
                self.slot += 0.25
                if sent:
                    self.sent.append((self.t, sent))
                    if self.reports and wait_for_event:
                        return True
            elif self.t >= self.slot - 0.005 and not self.taken:
                self.taken = self.held or b"nothing"
            if self.t >= until:
                return False

    # the USB device
    def write(self, endpoint, message):
        if self.fail[0] <= self.t - T0 < self.fail[1]:
            raise OSError("made-up USB error")
        if message[2] == 0x4E:
            self.held = bytes(message)

    def read(self, endpoint, size, timeout):
        if self.run(self.t + timeout / 1000, wait_for_event=True):
            d = bytes([0xA4, 3, 0x40, 0, 1, 3])
            return d + antdongle.clsAntDongle.CalcChecksum(None, d)
        raise OSError("timed out")

    def slots_with(self, metres):
        return [t for t, m in self.sent if m[2:3] == b"\x4e" and m[4] == 16 and m[7] == metres % 256]


def values(metres):
    return {"elapsedtime": 0, "total_distance_m": metres, "speed": 0, "total_strokes": 0,
            "stroke_rate": 0, "watts": 0}


def row(monkeypatch, caplog, stick):
    """Run the real ANT+ loop with the simulated stick; returns the log lines."""
    def dongle(self, DeviceID=None):
        self.OK, self.Message, self.devAntDongle = True, "Using a simulated stick", stick
    monkeypatch.setattr(antdongle.clsAntDongle, "__init__", dongle)
    monkeypatch.setattr(antdongle, "time", stick)
    monkeypatch.setattr(waterrowerant, "time", stick)
    monkeypatch.setattr(waterrowerant, "sleep", stick.sleep)
    monkeypatch.setattr(livestatus, "time", stick)
    monkeypatch.setattr(workout, "current", workout.Workout(clock=stick.time))
    monkeypatch.setenv("PIROWFLO_ANT_HRM_DEVICE", "1")
    monkeypatch.setenv("PIROWFLO_ANT_DEVICE_NUMBER", "1")
    caplog.set_level(logging.INFO)
    with pytest.raises(Done):
        waterrowerant.main(types.SimpleNamespace(put=lambda v: None), stick.queue)
    return [r.getMessage() for r in caplog.records]


ROWS = [(2 + i, 10 + 4 * i) for i in range(10)]      # the last one: 46 m after 11 s


@pytest.mark.parametrize("offset", [i / 100 for i in range(1, 25, 2)])
def test_sent_is_a_real_transmission_of_that_distance(monkeypatch, caplog, offset):
    stick = Stick(ROWS, end=20, offset=offset)
    lines = [m for m in row(monkeypatch, caplog, stick) if m.startswith("ANT+ distance")]
    assert len(lines) == distancelog.KEEP + 1
    seen = 0
    for line in lines[:-1]:
        metres, sent = re.match(r"ANT\+ distance: (\d+) m .* sent (\S+)$", line).groups()
        if sent != "-":
            seen += 1
            assert sent in [distancelog.clock_text(t) for t in stick.slots_with(int(metres))]
    assert seen >= distancelog.KEEP - 1
    assert "LAST ONE 46 m left the stick at" in lines[-1]
    assert float(re.search(r"([\d.]+) s after", lines[-1]).group(1)) < 1.6


def test_distance_held_at_the_end_of_a_set_training(monkeypatch, caplog):
    """The rower jumps from 42 to 46 m, but 44 m goes out: the time is that of the jump."""
    class Held(livestatus.LatestDeque):
        def pop(self):
            v = super().pop()
            return dict(v, total_distance_m=min(v["total_distance_m"], 44))
    monkeypatch.setattr(connstatus, "_ant_last", None)
    stick = Stick(ROWS + [(11.9, 48)], end=20)
    stick.queue = Held(maxlen=1)
    lines = row(monkeypatch, caplog, stick)
    assert any("LAST ONE 44 m left the stick" in m for m in lines)
    last = connstatus.ant_last_distance()
    assert last["distance_m"] == 44 and last["from_rower"] == T0 + 11
    assert any(abs(t - last["sent"]) < 0.001 for t in stick.slots_with(44))


def states_and_metres(stick):
    """[(time, FE state, metres or None), ...] of the rower messages that really went out."""
    return [(t, (m[11] >> 4) & 7, m[7] if m[4] == 16 else None) for t, m in stick.sent
            if m[2:3] == b"\x4e" and m[4] in (16, 22)]


@pytest.mark.parametrize("reports", [True, False])
@pytest.mark.parametrize("ended", [11.0, 11.05, 11.3, 11.6])
@pytest.mark.parametrize("offset", [0.01, 0.07, 0.13, 0.19, 0.24])
def test_the_last_distance_goes_out_before_finished(monkeypatch, caplog, offset, ended, reports):
    stick = Stick(ROWS, end=20, offset=offset, reports=reports)
    run = stick.run

    def with_workout(until, wait_for_event):
        state = "idle" if stick.t < T0 + 2 else "active" if stick.t < T0 + ended else "ended"
        workout.current.state, workout.current.reason = state, "done"
        return run(until, wait_for_event)
    stick.run = with_workout
    row(monkeypatch, caplog, stick)
    sent = states_and_metres(stick)
    finished = [t for t, state, _m in sent if state == 4]
    before = [t for t, state, m in sent if state == 3 and m == 46]
    assert len(before) >= 3 and max(before) < min(finished)
    assert min(finished) - (T0 + ended) < (1.7 if reports else 2.8)
    assert all(state == 4 for t, state, _m in sent if t >= min(finished))


def test_every_message_goes_out(monkeypatch, caplog):
    """Waiting for the stick's reports must not make the loop faster than the stick."""
    stick = Stick(ROWS, end=20)
    pages = []
    write = stick.write
    monkeypatch.setattr(stick, "write", lambda e, m: (write(e, m), m[2] == 0x4E and pages.append(stick.t)))
    row(monkeypatch, caplog, stick)
    gaps = [b - a for a, b in zip(pages, pages[1:])]
    assert 0.25 < min(gaps) and max(gaps) < 0.3


def test_stick_without_reports(monkeypatch, caplog):
    lines = row(monkeypatch, caplog, Stick(ROWS, end=20, reports=False))
    assert "doesn't report its transmissions" in lines[-1]
    assert not any("left the stick" in m for m in lines)


def test_failed_writes_are_logged_once_and_not_counted(monkeypatch, caplog):
    stick = Stick(ROWS, end=20, fail=(10.9, 13))
    lines = row(monkeypatch, caplog, stick)
    assert len([m for m in lines if "was not written to the stick" in m]) == 1
    assert len([m for m in lines if "works again" in m]) == 1
    delay = float(re.search(r"([\d.]+) s after", [m for m in lines if "LAST ONE" in m][0]).group(1))
    assert delay > 2


def filled(state):
    log = distancelog.DistanceLog(state)
    log.rower(2996, T0)
    log.rower(3000, T0 + 1)
    log.written(True, True, T0 + 1.2)
    return log


def test_a_report_right_after_the_write_may_be_the_message_before():
    log = filled(workout.Workout())
    log.transmitted(T0 + 1.204)
    assert log.entries[-1].sent is None
    log.transmitted(T0 + 1.454)
    assert log.entries[-1].sent == T0 + 1.454


def test_another_page_on_the_stick_does_not_count():
    log = filled(workout.Workout())
    log.written(False, True, T0 + 1.3)
    log.transmitted(T0 + 1.45)
    assert log.entries[-1].sent is None


def test_end_of_training_and_stop(caplog):
    caplog.set_level(logging.INFO)
    state = workout.Workout(clock=lambda: T0 + 1.5)
    log = filled(state)
    log.transmitted(T0 + 1.4)
    log.tick(T0 + 1.6)
    assert not caplog.records                       # still waiting for more metres
    state.started()
    state.ended("stop")
    caplog.clear()
    log.tick(T0 + 1.7)                              # PiRowFlo stops: log it now
    text = caplog.text
    assert "training ended" in text and "LAST ONE 3.000 m left the stick" in text and "0.40 s after" in text
    caplog.clear()
    log.tick(T0 + 9)
    assert not caplog.records                       # only once


def test_back_to_zero_reports_the_row_before(caplog):
    caplog.set_level(logging.INFO)
    log = filled(workout.Workout())
    log.transmitted(T0 + 1.4)
    log.rower(0, T0 + 2)
    assert "LAST ONE 3.000 m" in caplog.text
    caplog.clear()
    log.tick(T0 + 20)
    assert not caplog.records


# --- saved with the training ----------------------------------------------------------------------

@pytest.fixture
def saved(monkeypatch, tmp_path):
    """A recorder with one training, just saved: (recorder, start, end, its .json as a function)."""
    monkeypatch.setattr(connstatus, "_ant_last", None)
    q = livestatus.LatestDeque(maxlen=1)
    clock = types.SimpleNamespace(t=0.0)
    state = workout.Workout(clock=lambda: clock.t)
    rec = recorder.Recorder([q], "sr", ["ANT+"], path=str(tmp_path), live=lambda: True,
                            maintenance_path=False, state=state, plan_path=str(tmp_path / "plan"),
                            athletes_path=str(tmp_path / "athletes"))
    monkeypatch.setattr(rec.tracker, "wall", lambda: clock.t)

    def row(first, seconds, metres):
        for n in range(seconds):
            clock.t = first + n
            q.append(dict(values(metres + 4 * n), total_strokes=metres // 10 + n // 2, **{"instantaneous pace": 125}))
            rec.tick(now=clock.t)
    row(T0, 100, 0)
    assert state.state == workout.ACTIVE
    return types.SimpleNamespace(rec=rec, clock=clock, row=row, path=str(tmp_path),
                                 training=lambda n=0: store.load(store.ids(str(tmp_path))[n], str(tmp_path)))


def last_distance(sent):
    return {"distance_m": 400, "from_rower": sent - 0.6, "to_stick": sent - 0.2, "sent": sent, "delay_s": 0.6,
            "stick_reports": True}


def test_added_after_the_training_was_saved(saved):
    saved.rec.end("done")
    saved.rec.tick(now=T0 + 100)
    before = saved.training()
    assert "ant" not in before
    connstatus.ant_last(last_distance(T0 + 100.5))
    saved.rec.tick(now=T0 + 103)
    after = saved.training()
    assert after.pop("ant") == dict(last_distance(T0 + 100.5), after_end_s=1.5) and after == before


def test_known_before_the_training_was_saved(saved):
    """Without a set training: the rower stands still, End workout comes later."""
    connstatus.ant_last(last_distance(T0 + 99.5))
    saved.clock.t = T0 + 160
    saved.rec.end("end")
    saved.rec.add_ant()
    assert saved.training()["ant"] == last_distance(T0 + 99.5)       # no after_end_s: nobody set an end


def test_metres_of_another_row_are_not_added(saved):
    saved.rec.end("end")
    connstatus.ant_last(last_distance(T0 + 200))                     # pulled again much later
    saved.rec.add_ant()
    connstatus.ant_last(last_distance(T0 - 50))
    saved.rec.add_ant()
    assert "ant" not in saved.training()


def test_deleted_training_stays_deleted(saved):
    saved.rec.end("end")
    store.delete(store.ids(saved.path)[0], saved.path)
    connstatus.ant_last(last_distance(T0 + 100))
    saved.rec.add_ant()
    assert store.ids(saved.path) == []


def test_the_log_hands_its_result_over(monkeypatch):
    monkeypatch.setattr(connstatus, "_ant_last", None)
    log = filled(workout.Workout())
    log.transmitted(T0 + 1.4)
    log.tick(T0 + 5)
    r = connstatus.ant_last_distance()
    assert (r["distance_m"], r["delay_s"], r["stick_reports"]) == (3000, 0.4, True)
    log.rower(3004, T0 + 6)                                          # rowing on
    assert connstatus.ant_last_distance() is None
