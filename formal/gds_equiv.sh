#!/usr/bin/env bash
# The GDS read back to a netlist, cells known by geometry, then proved equal to the RTL
# (make gds-equiv). Three checks and three controls:
#   1. formal/gds_netlist.py extract: KLayout's nets of the submitted GDS, every placed cell
#      identified by its shapes against the PDK's standard cells and macro/'s SRAM GDS;
#   2. compare: the same cells, cell types and nets as the sign-off netlist (cells paired by
#      placement, never by name);
#   3. verilog + formal/equiv.sh: the read-back netlist is sequentially equivalent to the RTL.
#   Controls, run before the proof: the GDS with one Via1 deleted, with a Metal2 short and
#   with a Metal1 short from a signal to a power rail must each make the comparison fail,
#   and the netlist writer must refuse each (an input with no driver, a net with two, a
#   signal on a power net). The proof is not their judge: given the first two netlists,
#   equiv.sh neither failed nor passed in an hour (the faults need state the first 40 cycles
#   do not reach), so a layout fault is caught by the comparison, not by the proof. The
#   third it cannot see at all: read without the power check, that layout's netlist differs
#   from the clean one only in a net's name, and equiv.sh proves it equal (F041, 3.4.1).
#
# Usage: formal/gds_equiv.sh [RUN_DIR] [OUT_DIR]
#   RUN_DIR  a LibreLane run with final/gds, final/def and final/nl (default runs/wokwi)
#   OUT_DIR  default formal/gds_equiv_build
# Needs PDK_ROOT (the IHP PDK: sg13cmos5l standard-cell GDS and liberty), Python with the
# klayout module, yosys and yosys-abc.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
RUN=$(realpath "${1:-$ROOT/runs/wokwi}")
OUT=${2:-$ROOT/formal/gds_equiv_build}
[ -n "${PDK_ROOT:-}" ] || { echo "gds_equiv.sh: set PDK_ROOT" >&2; exit 2; }
PY=${PYTHON:-python3}
one() { local f; f=$(ls $1 2>/dev/null | head -1); [ -n "$f" ] || { echo "gds_equiv.sh: no $1" >&2; exit 2; }; echo "$f"; }
GDS=$(one "$RUN/final/gds/*.gds")
DEF=$(one "$RUN/final/def/*.def")
NL=$(one "$RUN/final/nl/*.nl.v")
STD=$PDK_ROOT/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/gds/sg13cmos5l_stdcell.gds
MACROS=()
for g in "$ROOT"/macro/RM_IHPSG13_*/RM_IHPSG13_*.gds; do MACROS+=(--macro "$g"); done
mkdir -p "$OUT"
# nothing an earlier run left in OUT may be read as this one's
rm -rf "$OUT"/extracted.json "$OUT"/control_* "$OUT"/gds_netlist.v "$OUT"/equiv
TOOL="$PY $ROOT/formal/gds_netlist.py"

echo "== extract $GDS"
$TOOL extract "$GDS" --stdcells "$STD" "${MACROS[@]}" -o "$OUT/extracted.json"
echo "== compare with $NL"
$TOOL compare "$OUT/extracted.json" --def "$DEF" --netlist "$NL"
for c in via short power; do
  echo "== control $c (must be DIFFERENT)"
  $TOOL extract "$GDS" --stdcells "$STD" "${MACROS[@]}" --control $c -o "$OUT/control_$c.json" | grep "control"
  if $TOOL compare "$OUT/control_$c.json" --def "$DEF" --netlist "$NL" > "$OUT/control_$c.log"; then
    echo "gds_equiv.sh: control $c was not caught" >&2; exit 1
  fi
  # caught means the comparison ran and said so, not that it stopped on an error
  grep -q "^DIFFERENT" "$OUT/control_$c.log" || { echo "gds_equiv.sh: the comparison of control $c did not finish" >&2; exit 1; }
  grep -E "split|joins|DIFFERENT" "$OUT/control_$c.log" | head -3
  if $TOOL verilog "$OUT/control_$c.json" -o "$OUT/control_$c.v" > "$OUT/control_${c}_verilog.log" 2>&1; then
    echo "gds_equiv.sh: the netlist writer accepted control $c" >&2; exit 1
  fi
  grep -E "\(an? (short|open)" "$OUT/control_${c}_verilog.log" | head -1
done
echo "== verilog, then formal/equiv.sh"
$TOOL verilog "$OUT/extracted.json" -o "$OUT/gds_netlist.v"
bash "$ROOT/formal/equiv.sh" "$OUT/gds_netlist.v" "$OUT/equiv"
