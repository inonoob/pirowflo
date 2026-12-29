"""Backup: everything PiRowFlo has saved in one ZIP file, putting it back on a new Pi, and the full
reset to default, which deletes the same set.

The System tab downloads the file and restores it. In the ZIP:

    backup.json                    {"format": 1, "created": epoch, "version": "master 1a2b3c4 ..."}
    trainings/<id>.json .fit .data.gz    every training, as in trainings/ (see trainings/store.py)
    trainings/totals.json, settings.json
    athletes.json, devices.json, maintenance.json, own-trainings.json
    screen.ini                     the OLED screen's settings.ini

A restore never deletes a training and never adds one twice. The athletes are matched, since a
training names its athlete by id and "a1" can be someone else on another Pi. The rest of the
settings is only replaced when that is asked for.

trainings/backup.json on the Pi remembers which trainings are in a backup, for the line "2 new
trainings since" on the System tab.
"""

import configparser
import contextlib
import io
import json
import logging
import os
import re
import secrets
import shutil
import threading
import time
import zipfile

from adapters import athletes, devices, maintenance
from adapters.trainings import own, rowing, store

logger = logging.getLogger(__name__)

FORMAT = 1                          # only raised when an older PiRowFlo can't read the file any more
MAX_UPLOAD = store.MAX_BYTES * 6 // 5   # all trainings, and some room for the ZIP itself
MAX_ENTRY = 30 * 1000 * 1000        # unpacked, one file
MAX_JSON = 3 * 1000 * 1000
MAX_ENTRIES = 500000                # three per training
SPARE = 50 * 1000 * 1000            # stays free on the SD card

SCREEN_INI = os.path.join(store.REPO_DIR, "src", "adapters", "screen", "settings.ini")
SCREEN_DEFAULT = os.path.join(store.REPO_DIR, "src", "adapters", "screen", "settings.ini.orig")
ENTRY_RE = re.compile(r"^trainings/(\d{8}-\d{6}(?:-\d{1,2})?)(\.json|\.fit|\.data\.gz)$")
NUMBERS = ("start", "duration_s", "distance_m", "pace_s", "avg_watts", "avg_spm", "avg_hr", "strokes", "kcal")


def _settings_files():
    """(name in the ZIP, module that keeps it, its file, a key it must have)"""
    return (("devices.json", devices, devices.DEVICES_FILE, "saved"),
            ("maintenance.json", maintenance, maintenance.MAINTENANCE_FILE, "rowers"),
            ("own-trainings.json", own, own.OWN_FILE, "trainings"))


# --- making a backup -------------------------------------------------------------------------

def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def _state_path():
    return os.path.join(store.TRAININGS_DIR, "backup.json")


def _state():
    """{"time": when the last backup was made or None, "ids": trainings that are in one}"""
    try:
        data = json.loads(_read(_state_path()) or b"{}")
        return {"time": data.get("time"), "ids": list(data.get("ids") or [])}
    except (ValueError, AttributeError, TypeError):
        return {"time": None, "ids": []}


def _remember(when, ids):
    os.makedirs(store.TRAININGS_DIR, exist_ok=True)
    store._write(_state_path(), json.dumps({"time": when, "ids": sorted(ids)}).encode())


def filename():
    return "pirowflo-backup-%s.zip" % store.file_date(time.strftime("%Y%m%d"))


def entries(version=None):
    """The files of a backup for web/zipstream.py. Once all are sent, the backup is remembered."""
    now, d, done = int(time.time()), store.TRAININGS_DIR, []
    yield "backup.json", now, json.dumps({"format": FORMAT, "created": now, "version": version}).encode()
    others = [(name, path) for name, _module, path, _key in _settings_files()]
    others += [("athletes.json", athletes.ATHLETES_FILE), ("screen.ini", SCREEN_INI),
               ("trainings/settings.json", os.path.join(d, "settings.json"))]
    for name, path in others:
        data = _read(path)
        if data is not None:
            yield name, now, data
    yield "trainings/totals.json", now, json.dumps(store.totals()).encode()
    for tid in store.ids():
        summary = store.load(tid)
        if not summary:
            continue                                   # deleted meanwhile, or damaged
        for ext in store.FILES:
            data = _read(os.path.join(d, tid + ext))
            if data is not None:
                yield "trainings/" + tid + ext, summary.get("start"), data
        done.append(tid)
    _remember(now, done)
    logger.info("Backup made: %d trainings", len(done))


def info():
    """For the System tab: the last backup and how a restore is going."""
    st, ids = _state(), store.ids()
    known = set(st["ids"])
    with _lock:
        restore, sending = {k: v for k, v in _job.items() if k != "path"}, _sending > 0
    return {"now": time.time(), "sending": sending, "last": st["time"], "trainings": len(ids), "new": sum(tid not in known for tid in ids),
            "restore": restore}


# --- reading a backup ------------------------------------------------------------------------

class Backup:
    """An opened backup file. ValueError when it isn't one, or is damaged."""

    def __init__(self, path):
        try:
            self.zip = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError, ValueError):
            raise ValueError("This is not a PiRowFlo backup, or the file is not complete.")
        try:
            self._open()
        except ValueError:
            self.zip.close()
            raise
        except Exception as e:                         # zipfile raises many kinds
            logger.info("Backup not readable: %s", e)
            self.zip.close()
            raise ValueError("The backup file is damaged.")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.zip.close()

    def _open(self):
        infos = self.zip.infolist()
        if len(infos) > MAX_ENTRIES:
            raise ValueError("The backup file is damaged.")
        self.files = {i.filename: i for i in infos}    # only names known here are ever read
        about = self.json("backup.json")
        if not isinstance(about, dict) or not isinstance(about.get("format"), int):
            raise ValueError("This is not a PiRowFlo backup.")
        if about["format"] > FORMAT:
            raise ValueError("This backup was made by a newer PiRowFlo. Press Update PiRowFlo first.")
        self.created = about["created"] if isinstance(about.get("created"), (int, float)) else 0
        if any(i.file_size > MAX_ENTRY for i in infos) or sum(i.file_size for i in infos) > 2 * MAX_UPLOAD or self.zip.testzip():
            raise ValueError("The backup file is damaged.")
        self.trainings = {}                            # id -> summary
        for name in self.files:
            m = ENTRY_RE.match(name)
            if m and m.group(2) == ".json":
                s = self.json(name)
                if self._good(s, m.group(1)):
                    self.trainings[m.group(1)] = s
                else:
                    logger.warning("Backup: training %s is not readable, left out", m.group(1))

    @staticmethod
    def _good(s, tid):
        """A summary the web pages can show."""
        try:
            if s["id"] != tid or not s["start"]:
                return False
            if any(isinstance(s.get(k), bool) or not isinstance(s.get(k), (int, float, type(None))) for k in NUMBERS):
                return False
            rowing.row(s)
            who = s.get("athlete")
            return who is None or isinstance(who["id"], str) and isinstance(who["name"], str)
        except Exception:
            return False

    def bytes(self, name, limit=MAX_ENTRY):
        entry = self.files.get(name)
        if entry is None or entry.file_size > limit:
            return None
        return self.zip.read(entry)

    def json(self, name):
        data = self.bytes(name, MAX_JSON)
        try:
            return None if data is None else json.loads(data)
        except ValueError:
            return None

    def files_of(self, tid):
        """{extension: contents} of a training, without the summary."""
        out = {}
        for ext, start in ((".fit", None), (".data.gz", b"\x1f\x8b")):
            data = self.bytes("trainings/" + tid + ext)
            if data and (data[8:12] == b".FIT" if start is None else data.startswith(start)):
                out[ext] = data
        return out

    def size_of(self, tid):
        return sum(self.files[n].file_size for n in ("trainings/" + tid + e for e in store.FILES) if n in self.files)

    def settings(self):
        """The settings in the file that can be used, by name in the ZIP."""
        out = {}
        for name, module, _path, key in _settings_files():
            data = self.json(name)
            if isinstance(data, dict) and key in data:
                try:
                    out[name] = module._clean(data)    # also brings older files up to date
                except Exception as e:
                    logger.warning("Backup: %s is not readable, left out: %s", name, e)
        return out


def _same(s):
    """Two trainings are the same one when this is equal (ids can differ in another time zone)."""
    return int(s["start"]), round(s.get("distance_m") or 0)


def _here():
    """The trainings on this Pi: {_same(): summary}."""
    out = {}
    for tid in store.ids():
        s = store.load(tid)
        try:
            out[_same(s)] = s
        except (TypeError, KeyError, ValueError):      # an unreadable one
            continue
    return out


def _to_add(backup, here):
    """(ids to add, how many are left out): the newest first, as many as fit in the space for
    trainings. Those on the Pi are never deleted for it."""
    missing = sorted((t for t, s in backup.trainings.items() if _same(s) not in here), reverse=True,
                     key=lambda t: backup.trainings[t]["start"])
    used = store.used_bytes()
    free, add = store.limit(used) - used, []
    for tid in missing:
        free -= backup.size_of(tid)
        if free < 0:
            break
        add.append(tid)
    return add, len(missing) - len(add)


def look(path):
    """What is in the file and what a restore would do, for the question on the page."""
    with Backup(path) as b:
        add, left_out = _to_add(b, _here())
        starts = [s["start"] for s in b.trainings.values()]
        people = athletes._clean(b.json("athletes.json"))["athletes"]
        return {"created": b.created, "trainings": len(starts), "add": len(add), "left_out": left_out,
                "first": min(starts, default=None), "last": max(starts, default=None),
                "athletes": len(people), "settings": bool(b.settings())}


# --- restoring -------------------------------------------------------------------------------

def _match_athletes(backup, here, theirs, ours):
    """{athlete id in the backup: id on this Pi}. The same person is found by a training that is
    in both, else by id and name, else by name; everyone else gets a free id."""
    def names(data, trainings):
        out = {}
        for s in sorted(trainings, key=lambda s: s["start"]):
            who = s.get("athlete")
            if who:
                out[who["id"]] = who["name"]           # also athletes who were removed since
        out.update({a["id"]: a["name"] for a in data["athletes"]})
        out.pop("guest", None)
        return out
    b_names, p_names = names(theirs, backup.trainings.values()), names(ours, here.values())
    ids = {"guest": "guest"}
    for s in backup.trainings.values():
        same = here.get(_same(s))
        if same and s.get("athlete") and same.get("athlete") and "guest" not in (s["athlete"]["id"], same["athlete"]["id"]):
            ids[s["athlete"]["id"]] = same["athlete"]["id"]
    for aid, name in b_names.items():
        if aid not in ids and p_names.get(aid, "").casefold() == name.casefold():
            ids[aid] = aid
    for aid, name in b_names.items():
        if aid not in ids:
            ids[aid] = next((p for p, n in p_names.items() if n.casefold() == name.casefold() and p not in ids.values()), None)
    used = set(p_names) | {v for v in ids.values() if v}
    for aid in b_names:
        if not ids[aid]:
            n = 1
            while "a%d" % n in used:
                n += 1
            ids[aid] = aid if aid not in used else "a%d" % n
            used.add(ids[aid])
    return ids


def _restore_athletes(theirs, ids, replace):
    """Add the athletes that are missing here; replace: those here get the backup's values too."""
    with athletes._lock:
        ours = athletes.load()
        for a in theirs["athletes"]:
            a = dict(a, id=ids[a["id"]])
            old = athletes.get(ours, a["id"])
            old = old if old in ours["athletes"] else None
            if old and not replace:
                continue
            for other in ours["athletes"]:             # a strap belongs to one athlete
                if other is not old and a["hr_strap"] and other["hr_strap"] == a["hr_strap"]:
                    if replace:
                        other["hr_strap"] = None
                    else:
                        a["hr_strap"] = None
            if old:
                ours["athletes"][ours["athletes"].index(old)] = a
            else:
                ours["athletes"].append(a)
        if replace:
            ours["current"] = ids.get(theirs["current"], "guest")
        athletes.save(ours)


def _merge_totals(saved, ours, newer):
    """The odometer of the backup and what was rowed here since. The same count that just went on
    (it started at the same moment) has everything already."""
    if ours and ours["since"] == saved["since"] and ours["sessions"] >= saved["sessions"]:
        return ours
    out = dict(saved)
    for s in newer:
        store._add(out, s)
    return out


def _restore_totals(backup, here, ids, replace):
    data = backup.json("trainings/totals.json")
    if not isinstance(data, dict):
        return
    in_backup = {_same(s) for s in backup.trainings.values()}
    newer = [s for key, s in here.items() if key not in in_backup and s["start"] > backup.created]
    people = data.get("athletes") if isinstance(data.get("athletes"), dict) else {}
    with store._lock:
        ours = store._read_totals(store.TRAININGS_DIR)
        out = _merge_totals(store._clean_totals(data), ours, newer) if replace else dict(ours)
        out["athletes"] = dict(ours["athletes"])
        for aid, total in people.items():
            aid = ids.get(aid)
            if not aid or not isinstance(total, dict) or (aid in ours["athletes"] and not replace):
                continue
            out["athletes"][aid] = _merge_totals(store._clean_totals(total), ours["athletes"].get(aid),
                                                 [s for s in newer if (s.get("athlete") or {}).get("id") == aid])
        store._write_totals(store.TRAININGS_DIR, out)


def _restore_screen(data):
    """The pins and the choice of the OLED screen. The fonts' places belong to this Pi, and
    without a screen there is nothing to do."""
    if not data or not os.path.exists(SCREEN_INI):
        return
    old, new = configparser.ConfigParser(), configparser.ConfigParser()
    new.read(SCREEN_INI)
    old.read_file(io.StringIO(data.decode("utf-8", "replace")))
    for section, allowed in (("Pins", r"\d|1\d|2[0-7]"), ("PiRowFloSettings", r"[01]")):
        if old.has_section(section) and new.has_section(section):
            for key, value in old.items(section):
                if re.fullmatch(r"\d{1,2}" if key == "saverminutes" else allowed, value.strip()):
                    new.set(section, key, value.strip())
    tmp = SCREEN_INI + ".tmp"
    with open(tmp, "w") as f:
        new.write(f)
    os.replace(tmp, SCREEN_INI)


def restore(path, settings=True, progress=lambda done, total: None):
    """Put a backup back. settings: also replace the settings here by the ones in the backup.
    It can be done again after a power cut: what is there already is skipped."""
    with Backup(path) as b:
        here = _here()
        add, left_out = _to_add(b, here)
        if shutil.disk_usage(store.TRAININGS_DIR).free < sum(b.size_of(t) for t in add) + SPARE:
            raise ValueError("Not enough free space on the SD card.")
        theirs = b.json("athletes.json")
        with_people, theirs = isinstance(theirs, dict), athletes._clean(theirs)
        ids = _match_athletes(b, here, theirs, athletes.load())
        # the totals first: without a totals.json they are counted from the trainings on the Pi
        _restore_totals(b, here, ids, settings)
        if with_people:
            _restore_athletes(theirs, ids, settings)
        if settings:
            found = b.settings()
            for name, module, _path, _key in _settings_files():
                if name in found:
                    with module._lock:
                        module.save(found[name])
            _restore_screen(b.bytes("screen.ini", MAX_JSON))
            chosen = b.json("trainings/settings.json")
            if isinstance(chosen, dict):
                if isinstance(chosen.get("protect"), bool):
                    store.set_protect(chosen["protect"])
                if chosen.get("trainer") in store.TRAINER:
                    store.set_trainer(chosen["trainer"])
                if chosen.get("figure") in store.FIGURE:
                    store.set_figure(chosen["figure"])
                for key, known in (("clock", store.CLOCKS), ("dates", store.DATES)):
                    if chosen.get(key) in known:
                        store.set_dates(**{key: chosen[key]})
        kept = {}                                      # id in the backup -> id on this Pi
        for n, tid in enumerate(add):
            progress(n, len(add))
            summary = dict(b.trainings[tid])
            who = summary.get("athlete")
            if who:
                summary["athlete"] = dict(who, id=ids[who["id"]])
            kept[tid] = store.put(tid, summary, b.files_of(tid))
        for tid, s in b.trainings.items():
            if _same(s) in here:
                kept[tid] = here[_same(s)]["id"]
        st = _state()
        _remember(max(st["time"] or 0, b.created) or None, set(st["ids"]) | set(kept.values()))
        os.sync()
    logger.info("Backup restored: %d trainings added, settings %s", len(add), "replaced" if settings else "kept")
    return {"added": len(add), "left_out": left_out, "settings": settings}


# --- the upload and the restore, as the web page follows them --------------------------------

_lock = threading.Lock()
_job = {"state": "idle"}        # idle, receiving, ready (looked at, waits for a yes), restoring, done, error, resetting
_sending = 0                    # backups being downloaded


def busy():
    return _job["state"] in ("restoring", "resetting")


def _upload_path():
    return os.path.join(store.TRAININGS_DIR, store.UPLOAD)      # not in /tmp: that is memory


def _set(**job):
    global _job
    with _lock:
        _job = job


def clean_up():
    """Remove an upload that was never restored (the web server calls this when it starts)."""
    try:
        os.remove(_upload_path())
    except OSError:
        pass


def receive(stream, length):
    """Save an uploaded file and look into it; returns what the page asks about."""
    global _job
    if not 0 < length <= MAX_UPLOAD:
        raise ValueError("This file is empty or too large for a backup.")
    os.makedirs(store.TRAININGS_DIR, exist_ok=True)
    with _lock:
        if _job["state"] in ("receiving", "restoring", "resetting"):
            raise ValueError("Another restore or a reset is going on.")
        _job = {"state": "receiving"}
    try:
        clean_up()
        if shutil.disk_usage(store.TRAININGS_DIR).free < length + SPARE:
            raise ValueError("Not enough free space on the SD card.")
        with open(_upload_path(), "wb") as f:
            left = length
            while left:
                data = stream.read(min(left, 65536))
                if not data:
                    raise ValueError("The upload was broken off.")
                f.write(data)
                left -= len(data)
        found = look(_upload_path())
        found["key"] = secrets.token_hex(8)            # the page restores the file it asked about
    except BaseException:
        clean_up()
        _set(state="idle")
        raise
    _set(state="ready", found=found)
    return found


def cancel(key):
    global _job
    with _lock:
        if _job["state"] != "ready" or _job["found"]["key"] != key:
            return
        _job = {"state": "idle"}
        clean_up()


def start_restore(key, settings):
    """Restore the uploaded file in the background; info() tells how it goes."""
    global _job
    if not isinstance(settings, bool):
        raise ValueError("settings must be true or false")
    with _lock:
        if _job["state"] != "ready" or _job["found"]["key"] != key:
            raise ValueError("Choose the backup file again.")
        _job = {"state": "restoring", "done": 0, "total": _job["found"]["add"]}

    def run():
        try:
            result = restore(_upload_path(), settings, lambda n, total: _set(state="restoring", done=n, total=total))
            _set(state="done", result=result, time=time.time())
        except Exception as e:                         # shown on the page
            logger.warning("Restore failed: %s", e)
            _set(state="error", error=str(e) or e.__class__.__name__, time=time.time())
        finally:
            clean_up()

    threading.Thread(target=run, name="Restore", daemon=True).start()


# --- full reset to default -------------------------------------------------------------------

@contextlib.contextmanager
def downloading():
    """Around a backup download: a reset waits for it, or the file would miss what was deleted."""
    global _sending
    with _lock:
        if _job["state"] == "resetting":
            raise ValueError("A reset is going on.")
        _sending += 1
    try:
        yield
    finally:
        with _lock:
            _sending -= 1


def reset(check=lambda: None):
    """Delete all trainings and settings, so PiRowFlo is as after a new installation. check raises
    ValueError when it can't be done now; a start is refused from before it is called (busy())."""
    global _job
    with _lock:
        if _sending:
            raise ValueError("Wait for the backup download to finish.")
        if _job["state"] in ("receiving", "restoring", "resetting"):
            raise ValueError("Wait for the restore or reset to finish.")
        before, _job = _job, {"state": "resetting"}
    try:
        check()
        before = {"state": "idle"}
        _delete_all()
    finally:
        _set(**before)
    logger.info("Full reset to default: all trainings and settings deleted")


def _delete_all():
    with store._lock:                                  # everything in the folder is PiRowFlo's
        for entry in os.scandir(store.TRAININGS_DIR) if os.path.isdir(store.TRAININGS_DIR) else ():
            if entry.is_file(follow_symlinks=False):
                os.remove(entry.path)
        store._rows.clear()
    rowing.forget_plan()
    for module, path in [(m, p) for _name, m, p, _key in _settings_files()] + [(athletes, athletes.ATHLETES_FILE)]:
        with module._lock:
            with contextlib.suppress(FileNotFoundError):
                os.remove(path)
    # The screen can't start without its settings.ini, so only the chosen input and outputs go
    # back. The pins stay: they say how the screen is wired.
    default = configparser.ConfigParser()
    default.read(SCREEN_DEFAULT)
    section = "PiRowFloSettings"
    _restore_screen(("[%s]\n" % section + "".join("%s = %s\n" % kv for kv in default.items(section))).encode())
    os.sync()
