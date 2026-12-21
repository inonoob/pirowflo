"""Tests for the LED add-on (adapters/leds/): packets, looks and the send loop, without Bluetooth.

Run with: python src/testing/test_leds.py (or pytest).
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from adapters import connstatus, workout  # noqa: E402
from adapters.leds import controller, effects, protocol  # noqa: E402

ATHLETE = {"id": "a1", "name": "Test", "max_hr": 200, "hr_zones": None, "ftp": 200, "hr_strap": None}
NO_ZONES = {"id": "guest", "name": "Guest", "max_hr": None, "hr_zones": None, "ftp": None, "hr_strap": None}


def test_state_packet_layout():
    p = protocol.state(protocol.SOLID, (255, 140, 0), 150, stroke=257, spm=24, period_ms=4000)
    assert len(p) == 15
    assert p[0] == 0x01 and p[1] == protocol.SOLID and tuple(p[2:5]) == (255, 140, 0) and p[5] == 150
    assert p[6] == 1                       # stroke counter wraps at 256
    assert tuple(p[7:10]) == (0, 0, 0)     # pulse with the colour itself
    assert int.from_bytes(p[10:12], "little") == 240
    assert int.from_bytes(p[12:14], "little") == 4000
    assert protocol.event(protocol.EV_RELEASE) == b"\x02\x10"


def test_values_are_clamped():
    p = protocol.state(protocol.SOLID, (300, -5, 12.6), 999)
    assert tuple(p[2:6]) == (255, 0, 13, 255)


def test_heart_rate_zones():
    # max 200: zone 1 from 100, 2 from 120, 3 from 150, 4 from 170, 5 from 190
    assert effects.hr_zone(ATHLETE, 90) == 0
    assert effects.hr_zone(ATHLETE, 100) == 1
    assert effects.hr_zone(ATHLETE, 155) == 3
    assert effects.hr_zone(ATHLETE, 195) == 5
    assert effects.hr_zone(ATHLETE, 230) == 5
    assert effects.hr_zone(ATHLETE, 0) is None
    assert effects.hr_zone(NO_ZONES, 150) is None


def test_power_zones():
    # FTP 200: zone 1 up to 98 W, 2 up to 136 W ... 7 above 270 W
    assert effects.power_zone(ATHLETE, 90) == 1
    assert effects.power_zone(ATHLETE, 120) == 2
    assert effects.power_zone(ATHLETE, 400) == 7
    assert effects.power_zone(NO_ZONES, 120) is None


def test_ready_look_when_no_session():
    look = effects.Look({"brightness": "low"})
    p = look.packet(None, ATHLETE, workout.IDLE, 0)
    assert p[1] == protocol.BREATH and tuple(p[2:5]) == effects.READY and p[5] == effects.BRIGHTNESS["low"]
    p = look.packet({"heart_rate": 150}, ATHLETE, workout.ENDED, 0)
    assert p[1] == protocol.BREATH


def test_rowing_colour_heart_rate_then_power_then_steady():
    look = effects.Look({})
    p = look.packet({"heart_rate": 175, "watts": 120, "total_strokes": 33}, ATHLETE, workout.ACTIVE, 0)
    assert p[1] == protocol.SOLID and tuple(p[2:5]) == effects.HR_COLOURS[4] and p[6] == 33
    p = look.packet({"heart_rate": 0, "watts": 120, "total_strokes": 34}, ATHLETE, workout.ACTIVE, 1)
    assert tuple(p[2:5]) == effects.POWER_COLOURS[1]   # average of 120 W: zone 2
    p = look.packet({"heart_rate": 150, "watts": 120}, NO_ZONES, workout.ACTIVE, 2)
    assert tuple(p[2:5]) == effects.STEADY


def test_power_zone_follows_a_10_s_average():
    look = effects.Look({})
    rgb = lambda w, t: tuple(look.packet({"watts": w}, ATHLETE, workout.ACTIVE, t)[2:5])
    assert rgb(120, 0) == effects.POWER_COLOURS[1]
    assert rgb(400, 1) == effects.POWER_COLOURS[5]     # one hard stroke: average 260 W, zone 6
    assert rgb(400, 20) == effects.POWER_COLOURS[6]    # 10 s later only hard strokes count


def test_colour_modes_and_own_colour():
    v = {"heart_rate": 175, "watts": 120}
    look = effects.Look({"colour": "power", "own_colour": "#ff8800"})
    assert tuple(look.packet(v, ATHLETE, workout.ACTIVE, 0)[2:5]) == effects.POWER_COLOURS[1]
    assert tuple(look.packet(v, NO_ZONES, workout.ACTIVE, 1)[2:5]) == (255, 136, 0)
    look = effects.Look({"colour": "own", "own_colour": "#ff8800"})
    assert tuple(look.packet(v, ATHLETE, workout.ACTIVE, 0)[2:5]) == (255, 136, 0)


def test_waiting_looks():
    p = effects.Look({"waiting": "steady", "waiting_colour": "#102030"}).packet(None, ATHLETE, workout.IDLE, 0)
    assert p[1] == protocol.SOLID and tuple(p[2:5]) == (16, 32, 48)
    p = effects.Look({"waiting": "off"}).packet(None, ATHLETE, workout.IDLE, 0)
    assert p[1] == protocol.OFF


def test_no_sweep_when_turned_off():
    out = controller.LedOutput([], "s4", {"enabled": True, "session_end": False})
    out._workout_changed(workout.ENDED, "end")
    assert out.events.empty()


def test_no_pulse_when_turned_off():
    look = effects.Look({"stroke": "off"})
    p = look.packet({"total_strokes": 33}, ATHLETE, workout.ACTIVE, 0)
    assert p[6] == 0


class FakeDevice:
    def __init__(self, output, ticks):
        self.sent = []
        self.output = output
        self.ticks = ticks

    def connection_lost(self):
        return False

    def link_up(self):
        return True

    def send(self, packet):
        self.sent.append(bytes(packet))
        if len(self.sent) >= self.ticks:
            self.output.stop_event.set()


class Src:
    latest = {"heart_rate": 175, "watts": 120, "total_strokes": 10}


def test_serve_sends_connected_the_look_and_release(monkeypatch):
    monkeypatch.setattr(controller, "TICK_S", 0)
    monkeypatch.setattr(connstatus, "input_live", lambda: True)
    monkeypatch.setattr(workout.current, "state", workout.ACTIVE)
    t = [0.0]

    def clock():
        t[0] += 0.25
        return t[0]

    out = controller.LedOutput([Src()], "s4", {"enabled": True}, clock=clock)
    out.athlete, out.athlete_time = ATHLETE, 1e12
    out.device = FakeDevice(out, 12)
    out._workout_changed(workout.ENDED, "end")
    out._serve()
    sent = out.device.sent
    assert sent[0] == protocol.event(protocol.EV_CONNECTED)
    assert sent[1] == protocol.event(protocol.EV_SESSION_END)
    looks = [p for p in sent if p[0] == 0x01]
    assert looks and all(p[1] == protocol.SOLID for p in looks)
    # unchanged look: resent once a second (every 4th tick), not on every tick
    assert len(looks) <= t[0] + 1 and t[0] >= 4
    assert sent[-1] == protocol.event(protocol.EV_RELEASE)


def test_finder_follows_the_saved_controller():
    import types
    from adapters import devices
    fake = types.SimpleNamespace(DeviceManager=type("DM", (), {"__init__": lambda self, **kw: None,
                                                                "stop": lambda self: None}))
    Finder = controller._make_manager_class(fake)
    data = devices.empty()
    data["modes"]["leds"] = "manual"
    data["saved"].append(dict(devices.make_device("led", "AA:BB:CC:00:00:01"), default=True))
    finder = Finder(adapter_name="hci0", chooser=devices.RowerChooser("led", devices._clean(data)))

    class Props:
        def Get(self, iface, name):
            return [protocol.SERVICE_UUID]

    def dev(address):
        return types.SimpleNamespace(_properties=Props(), alias=lambda: "LED", mac_address=address)
    finder.device_discovered(dev("AA:BB:CC:00:00:02"))
    assert finder.found is None
    finder.device_discovered(dev("AA:BB:CC:00:00:01"))
    assert finder.found == ("AA:BB:CC:00:00:01", "LED")


def test_add_on_off_starts_nothing():
    assert controller.start([], "s4", {"enabled": False}) is None


if __name__ == "__main__":
    import pytest
    sys.exit(pytest.main([__file__, "-q"]))


def test_leds_tab_changes_apply_without_a_restart(tmp_path, monkeypatch):
    from adapters import addons, workout
    from adapters.leds import controller, protocol
    path = str(tmp_path / "addons.json")
    monkeypatch.setattr(addons, "ADDONS_FILE", path)
    addons.set_leds({"enabled": True, "waiting_colour": "#8c00ff"}, path=path)
    out = controller.LedOutput([], "s4", addons.leds(path))
    monkeypatch.setattr(out, "current_athlete", lambda now: None)
    assert workout.current.state != workout.ACTIVE
    assert out.packet(100)[2:5] == bytes([0x8c, 0, 0xff])
    addons.set_leds({"waiting_colour": "#00c83c"}, path=path)
    import os
    os.utime(path, (1, 1))   # a new mtime, also on file systems with coarse timestamps
    assert out.packet(102)[2:5] == bytes([0, 0xc8, 0x3c])
    assert protocol.BREATH == out.packet(104)[1]


def test_strong_pulse_blends_towards_white():
    from adapters import workout
    from adapters.leds import effects
    values = {"heart_rate": 0, "watts": 0, "total_strokes": 7}
    soft = effects.Look({"colour": "own"}).packet(values, None, workout.ACTIVE, 0)
    strong = effects.Look({"colour": "own", "stroke": "strong"}).packet(values, None, workout.ACTIVE, 0)
    assert soft[7:10] == bytes(3) and strong[7:10] == bytes([255, 255, 255]) and strong[6] == 7


def test_stroke_rhythm_sends_the_target_rate_and_no_pulse():
    import struct
    from adapters import workout
    from adapters.leds import effects
    values = {"heart_rate": 0, "watts": 0, "total_strokes": 7}
    p = effects.Look({"colour": "own", "stroke": "rhythm", "rhythm_spm": 26}).packet(values, None, workout.ACTIVE, 0)
    assert p[6] == 0 and struct.unpack("<HH", p[10:14]) == (260, 20)   # 1:2 by default
    p = effects.Look({"colour": "own", "stroke": "rhythm", "rhythm_ratio": 30}).packet(values, None, workout.ACTIVE, 0)
    assert struct.unpack("<H", p[12:14])[0] == 30
    p = effects.Look({"colour": "own", "stroke": "pulse", "rhythm_spm": 26}).packet(values, None, workout.ACTIVE, 0)
    assert struct.unpack("<H", p[10:12])[0] == 0
