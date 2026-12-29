"""Runs pueue as a service of our own.

`brew services` starts it as a background service, and launchd gives those, and everything they start, the CPUs last. Beside
eight busy programs a job got 1 of 7 seconds that way, and 6.6 with the process type used here.
"""
import os
import plistlib
import shutil
import subprocess
import time
from pathlib import Path

LABEL = "mac-queue.pueued"
BREW = ("sh.brew.pueue", "homebrew.mxcl.pueue")
PLIST = Path.home() / f"Library/LaunchAgents/{LABEL}.plist"


def _launchctl(*args):
    return subprocess.run(["/bin/launchctl", *args], capture_output=True, text=True, timeout=30)


def domain():
    return f"gui/{os.getuid()}"


def is_loaded(label=LABEL):
    return _launchctl("print", f"{domain()}/{label}").returncode == 0


def describe():
    daemon = shutil.which("pueued")
    if not daemon:
        raise RuntimeError("pueue is not installed. Run: brew install pueue")
    log = str(Path.home() / "Library/Logs/mac-queue.log")
    return {"Label": LABEL, "ProgramArguments": [daemon], "RunAtLoad": True, "KeepAlive": {"SuccessfulExit": False},
            "ProcessType": "Interactive", "StandardOutPath": log, "StandardErrorPath": log, "WorkingDirectory": str(Path.home())}


def install():
    """Replaces the service of Homebrew, if there is one. pueue keeps its jobs and logs, as both use the same folder."""
    about = describe()
    for label in BREW:
        if is_loaded(label):
            brew = shutil.which("brew")
            if brew:
                subprocess.run([brew, "services", "stop", "pueue"], capture_output=True, text=True, timeout=60)
            if is_loaded(label):
                _launchctl("bootout", f"{domain()}/{label}")
    if is_loaded():
        _launchctl("bootout", f"{domain()}/{LABEL}")
    else:
        subprocess.run(["pueue", "shutdown"], capture_output=True, text=True, timeout=20)       # one started by hand
    time.sleep(1)
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    PLIST.write_bytes(plistlib.dumps(about))
    done = _launchctl("bootstrap", domain(), str(PLIST))
    if done.returncode:
        raise RuntimeError(f"launchd did not take the service: {done.stderr.strip()}")
    for _ in range(40):
        if subprocess.run(["pueue", "status"], capture_output=True).returncode == 0:
            return
        time.sleep(0.25)
    raise RuntimeError(f"pueue does not answer; see {about['StandardOutPath']}")
