"""Tests for adapters/btadapters.py: switching an adapter on and a failing search.

Run with: python src/testing/test_btadapters.py (or pytest).
"""

import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from adapters import btadapters  # noqa: E402


_REAL_DBUS = sys.modules.get("dbus")


_SYSFS, _RUN, _SLEEP = btadapters.SYSFS_BLUETOOTH, btadapters.subprocess.run, btadapters.time.sleep


def teardown_function(function):
    btadapters.SYSFS_BLUETOOTH = _SYSFS
    btadapters.subprocess.run = _RUN
    btadapters.time.sleep = _SLEEP
    if _REAL_DBUS is None:
        sys.modules.pop("dbus", None)
    else:
        sys.modules["dbus"] = _REAL_DBUS


class DBusException(Exception):
    pass


def fake_dbus(powered, refuse=False):
    """A dbus module whose adapter is off/on, and refuses to switch on if asked."""
    state = {"powered": powered, "sets": 0}

    class Props:
        def Get(self, iface, name):
            return state["powered"]

        def Set(self, iface, name, value):
            state["sets"] += 1
            if refuse:
                raise DBusException("org.bluez.Error.Failed: Failed")
            state["powered"] = bool(value)

    mod = types.ModuleType("dbus")
    mod.SystemBus = lambda: types.SimpleNamespace(get_object=lambda *a: object())
    mod.Interface = lambda obj, iface: Props()
    mod.Boolean = bool
    mod.exceptions = types.SimpleNamespace(DBusException=DBusException)
    sys.modules["dbus"] = mod
    return state


def test_power_on_leaves_a_powered_adapter_alone():
    state = fake_dbus(powered=True)
    btadapters.power_on("hci1")
    assert state["sets"] == 0


def test_power_on_switches_an_off_adapter_on():
    state = fake_dbus(powered=False)
    btadapters.power_on("hci1")
    assert state["powered"] and state["sets"] == 1


def test_power_on_raises_a_clear_error_when_refused():
    fake_dbus(powered=False, refuse=True)
    try:
        btadapters.power_on("hci1")
    except btadapters.AdapterError as e:
        assert "hci1" in str(e) and "rfkill" in str(e)
    else:
        raise AssertionError("no AdapterError")


def fake_sysfs(tmp_path, soft, hard="0"):
    rfkill = tmp_path / "hci1" / "rfkill3"
    rfkill.mkdir(parents=True)
    (rfkill / "soft").write_text(soft + "\n")
    (rfkill / "hard").write_text(hard + "\n")
    btadapters.SYSFS_BLUETOOTH = str(tmp_path)


def fake_run(calls, fail=False):
    def run(cmd, **kwargs):
        calls.append(cmd)
        if fail:
            raise btadapters.subprocess.CalledProcessError(1, cmd)
    btadapters.subprocess.run = run


def test_unblock_leaves_an_unblocked_adapter_alone(tmp_path):
    fake_sysfs(tmp_path, soft="0")
    calls = []
    fake_run(calls)
    btadapters.unblock("hci1")
    assert calls == []


def test_unblock_lifts_a_soft_block(tmp_path):
    fake_sysfs(tmp_path, soft="1")
    calls = []
    fake_run(calls)
    btadapters.time.sleep = lambda s: None
    btadapters.unblock("hci1")
    assert calls[0][1:] == ["unblock", "3"]


def test_unblock_falls_back_to_sudo(tmp_path):
    """The rower programs run as the user; plain rfkill is refused there without access to
    /dev/rfkill, so it tries sudo without a password next."""
    fake_sysfs(tmp_path, soft="1")
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        if cmd[0] != "sudo":
            raise btadapters.subprocess.CalledProcessError(1, cmd)
    btadapters.subprocess.run = run
    btadapters.time.sleep = lambda s: None
    btadapters.unblock("hci1")
    assert calls[1][:2] == ["sudo", "-n"] and calls[1][-2:] == ["unblock", "3"]


def test_unblock_says_how_when_it_cannot(tmp_path):
    fake_sysfs(tmp_path, soft="1")
    fake_run([], fail=True)
    try:
        btadapters.unblock("hci1")
    except btadapters.AdapterError as e:
        assert "sudo rfkill unblock bluetooth" in str(e)
    else:
        raise AssertionError("no AdapterError")


def test_hard_block_is_reported(tmp_path):
    fake_sysfs(tmp_path, soft="0", hard="1")
    try:
        btadapters.unblock("hci1")
    except btadapters.AdapterError as e:
        assert "hard blocked" in str(e)
    else:
        raise AssertionError("no AdapterError")


def fake_radios(tmp_path, radios):
    """radios: {"hci0": "serial0", "hci1": "usb1/1-1.4", ...} -> /sys/class/bluetooth links."""
    sysfs = tmp_path / "class"
    sysfs.mkdir()
    for name, where in radios.items():
        device = tmp_path / "devices" / where / "bluetooth" / name
        device.mkdir(parents=True)
        (sysfs / name).symlink_to(device)
    btadapters.SYSFS_BLUETOOTH = str(sysfs)
    for variable in ("PIROWFLO_BLE_ADAPTER", "PIROWFLO_FTMS_ADAPTER", "PIROWFLO_SMARTROW_ADAPTER",
                     "PIROWFLO_LED_ADAPTER"):
        os.environ.pop(variable, None)


def jobs():
    """(BLE server, FTMS rower, SmartRow, LED controller)"""
    return (btadapters.server_adapter(), btadapters.ftms_adapter(), btadapters.smartrow_adapter(),
            btadapters.leds_adapter())


def test_one_radio_does_everything(tmp_path):
    fake_radios(tmp_path, {"hci0": "serial0"})
    assert jobs() == ("hci0", "hci0", "hci0", "hci0")


def test_built_in_serves_and_one_dongle_rows(tmp_path):
    fake_radios(tmp_path, {"hci0": "serial0", "hci1": "usb1/1-1.4"})
    # the LEDs share the dongle with the rower
    assert jobs() == ("hci0", "hci1", "hci1", "hci1")


def test_two_dongles_do_the_rowing_and_leave_the_built_in_free(tmp_path):
    fake_radios(tmp_path, {"hci0": "serial0", "hci1": "usb1/1-1.4", "hci2": "usb1/1-1.1"})
    # ordered by USB port, not by hci number: port 1.1 serves, port 1.4 rows
    assert jobs()[:3] == ("hci2", "hci1", "hci1")


def test_with_the_led_add_on_the_built_in_serves_and_a_dongle_does_the_leds(tmp_path, monkeypatch):
    monkeypatch.setattr(btadapters, "_leds_on", lambda: True)
    fake_radios(tmp_path, {"hci0": "serial0", "hci1": "usb1/1-1.4", "hci2": "usb1/1-1.1"})
    # built-in serves the apps, port 1.4 rows, port 1.1 drives the LEDs
    assert jobs() == ("hci0", "hci1", "hci1", "hci2")


def test_led_add_on_with_one_dongle_shares_the_rower_radio(tmp_path, monkeypatch):
    monkeypatch.setattr(btadapters, "_leds_on", lambda: True)
    fake_radios(tmp_path, {"hci0": "serial0", "hci1": "usb1/1-1.4"})
    assert jobs() == ("hci0", "hci1", "hci1", "hci1")


def test_two_dongles_without_built_in(tmp_path):
    fake_radios(tmp_path, {"hci0": "usb1/1-1.2", "hci1": "usb1/1-1.3"})
    assert jobs() == ("hci0", "hci1", "hci1", "hci1")


def test_environment_still_wins(tmp_path):
    fake_radios(tmp_path, {"hci0": "serial0", "hci1": "usb1/1-1.4", "hci2": "usb1/1-1.1"})
    os.environ["PIROWFLO_BLE_ADAPTER"] = "hci0"
    try:
        assert jobs()[:3] == ("hci0", "hci2", "hci2")
        os.environ["PIROWFLO_LED_ADAPTER"] = "hci1"
        assert btadapters.leds_adapter() == "hci1"
    finally:
        del os.environ["PIROWFLO_BLE_ADAPTER"]
        os.environ.pop("PIROWFLO_LED_ADAPTER", None)


def test_search_keeps_the_result_or_the_error():
    found = {}
    btadapters.search(found, lambda name: "AA:BB:CC:DD:EE:01", "hci1")
    assert found == {"mac": "AA:BB:CC:DD:EE:01"}

    def broken(name):
        raise btadapters.AdapterError("off")
    found = {}
    btadapters.search(found, broken, "hci1")
    assert "mac" not in found and isinstance(found["error"], btadapters.AdapterError)


if __name__ == "__main__":
    import pathlib
    import tempfile
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            if "tmp_path" in fn.__code__.co_varnames[:fn.__code__.co_argcount]:
                fn(pathlib.Path(tempfile.mkdtemp()))
            else:
                fn()
            teardown_function(fn)
            print("ok", name)
