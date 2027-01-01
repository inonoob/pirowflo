"""Screen logic: which screen to show and what the joystick and keys do.

Kept free of hardware so it can be tested on any computer: feed it button events and the
system status, and render() returns the image for the display.

Navigation
  joystick left/right   switch between Home, Training, Input / Output, Connections
                        and Access point (so left of Home is Access point)
  joystick up/down      move the highlight in Training and Input / Output
  joystick press        select what is highlighted
  joystick press        on Access point: turn the Pi's own Wi-Fi on or off
  joystick press        on Home: the screensaver, at once (not while rowing)
  joystick left         in a list on Training: back
  KEY1                  start PiRowFlo; once the rower is connected: ready to row; while rowing, twice:
                        end and save the session
  KEY2                  stop PiRowFlo
  KEY3                  then KEY3 again: restart the Pi, or KEY2: shut it down
A training picked here waits until KEY1 says ready (at once for a rower that needs no KEY1).
While rowing, Home shows the live data. The first press after the screensaver only wakes it.
"""

import math
import time
from collections import namedtuple

from PIL import Image, ImageDraw

import draw
import system
import training

SUMMARY_AFTER_PAUSE_S = 60  # no strokes for this long ends the workout: show the summary
PAUSED_AFTER_S = 5         # no strokes for this long: show "paused"
MESSAGE_S = 2.5
RESTART_CONFIRM_S = 4
END_CONFIRM_S = 4
WIFI_CONFIRM_S = 4
LINE_S = 5                 # while rowing, the line below the pace changes this often
PART_NAMES = {"warm": "Warm-up", "work": "Hard", "rest": "Pause", "cool": "Cool-down", "easy": "Easy"}
SEND_AGAIN_S = 10          # a training that could not be set is tried again after this long
SAVER_FPS = 8
SAVER_TEXT_S = 8           # the state, the IP address and the time take turns
FRAME_S = 0.5
CONTRAST = 255
CONTRAST_SAVER = 1

RUNNING_STATES = ("RUNNING", "STARTING")
SUPERVISOR_GRACE_S = 180   # at boot supervisor answers later than the screen starts

_SettingsState = namedtuple("_SettingsState", "interface outputs")
LIVE_FIELDS = (
    "elapsed_s", "pace_s", "work_j", "stroke_length_cm", "force_n", "ratio", "drive_s",
    "spm", "distance_m", "watts", "heart_rate",
)


def _freeze(value):
    """Turn a screen data dictionary into an immutable, comparable value."""
    if isinstance(value, dict):
        return ("dict", tuple((key, _freeze(item)) for key, item in sorted(value.items())))
    if isinstance(value, list):
        return ("list", tuple(_freeze(item) for item in value))
    if isinstance(value, tuple):
        return ("tuple", tuple(_freeze(item) for item in value))
    return value


def _thaw(value):
    """Restore a frozen dictionary for a drawing function."""
    if not isinstance(value, tuple) or not value:
        return value
    tag, contents = value[0], value[1:]
    if tag == "dict":
        return {key: _thaw(item) for key, item in contents[0]}
    if tag == "list":
        return [_thaw(item) for item in contents[0]]
    if tag == "tuple":
        return tuple(_thaw(item) for item in contents[0])
    return value


def clock_text(now, clock):
    """The time as chosen on the System page: clock "24" (18:05) or "12" (6:05 PM)."""
    t = time.localtime(now)
    if clock == "12":
        return "%d:%02d %s" % (t.tm_hour % 12 or 12, t.tm_min, "PM" if t.tm_hour >= 12 else "AM")
    return "%02d:%02d" % (t.tm_hour, t.tm_min)


class Workout:
    """Follows the live data to know when a workout is going on, paused or done."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.active = False
        self.last_rowing = None
        self.watts_sum = 0
        self.watts_n = 0
        self.last = {}
        self.summary = None

    def update(self, values, now, resting=False):
        """resting: a pause that belongs to the training, it doesn't end the workout."""
        if not values:
            return
        rowing = (values.get("spm") or 0) > 0 or (values.get("pace_s") or 0) > 0
        if self.last and (values.get("distance_m") or 0) < (self.last.get("distance_m") or 0):
            self.reset()  # the rower was reset
        self.last = dict(values)
        if rowing:
            self.active = True
            self.summary = None
            self.last_rowing = now
            self.watts_sum += values.get("watts") or 0
            self.watts_n += 1
        elif self.active and not resting and now - self.last_rowing >= SUMMARY_AFTER_PAUSE_S:
            self.finish()

    def paused(self, now):
        return self.active and now - self.last_rowing >= PAUSED_AFTER_S

    def finish(self, newest=None):
        """End the workout; keep a summary if any distance was rowed. newest: the values that came
        with the news of the end, not seen by update() yet."""
        if newest and (newest.get("distance_m") or 0) >= (self.last.get("distance_m") or 0):
            self.last = dict(newest)
        v = self.last
        if self.active and (v.get("distance_m") or 0) > 0:
            dist = v.get("distance_m")
            elapsed = v.get("elapsed_s") or 0
            avg_w = v.get("watts_avg") or (self.watts_sum / self.watts_n if self.watts_n else 0)
            self.summary = {"elapsed_s": elapsed, "distance_m": dist,
                            "avg_pace_s": elapsed * 500 / dist if elapsed else 0,
                            "avg_watts": round(avg_w)}
        self.active = False
        self.watts_sum = self.watts_n = 0

    def saved(self, result, is_record):
        """The training was saved: show its numbers, the same as on the web page."""
        if self.summary and result:
            self.summary = dict(result, record=is_record(result))


class App:

    PAGES = ("home", "training", "settings", "connections", "access point")

    def __init__(self, settings, fonts, status, actions, info, clock=time.time):
        self.settings = settings
        self.fonts = fonts
        self.status = status
        self.actions = actions
        self.info = info            # the last training, the records and the athletes (training.Info)
        self.clock = clock
        self.page = "home"
        self.cursor = 0
        self.last_input = clock()
        self.saver_now = False      # asked for with a press on Home
        self.saver_shown = False
        self.msg = None
        self.msg_until = 0
        self.restart_armed_until = 0
        self.menu = None            # Training: the open list, e.g. "distance", or "athlete"
        self.menu_cursor = 0
        self.chosen = None          # the training picked here, until the rower program has it
        self.handed = None          # (when it was set, the training): the last one the program took
        self.beat = None            # the record for the training that is set, from before this session
        self.sending = False
        self.failed = None          # what to say about a job that didn't work
        self.send_after = 0
        self.end_armed = None       # the training to press again for: it ends a running session
        self.end_armed_until = 0
        self.wifi_armed_until = 0   # a second press: the access point takes the place of the Wi-Fi
        self.heard_end = self.heard_result = None    # the end of the session that was followed, and saved
        self.workout = Workout()
        self.was_running = False
        self.started = clock()
        self.supervisor_seen = False

    # ---- state ---------------------------------------------------------------------------
    @property
    def running(self):
        return self.status.state in RUNNING_STATES

    def live_values(self):
        live = self.status.live
        return live.get("values") if live else None

    def connections(self):
        live = self.status.live
        return live.get("connections") if live else None

    def rower(self):
        return (self.status.live or {}).get("rower") or {}

    def input_state(self):
        return ((self.connections() or {}).get("input") or {}).get("state")

    def ready_state(self):
        return self.rower().get("ready")

    def session_active(self):
        return ((self.status.live or {}).get("workout") or {}).get("state") == "active"

    def goal(self):
        """The training that is set (Recorder.goal()), or None."""
        return (self.status.live or {}).get("goal") if self.running else None

    def picked(self):
        """The training that is set, as (type, amount), or None."""
        goal = self.goal()
        if self.chosen or not goal:
            return self.chosen
        if self.handed and self.handed[0] == goal.get("set"):
            return self.handed[1]
        return goal["type"], goal.get("amount") or 0

    def goal_label(self):
        picked = self.picked()
        return training.full_label(*picked) if picked else None

    def left(self, now, what):
        """What is left of the training or its part now: the clock goes on between two values."""
        left = what["left"]
        if what.get("unit") == "s" and self.session_active():
            left -= max(0, min(2, now - (self.goal().get("at") or now)))
        return max(0, math.ceil(left))

    def to_go(self, now):
        """What is left of the training, e.g. "3.120 m to go", or None."""
        goal = self.goal()
        if not goal or goal.get("left") is None:
            return None
        if goal["type"] == "distance":
            return training.dots(self.left(now, goal)) + " m to go"
        return draw.mmss(self.left(now, dict(goal, unit="s"))) + " to go"

    def record(self):
        """The best result for the training that is set: seconds or metres, or None."""
        kind, amount = self.picked() or training.FREE
        if kind not in ("distance", "time"):
            return None
        return (self.info.data.get("records") or {}).get("%s:%d" % (kind, amount))

    def record_text(self):
        best = self.record()
        if not best:
            return None
        return draw.mmss(round(best)) if self.picked()[0] == "distance" else training.dots(best) + " m"

    def follow_record(self):
        """Keeps the record from before this session: afterwards the session is in the records too."""
        goal = self.goal()
        if goal and (not self.beat or self.beat["set"] != goal.get("set")):
            self.info.refresh()              # the athlete may be another one by now
            self.beat = {"set": goal.get("set"), "type": goal["type"], "amount": goal.get("amount"), "best": None, "begun": False}
        if goal and not self.beat["begun"]:
            self.beat["best"] = self.record()
            self.beat["begun"] = self.session_active()
        if not goal and self.session_active():
            self.beat = None

    def lead_text(self):
        """How far ahead of the record, e.g. "record: 12 s ahead", or None."""
        goal, best = self.goal(), (self.beat or {}).get("best")
        if not goal or not best or not goal.get("amount") or not goal.get("time_s"):
            return None
        if goal["type"] == "distance":
            lead = best * goal["metres"] / goal["amount"] - goal["time_s"]
        else:
            lead = goal["metres"] - best * goal["time_s"] / goal["amount"]
        n = abs(round(lead))
        if not n:
            return "level with record"
        by = training.dots(n) + " m" if goal["type"] != "distance" else "%d s" % n if n < 60 else "%d:%02d" % divmod(n, 60)
        return "record: %s %s" % (by, "ahead" if lead > 0 else "behind")

    def new_record(self, result):
        """Whether the saved training is better than the record from before it."""
        b = self.beat
        if not b or not b["best"]:
            return False
        if b["type"] == "distance":
            return result["distance_m"] == b["amount"] and result["elapsed_s"] < int(b["best"])
        return b["type"] == "time" and result["elapsed_s"] == b["amount"] and result["distance_m"] > round(b["best"])

    def waiting_text(self):
        if self.status.live is None:
            return "starting..."
        state = self.input_state()
        if state == "searching":
            return "searching rower"
        if state == "connecting":
            return "connecting..."
        if state == "lost":
            return "rower lost"
        if state == "resting":
            return "pull the handle"
        rower = self.rower()
        if rower.get("ready") == "tap":
            return "KEY1 = ready"
        if rower.get("ready") == "resetting":
            return "one moment..."
        return "Ready! Row now"

    def saver_on(self, now):
        if self.workout.active and not self.workout.paused(now):
            return False
        after = self.settings.saver_minutes * 60       # 0 = never
        return self.saver_now or bool(after) and now - self.last_input >= after

    def say(self, text, now=None):
        self.msg = text
        self.msg_until = (now or self.clock()) + MESSAGE_S

    def update(self):
        """Call regularly: follows the workout and the program state."""
        now = self.clock()
        if self.status.state != "NO SUPERVISOR":
            self.supervisor_seen = True
        if self.failed:
            self.say(self.failed, now)
            self.failed = None
        if self.page != "settings" and not self.actions.busy:
            self.settings.reload_if_changed()  # chosen on the web page
        if self.running and not self.actions.busy and self.settings.adopt(self.status.program):
            self.settings.save()        # started elsewhere (web page): follow it
        if self.running:
            told = self.rower().get("ready")
            if told == "tap" and self.workout.active:
                self.workout.finish(self.live_values())    # the session has ended: the summary, KEY1 goes on
            elif told == "resetting":
                self.workout.reset()
            session = (self.status.live or {}).get("workout") or {}
            self.follow_record()
            if session.get("state") == "ended" and session.get("since") != self.heard_end:
                self.heard_end = session.get("since")
                self.workout.finish(self.live_values())
            if session.get("state") != "ended":      # after the end the wheel still turns
                resting = self.session_active() and bool((self.goal() or {}).get("part"))
                self.workout.update(self.live_values(), now, resting)
            self.workout.saved(session.get("result"), self.new_record)
            if session.get("result") and session.get("since") != self.heard_result:
                self.heard_result = session.get("since")
                self.info.refresh()         # it is the last training now
            if self.workout.active and not self.workout.paused(now):
                self.last_input = now   # the screensaver waits from the last stroke
                self.saver_now = False
            self.follow_choice(now)
        elif self.was_running:
            self.workout.finish()       # stopped: show the summary of what was rowed
            self.last_input = now
        self.was_running = self.running

    def follow_choice(self, now):
        """A rower without a tap on Ready (FTMS) gets the training as soon as it is connected. Ready
        tapped elsewhere (web page): that is for the training set there, not for the one here."""
        if not self.chosen or self.sending or now < self.send_after:
            return
        if self.ready_state() in ("resetting", "ready"):
            self.chosen = None
        elif self.rower() and self.ready_state() is None and self.input_state() == "connected":
            self.send_training(now)

    def send_training(self, now):
        choice = self.chosen

        def job():
            try:
                self.handed = (training.send(*choice), choice)
                if self.chosen == choice:
                    self.chosen = None
            except Exception:
                self.failed = "Training not set"
                raise
            finally:
                self.sending = False

        self.sending = True
        self.send_after = now + SEND_AGAIN_S
        self.actions.submit("One moment", job)

    # ---- input ---------------------------------------------------------------------------
    def handle(self, event):
        now = self.clock()
        woke = self.saver_on(now)
        self.last_input = now
        self.saver_now = False
        if woke:
            return  # the first press only wakes the screen
        if self.workout.summary and event in ("press", "left", "right", "up", "down"):
            self.workout.summary = None
            return
        if event != ("key1" if self.end_armed == "key1" else "press"):
            self.end_armed = None
        if event != "press":
            self.wifi_armed_until = 0
        if event == "key1":
            self.start()
        elif event == "key2" and now < self.restart_armed_until:
            self.restart_armed_until = 0
            self.shut_down()
        elif event == "key2":
            self.stop()
        elif event == "key3":
            if now < self.restart_armed_until:
                self.restart_armed_until = 0
                self.say("Restarting Pi...", now)
                self.actions.submit("Restarting", ["sudo", "reboot"])
            else:
                self.restart_armed_until = now + RESTART_CONFIRM_S
        elif self.page == "training" and self.menu and event == "left":
            self.open_menu(None)
        elif self.page == "training" and self.menu and event == "right":
            pass
        elif event in ("left", "right"):
            i = self.PAGES.index(self.page) + (1 if event == "right" else -1)
            self.page = self.PAGES[i % len(self.PAGES)]
            self.menu, self.menu_cursor = None, 0
            if self.page == "training":
                self.info.refresh()
        elif self.page == "home" and event == "press" and not self.workout.active:
            self.saver_now = True
        elif self.page == "training":
            self.training_input(event, now)
        elif self.page == "settings":
            self.settings_input(event, now)
        elif self.page == "access point" and event == "press":
            self.switch_access_point(now)

    def switch_access_point(self, now):
        """The Pi's own Wi-Fi on or off. On: the Pi may leave the Wi-Fi it is on, so that needs a
        second press."""
        on = not self.status.access_point
        if self.actions.busy:
            self.say("One moment...", now)
            return
        if on and self.status.ip and now >= self.wifi_armed_until:
            self.wifi_armed_until = now + WIFI_CONFIRM_S
            return
        self.wifi_armed_until = 0

        def job():
            try:
                why = system.switch_access_point(on)
                if why:
                    self.failed = "No Wi-Fi adapter\nfound" if why == "adapter" else "Access point\ndid not start"
            except Exception:
                self.failed = "Access point:\nno answer"
                raise
            finally:
                self.status.refresh_network()

        self.actions.submit("Turning on" if on else "Turning off", job)

    def menu_rows(self):
        """The Training page: [(text, picked, opens a list, what a press does), ...]."""
        picked, data = self.picked(), self.info.data
        if self.menu == "athlete":
            return [(a["name"], a["id"] == data.get("athlete"), False, ("athlete", a["id"]))
                    for a in data.get("athletes") or []]
        if self.menu:
            return [(training.label(self.menu, a), picked == (self.menu, a), False, ("choose", (self.menu, a)))
                    for a in training.AMOUNTS[self.menu]]
        last = training.from_plan(data.get("last"))
        rows = [("Again: " + training.full_label(*last) if last else "Again: -", False, False, ("choose", last))]
        for kind, text in training.NAMES.items():
            on = bool(picked) and picked[0] == kind
            rows.append((text, on, True, ("open", kind)) if kind in training.AMOUNTS else
                        (text, on, False, ("choose", training.FREE)))
        who = next((a["name"] for a in data.get("athletes") or [] if a["id"] == data.get("athlete")), "-")
        return rows + [("Athlete: " + who, False, True, ("open", "athlete"))]

    def open_menu(self, menu):
        """Opens a list (None: the Training page itself), at what is picked or where it came from."""
        came_from, self.menu = self.menu, menu
        rows = self.menu_rows()
        at = [i for i, r in enumerate(rows) if (r[1] if menu else r[3] == ("open", came_from))]
        self.menu_cursor = at[0] if at else 0

    def training_input(self, event, now):
        rows = self.menu_rows()
        if not rows:
            return
        if event == "up":
            self.menu_cursor = (self.menu_cursor - 1) % len(rows)
        elif event == "down":
            self.menu_cursor = (self.menu_cursor + 1) % len(rows)
        elif event == "press":
            what, value = rows[min(self.menu_cursor, len(rows) - 1)][3]
            if what == "open":
                if value == "athlete" and not self.info.data.get("athletes"):
                    self.say("Not known yet", now)
                else:
                    self.open_menu(value)
            elif what == "athlete":
                self.pick_athlete(value)
            elif value:
                self.choose(value, now)
            else:
                self.say("No training yet", now)

    def pick_athlete(self, aid):
        def job():
            try:
                training.pick_athlete(aid)
                self.info.data = dict(self.info.data, athlete=aid, last=None, records={})
            except Exception:
                self.failed = "Athlete not set"
                raise
            finally:
                self.info.refresh()

        self.actions.submit("One moment", job)
        self.open_menu(None)

    def choose(self, choice, now):
        """Take this training for the next session. In a running session a second press is needed."""
        if self.sending:
            self.say("One moment...", now)
            return
        past_ready = self.running and self.ready_state() in ("resetting", "ready")
        if past_ready and self.input_state() != "connected":
            self.say("Rower not\nconnected", now)
            return
        active = self.running and self.session_active()
        if active and not (self.end_armed == choice and now < self.end_armed_until):
            self.end_armed, self.end_armed_until = choice, now + END_CONFIRM_S
            return
        self.end_armed = None
        self.chosen = choice
        self.page, self.menu, self.menu_cursor = "home", None, 0
        # already past the tap on Ready: hand it over now
        if past_ready:
            self.send_training(now)

    def settings_input(self, event, now):
        n = len(draw.SETTINGS_ROWS)
        if event == "up":
            self.cursor = (self.cursor - 1) % n
        elif event == "down":
            self.cursor = (self.cursor + 1) % n
        elif event == "press":
            if self.running:
                self.say("Stop PiRowFlo\nfirst (KEY2)", now)
                return
            kind, key, _ = draw.SETTINGS_ROWS[self.cursor]
            if kind == "input":
                self.settings.selectInterface(key)
            else:
                self.settings.toggleOutput(key)
            self.settings.save()

    def start(self):
        program = self.settings.program()
        if self.running and self.status.program == program:
            if self.rower().get("ready") == "tap" and self.input_state() == "connected":
                self.page = "home"
                if self.sending:
                    return
                if self.chosen:
                    self.send_training(self.clock())
                    return
                self.actions.submit("One moment", ["supervisorctl", "signal", "USR2", program])
                return
            if self.session_active():
                self.end_session(program)
                return
            self.say("Already running")
            return
        commands = []
        if self.status.program:  # another set-up runs: stop it first
            commands.append(["supervisorctl", "stop", self.status.program])
        commands.append(["supervisorctl", "start", program])
        self.workout.reset()
        self.page = "home"
        self.actions.submit("Starting", *commands)

    def end_session(self, program):
        """End and save the session, PiRowFlo goes on. A second press is needed."""
        now = self.clock()
        if self.end_armed == "key1" and now < self.end_armed_until:
            self.end_armed = None
            self.page = "home"
            self.actions.submit("Saving", ["supervisorctl", "signal", "USR1", program])
        else:
            self.end_armed, self.end_armed_until = "key1", now + END_CONFIRM_S

    def shut_down(self):
        def job():
            try:
                training.shut_down()
            except Exception:
                self.failed = "Shut down failed"
                raise

        self.page = "home"
        self.actions.submit("Shutting down", job)

    def stop(self):
        if not self.status.program:
            self.workout.summary = None
            self.say("Not running")
            return
        self.page = "home"
        self.actions.submit("Stopping", ["supervisorctl", "stop", self.status.program])

    # ---- output --------------------------------------------------------------------------
    def contrast(self):
        return CONTRAST_SAVER if self.saver_on(self.clock()) else CONTRAST

    def frame_s(self):
        """How long the screen loop waits: the screensaver moves, the rest needs fewer pictures."""
        return 1 / SAVER_FPS if self.saver_on(self.clock()) else FRAME_S

    def saver_text(self, now):
        state = "ERROR" if self.status.state in ("BACKOFF", "FATAL") else "RUNNING" if self.running else "READY"
        texts = (state, self.status.ip or "No network", clock_text(now, self.info.data.get("clock")))
        return texts[int(now // SAVER_TEXT_S) % len(texts)]

    def route(self):
        live = self.status.live
        if self.running and live:
            return self.settings.route_label(live.get("interface"), live.get("outputs"))
        return self.settings.route_label()

    def _message_text(self, now):
        if now < self.restart_armed_until:
            return "KEY3: restart Pi\nKEY2: shut down"
        if now < self.wifi_armed_until:
            return "Leaves this Wi-Fi.\nPress joystick again"
        if self.end_armed and now < self.end_armed_until:
            return "KEY1 again: ends\nyour session" if self.end_armed == "key1" else \
                "Press again: ends\nyour session"
        if self.msg and now < self.msg_until:
            return self.msg
        return None

    def _live_spec(self, values):
        values = values or {}
        return _freeze({key: values.get(key) for key in LIVE_FIELDS})

    def _connections_spec(self):
        conns = self.connections()
        if not conns:
            return None
        def fields(name, keys):
            data = conns.get(name) or {}
            return {key: data.get(key) for key in keys}
        return _freeze({
            "input": fields("input", ("state", "data_age_s", "port", "name", "kind")),
            "ble": fields("ble", ("enabled", "clients")),
            "ant": fields("ant", ("enabled", "state", "watch_heard", "hr_strap")),
        })

    def _summary_spec(self):
        summary = self.workout.summary
        return _freeze({key: summary.get(key) for key in
                        ("record", "elapsed_s", "distance_m", "avg_pace_s", "avg_watts")})

    def render_spec(self):
        """The immutable data that can change the current screen's pixels."""
        now = self.clock()
        ip = self.status.ip
        title = self.goal_label() or "PiRowFlo"
        shown, self.saver_shown = self.saver_shown, self.saver_on(now)
        if self.saver_shown:
            if not shown:
                self.info.refresh()         # how the time is written may have changed on the web page
            return ("saver", self.saver_text(now), int(now * SAVER_FPS), int(now // 60))
        message = self._message_text(now)
        if self.page == "settings":
            chosen = _SettingsState(self.settings.interface, tuple(self.settings.outputs()))
            return ("settings", chosen, self.cursor, self.running, message)
        elif self.page == "training":
            rows = self.menu_rows()
            title = "Athlete" if self.menu == "athlete" else training.NAMES.get(self.menu, "Training")
            return ("training", title, tuple(r[:3] for r in rows),
                    min(self.menu_cursor, max(0, len(rows) - 1)), message)
        elif self.page == "connections":
            return ("connections", self._connections_spec(), self.running, message)
        elif self.page == "access point":
            ap = self.status.access_point
            return ("access point", _freeze({key: ap[key] for key in ("name", "password", "ip")}) if ap else None,
                    self.actions.busy, ip, message)
        elif self.actions.busy:
            return ("home", self.actions.busy.upper(), self.route(), ip, None, title, message)
        elif self.workout.summary:
            return ("summary", self._summary_spec(), message)
        elif self.running:
            if self.workout.active:
                return self._render_live_spec(now, message)
            else:
                return ("waiting", self.route(), ip, self.waiting_text(), self.goal_label(),
                        self.record_text(), message)
        else:
            state = self.status.state
            if state in ("BACKOFF", "FATAL"):
                return ("home", "ERROR", self.route(), ip, "see pirowflo.log", title, message)
            elif state == "NO SUPERVISOR" and not self.supervisor_seen \
                    and now - self.started < SUPERVISOR_GRACE_S:
                return ("home", "STARTING UP", self.route(), ip, "please wait", title, message)
            elif state == "NO SUPERVISOR":
                return ("home", "NO SERVICE", self.route(), ip, "supervisor down", title, message)
            else:
                # the date of a training would be wrong; opening the page on a phone sets it. In turn with the route
                unset = getattr(self.status, "clock", None) == "unset" and int(now // LINE_S) % 2
                return ("home", "READY", self.route(), ip, "Time not set" if unset else None, title, message)

    def _render_live_spec(self, now, message):
        values = self.live_values() or self.workout.last
        note = "rower lost" if self.input_state() in ("lost", "searching", "connecting") else None
        part = (self.goal() or {}).get("part")
        if part:
            left, following = self.left(now, part), part["next"]
            steps = self.goal()["type"] == "steps"
            name = ("Step" if steps else PART_NAMES[part["k"]]) + (" %d of %d" % (part["n"], part["of"]) if steps or part["k"] == "work" else "")
            unit = "s" if following and "s" in following else "m"
            following_text = "last part"
            if following:
                kind = "Step" if steps and following["k"] == "work" else PART_NAMES[following["k"]]
                following_text = "%s %s" % (kind, training.size_text(unit, following[unit]))
            return ("interval", name,
                    draw.mmss(left) if part["unit"] == "s" else training.dots(left) + " m",
                    following_text, self._live_spec(values), part["k"] == "work", note, message)
        # the record and the details of the stroke take turns
        if not note and not self.workout.paused(now) and int(now // LINE_S) % 2:
            note = self.lead_text()
        return ("live", self.to_go(now) or self.route(), self._live_spec(values),
                self.workout.paused(now), note, message)

    def render(self, spec=None):
        """Render a specification, or collect and render the current screen."""
        spec = self.render_spec() if spec is None else spec
        img = Image.new("1", (draw.W, draw.H), 0)
        d = ImageDraw.Draw(img)
        d.fontmode = "1"
        f = self.fonts
        kind = spec[0]
        if kind == "saver":
            draw.saver(img, d, f, spec[1], spec[2], spec[3])
        elif kind == "settings":
            draw.settings_screen(d, f, spec[1], spec[2], spec[3])
        elif kind == "training":
            draw.menu(d, f, spec[1], spec[2], spec[3])
        elif kind == "connections":
            draw.connections(d, f, _thaw(spec[1]), spec[2])
        elif kind == "access point":
            draw.access_point(d, f, _thaw(spec[1]), spec[2], spec[3])
        elif kind == "home":
            draw.home(d, f, spec[1], spec[2], spec[3], sub=spec[4], title=spec[5])
        elif kind == "summary":
            draw.summary(d, f, _thaw(spec[1]))
        elif kind == "waiting":
            draw.waiting(d, f, spec[1], spec[2], spec[3], spec[4], spec[5])
        elif kind == "live":
            draw.live(d, f, spec[1], _thaw(spec[2]), spec[3], spec[4])
        elif kind == "interval":
            draw.interval(d, f, spec[1], spec[2], spec[3], _thaw(spec[4]), spec[5], spec[6])
        else:
            raise ValueError("Unknown screen specification: %s" % kind)
        message = spec[-1]
        if kind != "saver" and message:
            draw.message(d, f, message)
        return img
