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
    for body in ({"enabled": "yes"}, {"brightness": "max"}, {"pulse": 1}, [], {"colour": "rainbow"},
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


def test_effects_that_drive_the_same_part_clash(tmp_path, monkeypatch):
    from adapters import addons
    path = str(tmp_path / "addons.json")
    beat = {"id": "beat", "label": "Beat", "help": "", "uses": ("flash",)}
    monkeypatch.setattr(addons, "EFFECTS", addons.EFFECTS + [beat])
    monkeypatch.setattr(addons, "BOOLS", addons.BOOLS + ("beat",))
    addons.set_leds({"pulse": True}, path=path)
    info = {e["id"]: e for e in addons.effects_info(addons.leds(path))}
    assert info["beat"]["blocked_by"] == ["Pulse on every stroke"] and info["pulse"]["on"]
    try:
        addons.set_leds({"beat": True}, path=path)
    except ValueError as e:
        assert "Pulse on every stroke" in str(e)
    else:
        raise AssertionError("clash not refused")
    addons.set_leds({"pulse": False}, path=path)
    assert addons.set_leds({"beat": True}, path=path)["leds"]["beat"] is True


def test_page_gets_the_effects(tmp_path):
    from adapters import addons
    page = addons.for_page(addons.load(str(tmp_path / "none.json")))
    assert [e["id"] for e in page["led_effects"]] == ["pulse"]
    assert page["led_effects"][0]["on"] is True and page["led_effects"][0]["blocked_by"] == []
