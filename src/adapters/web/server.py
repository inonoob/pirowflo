"""PiRowFlo web interface: a small control panel to start and stop PiRowFlo from a browser.

It replaces the supervisord page on port 9001 for everyday use (that page stays available for
advanced use). Only the Python standard library is used, so it runs light on a Pi Zero W:

- All pages are one document, static/index.html (no build step, no framework); see static/pages.js.
- Programs are started and stopped through supervisord's XML-RPC interface on 127.0.0.1:9001,
  the same programs the supervisord page and the OLED screen use.
- Live values come from /tmp/pirowflo-live.json, which the rower process writes as they change
  (adapters/livestatus.py). /api/live pushes them to the page (server-sent events).

Run: python3 src/adapters/web/server.py [--port 80] [--host 0.0.0.0]
"""

import argparse
import glob
import http.server
import itertools
import json
import logging
import os
import re
import socket
import socketserver
import subprocess
import sys
import threading
import time
import urllib.parse
import xmlrpc.client

logger = logging.getLogger("pirowflo.web")

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(HERE, "static")
REPO_DIR = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO_DIR, "src"))

from adapters import devices  # noqa: E402  (saved devices, shared with the rower process)
from adapters import athletes  # noqa: E402  (athlete settings, read by the rower process)
from adapters.trainings import store as trainings  # noqa: E402  (past trainings, written by the rower process)
from adapters.updater import progress as update_progress  # noqa: E402
from adapters.trainings import recorder  # noqa: E402  (saves what a power cut left unsaved)
from adapters.trainings import trainer  # noqa: E402  (compares strokes with the rower's easy stroke)
from adapters.trainings import graphs  # noqa: E402  (a training's values over the session)
from adapters.trainings import own  # noqa: E402  (the trainings saved under a name)
from adapters.trainings import ftp  # noqa: E402  (the FTP estimated from the trainings)
from adapters.trainings import rowing  # noqa: E402  (plans and summaries of the rowing page)
from adapters.web import zipstream  # noqa: E402  (many files as one download)
from adapters import known_rowers  # noqa: E402  (what a found rower can do)
from adapters import maintenance  # noqa: E402  (maintenance reminders, Maintenance tab)
from adapters import backup  # noqa: E402  (backup file of everything saved, System tab)
from adapters import clock  # noqa: E402  (the time of the phone, for a Pi without internet)
from adapters import hotspot  # noqa: E402  (the Pi's own Wi-Fi, for a place without a known network)

SUPERVISOR_URL = os.environ.get("PIROWFLO_SUPERVISOR_URL", "http://127.0.0.1:9001/RPC2")
LIVE_FILE = os.environ.get("PIROWFLO_LIVE_FILE", "/tmp/pirowflo-live.json")
LIVE_MAX_AGE_S = 3
LIVE_CHECK_S = 0.1       # /api/live: how often to look for new values
LIVE_KEEPALIVE_S = 5     # /api/live: a sign of life this often, also to notice pages that are gone
LIVE_MAX_STREAMS = 8     # pages with pushed values at the same time; more pages still poll
RAW_FILE = os.environ.get("PIROWFLO_RAW_FILE", os.path.join(REPO_DIR, "rower-raw.csv"))  # adapters/ftms/sportstech.py
PROGRAM_LOG_FILE = os.path.join(REPO_DIR, "src", "pirowflo.log")  # see src/logging.conf

# Same program names as services/supervisord.conf.orig and the OLED screen (screen/settings.py)
INPUTS = {"s4": "pirowflo_S4_Monitor", "sr": "pirowflo_SR_SmartRow", "ftms": "pirowflo_FTMS_Rower",
          "fec": "pirowflo_ANT_Rower", "pmusb": "pirowflo_PM5_USB", "pmble": "pirowflo_PM5_Bluetooth"}
CHOICE_KEYS = {"s4": "S4MonitorOn", "sr": "SmartRowOn", "ftms": "FTMSOn", "fec": "AntRowerOn", "pmusb": "Pm5UsbOn",
               "pmble": "Pm5BluetoothOn"}          # in the screen's settings.ini
OUTPUT_SUFFIX = {("ble", "ant"): "Bluetooth_AntPlus", ("ble",): "Bluetooth_only", ("ant",): "AntPlus_only"}
UPDATE_PROGRAM = "update_PiRowFlo"
SHUTDOWN_PROGRAM = "shutdown_Raspberry_pi"
EMERGENCY_PROGRAM = "access_point_emergency"
CLOCK_PROGRAM = "clock_from_page"
NETWORK_CHECK_S = 10
PM5_USB_VENDOR = "17a4"  # Concept2 monitors
ANT_USB_VENDOR = "0fcf"  # Dynastream (Garmin) ANT+ USB sticks

STATIC_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
                ".js": "application/javascript; charset=utf-8", ".svg": "image/svg+xml",
                ".png": "image/png", ".ico": "image/x-icon", ".woff2": "font/woff2", ".txt": "text/plain; charset=utf-8"}


# --- PiRowFlo programs ---------------------------------------------------------------------

def program_name(interface, outputs):
    """Supervisor program for an input (INPUTS) and outputs (["ble"], ["ant"], both).
    An ANT+ rower ("fec") always goes out over Bluetooth only: it sends ANT+ to the watch itself."""
    if interface not in INPUTS:
        raise ValueError("unknown input: %r" % (interface,))
    if interface == "fec":
        outputs = ["ble"]
    key = tuple(o for o in ("ble", "ant") if o in outputs)
    if key not in OUTPUT_SUFFIX:
        raise ValueError("pick at least one output (ble, ant)")
    return INPUTS[interface] + "_" + OUTPUT_SUFFIX[key]


def parse_program(name):
    """(input, outputs) of a PiRowFlo program name, or (None, []) for another program."""
    for interface, prefix in INPUTS.items():
        if name.startswith(prefix + "_"):
            suffix = name[len(prefix) + 1:]
            for outputs, s in OUTPUT_SUFFIX.items():
                if s == suffix:
                    return interface, list(outputs)
    return None, []


def pick_last(processes):
    """The PiRowFlo program that stopped last (its log is kept until supervisord restarts),
    or None if none has run since then."""
    ours = [p for p in processes if parse_program(p["name"])[0] and p.get("stop")]
    return max(ours, key=lambda p: p["stop"], default=None)


def pick_active(processes):
    """The PiRowFlo program that is not stopped: running first, then failed. None if all stopped."""
    ours = [p for p in processes if parse_program(p["name"])[0]]
    for states in (("RUNNING", "STARTING", "STOPPING"), ("BACKOFF", "FATAL", "EXITED")):
        for p in ours:
            if p["statename"] in states:
                return p
    return None


class TimeoutTransport(xmlrpc.client.Transport):
    def __init__(self, timeout):
        super().__init__()
        self.timeout = timeout

    def make_connection(self, host):
        conn = super().make_connection(host)
        conn.timeout = self.timeout
        return conn


def supervisor(timeout=15):
    """A new XML-RPC proxy per call: ServerProxy objects are not safe to share between threads."""
    return xmlrpc.client.ServerProxy(SUPERVISOR_URL, transport=TimeoutTransport(timeout))


def stop_all(rpc):
    """Stop every running PiRowFlo program, so two never compete for the radios."""
    for p in rpc.supervisor.getAllProcessInfo():
        if parse_program(p["name"])[0] and p["statename"] in ("RUNNING", "STARTING", "BACKOFF"):
            try:
                rpc.supervisor.stopProcess(p["name"], True)
            except xmlrpc.client.Fault as e:
                if "NOT_RUNNING" not in e.faultString:
                    raise


def end_workout(rpc):
    """End the workout but keep PiRowFlo running: SIGUSR1 to the running program saves the
    session and tells the apps and the watch (adapters/workout.py)."""
    return signal_program(rpc, "USR1")


def rower_ready(rpc, live):
    """The user is ready: SIGUSR2 resets the rower to 0, the next pull starts the session
    (adapters/ready.py). Nothing for rowers that can't be reset (FTMS)."""
    rower = (live or {}).get("rower") or {}
    if rower.get("state") != "connected":
        raise ValueError("No rower is connected.")
    return signal_program(rpc, "USR2") if rower.get("ready") else None


def signal_program(rpc, name):
    for p in rpc.supervisor.getAllProcessInfo():
        if parse_program(p["name"])[0] and p["statename"] == "RUNNING":
            rpc.supervisor.signalProcess(p["name"], name)
            return p["name"]
    raise ValueError("PiRowFlo is not running.")


# --- the chosen set-up, shared with the OLED screen ----------------------------------------
# The screen keeps its choice in its settings.ini; the web page reads and writes the same
# lines, so both always offer the same input and outputs (each used to keep its own).
SCREEN_SETTINGS = os.path.join(REPO_DIR, "src", "adapters", "screen", "settings.ini")
CHOICE_SECTION = "PiRowFloSettings"


def read_choice(path=None):
    """{"input", "outputs"} from the screen's settings.ini, or None without a screen."""
    import configparser
    path = path or SCREEN_SETTINGS
    if not os.path.exists(path):
        return None
    c = configparser.ConfigParser()
    c.read(path)

    def on(key, default="0"):
        return c.get(CHOICE_SECTION, key, fallback=default).strip() == "1"
    interface = next((i for i, key in CHOICE_KEYS.items() if i != "s4" and on(key)), "s4")
    outputs = [o for o, key, d in (("ble", "BluetoothOn", "1"), ("ant", "AntplusOn", "0")) if on(key, d)]
    return {"input": interface, "outputs": outputs or ["ble"]}


def write_choice(interface, outputs, path=None):
    """Save the choice for the screen too. Nothing without a screen (no settings.ini)."""
    import configparser
    path = path or SCREEN_SETTINGS
    program_name(interface, outputs)  # checks the values
    if not os.path.exists(path):
        return
    c = configparser.ConfigParser()
    c.read(path)
    if not c.has_section(CHOICE_SECTION):
        c.add_section(CHOICE_SECTION)
    for key, value in [(key, interface == i) for i, key in CHOICE_KEYS.items()] + [
            ("BluetoothOn", "ble" in outputs), ("AntplusOn", "ant" in outputs)]:
        c.set(CHOICE_SECTION, key, str(int(value)))
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        c.write(f)
    os.replace(tmp, path)


SAVER_MINUTES = (1, 5, 10, 30, 0)         # 0 = never


def read_screen(path=None):
    """{"saver_minutes"} of the OLED screen, or None without one."""
    import configparser
    path = path or SCREEN_SETTINGS
    if not os.path.exists(path):
        return None
    c = configparser.ConfigParser()
    c.read(path)
    return {"saver_minutes": int(c.get(CHOICE_SECTION, "SaverMinutes", fallback="5"))}


def write_saver(minutes, path=None):
    """When the screensaver starts; the screen reads its settings.ini again when it changed."""
    import configparser
    path = path or SCREEN_SETTINGS
    if minutes not in SAVER_MINUTES or isinstance(minutes, bool):
        raise ValueError("the screensaver starts after 1, 5, 10 or 30 minutes, or never (0)")
    if not os.path.exists(path):
        raise ValueError("There is no small screen.")
    c = configparser.ConfigParser()
    c.read(path)
    if not c.has_section(CHOICE_SECTION):
        c.add_section(CHOICE_SECTION)
    c.set(CHOICE_SECTION, "SaverMinutes", str(minutes))
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        c.write(f)
    os.replace(tmp, path)


def start_program(interface, outputs):
    name = program_name(interface, outputs)
    try:
        write_choice(interface, outputs)
    except OSError as e:
        logger.warning("Could not save the choice for the screen: %s", e)
    rpc = supervisor()
    stop_all(rpc)
    try:
        rpc.supervisor.startProcess(name, False)  # don't wait: the page shows STARTING meanwhile
    except xmlrpc.client.Fault as e:
        if "ALREADY_STARTED" not in e.faultString:
            raise
    return name


def run_once(name):
    """Start a one-shot program (update, shutdown)."""
    try:
        supervisor().supervisor.startProcess(name, False)
    except xmlrpc.client.Fault as e:
        if "ALREADY_STARTED" not in e.faultString:
            raise


def rows_now():
    return ((read_live() or {}).get("workout") or {}).get("state") == "active"


def take_time(ms):
    """The time of the device that has the page open, for a Pi without internet. Never while somebody rows
    or during a scan, which ends at a time of the clock."""
    if rows_now() or scan_running():
        return False
    return clock.ask(ms, lambda: run_once(CLOCK_PROGRAM))


def watch_network(wait=time.sleep):
    """Starts the travel access point when there is no network for a while (adapters/hotspot.py)."""
    watch = hotspot.Watch()
    while True:
        wait(NETWORK_CHECK_S)
        try:
            if rows_now():
                continue                        # nothing changes while somebody rows
            if watch.due(time.monotonic(), get_ip()):
                run_once(EMERGENCY_PROGRAM)
        except Exception:
            logger.exception("Travel access point")


def log_time(line):
    """Epoch of a Python log line ("2026-12-12 17:21:47,101 - ..."), or None for other lines."""
    try:
        return time.mktime(time.strptime(line[:19], "%Y-%m-%d %H:%M:%S"))
    except ValueError:
        return None


def current_run(lines, since):
    """The lines written since the program started: supervisord keeps the earlier runs in the
    same log, which made it look as if the old runs were still going on."""
    if not since:
        return lines
    for i, line in enumerate(lines):
        t = log_time(line)
        if t is not None and t >= since - 2:
            return lines[i:]
    return []


def program_log(name, since=None, length=12000):
    """The end of a program's output (stdout and stderr) since it started, as text."""
    rpc = supervisor(timeout=5)
    parts = []
    for tail in (rpc.supervisor.tailProcessStdoutLog, rpc.supervisor.tailProcessStderrLog):
        try:
            text, _offset, _overflow = tail(name, 0, length)
            parts.append(text)
        except xmlrpc.client.Fault:
            pass
    lines = "".join(parts).splitlines()
    # Python log lines start with the time, so sorting merges the two streams in order
    if all(line[:4].isdigit() for line in lines if line):
        lines.sort()
    return "\n".join(current_run(lines, since)[-60:])


def file_tail(path, length=12000):
    """The end of a log file, from the start of a whole line."""
    try:
        with open(path, "rb") as f:
            size = f.seek(0, os.SEEK_END)
            f.seek(max(0, size - length))
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return ""
    return text.split("\n", 1)[1] if size > length and "\n" in text else text


RUN_START = re.compile(r" - __main__ - INFO - (inferface|interface) .* will be used for data input")


def last_run_lines(lines):
    """The lines of the last run in pirowflo.log (every run appends to it)."""
    starts = [i for i, line in enumerate(lines) if RUN_START.search(line)]
    return lines[starts[-1]:] if starts else lines


def log_view():
    """What the log card shows: the running program's log; once it stops, the log of the run
    that just ended (it used to go blank). After a reboot supervisord has no run any more, then
    the end of src/pirowflo.log, which every run appends to. A scan's lines come last."""
    name, last, text = None, False, ""
    try:
        procs = supervisor(timeout=5).supervisor.getAllProcessInfo()
        active = pick_active(procs)
        if not active:
            active, last = pick_last(procs), True
        if active:
            name = active["name"]
            text = program_log(name, active.get("start") or None)
    except (OSError, xmlrpc.client.Error) as e:
        text = "Could not read the log: %s" % e
    if not name:
        lines = last_run_lines(file_tail(PROGRAM_LOG_FILE, 30000).splitlines())
        if lines:
            last, text = True, "\n".join(lines[-60:])
    with _scan_lock:
        scan_log = [line for s in _scan.values() for line in s.get("log", [])]
    if scan_log and (last or not name):
        text = (text + "\n" if text else "") + "\n".join(sorted(scan_log)[-40:])
    return {"program": name, "last": last, "text": text, "raw": os.path.isfile(RAW_FILE)}


# --- System facts --------------------------------------------------------------------------

def read_text(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return None


def get_ip():
    # the second one: only the Pi's own access point is on (hotspot.py)
    for target in ("10.255.255.255", "10.42.0.2"):
        try:
            # No packet is sent: connecting a UDP socket only picks the outgoing interface.
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((target, 1))
                ip = s.getsockname()[0]
            if ip and not ip.startswith("127.") and ip != "0.0.0.0":
                return ip
        except OSError:
            pass
    return None


def cpu_temp_c():
    text = read_text("/sys/class/thermal/thermal_zone0/temp")
    try:
        return round(int(text) / 1000, 1)
    except (TypeError, ValueError):
        return None


def parse_os_release(text):
    """KEY=value lines of /etc/os-release, quotes removed."""
    info = {}
    for line in (text or "").splitlines():
        key, sep, value = line.partition("=")
        if sep:
            info[key.strip()] = value.strip().strip('"\'')
    return info


def os_name(os_release_text, rpi_issue_text=None):
    """Readable OS name, e.g. "Raspberry Pi OS 13 (trixie)".

    Raspberry Pi OS reports itself as Debian (64-bit) or Raspbian (32-bit) in
    /etc/os-release; /etc/rpi-issue only exists on Raspberry Pi OS images.
    """
    info = parse_os_release(os_release_text)
    if rpi_issue_text and info.get("ID") in ("debian", "raspbian"):
        name = "Raspberry Pi OS"
        if info.get("VERSION_ID"):
            name += " " + info["VERSION_ID"]
        if info.get("VERSION_CODENAME"):
            name += " (" + info["VERSION_CODENAME"] + ")"
        return name
    return info.get("PRETTY_NAME") or None


def os_bits(machine):
    if machine in ("aarch64", "arm64", "x86_64"):
        return "64-bit"
    if machine.startswith("arm") or machine in ("i386", "i686"):
        return "32-bit"
    return machine or None


def board_model():
    text = read_text("/proc/device-tree/model")
    return text.strip("\x00\n ") if text else None


def static_system_info():
    """Facts that only change with a reboot: read once when the web server starts."""
    uname = os.uname()
    name = os_name(read_text("/etc/os-release"), read_text("/etc/rpi-issue"))
    bits = os_bits(uname.machine)
    return {
        "model": board_model(),
        "os": (name + " · " + bits) if name and bits else (name or bits),
        "kernel": uname.release,
    }


STATIC_SYSTEM = static_system_info()


def uptime_s():
    text = read_text("/proc/uptime")
    try:
        return int(float(text.split()[0]))
    except (AttributeError, IndexError, ValueError):
        return None


def wifi_dbm():
    """Signal level of the first Wi-Fi interface, from /proc/net/wireless."""
    text = read_text("/proc/net/wireless") or ""
    for line in text.splitlines()[2:]:
        parts = line.split()
        if len(parts) > 3:
            try:
                return int(float(parts[3].rstrip(".")))
            except ValueError:
                pass
    return None


def ant_dongle_found():
    for path in glob.glob("/sys/bus/usb/devices/*/idVendor"):
        if (read_text(path) or "").strip() == ANT_USB_VENDOR:
            return True
    return False


def s4_usb_info():
    """The WaterRower S4 on USB, as the rower program finds it (a serial port whose name has "WR"
    in it): {"port", "product", "usb_id"}, or None.

    pyserial (which the rower program uses) is asked first, so the page agrees with it; the
    USB name can be in the product or in the interface string. Without pyserial: sysfs."""
    try:
        import serial.tools.list_ports
        for p in serial.tools.list_ports.comports():
            names = " ".join(str(x or "") for x in (p.description, p.product, p.interface))
            if "WR" in names:
                usb_id = "%04x:%04x" % (p.vid, p.pid) if p.vid is not None else None
                return {"port": p.device, "product": p.product or p.description, "usb_id": usb_id,
                        "serial": s4_serial(p.serial_number)}
        return None
    except ImportError:
        pass
    for path in sorted(glob.glob("/sys/class/tty/ttyACM*")):
        dev = os.path.join(path, "device")
        product = (read_text(os.path.join(dev, "..", "product")) or "").strip()
        interface = (read_text(os.path.join(dev, "interface")) or "").strip()
        if "WR" in product + " " + interface:
            vid = (read_text(os.path.join(dev, "..", "idVendor")) or "").strip()
            pid = (read_text(os.path.join(dev, "..", "idProduct")) or "").strip()
            return {"port": "/dev/" + os.path.basename(path), "product": product or interface,
                    "usb_id": vid + ":" + pid if vid else None,
                    "serial": s4_serial(read_text(os.path.join(dev, "..", "serial")))}
    return None


def s4_serial(value):
    """The S4's USB serial number as saved in devices.json ("USB" without a usable one)."""
    value = re.sub(r"[^A-Za-z0-9._-]", "", str(value or ""))[:40]
    return value or "USB"


def s4_usb():
    """The tty of a WaterRower S4 on USB, or None."""
    info = s4_usb_info()
    return info["port"] if info else None


def pm5_usb():
    """The name of a Concept2 monitor on USB, or None."""
    for path in glob.glob("/sys/bus/usb/devices/*/idVendor"):
        if (read_text(path) or "").strip().lower() == PM5_USB_VENDOR:
            product = read_text(os.path.join(os.path.dirname(path), "product")) or ""
            model = re.search(r"PM\d", product)
            return "Concept2 " + (model.group() if model else "monitor")
    return None


def bluetooth_adapters():
    """The Bluetooth radios, e.g. [{"name": "hci0", "usb": False}, {"name": "hci1", "usb": True}].

    Open connections also show up in /sys/class/bluetooth, as e.g. "hci0:64"; those are skipped.
    """
    radios = []
    for path in glob.glob("/sys/class/bluetooth/hci*"):
        name = os.path.basename(path)
        if re.fullmatch(r"hci\d+", name):
            radios.append({"name": name, "usb": "/usb" in os.path.realpath(path)})
    return sorted(radios, key=lambda r: int(r["name"][3:]))


def read_live(now=None):
    """The live data of the rower process, or None if missing or older than 3 s."""
    text = read_text(LIVE_FILE)
    if not text:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    now = time.time() if now is None else now
    if now - data.get("time", 0) > LIVE_MAX_AGE_S:
        return None
    return data


_live_streams = threading.BoundedSemaphore(LIVE_MAX_STREAMS)


def live_changes(wait=time.sleep, clock=time.monotonic):
    """The live values each time they change, as {"time", "values", "workout", "rower"}; None
    after LIVE_KEEPALIVE_S without a change. Never ends. The file is only read when it was rewritten."""
    seen = sent = None
    sent_at = clock()
    while True:
        try:
            st = os.stat(LIVE_FILE)
            version = (st.st_mtime_ns, st.st_ino)
        except OSError:
            version = None  # not running
        if version != seen:
            seen = version
            data = read_live() if version else None
            state = {k: data.get(k) for k in ("values", "workout", "rower")} if data else None
            if state and state != sent:
                sent, sent_at = state, clock()
                yield dict(state, time=data["time"])
        if clock() - sent_at >= LIVE_KEEPALIVE_S:
            sent_at = clock()
            yield None
        wait(LIVE_CHECK_S)


def git_version():
    try:
        out = subprocess.run(["git", "-C", REPO_DIR, "log", "-1", "--format=%h %cs"],
                             capture_output=True, text=True, timeout=5)
        branch = subprocess.run(["git", "-C", REPO_DIR, "rev-parse", "--abbrev-ref", "HEAD"],
                                capture_output=True, text=True, timeout=5)
        if out.returncode == 0:
            return (branch.stdout.strip() + " " + out.stdout.strip()).strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return None


VERSION = None


def status():
    program = {"name": None, "state": "STOPPED", "input": None, "outputs": [], "since": None,
               "description": ""}
    supervisor_ok = True
    s4 = s4_usb_info()
    try:
        active = pick_active(supervisor(timeout=3).supervisor.getAllProcessInfo())
        if active:
            interface, outputs = parse_program(active["name"])
            program.update(name=active["name"], state=active["statename"], input=interface,
                           outputs=outputs, since=active.get("start") or None,
                           description=active.get("description", ""))
    except (OSError, xmlrpc.client.Error) as e:
        supervisor_ok = False
        program["state"] = "NO SUPERVISOR"
        logger.debug("supervisor not reachable: %s", e)
    return {
        "time": time.time(),
        "clock": clock.source(),
        "supervisor": supervisor_ok,
        "program": program,
        "live": read_live(),
        "system": {
            "hostname": socket.gethostname(),
            "ip": get_ip(),
            "cpu_temp_c": cpu_temp_c(),
            "uptime_s": uptime_s(),
            "wifi_dbm": wifi_dbm(),
            "ant_dongle": ant_dongle_found(),
            "bluetooth_adapters": bluetooth_adapters(),
            "s4_usb": s4.get("port") if s4 else None,
            "s4": s4,
            "pm5_usb": pm5_usb(),
            "version": VERSION,
            **STATIC_SYSTEM,
        },
        "devices": devices.load(),
        "athletes": athletes.load(),
        "scan": scan_with_advice(),
        "choice": read_choice(),
        "screen": read_screen(),
        "hotspot": hotspot.view(),
        "dates": trainings.dates(),
        "trainer": trainings.trainer(),
        "figure": trainings.figure(),
        "maintenance": maintenance_summary(),
        "rower_models": known_rowers.models(),
        "on_usb": {k: known_rowers.about(k) for k in maintenance.CABLES},
        "update": update_progress.view(),
    }


def _nearby():
    """The rowers and sensors that a scan or the running program found: (id, kind, name)."""
    seen = (((read_live() or {}).get("connections") or {}).get("seen") or []) + (scan_status()["bt"].get("found") or [])
    ids = [(maintenance.rower_id(d.get("kind"), d.get("address"), d.get("name"), d.get("changing")), d.get("kind"), d.get("name")) for d in seen]
    return [x for x in ids if x[0]] + [(k, k, None) for k in maintenance.CABLES]


def maintenance_summary():
    """For every page: is the Maintenance tab on, the Connections page's note, and the rowers."""
    try:
        out, no = maintenance.summary(), maintenance.misfits(_nearby())
        for r in out["rowers"]:
            r["misfits"] = no.get(r["id"], [])
        return out
    except Exception as e:  # the page works without it
        logger.debug("maintenance: %s", e)
        return {"enabled": False, "note": True, "due": [], "current": None, "rowers": []}


# --- scans (Devices tab), only while PiRowFlo is stopped -----------------------------------

ACTIVE_STATES = ("RUNNING", "STARTING", "STOPPING", "BACKOFF")
_scan_lock = threading.Lock()
_scan = {"bt": {"state": "idle"}, "ant": {"state": "idle"}}
_scan_stop = {}      # what is scanned: (threading.Event that cancels it, its thread)


def scan_running():
    return any(s["state"] == "running" for s in _scan.values())


def scan_status():
    with _scan_lock:
        return {k: {f: x for f, x in v.items() if f != "log"} for k, v in _scan.items()}


def scan_with_advice():
    """The scans for the web page: with what is known about each rower that was found."""
    out = scan_status()
    if out["bt"].get("found"):
        out["bt"]["found"] = [dict(d, about=known_rowers.about(d["kind"], d.get("name"), d.get("changing")))
                              for d in out["bt"]["found"]]
    return out


class ScanLog(logging.Handler):
    """Collects the log lines of one scan, formatted like the rower program's lines."""

    def __init__(self):
        super().__init__(logging.INFO)
        self.lines = []
        self.setFormatter(logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s"))

    def emit(self, record):
        self.lines.append(self.format(record))


def start_scan(what, scanners=None):
    """Start a rower ("bt") or heart rate strap ("ant", over Bluetooth too) scan in the background."""
    if what not in _scan:
        raise ValueError("unknown scan: %r" % (what,))
    try:
        active = pick_active(supervisor(timeout=3).supervisor.getAllProcessInfo())
    except (OSError, xmlrpc.client.Error):
        active = None  # no supervisor: nothing of ours can be running
    if active and active["statename"] in ACTIVE_STATES:
        raise ValueError("Stop PiRowFlo first: it uses the Bluetooth radio and the ANT+ stick.")
    stop = threading.Event()

    def heard(found):                 # shown while the scan still runs
        with _scan_lock:
            _scan[what] = dict(_scan[what], found=found)

    if scanners is None:
        from adapters import scan
        scanners = {"bt": lambda: scan.scan_bluetooth(stop=stop, heard=heard),
                    "ant": lambda: scan.scan_straps(stop=stop, heard=heard)}
    with _scan_lock:
        if scan_running():
            raise ValueError("A scan is already running.")
        _scan[what] = {"state": "running", "started": time.time(), "seconds": 30}

    def run():
        # keep the scan's log lines for the log card (they also go to journalctl -u pirowflo-web)
        lines = ScanLog()
        logging.getLogger("adapters.scan").addHandler(lines)
        try:
            found = scanners[what]()
            result = {"state": "done", "found": found}
            if stop.is_set():         # what it found stays, but it can't say what is not there
                result = dict(result, cancelled=True) if found else {"state": "idle"}
        except Exception as e:  # shown on the page
            logging.getLogger("adapters.scan").warning("Scan %s failed: %s", what, e)
            result = {"state": "error", "error": str(e) or e.__class__.__name__}
        finally:
            logging.getLogger("adapters.scan").removeHandler(lines)
        result["log"] = lines.lines[-60:]
        result["time"] = time.time()
        with _scan_lock:
            _scan[what] = result

    thread = threading.Thread(target=run, name="scan-" + what, daemon=True)
    _scan_stop[what] = (stop, thread)
    thread.start()


def cancel_scan(what):
    """Stop a running scan, and wait a moment until its radio is free again."""
    if what not in _scan:
        raise ValueError("unknown scan: %r" % (what,))
    with _scan_lock:
        if _scan[what]["state"] != "running":
            return                    # it has just finished by itself
        _scan[what] = dict(_scan[what], stopping=True)
        stop, thread = _scan_stop[what]
    stop.set()
    thread.join(4)


def check_restore():
    """A restore only runs while PiRowFlo is stopped: the rower program works with the same files."""
    try:
        active = pick_active(supervisor(timeout=3).supervisor.getAllProcessInfo())
    except (OSError, xmlrpc.client.Error):
        active = None  # no supervisor: nothing of ours can be running
    if active and active["statename"] in ACTIVE_STATES:
        raise ValueError("Stop the connection first, then restore the backup.")


def check_reset():
    """A full reset can't be undone, so it also needs an answer from supervisord."""
    if scan_running():
        raise ValueError("Wait for the scan to finish.")
    try:
        active = pick_active(supervisor(timeout=10).supervisor.getAllProcessInfo())
    except (OSError, xmlrpc.client.Error):
        raise ValueError("Could not check that the connection is stopped. Nothing was deleted, try again.")
    if active and active["statename"] in ACTIVE_STATES:
        raise ValueError("Stop the connection first, then reset.")


def full_reset():
    """Delete all trainings and settings (System tab), and what this program remembers of them."""
    backup.reset(check_reset)
    with _scan_lock:
        for what in _scan:
            _scan[what] = {"state": "idle"}


def _match(changing):
    """How a rower from the web page's lists is saved: by name when its address changes."""
    if changing is None or changing == "":
        return None  # not said: devices.add guesses from the address
    return "name" if changing in (True, "true", 1, "1") else "address"


def devices_action(action, body):
    """Change the saved devices (POST /api/devices/<action>); returns the new store."""
    if action == "choose":
        return devices.choose(body.get("which"), body.get("id"))
    if action == "save":
        return devices.add_chosen(body.get("kind"), body.get("address"), body.get("ant_number"), body.get("name"),
                                  match=_match(body.get("changing")))
    if action == "rename":
        return devices.rename(body.get("id"), body.get("nick"))
    if action == "remove":
        return devices.remove(body.get("id"))
    if action.startswith("rower"):
        return rower_action(action, body)
    if action == "hr_source":
        return devices.set_hr_source(body.get("source"))
    raise ValueError("unknown action: %r" % (action,))


def put_on_rower(rid, x):
    """Put a sensor on a rower: one that is known (sensor), one that a scan found (it is saved first), or one
    that wasn't found (hand). Returns its id."""
    kind, key, name = x["kind"], x.get("sensor"), x.get("name")
    if (known_rowers.find(kind, name) or {}).get("later"):
        raise ValueError("PiRowFlo can't use %s yet." % name)
    if x.get("hand") is True or not key and kind in maintenance.CABLES:
        key = maintenance.hand_id(kind, rid)
    elif not key:
        store = devices.add(kind, x.get("address"), None, name, match=_match(x.get("changing")))
        d = devices.saved_as(store, kind, x.get("address"), name)
        key, name = devices.rower_key(d), d["nick"]
    maintenance.add_sensor(key, name, rid)
    return key


def rower_action(action, body):
    """The rowers on the Devices page: a new one, a sensor (device) on it or off it, its name, whether it counts in Progress, Maintenance, and remove it."""
    rid, on = body.get("rower"), body.get("on") is True
    known = {r["id"]: r for r in maintenance.summary()["rowers"]}
    if rid is not None and rid not in known:
        raise ValueError("rower not found")
    if action == "rower_new":
        sensors = body.get("sensors") or []
        if not isinstance(sensors, list) or any(not isinstance(x, dict) or x.get("kind") not in devices.ROWERS for x in sensors):
            raise ValueError("bad sensors")
        known = body.get("known") or None
        if known and not known_rowers.find("model", known):
            raise ValueError("unknown model")
        rid = maintenance.add_rower(body.get("name"), known=known, place=body.get("place"))
        for x in sensors:
            put_on_rower(rid, x)
        return devices.load()
    if rid is None:
        raise ValueError("rower not found")
    ids = [x["id"] for x in known[rid]["sensors"]]
    if action == "rower_add":
        if body.get("kind") not in devices.ROWERS:
            raise ValueError("not a rower")
        new = body.get("sensor") or maintenance.rower_id(body["kind"], body.get("address"), body.get("name"), {"name": True, "address": False}.get(_match(body.get("changing"))))
        if (body["kind"] not in known[rid]["takes"]["hand"] if body.get("hand") is True else
                new in maintenance.misfits([] if body.get("sensor") else [(new, body["kind"], body.get("name"))])[rid]):
            raise ValueError("That doesn't fit %s." % known[rid]["name"])
        key = put_on_rower(rid, body)
        maintenance.pick_sensor(key)          # a second one of its kind is used from now on
        if [x for x in ids if x != key]:       # like the rest of that rower
            devices.set_apart([key], bool(devices.apart() & set(ids) - {key}))
    elif action == "rower_drop":
        if body.get("sensor") not in ids:
            raise ValueError("sensor not found")
        devices.drop([body["sensor"]])
        if body["sensor"] in maintenance.load()["rowers"]:
            maintenance.remove(body["sensor"])
    elif action == "rower_pick":
        if body.get("sensor") not in ids:
            raise ValueError("sensor not found")
        maintenance.pick_sensor(body["sensor"])
    elif action == "rower_name":
        alone = [d for d in devices.load()["saved"] if devices.rower_key(d) in ids and d["nick"] == known[rid]["name"]]
        maintenance.set_rower(rid, {"name": body.get("name")})
        for d in alone:                   # a rower that has its device's name
            devices.rename(d["id"], body.get("name"))
    elif action == "rower_place":
        maintenance.set_rower(rid, {"place": body.get("place")})
    elif action == "rower_water":
        maintenance.set_water(rid, body.get("litres"))
    elif action == "rower_apart":
        devices.set_apart(ids, on)
    elif action == "rower_maint":
        maintenance.set_maint(rid, on)
    elif action == "rower_remove":
        maintenance.remove(rid)
        devices.drop(ids)
    return devices.load()


DEVICE_ACTIONS = ("rower_new", "rower_add", "rower_drop", "rower_pick", "rower_name", "rower_place", "rower_water", "rower_apart", "rower_maint", "rower_remove", "choose", "save", "rename", "remove", "hr_source")


def maintenance_action(action, body):
    """Change the maintenance settings (POST /api/maintenance/<action>); returns the new view."""
    rid = body.get("rower")
    if action == "settings":
        maintenance.set_note(body.get("note"))
    elif action == "select":
        maintenance.select(rid)
    elif action == "rower":
        fields = {k: body[k] for k in ("type", "model", "name", "water_l", "dyed", "start_km") if k in body}
        maintenance.set_rower(rid, fields)
    elif action == "reset_odometer":
        maintenance.reset_odometer(rid)
    elif action == "check":
        maintenance.set_check(rid, body.get("check"), body.get("on"), body.get("km"), body.get("months"),
                              body.get("weeks"))
    elif action == "done":
        maintenance.done(rid, body.get("check"), body.get("at"), body.get("m"))
    elif action == "change_done":
        maintenance.change_done(rid, body.get("check"), body.get("was"), body.get("at"), body.get("m"))
    elif action == "remove_done":
        maintenance.remove_done(rid, body.get("check"), body.get("was"))
    elif action == "water":
        maintenance.water_change(rid, body.get("at"), body.get("water_l"), body.get("dyed"))
    elif action == "change_water":
        maintenance.change_water(rid, body.get("was"), body.get("at", ""))
    elif action == "remove_water":
        maintenance.change_water(rid, body.get("was"), None)
    else:
        raise ValueError("unknown action: %r" % (action,))
    return maintenance_view()


def maintenance_view():
    """The Maintenance tab; saved rowers of the kind chosen on the Connections page come first."""
    try:
        kind = (read_choice() or {}).get("input")
    except Exception:
        kind = None
    return maintenance.view(prefer_kind=kind)


MAINTENANCE_ACTIONS = ("settings", "select", "rower", "reset_odometer", "check", "done", "change_done",
                       "remove_done", "water", "change_water", "remove_water")


def athletes_action(action, body):
    if action == "add":
        return athletes.add(body)
    if action == "update":
        return athletes.update(body.get("id"), body)
    if action == "remove":
        return athletes.remove(body.get("id"))
    if action == "current":
        return athletes.set_current(body.get("id"))
    if action == "ftp":
        return athletes.set_ftp(body.get("id"), body.get("ftp"))
    raise ValueError("unknown action: %r" % (action,))


ATHLETE_ACTIONS = ("add", "update", "remove", "current", "ftp")


# --- the rowing page (static/rowing.js) ----------------------------------------------------

def rowing_data(training=None):
    """The athlete picked on the page, or the one who rowed a training (by its id), with
    zones and all their sessions; "newest" is the last session of anyone."""
    store, rows = athletes.load(), trainings.rows()
    who = next((r["athlete"] for r in rows if r["id"] == training), store["current"])
    athlete = athletes.get(store, who) or dict(athletes.GUEST)
    newest = max(rows, key=lambda r: r["start"], default=None)
    mine = rowing.history(rows, athlete)
    return {"athlete": athlete, "ftp": ftp.view(mine, athlete, time.time()), "trainer": trainings.trainer(), "figure": trainings.figure(), "hr_highs": athletes.hr_zone_highs(athlete),
            "rows": mine, "own": own.load()["trainings"],
            "newest": newest and {"id": newest["id"], "start": newest["start"]}}


def connected_apart():
    """Whether the rower that is connected now is kept out of Progress: then there are no records to beat."""
    i = ((read_live() or {}).get("connections") or {}).get("input") or {}
    if i.get("state") != "connected":
        return False
    return any(d.get("apart") and d["kind"] == i.get("kind") and (d["kind"] == "s4" or devices.matches(d, i.get("address"), i.get("name")))
               for d in devices.load()["saved"])


def rowing_menu():
    """For the small screen: the athletes, the training rowed last and the records of the current one."""
    store = athletes.load()
    who = athletes.get(store, store["current"]) or dict(athletes.GUEST)
    rows = [r for r in trainings.rows() if r["athlete"] == who["id"]]
    last = max(rows, key=lambda r: r["start"], default=None)
    if last:
        parts = ((trainings.load(last["id"]) or {}).get("rowing") or {}).get("parts") or [["work"]]
        last = rowing.plan_of(last, parts[0][0])
    rows = [] if connected_apart() else [r for r in rows if not r["apart"]]
    kinds = {(r["type"], r["target"]) for r in rows if r["done"] and r["type"] in ("distance", "time") and r["target"]}
    return {"athlete": who["id"], "last": last, "clock": trainings.dates()["clock"],
            "athletes": [{"id": a["id"], "name": a["name"]} for a in [athletes.GUEST] + store["athletes"]],
            "records": {"%s:%d" % (kind, target): rowing.best(rows, kind, target) for kind, target in kinds}}


def rowing_start(body):
    """Keep the plan for the next session, ending a running one first. Only with a connected rower."""
    rowing.clean_plan(body)
    live = read_live()
    if not live or ((live.get("connections") or {}).get("input") or {}).get("state") != "connected":
        raise ValueError("No rower is connected.")
    if (live.get("workout") or {}).get("state") == "active":
        end_workout(supervisor())
    plan = rowing.save_plan(body)
    if live.get("rower"):
        rower_ready(supervisor(), live)
    return plan


OWN_ACTIONS = ("save", "rename", "delete")


def own_action(action, body):
    """Change the own trainings (POST /api/rowing/own/<action>); returns the new list, and with
    save the id of that one."""
    if action == "save":
        data, tid = own.keep(body)
        return {"own": data["trainings"], "id": tid}
    data = own.rename(body.get("id"), body.get("name")) if action == "rename" else own.delete(body.get("id"))
    return {"own": data["trainings"]}


def training_data(tid):
    """One saved training as its page shows it, or None."""
    data = athletes.with_weight(trainings.load(tid))
    if not data:
        return data
    who = athletes.get(athletes.load(), (data.get("athlete") or {}).get("id") or "guest")
    row = rowing.row(data)
    value, why = rowing.vo2max_of(row, who)
    if row["rower"] in devices.apart():
        value, why = None, "This rower is kept out of Progress"
    return dict(trainings.shown(data), rowing_fit=trainings.has_rowing_fit(tid), vo2max=value, vo2max_why=why, vo2max_sex=value and who["sex"],
                name=row.get("name"), about=row.get("about"), rowed_on=trainings.rowed_on(data, trainings.rower_names()))


MANY = 20        # trainings in one answer, at most


# --- HTTP ----------------------------------------------------------------------------------

class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "PiRowFlo"

    def log_message(self, fmt, *args):
        logger.debug("%s " + fmt, self.address_string(), *args)

    def send_json(self, data, code=200):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_static(self, name):
        path = os.path.realpath(os.path.join(STATIC_DIR, name))
        ext = os.path.splitext(path)[1]
        if not path.startswith(STATIC_DIR + os.sep) or ext not in STATIC_TYPES or not os.path.isfile(path):
            self.send_error(404)
            return
        with open(path, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", STATIC_TYPES[ext])
        # fonts never change; everything else is asked for again after an update
        self.send_header("Cache-Control", "max-age=31536000" if ext == ".woff2" else "no-cache")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_raw(self):
        """What the rower sent, byte by byte (only rowers with the Sportstech protocol), the older part first."""
        body = b""
        for path in (RAW_FILE + ".1", RAW_FILE):
            if os.path.isfile(path):
                with open(path, "rb") as f:
                    body += f.read()
        if not body:
            self.send_json({"error": "nothing recorded yet"}, 404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/csv")
        self.send_header("Content-Disposition", 'attachment; filename="rower-raw.csv"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_fit(self, tid, strokes=False):
        """The training's FIT file; strokes: the one with a record per stroke."""
        body = trainings.fit_file(tid, strokes)
        if not body:
            self.send_json({"error": "not found"}, 404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/vnd.ant.fit")
        self.send_header("Content-Disposition", 'attachment; filename="%s"' % trainings.fit_name(tid, strokes))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_export(self):
        """The FIT files of a week, a month or all trainings, or one kind of them, as one ZIP (Trainings tab)."""
        query = {k: v[0] for k, v in urllib.parse.parse_qs(self.path.partition("?")[2]).items()}
        strokes = query.get("kind") == "rowing"
        try:
            start, end = (float(query[k]) if k in query else None for k in ("from", "to"))
        except ValueError:
            self.send_json({"error": "from and to are times in seconds"}, 400)
            return
        period = query.get("period", "")            # only for the name of the file
        name = "pirowflo-%s%s.zip" % (period if re.fullmatch(r"[0-9a-z-]{1,40}", period) else "trainings", "-rowing" if strokes else "")
        known = [a["id"] for a in athletes.load()["athletes"]]
        files = trainings.export(start, end, query.get("athlete"), strokes, query.get("what"), known)
        first = next(files, None)
        if first is None:
            self.send_json({"error": "no training with this file"}, 404)
            return
        try:
            zipstream.send(self, name, itertools.chain([first], files))
        except OSError as e:
            logger.info("The download of the trainings was broken off: %s", e)

    def send_live(self):
        """Push the live values to the page as they change, until the page goes away."""
        if not _live_streams.acquire(blocking=False):
            self.send_json({"error": "too many pages open"}, 503)
            return
        try:
            # send each value at once, and give up on a phone that left the Wi-Fi after 15 s
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            if hasattr(socket, "TCP_USER_TIMEOUT"):
                self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_USER_TIMEOUT, 15000)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            for data in live_changes():
                self.wfile.write(b"data: %s\n\n" % json.dumps(data).encode() if data else b":\n\n")
        except OSError:
            pass  # the page was closed
        finally:
            _live_streams.release()

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/":
            self.send_static("index.html")
        elif path == "/rowing":
            self.send_static("index.html")
        elif path == "/api/rowing/menu":
            self.send_json(rowing_menu())
        elif path == "/api/rowing":
            query = urllib.parse.parse_qs(self.path.partition("?")[2])
            self.send_json(rowing_data(query.get("training", [None])[0]))
        elif path == "/api/status":
            self.send_json(status())
        elif path == "/api/live":
            self.send_live()
        elif path == "/api/log":
            self.send_json(log_view())
        elif path == "/api/rower-raw":
            self.send_raw()
        elif path == "/api/trainings":
            self.send_json(trainings.listing())
        elif path == "/api/trainings/export":
            self.send_export()
        elif path == "/api/trainings/some":            # fetched ahead by the Trainings page
            query = urllib.parse.parse_qs(self.path.partition("?")[2])
            found = [training_data(tid) for tid in query.get("ids", [""])[0].split(",")[:MANY]]
            self.send_json({"trainings": [t for t in found if t]})
        elif path == "/api/trainer":                   # the easy strokes of who rows now, for the tips while rowing
            who = athletes.load()
            low = trainer.shortest(athletes.get(who, who["current"]))
            self.send_json({"easy": trainer.easy(who["current"], least=low["len"]), "shortest": low})
        elif path == "/api/backup":
            self.send_json(backup.info())
        elif path == "/api/backup/file":
            try:
                with backup.downloading():
                    zipstream.send(self, backup.filename(), backup.entries(VERSION))
            except ValueError as e:
                self.send_json({"error": str(e)}, 409)
            except OSError as e:
                logger.info("The backup download was broken off: %s", e)
        elif path == "/api/maintenance":
            self.send_json(maintenance_view())
        elif path == "/api/maintenance/metres":         # the odometer on a day, for a changed date
            query = {k: v[0] for k, v in urllib.parse.parse_qs(self.path.partition("?")[2]).items()}
            try:
                self.send_json({"m": maintenance.metres_on(query.get("rower"), query.get("at"))})
            except ValueError as e:
                self.send_json({"error": str(e)}, 400)
        elif path.startswith("/api/trainings/"):
            tid = path[len("/api/trainings/"):]
            if tid.endswith(".rowing.fit"):
                self.send_fit(tid[:-len(".rowing.fit")], strokes=True)
                return
            if tid.endswith(".fit"):
                self.send_fit(tid[:-4])
                return
            if tid.endswith("/graphs"):
                data = graphs.lines(trainings.records(tid[:-len("/graphs")]))
                self.send_json(data or {"error": "its seconds were not saved"}, 200 if data else 404)
                return
            if tid.endswith("/trainer"):
                data = trainer.analyze(tid[:-len("/trainer")], athlete=lambda who: athletes.get(athletes.load(), who))
                self.send_json(data or {"error": "no force curves"}, 200 if data else 404)
                return
            data = training_data(tid)
            self.send_json(data or {"error": "not found"}, 200 if data else 404)
        else:
            self.send_static(path.lstrip("/"))

    def receive_backup(self):
        """The backup file as the body, as it is: it can be several GB, so it never is in memory."""
        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            length = 0
        try:
            check_restore()
            self.connection.settimeout(60)             # a tablet that left the Wi-Fi
            self.send_json({"ok": True, "found": backup.receive(self.rfile, length)})
        except (ValueError, OSError) as e:
            self.close_connection = True
            self.send_json({"error": str(e)}, 400)
            self.drop_body()

    def drop_body(self):
        """Read what the browser still sends for a moment, or it never sees the answer."""
        try:
            self.wfile.flush()
            self.connection.shutdown(socket.SHUT_WR)
            self.connection.settimeout(2)
            until = time.monotonic() + 30
            while time.monotonic() < until and self.rfile.read1(65536):
                pass
        except OSError:
            pass

    def do_POST(self):
        # another site can't send this type without asking first either, see below
        if self.path == "/api/backup/upload" and self.headers.get("Content-Type") == "application/zip":
            self.receive_backup()
            return
        # Only JSON bodies: a browser can't send one from another site without asking first,
        # so a web page elsewhere can't start or shut down the Pi behind the user's back.
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            self.send_json({"error": "JSON body required"}, 415)
            return
        try:
            length = min(int(self.headers.get("Content-Length", 0)), 20000)
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            self.send_json({"error": "bad JSON"}, 400)
            return
        try:
            if self.path == "/api/start":
                if scan_running():
                    raise ValueError("Wait for the scan to finish.")
                if backup.busy():
                    raise ValueError("Wait for the restore or reset to finish.")
                name = start_program(body.get("input"), body.get("outputs") or [])
                self.send_json({"ok": True, "program": name})
            elif self.path == "/api/choice":
                write_choice(body.get("input"), body.get("outputs") or [])
                self.send_json({"ok": True, "choice": read_choice()})
            elif self.path == "/api/stop":
                stop_all(supervisor())
                self.send_json({"ok": True})
            elif self.path == "/api/end-workout":
                self.send_json({"ok": True, "program": end_workout(supervisor())})
            elif self.path == "/api/ready":
                self.send_json({"ok": True, "program": rower_ready(supervisor(), read_live())})
            elif self.path == "/api/rowing/start":
                self.send_json({"ok": True, "plan": rowing_start(body)})
            elif self.path == "/api/rowing/progress":
                self.send_json({"ok": rowing.progress(body)})
            elif self.path == "/api/rowing/cancel":
                rowing.forget_plan()
                self.send_json({"ok": True})
            elif self.path.startswith("/api/rowing/own/"):
                action = self.path[len("/api/rowing/own/"):]
                if action not in OWN_ACTIONS:
                    self.send_json({"error": "not found"}, 404)
                    return
                try:
                    done = own_action(action, body)
                except OSError as e:
                    self.send_json({"error": "could not save the training: %s" % e}, 500)
                    return
                self.send_json(dict(done, ok=True))
            elif self.path == "/api/backup/restore":
                check_restore()
                backup.start_restore(body.get("key"), body.get("settings"))
                self.send_json({"ok": True})
            elif self.path == "/api/backup/cancel":
                backup.cancel(body.get("key"))
                self.send_json({"ok": True})
            elif self.path == "/api/reset":
                if body.get("confirm") is not True:
                    raise ValueError("A reset has to be confirmed.")
                try:
                    full_reset()
                except OSError as e:
                    self.send_json({"error": "not everything could be deleted: %s" % e}, 500)
                    return
                self.send_json({"ok": True})
            elif self.path in ("/api/update", "/api/shutdown") and backup.busy():
                raise ValueError("Wait for the restore or reset to finish.")
            elif self.path == "/api/update":
                run_once(UPDATE_PROGRAM)
                self.send_json({"ok": True})
            elif self.path == "/api/shutdown":
                stop_all(supervisor())
                run_once(SHUTDOWN_PROGRAM)
                self.send_json({"ok": True})
            elif self.path == "/api/scan":
                start_scan(body.get("what"))
                self.send_json({"ok": True, "scan": scan_with_advice()})
            elif self.path == "/api/scan/cancel":
                cancel_scan(body.get("what"))
                self.send_json({"ok": True, "scan": scan_with_advice()})
            elif self.path == "/api/trainings/delete":
                try:
                    trainings.delete(body.get("id"))
                except OSError as e:
                    self.send_json({"error": "could not delete the training: %s" % e}, 500)
                    return
                self.send_json({"ok": True})
            elif self.path == "/api/trainings/protect":
                trainings.set_protect(body.get("on"))
                self.send_json({"ok": True, "protect": trainings.protect()})
            elif self.path == "/api/screen":
                write_saver(body.get("saver_minutes"))
                self.send_json({"ok": True, "screen": read_screen()})
            elif self.path == "/api/hotspot":
                hotspot.set_config(body)
                self.send_json({"ok": True, "hotspot": hotspot.view()})
            elif self.path == "/api/clock":
                self.send_json({"ok": True, "taken": take_time(body.get("time"))})
            elif self.path == "/api/hotspot/password":      # only when asked for, not in every status
                self.send_json({"ok": True, "password": hotspot.load_config()["password"]})
            elif self.path == "/api/trainer":
                if "figure" in body:
                    trainings.set_figure(body["figure"])
                else:
                    trainings.set_trainer(body.get("mode"))
                self.send_json({"ok": True, "trainer": trainings.trainer(), "figure": trainings.figure()})
            elif self.path == "/api/dates":
                trainings.set_dates(body.get("clock"), body.get("dates"))
                self.send_json({"ok": True, "dates": trainings.dates()})
            elif self.path == "/api/trainings/reset-totals":
                try:
                    totals = trainings.reset_totals(athlete=body.get("athlete") or None)
                except OSError as e:
                    self.send_json({"error": "could not reset the totals: %s" % e}, 500)
                    return
                self.send_json({"ok": True, "totals": totals})
            elif self.path.startswith("/api/maintenance/"):
                action = self.path[len("/api/maintenance/"):]
                if action not in MAINTENANCE_ACTIONS:
                    self.send_json({"error": "not found"}, 404)
                    return
                try:
                    view = maintenance_action(action, body)
                except OSError as e:
                    self.send_json({"error": "could not save: %s" % e}, 500)
                    return
                self.send_json({"ok": True, "maintenance": view})
            elif self.path.startswith("/api/athletes/"):
                action = self.path[len("/api/athletes/"):]
                if action not in ATHLETE_ACTIONS:
                    self.send_json({"error": "not found"}, 404)
                    return
                try:
                    store = athletes_action(action, body)
                except OSError as e:
                    self.send_json({"error": "could not save the athletes: %s" % e}, 500)
                    return
                self.send_json({"ok": True, "athletes": store})
            elif self.path.startswith("/api/devices/"):
                action = self.path[len("/api/devices/"):]
                if action not in DEVICE_ACTIONS:
                    self.send_json({"error": "not found"}, 404)
                    return
                try:
                    store = devices_action(action, body)
                except OSError as e:
                    self.send_json({"error": "could not save the devices: %s" % e}, 500)
                    return
                self.send_json({"ok": True, "devices": store, "maintenance": maintenance_summary()})
            else:
                self.send_json({"error": "not found"}, 404)
        except (ValueError, TypeError) as e:
            self.send_json({"error": str(e)}, 400)
        except xmlrpc.client.Fault as e:
            self.send_json({"error": "supervisor: " + e.faultString}, 502)
        except (OSError, xmlrpc.client.Error) as e:
            self.send_json({"error": "supervisor not reachable: %s" % e}, 503)


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    global VERSION
    parser = argparse.ArgumentParser(description="PiRowFlo web interface")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PIROWFLO_WEB_PORT", 80)))
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO,
                        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
    VERSION = git_version()
    backup.clean_up()
    threading.Thread(target=recorder.recover, name="Recover", daemon=True).start()
    threading.Thread(target=trainings.bring_up_to_date, name="Trainings up to date", daemon=True).start()
    threading.Thread(target=trainer.get_ready, name="Trainer", daemon=True).start()
    threading.Thread(target=watch_network, name="Network", daemon=True).start()
    server = Server((args.host, args.port), Handler)
    logger.info("PiRowFlo web interface on http://%s:%d", args.host, args.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
