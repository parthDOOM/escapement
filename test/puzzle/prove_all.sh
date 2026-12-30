#!/usr/bin/env bash
# Every puzzle-chip proof and its controls (make puzzle-proofs): parts A and C for both values
# of the undriven net_589 must be EQUIVALENT, and each control must FAIL with a counterexample
# (equiv_puzzle.sh's header says what each changes). Part B, the board's uniqueness, needs no
# puzzle file and runs with the software tests (unique_board.py, test_puzzle_tools.py).
#
# Usage: test/puzzle/prove_all.sh PUZZLE_REPO [OUT_DIR]     (OUT_DIR default test/puzzle/build/proofs)
#   PUZZLE_REPO as test/puzzle/fetch.sh builds it. Needs python3, yosys and yosys-abc.
set -uo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
PUZ=${1:?puzzle directory (test/puzzle/fetch.sh)}
OUT=${2:-$ROOT/test/puzzle/build/proofs}
[ -f "$PUZ/pin_nets_geometry.json" ] || { echo "no puzzle files in $PUZ: make puzzle-files fetches them first" >&2; exit 2; }
mkdir -p "$OUT"
bad=0

job() {   # NAME EXPECT(PASS|FAIL) PART FLOAT CONTROL
  local name=$1 want=$2 t0 got
  t0=$(date +%s)
  # A proof counts only with its EQUIVALENT verdict, and a control only with a counterexample
  # (NOT EQUIVALENT, or ABC's "asserted in frame"): a run that fails for another reason (a
  # missing file, a tool error, a timeout) is neither, and fails this script either way.
  if bash "$ROOT/test/puzzle/equiv_puzzle.sh" "$PUZ" "$3" "$4" "$OUT/$name" "$5" > "$OUT/$name.log" 2>&1; then
    tail -1 "$OUT/$name.log" | grep -q '^EQUIVALENT' && got=PASS || got=ERROR
  elif grep -qE 'NOT EQUIVALENT|asserted in frame' "$OUT/$name.log"; then
    got=FAIL
  else
    got=ERROR
  fi
  printf '%-12s %s (must %s) %4ss  %s\n' "$name" "$got" "$want" "$(( $(date +%s) - t0 ))" "$(tail -1 "$OUT/$name.log")"
  [ "$got" = "$want" ] || bad=$((bad + 1))
}

job A0          PASS A 0 none
job C0          PASS C 0 none
job A1          PASS A 1 none
job C1          PASS C 1 none
job ctl-region  FAIL A 0 region
job ctl-float   FAIL A 0 float
job ctl-gateA   FAIL A 0 gate
job ctl-text    FAIL C 0 text
job ctl-gateC   FAIL C 0 gate
if [ $bad -eq 0 ]; then echo "PASS: 4 proofs equivalent, 5 controls caught"; else echo "FAIL: $bad of 9 not as required"; fi
exit $(( bad > 0 ))
