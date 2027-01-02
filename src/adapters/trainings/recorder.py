"""Record each rowing session and save it as a FIT file when it ends.

Runs as one more thread in the rower program, next to LiveStatus: it only reads the latest values
the adapters hand to the BLE / ANT+ threads (LatestDeque.latest), once a second. It never writes
to the queues and catches its own errors, so the S4 / SmartRow / FTMS inputs and the BLE / ANT+
outputs work the same with or without it.

It also owns the workout state (adapters/workout.py): it tells the outputs when a session starts
and ends, and ends the session when a trigger asks (End workout, KEY2, a button) or when the
training set on the rowing page is done.

Unless switched off on the System tab, the running session is also written to the SD card every
30 s (journal.py). After a power cut or
crash, recover() saves what is there as a normal training: the web page does that when the Pi
starts, the rower program when it starts.
"""

import logging
import os
import threading
import time

from adapters import athletes, connstatus, devices, known_rowers, ready, workout
from adapters.trainings import journal, rowing, session, store

logger = logging.getLogger(__name__)

INTERVAL_S = 1.0
RUN_ON_S = 30     # metres that come later than this after the end don't belong to the training


def save(done, interface, outputs, info, athlete, plan, path=None, maintenance_path=None, apps=()):
    """Save a finished session. Returns its numbers for the small screen, None if that failed. info: the rower's name, address and
    changing (whether the address changes). apps: the apps and watches that were connected over Bluetooth."""
    tags = _count(done, interface, info, maintenance_path)
    tags["input_name"] = info.get("name")        # e.g. "PM5 ..." for a Concept2
    try:
        details = rowing.analyze(done, plan, athlete)
        done.update(rowing.cut(done, details))
    except Exception as e:  # the training is still saved, without the rowing page's summary
        logger.warning("Could not work out the rowing summary: %s", e)
        details = None
    tags["apps"] = list(apps)
    tags["sensor"] = (known_rowers.find(interface, info.get("name")) or {}).get("sensor")
    tags["rower"] = _rower(interface, info)
    tags["rower_name"] = store.rowed_on({"rower": tags["rower"], "interface": interface}, store.rower_names(maintenance_path))
    try:
        done["id"] = store.save(done, interface, outputs, path=path, tags=tags, athlete=athlete, rowing=details)
        return _result(done, details)
    except Exception as e:
        logger.warning("Could not save the training: %s", e)
        return None


def _result(done, details):
    """The same numbers as on the summary page: a finished 3.000 m is 3000 m, not where the wheel stopped."""
    s = done["summary"]
    r = details or {"time_s": s["duration_s"], "distance_m": s["distance_m"], "pace_s": s["pace_s"], "watts": s["avg_watts"]}
    return {"elapsed_s": round(r["time_s"]), "distance_m": round(r["distance_m"]), "avg_pace_s": round(r["pace_s"]),
            "avg_watts": round(r["watts"] or 0)}


def _rower(interface, info):
    """The id of the rower, the same as in devices.json."""
    try:
        from adapters import maintenance
        return maintenance.rower_id(interface, info.get("address"), info.get("name"), info.get("changing"))
    except Exception as e:
        logger.warning("Could not tell which rower it was: %s", e)
        return None


def _count(done, interface, info, maintenance_path):
    """Add the session to the rower's lifetime odometer (Maintenance tab); returns the
    training's tags (water level). Never stops the training from being saved."""
    if maintenance_path is False:
        return {}
    try:
        from adapters import maintenance
        s = done["summary"]
        return dict(maintenance.count_session(interface, info.get("address"), info.get("name"),
                                              s.get("distance_m"), s.get("duration_s"), s.get("strokes"),
                                              path=maintenance_path, changing=info.get("changing")))
    except Exception as e:
        logger.warning("Could not count the session for maintenance: %s", e)
        return {}


def recover(path=None, maintenance_path=None, athletes_path=None, plan_path=None):
    """Save the sessions that a power cut or crash left unsaved. Returns how many were saved. A
    session that is being rowed is never touched, whichever program calls this."""
    n = 0
    for file, facts, records in journal.left_over(path or store.TRAININGS_DIR):
        try:
            done = session.close(records, 0, session.last_move(records) or 0, facts.get("start") or 0)
            if done and facts.get("start") and not store.has_start(done["summary"]["start"], path):
                start, plan = done["summary"]["start"], facts.get("plan")
                newer = rowing.read_plan(start, plan_path)       # still there after a crash
                if newer and (not plan or newer["time"] == plan["time"]):
                    plan = rowing.take_plan(start, plan_path)
                athlete = athletes.get(athletes.load(athletes_path), facts.get("athlete"))
                if not save(done, facts.get("interface"), facts.get("outputs"), facts.get("input") or {}, athlete,
                            plan, path, maintenance_path, facts.get("apps") or ()):
                    continue                       # the file stays for the next try
                n += 1
                logger.info("Recovered a session that was not saved: %d m", done["summary"]["distance_m"])
            os.remove(file)
        except Exception as e:
            logger.warning("Could not recover %s: %s", os.path.basename(file), e)
    return n


class Recorder(threading.Thread):

    def __init__(self, sources, interface, outputs, path=None, live=connstatus.input_live,
                 maintenance_path=None, state=None, athletes_path=None, plan_path=None):
        super().__init__(name="TrainingRecorder", daemon=True)
        self.maintenance_path = maintenance_path   # None: maintenance.json, False: don't count
        self.sources = sources
        self.interface = interface
        self.outputs = outputs
        self.path = path
        self.live = live          # False while no rower is connected: its values are placeholders
        self.athletes_path = athletes_path
        self.plan_path = plan_path
        self.strap = athletes.StrapFollower(athletes_path)
        self.tracker = session.Tracker()
        self.follower = rowing.PlanFollower(plan_path)
        self.workout = workout.current if state is None else state
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.errors = 0
        self.apps = []            # connected over Bluetooth at any time during this session
        self.saved = None         # (id, start, end) of the training saved last, see add_ant()
        self.ant_added = None
        self.journal = journal.Journal(path or store.TRAININGS_DIR)
        self.journal_lock = threading.Lock()     # end() can come from another thread than tick()

    def latest(self):
        if not self.live() or ready.current.holds():
            return None               # no rower yet, or its values are from before the reset to 0
        return next((s.latest for s in self.sources if s.latest is not None), None)

    def tick(self, now=None):
        self.follow_strap()
        self.add_ant()
        reason = self.workout.take_request()
        if reason:
            self.end(reason)
            return
        now = time.monotonic() if now is None else now
        with self.lock:
            was_active = self.tracker.active
            if not was_active:
                self.follower.reset()
            done = self.tracker.feed(self.latest(), now)
            is_active = self.tracker.active
            short = is_active and self.tracker.short
            if is_active:
                before = self.apps if was_active else []
                self.apps = before + [a for a in connstatus.apps() if a not in before]
        # the outputs first: writing a long session's FIT file takes a moment on a Pi Zero
        if was_active and not is_active:
            self.workout.ended(self.tracker.end_reason, short=not done)
        elif is_active and not was_active:
            self.workout.started(self.limit_m())
        if is_active:
            self.workout.short = short
        if done:
            self.save(done)
        elif was_active and not is_active:
            self.drop_journal()
        elif is_active and not was_active:
            self.journal.written_at = now        # the first one after 30 s: a short pull is not kept
        elif is_active and self.journal.due(now):
            self.write_journal(now)
        if is_active and self.plan_done():
            self.end("done")
        self.workout.goal = self.goal()

    def goal(self):
        """The training that is set, for the small screen, None without one. time_s and metres: rowed so
        far, at: when that was. A distance (m) or a time (s) has the amount and what is left; one made
        of parts (pyramid, HIIT, own steps) has the part that runs."""
        with self.lock:
            t = self.tracker
            if t.active:
                plan, ends = self.follower.plan, list(self.follower.ends)
                rowed = {"m": t.records[-1]["distance_m"], "s": t.last_t - t.start_t}
            else:
                plan, ends, rowed = rowing.read_plan(time.time(), self.plan_path), [], {"m": 0, "s": 0}
        if not plan:
            return None
        out = {"type": plan["type"], "set": plan["time"], "at": time.time(),
               "time_s": round(rowed["s"], 1), "metres": round(rowed["m"], 1)}
        parts, unit = plan["parts"], {"distance": "m", "time": "s"}.get(plan["type"])
        if unit:
            amount = sum(p.get(unit, 0) for p in parts)
            out.update(amount=round(amount), left=round(max(0, amount - rowed[unit]), 1))
        elif parts and len(ends) < len(parts):
            i = len(ends)
            part, unit = parts[i], "s" if "s" in parts[i] else "m"
            begun = ends[-1][0 if unit == "s" else 1] if ends else 0
            same = [k for k, p in enumerate(parts) if p["k"] == part["k"] or plan["type"] == "steps"]     # there every step counts
            out["part"] = {"k": part["k"], "unit": unit, "left": round(max(0, begun + part[unit] - rowed[unit]), 1),
                           "n": same.index(i) + 1, "of": len(same), "next": parts[i + 1] if i + 1 < len(parts) else None}
        return out

    def limit_m(self):
        """The rower's total at which the set distance of the session that just started is done;
        None for any other training."""
        with self.lock:
            t = self.tracker
            if not t.active:
                return None
            plan = rowing.read_plan(t.start_t + t.wall() - t.last_t, self.plan_path)
            if not plan or plan["type"] != "distance":
                return None
            limit = t.base["distance_m"] + sum(p.get("m", 0) for p in plan["parts"])
            return int(round(max(limit, t.last["distance_m"])))      # what was sent never goes down

    def plan_done(self):
        """The training set on the rowing page is finished."""
        with self.lock:
            t = self.tracker
            if not t.active:
                return False                     # ended by another thread just now
            return self.follower.done(t.last_t - t.start_t, t.records[-1]["distance_m"],
                                      t.start_t + t.wall() - t.last_t)

    def drop_journal(self):
        """The session was too short to keep."""
        with self.journal_lock:
            self.journal.delete()

    def follow_strap(self):
        """A connected strap picks its athlete, on the web pages too."""
        try:
            self.strap.follow(connstatus.strap_key())
        except Exception as e:                   # e.g. the card is full: the pick stays as it is
            logger.warning("Could not pick the athlete of the strap: %s", e)

    def athlete(self):
        """Who rowed: the one the web pages show."""
        self.follow_strap()
        try:
            return athletes.picked(self.athletes_path)
        except Exception as e:
            logger.warning("Could not read the athletes: %s", e)
            return None

    def end(self, reason):
        """End the running session now: save it and tell the outputs. Nothing if none runs."""
        with self.lock:
            was_active = self.tracker.active
            done = self.tracker.finish(reason)
        if was_active:
            self.workout.ended(reason, short=not done)
        else:
            logger.info("End workout (%s): no session running", reason)
        if done:
            self.save(done)
        elif was_active:
            self.drop_journal()
            if reason == "done":
                rowing.forget_plan(self.plan_path)       # or the next session would be done at once
        return was_active

    def save(self, done):
        with self.journal_lock:
            plan = rowing.take_plan(done["summary"]["start"], self.plan_path)
            result = save(done, self.interface, self.outputs, self.input(), self.athlete(), plan, self.path,
                          self.maintenance_path, self.apps)
            if result:
                self.saved = (done["id"], done["summary"]["start"], self.workout.since)
                if not self.tracker.active:
                    self.workout.result = result
                self.journal.delete()
                self.remember_devices()
            else:
                self.journal.close()             # recover() tries again when PiRowFlo starts

    def remember_devices(self):
        """The strap of the first training is saved, as a rower added by hand is."""
        if self.path or self.maintenance_path is False:      # not the real trainings
            return
        try:
            strap = connstatus.ant_strap()
            ble = connstatus.ble_strap_used()
            if ble:
                devices.remember("hr", ble["address"], name=ble["name"], match="name" if ble["changing"] else "address")
            elif strap["hr_number"] and strap["hr_mode"] != "pinned":
                maker = strap["hr_maker"]
                devices.remember("hr", ant_number=strap["hr_number"],
                                 name="%sHR strap #%d" % (maker + " " if maker else "", strap["hr_number"]))
        except (OSError, ValueError) as e:       # the training is saved all the same
            logger.warning("Could not save the strap: %s", e)

    def add_ant(self):
        """Add to the saved training when its last metres left the ANT+ stick. That is only known
        once the rower stands still, often a few seconds after the training was saved."""
        last = connstatus.ant_last_distance()
        if not last or not self.saved or last is self.ant_added or self.workout.state != workout.ENDED:
            return
        self.ant_added = last
        tid, start, end = self.saved
        if end is None or not start <= last["from_rower"] <= end + RUN_ON_S:
            return
        value = dict(last)
        if self.workout.reason == "done" and last["sent"] is not None:     # a set training: PiRowFlo knows the end
            value["after_end_s"] = round(last["sent"] - end, 2)
        try:
            store.add(tid, "ant", value, self.path)
        except (OSError, ValueError) as e:
            logger.warning("Could not add the ANT+ times to the training: %s", e)

    @staticmethod
    def input():
        info = connstatus.input_info()
        return {"name": info.get("name"), "address": info.get("address"),
                "changing": connstatus.address_changing(info.get("address"))}

    def write_journal(self, now):
        """Put the running session on the SD card, every journal.EVERY_S."""
        with self.journal_lock:
            with self.lock:
                t = self.tracker
                if not t.active:
                    return                       # ended by another thread just now
                records, start, unix = list(t.records), t.start_t, int(round(t.start_t + t.wall() - t.last_t))
            if not store.protect(self.path):     # switched off, perhaps just now
                self.journal.restart(now)
                return
            athlete = self.athlete()
            facts = {"start": unix, "interface": self.interface, "outputs": self.outputs, "input": self.input(),
                     "apps": self.apps,
                     "athlete": athlete and athlete["id"], "plan": rowing.read_plan(unix, self.plan_path)}
            try:
                self.journal.write(records, start, facts, now)
            except OSError as e:                 # e.g. the card is full: start over with a new file next time
                logger.warning("Could not write the running session: %s", e)
                self.journal.restart(now)

    def run(self):
        try:
            recover(self.path, self.maintenance_path, self.athletes_path, self.plan_path)
        except Exception as e:
            logger.warning("Could not look for unsaved sessions: %s", e)
        while not self.stop_event.is_set():
            # wake early for an end request, so the outputs hear it at once
            self.workout.end_requested.wait(INTERVAL_S)
            if self.stop_event.is_set():
                break
            try:
                self.tick()
            except Exception as e:  # never stop the rower for the training log
                self.errors += 1
                if self.errors <= 3:
                    logger.warning("Training recorder: %s", e)

    def stop(self):
        """PiRowFlo stops: end the running session (saved, outputs told). True if one was running."""
        self.stop_event.set()                # the loop ends within a second
        try:
            return self.end("stop")
        except Exception as e:
            logger.warning("Could not save the training: %s", e)
            return False
