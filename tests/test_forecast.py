import subprocess, sys, tempfile, unittest
from pathlib import Path
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
import forecast as f

def job(i, cpu=1, mem=1, locks=(), **more): return {"id": i, "cpu": cpu, "mem": mem, "locks": list(locks), **more}
def wait(i, takes=None, after=(), **more): return job(i, takes=takes and (takes, takes), after=after, **more)

class Forecast(unittest.TestCase):
    def test_same_work(self):
        for other in ("swift build 2>&1 | tail -20", "cd /x && swift build", "cd '/x y' ; swift build > log.txt 2>&1", "swift  build | grep -v a | tail"):
            self.assertEqual(f.gist(other), "swift build", other)
        for other in ("swift build -c release", "swift build && swift test", "echo 'a | b'"):
            self.assertEqual(f.gist(other), other)
    def test_place(self):
        with tempfile.TemporaryDirectory() as d:
            run = lambda *a: subprocess.run(["git", "-C", f"{d}/a", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=/dev/null", *a], check=True, capture_output=True)
            Path(d, "a/sub").mkdir(parents=True); Path(d, "b").mkdir()
            run("init"); Path(d, "a/sub/x").touch(); run("add", "."); run("commit", "-m", "x"); run("worktree", "add", f"{d}/tree")
            here = f.likes("swift build", "n", f"{d}/a")
            self.assertEqual(here, f.likes("swift build | tail", "n", f"{d}/tree"))
            self.assertEqual(here, f.likes(f"cd {d}/a && swift build", "n", "/"))
            self.assertNotEqual(here[0], f.likes("swift build", "n", f"{d}/a/sub")[0])
            self.assertNotEqual(here[0], f.likes("swift build", "n", f"{d}/b")[0])
    def test_usual(self):
        runs = [{"like": ["a", "n"], "ran": r} for r in (900, 10, 12, 14, 11, 30)] + [{"like": ["b", "n"], "ran": 100}]
        self.assertEqual(f.usual(runs, ["a", "n"]), (12, 30))
        self.assertEqual(f.usual(runs, ["new", "b"]), (100, 100))
        self.assertIsNone(f.usual(runs, ["new", "other"]))
    def test_left(self):
        self.assertEqual([f.left((40, 60), t) for t in (0, 30, 45, 60)], [40, 10, 15, None])
        self.assertIsNone(f.left(None, 5))
    def test_starts_one_after_another(self):
        got = f.starts([job(1, cpu=3, left=20)], [wait(2, 15, cpu=4), wait(3, 40, cpu=4), wait(4, cpu=4), wait(5, cpu=4)], 4, 8)
        self.assertEqual(got, {2: 20, 3: 35, 4: 75})           # nobody knows when 4 ends, so not when 5 starts
    def test_small_job_does_not_delay_the_big_one_ahead(self):
        self.assertEqual(f.starts([job(1, cpu=2, left=20)], [wait(2, 10, cpu=3), wait(3, 5, cpu=1)], 4, 8), {2: 20, 3: 20})
        self.assertEqual(f.starts([job(1, cpu=1, left=20)], [wait(2, 10, cpu=2), wait(3, 5, cpu=1)], 4, 8), {2: 0, 3: 0})
    def test_locks_memory_and_dependencies(self):
        self.assertEqual(f.starts([job(1, locks=["xcode"], left=9)], [wait(2, 5, locks=["xcode"]), wait(3, 5, mem=8)], 4, 8), {2: 9, 3: 14})
        self.assertEqual(f.starts([job(1, left=9)], [wait(2, 5, after=[1]), wait(3, 5, after=[2])], 4, 8), {2: 9, 3: 14})
        self.assertEqual(f.starts([job(1, cpu=4, left=None)], [wait(2, 5)], 4, 8), {})
    def test_waiting_for_a_lock_keeps_no_room(self):
        sims = [wait(i, 10, mem=5, locks=["sim"]) for i in (2, 3)]
        self.assertEqual(f.starts([job(1, mem=5, locks=["sim"], left=10)], sims + [wait(9, 5, mem=3)], 4, 8), {2: 10, 3: 20, 9: 0})
        self.assertEqual(f.starts([job(1, mem=2, locks=["sim"], left=10)], [sims[0], wait(9, 5, mem=4)], 4, 8), {2: 10, 9: 20})   # 3 GB more are kept
    def test_needs(self):
        run = lambda mark, peak: {"like": [mark], "ran": 1, "peak": peak}
        self.assertEqual(f.needs([run("a", 1)], ["a"]), 2.1)               # nothing learned yet: twice as much
        steady = [run(mark, 1) for mark in "abcdefgh" for _ in range(6)]
        self.assertEqual(f.needs(steady, ["a"]), 1.2)                       # jobs here are all alike: hardly any more
        wild = [run(mark, 1 + 2 * (n % 3 == 2)) for mark in "abcdefgh" for n in range(4)]
        self.assertGreater(f.needs(wild, ["a"]), 8)                          # they are not
        self.assertEqual(f.needs(steady + [run("a", 9)] + [run("a", 2)] * 5, ["a"]), 2.2)     # old runs do not count
        self.assertIsNone(f.needs([{"like": ["a"], "ran": 1, "peak": 4, "on": "pc"}, {"like": ["a"], "ran": 1}], ["a"]))
    def test_what_kind_of_command(self):
        for command, alone in {"cargo build --release": True, "cd web && npx tsc -b": True, "./gradlew build": True, "FOO=1 go test ./...": True, "xcodebuild build": False,
                               "./build.sh": False, "npm run build": False, "cargo tauri build": False, "swift build": False}.items():
            self.assertEqual(f.is_no_xcode(command), alone, command)
        self.assertEqual([f.is_elsewhere(c) for c in ("docker compose up", "cd x && ./gradlew build", "python3 docker.py")], [True, True, False])
    def test_roughly(self):
        self.assertEqual([f.roughly(s) for s in (2, 23, 88, 91, 600, 4000)], ["5s", "25s", "90s", "2m", "10m", "1h05m"])

unittest.main()
