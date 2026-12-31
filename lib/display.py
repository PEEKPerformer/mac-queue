"""Wakes a sleeping display when memory piles up behind it.

While the display sleeps, some programs go on drawing: a browser engine under test, for one. macOS keeps those frames
for the display, and keeps them when the program has ended. Seen on 2026-12-29: 60 GB on a Mac with 16, two thirds of
the way to a crash, and all of it gone within seconds of the display waking.
"""
import ctypes
import json
import os
import subprocess
import time
from pathlib import Path

import settings

SETTLE_S = 12               # for the memory to be let go after waking
KEEP_AWAKE_S = 600          # after it helped: whatever draws is probably still drawing
RETRY_S = 3600              # after it did not


def asleep():
    """None if there is no display to wake, as with the lid closed."""
    fake = os.environ.get("MACQ_DISPLAY")
    if fake:
        return {"asleep": True, "awake": False}.get(fake)
    try:
        cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        count = ctypes.c_uint32(0)
        if cg.CGGetOnlineDisplayList(0, None, ctypes.byref(count)) or not count.value:
            return None
        return bool(cg.CGDisplayIsAsleep(cg.CGMainDisplayID()))
    except (OSError, AttributeError):
        return None


def wake():
    subprocess.run(["/usr/bin/caffeinate", "-u", "-t", "2"], timeout=20)


def keep_awake():
    subprocess.Popen(["/usr/bin/caffeinate", "-d", "-t", str(KEEP_AWAKE_S)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


def back_to_sleep():
    subprocess.run(["/usr/bin/pmset", "displaysleepnow"], capture_output=True, timeout=20)


def tend(path, compressed_gb, ram_gb, is_away, do=None):
    """Called once a minute. compressed_gb() is what the kernel has compressed. Returns (GB before, GB after) if it woke the display."""
    do = do or {"asleep": asleep, "wake": wake, "keep": keep_awake, "sleep": back_to_sleep, "wait": time.sleep}
    path, now = Path(path), time.time()
    if settings.get("MACQ_WAKE") == "off" or not do["asleep"]():
        path.unlink(missing_ok=True)
        return None
    held = compressed_gb()
    try:
        state = json.loads(path.read_text())
        state["base"] = min(state["base"], held)
    except (OSError, ValueError, KeyError, TypeError):
        state = {"base": held, "need": ram_gb / 2, "again": 0}
    woke = None
    if held - state["base"] >= state["need"] and now >= state["again"]:
        do["wake"]()
        do["wait"](SETTLE_S)
        after = compressed_gb()
        woke = held, after
        if held - after >= ram_gb / 8:
            do["keep"]()
            state = {"base": after, "need": ram_gb / 2, "again": 0}
        else:                                   # it was ordinary work that filled the memory, not the display
            if is_away():
                do["sleep"]()
            state = {"base": state["base"], "need": state["need"] * 2, "again": now + RETRY_S}
    path.write_text(json.dumps(state))
    return woke
