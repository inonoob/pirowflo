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
