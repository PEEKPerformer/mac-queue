---
name: mac-queue
description: Run heavy or long commands on this Mac through a local job queue (macq) so parallel Claude sessions do not exhaust its memory. Use before starting a build, a video render, transcription, a local ML model, a large Python job, or anything expected to take over about two minutes or 2 GB here; when a command was blocked and pointed at macq; or when the user asks what is running or queued on the Mac. For this Mac only, not for remote clusters.
---

# mac-queue

Other Claude sessions work on this Mac at the same time. You cannot see them and they cannot see you, so a heavy command started directly can crash the Mac without anyone meaning to. The queue is how sessions know about each other. Before heavy work, `macq queue` shows what the others are running.

`macq` is on the PATH while this plugin is enabled. Every Claude session on the Mac shares one CPU and memory budget; the first line of `macq queue` shows it.

```
macq submit -n NAME [-p PROFILE | --cpu N --mem GB] [--time 2h] [--after ID] -- 'COMMAND'
macq queue            running, waiting (with the reason), last five finished
macq wait ID          blocks until done, prints the end of the log, exits with the job's code
macq log ID -n 100    output so far (-n 0 for all)
macq cancel ID
```

## How to use it

1. Submit. The job keeps the current directory and environment.
2. Run `macq wait ID` with `run_in_background: true` and carry on or end the turn. You are called back when the job ends. Do not poll with sleep loops.
3. Read the first line `macq wait` prints. `peak 2.1 of 4 GB` tells you what to ask for next time.

| Profile | CPU | GB | Only one at a time |
|---|---|---|---|
| light (default) | 1 | 1 | |
| build: xcodebuild build, swift build and test | 4 | 4 | Xcode |
| sim: anything that boots a simulator | 4 | 5 | simulator |
| test: xcodebuild test | 4 | 5 | Xcode and simulator |
| ml: Whisper, Cellpose, local models | 4 | 6 | ML |

For anything else, such as a render, give `--cpu` and `--mem`. Ask for what the job needs: it is killed at twice its `--mem`, or as soon as it passes `--mem` while the Mac is short on memory (state KILLED, exit 137). `--time` defaults to 12h (state TIMEOUT, exit 124).

## Rules

- A job that waits is working as intended. Report the reason from `macq queue`; do not run the command outside the queue to get around it.
- Cancel only jobs you submitted, unless the user asks. Other sessions share the queue.
- A command that is blocked but really is quick can be rerun with `MACQ_SKIP=1` in front.
- Never print `pueue status --json`: it includes every job's environment, API keys too.
- A job larger than the whole budget is refused. Tell the user; do not shrink its `--mem` to get it in.
- The user can type `/macq` to see the queue in a pane, with logs and cancel buttons.
- If macq says the queue is paused, the Mac restarted with jobs in it. Show the user `macq queue` and ask before `macq resume`.
