#!/usr/bin/env bash
# Exclusion audit (3.4, 2026-12-01): prove a mutant the tests let through changes nothing the
# rest of the chip reads, one unit at a time, instead of the whole chip (formal/equiv.sh,
# which leaves every mutant in test/mutation/run_mutants.py's EXCLUDED undecided in 30 min).
#
#   formal/xaudit/xaudit.sh UNIT MUTANT_ID [TIMEOUT_S] [MODE]      one result line
#     UNIT       line line3 host host_stale core corel core_dbgctx cap mon ctx (formal/xaudit/mkmiter.py)
#     MUTANT_ID  a generated mutant's id, `none` (sanity: PROVED), or file=PATH (a canary)
#     MODE       scorr (default): scorr -c, the proof used for line, host, host_stale, cap, mon, ctx;
#                lscorr: fold, scorr -l, scorr, with every register initialised to 0 (XM_ZINIT=1,
#                sound when every register of the units has an asynchronous reset and the
#                template's own registers have explicit inits): core, core_dbgctx, line3;
#                bmc: a counterexample search (sby, BMC_DEPTH, 30)
#   XAUDIT_RUNS  work directory (default /tmp/xaudit_runs)
#
# Each <module>_xm.v here holds the original unit and the mutant side by side, with the same
# inputs, in the environment the unit's own proofs use (whose assumptions the core or the
# host proves; each template says which), and asserts that every output the chip reads is
# equal in every cycle, reset included, each under the condition in which it is read. The
# miter becomes an AIG exactly as sby makes one for its abc engines (assumptions as AIGER
# constraints), then ABC: scorr -c (signal correspondence under the constraints), fold,
# orpos, and pdr on what is left (dprove when no latch is left).
#
# (Not used: &scorr -G, a prefix before the correspondence: it reduced a mutant that BMC
# refutes at frame 20, esc_core_stuck_1a9adeed, to a constant. Not sound for this.)
#
# Sanity per unit (2026-12-01): `none` PROVED, and mutants the campaign KILLED FAIL (line
# esc_line_const_e7d1672a, cap esc_cap_const_df53dd2f, mon esc_mon_const_63acae80, ctx
# esc_ctx_const_0a6c9587, host escapement_host_const_18d5493c, const_bd44d208,
# stuck_2ab603c1 and the v3.3 escapement_host.v). escapement_host_xl.v (sby, abc pdr, below)
# proves the two host facts the core miter assumes: run `xaudit.sh xl`.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
RUNS=${XAUDIT_RUNS:-/tmp/xaudit_runs}
U=$1; ID=${2:-none}; TO=${3:-1800}; MODE=${4:-scorr}
t0=$(date +%s)
if [ "$U" = xl ]; then
  W=$RUNS/xl; rm -rf "$W"; mkdir -p "$W"
  cat > "$W/xl.sby" <<EOF
[options]
mode prove

[engines]
abc pdr

[script]
read_verilog -DESC_NO_CG -DESC_HOST_CHECK esc_greg.v escapement_host.v
read -formal -DESC_NO_CG -DESC_HOST_CHECK escapement_host_xl.v
prep -top escapement_host_xl

[files]
$ROOT/src/esc_greg.v
$ROOT/src/escapement_host.v
$HERE/escapement_host_xl.v
EOF
  (cd "$W" && timeout "$TO" sby -f xl.sby > xl.out 2>&1)
  echo "xl XL-START/XL-DBG $(grep -o 'DONE ([A-Z]*' "$W/xl.out" | sed 's/DONE (//') $(( $(date +%s) - t0 ))s"
  exit 0
fi
W=$RUNS/$U-$ID-$MODE
if [ "$MODE" = bmc ]; then
  python3 "$HERE/mkmiter.py" "$U" "$ID" "$W" --engine bmc --depth "${BMC_DEPTH:-30}" > /dev/null \
    || { echo "$U $ID $MODE BUILD-FAIL"; exit 1; }
  (cd "$W" && timeout "$TO" sby -f xm.sby > sby.out 2>&1); rc=$?
  st=$(grep -o "DONE ([A-Z]*" "$W/sby.out" | tail -1 | sed 's/DONE (//'); [ $rc -eq 124 ] && st=TIMEOUT
  echo "$U $ID $MODE $st $(grep -o 'step [0-9]*' "$W/sby.out" | tail -1) $(( $(date +%s) - t0 ))s"
  exit 0
fi
python3 "$HERE/mkmiter.py" "$U" "$ID" "$W" > /dev/null || { echo "$U $ID $MODE BUILD-FAIL"; exit 1; }
cd "$W"
ZINIT=""; [ "${XM_ZINIT:-0}" = 1 ] && ZINIT="setundef -zero -init"
SCRIPT=$(sed -n '/^\[script\]/,/^\[files\]/p' xm.sby | sed '1d;$d')
# the passes of sby's prep and its abc engines' AIG (sby 0.6x: design.ys, design_prep.ys,
# design_aiger.ys), in one yosys run
cat > mkaig.ys <<EOF
$SCRIPT
hierarchy -smtcheck
$ZINIT
scc -select; simplemap; select -clear
memory_nordff
async2sync
chformal -assume -early
opt_clean
formalff -setundef -clk2ff -ff2anyinit -hierarchy
chformal -live -fair -cover -remove
opt_clean
check
setundef -undriven -anyseq
opt -fast
opt_clean
delete */t:\$print
hierarchy -simcheck
formalff -assume
flatten
setundef -undriven -anyseq
setattr -unset keep
delete -output
opt -full
techmap
opt -fast
memory_map -formal
formalff -clk2ff -ff2anyinit
simplemap
dffunmap
aigmap
opt_clean
# proc's don't-care defaults of fully covered cases (x): 0 in both copies, as esc_core.sby's pdr task
setundef -zero
stat
write_aiger -I -B -zinit -no-startoffset -map design_aiger.aim design_aiger.aig
EOF
yosys -q -l yosys.log mkaig.ys > /dev/null 2>&1 || { echo "$U $ID $MODE YOSYS-FAIL"; exit 1; }
if [ "$MODE" = lscorr ]; then
  PRE="read_aiger design_aiger.aig; print_stats; fold; scorr -l; print_stats; scorr; orpos; strash; print_stats"
else
  PRE="read_aiger design_aiger.aig; print_stats; scorr -c; print_stats; fold; orpos; strash; print_stats"
fi
timeout ${PRE_TO:-7200} yosys-abc -c "$PRE; write_aiger reduced.aig" > abc_pre.log 2>&1
lat=$(grep "lat =" abc_pre.log | tail -1 | sed 's/.*lat = *\([0-9]*\).*/\1/')
if [ "$lat" = 0 ]; then
  timeout 600 yosys-abc -c "read_aiger reduced.aig; dprove" > abc.log 2>&1
  if grep -q "UNSATISFIABLE\|Networks are equivalent" abc.log; then st=PROVED
  elif grep -q "SATISFIABLE\|NOT EQUIVALENT\|asserted" abc.log; then st=FAILED; else st=UNDECIDED; fi
else
  timeout $((TO + 300)) yosys-abc -c "read_aiger reduced.aig; pdr -T $TO" > abc.log 2>&1; rc=$?
  if grep -q "Property proved" abc.log; then st=PROVED
  elif grep -q "asserted in frame" abc.log; then st=FAILED
  elif [ $rc -eq 124 ]; then st=TIMEOUT
  else st=UNDECIDED; fi
fi
echo "$U $ID $MODE $st (latches after scorr: $lat) $(( $(date +%s) - t0 ))s"
