#!/usr/bin/env bash
# Exclusion audit (3.4, 2026-12-02): dead-value proof of one esc_core mutant (see deadval.py), by k-induction
# with esc_core free-standing as esc_core.sby has it, every assertion of the design assumed
# (each proved for all time by its own task in esc_core.sby and the unit proofs, as the isa
# task assumes them) and only xa_dead.vh's assertions proved.
#   deadcore.sh NAME REG LINE VALUE READ [DEPTH] [EXTRA_ASSERT_FILE]
#   XA_MODE=bmc   a search from reset to DEPTH instead (the check that the method can fail)
#   XA_DEFS       defines in place of -DFORMAL_ANYNOW (deadcore_tmpast.vh: none, or -DXA_CONTROL)
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
NAME=$1; REG=$2; LINE=$3; VALUE=$4; READ=$5; DEPTH=${6:-6}; EXTRA=${7:-}
W=${XAUDIT_RUNS:-/tmp/xaudit_runs}/deadcore-$NAME
rm -rf "$W"; mkdir -p "$W"
t0=$(date +%s)
python3 "$HERE/deadval.py" "$ROOT/src/esc_core.v" "$W/esc_core.v" "$REG" "$LINE" "$VALUE" "$READ" $EXTRA > "$W/shadow.txt" || { echo "$NAME deadcore $REG TOOL-FAIL"; cat "$W/shadow.txt"; exit 1; }
for f in esc_greg.v esc_ctx.v esc_pins.v esc_cap.v esc_mon.v esc_line.v; do cp "$ROOT/src/$f" "$W/"; done
cat > "$W/d.sby" <<EOF
[options]
mode ${XA_MODE:-prove}
depth $DEPTH

[engines]
smtbmc yices

[script]
read -formal -DFORMAL ${XA_DEFS--DFORMAL_ANYNOW} -DXA_DEAD esc_greg.v esc_ctx.v esc_pins.v esc_cap.v esc_mon.v esc_line.v esc_core.v
prep -top esc_core
chformal -assert2assume */t:\$assert */t:\$check %u */a:src=xa_dead.vh* %d

[files]
esc_greg.v
esc_ctx.v
esc_pins.v
esc_cap.v
esc_mon.v
esc_line.v
esc_core.v
xa_dead.vh
EOF
(cd "$W" && timeout ${XA_TO:-3600} sby -f d.sby > d.out 2>&1)
r=$(grep -o 'DONE ([A-Z]*' "$W/d.out" | tail -1 | sed 's/DONE (//')
echo "$NAME deadcore $REG ${r:-TIMEOUT} $(( $(date +%s) - t0 ))s"
