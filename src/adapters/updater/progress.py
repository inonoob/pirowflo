"""How far the update is, for the web page: update.json in the installation directory.

updater.py writes it, web/server.py reads it. It has to outlive the restart at the end of an update,
so it is not in /tmp. Only the standard library: updater.py also runs while the packages are replaced.
"""
import json
import os
import re
import time

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
PATH = os.path.join(BASE_DIR, "update.json")
STEPS = ("check", "packages", "modules", "setup", "restart")
SHOWN_S = 3600          # how long the page can still show how an update ended

# what install.sh prints when it begins a step
MARKS = (("latest updates available for the packages", "packages"), ("set up virtual environment", "modules"),
         ("check for Ant+ dongle", "setup"), ("installation done", "restart"))


def boot_id():
    """Another one after every start of the Pi."""
    try:
        with open("/proc/sys/kernel/random/boot_id") as f:
            return f.read().strip()
    except OSError:
        return ""


def step_of(line):
    """The step that begins with this line of install.sh, or None."""
    return next((step for mark, step in MARKS if mark in line), None)


def load(path=None):
    try:
        with open(path or PATH) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save(data, path=None):
    """Without a complaint: an update must not stop because the page can't show it."""
    path = path or PATH
    try:
        with open(path + ".tmp", "w") as f:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())           # the restart follows
        os.replace(path + ".tmp", path)
    except OSError:
        pass


class Report:
    """What updater.py tells. state: running, current (nothing new), stopped (why: the reason)."""

    def __init__(self, path=None, again=False):
        self.path = path
        self.failed = False
        self.error = None                   # the line that says best why install.sh stopped
        self.data = {"state": "running", "step": "check", "since": time.time(), "pid": os.getpid(), "boot": boot_id(),
                     "again": again}          # stays until the installation is through
        self.set()

    def set(self, **changes):
        self.data.update(changes, time=time.time())
        save(self.data, self.path)

    def line(self, text):
        """A line of install.sh: the next step, or what is installed at the moment."""
        text = text.strip()
        failed = re.match(r"(E:|ERROR|error:|sudo:|fatal:)", text)
        if re.search(r"\w", text) and (failed or not self.failed):
            self.error, self.failed = text[:200], bool(failed)
        step = step_of(text)
        if step:
            self.set(step=step, now=None)
            return
        found = re.match(r"(?:Unpacking|Setting up|Collecting|Building wheel for) ([\w.+-]+)", text)
        if found and found.group(1) != self.data.get("now"):
            self.set(now=found.group(1)[:40])


def unfinished(path=None):
    """The new version is there, but the last update did not get to the end of install.sh."""
    data = load(path)
    return data.get("state") in ("running", "stopped") and data.get("step") != "restart" and (
        bool(data.get("again")) or data.get("step") in ("packages", "modules", "setup"))


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except (OSError, TypeError, ValueError):
        pass                                # another user's: it is there
    return True


def view(path=None, now=None, boot=None):
    """For the page, or None when there is nothing to show: state (running, done, current, stopped),
    step, why, error (a line of install.sh), since (epoch), seconds, changes, now (what it installs)."""
    data = load(path)
    now = time.time() if now is None else now
    if not data.get("since"):
        return None
    out = {k: data.get(k) for k in ("state", "step", "why", "error", "since", "changes", "now")}
    if data["state"] == "running":
        if data.get("boot") != (boot_id() if boot is None else boot):      # the Pi has restarted since
            done = data.get("step") == "restart"
            out.update(state="done" if done else "stopped", why=None if done else "restarted")
        elif not alive(data.get("pid")) and data.get("step") != "restart":      # on its way down it ends first
            out.update(state="stopped", why="ended")
    if out["state"] != "running" and abs(now - data.get("time", 0)) > SHOWN_S:      # the clock can be behind after a start
        return None
    out["seconds"] = max(0, int((now if out["state"] == "running" else data.get("time", now)) - data["since"]))
    return out
