"""Update PiRowFlo from the git repository it was installed from, then run install.sh again.

The installation directory is a git clone. Updating means: fetch the branch it tracks
(`git pull --ff-only`, run as the owner of the directory), then run install.sh, which
rebuilds the virtual environment and the service files and reboots the Pi.

Nothing is deleted. If the directory is not a git clone, has local changes, or cannot be
fast-forwarded, the update stops with a message and the installation stays as it is.
Every step goes to progress.py, for the System page. To update from a fork, point the clone there, e.g.:
    git remote set-url origin https://github.com/<user>/pirowflo.git
"""
import os
import pwd
import subprocess
import sys
import time

sys.dont_write_bytecode = True          # no files of root between those of the user
import progress  # noqa: E402

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def owner():
    return pwd.getpwuid(os.stat(BASE_DIR).st_uid).pw_name


def install_env():
    """supervisord starts the updater as root. install.sh refuses that, unless it knows the normal
    user, which it takes from SUDO_USER, as after "sudo ./install.sh"."""
    env = dict(os.environ)
    if os.geteuid() == 0 and owner() != "root":
        env["SUDO_USER"] = owner()
    return env


def as_owner(cmd):
    """Run cmd as the owner of the installation directory.

    The updater runs from supervisord, usually as root. git refuses to work in a
    repository owned by another user ("dubious ownership"), and files it creates
    should keep belonging to that user.
    """
    env = dict(os.environ)
    if os.geteuid() == 0 and owner() != "root":
        cmd = ["runuser", "-u", owner(), "--"] + cmd
        env["HOME"] = pwd.getpwnam(owner()).pw_dir      # for the user's git settings and keys
    return subprocess.run(cmd, cwd=BASE_DIR, capture_output=True, text=True, env=env)


def git(*args):
    result = as_owner(["git", "-C", BASE_DIR] + list(args))
    # what git warns about is no answer: it would look like a changed file
    return result.returncode, (result.stdout if result.returncode == 0 else result.stdout + result.stderr).strip()


def fail(report, why, message):
    """why: for the page, which has its own words for it (app.js)."""
    print("Update stopped: " + message)
    print("Nothing has been changed.")
    report.set(state="stopped", why=why)
    sys.exit(1)


def install(report):
    """Run install.sh; its output goes on to the log, and the step it is at to the page. It restarts
    the Pi at its end, so it only comes back from here when something went wrong."""
    process = subprocess.Popen(["bash", os.path.join(BASE_DIR, "install.sh")], cwd=BASE_DIR, text=True, errors="replace",
                               env=install_env(), stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    for line in process.stdout:
        print(line, end="", flush=True)
        report.line(line)
    if process.wait() != 0:
        print("install.sh stopped with an error.")
        # an installation from before the updater ran as root, on a Pi where sudo asks for a password
        why = "password" if "password is required" in (report.error or "") else "install"
        report.set(state="stopped", why=why, error=report.error)
        sys.exit(1)


def updatePiRowFlo():
    print("========== PiRowFlo Updater ==========")
    print("Installation: " + BASE_DIR)
    again = progress.unfinished()
    report = progress.Report(again=again)

    code, _ = git("rev-parse", "--is-inside-work-tree")
    if code != 0:
        fail(report, "no-git", "the installation is not a git clone, so it cannot be updated this way.")

    code, upstream = git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    if code != 0:
        fail(report, "branch", "the current branch does not track a remote branch (git branch -u origin/<branch>).")
    code, url = git("remote", "get-url", upstream.split("/")[0])
    print("Updating from {0} ({1})".format(upstream, url))

    code, changes = git("status", "--porcelain", "--untracked-files=no")
    if changes:
        fail(report, "changed", "there are local changes in the installation:\n" + changes)

    code, before = git("rev-parse", "HEAD")
    code, output = git("pull", "--ff-only")
    print(output)
    if code != 0:
        fail(report, "pull", "git pull did not succeed.")
    code, after = git("rev-parse", "HEAD")
    if before == after and not again:
        print("Already up to date, nothing to install.")
        report.set(state="current")
        return

    code, log = git("log", "--oneline", before + ".." + after)
    print("New changes:\n" + log if log else "Finishing the last update.")
    print("========== Running install.sh (the Pi reboots when it is done) ==========")
    sys.stdout.flush()
    report.set(step="packages", changes=len(log.splitlines()))
    install(report)


if __name__ == "__main__":
    begin = time.monotonic()
    try:
        updatePiRowFlo()
    except SystemExit:
        pass
    # supervisord starts a program again that ends with an error, or within a second: that would
    # repeat an update that stopped over and over
    time.sleep(max(0, 1.5 - (time.monotonic() - begin)))
