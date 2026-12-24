"""The graphs on a training's page: pace, power, force, heart rate, stroke rate and distance per
stroke over the session, worked out from its seconds (journal.py) when the page asks for them."""

from adapters.trainings import rowing

POINTS = 600         # at most, so a long session stays quick to send and draw
HOLD_S = 5           # a missing second keeps the value before it; a longer hole stays empty


CURVE_S = (5, 10, 15, 20, 30, 45, 60, 90, 120, 180, 240, 300, 420, 600, 900, 1200, 1800, 2700, 3600, 5400, 7200)


def _mean(values, digits):
    values = [v for v in values if v > 0]
    return round(sum(values) / len(values), digits) if values else None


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
           "metres": []}
    for piece in pieces:
        speed = _mean([r["speed"] for r in piece], 3)
        out["pace_s"].append(round(500 / speed, 1) if speed else None)
        out["watts"].append(round(sum(r["watts"] for r in piece) / len(piece)) if piece else None)
        # the average force of a stroke is its work over the way of the handle (SmartRow only)
        out["force"].append(_mean([r["work"] / r["stroke_length"] * 100 for r in piece if r["stroke_length"] > 0], 0))
        out["hr"].append(_mean([r["hr"] for r in piece], 0))
        out["spm"].append(_mean([r["spm"] for r in piece], 1))
        out["stroke_m"].append(_mean([r["speed"] * 60 / r["spm"] for r in piece if r["spm"] > 0], 2))
        out["metres"].append(round(piece[-1]["distance_m"], 1) if piece else (out["metres"] or [0])[-1])
    watts = rowing.per_second(records, 0, "watts")
    lengths = [s for s in CURVE_S if s < len(watts)] + [len(watts)]
    # the power curve: [seconds, best average power over that time]
    out["curve"] = [[s, round(rowing.best_average(watts, s) or 0)] for s in lengths if s >= CURVE_S[0]]
    return out
