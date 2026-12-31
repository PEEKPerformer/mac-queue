"""Catches a command of a session whose memory grows without end, while it grows.

It is the only thing here that stops work which did not go through the queue, so it takes a lot: more than half the memory
of the Mac, still growing, and the Mac already tight. It never touches programs that no session started.
"""
import ctypes
import json
import os
import re
import signal
import time
from pathlib import Path

import settings

from programs import RUNNERS, SHELLS, key

CLOSE_S, CLOSE_FOR_S = 5, 150            # once something grows fast, look this often, for this long at most
QUIET = 4                                # or until nothing did in this many looks
SYSTEM = ("/Applications/", "/System/", "/usr/", "/Library/", "/bin/", "/sbin/")
_c = ctypes.CDLL(None)


def exe(pid):
    buf = ctypes.create_string_buffer(4096)
    return buf.value.decode(errors="replace") if _c.proc_pidpath(int(pid), buf, 4096) > 0 else ""


def responsible(pid):
    """The process macOS holds responsible for one that launchd started, such as the page renderer of a browser."""
    try:
        return _c.responsibility_get_pid_responsible_for_pid(int(pid))
    except AttributeError:
        return 0


def home_of(path):
    """The folder a program's bundle lies in, if it is not one that programs share. A Python of Homebrew is an app too, and every
    script on the Mac runs in it: two of them have nothing to do with each other."""
    if re.sub(r"[\d.]+$", "", os.path.basename(path).lower()) in RUNNERS:
        return None
    parts = Path(path).parts
    at = next((i for i, part in enumerate(parts) if part.endswith((".app", ".xpc", ".framework"))), None)
    if at is None or path.startswith(SYSTEM) or parts[at - 1] == "Applications":       # ~/Applications holds apps of all kinds
        return None
    return str(Path(*parts[:at]))


def commands(every, path_of=exe, responsible_for=responsible, helper_gb=0.3, sessions=()):
    """{pid of its shell: (pid of its session, all its processes, whether the queue runs it)}, with helpers launchd started for it."""
    kids = {}
    for pid, (ppid, *_) in every.items():
        kids.setdefault(ppid, []).append(pid)

    def tree(pid):
        found, todo = {pid}, [pid]
        while todo:
            for kid in kids.get(todo.pop(), []):
                line = every[kid][4]
                if kid not in found and not (line and os.path.basename(line[0]) == "claude"):       # a session of its own
                    found.add(kid)
                    todo.append(kid)
        return found

    found, only = {}, os.environ.get("MACQ_SESSION")        # tests look at one session of their own, never at real ones
    for pid, (_, _, _, _, argv) in every.items():
        queued = "_guard" in argv[:4]
        if only and pid != int(only):
            continue
        if argv and (os.path.basename(argv[0]) == "claude" or pid in sessions or queued):
            for kid in kids.get(pid, []):
                line = every[kid][4]
                if line and os.path.basename(line[0]).lstrip("-") in SHELLS and "-c" in line[:3]:
                    found[kid] = (pid, tree(kid), queued)
    loose = [pid for pid in kids.get(1, []) if every[pid][3] > helper_gb * 2**30]
    for pid in loose:
        by, home, close = responsible_for(pid), home_of(path_of(pid)), []
        for shell, (session, pids, _) in found.items():
            if every[pid][1] > every[shell][1] + 2:             # it was there before the command
                continue
            # Two sessions may run the same browser: the helper belongs to the one that started at the same time.
            same = [abs(every[p][1] - every[pid][1]) for p in pids if home and home_of(path_of(p)) == home]
            if by in pids or same:
                close.append((-1 if by in pids else min(same), id(pids), pids))
        if close:
            min(close)[2].add(pid)
    return found


def size(every, pids):
    return sum(every[p][3] for p in pids if p in every) / 2**30


def verdict(gb, before, ram, level, close=False):
    """'watch' if it grows fast, 'stop' if it has to go, else None. before is the size at the last look, a minute ago or, if close, seconds."""
    grew = gb - before
    if gb > ram / 2 and grew > ram / 100 and (level > 0 or gb > ram * 0.75):
        return "stop"
    return "watch" if gb > ram / 4 and grew > ram / (8 if not close else 50) else None


def check(state, look, level, ram, tell, wait=time.sleep, kill=os.kill, sessions=()):
    """Called once a minute with a look at all processes; looks again every few seconds while something grows fast."""
    path = Path(state)
    try:
        last = {int(k): v for k, v in json.loads(path.read_text()).items()}
    except (OSError, ValueError, AttributeError):
        last = {}
    until, quiet, stopped = 0, 0, []
    while True:
        every = look()
        found = commands(every, sessions=sessions)
        now = {pid: size(every, pids) for pid, (_, pids, _) in found.items()}
        fast = False
        for pid, gb in now.items():
            session, pids, queued = found[pid]
            what = verdict(gb, last.get(pid, 0), ram, level(), close=bool(until))
            if what == "stop" and pid not in last:              # large at first sight is not growing yet: look again
                what = "watch"
            fast = fast or what is not None
            mine = queued or os.getpid() in pids                    # the queue watches its own jobs; and never itself
            if what == "stop" and not mine and pid not in stopped and settings.get("MACQ_STOP") != "off":
                stopped.append(pid)
                largest = max((p for p in pids if p in every), key=lambda p: every[p][3])
                argv = every[largest][4]
                tell(session, gb, key(argv) or os.path.basename(argv[0]))    # first on record, then done
                _end(pids, kill, wait)
        last = now
        until = until or (time.time() + CLOSE_FOR_S if fast else 0)
        quiet = 0 if fast else quiet + 1
        if not until or quiet >= QUIET or time.time() > until:
            break
        wait(CLOSE_S)
    path.write_text(json.dumps({pid: round(gb, 2) for pid, gb in last.items()}))
    return stopped


def _end(pids, kill, wait):
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for pid in pids:
            try:
                kill(pid, sig)
            except (ProcessLookupError, PermissionError):
                pass
        if sig == signal.SIGTERM:
            wait(3)
