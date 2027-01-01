"""Picking a training on the small screen. Run: python3 -m pytest src/testing/test_screen_training.py"""

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCREEN = os.path.join(HERE, "..", "adapters", "screen")
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, SCREEN)

import draw  # noqa: E402
import system  # noqa: E402
import training  # noqa: E402
import ui  # noqa: E402
from settings import Settings  # noqa: E402
from adapters import workout  # noqa: E402
from adapters.livestatus import LatestDeque  # noqa: E402
from adapters.trainings import recorder, rowing  # noqa: E402
from test_trainings import rows  # noqa: E402

FONTS = os.path.join(SCREEN, "fonts")


class Status:
    def __init__(self):
        self.ip, self.program, self.state, self.live = "192.0.2.10", None, "STOPPED", None
        self.access_point = None

    def refresh_network(self):
        pass


class Info:
    def __init__(self):
        self.asked = 0
        self.data = {"athlete": "a1", "athletes": [{"id": "guest", "name": "Guest"}, {"id": "a1", "name": "Rower One"}],
                     "last": {"type": "time", "amount": 1800}, "records": {"distance:2000": 500.4, "time:1800": 7000.0}}

    def refresh(self):
        self.asked += 1


class Actions:
    """Runs what is submitted when the test says so."""
    busy = None

    def __init__(self):
        self.jobs = []

    def submit(self, label, *commands):
        self.jobs.append((label, commands))

    def run(self):
        jobs, self.jobs = self.jobs, []
        for _label, commands in jobs:
            for c in commands:
                if callable(c):
                    try:
                        c()
                    except OSError:
                        pass


@pytest.fixture
def app(tmp_path, monkeypatch):
    ini = tmp_path / "settings.ini"
    ini.write_text(open(os.path.join(SCREEN, "settings.ini.orig")).read())
    fonts = draw.Fonts(os.path.join(FONTS, "SF_Pixelate.ttf"), os.path.join(FONTS, "fontawesome-webfont.ttf"),
                       os.path.join(FONTS, "Syncopate-Bold.ttf"))
    now = [1000.0]
    a = ui.App(Settings(str(ini)), fonts, Status(), Actions(), Info(), clock=lambda: now[0])
    a.now, a.sent, a.fails = now, [], False

    def send(kind, amount):
        if a.fails:
            raise OSError("no answer")
        a.sent.append((kind, amount))
        return 77.0
    monkeypatch.setattr(training, "send", send)
    return a


def press(app, *events):
    for e in events:
        app.handle(e)
        app.render()


def run(app, ready="tap", state="connected", session="idle", goal=None, interface="s4", since=1, result=None,
        **values):
    app.status.program = app.settings.program()
    app.status.state = "RUNNING"
    app.status.live = {"interface": interface, "outputs": ["BLE"], "values": values, "goal": goal,
                       "workout": {"state": session, "since": since, "result": result}, "rower": {"ready": ready, "state": state},
                       "connections": {"input": {"state": state}}}
    app.update()
    app.render()


PICK_2000 = ("right", "down", "down", "press", "down", "down", "press")


def test_warns_when_the_time_is_not_set(app):
    app.clock = lambda: 100.0
    assert app.render_spec()[4] is None
    app.status.clock = "unset"
    lines = []
    for app_time in (100.0, 100.0 + ui.LINE_S):
        app.clock = lambda now=app_time: now
        lines.append(app.render_spec()[4])
    assert lines == [None, "Time not set"]
    app.status.clock = "page"
    assert app.render_spec()[4] is None


def test_pick_while_stopped_waits_for_ready(app):
    press(app, *PICK_2000)
    assert app.chosen == ("distance", 2000) and app.page == "home" and app.goal_label() == "2.000 m"
    press(app, "key1")
    assert app.actions.jobs[0][0] == "Starting"
    app.actions.run()
    run(app, state="searching")
    run(app)
    assert app.waiting_text() == "KEY1 = ready" and app.sent == []
    press(app, "key1", "key1")
    app.actions.run()
    assert app.sent == [("distance", 2000)] and app.chosen is None


def test_key1_without_a_training_is_only_ready(app):
    run(app)
    press(app, "key1")
    assert app.actions.jobs[0][1][0][:3] == ["supervisorctl", "signal", "USR2"]


def test_menus(app):
    press(app, "right")
    assert app.page == "training"
    press(app, "down", "down", "down", "press")
    assert app.menu == "time"
    press(app, "right")
    assert app.menu == "time"
    press(app, "left")
    assert app.page == "training" and app.menu is None and app.menu_cursor == 3
    press(app, "up", "up", "press")
    assert app.chosen == training.FREE
    press(app, "right", "left")
    assert app.page == "home"
    app.chosen = ("time", 1800)
    press(app, "right", "down", "down", "down", "press")
    assert training.AMOUNTS["time"][app.menu_cursor] == 1800


def test_ftms_gets_it_once_connected(app):
    press(app, *PICK_2000)
    run(app, ready=None, state="searching", interface="ftms")
    assert app.actions.jobs == []
    run(app, ready=None, interface="ftms")
    run(app, ready=None, interface="ftms")
    assert len(app.actions.jobs) == 1
    app.actions.run()
    assert app.sent == [("distance", 2000)]


def test_running_session_needs_a_second_press(app):
    run(app, ready="ready", session="active", spm=24, distance_m=900)
    press(app, *PICK_2000)
    assert app.chosen is None and app.actions.jobs == []
    app.now[0] += 5
    press(app, "press")                      # too late: asks again
    assert app.chosen is None
    press(app, "down", "press")              # another one: asks again
    assert app.chosen is None
    press(app, "press")
    app.actions.run()
    assert app.sent == [("distance", 3000)]


def test_ready_elsewhere_drops_the_choice(app):
    press(app, *PICK_2000)
    run(app)
    run(app, ready="resetting", goal={"type": "time", "amount": 1800, "left": 1800})
    assert app.chosen is None and app.goal_label() == "30 min" and app.sent == []


def test_failure_is_shown_and_tried_again(app):
    app.fails = True
    press(app, *PICK_2000)
    run(app)
    press(app, "key1")
    app.actions.run()
    run(app)
    assert app.msg == "Training not set" and app.chosen == ("distance", 2000)
    app.fails = False
    press(app, "key1")
    app.actions.run()
    assert app.sent == [("distance", 2000)]


def test_rower_lost_after_ready(app):
    run(app, ready="ready", state="lost")
    press(app, *PICK_2000)
    assert app.chosen is None and app.msg.startswith("Rower not")


def test_to_go(app):
    run(app, ready="ready", session="active", goal={"type": "distance", "amount": 5000, "left": 3120}, spm=24)
    assert app.to_go(app.now[0]) == "3.120 m to go"
    run(app, ready="ready", session="active", goal={"type": "time", "amount": 1800, "left": 725}, spm=24)
    assert app.to_go(app.now[0]) == "12:05 to go"
    run(app, ready="ready", session="active", goal={"type": "hiit"}, spm=24)
    assert app.to_go(app.now[0]) is None


def test_screensaver_moves_and_only_wakes(app):
    assert app.frame_s() == ui.FRAME_S
    app.now[0] += 300
    pictures = set()
    for _ in range(16):
        app.now[0] += 1 / ui.SAVER_FPS
        pictures.add(app.render().tobytes())
    assert len(pictures) == 16 and app.frame_s() == 1 / ui.SAVER_FPS and app.contrast() == ui.CONTRAST_SAVER
    assert {app.saver_text(t) for t in range(0, 24, 8)} >= {"READY", "192.0.2.10"}
    press(app, "right")
    assert app.page == "home" and app.contrast() == ui.CONTRAST


def test_render_spec_changes_only_when_visible_data_changes(app):
    run(app, ready="ready", session="active", spm=24, distance_m=900)
    spec = app.render_spec()
    assert app.render_spec() == spec
    assert app.render(spec).tobytes() == app.render().tobytes()

    app.status.live["values"]["ignored"] = "not displayed"
    assert app.render_spec() == spec

    app.status.live["values"]["distance_m"] = 901
    assert app.render_spec() != spec


def test_render_spec_tracks_time_derived_changes(app):
    run(app, ready="ready", session="active", spm=24, distance_m=900)
    spec = app.render_spec()
    app.now[0] += 6
    assert app.render_spec() != spec

    app.say("A message", app.now[0])
    spec = app.render_spec()
    app.now[0] += ui.MESSAGE_S
    assert app.render_spec() != spec


def test_press_on_home_starts_the_screensaver(app):
    press(app, "press")
    assert app.saver_on(app.now[0])
    press(app, "press")
    assert not app.saver_on(app.now[0])
    run(app, ready="ready", session="active", spm=24, distance_m=900)
    press(app, "press")
    assert not app.saver_on(app.now[0])


def test_screensaver_without_its_pictures(app, monkeypatch):
    monkeypatch.setattr(draw, "ROWER_FILE", "/nonexistent.png")
    monkeypatch.setattr(draw, "_rower", None)
    app.now[0] += 300
    assert app.render().getbbox()            # the text is still there


def test_every_training_is_a_valid_plan():
    assert rowing.clean_plan(training.plan(*training.FREE)) == {"type": "free", "parts": []}
    for kind in training.PRESETS:
        for parts in training.AMOUNTS[kind]:
            sent = rowing.clean_plan(training.plan(kind, parts))
            assert training.from_plan(sent) == (kind, parts)
    for kind, unit in (("distance", "m"), ("time", "s")):
        for amount in training.AMOUNTS[kind]:
            parts = rowing.clean_plan(training.plan(kind, amount))["parts"]
            assert sum(p[unit] for p in parts) == amount


def test_send(monkeypatch):
    got = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            got.append((self.path, self.headers["Content-Type"],
                        json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self.send_response(200 if len(got) == 1 else 400)
            self.end_headers()
            self.wfile.write(b'{"plan": {"time": 5}}')

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("PIROWFLO_WEB_PORT", str(server.server_port))
    try:
        assert training.send("distance", 1000) == 5
        assert got == [("/api/rowing/start", "application/json",
                        {"type": "distance", "parts": [{"k": "work", "m": 500}] * 2})]
        with pytest.raises(OSError):
            training.send("time", 600)
    finally:
        server.shutdown()
        server.server_close()


def test_recorder_tells_what_is_left(tmp_path):
    path = str(tmp_path / "plan.json")
    q, state = LatestDeque(maxlen=1), workout.Workout()
    rec = recorder.Recorder([q], "s4", ["BLE"], path=str(tmp_path), live=lambda: True, state=state,
                            maintenance_path=False, plan_path=path)
    rec.tick(now=0)
    assert state.goal is None
    rowing.save_plan(training.plan("distance", 500), path, now=time.time() - 600)   # the test rows faster than the clock
    rec.tick(now=0)
    assert (state.goal["type"], state.goal["amount"], state.goal["left"]) == ("distance", 500, 500)
    left = []
    for t, v in rows(seconds=135):
        q.append(v)
        rec.tick(now=t)
        if state.state == workout.ACTIVE:
            left.append(state.goal["left"])
    assert left == sorted(left, reverse=True) and left[0] > 480 and left[-1] < 10
    assert state.reason == "done" and state.goal is None


def test_recorder_tells_the_part(tmp_path):
    path = str(tmp_path / "plan.json")
    q, state = LatestDeque(maxlen=1), workout.Workout()
    rec = recorder.Recorder([q], "s4", ["BLE"], path=str(tmp_path), live=lambda: True, state=state,
                            maintenance_path=False, plan_path=path)
    parts = (("work", "s", 30), ("rest", "s", 20), ("work", "m", 100))
    rowing.save_plan(training.plan("hiit", parts), path, now=time.time() - 600)
    seen = []
    for t, v in rows(seconds=80):
        q.append(v)
        rec.tick(now=t)
        if state.state == workout.ACTIVE and state.goal["part"]:
            p = state.goal["part"]
            if not seen or seen[-1][:3] != (p["k"], p["n"], p["of"]):
                seen.append((p["k"], p["n"], p["of"], p["left"], p["next"]))
            assert p["left"] <= {"s": 30, "m": 100}[p["unit"]]
    assert [x[:3] for x in seen] == [("work", 1, 2), ("rest", 1, 1), ("work", 2, 2)]
    assert seen[0][4] == {"k": "rest", "s": 20} and seen[2][4] is None


def test_same_as_last_time(app):
    press(app, "right", "press")
    assert app.chosen == ("time", 1800)
    app.info.data = {}
    press(app, "right", "press")
    assert app.msg == "No training yet"


def test_presets(app):
    press(app, "right", "down", "down", "down", "down", "press")
    assert app.menu == "hiit"
    press(app, "down", "press")
    assert app.chosen[0] == "hiit" and app.goal_label() == "HIIT 40 / 20"
    run(app)
    press(app, "key1")
    app.actions.run()
    run(app, ready="ready", goal={"type": "hiit", "set": 77.0})
    assert app.chosen is None and app.goal_label() == "HIIT 40 / 20"
    run(app, ready="ready", goal={"type": "hiit", "set": 78.0})        # another one, from the web page
    assert app.goal_label() == "HIIT"


def test_presets_are_those_of_the_rowing_page():
    node = shutil.which("node")
    if not node:
        pytest.skip("needs node")
    static = os.path.join(HERE, "..", "adapters", "web", "static")
    page = open(os.path.join(static, "rowing.js")).read()
    presets = page[page.index("var PRESETS"):page.index("var RUN_MAX_AGE_MS")]
    code = ("var E = require(%s); %s var out = {}; ['hiit', 'pyramid'].forEach(function (t) { out[t] = PRESETS[t].map("
            "function (p) { return E.build(t, Object.assign({}, E.DEFAULTS[t], p[1])).map(function (x) {"
            "return [x.k, x.s ? 's' : 'm', x.s || x.m]; }); }); }); console.log(JSON.stringify(out));"
            % (json.dumps(os.path.join(static, "rowing-engine.js")), presets))
    out = json.loads(subprocess.run([node, "-e", code], capture_output=True, text=True, check=True).stdout)
    for kind, found in out.items():
        assert [tuple(tuple(p) for p in parts) for parts in found] == training.AMOUNTS[kind]


def test_a_long_pause_does_not_end_an_interval_training(app):
    part = {"k": "rest", "unit": "s", "left": 100, "n": 1, "of": 3, "next": {"k": "work", "s": 240}}
    goal = {"type": "hiit", "set": 1, "at": 1000.0, "part": part}
    run(app, ready="ready", session="active", goal=goal, spm=24, distance_m=500)
    app.now[0] += ui.SUMMARY_AFTER_PAUSE_S + 5
    run(app, ready="ready", session="active", goal=goal, spm=0, distance_m=500)
    assert app.workout.active and app.workout.summary is None


def test_record(app):
    goal = {"type": "distance", "set": 5, "amount": 2000, "left": 1000, "time_s": 240, "metres": 1000}
    run(app, ready="ready", goal=dict(goal, left=2000, time_s=0, metres=0))
    assert app.record_text() == "8:20"
    run(app, ready="ready", session="active", goal=goal, spm=24, distance_m=1000)
    assert app.lead_text() == "record: 10 s ahead"
    app.info.data = dict(app.info.data, records={"distance:2000": 480})      # this session is in the list by now
    result = {"elapsed_s": 480, "distance_m": 2000, "avg_pace_s": 120, "avg_watts": 200}
    run(app, ready="tap", session="ended", since=2, goal=goal, result=result, distance_m=2000)
    assert app.workout.summary["record"] is True
    assert app.info.asked == 2


def test_key1_twice_ends_the_session(app):
    run(app, ready="ready", session="active", spm=24, distance_m=900)
    press(app, "key1")
    assert app.actions.jobs == []
    press(app, "key1")
    assert app.actions.jobs[0][1][0][:3] == ["supervisorctl", "signal", "USR1"]
    app.actions.jobs = []
    press(app, "key1")
    app.now[0] += 5
    press(app, "key1", "down", "key1")
    assert app.actions.jobs == []


def test_key3_restart_or_shut_down(app, monkeypatch):
    asked = []
    monkeypatch.setattr(training, "ask", lambda path, body=None: asked.append(path))
    press(app, "key3", "key2")
    app.actions.run()
    assert asked == ["/api/shutdown"]
    press(app, "key3", "key3")
    assert app.actions.jobs[0][1][0] == ["sudo", "reboot"]
    app.actions.jobs = []
    press(app, "key3")
    app.now[0] += 5
    press(app, "key2")
    assert app.msg == "Not running" and asked == ["/api/shutdown"]


def test_athlete(app, monkeypatch):
    asked = []
    monkeypatch.setattr(training, "ask", lambda path, body=None: asked.append((path, body)))
    press(app, "right", "up", "press")
    assert app.menu == "athlete" and app.menu_cursor == 1
    press(app, "up", "press")
    app.actions.run()
    assert asked == [("/api/athletes/current", {"id": "guest"})] and app.info.data["athlete"] == "guest"
    assert app.menu is None and app.menu_rows()[app.menu_cursor][0] == "Athlete: Guest"


def test_menu_from_the_web_server(tmp_path, monkeypatch):
    sys.path.insert(0, os.path.join(HERE, "..", "adapters", "web"))
    import server
    from adapters import athletes
    from adapters.trainings import store
    from test_rowing import ALEX, START, rowed
    monkeypatch.setattr(store, "TRAININGS_DIR", str(tmp_path / "trainings"))
    os.mkdir(store.TRAININGS_DIR)
    monkeypatch.setattr(athletes, "ATHLETES_FILE", str(tmp_path / "athletes.json"))
    athletes.save({"current": "a1", "athletes": [ALEX]})
    empty = server.rowing_menu()
    assert empty["last"] is None and empty["records"] == {} and empty["athlete"] == "a1"
    assert [a["name"] for a in empty["athletes"]] == ["Guest", "Alex"]
    hiit = (("warm", "s", 60), ("work", "s", 30), ("rest", "s", 30), ("work", "m", 100))
    for i, (kind, amount, speed) in enumerate((("distance", 1000, 4), ("distance", 1000, 5), ("hiit", hiit, 4))):
        start = START + i * 3600
        done = rowed([(320, speed, 150, 140)], start)
        plan = dict(rowing.clean_plan(training.plan(kind, amount)), time=start, marks=[], result=None)
        assert recorder.save(done, "s4", ["BLE"], {}, ALEX, plan, maintenance_path=False)
    menu = server.rowing_menu()
    assert menu["records"] == {"distance:1000": 200}
    assert training.from_plan(menu["last"]) == ("hiit", hiit)


def test_screensaver_time_from_the_system_page(app, monkeypatch, tmp_path):
    sys.path.insert(0, os.path.join(HERE, "..", "adapters", "web"))
    import server
    path = app.settings.path
    assert server.read_screen(path) == {"saver_minutes": 5}
    assert server.read_screen(str(tmp_path / "none.ini")) is None

    def choose(minutes):
        server.write_saver(minutes, path)
        os.utime(path, (minutes + 1, minutes + 1))
    choose(1)
    app.update()
    app.now[0] += 61
    assert app.saver_on(app.now[0])
    press(app, "press")
    choose(0)
    app.update()
    app.now[0] += 86400
    assert not app.saver_on(app.now[0])
    press(app, "press")                                  # a press on Home still starts it
    assert app.saver_on(app.now[0])
    choose(30)                                           # the screen saves its own choice before it has read this
    app.settings.save()
    assert server.read_screen(path) == {"saver_minutes": 30} and app.settings.saver_minutes == 30
    server.write_choice("ftms", ["ant"], path)
    assert server.read_screen(path) == {"saver_minutes": 30}
    for bad in (None, 7, -1, "5", True):
        with pytest.raises(ValueError):
            server.write_saver(bad, path)


def test_time_as_on_the_web_pages():
    noon = time.mktime((2026, 1, 2, 12, 5, 0, 0, 0, -1))
    assert [ui.clock_text(noon + h * 3600, "12") for h in (0, 1, 12)] == ["12:05 PM", "1:05 PM", "12:05 AM"]
    assert ui.clock_text(noon + 6 * 3600, "24") == "18:05"


def test_input_output_page_shows_every_input_and_output(app):
    app.page = "settings"
    pictures = set()
    for interface in ("sr", "s4", "ftms", "fec", "pmusb", "pmble"):
        app.settings.selectInterface(interface)
        app.cursor = [key for _kind, key, _label in draw.SETTINGS_ROWS].index(interface)
        pictures.add(app.render().tobytes())
    app.cursor = len(draw.SETTINGS_ROWS) - 1
    app.settings.selectInterface("s4")
    pictures.add(app.render().tobytes())
    app.settings.toggleOutput("ant")
    pictures.add(app.render().tobytes())
    assert len(pictures) == 8


def test_next_hard_part_of_own_steps_is_called_step(app):
    goal = {"type": "steps", "left": 500, "metres": 0, "time_s": 0,
            "part": {"k": "easy", "n": 1, "of": 2, "left": 200, "unit": "m", "next": {"k": "work", "m": 300}}}
    run(app, ready="ready", session="active", goal=goal, spm=24, distance_m=10)
    assert app.render_spec()[3] == "Step 300 m"
