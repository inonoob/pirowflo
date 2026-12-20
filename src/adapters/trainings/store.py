"""Saved trainings on the Pi: one .fit file and one small .json summary per session, in
trainings/ at the top of the repository (not in git, kept by updates). They may use up to
MAX_BYTES (about 1 200 one-hour sessions); when a new one is saved, the oldest are deleted
until they fit again. The newest one is always kept.

The rower program writes them (recorder.py), the web page lists, downloads and deletes them.

totals.json in the same folder is the rowing odometer: sessions, distance, time, strokes and
calories of every saved session since the last reset. It is not lowered when old sessions are
deleted (automatically or on the web page); only "Reset totals" on the web page sets it to zero.
"""

import json
import logging
import os
import re
import threading
import time

from adapters.trainings import fitfile, load as training_load

logger = logging.getLogger(__name__)

REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
TRAININGS_DIR = os.environ.get("PIROWFLO_TRAININGS_DIR", os.path.join(REPO_DIR, "trainings"))
MAX_BYTES = 100 * 1000 * 1000   # 100 MB: a FIT file takes about 21 KB per 10 min of rowing
ID_RE = re.compile(r"^\d{8}-\d{6}(-\d{1,2})?$")

TOTAL_KEYS = ("sessions", "distance_m", "duration_s", "strokes", "kcal")

_lock = threading.Lock()


def _dir(path):
    return path or TRAININGS_DIR


def valid_id(tid):
    return isinstance(tid, str) and bool(ID_RE.match(tid))


def _write(path, data):
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def _load_summary(ld):
    """What the web page shows of the training load (session level)."""
    out = {}
    if ld.get("hr"):
        out["hr_zones"] = {"highs": ld["hr"]["highs"], "time_s": ld["hr"]["session"]}
    if ld.get("power"):
        p = ld["power"]
        out["power_zones"] = {"highs": p["highs"], "time_s": p["session"]["time_s"]}
        out.update(ftp=p["ftp"], np=p["session"]["np"], intensity=p["session"]["if"], tss=p["session"]["tss"])
    return out


def save(session, interface=None, outputs=None, path=None, tags=None, athlete=None):
    """Write the FIT file and the summary; returns the training id. tags: extra summary
    fields (water_l: the rower's water level, so sessions can be compared); rower_type and
    input_name only pick the FIT file's manufacturer and are not kept."""
    d = _dir(path)
    s = session["summary"]
    try:
        ld = training_load.analyze(session, athlete)
    except Exception as e:  # the basic FIT file is still saved
        logger.warning("Could not work out the training load: %s", e)
        ld = {}
    with _lock:
        os.makedirs(d, exist_ok=True)
        base = time.strftime("%Y%m%d-%H%M%S", time.localtime(s["start"]))
        tid, n = base, 1
        while os.path.exists(os.path.join(d, tid + ".json")):
            n += 1
            tid = "%s-%d" % (base, n)
        maker = fitfile.manufacturer_for(interface, (tags or {}).get("rower_type"), (tags or {}).get("input_name"))
        fit = fitfile.activity(s, session["records"], session["laps"], manufacturer=maker, load=ld)
        summary = {k: v for k, v in s.items()}
        summary.update({k: v for k, v in (tags or {}).items() if k in ("water_l",)})
        summary["athlete"] = {"id": athlete["id"], "name": athlete["name"]} if athlete else None
        summary["load"] = _load_summary(ld)
        summary.update(id=tid, interface=interface, outputs=outputs or [], fit_bytes=len(fit),
                       splits=[{"distance_m": l["end_distance_m"], "lap_m": l["distance_m"], "time_s": l["time_s"],
                                "total_s": l["end"] - s["start"], "pace_s": l["pace_s"], "spm": l["avg_spm"],
                                "watts": l["avg_watts"], "hr": l["avg_hr"], "full": l["full"]}
                               for l in session["laps"]])
        totals = _read_totals(d)          # before writing this session (first use counts the others)
        _write(os.path.join(d, tid + ".fit"), fit)
        _write(os.path.join(d, tid + ".json"), json.dumps(summary).encode())
        _add(totals, s)
        if athlete:
            mine = totals["athletes"].get(athlete["id"]) or _zero(s["start"])
            _add(mine, s)
            totals["athletes"][athlete["id"]] = mine
        _write_totals(d, totals)
        _prune(d)
    logger.info("Training saved: %s (%d m, %d s, %d bytes FIT)", tid, s["distance_m"], s["duration_s"], len(fit))
    return tid


def _zero(since):
    out = {k: 0 for k in TOTAL_KEYS}
    out["since"] = int(since)
    return out


def _add(totals, s):
    if totals["sessions"] == 0:
        totals["since"] = min(totals["since"], s["start"])
    totals["sessions"] += 1
    for k in TOTAL_KEYS[1:]:
        totals[k] += s.get(k) or 0


def _clean_totals(data):
    out = {k: data[k] if isinstance(data.get(k), (int, float)) else 0 for k in TOTAL_KEYS}
    out["since"] = data["since"] if isinstance(data.get("since"), (int, float)) else int(time.time())
    return out


def _totals_path(d):
    return os.path.join(d, "totals.json")


def _from_sessions(d):
    """Totals for the sessions on the Pi (first use: they were saved before totals.json)."""
    out = _zero(time.time())
    out["athletes"] = {}
    for tid in ids(d):
        s = load(tid, d)
        if not s:
            continue
        _add(out, s)
        aid = (s.get("athlete") or {}).get("id")
        if aid:
            out["athletes"].setdefault(aid, _zero(s["start"]))
            _add(out["athletes"][aid], s)
    return out


def _read_totals(d):
    try:
        with open(_totals_path(d)) as f:
            data = json.load(f)
        out = _clean_totals(data)
        mine = data.get("athletes") if isinstance(data.get("athletes"), dict) else {}
        out["athletes"] = {k: _clean_totals(v) for k, v in mine.items() if isinstance(v, dict)}
        return out
    except (OSError, ValueError, AttributeError):
        return _from_sessions(d)


def _write_totals(d, totals):
    _write(_totals_path(d), json.dumps(totals).encode())


def totals(path=None):
    """The odometer: everything rowed since the last reset (or since the first saved session)."""
    out = _read_totals(_dir(path))
    for t in [out] + list(out["athletes"].values()):
        t["distance_m"] = round(t["distance_m"], 1)
        t["kcal"] = round(t["kcal"])
    return out


def reset_totals(path=None, athlete=None):
    """Zero the odometer (athlete None) or one athlete's totals."""
    d = _dir(path)
    with _lock:
        os.makedirs(d, exist_ok=True)
        if athlete:
            out = _read_totals(d)
            out["athletes"][athlete] = _zero(time.time())
        else:
            out = _zero(time.time())
            out["athletes"] = _read_totals(d)["athletes"]
        _write_totals(d, out)
    logger.info("Training totals reset%s", " for " + athlete if athlete else "")
    return totals(path)


def ids(path=None):
    """Saved training ids, newest first."""
    try:
        names = os.listdir(_dir(path))
    except OSError:
        return []
    out = [n[:-5] for n in names if n.endswith(".json") and valid_id(n[:-5])]
    return sorted(out, reverse=True)


def _size(d, tid):
    total = 0
    for ext in (".fit", ".json"):
        try:
            total += os.path.getsize(os.path.join(d, tid + ext))
        except OSError:
            pass
    return total


def used_bytes(path=None):
    d = _dir(path)
    return sum(_size(d, tid) for tid in ids(path))


def _prune(d, max_bytes=None):
    """Delete the oldest sessions until all fit in max_bytes (the newest one always stays)."""
    max_bytes = MAX_BYTES if max_bytes is None else max_bytes
    newest_first = ids(d)
    sizes = [_size(d, tid) for tid in newest_first]
    used = sum(sizes)
    for tid, size in reversed(list(zip(newest_first[1:], sizes[1:]))):
        if used <= max_bytes:
            break
        _remove(d, tid)
        used -= size


def _remove(d, tid):
    for ext in (".fit", ".json"):
        try:
            os.remove(os.path.join(d, tid + ext))
        except FileNotFoundError:
            pass


def load(tid, path=None):
    if not valid_id(tid):
        return None
    try:
        with open(os.path.join(_dir(path), tid + ".json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


LIST_KEYS = ("id", "start", "duration_s", "distance_m", "pace_s", "avg_watts", "avg_spm", "avg_hr",
             "strokes", "kcal", "interface", "water_l", "athlete")


def listing(path=None):
    """Summaries for the list (without the splits), newest first."""
    out = []
    for tid in ids(path):
        s = load(tid, path)
        if s:
            row = {k: s.get(k) for k in LIST_KEYS}
            row["tss"] = (s.get("load") or {}).get("tss")   # for sorting the list by TSS
            out.append(row)
    return {"trainings": out, "max_bytes": MAX_BYTES, "used_bytes": used_bytes(path), "totals": totals(path)}


def fit_path(tid, path=None):
    if not valid_id(tid):
        return None
    p = os.path.join(_dir(path), tid + ".fit")
    return p if os.path.isfile(p) else None


def delete(tid, path=None):
    if not valid_id(tid):
        raise ValueError("bad training id")
    d = _dir(path)
    if not os.path.exists(os.path.join(d, tid + ".json")):
        raise ValueError("training not found")
    with _lock:
        _remove(d, tid)
