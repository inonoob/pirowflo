"""Rowers with the Sportstech protocol, e.g. a Christopeit WP 1500 (adapters/ftms/sportstech.py).

The answers are made up, with the bytes where a WP 1500 has them."""

import types

import pytest

from test_ftms_reader import ADDRESS, Characteristic, Found, reader  # noqa: F401

from adapters import scan
from adapters.ftms import rowerdata, sportstech

NAME = "EW-ST-0001"


def answer(seconds=0, kcal=0, watts=0, heart=0, strokes=0, rate=0, tens=None):
    """tens: the distance on the display in steps of 10 m; else 7 m for every stroke."""
    d = bytearray(20)
    d[0:3] = b"\xf2\xd3\x10"
    d[3], d[4] = divmod(seconds, 60)
    tens = strokes * 7 // 10 if tens is None else tens
    d[5:7], d[7:9], d[9:11] = tens.to_bytes(2, "big"), kcal.to_bytes(2, "big"), watts.to_bytes(2, "big")
    d[11], d[12:14], d[17] = heart, strokes.to_bytes(2, "big"), rate
    return bytes(d)


@pytest.fixture(autouse=True)
def raw_file(tmp_path, monkeypatch):
    path = tmp_path / "raw.csv"
    monkeypatch.setattr(sportstech, "RAW_FILE", str(path))
    return path


@pytest.fixture
def rower(reader, monkeypatch):  # noqa: F811
    # one clock for both; the time of day in the file stays the real one
    monkeypatch.setattr(sportstech, "time", types.SimpleNamespace(
        monotonic=lambda: reader.now, time=sportstech.time.time, strftime=sportstech.time.strftime,
        localtime=sportstech.time.localtime))
    return make(reader)


def make(reader, name=NAME):  # noqa: F811
    r = reader.FTMSRower(ADDRESS, None)
    r.alias, r.log = lambda: name, []
    r.services = [types.SimpleNamespace(uuid=sportstech.SERVICE_UUID, characteristics=[
        Characteristic(sportstech.ANSWER_UUID, r.log), Characteristic(sportstech.ASK_UUID, r.log)])]
    r.got = []
    r.register_callback(r.got.append)
    r.services_resolved()
    return r


def row(reader, r, seconds, data=None, confirm=True):  # noqa: F811
    """The rower answers every question."""
    for _ in range(round(seconds * 10)):
        reader.now += 0.1
        before = len(r.log)
        r.start_if_silent()
        if len(r.log) > before and confirm:
            r.characteristic_write_value_succeeded(None)
            if data and r.log[-1][1] == sportstech.ASK_VALUES:
                r.characteristic_value_updated(r.services[0].characteristics[0], data)


def test_messages_have_the_right_sum():
    for m in sportstech.START + (sportstech.ASK_VALUES,):
        assert sum(m[:-1]) & 0xFF == m[-1]


def test_it_is_found_as_a_bluetooth_rower(reader):  # noqa: F811
    assert scan.classify(NAME, [sportstech.SERVICE_UUID], {}) == "ftms"
    m = reader.FTMSRowerManager()
    m.by_name = True
    m.device_discovered(Found(NAME))
    assert m.found == ADDRESS


def test_start_messages_then_questions(reader, rower):  # noqa: F811
    assert rower.ready() and rower.log == [("fff1", "notify")]
    row(reader, rower, 5)
    sent = [m for _uuid, m in rower.log[1:]]
    assert tuple(sent[:4]) == sportstech.START and set(sent[4:]) == {sportstech.ASK_VALUES}
    assert 7 <= len(sent[4:]) <= 15                         # up to five a second


def test_a_question_waits_for_the_last_one(reader, rower):  # noqa: F811
    row(reader, rower, 2.5, confirm=False)
    assert len(rower.log) == 2
    row(reader, rower, 1, confirm=False)                    # BlueZ never confirmed it
    assert len(rower.log) == 3


def test_values(reader, rower):  # noqa: F811
    row(reader, rower, 3, answer(61, 12, 150, 130, 24, 25))
    v = rowerdata.parse(rower.got[-1])
    assert len(rower.got[-1]) == 20 and "energy_per_hour" not in v
    assert (v["stroke_rate"], v["power"], v["total_energy"], v["heart_rate"], v["elapsed_time"]) == (50, 150, 12, 130, 61)
    assert (v["stroke_count"], v["total_distance"], v["pace"]) == (24, 168, 171)


@pytest.mark.parametrize("empty", [0, 1])
def test_distance_follows_the_strokes(empty):
    """Never another distance than on the display, with or without a first stroke that brings no metres."""
    distance = sportstech.Distance()
    got = []
    for strokes in range(300):
        tens = max(strokes - empty, 0) * 7 // 10
        v = rowerdata.parse(sportstech.rower_data(answer(strokes=strokes, tens=tens), distance))
        assert v["stroke_count"] == strokes and tens * 10 <= v["total_distance"] < tens * 10 + 10
        got.append(v["total_distance"])
    assert got[3:] == [(n - empty) * 7 for n in range(3, 300)] and got == sorted(got)
    assert distance.metres({"strokes": 1, "metres": 0}) in (0, 7)      # set back to 0


def test_another_distance_than_the_strokes_give():
    distance = sportstech.Distance()
    assert [distance.metres({"strokes": 300, "metres": m}) for m in (2150, 1900)] == [2150, 1909]


def test_no_pace_without_a_stroke_rate():
    assert rowerdata.parse(sportstech.rower_data(answer(strokes=9), sportstech.Distance()))["pace"] == 0xFFFF


def test_values_through_to_the_apps(reader, rower):  # noqa: F811
    import sys
    from unittest import mock
    with mock.patch.dict(sys.modules, {"gatt": mock.Mock(), "dbus": mock.Mock(), "adapters.ftms.ftmsreader": reader}):
        from adapters.ftms import ftmstobleant
    data = ftmstobleant.DataLogger(rower, clock=lambda: reader.now)
    row(reader, rower, 5, answer(10, 2, strokes=5, rate=25))
    v = data.values()
    assert (v["watts"], v["stroke_rate"], v["instantaneous pace"], v["elapsedtime"]) == (0, 50, 171, 10)
    assert (v["total_distance_m"], v["total_strokes"], data.bad_messages) == (35, 5, 0)
    row(reader, rower, 11, answer(10, 2, strokes=5))
    assert data.values()["speed"] == 0 and data.values()["instantaneous pace"] == 0


def test_other_answers_are_written_down_only(reader, rower, raw_file):  # noqa: F811
    rower.characteristic_value_updated(rower.services[0].characteristics[0], b"\xf2\xd0\x01")
    row(reader, rower, 4, answer(1))
    rower._set_lost()
    assert all(len(d) == 20 for d in rower.got)
    kinds = [line.split(",")[1:] for line in raw_file.read_text().splitlines()]
    assert kinds[:3] == [["C", ""], ["A", "f2d001"], ["Q", "f2c000b2"]] and kinds[-1] == ["X", ""]
    assert ["A", answer(1).hex()] in kinds


def test_the_file_does_not_grow_for_ever(raw_file, monkeypatch):
    monkeypatch.setattr(sportstech, "RAW_MAX", 500)
    raw = sportstech.Raw()
    for _ in range(100):
        raw.write("A", answer())
    raw.close()
    assert raw_file.stat().st_size < 600 and (raw_file.parent / "raw.csv.1").stat().st_size < 600


def test_a_file_that_cannot_be_written_is_no_problem(tmp_path):
    raw = sportstech.Raw(str(tmp_path / "no" / "raw.csv"))
    raw.write("A", b"\x01")
    assert raw.broken
    raw.close()


def test_other_makers_with_the_same_service_are_not_written_to(reader):  # noqa: F811
    r = make(reader, "Scale")
    assert r.connection_lost() and r.log == []
