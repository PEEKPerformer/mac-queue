import itertools, os, sys, tempfile, time, unittest
from unittest import mock
from pathlib import Path
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
import datetime, display, gates, leftovers, network, runaway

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

    def test_one_that_leans_goes_first(self):
        self.assertTrue(gates.too_much(3, 4, 16, 2, leans=True))
        self.assertIsNone(gates.too_much(3, 4, 16, 1, leans=True))
        self.assertIsNone(gates.too_much(0.5, 1, 16, 2, leans=True))         # a small one is not what fills the Mac

class Call(unittest.TestCase):
    def who(self, *paths, held="00:00:10"):
        text = "".join(f'   pid 6(coreaudiod): [0x1] {held} PreventUserIdleSystemSleep named: "x"  \n\tCreated for PID: {n}. \n\tResources: audio-in audio-out BuiltInSpeakerDevice \n'
                       for n, _ in enumerate(paths))
        with mock.patch.object(gates, "assertions", lambda: text), mock.patch.object(gates, "_cached", lambda name, s, look: paths[int(name.split()[1])] + "\n"):
            return gates.on_call()

    def test_who_always_listens_is_no_call(self):
        path = "/Applications/Talon.app/Contents/MacOS/Talon"
        self.assertEqual(self.who(path), "Talon")
        self.assertIsNone(self.who(path, held="03:10:00"))

    def test_settings_that_make_no_sense(self):
        for name, value, want in (("MACQ_NIGHT", "22:30-6:30", (22, 6)), ("MACQ_NIGHT", "22", (23, 7)), ("MACQ_NIGHT", "", (23, 7))):
            with mock.patch.dict(os.environ, {name: value}):
                self.assertEqual(gates._setting(name, r"\s*(\d+)(?::\d+)?\s*-\s*(\d+)", (23, 7)), want)

    def test_siri_is_no_call(self):
        siri = "/System/Library/PrivateFrameworks/CoreSpeech.framework/corespeechd"
        self.assertIsNone(self.who(siri))
        self.assertIsNone(self.who("/Library/Developer/CoreSimulator/Volumes/x/mediaserverd", siri))
        self.assertEqual(self.who(siri, "/Applications/zoom.us.app/Contents/MacOS/zoom.us"), "zoom.us")
        self.assertEqual(self.who("/usr/libexec/avconferenced"), "FaceTime")
        self.assertEqual(self.who("/Applications/Google Chrome.app/Contents/Frameworks/Google Chrome Helper.app/Contents/MacOS/Google Chrome Helper"), "Google Chrome")
        self.assertEqual(self.who(""), "a program")        # it has just ended: ask again in five seconds

class Network(unittest.TestCase):
    def look(self, flags, interfaces="en0 utun3"):
        said = {"scutil": f"Network interfaces: {interfaces}\n", "ifconfig": f"en0: flags=8863<UP,RUNNING> mtu 1500\n\teflags=4100<{flags}>\n\txflags=4<WOL>\n", "ipconfig": "  Router : 172.20.10.1\n",
                "arp": "? (172.20.10.1) at 4e:7c:5f:aa:bb:cc on en0\n", "netstat": "Name Mtu Network Address Ipkts Ierrs Ibytes Opkts Oerrs Obytes Coll\nen0 1500 <Link#11> aa:bb 10 0 5000 9 0 700 0\n"}
        with mock.patch.object(gates, "_out", lambda *cmd: said[os.path.basename(cmd[0])]), mock.patch.dict(os.environ):
            os.environ.pop("MACQ_NET", None)
            return network.look()

    def test_what_macos_marks(self):
        name, mark, why, count = self.look("ACCEPT_RTADV,EXPENSIVE,ARPLL")
        self.assertEqual((name, why, count, "172" in mark), ("en0", "a hotspot", 5700, False))
        self.assertIsNone(self.look("ACCEPT_RTADV,ARPLL")[2])
        self.assertIsNone(self.look("EXPENSIVE", interfaces="utun3"))                    # nothing but a tunnel: offline

    def test_the_month_of_the_plan(self):
        day = datetime.date
        self.assertEqual(network.period(1, day(2026, 12, 31)), (day(2026, 12, 1), 1))
        self.assertEqual(network.period(15, day(2027, 1, 3)), (day(2026, 12, 15), 12))
        self.assertEqual(network.period(31, day(2027, 2, 28)), (day(2027, 2, 28), 31))    # a month without a 31st
        self.assertEqual(network.period(31, day(2027, 3, 30)), (day(2027, 2, 28), 1))

class Left(unittest.TestCase):
    def test_whose_it_is(self):
        G, h = 2**30, 3600
        every = {2: (0, 9 * h, 0, G, ["/x/claude", "--session-id", "a" * 8 + "-0000-0000-0000-000000000000"]), 3: (2, h, 0, 0, ["/bin/zsh", "-c", "x"]), 4: (3, h, 0, G, ["node", "work.js"]),
                 5: (1, 3 * h, 30, G // 2, ["node", "/w/vite"]), 6: (5, 3 * h, 0, G // 4, ["esbuild"]),               # left, with what it started
                 7: (1, 60, 0, G, ["node", "/w/young"]), 8: (1, 5 * h, 0, G, ["/Applications/Excel.app/x"]),           # just now; an app of the person
                 9: (1, 9 * h, 0, 0, ["python3", "/x/macq", "_guard"]), 10: (9, 9 * h, 0, G, ["node", "/w/job.js"]),     # a job of the queue
                 13: (1, 9 * h, 0, 0, ["/bin/pueued"]), 14: (13, 2 * h, 0, 0, ["/bin/sh", "-c", "macq _run --key x"]),        # a job that waits
                 15: (14, 2 * h, 0, G, ["Python", "-I", "/x/bin/heavy", "run", "-p", "light"]),
                 11: (1, 9 * h, 0, G, ["postgres"]), 12: (1, 9 * h, 0, G, ["node", "/w/old"])}                         # nobody's; of a session long gone
        ids = {4: "live", 5: "live", 6: "live", 7: "live", 8: "live", 10: "live", 12: "gone", 13: "live", 14: "live", 15: "live"}
        path = lambda pid: "/Applications/Excel.app/Contents/MacOS/x" if pid == 8 else "/opt/bin/node"
        with mock.patch.object(leftovers, "began", lambda pid: pid):
            found = {one["pid"]: one for one in leftovers.find(every, session_of=lambda pid: ids.get(pid, ""), path_of=path, folder_of=lambda pid: "/w/app")}
        self.assertEqual({pid: (one["name"], one["gb"], one["ended"]) for pid, one in found.items()}, {5: ("vite", 0.75, False), 12: ("old", 1.0, True)})

    def test_many_of_a_kind_are_one_line(self):
        one = lambda pid, **more: {"pid": pid, "name": "Browser", "folder": "/w/film", "gb": 2.0, "cpu": 0.0, "hours": pid, **more}
        lines = leftovers.listed([one(2), one(5), one(20), one(7, name="server.py"), one(9, cpu=1.5)], talk=lambda pid: ([], 0))
        self.assertEqual(lines[0], "3 x Browser in /w/film: 6.0 GB together, since 2 to 20 h, idle. PIDs 2 5 20")
        self.assertEqual(len(lines), 3)

    def test_who_hears_of_it(self):
        one = lambda pid, session, gb, **more: {"pid": pid, "session": session, "ended": session == "gone", "gb": gb, "cpu": 0, "folder": "/w/app", **more}
        hear = lambda ones, pressed=False, folder="/w/app": [[x["pid"] for x in part] for part in leftovers.for_session(ones, "me", lambda f: f == folder, pressed)]
        self.assertEqual(hear([one(1, "me", 0.5), one(2, "gone", 0.5), one(3, "other", 0.5)]), [[1], [2]])
        self.assertEqual(hear([one(2, "gone", 0.5)], folder="/w/site"), [[], []])                    # another project
        self.assertEqual(hear([one(1, "me", 0.15)]), [[], []])
        self.assertEqual(hear([one(1, "me", 0.15)], pressed=True), [[1], []])                        # memory is short: worth a word
        self.assertEqual(hear([one(n, "me", 0.01) for n in (1, 2, 3)]), [[1, 2, 3], []])
        self.assertEqual(hear([one(1, "me", 0.01, cpu=0.9)]), [[1], []])
        self.assertEqual(hear([one(1, "me", 5, told="me"), one(2, "me", 5, kept="the user's")]), [[], []])

    def test_reads_one_variable_of_a_real_process(self):
        import subprocess
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"], env={**os.environ, "CLAUDE_CODE_SESSION_ID": "a-session", "SECRET": "x"})
        try:
            time.sleep(0.3)
            self.assertIn(leftovers.session_of(child.pid), ("a-session", ""))          # "" for a Python of Apple's own
            self.assertIsNotNone(leftovers.began(child.pid))
        finally:
            child.kill(), child.wait()
        self.assertTrue(leftovers.is_dead(child.pid))

GB = 2**30

@mock.patch.object(runaway, "CLOSE_FOR_S", 0.2)
class Runaway(unittest.TestCase):
    def test_whose_helper(self):
        paths = {5: "/Users/x/Library/Caches/pw/webkit-1/Playwright.app/Contents/MacOS/Playwright", 7: "/Users/x/Library/Caches/pw/webkit-1/com.apple.WebKit.GPU.xpc/Contents/MacOS/g",
                 8: "/System/Library/Frameworks/WebKit.framework/x.xpc/g", 9: "/Applications/Figma.app/x"}
        every = {1: (0, 9, 0, 0, ["/sbin/launchd"]), 2: (1, 9, 0, GB, ["/x/claude"]), 3: (2, 9, 0, 0, ["/bin/zsh", "-c", "x"]), 4: (3, 9, 0, GB, ["node"]), 5: (4, 9, 0, GB, ["Playwright"]),
                 7: (1, 9, 0, 8 * GB, ["g"]), 8: (1, 9, 0, 3 * GB, ["g"]), 9: (1, 9, 0, 9 * GB, ["Figma"]), 10: (2, 9, 0, 5 * GB, ["node", "mcp.js"])}
        found = runaway.commands(every, lambda p: paths.get(p, ""), lambda p: 680)
        self.assertEqual(found, {3: (2, {3, 4, 5, 7}, False)})                                       # not the user's Figma, not the MCP server
        self.assertEqual(runaway.commands(every, lambda p: "", lambda p: 4 if p == 8 else 680)[3][1], {3, 4, 5, 8})

    def test_never_what_was_there_before(self):
        path = lambda p: {4: "/Users/x/Applications/PyCharm.app/x", 8: "/Users/x/Applications/Figma.app/x", 5: "/Users/x/pw/A.app/x", 9: "/Users/x/pw/B.app/x"}.get(p, "")
        every = {2: (0, 99, 0, 0, ["claude"]), 3: (2, 50, 0, 0, ["/bin/zsh", "-c", "x"]), 4: (3, 49, 0, 0, ["inspect"]), 5: (3, 49, 0, 0, ["a"]),
                 8: (1, 40, 0, 9 * GB, ["Figma"]), 9: (1, 5000, 0, 9 * GB, ["b"])}
        self.assertEqual(runaway.commands(every, path, lambda p: 0)[3][1], {3, 4, 5})

    def test_two_scripts_of_one_python_are_strangers(self):
        python = "/opt/homebrew/Cellar/python@3.15/3.15.3/Frameworks/Python.framework/Versions/3.15/Resources/Python.app/Contents/MacOS/Python"
        every = {2: (0, 99, 0, 0, ["claude"]), 3: (2, 50, 0, 0, ["/bin/zsh", "-c", "x"]), 4: (3, 49, 0, GB, ["Python", "eat.py"]), 9: (1, 20, 0, GB, ["Python", "my_server.py"])}
        self.assertEqual(runaway.commands(every, lambda p: python if p in (4, 9) else "", lambda p: 0)[3][1], {3, 4})
        self.assertIsNone(runaway.home_of(python))
        self.assertEqual(runaway.home_of("/Users/x/Library/Caches/ms-playwright/webkit-2370/Playwright.app/Contents/MacOS/Playwright"), "/Users/x/Library/Caches/ms-playwright/webkit-2370")

    def test_a_session_by_another_name(self):
        every = {2: (0, 99, 0, 0, ["node", "/x/cli.js"]), 3: (2, 50, 0, 0, ["/bin/zsh", "-c", "x"])}
        self.assertEqual((runaway.commands(every, lambda p: ""), set(runaway.commands(every, lambda p: "", sessions={2}))), ({}, {3}))

    def test_large_but_steady(self):
        every = {2: (0, 9, 0, 0, ["claude"]), 3: (2, 9, 0, 0, ["/bin/zsh", "-c", "x"]), 4: (3, 9, 0, 9 * GB, ["model"])}
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(runaway.check(Path(d, "s"), lambda: every, lambda: 1, 16, self.fail, wait=lambda s: None, kill=self.fail), [])

    def test_two_sessions_with_the_same_browser(self):
        path = lambda p: "/Users/x/pw/Playwright.app/x" if p in (4, 6) else "/Users/x/pw/GPU.xpc/x" if p == 7 else ""
        every = {2: (0, 99, 0, 0, ["claude"]), 3: (2, 90, 0, 0, ["/bin/zsh", "-c", "x"]), 4: (3, 88, 0, 0, ["pw"]),
                 5: (2, 20, 0, 0, ["/bin/zsh", "-c", "y"]), 6: (5, 18, 0, 0, ["pw"]), 7: (1, 17, 0, 9 * GB, ["gpu"])}
        found = runaway.commands(every, path, lambda p: 0)
        self.assertEqual((found[3][1], found[5][1]), ({3, 4}, {5, 6, 7}))

    def test_never_itself_nor_through_a_nested_session(self):
        me = os.getpid()
        every = {2: (0, 9, 0, GB, ["claude"]), 3: (2, 9, 0, 0, ["/bin/zsh", "-c", "x"]), me: (3, 9, 0, 9 * GB, ["macq"]),
                 20: (3, 9, 0, GB, ["claude", "-p"]), 21: (20, 9, 0, 0, ["/bin/zsh", "-c", "y"]), 22: (21, 9, 0, GB, ["z"])}
        found = runaway.commands(every, lambda p: "", lambda p: 0)
        self.assertEqual((found[3][1], found[21][:2]), ({3, me}, (20, {21, 22})))
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(runaway.check(Path(d, "s"), lambda: every, lambda: 2, 16, self.fail, wait=lambda s: None, kill=self.fail), [])

    def test_verdict(self):
        say = lambda *a: runaway.verdict(*a)
        self.assertEqual([say(3, 0, 16, 1), say(8.4, 3, 16, 1), say(9.5, 8.4, 16, 1)], [None, "stop", "stop"])      # the night of the WebKit runs
        self.assertEqual(say(8.4, 3, 16, 0), "watch")
        self.assertIsNone(say(10, 10, 16, 1))              # large, but it stays so: a model that is loaded
        self.assertIsNone(say(3, 1, 64, 2))
        self.assertEqual(say(12.5, 11, 16, 0), "stop")

    def test_only_what_a_session_started(self):
        looks = itertools.chain([(3, 1), (6, 3), (9, 6)], itertools.repeat((9, 9)))
        def look():
            mine, _ = next(looks)
            return {2: (0, 9, 0, 0, ["claude"]), 3: (2, 9, 0, 0, ["/bin/zsh", "-c", "x"]), 4: (3, 9, 0, mine * GB, ["eat"]), 9: (0, 9, 0, 14 * GB, ["Figma"])}
        with tempfile.TemporaryDirectory() as d:
            killed, told = [], []
            for _ in range(2):
                runaway.check(Path(d, "s"), look, lambda: 1, 16, lambda *a: told.append((a, len(killed))), wait=lambda s: time.sleep(0), kill=lambda p, s: killed.append(p))
                if killed:
                    break
        self.assertEqual((set(killed), told), ({3, 4}, [((2, 9, "eat"), 0)]))

unittest.main()
