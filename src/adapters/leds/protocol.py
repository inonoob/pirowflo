"""Packets for the PiRowFlo LED controller (Bluetooth LE, little-endian).

The controller has one service with a command characteristic (write) and a status
characteristic (read, text). It draws all effects itself; PiRowFlo only says which one.

STATE (15 bytes), sent while PiRowFlo is in charge; without one for 5 s the controller goes
back to its own idle look:
    0      0x01
    1      base effect (OFF, SOLID, BREATH, ...)
    2-4    colour R G B
    5      brightness 0-255
    6      stroke counter: every change is one pulse
    7-9    pulse colour R G B (0 0 0 = the colour itself, brighter)
    10-11  metronome, strokes per minute x 10, 0 = off
    12-13  breath period in ms
    14     flags

EVENT (2 bytes): 0x02 and one of the EV_ values.
"""

import struct

SERVICE_UUID = "5fc36514-a2a1-4fd5-a240-43b399e31348"
COMMAND_UUID = "c794bb97-ba58-46b2-b7a3-7479c5d419ab"
STATUS_UUID = "100e9047-0f7f-47f4-a103-4c78af4ca78b"

OFF, SOLID, BREATH = 0, 1, 2

EV_CONNECTED = 1     # short green glow
EV_SESSION_END = 2   # short colour sweep
EV_IDENTIFY = 3      # three white blinks
EV_RELEASE = 0x10    # PiRowFlo lets go: back to the idle look now

_STATE = struct.Struct("<BB3BBB3BHHB")


def _byte(v):
    return max(0, min(255, int(round(v))))


def state(base, rgb=(0, 0, 0), brightness=255, stroke=0, pulse_rgb=(0, 0, 0), spm=0.0, period_ms=0, flags=0):
    return _STATE.pack(0x01, base, *(_byte(c) for c in rgb), _byte(brightness), int(stroke) & 0xFF,
                       *(_byte(c) for c in pulse_rgb), max(0, min(65535, int(round(spm * 10)))),
                       max(0, min(65535, int(period_ms))), flags & 0xFF)


def event(ev):
    return bytes([0x02, ev & 0xFF])
