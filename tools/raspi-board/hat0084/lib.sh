#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Shared helpers of the group scripts of task 0084 (sourced, not run). Runs ON THE BOARD as klaus.
#   item NAME PASS|FAIL|INFO "detail"   record one result (printed, and kept for the summary)
#   finish GROUP                        write $WORK/${SUMMARY_PREFIX:-hat0084}_GROUP_summary.json and print the readable lines; exit 0 only if no item failed
#   ctl ARGS...                         tools/sx1255_ctl.py --json ARGS (on the bookkeeping cores 0-1, SCHED_OTHER); output in $CTL_OUT, exit code in $CTL_RC
#   jf 'EXPR'                           evaluate a Python expression on the JSON in $CTL_OUT (variable d)
HERE=$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)
WORK=$(cd "$HERE/../../.." && pwd)               # work/tools/raspi-board/hat0084 -> work
CTL_PY=${CTL_PY:-$WORK/tools/sx1255_ctl.py}
ITEMS=$(mktemp)
trap 'rm -f "$ITEMS"' EXIT
item() { printf '%s\t%s\t%s\n' "$1" "$2" "$3" >> "$ITEMS"; printf '%-5s %s: %s\n' "$2" "$1" "$3"; }
ctl() {
    CTL_OUT=$(taskset -c 0-1 chrt -o 0 python3 "$CTL_PY" --json "$@" 2>&1); CTL_RC=$?
    printf '#ctl %s -> rc %s: %s\n' "$*" "$CTL_RC" "$(printf '%s' "$CTL_OUT" | cut -c1-400)"
}
# task 0091 U: every python3 of these helpers runs on cores 0-1 at SCHED_OTHER (a script re-executed by board_placement.sh is at FIFO 80 on core 2, where a python
# start blocked the I/O thread's core for 80-150 ms)
jf() { printf '%s' "$CTL_OUT" | taskset -c 0-1 chrt -o 0 python3 -c 'import sys, json; d = json.load(sys.stdin); print(eval(sys.argv[1]))' "$1" 2>/dev/null; }
finish() {
    local g=$1 out=$WORK/${SUMMARY_PREFIX:-hat0084}_${1}_summary.json
    taskset -c 0-1 chrt -o 0 python3 - "$ITEMS" "$g" "$out" <<'PY'
import sys, json, time
items = [dict(zip(("name", "result", "detail"), l.rstrip("\n").split("\t", 2))) for l in open(sys.argv[1])]
fails = [i for i in items if i["result"] == "FAIL"]
d = {"group": sys.argv[2], "date": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "ok": not fails,
     "n_pass": sum(i["result"] == "PASS" for i in items), "n_fail": len(fails), "items": items}
json.dump(d, open(sys.argv[3], "w"), indent=1)
print("SUMMARY %s: %s (%d pass, %d fail) -> %s" % (d["group"], "OK" if d["ok"] else "FAILED", d["n_pass"], d["n_fail"], sys.argv[3]))
for i in fails: print("  FAIL", i["name"], "-", i["detail"])
sys.exit(0 if d["ok"] else 1)
PY
}
