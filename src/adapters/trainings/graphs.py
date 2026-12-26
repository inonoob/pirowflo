"""The graphs on a training's page: pace, power, force, heart rate, stroke rate, distance per
stroke, pull and recovery over the session, worked out from its seconds (journal.py) when the page asks for them."""

from adapters.trainings import rowing
from adapters.trainings.session import SPLIT_M

POINTS = 600         # at most, so a long session stays quick to send and draw
LEAST_M = 100        # a shorter rest after the last full 500 m gets no bar of its own
HOLD_S = 5           # a missing second keeps the value before it; a longer hole stays empty


CURVE_S = (5, 10, 15, 20, 30, 45, 60, 90, 120, 180, 240, 300, 420, 600, 900, 1200, 1800, 2700, 3600, 5400, 7200)


def _mean(values, digits):
    values = [v for v in values if v > 0]
    return round(sum(values) / len(values), digits) if values else None


def strokes(records):
    """[[stroke, seconds, metres], ...]: how far every stroke went, from the pace and the stroke rate. The
    last second of a stroke counts: its values can come a moment after the stroke itself."""
    out = []
    for r in records:
        if r.get("strokes") and r["spm"] > 0 and r["speed"] > 0:
            one = [r["strokes"], round(r["t"]), round(r["speed"] * 60 / r["spm"], 2)]
            if out and out[-1][0] == one[0]:
                out[-1][2] = one[2]
            else:
                out.append(one)
    return out


def rhythm(records, split_m=SPLIT_M):
    """[[metres at its end, pull in s, recovery in s, stroke rate], ...] for every 500 m and the rest after them."""
    out, parts = [], {}
    for r in records:
        if r.get("drive") and r.get("recovery") and r["distance_m"] > 0:
            parts.setdefault(int((r["distance_m"] - 0.001) // split_m), []).append(r)
    for i, rs in sorted(parts.items()):
        end = min((i + 1) * split_m, records[-1]["distance_m"])
        if end - i * split_m >= LEAST_M:
            out.append([round(end), _mean([r["drive"] for r in rs], 2), _mean([r["recovery"] for r in rs], 2),
                        _mean([r["spm"] for r in rs], 1)])
    return out


def lines(records):
    """{"step": seconds per point, "pace_s": [...], ...}; None = nothing measured there. "metres" is
    the distance at the end of each point, to put two trainings side by side (static/compare.js)."""
    if not records:
        return None
    seconds = max(1, int(round(records[-1]["t"])))
    step = -(-seconds // POINTS)
    pieces = [[] for _ in range(-(-seconds // step))]
    for r, after in zip(records, records[1:] + [None]):
        first = max(0, int(round(r["t"])) - 1)
        end = min(seconds, int(round(after["t"])) - 1) if after else seconds
        for s in range(first, max(first + 1, min(end, first + HOLD_S))):
            pieces[s // step].append(r)
    out = {"step": step, "seconds": seconds, "pace_s": [], "watts": [], "force": [], "hr": [], "spm": [], "stroke_m": [],
           "pull": [], "recovery": [], "metres": []}
    for piece in pieces:
        speed = _mean([r["speed"] for r in piece], 3)
        out["pace_s"].append(round(500 / speed, 1) if speed else None)
        out["watts"].append(round(sum(r["watts"] for r in piece) / len(piece)) if piece else None)
        # the average force of a stroke is its work over the way of the handle (SmartRow only)
        out["force"].append(_mean([r["work"] / r["stroke_length"] * 100 for r in piece if r["stroke_length"] > 0], 0))
        out["hr"].append(_mean([r["hr"] for r in piece], 0))
        out["spm"].append(_mean([r["spm"] for r in piece], 1))
        out["stroke_m"].append(_mean([r["speed"] * 60 / r["spm"] for r in piece if r["spm"] > 0], 2))
        # the seconds of a pull and of the recovery, averages of the last strokes (S4 and SmartRow)
        out["pull"].append(_mean([r.get("drive", 0) for r in piece], 2))
        out["recovery"].append(_mean([r.get("recovery", 0) for r in piece], 2))
        out["metres"].append(round(piece[-1]["distance_m"], 1) if piece else (out["metres"] or [0])[-1])
    out["strokes"], out["rhythm"] = strokes(records), rhythm(records)
    watts = rowing.per_second(records, 0, "watts")
    lengths = [s for s in CURVE_S if s < len(watts)] + [len(watts)]
    # the power curve: [seconds, best average power over that time]
    out["curve"] = [[s, round(rowing.best_average(watts, s) or 0)] for s in lengths if s >= CURVE_S[0]]
    return out
