"""Rowers with the Sportstech protocol ("EW-ST-..."), for example a Christopeit WP 1500.

They don't speak FTMS: PiRowFlo asks for the values several times a second on their own service
(0xFFF0, written to 0xFFF2) and the rower answers with 20 bytes (0xFFF1). rower_data() turns an answer
into FTMS Rower Data, so everything behind it works as for an FTMS rower.

The messages come from qdomyos-zwift (sportstechrower.cpp, GPL-3.0,
https://github.com/cagnulein/qdomyos-zwift), the meaning of the bytes was compared with the
display of the rower. It differs from qdomyos-zwift: bytes 5 and 6 are the distance in steps of
10 m, bytes 12 and 13 the number of strokes (not a speed). The WP 1500 sends no power and no heart
rate (always 0), and counts 7 m for every stroke, however hard it is (sometimes a first one without metres).
Raw writes down what was asked and answered (rower-raw.csv), to compare it with the rower's display.
"""

import logging
import os
import struct
import threading
import time

logger = logging.getLogger(__name__)

SERVICE_UUID = "0000fff0-0000-1000-8000-00805f9b34fb"
ANSWER_UUID = "0000fff1-0000-1000-8000-00805f9b34fb"
ASK_UUID = "0000fff2-0000-1000-8000-00805f9b34fb"
NAME_START = "EW-ST-"

# The last byte of each is the sum of the others.
START = tuple(bytes.fromhex(m) for m in (
    "f2c000b2",
    "f2c10501ffffffffb5",
    "f2c40d00000000000000000000ffffffc0",
    "f2c3070100000000ffffbb"))
ASK_VALUES = bytes.fromhex("f2c3070400000000ffffbe")

FIRST_S = 1            # after switching the answers on
STEP_S = 0.3           # between the start messages
ASK_S = 0.2            # between two questions
WRITE_TIMEOUT_S = 2    # a write that BlueZ never confirmed no longer holds up the next one

STROKE_M = 7           # what the rower counts for one stroke
STEP_M = 10            # the distance it sends goes in steps of this

REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
RAW_FILE = os.environ.get("PIROWFLO_RAW_FILE", os.path.join(REPO_DIR, "rower-raw.csv"))
RAW_MAX = 3000000      # bytes, over an hour and a half; then it starts again and keeps one older file
RAW_FLUSH_S = 5


def is_name(name):
    return str(name or "").upper().startswith(NAME_START)


def decode(d):
    """The values of one answer, None if it isn't one with values."""
    if len(d) != 20:
        return None
    high_low = struct.Struct(">H").unpack_from
    return {"elapsed": d[3] * 60 + d[4], "metres": high_low(d, 5)[0] * STEP_M, "kcal": high_low(d, 7)[0],
            "watts": high_low(d, 9)[0], "heart_rate": d[11], "strokes": high_low(d, 12)[0], "stroke_rate": d[17]}


class Distance:
    """The distance to the metre: worked out from the strokes, but never another one than the display shows."""

    def __init__(self):
        self.empty = 0      # strokes that brought no metres: one in one row, none in another

    def metres(self, v):
        shown, strokes = v["metres"], v["strokes"]
        out = (strokes - self.empty) * STROKE_M
        if not shown <= out < shown + STEP_M:
            self.empty = 1 if (strokes - 1) * STROKE_M >= shown else 0
            out = (strokes - self.empty) * STROKE_M
        return max(0, min(max(out, shown), shown + STEP_M - 1))


def rower_data(answer, distance):
    """An answer as FTMS Rower Data (0x2AD1), None if it isn't one with values."""
    v = decode(bytes(answer))
    if v is None:
        return None
    # s for 500 m
    pace = min(round(500 * 60 / (STROKE_M * v["stroke_rate"])), 0xFFFF) if v["stroke_rate"] else 0xFFFF
    # stroke rate and count, distance, pace, power, energy, heart rate, elapsed time
    flags = 1 << 2 | 1 << 3 | 1 << 5 | 1 << 8 | 1 << 9 | 1 << 11
    return (struct.pack("<HBH", flags, min(v["stroke_rate"] * 2, 255), v["strokes"])
            + distance.metres(v).to_bytes(3, "little")
            + struct.pack("<HhHHBBH", pace, min(v["watts"], 32767), v["kcal"], 0xFFFF, 0xFF,
                          v["heart_rate"], v["elapsed"]))


class Raw:
    """What was asked ("Q") and answered ("A"), one line each: time of day, kind, bytes in hex.

    "C" is connected, "X" disconnected. An ASK_VALUES is left out, as it is always the same. A file that can't be written never stops
    the rowing."""

    def __init__(self, path=None):
        self.path = path or RAW_FILE
        self.file = None
        self.flushed = 0
        self.broken = False
        self.lock = threading.Lock()        # asked in one thread, answered in another

    def write(self, kind, data=b""):
        with self.lock:
            if not self.broken:
                self._write(kind, data)

    def _write(self, kind, data):
        try:
            if self.file is None:
                self.file = open(self.path, "a", encoding="ascii")
            now = time.time()
            self.file.write("%s.%03d,%s,%s\n" % (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
                                                 now % 1 * 1000, kind, bytes(data).hex()))
            if now - self.flushed >= RAW_FLUSH_S or now < self.flushed:
                self.flushed = now
                self.file.flush()
            if self.file.tell() > RAW_MAX:
                self._close()
                os.replace(self.path, self.path + ".1")
        except OSError as e:
            logger.warning("The rower's answers are not written down: %s", e)
            self.broken = True

    def _close(self):
        if self.file:
            file, self.file = self.file, None
            file.close()

    def close(self):
        with self.lock:
            try:
                self._close()
            except OSError as e:
                logger.warning("The rower's answers are not written down: %s", e)


class Session:
    """One connection: sends the start messages, then asks for the values again and again."""

    def __init__(self, ask, raw=None):
        self.ask = ask                      # the characteristic that is written to
        self.raw = raw or Raw()
        self.step = 0
        self.due = time.monotonic() + FIRST_S
        self.writing = None                 # since when a write is under way
        self.answered = False
        self.distance = Distance()
        self.raw.write("C")

    def tick(self):
        """Called about ten times a second while connected."""
        now = time.monotonic()
        if now < self.due or self.writing is not None and now - self.writing < WRITE_TIMEOUT_S:
            return
        starting = self.step < len(START)
        message = START[self.step] if starting else ASK_VALUES
        self.due = now + (STEP_S if starting else ASK_S)
        self.step += starting
        self.writing = now
        if starting:
            self.raw.write("Q", message)
        self.ask.write_value(message)

    def written(self):
        self.writing = None

    def answer(self, data):
        """Rower Data for this answer, or None."""
        self.raw.write("A", data)
        values = rower_data(data, self.distance)
        if values and not self.answered:
            self.answered = True
            logger.info("The rower answers with its values")
        return values

    def close(self):
        self.raw.write("X")
        self.raw.close()
