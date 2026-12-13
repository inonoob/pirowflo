"""Saved trainings on the Pi: one .fit file and one small .json summary per session, in
trainings/ at the top of the repository (not in git, kept by updates). Only the newest
MAX_KEEP sessions are kept; older ones are deleted when a new one is saved.

The rower program writes them (recorder.py), the web page lists, downloads and deletes them.
"""

import json
import logging
import os
import re
import threading
import time

from adapters.trainings import fitfile

logger = logging.getLogger(__name__)

REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
TRAININGS_DIR = os.environ.get("PIROWFLO_TRAININGS_DIR", os.path.join(REPO_DIR, "trainings"))
MAX_KEEP = 100
ID_RE = re.compile(r"^\d{8}-\d{6}(-\d{1,2})?$")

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


def save(session, interface=None, outputs=None, path=None):
    """Write the FIT file and the summary; returns the training id."""
    d = _dir(path)
    s = session["summary"]
    with _lock:
        os.makedirs(d, exist_ok=True)
        base = time.strftime("%Y%m%d-%H%M%S", time.localtime(s["start"]))
        tid, n = base, 1
        while os.path.exists(os.path.join(d, tid + ".json")):
            n += 1
            tid = "%s-%d" % (base, n)
        maker = fitfile.MANUFACTURER_DEVELOPMENT if interface == "ftms" else fitfile.MANUFACTURER_WATERROWER
        fit = fitfile.activity(s, session["records"], session["laps"], manufacturer=maker)
        summary = {k: v for k, v in s.items()}
        summary.update(id=tid, interface=interface, outputs=outputs or [], fit_bytes=len(fit),
                       splits=[{"distance_m": l["end_distance_m"], "lap_m": l["distance_m"], "time_s": l["time_s"],
                                "total_s": l["end"] - s["start"], "pace_s": l["pace_s"], "spm": l["avg_spm"],
                                "watts": l["avg_watts"], "hr": l["avg_hr"], "full": l["full"]}
                               for l in session["laps"]])
        _write(os.path.join(d, tid + ".fit"), fit)
        _write(os.path.join(d, tid + ".json"), json.dumps(summary).encode())
        _prune(d)
    logger.info("Training saved: %s (%d m, %d s, %d bytes FIT)", tid, s["distance_m"], s["duration_s"], len(fit))
    return tid


def ids(path=None):
    """Saved training ids, newest first."""
    try:
        names = os.listdir(_dir(path))
    except OSError:
        return []
    out = [n[:-5] for n in names if n.endswith(".json") and valid_id(n[:-5])]
    return sorted(out, reverse=True)


def _prune(d, keep=None):
    keep = MAX_KEEP if keep is None else keep
    for tid in ids(d)[keep:]:
        _remove(d, tid)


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
             "strokes", "kcal", "interface")


def listing(path=None):
    """Summaries for the list (without the splits), newest first."""
    out = []
    for tid in ids(path):
        s = load(tid, path)
        if s:
            out.append({k: s.get(k) for k in LIST_KEYS})
    return {"trainings": out, "max": MAX_KEEP}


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
