#!/usr/bin/env bash
# The non-interference microscope from a hardened run, end to end (make microscope):
#   1. formal/gds_netlist.py extract: the netlist read back from the run's GDS (skipped when
#      OUT_DIR/extracted.json is newer than the GDS);
#   2. test/microscope/digest.py: uart_tx on that netlist, its digest the ISS's;
#   3. test/microscope/microscope.py: the experiment and its audits, which must PASS;
#   4. test/microscope/figure.py: the paper's figure (paper/fig/microscope.pdf) and the site's
#      data (site/public/data/microscope.json), written only after a PASS;
#   5. the numbers the paper (the paragraph "Non-interference under a microscope") and
#      docs/04-VERIFICATION.md (the section of the same name) quote, to update by hand.
#
# Usage: test/microscope/run.sh [RUN_DIR] [OUT_DIR]
#   RUN_DIR  a LibreLane run with final/gds and final/def (default runs/wokwi)
#   OUT_DIR  default test/microscope/build
# Needs PDK_ROOT (the IHP PDK: sg13cmos5l standard-cell GDS and Liberty) and Python with the
# klayout module (PYTHON, default python3). The experiment takes about 7 to 13 minutes.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
RUN=$(realpath "${1:-$ROOT/runs/wokwi}")
OUT=${2:-$ROOT/test/microscope/build}
[ -n "${PDK_ROOT:-}" ] || { echo "run.sh: set PDK_ROOT" >&2; exit 2; }
PY=${PYTHON:-python3}
one() { local f; f=$(ls $1 2>/dev/null | head -1); [ -n "$f" ] || { echo "run.sh: no $1" >&2; exit 2; }; echo "$f"; }
GDS=$(one "$RUN/final/gds/*.gds")
DEF=$(one "$RUN/final/def/*.def")
LIB=$PDK_ROOT/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib
STD=$PDK_ROOT/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/gds/sg13cmos5l_stdcell.gds
[ -f "$LIB" ] || { echo "run.sh: no $LIB" >&2; exit 2; }
MACROS=()
for g in "$ROOT"/macro/RM_IHPSG13_*/RM_IHPSG13_*.gds; do MACROS+=(--macro "$g"); done
mkdir -p "$OUT"

if [ "$OUT/extracted.json" -nt "$GDS" ]; then
  echo "== extract: $OUT/extracted.json is newer than $GDS, kept"
else
  echo "== extract $GDS"
  $PY "$ROOT/formal/gds_netlist.py" extract "$GDS" --stdcells "$STD" "${MACROS[@]}" -o "$OUT/extracted.json"
fi
echo "== the gate simulator on this netlist"
$PY "$ROOT/test/microscope/digest.py" "$OUT/extracted.json" "$LIB"
echo "== the experiment"
$PY "$ROOT/test/microscope/microscope.py" "$OUT/extracted.json" "$LIB" "$DEF" -o "$OUT"
echo "== the figure and the site's data"
$PY "$ROOT/test/microscope/figure.py" "$OUT/microscope.json" "$DEF" \
  --pdf "$ROOT/paper/fig/microscope.pdf" --site "$ROOT/site/public/data/microscope.json" --numbers
