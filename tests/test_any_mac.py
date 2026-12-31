#!/usr/bin/env python3
"""Runs the rules of bin/heavy on Macs nobody here has: 8 to 192 GB, 4 to 24 cores, few and many open apps, other people's work.

The Mac is a model, made so that a 16 GB one behaves as the records of a real one do; the rules are the real ones. What has
to hold everywhere: every job starts sooner or later, one alone does not wait for long, and the queue does not bring the Mac down.
"""
import importlib.machinery, importlib.util, os, random, statistics, sys, types, unittest
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
HEAVY = os.environ.get("HEAVY") or str(Path(__file__).resolve().parent.parent / "bin/heavy")
MACS = [(8, 8), (16, 4), (16, 8), (24, 10), (36, 12), (64, 16), (128, 16), (192, 24)]        # GB, cores
APPS = {"few": 0.3, "usual": 0.6, "many": 1.0, "far too many": 1.6}                               # what the open apps want, by the RAM
WORK = {     # share of the budget it really takes, seconds, cpu, locks, one every so many seconds
    "web": [((0.05, 0.5), (8, 150), (1, 4), [], 60)],
    "apps": [((0.2, 0.7), (30, 400), (4, 4), ["xcode"], 150), ((0.4, 0.8), (60, 600), (99, 99), ["sim"], 500)],
    "data": [((0.02, 1.0), (5, 3000), (1, 8), [], 240)],
    "quiet": [((0.1, 0.9), (20, 600), (1, 4), [], 2400)],
}
PAGE = 16384


def load_for(ram, cores):
    loader = importlib.machinery.SourceFileLoader("heavy_on_some_mac", HEAVY)
    heavy = importlib.util.module_from_spec(importlib.util.spec_from_loader("heavy_on_some_mac", loader))
    sizes = {"SC_PHYS_PAGES": int(ram * 2**30 / PAGE), "SC_PAGE_SIZE": PAGE}
    clean = {k: v for k, v in os.environ.items() if not k.startswith("HEAVYQ_")}
    with mock.patch.object(os, "sysconf", lambda name: sizes[name]), mock.patch.object(os, "cpu_count", lambda: cores), \
            mock.patch.dict(os.environ, clean, clear=True):
        loader.exec_module(heavy)
    heavy.sysctl = lambda name: {"hw.memsize": int(ram * 2**30)}[name]
    return heavy


class Mac:
    def __init__(self, ram, cores, apps, seed):
        self.h, self.ram, self.apps, self.now, self.jobs = load_for(ram, cores), ram, apps * ram, 1e9, []
        self.h.ROOT, self.random, self.seen = types.SimpleNamespace(glob=lambda _: []), random.Random(seed), (None, None)
        self.h.time = types.SimpleNamespace(time=lambda: self.now)
        self.h.pressure, self.h.free_gb, self.h.room_gb = lambda: self.look()[0], lambda: self.look()[1], lambda: self.look()[2]
        self.h.compressed, self.h.busy = lambda: 0.1, lambda: 1 + sum(j["cpu"] for j in self.running())

    def running(self):
        return [j for j in self.jobs if j["state"] == "run"]

    def look(self):
        """(pressure, what macOS calls free, what is really there). A job takes its memory over its first half minute."""
        at = self.now, len(self.running())
        if self.seen[0] != at:
            self.seen = at, self.measure()
        return self.seen[1]

    def measure(self):
        wired = 1.5 + 0.06 * self.ram
        wanted = self.apps * (1 + 0.1 * self.random.uniform(-1, 1)) + sum(j["real"] * min(1, (self.now - j["since"]) / 30) for j in self.running())
        easy = 0.9 * (self.ram - wired)
        free = self.ram - wired - max(0, wanted - easy) / 2
        return (1 if free > self.ram / 2 else 2 if free > self.ram / 10 else 4), max(0, free), max(0, easy - wanted) + 0.13 * self.ram

    def send(self, real, ran, cpu, locks):
        h, real = self.h, min(real * self.h.CAP_MEM, self.h.CAP_MEM)
        asked = round(min(h.CAP_MEM, max(0.2, real * self.random.uniform(1, 2.5))), 1)
        n = len(self.jobs)
        self.jobs.append(dict(id=str(n), sent=n + 1, leans=True, takes=0, priority=50, ticket=n, state="wait", since=self.now, at=self.now,
                              cpu=min(cpu, h.CAP_CPU), mem=asked, real=real, ran=ran, locks=locks))

    def run(self, work, seconds, step=10):
        plan = []
        for (real, ran, cpu, locks, every) in work:
            at = self.random.uniform(0, every)
            while at < seconds:
                plan.append((self.now + at, self.random.uniform(*real) ** 1.5, self.random.uniform(*ran), self.random.randint(*cpu), locks))
                at += self.random.expovariate(1 / every)
        plan.sort(key=lambda one: one[0])
        danger = alone = 0
        end = self.now + seconds
        while self.now < end + 2 * 3600 and (plan or any(j["state"] != "done" for j in self.jobs)):
            while plan and plan[0][0] <= self.now:
                self.send(*plan.pop(0)[1:])
            for j in self.running():
                if self.now - j["since"] >= j["ran"]:
                    j["state"] = "done"
            line = sorted((j for j in self.jobs if j["state"] == "wait"), key=lambda j: j["ticket"])
            was_idle = not self.running()
            for me in line[:10]:
                live = [j for j in self.jobs if j["state"] in ("run", "wait")]
                if self.h.blocked_by(me, live) is None:
                    me.update(tight=self.look()[0] >= 2 or me["mem"] > self.look()[1] - self.h.RESERVE_GB)
                    me.update(state="run", waited=self.now - me["at"], since=self.now)
            alone = alone + step if line and was_idle and not self.running() else 0
            self.idle = max(getattr(self, "idle", 0), alone)
            if self.look()[1] < self.ram / 10 and self.running():        # what _guard does
                danger += 1
                worst = max(self.running(), key=lambda j: (j["tight"], j["real"]))
                if worst["tight"] and worst["real"] > self.ram / 16:
                    worst.update(state="done", stopped=True)
            self.now += step
        return danger * step


def every_mac():
    for ram, cores in MACS:
        for apps, share in APPS.items():
            for work in WORK:
                yield ram, cores, apps, share, work


def try_out(case):
    ram, cores, apps, share, work = case
    mac, wrong = Mac(ram, cores, share, f"{ram}{apps}{work}"), []
    danger = mac.run(WORK[work], 3600)
    left = [j for j in mac.jobs if j["state"] == "wait"]
    stopped = sum("stopped" in j for j in mac.jobs)
    if stopped > len(mac.jobs) / 10 and share <= 1:
        wrong.append(f"{stopped} of {len(mac.jobs)} jobs stopped for their memory")
    if left and mac.idle > 1000:
        wrong.append(f"{len(left)} of {len(mac.jobs)} jobs never started, the first wants {left[0]['mem']} GB: {mac.h.blocked_by(left[0], left)}")
    if mac.idle > 1000:
        wrong.append(f"idle for {mac.idle / 60:.0f} min with jobs waiting")
    if danger > 300:
        wrong.append(f"in danger for {danger / 60:.0f} min")
    return case, [f"{ram} GB, {apps} apps, {work}: {what}" for what in wrong], [j["waited"] for j in mac.jobs if "waited" in j], mac.idle


class AnyMac(unittest.TestCase):
    def test_nobody_leans_past_those_in_front(self):
        for ram, cores in MACS:
            mac = Mac(ram, cores, 1.0, "x")
            mac.send(0.5, 60, 1, []), mac.send(0.5, 60, 1, [])
            mac.jobs[0]["since"] = mac.now + 500             # sent later, put in front
            mac.now += 501
            self.assertIsNotNone(mac.h.blocked_by(mac.jobs[1], mac.jobs), ram)

    maxDiff = None

    def test_every_job_gets_its_turn(self):
        wrong, waits = [], {}
        with ProcessPoolExecutor(4) as pool:
            for (ram, _, apps, _, _), what, waited, idle in pool.map(try_out, every_mac(), chunksize=4):
                wrong += what
                one = waits.setdefault((ram, apps), [[], 0])
                one[0] += waited
                one[1] = max(one[1], idle)
        if "-v" in sys.argv:
            for (ram, apps), (all_, idle) in waits.items():
                print(f"{ram:4} GB, {apps:12} apps: {len(all_):4} jobs, wait median {statistics.median(all_ or [0]):5.0f} s, longest {max(all_ or [0]) / 60:5.1f} min, idle at most {idle / 60:4.1f} min")
        self.assertEqual(wrong, [])


if __name__ == "__main__":
    unittest.main()
