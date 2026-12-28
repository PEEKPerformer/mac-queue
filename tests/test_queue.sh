#!/bin/zsh
# Runs real jobs through throwaway pueue daemons and ledgers, never the live ones.
# With no argument the parts run side by side, each with a daemon of its own.
HERE=${0:A:h}
if [[ -z $1 ]]; then
  pids=(); for part in order limits cancel; do $HERE/test_queue.sh $part & pids+=($!); done
  fail=0; for p in $pids; do wait $p || fail=1; done; exit $fail
fi
cd $HERE/..; MACQ=$PWD/bin/macq; D=$(mktemp -d /tmp/macqtest.XXXX); mkdir -p $D/{data,rt,q}
print "shared:\n  pueue_directory: $D/data\n  runtime_directory: $D/rt\n  unix_socket_path: $D/rt/s\ndaemon: {}\nclient: {}" > $D/c.yml
export PUEUE_CONFIG_PATH=$D/c.yml HEAVYQ_DIR=$D/q HEAVYQ_FREE=16 HEAVYQ_COMPRESSED=0 HEAVYQ_PRESSURE=1 HEAVYQ_CPU=8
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
  b1=$(sub -n build1 -p build --mem 1 --cpu 1 -- sleep 4)
  b2=$(sub -n build2 -p build --mem 1 --cpu 1 -- echo second)
  sleep 1.5
  ok "second build waits for the lock" "$($MACQ queue | grep build2)" "PENDING*lock xcode"
  ok "good job" "$($MACQ wait $good; echo code=$?)" "COMPLETED*a b 2*mac-queue*code=0"
  ok "separate words keep their quoting" "$($MACQ wait $words)" 'two  spaces $HOME'
  ok "failing job passes its code on" "$($MACQ wait $bad; echo code=$?)" "FAILED exit 3*code=3"
  ok "dependent job runs" "$($MACQ wait $dep)" "COMPLETED*after"
  ok "dependent of a failure is skipped" "$($MACQ wait $skip; echo code=$?)" "SKIPPED*code=1"
  ok "second build ran" "$($MACQ wait $b2)" "COMPLETED*after 0s*second"
  ok "json for the pane" "$($MACQ queue --json | jq -r '.jobs[-1] | "\(.id) \(.name) \(.state)"')" "$b2 build2 COMPLETED"
  ok "no blocks yet" "$($MACQ blocks)" "nothing refused"
  for n in '{"event":"blocked","program":"swift build","part":"swift build"}' '{"event":"skipped","program":"swift build","part":"swift build -c x","seconds":4}'; do print -r -- $n | $MACQ _note; done
  ok "blocks are counted" "$($MACQ blocks)" "swift build*1*1*4s*skipped*swift build -c x"
  ok "only you can read them" "$(stat -f %Lp $D/q/blocks.jsonl)" "600"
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
