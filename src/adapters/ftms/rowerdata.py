"""Parse FTMS Rower Data (characteristic 0x2AD1), Fitness Machine Service v1.0.

The flags field says which fields follow, so their offsets differ per rower. A field
that a message leaves out keeps its last value: rowers may spread their data over
several messages (the "More Data" bit), and some send a field only now and then.

Values are returned in the units of the spec: stroke rate in 0.5/min, distance in m,
pace in s/500 m, power in W, energy in kcal, time in s.
"""

import struct

# Flag bit -> fields, in the order they appear in the message: (name, struct format).
# Bit 0 ("More Data") is inverted: the stroke rate and stroke count are present when it is 0.
_FIELDS = [
    (0, [("stroke_rate", "B"), ("stroke_count", "H")]),
    (1, [("avg_stroke_rate", "B")]),
    (2, [("total_distance", "3")]),
    (3, [("pace", "H")]),
    (4, [("avg_pace", "H")]),
    (5, [("power", "h")]),
    (6, [("avg_power", "h")]),
    (7, [("resistance", "h")]),
    (8, [("total_energy", "H"), ("energy_per_hour", "H"), ("energy_per_minute", "B")]),
    (9, [("heart_rate", "B")]),
    (10, [("metabolic_equivalent", "B")]),
    (11, [("elapsed_time", "H")]),
    (12, [("remaining_time", "H")]),
]

# "Data not available" values of the expended energy fields.
_NOT_AVAILABLE = {"total_energy": 0xFFFF, "energy_per_hour": 0xFFFF, "energy_per_minute": 0xFF}

# FTMS service data (in the advertisement): flags (1 byte), fitness machine type (2 bytes).
MACHINE_TYPE_ROWER = 1 << 4


def parse(data):
    """Return a dict with the fields present in one Rower Data message.

    Raises ValueError if the message is shorter than its flags announce.
    """
    data = bytes(data)
    if len(data) < 2:
        raise ValueError("Rower Data too short: %d bytes" % len(data))
    flags = struct.unpack_from("<H", data, 0)[0]
    offset = 2
    values = {}
    for bit, fields in _FIELDS:
        present = not flags & 1 if bit == 0 else flags & (1 << bit)
        if not present:
            continue
        for name, fmt in fields:
            if fmt == "3":
                if offset + 3 > len(data):
                    raise ValueError("Rower Data too short for %s (flags 0x%04x)" % (name, flags))
                value = int.from_bytes(data[offset:offset + 3], "little")
                offset += 3
            else:
                size = struct.calcsize("<" + fmt)
                if offset + size > len(data):
                    raise ValueError("Rower Data too short for %s (flags 0x%04x)" % (name, flags))
                value = struct.unpack_from("<" + fmt, data, offset)[0]
                offset += size
            if _NOT_AVAILABLE.get(name) == value:
                continue
            values[name] = value
    return values


def is_rower(service_data):
    """True if FTMS service data (flags, machine type) announces a rower, or says nothing.

    Not every rower sends service data, so missing or short service data is accepted.
    """
    service_data = bytes(service_data or b"")
    if len(service_data) < 3:
        return True
    machine_type = struct.unpack_from("<H", service_data, 1)[0]
    return bool(machine_type & MACHINE_TYPE_ROWER)
