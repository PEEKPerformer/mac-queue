"""The record of what the queue did and what the Mac went through. Local files, one JSON object a line, never sent anywhere.

events-2026-12.jsonl      jobs, refusals, moves, posts, errors, what the mod costs
samples-2026-12-28.jsonl  the Mac once a minute while a Claude session is open: memory, disk, load, who uses it
"""
import ctypes
import fcntl
import json
import os
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path

import display
import gates
import leftovers
import programs
import runaway
from machines import ROOT, TEST

FOLDER = Path(TEST) if TEST else Path.home() / "Library/Application Support/mac-queue"
EVERY_S = 55
KEEP_DAYS = {"events": 365, "samples": 60}


def _append(name, line, must_last=False):
    FOLDER.mkdir(parents=True, exist_ok=True)
    fd = os.open(FOLDER / name, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, (json.dumps(line) + "\n").encode())
        if must_last:
            fcntl.fcntl(fd, fcntl.F_FULLFSYNC)          # the minute before a crash is the one worth having
    finally:
        os.close(fd)


def log(kind, **facts):
    """Never raises: a full disk must not stop a job."""
    try:
        now = time.time()
        _append(f"events-{datetime.fromtimestamp(now):%Y-%m}.jsonl", {"t": round(now, 1), "e": kind, **{k: v for k, v in facts.items() if v is not None}})
    except Exception:
        pass


def read(kind, days):
    since, found = time.time() - days * 86400, []
    for path in sorted(FOLDER.glob(f"{kind}-*.jsonl")):
        if path.stat().st_mtime < since:
            continue
        for line in path.read_text(errors="replace").splitlines():
            try:
                one = json.loads(line)
            except ValueError:              # cut off by a crash
                continue
            if one.get("t", 0) >= since:
                found.append(one)
    return found


# ---------------------------------------------------------------- the Mac, once a minute

def _sysctl(*names):
    """Their values, "0" for one this macOS does not know: the numbers on compressed memory are missing on macOS 15."""
    out = subprocess.run(["/usr/sbin/sysctl", *names], capture_output=True, text=True, timeout=10, env=gates.PLAIN).stdout
    known = dict(line.split(": ", 1) for line in out.splitlines() if ": " in line)
    return [known.get(name, "0") for name in names]


def users():
    """GB by program, the largest first, how many Claude processes there are, and all processes for lib/programs.py."""
    libproc, buf = ctypes.CDLL("/usr/lib/libproc.dylib"), ctypes.create_string_buffer(1024)
    out = subprocess.run(["/bin/ps", "-axo", "pid=,rss=,comm="], capture_output=True, text=True, timeout=20, env=gates.PLAIN).stdout
    lines = subprocess.run(["/bin/ps", "-axo", "pid=,ppid=,etime=,%cpu=,command="], capture_output=True, text=True, timeout=20, env=gates.PLAIN).stdout
    use, claude, sizes = {}, 0, {}
    for line in out.splitlines():
        pid, rss, comm = line.split(None, 2)
        name = os.path.basename(comm.strip())[:40]
        claude += name == "claude"
        mine = libproc.proc_pid_rusage(int(pid), 0, buf) == 0          # others' processes only tell their resident size
        sizes[pid] = int.from_bytes(buf.raw[72:80], "little") if mine else int(rss) * 1024
        use[name] = use.get(name, 0) + sizes[pid]
    top = sorted(use.items(), key=lambda kv: -kv[1])[:8]
    every = {}
    for line in lines.splitlines():
        pid, ppid, age, cpu, *argv = line.split()
        days, _, clock = age.rpartition("-")
        seconds = sum(int(x) * 60**i for i, x in enumerate(reversed(clock.split(":")))) + int(days or 0) * 86400
        every[int(pid)] = (int(ppid), seconds, float(cpu.replace(",", ".")), sizes.get(pid, 0), argv)
    return {name: round(size / 2**30, 2) for name, size in top if size > 2**27}, claude, every


def sessions(every):
    """The processes that said they are a Claude session, whatever they are called: the mod calls macq from within one."""
    known = set()
    for path in (ROOT / "sessions").glob("*"):
        pid, said = int(path.name), time.time() - path.stat().st_mtime
        if pid in every and every[pid][1] >= said - 5:
            known.add(pid)
        else:
            path.unlink(missing_ok=True)
    return known


def paging():
    """Counters since the Mac started. Their growth may say better than the pressure level whether somebody waits for memory."""
    out = subprocess.run(["/usr/bin/vm_stat"], capture_output=True, text=True, timeout=10, env=gates.PLAIN).stdout
    return {short: int(found[1]) if (found := re.search(rf"^{name}:\s+(\d+)", out, re.M)) else None
            for name, short in (("Swapins", "swapins"), ("Swapouts", "swapouts"), ("Decompressions", "decompressions"))}


def sample(running):
    level, free, used, limit, size, swap, load, boot, segments, most = _sysctl(
        "kern.memorystatus_vm_pressure_level", "kern.memorystatus_level", "vm.compressor.pages_compressed",
        "vm.compressor.pages_compressed_limit", "hw.memsize", "vm.swapusage", "vm.loadavg", "kern.boottime",
        "vm.compressor.segment.total", "vm.compressor.segment.limit")
    try:
        top, claude, every = users()
        programs.learn(FOLDER / "programs.json", programs.look(every, sessions=sessions(every)), time.time(), int(size) / 2**30, os.cpu_count() or 4,
                       is_crowded=os.getloadavg()[0] > (os.cpu_count() or 4))
    except subprocess.TimeoutExpired:           # so busy that ps does not answer: then the rest matters all the more
        top, claude = {}, None
    disk, battery = os.statvfs(Path.home()), re.search(r"(\d+)%; (\w+)", subprocess.run(["/usr/bin/pmset", "-g", "batt"], capture_output=True, text=True, timeout=10, env=gates.PLAIN).stdout)
    swapped = re.search(r"used = ([\d.]+)M", swap)
    return {
        "t": round(time.time(), 1), "boot": int(re.search(r"sec = (\d+)", boot)[1]), "pressure": int(level),
        "free": round(int(free) / 100 * int(size) / 2**30, 1), "compressed": round(int(used) / max(1, int(limit)), 3),
        "segments": round(int(segments) / max(1, int(most)), 3), **paging(),
        "swap": round(float(swapped[1]) / 1024, 1) if swapped else 0, "disk": round(disk.f_bavail * disk.f_frsize / 1e9),
        "load": float(load.strip("{} ").split()[0]), "battery": int(battery[1]) if battery else None,
        "power": battery[2] if battery else None, "awake": gates.stays_on()[1], "display": display.asleep(), "claude": claude, "top": top, "jobs": running,
    }


def compressed_gb():
    return int(_sysctl("vm.compressor.pages_compressed")[0]) * os.sysconf("SC_PAGE_SIZE") / 2**30


def last_sample():
    for path in sorted(FOLDER.glob("samples-*.jsonl"), reverse=True)[:2]:
        for line in reversed(path.read_text(errors="replace").splitlines()):
            try:
                return json.loads(line)
            except ValueError:
                continue
    return None


def take_sample(running, level=None, tell=None):
    """One session does it for all: the first to find the last one a minute old."""
    ROOT.mkdir(parents=True, exist_ok=True)
    mark = ROOT / "sampled"
    with open(ROOT / "sampling", "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        if mark.exists() and time.time() - mark.stat().st_mtime < EVERY_S:
            return False
        mark.touch()
        before, now = last_sample(), sample(running() if callable(running) else running)
        if before and abs(before["boot"] - now["boot"]) > 60:
            crash = any(p.stat().st_mtime > before["t"] - 300 for p in Path("/Library/Logs/DiagnosticReports").glob("*.panic"))
            log("restart", crashed=crash, last_seen=before["t"], back=now["boot"], last=before)
        name = f"samples-{datetime.now():%Y-%m-%d}.jsonl"
        new_day = not (FOLDER / name).exists()
        _append(name, now, must_last=True)
        woke = display.tend(ROOT / "display.json", compressed_gb, int(_sysctl("hw.memsize")[0]) / 2**30, gates.away)
        try:
            import network                      # it needs this module itself
            network.count()
            os.environ["MACQ_LOOKS"] = "1"      # one look for all keeps what they go by
            gates.disk()
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
        if level and tell:
            every = users()[2]
            known = sessions(every)
            runaway.check(ROOT / "growth.json", lambda: users()[2], level, gates.ram_gb(), tell, sessions=known)
            only = os.environ.get("MACQ_LEFT_ONLY")             # tests look at their own processes, never at real ones
            if only or not os.environ.get("MACQ_SESSION"):
                leftovers.Book(ROOT).update([one for one in leftovers.find(every, known) if one["session"].startswith(only or "")])
        if woke:
            log("display", before=round(woke[0], 1), after=round(woke[1], 1))
        return "new day" if new_day else True


def forget():
    """Deletes this folder's own records once they are old."""
    for kind, days in KEEP_DAYS.items():
        for path in FOLDER.glob(f"{kind}-*.jsonl"):
            if time.time() - path.stat().st_mtime > days * 86400:
                path.unlink()
