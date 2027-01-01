"""Write a rowing session as a Garmin FIT activity file.

Hand-written encoder (no library): only the few messages an activity needs, so it stays light on a
Pi Zero W. Structure as in https://github.com/inonoob/Coxswain2Fit:

    header (14 bytes) | file_id | event start | records... | lap | ... | event stop | session | activity | CRC

Field numbers and scales are from the FIT SDK profile (Profile.xlsx). Little endian. Each message
type gets one definition message (local message type 0..15) before its first data message.
Values that are unknown are written as the FIT "invalid" value, so Garmin Connect leaves them out.

sport = fitness_equipment (4), sub_sport = indoor_rowing (14): what Garmin watches write for
indoor rowing and what Coxswain2Fit uses, so Garmin Connect shows the strokes.
"""

import re
import struct
import time

FIT_EPOCH = 631065600          # 1989-12-31 00:00:00 UTC in Unix time
PROFILE_VERSION = 2140         # 21.40
PROTOCOL_VERSION = 0x20        # 2.0

SPORT_FITNESS_EQUIPMENT = 4
SUB_SPORT_INDOOR_ROWING = 14
MANUFACTURER_WATERROWER = 118
MANUFACTURER_CONCEPT2 = 40
MANUFACTURER_DEVELOPMENT = 255

_CONCEPT2_NAME = re.compile(r"\bpm5\b|concept ?2", re.I)


def manufacturer_for(interface, rower_type=None, name=None):
    """The rower's maker for file_id, as far as PiRowFlo knows it; Development (255) otherwise.

    rower_type: the type picked on the Maintenance tab (it wins when set). name: the Bluetooth
    name of the input (a Concept2 PM5 calls itself "PM5 ...")."""
    if rower_type == "waterrower":
        return MANUFACTURER_WATERROWER
    if name and _CONCEPT2_NAME.search(name):
        return MANUFACTURER_CONCEPT2
    if rower_type:                       # another water, air, magnetic or other rower
        return MANUFACTURER_DEVELOPMENT
    if interface in ("s4", "sr"):        # the S4 monitor and the SmartRow pulley sit on a WaterRower
        return MANUFACTURER_WATERROWER
    return MANUFACTURER_DEVELOPMENT

# base types: (number, size, struct code, invalid value)
TYPES = {
    "enum": (0x00, 1, "B", 0xFF),
    "sint8": (0x01, 1, "b", 0x7F),
    "uint8": (0x02, 1, "B", 0xFF),
    "string": (0x07, 1, "B", 0),
    "byte": (0x0D, 1, "B", 0xFF),
    "uint16": (0x84, 2, "H", 0xFFFF),
    "uint32": (0x86, 4, "I", 0xFFFFFFFF),
    "uint32z": (0x8C, 4, "I", 0),
}

# global message numbers
FILE_ID, SESSION, LAP, RECORD, EVENT, ACTIVITY, SPORT = 0, 18, 19, 20, 21, 34, 12

# message -> [(field number, name, type, scale)]
FIELDS = {
    FILE_ID: [(0, "type", "enum", 1), (1, "manufacturer", "uint16", 1), (2, "product", "uint16", 1),
              (3, "serial_number", "uint32z", 1), (4, "time_created", "uint32", 1)],
    SPORT: [(0, "sport", "enum", 1), (1, "sub_sport", "enum", 1)],
    EVENT: [(253, "timestamp", "uint32", 1), (0, "event", "enum", 1), (1, "event_type", "enum", 1),
            (4, "event_group", "uint8", 1)],
    RECORD: [(253, "timestamp", "uint32", 1), (5, "distance", "uint32", 100), (6, "speed", "uint16", 1000),
             (4, "cadence", "uint8", 1), (7, "power", "uint16", 1), (3, "heart_rate", "uint8", 1),
             (19, "total_cycles", "uint32", 1), (33, "calories", "uint16", 1)],
    LAP: [(254, "message_index", "uint16", 1), (253, "timestamp", "uint32", 1), (0, "event", "enum", 1),
          (1, "event_type", "enum", 1), (2, "start_time", "uint32", 1),
          (7, "total_elapsed_time", "uint32", 1000), (8, "total_timer_time", "uint32", 1000),
          (9, "total_distance", "uint32", 100), (10, "total_cycles", "uint32", 1),
          (11, "total_calories", "uint16", 1), (13, "avg_speed", "uint16", 1000),
          (14, "max_speed", "uint16", 1000), (15, "avg_heart_rate", "uint8", 1),
          (16, "max_heart_rate", "uint8", 1), (17, "avg_cadence", "uint8", 1),
          (18, "max_cadence", "uint8", 1), (19, "avg_power", "uint16", 1), (20, "max_power", "uint16", 1),
          (24, "lap_trigger", "enum", 1), (25, "sport", "enum", 1), (39, "sub_sport", "enum", 1),
          (37, "avg_stroke_distance", "uint16", 100), (41, "total_work", "uint32", 1)],
    SESSION: [(254, "message_index", "uint16", 1), (253, "timestamp", "uint32", 1), (0, "event", "enum", 1),
              (1, "event_type", "enum", 1), (2, "start_time", "uint32", 1), (5, "sport", "enum", 1),
              (6, "sub_sport", "enum", 1), (7, "total_elapsed_time", "uint32", 1000),
              (8, "total_timer_time", "uint32", 1000), (9, "total_distance", "uint32", 100),
              (10, "total_cycles", "uint32", 1), (11, "total_calories", "uint16", 1),
              (14, "avg_speed", "uint16", 1000), (15, "max_speed", "uint16", 1000),
              (16, "avg_heart_rate", "uint8", 1), (17, "max_heart_rate", "uint8", 1),
              (18, "avg_cadence", "uint8", 1), (19, "max_cadence", "uint8", 1),
              (20, "avg_power", "uint16", 1), (21, "max_power", "uint16", 1),
              (25, "first_lap_index", "uint16", 1), (26, "num_laps", "uint16", 1),
              (28, "trigger", "enum", 1), (42, "avg_stroke_distance", "uint16", 100),
              (48, "total_work", "uint32", 1), (64, "min_heart_rate", "uint8", 1)],
    ACTIVITY: [(253, "timestamp", "uint32", 1), (0, "total_timer_time", "uint32", 1000),
               (1, "num_sessions", "uint16", 1), (2, "type", "enum", 1), (3, "event", "enum", 1),
               (4, "event_type", "enum", 1), (5, "local_timestamp", "uint32", 1)],
}

EVENT_TIMER, EVENT_LAP, EVENT_SESSION, EVENT_ACTIVITY = 0, 9, 8, 26
EVENT_TYPE_START, EVENT_TYPE_STOP = 0, 1
EVENT_TYPE_STOP_ALL = 4
LAP_TRIGGER_DISTANCE, LAP_TRIGGER_SESSION_END = 2, 7


def manufacturer_of(data):
    """The maker in a FIT file that activity() wrote: the second value of its first message."""
    n = 14 + 6 + 3 * len(FIELDS[FILE_ID])             # file header, definition message
    return struct.unpack_from("<H", data, n + 2)[0]


def fit_time(unix_s):
    return int(unix_s) - FIT_EPOCH


def crc16(data, crc=0):
    table = (0x0000, 0xCC01, 0xD801, 0x1400, 0xF001, 0x3C00, 0x2800, 0xE401,
             0xA001, 0x6C00, 0x7800, 0xB401, 0x5000, 0x9C01, 0x8801, 0x4400)
    for byte in data:
        tmp = table[crc & 0xF]
        crc = (crc >> 4) & 0x0FFF
        crc = crc ^ tmp ^ table[byte & 0xF]
        tmp = table[crc & 0xF]
        crc = (crc >> 4) & 0x0FFF
        crc = crc ^ tmp ^ table[(byte >> 4) & 0xF]
    return crc


def _pack(typ, v, scale):
    _base, _size, code, invalid = TYPES[typ]
    if v is None:
        v = invalid
    else:
        v = int(round(v * scale))
        v = min(max(v, 0), invalid - 1) if invalid else max(v, 0)  # keep in range, never "invalid"
    return struct.pack("<" + code, v)


# Only written when the athlete has a max heart rate and / or FTP (Athlete settings on the web page)
HR_ZONE, POWER_ZONE, ZONES_TARGET = 8, 9, 7
FIELDS[HR_ZONE] = [(254, "message_index", "uint16", 1), (1, "high_bpm", "uint8", 1)]
FIELDS[POWER_ZONE] = [(254, "message_index", "uint16", 1), (1, "high_value", "uint16", 1)]
FIELDS[ZONES_TARGET] = [(1, "max_heart_rate", "uint8", 1), (3, "functional_threshold_power", "uint16", 1),
                        (5, "hr_calc_type", "enum", 1), (7, "pwr_calc_type", "enum", 1)]
HR_ZONES, POWER_ZONES = 6, 7      # zone 0 (below zone 1) to 5; power zones 1 to 7


def _extra_fields(hr, power):
    lap, sess = [], []
    if hr:
        lap.append((57, "time_in_hr_zone", "uint32", 1000, HR_ZONES))
        sess.append((65, "time_in_hr_zone", "uint32", 1000, HR_ZONES))
    if power:
        lap += [(60, "time_in_power_zone", "uint32", 1000, POWER_ZONES), (33, "normalized_power", "uint16", 1)]
        sess += [(68, "time_in_power_zone", "uint32", 1000, POWER_ZONES), (34, "normalized_power", "uint16", 1),
                 (35, "training_stress_score", "uint16", 10), (36, "intensity_factor", "uint16", 1000),
                 (45, "threshold_power", "uint16", 1)]
    return {LAP: lap, SESSION: sess}


class FitWriter:
    """Collects messages; bytes() gives the finished file."""

    def __init__(self, extra=None, developer=None):
        self.body = bytearray()
        self.local = {}         # global message number -> local message type
        self.extra = extra or {}  # global message number -> more fields (athlete settings)
        self.developer = developer or {}  # the same for developer fields (rowingfit.py)
        self.fields = {}

    def write(self, mesg, **values):
        if mesg not in self.local:
            local = len(self.local)
            if local > 15:
                raise ValueError("too many message types")
            fields = FIELDS[mesg] + self.extra.get(mesg, [])
            developer = self.developer.get(mesg, [])
            self.local[mesg] = local
            self.fields[mesg] = fields + developer
            self.body += struct.pack("<BBBHB", 0x40 | (0x20 if developer else 0) | local, 0, 0, mesg, len(fields))
            for f in fields:
                base, size, _code, _invalid = TYPES[f[2]]
                count = f[4] if len(f) > 4 else 1      # arrays (time in zones)
                self.body += struct.pack("<BBB", f[0], size * count, base)
            if developer:
                self.body += struct.pack("<B", len(developer))
                for f in developer:                    # 0: the only developer data index we use
                    self.body += struct.pack("<BBB", f[0], TYPES[f[2]][1] * (f[4] if len(f) > 4 else 1), 0)
        data = bytearray(struct.pack("<B", self.local[mesg]))
        for f in self.fields[mesg]:
            _num, name, typ, scale = f[:4]
            count = f[4] if len(f) > 4 else 1
            v = values.get(name)
            vs = (list(v or ()) + [None] * count)[:count] if count > 1 else [v]
            for v in vs:
                data += _pack(typ, v, scale)
        self.body += data

    def bytes(self):
        header = struct.pack("<BBHI4s", 14, PROTOCOL_VERSION, PROFILE_VERSION, len(self.body), b".FIT")
        header += struct.pack("<H", crc16(header))
        out = header + bytes(self.body)
        return out + struct.pack("<H", crc16(out))


def _nz(v):
    """None for 0 / missing: a value the rower doesn't send (e.g. no heart rate strap)."""
    return v if v else None


def without_power(summary, laps):
    """For a rower that doesn't send power: unknown, not 0 W."""
    none = dict.fromkeys(("avg_watts", "max_watts", "work_j"))
    return dict(summary, **none), [dict(lap, **none) for lap in laps]


def activity(summary, records, laps, manufacturer=MANUFACTURER_WATERROWER, serial=None, load=None):
    """FIT bytes for one rowing session.

    summary: dict from session.summarize() (start, end, duration_s, distance_m, strokes, kcal, ...)
    records: list of dicts (t unix s, distance_m, speed, spm, watts, hr, strokes, kcal)
    laps:    list of dicts from session.laps()
    """
    start, end = summary["start"], summary["end"]
    load = load or {}
    if not summary["max_watts"]:
        summary, laps = without_power(summary, laps)
    hr, power = load.get("hr"), load.get("power")
    w = FitWriter(_extra_fields(hr, power))
    w.write(FILE_ID, type=4, manufacturer=manufacturer, product=1, serial_number=serial,
            time_created=fit_time(start))
    if hr or power:
        w.write(ZONES_TARGET, max_heart_rate=hr and hr["highs"][-1], functional_threshold_power=power and power["ftp"],
                hr_calc_type=hr and (0 if hr["custom"] else 1), pwr_calc_type=power and 1)
        for i, high in enumerate(hr["highs"] if hr else []):
            w.write(HR_ZONE, message_index=i, high_bpm=high)
        for i, high in enumerate(power["highs"] if power else []):
            w.write(POWER_ZONE, message_index=i, high_value=high)
    w.write(SPORT, sport=SPORT_FITNESS_EQUIPMENT, sub_sport=SUB_SPORT_INDOOR_ROWING)
    w.write(EVENT, timestamp=fit_time(start), event=EVENT_TIMER, event_type=EVENT_TYPE_START, event_group=0)

    li = 0
    for r in records:
        w.write(RECORD, timestamp=fit_time(r["t"]), distance=r["distance_m"], speed=r["speed"],
                cadence=r["spm"], power=r["watts"] if summary["max_watts"] else None, heart_rate=_nz(r["hr"]),
                total_cycles=r["strokes"], calories=r["kcal"])
        while li < len(laps) and laps[li]["end"] <= r["t"]:
            write_lap(w, li, laps[li], load)
            li += 1
    while li < len(laps):
        write_lap(w, li, laps[li], load)
        li += 1

    w.write(EVENT, timestamp=fit_time(end), event=EVENT_TIMER, event_type=EVENT_TYPE_STOP_ALL, event_group=0)
    write_end(w, summary, len(laps), load)
    return w.bytes()


def write_end(w, s, num_laps, load, **more):
    """The session and activity messages. more: values of extra session fields."""
    start, end = s["start"], s["end"]
    w.write(SESSION, message_index=0, timestamp=fit_time(end), event=EVENT_SESSION, event_type=EVENT_TYPE_STOP,
            start_time=fit_time(start), sport=SPORT_FITNESS_EQUIPMENT, sub_sport=SUB_SPORT_INDOOR_ROWING,
            total_elapsed_time=s["duration_s"], total_timer_time=s["duration_s"],
            total_distance=s["distance_m"], total_cycles=s["strokes"], total_calories=s["kcal"],
            avg_speed=s["avg_speed"], max_speed=s["max_speed"],
            avg_heart_rate=_nz(s["avg_hr"]), max_heart_rate=_nz(s["max_hr"]), min_heart_rate=_nz(s["min_hr"]),
            avg_cadence=s["avg_spm"], max_cadence=s["max_spm"],
            avg_power=s["avg_watts"], max_power=s["max_watts"],
            first_lap_index=0, num_laps=num_laps, trigger=0,
            avg_stroke_distance=_nz(s["stroke_distance_m"]), total_work=s["work_j"],
            **_load_values(load, "session"), **more)
    w.write(ACTIVITY, timestamp=fit_time(end), total_timer_time=s["duration_s"], num_sessions=1, type=0,
            event=EVENT_ACTIVITY, event_type=EVENT_TYPE_STOP, local_timestamp=fit_time(end) + _utc_offset(end))


def _load_values(load, key, index=None):
    """Zone times / normalized power / IF / TSS for the session (index None) or one lap."""
    out = {}
    hr, power = load.get("hr"), load.get("power")
    if hr:
        out["time_in_hr_zone"] = hr[key] if index is None else hr[key][index]
    if power:
        p = power[key] if index is None else power[key][index]
        out["time_in_power_zone"] = p["time_s"]
        out["normalized_power"] = p["np"]
        if index is None:
            out.update(training_stress_score=p["tss"], intensity_factor=p["if"], threshold_power=power["ftp"])
    return out


def write_lap(w, index, lap, load=None, **more):
    w.write(LAP, message_index=index, timestamp=fit_time(lap["end"]), event=EVENT_LAP, event_type=EVENT_TYPE_STOP,
            start_time=fit_time(lap["start"]), total_elapsed_time=lap["time_s"], total_timer_time=lap["time_s"],
            total_distance=lap["distance_m"], total_cycles=lap["strokes"], total_calories=lap["kcal"],
            avg_speed=lap["avg_speed"], max_speed=lap["max_speed"],
            avg_heart_rate=_nz(lap["avg_hr"]), max_heart_rate=_nz(lap["max_hr"]),
            avg_cadence=lap["avg_spm"], max_cadence=lap["max_spm"],
            avg_power=lap["avg_watts"], max_power=lap["max_watts"],
            lap_trigger=lap.get("trigger", LAP_TRIGGER_DISTANCE if lap["full"] else LAP_TRIGGER_SESSION_END),
            sport=SPORT_FITNESS_EQUIPMENT, sub_sport=SUB_SPORT_INDOOR_ROWING,
            avg_stroke_distance=_nz(lap["strokes"] and lap["distance_m"] / lap["strokes"]),
            total_work=lap["work_j"], **_load_values(load or {}, "laps", index), **more)


def _utc_offset(unix_s):
    lt = time.localtime(unix_s)
    return lt.tm_gmtoff if lt.tm_gmtoff is not None else 0
