"""The C3 sensor of a Christopeit WP 1500: an ESP32-C3 on the two sensor cables of the rower's own computer.

It is an FTMS rower with power and a pace that follow the effort, which the rower's own computer doesn't
have (sportstech.py). What FTMS has no field for comes after every stroke on a characteristic of its own:
number of the stroke, pull and recovery in ms (0: not measured, after a pause), stroke length in cm, work in J.

More water brakes harder. The sensor is told the litres that are set for the rower on the Devices page, and
fits its watts to them (from its firmware 1.2 on, which keeps the last level).
"""

import struct

NAME_START = "WP1500-C3"
STROKE_UUID = "7b3c5a11-52e1-4f0b-9c55-2f0d5a8e1500"
WATER_UUID = "7b3c5a12-52e1-4f0b-9c55-2f0d5a8e1500"
_STROKE = struct.Struct("<5H")


def is_name(name):
    return str(name or "").upper().startswith(NAME_START)


def water_message(litres):
    return struct.pack("<H", round(litres * 10))


def decode(data):
    """{"number", "drive", "recovery", "length", "work"} of a stroke, in s, cm and J. None if it isn't one."""
    if len(data) < _STROKE.size:
        return None
    number, drive, recovery, length, work = _STROKE.unpack_from(data)
    return {"number": number, "drive": drive / 1000, "recovery": recovery / 1000, "length": length, "work": work}
