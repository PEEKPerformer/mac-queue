"""Finds what a session started and left running, so that somebody who knows what it was for can decide about it.

A test server, a browser or a daemon that a command leaves behind belongs to nobody any more: its session forgot it, the next
one never knew. Whatever a command of Claude starts inherits CLAUDE_CODE_SESSION_ID, however often it detaches itself. That one
variable is read here and nothing else of the environment, which may hold keys. Programs of Apple's own do not show theirs.
"""
import ctypes
import json
import os
import re
import signal
import subprocess
import time
from pathlib import Path

import gates
import programs
import runaway

GRACE_S = float(os.environ.get("MACQ_LEFT_AFTER", 600))        # something may still be starting, or be taken up again
WORTH_GB = 0.3                  # together, before anybody is told: a small idle one is not worth a word
MANY = 3
_c = ctypes.CDLL(None)
MARK = b"\0CLAUDE_CODE_SESSION_ID="


def session_of(pid):
    """The session a process comes from, "" if from none, None if macOS does not tell."""
    size = ctypes.c_size_t(1 << 20)
    buf = ctypes.create_string_buffer(size.value)
    if _c.sysctl((ctypes.c_int * 3)(1, 49, int(pid)), 3, buf, ctypes.byref(size), None, 0):          # kern.procargs2
        return None
    raw = buf.raw[:size.value]
    at = raw.find(MARK)
    return raw[at + len(MARK):raw.find(b"\0", at + 1)].decode(errors="replace") if at >= 0 else ""


def began(pid):
    info = ctypes.create_string_buffer(136)
    ok = programs._libproc.proc_pidinfo(int(pid), 3, ctypes.c_uint64(0), info, 136) == 136
    return int.from_bytes(info.raw[120:128], "little") * 10**6 + int.from_bytes(info.raw[128:136], "little") if ok else None


def is_app(path):
    """One the person has in their Applications folder. An agent may have opened it, but it is theirs to close."""
    return "/Applications/" in path and ".app/" in path


def name_of(path, argv):
    """The script a runner runs, an app by its name, and anything else by its program. Never its arguments: they may hold keys."""
    if re.sub(r"[\d.]+$", "", os.path.basename(path or argv[0]).lower()) in programs.RUNNERS:
        return programs.key(argv) or os.path.basename(path or argv[0])
    app = re.search(r"/([^/]+)\.app/", path)
    return app[1] if app else os.path.basename(path or argv[0])


def is_queue(argv):
    """The queue itself, or what it puts around a job. A job can wait for hours, and belongs to nobody's leftovers."""
    head = [os.path.basename(word) for word in argv[:6]]
    return head[:1] == ["pueued"] or any(a == "macq" and b in ("_run", "_guard", "_remote") or a == "heavy" and b == "run" for a, b in zip(head, head[1:]))


def alive(every, known=()):
    """(processes that are a session, the ids of sessions that still run, as far as one can tell)."""
    ours = {pid for pid, (_, _, _, _, argv) in every.items() if argv and (os.path.basename(argv[0]) == "claude" or pid in known)}
    ids = {found[1] for pid in ours if (found := re.search(r"--(?:session-id|resume)[ =]([0-9a-f-]{36})", " ".join(every[pid][4])))}
    return ours, ids


def find(every, known=(), session_of=session_of, path_of=runaway.exe, folder_of=programs.cwd):
    """[{pid, session, ended, name, folder, gb, cpu, hours}], one for each program with all it started itself."""
    ours, ids = alive(every, known)
    kids = {}
    for pid, (ppid, *_) in every.items():
        kids.setdefault(ppid, []).append(pid)

    def above(pid):
        seen = []
        while pid in every and pid > 1 and len(seen) < 60:
            seen.append(pid)
            pid = every[pid][0]
        return seen

    def below(pid):
        found, todo = [pid], [pid]
        while todo:
            more = kids.get(todo.pop(), [])
            found += more
            todo += more
        return found

    left = {}
    for pid, (_, age, _, _, argv) in every.items():
        if not argv or pid == os.getpid():
            continue
        line = above(pid)
        if any(p in ours for p in line):
            if any(p in ours for p in line[1:]) and (one := session_of(pid)):
                ids.add(one)                    # a session that still runs something of its own is there
            continue
        if any(is_queue(every[p][4]) for p in line + below(pid)):
            continue                            # a job of the queue, or what waits for one
        one = session_of(pid)
        if one and age >= GRACE_S and not is_app(path_of(pid)):
            left[pid] = one
    found = []
    for pid, one in left.items():
        if every[pid][0] in left:
            continue                            # counts with what started it
        whole = below(pid)
        found.append({"pid": pid, "session": one, "ended": one not in ids, "name": name_of(path_of(pid), every[pid][4]),
                      "folder": folder_of(pid), "gb": round(sum(every[p][3] for p in whole) / 2**30, 2), "cpu": round(sum(every[p][2] for p in whole) / 100, 1),
                      "hours": round(every[pid][1] / 3600, 1), "began": began(pid)})
    return sorted(found, key=lambda x: -x["gb"])


def talks(pid):
    """(ports it listens on, how many connections of others there are to them), for it and all below it."""
    pids, todo = {str(pid)}, [str(pid)]
    out = subprocess.run(["/bin/ps", "-axo", "pid=,ppid="], capture_output=True, text=True, timeout=10).stdout
    pairs = [line.split() for line in out.splitlines()]
    while todo:
        at = todo.pop()
        for child, parent in pairs:
            if parent == at and child not in pids:
                pids.add(child)
                todo.append(child)
    try:
        lines = subprocess.run(["/usr/sbin/lsof", "-nP", "-a", "-p", ",".join(pids), "-iTCP", "-Fn", "-FT"], capture_output=True, text=True, timeout=15, env=gates.PLAIN).stdout.splitlines()
    except subprocess.TimeoutExpired:
        return [], 0
    ports, name, uses = set(), "", []
    for line in lines:
        if line.startswith("n"):
            name = line[1:]
        elif line == "TST=LISTEN":
            ports.add(name.rsplit(":", 1)[-1])
        elif line == "TST=ESTABLISHED":
            uses.append(name)
    return sorted(ports, key=lambda p: (len(p), p)), sum(use.split("->")[0].rsplit(":", 1)[-1] in ports for use in uses)


class Book:
    """What is known about the left ones: found once a minute, and what was said and decided about each."""

    def __init__(self, root):
        self.now, self.said = Path(root) / "left.json", Path(root) / "left-said.json"

    def _read(self, path, otherwise):
        try:
            found = json.loads(path.read_text())
            return found if isinstance(found, type(otherwise)) else otherwise
        except (OSError, ValueError):
            return otherwise

    def _write(self, path, what):
        tmp = path.with_suffix(f".{os.getpid()}")
        tmp.write_text(json.dumps(what))
        tmp.replace(path)

    def update(self, found):
        said, ids = self._read(self.said, {}), {self.id(one) for one in found}
        if any(key not in ids for key in said):
            self._write(self.said, {key: one for key, one in said.items() if key in ids})
        if found != self._read(self.now, []):
            self._write(self.now, found)

    @staticmethod
    def id(one):
        return f"{one['pid']}-{one['began']}"            # a number alone goes to another program sooner or later

    def all(self):
        said = self._read(self.said, {})
        return [{**one, **said.get(self.id(one), {})} for one in self._read(self.now, []) if began(one["pid"]) == one["began"]]

    def note(self, one, **what):
        said = self._read(self.said, {})
        said[self.id(one)] = {**said.get(self.id(one), {}), **what}
        self._write(self.said, said)


def for_session(found, session, is_here, pressed):
    """What this session should hear about: its own, and those of ended sessions in its project. Nothing twice, and nothing small."""
    open_ones = [one for one in found if not one.get("kept") and not one.get("told")]
    mine = [one for one in open_ones if one["session"] == session]
    orphans = [one for one in open_ones if one["session"] != session and one["ended"] and is_here(one["folder"])]
    worth = lambda ones: sum(one["gb"] for one in ones) >= (WORTH_GB / 3 if pressed else WORTH_GB) or len(ones) >= MANY or any(one["cpu"] >= 0.2 for one in ones)
    return mine if worth(mine) else [], orphans if worth(orphans) else []


def describe(one, talk=talks):
    ports, users = talk(one["pid"])
    where = f" in {one['folder'].replace(str(Path.home()), '~')}" if one["folder"] not in ("", "/") else ""
    at_work = f", {one['cpu']:g} CPUs at work" if one["cpu"] >= 0.1 else ", idle"
    listens = f", listens on port {', '.join(ports[:4])}" + (f" with {users} connection{'s' * (users != 1)} open" if users else ", nobody is connected") if ports else ""
    since = f"{one['hours']:.0f} h" if one["hours"] >= 1 else f"{one['hours'] * 60:.0f} min"
    return f"{one['pid']}  {one['name']}{where}: {one['gb']:.1f} GB, since {since}{at_work}{listens}"


def listed(ones, talk=talks):
    """A line for each, and one for many of a kind: a browser for every picture soon makes twenty."""
    kinds = {}
    for one in ones:
        kinds.setdefault((one["name"], one["folder"], one["cpu"] >= 0.1), []).append(one)
    lines = []
    for (name, folder, busy), same in kinds.items():
        if len(same) < MANY or busy:
            lines += [describe(one, talk) for one in same]
            continue
        hours = sorted(one["hours"] for one in same)
        age = f"{hours[0]:.0f} to {hours[-1]:.0f} h" if hours[-1] >= 1.5 else "about an hour" if hours[-1] >= 0.8 else "less than an hour"
        where = f" in {folder.replace(str(Path.home()), '~')}" if folder not in ("", "/") else ""
        lines.append(f"{len(same)} x {name}{where}: {sum(one['gb'] for one in same):.1f} GB together, since {age}, idle. PIDs {' '.join(str(one['pid']) for one in same)}")
    return lines


def message(mine, orphans):
    lines = ["From mac-queue, the user's plugin for sharing this Mac:"]
    if mine:
        lines += ["These programs of yours are still running, and nothing of yours waits for them:", *("  " + line for line in listed(mine))]
    if orphans:
        lines += ["An earlier session left these running in this project:", *("  " + line for line in listed(orphans))]
    lines += ["macq left --stop PID... ends what you are done with. macq left --keep PID --why REASON keeps one that is meant to stay. "
              "If you don't know what it is for, leave it and mention it to the user."]
    return "\n".join(lines)


def stop(one, wait=time.sleep):
    """Ends a program and everything below it. Returns what is still there afterwards."""
    every = {}
    for line in subprocess.run(["/bin/ps", "-axo", "pid=,ppid="], capture_output=True, text=True, timeout=10).stdout.splitlines():
        pid, ppid = map(int, line.split())
        every.setdefault(ppid, []).append(pid)
    whole, todo = [one["pid"]], [one["pid"]]
    while todo:
        more = every.get(todo.pop(), [])
        whole += more
        todo += more
    marks = {pid: began(pid) for pid in whole}
    for sig, seconds in ((signal.SIGTERM, 5), (signal.SIGKILL, 1)):
        for pid, mark in marks.items():
            if mark is not None and began(pid) == mark:
                try:
                    os.kill(pid, sig)
                except (ProcessLookupError, PermissionError):
                    pass
        for _ in range(int(seconds * 5)):
            there = [pid for pid, mark in marks.items() if mark is not None and began(pid) == mark and not is_dead(pid)]
            if not there:
                return []
            wait(0.2)
    return there


def is_dead(pid):
    info = ctypes.create_string_buffer(136)
    return programs._libproc.proc_pidinfo(int(pid), 3, ctypes.c_uint64(0), info, 136) != 136 or int.from_bytes(info.raw[4:8], "little") == 5       # a zombie
