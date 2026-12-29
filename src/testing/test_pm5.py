"""Tests for a Concept2 PM5 over USB and over its own Bluetooth (adapters/pm5).

Run with: pytest src/testing/test_pm5.py. All answers and messages are made up from Concept2's document;
none come from a real PM5.
"""

import os
import re
import struct
import sys
import types
from unittest import mock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import test_ftms_reader as fakes  # noqa: E402

if "gatt" not in sys.modules:
    sys.modules["gatt"] = types.SimpleNamespace(Device=fakes.FakeDevice, DeviceManager=fakes.FakeManager)
if "dbus" not in sys.modules:
    sys.modules["dbus"] = types.SimpleNamespace(exceptions=types.SimpleNamespace(DBusException=fakes.DBusException))

from adapters import connstatus, devices, maintenance, scan  # noqa: E402
from adapters.pm5 import BASE_SERVICE_UUID, ROWING_SERVICE_UUID, blerower, csafe, is_pm5, monitor, usbrower  # noqa: E402
from adapters.trainings import rowing, session, trainer  # noqa: E402

ADDRESS = "AA:BB:CC:00:00:05"
FTMS = "00001826-0000-1000-8000-00805f9b34fb"
CURVE_LBS = [10, 40, 80, 120, 150, 170, 180, 175, 165, 150, 130, 110, 85, 60, 35, 15] * 2
CURVE_LBS = sorted(CURVE_LBS[:16]) + sorted(CURVE_LBS[16:], reverse=True)      # 32 points, the peak in the middle


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(devices, "hr_source", lambda path=None: "auto")
    monkeypatch.setattr(devices, "load", lambda path=None: devices.empty())
    monkeypatch.setattr(connstatus, "_input", dict(connstatus._input))
    blerower._not_usable.clear()


class Row:
    """A made-up workout: 4 m/s, a stroke every 2.5 s with a pull of 0.8 s, 1.4 m long."""

    PULL, WHOLE = 0.8, 2.5

    def __init__(self, count_at="end"):
        self.t = 0.0                 # rowed in this interval
        self.done = 0                # strokes before this interval
        self.workout_state = 1
        self.count_at = count_at     # when the PM5 counts a stroke: "start" or "end" of the pull
        self.rowing = True

    metres = property(lambda self: self.t * 4)

    @property
    def phase(self):
        if not self.rowing or not self.t:
            return 0
        return 2 if self.t % self.WHOLE < self.PULL else 4

    @property
    def strokes(self):
        if not self.t:
            return self.done
        whole = int(self.t // self.WHOLE)
        return self.done + whole + (1 if self.count_at == "start" or self.phase == 4 else 0)


# --- the frames ---

def test_frame_as_in_the_document():
    assert csafe.frame(csafe.wrap(csafe.PM, csafe.PM_STROKE_STATE)) == bytes.fromhex("F11A01BFA4F2")
    # "Get Force Curve", 20 bytes at a time
    assert csafe.frame(csafe.wrap(csafe.PM, [csafe.PM_FORCE_PLOT, 1, 20])) == bytes.fromhex("F11A036B011467F2")


def test_answer_as_in_the_document():
    assert csafe.answers(bytes.fromhex("F1091A03BF0104AAF2")) == {(csafe.PM, csafe.PM_STROKE_STATE): b"\x04"}


def test_stuffing():
    inside = bytes([0x01, 0xB4, 4, 0xF0, 0xF1, 0xF2, 0xF3])
    data = csafe.frame(inside)
    assert not any(b in data[1:-1] for b in (0xF0, 0xF1, 0xF2))
    assert csafe.contents(b"\x02" + data + b"\x00\x00") == inside
    assert csafe.answers(data) == {0xB4: bytes([0xF0, 0xF1, 0xF2, 0xF3])}


@pytest.mark.parametrize("data", [b"", b"\xf1\x01\x02", b"\xf1\xf2", bytes.fromhex("F1091A03BF0104ABF2"),
                                  bytes.fromhex("F101F309F2"), csafe.frame(bytes([1, 0xB4, 9, 1]))])
def test_broken_frames(data):
    with pytest.raises(ValueError):
        csafe.answers(data)


def test_frames_fit_in_a_report():
    for frame in (usbrower.STATUS, usbrower.CURVE, usbrower.STATS):
        assert len(frame) <= usbrower.REPORT_SIZE


# --- a made-up PM5 on USB ---

class Cable:
    name = "Concept2 PM5"

    def __init__(self, row, stats=True):
        self.row, self.stats, self.out = row, stats, []
        self.points, self.was = [], 0
        self.unplugged = False

    def follow(self):
        """The PM5 keeps the curve of the last pull until it is read."""
        now = self.row.phase
        if self.was == 2 and now != 2:
            self.points += CURVE_LBS
        self.was = now

    def send(self, frame):
        if self.unplugged:
            raise OSError("no such device")
        self.follow()
        asked, i, data = csafe.contents(frame), 0, bytearray([0x09])
        while i < len(asked):
            c = asked[i]
            i += 1
            if c >= 0x80:
                data += self.answer(c)
                continue
            inside = asked[i + 1:i + 1 + asked[i]]
            i += 1 + asked[i]
            reply, j = bytearray(), 0
            while j < len(inside):
                if inside[j] >= 0x80:
                    reply += self.answer((c, inside[j]))
                    j += 1
                else:
                    reply += self.answer((c, inside[j]))
                    j += 2 + inside[j + 1]
            data += bytes([c, len(reply)]) + reply
        self.out.append(csafe.frame(bytes(data)).ljust(120, b"\x00"))

    def answer(self, key):
        r = self.row
        code = key if isinstance(key, int) else key[1]
        if code == csafe.PM_FORCE_PLOT:
            now, self.points = self.points[:16], self.points[16:]
            value = bytes([2 * len(now)]) + struct.pack("<%dH" % len(now), *now)
            value = value.ljust(33, b"\x00")
        elif code == csafe.PM_STROKE_STATS:
            if not self.stats:
                return b""
            value = struct.pack(">HBHBHHHHH", 1000, 80, 170, 140, r.strokes, 1800, 0, 1000, 5600)
        else:
            value = {csafe.GET_CALORIES: struct.pack("<H", int(r.t / 5)),
                     csafe.GET_CADENCE: struct.pack("<HB", 24, 0x54), csafe.GET_POWER: struct.pack("<HB", 179, 0x58),
                     csafe.GET_HEART_RATE: b"\x80", (csafe.PM, csafe.PM_WORKOUT_STATE): bytes([r.workout_state]),
                     (csafe.PM, csafe.PM_WORK_TIME): struct.pack("<IB", int(r.t * 100), 0),
                     (csafe.PM, csafe.PM_WORK_DISTANCE): struct.pack("<IB", int(r.metres * 10), 0),
                     (csafe.PM, csafe.PM_STROKE_STATE): bytes([r.phase])}[key]
        return bytes([code, len(value)]) + value

    def receive(self, timeout_s):
        if not self.out:
            raise OSError("timeout")
        return self.out.pop(0)


class Usb:
    def __init__(self, **kw):
        self.clock = Clock()
        stats = kw.pop("stats", True)
        self.row = Row(**kw)
        self.cable = Cable(self.row, stats)
        self.monitor = monitor.Monitor(self.clock)
        self.reader = usbrower.Reader(self.cable, self.monitor, self.clock, self.sleep)

    def sleep(self, seconds):
        self.clock.now += seconds
        if self.row.rowing:
            self.row.t += seconds

    def go(self, seconds, each=None):
        end = self.clock.now + seconds
        while self.clock.now < end:
            self.reader.step()
            self.monitor.values()
            if each:
                each()


# --- a made-up PM5 over Bluetooth ---

class Ble:
    def __init__(self, **kw):
        self.clock = Clock()
        self.row = Row(**kw)
        self.monitor = blerower.BleMonitor(self.clock)
        self.rower = mock.Mock(mac_address=ADDRESS)
        self.monitor.attach(self.rower)
        self.phase = 0
        self.machine = 0

    def send(self, characteristic, data):
        self.monitor.message(self.rower, characteristic, data)

    def go(self, seconds, each=None):
        for _ in range(round(seconds * 10)):
            self.clock.now += 0.1
            r = self.row
            if r.rowing:
                r.t += 0.1
            t, d = int(r.t * 100).to_bytes(3, "little"), int(r.metres * 10).to_bytes(3, "little")
            self.send(blerower.GENERAL, t + d + bytes([1, 0, r.workout_state, 1, r.phase]) + bytes(8))
            self.send(blerower.STATUS_1, t + struct.pack("<HBBHH", 4000, 24, 128, 12500, 12500) + bytes(5) +
                      bytes([self.machine]))
            self.send(blerower.STATUS_2, t + struct.pack("<BHH", 0, 179, int(r.t / 5)) + bytes(12))
            if self.phase == 2 and r.phase != 2:
                self.stroke(t + d)
            self.phase = r.phase
            self.monitor.values()
            if each:
                each()

    def stroke(self, head):
        self.send(blerower.STROKE, head + struct.pack("<BBHHHHHH", 140, 80, 170, 1000, 1800, 1000, 5600,
                                                      self.row.strokes))
        for n, i in enumerate(range(0, len(CURVE_LBS), 9)):
            part = CURVE_LBS[i:i + 9]
            self.send(blerower.CURVE, bytes([4 << 4 | len(part), n]) + struct.pack("<%dH" % len(part), *part))


BOTH = pytest.mark.parametrize("pm", [Usb, Ble])


@BOTH
def test_values(pm):
    p = pm()
    p.go(30)
    v = p.monitor.values()
    assert v["total_distance_m"] == pytest.approx(p.row.metres, abs=2)
    assert v["elapsedtime"] == pytest.approx(p.row.t, abs=1)
    assert v["total_strokes"] == p.row.strokes
    assert (v["stroke_rate"], v["heart_rate"], v["watts"]) == (48, 128, 179)
    assert v["instantaneous pace"] == 125 and v["speed"] == 400
    assert v["total_kcal"] == int(p.row.t / 5)
    assert v["pace_avg"] == 125 and v["watts_avg"] == 179
    assert v["totals_known"]
    assert (v["stroke_length"], v["work"], v["force"]) == (140, 560, round(180 * 4.44822))
    assert v["drive_time"] == 0.8 and v["recovery_time"] == pytest.approx(1.7, abs=0.1)
    assert v["stroke_ratio"] == pytest.approx(2.1, abs=0.2)
    curve = v["force_curve"]
    assert len(curve) == 24
    assert max(curve) == pytest.approx(v["force"], rel=0.03)
    assert curve.index(max(curve)) * 0.0625 == pytest.approx(0.7, abs=0.07)       # half of the pull
    assert curve[23] == 0                                                         # past the end of the pull


@BOTH
@pytest.mark.parametrize("count_at", ["start", "end"])
def test_strokes_go_up_one_by_one(pm, count_at):
    p, seen = pm(count_at=count_at), []

    def look():
        n = p.monitor.values()["total_strokes"]
        if not seen or seen[-1] != n:
            seen.append(n)
    p.go(60, look)
    assert seen == list(range(seen[0], seen[0] + len(seen))) and len(seen) >= 24
    ends = p.monitor.values()["stroke_ends"]
    assert len(ends) == 8
    numbers, times = [e[0] for e in ends], [e[1] for e in ends]
    assert numbers == list(range(numbers[0], numbers[0] + 8))
    assert all(b - a == pytest.approx(2.5, abs=0.35) for a, b in zip(times, times[1:]))
    assert all(e[3] == 0.8 for e in ends[:-1])


@BOTH
def test_standstill(pm):
    p = pm()
    p.go(20)
    p.row.rowing = False
    p.go(11)
    v = p.monitor.values()
    assert not any(v[k] for k in ("stroke_rate", "watts", "speed", "instantaneous pace", "drive_time"))
    assert v["total_distance_m"] == pytest.approx(p.row.metres, abs=2)


@BOTH
def test_intervals_add_up(pm):
    """The time and distance start again at 0 with every interval, and a rest doesn't count."""
    p = pm()
    p.go(30)
    first = p.row.metres
    p.row.rowing, p.row.workout_state = False, 3
    p.row.t, p.row.done = 0, 12
    p.go(20)
    assert p.monitor.values()["total_distance_m"] == pytest.approx(first, abs=2)
    p.row.rowing, p.row.workout_state = True, 1
    p.go(30)
    v = p.monitor.values()
    assert v["total_distance_m"] == pytest.approx(first + p.row.metres, abs=3)
    assert v["total_strokes"] == pytest.approx(24, abs=1)


@BOTH
def test_new_workout(pm):
    p = pm()
    p.go(29)                   # in a recovery
    p.row.rowing, p.row.workout_state, p.row.t = False, 0, 0
    p.go(1)
    v = p.monitor.values()
    assert v["total_distance_m"] == v["total_strokes"] == v["elapsedtime"] == v["total_kcal"] == 0
    assert v["force_curve"] == [] and v["stroke_ends"] == ()


@BOTH
def test_joined_in_the_middle(pm):
    p = pm()
    p.row.t = 500.0
    p.go(0.3)
    if pm is Ble:
        assert not p.monitor.values()["totals_known"]           # its stroke count comes with a stroke
    p.go(5)
    v = p.monitor.values()
    assert v["totals_known"] and v["total_strokes"] == pytest.approx(p.row.strokes, abs=1)


@BOTH
def test_training_with_trainer(pm):
    """Saved as a session: every stroke has a curve, for the force curve and the Trainer."""
    p, t = pm(), session.Tracker()
    next_at = [p.clock.now]

    def second():
        if p.clock.now >= next_at[0]:
            next_at[0] += 1
            t.feed(p.monitor.values(), p.clock.now)
    p.row.rowing = False
    p.go(2, second)
    p.row.rowing = True
    p.go(120, second)
    done = t.finish()
    s = done["summary"]
    assert s["distance_m"] == pytest.approx(480, abs=8)
    # the same curve for every stroke here, so it is counted once
    found = trainer.strokes(done["records"])
    assert found and found[0]["len"] == 1.4 and len(found[0]["f"]) == 24
    force = rowing.force_curves(done["records"])
    assert force["best"]["peak"] == pytest.approx(180 * 4.448, rel=0.03)
    assert sum(len(r.get("ends") or ()) for r in done["records"]) == pytest.approx(48, abs=1)


def test_a_pull_cut_off_by_a_new_workout_does_not_count():
    m = monitor.Monitor(Clock())
    m.workout(1)
    m.stroke_phase(2)
    m.workout(0)
    assert not m.stroke_phase(0) and m.values()["total_strokes"] == 0


# --- USB only ---

def test_reader_gives_up_when_unplugged():
    p = Usb()
    p.go(3)
    p.cable.unplugged = True
    with pytest.raises(usbrower.Lost):
        p.go(30)


def test_reader_skips_an_old_answer():
    p = Usb()
    p.cable.out.append(csafe.frame(bytes([0x09, csafe.GET_POWER, 3, 1, 0, 0x58])))
    p.reader.status()
    assert p.monitor.rate == 24


def test_firmware_without_stroke_numbers():
    p = Usb(stats=False)
    p.go(30)
    v = p.monitor.values()
    assert v["total_strokes"] == pytest.approx(12, abs=1)
    assert v["force_curve"] == [] and v["totals_known"]


def test_curve_from_before_is_thrown_away():
    p = Usb()
    p.cable.points = [99] * 40
    p.reader.begin()
    assert p.cable.points == []


# --- Bluetooth only ---

def test_curve_with_a_lost_part():
    m = monitor.Monitor(Clock())
    m.curve = mock.Mock()
    d = blerower.Decoder(m)
    d.message(blerower.CURVE, bytes([0x21, 0, 5, 0]))              # its second part never came
    d.message(blerower.CURVE, bytes([0x21, 0, 7, 0]))
    d.message(blerower.CURVE, bytes([0x21, 1, 8, 0]))
    m.curve.assert_called_once_with([7, 8])


def test_short_message_is_not_understood():
    d = blerower.Decoder(monitor.Monitor(Clock()))
    assert not d.message(blerower.GENERAL, b"\x01\x02")


@pytest.mark.parametrize("machine, rower", [(0, True), (5, True), (8, True), (224, True), (128, False), (192, False),
                                            (194, False), (226, False)])
def test_bikes_and_skis_are_let_go(machine, rower):
    p = Ble()
    p.machine = machine
    p.go(0.1)
    assert p.rower.not_usable.called != rower


@pytest.mark.parametrize("name, uuids, yes", [("PM5 430000000", [], True), ("PM5 430000000 Row", [FTMS], False),
                                              ("PM5 430000000 Row", [BASE_SERVICE_UUID], True),
                                              ("My rower", [ROWING_SERVICE_UUID], True), ("My tablet", [FTMS], False),
                                              (None, [], False)])
def test_is_pm5(name, uuids, yes):
    assert is_pm5(name, uuids) == yes


def test_connecting_switches_the_messages_on():
    log = []
    chars = [fakes.Characteristic(u, log) for u in blerower.READ + (blerower.SAMPLE_RATE,)]
    pm5 = blerower.PM5(ADDRESS, None)
    pm5.services = [types.SimpleNamespace(uuid=ROWING_SERVICE_UUID, characteristics=chars)]
    pm5.services_resolved()
    assert pm5.ready() and len(log) == 7
    got = mock.Mock()
    pm5.register_callback(got)
    pm5.characteristic_value_updated(chars[0], [1, 2])
    got.assert_called_once_with(pm5, blerower.GENERAL, b"\x01\x02")


def test_a_device_without_the_service_is_let_go():
    pm5 = blerower.PM5(ADDRESS, None)
    pm5.services, pm5.disconnect = [], mock.Mock()
    pm5.services_resolved()
    assert not pm5.ready() and pm5.connection_lost() and not pm5.link_up()
    assert ADDRESS.lower() in blerower._not_usable


def test_scan_tells_them_apart():
    assert scan.classify("PM5 430000000", [], {}) == "pmble"
    assert scan.classify("PM5 430000000", [BASE_SERVICE_UUID], {}) == "pmble"
    assert scan.classify("PM5 430000000 Row", [FTMS], {}) == "ftms"
    assert scan.classify("SmartRow", [], {}) == "sr"


def test_search_takes_the_pm5(monkeypatch):
    monkeypatch.setattr(blerower.ftmsreader, "_device_property",
                        lambda device, name, default=None: device.props.get(name, default))
    monkeypatch.setattr(blerower.ftmsreader, "_local_addresses", lambda: set())
    m = blerower.PM5Manager(adapter_name="hci0")
    m.device_discovered(fakes.Found("My tablet", [FTMS], address="aa:bb:cc:00:00:01"))
    m.device_discovered(fakes.Found("PM5 430000000", address="aa:bb:cc:00:00:02", rssi=None))
    assert not m.found
    blerower._not_usable["aa:bb:cc:00:00:03"] = blerower.time.monotonic()
    m.device_discovered(fakes.Found("PM5 430000001", address="aa:bb:cc:00:00:03"))
    assert not m.found
    m.device_discovered(fakes.Found("PM5 430000002", address="aa:bb:cc:00:00:04"))
    assert m.found == "aa:bb:cc:00:00:04"


# --- the rest of PiRowFlo ---

def test_programs_exist_for_every_choice():
    from adapters.screen import settings
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
    with open(os.path.join(root, "services", "supervisord.conf.orig")) as f:
        programs = dict(re.findall(r"\[program:(\S+)\][^\[]*?waterrowerthreads\.py -i (\S+)", f.read()))
    for kind, prefix in settings.PROGRAM_PREFIX.items():
        found = [p for p, k in programs.items() if p.startswith(prefix + "_") and k == kind]
        assert len(found) == (1 if kind == "fec" else 3), kind


def test_saved_devices_and_rower_ids():
    usb = devices.make_device("pmusb", "USB")
    ble = devices.make_device("pmble", ADDRESS, name="PM5 430000000")
    assert usb["id"] == maintenance.rower_id("pmusb") == "pmusb"
    assert ble["id"] == maintenance.rower_id("pmble", ADDRESS, "PM5 430000000", False) == "pmble-aabbcc000005"
    assert maintenance.valid_id(ble["id"]) and maintenance.suggest_type("pmble") == "air"
