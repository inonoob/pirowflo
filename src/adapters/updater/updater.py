"""Update PiRowFlo from the git repository it was installed from, then run install.sh again.

The installation directory is a git clone. Updating means: fetch the branch it tracks
(`git pull --ff-only`, run as the owner of the directory), then run install.sh, which
rebuilds the virtual environment and the service files and reboots the Pi.

Nothing is deleted. If the directory is not a git clone, has local changes, or cannot be
fast-forwarded, the update stops with a message and the installation stays as it is.
To update from a fork, point the clone there, e.g.:
    git remote set-url origin https://github.com/<user>/pirowflo.git
"""
import os
import pwd
import subprocess
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def as_owner(cmd):
    """Run cmd as the owner of the installation directory.

    The updater runs from supervisord, usually as root. git refuses to work in a
    repository owned by another user ("dubious ownership"), and files it creates
    should keep belonging to that user.
    """
    owner = pwd.getpwuid(os.stat(BASE_DIR).st_uid).pw_name
    if os.geteuid() == 0 and owner != "root":
        cmd = ["runuser", "-u", owner, "--"] + cmd
    return subprocess.run(cmd, cwd=BASE_DIR, capture_output=True, text=True)


def git(*args):
    result = as_owner(["git", "-C", BASE_DIR] + list(args))
    return result.returncode, (result.stdout + result.stderr).strip()


def fail(message):
    print("Update stopped: " + message)
    print("Nothing has been changed.")
    sys.exit(1)


def updatePiRowFlo():
    print("========== PiRowFlo Updater ==========")
    print("Installation: " + BASE_DIR)

    code, _ = git("rev-parse", "--is-inside-work-tree")
    if code != 0:
        fail("the installation is not a git clone, so it cannot be updated this way.")

    code, upstream = git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    if code != 0:
        fail("the current branch does not track a remote branch (git branch -u origin/<branch>).")
    code, url = git("remote", "get-url", upstream.split("/")[0])
    print("Updating from {0} ({1})".format(upstream, url))

    code, changes = git("status", "--porcelain", "--untracked-files=no")
    if changes:
        fail("there are local changes in the installation:\n" + changes)

    code, before = git("rev-parse", "HEAD")
    code, output = git("pull", "--ff-only")
    print(output)
    if code != 0:
        fail("git pull did not succeed.")
    code, after = git("rev-parse", "HEAD")
    if before == after:
        print("Already up to date, nothing to install.")
        return

    code, log = git("log", "--oneline", before + ".." + after)
    print("New changes:\n" + log)
    print("========== Running install.sh (the Pi reboots when it is done) ==========")
    sys.stdout.flush()
    subprocess.run(["bash", os.path.join(BASE_DIR, "install.sh")], cwd=BASE_DIR)


if __name__ == "__main__":
    updatePiRowFlo()
