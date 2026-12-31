"""How long a job takes, learned from the times it ran before, and when the waiting ones will start."""
import hashlib
import os
import re
import shlex
import subprocess
from pathlib import Path
from statistics import median

LAST = 5                   # runs that count: old ones describe an older project
MISSES = 150               # forecasts that say how far off they usually are
GO_TO = r"""\s*cd ("[^"]*"|'[^']*'|\S+)\s*(?:&&|;)\s*"""
VIEWERS = r"\s*(?:\|\s*(?:tail|head|tee|grep|sed|awk|cat|wc|xcbeautify|xcpretty)\b[^|&;]*|\d?>>?\s*(?:&\d|[^\s|&;]+))$"


def gist(command):
    """The command without what differs between two runs of the same work: a cd in front, `2>&1 | tail` behind."""
    text, before = " ".join(re.sub(rf"^{GO_TO}", "", command).split()), None
    while text != before:
        before, text = text, re.sub(VIEWERS, "", text)
    return text


def place(command, cwd):
    """The project and the folder in it, the same for every git worktree of the project."""
    there = re.match(GO_TO, command)
    folder = Path(cwd, os.path.expanduser(shlex.split(there[1])[0])) if there else Path(cwd)
    return "\n".join(project(folder))


def project(folder):
    """(the project, the folder in it). The project is the git repository, shared by its worktrees, or else the folder."""
    git = subprocess.run(["git", "-C", str(folder), "rev-parse", "--path-format=absolute", "--git-common-dir", "--show-prefix"],
                         capture_output=True, text=True)
    return tuple(git.stdout.split("\n")[:2]) if git.returncode == 0 else (str(Path(folder).resolve()), "")


def likes(command, name, cwd):
    """What marks a job as the same as an earlier one, the surest first. Hashes, so the history holds no commands."""
    where = place(command, cwd)
    return [hashlib.sha256(f"{where}\0{what}".encode()).hexdigest()[:16] for what in (gist(command), f"name {name}")]


def usual(history, like, on="mac"):
    """(typical, longest) seconds of the last runs of this job on that machine, or None if it never ran there."""
    for mark in like:
        times = [run["ran"] for run in history if mark in run["like"] and run.get("on", "mac") == on][-LAST:]
        if times:
            return median(times), max(times)
    return None


def peaks(history, like):
    """GB the same job took the last times on this Mac, by the surest mark that finds any."""
    for mark in like:
        found = [run["peak"] for run in history if mark in run["like"] and run.get("peak") and run.get("on", "mac") == "mac"][-LAST:]
        if found:
            return found
    return []


def is_no_xcode(command):
    """Whether a build surely leaves Xcode alone, so that two of them may run side by side. A script may call anything."""
    tool = re.match(rf"(?:{GO_TO})?(?:\w+=\S+\s+)*(?:npx |pnpm exec |uv run )?(?:\./)?([\w.-]+)", command)
    return bool(tool and tool[2] in {"cargo", "go", "gradle", "gradlew", "mvn", "docker", "dotnet", "tsc", "vite", "next", "webpack", "esbuild", "rustc",
                                     "ninja", "pytest", "jest", "vitest"}) and not re.search(r"xcode|xcrun|swift|\bios\b|macos|tauri|apple", command, re.I)


def is_elsewhere(command):
    """Whether a daemon that is always there does the work, such as Docker's: what the job itself took says nothing then."""
    return bool(re.search(r"(?:^|[\s;&|/(])(?:docker|podman|nerdctl|gradlew?|ollama|bazel)\s", command))


def needs(history, like):
    """GB to set aside for a job, from what it took before on this Mac, or None if it never ran.

    How much to spare is learned too: as much as would have been enough for 9 in 10 of the jobs that ran here twice. Where
    every run is like the last that is little, where they vary it is a lot. Too little is no harm, _guard books what it takes.
    """
    last, misses = {}, []
    for run in history:
        if not run.get("peak") or run.get("on", "mac") != "mac":
            continue
        before = next((last[mark] for mark in run["like"] if mark in last), None)
        if before:
            misses.append(run["peak"] / max(before))
        for mark in run["like"]:
            last[mark] = [*last.get(mark, []), run["peak"]][-LAST:]
    own = next((last[mark] for mark in like if mark in last), None)
    if own is None:
        return None
    misses = sorted(misses[-MISSES:] + [2.0] * max(0, 8 - len(misses) // 5))        # a new Mac starts out careful
    return round(max(own) * max(1.05, misses[int(len(misses) * 0.9)]) + 0.1, 1)


def left(takes, elapsed):
    """Seconds until a running job ends, or None if nobody can say."""
    if takes is None or elapsed >= takes[1]:
        return None
    return (takes[0] if elapsed < takes[0] else takes[1]) - elapsed


def starts(running, waiting, cpu, mem):
    """{id: seconds until it starts} for the waiting jobs, by the rule bin/heavy uses. A job missing here is anyone's guess.

    Jobs are dicts with id, cpu, mem and locks; running ones add `left`, waiting ones `takes` and `after`, in line order.
    """
    now, found, line = 0, {}, list(waiting)
    on = [{**job, "end": job["left"]} for job in running]

    def next_up():
        unfinished = {job["id"] for job in on + line}
        holder = {lock: job["mem"] for job in on for lock in job["locks"]}
        free_cpu, free_mem = cpu - sum(o["cpu"] for o in on), mem - sum(o["mem"] for o in on)
        for job in line:
            if unfinished & set(job["after"]):
                continue
            before = [holder[lock] for lock in job["locks"] if lock in holder]
            if not before and job["cpu"] <= free_cpu and job["mem"] <= free_mem:
                return job
            # It keeps its room from those behind it; waiting for a lock, it will take over the room of the holder.
            free_mem -= max(0, job["mem"] - max(before)) if before else job["mem"]
            free_cpu -= 0 if before else job["cpu"]
            holder.update({lock: max(job["mem"], holder.get(lock, 0)) for lock in job["locks"]})
        return None

    while line:
        job = next_up()
        if job is not None:
            found[job["id"]] = now
            line.remove(job)
            on.append({**job, "end": None if job["takes"] is None else now + job["takes"][0]})
            continue
        ends = [job["end"] for job in on if job["end"] is not None]
        if not ends:
            break
        now = min(ends)
        on = [job for job in on if job["end"] is None or job["end"] > now]
    return found


def roughly(seconds):
    if seconds < 90:
        return f"{max(5, round(seconds / 5) * 5)}s"
    minutes = round(seconds / 60)
    return f"{minutes}m" if minutes < 60 else f"{minutes // 60}h{minutes % 60 // 5 * 5:02d}m"
