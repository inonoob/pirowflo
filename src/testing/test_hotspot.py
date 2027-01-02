"""The Pi's own Wi-Fi and its page on the small screen. Run: python3 -m pytest src/testing/test_hotspot.py"""

import http.client
import http.server
import json
import os
import stat
import threading

import pytest

from test_screen_training import app, press  # noqa: F401 (app is a fixture)
import system
from adapters import hotspot
from adapters.web import server

AP = {"on": True, "name": "PiRowFlo", "password": "abcd2345", "ip": "10.42.0.1", "previous": None}


class NetworkManager:
    """Answers like nmcli and remembers what was asked."""

    def __init__(self, devices, password=None, fails=False):
        self.devices, self.password, self.fails, self.asked = devices, password, fails, []

    def __call__(self, *args, wait=20):
        self.asked.append(args)
        if args[-1] == "device":
            return self.devices
        if "WIFI-PROPERTIES.AP" in args:
            return "yes"
        if "GENERAL.CON-UUID" in args:
            return "uuid-of-the-wifi"
        if "-s" in args:
            if not self.password:
                raise RuntimeError("no such connection profile")
            return self.password
        if self.fails and args[:3] == ("connection", "up", "id"):
            raise RuntimeError("activation failed")
        return ""

    def did(self, *start):
        return [a for a in self.asked if a[:len(start)] == start]


@pytest.fixture
def wifi(monkeypatch, tmp_path):
    monkeypatch.setattr(hotspot, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(hotspot, "CONFIG_FILE", str(tmp_path / "hotspot.json"))     # not the one of this Pi
    monkeypatch.setattr(hotspot, "RADIO_WAIT_S", 0)
    monkeypatch.setattr(hotspot.subprocess, "run", lambda *a, **k: None)
    monkeypatch.setattr(hotspot, "has_address", lambda ip: True)

    def use(*args, **kwargs):
        nm = NetworkManager(*args, **kwargs)
        monkeypatch.setattr(hotspot, "nmcli", nm)
        return nm
    return use


def test_pick_adapter():
    def pick(text, no_ap=()):
        return hotspot.pick_adapter(text, lambda name: name not in no_ap)
    both = "wlan0:wifi:connected\nwlan1:wifi:disconnected\np2p-dev-wlan0:wifi-p2p:disconnected\nlo:loopback:connected (externally)"
    assert pick(both) == "wlan1"                    # the free one: the Pi stays on its network
    assert pick(both, no_ap=("wlan1",)) == "wlan0"
    assert pick("wlan0:wifi:connected") == "wlan0"
    assert pick("wlan0:wifi:unavailable\neth0:ethernet:connected") is None


def test_on_and_off_again(wifi):
    nm = wifi("wlan0:wifi:connected")
    hotspot.turn_on()
    state = hotspot.running()
    assert len(state["password"]) == 9 and state["password"] in nm.did("connection", "add")[0]
    assert stat.S_IMODE(os.stat(hotspot.STATE_FILE).st_mode) == 0o600
    hotspot.turn_off()
    assert hotspot.running() is None
    assert nm.did("connection", "up", "uuid") == [("connection", "up", "uuid", "uuid-of-the-wifi")]


def test_keeps_its_password(wifi):
    nm = wifi("wlan0:wifi:disconnected", password="abcd2345")
    hotspot.turn_on()
    assert hotspot.running()["password"] == "abcd2345"
    assert nm.did("connection", "modify") and not nm.did("connection", "add")


def test_failure_goes_back_to_the_wifi(wifi):
    nm = wifi("wlan0:wifi:connected", fails=True)
    hotspot.turn_on()
    assert hotspot.running() is None and hotspot.read_state()["error"] == "failed"
    assert nm.did("connection", "up", "uuid")
    wifi("eth0:ethernet:connected")
    hotspot.turn_on()
    assert hotspot.read_state()["error"] == "adapter"


def test_gone_without_its_address(wifi, monkeypatch):
    wifi("wlan0:wifi:disconnected")
    hotspot.turn_on()
    monkeypatch.setattr(hotspot, "has_address", lambda ip: False)
    assert hotspot.running() is None


def test_screen_page(app, monkeypatch):  # noqa: F811
    asked, answer = [], [None]
    monkeypatch.setattr(system, "switch_access_point", lambda on: asked.append(on) or answer[0])
    press(app, "left")
    assert app.page == "access point"
    press(app, "press")                             # on a Wi-Fi: only with a second press
    assert not app.actions.jobs and "joystick again" in app.render_spec()[-1]
    press(app, "up", "press")
    assert not app.actions.jobs
    press(app, "press")
    app.actions.run()
    assert asked == [True]

    app.status.ip = None                            # no network: at once
    answer[0] = "adapter"
    press(app, "press")
    app.actions.run()
    app.update()                                    # also said while PiRowFlo is stopped
    assert asked == [True, True] and app.msg == "No Wi-Fi adapter\nfound"

    app.status.access_point, app.status.ip = AP, AP["ip"]
    press(app, "press")
    app.actions.run()
    assert asked == [True, True, False]
    press(app, "right")
    assert app.page == "home"


def test_programs_run_as_root():
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
    with open(os.path.join(root, "services", "supervisord.conf.orig")) as f:
        conf = f.read()
    for way in ("on", "off", "emergency"):
        assert "[program:access_point_%s]\nuser=root\ncommand=#PYTHON3# #REPO_DIR#/src/adapters/hotspot.py %s\n" % (way, way) in conf


@pytest.fixture
def config(monkeypatch, tmp_path):
    monkeypatch.setattr(hotspot, "CONFIG_FILE", str(tmp_path / "hotspot.json"))


def test_config(config):
    assert hotspot.load_config() == {"emergency": False, "password": None}
    for wrong in ({"emergency": True}, {"password": "short"}, {"password": "with space"}, {"password": "x" * 21},
                  {"password": None}, {"emergency": 1, "password": "abcd2345"}):
        with pytest.raises(ValueError):
            hotspot.set_config(wrong)
    assert not os.path.exists(hotspot.CONFIG_FILE)
    hotspot.set_config({"emergency": True, "password": "abcd2345"})
    assert stat.S_IMODE(os.stat(hotspot.CONFIG_FILE).st_mode) == 0o600
    hotspot.set_config({"emergency": False})
    assert hotspot.load_config() == {"emergency": False, "password": "abcd2345"}
    assert "abcd2345" not in str(hotspot.view())


def test_the_chosen_password_is_used_everywhere(wifi, config):
    hotspot.set_config({"password": "my-own-one"})
    wifi("wlan0:wifi:disconnected", password="from-before")
    hotspot.turn_on()
    assert hotspot.running()["password"] == "my-own-one"


def test_when_the_emergency_wifi_is_due(wifi, config, monkeypatch):
    clock = [0]
    monkeypatch.setattr(hotspot.time, "monotonic", lambda: clock[0])
    watch = hotspot.Watch()

    def due(minutes, ip=None):
        clock[0] = minutes * 60
        return watch.due(clock[0], ip)
    assert not due(0) and not due(20)                               # off until it is switched on
    hotspot.set_config({"emergency": True, "password": "abcd2345"})
    assert not due(21) and not due(22.9) and due(23)
    assert not due(24) and due(25)                                  # it failed: tried again
    assert not due(32, "192.0.2.10") and not due(33) and not due(34.9) and due(35)
    wifi("wlan0:wifi:disconnected")
    hotspot.turn_on(auto=True)
    assert not due(39, hotspot.IP) and not due(48, hotspot.IP) and due(49, hotspot.IP) and not due(50, hotspot.IP)
    hotspot.turn_off()                                              # by hand: it stays off
    assert not due(51) and not due(70)
    assert not due(71, "192.0.2.10") and not due(72) and due(74)    # until there was a network again
    hotspot.turn_on()                                               # by hand: stays on
    assert not due(78, hotspot.IP) and not due(200, hotspot.IP)


def test_looks_for_a_known_wifi(wifi, config, monkeypatch):
    clock = [0]
    monkeypatch.setattr(hotspot.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(hotspot.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    hotspot.set_config({"emergency": True, "password": "abcd2345"})
    nm = wifi("wlan0:wifi:disconnected")
    hotspot.emergency()
    assert hotspot.running()["auto"]
    connected = [True]
    monkeypatch.setattr(hotspot, "somebody_connected", lambda adapter: connected[0])
    hotspot.emergency()
    assert not nm.did("connection", "down")                         # not while somebody uses it
    connected[0] = False
    hotspot.emergency()
    assert nm.did("connection", "down") and hotspot.running()       # no known Wi-Fi: on again
    nm.devices = "wlan0:wifi:connected"
    hotspot.emergency()
    assert hotspot.running() is None                                # found: it stays there
    hotspot.emergency()
    assert hotspot.running() is None


def test_the_page_gets_the_password_only_when_it_asks(config):
    hotspot.set_config({"password": "abcd2345"})
    assert "abcd2345" not in json.dumps(hotspot.view())
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    try:
        def ask(kind):
            line = http.client.HTTPConnection("127.0.0.1", web.server_port, timeout=5)
            line.request("POST", "/api/hotspot/password", "{}", {"Content-Type": kind})
            answer = line.getresponse()
            return answer.status, json.loads(answer.read())
        assert ask("application/json") == (200, {"ok": True, "password": "abcd2345"})
        assert ask("text/plain")[0] == 415      # what another website could send
    finally:
        web.shutdown()
        web.server_close()
