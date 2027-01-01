"""The clock of a Pi without internet. A Pi has no clock with a battery: it starts with the time it saved
last, and is right again once it has the internet. Without it, e.g. on its own access point, it takes the
time of the phone, tablet or computer that opens the PiRowFlo page.

    clock.py set        as root (supervisord's program clock_from_page): only root may set the clock

The page sends its time when source() is "unset" (static/pages.js), the web server writes it to ASK_FILE
and starts that program. The internet always comes first, and the first device wins until the next start.
A training that runs isn't touched: the web server doesn't ask then.
"""

import calendar
import ctypes
import json
import os
import sys
import time

REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
ASK_FILE = os.path.join(REPO_DIR, "clock-ask.json")
STATE_FILE = "/run/pirowflo-clock.json"                      # gone after a restart, like the time
SYNCED_FILE = "/run/systemd/timesync/synchronized"           # systemd: the internet has set it since the start
START_S = 90            # after a start the Wi-Fi and the internet get this long
OFF_S = 60              # a clock that is less than this off stays as it is
ASK_MAX_AGE_S = 60      # for a slow Pi Zero that has to start Python first
FIRST = calendar.timegm((2026, 12, 1, 0, 0, 0))              # earlier: the clock of that device is wrong itself
LAST = calendar.timegm((2060, 1, 1, 0, 0, 0))
MAX_ERROR_US = 16000000                                      # as systemd's timedatectl: more is "not synchronized"


def synced():
    """Whether the internet keeps the clock right, as the kernel knows it. True where it can't be asked:
    then nothing is ever changed."""
    try:
        # struct timex: unsigned int modes; long offset, freq, maxerror, ...; modes 0 only reads
        buf = (ctypes.c_long * 64)()
        if ctypes.CDLL(None, use_errno=True).adjtimex(buf) < 0:
            return True
        return buf[3] < MAX_ERROR_US
    except (OSError, AttributeError):
        return True


def uptime():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def source():
    """Where the time comes from: "internet", "page", "starting" (still waiting for the internet) or "unset"."""
    if synced():
        return "internet"
    if os.path.exists(STATE_FILE):
        return "page"
    if os.path.exists(SYNCED_FILE):
        return "internet"           # the Pi has counted on by itself since
    return "starting" if uptime() < START_S else "unset"


def ask(ms, start):
    """The time of a device, in ms since 1970 as JavaScript has it. start() starts the program that sets it.
    Returns whether it was asked for."""
    if isinstance(ms, bool) or not isinstance(ms, (int, float)) or not FIRST <= ms / 1000 <= LAST:
        raise ValueError("this can't be the time")
    if source() != "unset":
        return False
    tmp = ASK_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"time": ms / 1000, "at": time.monotonic()}, f)
    os.replace(tmp, ASK_FILE)
    start()
    return True


def set_clock():
    """As root: take the time that was asked for. Returns by how many seconds the clock was changed."""
    with open(ASK_FILE) as f:
        asked = json.load(f)
    wanted, age = float(asked["time"]), time.monotonic() - float(asked["at"])
    if not 0 <= age <= ASK_MAX_AGE_S or not FIRST <= wanted <= LAST or source() != "unset":
        return None
    off = wanted + age - time.time()
    if abs(off) > OFF_S:
        time.clock_settime(time.CLOCK_REALTIME, time.time() + off)
    else:
        off = 0
    with open(STATE_FILE, "w") as f:
        json.dump({"off": round(off)}, f)
    return off


if __name__ == "__main__":
    if sys.argv[1:] != ["set"]:
        sys.exit("Use: clock.py set")
    changed = set_clock()
    print("Clock not changed" if changed is None else "Clock set from the web page, it was %d s off" % changed)
