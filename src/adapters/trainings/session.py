"""Turn the rower's live values into training sessions: when one starts and ends, 1 s records,
500 m laps and a summary.

The rower adapters send running totals (distance, strokes, calories) that start at whatever the
monitor shows. A session starts when the distance or the stroke count goes up and counts from
there. It ends when PiRowFlo stops, on End workout (adapters/workout.py), when the training set on
the rowing page is done, when the monitor is reset (totals go down), or after IDLE_END_S without
moving. Trailing idle seconds are cut off.
Sessions shorter than MIN_DISTANCE_M are not kept.

The baseline is the first reading that holds the rower's real totals. Values = None means there
are none yet (rower not connected, or no data from it yet); the adapters then send placeholder
zeros, and a baseline taken from those would count everything the rower already shows (an app
whose session is already running, a monitor not reset) as rowed in one second.
"""

import time

SPLIT_M = 500
IDLE_END_S = 300          # 5 min without moving ends the session (time for a break between intervals)
MIN_DISTANCE_M = 100      # shorter sessions (a test pull on the handle) are not saved
# After the finish of a set training, or Stop session, the wheel still turns and a few strokes follow. They are not a
# new session, unless the rower goes on for this many strokes or metres, or rests and rows again.
RUN_OUT_STROKES = 5
RUN_OUT_M = 100
RUN_OUT_REST_S = 5
START_EARLY_S = 2         # the pull that starts a session can be over a bit before its first record
RESET_TOLERANCE_M = 10    # distance going down by more than this = the monitor was reset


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
        "spm": _num(values["spm"] if "spm" in values else _num(values.get("stroke_rate")) / 2),     # stroke_rate: 0.5/min units
        "watts": _num(values.get("watts")),
        "hr": int(_num(values.get("heart_rate"))),
        "speed": 500.0 / pace if 0 < pace < 3600 else 0.0,     # m/s from the pace (s per 500 m)
        # SmartRow and PM5 only (0 = unknown)
        "stroke_length": _num(values.get("stroke_length")),
        "work": _num(values.get("work")),
        "force": _num(values.get("force")),
        "curve": values.get("force_curve") or None,
        # the average of the last strokes in s, S4, SmartRow and PM5 (0 = unknown)
        "drive": _num(values.get("drive_time")),
        "recovery": _num(values.get("recovery_time")),
        "ends": values.get("stroke_ends") or (),             # SmartRow, S4 and PM5, see _new_ends()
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
        self.last_end = 0         # the last stroke _new_ends() gave
        self.run_out = None       # [(sample, now), ...] after the finish of a set training
        self.end_reason = None    # why the last session ended: "reset", "idle" or the caller's reason

    @property
    def active(self):
        return self.records is not None

    @property
    def short(self):
        """The running session would not be kept if it ended now."""
        return self.active and self.records[-1]["distance_m"] < self.min_distance_m

    def feed(self, values, now):
        """values: the adapters' dict (or None), now: time.monotonic(). Returns a session or None."""
        if values and values.get("totals_known") is False:
            values = None                 # FTMS: the distance has not arrived yet
        cur = sample(values) if values else None
        done = None
        if self.active:
            if cur and self.last and (cur["distance_m"] < self.last["distance_m"] - RESET_TOLERANCE_M
                                      or cur["strokes"] < self.last["strokes"] - 5):
                done = self.finish("reset")   # monitor reset: a new session may start from here
                self.base = self.last = cur
                return done
            if cur:
                moved = cur["distance_m"] > self.last["distance_m"] or cur["strokes"] > self.last["strokes"]
                self._record(cur, now)
                if moved:
                    self.last_move = now
                self.last = cur
            if now - self.last_move >= self.idle_end_s:
                done = self.finish("idle")
            return done
        if cur is None:
            self.base = self.last = self.run_out = None  # no real totals: the next ones are the baseline
            return None
        if self.base is None or cur["distance_m"] < self.base["distance_m"] or cur["strokes"] < self.base["strokes"]:
            self.base = cur               # first values, or reset while idle
            self.run_out = None
        elif self.run_out is not None:
            self._run_out(cur, now)
        elif cur["distance_m"] > self.base["distance_m"] or cur["strokes"] > self.base["strokes"]:
            self.records = []
            self.start_t = now - 1
            self.last_move = now
            self._record(cur, now)
        self.last = cur
        return None

    def _run_out(self, cur, now):
        """After the finish: a new session starts with the first stroke after a rest, or once the
        rower has gone on for a while (it then counts from the finish)."""
        count = "strokes" if cur["strokes"] else "distance_m"      # some rowers send no strokes
        rested = now - self.last_move >= RUN_OUT_REST_S
        if cur[count] > self.last[count]:
            if rested:
                self.base, self.run_out = self.last, []
            self.last_move = now
            self.run_out.append((cur, now))
            if (rested or cur["strokes"] - self.base["strokes"] >= RUN_OUT_STROKES
                    or cur["distance_m"] - self.base["distance_m"] >= RUN_OUT_M):
                self.records, rowed, self.run_out = [], self.run_out, None
                self.start_t = rowed[0][1] - 1
                for c, t in rowed:
                    self._record(c, t)
        elif rested or not self.run_out:         # the wheel may still turn: that doesn't count
            self.base = cur
            self.run_out = None if rested and cur["distance_m"] == self.last["distance_m"] else []
        else:
            self.run_out.append((cur, now))

    def _record(self, cur, now):
        b = self.base
        r = dict(cur)
        if not self.records:
            self.last_end = 0
        ends = self._new_ends(r.pop("ends"), b)
        if ends:
            r["ends"] = ends
        r["t"] = now
        r["distance_m"] = max(0.0, cur["distance_m"] - b["distance_m"])
        r["strokes"] = max(0, cur["strokes"] - b["strokes"])
        r["kcal"] = max(0.0, cur["kcal"] - b["kcal"])
        self.records.append(r)
        self.last_t = now

    def _new_ends(self, ends, base):
        """The strokes whose pull ended since the last record: [stroke, moment, distance, drive in s, recovery in s],
        counted from the start of the session. ends: the last few from the adapter, with time.monotonic()
        and the monitor's totals; drive and recovery are None if the rower doesn't tell."""
        out = []
        for stroke, t, metres, drive, recovery in ends:
            stroke -= base["strokes"]
            if stroke > self.last_end and t >= self.start_t - START_EARLY_S:      # older: from before a reset
                self.last_end = stroke
                out.append([stroke, t, max(0.0, metres - base["distance_m"]), drive, recovery])
        return out

    def finish(self, reason="stop"):
        """End the running session (PiRowFlo stops, End workout). Returns it, or None if too short
        / none."""
        if not self.active:
            return None
        self.end_reason = reason
        self.run_out = None
        records, start = self.records, self.start_t
        # monotonic -> wall clock, at the end (the Pi's clock may have been set by NTP meanwhile)
        offset = self.wall() - self.last_t
        self.records = None
        self.base = self.last
        last_move = self.last_move
        if reason == "done":
            # a set training can end with a pause: that belongs to it
            last_move, self.run_out, self.last_move = self.last_t, [], self.last_t
        elif reason == "end":
            self.run_out, self.last_move = [], self.last_t       # the wheel still turns here too
        return close(records, start, last_move, offset, self.min_distance_m)


def close(records, start, last_move, offset, min_distance_m=MIN_DISTANCE_M):
    """A finished session dict without its idle end, or None if too short. offset: what makes the
    records' t and start unix times."""
    records = [r for r in records if r["t"] <= last_move]
    if not records or records[-1]["distance_m"] < min_distance_m:
        return None
    for r in records:
        r["t"] = int(round(r["t"] + offset))
        if r.get("ends"):                # these keep their decimals
            r["ends"] = [[e[0], e[1] + offset] + e[2:] for e in r["ends"]]
    return build(records, int(round(start + offset)))


def last_move(records):
    """When the distance or the stroke count went up for the last time."""
    out, last = None, None
    for r in records:
        if last is None or r["distance_m"] > last["distance_m"] or r["strokes"] > last["strokes"]:
            out = r["t"]
        last = r
    return out


def _avg(vals):
    vals = [v for v in vals if v > 0]
    return sum(vals) / len(vals) if vals else 0


def _max(vals):
    return max(vals) if vals else 0


def average_pull(records):
    """{"drive_s": ..., "recovery_s": ...}, or {} if the rower doesn't tell."""
    drive, recovery = (_avg([r.get(k, 0) for r in records]) for k in ("drive", "recovery"))
    return {"drive_s": round(drive, 2), "recovery_s": round(recovery, 2)} if drive and recovery else {}


def average_rate(rs):
    """The average stroke rate while rowing, with one decimal (always a float, see store.fine_rate)."""
    return round(float(_avg([r["spm"] for r in rs])), 1)


def _stats(rs):
    moving = [r for r in rs if r["speed"] > 0 or r["spm"] > 0] or rs
    hrs = [r["hr"] for r in rs if r["hr"] > 0]
    return {
        "avg_spm": average_rate(moving), "max_spm": round(_max([r["spm"] for r in rs])),
        "avg_watts": round(_avg([r["watts"] for r in moving])), "max_watts": round(_max([r["watts"] for r in rs])),
        "avg_hr": round(_avg(hrs)), "max_hr": _max(hrs), "min_hr": min(hrs) if hrs else 0,
        "max_speed": _max([r["speed"] for r in rs]),
        "work_j": round(sum(r["watts"] for r in rs)),   # one record per second: W x 1 s
    }


def laps(records, start, split_m=SPLIT_M):
    """500 m laps, each exactly 500 m: a rower sends its distance in steps, so the moment of each mark is
    calculated from the records before and after it. The rest is a last, shorter lap, if it has any metres."""
    out = []
    prev = before = {"t": start, "distance_m": 0.0, "strokes": 0, "kcal": 0.0}
    chunk = []
    mark = split_m
    for r in records:
        counted = False
        while r["distance_m"] >= mark:
            end = _at_mark(before, r, mark)
            if end["t"] >= r["t"] and not counted:      # a record on the mark itself still belongs to this lap
                chunk.append(r)
                counted = True
            out.append(_lap(prev, end, chunk or [r], True))
            prev, chunk = end, []
            mark += split_m
        if not counted:
            chunk.append(r)
        before = r
    last = records[-1] if records else prev
    if last["distance_m"] > prev["distance_m"] or (not out and last["t"] > prev["t"]):
        out.append(_lap(prev, last, chunk or [last], False))
    return out


def _at_mark(a, b, metres):
    """The totals at a distance between two records."""
    step = b["distance_m"] - a["distance_m"]
    part = (metres - a["distance_m"]) / step if step > 0 else 1
    if part >= 1:
        return dict(b, distance_m=metres)
    return {"t": a["t"] + (b["t"] - a["t"]) * part, "distance_m": metres,
            "strokes": a["strokes"] + int((b["strokes"] - a["strokes"]) * part),
            "kcal": a["kcal"] + (b["kcal"] - a["kcal"]) * part}


def part_laps(records, start, parts):
    """One lap per part of a training, with its "kind"; parts: [[kind, end in s, end in m], ...].
    What was rowed after the last part is a lap of its own."""
    out = []
    prev = {"t": start, "distance_m": 0.0, "strokes": 0, "kcal": 0.0}
    i = 0
    for kind, seconds in [(p[0], p[1]) for p in parts] + [("work", float("inf"))]:
        chunk = []
        while i < len(records) and records[i]["t"] - start <= seconds + 0.5:
            chunk.append(records[i])
            i += 1
        if chunk and chunk[-1]["t"] > prev["t"]:
            out.append(dict(_lap(prev, chunk[-1], chunk, False), kind=kind))
            prev = chunk[-1]
    return out


def _lap(prev, end, rs, full):
    lap = _stats(rs)
    dist = end["distance_m"] - prev["distance_m"]
    t = end["t"] - prev["t"]
    if t <= 0:
        t = 1
    lap.update(start=prev["t"], end=end["t"], time_s=round(t, 2), distance_m=round(dist, 1),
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
    extras.update(average_pull(records))
    s["extras"] = extras
    return {"summary": s, "laps": laps(records, start), "records": records}
