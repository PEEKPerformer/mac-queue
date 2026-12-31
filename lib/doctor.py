"""The facts about this Mac that decide how the queue is set up. Only looks, changes nothing, and runs from a clone before anything is installed."""
import json
import os
import platform
import re
import shutil
import subprocess
import time
from pathlib import Path

import events
import gates
import machines
import network
import service
import settings

HOME = Path.home()
CLAUDE = Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude")
SLIDES = ("Keynote", "Microsoft PowerPoint", "Figma", "Google Slides", "Pitch", "Canva", "Deckset", "Slidev", "OBS", "zoom.us", "Microsoft Teams")


def out(*cmd, seconds=15):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=seconds, stdin=subprocess.DEVNULL, env=gates.PLAIN)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def read(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}


def the_mac():
    disk = shutil.disk_usage(HOME)
    return {"macos": platform.mac_ver()[0], "chip": out("/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"), "intel": platform.machine() == "x86_64",
            "memory_gb": round(gates.ram_gb()), "cores": os.cpu_count(), "disk_free_gb": round(disk.free / 1e9), "disk_gb": round(disk.total / 1e9),
            "laptop": "InternalBattery" in out("/usr/bin/pmset", "-g", "batt"), "shell": os.environ.get("SHELL", "?"), "stays_on": gates.stays_on()[0], "metered": network.state()["short"]}


def the_load():
    top, sessions, every = events.users()
    level, free = events._sysctl("kern.memorystatus_vm_pressure_level", "kern.memorystatus_level")
    listening = [{"app": app, "hours": hours} for app, hours in microphone()]
    return {"claude_sessions": sessions, "programs_gb": top, "pressure": {"1": "normal", "2": "high", "4": "critical"}.get(level, "?"),
            "free_gb": round(int(free) / 100 * gates.ram_gb(), 1), "microphone": listening,
            "virtual_machines": sorted({name for _, _, _, _, argv in every.values() if argv for name in ("OrbStack", "Docker", "colima", "UTM", "Parallels", "VMware")
                                        if name.lower() in argv[0].lower()})}


def microphone():
    """(app, for how many hours) of everything that uses the microphone right now."""
    for hours, pid in re.findall(r"\] (\d+):\d\d:\d\d [^\n]*\n\s*Created for PID: (\d+)\.\s*\n\s*Resources:[^\n]*audio-in", gates.assertions()):
        path = out("/bin/ps", "-o", "comm=", "-p", pid)
        app = re.search(r"/([^/]+)\.app/", path)
        yield (app[1] if app else os.path.basename(path)), int(hours)


def the_claude():
    rules = [rule for name in ("settings.json", "settings.local.json") for rule in (read(CLAUDE / name).get("permissions") or {}).get("allow", []) if "macq" in rule]
    chosen = read(CLAUDE / "settings.json")
    installed = [one for one in (read(CLAUDE / "plugins/installed_plugins.json").get("plugins") or {}).get("mac-queue@mac-queue", [])]
    version = re.search(r"[\d.]+", out("claude", "--version"))
    return {"version": version[0] if version else None, "plugin": installed[0].get("version") if installed else None,
            "enabled": (chosen.get("enabledPlugins") or {}).get("mac-queue@mac-queue"), "hooks_off": bool(chosen.get("disableAllHooks")), "rules": rules}


def last_seen():
    """When the mod last said hello from a session of a person, and its version."""
    seen = [e for e in events.read("events", 30) if e["e"] == "session"]
    return {"hours_ago": round((time.time() - seen[-1]["t"]) / 3600, 1), "version": seen[-1].get("version"), "sessions_today": len(
        {e.get("session") for e in seen if time.time() - e["t"] < 86400})} if seen else None


def the_queue():
    path, daemon = shutil.which("pueue"), None
    others = running = 0
    if path:
        status = out(path, "status", "--json")
        if status:
            daemon, tasks = True, json.loads(status)["tasks"].values()          # never shown: it holds the environment of each job
            others = sum(t["group"] != "macq" for t in tasks)
            running = sum("Done" not in t["status"] for t in tasks)
    return {"pueue": out(path, "--version").split()[-1] if path and out(path, "--version") else None, "answers": bool(daemon), "started_by": service.whose(),
            "jobs_of_others": others, "unfinished_jobs": running, "homebrew": shutil.which("brew")}


def facts():
    return {"mac": the_mac(), "now": the_load(), "claude": the_claude(), "queue": the_queue(), "mod_last_seen": last_seen(),
            "slides": [app for app in SLIDES if Path(f"/Applications/{app}.app").exists() or (HOME / f"Applications/{app}.app").exists()],
            "machines": list(machines.every()), "settings": list(settings.table()), "strays": settings.strays(),
            "files": {"settings": str(settings.path()), "records": str(events.FOLDER), "ledger": str(events.ROOT)}}


def newer(version, than):
    number = lambda text: tuple(int(part) for part in re.findall(r"\d+", text or "0"))
    return number(version) >= number(than)


def missing(f):
    """What still has to be done, in order. Empty when it works."""
    todo, claude, queue = [], f["claude"], f["queue"]
    if not claude["version"]:
        todo.append("Claude Code is not on the PATH of this shell.")
    elif not newer(claude["version"], "2.1.333"):
        todo.append(f"Claude Code is {claude['version']}, the mod needs 2.1.333: claude update")
    if claude["hooks_off"]:
        todo.append("disableAllHooks is set in Claude Code's settings, so no mod runs. Ask the person before you change that.")
    if not queue["pueue"]:
        todo.append("pueue is missing: brew install pueue" + (" (on an Intel Mac Homebrew builds it, which takes a quarter of an hour or more)" if f["mac"]["intel"] else "")
                    if queue["homebrew"] else "Homebrew is missing, and pueue comes from there: https://brew.sh")
    if not claude["plugin"]:
        todo.append("The plugin is not installed: claude plugin marketplace add PEEKPerformer/mac-queue && claude plugin install mac-queue@mac-queue")
    elif claude["enabled"] is False:
        todo.append("The plugin is switched off: claude plugin enable mac-queue@mac-queue")
    if queue["pueue"] and queue["started_by"] != "mac-queue":
        todo.append("The queue is not set up as a service: macq setup --dry-run shows what that changes, macq setup does it")
    if claude["plugin"] and not f["mod_last_seen"]:
        todo.append("No session has loaded the mod yet: the person starts a new session, or types /reload-plugins in an open one")
    return todo


def report(f):
    mac, now, claude, queue, seen = f["mac"], f["now"], f["claude"], f["queue"], f["mod_last_seen"]
    who = {"mac-queue": "as the service of mac-queue", "homebrew": "as a service of Homebrew, which macOS gives the CPUs last", "hand": "started by hand", None: "not running"}
    lines = [
        "THIS MAC", f"  macOS {mac['macos']}, {mac['chip']}, {mac['memory_gb']} GB, {mac['cores']} cores, {mac['disk_free_gb']} of {mac['disk_gb']} GB disk free"
        f"{', a laptop' if mac['laptop'] else ''}, shell {mac['shell']}", f"  It {mac['stays_on']}.", f"  {mac['metered']}" if mac["metered"] else None,
        f"  Now: memory pressure {now['pressure']}, {now['free_gb']} GB free, {now['claude_sessions']} Claude processes. Largest: "
        + (", ".join(f"{name} {gb} GB" for name, gb in list(now["programs_gb"].items())[:5]) or "nothing large"),
        "  Microphone in use by " + ", ".join(f"{one['app']}{' for ' + str(one['hours']) + ' h' if one['hours'] else ''}" for one in now["microphone"]) if now["microphone"] else "",
        "  Runs containers or virtual machines: " + ", ".join(now["virtual_machines"]) + ". Their memory shows in a program of their own, not in a job." if now["virtual_machines"] else "",
        "  Apps here that can show slides or a call: " + ", ".join(f["slides"]) if f["slides"] else "", "",
        "WHAT IS INSTALLED", f"  Claude Code {claude['version'] or 'not found'}; the plugin {claude['plugin'] or 'is not installed'}",
        f"  pueue {queue['pueue'] or 'is not installed'}" + (f", {who[queue['started_by']]}, {queue['jobs_of_others']} jobs in it are not from here" if queue["pueue"] else ""),
        f"  The mod was last loaded by a session {seen['hours_ago']} h ago, version {seen['version']}" if seen else "  No session has loaded the mod yet",
        "  Other machines for jobs: " + (", ".join(f["machines"]) or "none"),
        *([f"  CAREFUL: the permission rule {rule} lets any command through, since macq submit runs what it is given" for rule in claude["rules"] if re.fullmatch(r"Bash\(macq(?: submit)?[ :]\*\)", rule)]), "",
        "SETTINGS (macq config NAME VALUE --why REASON)",
        *[f"  {one['name']:11} {one['value'] or 'none':10} {one['from']}{', ' + one['at'] + ': ' + one['why'] if one['why'] else ''}" for one in f["settings"]],
        *[f"  CAREFUL: {env} is set in this session's environment, which the other sessions do not see. Better: macq config {name} VALUE" for name, env in f["strays"]], "",
    ]
    todo = missing(f)
    lines += ["STILL TO DO", *[f"  {n}. {one}" for n, one in enumerate(todo, 1)]] if todo else ["Everything is in place. macq demo shows that it works."]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(line for line in lines if line is not None)).replace("\n\n\n", "\n\n")
