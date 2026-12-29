"""Tests for adapters/web/server.py. Run with: python src/testing/test_web_server.py (or pytest)."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "adapters", "web"))

import server  # noqa: E402


def test_program_names_match_supervisord_conf():
    conf = open(os.path.join(server.REPO_DIR, "services", "supervisord.conf.orig")).read()
    for interface in ("s4", "sr", "ftms"):
        for outputs in (["ble", "ant"], ["ble"], ["ant"]):
            name = server.program_name(interface, outputs)
            assert "[program:%s]" % name in conf, name
            assert server.parse_program(name) == (interface, outputs)


def test_an_ant_rower_sends_ant_itself():
    conf = open(os.path.join(server.REPO_DIR, "services", "supervisord.conf.orig")).read()
    for outputs in (["ble", "ant"], ["ble"], ["ant"]):
        assert server.program_name("fec", outputs) == "pirowflo_ANT_Rower_Bluetooth_only"
    assert "[program:pirowflo_ANT_Rower_Bluetooth_only]" in conf and "pirowflo_ANT_Rower_AntPlus" not in conf
    assert server.parse_program("pirowflo_ANT_Rower_Bluetooth_only") == ("fec", ["ble"])


def test_output_order_does_not_matter():
    assert server.program_name("ftms", ["ant", "ble"]) == "pirowflo_FTMS_Rower_Bluetooth_AntPlus"


def test_bad_choices():
    for interface, outputs in (("x", ["ble"]), ("s4", []), ("s4", ["wifi"])):
        try:
            server.program_name(interface, outputs)
        except ValueError:
            continue
        raise AssertionError((interface, outputs))


def test_other_programs_are_not_ours():
    assert server.parse_program("update_PiRowFlo") == (None, [])
    assert server.parse_program("shutdown_Raspberry_pi") == (None, [])


def test_pick_active_prefers_running():
    procs = [{"name": "pirowflo_S4_Monitor_Bluetooth_only", "statename": "FATAL"},
             {"name": "update_PiRowFlo", "statename": "RUNNING"},
             {"name": "pirowflo_FTMS_Rower_AntPlus_only", "statename": "RUNNING"}]
    assert server.pick_active(procs)["name"] == "pirowflo_FTMS_Rower_AntPlus_only"
    assert server.pick_active(procs[:2])["name"] == "pirowflo_S4_Monitor_Bluetooth_only"
    assert server.pick_active([{"name": "pirowflo_SR_SmartRow_Bluetooth_only", "statename": "STOPPED"}]) is None


def test_log_shows_only_the_current_run():
    import time
    start = time.mktime(time.strptime("2026-12-12 18:11:29", "%Y-%m-%d %H:%M:%S"))
    lines = ["2026-12-12 17:21:47,101 - __main__ - INFO - S4 not selected",
             "create ANT+ FE Channel",
             "2026-12-12 17:22:49,000 - __main__ - INFO - Quit gracefully",
             "2026-12-12 18:11:29,050 - __main__ - INFO - S4 not selected",
             "create ANT+ FE Channel"]
    assert server.current_run(lines, start) == lines[3:]
    assert server.current_run(lines, None) == lines
    assert server.current_run(lines[:3], start) == []

def test_os_name_raspberry_pi_os():
    release = 'PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\nNAME="Debian GNU/Linux"\nVERSION_ID="13"\nVERSION_CODENAME=trixie\nID=debian\n'
    assert server.os_name(release, "Raspberry Pi reference 2025-01-01\n") == "Raspberry Pi OS 13 (trixie)"
    raspbian = 'PRETTY_NAME="Raspbian GNU/Linux 12 (bookworm)"\nVERSION_ID="12"\nVERSION_CODENAME=bookworm\nID=raspbian\n'
    assert server.os_name(raspbian, "Raspberry Pi reference\n") == "Raspberry Pi OS 12 (bookworm)"
    # without /etc/rpi-issue (e.g. plain Debian or Ubuntu) the OS's own name is kept
    assert server.os_name(release, None) == "Debian GNU/Linux 13 (trixie)"
    assert server.os_name(None, None) is None


def test_os_bits():
    assert server.os_bits("aarch64") == "64-bit"
    assert server.os_bits("armv7l") == "32-bit"
    assert server.os_bits("armv6l") == "32-bit"


def test_status_has_os_and_kernel():
    info = server.static_system_info()
    assert info["kernel"] == os.uname().release
    assert "os" in info and "model" in info


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)


def test_log_of_the_last_run_stays_after_stop():
    procs = [{"name": "pirowflo_SR_SmartRow_Bluetooth_only", "statename": "STOPPED", "start": 100, "stop": 200},
             {"name": "pirowflo_S4_Monitor_Bluetooth_only", "statename": "STOPPED", "start": 300, "stop": 400},
             {"name": "pirowflo_FTMS_Rower_AntPlus_only", "statename": "STOPPED", "start": 0, "stop": 0},
             {"name": "update_PiRowFlo", "statename": "EXITED", "start": 500, "stop": 600}]
    assert server.pick_last(procs)["name"] == "pirowflo_S4_Monitor_Bluetooth_only"
    assert server.pick_last(procs[2:]) is None


def test_file_tail_starts_at_a_whole_line(tmp_path):
    p = tmp_path / "x.log"
    p.write_text("".join("line %d\n" % i for i in range(1000)))
    tail = server.file_tail(str(p), 100)
    assert tail.startswith("line ") and tail.endswith("line 999\n")
    assert server.file_tail(str(tmp_path / "missing.log")) == ""


def test_choice_is_shared_with_the_screen(tmp_path):
    import shutil
    sys.path.insert(0, os.path.join(server.REPO_DIR, "src", "adapters", "screen"))
    import settings
    p = str(tmp_path / "settings.ini")
    shutil.copy(os.path.join(server.REPO_DIR, "src", "adapters", "screen", "settings.ini.orig"), p)
    screen = settings.Settings(p)
    assert server.read_choice(p) == {"input": "s4", "outputs": ["ble"]}
    server.write_choice("ftms", ["ant"], p)
    os.utime(p, (1, 1))  # a different mtime, also on file systems with coarse times
    assert screen.reload_if_changed() and screen.program() == "pirowflo_FTMS_Rower_AntPlus_only"
    screen.selectInterface("sr")
    screen.save()
    assert server.read_choice(p) == {"input": "sr", "outputs": ["ant"]}
    server.write_choice("fec", ["ble", "ant"], p)
    os.utime(p, (3, 3))
    assert screen.reload_if_changed() and screen.program() == "pirowflo_ANT_Rower_Bluetooth_only"
    assert screen.outputs() == ["BLE"]
    screen.toggleOutput("ble")
    screen.selectInterface("s4")
    assert screen.program() == "pirowflo_S4_Monitor_Bluetooth_AntPlus"      # the outputs were kept
    assert screen.adopt("pirowflo_ANT_Rower_Bluetooth_only") and screen.interface == "fec"
    assert server.read_choice(str(tmp_path / "none.ini")) is None  # no screen installed


def test_file_fallback_shows_only_the_last_run():
    lines = ["2026-12-13 08:47:56,1 - __main__ - INFO - inferface S4 monitor will be used for data input",
             "2026-12-13 08:48:58,1 - __main__ - INFO - Quit gracefully",
             "2026-12-13 08:51:11,1 - __main__ - INFO - interface FTMS rower (Bluetooth) will be used for data input",
             "2026-12-13 08:51:12,1 - x - INFO - rowing"]
    assert server.last_run_lines(lines) == lines[2:]
    assert server.last_run_lines(lines[1:2]) == lines[1:2]


def test_live_changes_only_sends_new_values(tmp_path):
    import itertools
    import json
    import time
    path = str(tmp_path / "live.json")
    old, server.LIVE_FILE = server.LIVE_FILE, path

    def write(distance):
        with open(path + ".tmp", "w") as f:
            json.dump({"time": time.time(), "values": {"distance_m": distance},
                       "workout": {"state": "active"}, "connections": {}}, f)
        os.replace(path + ".tmp", path)
    # one step per check: new value, same value written again, new value, stopped, then quiet
    steps = iter([lambda: write(1), lambda: write(1), lambda: write(2), lambda: os.remove(path)])
    now = itertools.count()
    try:
        got = server.live_changes(wait=lambda s: next(steps, lambda: None)(),
                                  clock=lambda: next(now) / 10)
        first, second, third = next(got), next(got), next(got)
    finally:
        server.LIVE_FILE = old
    assert first["values"] == {"distance_m": 1} and first["workout"] == {"state": "active"}
    assert second["values"] == {"distance_m": 2}
    assert third is None  # nothing new: only a sign of life


def test_every_maintenance_action_is_allowed():
    # the page posts to /api/maintenance/<action>: each action the handler knows must be let through
    import inspect
    src = inspect.getsource(server.maintenance_action)
    for action in server.MAINTENANCE_ACTIONS:
        assert 'action == "%s"' % action in src
    assert "reset_odometer" in server.MAINTENANCE_ACTIONS


def test_all_pages_are_one_document():
    # the menu only stays still if nothing is loaded between Rowing and the other pages
    import threading
    import urllib.request
    httpd = server.Server(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        base = "http://127.0.0.1:%d" % httpd.server_address[1]
        page, rowing = [urllib.request.urlopen(base + path, timeout=5).read() for path in ("/", "/rowing")]
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert page == rowing and b'id="stage"' in page and b"pages.js" in page
