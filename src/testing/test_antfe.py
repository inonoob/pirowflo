"""Tests for the ANT+ rower's rolling counters: what a watch adds up from them.

Run with: pytest src/testing/test_antfe.py. All rower messages are made up.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from adapters.ant import antfe  # noqa: E402


class Dongle:
    """Keeps the numbers that would go into the pages."""

    channel_FE = HWrevision_FE = Manufacturer_waterrower = ModelNumber_FE = 0
    SWrevisionSupp_FE = SWrevisionMain_FE = SerialNumber_FE = msgID_BroadcastData = 0

    def msgPage16_GeneralFEdata(self, channel, elapsed, distance, speed, heart, state):
        return {"elapsed": elapsed, "distance": distance}

    def msgPage22_RowingData(self, channel, strokes, cadence, power, state):
        return {"strokes": strokes}

    def msgPage80_ManufacturerInfo(self, *args):
        return {}

    msgPage81_ProductInformation = msgPage80_ManufacturerInfo

    def ComposeMessage(self, msg_id, info):
        return info


class Watch:
    """Adds up the differences modulo 256, as a Garmin does."""

    def __init__(self):
        self.rower = antfe.antFE(Dongle())
        self.last, self.total = {}, {"elapsed": 0, "distance": 0, "strokes": 0}
        self.n = 0

    def hears(self, metres, seconds, strokes):
        self.rower.EventCounter = self.n % 256
        self.n += 1
        self.rower.BroadcastTrainerDataMessage(
            {"elapsedtime": seconds, "total_distance_m": metres, "speed": 400, "total_strokes": strokes,
             "stroke_rate": 44, "watts": 120}, state=3)
        for name, value in self.rower.fedata.items():
            self.total[name] += (value - self.last.get(name, 0)) % 256
            self.last[name] = value

    def rows(self, metres):
        for m in range(metres + 1):
            self.hears(m, m // 4, m // 11)
        self.rests()

    def rests(self):
        for _ in range(6):      # so that both pages go out
            self.hears(self.rower.DistanceTravelled, self.rower.ElapsedTime // 4, self.rower.StrokeCount)


@pytest.mark.parametrize("first", [3, 150, 255, 256, 300, 700])
def test_a_reset_adds_nothing(first):
    watch = Watch()
    watch.rows(first)
    for _ in range(6):
        watch.hears(0, 0, 0)
    assert watch.total["distance"] == first
    watch.rows(100)
    assert watch.total == {"distance": first + 100, "elapsed": (first // 4 + 25) * 4,
                           "strokes": first // 11 + 9}


def test_two_resets():
    watch = Watch()
    for metres in (150, 90, 40):
        watch.rows(metres)
    assert watch.total["distance"] == 280


def test_the_numbers_go_back_one_after_the_other():
    watch = Watch()
    watch.rows(150)
    for values in ((0, 37, 13), (0, 0, 13), (0, 0, 0)):
        for _ in range(3):
            watch.hears(*values)
    assert watch.total == {"distance": 150, "elapsed": 148, "strokes": 13}


def test_a_small_step_back_is_no_reset():
    watch = Watch()
    watch.rows(150)
    for metres in (149, 149, 149, 150, 151, 151, 151):
        watch.hears(metres, 37, 13)
    assert watch.total["distance"] == 151


def test_the_rowers_own_distance_stays_as_it_is():
    watch = Watch()     # waterrowerant.py logs it and waits for the last one before FINISHED
    watch.rows(150)
    watch.hears(0, 0, 0)
    assert watch.rower.DistanceTravelled == 0


@pytest.mark.parametrize("name, number", [(None, 118), ("SmartRow", 118), ("Rower 01", 118), ("EW-ST-0001", 255), ("PM5 430000000", 40)])
def test_the_watch_is_told_the_maker(monkeypatch, name, number):
    monkeypatch.setattr(antfe.connstatus, "input_info", lambda: {"name": name})
    told = []
    dongle = Dongle()
    dongle.msgPage80_ManufacturerInfo = lambda *args: told.append(args[4]) or {}
    rower = antfe.antFE(dongle)
    values = {k: 0 for k in ("elapsedtime", "total_distance_m", "speed", "total_strokes", "stroke_rate", "watts")}
    for rower.EventCounter in range(64):
        rower.BroadcastTrainerDataMessage(values)
    assert told == [number, number]
