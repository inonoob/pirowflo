"""The frames a Concept2 monitor talks in over USB (CSAFE), see "Concept2 PM CSAFE Communication
Definition": a start byte, commands or answers, a checksum and a stop byte. Only questions are sent, nothing
that changes the monitor.
"""

START, EXTENDED_START, STOP, STUFF = 0xF1, 0xF0, 0xF2, 0xF3

# Asked directly, numbers with the low byte first
GET_CALORIES = 0xA3
GET_CADENCE = 0xA7
GET_HEART_RATE = 0xB0
GET_POWER = 0xB4
# Concept2's own questions, each inside one of its two wrappers
PM = 0x1A                     # numbers with the low byte first
PM_WORKOUT_STATE = 0x8D
PM_WORK_TIME = 0xA0           # 0.01 s
PM_WORK_DISTANCE = 0xA3       # 0.1 m
PM_STROKE_STATE = 0xBF
PM_FORCE_PLOT = 0x6B
PM_DATA = 0x7F                # numbers with the high byte first
PM_STROKE_STATS = 0x6E
WRAPPERS = (PM, PM_DATA)


def wrap(wrapper, *commands):
    """Concept2's own commands (bytes) in a wrapper."""
    inside = b"".join(bytes([c]) if isinstance(c, int) else bytes(c) for c in commands)
    return bytes([wrapper, len(inside)]) + inside


def frame(*commands):
    """The commands (a byte, or bytes with their data) as one frame."""
    inside = b"".join(bytes([c]) if isinstance(c, int) else bytes(c) for c in commands)
    checksum = 0
    for b in inside:
        checksum ^= b
    out = bytearray([START])
    for b in inside + bytes([checksum]):
        out += bytes([STUFF, b - 0xF0]) if EXTENDED_START <= b <= STUFF else bytes([b])
    out.append(STOP)
    return bytes(out)


def contents(data):
    """What is inside the first frame in data. ValueError if there is no whole and correct one."""
    data = bytes(data)
    start = data.find(bytes([START]))
    stop = data.find(bytes([STOP]), start + 1)
    if start < 0 or stop < 0:
        raise ValueError("no whole frame")
    out, stuffed = bytearray(), False
    for b in data[start + 1:stop]:
        if stuffed:
            if b > 3:
                raise ValueError("bad stuffing")
            out.append(0xF0 + b)
            stuffed = False
        elif b == STUFF:
            stuffed = True
        else:
            out.append(b)
    if stuffed or len(out) < 2:
        raise ValueError("frame too short")
    checksum = 0
    for b in out:
        checksum ^= b
    if checksum:                  # with its own checksum it comes out at 0
        raise ValueError("bad checksum")
    return bytes(out[:-1])


def _split(data):
    out, i = {}, 0
    while i + 1 < len(data):
        command, size = data[i], data[i + 1]
        if i + 2 + size > len(data):
            raise ValueError("answer cut off")
        out[command] = data[i + 2:i + 2 + size]
        i += 2 + size
    return out


def answers(data):
    """The answers in a frame: {command: bytes}, Concept2's own as {(wrapper, command): bytes}."""
    out = {}
    for command, value in _split(contents(data)[1:]).items():        # the first byte is the status
        if command in WRAPPERS:
            out.update({(command, c): v for c, v in _split(value).items()})
        else:
            out[command] = value
    return out
