import json, os, sys, tempfile, unittest
from pathlib import Path
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
import programs as p

GB = 2**30

class Programs(unittest.TestCase):
    def test_names(self):       # tests/mod.test.tsx holds hooks/heavy.ts to the same names
        for line, name in {
            "node /x/node_modules/.bin/jest src/a": "jest", "/usr/bin/swift build -c release": "swift build", "npm run build": "npm run build",
            "npm test": "npm test", "/opt/bin/python3.12 -u render.py --all": "render.py", "python3 -m pytest -q": "pytest", "/bin/bash ./build.sh": "build.sh",
            "python3 -c x": None, "/bin/zsh -c x": "", "npm exec jest": "", "uv run x.py": "", "node --max-old-space-size=9 a/tsc --noEmit": "tsc", "make all": "make all",
            "python3 -W ignore count.py": "count.py", "node -r ./setup.js run.js": "run.js",
        }.items():
            self.assertEqual(p.key(line.split()), name, line)

    def test_look(self):
        found = p.look({
            1: (0, 9999, 5, GB, ["/x/claude"]), 2: (1, 20, 0, 0, ["/bin/zsh", "-c", "npx", "jest"]), 3: (2, 20, 0, 0, ["npm", "exec", "jest"]),
            4: (3, 20, 100, GB, ["node", "/a/.bin/jest"]), 5: (4, 20, 250, GB, ["node", "/a/worker.js"]),       # its workers count with it
            6: (1, 9999, 0, GB, ["node", "/a/some-mcp-server.js"]),                                              # not a command
            7: (0, 50, 0, 0, ["Python", "/x/macq", "_guard"]), 8: (7, 50, 0, 0, ["/bin/zsh", "-c", "x"]), 9: (8, 50, 90, 3 * GB, ["/b/blender", "-b"]),
            10: (0, 50, 90, 3 * GB, ["/b/firefox"]), 11: (1, 5, 0, 0, ["/bin/zsh", "-c", "x"]), 12: (11, 4000, 0, GB, ["/x/tool"]),
            13: (1, 5, 0, 0, ["/bin/zsh", "-c", "x"]), 14: (13, 9, 0, GB, ["/bin/sh", "run.sh"]),
        }, lambda pid: {4: "/w/app", 14: "/w/film"}.get(pid, ""))
        self.assertEqual(found, {"app: jest": (2, 3.5, False), "jest": (2, 3.5, False), "blender": (3, 0.9, False), "tool": (1, 0, True), "film: run.sh": (1, 0, False)})
        self.assertEqual(Path(p.cwd(os.getpid())).resolve(), Path.cwd().resolve())

    def learned(self, looks, name="tool", ram=16, crowded=False):
        with tempfile.TemporaryDirectory() as d:
            for look in looks:
                p.learn(Path(d, "f"), {name: (*look, False) if len(look) == 2 else look}, 1e9, ram, 8, crowded)
            return json.loads(Path(d, "f").read_text()).get(name, {}).get("is")

    def test_judge(self):
        self.assertIsNone(self.learned([(3, 1)] * 2))                       # too few looks
        self.assertEqual(self.learned([(0.1, 1), (3, 1), (3, 1), (3, 1)]), "heavy")
        self.assertEqual(self.learned([(3, 1)] * 3, ram=64), None)          # the same program on a larger Mac
        self.assertEqual(self.learned([(5, 1)] * 3), "huge")
        self.assertEqual(self.learned([(0.7, 6)] * 3), "heavy")
        self.assertEqual(self.learned([(0.2, 0.6)] * 6), "light")
        self.assertIsNone(self.learned([(0.2, 0.6)] * 5))
        self.assertIsNone(self.learned([(0.2, 0.6)] * 9, crowded=True))     # starved, not small
        self.assertIsNone(self.learned([(0.2, 0.6)] * 9 + [(0.9, 0.6)]))
        self.assertEqual(self.learned([(3, 0.1, True)] * 3), "server")
        self.assertEqual(self.learned([(3, 1, True)] * 9), "heavy")         # long and at work: a render, not a server
        self.assertEqual(self.learned([(3, 0, True)] * 9, crowded=True), "heavy")
        self.assertEqual(self.learned([(3, 1)], name="next dev"), "server")
        self.assertIsNone(self.learned([(0, 0)] * 9))

unittest.main()
