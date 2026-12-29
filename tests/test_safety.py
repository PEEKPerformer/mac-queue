import sys, tempfile, unittest
from pathlib import Path
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
import display, gates

class Display(unittest.TestCase):
    """One entry a minute: (is the display asleep, GB compressed, GB compressed once it is awake)."""
    def play(self, minutes, away=True):
        with tempfile.TemporaryDirectory() as d:
            did, now = [], {}
            do = {"asleep": lambda: now["asleep"], "wake": lambda: (did.append("wake"), now.update(gb=now["awake_gb"])), "wait": lambda s: None,
                  "keep": lambda: did.append("keep awake"), "sleep": lambda: did.append("sleep again")}
            for asleep, gb, *awake in minutes:
                now.update(asleep=asleep, gb=gb, awake_gb=awake[0] if awake else gb)
                display.tend(Path(d, "s"), lambda: now["gb"], 16, lambda: away, do)
            return did
    def test_night_of_the_webkit_runs(self):
        self.assertEqual(self.play([(True, 12), (True, 14), (True, 18), (True, 21, 12), (True, 13)]), ["wake", "keep awake"])
    def test_ordinary_work_wakes_it_once(self):
        self.assertEqual(self.play([(True, 10), (True, 19), (True, 20), (True, 25), (True, 60)]), ["wake", "sleep again"])      # not again within the hour
        self.assertEqual(self.play([(True, 10), (True, 19)], away=False), ["wake"])
    def test_awake_or_no_display(self):
        self.assertEqual(self.play([(False, 10), (False, 90)]), [])
        self.assertEqual(self.play([(None, 10), (None, 90)]), [])
        self.assertEqual(self.play([(True, 10), (False, 40), (True, 40), (True, 45)]), [])       # counts from when it fell asleep

class TooMuch(unittest.TestCase):
    def test_the_night_of_28_december(self):
        for used, asked, level, stops in ((2.01, 1, 0, False), (2.04, 1, 0, False), (2.05, 2, 1, False), (2.5, 2, 1, False), (3.1, 3, 1, False),
                                          (2.05, 2, 2, True), (4.5, 1, 1, True), (4.5, 1, 0, False), (9, 1, 0, True), (1.9, 2, 2, False)):
            self.assertEqual(bool(gates.too_much(used, asked, 16, level)), stops, (used, asked, level))
    def test_only_the_worst_goes(self):
        self.assertIsNone(gates.too_much(3, 2, 16, 2, is_worst=False))

unittest.main()
