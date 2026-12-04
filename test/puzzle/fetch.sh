#!/usr/bin/env bash
# The puzzle's files for the tests that need them, fetched at pinned commits and rebuilt, never
# kept in this repository (the puzzle's repository has no licence; the derived netlist comes
# from its GDS, so it is rebuilt each time rather than copied):
#   - github.com/janestreet/asic-puzzle-2026 at PUZZLE_COMMIT: puzzle.gds and example_inputs.vcd;
#   - github.com/google/skywater-pdk-libs-sky130_fd_sc_hd at SKY130_COMMIT: the cells' LEF (pin
#     shapes) and functional Verilog (cell functions), Apache-2.0;
#   - test/puzzle/extract_puzzle.py: netlist_geometry.json and pin_nets_geometry.json from them.
# The result is a directory laid out as the solution repository was, for PUZZLE_REPO:
#   puzzle.gds  example_inputs.vcd  netlist_geometry.json  pin_nets_geometry.json  sky130_fd_sc_hd/
#
# Usage: test/puzzle/fetch.sh [OUT_DIR]       (default test/puzzle/build/puzzle)
# Needs git and a Python with the klayout module (PYTHON, default python3).
set -euo pipefail
PUZZLE_URL=https://github.com/janestreet/asic-puzzle-2026
PUZZLE_COMMIT=ffd53e0ba24e2fc1c1b12dc824e8eac5888c19a9      # 2026-08-05, "upload puzzle"
PUZZLE_GDS_SHA256=8913ea4be5367b484d5886c3c5f7608942b67544a0dbe364b17223503b8d851a
PUZZLE_VCD_SHA256=bcd26d7c199967452d466fe3e24b5e201ae19d9c97283096399d961d027dce37   # as committed (LF)
# the rebuilt netlist must be the one the proofs and tests were run on (a newer KLayout or library
# that changed the extraction would otherwise change what the judges judge, silently)
NETLIST_SHA256=3ff56d83f423fb771a7757fcbd0f06e2201563bf48d53613120b0cd36ab11c54
PINS_SHA256=488a9f695f11bc75446f846db5144ed4c9ff409e7759820d32520e6b4a550d1e
SKY130_URL=https://github.com/google/skywater-pdk-libs-sky130_fd_sc_hd
SKY130_COMMIT=5a42fd01a0eeb2338340438443c7062e198d97a4      # 2024-12-11

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
OUT=${1:-$ROOT/test/puzzle/build/puzzle}
PY=${PYTHON:-python3}
mkdir -p "$OUT"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

sparse() {   # URL COMMIT DIR PATTERN...
  local url=$1 commit=$2 dir=$3
  shift 3
  git clone -q --filter=blob:none --no-checkout "$url" "$dir"
  git -C "$dir" sparse-checkout set --no-cone "$@"
  git -C "$dir" checkout -q "$commit"
}

sparse "$PUZZLE_URL" "$PUZZLE_COMMIT" "$WORK/puzzle" /puzzle.gds /example_inputs.vcd
check() {   # FILE SHA256
  local got
  got=$(sha256sum "$1" | cut -d' ' -f1)
  [ "$got" = "$2" ] || { echo "fetch.sh: $(basename "$1") is $got, expected $2" >&2; exit 1; }
}
check "$WORK/puzzle/puzzle.gds" "$PUZZLE_GDS_SHA256"
check "$WORK/puzzle/example_inputs.vcd" "$PUZZLE_VCD_SHA256"
cp "$WORK/puzzle/puzzle.gds" "$WORK/puzzle/example_inputs.vcd" "$OUT/"

sparse "$SKY130_URL" "$SKY130_COMMIT" "$WORK/sky130" '/cells/*/*.lef' '/cells/*/*.functional.v' '/LICENSE'
rm -rf "$OUT/sky130_fd_sc_hd"
mkdir -p "$OUT/sky130_fd_sc_hd"
cp -r "$WORK/sky130/cells" "$WORK/sky130/LICENSE" "$OUT/sky130_fd_sc_hd/"

$PY "$ROOT/test/puzzle/extract_puzzle.py" "$OUT/puzzle.gds" "$OUT/sky130_fd_sc_hd" "$OUT"
check "$OUT/netlist_geometry.json" "$NETLIST_SHA256"
check "$OUT/pin_nets_geometry.json" "$PINS_SHA256"
echo "PUZZLE_REPO=$OUT"
