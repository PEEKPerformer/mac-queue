"""What an agent reads at a moment that is its own to decide, and what it can do about it.

The queue knows the Mac, the agent knows the work: who waits for the result, whether half of it would do, whether it left
something open. So where a rule would have to guess, the agent gets the facts and the choices, each with its price. If it says
nothing, something sensible happens by itself. Rules alone decide only what goes faster than anybody can think.
"""
import os
import re
import time

import events
import gates

ASK_AFTER_S = float(os.environ.get("MACQ_ASK_AFTER", 20))        # memory often comes back in a moment
WORTH_S = 60                    # what starts by itself sooner than this is not worth a question
UNANSWERED_S = float(os.environ.get("MACQ_UNANSWERED", 1800))    # a paused job keeps its memory and its locks
MOST = 0.75                     # of the memory of this Mac, for one job, whoever asks


def programs(sample):
    """The largest programs, a browser's many processes as one."""
    use = {}
    for name, gb in (sample.get("top") or {}).items():
        short = re.sub(r" Helper\b.*", "", name)
        use[short] = use.get(short, 0) + gb
    return ", ".join(f"{name} {gb:.1f} GB" for name, gb in sorted(use.items(), key=lambda kv: -kv[1])[:4])


def mac(h):
    level = {1: "normal", 2: "high", 4: "critical"}.get(h.pressure(), "?")
    open_now = programs(events.last_sample() or {})
    return (f"macOS calls {h.free_gb():.1f} of {gates.ram_gb():.0f} GB free, memory pressure {level}, compressed memory at {h.compressed():.0%} of where macOS crashes."
            + (f" The largest programs: {open_now}." if open_now else ""))


def uses(peaks):
    """What the same job took before."""
    if not peaks:
        return "It never ran here before, so nobody knows what it really takes."
    low, high = min(peaks), max(peaks)
    took = f"{high:.1f} GB" if high - low < 0.1 else f"{low:.1f} to {high:.1f} GB"
    return f"The last {'time' if len(peaks) == 1 else f'{len(peaks)} times'} it took {took}."


def went(days=7):
    """How it went for the jobs that started although memory was short: the best answer there is to whether one may."""
    seen = events.read("events", days)
    early = {e["key"] for e in seen if e["e"] == "started" and e.get("tight")}
    ended = [e for e in seen if e["e"] == "ended" and e["key"] in early and e.get("stopped") != "cancelled"]
    bad = sum(e["code"] == 137 for e in ended)
    if len(ended) < 3:
        return ""
    return f"Of the {len(ended)} jobs that started on this Mac in the last {days} days while memory was short, {len(ended) - bad} ran to their end and {bad} had to be stopped."


def starts_in(h, job):
    """Seconds until a job that waits for memory starts by itself, with nothing else running."""
    first = h.patience(job)
    return (first if h.may_lean(job, waited=first + 1) else 3 * h.PATIENCE_S) - (time.time() - job["since"])


def may_choose(h, job, jobs):
    """Whether only memory is in the way, with nothing of the queue running that would give it back."""
    if job["state"] != "wait" or job.get("go") or any(j["state"] == "run" for j in jobs) or time.time() - job["since"] < ASK_AFTER_S:
        return False
    why = h.blocked_by(job, jobs) or ""
    return why.startswith(("memory pressure", "free memory")) and h.pressure() < 4 and starts_in(h, job) > WORTH_S


def to_start(h, i, name, job, asked, peaks):
    minutes = max(1, round(starts_in(h, job) / 60))
    booked = f", booked with {job['mem']:g}" if abs(job["mem"] - asked) >= 0.2 else ""
    facts = [f"It asked for {asked:g} GB{booked}, and that is not free. No job is running, so the open programs hold the memory.", mac(h), uses(peaks), went()]
    return "\n".join([
        f"job {i} {name} has NOT started yet. How to go on is yours to decide:", *(f"  {fact}" for fact in facts if fact), "Your choices:",
        f"  - Start it now: macq start {i} --why REASON. macOS makes room by pushing aside what the open programs do not use, so everything gets slower for a while. "
        "If it goes wrong, the job is paused and you are asked again.",
        f"  - Wait: macq wait {i}, as before. Left alone it starts by itself in about {minutes} min, sooner if memory comes back.",
        f"  - Make it smaller: macq cancel {i}, then send it with fewer items or workers, or in parts.",
        "  - Make room: close Chrome tabs, simulators, servers or test browsers that you started and no longer need.",
        f"  - Send it elsewhere, if there is another machine: macq where -- 'COMMAND'.",
        "Judge by who needs the result and when, and by what the user is doing at this Mac."])


def in_trouble(h, i, name, paused, peaks, after):
    most = MOST * gates.ram_gb()
    left = max(1, round((UNANSWERED_S - (time.time() - paused["at"])) / 60))
    return "\n".join([
        f"job {i} {name} is PAUSED, it has not ended. How to go on is yours to decide:",
        f"  It takes {paused['gb']:.1f} GB of the {paused['asked']:g} GB it asked for, {paused['why']}. Pausing keeps it from taking more; its work so far is kept.",
        f"  {mac(h)}", f"  {uses(peaks)}", "Your choices:",
        f"  - Let it go on: macq continue {i} --mem N --why REASON, N being the most you now expect it to need, up to {most:.0f}.",
        f"  - Wait: macq wait {i}, as before. It goes on by itself once the Mac has room again. If that does not happen, it is stopped in {left} min.",
        f"  - Stop it: macq cancel {i}. Then {after}",
        "  - Make room: close what you started and no longer need. That may be all it takes.",
        "While it is paused, whatever talks to it may give up: servers, browsers, tests with a clock. So decide soon."])
