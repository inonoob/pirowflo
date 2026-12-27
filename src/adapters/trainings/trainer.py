"""The trainer: how the strokes of a training differ from the rower's own easy stroke.

The easy stroke is the average of calm strokes, half from the last saved rows and half from the first
minutes of the training itself: a rower's stroke is a bit different every day. There is one for every
stroke rate, because the shape of a stroke changes with the rate.
A rate that only the second halves of the saved rows have, a sprint at the end, has the usual sprint instead.
The newest rows count. Older ones are only used for a stroke rate that the newest don't have.
This side only makes averages of the force curves (SmartRow only); what they mean and the tips are in
web/static/rowing-trainer.js, which does the same while rowing.

Setting: "off" (the default), "after" (a page in the summary) or "live" (tips while rowing too).

The idea of a coach that compares with your own easy strokes comes from Oarlink
(https://github.com/oarlink/oarlink) and SmartRowBridge (https://github.com/madooroy/SmartRowBridge).
"""

import json
import os
import threading
from collections import Counter
from datetime import datetime
from statistics import median

from adapters.trainings import store
from adapters.trainings.rowing import CURVE_STEP_M
from adapters.trainings.session import SPLIT_M

ROWS = 5                 # so many earlier trainings with force curves
LOOK = 15                # among the last so many
RATES = range(14, 41, 2)
NEAR_SPM = 2             # strokes at about the same rate
APART = 3                # and a rate that needs an easy stroke of its own, NEAR_SPM of rowing-trainer.js
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
          "December")
LEAST = 20               # strokes for an easy stroke at one rate, from the training itself
LEAST_SAVED = 60         # and from the saved ones: a short test or a few faster strokes are no example to follow
CALM = (0.1, 0.6)        # of those the calm ones, by their work; the weakest are not real strokes
SKIP = 5                 # the first strokes get the wheel going
FIRST_S = 300            # the first minutes of the training itself
POINTS = 24
SHAPE = 40               # places that vary() compares
LEAST_LENGTH = 0.65      # of the rower's height, shorter strokes are too short (the README says why)
# Without a height: the average of adults worldwide, https://ourworldindata.org/human-height
AVERAGE = {"m": (171, "an average man"), "f": (159, "an average woman"), None: (165, "an average adult")}
KEEP = 8                 # trainings whose strokes stay in memory

_kept = {}               # training id -> its two halves, for easy()
_lock = threading.Lock()
_index_lock = threading.Lock()


def strokes(records):
    """[{"f": curve in N, "len": m, "work": J, "spm", "t": s, "d": m, "pull": s, "rec": s}, ...]; a curve
    stays until the next stroke. pull and rec (recovery) are averages of the last strokes, 0 = not known."""
    out, last = [], None
    for r in records or ():
        curve = r.get("curve")
        if curve and curve != last and max(curve) > 0 and r["stroke_length"] > 0 and r["spm"] > 0:
            out.append({"f": curve, "len": r["stroke_length"] / 100, "work": r["work"], "spm": r["spm"],
                        "t": r["t"], "d": r["distance_m"], "pull": r.get("drive") or 0, "rec": r.get("recovery") or 0})
        last = curve or last
    return out


def mean(some):
    """The average of some strokes as the page gets it, or None."""
    n = len(some)
    if not n:
        return None
    f = [round(sum(s["f"][i] if i < len(s["f"]) else 0 for s in some) / n) for i in range(POINTS)]
    out = {"f": f, "len": round(sum(s["len"] for s in some) / n, 3), "spm": round(sum(s["spm"] for s in some) / n, 1),
           "peak": max(f), "work": round(sum(f) * CURVE_STEP_M), "n": n}
    timed = [s for s in some if s.get("pull") and s.get("rec")]       # not in older trainings
    if timed:
        out.update((k, round(sum(s[k] for s in timed) / len(timed), 2)) for k in ("pull", "rec"))
    return out


def _calm(pool, spm, least=LEAST):
    """The average of the calm strokes at about this rate, or None if there are too few."""
    near = sorted((s for s in pool if abs(s["spm"] - spm) <= NEAR_SPM), key=lambda s: s["work"])
    calm = near[int(len(near) * CALM[0]):int(len(near) * CALM[1])]
    return dict(mean(calm), rows=len({s.get("row") for s in calm})) if len(near) >= least else None


def vary(some):
    """How much the shape of the strokes differs: from the average one, in % of the peak, for the stroke in the
    middle of all. A few odd strokes don't change it."""
    shapes = []
    for s in some:
        f, top, row = s["f"], max(s["f"]), []
        for i in range(SHAPE):
            x = (i + 0.5) / SHAPE * s["len"] / CURVE_STEP_M
            k = int(x)
            a, b = (f[j] if j < len(f) else 0 for j in (k, k + 1))
            row.append((a + (b - a) * (x - k)) / top * 100)
        shapes.append(row)
    seen = min(SHAPE, int(SHAPE * (POINTS - 1) * CURVE_STEP_M / max(s["len"] for s in some)))    # the curve ends there
    average = [sum(c) / len(shapes) for c in zip(*shapes)]
    return round(median(sum(abs(r[i] - average[i]) for i in range(seen)) / seen for r in shapes), 1)


def easy_strokes(saved, today=(), later=()):
    """The easy stroke at every rate that was rowed often enough: [mean, ...]. later: strokes of the second halves,
    only for rates above those, marked with "late": the usual sprint. n: how many strokes, today: those of them that
    are from the training itself, rows: how many saved ones the others are from."""
    out = []
    for spm in RATES:
        now = _calm(today, spm)
        both = [m for m in (_calm(saved, spm, LEAST_SAVED), now) if m]
        if both:
            out.append(dict(mean(both), n=sum(m["n"] for m in both), today=now["n"] if now else 0,
                            rows=both[0]["rows"] if both[0] is not now else 0))
            top = spm
    if out:
        out += [dict(m, late=True) for m in (_calm(later, spm, LEAST_SAVED) for spm in RATES if spm > top) if m]
    return out


def _halves(tid, path):
    """The strokes of the first and the second half of a saved training: later ones can be tired already."""
    some = [dict(s, row=tid) for s in strokes(store.records(tid, path))]
    half = max(SKIP, len(some) // 2)
    return some[SKIP:half], some[half:]


def _fresh(tid, path):
    """_halves(), and the last ones stay in memory."""
    key = (path, tid)
    with _lock:
        if key in _kept:
            return _kept[key]
    some = _halves(tid, path)
    with _lock:
        while len(_kept) >= KEEP:
            _kept.pop(next(iter(_kept)))
        _kept[key] = some
    return some


def _rates(rows, path):
    """{training id: [how many strokes at each whole stroke rate in its first half, in its second], ...}, kept in
    trainer.json, so only the trainings that have a rate are read again."""
    name = os.path.join(path or store.TRAININGS_DIR, "trainer.json")
    with _index_lock:
        try:
            with open(name) as f:
                known = json.load(f)
        except (OSError, ValueError):
            known = {}
        known = known if isinstance(known, dict) else {}
        out = {r["id"]: known[r["id"]] for r in rows if r["id"] in known}
        new = [r["id"] for r in rows if r["id"] not in known]
        for tid in new:
            out[tid] = [dict(Counter(str(round(s["spm"])) for s in half)) for half in _halves(tid, path)]
        if new:
            here = set(store.ids(path))
            try:
                store._write(name, json.dumps({k: v for k, v in dict(known, **out).items() if k in here}).encode())
            except OSError:
                pass                            # then they are counted again next time
    return out


def get_ready(path=None):
    """Counts the strokes of all trainings before somebody waits for them; nothing to do while the trainer is off."""
    if store.trainer(path) != "off":
        _rates(store.rows(path), path)


def _older(rows, half, spm, least, path):
    """The easy stroke at a rate from older trainings, the newest first, until there are enough strokes."""
    counts, pool, used = _rates(rows, path), [], []
    for r in rows:
        if any(abs(int(k) - spm) <= NEAR_SPM + 1 for k in counts[r["id"]][half]):
            some = [s for s in _fresh(r["id"], path)[half] if s["len"] >= least and abs(s["spm"] - spm) <= NEAR_SPM]
            if some:
                pool += some
                used.append(r["start"])
            if len(pool) >= LEAST_SAVED:
                months = [datetime.fromtimestamp(t) for t in (used[-1], used[0])]
                names = ["%s %d" % (MONTHS[m.month - 1], m.year) for m in months]
                return dict(_calm(pool, spm, LEAST_SAVED), since=names[0] if names[0] == names[1] else " to ".join(names))
    return None


def easy(athlete, before=None, today=(), path=None, least=0):
    """The easy strokes of an athlete from the rows before a moment (unix s). today: strokes of the training itself.
    Strokes below least (m, see shortest) don't count: rowing with only the arms is no example to follow.
    The last ROWS trainings come first. A rate that isn't near any of theirs is looked for in all the older ones too,
    and has "since", the months it comes from."""
    mine = [r for r in store.rows(path) if r["athlete"] == athlete and (before is None or r["start"] < before)]
    mine.sort(key=lambda r: r["start"], reverse=True)
    pool, later, found = [], [], 0
    for r in mine[:LOOK]:
        some, rest = ([s for s in half if s["len"] >= least] for half in _fresh(r["id"], path))
        if some:
            pool += some
            later += rest
            found += 1
        if found == ROWS:
            break
    out = easy_strokes(pool, [s for s in today if s["len"] >= least], later)
    for half in (0, 1):                         # calm strokes first, then sprints, only faster than all of those
        top = max((e["spm"] for e in out if not e.get("late")), default=None)
        for spm in RATES:
            if any(abs(e["spm"] - spm) <= APART for e in out) or half and (top is None or spm < top):
                continue
            old = _older(mine, half, spm, least, path)
            if old:
                out.append(dict(old, late=True) if half else old)
    return sorted(out, key=lambda e: e["spm"])


def shortest(athlete):
    """The shortest stroke that isn't too short: {"len": m, "height": cm, "guess": whose height that is, "" = your own}."""
    athlete = athlete or {}
    height, guess = athlete.get("height_cm"), ""
    if not height:
        height, guess = AVERAGE[athlete.get("sex")]
    return {"len": round(height * LEAST_LENGTH) / 100, "height": height, "guess": guess}


def _piece(some, **more):
    return dict(mean(some) or {"n": 0}, **more, **({"vary": vary(some)} if some else {}))


def _cut(start, end):
    """[(from, to), ...] in pieces of 500 m; a short rest belongs to the last one."""
    out, a = [], start
    while end - a >= SPLIT_M * 1.5:
        out.append((a, a + SPLIT_M))
        a += SPLIT_M
    return out + [(a, end)]


def pieces(some, details):
    """The strokes of every 500 m, or of every hard block of a pyramid or HIIT training (its number is
    "block"; a long one is cut into 500 m too)."""
    parts, out = details.get("parts"), []
    if not parts:
        end = details.get("distance_m") or 0
        for a, b in _cut(0, end):
            out.append(_piece([s for s in some if a < s["d"] <= b], start=round(a), end=round(b)))
        return out
    t0 = d0 = block = 0
    for kind, t1, d1 in parts:
        if kind == "work":
            block += 1
            inside = [s for s in some if t0 < s["t"] <= t1]
            for a, b in _cut(d0, d1):
                last = b == d1
                here = [s for s in inside if (a == d0 or a < s["d"]) and (last or s["d"] <= b)]
                out.append(_piece(here, start=round(a - d0), end=round(b - d0), block=block))
        t0, d0 = t1, d1
    return out


def analyze(tid, path=None, athlete=None):
    """What the trainer's page needs of a saved training; None without force curves. athlete: finds one by its id."""
    s = store.load(tid, path)
    details = (s or {}).get("rowing")
    some = strokes(store.records(tid, path)) if details else []
    if not some:
        return None
    today = some[SKIP:]
    today = [x for x in today[:max(1, len(some) // 2)] if x["t"] <= FIRST_S]
    who = (s.get("athlete") or {}).get("id") or "guest"
    low = shortest(athlete(who) if athlete else None)
    return {"pieces": pieces(some, details), "easy": easy(who, s["start"], today, path, low["len"]), "shortest": low}
