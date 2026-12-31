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
TEST = os.environ.get("HEAVYQ_DIR")          # then nothing of this Mac is touched: a daemon of its own, and files in that folder
PLIST = (Path(TEST) if TEST else Path.home()) / f"Library/LaunchAgents/{LABEL}.plist"
LINK = (Path(TEST) if TEST else Path.home()) / ".local/bin/macq"


def _launchctl(*args):
    if TEST:
        there = PLIST.exists()
        if args[0] == "bootstrap":
            subprocess.run(["pueued", "-d"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
        elif args[0] == "bootout":
            subprocess.run(["pueue", "shutdown"], capture_output=True, timeout=20)
        return subprocess.CompletedProcess(args, 0 if args[0] != "print" or there and args[1].endswith(LABEL) else 1, "", "")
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


def whose():
    """Who runs pueue: "mac-queue", "homebrew", "hand", or None if nobody does."""
    if is_loaded():
        return "mac-queue"
    if any(is_loaded(label) for label in BREW):
        return "homebrew"
    return "hand" if shutil.which("pueue") and subprocess.run(["pueue", "status"], capture_output=True, timeout=15).returncode == 0 else None


def plan():
    """What install() is going to change, in words."""
    now = whose()
    steps = {"homebrew": ["stop the pueue service of Homebrew (`brew services`), which macOS would give the CPUs last"],
             "hand": ["restart pueue, which somebody started by hand. Finished jobs and logs are kept"]}.get(now, [])
    if now == "mac-queue":
        steps.append("restart the service of mac-queue")
    return [*steps, f"write {PLIST} and start it, so that pueue runs whenever you are logged in", "add a group named macq to pueue; your other groups stay as they are"]


LAUNCHER = """#!/bin/sh
# Runs the newest installed version of mac-queue. Written by `macq setup --terminal`, removed by `macq setup --remove`.
for v in $(ls "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/plugins/cache/mac-queue/mac-queue" 2>/dev/null | sort -t. -k1,1nr -k2,2nr -k3,3nr); do
  m="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/plugins/cache/mac-queue/mac-queue/$v/bin/macq"; [ -x "$m" ] && exec "$m" "$@"
done
echo "mac-queue is not installed: claude plugin install mac-queue@mac-queue" >&2; exit 127
"""


def link():
    if LINK.exists() and LAUNCHER.splitlines()[1] not in LINK.read_text(errors="replace"):
        raise RuntimeError(f"{LINK} exists and is not from here, so it stays as it is")
    LINK.parent.mkdir(parents=True, exist_ok=True)
    LINK.write_text(LAUNCHER)
    LINK.chmod(0o755)


def remove():
    """Takes the service and the launcher away again. Returns what it did, in words."""
    did = []
    if is_loaded():
        _launchctl("bootout", f"{domain()}/{LABEL}")
        did.append("stopped the service")
    if PLIST.exists():
        PLIST.unlink()
        did.append(f"deleted {PLIST}")
    if LINK.exists() and LAUNCHER.splitlines()[1] in LINK.read_text(errors="replace"):
        LINK.unlink()
        did.append(f"deleted {LINK}")
    return did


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
