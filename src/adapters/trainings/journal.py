"""All values of a session, second by second with every force curve, as text lines.

Two files use the same format, in the trainings folder:

  running-<start>.jsonl   the session being rowed. The recorder adds the new seconds every
                          EVERY_S and makes sure they are on the SD card, so a power cut or crash
                          costs at most that much. It is deleted once the session is saved; one
                          that is left over is saved by recorder.recover().
  <training id>.data.gz   a saved session, for charts that need more than its summary.

Lines: {"columns": [...]} first, then other {...} lines with facts about the session (a later one
replaces the same fact) and one [...] line per second. The first column is the seconds since the
start. The force curve is only written when it differs from the line before.
{"strokes": [[stroke, seconds since the start, metres, drive in s, recovery in s], ...]} after a second:
the pulls that ended since the second before it (SmartRow and S4; drive and recovery only from the S4).
{"pulls": [drive in s, recovery in s]} after a second: the average of the last strokes, when it changed.
Its name was "rhythm" while the drive of a SmartRow still ended too late (pulls_on_time() corrects those).
Both are lines of their own, so files with and without them can be read by older and newer versions.
"""

import fcntl
import gzip
import json
import os
import time

from adapters.smartrow import rhythm as smartrow_rhythm

EVERY_S = 30
COLUMNS = ("distance_m", "strokes", "kcal", "spm", "watts", "hr", "speed", "stroke_length", "work", "force")
PREFIX, SUFFIX = "running-", ".jsonl"


def _dump(data):
    return json.dumps(data, separators=(",", ":")) + "\n"


def _short(v):
    v = round(v, 3)
    return int(v) if v == int(v) else v


def encode(records, start, curve=None, rhythm=(0, 0)):
    """The lines of some records; curve, rhythm: the ones written before them. Returns (text, last curve,
    last rhythm)."""
    out = []
    for r in records:
        line = [_short(r["t"] - start)] + [_short(r[c]) for c in COLUMNS]
        if r.get("curve") != curve:
            curve = r.get("curve")
            line.append(curve)
        out.append(_dump(line))
        if r.get("ends"):
            out.append(_dump({"strokes": [[e[0], _short(e[1] - start)] + [v if v is None else _short(v) for v in e[2:]]
                                          for e in r["ends"]]}))
        now = (r.get("drive", 0), r.get("recovery", 0))
        if now != rhythm:
            rhythm = now
            out.append(_dump({"pulls": [_short(v) for v in now]}))
    return "".join(out), curve, rhythm


def header(facts):
    return _dump(dict(facts, columns=["t"] + list(COLUMNS) + ["curve"]))


def decode(lines):
    """(facts, records) with t in seconds since the start. Stops at a line that was cut off. The fact
    old_pulls: they are from "rhythm" lines."""
    facts, records, curve, rhythm = {}, [], None, (0, 0)
    for line in lines:
        try:
            data = json.loads(line)
            if isinstance(data, dict):
                ends = data.pop("strokes", None)
                if ends and records:
                    records[-1]["ends"] = ends
                if "rhythm" in data:
                    data = {"pulls": data["rhythm"], "old_pulls": True}
                if "pulls" in data:
                    drive, recovery = rhythm = data.pop("pulls")
                    if records:
                        records[-1].update(drive=drive, recovery=recovery)
                facts.update(data)
                continue
            if len(data) > len(COLUMNS) + 1:
                curve = data[len(COLUMNS) + 1]
            r = dict(zip(COLUMNS, data[1:len(COLUMNS) + 1]), t=data[0], curve=curve, drive=rhythm[0], recovery=rhythm[1])
            if len(r) != len(COLUMNS) + 4:
                break
        except (ValueError, TypeError, IndexError):
            break
        records.append(r)
    return facts, records


def pulls_on_time(records):
    """Correct the pulls of a SmartRow session with old_pulls."""
    for r in records:
        if r["drive"] > smartrow_rhythm.LATE_S:
            r["drive"], r["recovery"] = (_short(v) for v in smartrow_rhythm.on_time(r["drive"], r["recovery"]))


def pack(session):
    """The bytes of a saved session's .data.gz."""
    start = session["summary"]["start"]
    text = header({"start": start}) + encode(session["records"], start)[0]
    return gzip.compress(text.encode(), 6, mtime=0)


def unpack(data):
    return decode(gzip.decompress(data).decode().splitlines())


class Journal:
    """Writes the running session. The file stays locked while the rower program lives, so
    nobody takes it for a left-over one."""

    def __init__(self, folder):
        self.folder = folder
        self.close()

    def close(self):
        """Forget the file (it stays on the card)."""
        if getattr(self, "file", None):
            self.file.close()
        self.file = self.path = self.curve = None
        self.rhythm = (0, 0)
        self.count, self.facts, self.written_at = 0, {}, None

    def due(self, now):
        return self.written_at is None or now - self.written_at >= EVERY_S

    def write(self, records, start, facts, now):
        """Add what is new. start: like the records' t; facts: {"start": unix time, ...}."""
        self.written_at = now             # also when it fails: don't try again every second
        if not self.file:
            os.makedirs(self.folder, exist_ok=True)
            self.path = os.path.join(self.folder, "%s%d%s" % (PREFIX, time.time() * 1000, SUFFIX))
            self.file = open(self.path, "a")
            fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.file.write(header({}))
        new = {k: v for k, v in facts.items() if k not in self.facts or self.facts[k] != v}
        text, self.curve, self.rhythm = encode(records[self.count:], start, self.curve, self.rhythm)
        self.count = len(records)
        self.file.write((_dump(new) if new else "") + text)
        self.file.flush()
        os.fsync(self.file.fileno())
        self.facts = dict(facts)

    def delete(self):
        """The session is saved (or too short to keep)."""
        path = self.path
        if path:
            os.remove(path)
        self.close()

    def restart(self, now):
        """Drop the file, after an error or when switched off: the next write puts the whole
        session in a new one."""
        try:
            self.delete()
        except OSError:
            self.close()
        self.written_at = now


def left_over(folder):
    """Yields (path, facts, records) of every session that was never saved, locked meanwhile."""
    try:
        names = sorted(n for n in os.listdir(folder) if n.startswith(PREFIX) and n.endswith(SUFFIX))
    except OSError:
        return
    for name in names:
        path = os.path.join(folder, name)
        try:
            f = open(path, errors="replace")
        except OSError:
            continue
        with f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                continue                  # being rowed right now, or saved by the other program
            if not os.path.exists(path):
                continue
            facts, records = decode(f)
            if facts.pop("old_pulls", None) and facts.get("interface") == "sr":
                pulls_on_time(records)
            yield path, facts, records
