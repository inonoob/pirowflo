"""The FTP estimated from the trainings, for the Progress page: what it is now and where it may be in six weeks.

One hard effort gives an estimate: 95 % of the best average power over 20 minutes, the usual rule. Efforts of
6 to 60 minutes are converted to 20 minutes with the same rule that compares distances (rowing.OTHER_DISTANCE).
It is an estimate; the 20 min test is the most exact.

Nobody can see from the watts alone whether a row was all-out. So a training only counts when it is an FTP test
(started with the button on the Progress page), or when it shows more than the FTP in use that day and more than
the last one that counted. Easy rows never lower the FTP, only a test does. The FTP in use never changes
by itself: the athlete taps to use a new one, as all power zones move with it.
"""

import itertools

from adapters.trainings import rowing

TEST = "ftp"                 # the mark of the 20 min test in a plan and in a training's "rowing"
TEST_S = 1200
SHARE = 0.95
WINDOWS = (360, 480, 600, 720, 900, 1200, 1800, 2400, 3600)
DAY = 86400
VALID_DAYS = 90              # a hard row says something about the FTP for this long
SHORT_MARGIN = 1.05          # a shorter effort has to beat one of 20 minutes or more by this much
AHEAD_DAYS = 42              # the forecast
TREND_DAYS = 183             # from the hard rows of the last half year,
TREND_MIN, TREND_SPAN = 3, 28     # at least three, over four weeks or more


def estimate(watts, seconds):
    """FTP from the average power that was held for some seconds."""
    return SHARE * watts * (seconds / TEST_S) ** (3 * (1 - 1 / rowing.OTHER_DISTANCE))


def effort(records, start, details=None):
    """The effort of a training that gives the highest FTP: {"ftp", "watts", "s"}, or None if it is too short.
    details: from rowing.analyze(); of a finished test only its 20 minutes count."""
    details = details or {}
    if details.get("done") and details.get("type") in ("distance", "time"):      # not what was rowed after the end
        records = [r for r in records if r["t"] - start <= details["time_s"] + 0.5]
    watts = rowing.per_second(records, start, "watts")
    if details.get("test") == TEST and details.get("done"):
        watts, windows = watts[:TEST_S], [min(TEST_S, len(watts))]
    else:
        windows = [s for s in WINDOWS if s <= len(watts)]
        if windows and len(watts) < WINDOWS[-1]:
            windows.append(len(watts))           # all of it, 2.000 m in 8:40 for example
    total, best = [0] + list(itertools.accumulate(watts)), None
    for s in windows:
        if not s:
            continue
        mean = max(total[i] - total[i - s] for i in range(s, len(total))) / s
        value = estimate(mean, s)
        if value > 0 and (best is None or value > best[0]):
            best = (value, mean, s)
    return best and {"ftp": round(best[0]), "watts": round(best[1]), "s": best[2]}


def points(rows):
    """The trainings that count (see the top of this file), from the short rows of one athlete, oldest first."""
    out = []
    for r in rows:
        e = r.get("effort")
        if not e or r.get("apart"):       # a rower that is kept out of Progress
            continue
        last = out[-1] if out and r["start"] - out[-1]["start"] <= VALID_DAYS * DAY else None
        if not r.get("test"):
            if not r.get("ftp") or e["ftp"] <= r["ftp"]:
                continue
            if last and e["ftp"] <= last["ftp"] * (SHORT_MARGIN if e["s"] < TEST_S <= last["s"] else 1):
                continue
        out.append(dict(e, id=r["id"], start=r["start"], test=bool(r.get("test"))))
    return out


def forecast(found, now):
    """[lowest, highest] FTP in six weeks, or None without enough hard rows. Progress slows down, so it is
    three quarters of the straight line through them, at most 10 %, and never narrower than 2 % each way."""
    found = [p for p in found if now - p["start"] <= TREND_DAYS * DAY]
    if len(found) < TREND_MIN or found[-1]["start"] - found[0]["start"] < TREND_SPAN * DAY:
        return None
    last = found[-1]["ftp"]
    xs, ys = [(p["start"] - now) / DAY for p in found], [p["ftp"] for p in found]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
    off = (sum((y - my - slope * (x - mx)) ** 2 for x, y in zip(xs, ys)) / len(xs)) ** 0.5
    gain = max(-0.1 * last, min(0.1 * last, 0.75 * slope * AHEAD_DAYS))
    wide = max(0.02 * last, 0.35 * abs(gain), off)
    return [round(last + gain - wide), round(last + gain + wide)]


def view(rows, athlete, now):
    """What the Progress page shows; None for Guest. rows: rowing.history(), so oldest first."""
    if athlete["id"] == "guest":
        return None
    found, used = points(rows), []
    for r in rows:                      # the FTP that the zones had, each time it changed
        if r.get("ftp") and not r.get("apart") and (not used or used[-1][1] != r["ftp"]):
            used.append([r["start"], r["ftp"]])
    newest = found[-1] if found and now - found[-1]["start"] <= VALID_DAYS * DAY else None
    return {"points": found, "now": newest, "used": used, "forecast": newest and forecast(found, now)}
