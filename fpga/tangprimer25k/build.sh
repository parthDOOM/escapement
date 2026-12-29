#!/bin/bash
# Bitstreams and firmware bundles for the hardware bench: a Raspberry Pi Pico W driving the chip's
# RTL on a Sipeed Tang Primer 25K Dock (GW5A-LV25MG121NC1/I0). See README.md.
#
#   fpga/tangprimer25k/build.sh pinid     # wiring-check bitstream (pinid.v), light
#   fpga/tangprimer25k/build.sh chip      # the whole chip: fpga/escapement_board.v with ESC_NO_CG and
#                                         # fpga/escapement_sram_fpga.v, clk from the Pico at 25 MHz
#   fpga/tangprimer25k/build.sh originals # the four chips of test/chips from their own Verilog (originals.v), for
#                                         # chipbench.py to compare the translations with
#   fpga/tangprimer25k/build.sh bundles   # firmware bundles for the Pico (sw/rp2350/make_bundle.py),
#                                         # and the refusal bench's in build/refused/
#
# Tools: yosys, nextpnr-himbaechel (Gowin) and gowin_pack on PATH, or OSS_CAD_SUITE pointing at an
# OSS CAD Suite folder. Work files go to $WORK (default /tmp/esc-tp25k); outputs, each with a
# MANIFEST (git commit and sha256 of every input), to fpga/tangprimer25k/build/<target>/.
set -euo pipefail
target=${1:?target: pinid, chip, originals or bundles}
H=$(cd "$(dirname "$0")" && pwd)
R=$(cd "$H/../.." && pwd)
W=${WORK:-/tmp/esc-tp25k}/$target
O=$H/build/$target
if [ -n "${OSS_CAD_SUITE:-}" ]; then source "$OSS_CAD_SUITE/environment" >/dev/null 2>&1; fi
rm -rf "$W"; mkdir -p "$W" "$O"
# A MANIFEST's repository line. ESC_REPO when the caller has it (bench.ps1 on Windows: WSL's git
# cannot follow a Windows worktree's .git link), else git. Arguments: a label, then the paths
# whose changes it reports.
repo_line() {
  if [ -n "${ESC_REPO:-}" ]; then echo "repo: $ESC_REPO"; return; fi
  local label=$1; shift
  echo "repo: $(git -C "$R" rev-parse HEAD) ($(git -C "$R" rev-parse --abbrev-ref HEAD))$(git -C "$R" diff --quiet HEAD -- "$@" || echo ", $label modified")"
}
DEV="--device GW5A-LV25MG121NC1/I0 --vopt family=GW5A-25A"
case $target in
  bundles)
    cd "$R"
    # the assembler needs PyYAML: PYTHON, else the first of python3 and the virtual
    # environments in $HOME that has it
    if [ -z "${PYTHON:-}" ]; then
      for p in python3 "$HOME"/*/bin/python3 "$HOME"/.*/bin/python3; do
        if command -v "$p" >/dev/null 2>&1 && "$p" -c "import yaml" 2>/dev/null; then PYTHON=$p; break; fi
      done
      [ -n "${PYTHON:-}" ] || { echo "no Python with PyYAML: pip install pyyaml, or set PYTHON" >&2; exit 1; }
    fi
    echo "python: $PYTHON"
    fail() { echo "bundle build failed; the end of $W/bundles.log:" >&2; tail -20 "$W/bundles.log" >&2; exit 1; }
    PYTHONPATH=$R/sw PYTHONUTF8=1 "$PYTHON" sw/rp2350/make_bundle.py "$O" > "$W/bundles.log" 2>&1 || fail
    # the Ethernet bench's programs, which are not library programs
    PYTHONUTF8=1 "$PYTHON" "$H/eth_bundles.py" "$O" >> "$W/bundles.log" 2>&1 || fail
    # the refusal bench's programs (latebench.py), apart: stage 5 runs every bundle in $O
    rm -rf "$H/build/refused"
    PYTHONUTF8=1 "$PYTHON" "$H/late_bundles.py" "$H/build/refused" >> "$W/bundles.log" 2>&1 || fail
    {
      repo_line sw/firmware sw firmware
      echo "built: $(date -Is)"
    } > "$O/MANIFEST"
    echo "bundles: $(ls "$O"/*.json | wc -l) files -> $O"
    exit 0
    ;;
  pinid)
    SRC="$H/pinid.v"
    { cat "$H/tangprimer25k.cst"
      echo 'IO_LOC "clk50" E2;'
      echo 'IO_PORT "clk50" IO_TYPE=LVCMOS33 PULL_MODE=NONE;'
      # open drain: a lower drive limits the current if a Pico pin is left driving
      sed -n 's/^IO_PORT "\([^"]*\)".*/IO_PORT "\1" IO_TYPE=LVCMOS33 PULL_MODE=NONE DRIVE=4;/p' "$H/tangprimer25k.cst"
    } > "$W/pinid.cst"
    yosys -q -l "$W/synth.log" -p "read_verilog $SRC; synth_gowin -family gw5a -top pinid -json $W/synth.json"
    nextpnr-himbaechel -q -l "$W/pnr.log" --json "$W/synth.json" --write "$W/pnr.json" \
      $DEV --vopt cst="$W/pinid.cst" --vopt sspi_as_gpio --freq 50
    # E2 (the 50 MHz oscillator) is also SSPI_WPN and a CPU-mode configuration pin (D07);
    # nextpnr takes only sspi_as_gpio, gowin_pack both
    gowin_pack --cpu_as_gpio --sspi_as_gpio -d GW5A-25A -o "$W/pinid.fs" "$W/pnr.json"
    ;;
  chip)
    cd "$R"
    SRC="src/project.v src/escapement_host.v src/esc_core.v src/esc_ctx.v src/esc_pins.v src/esc_cap.v src/esc_mon.v src/esc_line.v
         src/esc_greg.v fpga/escapement_sram_fpga.v fpga/escapement_board.v"
    SRC=$(echo $SRC)
    cp "$H/tangprimer25k.cst" "$W/chip.cst"
    # The half-tick input sampler (project.v, pin_h) is a bank of falling-edge flip-flops.
    # synth_gowin -family gw5a legalizes every flip-flop to a rising-edge clock and puts the
    # inverter in a LUT, which takes the sampler's clock off the global network and out of
    # nextpnr's timing. So the falling-edge flip-flops alone are mapped first, onto Gowin's
    # own DFFN* cells, which the GW5A-25 has: their clock stays on the global network and
    # nextpnr times the sampler's half-cycle path into the core (negedge -> posedge).
    NEG='t:$_DFF_N* t:$_DFFE_N*'
    # Without the wide multiplexers (MUX2_LUT5 to MUX2_LUT8): each ties 2 to 16 LUTs into a fixed group, and with
    # them the version 4 chip took 74 % of the LUTs and found no legal placement.
    SYN="synth_gowin -nowidelut -family gw5a -top escapement_board"
    # The LUT mapper: synth_gowin's own step uses the GW1N's delays, two to three times the GW5A's, and ends with 28 LUTs
    # in series on the slowest path. This one reads the GW5A's (gw5a.lut, gw5a_cells.v), rebalances the logic for depth
    # before mapping (&if -g, &synch2), and keeps the area down where there is slack (-D, in ps): 19 LUTs in series.
    MAP='sort; read_verilog -overwrite -specify -lib fpga/tangprimer25k/gw5a_cells.v; read_verilog -icells -lib -specify +/abc9_model.v; abc9 -lut fpga/tangprimer25k/gw5a.lut -W 450 -script +&scorr;&sweep;&dc2;&if,-g,-K,6,-C,16;&synch2;&if,-g,-K,6,-C,16;&synch2;&if,-g,-K,6,-C,16;&synch2;&if,-g,-K,6,-C,16;&synch2;&if,-g,-K,6,-C,16;&synch2;&if,-g,-K,6,-C,16;&synch2;&if,-W,450,-C,32,-D,17200,-A,4,-F,3,-v;&mfs;&ps,-l; clean'
    # nextpnr's result depends on the seed, and its estimate can be too high: seed 10's image, estimated at 57 MHz, failed on the board
    # from 46 MHz, and seed 44's, at 56, from 52 or below. This seed's image meets every check below and is right on the board at up to
    # 53 MHz (README.md, The image).
    PNR="--seed 13 --router router2 --router2-alt-weights --placer-heap-beta 0.8"
    yosys -q -l "$W/synth.log" \
      -p "read_verilog -DESC_NO_CG $SRC; $SYN -run :map_ffs;
          dfflegalize -cell \$_DFF_?P?_ r -cell \$_DFFE_?P?P_ r $NEG; techmap -map +/gowin/cells_map.v $NEG;
          $SYN -run map_ffs:map_luts; $MAP; $SYN -run map_cells: -json $W/synth.json"
    # --timing-allow-fail only because nextpnr flags hold at every block RAM address pin, even
    # for a lone register feeding a RAM on a fully global clock (nextpnr-0.11.1-47 on GW5A-25A:
    # 40 flags with the clock on L3 and on E2). The checks below replace it: clock routed by the
    # global router, measured skew, setup at 25 MHz, and no other hold flag.
    HALF_OUT="$W/half.txt" CLKSKEW_OUT="$W/clkskew.txt" nextpnr-himbaechel -q -l "$W/pnr.log" --json "$W/synth.json" --write "$W/pnr.json" \
      $DEV $PNR --vopt cst="$W/chip.cst" --freq 25 --timing-allow-fail --post-route "$H/clkskew.py"
    P="$W/pnr.log"; bad=0
    grep -q "'chip.clk' net was routed" "$P" || { echo "CHECK FAIL: chip.clk not routed by the global router"; bad=1; }
    if grep -q "Failed to route net 'chip.clk'" "$P"; then echo "CHECK FAIL: chip.clk fell back to general routing"; bad=1; fi
    skew=$(awk '{ if (NR == 1 || $3 < lo) lo = $3; if ($4 > hi) hi = $4 } END { printf "%.3f", hi - lo }' "$W/clkskew.txt")
    echo "clock sinks (type.port count min max ns):"; sed 's/^/  /' "$W/clkskew.txt"
    awk -v s="$skew" 'BEGIN { exit !(s <= 0.05) }' || { echo "CHECK FAIL: clock skew $skew ns > 0.05 ns"; bad=1; }
    grep "Max frequency for clock 'chip.clk'" "$P" | tail -1 | grep -q "PASS at 25.00 MHz" || { echo "CHECK FAIL: setup at 25 MHz"; bad=1; }
    nhold=$(grep -o "^Info: [0-9]* Hold/min time violations" "$P" | grep -o "[0-9]\+" || echo 0)
    other=$(grep -E "^Info: +hold " "$P" | grep -v -E "\.mem\.0\.0\.AD[AB]?[0-9]+$" || true)
    [ -z "$other" ] || { echo "CHECK FAIL: hold flag outside block RAM address pins:"; echo "$other"; bad=1; }
    mhz=$(grep "Max frequency for clock 'chip.clk'" "$P" | tail -1 | grep -oE '[0-9.]+ MHz \(' | cut -d' ' -f1)
    read -r nhalf half _ < "$W/half.txt"
    # the full-speed USB bench runs the image at 48 MHz: 50 MHz, and half of that period for the sampler, are the limits
    awk -v m="$mhz" 'BEGIN { exit !(m >= 50) }' || { echo "CHECK FAIL: $mhz MHz < 50 MHz"; bad=1; }
    awk -v n="$nhalf" -v h="$half" 'BEGIN { exit !(n == 13 && h < 10) }' || { echo "CHECK FAIL: half-tick sampler, $nhalf paths, longest $half ns of 10"; bad=1; }
    [ $bad = 0 ] || exit 1
    echo "checks: $mhz MHz, half-tick sampler $half ns of 10, clock global, skew $skew ns, $nhold hold flags (block RAM address pins only)"
    gowin_pack -d GW5A-25A -o "$W/chip.fs" "$W/pnr.json"
    cp "$W/clkskew.txt" "$O/"
    ;;
  originals)
    cd "$R"
    SRC="fpga/tangprimer25k/originals.v"
    for c in hc595 rc5 spi_pwm i2c_regs; do for f in test/chips/$c/*.v; do SRC="$SRC $f"; done; done
    cp "$H/tangprimer25k.cst" "$W/originals.cst"
    # without the LUT RAMs, which nextpnr 0.11.1 cannot place on this FPGA; each file by itself, so that one author's `default_nettype does not reach the next one's file
    yosys -q -l "$W/synth.log" -p "$(for f in $SRC; do echo "read_verilog -sv $f;"; done) synth_gowin -nolutram -nowidelut -family gw5a -top originals; simplemap t:\$buf; opt_clean; write_json $W/synth.json"
    nextpnr-himbaechel -q -l "$W/pnr.log" --json "$W/synth.json" --write "$W/pnr.json" \
      $DEV --seed 1 --vopt cst="$W/originals.cst" --freq 50 2> >(grep -v "using dedicated routing" >&2)     # (pins as clocks: README.md, Expected warnings)
    gowin_pack -d GW5A-25A -o "$W/originals.fs" "$W/pnr.json"
    ;;
  *) echo "unknown target: $target" >&2; exit 2 ;;
esac
{
  echo "target: $target"
  echo "built: $(date -Is)"
  [ "$target" != chip ] || { echo "mapping: $MAP"; echo "synthesis: $SYN"; }
  echo "tools: $(yosys -V | head -1); $(nextpnr-himbaechel --version 2>&1 | head -1)"
  if [ "$target" = chip ]; then
    repo_line sources src fpga/escapement_board.v fpga/escapement_sram_fpga.v
    (cd "$R" && sha256sum $SRC fpga/tangprimer25k/gw5a.lut fpga/tangprimer25k/gw5a_cells.v)
  elif [ "$target" = originals ]; then
    repo_line sources test/chips fpga/tangprimer25k/originals.v
    (cd "$R" && sha256sum $SRC)
  else
    sha256sum "$H/pinid.v"
  fi
  if [ "$target" = chip ]; then
    echo "timing: clock skew ${skew} ns; ${nhold} hold flags, all on block RAM address pins; $(grep "Max frequency for clock 'chip.clk'" "$W/pnr.log" | tail -1 | sed 's/^Info: *//')"
  fi
  (cd "$W" && sha256sum "$target.cst" "$target.fs")
} > "$W/MANIFEST"
cp "$W/$target.fs" "$W/pnr.log" "$W/synth.log" "$W/$target.cst" "$W/MANIFEST" "$O/"
echo "== $target -> $O/$target.fs"
grep -E "^Info:\s+\w+:\s+[0-9]+/\s*[0-9]+\s+[0-9]+%|Max frequency for clock" "$W/pnr.log" | grep -v " 0%$" || true
