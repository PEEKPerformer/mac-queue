"""Whether this Mac is online through a connection with a data plan, such as a phone's hotspot, and how much of it is used.

macOS marks a hotspot of an iPhone and a network in Low Data Mode by itself. Others, such as a travel router, somebody has to
name once. Nothing is held back here: what is worth its data is for the agent and the user to say, so they get to know.
"""
import calendar
import datetime
import hashlib
import json
import os
import re
import time
from pathlib import Path

import events
import gates
import settings

TUNNELS = ("utun", "ipsec", "ppp", "lo")
LOW = 0.8                   # of the plan: worth another word


def look():
    """(interface, a mark for the network, why it is metered or None, bytes through the interface since it came up), or None if offline."""
    fake = os.environ.get("MACQ_NET")
    if fake is not None:
        interface, mark, why, count = fake.split("|") if fake else ("en0", "home", "", "0")
        return interface, mark, why or None, int(count)
    listed = re.search(r"^Network interfaces: (.*)", gates._out("/usr/sbin/scutil", "--nwi"), re.M)
    real = [name for name in (listed[1].split() if listed else []) if not name.startswith(TUNNELS)]          # a VPN runs over one of the others
    if not real:
        return None
    interface = real[0]
    about = gates._out("/sbin/ifconfig", "-v", interface)
    why = "a hotspot" if re.search(r"[<,]EXPENSIVE[,>]", about) else "Low Data Mode" if re.search(r"[<,](?:ULTRA_)?CONSTRAINED[,>]", about) else None
    router = re.search(r"Router : (\S+)", gates._out("/usr/sbin/ipconfig", "getsummary", interface))
    address = re.search(r" at (\S+)", gates._out("/usr/sbin/arp", "-n", router[1])) if router else None
    mark = hashlib.sha256(f"{router[1] if router else ''} {address[1] if address else ''}".encode()).hexdigest()[:12]      # no name is kept
    counts = next((line.split() for line in gates._out("/usr/sbin/netstat", "-ibn", "-I", interface).splitlines() if "<Link#" in line), None)
    return interface, mark, why, int(counts[-5]) + int(counts[-2]) if counts else 0


def _read(name):
    try:
        found = json.loads((events.FOLDER / name).read_text())
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(name, what):
    events.FOLDER.mkdir(parents=True, exist_ok=True)
    path = events.FOLDER / name
    tmp = path.with_suffix(f".{os.getpid()}")
    tmp.write_text(json.dumps(what))
    tmp.replace(path)


def now():
    """The same with what somebody said about this network: {interface, mark, why, count}, or None if offline."""
    seen = look() if "MACQ_NET" in os.environ else gates._cached("network", 20, look)
    if not seen:
        return None
    interface, mark, why, count = seen
    said = _read("networks.json").get(mark)
    if said:
        why = (said.get("why") or "marked as metered") if said["metered"] else None
    return {"interface": interface, "mark": mark, "why": why, "count": count}


def mark(metered, why):
    """Remembers for good whether the network the Mac is on now has a data plan. None forgets it again."""
    here = now()
    if not here:
        raise RuntimeError("this Mac is offline")
    known = _read("networks.json")
    known.pop(here["mark"], None)
    if metered is not None:
        known[here["mark"]] = {"metered": metered, "why": why, "at": time.strftime("%Y-%m-%d")}
    _write("networks.json", known)


def plan():
    """(GB a month or None, the day it starts anew)."""
    found = re.fullmatch(r"([\d.]+)(?: from (\d+))?", settings.get("MACQ_DATA") or "")
    return (float(found[1]), int(found[2] or 1)) if found else (None, 1)


def period(day, today=None):
    """(first day of the month of this plan, days until the next)."""
    today = today or datetime.date.today()
    on = lambda year, month: datetime.date(year, month, min(day, calendar.monthrange(year, month)[1]))
    after = lambda d: (d.year + d.month // 12, d.month % 12 + 1)
    start = on(today.year, today.month)
    if start > today:
        start = on(*((today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)))
    return start, (on(*after(start)) - today).days


def count():
    """Once a minute: adds what went through a metered connection, and says in a file of its own when something has changed."""
    here, book = now(), _read("data.json")
    start = str(period(plan()[1])[0])
    if book.get("since") != start:
        if book.get("bytes"):
            events.log("data", since=book["since"], gb=round(book["bytes"] / 1e9, 2))
        book = {"since": start, "bytes": 0, "last": book.get("last")}
    last = book.get("last") or {}
    if here and here["why"] and last.get("why") and (last["interface"], last["mark"]) == (here["interface"], here["mark"]):
        grown = here["count"] - last["count"]
        book["bytes"] += grown if grown >= 0 else here["count"]          # the counter starts anew when the interface does
    book["last"] = here
    _write("data.json", book)
    word, path = state()["word"], events.FOLDER / "net-state"
    if (path.read_text() if path.exists() else "free") != word:
        path.write_text(word)                   # the sessions look at its age, so they hear of it within a minute


def state():
    """{word, short, text}. The word changes only when a session should hear of it."""
    here, (most, day) = now(), plan()
    if not here or not here["why"]:
        return {"word": "free", "short": "", "text": "The metered connection is over, so data costs nothing extra any more. What was put off for it can go ahead."}
    start, left = period(day)
    book = _read("data.json")
    used = book.get("bytes", 0) / 1e9 if book.get("since") == str(start) else 0
    share = used / most if most else 0
    since = f"{start:%b} {start.day}"
    how_much = f"about {used:.1f} of {most:g} GB used since {since}, {left} day{'s' * (left != 1)} to go" if most else f"about {used:.1f} GB used since {since}, and nobody has said how large the plan is"
    return {
        "word": "metered" + ("-over" if share >= 1 else "-low" if share >= LOW else ""), "short": f"Metered connection ({here['why']}): {how_much}",
        "text": f"This Mac is online through a metered connection ({here['why']}), so everything you download or upload comes out of the user's data plan: {how_much}, "
                "as far as this Mac has counted." + (" By that count the plan is used up." if share >= 1 else " Little is left." if share >= LOW else "") +
                " Be sparing without being asked: find out how large something is before you fetch it, and put off what can wait for another network, such as packages, "
                "model weights, container images, updates, videos, large clones and pushes, and copies to other machines. Searching and reading pages is fine. "
                "If the task needs something large now, tell the user how large and let them decide.",
    }
