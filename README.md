# mac-queue

A Slurm-style job queue for your Mac, as a Claude Code mod. It stops parallel Claude Code
sessions from starting builds, renders and local models all at once and running the Mac out of
memory.

![Claude runs swift build and the mod refuses it. Claude submits the build and tests as job 1, which waits while a render holds three of the four CPUs. The /macq pane shows both jobs. When the render ends, job 1 starts, and Claude reports that the tests passed.](docs/demo.gif)

The recording is a real session, played faster and with the folder paths shortened.

## Install

You need macOS, [Homebrew](https://brew.sh) and Claude Code 2.1.287 or later.

```bash
brew install pueue
brew services start pueue
claude plugin marketplace add PEEKPerformer/mac-queue
claude plugin install mac-queue@mac-queue
```

## What it does

- **Blocks heavy commands.** When Claude starts `xcodebuild`, Whisper, Blender, a Remotion
  render, or a Swift, Cargo or Docker build directly, the mod refuses and tells Claude to queue
  it. It blocks `ffmpeg` and `pytest` only while the Mac is short on memory. The lists are in
  the [`hooks/heavy.ts` file](hooks/heavy.ts).
- **Starts a job when it fits.** Every session shares one CPU and memory budget. A job waits
  until its share is free and the Mac has the memory to spare.
- **Tells Claude when a job ends.** Claude waits in the background instead of polling. Jobs keep
  running after the session that sent them closes.
- **Shows you the queue.** A line above the prompt appears while jobs are live. `/macq` opens a
  pane with logs and cancel buttons.

## Usage

Claude uses the `macq` command by itself. To use it in your own terminal, link it from a clone:

```bash
ln -s "$PWD/bin/macq" ~/.local/bin/macq
```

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
| `macq cancel ID` | Stops a job or takes it out of the queue |
| `macq resume` | Starts the queue again after a restart paused it |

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

## Configuration

The budget is half the Mac's memory and all but four of its CPUs, with a minimum of two. To
change it, set these variables in your shell profile:

- `HEAVYQ_MEM`: memory for jobs, in GB
- `HEAVYQ_CPU`: CPUs for jobs
- `HEAVYQ_SIM`: a name prefix. Simulators whose names start with it are shut down after each
  `sim` or `test` job. If you do not set it, no simulator is touched.

To run one blocked command anyway, put `MACQ_SKIP=1` in front of it.

## How it works

- [pueue](https://github.com/Nukesor/pueue) keeps the jobs, their logs and their dependencies.
- `bin/heavy` decides when a job may start. It keeps a ledger in `~/.cache/heavyq`.
- `bin/macq` joins the two and watches each job's memory.
- `hooks/register.tsx` is the mod: the block, the line above the prompt and the pane.
- `skills/mac-queue` teaches Claude how to use the queue.

## Limits

- macOS has no hard memory limits like Linux cgroups. `macq` checks each job every two seconds
  and kills it at twice the memory it asked for, or as soon as it goes over while the Mac is
  short on memory. A very fast leak can get past that.
- A job keeps the Mac from idle sleep. Closing the lid still stops it.
- pueue saves each job's environment, API keys included, in
  `~/Library/Application Support/pueue`. Do not share that folder or the output of
  `pueue status --json`.
- Finished jobs and their logs stay until you run `pueue clean -g macq`.

## Development

```bash
claude plugin validate .
claude plugin test .
tests/test_queue.sh
```

`tests/test_queue.sh` runs real jobs for about 20 seconds in a pueue daemon and ledger of its
own. It needs `jq`.

## License

[MIT](LICENSE)
