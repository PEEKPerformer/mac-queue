"""When a job should hold off although there is room: the user is busy, it can wait for the night, a machine is in use."""
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import settings

def _setting(name, pattern, default):
    """What is set, or the default for what makes no sense: a typo must not stop the queue."""
    found = re.match(pattern, settings.get(name) or "")
    return tuple(float(part) for part in found.groups()) if found else default


AWAY_S = 60 * _setting("MACQ_AWAY", r"\s*(\d+(?:\.\d+)?)", (5,))[0]
NIGHT = tuple(int(hour) % 24 for hour in _setting("MACQ_NIGHT", r"\s*(\d+)(?::\d+)?\s*-\s*(\d+)", (23, 7)))
BACKGROUND = 30                 # below this priority a job keeps out of the user's way
CALL_H = 3                      # who holds the microphone for longer always does: a dictation tool, a recorder
NO_CALL = "|".join(filter(None, [r"CoreSimulator|/CoreSpeech\.framework/", settings.get("MACQ_NOT_CALLS")]))      # these open the microphone and are no call: simulators, and Siri listening
SHOWS = "|".join(filter(None, [r"Keynote|Microsoft PowerPoint|Figma|spot", settings.get("MACQ_SHOWS")]))      # apps that hold the display on while presenting

_seen = {}


def _cached(name, seconds, look):
    """Asked by every waiting job, so they share one answer through a file."""
    at, value = _seen.get(name, (0, None))
    if time.time() - at > seconds:
        from machines import ROOT
        value = shared(ROOT / "seen" / f"{name.replace(' ', '-')}.json", seconds, look)
        _seen[name] = time.time(), value
    return value


PLAIN = {**os.environ, "LC_ALL": "en_US.UTF-8"}         # to read what macOS prints: in half of Europe a load is 3,17


def _out(*cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10, env=PLAIN).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def assertions():
    fake = os.environ.get("MACQ_ASSERTIONS")
    return fake if fake is not None else _cached("assertions", 5, lambda: _out("/usr/bin/pmset", "-g", "assertions"))


def on_call():
    """What to call the program that has the microphone, or None. During a call that is the calling app, also while Siri listens."""
    for hours, pid in re.findall(r"\] (\d+):\d\d:\d\d [^\n]*\n\s*Created for PID: (\d+)\.\s*\n\s*Resources:[^\n]*audio-in", assertions()):
        if int(hours) >= CALL_H:
            continue
        path = _cached(f"pid {pid}", 600, lambda: _out("/bin/ps", "-o", "comm=", "-p", pid)).strip()
        if not re.search(NO_CALL, path):
            app = re.search(r"/([^/]+)\.app/", path)
            return app[1] if app else {"avconferenced": "FaceTime"}.get(os.path.basename(path), os.path.basename(path)) or "a program"
    return None


def presenting():
    return bool(re.search(rf"\((?:{SHOWS})\): [^\n]*(?:PreventUserIdleDisplaySleep|NoDisplaySleep)", assertions()))


def away():
    fake = os.environ.get("MACQ_IDLE")
    if fake is not None:
        return float(fake) >= AWAY_S

    def look():
        if re.search(r'"IOConsoleLocked"\s*=\s*Yes', _out("/usr/sbin/ioreg", "-n", "Root", "-d1")):
            return True
        idle = re.search(r'"HIDIdleTime"\s*=\s*(\d+)', _out("/usr/sbin/ioreg", "-c", "IOHIDSystem", "-d", "4", "-r"))
        return bool(idle) and int(idle[1]) / 1e9 >= AWAY_S
    return _cached("away", 5, look)


def night(hour=None):
    hour = int(os.environ.get("MACQ_HOUR", time.localtime().tm_hour)) if hour is None else hour
    start, end = NIGHT
    return start <= hour < end if start < end else hour >= start or hour < end


def stays_on(battery=True):
    """What is known about this Mac staying awake: (text, a word that changes only when it matters). The battery is for who looks it up."""
    power = os.environ.get("MACQ_PMSET") or _cached("power", 5, lambda: _out("/usr/bin/pmset", "-g") + _out("/usr/bin/pmset", "-g", "batt"))
    by = "Amphetamine" if "(Amphetamine)" in assertions() else "a sleep setting"
    battery = battery and re.search(r"(\d+)%; discharging", power)
    low = f", but it runs on battery, {battery[1]}% left" if battery else ""
    if re.search(r"SleepDisabled\s+1", power):
        return f"stays on, also with the lid closed ({by}){low}", "lid"
    if "(Amphetamine)" in assertions():
        return f"stays on while the lid is open (Amphetamine){low}", "open"
    return f"sleeps when the lid is closed or nobody uses it{low}", "sleeps"


def disk():
    """{word, text}: whether the disk is filling up. Two limits, so that it does not go back and forth."""
    import events
    usage = shutil.disk_usage(Path.home())
    free, least = float(os.environ.get("MACQ_DISK") or usage.free / 1e9), max(4, min(10, usage.total / 1e9 / 50))
    path = events.FOLDER / "disk-low"
    was_low = path.exists()
    low = free < (3 if was_low else 2) * least
    if low != was_low and os.environ.get("MACQ_LOOKS") == "1":
        path.touch() if low else path.unlink(missing_ok=True)
    return {"word": "low" if low else "fine", "text": f"The disk of this Mac has {free:.0f} GB left. If you have temporary files or old build output of your own that you are done with, "
            "deleting them helps. Otherwise carry on."}


def danger(h):
    """How the Mac is doing for memory: 0 well, 1 tight, 2 about to go down. h is bin/heavy."""
    ram = h.sysctl("hw.memsize") / 2**30
    if h.pressure() >= 4 or h.compressed() > h.COMPRESSED_MAX or h.free_gb() < ram / 10:
        return 2
    return 1 if h.pressure() >= 2 or h.free_gb() < h.RESERVE_GB else 0


def too_much(used, asked, ram, level, is_worst=True, leans=False, allowed=0):
    """Why a job that took more memory than it asked for has to stop, or None. All in GB.

    Asking for too little is a wrong guess and no crime: the work done so far is worth more than the guess.
    allowed is what its session let it have, when it was asked. One that leans started although memory was short, so it goes when that goes wrong, also within what it asked for.
    """
    if used <= asked and not (leans and level == 2 and used > ram / 16):
        return None
    if used > max(ram / 2, allowed):
        return "more than half the memory of this Mac"
    if level == 2 and is_worst:
        return "and the Mac is about to run out of memory"
    if level == 1 and used > 2 * asked and used - asked > ram / 8:
        return "and the Mac is short on memory"
    return None


def ram_gb():
    return float(os.environ.get("MACQ_RAM") or os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 2**30)


def for_mac(priority, tonight):
    if priority > 100:                  # the user put it first
        return None
    minds = settings.get("MACQ_CALLS") != "off"
    if minds and (app := on_call()):
        return f"until your call ends ({app} has the microphone)"
    if minds and presenting():
        return "until you finish presenting"
    if tonight and not (night() and away()):
        return f"for tonight, after {NIGHT[0]}:00 once you are away"
    if priority < BACKGROUND and not away():
        return "until you step away (low priority)"
    return None


def for_machine(name, priority, tonight):
    if tonight and not night():
        return f"for tonight, after {NIGHT[0]}:00"
    if priority > 100:
        return None
    import machines
    return machines.busy(name)


def gate(job):
    """Called by bin/heavy for a waiting job. A reason to hold it, or None."""
    if os.environ.get("MACQ_GATES") == "off":
        return None
    name, tonight = os.environ.get("MACQ_ON"), os.environ.get("MACQ_TONIGHT") == "1"
    priority = job.get("priority", 50)
    return for_machine(name, priority, tonight) if name else for_mac(priority, tonight)


def shared(path, seconds, look):
    """A value that several processes need, looked up by one of them at a time."""
    path = Path(path)
    try:
        kept = json.loads(path.read_text())
        if time.time() - kept["at"] < seconds:
            return kept["value"]
    except (OSError, ValueError, KeyError):
        pass
    value = look()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}")
    tmp.write_text(json.dumps({"at": time.time(), "value": value}))
    tmp.replace(path)
    return value
