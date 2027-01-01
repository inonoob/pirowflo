"""Training load for the FIT file and the web page, from the athlete's settings (all optional):
time in heart rate zones (needs the max heart rate), and with FTP time in power zones,
normalized power, intensity factor (IF) and training stress score (TSS).

Formulas (Coggan, as Garmin, TrainingPeaks and Strava use them):
    NP  = 4th root of the mean of (30 s rolling average power)^4
    IF  = NP / FTP
    TSS = duration_s * NP * IF / (FTP * 3600) * 100
"""

from adapters import athletes

NP_WINDOW_S = 30


def zone_times(values, highs):
    """Seconds in each zone: one value per second, a zone holds values up to its upper limit."""
    out = [0] * len(highs)
    for v in values:
        for i, high in enumerate(highs):
            if v <= high:
                out[i] += 1
                break
        else:
            out[-1] += 1
    return out


def normalized_power(watts):
    """NP of one value per second; None for less than 30 s."""
    if len(watts) < NP_WINDOW_S:
        return None
    total = sum(watts[:NP_WINDOW_S])
    fourth = [(total / NP_WINDOW_S) ** 4]
    for i in range(NP_WINDOW_S, len(watts)):
        total += watts[i] - watts[i - NP_WINDOW_S]
        fourth.append((max(total, 0) / NP_WINDOW_S) ** 4)
    return round((sum(fourth) / len(fourth)) ** 0.25)


def _lap_records(session):
    """The records of each lap (a lap closes on its end time)."""
    out, i, recs = [], 0, session["records"]
    for lap in session["laps"]:
        chunk = []
        while i < len(recs) and recs[i]["t"] <= lap["end"]:
            chunk.append(recs[i])
            i += 1
        out.append(chunk)
    return out


def _power(watts, ftp, seconds):
    np_ = normalized_power(watts)
    out = {"np": np_, "if": None, "tss": None}
    if np_ and ftp:
        out["if"] = round(np_ / ftp, 3)
        out["tss"] = round(seconds * np_ * out["if"] / (ftp * 3600) * 100, 1)
    return out


def analyze(session, athlete):
    """{"hr": ..., "power": ...} for fitfile.activity(load=...); {} without settings."""
    out = {}
    if not athlete:
        return out
    recs = session["records"]
    per_lap = _lap_records(session)
    highs = athletes.hr_zone_highs(athlete)
    hr_recs = [r["hr"] for r in recs]
    if highs and any(hr_recs):
        hr_only = lambda rs: [r["hr"] for r in rs if r["hr"] > 0]
        out["hr"] = {"highs": highs, "custom": bool(athlete.get("hr_zones")),
                     "session": zone_times(hr_only(recs), highs),
                     "laps": [zone_times(hr_only(rs), highs) for rs in per_lap]}
    highs = athletes.power_zone_highs(athlete)
    if highs and any(r["watts"] for r in recs):      # some rowers send no power: unknown, not 0 W
        ftp = athlete["ftp"]
        sess = _power([r["watts"] for r in recs], ftp, session["summary"]["duration_s"])
        sess["time_s"] = zone_times([r["watts"] for r in recs], highs)
        laps = []
        for rs in per_lap:
            p = _power([r["watts"] for r in rs], ftp, len(rs))
            p["time_s"] = zone_times([r["watts"] for r in rs], highs)
            laps.append(p)
        out["power"] = {"ftp": ftp, "highs": highs, "session": sess, "laps": laps}
    return out
