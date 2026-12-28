#!/bin/zsh
# Runs real jobs through throwaway pueue daemons and ledgers, never the live ones.
# With no argument the parts run side by side, each with a daemon of its own.
HERE=${0:A:h}
if [[ -z $1 ]]; then
  pids=(); for part in order limits cancel priority times board; do $HERE/test_queue.sh $part & pids+=($!); done
  fail=0; for p in $pids; do wait $p || fail=1; done; exit $fail
fi
cd $HERE/..; MACQ=$PWD/bin/macq; D=$(mktemp -d /tmp/macqtest.XXXX); mkdir -p $D/{data,rt,q}
print "shared:\n  pueue_directory: $D/data\n  runtime_directory: $D/rt\n  unix_socket_path: $D/rt/s\ndaemon: {}\nclient: {}" > $D/c.yml
export PUEUE_CONFIG_PATH=$D/c.yml HEAVYQ_DIR=$D/q HEAVYQ_FREE=16 HEAVYQ_COMPRESSED=0 HEAVYQ_PRESSURE=1 HEAVYQ_CPU=8
unset CLAUDECODE CLAUDE_CODE_SESSION_ID MACQ_BY       # these jobs are the user's unless a test says otherwise
pueued -d >/dev/null; sleep 0.5
trap 'pueue shutdown >/dev/null 2>&1; sleep 0.3; rm -rf $D' EXIT
fail=0; ok() { if [[ $2 == *$~3* ]]; then print "ok   $1"; else print "FAIL $1\n  wanted: $3\n  got: $2"; fail=1; fi }
sub() { $MACQ submit "$@" | sed -n '1s/job \([0-9]*\).*/\1/p' }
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
  ok "good job" "$($MACQ wait $good; echo code=$?)" "COMPLETED*a b 2*mac-queue*code=0"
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
  ok "a note keeps its job and its words" "$($MACQ notes)" "1. *a session in mac-queue, version*about job $bad bad, FAILED, priority 50, exit 3*Refused \`swift build --show-bin-path\`, which*2. *you*second one"
  ok "a closed note is gone" "$($MACQ notes --done 1; $MACQ notes; $MACQ queue --json | jq .notes)" "note 1 closed*2. *second one*1"
  ok "a queue that is down says so" "$(PUEUE_CONFIG_PATH=$D/none.yml $MACQ queue --json 2>&1; echo code=$?)" "code=1"
  ok "too big is refused" "$($MACQ submit --mem 40 -- true 2>&1)" "another machine" ;;
limits)
  slow=$(sub -n slow --mem 0.5 --time 2s -- sleep 30)
  hog=$(sub -n hog --mem 0.1 -- ${EAT/SECS/25})
  tight=$(HEAVYQ_COMPRESSED=0.9 sub -n tight --mem 0.2 -- ${EAT/SECS/25})
  fine=$(sub -n fine --mem 0.2 -- ${EAT/SECS/5})
  ok "time limit" "$($MACQ wait $slow; echo code=$?)" "TIMEOUT*code=124"
  ok "twice its memory is killed" "$($MACQ wait $hog; echo code=$?)" "KILLED*over twice*code=137"
  ok "over its memory on a tight Mac is killed" "$($MACQ wait $tight; echo code=$?)" "KILLED*short on memory*code=137"
  ok "over its memory on a roomy Mac is left alone" "$($MACQ wait $fine)" "COMPLETED*peak 0.3 of 0.2 GB" ;;
priority)
  export HEAVYQ_CPU=1
  agent() { CLAUDECODE=1 CLAUDE_CODE_SESSION_ID=$1 $MACQ "${@:2}" 2>&1 }
  say() { print "echo $1 >> $D/order" }
  now=$(sub -n now --mem 0.1 -- sleep 7); sleep 1.2
  normal=$(sub -n normal --mem 0.1 -- "$(say normal)")
  low=$(sub -n low --mem 0.1 --priority 20 -- "$(say low)")
  sent=$(agent s1 submit -n high --mem 0.1 --priority 80 --why "talk at 2" -- "$(say high)"); high=${${sent#job }%% *}
  later=$(sub -n later --mem 0.1 --priority 30 -- "$(say later)")
  ok "it says who waits behind it" "$sent" "goes ahead of: 1 normal*2 low"
  ok "an agent has to say why" "$(agent s1 submit --priority 90 -- true)" "say why"
  sleep 1
  ok "the queue lists them in order" "$($MACQ queue | awk '/PENDING/ {printf $2" "}')" "high normal later low"
  ok "and gives the reason" "$($MACQ queue)" "says: talk at 2"
  ok "an agent can move another's job" "$(agent s2 move $low --priority 70 --why 'blocks my build')" "moved to priority 70"
  ok "the move and its reason are kept" "$($MACQ queue --json | jq -r ".jobs[] | select(.id==$low) | \"\(.priority) \(.moved.was) \(.moved.why) \(.moved.by.session)\"")" "70 20 blocks my build s2"
  ok "an agent cannot put a job first" "$(agent s2 move $low --first --why x)" "only the user"
  ok "the user can" "$($MACQ move $later --first)" "moved to the front"
  ok "an agent cannot undo that" "$(agent s2 move $later --priority 0 --why x)" "the user put this job"
  ok "a running job stays" "$($MACQ move $now --first 2>&1)" "not waiting"
  $MACQ wait $now $normal $low $high $later >/dev/null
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
  ok "a number is never used again" "$(agent s1 post next --for 1h)" "post 5 is up" ;;
times)
  export HEAVYQ_CPU=1
  first=$(sub -n nap --mem 0.1 -- sleep 6); short=$(sub -n short --mem 0.1 -- sleep 3); bad=$(sub -n bad --mem 0.1 -- 'sleep 1; exit 1')
  ok "no guess without a past run" "$($MACQ queue --json | jq -r '[.jobs[].when] | join("")')," ","
  $MACQ wait $first $short $bad >/dev/null
  ok "only runs that worked are kept" "$(wc -l < $D/q/history.jsonl) $(stat -f %Lp $D/q/history.jsonl)" "2 600"
  ok "the history holds no commands" "$(grep -c -e sleep -e nap $D/q/history.jsonl)" "0"
  again=$(sub -n nap --mem 0.1 -- 'sleep 6 2>&1 | tail -3'); until $MACQ queue | grep -q "$again  nap .*RUNNING"; do sleep 0.2; done
  ok "it says when it starts and how long it takes" "$($MACQ submit -n short --mem 0.1 -- sleep 3)" "starts in about 5s, takes about 5s"
  ok "a running job says what is left" "$($MACQ queue)" "RUNNING*1 cpu, 0.1 GB · about 5s left"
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
