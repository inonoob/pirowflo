"""Tests for adapters/livestatus.py. Run with: pytest src/testing/test_livestatus.py"""

import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from adapters import livestatus  # noqa: E402


def test_in_memory(tmp_path):
    mounts = tmp_path / "mounts"
    mounts.write_text("/dev/root / ext4 rw 0 0\ntmpfs /tmpfs tmpfs rw 0 0\n/dev/sda /tmpfs/disk ext4 rw 0 0\n")
    assert livestatus.in_memory("/tmpfs", str(mounts))
    assert not livestatus.in_memory("/tmpfs/disk", str(mounts))
    assert not livestatus.in_memory("/tmpfs2", str(mounts))  # another folder, on the SD card
    assert not livestatus.in_memory("/tmpfs", str(tmp_path / "missing"))


def writes(tmp_path, fast, seconds=1.05):
    """How often the file is written while the distance changes every 0.1 s, and its last content."""
    q = livestatus.LatestDeque(maxlen=1)
    live = livestatus.LiveStatus([q], "s4", [], path=str(tmp_path / "live.json"))
    count, write_once = [], live.write_once
    live.write_once = lambda: (count.append(1), write_once())
    old, livestatus.in_memory = livestatus.in_memory, lambda path: fast
    try:
        live.start()
        end, distance = time.time() + seconds, 0
        while time.time() < end:
            distance += 1
            q.append({"total_distance_m": distance})
            time.sleep(0.1)
        data = json.load(open(live.path))
    finally:
        live.stop()
        live.join()
        livestatus.in_memory = old
    return len(count), data


def test_changes_are_written_at_once(tmp_path):
    n, data = writes(tmp_path, fast=True)
    assert n >= 5
    assert data["values"]["distance_m"] >= 8


def test_sd_card_is_spared(tmp_path):
    n, _data = writes(tmp_path, fast=False)
    assert n <= 3
