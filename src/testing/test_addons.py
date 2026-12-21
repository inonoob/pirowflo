"""Tests for adapters/addons.py. Run with: python src/testing/test_addons.py (or pytest)."""

import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from adapters import addons  # noqa: E402


def tmpfile():
    return os.path.join(tempfile.mkdtemp(), "addons.json")


def test_leds_are_off_by_default():
    path = tmpfile()
    assert addons.load(path) == {"leds": {"enabled": False, "brightness": "medium", "pulse": True}}
    assert addons.leds(path)["enabled"] is False


def test_set_leds_changes_only_what_is_given():
    path = tmpfile()
    addons.set_leds({"enabled": True}, path)
    data = addons.set_leds({"brightness": "high"}, path)
    assert data["leds"] == {"enabled": True, "brightness": "high", "pulse": True}
    assert addons.load(path) == data


def test_bad_values_are_refused():
    path = tmpfile()
    for body in ({"enabled": "yes"}, {"brightness": "max"}, {"pulse": 1}, []):
        try:
            addons.set_leds(body, path)
        except ValueError:
            continue
        raise AssertionError(body)
    assert not os.path.exists(path)


def test_a_broken_file_reads_as_off():
    path = tmpfile()
    with open(path, "w") as f:
        f.write("{not json")
    assert addons.leds(path)["enabled"] is False
    with open(path, "w") as f:
        json.dump({"leds": {"enabled": "1", "brightness": "huge", "extra": 3}}, f)
    assert addons.leds(path) == {"enabled": False, "brightness": "medium", "pulse": True}


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
