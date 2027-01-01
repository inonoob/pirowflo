"""The time of the phone for a Pi without internet. Run: python3 -m pytest src/testing/test_clock.py"""

import json
import os
import sys
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "adapters", "web"))

from adapters import clock  # noqa: E402

NOW = 1830000000.0         # what the phone says
SLOW = NOW - 10 * 3600     # the Pi was off for 10 hours


@pytest.fixture
def pi(tmp_path, monkeypatch):
    """A Pi without internet, long enough on. pi["time"] is its clock."""
    pi = {"time": SLOW, "mono": 500.0, "synced": False, "up": 500.0, "set": []}
    for name in ("ASK_FILE", "STATE_FILE", "SYNCED_FILE"):
        monkeypatch.setattr(clock, name, str(tmp_path / name))
    monkeypatch.setattr(clock, "synced", lambda: pi["synced"])
    monkeypatch.setattr(clock, "uptime", lambda: pi["up"])

    class Time:
        CLOCK_REALTIME = time.CLOCK_REALTIME
        time = staticmethod(lambda: pi["time"])
        monotonic = staticmethod(lambda: pi["mono"])

        @staticmethod
        def clock_settime(_clock, to):
            pi["set"].append(to)
            pi["time"] = to
    monkeypatch.setattr(clock, "time", Time)
    return pi


def test_takes_the_time_of_the_phone_once(pi):
    started = []
    assert clock.source() == "unset"
    assert clock.ask(NOW * 1000, lambda: started.append(1)) and started == [1]
    pi["time"], pi["mono"] = SLOW + 3, 503.0                # starting Python took 3 s
    assert clock.set_clock() == pytest.approx(36000)
    assert pi["set"] == [pytest.approx(NOW + 3)] and clock.source() == "page"
    assert not clock.ask((NOW + 7200) * 1000, lambda: started.append(2)) and started == [1]     # the first one wins
    assert clock.set_clock() is None
    pi["synced"] = True
    assert clock.source() == "internet"


def test_a_clock_that_is_right_stays(pi):
    pi["time"] = NOW - 20
    assert clock.ask(NOW * 1000, lambda: None)
    assert clock.set_clock() == 0 and not pi["set"] and clock.source() == "page"


def test_the_internet_comes_first(pi):
    pi["synced"] = True
    assert not clock.ask(NOW * 1000, lambda: pytest.fail("asked"))
    pi["synced"], pi["up"] = False, 20.0
    assert clock.source() == "starting" and not clock.ask(NOW * 1000, lambda: pytest.fail("asked"))
    pi["up"] = 500.0
    assert clock.ask(NOW * 1000, lambda: None)
    pi["synced"] = True                                     # just now
    assert clock.set_clock() is None and not pi["set"]
    pi["synced"] = False
    open(clock.SYNCED_FILE, "w").close()                    # it had internet since the start and counts on
    assert clock.source() == "internet"


def test_refuses_what_cannot_be_the_time(pi):
    for wrong in (None, True, "1", 0, 1e12, 9e15, float("nan")):
        with pytest.raises(ValueError):
            clock.ask(wrong, lambda: pytest.fail("asked"))
    with open(clock.ASK_FILE, "w") as f:
        json.dump({"time": NOW, "at": pi["mono"] - 300}, f)           # an old one
    assert clock.set_clock() is None and not pi["set"]


def test_never_while_rowing_or_scanning(pi, monkeypatch):
    import server
    started = []
    monkeypatch.setattr(server, "run_once", started.append)
    monkeypatch.setattr(server, "scan_running", lambda: False)
    monkeypatch.setattr(server, "read_live", lambda: {"workout": {"state": "active"}})
    assert not server.take_time(NOW * 1000) and not started
    monkeypatch.setattr(server, "read_live", lambda: None)
    monkeypatch.setattr(server, "scan_running", lambda: True)
    assert not server.take_time(NOW * 1000) and not started
    monkeypatch.setattr(server, "scan_running", lambda: False)
    assert server.take_time(NOW * 1000) and started == ["clock_from_page"]


def test_the_program_is_in_the_supervisor_file():
    with open(os.path.join(HERE, "..", "..", "services", "supervisord.conf.orig")) as f:
        assert "[program:clock_from_page]\nuser=root\ncommand=#PYTHON3# #REPO_DIR#/src/adapters/clock.py set\n" in f.read()
