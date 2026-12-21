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
    assert addons.load(path) == {"leds": addons.DEFAULT_LEDS}
    assert addons.DEFAULT_LEDS["enabled"] is False
    assert addons.leds(path)["enabled"] is False


def test_set_leds_changes_only_what_is_given():
    path = tmpfile()
    addons.set_leds({"enabled": True}, path)
    data = addons.set_leds({"brightness": "high"}, path)
    assert data["leds"] == dict(addons.DEFAULT_LEDS, enabled=True, brightness="high")
    data = addons.set_leds({"colour": "own", "own_colour": "#FF8800", "waiting": "off", "session_end": False}, path)
    assert data["leds"]["own_colour"] == "#ff8800" and data["leds"]["waiting"] == "off"
    assert addons.load(path) == data


def test_bad_values_are_refused():
    path = tmpfile()
    for body in ({"enabled": "yes"}, {"brightness": "max"}, {"stroke": 1}, [], {"colour": "rainbow"},
                 {"own_colour": "red"}, {"waiting_colour": "#12345"}, {"waiting": "blink"}):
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
    assert addons.leds(path) == addons.DEFAULT_LEDS


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)



def test_stroke_choice_and_rhythm(tmp_path):
    from adapters import addons
    path = str(tmp_path / "addons.json")
    assert addons.leds(path)["stroke"] == "pulse" and addons.leds(path)["rhythm_spm"] == 24
    leds = addons.set_leds({"stroke": "rhythm", "rhythm_spm": 28}, path=path)["leds"]
    assert (leds["stroke"], leds["rhythm_spm"]) == ("rhythm", 28)
    assert addons.set_leds({"rhythm_ratio": 30}, path=path)["leds"]["rhythm_ratio"] == 30
    for bad in ({"rhythm_spm": 50}, {"rhythm_spm": "24"}, {"stroke": "metronome"}, {"rhythm_ratio": 22}):
        try:
            addons.set_leds(bad, path=path)
        except ValueError:
            pass
        else:
            raise AssertionError("accepted %r" % bad)


def test_old_pulse_settings_are_migrated(tmp_path):
    import json
    from adapters import addons
    path = str(tmp_path / "addons.json")
    for old, new in (({"pulse": False}, "off"), ({"pulse": True}, "pulse"),
                     ({"pulse": True, "pulse_strength": "strong"}, "strong")):
        with open(path, "w") as f:
            json.dump({"leds": old}, f)
        assert addons.leds(path)["stroke"] == new
