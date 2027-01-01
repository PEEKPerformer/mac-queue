# mac-queue

A Slurm-style job queue for your Mac, as a Claude Code mod.

Claude Code sessions cannot see each other. Each one starts a build, a render or a local model
as if it had the Mac to itself, and together they run it out of memory. This mod gives them one
shared queue and tells each session what the others are running.

![Two Claude sessions are asked to run swift build while a render holds three of the four CPUs. Session 1, whose user will look tomorrow, sends its build with priority 20. Session 2, whose user has a demo in 5 minutes, sees that and sends its own with priority 90. The /macq pane lists the order, the reasons and when each job will start. The demo build runs first and passes, then the other one starts.](docs/demo.gif)

The recording shows two real sessions side by side in time, played faster and with the folder paths
shortened.

## Install

Tell Claude:

> Install https://github.com/PEEKPerformer/mac-queue for me. Follow its INSTALL.md, and fit it to this Mac.

Claude looks at your Mac, tells you what is going to change, asks what it cannot find out, installs it and
shows you that it works. [INSTALL.md](INSTALL.md) is what it follows. It is short, so read it first if you like.

By hand you need macOS, [Homebrew](https://brew.sh) and Claude Code 2.1.333 or later:

```bash
brew install pueue       # on an Intel Mac Homebrew builds it, which takes a while
claude plugin marketplace add PEEKPerformer/mac-queue
claude plugin install mac-queue@mac-queue
```

Then ask Claude in a new session to run `macq setup` and `macq demo`. Sessions that are open already join
in after `/reload-plugins`.

### What it changes on your Mac

- `macq setup` adds a login service that runs [pueue](https://github.com/Nukesor/pueue), and a group named
  `macq` in it. It replaces a pueue service of Homebrew, because macOS gives those the CPUs last: on a busy
  Mac jobs ran six times slower that way. `macq setup --dry-run` lists every change first.
- Its records and settings are in `~/Library/Application Support/mac-queue` and `~/.cache/heavyq`. Nothing
  leaves your Mac, unless you send a job to another machine.
- In every session it refuses heavy commands and tells Claude to queue them. What you type in your own
  terminal is never held.
- It can stop a command outside the queue that is about to use up the memory
  ([Runaway commands](#runaway-commands)), and wake a sleeping display
  ([The sleeping display](#the-sleeping-display)). Both can be switched off.

`macq off` switches all of it off at once. `macq setup --remove` undoes the setup and prints the lines for
the rest.

### Permissions

Claude asks for permission as for any other command. To be asked less, allow what only looks, with
`/permissions`: `Bash(macq queue:*)`, `Bash(macq wait:*)`, `Bash(macq log:*)` and `Bash(macq board:*)`.
Do not allow `Bash(macq:*)`: `macq submit` runs any command it is given, so that would allow them all.

## What it does

- **Blocks heavy commands.** When Claude starts `xcodebuild`, Whisper, Blender, a Remotion
  render, or a Swift, Cargo or Docker build directly, the mod refuses. It tells Claude what is
  already running on the Mac and how to queue the command. It holds test runners, type checks and
  video encoding only while the Mac is short on memory.
- **Learns what is heavy on your Mac.** The list it starts with fits nobody exactly. See
  [What it learns](#what-it-learns).
- **Lets the sessions sort out who goes first.** Each one sets its own priority and says why. See
  [Priority](#priority).
- **Starts a job when it fits.** It is strict about memory, because running out is what brings a Mac
  down, and relaxed about CPU, because sharing it only makes jobs slower. See
  [What decides](#what-decides).
- **Learns how long jobs take.** After a job has run once, the queue shows how long is left and when
  each waiting job will start, so Claude can tell you whether a build will be ready in time.
- **Knows when you are there.** Nothing starts while you are on a call or presenting, and
  low-priority jobs wait until you step away. See [You and the night shift](#you-and-the-night-shift).
- **Reaches your other machines.** Send long jobs to a computer you can reach with ssh or to a SLURM
  cluster. See [Other machines](#other-machines).
- **Tells Claude when a job ends.** Claude waits in the background instead of polling. Jobs keep
  running after the session that sent them closes.
- **Gives the sessions a board.** They can tell each other what they run into, and every post
  expires. See [The board](#the-board).
- **Shows you the queue.** A line above the prompt appears while jobs are live. `/macq` opens a
  pane where you can read a log, cancel a job or put it first. Escape closes the pane and lets Claude go
  on; the next Escape stops Claude, as always.
- **Steps aside when the queue is down.** If pueue is missing or stopped, commands run as they
  would without the mod, and it tells you once how to start pueue.

## Usage

Claude uses the `macq` command by itself. `macq setup --terminal` makes it a command in your own
terminal too.

Submit two jobs, the second to start once job 0 succeeds:

```bash
macq submit -n render --cpu 3 --mem 4 --time 2h -- 'npx remotion render Main out.mp4'
macq submit -n upload --after 0 -- 'rsync out.mp4 server:'
```

| Command | What it does |
|---|---|
| `macq queue` | Lists running, waiting and recent jobs, with the reason each one waits |
| `macq wait ID` | Blocks until the job ends, then exits with the job's code |
| `macq log ID` | Prints the output so far |
| `macq start ID` | Starts a job now that waits for memory, with `--why REASON` |
| `macq continue ID` | Lets a paused job go on, with `--mem N --why REASON` |
| `macq cancel ID` | Stops a job or takes it out of the queue |
| `macq move ID` | Changes a waiting job's place, with `--priority N --why REASON` or `--first` |
| `macq where -- COMMAND` | Says when each machine would start and finish a job |
| `macq night` | Shows how the jobs for the night went |
| `macq resume` | Starts the queue again after a restart paused it |
| `macq blocks` | Lists the commands the mod refused, and the ones skipped past it |
| `macq stats` | Sums up the last days: jobs, waiting, what the mod costs, how the Mac fared |
| `macq doctor` | Lists the facts about the Mac, what is installed and what is still to do |
| `macq setup` | Starts pueue as a service of its own, or repairs it. `--dry-run` only lists the changes, `--remove` undoes them |
| `macq demo` | Shows with a harmless job that it works |
| `macq config` | Lists the settings and why they are so; `macq config NAME VALUE --why REASON` changes one |
| `macq health` | Says whether everything works; exits with 1 if not |
| `macq off`, `macq on` | Has every session stand aside at once, or join in again |
| `macq post TEXT --for 2h` | Tells the other sessions something, for a while |
| `macq left` | Lists what sessions started and left running; `--stop PID...` or `--keep PID --why REASON` decides about them |
| `macq network` | Says whether the connection has a data plan and how much of it is used |
| `macq board` | Lists what is posted; `--remove N` takes a post down |
| `macq note TEXT` | Leaves a note about the queue itself, for whoever looks after it |
| `macq notes` | Lists the open notes; `--done N` closes one |

Instead of `--cpu` and `--mem`, you can name a profile with `-p`. Two jobs that share a lock do
not run at the same time.

| Profile | CPU | Memory | Locks |
|---|---|---|---|
| `light` (default) | 1 | 1 GB | none |
| `build` | 4 | 4 GB | Xcode |
| `sim` | all | 5 GB | simulator |
| `test` | all | 5 GB | Xcode, simulator |
| `ml` | 4 | 6 GB | ML |

A profile never asks for more than the whole budget.

## Priority

No scheduler decides whose work matters. The session that sends a job gives it a priority from 0
to 100, where 50 is normal, and a one-line reason:

```bash
macq submit -n figures --priority 80 --why "talk at 2 pm" -- 'python3 figures.py'
```

- Claude sees what is waiting, and why, before it picks a number.
- Any session can move any waiting job if it says why. The session that sent the job is told.
- You overrule all of them. Press **First** in the pane or run `macq move ID --first`, and no
  session can move that job again.
- A running job is never stopped to make room.

The idea comes from Jane Street, where people
[bid for time on the compute cluster](https://signalsandthreads.com/building-a-data-warehouse-from-scratch/)
and may change each other's bids, trusting everyone to act for the whole firm. Your sessions all
work for you, so this version has reasons where theirs has money.

## What decides

A queue can fail in two ways: the Mac crashes, or it sits idle while jobs wait. `macq stats` counts
both.

- **Memory is strict.** Jobs share a budget. Beyond it another one starts only if its memory is
  really free, counting only pages that are unused or can be read from disk again.
- **CPU is not.** If the CPUs are not all busy, another job starts although the budget is used up,
  one at a time, so that each look sees what the last one did. After five minutes a job no longer
  waits for CPUs at all, since work outside the queue does not wait either.
- **The reason names names.** A job that waits says for what: which job goes first, or whose memory is
  kept free. So a session can judge whether that is right, and move or start its job if it is not.
- **What a job used counts more than what it asked for.** From its second run on, the queue sets aside
  the memory it took before. How much to spare it learns from its own misses on your Mac. What it asked for stays the limit its session is
  asked about.
- **A queued job is not a slower job.** It runs like any other command. Only jobs with a priority under
  30 and those for the night take what CPU time is left over.
- **Seconds go first.** A job that is known to be over in 30 seconds starts as soon as its memory is
  there, one at a time.
- **Small jobs go on when memory is short.** macOS can report memory pressure for hours without a single
  job running, only from the apps that are open. Then a job of up to a sixteenth of the Mac's memory may
  start, alone and only if that memory is there.
- **A larger one waits, but not for ever.** The more memory it wants, the longer it waits, five minutes
  at most. Then the first in line starts all the same if nothing else runs, and macOS makes room by
  compressing what the open apps do not use. If they could hardly make enough, it waits fifteen minutes.
  Its session may start it sooner. See [Who decides](#who-decides).
- **Small jobs do not cut in.** If the job in front only waits for CPUs, those behind it leave the next
  free ones to it.
- **A job that waits for a lock blocks nobody else.** Those behind it may go ahead if they fit.

## Who decides

The queue knows the Mac. The agent knows the work: who waits for the result, how far a job is, whether half
of it would do, what it left open. So where a rule would have to guess, the agent reads the facts and the
choices, and decides:

- **A job waits for memory, and no other job is in the way.** Its session reads what holds the memory,
  what the job took before and how such starts went lately. It can start the job at once, wait, make it
  smaller, free memory or send it elsewhere.
- **A job takes far more than it asked for, or the Mac runs out.** It is paused, not stopped. Its session
  can let it go on with a new limit, wait for room, or end it.
- **Priority** is the sessions' own to set and to argue about. See [Priority](#priority).

Every choice needs a reason, and the record of how it went is part of the facts next time. If nobody
answers, something sensible happens by itself. Rules alone decide only what goes faster than anybody can
think: a command that fills the memory in seconds, or a Mac about to crash.

## What it learns

Nothing here needs tuning by hand. The queue watches and adjusts:

- **Programs.** Once a minute it looks at what the commands of your sessions take. A program that
  turns out to be heavy is held for the queue although nobody listed it, such as your own render
  script. A listed one that turns out to be small is no longer held. What counts as heavy depends on
  the memory of your Mac. It learns for each folder, since `run.sh` or `npm run build` is something else
  in the next project. `macq learned` shows the table.
- **Commands.** If the same command in the same folder was over in seconds the last times, it is let
  through. Servers and watchers, which never end, are never held.
- **Memory and time.** From its second run on, a job is booked by what it used before, and the queue
  knows how long it takes.

A few programs, such as `xcodebuild`, always go through the queue, whatever it has seen. They are in
the [`hooks/heavy.ts` file](hooks/heavy.ts).

## Configuration

`macq config` lists the settings, what each one does and why it is as it is. A change holds for every
session at once and survives updates:

```bash
macq config night 0-8 --why "I go to bed around midnight"
macq config shows "Deckset" --why "my talks"
macq config night --default
```

| Setting | Default | What it does |
|---|---|---|
| `memory` | half the Mac's | GB that all jobs together may book, and the most one job gets |
| `cpus` | all but four, at least two | CPUs that all jobs together may book |
| `night`, `away` | `23-7`, `5` | when night jobs run, and after how many minutes you count as away |
| `calls` | `on` | hold new jobs back while you are on a call or presenting |
| `shows`, `listeners` | none | more apps you present with, and apps whose use of the microphone is no call |
| `runaways`, `display` | `on` | stop [runaway commands](#runaway-commands), wake [the sleeping display](#the-sleeping-display) |
| `data` | none | GB a month on [metered connections](#metered-connections) |
| `simulators` | none | start of the names of simulators to shut down after each job that used one |

To run one blocked command anyway, put `MACQ_SKIP=1` in front of it.

`macq blocks` lists what was blocked and what was skipped. The log holds the time, the
folder's name and the heavy part of each command. It stays on your Mac, in
`~/Library/Application Support/mac-queue/blocks.jsonl`, and you can delete it at any time.

## You and the night shift

- While the microphone is in use, or Keynote, PowerPoint or Figma is presenting, no job starts. Running
  jobs go on. `macq queue` names the program that has the microphone. Siri and simulators do not count.
  Name other apps you present with in `macq config shows`. A program that holds
  the microphone for more than three hours, such as a dictation tool, does not count either.
- A job with a priority under 30 starts only after you have left the keyboard for five minutes or
  locked the screen.
- A job sent with `--tonight` starts between 23:00 and 7:00, once you are away. In the morning a line
  above the prompt says what passed and what failed.
- A job you put first starts regardless.

The Mac has to stay on for that. The pane says whether it does, also with the lid closed, for example
because [Amphetamine](https://apps.apple.com/app/amphetamine/id937984704) keeps it awake, and Claude
is told when that changes.

`macq config away` sets the minutes until you count as away, and `macq config night` the hours, such as `22-6`.

## Other machines

Describe them in `~/Library/Application Support/mac-queue/machines.json`:

```json
{
  "studio": { "host": "studio", "cpu": 12, "mem": 24, "gpu": true },
  "pc": {
    "host": "pc", "wsl": "Ubuntu", "cpu": 12, "mem": 12, "gpu": true,
    "inbox": [".macq/inbox", "/mnt/c/Users/me/.macq/inbox"],
    "busy": "powershell -File C:\\Users\\me\\busy.ps1"
  },
  "cluster": { "host": "login", "kind": "slurm", "dir": "/scratch/me/.macq", "partition": "general", "gpu_partition": "gpu" }
}
```

`host` is a name from your ssh config that connects without a password.

| Setting | Meaning |
|---|---|
| `cpu`, `mem` | What jobs may use there, in CPUs and GB |
| `gpu` | It has a GPU for jobs, used by one job at a time |
| `dir` | Where jobs live there, `~/.macq` by default |
| `wsl` | A Windows PC: the WSL distribution to run in |
| `inbox` | On Windows, the same folder as scp sees it and as WSL sees it |
| `busy` | A command to run there that prints a reason while the machine should be left alone |
| `kind` | `slurm` for a cluster |
| `partition`, `gpu_partition`, `sbatch` | For SLURM: where jobs go, and a list of extra `sbatch` options |
| `jobs` | For SLURM: how many jobs macq may have there at once, if you want a limit of your own. Without it they all go to SLURM right away |

Then send a job, with the files it needs and the results you want back:

```bash
macq submit --on pc --gpu --send images --bring masks -- 'uv run --with cellpose segment.py images masks'
```

- The job goes on if the Mac sleeps or the connection drops; macq picks it up again.
- From a git repository, `--send` leaves out ignored files. Results land in `macq-results`.
- On a cluster SLURM decides what starts when. Your jobs go there at once, so that they gather waiting
  time; if SLURM takes no more of yours for now, the rest follow when it does. For a sweep of many jobs
  alike, a SLURM job array costs the cluster and your Mac less than as many macq jobs.
- `macq queue` lists your other jobs there too. macq asks the cluster one question at a time.
- A machine's folder for a job is deleted when the job succeeds or is cancelled, and after a week if
  it failed.

## The board

Some things matter to every session but only one of them knows: the simulator hangs, port 3000 is
taken, somebody is rebasing the shared branch. A session can post it, and the others read it at the
start of their next turn or before their next command:

```bash
macq post 'The iOS simulator hangs on boot, I am resetting it' --for 30m
```

- Every post expires, after three days at most. What stays true for good belongs in a `CLAUDE.md`.
- With `--project`, only sessions in the same git repository see it.
- If a post is taken down early, the sessions that read it are told.
- You can post too, for example `macq post 'Recording until 3, keep it quiet' --for 1h`. The pane
  lists all posts, and you can remove any of them.

A post goes into the context of your other sessions, so a session that was misled, say by a web
page, could mislead the others. Posts are therefore short, carry the name of the folder they came
from, and are given to Claude as reports, not instructions. Each time Claude reads one, a line in
the transcript shows you what it said.

## Notes from the sessions

Your sessions use the queue more than you do, so they are asked to say when it gets in the way: a
quick command was refused, an estimate was far off, a message made no sense. They leave a note with
`macq note` and carry on. The pane shows how many are open, and `macq notes` lists them.

Notes stay on your Mac, in `~/Library/Application Support/mac-queue/notes.jsonl`. If one describes a
bug in mac-queue, please [open an issue](https://github.com/PEEKPerformer/mac-queue/issues) with it.

## The sleeping display

If a program keeps drawing while the display sleeps, macOS can hold on to every frame, even after the
program has ended. Browser tests with WebKit filled 60 GB that way in one night on a Mac with 16 GB,
which brings it close to a crash. All of it was freed within seconds of the display waking.

So when memory piles up behind a sleeping display, the queue wakes it. If that frees memory, the
display stays on for ten minutes; if not, it goes back to sleep and is left alone for an hour. Set
`macq config display off` to turn this off. With the lid closed there is no display to wake.

## Runaway commands

A command that Claude runs directly, outside the queue, can still fill the memory by itself. Once a
minute the queue looks at how fast the commands of your sessions grow, and every five seconds when
one grows by gigabytes. It counts helpers that macOS starts for them, such as the graphics process of
a test browser.

It stops a command only if that takes more than half of the Mac's memory, is still growing, and the
Mac is already short. The session is told what happened. Programs you started yourself are never
touched. `macq config runaways off` turns this off.

## What sessions get to hear

Every note costs a session some attention, and a note that only worries it makes it timid. So each one says what
is true and what can be done about it, once, and nothing is said about what is as usual. Next to the board, the
jobs and what is described below, a session hears:

- **Who else is here.** If another Claude works in the same project, it is introduced by name, so that the two can
  write to each other. Jobs and posts carry the name of their session too.
- **Whether the Mac stays on** with the lid closed, when that changes.
- **When the disk fills up**, with the one thing it can do: delete files of its own that it is done with.

## What sessions leave running

A test server, a browser or a daemon that a command detached goes on when nobody remembers it. Once a minute
the queue looks for programs that a Claude session started and that no session holds any more. The session
that started them reads what they are, how much memory they take, since when, and whether anybody is
connected to them. If that session has ended, the next one in the same project hears of it. It is said once,
and only if it is worth a word: 0.3 GB together, a CPU at work, or three programs.

Then the agent decides, since only it can find out what the program was for:

- `macq left` lists them all. `macq left --stop PID...` ends them, unless somebody is connected.
- `macq left --keep PID --why REASON` leaves it alone, and nobody is asked again.

Nothing is ended by itself. Apps in your Applications folder are never listed, even if an agent opened them.
To tell whose a program is, the queue reads one variable of its environment, the number of the session.

## Metered connections

On a phone's hotspot a session that installs packages or fetches a model can use up the month's data in an
afternoon, and nothing tells it so. macOS marks an iPhone's hotspot and a network in Low Data Mode. While
the Mac is on one, every session reads that data costs the user something, how much of the plan is used and
how many days are left, and is asked to look at sizes first and to put off what can wait. It hears again
when a fifth is left, when the plan is used up, and when the connection is over.

```bash
macq config data 8 --why "my phone's plan"      # GB a month; "8 from 15" if its month starts on the 15th
macq network                                    # what is used so far
macq network --metered --why "travel router"    # for a network that macOS does not know; remembered
```

Nothing is blocked. The count covers all programs on this Mac, not what the phone or other devices use.

## Chrome tabs

A long task in Chrome can leave a pile of tabs behind, more so with several agents at work. While the
Mac is short on memory, and three or more tabs of a session's own group have not been used for five
minutes, the agent that used them reads a friendly reminder to close those it is done with. It reads
it once for each tab, in the middle of the task, and decides itself. The mod closes no tab, keeps only
the numbers Chrome gives them, and cannot see the tabs outside that group.

## Updates

An open session goes on with the version it started with, but passes its calls to the newest one you
have installed, so new rules reach all sessions at once. A new version has to pass a check on your Mac
first; if it fails, the sessions stay on the one before, and `macq health` says so. Only changes to the
pane need `/reload-plugins`.

## If something goes wrong

The mod sees every prompt and every shell command in every session, so it is built to get out of
the way:

- If one of its checks fails or hangs, the command runs as if the mod were not there. A check gets
  four seconds at most.
- After three failures or slow answers in ten minutes, a session stands aside for ten minutes and
  tells you.
- `macq off` stops it in all open sessions at once. Queued jobs go on.
- After a crash of the Mac it throws away files that were cut off and goes on with the rest.

## What it records

`macq stats` reads two kinds of files in `~/Library/Application Support/mac-queue`. They never leave
your Mac.

- **Events**, kept for a year: each job sent, started, moved and ended, with what it waited for, the
  time and memory it took; refused and skipped commands by program; errors of the queue itself; and
  how many milliseconds the mod added to your prompts and commands.
- **Samples**, kept for 60 days: once a minute while a Claude session is open, the free and
  compressed memory, swap, disk, load, battery, the largest programs and the running jobs. If the Mac
  crashes, `macq stats` shows the last sample before it.

Names of jobs, folders and programs are recorded, and the reasons sessions give. Commands are not,
apart from the heavy part of a refused one in `blocks.jsonl`.

## How it works

- [pueue](https://github.com/Nukesor/pueue) keeps the jobs, their logs and their dependencies.
- `bin/heavy` decides when a job may start. It keeps a ledger in `~/.cache/heavyq`.
- `bin/macq` joins the two and watches each job's memory.
- `lib/gates.py` knows when to hold off, and `lib/machines.py` reaches the other machines.
- `hooks/tabs.ts` keeps count of Chrome tabs.
- `lib/leftovers.py` finds what sessions left running.
- `lib/network.py` counts what goes through a metered connection.
- `lib/neighbors.py` finds the other sessions by the names they go by.
- `lib/runaway.py` stops commands that grow without end.
- `lib/programs.py` learns what programs take, `lib/display.py` wakes the display, and `lib/service.py`
  runs pueue.
- `lib/forecast.py` estimates times. It takes the middle of the last five runs that worked, for the
  same command in the same project, and counts all git worktrees of a project as one.
- `hooks/register.tsx` is the mod: the block, the line above the prompt and the pane.
- `skills/mac-queue` teaches Claude how to use the queue.

## Limits

- macOS has no hard memory limits like Linux cgroups. `macq` looks at each job every two seconds. One
  that takes more than it asked for goes on, and the others make room for it. If that gets the Mac into
  trouble it is paused, and its session decides. A program that talks to a paused one may give up on it.
- A job keeps the Mac from idle sleep. Closing the lid still stops it.
- pueue saves each job's environment, API keys included, in
  `~/Library/Application Support/pueue`. Do not share that folder or the output of
  `pueue status --json`.
- Estimates come from earlier runs, so a first run has none, and a clean build takes longer than
  the estimate from quick rebuilds. The history in
  `~/Library/Application Support/mac-queue/history.jsonl` holds times and hashes, not commands.
- Finished jobs and their logs stay until you run `pueue clean -g macq`.

## Development

```bash
claude plugin validate .
claude plugin test .
python3 tests/test_forecast.py
python3 tests/test_programs.py
python3 tests/test_safety.py
python3 tests/test_any_mac.py
tests/test_queue.sh
```

`tests/test_queue.sh` runs real jobs for about 20 seconds in a pueue daemon and ledger of its
own. It needs `jq`. `tests/test_any_mac.py` runs the real rules on models of Macs from 8 to 192 GB with other
people's work. The `test` workflow runs everything on macOS 15 and 26, and what needs no pueue on an
Intel Mac.

## License

[MIT](LICENSE)
