"""What the programs that Claude's sessions start take on this Mac, learned by looking once a minute.

No list of heavy programs fits everybody, so the one in hooks/heavy.ts is only where a new Mac starts. A look a minute
weighs programs by the time they spend, which is what they cost: one that is over in two seconds is hardly ever seen.
"""
import json
import os
import re
from pathlib import Path

LAST = 12                       # looks that count: a project grows, a program is updated
ENOUGH = 3                      # looks before a program is judged
SERVER_S = 1800                 # what runs this long and mostly idles is a server or a watcher: it never ends, so it cannot be queued
SHELLS = {"sh", "bash", "zsh", "dash", "fish"}
RUNNERS = {"python", "node", "ruby", "perl", "java", "deno", "bun", *SHELLS}
WRAPPERS = {"nohup", "time", "nice", "env", "caffeinate", "npx", "uvx", "bunx", "uv", "sudo", "timeout", "gtimeout", "taskpolicy", "login", "xargs"}
SERVES = {"dev", "serve", "server", "start", "watch", "preview", "mcp", "lsp"}


def key(argv):
    """The name a program goes by, as hooks/heavy.ts makes it from a command: `jest`, `swift build`, `npm run build`, `render.py`.

    None for what has no name of its own, such as an inline script, and "" for a wrapper whose children count.
    """
    name, rest = os.path.basename(argv[0].lstrip("-")), argv[1:]
    if name in ("npm", "pnpm", "yarn"):
        if rest[:1] and rest[0] in ("exec", "dlx"):
            return ""
        return " ".join(["npm", *([rest[0]] if rest[:1] != ["run"] else rest[:2])]) if rest else None
    if name in WRAPPERS:
        return ""
    if re.sub(r"[\d.]+$", "", name.lower()) in RUNNERS:
        if "-c" in rest[:3] or "-e" in rest[:2] or "-lc" in rest[:2]:
            return "" if name in SHELLS else None
        if rest[:1] == ["-m"]:
            name, rest = (rest[1] if len(rest) > 1 else ""), rest[2:]
        else:
            at = next((i for i, a in enumerate(rest) if not a.startswith("-")), None)
            if at is None:
                return "" if name in SHELLS else None
            name, rest = os.path.basename(rest[at]), rest[at + 1:]
    return f"{name} {rest[0]}" if rest and re.fullmatch(r"[a-z][a-z-]*", rest[0]) else name or None


def look(processes):
    """{key: (GB, CPUs, runs for long)} of what the sessions run right now. processes: {pid: (ppid, age, cpu, bytes, argv)}"""
    kids, found = {}, {}
    for pid, (ppid, *_) in processes.items():
        kids.setdefault(ppid, []).append(pid)

    def whole(pid):
        gb, cpu = processes[pid][3] / 2**30, processes[pid][2] / 100
        for kid in kids.get(pid, []):
            more = whole(kid)
            gb, cpu = gb + more[0], cpu + more[1]
        return gb, cpu

    def walk(pid):
        _, age, _, _, argv = processes[pid]
        name = key(argv) if argv else None
        if name == "":
            for kid in kids.get(pid, []):
                walk(kid)
        elif name and name.split()[0] not in ("claude", "macq", "heavy"):
            gb, cpu = whole(pid)
            before = found.get(name, (0, 0, False))
            found[name] = (max(before[0], gb), max(before[1], cpu), before[2] or age > SERVER_S)

    for pid, (_, _, _, _, argv) in processes.items():
        if argv and (os.path.basename(argv[0]) == "claude" or "_guard" in argv[:4]):        # run by a session, or queued by one
            for kid in kids.get(pid, []):
                line = processes[kid][4]
                if line and os.path.basename(line[0]).lstrip("-") in SHELLS and "-c" in line[:3]:       # a command, not an MCP server
                    walk(kid)
    return found


def high(values):
    """What it takes when it is at work: the upper quarter, as a look may catch it starting up."""
    return sorted(values)[len(values) * 3 // 4] if values else None


def judge(name, one, ram_gb, cpus):
    """huge: always queued. heavy: queued while memory is short. light: never held, whatever the starting list says."""
    seen, fair = one["seen"], [look for look in one["seen"] if look[1] is not None]
    idle = [look for look in fair if look[2] and look[1] < 0.3]
    if name.split()[-1] in SERVES or len(idle) >= ENOUGH and 2 * len(idle) >= len(fair):
        return "server"
    if len(seen) < ENOUGH:
        return None
    if one["gb"] >= ram_gb / 4:
        return "huge"
    if one["gb"] >= max(1, ram_gb / 16) or (one["cpu"] or 0) >= cpus / 2 and one["gb"] >= 0.5:
        return "heavy"
    # Calling a program light takes more: one that is starved for CPUs looks small.
    return "light" if len(fair) >= 2 * ENOUGH and max(look[0] for look in seen) < 0.5 and max(look[1] for look in fair) < 1.5 else None


def learn(path, found, now, ram_gb, cpus, is_crowded=False):
    try:
        known = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        known = {}
    for name, (gb, cpu, server) in found.items():
        if gb < 0.05 and cpu < 0.5 and name not in known:
            continue
        one = known.setdefault(name, {"seen": []})
        one["seen"] = [*one["seen"], [round(gb, 2), None if is_crowded else round(cpu, 1), server]][-LAST:]
        one.update(last=round(now), gb=high([look[0] for look in one["seen"]]), cpu=high([look[1] for look in one["seen"] if look[1] is not None]))
        one["is"] = judge(name, one, ram_gb, cpus)
    known = {name: one for name, one in known.items() if now - one["last"] < 90 * 86400}
    tmp = Path(path).with_suffix(f".{os.getpid()}")
    tmp.write_text(json.dumps(known))
    tmp.replace(path)
