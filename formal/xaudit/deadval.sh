#!/usr/bin/env bash
# Exclusion audit (3.4, 2026-12-02): dead-value proof of one line-unit mutant (see deadval.py), by k-induction
# in esc_line_env.v's environment.
#   deadval.sh NAME REG LINE VALUE READ [DEPTH] [EXTRA_ASSERT_FILE]
# One result line: NAME dead REG PASS|FAIL|UNKNOWN secs
#   XA_MODE=bmc   a search from reset to DEPTH instead (the check that the method can fail)
#   XA_LEMMAS=DIR also read the unit's own check blocks (-DESC_LINE_CHECK, with DIR's
#                 esc_line.v, esc_line_rx_ref.v and esc_line_job_ref.v: the v3.4 tree of
#                 B1/B2, same synthesis RTL) and assume their assertions, which
#                 formal/esc_line.sby proves for all time in the same environment; only
#                 xa_dead.vh's assertions are proved here
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
NAME=$1; REG=$2; LINE=$3; VALUE=$4; READ=$5; DEPTH=${6:-8}; EXTRA=${7:-}
W=${XAUDIT_RUNS:-/tmp/xaudit_runs}/dead-$NAME
rm -rf "$W"; mkdir -p "$W"
t0=$(date +%s)
SRC=$ROOT/src/esc_line.v
DEFS="-DFORMAL -DXA_DEAD"; FILES="esc_greg.v esc_line.v esc_line_env.v"; LEM=""
if [ -n "${XA_LEMMAS:-}" ]; then
  SRC=$XA_LEMMAS/src/esc_line.v
  cp "$XA_LEMMAS/formal/esc_line_rx_ref.v" "$XA_LEMMAS/formal/esc_line_job_ref.v" "$W/"
  DEFS="$DEFS -DESC_LINE_CHECK"; FILES="esc_greg.v esc_line_rx_ref.v esc_line_job_ref.v esc_line.v esc_line_env.v"
  LEM="chformal -assert2assume */t:\$assert */t:\$check %u */a:src=xa_dead.vh* %d"
fi
python3 "$HERE/deadval.py" "$SRC" "$W/esc_line.v" "$REG" "$LINE" "$VALUE" "$READ" $EXTRA > "$W/shadow.txt" || { echo "$NAME dead $REG TOOL-FAIL"; cat "$W/shadow.txt"; exit 1; }
cp "$ROOT/src/esc_greg.v" "$ROOT/formal/esc_line_env.v" "$W/"
cat > "$W/d.sby" <<EOF
[options]
mode ${XA_MODE:-prove}
depth $DEPTH

[engines]
smtbmc yices

[script]
read -formal $DEFS $FILES
prep -top esc_line_env
$LEM

[files]
$(for f in $FILES; do echo $f; done)
xa_dead.vh
EOF
(cd "$W" && timeout ${XA_TO:-3600} sby -f d.sby > d.out 2>&1)
r=$(grep -o 'DONE ([A-Z]*' "$W/d.out" | tail -1 | sed 's/DONE (//')
echo "$NAME dead $REG ${r:-TIMEOUT} $(( $(date +%s) - t0 ))s"
