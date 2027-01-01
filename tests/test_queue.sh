#!/bin/zsh
# Runs real jobs through throwaway pueue daemons and ledgers, never the live ones.
# With no argument the parts run side by side, each with a daemon of its own.
HERE=${0:A:h}
if [[ -z $1 ]]; then
  pids=(); for part in order limits cancel priority times board machines gates record room pressure choices others install left network updates runaway; do $HERE/test_queue.sh $part & pids+=($!); done
  fail=0; for p in $pids; do wait $p || fail=1; done; exit $fail
fi
cd $HERE/..; MACQ=$PWD/bin/macq; D=$(mktemp -d /tmp/macqtest.XXXX); mkdir -p $D/{data,rt,q}
print "shared:\n  pueue_directory: $D/data\n  runtime_directory: $D/rt\n  unix_socket_path: $D/rt/s\ndaemon: {}\nclient: {}" > $D/c.yml
export MACQ_SESSION=1 MACQ_WAKE=off HEAVYQ_LOAD=99 HEAVYQ_ROOM=0.1 MACQ_ASSERTIONS="" MACQ_IDLE=9999 MACQ_HOUR=12 MACQ_NET="" MACQ_CRITICAL=2 MACQ_PMSET="SleepDisabled 1"
export PUEUE_CONFIG_PATH=$D/c.yml HEAVYQ_DIR=$D/q HEAVYQ_FREE=16 HEAVYQ_COMPRESSED=0 HEAVYQ_PRESSURE=1 HEAVYQ_CPU=8
unset CLAUDECODE CLAUDE_CODE_SESSION_ID MACQ_BY       # these jobs are the user's unless a test says otherwise
pueued -d >/dev/null; sleep 0.5
trap 'pueue shutdown >/dev/null 2>&1; sleep 0.3; rm -rf $D' EXIT
fail=0; ok() { if [[ $2 == *$~3* ]]; then print "ok   $1"; else print "FAIL $1\n  wanted: $3\n  got: $2"; fail=1; fi }
sub() { $MACQ submit "$@" 2>&1 | tee -a $D/said | sed -n 's/^job \([0-9]*\) submitted.*/\1/p' }
# A job that runs until the test lets it go, so that a slow Mac changes nothing about the order of things.
hold() { print "until [ -e $D/go-$1 ]; do sleep 0.2; done" }
go() { touch $D/go-$1 }
running() { until $MACQ queue | grep -q " $1 .*RUNNING"; do sleep 0.3; done }
EAT="python3 -c 'import os,time; b=os.urandom(1<<20)*300; time.sleep(SECS)'"

case $1 in
order)
  good=$(sub -n good --mem 0.5 -- 'echo "a b" $((1+1)); pwd')
  words=$(sub -n words --mem 0.5 -- echo 'two  spaces' '$HOME')
  bad=$(sub -n bad --mem 0.5 -- 'exit 3')
  dep=$(sub -n dep --mem 0.5 --after $good -- echo after)
  skip=$(sub -n skip --mem 0.5 --after $bad -- echo never)
  b1=$(sub -n build1 -p build --mem 1 --cpu 1 -- sleep 5)
  until $MACQ queue | grep -q 'build1 .*RUNNING'; do sleep 0.2; done
  b2=$(sub -n build2 -p build --mem 1 --cpu 1 -- echo second)
  sleep 1.5
  ok "second build waits for the lock" "$($MACQ queue | grep build2)" "PENDING*lock xcode"
  ok "good job" "$($MACQ wait $good; echo code=$?)" "COMPLETED*a b 2*${PWD:t}*code=0"
  ok "separate words keep their quoting" "$($MACQ wait $words)" 'two  spaces $HOME'
  ok "failing job passes its code on" "$($MACQ wait $bad; echo code=$?)" "FAILED exit 3*code=3"
  ok "dependent job runs" "$($MACQ wait $dep)" "COMPLETED*after"
  ok "dependent of a failure is skipped" "$($MACQ wait $skip; echo code=$?)" "SKIPPED*code=1"
  ok "second build ran" "$($MACQ wait $b1 $b2)" "COMPLETED*COMPLETED*after 0s*second"
  ok "json for the pane" "$($MACQ queue --json | jq -r '.jobs[-1] | "\(.id) \(.name) \(.state)"')" "$b2 build2 COMPLETED"
  ok "no blocks yet" "$($MACQ blocks)" "nothing refused"
  for n in '{"event":"blocked","program":"swift build","part":"swift build"}' '{"event":"skipped","program":"swift build","part":"swift build -c x","seconds":4}'; do print -r -- $n | $MACQ _note; done
  ok "blocks are counted" "$($MACQ blocks)" "swift build*1*1*4s*skipped*swift build -c x"
  ok "only you can read them" "$(stat -f %Lp $D/q/blocks.jsonl)" "600"
  CLAUDECODE=1 $MACQ note --job $bad 'Refused `swift build --show-bin-path`, which only prints a path.' >/dev/null; $MACQ note second one >/dev/null
  ok "a note keeps its job and its words" "$($MACQ notes)" "1. *a session in ${PWD:t}, version*about job $bad bad, FAILED, priority 50, exit 3*Refused \`swift build --show-bin-path\`, which*2. *you*second one"
  ok "a closed note is gone" "$($MACQ notes --done 1; $MACQ notes; $MACQ queue --json | jq .notes)" "note 1 closed*2. *second one*1"
  ok "a queue that is down says so" "$(PUEUE_CONFIG_PATH=$D/none.yml $MACQ queue --json 2>&1; echo code=$?)" "code=1"
  ok "too big is refused" "$($MACQ submit --mem 40 -- true 2>&1)" "another machine" ;;
limits)
  slow=$(sub -n slow --mem 0.5 --time 2s -- sleep 30)
  hog=$(sub -n hog --mem 0.1 -- "python3 -c 'import os; b=os.urandom(1<<20)*300; print(1, file=open(\"$D/ate\", \"w\")); os.system(\"$(hold hog)\")'")
  tight=$(HEAVYQ_COMPRESSED=0.9 sub -n tight --mem 0.2 -- ${EAT/SECS/99})
  giant=$(HEAVYQ_MEM=0.35 HEAVYQ_COMPRESSED=0.9 sub -n giant --mem 0.2 -- ${EAT/SECS/99})
  ok "time limit" "$($MACQ wait $slow; echo code=$?)" "TIMEOUT*code=124"
  until $MACQ queue | grep -q 'hog .*1 cpu, 0.[3-9] GB'; do sleep 0.3; done
  ok "a job over its memory goes on and counts with what it takes" "$($MACQ queue | grep hog)" "RUNNING"; go hog
  ok "and what it did is not lost" "$($MACQ wait $hog; echo code=$?)" "COMPLETED*of 0.1 GB*code=0"
  ok "it is stopped when the Mac is about to run out" "$($MACQ wait $tight; echo code=$?)" "KILLED*out of memory although the job was paused*ask for --mem 1*code=137"
  ok "one too large for this Mac is to be split, not sent with more" "$($MACQ wait $giant)" "KILLED*gets 0.35 GB at most*Split the work*try --mem 0.35" ;;
priority)
  export HEAVYQ_CPU=1
  agent() { CLAUDECODE=1 CLAUDE_CODE_SESSION_ID=$1 $MACQ "${@:2}" 2>&1 }
  say() { print "echo $1 >> $D/order" }
  now=$(sub -n now --mem 0.1 -- "$(hold now)"); running now
  normal=$(sub -n normal --mem 0.1 -- "$(say normal)")
  low=$(sub -n low --mem 0.1 --priority 20 -- "$(say low)")
  sent=$(agent s1 submit -n high --mem 0.1 --priority 80 --why "talk at 2" -- "$(say high)"); high=${${sent#job }%% *}
  later=$(sub -n later --mem 0.1 --priority 30 -- "$(say later)")
  ok "it says who waits behind it" "$sent" "goes ahead of: 1 normal*2 low"
  ok "an agent has to say why" "$(agent s1 submit --priority 90 -- true)" "say why"
  until [[ $($MACQ queue | grep -c 'PENDING.*budget\|PENDING.*busy') == 4 ]]; do sleep 0.3; done
  ok "the queue lists them in order" "$($MACQ queue | awk '/PENDING/ {printf $2" "}')" "high normal later low"
  ok "and gives the reason" "$($MACQ queue)" "says: talk at 2"
  ok "an agent can move another's job" "$(agent s2 move $low --priority 70 --why 'blocks my build')" "moved to priority 70"
  ok "the move and its reason are kept" "$($MACQ queue --json | jq -r ".jobs[] | select(.id==$low) | \"\(.priority) \(.moved.was) \(.moved.why) \(.moved.by.session)\"")" "70 20 blocks my build s2"
  ok "an agent cannot put a job first" "$(agent s2 move $low --first --why x)" "only the user"
  ok "the user can" "$($MACQ move $later --first)" "moved to the front"
  ok "an agent cannot undo that" "$(agent s2 move $later --priority 0 --why x)" "the user put this job"
  ok "a running job stays" "$($MACQ move $now --first 2>&1)" "not waiting"
  go now; $MACQ wait $now $normal $low $high $later >/dev/null
  ok "they ran in that order" "$(tr '\n' ' ' < $D/order)" "later high low normal" ;;
board)
  agent() { CLAUDECODE=1 CLAUDE_CODE_SESSION_ID=$1 $MACQ "${@:2}" 2>&1 }
  ok "a post needs a time" "$(agent s1 post hello)" "--for"
  ok "and not a long one" "$(agent s1 post hello --for 9d)" "CLAUDE.md"
  ok "it goes up" "$(agent s1 post 'The simulator hangs' --for 2h)" "post 1 is up until*every session on this Mac"
  ok "twice is once" "$(agent s2 post 'The simulator hangs' --for 1h)" "post 1 says that already"
  agent s1 post 'Builds here need 6 GB' --for 1h --project >/dev/null; $MACQ post 'Recording, keep it quiet' --for 1h >/dev/null
  print "{\"n\":4,\"at\":1,\"until\":2,\"text\":\"long gone\",\"by\":{\"user\":false,\"from\":\"x\"},\"project\":null}" >> $D/q/board.jsonl
  ok "what expired is gone" "$($MACQ board | grep -c 'long gone')" "0"
  ok "this project sees its own" "$($MACQ board)" "1. until*2. until*about this project: Builds here*3. until*the user: Recording"
  ok "another project does not" "$(cd /; $MACQ board | grep -c 'Builds here')" "0"
  ok "the queue shows the board" "$($MACQ queue)" "BOARD 1. until*simulator"
  ok "an agent leaves the user's post up" "$(agent s1 board --remove 3)" "the user posted this"
  ok "anyone can take down the rest" "$(agent s2 board --remove 1; $MACQ board --json | jq -r '"\(.posts | length) \(.removed[0].n)"')" "taken down*2 1"
  ok "a number is never used again" "$(agent s1 post next --for 1h)" "post 5 is up"
  mkdir -p $D/names $D/one $D/two; git init -q $D/one; for n in "$$ a mom one interactive" "$$ b dad one interactive" "$$ c aunt two interactive" "$$ d bot one print" "999999 e gone one interactive"; do
    w=(${=n}); print "{\"pid\": $w[1], \"sessionId\": \"$w[2]\", \"name\": \"$w[3]\", \"cwd\": \"$D/$w[4]\", \"kind\": \"$w[5]\"}" > $D/names/$w[2].json; done; print 'not json' > $D/names/x.json; export MACQ_SESSIONS=$D/names
  ok "the sessions in a project are known by name" "$(cd $D/one; $MACQ board --json | jq -c '[.near[].name]')" '\["mom","dad"\]'
  ok "a job and a post carry the name of who sent them" "$(cd $D/one; export CLAUDECODE=1 CLAUDE_CODE_SESSION_ID=a; $MACQ submit -n named --mem 0.1 --why x --priority 60 -- true >/dev/null; $MACQ post 'port 8080 is taken' --for 1h >/dev/null; $MACQ queue --json | jq -r '.jobs[-1].sender.name'; $MACQ board --json | jq -r '.posts[-1].by.name')" "mom*mom"
  ok "a full disk is said, and only then" "$(for gb in 80 9 14 40; do rm -f $D/q/sampled; MACQ_DISK=$gb $MACQ _sample; MACQ_DISK=$gb $MACQ board --json | jq -r .diskState; done | tr '\n' ' ')" "fine low low fine" ;;
machines)
  # A pretend PC and a pretend cluster: both are folders here, reached with a local shell instead of ssh.
  export HOME=$D/home PATH=$D/bin:$PATH; mkdir -p $D/{home,bin,proj/data}
  print '{"pc": {"host": "x", "via": "local", "dir": "~/pc", "cpu": 4, "mem": 8, "gpu": true, "busy": "cat '$D'/busy 2>/dev/null"},
          "hpc": {"host": "x", "via": "local", "kind": "slurm", "dir": "~/hpc", "partition": "general", "gpu_partition": "gpus"}}' > $D/q/machines.json
  print '#!/bin/bash\nif [ "$1" = --test-only ]; then echo "sbatch: Job 1 to start at $(date -v+2H +%Y-%m-%dT%H:%M:%S) on x" >&2; exit; fi
    if [ -e '$D'/full ]; then echo "sbatch: error: QOSMaxSubmitJobPerUserLimit" >&2; echo "sbatch: error: Batch job submission failed: Job violates accounting/QOS policy" >&2; exit 1; fi
    id=$(( $(ls '$D'/slurm 2>/dev/null | wc -l) + 100 )); mkdir -p '$D'/slurm; f=${@: -1}; log=$(sed -n "s/^#SBATCH --output=//p" $f)
    ( sleep 1; bash $f > $log 2>&1; rm -f '$D'/slurm/$id.on ) > /dev/null 2>&1 & echo $! > '$D'/slurm/$id.on; echo "$id"' > $D/bin/sbatch
  print '#!/bin/bash\ncase "$*" in *--me*) echo "777_1|778|777|sweep|RUNNING|None|1:00|9:00|general"; echo "777_2|779|777|sweep|RUNNING|None|1:00|9:00|general";;
    *) id=${3}; [ -f '$D'/slurm/$id.on ] && echo "RUNNING None";; esac; true' > $D/bin/squeue
  print '#!/bin/bash\ncase "$*" in *555*) echo "555|old|COMPLETED|00:10|0:0";; esac' > $D/bin/sacct
  print '#!/bin/bash\necho "$1" >> '$D'/cancelled' > $D/bin/scancel; print '#!/usr/bin/perl\nuse POSIX; shift if $ARGV[0] eq "-w"; POSIX::setsid(); exec @ARGV' > $D/bin/setsid; chmod +x $D/bin/*
  cd $D/proj; print 'in' > data/a.txt; print secret > .env; print .env > .gitignore; git init -q .
  one=$(sub -n far --on pc --send . --bring out --mem 1 -- 'mkdir out; cat data/a.txt > out/b.txt; ls -a; echo done')
  two=$(sub -n slurmy --on hpc --mem 1 -- 'echo from the cluster')
  bad=$(sub -n broken --on pc --mem 1 -- 'echo oops; exit 4')
  long=$(sub -n long --on pc --mem 1 -- 'sleep 7171'); 
  ok "it runs there and brings the results" "$($MACQ wait $one; cat macq-results/far-*/out/b.txt)" "COMPLETED results in macq-results/far-*done*in"
  ok "ignored files stay home" "$($MACQ log $one | grep -c '^.env')" "0"
  ok "a failure there is a failure here" "$($MACQ wait $bad; echo code=$?)" "FAILED exit 4*oops*code=4"
  ok "a cluster job runs through SLURM" "$($MACQ wait $two)" "COMPLETED*as job 100*from the cluster"
  ok "the user's other cluster jobs show, grouped" "$($MACQ queue; sleep 3; $MACQ queue)" "hpc: asking*hpc:777 sweep x2  running, 9:00 left"
  many=(); for i in 1 2 3 4; do many+=$(sub -n many$i --on hpc --gpu --mem 1 -- "until [ -e $D/enough ]; do sleep 0.2; done"); done
  ok "all go to SLURM at once, also those for a GPU" "$(for i in {1..150}; do n=$(ls $D/slurm/*.on 2>/dev/null | wc -l); (( n >= 4 )) && break; sleep 0.2; done; print $n)" "*4"
  touch $D/full; export MACQ_FULL_WAIT=1; next=$(sub -n next --on hpc --mem 1 -- 'echo it got in')
  ok "one that SLURM does not take yet waits" "$(for i in {1..100}; do $MACQ queue | grep -q 'takes no more' && break; sleep 0.2; done; $MACQ queue | grep ' next ')" "on hpc: hpc takes no more of your jobs for now"
  rm $D/full; touch $D/enough; ok "and goes when it does" "$($MACQ wait $next)" "COMPLETED*it got in"; $MACQ wait $many >/dev/null
  ok "macq can wait for one it did not send" "$($MACQ wait hpc:555; echo code=$?)" "555*old*COMPLETED*code=0"
  ok "running there shows here" "$($MACQ queue | grep ' long ')" "RUNNING*on pc"
  $MACQ cancel $long >/dev/null; sleep 6; ok "cancel reaches it" "$(pgrep -f 'sleep 7171' | wc -l)" "0"
  print "somebody watches a film" > $D/busy; rm -f $D/q/machines/pc-busy.json
  busy=$(sub -n later --on pc --mem 1 -- true); sleep 2
  ok "it waits while the machine is in use" "$($MACQ queue | grep later)" "PENDING*until pc is free: somebody watches a film"
  ok "where compares them" "$($MACQ where -n far -- 'echo hi')" "mac*starts at once, never ran there*pc*waits until pc is free*hpc*starts in about 2h00m"
  ok "files outside the folder are refused" "$($MACQ submit --on pc --send /etc/hosts -- true 2>&1)" "outside this folder"
  ok "a lost answer does not start it twice" "$(HEAVYQ_DIR=$D/q python3 -c "
import sys, time; sys.dont_write_bytecode = True; sys.path.insert(0, '$HERE/../lib'); import machines
for name, key in (('pc', 'aaaaaaaa'), ('hpc', 'bbbbbbbb')):
    m = machines.every()[name]; print(*[(m.start(key, 'echo ran >> $D/ran-' + name), time.sleep(1.5))[0] for _ in range(2)])
"; cat $D/ran-pc $D/ran-hpc | wc -l)" "aaaaaaaa aaaaaaaa*10[0-9] 10[0-9]*2"
  ok "one that has not begun yet is not lost" "$(mkdir -p $D/home/pc/cccccccc; python3 -c "
import sys; sys.dont_write_bytecode = True; sys.path.insert(0, '$HERE/../lib'); import machines, os
pc = machines.every()['pc']; look = lambda: pc.look('cccccccc', 'cccccccc', 0)[0]
print(look()); os.utime('$D/home/pc/cccccccc', (1, 1)); print(look())")" "starting*lost"
  ok "an unknown machine is refused" "$($MACQ submit --on mars -- true 2>&1)" "no machine mars. There is pc, hpc"
  $MACQ cancel $busy > /dev/null; cd $HERE/.. ;;
gates)
  call="   pid 1(coreaudiod): [0x1] 00:00:10 PreventUserIdleSystemSleep named: \"x\"\n\tCreated for PID: 1.\n\tResources: audio-in BuiltInMicrophoneDevice"
  export MACQ_ASSERTIONS=$(print $call); c=$(sub -n incall --mem 0.1 -- true); f=$(sub -n urgent --mem 0.1 -- true)
  export MACQ_ASSERTIONS="" MACQ_IDLE=0; low=$(sub -n low --mem 0.1 --priority 20 -- true); n=$(sub -n nightly --mem 0.1 --tonight -- true); plain=$(sub -n plain --mem 0.1 -- true)
  ok "a held job keeps no room from others" "$($MACQ wait $plain)" "COMPLETED"
  ok "nothing starts during a call" "$($MACQ queue | grep incall)" "PENDING*until your call ends*launchd has the microphone"
  ok "low priority waits until you step away" "$($MACQ queue | grep ' low ')" "PENDING*until you step away"
  ok "the night shift waits for the night" "$($MACQ queue | grep nightly)" "PENDING*for tonight, after 23:00"
  $MACQ move $f --first >/dev/null; ok "what the user puts first goes even so" "$($MACQ wait $f)" "COMPLETED"
  export MACQ_IDLE=9999; ok "low priority runs when you are away" "$($MACQ wait $(sub -n low2 --mem 0.1 --priority 20 -- true))" "COMPLETED"
  export MACQ_HOUR=2; g=$(sub -n good --mem 0.1 --tonight -- true); b=$(sub -n bad --mem 0.1 --tonight -- false); $MACQ wait $g $b >/dev/null
  ok "in the morning you hear how it went" "$($MACQ night; $MACQ queue --json | jq -c .night)" 'COMPLETED*good*FAILED*bad*{"passed":1,"failed":\["bad"\]}'
  ok "once" "$($MACQ night --seen; $MACQ queue --json | jq -c .night)" '{"passed":0,"failed":\[\]}'
  ok "it says whether the Mac stays on" "$($MACQ board; MACQ_PMSET='SleepDisabled 0' $MACQ board)" "stays on, also with the lid closed*sleeps when the lid is closed"
  $MACQ cancel $c $low $n >/dev/null ;;
record)
  export HEAVYQ_CPU=1
  a=$(sub -n first --mem 0.1 -- sleep 3); sleep 1; b=$(sub -n second --mem 0.1 -- 'exit 2'); $MACQ move $b --priority 60 >/dev/null; $MACQ wait $a $b >/dev/null
  E=$D/q/events-$(date +%Y-%m).jsonl
  ok "every step of a job is on record" "$(jq -r .e $E | tr '\n' ' ')" "sent*started*moved*ended*started*ended"
  ok "with what it waited for" "$(jq -c 'select(.e=="started") | .waits' $E | tail -1)" "*busy CPUs*"
  ok "and how it ended" "$(jq -c 'select(.e=="ended") | [.code, .on]' $E | tail -1)" "*2,*mac*"
  $MACQ queue --json > $D/one; python3 -c "import fcntl, time; f = open('$D/q/looking', 'w'); fcntl.flock(f, fcntl.LOCK_EX); open('$D/held', 'w'); [time.sleep(0.1) for _ in iter(lambda: __import__('os').path.exists('$D/go-look'), True)]" & until [ -e $D/held ]; do sleep 0.1; done
  ok "while one asks, the others get the last answer" "$(sub -n unseen --mem 0.1 -- true >/dev/null; $MACQ queue --json | cmp - $D/one && echo same)" "same"; go look; wait
  ok "one session looks at the Mac for all" "$($MACQ _sample; $MACQ _sample; $MACQ _sample; cat $D/q/samples-*.jsonl | wc -l)" "1"
  ok "also on a Mac that writes 3,17" "$(rm -f $D/q/sampled; LC_ALL=de_DE.UTF-8 $MACQ _sample; tail -1 $D/q/samples-*.jsonl | jq -c '[.load > 0, .claude != null]')" '\[true,true\]'
  ok "a look has what a crash needs" "$(jq -c '[.free>0, .disk>0, .claude!=null, .boot>0]' $D/q/samples-*.jsonl)" "*true,true,true,true*"
  jq -c '.boot -= 9999 | .top={"culprit":9}' $D/q/samples-*.jsonl > $D/x; cat $D/x >> $(ls $D/q/samples-*.jsonl); touch -t 202601010000 $D/q/sampled; $MACQ _sample
  echo '{"jest": {"seen": [[2, 1, false]], "last": 9999999999, "gb": 2, "cpu": 1, "is": "heavy"}}' > $D/q/programs.json
  ok "what it learned can be read" "$($MACQ learned)" "jest*2.0*queued while memory is short"
  ok "a restart is noticed, with the last look before it" "$($MACQ stats)" "*estart*culprit 9 GB*"
  ok "stats sum it up" "$($MACQ stats)" "*3 sent*2 passed, 1 did not*Waiting*busy CPUs*"
  ok "health is well" "$($MACQ health; echo code=$?)" "All of it works*code=0"
  $MACQ off >/dev/null; ok "and says what is not" "$($MACQ health; echo code=$?; $MACQ on)" "switched off*code=1*on"
  print 'not json' >> $E; ok "a torn line does no harm" "$($MACQ stats | head -1)" "THE LAST 7 DAYS"
  # What a crash of the Mac can leave behind: empty and torn files, everywhere at once.
  mkdir -p $D/q/{jobs,macq,machines}; : > $D/q/jobs/123.json; echo '{"id' > $D/q/jobs/124.json; : > $D/q/snapshot.json; echo '{broken' > $D/q/machines.json
  for f in board notes blocks history; do print '{"n": 1, "te\nnull' >> $D/q/$f.jsonl; done; for f in $D/q/macq/*.json; do : > $f; done; : > $D/q/night-seen.json
  c=$(sub -n after --mem 0.1 -- echo alive); ok "after a crash the queue still works" "$($MACQ wait $c; $MACQ queue; $MACQ queue --json | jq -r .pressure; $MACQ board; $MACQ notes; $MACQ blocks; $MACQ night; echo code=$?)" "COMPLETED*alive*normal*code=0"
  ok "and health says what is broken" "$($MACQ health)" "machines.json cannot be read"
  ok "without errors of its own" "$(grep -c '"e": "error"' $E)" "0"
  python3 -c "import fcntl, time; f = open('$D/q/lock', 'w'); fcntl.flock(f, fcntl.LOCK_EX); time.sleep(12)" & sleep 0.5; began=$SECONDS
  ok "somebody else's lock does not keep it from answering" "$($MACQ queue | head -1; $MACQ health; (( SECONDS - began < 11 )) && echo quick)" "in use*held the queue's lock*quick"; kill %1 2>/dev/null; wait 2>/dev/null
  ok "only you can read it" "$(stat -f %Lp $E)" "600" ;;
room)
  export HEAVYQ_CPU=2 HEAVYQ_MEM=2
  first=$(sub -n first --cpu 2 --mem 1 -- "$(hold first)"); running first
  held() { until $MACQ queue | grep -q " $1 .*PENDING.*\(budget\|busy\|lock\|ahead\)"; do sleep 0.3; done; $MACQ queue | grep " $1 " }
  cpu=$(sub -n cpu --cpu 2 --mem 0.5 -- echo cpu); ok "busy CPUs hold a job" "$(held cpu)" "PENDING*busy CPUs"
  soon=$(HEAVYQ_STAGGER=9999 HEAVYQ_LOAD=1 HEAVYQ_ROOM=9 sub -n soon --cpu 2 --mem 0.5 -- echo soon); ok "nothing over the budget starts right behind another" "$(held soon)" "PENDING*busy CPUs"
  $MACQ cancel $cpu $soon >/dev/null
  none=$(HEAVYQ_STAGGER=0 HEAVYQ_LOAD=1 HEAVYQ_ROOM=3 sub -n none --mem 1.8 -- echo none); ok "nor over the memory budget without the memory for it" "$(HEAVYQ_STAGGER=0 HEAVYQ_LOAD=1 HEAVYQ_ROOM=3 held none)" "PENDING*budget"
  $MACQ cancel $none >/dev/null; export HEAVYQ_STAGGER=0
  ok "idle CPUs let it start" "$($MACQ wait $(HEAVYQ_LOAD=1 HEAVYQ_ROOM=9 sub -n idle --cpu 2 --mem 0.5 -- echo idle); $MACQ queue | grep ' first ')" "COMPLETED*RUNNING"
  ok "over the memory budget it starts if the memory is there" "$($MACQ wait $(HEAVYQ_LOAD=1 HEAVYQ_ROOM=9 sub -n big --mem 2 -- echo big); $MACQ queue | grep ' first ')" "COMPLETED*RUNNING"
  ok "a small job does not mind busy CPUs" "$($MACQ wait $(HEAVYQ_ROOM=9 sub -n little --mem 0.2 -- echo little); $MACQ queue | grep ' first ')" "COMPLETED*RUNNING"
  ok "and none waits for CPUs for ever" "$($MACQ wait $(HEAVYQ_PATIENCE=3 HEAVYQ_ROOM=0.1 sub -n starve --cpu 2 --mem 0.4 -- echo starve); $MACQ queue | grep ' first ')" "COMPLETED*RUNNING"
  head=$(HEAVYQ_ROOM=9 sub -n head --cpu 2 --mem 0.4 -- echo head); held head >/dev/null; cut=$(HEAVYQ_ROOM=9 sub -n cut --cpu 1 --mem 0.1 -- echo cut)
  ok "a small job does not take the CPUs a job ahead waits for" "$(held cut)" "PENDING*a job ahead*head goes first and waits for busy CPUs"; $MACQ cancel $head >/dev/null
  ok "and goes once that job is gone" "$($MACQ wait $cut)" "COMPLETED"
  crowd=$(HEAVYQ_PATIENCE=6 HEAVYQ_ROOM=9 sub -n crowd --cpu 2 --mem 0.4 -- echo crowd); $MACQ wait $crowd >/dev/null; (HEAVYQ_ROOM=9 sub -n fresh --mem 0.1 -- sleep 20 >/dev/null); running fresh; lost=$(HEAVYQ_STAGGER=12 HEAVYQ_LOAD=1 HEAVYQ_ROOM=9 sub -n lost --cpu 2 --mem 0.4 -- echo lost); $MACQ wait $crowd $lost >/dev/null; go first; $MACQ wait $first >/dev/null
  ok "waiting for nothing is on record" "$(jq -c 'select(.wasted) | .wasted' $D/q/events-*.jsonl | head -1) $(jq -c 'select(.crowded) | .crowded' $D/q/events-*.jsonl | head -1)" ":*[1-9]*"
  ok "and in the stats" "$($MACQ stats)" "Wasted*of waiting while the Mac had room*more while the memory was there"
  quick=$($MACQ wait $(sub -n blink --mem 0.3 -- echo blink) >/dev/null; HEAVYQ_ROOM=9 $MACQ submit -n blink --cpu 2 --mem 0.3 -- echo blink >/dev/null; echo); busy1=$(sub -n busy1 --cpu 2 --mem 1 -- "$(hold busy1)"); running busy1
  ahead=$(sub -n ahead --cpu 2 --mem 1.5 --priority 90 -- echo ahead); held ahead >/dev/null
  ok "a job of seconds does not wait for the long ones" "$($MACQ wait $(HEAVYQ_ROOM=9 sub -n blink --cpu 2 --mem 0.3 -- echo blink); $MACQ queue | grep -e busy1 -e ahead)" "COMPLETED*RUNNING*PENDING"; go busy1; $MACQ wait $busy1 $ahead >/dev/null
  a=$(sub -n sim1 -p sim --cpu 2 --mem 1.5 -- "$(hold sim)"); running sim1; b=$(sub -n sim2 -p sim --mem 1.5 -- echo sim2); held sim2 >/dev/null
  ok "a job waiting for a lock does not block the next" "$($MACQ wait $(HEAVYQ_LOAD=1 HEAVYQ_ROOM=9 sub -n small --mem 0.4 -- echo small); $MACQ queue | grep sim2)" "COMPLETED*PENDING*lock sim"; go sim
  $MACQ wait $a $b >/dev/null; eat="python3 -c 'import os,time; b=os.urandom(1<<20)*200; time.sleep(1)'"; $MACQ wait $(sub -n eat --mem 2 -- $eat) >/dev/null
  ok "the second time it gets what it used" "$($MACQ submit -n eat --mem 2 -- $eat)" "set aside*GB for it*stopped only beyond 2"; $MACQ wait $($MACQ queue -a --json | jq "[.jobs[].id] | max") >/dev/null ;;
pressure)
  export HEAVYQ_PRESSURE=2 HEAVYQ_ROOM=2; short() { until $MACQ queue | grep -q " $1 .*PENDING.*memory pressure"; do sleep 0.3; done; $MACQ queue | grep " $1 " }
  large=$(HEAVYQ_ROOM=99 HEAVYQ_PATIENCE=3000 sub -n large --mem $(( $(sysctl -n hw.memsize) / 2.0**34 + 0.2 )) -- echo large); ok "a large job waits while memory is short" "$(short large)" "PENDING*memory pressure"
  ok "a small one goes, also past it" "$($MACQ wait $(sub -n small --mem 0.2 -- echo small); $MACQ queue | grep ' large ')" "COMPLETED*PENDING*memory pressure"
  one=$(sub -n one --mem 0.2 -- "$(hold one)"); running one; two=$(sub -n two --mem 0.2 -- echo two)
  ok "one at a time" "$(short two)" "PENDING*memory pressure"; go one; ok "then the next" "$($MACQ wait $one $two)" "COMPLETED*COMPLETED"
  full=$(HEAVYQ_ROOM=0.5 sub -n full --mem 0.2 -- echo full); ok "not without the memory for it" "$(HEAVYQ_ROOM=0.5 short full)" "PENDING*memory pressure"
  worst=$(HEAVYQ_PRESSURE=4 sub -n worst --mem 0.1 -- echo worst); ok "nor when the Mac is about to run out" "$(HEAVYQ_PRESSURE=4 short worst)" "PENDING*memory pressure"
  ok "it says when it starts all the same" "$(HEAVYQ_ROOM=99 HEAVYQ_PATIENCE=3000 $MACQ queue | grep ' large ')" "memory pressure*starts all the same in * min if nothing else runs"
  $MACQ cancel $large $full $worst >/dev/null; ram=$(( $(sysctl -n hw.memsize) / 2.0**30 )) big=$(( $(sysctl -n hw.memsize) / 2.0**34 + 0.2 )); export HEAVYQ_PATIENCE=2 HEAVYQ_ROOM=0.1
  ok "after a while a large one starts all the same" "$($MACQ wait $(sub -n leans --mem $big -- 'echo ran${HEAVYQ_TIGHT}'))" "COMPLETED*ran"
  ok "and that is on record" "$(jq -c 'select(.e=="started") | .tight' $D/q/events-*.jsonl | tail -1)" "true"
  one=$(sub -n alone --mem 0.2 -- "$(hold alone)"); running alone; two=$(sub -n second --mem $big -- echo second); sleep 3; ok "but only alone" "$(short second)" "PENDING*memory pressure"
  go alone; ok "then it is its turn" "$($MACQ wait $one $two)" "COMPLETED*COMPLETED"
  export HEAVYQ_FREE=$(( ram / 10 + 0.3 )); three=$(HEAVYQ_PATIENCE=30 sub -n toomuch --mem $big -- echo toomuch); sleep 6; ok "later if the apps cannot make that much room" "$(HEAVYQ_PATIENCE=30 short toomuch)" "PENDING*memory pressure"
  export HEAVYQ_FREE=16; HEAVYQ_ROOM=9; four=$(sub -n next --mem 0.2 -- echo next); ok "a small one does not take the turn of a large one" "$(short next)" "PENDING*memory pressure"; $MACQ cancel $three $four >/dev/null
  ok "it is stopped if the Mac gets into danger" "$(HEAVYQ_TIGHT=1 HEAVYQ_COMPRESSED=0.9 MACQ_RAM=2 $MACQ _guard --key none --mem 2 -- ${EAT/SECS/99}; echo code=$?)" "of the 2 GB it asked for*out of memory although*the open apps left too little*code=137" ;;
choices)
  export HEAVYQ_PRESSURE=2 HEAVYQ_ROOM=0.1 MACQ_ASK_AFTER=1; quarter=$(( $(sysctl -n hw.memsize) / 2**32 ))
  agent() { CLAUDECODE=1 CLAUDE_CODE_SESSION_ID=$1 $MACQ "${@:2}" 2>&1 }
  from() { agent $1 submit "${@:2}" | sed -n 's/^job \([0-9]*\) submitted.*/\1/p' }
  a=$(from s1 -n big --mem $quarter -- echo ran); asked=$(agent s1 wait $a; echo code=$?)
  ok "a job that waits for memory wakes its session" "$asked" "is still waiting for memory*asked for*GB are free*never ran here before*starts by itself in about*macq start $a --why*macq cancel $a*code=75"
  ok "once" "$(CLAUDECODE=1 CLAUDE_CODE_SESSION_ID=s1 perl -e 'alarm 7; exec @ARGV' $MACQ wait $a 2>&1 | grep -c choices)" "0"
  ok "another session cannot decide for it" "$(agent s2 start $a --why 'in a hurry')" "another session sent job $a"
  ok "nor its own without a reason" "$(agent s1 start $a)" "say why"
  ok "its own can" "$(agent s1 start $a --why 'the user waits for it'; agent s1 wait $a)" "starts now*COMPLETED*ran"
  ok "a person at a terminal is not asked" "$(b=$(sub -n mine --mem $quarter -- echo mine); perl -e 'alarm 6; exec @ARGV' $MACQ wait $b 2>&1; $MACQ start $b; $MACQ wait $b)" "mine waits:*starts now*COMPLETED"
  export MACQ_RAM=1; hungry() { print "python3 -c 'import os,time; b=os.urandom(1<<20)*300; [time.sleep(0.2) for _ in iter(lambda: os.path.exists(\"$D/go-$1\"), True)]; print(\"done\")'" }
  c=$(from s1 -n hungry --mem 0.1 -- "$(hungry c)"); asked=$(agent s1 wait $c; echo code=$?)
  ok "one that takes too much is paused, not stopped" "$asked" "is paused, with its work so far kept*takes 0.3 GB and asked for 0.1*macq continue $c --mem N*macq cancel $c*code=75"
  ok "it stands still" "$($MACQ queue | grep hungry; ps -axo state=,command= | grep '[g]o-c' | cut -c1 | sort -u | tr -d '\n')" "RUNNING*paused at 0.3 GB, its session decides*T"
  ok "not less than it has, not more than the Mac" "$(agent s1 continue $c --mem 0.2 --why x; agent s1 continue $c --mem 9 --why x)" "takes 0.3 GB already*at most on this Mac"
  ok "and goes on when its session says so" "$(agent s1 continue $c --mem 0.5 --why 'nearly there'; go c; agent s1 wait $c)" "goes on, with up to 0.5*COMPLETED*done"
  e=$(from s1 -n stopped --mem 0.1 -- "$(hungry e)"); agent s1 wait $e >/dev/null; $MACQ cancel $e >/dev/null; sleep 4
  ok "a paused one can be cancelled" "$($MACQ queue | grep ' stopped '; ps -axo command= | grep -c '[g]o-e')" "CANCELLED*0"
  ok "nobody answers: it is stopped in the end" "$($MACQ wait $(MACQ_UNANSWERED=4 sub -n silent --mem 0.1 -- "$(hungry f)"))" "KILLED*nobody said what to do"
  ok "it is on record what was asked and chosen" "$(jq -c 'select(.e == "asked" or .e == "chose") | [.about // .what, .why // ""]' $D/q/events-*.jsonl | tr '\n' ' ')" '"start",""*"start","the user waits for it"*"paused"*"continue","nearly there"*' ;;
others)
  # What differs from one person to the next: time zone, shell, Python, settings, how many jobs wait.
  now=$(sub -n home -p sim --cpu 1 --mem 0.5 -- "$(hold home)"); running home
  ok "a session in another time zone sees the same queue" "$(TZ=Asia/Tokyo $MACQ queue | grep ' home '; $MACQ queue | grep ' home ')" "RUNNING*RUNNING"
  away=$(TZ=Asia/Tokyo sub -n away -p sim --cpu 1 --mem 0.5 -- echo away); sleep 2
  ok "and waits for the lock of a job here" "$($MACQ queue | grep -e ' home ' -e ' away ')" "RUNNING*PENDING*lock sim"; go home; $MACQ wait $now $away >/dev/null
  ok "a job may open as many files as elsewhere" "$(ulimit -n 256; $MACQ wait $(sub -n files --mem 0.2 -- 'python3 -c "f = [open(\"/dev/null\") for _ in range(900)]; print(len(f))"'))" "COMPLETED*900"
  ok "a command for bash runs in bash" "$(SHELL=/bin/bash; export SHELL; $MACQ wait $(sub -n bash --mem 0.1 -- 'a="x y"; for i in $a; do echo "[$i]"; done'))" "*x\]*y\]"
  mkdir -p $D/odd; print 'raise SystemExit("the wrong module")' > $D/odd/secrets.py; cp $D/odd/secrets.py $D/odd/json.py; print '#!/bin/sh\necho "pyenv: no version set" >&2; exit 127' > $D/odd/python3; chmod +x $D/odd/python3
  ok "a project with modules and a python of its own changes nothing" "$(cd $D/odd; PATH=$D/odd:$PATH PYTHONPATH=. $MACQ queue)" "in use"
  ok "nor does a setting with a unit" "$(HEAVYQ_MEM=8GB MACQ_NIGHT=22:30-6:30 MACQ_AWAY=soon $MACQ queue | head -1)" "/8 GB*"
  pueue parallel -g macq 2 >/dev/null; for i in 1 2 3; do sub -n night$i --mem 0.1 --tonight -- true >/dev/null; done
  ok "however many wait, the next one runs" "$($MACQ wait $(sub -n after --mem 0.1 -- echo after))" "COMPLETED*after"
  ok "waiting for a job says why it waits" "$(perl -e 'alarm 3; exec @ARGV' $MACQ wait $($MACQ queue --json | jq '[.jobs[] | select(.name == "night1").id][0]') 2>&1)" "night1 waits: for tonight"
  $MACQ cancel $($MACQ queue --json | jq -r '.jobs[] | select(.state == "PENDING").id') >/dev/null
  ok "without the queue it says what to do" "$(PUEUE_CONFIG_PATH=$D/none.yml $MACQ queue 2>&1)" "not running. Run: macq setup" ;;
install)
  # With HEAVYQ_DIR set, setup keeps to that folder and starts a daemon of its own instead of a login service.
  unset HEAVYQ_CPU; plist=$D/q/Library/LaunchAgents/mac-queue.pueued.plist; link=$D/q/.local/bin/macq; pueue shutdown >/dev/null 2>&1; sleep 0.5
  ok "before setup the facts say what is missing" "$($MACQ doctor)" "THIS MAC*macOS *GB*STILL TO DO*macq setup --dry-run"
  ok "also as data" "$($MACQ doctor --json | jq -c '[.mac.memory_gb > 0, .mac.cores > 0, (.settings | length) > 5, (.to_do | length) > 0]')" "\[true,true,true,true\]"
  ok "a preview changes nothing" "$($MACQ setup --dry-run --terminal; ls $plist $link 2>&1)" "is going to*logged in*Nothing has been changed*No such file*No such file"
  ok "setup says what it did" "$($MACQ setup --terminal; ls $plist $link)" "Done:*undoes it*bin/macq*plist"
  ok "the demo shows that it works" "$(cd $D; $MACQ demo)" "A job ran: hello from a job in*macq-demo"
  bad=$($MACQ config memory lots 2>&1; $MACQ config night 7-7 2>&1; $MACQ config colour red 2>&1)
  ok "a wrong setting says what is right" "$bad" "number of GB from 1 to*two full hours*no setting colour. There is memory"
  ok "an agent gives a reason" "$(CLAUDECODE=1 $MACQ config night 0-8 2>&1)" "say why"
  $MACQ config memory "3 GB" --why "a virtual machine takes the rest" >/dev/null; $MACQ config night 0-8 >/dev/null; $MACQ config shows "Deckset, My Slides" >/dev/null
  ok "a choice holds for every session, with its reason" "$($MACQ queue | head -1; $MACQ config memory; cd $D; env -i HOME=$HOME PATH=$PATH HEAVYQ_DIR=$D/q PUEUE_CONFIG_PATH=$D/c.yml $MACQ config)" "0/3 GB*3 *a virtual machine takes the rest*night *0-8*shows *Deckset*My Slides"
  ok "a job larger than that is refused" "$($MACQ submit --mem 4 -- true 2>&1)" "4 GB is more than this Mac gives"
  ok "a variable of one session is pointed out" "$(HEAVYQ_MEM=5 $MACQ doctor)" "CAREFUL: HEAVYQ_MEM is set in this session's environment*macq config memory"
  ok "and taken back" "$($MACQ config memory --default; $MACQ config memory)" "for every session*default"
  ok "a broken file stops nothing" "$(print '{"memory": 5, "night"' > $D/q/settings.json; $MACQ queue | head -1)" "in use"
  ok "undone, it says what is left" "$($MACQ setup --remove; ls $plist $link 2>&1)" "stopped the service*deleted*deleted*claude plugin uninstall*rm -r*No such file*No such file"
  pueued -d >/dev/null 2>&1; sleep 0.5 ;;
left)
  # A server that detached itself, one of a session that has ended, and one that is not from Claude at all.
  export MACQ_LEFT_AFTER=0 MACQ_LEFT_ONLY=t-; agent() { CLAUDECODE=1 CLAUDE_CODE_SESSION_ID=$1 $MACQ "${@:2}" 2>&1 }
  py=$(for p in /opt/homebrew/bin/python3 /usr/local/bin/python3 $(which python3); do [ -x $p ] && print $p && break; done)
  print 'import http.server, sys\nhttp.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), http.server.SimpleHTTPRequestHandler).serve_forever()' > $D/server.py
  print 'import os, time\nb = os.urandom(1 << 20) * 330\nopen(__file__ + str(os.getpid()), "w")\ntime.sleep(900)' > $D/hoard.py; port=$((20000 + RANDOM % 20000))
  mkdir -p $D/app; git init -q $D/app; cd $D/app
  (CLAUDE_CODE_SESSION_ID=t-me nohup $py $D/server.py $port >/dev/null 2>&1 &); (CLAUDE_CODE_SESSION_ID=t-gone nohup $py $D/hoard.py >/dev/null 2>&1 &); (env -u CLAUDE_CODE_SESSION_ID nohup $py $D/hoard.py mine >/dev/null 2>&1 &)
  until curl -s -o /dev/null http://127.0.0.1:$port && [[ $(ls $D | grep -c 'hoard.py[0-9]') -eq 2 ]]; do sleep 0.3; done
  $MACQ _sample; all=$($MACQ left)
  ok "what sessions left running is found, however it detached itself" "$all" "hoard.py in *app: 0.3 GB*idle*server.py in *app*listens on port $port, nobody is connected"
  ok "and nothing that is not from a session" "$(print $all | grep -c hoard.py)" "1"
  pid() { $MACQ left --json | jq ".[] | select(.name == \"$1\").pid" }; server=$(pid server.py); hoard=$(pid hoard.py)
  ok "a session hears of it, also what an ended one left in its project" "$(agent t-me left --tell t-me)" "An earlier session left these*hoard.py*macq left --stop PID*mention it to the user"
  ok "once" "$(agent t-me left --tell t-me)" ""
  rm $D/q/left-said.json; ok "or from the queue, where the session runs an old mod" "$(agent t-me queue | grep -A9 'From mac-queue'; echo "then:$(agent t-me queue | grep -c 'From mac-queue')")" "An earlier session left these*hoard.py*then:0"
  ok "another project does not" "$(cd /; $MACQ left --json | jq length; agent t-else left --tell t-else)" "2"
  ok "keeping it takes a reason, and is remembered" "$(agent t-me left --keep $server; agent t-me left --keep $server --why 'the user has the page open'; $MACQ left)" "say why*stays*kept: the user has the page open"
  (exec $py -c "import socket, time; s = socket.create_connection(('127.0.0.1', $port)); time.sleep(60)" >/dev/null 2>&1 &); sleep 1
  ok "one in use is not ended by mistake" "$(agent t-me left --stop $server)" "is in use: 1 connection to port $port*--anyway"
  ok "anything else is not touched" "$(agent t-me left --stop $$)" "nothing that a session left running"
  ok "ended, it is gone, with what it held" "$(agent t-me left --stop $hoard 1; echo code=$?; sleep 0.5; ps -p $hoard -o pid= | wc -l)" "1 is nothing that*has ended, 0.3 GB are free again*code=1*0"
  agent t-me left --stop $server --anyway --why test >/dev/null
  ok "it is on record" "$(jq -c 'select(.e == "left") | .what' $D/q/events-*.jsonl | tr '\n' ' ')" '"told"*"kept"*"stopped"*"stopped"'
  pkill -f $D/hoard.py; pkill -f "'127.0.0.1', $port"; cd $HERE/.. ;;
network)
  look() { rm -f $D/q/sampled; MACQ_NET=$1 $MACQ _sample }; G=1000000000
  ok "an ordinary network is not worth a word" "$(look 'en0|home||5'; $MACQ network; $MACQ queue; ls $D/q/net-state 2>&1)" "counts as unlimited*No such file"
  look "en0|phone|a hotspot|$G"; export MACQ_NET="en0|phone|a hotspot|$G"
  ok "a hotspot is" "$($MACQ queue; cat $D/q/net-state)" "Metered connection*a hotspot*metered"
  ok "without a plan it asks for it" "$($MACQ network)" "0.0 GB used since*macq config data"
  ok "the plan is checked" "$($MACQ config data plenty 2>&1; $MACQ config data '8 gb from 15' --why 'my phone')" "GB a month, such as 8*data is 8 from 15 now"
  look "en0|phone|a hotspot|$((3 * G))"; look "en0|phone|a hotspot|$((G / 2))"
  ok "what goes through it is counted, also when the counter starts anew" "$($MACQ network)" "2.5 of 8 GB used since * 15*to go"
  look 'en0|home||900'; look "en0|home||$((90 * G))"; look "en0|phone|a hotspot|$((91 * G))"
  ok "what goes through others is not" "$($MACQ network)" "2.5 of 8 GB"
  look "en0|phone|a hotspot|$((95 * G))"
  ok "a session hears when little is left" "$($MACQ board --json | jq -r '.netState, .net'; cat $D/q/net-state)" "metered-low*6.5 of 8 GB*better left for Wi-Fi*metered-low"
  look "en0|phone|a hotspot|$((97 * G))"; ok "and when nothing is" "$($MACQ board --json | jq -r '.netState, .net')" "metered-over*the plan is used up"
  export MACQ_NET="en0|cafe||0"; look "$MACQ_NET"; ok "then that it is over" "$($MACQ board --json | jq -r '.netState, .net'; cat $D/q/net-state)" "free*back on an ordinary connection*free"
  ok "one that macOS does not know can be named" "$($MACQ network --metered --why 'a travel router'; MACQ_NET='en0|home||0' $MACQ network; $MACQ network --forget)" "Metered connection*a travel router*counts as unlimited*counts as unlimited" ;;
updates)
  make() { mkdir -p $D/cache/$1; cp -R $HERE/../{bin,lib,.claude-plugin} $D/cache/$1/; sed -i '' "s/\"version\": \"[^\"]*\"/\"version\": \"$1\"/" $D/cache/$1/.claude-plugin/plugin.json; sed -i '' "s/Nothing is posted./Nothing is posted, says $1./" $D/cache/$1/bin/macq; }
  make 0.9.0; make 0.10.0; old=$D/cache/0.9.0/bin/macq
  ok "an old version hands over to the newest" "$($old board)" "says 0.10.0"
  ok "the newest works by itself" "$($D/cache/0.10.0/bin/macq board)" "says 0.10.0"
  make 0.11.0; print 'raise RuntimeError("broken release")' > $D/cache/0.11.0/lib/gates.py
  ok "a broken one is not used" "$($old board)" "says 0.10.0"; ok "and health says so" "$($old health)" "a new version does not work here*broken release"
  make 0.12.0; ok "the next good one is" "$($old board)" "says 0.12.0"
  ok "jobs sent with an old version run with the new one" "$($old submit -n x --mem 0.1 -- echo hi >/dev/null; $old wait 0; $old log 0)" "COMPLETED*hi"
  ok "a clone stays as it is" "$($MACQ board)" "Nothing is posted." ;;
runaway)
  export MACQ_RAM=1 HEAVYQ_PRESSURE=2
  cat > $D/eat.py <<'P'
import os, sys, time
held = []
for _ in range(int(sys.argv[1])): held.append(os.urandom(1 << 20) * 40); time.sleep(0.8)
time.sleep(600)
P
  cat > $D/session.zsh <<P
/bin/zsh -c "python3 $D/eat.py 40; echo ended" & one=\$!
/bin/zsh -c "python3 $D/eat.py 3; true" & fine=\$!
wait \$one; $MACQ board --json > $D/read; kill -0 \$fine && echo runs > $D/fine; pkill -f $D/eat.py; true
P
  (exec -a claude /bin/zsh -f $D/session.zsh) >/dev/null 2>&1 & export MACQ_SESSION=$!; until [[ -n $(pgrep -f "$D/eat.py 40") ]]; do sleep 0.2; done
  for i in {1..12}; do rm -f $D/q/sampled; $MACQ _sample; [ -e $D/read ] && break; sleep 2; done; for i in {1..90}; do [ -e $D/fine ] && break; sleep 0.3; done; pkill -f $D/eat.py
  ok "a command that grows without end is stopped, and its session told" "$(jq -r '.posts[].text' $D/read)" "stopped at 0.*eat.py"
  ok "its other command goes on" "$(cat $D/fine)" "runs"
  ok "the other sessions do not get to read that" "$($MACQ board; $MACQ queue --json | jq -c .board)" "Nothing is posted*\[\]"
  ok "it is on record" "$(jq -c 'select(.e=="runaway") | .what' $D/q/events-*.jsonl)" "eat.py" ;;
times)
  export HEAVYQ_CPU=1
  first=$(sub -n nap --mem 0.1 -- sleep 6); short=$(sub -n short --mem 0.1 -- sleep 3); bad=$(sub -n bad --mem 0.1 -- 'sleep 1; exit 1')
  ok "no guess without a past run" "$($MACQ queue --json | jq -r '[.jobs[].when] | join("")')," ","
  $MACQ wait $first $short $bad >/dev/null
  ok "only runs that worked are kept" "$(wc -l < $D/q/history.jsonl) $(stat -f %Lp $D/q/history.jsonl)" "2 600"
  ok "the history holds no commands" "$(grep -c -e sleep -e nap $D/q/history.jsonl)" "0"
  again=$(sub -n nap --mem 0.1 -- 'sleep 6 2>&1 | tail -3'); until $MACQ queue | grep -q "$again  nap .*RUNNING"; do sleep 0.2; done
  ok "it says when it starts and how long it takes" "$($MACQ submit -n short --mem 0.1 -- sleep 3)" "starts in about*takes about"
  ok "a running job says what is left" "$($MACQ queue)" "RUNNING*1 cpu, 0.1 GB · "
  $MACQ wait $again $((again + 1)) >/dev/null ;;
cancel)
  stop=$(sub -n stop --mem 0.5 -- "sleep 6161 & sleep 6162")
  stubborn=$(sub -n stubborn --mem 0.5 -- "trap '' TERM; while :; do sleep 0.6163; done")
  later=$(sub -n later --mem 0.5 --after $stop -- echo never)
  sleep 2
  ok "running job shows" "$($MACQ queue | grep 'stop ')" "RUNNING"
  ok "both halves of it run" "$(pgrep -f '^sleep 616[12]' | wc -l)" "2"
  $MACQ cancel $stop $stubborn >/dev/null; sleep 4
  ok "cancelled" "$($MACQ queue -a | grep 'stop ')" "CANCELLED"
  ok "cancel stops the whole job" "$(pgrep -f '^sleep 616[12]' | wc -l)" "0"
  sleep 10
  ok "a job that ignores the request is killed" "$(pgrep -f 'sleep 0.6163' | wc -l)" "0" ;;
esac
ok "$1: ledger empty at the end" "$($PWD/bin/heavy status >/dev/null; ls $D/q/jobs | wc -l)" "0"
exit $fail
