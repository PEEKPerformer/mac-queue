"""Other machines that take jobs: a computer reached over ssh, WSL on a Windows PC, or a SLURM cluster.

They are described in machines.json beside the history; see the README. Nothing here runs unless that file exists.
"""
import base64
import fcntl
import json
import os
import re
import shlex
import subprocess
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

# Tests set HEAVYQ_DIR. Inside a job for another machine it is that machine's ledger, and MACQ_ROOT is what it was before.
TEST = os.environ.get("MACQ_ROOT") or (None if os.environ.get("MACQ_ON") else os.environ.get("HEAVYQ_DIR"))
ROOT = Path(TEST or Path.home() / ".cache/heavyq")
KEY = re.compile(r"[0-9a-f]{8}")


def config_path():
    return (Path(TEST) if TEST else Path.home() / "Library/Application Support/mac-queue") / "machines.json"


def every():
    try:
        return {name: Machine(name, **about) for name, about in json.loads(config_path().read_text()).items()}
    except (OSError, ValueError, TypeError):        # macq health says what is wrong with it; the Mac's own queue goes on
        return {}


class Unreachable(Exception):
    pass


class Full(Unreachable):
    """The cluster takes no more jobs from this user for now."""


class Machine:
    def __init__(self, name, host, kind="ssh", wsl=None, inbox=None, dir="~/.macq", cpu=4, mem=8, jobs=None, gpu=False,
                 partition=None, gpu_partition=None, sbatch=(), busy=None, via=None, about=""):
        self.name, self.host, self.kind, self.wsl, self.dir, self.via, self.about = name, host, kind, wsl, dir, via, about
        self.inbox = inbox or [f"{dir}/inbox".replace("~/", ""), f"{dir}/inbox"]        # as scp sees it, as the shell there sees it
        self.slurm, self.gpu, self.busy_check = kind == "slurm", gpu or bool(gpu_partition), busy
        self.has = None         # the job whose files are there already
        self.partition, self.gpu_partition, self.sbatch = partition, gpu_partition, list(sbatch)
        self.cpu, self.mem = (jobs or 10**6, 9999) if self.slurm else (cpu, mem)     # SLURM shares a cluster; jobs is a limit its user may want on top

    # -- reaching it

    def _ssh(self):
        sockets = Path(f"/tmp/macq-{os.getuid()}")
        sockets.mkdir(mode=0o700, exist_ok=True)
        return ["-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=15", "-o", "ControlMaster=auto",
                "-o", "ControlPersist=180", "-o", f"ControlPath={sockets}/%C"]

    @contextmanager
    def _turn(self, what, most):
        """One question and one copy at a time to a cluster, however many jobs are there: its login node is for everybody,
        and some shut out who opens many connections at once. After `most` seconds it goes ahead, so nobody hangs on another."""
        if not self.slurm:
            yield
            return
        path = ROOT / "machines" / f"{self.name}-{what}.lock"
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w") as f:
            until = time.time() + most
            while time.time() < until:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    time.sleep(0.1)
            yield

    def raw(self, command, timeout=60):
        """A command for the login shell there, whatever that is."""
        full = ["bash", "-c", command] if self.via == "local" else ["ssh", *self._ssh(), self.host, command]
        try:
            with self._turn("long" if timeout > 60 else "ask", timeout):
                r = subprocess.run(full, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL, errors="replace")
        except subprocess.TimeoutExpired:
            raise Unreachable(f"{self.name} did not answer in {timeout}s")
        if r.returncode == 255 and self.via != "local":
            raise Unreachable(r.stderr.strip().splitlines()[-1] if r.stderr.strip() else f"{self.name} cannot be reached")
        return r

    def bash(self, script, timeout=60):
        """A bash script there. Sent as base64, since PowerShell and cmd would each read quotes their own way."""
        blob = base64.b64encode(script.encode()).decode()
        if self.wsl:
            r = self.raw(f'wsl.exe -d {self.wsl} -- bash -c "echo {blob}|base64 -d|bash"', timeout)
        else:
            r = self.raw(f"echo {blob}|base64 -d|bash", timeout)
        r.stdout = r.stdout.replace("\r\n", "\n")
        return r

    def copy(self, source, target, there):
        """there=True sends source to the inbox, False brings it from there."""
        if self.via == "local":
            home = str(Path.home())
            pair = [source, f"{home}/{target}"] if there else [f"{home}/{source}", target]
            r = subprocess.run(["cp", *pair], capture_output=True, text=True)
        else:
            pair = [source, f"{self.host}:{target}"] if there else [f"{self.host}:{source}", target]
            with self._turn("long", 600):
                r = subprocess.run(["scp", "-q", *self._ssh(), *pair], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if r.returncode:
            raise Unreachable(f"copying to or from {self.name} failed: {r.stderr.strip()[-300:]}")

    # -- one job

    def start(self, key, command, bundle=None, cpu=1, mem=1, gpu=False, seconds=3600, name="job"):
        assert KEY.fullmatch(key)
        blob = base64.b64encode((command + "\n").encode()).decode()
        ready = self.bash(f"""set -e
mkdir -p {self.dir} {self.inbox[1]}
find {self.dir} -maxdepth 1 -type d -name '{"[0-9a-f]" * 8}' -mtime +7 -exec rm -rf {{}} +
mkdir -p {self.dir}/{key}/work; cd {self.dir}/{key}; echo {blob}|base64 -d > cmd.sh; pwd; cat jobid pid 2>/dev/null || true""")
        if ready.returncode:
            raise RuntimeError(f"{self.name} could not take it: {ready.stderr.strip()[-300:]}")
        folder, *before = ready.stdout.strip().splitlines()
        if before:              # it did start, only the answer got lost on the way: never start it twice
            return before[0] if self.slurm else key
        if bundle and self.has != key:
            self.copy(str(bundle), f"{self.inbox[0]}/{key}.tgz", True)
            self.has = key
        unpack = f"tar xzf {self.inbox[1]}/{key}.tgz -C work && rm -f {self.inbox[1]}/{key}.tgz\n" if bundle else ""
        body = f"""cd {folder} || exit 1
{unpack}cd work; began=$(date +%s)
{{}}bash -l ../cmd.sh
code=$?; echo $(( $(date +%s) - began )) > ../ran; echo $code > ../exit.tmp; mv ../exit.tmp ../exit; exit $code
"""
        if self.slurm:
            part = self.gpu_partition if gpu else self.partition
            head = ["#!/bin/bash", f"#SBATCH --job-name=macq-{key}", f"#SBATCH --comment={shlex.quote(name[:40])}", f"#SBATCH --output={folder}/log",
                    f"#SBATCH --cpus-per-task={cpu}", f"#SBATCH --mem={max(1, round(mem))}G", f"#SBATCH --time={max(1, round(seconds / 60))}"]
            head += [f"#SBATCH --partition={part}"] * bool(part) + ["#SBATCH --gres=gpu:1"] * gpu
            head += [f"#SBATCH {o}" for o in self.sbatch if not (gpu and o.startswith("--exclude"))]
            sent = self._write(folder, "job.sh", "\n".join(head) + "\n" + body.replace("{}", "")) or self.bash(f"cd {folder} && sbatch --parsable job.sh | cut -d ';' -f 1 > jobid.tmp && [ -s jobid.tmp ] && mv jobid.tmp jobid && cat jobid")
            if sent.returncode and re.search(r"(Max|Grp)SubmitJob", sent.stderr):
                raise Full(f"{self.name} takes no more of your jobs for now")
            if sent.returncode:
                raise RuntimeError(f"sbatch refused it: {sent.stderr.strip()[-500:]}")
            return sent.stdout.strip()
        keep_off = f"taskset -c 0-{self.cpu - 1} " if self.wsl else ""      # leaves the rest of the PC responsive
        self._write(folder, "job.sh", f"#!/bin/bash\necho $$ > {folder}/pid\nexec > {folder}/log 2>&1\n" + body.replace("{}", f"nice -n 10 {keep_off}"))
        if self.wsl:
            # Started by Windows itself: what ssh starts there ends with the connection, and WSL stops when no wsl.exe is left.
            line = f"wsl.exe -d {self.wsl} -- setsid -w bash {folder}/job.sh"
            ps = f"$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{{CommandLine='{line}'}}; exit $r.ReturnValue"
            sent = self.raw("powershell -NoProfile -EncodedCommand " + base64.b64encode(ps.encode("utf-16-le")).decode())
        else:
            sent = self.bash(f"setsid nohup bash {folder}/job.sh > /dev/null 2>&1 < /dev/null & sleep 0.2")
        if sent.returncode:
            raise RuntimeError(f"{self.name} did not start it: {(sent.stderr or sent.stdout).strip()[-300:]}")
        return key

    def _write(self, folder, name, text):
        blob = base64.b64encode(text.encode()).decode()
        r = self.bash(f"echo {blob}|base64 -d > {folder}/{name}")
        if r.returncode:
            raise Unreachable(r.stderr.strip()[-300:])

    def look(self, key, remote, offset):
        """(state, exit code or None, seconds it ran, new log text, new offset). States: waiting: ..., running, ended, lost."""
        # A busy or sleeping machine takes its time to begin: without a pid yet, a young job is not lost.
        ask = (f"squeue -h -j {remote} -o '%T %r' 2>/dev/null" if self.slurm else
               'if [ -s pid ]; then kill -0 $(cat pid) 2>/dev/null && echo RUNNING; elif [ -n "$(find . -maxdepth 0 -mmin -3)" ]; then echo STARTING; fi')
        r = self.bash(f"""cd {self.dir}/{key} || exit 9
state=$({ask}); echo "$(cat exit 2>/dev/null)|$(cat ran 2>/dev/null)|$state"; tail -c +{offset + 1} log 2>/dev/null | head -c 200000""")
        if r.returncode == 9 or not r.stdout:
            return "lost", None, 0, "", offset
        head, _, text = r.stdout.partition("\n")
        code, ran, state = (head.split("|", 2) + ["", ""])[:3]
        offset += len(text.encode())
        if code.strip().isdigit():
            return "ended", int(code), int(ran or 0), text, offset
        if state.startswith(("RUNNING", "COMPLETING")):
            return "running", None, 0, text, offset
        if state == "STARTING":
            return "starting", None, 0, text, offset
        if state:
            word, _, reason = state.partition(" ")
            return f"SLURM: {word.lower()}{', ' + reason if reason not in ('', 'None') else ''}", None, 0, text, offset
        return "lost", None, 0, text, offset

    def verdict(self, remote):
        """What SLURM says of a job that left the queue without writing its exit code."""
        r = self.bash(f"sacct -X -n -P -j {remote} -o State,ExitCode,ElapsedRaw | head -1")
        return r.stdout.strip()

    def stop(self, key, remote):
        if self.slurm:
            self.bash(f"scancel {remote}")
        else:
            self.bash(f"p=$(cat {self.dir}/{key}/pid) && kill -TERM -- -$p; sleep 3; kill -KILL -- -$p 2>/dev/null; true")

    def bring(self, key, paths, into):
        """Fetches paths from the job's folder into a local folder of their own, so nothing here is overwritten."""
        names = " ".join(shlex.quote(p) for p in paths)
        r = self.bash(f"cd {self.dir}/{key}/work && tar czf {self.inbox[1]}/{key}-out.tgz -- {names}", timeout=600)
        if r.returncode:
            raise RuntimeError(f"nothing to bring back: {r.stderr.strip()[-300:]}")
        into = Path(into)
        into.mkdir(parents=True, exist_ok=True)
        local = into / f".{key}.tgz"
        self.copy(f"{self.inbox[0]}/{key}-out.tgz", str(local), False)
        subprocess.run(["/usr/bin/tar", "xzf", str(local), "-C", str(into)], check=True)
        local.unlink()
        self.bash(f"rm -f {self.inbox[1]}/{key}-out.tgz")

    def clean(self, key):
        assert KEY.fullmatch(key)
        self.bash(f"rm -rf {self.dir}/{key}")

    # -- the cluster as a whole

    def when(self, cpu, mem, gpu, seconds):
        """Seconds until SLURM would start such a job, by its own guess."""
        part = self.gpu_partition if gpu else self.partition
        args = [f"--cpus-per-task={cpu}", f"--mem={max(1, round(mem))}G", f"--time={max(1, round(seconds / 60))}", *[o for o in self.sbatch if not gpu or not o.startswith("--exclude")]]
        args += [f"--partition={part}"] * bool(part) + ["--gres=gpu:1"] * gpu
        r = self.bash(f"date +%Y-%m-%dT%H:%M:%S; sbatch --test-only {shlex.join(args)} --wrap true 2>&1")
        times = [datetime.fromisoformat(t) for t in re.findall(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", r.stdout)]
        return max(0, (times[1] - times[0]).total_seconds()) if len(times) > 1 else None      # both by the cluster's clock

    def all_mine(self):
        """Every job the user has there, as SLURM lists them. One question a minute at most, whoever asks."""
        from gates import shared

        def look():
            try:
                r = self.bash("squeue --me -h -r -o '%i|%A|%F|%j|%T|%r|%M|%L|%P'", timeout=25)
                return {"jobs": [line.split("|") for line in r.stdout.splitlines() if line.count("|") >= 8], "error": None}
            except Unreachable as e:
                return {"jobs": [], "error": str(e)}
        return shared(ROOT / "machines" / f"{self.name}-view.json", 60, look)


def busy(name):
    from gates import shared
    m = every().get(name)
    if m is None or not m.busy_check:
        return None

    def look():
        try:
            return m.raw(m.busy_check, timeout=25).stdout.strip().splitlines()[-1:] or [None]
        except Unreachable as e:
            return [str(e)]
    said = shared(ROOT / "machines" / f"{name}-busy.json", 30, look)[0]
    return f"until {name} is free: {said}" if said else None


def summary(view):
    """The cluster's jobs, grouped: an array of 200 is one line."""
    groups = {}
    for one, _, first, name, state, reason, ran, left, part in view["jobs"]:
        g = groups.setdefault((first, name, state, reason if state not in ("RUNNING",) else ""), {"n": 0, "left": left, "ran": ran, "part": part})
        g["n"] += 1
    return [{"id": first, "name": name, "state": state, "reason": "" if reason == "None" else reason, **g} for (first, name, state, reason), g in groups.items()]


def pack(paths, cwd, into, limit=2 * 2**30):
    """Bundles files for a job. From a git repository only what git would: no ignored files, which is where secrets tend to be."""
    cwd, files = Path(cwd).resolve(), []
    for given in paths:
        path = (cwd / given).resolve()
        if path != cwd and cwd not in path.parents:
            raise ValueError(f"{given} is outside this folder; go to the folder that holds everything the job needs")
        if not path.exists():
            raise ValueError(f"no file or folder {given}")
        inside = str(path.relative_to(cwd))
        if path.is_file():
            files.append(inside)
            continue
        git = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z", "--", inside], cwd=cwd, capture_output=True, text=True)
        found = [f for f in git.stdout.split("\0") if f] if git.returncode == 0 else []
        files += found or [str(p.relative_to(cwd)) for p in path.rglob("*") if p.is_file() and ".git" not in p.relative_to(cwd).parts]
    files = [f for f in dict.fromkeys(files) if (cwd / f).is_file()]
    size = sum((cwd / f).stat().st_size for f in files)
    if size > limit:
        raise ValueError(f"{size / 2**30:.1f} GB is too much to send with a job; copy it there first and use its path")
    if not files:
        raise ValueError("nothing to send")
    subprocess.run(["/usr/bin/tar", "czf", str(into), "--no-xattrs", "--no-mac-metadata", "--null", "-T", "-"], cwd=cwd, input="\0".join(files), text=True, check=True,
                   env={**os.environ, "COPYFILE_DISABLE": "1"})
    return len(files), size
