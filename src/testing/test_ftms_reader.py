"""Finding FTMS rowers by name and starting silent ones (adapters/ftms/ftmsreader.py)."""

import importlib
import os
import sys
import types
from unittest import mock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from adapters import devices  # noqa: E402
from adapters.ftms.rowernames import is_known_rower, is_pulley_name  # noqa: E402

ADDRESS = "aa:bb:cc:00:00:01"


class FakeDevice:
    def __init__(self, mac_address, manager):
        self.mac_address, self.services = mac_address, []

    def services_resolved(self):
        pass

    def characteristic_value_updated(self, characteristic, value):
        pass


class FakeManager:
    def __init__(self, adapter_name=None):
        self.calls = []

    def start_discovery(self, service_uuids=()):
        self.calls.append(("start", list(service_uuids)))

    def stop_discovery(self):
        self.calls.append(("stop",))

    def stop(self):
        self.calls.append(("quit",))


class Characteristic:
    def __init__(self, uuid, log):
        self.uuid, self.log = uuid, log

    def enable_notifications(self):
        self.log.append((self.uuid[4:8], "notify"))

    def write_value(self, value):
        self.log.append((self.uuid[4:8], bytes(value)))


class Found:
    """A device as the discovery reports it."""

    def __init__(self, name, uuids=(), address=ADDRESS, rssi=-60, service_data=None):
        self.mac_address, self.name = address, name
        self.props = {"UUIDs": list(uuids), "RSSI": rssi, "ServiceData": service_data or {}}
        self._properties = self

    def alias(self):
        return self.name

    def Get(self, _interface, name):
        if self.props.get(name) is None:
            raise DBusException()
        return self.props[name]


class DBusException(Exception):
    pass


@pytest.fixture
def reader(monkeypatch):
    gatt = types.ModuleType("gatt")
    gatt.Device, gatt.DeviceManager = FakeDevice, FakeManager
    dbus = types.ModuleType("dbus")
    dbus.exceptions = types.SimpleNamespace(DBusException=DBusException)
    monkeypatch.delenv("PIROWFLO_FTMS_DEVICE", raising=False)
    monkeypatch.delenv("PIROWFLO_FTMS_SERVICE", raising=False)
    monkeypatch.setattr(devices, "load", lambda path=None: devices.empty())
    name = "adapters.ftms.ftmsreader"
    with mock.patch.dict(sys.modules, {"gatt": gatt, "dbus": dbus}):
        sys.modules.pop(name, None)
        module = importlib.import_module(name)
    module._local_addresses = lambda: set()
    module.connstatus = mock.Mock()
    module.time = types.SimpleNamespace(monotonic=lambda: module.now)
    module.now = 100.0
    return module


def connected(reader, *uuids, service=None):
    rower = reader.FTMSRower(ADDRESS, None)
    log = []
    chars = [Characteristic(u, log) for u in uuids]
    rower.services = [types.SimpleNamespace(uuid=service or reader.FTMS_SERVICE_UUID, characteristics=chars)]
    rower.services_resolved()
    return rower, chars, log


def run_for(reader, rower, seconds):
    for _ in range(int(seconds * 10)):
        reader.now += 0.1
        rower.start_if_silent()


def test_known_names():
    for name in ("SR500", "sr550 - 1a2b", "CSC900-00FF", "XEBEX", "Xebex Rower", "PM5 430000000 Row", "ROWER 12",
                 "MRK-R06-0001", "S4 Comms 01"):
        assert is_known_rower(name), name
    for name in ("", None, "SmartRow", "SR500X", "SR500 - 1A2", "PM5 430000000 Bike", "ROWERS", "My tablet",
                 "PiRowFlo"):
        assert not is_known_rower(name), name


def test_smartrow_pulley_and_handle(monkeypatch):
    for name in ("SmartRow", "SmartRow 4821"):
        assert is_pulley_name(name) and not is_known_rower(name)
    for name in ("SmartRowFTMS 01", "SmartRower", "AA-BB-CC-DD-EE-01", None):
        assert not is_pulley_name(name)
    # the search for a pulley passes the handle by, whichever of the two is heard first
    gatt = types.ModuleType("gatt")
    gatt.Device, gatt.DeviceManager = FakeDevice, FakeManager
    monkeypatch.setattr(devices, "load", lambda path=None: devices.empty())
    name = "adapters.smartrow.smartrowreader"
    before = sys.modules.pop(name, None)
    with mock.patch.dict(sys.modules, {"gatt": gatt}):
        reader = importlib.import_module(name)
    sys.modules.pop(name, None)
    if before:
        sys.modules[name] = before
    reader.connstatus = mock.Mock()
    m = reader.SmartRowManager()
    m.device_discovered(Found("SmartRowFTMS 01", address="aa:bb:cc:00:00:02"))
    assert not m.discovered
    m.device_discovered(Found("SmartRow 4821"))
    assert m.discovered and m.smartrowmac == ADDRESS


def test_name_only_counts_after_the_service_search(reader):
    m = reader.FTMSRowerManager()
    m.device_discovered(Found("SR500"))
    reader.now += reader.NAME_SEARCH_AFTER_S - 1
    assert m.check_fallback() and not m.found and m.calls == []
    reader.now += 1
    assert m.check_fallback() and m.calls == [("stop",), ("start", [])]
    m.device_discovered(Found("My tablet", address="aa:bb:cc:00:00:02"))
    m.device_discovered(Found("SR500", rssi=None))   # only known from earlier
    assert not m.found
    m.device_discovered(Found("SR500"))
    assert m.found == ADDRESS


def test_search_is_restarted_after_an_error(reader):
    m = reader.FTMSRowerManager()
    m.start_discovery = mock.Mock(side_effect=[RuntimeError("busy"), None])
    reader.now += reader.NAME_SEARCH_AFTER_S
    assert m.check_fallback() and not m.by_name
    reader.now += reader.NAME_SEARCH_AFTER_S
    assert m.check_fallback() and m.by_name


def test_announced_rower_is_taken_at_once(reader):
    m = reader.FTMSRowerManager()
    m.device_discovered(Found("Anything", [reader.FTMS_SERVICE_UUID]))
    assert m.found == ADDRESS and not reader._found_by_name


def test_pinned_address_needs_no_known_name(reader, monkeypatch):
    monkeypatch.setenv("PIROWFLO_FTMS_DEVICE", ADDRESS.upper())
    m = reader.FTMSRowerManager()
    m.by_name = True
    m.device_discovered(Found("XEBEX", address="aa:bb:cc:00:00:02"))
    assert not m.found
    m.device_discovered(Found("Unknown brand"))
    assert m.found == ADDRESS


def test_device_without_rower_data_is_left_alone_for_a_while(reader):
    m = reader.FTMSRowerManager()
    m.by_name = True
    m.device_discovered(Found("SR500"))
    rower, _chars, _log = connected(reader, "00002acd-0000-1000-8000-00805f9b34fb")   # treadmill data
    assert rower.connection_lost() and not rower.ready()
    m = reader.FTMSRowerManager()
    m.by_name = True
    # after connecting BlueZ knows its services, so it now looks like an FTMS device
    treadmill = Found("SR500", [reader.FTMS_SERVICE_UUID])
    m.device_discovered(treadmill)
    assert not m.found
    reader.now += reader.NO_ROWER_S
    m.device_discovered(treadmill)
    assert m.found == ADDRESS


def test_silent_rower_gets_the_start_command_once(reader):
    rower, _chars, log = connected(reader, reader.ROWER_DATA_UUID, reader.CONTROL_POINT_UUID)
    run_for(reader, rower, reader.START_AFTER_S - 0.5)
    assert log == [("2ad1", "notify")]
    run_for(reader, rower, 60)
    assert log[1:] == [("2ad9", "notify"), ("2ad9", b"\x00"), ("2ad9", b"\x07")]


def test_rower_that_sends_data_is_not_written_to(reader):
    rower, chars, log = connected(reader, reader.ROWER_DATA_UUID, reader.CONTROL_POINT_UUID)
    rower.characteristic_value_updated(chars[0], bytes(10))   # zeros count: it is not silent
    run_for(reader, rower, 60)
    assert log == [("2ad1", "notify")]


def test_start_command_stops_when_data_comes(reader):
    rower, chars, log = connected(reader, reader.ROWER_DATA_UUID, reader.CONTROL_POINT_UUID)
    run_for(reader, rower, reader.START_AFTER_S + 0.5)
    rower.characteristic_value_updated(chars[0], bytes(10))
    run_for(reader, rower, 60)
    assert log[1:] == [("2ad9", "notify")]


def test_silent_rower_without_control_point(reader):
    rower, _chars, log = connected(reader, reader.ROWER_DATA_UUID)
    run_for(reader, rower, 60)
    assert log == [("2ad1", "notify")] and rower.ready()
