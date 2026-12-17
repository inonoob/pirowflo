"""Turn the rower's live values into training sessions: when one starts and ends, 1 s records,
500 m laps and a summary.

The rower adapters send running totals (distance, strokes, calories) that start at whatever the
monitor shows. A session starts when the distance or the stroke count goes up and counts from
there. It ends when PiRowFlo stops, when the monitor is reset (totals go down), or after
IDLE_END_S without moving. Trailing idle seconds are cut off. Sessions shorter than
MIN_DISTANCE_M or MIN_DURATION_S are not kept.

A jump in the totals that no rower can do in that time (more than MAX_SPEED_M_S, or
MAX_STROKES_S strokes a second) is not rowing: the rower or app was connected while it already
showed a distance, or it sent its totals late. Such a jump moves the baseline instead of adding
to the session.
"""

import time

SPLIT_M = 500
IDLE_END_S = 300          # 5 min without moving ends the session (time for a break between intervals)
MIN_DISTANCE_M = 100      # shorter sessions (a test pull on the handle) are not saved
RESET_TOLERANCE_M = 10    # distance going down by more than this = the monitor was reset
MIN_DURATION_S = 30       # a session must also last this long
MAX_SPEED_M_S = 10        # faster than any rower (world record pace is about 6 m/s)
MAX_STROKES_S = 3         # more strokes per second than anyone rows


def _num(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return 0.0
    return v if v == v and v not in (float("inf"), float("-inf")) else 0.0


def sample(values):
    """The parts of the adapters' value dict a session needs, in plain units."""
    pace = _num(values.get("instantaneous pace"))
    return {
        "distance_m": _num(values.get("total_distance_m")),
        "strokes": int(_num(values.get("total_strokes"))),
        "kcal": _num(values.get("total_kcal")),
        "spm": _num(values.get("stroke_rate")) / 2,          # adapters send 0.5/min units
        "watts": _num(values.get("watts")),
        "hr": int(_num(values.get("heart_rate"))),
        "speed": 500.0 / pace if 0 < pace < 3600 else 0.0,     # m/s from the pace (s per 500 m)
        # SmartRow only (0 = unknown)
        "stroke_length": _num(values.get("stroke_length")),
        "work": _num(values.get("work")),
        "force": _num(values.get("force")),
    }


class Tracker:
    """Feed it the latest values once a second; it hands back a finished session dict."""

    def __init__(self, idle_end_s=IDLE_END_S, min_distance_m=MIN_DISTANCE_M, wall=time.time):
        self.idle_end_s = idle_end_s
        self.min_distance_m = min_distance_m
        self.wall = wall
        self.base = None          # totals when the session started (or the last values while idle)
        self.last = None
        self.records = None       # list while a session runs
        self.last_move = None
        self.start_t = None
        self.last_t = None
        self.last_feed = None     # when values last came in

    def _jump(self, ref, cur, now):
        """True if cur moved further from ref than rowing can since the last values."""
        dt = max(now - self.last_feed, 1) if self.last_feed is not None else 1
        return (cur["distance_m"] - ref["distance_m"] > MAX_SPEED_M_S * dt + 5
                or cur["strokes"] - ref["strokes"] > MAX_STROKES_S * dt + 2)

    @property
    def active(self):
        return self.records is not None

    def feed(self, values, now):
        """values: the adapters' dict (or None), now: time.monotonic(). Returns a session or None."""
        cur = sample(values) if values else None
        try:
            return self._feed(cur, now)
        finally:
            if cur is not None:
                self.last_feed = now

    def _feed(self, cur, now):
        done = None
        if self.active:
            if cur and self.last and (cur["distance_m"] < self.last["distance_m"] - RESET_TOLERANCE_M
                                      or cur["strokes"] < self.last["strokes"] - 5):
                done = self.finish()          # monitor reset: a new session may start from here
                self.base = self.last = cur
                return done
            if cur and self._jump(self.last, cur, now):
                b = self.base = dict(self.base)   # keep the session's distance where it was
                for k in ("distance_m", "strokes", "kcal"):
                    b[k] += max(0, cur[k] - self.last[k])
            if cur:
                moved = cur["distance_m"] > self.last["distance_m"] or cur["strokes"] > self.last["strokes"]
                self._record(cur, now)
                if moved:
                    self.last_move = now
                self.last = cur
            if now - self.last_move >= self.idle_end_s:
                done = self.finish()
            return done
        if cur is None:
            return None
        if self.base is None or cur["distance_m"] < self.base["distance_m"] or cur["strokes"] < self.base["strokes"]:
            self.base = cur               # first values, or reset while idle
        elif self._jump(self.last or self.base, cur, now):
            self.base = cur               # connected mid-row or totals came late: not rowing
        elif cur["distance_m"] > self.base["distance_m"] or cur["strokes"] > self.base["strokes"]:
            self.records = []
            self.start_t = now - 1
            self.last_move = now
            self._record(cur, now)
        self.last = cur
        return None

    def _record(self, cur, now):
        b = self.base
        r = dict(cur)
        r["t"] = now
        r["distance_m"] = max(0.0, cur["distance_m"] - b["distance_m"])
        r["strokes"] = max(0, cur["strokes"] - b["strokes"])
        r["kcal"] = max(0.0, cur["kcal"] - b["kcal"])
        self.records.append(r)
        self.last_t = now

    def finish(self):
        """End the running session (PiRowFlo stops). Returns it, or None if too short / none."""
        if not self.active:
            return None
        records = [r for r in self.records if r["t"] <= self.last_move]
        start = self.start_t
        self.records = None
        self.base = self.last
        if (not records or records[-1]["distance_m"] < self.min_distance_m
                or records[-1]["t"] - start < MIN_DURATION_S):
            return None
        offset = self.wall() - self.last_t      # monotonic -> wall clock, at the end (the Pi's clock
        for r in records:                        # may have been set by NTP during the session)
            r["t"] = int(round(r["t"] + offset))
        start = int(round(start + offset))
        return build(records, start)


def _avg(vals):
    vals = [v for v in vals if v > 0]
    return sum(vals) / len(vals) if vals else 0


def _max(vals):
    return max(vals) if vals else 0


def _stats(rs):
    moving = [r for r in rs if r["speed"] > 0 or r["spm"] > 0] or rs
    hrs = [r["hr"] for r in rs if r["hr"] > 0]
    return {
        "avg_spm": round(_avg([r["spm"] for r in moving])), "max_spm": round(_max([r["spm"] for r in rs])),
        "avg_watts": round(_avg([r["watts"] for r in moving])), "max_watts": round(_max([r["watts"] for r in rs])),
        "avg_hr": round(_avg(hrs)), "max_hr": _max(hrs), "min_hr": min(hrs) if hrs else 0,
        "max_speed": _max([r["speed"] for r in rs]),
        "work_j": round(sum(r["watts"] for r in rs)),   # one record per second: W x 1 s
    }


def laps(records, start, split_m=SPLIT_M):
    """500 m laps: a lap closes on the first record at or past each 500 m mark; the rest is a last,
    shorter lap."""
    out = []
    prev = {"t": start, "distance_m": 0.0, "strokes": 0, "kcal": 0.0}
    chunk = []
    mark = split_m
    for r in records:
        chunk.append(r)
        if r["distance_m"] >= mark:
            out.append(_lap(prev, r, chunk, True))
            prev, chunk = r, []
            while mark <= r["distance_m"]:
                mark += split_m
    if chunk and (chunk[-1]["distance_m"] - prev["distance_m"] > 0 or chunk[-1]["t"] > prev["t"]):
        out.append(_lap(prev, chunk[-1], chunk, False))
    return out


def _lap(prev, end, rs, full):
    lap = _stats(rs)
    dist = end["distance_m"] - prev["distance_m"]
    t = max(end["t"] - prev["t"], 1)
    lap.update(start=prev["t"], end=end["t"], time_s=t, distance_m=round(dist, 1),
               strokes=end["strokes"] - prev["strokes"], kcal=round(end["kcal"] - prev["kcal"]),
               avg_speed=dist / t, full=full, end_distance_m=round(end["distance_m"]),
               pace_s=round(t * 500 / dist, 1) if dist > 0 else 0)
    return lap


def build(records, start):
    """Session dict: summary, laps and records (records are only needed for the FIT file)."""
    last = records[-1]
    duration = max(last["t"] - start, 1)
    s = _stats(records)
    dist = last["distance_m"]
    s.update(start=start, end=last["t"], duration_s=duration, distance_m=round(dist, 1),
             strokes=last["strokes"], kcal=round(last["kcal"]),
             avg_speed=dist / duration, pace_s=round(duration * 500 / dist, 1) if dist > 0 else 0,
             stroke_distance_m=round(dist / last["strokes"], 2) if last["strokes"] else 0)
    extras = {}
    sl = _avg([r["stroke_length"] for r in records])
    if sl:
        extras["stroke_length_cm"] = round(sl)
    wk = _avg([r["work"] for r in records])
    if wk:
        extras["work_j"] = round(wk)
    fmax = _max([r["force"] for r in records])
    if fmax:
        extras["force_n"] = round(fmax)
    s["extras"] = extras
    return {"summary": s, "laps": laps(records, start), "records": records}
