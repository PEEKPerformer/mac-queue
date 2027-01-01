#!/usr/bin/env python3
"""Who waits for whom in bin/heavy, and whether the reason it gives is the true one."""
import time, types, unittest

from test_any_mac import load_for


class Line(unittest.TestCase):
    def setUp(self):
        self.h, self.now = load_for(16, 8), time.time()
        self.h.ROOT = types.SimpleNamespace(glob=lambda _: [])
        self.h.pressure, self.h.free_gb, self.h.compressed = lambda: 1, lambda: 9, lambda: 0.2
        self.h.room_gb, self.h.busy = lambda: 3.5, lambda: 9

    def job(self, name, state, ago, cpu, mem, locks=(), priority=50):
        sent = int((self.now - ago) * 1e9)
        return dict(id=name, name=name, sent=sent, leans=True, takes=0, priority=priority, ticket=self.h.ticket(priority, sent), state=state,
                    since=self.now - ago, cpu=cpu, mem=mem, locks=list(locks))

    def why(self, name, jobs):
        return self.h.blocked_by(next(j for j in jobs if j["name"] == name), jobs)

    def afternoon(self):
        return [self.job("meter", "run", 790, 2, 2.2, ["ml"], 61), self.job("voice", "wait", 700, 3, 4, ["ml"], 62),
                self.job("draft", "wait", 205, 4, 4, [], 60), self.job("scene", "wait", 837, 4, 2.4, [], 55), self.job("look", "wait", 20, 4, 2.4)]

    def test_names_the_job_it_steps_back_for(self):
        self.assertEqual(self.why("look", self.afternoon()), "a job ahead (draft goes first and waits for busy CPUs)")

    def test_says_who_the_room_is_kept_for(self):
        self.assertIn("free: 2 cpu, 5.8 GB, kept for voice and 1 more ahead", self.why("scene", self.afternoon()))

    def test_cpus_ask_for_no_memory_beyond_the_budget(self):
        self.h.busy = lambda: 5
        self.assertIsNone(self.why("draft", self.afternoon()))

    def test_one_that_waited_long_does_not_step_back_for_new_ones(self):
        jobs = [self.job("first", "run", 900, 4, 2), self.job("urgent", "wait", 20, 4, 1, priority=80), self.job("patient", "wait", 400, 4, 1), self.job("new", "wait", 10, 4, 1)]
        self.assertIsNone(self.why("patient", jobs))
        self.assertIn("urgent goes first", self.why("new", jobs))

    def test_the_limit_of_a_cluster_holds(self):
        self.h.CAP_CPU, self.h.CAP_MEM, self.h.BLIND_S = 2, 9999, 10**9
        self.h.busy, self.h.room_gb, self.h.free_gb = lambda: 1e6, lambda: 0, lambda: 1e6
        for ago in (10, 400, 90000):
            jobs = [self.job("a", "run", 99999, 1, 0.01), self.job("b", "run", 99999, 1, 0.01), self.job("c", "wait", ago, 1, 0.01)]
            self.assertEqual(self.why("c", jobs), "budget (free: 0 cpu, 9999 GB)", ago)


if __name__ == "__main__":
    unittest.main()
