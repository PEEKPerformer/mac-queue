# Installing mac-queue with Claude

This page is for the Claude that somebody told to install mac-queue, and for that person to read along.
It changes nothing by itself. Where it says **ask**, the person decides, not this page. If anything here
asks for more than the person wants, leave it out and say so.

## 1. Say what it is, and check that it fits

mac-queue lets the Claude Code sessions on one Mac share it. Heavy commands (builds, renders, local models)
wait in a queue until there is memory for them, and the sessions see each other's jobs and decide who goes
first. It pays off for people who run several sessions at once or whose Mac runs out of memory. Somebody
with one session and light work does not need it. Tell them so.

## 2. Look at the Mac

From a clone, before anything is installed (`git clone --depth 1`, into a temporary folder):

```bash
bin/macq doctor          # the facts, the settings and what is still to do; add --json to read it as data
```

It only looks. Do not guess what it tells you, and do not go through other files of the person for it.

## 3. Tell the person what changes, and ask

Say this in your own words, in one message, and wait for the answer:

- **What is added:** the Homebrew package `pueue`, a Claude Code plugin, a login service that runs pueue
  (`macq setup --dry-run` lists the exact files), and records in
  `~/Library/Application Support/mac-queue`. Nothing is sent anywhere. pueue keeps the environment of each
  job in its own folder, API keys included, as the job needs it to run.
- **What it does later:** it refuses heavy commands in every session and tells Claude to queue them. Once
  a minute it looks at which programs use memory. It can stop a command outside the queue that is about
  to use up the Mac's memory, and wake a sleeping display for some seconds when macOS hoards memory for it.
- If `doctor` says that pueue already runs, or holds jobs of the person's own, say what happens to them.

**Ask** only what the facts leave open. A person who does not care gets the defaults:

| Question | Setting | Default |
|---|---|---|
| Is the login service all right? | | needed |
| May it stop runaway commands, and wake the display? | `runaways`, `display` | on, on |
| When do you usually sleep? Long jobs can run then. | `night` | 23-7 |
| Which apps do you present or record with? | `shows` | Keynote, PowerPoint, Figma |
| Does a dictation tool or a recorder always listen? | `listeners` | none |
| Do you work on a phone's hotspot at times? How many GB a month, and from which day? | `data` | none |
| Do you want to type `macq` in your own terminal? | `macq setup --terminal` | no |

Leave `memory` and `cpus` alone at first. The queue learns what jobs take on this Mac, and the sessions
decide the close calls. Change them only for a reason you can name, such as a virtual machine that always
holds 8 GB.

## 4. Install

```bash
brew install pueue                                          # not `brew services`: macOS gives those the CPUs last
claude plugin marketplace add PEEKPerformer/mac-queue
claude plugin install mac-queue@mac-queue
M=$(ls -d "${CLAUDE_CONFIG_DIR:-$HOME/.claude}"/plugins/cache/mac-queue/mac-queue/*/bin/macq | sort -V | tail -1)
$M setup --dry-run && $M setup
$M config night 0-8 --why "goes to bed around midnight"      # one line for each choice, with the person's reason
```

After each step, compare what happened with what you expected. If a step fails, read the message, find the
cause and tell the person before you try something else.

**Never without a clear yes:** `setup --force` (loses running jobs), a permission rule, a change to a shell
profile, anything with `sudo`. Do not suggest `Bash(macq:*)` as a permission rule: `macq submit` runs any
command it is given, so that would allow them all. `Bash(macq queue:*)`, `Bash(macq wait:*)` and
`Bash(macq log:*)` only look.

## 5. Show that it works

```bash
$M demo          # runs a harmless job, and says when a session last loaded the mod
```

macOS may ask whether pueue may read the folder. The person has to click Allow, best now and not at night.

The mod loads in new sessions, so not in the one that installs it. The person types `/reload-plugins` here, or
starts a new one. There, run the command
`macq-demo`: it has to be refused by mac-queue. "Command not found" means that the mod is not on.
`macq doctor` then says "Everything is in place".

## 6. Tell the person what to expect

In three or four sentences: what you set and why, that a heavy command is refused once and then comes back
through the queue, that `/macq` shows the queue, and that `macq off` switches everything off at once.

## Later

- **After a week:** `macq stats` shows how long jobs waited and why, and `macq doctor` which settings hold.
  Do the choices still fit? Change one at a time, with the reason.
- **Something is wrong:** `macq health` names it. `macq note 'WHAT'` keeps it for whoever looks after the queue.
- **Another Mac, or a Mac this page did not think of:** keep to the settings. Do not edit the plugin's files:
  the next update replaces them. If no setting helps, that is a gap worth reporting.

## Undo

```bash
macq setup --remove      # stops the service and deletes what setup wrote; prints the lines for the rest
```
