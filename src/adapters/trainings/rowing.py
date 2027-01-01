"""The rowing page's side of a training: the plan (distance, time, pyramid, HIIT, own steps), and what its
summary and progress pages show of a finished session.

The rowing page (web/static/rowing.*) runs the countdown itself. It leaves the plan in PLAN_FILE
and adds the end of each part ("marks") while rowing. The recorder follows the plan as well
(PlanFollower) and ends the session when the last part is done, also with the page closed. Then it
takes the plan and analyze() works out the summary from the 1 s records: averages and peaks, time
in zones, the power curve and the force curve. That is kept in the training's .json as "rowing".

A plan belongs to the session that starts after it was made. A session without a plan (rowed
without the rowing page) is analyzed as "free".
"""

import json
import logging
import os
import time

from adapters import athletes
from adapters.trainings import own, session as sessions

logger = logging.getLogger(__name__)

PLAN_FILE = os.environ.get("PIROWFLO_PLAN_FILE", "/tmp/pirowflo-plan.json")
PLAN_MAX_AGE_S = 3600       # a plan not started within an hour is forgotten
TYPES = ("free", "distance", "time", "pyramid", "hiit", "steps")
BLOCKS = ("pyramid", "hiit", "steps")            # trainings made of parts
KINDS = ("warm", "work", "rest", "cool", "easy")  # easy: a calm step of your own steps
MAX_PARTS = 200

CURVE_STEP_M = 0.0625       # handle travel between two points of the force curve
BEST_FOR_S = (10, 60, 300, 600, 1200, 3600)   # the power curve
# rows without a plan count as one of these distances when they end within 2 % + 10 m after it
DISTANCES = (500, 1000, 2000, 5000, 6000, 10000, 15000, 20000, 21097, 42195)


# --- the plan ------------------------------------------------------------------------------

def _number(v, lo, hi):
    v = float(v)
    if not lo <= v <= hi:
        raise ValueError("%r is out of range" % (v,))
    return v


def clean_plan(body):
    """The parts of a plan from the web page that are kept; ValueError if it makes no sense."""
    if not isinstance(body, dict) or body.get("type") not in TYPES:
        raise ValueError("unknown training")
    parts = body.get("parts") or []
    if not isinstance(parts, list) or len(parts) > MAX_PARTS:
        raise ValueError("too many parts")
    out = []
    for p in parts:
        if not isinstance(p, dict) or p.get("k") not in KINDS:
            raise ValueError("unknown part")
        s, m = p.get("s") or 0, p.get("m") or 0
        if bool(s) == bool(m):
            raise ValueError("a part needs a time or a distance")
        part = {"k": p["k"]}
        if s:
            part["s"] = _number(s, 1, 36000)
        else:
            part["m"] = _number(m, 1, 100000)
        out.append(part)
    if (body["type"] == "free") != (not out):
        raise ValueError("this training needs parts")
    plan, name = {"type": body["type"], "parts": out}, own.name_of(body.get("name"))
    if body.get("test"):
        if body["test"] != "ftp" or body["type"] != "time" or sum(p.get("s", 0) for p in out) != 1200:
            raise ValueError("the FTP test takes 20 minutes")
        plan["test"] = "ftp"                # see ftp.py
    return dict(plan, name=name) if name and body["type"] in BLOCKS else plan      # as it was saved, see own.py


def _read(path=None):
    try:
        with open(path or PLAN_FILE) as f:
            data = json.load(f)
        return data if isinstance(data, dict) and data.get("type") in TYPES else None
    except (OSError, ValueError):
        return None


def _write(data, path=None):
    path = path or PLAN_FILE
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def save_plan(body, path=None, now=None):
    plan = clean_plan(body)
    plan.update(time=time.time() if now is None else now, marks=[], result=None)
    _write(plan, path)
    return plan


def progress(body, path=None):
    """The page's times: marks = [[seconds, metres], ...] at the end of each part, result = the
    finished distance or time. Nothing happens without a plan (the session was saved already)."""
    plan = _read(path)
    if not plan or plan.get("time") != body.get("time"):
        return False
    marks = body.get("marks") or []
    if not isinstance(marks, list) or len(marks) > len(plan["parts"]):
        raise ValueError("bad marks")
    marks = [[_number(t, 0, 90000), _number(d, 0, 500000)] for t, d in marks]
    if marks != sorted(marks):
        raise ValueError("bad marks")
    r = body.get("result")
    plan.update(marks=marks, result=[_number(r[0], 1, 90000), _number(r[1], 1, 500000)] if r else None)
    _write(plan, path)
    return True


def forget_plan(path=None):
    try:
        os.remove(path or PLAN_FILE)
    except OSError:
        pass


def read_plan(start, path=None):
    """The plan of the session that started at start (unix s), or None."""
    plan = _read(path)
    # a plan made after the session started is for the next one
    return plan if plan and -2 <= start - plan.get("time", 0) <= PLAN_MAX_AGE_S else None


def take_plan(start, path=None):
    """The same, for the end of the session: it is used only once."""
    plan = _read(path)
    if not plan or start - plan.get("time", 0) < -2:
        return None
    out = read_plan(start, path)
    forget_plan(path)
    return out


class PlanFollower:
    """Tells the recorder when the running session has done all parts of its plan. It only looks
    at the newest record, so a long training costs the Pi nothing."""

    def __init__(self, path=None):
        self.path = path
        self.reset()

    def reset(self):
        """No session is running (any more)."""
        self.stamp = self.plan = None
        self.ends = []            # [[seconds, metres], ...] of the parts done so far
        self.last = (0.0, 0.0)

    def _load(self, start):
        """Read the plan again when the page changed it."""
        try:
            info = os.stat(self.path or PLAN_FILE)
        except OSError:
            self.stamp = self.plan = None
            return
        stamp = (info.st_mtime_ns, info.st_ino)
        if stamp != self.stamp:
            self.stamp, self.plan = stamp, read_plan(start, self.path)

    def done(self, seconds, metres, start):
        """seconds, metres: rowed in this session so far; start: when it began (unix s)."""
        self._load(start)
        parts = self.plan["parts"] if self.plan else []
        if not parts:
            return False
        marks = self.plan.get("marks") or []
        if len(marks) >= len(parts):
            return True                     # the page saw the finish
        if len(self.ends) >= len(parts):
            return True                     # seen here a second ago; the page had time to send its times
        if len(marks) > len(self.ends):
            self.ends = [list(m) for m in marks]
        t0, d0 = self.last
        while len(self.ends) < len(parts):
            p, (t, d) = parts[len(self.ends)], self.ends[-1] if self.ends else (0.0, 0.0)
            # how much of the step since the last record belongs to this part
            goal, a, b = (t + p["s"], t0, seconds) if "s" in p else (d + p["m"], d0, metres)
            if b < goal:
                break
            f = min(max((goal - a) / (b - a), 0), 1) if b > a else 1
            self.ends.append([goal, d0 + (metres - d0) * f] if "s" in p else [t0 + (seconds - t0) * f, goal])
        self.last = (seconds, metres)
        return False


# --- the analysis --------------------------------------------------------------------------

def _at_distance(records, start, metres):
    """Seconds from the start to a distance, between the two records around it; None if not reached."""
    t0, d0 = start, 0.0
    for r in records:
        if r["distance_m"] >= metres:
            step = r["distance_m"] - d0
            return t0 + (r["t"] - t0) * ((metres - d0) / step if step else 1) - start
        t0, d0 = r["t"], r["distance_m"]
    return None


def _at_time(records, start, seconds):
    """Metres rowed after some seconds; None if the session was shorter."""
    t0, d0 = 0, 0.0
    for r in records:
        t = r["t"] - start
        if t >= seconds:
            return d0 + (r["distance_m"] - d0) * ((seconds - t0) / (t - t0) if t > t0 else 1)
        t0, d0 = t, r["distance_m"]
    return None


def part_ends(records, start, parts, marks=()):
    """[[seconds, metres], ...] at the end of every part that was finished: the page's marks (it
    knows about skipped parts), then as far as the records go."""
    ends = [list(m) for m in marks[:len(parts)]]
    t, d = ends[-1] if ends else (0.0, 0.0)
    for p in parts[len(ends):]:
        if "s" in p:
            t2 = t + p["s"]
            d2 = _at_time(records, start, t2)
        else:
            d2 = d + p["m"]
            t2 = _at_distance(records, start, d2)
        if t2 is None or d2 is None:
            break
        t, d = t2, d2
        ends.append([round(t, 1), round(d, 1)])
    return ends


def per_second(records, start, key):
    """One value per second since the start; a second without a record keeps the one before."""
    out, last = [], records[0][key] if records else 0
    for r in records:
        n = r["t"] - start
        while len(out) < n - 1:
            out.append(last)
        if len(out) < n:
            out.append(r[key])
        last = r[key]
    return out


def best_average(values, seconds):
    if not values or len(values) < seconds:
        return None
    total = best = sum(values[:seconds])
    for i in range(seconds, len(values)):
        total += values[i] - values[i - seconds]
        best = max(best, total)
    return best / seconds


def _thin(values, points):
    """[[second, value], ...]: the averages of at most `points` equal pieces."""
    n = min(points, len(values))
    out, a = [], 0
    for i in range(n):
        b = (i + 1) * len(values) // n
        out.append([b, round(sum(values[a:b]) / (b - a))])
        a = b
    return out


def _zones(values, highs):
    """Seconds in zones 1.. (below zone 1 counts as zone 1)."""
    out = [0] * len(highs)
    for v in values:
        out[next((i for i, h in enumerate(highs) if v <= h), len(highs) - 1)] += 1
    return out


def _strokes(records):
    """The strokes with a force curve; a curve stays the same until the next stroke."""
    out, last = [], None
    for r in records:
        curve = r.get("curve")
        if curve and curve != last and max(curve) > 0 and r["stroke_length"] > 0:
            out.append({"f": curve, "len": r["stroke_length"] / 100, "work": r["work"], "peak": max(curve)})
        last = curve or last
    return out


def force_curves(records):
    """The average stroke and the strongest one (most work); None without a SmartRow."""
    strokes = _strokes(records)
    if not strokes:
        return None
    n = len(strokes)
    points = [sum(s["f"][i] if i < len(s["f"]) else 0 for s in strokes) / n for i in range(24)]
    avg = {"f": points, "len": sum(s["len"] for s in strokes) / n, "work": sum(s["work"] for s in strokes) / n,
           "peak": max(points)}
    best = max(strokes, key=lambda s: s["work"])

    def short(s):
        return {"f": [round(x) for x in s["f"]], "len": round(s["len"], 2), "work": round(s["work"]),
                "peak": round(s["peak"]), "at": round(s["f"].index(s["peak"]) * CURVE_STEP_M / s["len"] * 100)}
    return {"avg": short(avg), "best": short(best), "count": n}


def analyze(session, plan=None, athlete=None):
    """What the summary page shows (see the top of this file)."""
    records, start = session["records"], session["summary"]["start"]
    planned = bool(plan)                    # started on the rowing page, "Just row" too
    plan = plan or {"type": "free", "parts": []}
    parts, kind = plan["parts"], plan["type"]
    whole = kind in ("distance", "time")
    ends = part_ends(records, start, parts, plan.get("marks") or [])
    done = bool(parts) and len(ends) == len(parts)
    seconds, metres = records[-1]["t"] - start, records[-1]["distance_m"]
    if done and whole:                      # rowing on after the finish doesn't count
        seconds, metres = ends[-1]
        r = plan.get("result")
        if r and abs(r[0] - seconds) <= 5 and abs(r[1] - metres) <= 25:
            seconds, metres = r             # the time the rower saw
        if kind == "distance":
            metres = sum(p["m"] for p in parts)
        else:
            seconds = sum(p["s"] for p in parts)
    counted = [r for r in records if r["t"] - start <= seconds + 0.5] or records[:1]
    # average over the parts that were rowed hard (all of it without parts)
    spans, hard = [], []
    for i, p in enumerate(parts):
        t0, d0 = ends[i - 1] if 0 < i <= len(ends) else (0, 0) if i == 0 else (None, None)
        if t0 is None:
            break
        t1, d1 = ends[i] if i < len(ends) else (records[-1]["t"] - start, records[-1]["distance_m"])
        if p["k"] == "work" and t1 > t0:
            spans.append((t0, t1))
            if d1 - d0 >= 20:
                hard.append(round((t1 - t0) / (d1 - d0) * 500, 1))
    if not parts:
        hard = [l["pace_s"] for l in session["laps"] if l["full"]]
        effort = counted
    else:
        effort = [r for r in counted if any(a < r["t"] - start <= b + 0.5 for a, b in spans)] or counted
    watts = per_second(counted, start, "watts")
    hrs = [r["hr"] for r in counted if r["hr"] > 0]
    seconds = max(seconds, 1)
    out = {
        "type": kind, "planned": planned, "done": done, "time_s": round(seconds, 1), "distance_m": round(metres, 1),
        "target": (sum(p.get("m", 0) for p in parts) if kind == "distance" else
                   sum(p.get("s", 0) for p in parts) if kind == "time" else None),
        # trainings with the same parts are compared with each other
        "same": ",".join("%s%g%s" % (p["k"][0], p.get("s") or p["m"], "s" if "s" in p else "m") for p in parts)
                if parts and not whole else None,
        "pace_s": round(seconds / metres * 500, 1) if metres else 0,
        "spm": sessions.average_rate(counted),
        "watts": round(sum(watts) / len(watts)) if watts else 0, "max_watts": round(max(watts)) if watts else 0,
        "hr": round(sum(hrs) / len(hrs)) if hrs else 0, "max_hr": max(hrs) if hrs else 0,
        "kcal": round(counted[-1]["kcal"]), "strokes": counted[-1]["strokes"], "paces": hard[-60:],
        "watts_line": _thin(watts, 90),
        "hr_line": _thin(per_second([r for r in counted if r["hr"] > 0], start, "hr"), 180) if hrs else [],
        "best_watts": [[s, round(b)] for s, b in ((s, best_average(watts, s)) for s in BEST_FOR_S) if b],
        "force": force_curves(effort),
    }
    if plan.get("name"):
        out["name"] = plan["name"]
    if plan.get("test") and done:
        out["test"] = plan["test"]
    if parts and not whole:                 # where each part ended, for the laps of rowingfit.py
        out["parts"] = [[p["k"]] + list(e) for p, e in zip(parts, ends)]
        if len(ends) < len(parts):
            out["parts"].append([parts[len(ends)]["k"], records[-1]["t"] - start, records[-1]["distance_m"]])
    if athlete:
        highs = athletes.hr_zone_highs(athlete)
        if highs and hrs:                   # zone 0 (below zone 1) is shown as part of zone 1
            out["hr_zones"] = {"highs": highs[1:], "time_s": _zones(hrs, highs[1:]), "max_hr": athlete["max_hr"]}
        highs = athletes.power_zone_highs(athlete)
        if highs and any(watts):
            out["power_zones"] = {"highs": highs, "time_s": _zones(watts, highs), "ftp": athlete["ftp"]}
    return out


def cut(session, details):
    """The session without what was rowed after the end of a finished set distance or time, so its
    file says 200 m for a set 200 m and not 202 m. details: from analyze()."""
    if not details or not details["done"] or details["type"] not in ("distance", "time"):
        return session
    records, start = session["records"], session["summary"]["start"]
    end, metres = start + max(int(round(details["time_s"])), 1), details["distance_m"]
    if end > records[-1]["t"] + 5 or metres > records[-1]["distance_m"] + 25:
        return session                      # the page's times make no sense
    out = [dict(r, distance_m=min(r["distance_m"], metres)) for r in records if r["t"] < end]
    # the finish itself, with the other values of the first second at or after it
    last = next((r for r in records if r["t"] >= end), records[-1])
    return sessions.build(out + [dict(last, t=end, distance_m=metres)], start)


# --- VO2max --------------------------------------------------------------------------------

OTHER_DISTANCE = 1.06        # time grows with distance^1.06 (Riegel), to compare distances
VO2_MIN_S = 240              # shorter rows say little about endurance
VO2_DAYS = 90


def equal_time(seconds, metres, other):
    """The time for another distance that is about as good."""
    return seconds * (other / metres) ** OTHER_DISTANCE


def vo2max(seconds, metres, athlete):
    """ml/kg/min estimated from an all-out row, or None without weight and sex.

    Power of the equal 2.000 m time, then litres per minute from it:
    men: Jensen et al. 2021, https://doi.org/10.1123/ijspp.2019-0932
    women: Klusiewicz and Faff 2003, Biology of Sport 20, 181-194 (the formula is also in
    https://pmc.ncbi.nlm.nih.gov/articles/PMC5260653)
    The web pages name them too: vo2Source() in web/static/shared.js."""
    kg, sex = athlete.get("weight_kg"), athlete.get("sex")
    if not kg or not sex or seconds < VO2_MIN_S or metres < 1000:
        return None
    watts = 2.8 * (2000 / equal_time(seconds, metres, 2000)) ** 3
    litres = (10.96 * watts + 1168) / 1000 if sex == "m" else 1.631 + 0.0088 * watts
    return round(litres * 1000 / kg, 1)


def vo2max_of(r, athlete):
    """(VO2max, None) of one training (its short row, see below), or (None, why there is none)."""
    if not athlete:
        return None, "The athlete was removed"
    if athlete["id"] == "guest":
        return None, "Not for Guest"
    if not athlete.get("weight_kg") or not athlete.get("sex"):
        return None, "Needs your weight and sex"
    if r["type"] not in ("distance", "time"):
        return None, "Only for Distance and Time"
    if not r["done"]:
        return None, "Stopped before the end"
    value = vo2max(r["t"], r["m"], athlete)
    return value, None if value else "Needs 4 min and 1.000 m"


# --- all sessions, for records, comparisons and the progress page --------------------------

def _parts_of(r):
    """[(kind, "s" or "m", size), ...] of a training made of parts, from its "same" text."""
    names = {"w": "work", "r": "rest", "c": "cool", "e": "easy"}
    out = [(names[x[0]], x[-1], float(x[1:-1])) for x in r["same"].split(",")]
    kept = r.get("parts")                   # w is warm or work: the finished parts say which one
    if kept[0][0] == "warm" if kept else len(out) > 1 and out[1][0] == "work" and out[-1][0] == "cool":
        out[0] = ("warm",) + out[0][1:]
    return out


def _size(unit, size):
    if unit == "m":
        return format(round(size), ",").replace(",", ".") + " m"
    n = round(size)
    return "%d s" % n if n < 60 else "%d:%02d min" % divmod(n, 60) if n % 60 else "%d min" % (n // 60)


def about(kind, parts):
    """What was rowed, in a few words: "8 x 1 min, pause 30 s", "1 to 4 min, pause 1 min", "5 steps"."""
    if kind == "steps":
        return "%d step%s" % (len(parts), "" if len(parts) == 1 else "s")
    work = [p[1:] for p in parts if p[0] == "work"]
    rests = {p[1:] for p in parts if p[0] == "rest"}
    if not work:
        return ""
    low, high = min(work, key=lambda p: p[1]), max(work, key=lambda p: p[1])
    if low == high:
        text = "%d x %s" % (len(work), _size(*low))
    else:
        a, b = _size(*low), _size(*high)
        if a.split()[-1] == b.split()[-1]:
            a = a.split()[0]                # 1 to 4 min
        text = a + " to " + b if kind == "pyramid" else "%d blocks, %s to %s" % (len(work), a, b)
    return text + (", pause " + _size(*rests.pop()) if len(rests) == 1 else "")


def _blocks(r):
    """For the record of a training made of parts: its blocks and the pauses between them as text, and once
    it was rowed to its end the pace of each block and their average. The targets and the warm-up can differ.
    Of your own steps every step counts."""
    parts, ends = _parts_of(r), r.get("parts") or []
    counts = ("work", "easy") if r["type"] == "steps" else ("work",)
    text = lambda kinds: ",".join("%g%s" % (size, unit) for k, unit, size in parts if k in kinds)  # noqa: E731
    out = {"about": about(r["type"], parts), "blocks": text(counts), "rests": text(("rest",))}
    if not r.get("done") or len(ends) != len(parts):
        return out
    paces, seconds, metres, t0, d0 = [], 0, 0, 0, 0
    for (kind, t, d), (_kind, unit, size) in zip(ends, parts):
        if kind in counts:
            if d <= d0 or (t - t0 if unit == "s" else d - d0) < size * 0.95:
                return out                  # skipped before its end: this can't be a record
            paces.append(round((t - t0) / (d - d0) * 500, 1))
            seconds, metres = seconds + t - t0, metres + d - d0
        t0, d0 = t, d
    if paces:
        out.update(paces=paces, average=round(seconds / metres * 500, 1))
    return out


def row(s):
    """One saved training (its .json) as a short row. Sessions rowed without the rowing page
    count for a distance when they stopped right after it."""
    r = s.get("rowing") or {}
    out = {"id": s["id"], "start": s["start"], "athlete": (s.get("athlete") or {}).get("id") or "guest",
           "rower": s.get("rower"), "app": bool(s.get("apps")),
           "type": r.get("type", "free"), "target": r.get("target"), "same": r.get("same"), "done": bool(r.get("done")),
           # not known for the first ones saved with the rowing page: most likely started on it
           "planned": r.get("planned", bool(r)),
           "m": r.get("distance_m") or s.get("distance_m") or 0, "t": r.get("time_s") or s.get("duration_s") or 0}
    for key, new, old in (("pace", "pace_s", "pace_s"), ("watts", "watts", "avg_watts"), ("hr", "hr", "avg_hr"),
                          ("spm", "spm", "avg_spm"), ("kcal", "kcal", "kcal")):
        out[key] = r.get(new) or s.get(old) or 0
    out.update(effort=s.get("ftp_effort"), ftp=(s.get("load") or {}).get("ftp"), kg=s.get("weight_kg"))      # for ftp.py and W/kg
    if r.get("test"):
        out.update(test=True, about="FTP test" + (", FTP %d W" % out["effort"]["ftp"] if out["effort"] else ""))
    if out["type"] in BLOCKS and out["same"]:
        out.update(_blocks(r), name=own.name_of(r.get("name")))
    if out["type"] == "free":
        total = s.get("distance_m") or 0
        for d in DISTANCES:
            if d <= total <= d * 1.02 + 10:
                t = next((x["total_s"] for x in s.get("splits") or [] if x.get("full") and x.get("distance_m", 0) // 500 * 500 == d), None)
                if d % 500:
                    t = (s.get("duration_s") or 0) * (d / total) if total else None
                if t:
                    out.update(type="distance", target=d, done=True, m=d, t=t, pace=round(t / d * 500, 1))
    return out


def best(rows, kind, target):
    """The best finished result of these rows: seconds for a distance, metres for a time; None without one."""
    done = [r["t" if kind == "distance" else "m"] for r in rows
            if r["type"] == kind and r["target"] == target and r["done"]]
    return (min if kind == "distance" else max)(done) if done else None


def record_ids(rows):
    """The ids of the trainings that are the record now: one for every athlete and set distance or time;
    the rowers that are kept out of Progress have none.
    Equally good ones: the earlier one stays the record."""
    records = {}
    for r in rows:
        if r["done"] and r["target"] and r["type"] in ("distance", "time") and not r.get("apart"):
            rank = (r["t"] if r["type"] == "distance" else -r["m"], r["start"], r["id"])
            key = (r["athlete"], r["type"], r["target"])
            records[key] = min(rank, records.get(key, rank))
    return {rank[2] for rank in records.values()}


def plan_of(row, first="work"):
    """The training of a row, to set it again: {"type", "amount"} or, for one made of parts, {"type",
    "parts"}. first: the kind of its first part; "same" only has the first letter of warm and work."""
    kind = row["type"]
    if kind in ("distance", "time") and row["target"]:
        return {"type": kind, "amount": round(row["target"])}
    if kind not in BLOCKS or not row["same"]:
        return {"type": "free", "amount": 0}
    names, parts = {"w": "work", "r": "rest", "c": "cool", "e": "easy"}, []
    for text in row["same"].split(","):
        parts.append({"k": names[text[0]], text[-1]: float(text[1:-1])})
    parts[0]["k"] = first
    return {"type": kind, "parts": parts}


def history(rows, athlete):
    """Rows of one athlete, oldest first, with VO2max (the best of the 90 days up to then).
    A row of a rower that is kept out of Progress has none."""
    out, seen = [], []
    for r in sorted((r for r in rows if r["athlete"] == athlete["id"]), key=lambda r: r["start"]):
        r = dict(r)
        own = None if r.get("apart") else vo2max_of(r, athlete)[0]
        if own:
            seen.append((r["start"], own))
        seen = [x for x in seen if r["start"] - x[0] <= VO2_DAYS * 86400]
        r["vo2max"] = None if r.get("apart") else max((v for _t, v in seen), default=None)
        r["vo2max_new"] = bool(own)
        r["vo2max_row"] = own                         # of this row alone, for the Progress page
        r["kg"] = r.get("kg") or athlete.get("weight_kg")      # not kept with the oldest ones: today's
        out.append(r)
    return out
