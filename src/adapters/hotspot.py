"""The Pi's own Wi-Fi (access point), for a place without a known network: a phone, tablet or laptop
connects to it and opens the PiRowFlo page. Needs no internet.

    hotspot.py on|off|emergency

on, off     the page Access point on the small screen
emergency   for a Pi without a screen, off until it is switched on on the System page: the web server
            asks for it after START_AFTER_S without a network (class Watch). While nobody is connected
            it looks every LOOK_AFTER_S whether a known Wi-Fi is back, which takes the access point
            away for a moment.

supervisord runs this as root (programs access_point_...), because only root may
change NetworkManager's connections. The result goes to STATE_FILE, for the small screen.
A Wi-Fi adapter does one thing at a time: without a second one the Pi leaves the Wi-Fi it is on. "off"
goes back to it, and so does a restart of the Pi.
Both ways use the same name and password: the one chosen on the System page (CONFIG_FILE, not in git and
not in the backup), else a random one.
"""

import json
import os
import re
import secrets
import socket
import subprocess
import sys
import time

STATE_FILE = "/run/pirowflo-hotspot.json"
PROFILE = "pirowflo-access-point"           # its name in NetworkManager, which also keeps the password
SSID = "PiRowFlo"
IP = "10.42.0.1"
LETTERS = "bcdefhjkmnprtuwxy34678"     # without those that look alike on the small screen
PASSWORD_LENGTH = 9
RADIO_WAIT_S = 10
CONFIG_FILE = os.environ.get("PIROWFLO_HOTSPOT_FILE", os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "hotspot.json"))
PASSWORD_RE = re.compile(r"[!-~]{8,20}")        # Wi-Fi needs at least 8; more than 20 don't fit the small screen
START_AFTER_S = 2 * 60      # a Pi Zero 2 W starts in about 20 s, a slow Pi Zero W in just over a minute
LOOK_AFTER_S = 10 * 60
KNOWN_WIFI_S = 60                               # to find and join a known Wi-Fi


def load_config(path=None):
    """{"emergency": bool, "password": str or None}, as chosen on the System page."""
    try:
        with open(path or CONFIG_FILE) as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = None
    data = data if isinstance(data, dict) else {}
    password = data.get("password")
    password = password if isinstance(password, str) and PASSWORD_RE.fullmatch(password) else None
    return {"emergency": data.get("emergency") is True and password is not None, "password": password}


def set_config(body, path=None):
    """Change what is given: "emergency" (on or off), "password"."""
    config = load_config(path)
    if "password" in body:
        if not isinstance(body["password"], str) or not PASSWORD_RE.fullmatch(body["password"]):
            raise ValueError("The password needs 8 to 20 letters, digits or signs, without spaces.")
        config["password"] = body["password"]
    if "emergency" in body:
        if not isinstance(body["emergency"], bool):
            raise ValueError("emergency must be true or false")
        if body["emergency"] and not config["password"]:
            raise ValueError("Choose a password first.")
        config["emergency"] = body["emergency"]
    write_private(config, path or CONFIG_FILE)
    return config


def view():
    """For the web page, without the password."""
    config = load_config()
    return {"emergency": config["emergency"], "has_password": config["password"] is not None,
            "active": running() is not None, "name": SSID, "ip": IP}


def nmcli(*args, wait=20):
    """What nmcli says; RuntimeError if it failed."""
    try:
        r = subprocess.run(["nmcli", "-w", str(wait), *args], capture_output=True, text=True, timeout=wait + 15,
                           env=dict(os.environ, LC_ALL="C"))
    except (OSError, subprocess.SubprocessError) as e:
        raise RuntimeError("nmcli %s: %s" % (args[0], type(e).__name__)) from e     # not the arguments: the password
    if r.returncode:
        raise RuntimeError(r.stderr.strip() or "nmcli %s failed" % args[0])
    return r.stdout.strip()


def pick_adapter(text, can_be_ap):
    """The Wi-Fi adapter to use, from "nmcli -t -f DEVICE,TYPE,STATE device": one that isn't in use
    if there is one, so the Pi stays on its network. None without a usable one."""
    rows = [line.split(":", 2) for line in text.splitlines()]
    usable = [(state != "disconnected", name) for name, kind, state in (r for r in rows if len(r) == 3)
              if kind == "wifi" and state not in ("unavailable", "unmanaged") and can_be_ap(name)]
    return min(usable)[1] if usable else None


def find_adapter():
    """A radio that was just switched on takes a moment."""
    end = time.monotonic() + RADIO_WAIT_S
    while True:
        found = pick_adapter(nmcli("-t", "-f", "DEVICE,TYPE,STATE", "device"),
                             lambda name: nmcli("-g", "WIFI-PROPERTIES.AP", "device", "show", name) == "yes")
        if found or time.monotonic() > end:
            return found
        time.sleep(1)


def saved_password():
    """The password of last time, so a phone that knows the access point connects by itself."""
    try:
        return nmcli("-s", "-e", "no", "-g", "802-11-wireless-security.psk", "connection", "show", "id", PROFILE)
    except RuntimeError:
        return None


def profile_settings(adapter, password):
    return ["connection.interface-name", adapter, "connection.autoconnect", "no",
            "802-11-wireless.ssid", SSID, "802-11-wireless.mode", "ap", "802-11-wireless.band", "bg",
            "802-11-wireless-security.key-mgmt", "wpa-psk", "802-11-wireless-security.psk", password,
            "802-11-wireless-security.proto", "rsn", "802-11-wireless-security.pairwise", "ccmp",
            "802-11-wireless-security.group", "ccmp",
            "802-11-wireless-security.pmf", "disable",      # some adapters can't start or be joined with it
            "ipv4.method", "shared", "ipv4.addresses", IP + "/24", "ipv6.method", "disabled"]


def write_private(data, path):
    """Only for root and the owner of PiRowFlo: the password is in it."""
    tmp = path + ".new"
    if os.path.lexists(tmp):
        os.unlink(tmp)
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        json.dump(data, f)
    owner = os.stat(os.path.abspath(__file__))
    os.chown(tmp, owner.st_uid, owner.st_gid)
    os.replace(tmp, path)


def write_state(state):
    write_private(state, STATE_FILE)


def read_state(path=None):
    try:
        with open(path or STATE_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def has_address(ip):
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.bind((ip, 0))
        return True
    except OSError:
        return False


def running():
    """{"name", "password", "ip"} while the access point is on, else None. Also right after it was
    stopped in another way, e.g. because the Wi-Fi stick was pulled out."""
    state = read_state()
    return state if state.get("on") and has_address(state["ip"]) else None


def go_back(previous):
    """Return to the Wi-Fi from before, without waiting: it may be out of reach."""
    if previous:
        try:
            nmcli("connection", "up", "uuid", previous, wait=0)
        except RuntimeError as e:
            print("Wi-Fi from before: %s" % e)


def turn_on(auto=False):
    """auto: started by the travel access point, so it also goes away by itself."""
    if running():
        return
    write_state({"on": False})
    previous = None
    try:
        # a new Raspberry Pi OS blocks the Wi-Fi until a country is chosen
        try:
            subprocess.run(["rfkill", "unblock", "wifi"], timeout=10)
        except (OSError, subprocess.SubprocessError) as e:
            print("rfkill: %s" % e)
        nmcli("radio", "wifi", "on")
        adapter = find_adapter()
        if not adapter:
            print("No Wi-Fi adapter that can be an access point")
            write_state({"on": False, "error": "adapter"})
            return
        previous = nmcli("-g", "GENERAL.CON-UUID", "device", "show", adapter)
        saved = saved_password()
        password = load_config()["password"] or saved or \
            "".join(secrets.choice(LETTERS) for _ in range(PASSWORD_LENGTH))
        if saved:
            nmcli("connection", "modify", "id", PROFILE, *profile_settings(adapter, password))
        else:
            nmcli("connection", "add", "type", "wifi", "con-name", PROFILE, "ifname", adapter, "ssid", SSID,
                  *profile_settings(adapter, password))
        nmcli("connection", "up", "id", PROFILE, wait=45)
        write_state({"on": True, "name": SSID, "password": password, "ip": IP, "previous": previous,
                     "adapter": adapter, "auto": auto})
        print("Access point on, adapter %s" % adapter)
    except RuntimeError as e:
        print("Access point not started: %s" % e)
        write_state({"on": False, "error": "failed"})
        go_back(previous)


def turn_off(by_hand=True):
    """by_hand: then the travel access point doesn't bring it back, see Watch."""
    previous = read_state().get("previous")
    try:
        nmcli("connection", "down", "id", PROFILE)
        print("Access point off")
    except RuntimeError as e:
        print("Access point: %s" % e)
    write_state({"on": False, "by_hand": by_hand, "time": time.monotonic()})
    go_back(previous)


def somebody_connected(adapter):
    try:
        r = subprocess.run(["iw", "dev", adapter, "station", "dump"], capture_output=True, text=True, timeout=10)
        return r.returncode != 0 or "Station " in r.stdout
    except (OSError, subprocess.SubprocessError):
        return True                     # not known: leave it on


def on_a_network():
    rows = [line.split(":", 2) for line in nmcli("-t", "-f", "DEVICE,TYPE,STATE", "device").splitlines()]
    return any(r[1:] in (["wifi", "connected"], ["ethernet", "connected"]) for r in rows)


def emergency():
    """Start the access point, or look whether a known Wi-Fi is back if it is on already."""
    state = running()
    if state:
        if not state.get("auto") or somebody_connected(state["adapter"]):
            return
        turn_off(by_hand=False)
        end = time.monotonic() + KNOWN_WIFI_S
        while time.monotonic() < end:
            time.sleep(2)
            if on_a_network() or read_state().get("by_hand") or running():
                return
    elif on_a_network():
        return
    if load_config()["emergency"]:
        turn_on(auto=True)


class Watch:
    """Says when emergency() is due. Used by the web server, which runs on every Pi."""

    def __init__(self):
        self.lost = None            # since when there is no network
        self.seen = None            # when there was one
        self.looked = None          # when the access point was started or a known Wi-Fi looked for

    def due(self, now, ip):
        """now: time.monotonic(), ip: the Pi's address, None without a network."""
        state = running()
        if state:
            self.lost = None
            if not state.get("auto"):
                self.looked = None
                return False
            if self.looked is None:
                self.looked = now
            if now - self.looked < LOOK_AFTER_S:
                return False
            self.looked = now
            return True
        self.looked = None
        if ip:
            self.lost, self.seen = None, now
            return False
        if not load_config()["emergency"]:
            self.lost = None
            return False
        off = read_state()
        if off.get("by_hand") and (self.seen is None or off["time"] > self.seen):
            return False            # turned off on the small screen, and no network since
        if self.lost is None:
            self.lost = now
        if now - self.lost < START_AFTER_S:
            return False
        self.lost = now             # should it fail: again after the same time
        return True


if __name__ == "__main__":
    actions = {"on": turn_on, "off": turn_off, "emergency": emergency}
    if len(sys.argv) != 2 or sys.argv[1] not in actions:
        sys.exit("Use: hotspot.py on|off|emergency")
    actions[sys.argv[1]]()
