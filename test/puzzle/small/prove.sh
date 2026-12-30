#!/usr/bin/env bash
# starchip_small.v equals starchip_ref.v in every cycle after a reset, for every input: 1-induction with SymbiYosys.
# Then three mistakes that the proof has to catch. About a minute in all. Needs sby and bitwuzla (OSS CAD Suite) on PATH.
#   bash test/puzzle/small/prove.sh
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
FILES="starchip_small.v starchip_ref.v small_miter.v table.hex"

run() {   # NAME: proves the files in $WORK/NAME
  cd "$WORK/$1"
  cat > p.sby <<SBY
[options]
mode prove
depth 1
[engines]
smtbmc bitwuzla
[script]
read_verilog -formal -DPROOF starchip_small.v starchip_ref.v small_miter.v
prep -flatten -top small_miter
# the table as logic: as a memory it would hold anything in the induction's first state
memory_map -rom-only
opt -fast
async2sync
[files]
$(printf '%s\n' $FILES)
SBY
  sby -f p.sby > log.txt 2>&1
}
fresh() {   # NAME
  mkdir "$WORK/$1"
  cp "$HERE"/starchip_small.v "$HERE"/small_miter.v "$HERE"/table.hex "$HERE"/../starchip_ref.v "$WORK/$1"
}

fresh proof
run proof || { tail -20 "$WORK/proof/log.txt"; echo "NOT PROVED"; exit 1; }
echo "proved: starchip_small = starchip_ref"

control() {   # NAME FILE OLD NEW: one edit, after which the proof must fail on an assertion
  fresh "$1"
  [ "$(grep -cF -- "$3" "$WORK/$1/$2")" = 1 ] || { echo "control $1: its text is not there once"; exit 1; }
  python3 - "$WORK/$1/$2" "$3" "$4" <<'PY'
import sys
p, old, new = sys.argv[1:]
t = open(p).read()
open(p, "w").write(t.replace(old, new))
PY
  if run "$1"; then echo "control $1: NOT CAUGHT"; exit 1; fi
  grep -q "failed assertion\|Assert failed" "$WORK/$1/log.txt" || { tail -5 "$WORK/$1/log.txt"; echo "control $1: failed for another reason"; exit 1; }
  echo "caught: $1"
}
control neighbour starchip_small.v 'last[0] | last[10]' 'last[0] | last[9]'
control third-star starchip_small.v '- (cc == 2'"'"'d2)' '- 1'"'"'b0'
control reset starchip_small.v 'touch <= 0; replying' 'replying'
