#!/usr/bin/env bash
# Formal equivalence of the puzzle chip's gate netlist (recovered from the puzzle's GDS)
# and the reference model test/puzzle/starchip_ref.v, on every input sequence that starts
# with a reset. Two parts (miters in starchip_miter.v):
#   A  success always, and O except while the success reply shows;
#   C  O and success always, for sequences that send the solution's cells.
# With part B (unique_board.py: exactly one board is valid), A and C give equal outputs on
# every sequence: the success reply shows only after a valid board, which is the solution.
#
#   bash test/puzzle/equiv_puzzle.sh PUZZLE_REPO PART [FLOAT] [OUT] [CONTROL]
#
# PUZZLE_REPO holds netlist_geometry.json, pin_nets_geometry.json and sky130_fd_sc_hd/ (as
# test/puzzle/fetch.sh builds it; nothing from it is copied here). PART is A or C. FLOAT (0 or 1) is
# the value of the one undriven net in both the netlist and the model. CONTROL makes a check
# that must FAIL:
#   region  the model with cell (0,0) moved from region 0 to region 5 (part A)
#   float   the model built for the other FLOAT value (part A; its counterexample is sought on
#           top_board, the part A miter driven by one touching board, by BMC)
#   text    the model's success reply with its first byte changed (part C)
#   gate    the netlist with one gate in success's cone replaced by its inverse (A or C)
# Needs python3, yosys and yosys-abc (OSS CAD Suite).
#
# proc -norom keeps case tables (corr.vh) as logic: as a ROM, the table read by the byte
# counter b (no reset) took a copy of b's flip-flop into its read port, a register that
# equals b only on reachable states and is free in an induction step.
#
# The miter: one step is one clock cycle, inputs (rst_n, enable, I) free on every step and
# stable across each rising edge, as in the puzzle's VCD. rst_n is low on the first step and
# free afterwards; async2sync makes a low rst_n act within its own step (the outputs show the
# reset values at once), which is what an asynchronous reset that falls while clk is low
# does before the next edge. Flip-flops start at arbitrary values (write_aiger -zinit adds an
# input for each uninitialised one; four of the netlist's have no reset). From the second
# step on, the outputs are compared on every step. ABC proves the miter's output is never 1
# by 1-induction (bmc3 for the base case, ind for the step), else by dprove (signal
# correspondence, then PDR), which also gives the counterexample when there is one.

set -euo pipefail
PUZ=${1:?puzzle repository path}
PART=${2:?part A or C}
FLOAT=${3:-0}
OUT=${4:-$PWD/puzzle-equiv}
CONTROL=${5:-none}
HERE=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$OUT"
cd "$OUT"

case $PART in A) TOP=top ;; C) TOP=top_sol ;; *) echo "PART must be A or C"; exit 2 ;; esac
REF_FLOAT=$FLOAT
[ "$CONTROL" = float ] && REF_FLOAT=$((1 - FLOAT))
[ "$CONTROL" = float ] && [ "$PART" = A ] && TOP=top_board
cp "$HERE/starchip_ref.v" ref.v
case $CONTROL in
  region) python3 "$HERE/edit_once.py" ref.v "44'h00000112334" "44'h50000112334" ;;
  text)   python3 "$HERE/edit_once.py" ref.v '"(* TWO STARS *)"' '"[* TWO STARS *)"' ;;
esac
NETCTL=none
[ "$CONTROL" = gate ] && NETCTL=gate
python3 "$HERE/write_netlist.py" "$PUZ" "$FLOAT" net.v "$NETCTL"
python3 "$HERE/correspondence.py" "$PUZ" "$FLOAT" corr.vh
SOL=$(python3 "$HERE/stimuli.py" --solution-bits)
TOUCH=$(python3 "$HERE/stimuli.py" --touching-bits)
sed -e "s/REF_FLOAT/$REF_FLOAT/" -e "s/SOL_BITS/121'b$SOL/" -e "s/BOARD_BITS/121'b$TOUCH/" \
  "$HERE/starchip_miter.v" > miter.v

yosys -q -l aig.log -p "
read_verilog ref.v
read_verilog net.v
read_verilog -formal miter.v
hierarchy -top $TOP
proc -norom; flatten
memory
async2sync
setundef -undriven -anyseq
opt -fast; techmap; opt -fast
dffunmap
abc -g AND; aigmap; opt_clean
stat
write_aiger -zinit miter.aig"
yosys-abc -c "read_aiger miter.aig; print_stats" | tee stats.log
if [ "$TOP" = top_board ]; then
  # no free inputs: BMC past the touching reply (cells end at step 122, 16 reply bytes)
  yosys-abc -c "read_aiger miter.aig; bmc3 -F 160" | tee bmc.log
  if grep -q "asserted in frame" bmc.log; then
    FRAME=$(grep -o 'asserted in frame [0-9]*' bmc.log | tail -1)
    echo "NOT EQUIVALENT: $FRAME on the touching board (PART=$PART, FLOAT=$FLOAT, CONTROL=$CONTROL)"
  else
    echo "NOT PROVED, no counterexample on the touching board (PART=$PART, FLOAT=$FLOAT, CONTROL=$CONTROL)"
  fi
  exit 1
fi
# First 1-induction: the base case (no failure in the first 4 steps from the start, by BMC)
# and the inductive step (from any state without failure, the next step has none either).
# ABC's `ind -F 2` is that step: -F counts the hypothesis frame and the frame checked
# (calibrated below on ind_calibrate.v, two circuits of known depth). The property is the
# outputs AND pairs_ok AND inv (and in part C the CRC and model tables), all asserted, none
# assumed: the strengthening is what makes it 1-inductive.
for m in one two; do
  yosys -q -p "read_verilog -formal $HERE/ind_calibrate.v; hierarchy -top $m; proc; flatten
    async2sync; opt -fast; techmap; opt -fast; dffunmap; abc -g AND; aigmap; opt_clean
    write_aiger -zinit calib_$m.aig"
done
CAL_ONE=$(yosys-abc -c "read_aiger calib_one.aig; ind -F 2")
CAL_TWO=$(yosys-abc -c "read_aiger calib_two.aig; ind -F 2")
if ! grep -q "Networks are equivalent" <<< "$CAL_ONE"; then
  echo "calibration: ind -F 2 did not prove a 1-inductive miter"; exit 1
fi
if grep -q "Networks are equivalent" <<< "$CAL_TWO"; then
  echo "calibration: ind -F 2 proved a miter that is not 1-inductive"; exit 1
fi
yosys-abc -c "read_aiger miter.aig; bmc3 -F 4" | tee base.log
yosys-abc -c "read_aiger miter.aig; ind -v -F 2" | tee ind.log
if grep -q "No output asserted in 4 frames" base.log && grep -q "Networks are equivalent" ind.log; then
  echo "EQUIVALENT by 1-induction (PART=$PART, FLOAT=$FLOAT, CONTROL=$CONTROL)"
  exit 0
fi
# Otherwise ABC's dprove (signal correspondence, then PDR): a proof, or a counterexample
# (the controls end here).
timeout "${EQUIV_TIMEOUT:-3600}" yosys-abc -c "read_aiger miter.aig; dprove -v -T ${PDR_SECONDS:-1800}" | tee dprove.log || true
if grep -q "Networks are equivalent" dprove.log; then
  echo "EQUIVALENT (PART=$PART, FLOAT=$FLOAT, CONTROL=$CONTROL)"
  exit 0
fi
grep -qi "not equivalent" dprove.log && grep "asserted in frame" dprove.log | tail -1
echo "NOT PROVED (PART=$PART, FLOAT=$FLOAT, CONTROL=$CONTROL)"
exit 1
