"""Tests for a rower over ANT+ (adapters/ant/antrower.py), for example a Concept2 PM5.

Run with: pytest src/testing/test_antrower.py. All messages are made up from the ANT+ FE profile;
none come from a real PM5.
"""

import os
import struct
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

sys.modules.setdefault("usb", types.ModuleType("usb"))  # antdongle imports pyusb
sys.modules.setdefault("usb.core", types.ModuleType("usb.core"))

from adapters import connstatus, devices  # noqa: E402
from adapters.ant import antdongle, antrower  # noqa: E402
from adapters.trainings import session  # noqa: E402

READY, IN_USE, FINISHED = 2, 3, 4


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


class Rower:
    """A made-up rower: 4 m/s, 24 strokes/min, 200 W, a message 4 times a second."""

    def __init__(self, decoder, clock):
        self.decoder, self.clock = decoder, clock
        self.quarters, self.n, self.state = 0, 0, READY
        self.kcal = None

    @property
    def metres(self):
        return self.quarters            # 4 m/s: a metre per message

    @property
    def strokes(self):
        return self.quarters // 10

    def page16(self, kind=22, speed=4000, bpm=0xFF):
        return struct.pack("<BBBBHBB", 16, kind, self.quarters % 256, self.metres % 256, speed, bpm,
                           0x04 | self.state << 4)

    def page22(self, watts=200):
        return struct.pack("<BBBBBHB", 22, 0xFF, 0xFF, self.strokes % 256, 24, watts, 0x01 | self.state << 4)

    def page18(self):
        return struct.pack("<BBHHBB", 18, 0xFF, 0xFFFF, 0xFFFF, self.kcal % 256, 0x01 | self.state << 4)

    def pages(self):
        self.n += 1
        if self.kcal is not None and self.n % 10 == 0:
            return self.page18()
        return self.page22() if self.n % 2 else self.page16()

    def sends(self, seconds, heard=True):
        for _ in range(int(seconds * 4)):
            self.clock.now += 0.25
            self.quarters += self.state == IN_USE
            page = self.pages()
            if heard:
                self.decoder.page(page)

    def new_workout(self, state=READY):
        self.quarters, self.state = 0, state


@pytest.fixture
def rower(monkeypatch):
    monkeypatch.setattr(devices, "hr_source", lambda path=None: "auto")
    clock = Clock()
    return Rower(antrower.Decoder(clock), clock)


def test_long_row_rolls_over(rower):
    rower.sends(5)
    rower.state = IN_USE
    rower.sends(1200)
    v = rower.decoder.values()
    assert abs(v["total_distance_m"] - 4800) <= 1 and abs(v["total_strokes"] - 480) <= 1
    assert v["elapsedtime"] in (1199, 1200)
    assert (v["stroke_rate"], v["watts"], v["instantaneous pace"], v["speed"]) == (48, 200, 125, 400)
    assert abs(v["watts_avg"] - 200) <= 1 and v["pace_avg"] == 125
    assert abs(v["total_kcal"] - 1200 * (200 * 4 * 0.8604 + 300) / 3600) <= 1
    assert v["totals_known"]


def test_nothing_known_before_the_first_message(rower):
    v = rower.decoder.values()
    assert not v["totals_known"] and v["total_distance_m"] == 0


@pytest.mark.parametrize("before", (30, 64, 65, 100, 250, 300))
@pytest.mark.parametrize("state", (READY, IN_USE))
def test_new_workout_starts_at_0(rower, before, state):
    rower.state = IN_USE
    rower.sends(before)
    rower.new_workout(state)
    rower.sends(5)
    assert rower.decoder.values()["total_distance_m"] <= 20
    rower.state = IN_USE
    rower.sends(100)
    assert abs(rower.decoder.values()["total_distance_m"] - rower.metres) <= 2
    assert abs(rower.decoder.values()["total_strokes"] - rower.strokes) <= 2


def test_new_workout_is_a_new_training(rower):
    tracker, done = session.Tracker(), []

    def rows(seconds):
        for _ in range(seconds):
            rower.sends(1)
            done.append(tracker.feed(rower.decoder.values(), rower.clock.now))
    rows(2)
    rower.state = IN_USE
    rows(100)
    rower.new_workout()
    rows(5)
    rower.state = IN_USE
    rows(200)
    done = [d for d in done if d] + [tracker.finish()]
    assert len(done) == 2
    assert abs(done[0]["records"][-1]["distance_m"] - 400) <= 2
    assert abs(done[1]["records"][-1]["distance_m"] - 800) <= 2


def test_a_pause_goes_on(rower):
    rower.sends(1)
    rower.state = IN_USE
    rower.sends(60)
    rower.state = FINISHED
    rower.sends(90)
    v = rower.decoder.values()
    assert v["watts"] == v["stroke_rate"] == v["instantaneous pace"] == 0 and abs(v["total_distance_m"] - 240) <= 1
    rower.state = IN_USE
    rower.sends(60)
    assert abs(rower.decoder.values()["total_distance_m"] - 480) <= 1


@pytest.mark.parametrize("gap", (3, 20, 70, 100, 200))
def test_a_gap_in_the_reception(rower, gap):
    rower.sends(1)
    rower.state = IN_USE
    rower.sends(60)
    rower.sends(gap, heard=False)
    rower.sends(30)
    v = rower.decoder.values()
    assert abs(v["total_distance_m"] - rower.metres) <= 1 and abs(v["total_strokes"] - rower.strokes) <= 1
    assert abs(v["elapsedtime"] - rower.quarters / 4) <= 1


def test_joining_a_row_counts_from_there(rower):
    rower.quarters, rower.state = 600, IN_USE
    rower.sends(50)
    assert abs(rower.decoder.values()["total_distance_m"] - 200) <= 2


def test_its_own_calories(rower):
    rower.state, rower.kcal = IN_USE, 250
    rower.sends(10)
    start = rower.decoder.values()["total_kcal"]
    for _ in range(20):
        rower.kcal += 1
        rower.sends(5)
    assert rower.decoder.values()["total_kcal"] - start == 20


def test_missing_values_are_0(rower):
    rower.state = IN_USE
    rower.sends(30)
    rower.decoder.page(rower.page16(speed=0xFFFF))
    rower.decoder.page(rower.page22(watts=0xFFFF))
    v = rower.decoder.values()
    assert v["speed"] == v["instantaneous pace"] == v["watts"] == v["heart_rate"] == 0


def test_heart_rate(rower):
    rower.decoder.external_heart_rate(120)
    assert rower.decoder.values()["heart_rate"] == 120          # the strap
    rower.decoder.page(rower.page16(bpm=131))
    assert rower.decoder.values()["heart_rate"] == 131          # the rower's own first
    rower.clock.now += 6
    assert rower.decoder.values()["heart_rate"] == 120
    rower.decoder.page(rower.page16(bpm=131))
    rower.decoder.heart_rate.choice = "ant"
    assert rower.decoder.values()["heart_rate"] == 120
    rower.clock.now += 31
    assert rower.decoder.values()["heart_rate"] == 0


def test_a_bike_is_no_rower(rower):
    assert not rower.decoder.page(rower.page16(kind=25))
    assert rower.decoder.type == 25 and not rower.decoder.values()["totals_known"]


# --- the channel -----------------------------------------------------------------------------

class Stick(antdongle.clsAntDongle):
    """The real messages, kept instead of written."""

    def __init__(self):
        self.sent = []

    def Write(self, messages, *_args, **_kwargs):
        self.sent += [(m[2], bytes(m[3:-1])) for m in messages]

    def take(self):
        sent, self.sent = self.sent, []
        return sent


class Channel:
    def __init__(self, rower, data=None):
        self.stick, self.rower = Stick(), rower
        self.channel = antrower.RowerChannel(self.stick, rower.decoder, rower.clock, data or devices.empty())
        self.channel.open()

    def heard(self, number, page):
        c = self.channel
        c.message(0x4E, 0, b"\x00" + page)
        c.tick()
        c.message(0x51, 0, struct.pack("<BHBB", 0, number, 17, 5))
        c.tick()


@pytest.fixture
def status(monkeypatch):
    monkeypatch.delenv("PIROWFLO_ANT_ROWER_DEVICE", raising=False)
    monkeypatch.setattr(antrower.time, "sleep", lambda s: None)
    monkeypatch.setattr(connstatus, "_seen", {})
    monkeypatch.setattr(connstatus, "_input", dict(connstatus._input, name=None, address=None, state="searching"))
    return lambda: connstatus.snapshot("fec", True, False)


def fec(number, default=True):
    return devices.make_device("fec", number, default=default)


def test_it_only_listens(rower, status):
    sent = Channel(rower).stick.take()
    assert (0x42, b"\x00\x00\x00") in sent                       # receive
    assert (0x51, b"\x00\x00\x00\x11\x00") in sent               # any fitness equipment
    assert (0x43, struct.pack("<BH", 0, 8192)) in sent and sent[-1][0] == 0x4B
    assert not [m for m in sent if m[0] in (0x4E, 0x4F, 0x50)]   # no data goes out


def test_connected_with_its_name(rower, status):
    c = Channel(rower)
    c.heard(12345, rower.page16())
    assert status()["input"]["state"] == "connected" and status()["input"]["name"] == "ANT+ rower"
    assert status()["ant"]["enabled"] is False
    c.heard(12345, struct.pack("<BBBBHH", 80, 0xFF, 0xFF, 1, 40, 5))
    assert status()["input"]["name"] == "Concept2 rower"
    assert [(d["kind"], d["address"], d["name"]) for d in status()["seen"]] == [("fec", "12345", "Concept2 rower")]
    rower.clock.now += 6
    c.channel.tick()
    assert status()["input"]["state"] == "lost"
    c.heard(12345, rower.page16())
    assert status()["input"]["state"] == "connected" and status()["input"]["drops"] == 1


def test_a_bike_is_left_out(rower, status):
    c = Channel(rower)
    c.stick.take()
    c.heard(77, rower.page16(kind=25))
    sent = c.stick.take()
    assert [m[0] for m in sent][:3] == [0x4D, 0x4C, 0x41]        # asks its number, closes the channel
    assert (0x59, struct.pack("<BHBBB", 0, 77, 17, 0, 0)) in sent and (0x5A, b"\x00\x01\x01") in sent
    assert status()["input"]["state"] == "searching"
    c.heard(12345, rower.page16())
    assert status()["input"]["address"] == "12345"


def test_saved_rower_first(rower, status):
    data = dict(devices.empty(), saved=[fec(12345)])
    c = Channel(rower, data)
    assert (0x51, struct.pack("<BHBB", 0, 12345, 17, 0)) in c.stick.take()
    rower.clock.now += devices.FAV_WAIT_S + 1
    c.channel.tick()
    assert (0x51, struct.pack("<BHBB", 0, 0, 17, 0)) in c.stick.take()     # then any
    data["modes"]["rower"] = "manual"
    c = Channel(rower, data)
    c.stick.take()
    rower.clock.now += devices.FAV_WAIT_S + 1
    c.channel.tick()
    assert not c.stick.take()                                    # only this one


def test_fixed_by_a_setting(rower, status, monkeypatch):
    monkeypatch.setenv("PIROWFLO_ANT_ROWER_DEVICE", "54321")
    assert (0x51, struct.pack("<BHBB", 0, 54321, 17, 0)) in Channel(rower).stick.take()


# --- the whole loop --------------------------------------------------------------------------

def test_from_the_stick_to_the_apps(rower, status, monkeypatch):
    """The stick's own bytes go in, what the Bluetooth thread gets comes out."""
    strap = struct.pack("<BBBBHBB", 0x04, 0xFF, 0xFF, 0xFF, 0, 0, 133)

    class Done(Exception):
        pass

    class Playing(Stick):
        rounds = 0

        def Calibrate(self):
            pass

        def Listen(self, _seconds):
            self.rounds += 1
            if self.rounds == 4:
                rower.state = IN_USE
            if self.rounds == 200:
                raise Done
            self.DongleReconnected = self.rounds == 100          # unplugged for a moment
            rower.clock.now += 0.25
            rower.quarters += rower.state == IN_USE
            out = [(0x4E, b"\x00" + rower.pages()), (0x4E, b"\x01" + strap),
                   (0x51, struct.pack("<BHBB", 0, 12345, 17, 5)), (0x40, b"\x00\x01\x02")]
            return [(0, self.ComposeMessage(i, info)) for i, info in out]

    stick = Playing()
    monkeypatch.setattr(devices, "load", lambda path=None: devices.empty())
    with pytest.raises(Done):
        antrower.listen(stick, rower.decoder)
    v = rower.decoder.values()
    assert abs(v["total_distance_m"] - 196) <= 2 and v["watts"] == 200 and v["heart_rate"] == 133
    assert status()["input"]["state"] == "connected" and connstatus.input_live()
    assert status()["ant"]["state"] == "listening" and status()["ant"]["hr_strap"]
    assert len([m for m in stick.sent if m == (0x4B, b"\x00")]) == 2     # opened again after the stick was back
