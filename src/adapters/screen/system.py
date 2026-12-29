"""What the screen shows about the system: IP address, PiRowFlo program state and live data.

Everything is polled in a background thread, so a slow command never freezes the screen, and
the IP is read again every few seconds (it used to be read once at boot, often before Wi-Fi
was up, and then never again).
"""

import json
import logging
import os
import socket
import subprocess
import threading
import time
import xmlrpc.client

logger = logging.getLogger(__name__)

LIVE_FILE = "/tmp/pirowflo-live.json"
LIVE_MAX_AGE_S = 3
IP_INTERVAL_S = 5
SUPERVISOR_INTERVAL_S = 2
SUPERVISOR_URL = os.environ.get("PIROWFLO_SUPERVISOR_URL", "http://127.0.0.1:9001/RPC2")
# Supervisor XML-RPC can time out while a set-up switches (a Pi Zero is busy loading the new one):
# keep showing the last state that long instead of flashing "NO SERVICE".
SUPERVISOR_GRACE_S = 15


def get_ip():
    """The Pi's IPv4 address on the local network, or None without a network."""
    try:
        # No packet is sent: connecting a UDP socket only picks the outgoing interface.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
        if ip and not ip.startswith("127.") and ip != "0.0.0.0":
            return ip
    except OSError:
        pass
    try:
        out = subprocess.run(["hostname", "-I"], capture_output=True, text=True, timeout=3).stdout
        return next((a for a in out.split() if "." in a and not a.startswith("127.")), None)
    except (OSError, subprocess.SubprocessError):
        return None


def parse_supervisor_status(text):
    """(program, state) of the PiRowFlo program that is not stopped, else (None, "STOPPED").

    supervisorctl status prints e.g.
    "pirowflo_FTMS_Rower_AntPlus_only   RUNNING   pid 812, uptime 0:03:11".
    """
    found = None
    seen_any = False
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 2 or not parts[0].startswith("pirowflo_"):
            continue
        seen_any = True
        name, state = parts[0], parts[1]
        if state in ("RUNNING", "STARTING", "STOPPING"):
            return name, state
        if state in ("BACKOFF", "FATAL") and found is None:
            found = (name, state)
    if found:
        return found
    if not seen_any:
        return None, "NO SUPERVISOR"
    return None, "STOPPED"


def parse_supervisor_processes(processes):
    """The active PiRowFlo process and state returned by Supervisor's XML-RPC API."""
    found = None
    seen_any = False
    for process in processes:
        name, state = process.get("name"), process.get("statename")
        if not name or not name.startswith("pirowflo_"):
            continue
        seen_any = True
        if state in ("RUNNING", "STARTING", "STOPPING"):
            return name, state
        if state in ("BACKOFF", "FATAL") and found is None:
            found = (name, state)
    if found:
        return found
    if not seen_any:
        return None, "NO SUPERVISOR"
    return None, "STOPPED"


class TimeoutTransport(xmlrpc.client.Transport):
    def __init__(self, timeout):
        super().__init__()
        self.timeout = timeout

    def make_connection(self, host):
        connection = super().make_connection(host)
        connection.timeout = self.timeout
        return connection


def supervisor(timeout=10):
    """A new XML-RPC proxy per call: ServerProxy objects are not safe to share between threads."""
    return xmlrpc.client.ServerProxy(SUPERVISOR_URL, transport=TimeoutTransport(timeout))


def read_live(path=LIVE_FILE, now=None):
    """The live data the rower program writes, or None if it is missing or older than 3 s."""
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    now = time.time() if now is None else now
    if now - data.get("time", 0) > LIVE_MAX_AGE_S:
        return None
    return data


class SystemStatus(threading.Thread):

    def __init__(self):
        super().__init__(name="SystemStatus", daemon=True)
        self.ip = None
        self.program = None
        self.state = "STOPPED"
        self.live = None
        self.wake = threading.Event()
        self.last_ok = 0

    def refresh_supervisor(self):
        try:
            processes = supervisor(timeout=10).supervisor.getAllProcessInfo()
            program, state = parse_supervisor_processes(processes)
            if state == "NO SUPERVISOR" and time.time() - self.last_ok < SUPERVISOR_GRACE_S:
                return  # no answer this time: keep the last state for a moment
            self.program, self.state = program, state
            if state != "NO SUPERVISOR":
                self.last_ok = time.time()
        except (OSError, xmlrpc.client.Error) as e:
            if time.time() - self.last_ok < SUPERVISOR_GRACE_S:
                return
            if self.state != "NO SUPERVISOR":
                logger.warning("Supervisor status failed: %s", e)
            self.program, self.state = None, "NO SUPERVISOR"

    def run(self):
        next_ip = next_sup = 0
        while True:
            now = time.time()
            try:
                if now >= next_ip:
                    self.ip = get_ip()
                    next_ip = now + IP_INTERVAL_S
                if now >= next_sup or self.wake.is_set():
                    self.wake.clear()
                    self.refresh_supervisor()
                    next_sup = now + SUPERVISOR_INTERVAL_S
                self.live = read_live()
            except Exception:
                logger.exception("Status update failed")
            self.wake.wait(0.5)


class Actions(threading.Thread):
    """Runs start/stop/reboot one after the other, away from the screen loop."""

    def __init__(self, status):
        super().__init__(name="Actions", daemon=True)
        self.status = status
        self.jobs = []
        self.cond = threading.Condition()
        self.busy = None   # text shown while a job runs, e.g. "Starting"

    def submit(self, label, *commands):
        with self.cond:
            self.jobs.append((label, commands))
            self.cond.notify()

    def run(self):
        while True:
            with self.cond:
                while not self.jobs:
                    self.cond.wait()
                label, commands = self.jobs.pop(0)
            self.busy = label
            for cmd in commands:
                if callable(cmd):
                    try:
                        cmd()
                    except Exception:
                        logger.exception("%s failed", label)
                    continue
                try:
                    result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
                    logger.info("%s: %s", " ".join(cmd), (result.stdout + result.stderr).strip())
                except (OSError, subprocess.SubprocessError) as e:
                    logger.error("%s failed: %s", " ".join(cmd), e)
            self.status.refresh_supervisor()  # before clearing busy, so the state shown is new
            self.busy = None
