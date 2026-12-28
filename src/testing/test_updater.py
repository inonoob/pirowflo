"""The updater (Update PiRowFlo) and what the System page can show of it. Needs git and bash, no Pi.

Run: python3 -m pytest src/testing/test_updater.py
"""
import json
import os
import shutil
import subprocess
import sys
import time

import pytest

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, SRC)

sys.path.insert(0, os.path.join(SRC, "adapters", "updater"))       # updater.py runs as a script there

from adapters.updater import progress  # noqa: E402

INSTALL = """echo "updates the list of latest updates available for the packages"
echo "Setting up swig (4.1) ..."
echo "set up virtual environment        "
echo "check for Ant+ dongle in order to set udev rules"
%s
echo " installation done ! After the reboot open"
"""


def git(folder, *args):
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "-C", str(folder)] + list(args), check=True, capture_output=True)


@pytest.fixture
def pi(tmp_path):
    """A repository on "GitHub" and the installation cloned from it."""
    hub, home = tmp_path / "hub", tmp_path / "pi"
    folder = hub / "src" / "adapters" / "updater"
    folder.mkdir(parents=True)
    for name in ("updater.py", "progress.py"):
        shutil.copy(os.path.join(SRC, "adapters", "updater", name), folder)
    (hub / "install.sh").write_text(INSTALL % "")
    (hub / ".gitignore").write_text("/update.json\n__pycache__/\n")
    git(tmp_path, "init", "-q", "-b", "master", "hub")
    git(hub, "add", "-A")
    git(hub, "commit", "-q", "-m", "one")
    git(tmp_path, "clone", "-q", "hub", "pi")
    return hub, home


def publish(hub, middle=""):
    (hub / "install.sh").write_text(INSTALL % middle)
    (hub / "news.txt").write_text(str(time.time()))
    git(hub, "add", "-A")
    git(hub, "commit", "-q", "-m", "more")


def update(home):
    r = subprocess.run([sys.executable, str(home / "src/adapters/updater/updater.py")], capture_output=True, text=True, timeout=60)
    path = str(home / "update.json")
    return r, progress.load(path), path


def test_an_update_ends_with_the_restart(pi):
    hub, home = pi
    publish(hub)
    r, data, path = update(home)
    assert r.returncode == 0 and "installation done" in r.stdout
    assert (data["state"], data["step"], data["changes"], data["now"]) == ("running", "restart", 1, None)
    assert progress.view(path)["state"] == "running"                     # on its way down
    seen = progress.view(path, boot="the next start")
    assert (seen["state"], seen["why"]) == ("done", None)
    assert progress.view(path, now=time.time() + 7200, boot="the next start") is None


def test_nothing_new(pi):
    r, data, path = update(pi[1])
    assert data["state"] == "current" and progress.view(path)["state"] == "current" and "set up" not in r.stdout


def test_why_it_stopped(pi):
    hub, home = pi
    git(home, "checkout", "-q", "-b", "pr1")
    assert update(home)[1]["why"] == "branch"
    git(home, "checkout", "-q", "master")
    (home / "install.sh").write_text("echo changed")
    assert update(home)[1]["why"] == "changed"
    git(home, "checkout", "-q", "install.sh")
    hub.rename(str(hub) + "-away")
    assert update(home)[1]["why"] == "pull"


def test_a_failed_installation_can_be_done_again(pi):
    hub, home = pi
    publish(hub, "echo 'E: no space'; echo later; exit 3")
    r, data, path = update(home)
    assert (data["state"], data["why"], data["step"]) == ("stopped", "install", "setup")
    assert r.returncode == 0                                             # else supervisord starts it again and again
    assert progress.view(path)["error"] == "E: no space"
    r, data, path = update(home)                                         # nothing new on GitHub, still not installed
    assert (data["state"], data["why"]) == ("stopped", "install") and "Finishing the last update" in r.stdout
    hub.rename(str(hub) + "-away")                                       # no internet in between: still not installed
    assert update(home)[1]["why"] == "pull"
    (hub.parent / "hub-away").rename(hub)
    assert update(home)[1]["why"] == "install"
    publish(hub)
    assert update(home)[1]["step"] == "restart"
    assert not progress.unfinished(path)


def test_sudo_asks_for_a_password(pi):
    hub, home = pi
    publish(hub, "echo 'sudo: a password is required' >&2; exit 1")
    assert update(home)[1]["why"] == "password"
    with open(os.path.join(SRC, "..", "services", "supervisord.conf.orig")) as f:
        assert "[program:update_PiRowFlo]\nuser=root\n" in f.read()        # so it does not come to that


def test_install_sh_knows_the_normal_user(monkeypatch):
    from adapters.updater import updater
    monkeypatch.setattr(updater, "owner", lambda: "rower")
    monkeypatch.setattr(updater.os, "geteuid", lambda: 0)
    assert updater.install_env()["SUDO_USER"] == "rower"
    monkeypatch.delenv("SUDO_USER", raising=False)
    monkeypatch.setattr(updater.os, "geteuid", lambda: 1000)
    assert "SUDO_USER" not in updater.install_env()


def test_what_the_page_shows(tmp_path):
    path = str(tmp_path / "update.json")
    assert progress.view(path) is None
    report = progress.Report(path)
    assert progress.view(path)["step"] == "check"
    report.line("updates the list of latest updates available for the packages")
    report.line("Setting up swig (4.1) ...")
    assert (progress.view(path)["step"], progress.view(path)["now"]) == ("packages", "swig")
    assert progress.view(path, boot="another")["why"] == "restarted"      # switched off in the middle
    with open(path) as f:
        data = json.load(f)
    gone = subprocess.Popen(["true"])
    gone.wait()
    progress.save(dict(data, pid=gone.pid), path)
    assert (progress.view(path)["state"], progress.view(path)["why"]) == ("stopped", "ended")
    with open(path, "w") as f:
        f.write("{half")
    assert progress.view(path) is None and not progress.unfinished(path)


def test_the_steps_are_in_install_sh():
    with open(os.path.join(SRC, "..", "install.sh")) as f:
        lines = f.read().splitlines()
    assert [s for s in map(progress.step_of, lines) if s] == list(progress.STEPS[1:])
