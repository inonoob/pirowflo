"""Saved trainings on the Pi: a .fit file, a small .json summary and a .data.gz with every second
and force curve (journal.py) per session, in trainings/ at the top of the repository (not in git,
kept by updates). They may use up to MAX_BYTES, or less when the SD card is getting full, see
limit(); when a new one is saved, the oldest are deleted until they fit again. The newest one is
always kept.

The rower program writes them (recorder.py), the web page lists, downloads and deletes them.

totals.json in the same folder is the rowing odometer: sessions, distance, time, strokes and
calories of every saved session since the last reset. It is not lowered when old sessions are
deleted (automatically or on the web page); only "Reset totals" on the web page sets it to zero.
"""

import json
import logging
import os
import re
import shutil
import threading
import time
import zlib

from adapters import devices
from adapters.trainings import fitfile, ftp, journal, load as training_load, rowing as rowing_page, rowingfit, session as sessions

logger = logging.getLogger(__name__)

REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
TRAININGS_DIR = os.environ.get("PIROWFLO_TRAININGS_DIR", os.path.join(REPO_DIR, "trainings"))
MAX_BYTES = 5 * 1000 * 1000 * 1000     # 5 GB: half an hour of rowing with force curves takes about 0.1 MB
ALWAYS_BYTES = 100 * 1000 * 1000       # never less than this, however full the SD card is
KEEP_FREE = 500 * 1000 * 1000          # the trainings leave this much of the SD card free
UPLOAD = "restore.upload"              # a backup being restored (adapters/backup.py), soon gone again
ID_RE = re.compile(r"^\d{8}-\d{6}(-\d{1,2})?$")

FILES = (".fit", ".data.gz", ".json")    # the .json last: a training without it is not listed

TOTAL_KEYS = ("sessions", "distance_m", "duration_s", "strokes", "kcal")

_lock = threading.Lock()
_settings_lock = threading.Lock()


def _dir(path):
    return path or TRAININGS_DIR


def valid_id(tid):
    return isinstance(tid, str) and bool(ID_RE.match(tid))


def _write(path, data):
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())      # on the SD card before it gets its name: a power cut leaves no empty file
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


def save(session, interface=None, outputs=None, path=None, tags=None, athlete=None, rowing=None):
    """Write the FIT file and the summary; returns the training id. tags: extra summary
    fields (water_l: the rower's water level, so sessions can be compared; rower: its id; rower_name: what it
    was called, for when it is forgotten; sensor: what measured it, where a rower can have several); rower_type and
    input_name only pick the FIT file's manufacturer and are not kept. rowing: what the rowing
    page shows of the session (rowing.analyze)."""
    d = _dir(path)
    s = session["summary"]
    try:
        ld = training_load.analyze(session, athlete)
    except Exception as e:  # the basic FIT file is still saved
        logger.warning("Could not work out the training load: %s", e)
        ld = {}
    try:
        effort = ftp.effort(session["records"], s["start"], rowing)
    except Exception as e:
        logger.warning("Could not estimate the FTP: %s", e)
        effort = None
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
        summary.update({k: v for k, v in (tags or {}).items() if (k in ("water_l", "rower", "rower_name", "apps") or k == "sensor" and v)})
        summary["athlete"] = {"id": athlete["id"], "name": athlete["name"]} if athlete else None
        summary["weight_kg"] = athlete.get("weight_kg") if athlete else None      # for W/kg, as it was that day
        summary["load"] = _load_summary(ld)
        if rowing:
            summary["rowing"] = rowing
        summary["ftp_effort"] = effort
        if interface == "sr":
            summary["pull_on_time"] = True      # see fine_pull
        summary.update(id=tid, interface=interface, outputs=outputs or [], fit_bytes=len(fit),
                       splits=[{"distance_m": l["end_distance_m"], "lap_m": l["distance_m"], "time_s": l["time_s"],
                                "total_s": round(l["end"] - s["start"], 1), "pace_s": l["pace_s"], "spm": l["avg_spm"],
                                "watts": l["avg_watts"], "hr": l["avg_hr"], "full": l["full"]}
                               for l in session["laps"]])
        totals = _read_totals(d)          # before writing this session (first use counts the others)
        _write(os.path.join(d, tid + ".fit"), fit)
        _write(os.path.join(d, tid + ".data.gz"), journal.pack(session))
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


def add(tid, key, value, path=None):
    """Add something to a saved training that was only known after it was saved. False if it is gone."""
    with _lock:
        s = load(tid, path)
        if not s:
            return False
        s[key] = value
        _write(os.path.join(_dir(path), tid + ".json"), json.dumps(s).encode())
    return True


def put(tid, summary, files, path=None):
    """Write a training from a backup (adapters/backup.py); the totals stay as they are. files:
    {".fit": bytes, ".data.gz": bytes}. Returns its id: another one if this one is taken."""
    d = _dir(path)
    with _lock:
        os.makedirs(d, exist_ok=True)
        base, n = tid[:15], 1
        while os.path.exists(os.path.join(d, tid + ".json")):
            n += 1
            tid = "%s-%d" % (base, n)
        for ext, data in files.items():
            _write(os.path.join(d, tid + ext), data)
        _write(os.path.join(d, tid + ".json"), json.dumps(dict(summary, id=tid)).encode())
    fine_rate(tid, path)
    fine_pull(tid, path)
    add_effort(tid, path)
    return tid


def fine_rate(tid, path=None):
    """Trainings used to be saved with whole average stroke rates (an int). Work them out with one
    decimal, from the seconds or, for one without them, from its strokes and time. Only once: the
    result is a float. What doesn't fit the saved number is left as it was."""
    s = load(tid, path)
    if not s or not isinstance(s.get("avg_spm"), int):
        return False

    def finer(old, new):
        return new if old and new and abs(new - old) <= 0.6 else old

    rs = records(tid, path)
    page, splits = s.get("rowing") or {}, s.get("splits") or []
    if rs:
        rate = sessions.average_rate(rs)
        laps = sessions.laps(rs, 0)
        if len(laps) >= len(splits):
            splits = [dict(x, spm=finer(x.get("spm"), l["avg_spm"])) for x, l in zip(splits, laps)]
        own = sessions.average_rate([r for r in rs if r["t"] <= (page.get("time_s") or 0) + 0.5])
    else:
        rate = own = round((s.get("strokes") or 0) * 60 / s["duration_s"], 1) if s.get("duration_s") else 0
    with _lock:
        s = load(tid, path)                 # it may have changed or gone meanwhile
        if not s:
            return False
        s.update(avg_spm=float(finer(s["avg_spm"], rate)), splits=splits)
        if s.get("rowing"):
            s["rowing"]["spm"] = finer(s["rowing"].get("spm"), own)
        _write(os.path.join(_dir(path), tid + ".json"), json.dumps(s).encode())
        _rows.pop((_dir(path), tid), None)
    return True


def fine_pull(tid, path=None):
    """The average pull and recovery of a SmartRow training used to be saved with a pull that ended too
    late (smartrow/rhythm.py). Work them out again from its seconds, which records() corrects."""
    s = load(tid, path)
    if not s or s.get("interface") != "sr" or s.get("pull_on_time") or not (s.get("extras") or {}).get("drive_s"):
        return False
    new = sessions.average_pull(records(tid, path) or [])
    if not new:
        return False
    with _lock:
        s = load(tid, path)                 # it may have changed or gone meanwhile
        if not s:
            return False
        s["extras"].update(new)
        s["pull_on_time"] = True
        _write(os.path.join(_dir(path), tid + ".json"), json.dumps(s).encode())
        _rows.pop((_dir(path), tid), None)
    return True


def add_effort(tid, path=None):
    """Trainings saved before there was an FTP estimate (ftp.py) get theirs from their seconds."""
    s = load(tid, path)
    if not s or "ftp_effort" in s:
        return False
    rs = records(tid, path)
    effort = ftp.effort(rs, 0, s.get("rowing")) if rs else None      # t counts from the start
    with _lock:
        s = load(tid, path)                 # it may have changed or gone meanwhile
        if not s:
            return False
        s["ftp_effort"] = effort
        _write(os.path.join(_dir(path), tid + ".json"), json.dumps(s).encode())
        _rows.pop((_dir(path), tid), None)
    return True


def bring_up_to_date(path=None):
    """fine_rate(), fine_pull() and add_effort() for all trainings; the web page does it when it starts."""
    for work, what in ((fine_rate, "Average stroke rate with one decimal"), (fine_pull, "End of the pull corrected"),
                       (add_effort, "FTP estimated")):
        done = 0
        for tid in ids(path):
            try:
                done += work(tid, path)
            except Exception as e:  # that one keeps its numbers
                logger.warning("%s: not for %s: %s", what, tid, e)
        if done:
            logger.info("%s for %d trainings", what, done)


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
    for ext in FILES:
        try:
            total += os.path.getsize(os.path.join(d, tid + ext))
        except OSError:
            pass
    return total


def used_bytes(path=None):
    d = _dir(path)
    return sum(_size(d, tid) for tid in ids(path))


def limit(used, path=None):
    """How many bytes the trainings may use, now that they use this many: MAX_BYTES, or what the SD
    card has room for. Other things that fill the card never push them below ALWAYS_BYTES."""
    d = _dir(path)
    try:
        free = shutil.disk_usage(d).free
    except OSError:                    # no folder yet
        return MAX_BYTES
    try:
        free += os.path.getsize(os.path.join(d, UPLOAD))
    except OSError:
        pass
    return min(MAX_BYTES, max(ALWAYS_BYTES, used + free - KEEP_FREE))


def _prune(d):
    """Delete the oldest sessions until all fit in limit() (the newest one always stays)."""
    newest_first = ids(d)
    sizes = [_size(d, tid) for tid in newest_first]
    used = sum(sizes)
    max_bytes = limit(used, d)
    for tid, size in reversed(list(zip(newest_first[1:], sizes[1:]))):
        if used <= max_bytes:
            break
        _remove(d, tid)
        used -= size


def _remove(d, tid):
    for ext in FILES:
        try:
            os.remove(os.path.join(d, tid + ext))
        except FileNotFoundError:
            pass


def load(tid, path=None):
    if not valid_id(tid):
        return None
    try:
        with open(os.path.join(_dir(path), tid + ".json")) as f:
            s = json.load(f)
    except (OSError, ValueError):
        return None
    if s.get("max_watts") == 0:        # the rower sent no power; it was saved as 0 W in zone 1 before
        s["load"] = {k: v for k, v in (s.get("load") or {}).items() if k == "hr_zones"}
    return s


LIST_KEYS = ("id", "start", "duration_s", "distance_m", "pace_s", "avg_watts", "avg_spm", "avg_hr",
             "strokes", "kcal", "interface", "sensor", "water_l", "athlete")


def shown(s):
    """A saved training as the web page shows it. A finished set distance or time counts up to its end,
    as on the Rowing page: a finished 200 m is 200 m, also when the rower's last value was 202 m. The
    saved file and the FIT file keep what the rower counted."""
    r = s.get("rowing") or {}
    if not r.get("done") or r.get("type") not in ("distance", "time") or not r.get("distance_m") or not r.get("time_s"):
        return s
    metres, seconds = r["distance_m"], r["time_s"]
    out = dict(s, distance_m=metres, duration_s=seconds, pace_s=r.get("pace_s") or s.get("pace_s"))
    splits = [dict(x) for x in s.get("splits") or []]
    if splits:                              # the last split ends there too
        last = splits[-1]
        lap_m = last["lap_m"] - (last["distance_m"] - metres)
        time_s = last["time_s"] - (last["total_s"] - seconds)
        if lap_m > 0 and time_s > 0:
            last.update(distance_m=round(metres), total_s=seconds, lap_m=round(lap_m, 1), time_s=round(time_s, 1),
                        pace_s=round(time_s / lap_m * 500, 1))
        elif len(splits) > 1:               # it began after the end
            splits.pop()
        out["splits"] = splits
    return out


def _settings(path=None):
    try:
        with open(os.path.join(_dir(path), "settings.json")) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_settings(change, path=None):
    os.makedirs(_dir(path), exist_ok=True)
    with _settings_lock:
        _write(os.path.join(_dir(path), "settings.json"), json.dumps(dict(_settings(path), **change)).encode())


def protect(path=None):
    """Whether the running session is written to the SD card every 30 s (journal.py). On unless it
    was switched off on the System tab."""
    return _settings(path).get("protect") is not False


def set_protect(on, path=None):
    if not isinstance(on, bool):
        raise ValueError("on or off is needed")
    _save_settings({"protect": on}, path)


CLOCKS, DATES = ("24", "12"), ("dmy", "mdy")     # the first one is the default


def dates(path=None):
    """How the web pages and the names of downloads write times and dates (System tab):
    {"clock": "24" or "12", "dates": "dmy" (23 Dec 2026) or "mdy" (Dec 23, 2026)}"""
    s = _settings(path)
    return {k: s.get(k) if s.get(k) in known else known[0] for k, known in (("clock", CLOCKS), ("dates", DATES))}


def set_dates(clock=None, dates=None, path=None):
    """Change one of them, or both."""
    new = {k: v for k, v in (("clock", clock), ("dates", dates)) if v is not None}
    if not new or new.get("clock", "24") not in CLOCKS or new.get("dates", "dmy") not in DATES:
        raise ValueError("clock is 24 or 12, dates is dmy or mdy")
    _save_settings(new, path)


TRAINER = ("off", "after", "live")               # see trainer.py; the first one is the default


def trainer(path=None):
    """Whether the trainer is off, has a page in the summary ("after") or gives tips while rowing too ("live")."""
    mode = _settings(path).get("trainer")
    return mode if mode in TRAINER else TRAINER[0]


def set_trainer(mode, path=None):
    if mode not in TRAINER:
        raise ValueError("off, after or live is needed")
    _save_settings({"trainer": mode}, path)


FIGURE = ("off", "tip", "always")                # the first one is the default


def figure(path=None):
    """The rower beside the trainer's curve (web/static/rowing-figure.js): off, with a new tip, or all the time."""
    show = _settings(path).get("figure")
    return show if show in FIGURE else FIGURE[0]


def set_figure(show, path=None):
    if show not in FIGURE:
        raise ValueError("off, tip or always is needed")
    _save_settings({"figure": show}, path)


def file_date(ymd, path=None):
    """"20261223" as it is in the name of a download: "23-12-2026", or "12-23-2026"."""
    y, m, d = ymd[:4], ymd[4:6], ymd[6:8]
    return "-".join((m, d, y) if dates(path)["dates"] == "mdy" else (d, m, y))


def what(row):
    """What was rowed as one word, to filter by: distance-5000, time-1800, pyramid, hiit, steps, free
    ("Just row") or app (External app: nothing started on the rowing page, with an app or watch connected)."""
    known = row["type"] in ("distance", "time") and row["target"]
    if known:
        return "%s-%d" % (row["type"], row["target"])
    return row["type"] if row["type"] in rowing_page.BLOCKS else "app" if row.get("app") and not row["planned"] else "free"


def rower_names(maintenance_path=None):
    """See maintenance.rower_names(); {} if that fails, so that the trainings are there all the same."""
    if maintenance_path is False:
        return {}
    try:
        from adapters import maintenance
        return maintenance.rower_names(maintenance_path)
    except Exception as e:
        logger.warning("Could not read the names of the rowers: %s", e)
        return {}


def rowed_on(s, names):
    """The name of the rower a training was made on: as it is called now, or as it was when it is gone. "" if
    that isn't known."""
    rid = s.get("rower") or (s.get("interface") if s.get("interface") in ("s4", "sr") else None)
    return names.get(rid) or s.get("rower_name") or ""


def listing(path=None):
    """Summaries for the list (without the splits), newest first."""
    out, short, apart, names = [], [], devices.apart(), rower_names()
    for tid in ids(path):
        s = load(tid, path)
        if s:
            seen = shown(s)
            row = {k: seen.get(k) for k in LIST_KEYS}
            row["tss"] = (s.get("load") or {}).get("tss")   # for sorting the list by TSS
            kind = _rows[(_dir(path), tid)] = rowing_page.row(s)      # what was rowed: distance, time, pyramid, hiit, steps or free
            row.update(kind=kind["type"], target=kind["target"], what=what(kind), name=kind.get("name"), about=kind.get("about"),
                       rowing_fit=_strokes_kept(s, tid, path), rowed_on=rowed_on(s, names))
            out.append(row)
            row["apart"] = kind["rower"] in apart
            short.append(dict(kind, apart=row["apart"]))
    best = rowing_page.record_ids(short)
    for row in out:
        row["record"] = row["id"] in best
    used = used_bytes(path)
    return {"trainings": out, "max_bytes": limit(used, path), "used_bytes": used, "totals": totals(path),
            "protect": protect(path)}


_rows = {}      # id -> row of the rowing page, so a Pi Zero reads each file only once


def rows(path=None):
    """Every session as a short row (rowing.row), for the rowing page's records and progress. apart: rowed on
    a rower that is kept out of Progress (devices.py), as it is set now."""
    d, out, apart = _dir(path), [], devices.apart()
    for tid in ids(path):
        key = (d, tid)
        if key not in _rows:
            s = load(tid, path)
            if not s:
                continue
            _rows[key] = rowing_page.row(s)
        out.append(dict(_rows[key], apart=_rows[key]["rower"] in apart))
    return out


def records(tid, path=None):
    """Every second of a training with its force curve (t = seconds since the start), or None for
    one saved before these files existed."""
    if not valid_id(tid):
        return None
    try:
        with open(os.path.join(_dir(path), tid + ".data.gz"), "rb") as f:
            facts, out = journal.unpack(f.read())
    except (OSError, EOFError, ValueError, zlib.error):      # zlib: a damaged file
        return None
    if facts.get("old_pulls") and (load(tid, path) or {}).get("interface") == "sr":
        journal.pulls_on_time(out)          # the file itself stays as it is, so it can't happen twice
    return out


def has_start(start, path=None):
    """Whether a session that started at that time (give or take 3 s) is saved already."""
    names = [time.strftime("%Y%m%d-%H%M%S", time.localtime(start + n)) for n in range(-3, 4)]
    return any(tid[:15] in names for tid in ids(path))


def fit_path(tid, path=None):
    if not valid_id(tid):
        return None
    p = os.path.join(_dir(path), tid + ".fit")
    return p if os.path.isfile(p) else None


def _strokes_kept(s, tid, path):
    return bool(s and s.get("strokes")) and os.path.isfile(os.path.join(_dir(path), tid + ".data.gz"))


def has_rowing_fit(tid, path=None):
    """Whether rowing_fit() can make a file: every second was kept and the rower counts strokes."""
    return _strokes_kept(load(tid, path), tid, path)


def fit_file(tid, strokes=False, path=None):
    """The training's FIT file as bytes, or None; strokes: the one with a record per stroke."""
    if strokes:
        return rowing_fit(tid, path)
    p = fit_path(tid, path)
    try:
        with open(p, "rb") as f:
            return f.read()
    except (OSError, TypeError):        # none, or deleted meanwhile
        return None


def fit_name(tid, strokes=False, path=None):
    """"pirowflo-23-12-2026-181500.fit" for the training 20261223-181500"""
    return "pirowflo-%s%s%s.fit" % (file_date(tid, path), tid[8:], "-rowing" if strokes else "")


def export(start=None, end=None, athlete=None, strokes=False, rowed=None, known=None, path=None):
    """The FIT files of many trainings for web/zipstream.py, oldest first: those that began from
    start up to end (epoch), of one athlete ("guest": rowed without one), rowed: only this kind, see
    what(), or "records". known: the athletes there are, the trainings of others go with the guest's, as on the
    page. One without the file is left out."""
    best = rowing_page.record_ids(rows(path)) if rowed == "records" else ()
    for tid in reversed(ids(path)):
        s = load(tid, path)
        if not s or (start is not None and s["start"] < start) or (end is not None and s["start"] >= end):
            continue
        who = (s.get("athlete") or {}).get("id", "guest")
        if known is not None and who not in known:
            who = "guest"
        if athlete and who != athlete:
            continue
        if rowed and (tid not in best if rowed == "records" else what(rowing_page.row(s)) != rowed):
            continue
        data = fit_file(tid, strokes, path)
        if data:
            yield fit_name(tid, strokes, path), s["start"], data


def rowing_fit(tid, path=None):
    """The training as a FIT file with one record per stroke (rowingfit.py), or None. Made when it
    is asked for, so it takes no room on the SD card."""
    s, rs, fit = load(tid, path), records(tid, path), fit_path(tid, path)
    if not s or not rs or not fit:
        return None
    with open(fit, "rb") as f:
        maker = fitfile.manufacturer_of(f.read(64))
    for r in rs:
        r["t"] = int(round(r["t"])) + s["start"]
        r["ends"] = [[e[0], e[1] + s["start"]] + e[2:] for e in r.get("ends") or ()]
    return rowingfit.activity(s, rs, (s.get("rowing") or {}).get("parts"), manufacturer=maker)


def delete(tid, path=None):
    if not valid_id(tid):
        raise ValueError("bad training id")
    d = _dir(path)
    if not os.path.exists(os.path.join(d, tid + ".json")):
        raise ValueError("training not found")
    with _lock:
        _remove(d, tid)
