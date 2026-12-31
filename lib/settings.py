"""One place for what a person chose, read by every session. Kept outside the plugin, so an update leaves it alone.

An environment variable of the same meaning still wins, for tests and for a single command. In a shell profile it is a trap:
only the sessions started from that shell see it, and then they share one queue but not its limits.
"""
import json
import os
import re
import time
from pathlib import Path


def path():
    test = os.environ.get("MACQ_ROOT") or os.environ.get("HEAVYQ_DIR")
    return (Path(test) if test else Path.home() / "Library/Application Support/mac-queue") / "settings.json"


def _ram():
    return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 2**30


def _gb(text):
    found = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(?:gb?)?\s*", text, re.I)
    value = float(found[1]) if found else 0
    if not 1 <= value <= _ram() * 0.9:
        raise ValueError(f"has to be a number of GB from 1 to {_ram() * 0.9:.0f}")
    return f"{value:g}"


def _cpus(text):
    if not re.fullmatch(r"\s*\d+\s*", text) or not 1 <= int(text) <= (os.cpu_count() or 1):
        raise ValueError(f"has to be a number from 1 to {os.cpu_count()}")
    return str(int(text))


def _night(text):
    found = re.fullmatch(r"\s*(\d{1,2})(?::00)?\s*-\s*(\d{1,2})(?::00)?\s*", text)
    if not found or int(found[1]) > 24 or int(found[2]) > 24 or int(found[1]) % 24 == int(found[2]) % 24:
        raise ValueError("has to be two full hours, such as 23-7")
    return f"{int(found[1]) % 24}-{int(found[2]) % 24}"


def _minutes(text):
    found = re.fullmatch(r"\s*(\d+)\s*(?:m|min|minutes)?\s*", text)
    if not found or not 1 <= int(found[1]) <= 240:
        raise ValueError("has to be a number of minutes from 1 to 240")
    return found[1]


def _data(text):
    found = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(?:gb)?\s*(?:(?:from|on)\s*(?:day\s*)?(\d{1,2}))?\s*", text, re.I)
    if not found or float(found[1]) <= 0 or not 1 <= int(found[2] or 1) <= 31:
        raise ValueError('has to be GB a month, such as 8, or "8 from 15" if the month of the plan starts on the 15th')
    return f"{float(found[1]):g}" + (f" from {int(found[2])}" if int(found[2] or 1) > 1 else "")


def _switch(text):
    if text.strip().lower() not in ("on", "off"):
        raise ValueError("has to be on or off")
    return text.strip().lower()


def _names(text):
    names = [name.strip() for name in re.split(r"[|,]", text) if name.strip()]
    if not names:
        raise ValueError("has to be the name of an app, or several with commas between them")
    return "|".join(re.escape(name).replace(r"\ ", " ") for name in names)


# name: (environment variable, what it is without a choice, how it is checked, what it does)
ALL = {
    "memory": ("HEAVYQ_MEM", lambda: f"{_ram() // 2:g}", _gb, "GB that all jobs together may book, and the most one job gets"),
    "cpus": ("HEAVYQ_CPU", lambda: str(max(2, (os.cpu_count() or 4) - 4)), _cpus, "CPUs that all jobs together may book"),
    "night": ("MACQ_NIGHT", lambda: "23-7", _night, "hours in which jobs sent with --tonight run"),
    "away": ("MACQ_AWAY", lambda: "5", _minutes, "minutes without keyboard and mouse until the user counts as away"),
    "calls": ("MACQ_CALLS", lambda: "on", _switch, "hold new jobs back while an app uses the microphone or shows slides"),
    "shows": ("MACQ_SHOWS", lambda: "", _names, "apps the user presents with, besides Keynote, PowerPoint and Figma"),
    "listeners": ("MACQ_NOT_CALLS", lambda: "", _names, "apps whose use of the microphone is no call, such as a dictation tool"),
    "runaways": ("MACQ_STOP", lambda: "on", _switch, "stop a command outside the queue that takes over half the memory, still grows, and the Mac is running out"),
    "display": ("MACQ_WAKE", lambda: "on", _switch, "wake a sleeping display for some seconds when macOS hoards memory for it"),
    "data": ("MACQ_DATA", lambda: "", _data, "GB a month on metered connections, such as a phone's hotspot; the sessions hear how much is used"),
    "simulators": ("HEAVYQ_SIM", lambda: "", str.strip, "start of the names of simulators to shut down after each job that used one"),
}


def saved():
    try:
        known = json.loads(path().read_text())
        return {name: one for name, one in known.items() if name in ALL and isinstance(one, dict) and isinstance(one.get("value"), str)}
    except (OSError, ValueError, AttributeError):
        return {}


_cache = None


def get(env, default=None):
    """The value of a setting by the name of its environment variable."""
    global _cache
    if os.environ.get(env) is not None:
        return os.environ[env]
    if _cache is None:
        _cache = {ALL[name][0]: one["value"] for name, one in saved().items()}
    return _cache.get(env, default)


def choose(name, value, why, by):
    """Keeps a choice with its reason, so that whoever looks at it in a year knows whether it still holds."""
    known = saved()
    if value is None:
        known.pop(name, None)
    else:
        known[name] = {"value": ALL[name][2](value), "why": why, "by": by, "at": time.strftime("%Y-%m-%d")}
    path().parent.mkdir(parents=True, exist_ok=True)
    tmp = path().with_suffix(f".{os.getpid()}")
    tmp.write_text(json.dumps(known, indent=1, ensure_ascii=False) + "\n")
    tmp.replace(path())


def table():
    known = saved()
    for name, (env, default, _, about) in ALL.items():
        one = known.get(name)
        here = os.environ.get(env)
        yield {"name": name, "value": here if here is not None else one["value"] if one else default(), "about": about,
               "from": "this session only, by " + env if here is not None else "chosen" if one else "default",
               "why": one.get("why") if one else None, "by": one.get("by") if one else None, "at": one.get("at") if one else None}


def strays():
    """Settings that only this session sees."""
    return [(name, env) for name, (env, *_) in ALL.items() if os.environ.get(env) is not None]
