"""Heart rate straps over Bluetooth (hrstrap.py), with a stand-in for the gatt library."""

import json
import os
import queue
import sys
import threading
import time
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from adapters import athletes, btadapters, connstatus, devices, hrstrap, scan, workout  # noqa: E402

ONE, TWO, WATCH = "AA:BB:CC:00:00:01", "AA:BB:CC:00:00:02", "5A:00:00:00:00:03"
FTMS = "00001826-0000-1000-8000-00805f9b34fb"


def props(address=ONE, name="Strap one", uuids=(hrstrap.SERVICE_UUID,), kind="public", **more):
    return dict({"Address": address, "Name": name, "UUIDs": list(uuids), "AddressType": kind, "RSSI": -60}, **more)


@pytest.fixture
def pi(tmp_path, monkeypatch):
    monkeypatch.setattr(devices, "DEVICES_FILE", str(tmp_path / "devices.json"))
    monkeypatch.setattr(connstatus, "_ble_hr", dict(connstatus._ble_hr))
    monkeypatch.setattr(connstatus, "_ant", dict(connstatus._ant, hr_time=None, hr_number=None))
    monkeypatch.setattr(connstatus, "_hr", {"source": None, "choice": "auto"})
    monkeypatch.setattr(connstatus, "_input", dict(connstatus._input, state="connected"))
    monkeypatch.setattr(workout.current, "state", None)
    return tmp_path


def test_the_heart_rate_in_a_message():
    assert hrstrap.parse([0x00, 72]) == 72
    assert hrstrap.parse([0x01, 140, 0]) == 140
    assert hrstrap.parse([0x16, 140, 0x10, 0x02]) == 140       # worn, with the time between two beats
    assert hrstrap.parse([0x04, 140]) == 0                     # not worn
    assert hrstrap.parse([]) == hrstrap.parse([0]) == hrstrap.parse([1, 90]) == 0


def test_which_strap_is_looked_for(pi):
    assert hrstrap.plan() == (True, None)                      # none saved: the first one found
    devices.add_chosen("hr", ant_number=12345)
    assert hrstrap.plan() == (False, None) and devices.hr_plan() == ("manual", 12345)
    data = devices.add_chosen("hr", ONE, name="Strap one")
    strap = data["saved"][1]
    assert (strap["id"], strap["match"]) == ("hr-aabbcc000001", "address")
    assert hrstrap.plan() == (True, strap) and devices.hr_plan() == ("manual", None)      # not over ANT+
    devices.choose("hr", None)
    assert hrstrap.plan() == (True, None) and devices.hr_plan() == ("auto", 0)
    devices.set_hr_source("rower")
    assert hrstrap.plan() == (False, None)
    assert devices.load() == json.loads(json.dumps(devices.load()))


def test_only_a_strap_is_taken():
    assert hrstrap.wanted(props()) == (ONE, "Strap one", False)
    assert hrstrap.wanted(props(WATCH, "Watch", kind="random")) == (WATCH, "Watch", True)
    assert hrstrap.wanted(props(name="PiRowFlo")) is None
    assert hrstrap.wanted(props(uuids=(hrstrap.SERVICE_UUID, FTMS))) is None          # a machine with its own strap
    assert hrstrap.wanted({k: v for k, v in props().items() if k != "RSSI"}) is None  # known from before
    chosen = devices.make_device("hr", TWO, name="Strap two")
    assert hrstrap.wanted(props(), chosen) is None and hrstrap.wanted(props(TWO), chosen)
    # a watch has another address each time
    watch = devices.make_device("hr", "5A:00:00:00:00:09", name="Watch", match="name")
    assert watch["id"] == "hr-name-watch" and hrstrap.wanted(props(WATCH, "Watch", kind="random"), watch)


def fake_gatt(log, seen):
    class Manager:
        def __init__(self, adapter_name):
            self.quit = threading.Event()

        def start_discovery(self, service_uuids=()):
            log.append("search")

        def stop_discovery(self):
            pass

        def run(self):
            for p in list(seen):
                device = types.SimpleNamespace(_properties=types.SimpleNamespace(GetAll=lambda iface, p=p: p))
                if hasattr(self, "device_discovered"):
                    self.device_discovered(device)
            self.quit.wait(5)

        def stop(self):
            self.quit.set()

    class Device:
        def __init__(self, mac_address, manager):
            self.mac_address, self.services = mac_address, []

        def connect(self):
            log.append("connect " + self.mac_address)
            c = types.SimpleNamespace(uuid=hrstrap.MEASUREMENT_UUID, enable_notifications=lambda: log.append("notify"))
            self.services = [types.SimpleNamespace(uuid=hrstrap.SERVICE_UUID, characteristics=[c])]
            self.services_resolved()
            self.characteristic_value_updated(c, bytes([0, 88]))

        def disconnect(self):
            log.append("disconnect")
            self.disconnect_succeeded()

        def services_resolved(self):
            pass

        def disconnect_succeeded(self):
            pass

        def connect_failed(self, error):
            pass

    return types.SimpleNamespace(Device=Device, DeviceManager=Manager)


def until(condition):
    end = time.time() + 5
    while not condition() and time.time() < end:
        time.sleep(0.02)
    assert condition()


@pytest.fixture
def radio(pi, monkeypatch):
    log, seen = [], [props()]
    monkeypatch.setattr(hrstrap, "_gatt", lambda gatt=fake_gatt(log, seen): gatt)
    monkeypatch.setattr(btadapters, "hr_adapter", lambda: "hci1")
    monkeypatch.setattr(btadapters, "rower_adapter", lambda interface: "hci1" if interface == "ftms" else None)
    monkeypatch.setattr(btadapters, "power_on", lambda name: None)
    monkeypatch.setattr(hrstrap, "RETRY_S", 0.05)
    return types.SimpleNamespace(log=log, seen=seen)


def test_connects_and_hands_over_the_heart_rate(radio):
    q = queue.Queue()
    strap = hrstrap.start(q, "s4")
    until(lambda: not q.empty())
    assert q.get() == "hr 88"
    until(connstatus.ble_strap_used)
    assert connstatus.strap_key() == "hr-aabbcc000001"
    shown = connstatus.snapshot("s4", False, False)["hr"]
    assert shown["strap"]["state"] == "connected" and shown["beat"] and json.dumps(shown)
    strap.device.disconnect()                                  # e.g. out of range: the same one again
    radio.seen[:] = [props(TWO, "Strap two"), props()]
    until(lambda: radio.log.count("connect " + ONE) == 2)
    assert "connect " + TWO not in radio.log
    strap.stop()
    assert not strap.is_alive() and radio.log[-1] == "disconnect"
    assert connstatus.snapshot("s4", False, False)["hr"]["strap"]["state"] == "off"


def test_the_rower_comes_first(radio):
    connstatus._input["state"] = "searching"
    strap = hrstrap.start(queue.Queue(), "ftms")
    time.sleep(0.3)
    assert radio.log == []
    connstatus._input["state"] = "connected"
    until(lambda: "notify" in radio.log)
    strap.stop()


def test_the_first_one_found_leaves_a_heart_rate_or_a_row_alone(radio):
    strap = hrstrap.BleStrap(queue.Queue(), "s4")
    assert strap.not_now(False) is None
    workout.current.state = workout.ACTIVE
    assert strap.not_now(False) == "rowing"
    workout.current.state = None
    connstatus.ant_heard(hr=True)
    assert strap.not_now(False)
    assert hrstrap.BleStrap(queue.Queue(), "s4", devices.make_device("hr", ONE)).not_now(False) is None


def test_remembered_and_picks_its_athlete(pi):
    from adapters.trainings import recorder
    path = str(pi / "athletes.json")
    athletes.add({"name": "Kim", "hr_strap": 20202, "hr_strap_bt": "hr-aabbcc000001"}, path)
    athletes.add({"name": "Alex", "hr_strap": 12345}, path)
    with pytest.raises(ValueError):
        athletes.add({"name": "Sam", "hr_strap_bt": "hr-aabbcc000001"}, path)
    with pytest.raises(ValueError):
        athletes.add({"name": "Sam", "hr_strap_bt": "../x"}, path)
    connstatus.ble_strap(state="connected", id="hr-aabbcc000001", address=ONE, name="Strap one", changing=False)
    connstatus.ble_beat()
    rec = recorder.Recorder([], "s4", [], athletes_path=path)
    rec.follow_strap()
    assert athletes.picked(path)["name"] == "Kim"
    athletes.set_current("a2", path)
    athletes.StrapFollower(path).follow(20202)              # the same strap over ANT+
    assert athletes.picked(path)["name"] == "Kim"
    old = athletes._clean({"athletes": [{"id": "a1", "name": "Kim", "hr_strap": "hr-aabbcc000001"}]})["athletes"][0]
    assert (old["hr_strap"], old["hr_strap_bt"]) == (None, "hr-aabbcc000001")
    rec.remember_devices()
    assert [(d["id"], d["default"]) for d in devices.load()["saved"]] == [("hr-aabbcc000001", True)]


def test_scan_finds_both_kinds(pi):
    assert scan.classify("Strap one", [hrstrap.SERVICE_UUID], {}) == "hr"
    assert scan.classify("PiRowFlo", [hrstrap.SERVICE_UUID], {}) is None
    heard = []
    ant = {"kind": "hr", "ant_number": 12345, "rssi": -70}
    ble = {"kind": "hr", "address": ONE, "rssi": -50}

    def finds(found):
        def run(stop, heard):
            heard([found])
            return [found]
        return run

    def fails(stop, heard):
        raise RuntimeError("no stick")
    assert scan.scan_straps(heard=heard.append, ant=finds(ant), bluetooth=finds(ble)) == [ble, ant]
    assert heard[-1] == [ble, ant]
    assert scan.scan_straps(ant=fails, bluetooth=finds(ble)) == [ble]          # works without the ANT+ stick
    with pytest.raises(RuntimeError):
        scan.scan_straps(ant=fails, bluetooth=fails)
