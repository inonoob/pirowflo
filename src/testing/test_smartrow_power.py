"""Tests for the SmartRow's power and pace: a V3 sends those of the stroke before the one just rowed.

Run with: pytest src/testing/test_smartrow_power.py. All rower messages are made up.
"""

import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

from test_ready import smartrow  # noqa: E402


def rower(v3):
    _, data = smartrow()
    data.SmartRowV3 = v3
    return data


def send(data, *messages):
    for m in messages:
        metres = "".join(chr(ord(c) | 0x40) for c in m[1:6]) if data.SmartRowV3 else m[1:6]
        data.on_row_event(m[0] + metres + m[6:] + "ZZ")
    return data.WRValues["watts"], data.WRValues["instantaneous pace"]


def curve(metres):
    return ["%s%05d5AIPPIA5" % (part, metres) for part in "xyz"]


def rowed(v3):
    """Two strokes: 300 J, then 450 J, both at 20 a minute. 100 W and 150 W."""
    data = rower(v3)
    send(data, *curve(4), "b00004 3000110", "c00004  0    0", "d00005  0   1-", "e00005000000 w")
    send(data, "d00008200   2-")
    return data


def test_v3_shows_the_stroke_just_rowed():
    data = rowed(True)
    assert send(data, *curve(12), "b00012 4500110", "c00012100  100", "e00012231231 w") == (150, 132)
    assert data.WRValues["speed"] == 378
    assert data.WRValues["watts_avg"] == 10.0         # the average stays the SmartRow's own


def test_v2_keeps_its_own_values():
    data = rowed(False)
    assert data.WRValues["watts"] == 0                # nothing worked out before its own first power
    assert send(data, *curve(12), "b00012 4500110", "c00012149  100", "e00012213231 w") == (149, 133)


def test_one_pull_gives_no_power():
    data = rower(True)
    assert send(data, *curve(4), "b00004 3000110", "c00004  0    0", "d00005  0   1-", "e00005000000 w") == (0, 0)


def test_a_new_rate_does_not_change_the_last_stroke():
    data = rowed(True)
    send(data, *curve(12), "b00012 4500110", "c00012100  100")
    assert send(data, "d00014300   3-", "b00014 4500110", "c00014100  100", "e00014231231 w") == (150, 132)


def test_the_same_work_again_is_a_new_stroke():
    data = rowed(True)
    send(data, *curve(12), "b00012 4500110", "d00014300   3-")
    assert send(data, *curve(18), "b00018 4500110", "c00018150  100")[0] == 225


def test_standing_still_is_0():
    data = rowed(True)
    send(data, *curve(12), "b00012 4500110")
    assert send(data, "f00014---00!  ", "c00014100  100", "e00014231231 w") == (0, 0)


@pytest.mark.parametrize("by", ["pulley", "pirowflo"])
def test_nothing_is_left_after_a_reset(by):
    data = rowed(True)
    send(data, *curve(12), "b00012 4500110")
    if by == "pirowflo":
        data.forget_strokes()
    assert send(data, "d00000  0   0-", "b00000    0  0", "c00000  0    0", "e00000000000 w") == (0, 0)
    assert send(data, "d00001200   1-", "c00001  0    0")[0] == 0
