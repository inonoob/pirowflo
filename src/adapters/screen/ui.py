"""Screen logic: which screen to show and what the joystick and keys do.

Kept free of hardware so it can be tested on any computer: feed it button events and the
system status, and render() returns the image for the display.

Navigation
  joystick left/right   switch between Home, Input / Output and Connections
  joystick up/down      move the highlight in Input / Output
  joystick press        select the highlighted input or output
  KEY1 / KEY2 / KEY3    start PiRowFlo / stop it / restart the Pi (press KEY3 twice)
  KEY1                  once the rower is connected: ready to row
While rowing, Home shows the live data. The first press after the screensaver only wakes it.
"""

import time

from PIL import Image, ImageDraw

import draw

SAVER_AFTER_S = 300        # idle time before the screensaver (dim, moving text)
SUMMARY_AFTER_PAUSE_S = 60  # no strokes for this long ends the workout: show the summary
PAUSED_AFTER_S = 5         # no strokes for this long: show "paused"
MESSAGE_S = 2.5
RESTART_CONFIRM_S = 4
CONTRAST = 255
CONTRAST_SAVER = 1

RUNNING_STATES = ("RUNNING", "STARTING")
SUPERVISOR_GRACE_S = 180   # at boot supervisor answers later than the screen starts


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

    def update(self, values, now):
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
        elif self.active and now - self.last_rowing >= SUMMARY_AFTER_PAUSE_S:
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

    def saved(self, result):
        """The training was saved: show its numbers, the same as on the web page."""
        if self.summary and result:
            self.summary = dict(result)


class App:

    PAGES = ("home", "settings", "connections")

    def __init__(self, settings, fonts, status, actions, clock=time.time):
        self.settings = settings
        self.fonts = fonts
        self.status = status
        self.actions = actions
        self.clock = clock
        self.page = "home"
        self.cursor = 0
        self.last_input = clock()
        self.msg = None
        self.msg_until = 0
        self.restart_armed_until = 0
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
        return now - self.last_input >= SAVER_AFTER_S

    def say(self, text, now=None):
        self.msg = text
        self.msg_until = (now or self.clock()) + MESSAGE_S

    def update(self):
        """Call regularly: follows the workout and the program state."""
        now = self.clock()
        if self.status.state != "NO SUPERVISOR":
            self.supervisor_seen = True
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
            self.workout.update(self.live_values(), now)
            self.workout.saved(((self.status.live or {}).get("workout") or {}).get("result"))
            if self.workout.active and not self.workout.paused(now):
                self.last_input = now   # the screensaver starts 5 min after the last stroke
        elif self.was_running:
            self.workout.finish()       # stopped: show the summary of what was rowed
            self.last_input = now
        self.was_running = self.running

    # ---- input ---------------------------------------------------------------------------
    def handle(self, event):
        now = self.clock()
        woke = self.saver_on(now)
        self.last_input = now
        if woke:
            return  # the first press only wakes the screen
        if self.workout.summary and event in ("press", "left", "right", "up", "down"):
            self.workout.summary = None
            return
        if event == "key1":
            self.start()
        elif event == "key2":
            self.stop()
        elif event == "key3":
            if now < self.restart_armed_until:
                self.restart_armed_until = 0
                self.say("Restarting Pi...", now)
                self.actions.submit("Restarting", ["sudo", "reboot"])
            else:
                self.restart_armed_until = now + RESTART_CONFIRM_S
        elif event in ("left", "right"):
            i = self.PAGES.index(self.page) + (1 if event == "right" else -1)
            self.page = self.PAGES[i % len(self.PAGES)]
        elif self.page == "settings":
            self.settings_input(event, now)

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
                self.actions.submit("One moment", ["supervisorctl", "signal", "USR2", program])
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

    def route(self):
        live = self.status.live
        if self.running and live:
            return self.settings.route_label(live.get("interface"), live.get("outputs"))
        return self.settings.route_label()

    def render(self):
        now = self.clock()
        img = Image.new("1", (draw.W, draw.H), 0)
        d = ImageDraw.Draw(img)
        d.fontmode = "1"
        f = self.fonts
        ip = self.status.ip
        if self.saver_on(now):
            state = "RUNNING" if self.running else "READY"
            draw.saver(d, f, state, ip or "No network", int(now // 60))
            return img
        if self.page == "settings":
            draw.settings_screen(d, f, self.settings, self.cursor, self.running)
        elif self.page == "connections":
            draw.connections(d, f, self.connections(), self.running)
        elif self.actions.busy:
            draw.home(d, f, self.actions.busy.upper(), self.route(), ip)
        elif self.workout.summary:
            draw.summary(d, f, self.workout.summary)
        elif self.running:
            values = self.live_values()
            if self.workout.active:
                state = self.input_state()
                note = "rower lost" if state in ("lost", "searching", "connecting") else None
                draw.live(d, f, self.route(), values or self.workout.last, self.workout.paused(now), note)
            else:
                draw.waiting(d, f, self.route(), ip, self.waiting_text())
        else:
            state = self.status.state
            if state in ("BACKOFF", "FATAL"):
                draw.home(d, f, "ERROR", self.route(), ip, sub="see pirowflo.log")
            elif state == "NO SUPERVISOR" and not self.supervisor_seen \
                    and now - self.started < SUPERVISOR_GRACE_S:
                draw.home(d, f, "STARTING UP", self.route(), ip, sub="please wait")
            elif state == "NO SUPERVISOR":
                draw.home(d, f, "NO SERVICE", self.route(), ip, sub="supervisor down")
            else:
                draw.home(d, f, "READY", self.route(), ip)
        if now < self.restart_armed_until:
            draw.message(d, f, "Press KEY3 again\nto restart the Pi")
        elif self.msg and now < self.msg_until:
            draw.message(d, f, self.msg)
        return img
