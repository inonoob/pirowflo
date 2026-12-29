"""A second FIT file of a session, after the Rowing Data Standard 1.0 of the Rowing Industry Trade
Association: https://github.com/Rowing-Industry-Trade-Association/rowing-data-standard

The normal file (fitfile.py) has one record per second, for Garmin Connect and other sports apps.
This one has one record per stroke ("stroke-boundary recording"), and carries what only rowing
programs know about in developer fields: drive length, work, force and the handle force curve of
the stroke. What the rower doesn't measure is left out; without a SmartRow that is all of these.

A record's time, distance and heart rate are from the end of the pull, with milliseconds, if the
rower tells that moment (SmartRow and S4), and else from the second the stroke was counted in. Its
other values are the last ones before the next stroke, because they can arrive a second later.
"""

import uuid

from adapters.trainings import fitfile, session
from adapters.trainings.rowing import CURVE_STEP_M

APPLICATION_ID = uuid.UUID("89e86158-6d47-5c98-9d46-7d29437f27b9")
PROTOCOL_VERSION = 1
STROKE_BOUNDARY = 1               # RecordingStrategy
HANDLE_DISTANCE_UNIFORM = 2       # InstrokeAbscissaType: mm of handle travel between two points
CURVE_POINTS = 24
INTENSITY = {"work": 0, "rest": 1, "warm": 2, "cool": 3, "easy": 0}
LAP_TRIGGER_MANUAL = 0

FIELD_DESCRIPTION, DEVELOPER_DATA_ID = 206, 207
fitfile.FIELDS[DEVELOPER_DATA_ID] = [(1, "application_id", "byte", 1, 16), (3, "developer_data_index", "uint8", 1),
                                     (4, "application_version", "uint32", 1)]
fitfile.FIELDS[FIELD_DESCRIPTION] = [(0, "developer_data_index", "uint8", 1), (1, "number", "uint8", 1),
                                     (2, "base_type", "uint8", 1), (3, "field_name", "string", 1, 32),
                                     (6, "scale", "uint8", 1), (7, "offset", "sint8", 1),
                                     (8, "units", "string", 1, 8)]

# native fields the standard asks for that the normal file doesn't have
EXTRA = {fitfile.RECORD: [(52, "cadence256", "uint16", 256), (73, "enhanced_speed", "uint32", 1000),
                          (87, "cycle_length16", "uint16", 100)],
         fitfile.LAP: [(23, "intensity", "enum", 1)]}
# developer fields: (number, name, type, scale[, points]); the units are for their description
SESSION_FIELDS = [(10, "RecordingStrategy", "uint8", 1)]
RECORD_FIELDS = [(0, "DriveLength", "uint16", 1), (1, "StrokeDriveTime", "uint16", 1),
                 (3, "StrokeRecoveryTime", "uint16", 1), (6, "AverageDriveForce", "uint16", 10),
                 (7, "PeakDriveForce", "uint16", 10), (17, "PeakForcePositionNorm", "uint16", 100),
                 (18, "PeakForcePositionAbs", "uint16", 1), (19, "StrokeWork", "uint16", 1),
                 (60, "HandleForceCurve", "uint16", 10, CURVE_POINTS), (90, "InstrokeAbscissaType", "uint8", 1),
                 (91, "InstrokeSampleInterval", "uint16", 1), (92, "InstrokePointCount", "uint8", 1),
                 (97, "TimestampMs", "uint16", 1)]
UNITS = {"StrokeDriveTime": "ms", "StrokeRecoveryTime": "ms", "TimestampMs": "ms", "DriveLength": "mm",
         "AverageDriveForce": "N", "PeakDriveForce": "N", "PeakForcePositionNorm": "%",
         "PeakForcePositionAbs": "mm", "StrokeWork": "J", "HandleForceCurve": "N", "InstrokeSampleInterval": "mm"}


def _resample(curve, length_m):
    """The curve as CURVE_POINTS points from the catch to the end of the drive. On a drive that is
    longer than the curve reaches, the points after its last value are None (not measured)."""
    out = []
    longer = length_m > len(curve) * CURVE_STEP_M
    for i in range(CURVE_POINTS):
        x = i * length_m / (CURVE_POINTS - 1) / CURVE_STEP_M
        k = int(x)
        if longer and x > len(curve) - 1:
            out.append(None)
            continue
        a = curve[k] if k < len(curve) else 0
        b = curve[k + 1] if k + 1 < len(curve) else 0
        out.append(a + (b - a) * (x - k))
    return out


def _handle(r):
    """The developer fields of a stroke, from the last record before the next one."""
    out = {}
    length, work, force, curve = r["stroke_length"] / 100, r["work"], r["force"], r.get("curve")
    if length > 0:
        out["DriveLength"] = length * 1000
    if work > 0:
        out["StrokeWork"] = work
    if length > 0 and work > 0:
        out["AverageDriveForce"] = work / length
    if force > 0:
        out["PeakDriveForce"] = force
    if curve and max(curve) > 0 and length >= CURVE_STEP_M:
        at = min(curve.index(max(curve)) * CURVE_STEP_M, length)
        out.update(PeakForcePositionNorm=at / length * 100, PeakForcePositionAbs=at * 1000,
                   HandleForceCurve=_resample(curve, length), InstrokeAbscissaType=HANDLE_DISTANCE_UNIFORM,
                   InstrokeSampleInterval=length * 1000 / (CURVE_POINTS - 1), InstrokePointCount=CURVE_POINTS)
    return out


def _moment(end, group, before, limit):
    """Time, distance, heart rate and calories at the end of a pull. before: the stroke before it, limit:
    the last record of the session (a set distance can be done in the middle of a pull)."""
    _stroke, t, metres, drive, recovery = end
    ms = int(min(max(t, before["exact"]), limit["t"]) * 1000)          # cut off, never rounded up
    near = min(group, key=lambda r: abs(r["t"] - t))
    out = {"t": ms // 1000, "exact": ms / 1000, "TimestampMs": ms % 1000, "calories": near["kcal"],
           "distance": min(max(metres, before["distance"]), limit["distance_m"]), "heart_rate": near["hr"] or None}
    if drive:
        out["StrokeDriveTime"] = drive * 1000
    if recovery:
        out["StrokeRecoveryTime"] = recovery * 1000
    return out


def strokes(records, start=0):
    """One dict of record values per stroke; None or missing = not known."""
    ends = {e[0]: e for r in records for e in r.get("ends") or ()}
    groups = []
    for r in records:
        if r["strokes"] > (groups[-1][0]["strokes"] if groups else 0):
            groups.append([r])
        elif groups:
            groups[-1].append(r)
    out, before, prev = [], None, {"exact": start, "distance": 0.0}
    for group in groups:
        first, last = group[0], group[-1]
        rowing = next((r for r in reversed(group) if r["spm"] > 0), None)     # not the pause after it
        spm, speed, watts = (rowing[k] or None for k in ("spm", "speed", "watts")) if rowing else (None,) * 3
        s = {"t": first["t"], "distance": first["distance_m"], "total_cycles": first["strokes"],
             "calories": first["kcal"], "heart_rate": first["hr"] or None, "cadence": spm, "cadence256": spm,
             "speed": speed, "enhanced_speed": speed, "power": watts,
             "cycle_length16": speed * 60 / spm if speed and spm else None}
        end = ends.get(first["strokes"])
        if end:
            s.update(_moment(end, group, prev, records[-1]))
        else:
            s["t"] = s["exact"] = max(s["t"], int(prev["exact"]))
            s["distance"] = max(s["distance"], prev["distance"])
        prev = s
        handle = (last["stroke_length"], last["work"], last["force"], last.get("curve"))
        if handle != before or not last.get("curve"):    # the same curve again: this stroke's was lost
            s.update(_handle(last))
        before = handle
        out.append(s)
    return out


def activity(summary, records, parts=None, manufacturer=fitfile.MANUFACTURER_WATERROWER):
    """FIT bytes, or None without strokes. records: all seconds of the session, t in unix s;
    parts: [[kind, end in s, end in m], ...] of a training made of parts (one lap each)."""
    rows = strokes(records, summary["start"])
    if not rows:
        return None
    start, end = summary["start"], summary["end"]
    if parts:
        laps = [dict(lap, trigger=LAP_TRIGGER_MANUAL) for lap in session.part_laps(records, start, parts)]
    else:
        laps = session.laps(records, start)
    if not summary["max_watts"]:              # a rower that doesn't send power: unknown, not 0 W
        summary = dict(summary, avg_watts=None, max_watts=None, work_j=None)
        laps = [dict(lap, avg_watts=None, max_watts=None, work_j=None) for lap in laps]
    used = [f for f in RECORD_FIELDS if any(f[1] in r for r in rows)]
    w = fitfile.FitWriter(EXTRA, {fitfile.RECORD: used, fitfile.SESSION: SESSION_FIELDS})
    w.write(fitfile.FILE_ID, type=4, manufacturer=manufacturer, product=1, time_created=fitfile.fit_time(start))
    w.write(DEVELOPER_DATA_ID, application_id=APPLICATION_ID.bytes, developer_data_index=0,
            application_version=PROTOCOL_VERSION)
    for f in SESSION_FIELDS + used:
        w.write(FIELD_DESCRIPTION, developer_data_index=0, number=f[0], base_type=fitfile.TYPES[f[2]][0],
                field_name=f[1].encode(), scale=f[3], offset=0, units=UNITS.get(f[1], "").encode())
    w.write(fitfile.SPORT, sport=fitfile.SPORT_FITNESS_EQUIPMENT, sub_sport=fitfile.SUB_SPORT_INDOOR_ROWING)
    w.write(fitfile.EVENT, timestamp=fitfile.fit_time(start), event=fitfile.EVENT_TIMER,
            event_type=fitfile.EVENT_TYPE_START, event_group=0)
    events = [(r["exact"], 0, i) for i, r in enumerate(rows)] + [(lap["end"], 1, i) for i, lap in enumerate(laps)]
    for _t, is_lap, i in sorted(events):
        if is_lap:
            fitfile.write_lap(w, i, laps[i], intensity=INTENSITY[laps[i].get("kind", "work")])
        else:
            r = rows[i]
            w.write(fitfile.RECORD, timestamp=fitfile.fit_time(r["t"]),
                    **{k: v for k, v in r.items() if k not in ("t", "exact")})
    w.write(fitfile.EVENT, timestamp=fitfile.fit_time(end), event=fitfile.EVENT_TIMER,
            event_type=fitfile.EVENT_TYPE_STOP_ALL, event_group=0)
    fitfile.write_end(w, summary, len(laps), {}, RecordingStrategy=STROKE_BOUNDARY)
    return w.bytes()
