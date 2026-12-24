# Physical design

Escapement is built with
the Tiny Tapeout flow for IHP's SG13CMOS5L 130 nm process, pinned to the release of the
`ttihp27a` shuttle (LibreLane 3.1.0.dev4, OpenROAD, IHP-Open-PDK `89d42ee`; every pin is
listed in [05-TOOLCHAIN](05-TOOLCHAIN.md)). It occupies **8 × 4 tiles**, a die of
1724.16 × 710.64 µm. The flow configuration is [`src/config.json`](../src/config.json),
whose comments give the reason for each setting; the decisions behind them, with the
alternatives that were measured and rejected, are in [06-DECISIONS](06-DECISIONS.md).

## v3.4.2 layout

The v3.4.2 layout was hardened locally from the RTL of `04a1c1d` with the pinned `ttihp27a`
flow that CI uses: tt-gds-action `df73a1e`, LibreLane 3.1.0.dev4, support tools `bd9a819`
and IHP-Open-PDK `89d42ee`. The flow ran once from start to finish, in 64 minutes on a laptop,
with the same `src/config.json` as v3.4.1. The RTL differs from v3.4.1 by the four fixes of
D-86 to D-89, which add ten flip-flops. The GDS has SHA-256 `b67fdac69bbb…` (the
[README's render](img/usb-full-die-annotated.png)) and the netlist `465360ed06f5…`.

| Aspect | v3.4.2 | v3.4.1 |
| --- | ---: | ---: |
| Standard cells | 42,080 | 42,113 |
| Standard-cell area | 621,416 µm² | 622,909 µm² |
| Core utilisation, SRAMs included | 67.13% | 67.26% |
| Timing-repair buffers | 13,490 | 13,632 |
| Hold delay cells among them | 3,435 | 3,514 |
| Flip-flops, latches, clock-gate latches | 2,851, 2,656, 128 | 2,841, 2,656, 128 |
| Wire, vias | 2.40 m, 317,866 | 2.46 m, 320,006 |
| Longest net | 2.04 mm | 2.30 mm |
| Worst setup slack into a flip-flop at 20 ns: slow, typical, fast | +2.90, +6.54, +6.33 ns | +3.48, +6.58, +6.35 ns |
| Worst hold slack: slow, typical, fast | +0.322, +0.134, +0.038 ns | +0.330, +0.245, +0.134 ns |
| Slew, capacitance, DRC, LVS, antenna | 0 | 0 |
| Library fanout flags at each corner | 17 | 12 |
| Worst static IR drop: VPWR, VGND | 0.250, 0.206 mV | 0.300, 0.298 mV |

**Timing.** At the 20 ns sign-off period setup, hold and minimum pulse width pass at all three
corners, with a clock that is high for 40%, 50% or 60% of the period. The clock period sweep
([below](#frequency-headroom) for the method) finds these limits at 50%:

| Corner | Shortest passing period | Clock | Fails at |
| --- | ---: | ---: | ---: |
| Slow, 1.08 V, 125 °C | 17.2 ns | 58.1 MHz | 17.1 ns, by 0.001 ns |
| Typical, 1.20 V, 25 °C | 10.7 ns | 93.5 MHz | 10.6 ns, by 0.08 ns |
| Fast, 1.32 V, −40 °C | 7.1 ns | 140.8 MHz | 7.0 ns, by 0.05 ns |

**Hold.** The +0.038 ns at the fast corner is one path, from an instruction bit of the second
pipeline stage (`p2_insn[4]`) to the third. The next is above 0.1 ns. The same path sets the
typical corner's worst figure. These slacks already have two allowances taken off them: 0.05 ns of
clock uncertainty and a 5% derate on every delay. Without them the same path has 0.148 ns. Repair
after global routing aims for 0.3 ns on its estimate of the wires, and detailed routing then
decides what each path keeps, so the worst figure moves by about a tenth of a nanosecond from one
layout to the next (0.216, 0.207, 0.128 and 0.134 ns on versions 3.2, 3.3, 3.4 and 3.4.1).

**Fanout flags.** All 17 are the library's one default limit, which the design accepts where slew
and capacitance pass (D-65, and the [v3.4 table below](#sign-off-results)).

**Checks on this layout.** The shuttle precheck passes. The routed netlist and the netlist read
back from the GDS are each proved equivalent to the RTL
([04-VERIFICATION](04-VERIFICATION.md#rtl-to-netlist-equivalence)). The 12 chip tests pass on the
netlist without delays, and with SDF timing at 20 ns at all three corners. Icarus leaves out four
interconnect delays there, of 1 to 3 ps: the wires into the output pins `uo_out[3]`, `uo_out[5]`,
`uo_out[6]` and `uo_out[7]` ([24-TOOL-BUGS](24-TOOL-BUGS.md)). The nine firmware tests
through the pins pass on the netlist too, including NEC IR sent and read back at 50 MHz.

CI's harden from scratch at `b6236f5`, whose layout inputs are the same ([run](https://github.com/parthDOOM/escapement/actions/runs/51469330239)) built the same layout: the routed netlist is
byte-identical (SHA-256 `465360ed…`), and the GDS is the same once its date fields are zeroed
(`2f11706f…`, `site/tools/gds_layout.py`). It passed the precheck, the 12 gate-level chip tests, both
equivalence proofs and the three controls of the GDS reader.

**Supply.** The static IR replay uses the routed DEF, nominal extracted parasitics, ideal 1.2 V
block supplies, vectorless activity and the fast timing corner. Both SRAMs stay at 1.2 V. It
checks this block's own supply network; transient droop and the package, board and shuttle
supply lie outside that model.

### v3.4.1 layout

The v3.4.1 layout, tagged and released on 19 December, came from the same flow and settings (local GDS
SHA-256 `d99704f0fdac…`; submission GDS `6367be9e057e…`, which differs only in its timestamps).  CI's harden
from scratch gave the byte-identical netlist, and passed shuttle precheck, the gate-level chip tests and both equivalence
checks ([run](https://github.com/parthDOOM/escapement/actions/runs/50041804713)). An 8 ns run of the digest check with SDF
timing failed as expected, which shows that the delays are live.

## What limits this layout

The die is larger than the design needs: the standard cells and the two memories fill
67.1% of the core. The limit is wiring, not area. A Tiny Tapeout block in
this process has four signal layers below the top metal. Of Metal2 to Metal4 only Metal3
runs horizontally, and Metal1, the other horizontal layer, is shared with the cells' own
pins and power rails ([routing](#routing)). On a die more than twice as wide as it
is tall, nearly all routing congestion is horizontal, so the layout decisions below are about keeping horizontal wires short. Moving from 6 × 4 to 8 × 4 tiles did not make routing easier: the first 8 × 4 layouts
overflowed Metal3, because the placer spread the logic across the extra width. And in
version 3, the full bus timing monitor at first made the design unroutable at every
density tried, until the floorplan below put all the logic in one compact block (D-61).

## Floorplan

```text
  y=710 ┌──────────────────────────────────────────────────────────┬──────────────┐
        │ TT pins                                                   │ tape SRAM    │
        │ (top left)                                                │ 256 × 32 (N) │
        │                                                           │ pins down    │
        │                    standard cells                         ├──────────────┤
        │          (core, line unit, monitor, host link)            │              │
        │                                                           │ program SRAM │
        │                                                           │ 1024 × 32    │
        │                                                           │ (FS) pins up │
    y=0 └───────────────────────────────────────────────────────────┴──────────────┘
        x=0                                                     x≈1293        x=1724
```

- **Both memories in one column on the east side.** The program store, a single
  1024 × 32 macro holding the four pages, sits at the bottom right with its pins facing
  up; the tape, a 256 × 32 macro, sits above it at the top right with its pins facing
  down, so their pin edges face each other across a channel that opens onto the logic to
  the west. The logic is therefore one rectangle with no macro inside its horizontal
  paths, and every path from the core to either memory is short. An earlier floorplan with the tape at the far left anchored
  the line unit well in version 2 (D-51) but stretched the version 3 logic across the die
  (D-61).
- **One macro for the store, not four.** The store's contract is fixed (1,024 words, read
  in one cycle, data the next), and `escapement_pstore` can build it from four 256 × 32,
  two 512 × 32 or one 1024 × 32 macro. Only the single macro routes at 8 × 4: five macros'
  halos leave no room between them, and two 512 × 32 congest. The single macro is slower
  from clock to data, which costs nothing at 50 MHz, and is the smallest (D-50).
- **No stranded cells.** A strip of rows behind a macro traps cells whose only exits cross
  the macro. Each macro is flush to the core edge, with a 50 µm horizontal and 60 µm
  vertical halo that keeps a cell-free channel on its pin side.
- **The power grid follows the macros.** The Metal4 stripe pitch (67.44 µm) and offset
  (48.84 µm) are chosen so that every stripe crossing a macro lands on one of its own
  power columns ([`src/pdn_cfg.tcl`](../src/pdn_cfg.tcl)). Both macros are placed on that
  stripe phase. Their two supplies, `VDD!` and `VDDARRAY!`, connect to the single VPWR
  rail.

The die carries no decorative layout art. Every placement of it in this floorplan either
stranded rows that the power grid then fed with a stub stripe, which the shuttle's
precheck rejects, or crowded the logic next to the store and cost setup and hold margin,
so it was removed (D-61).

## Placement and the clock tree

- **Density 61.9%, timing-driven.** Global placement weights the nets on critical paths, so
  the core's commit logic packs together instead of spreading over hundreds of
  micrometres; on the first 8 × 4 floorplans this alone was worth 2.16 ns of setup (D-52).
  The density was chosen among nearby values: 60%, 61% and, since version 3.4.1, 61.7% each produced a placement that
  triggers the clock-tree defect in the next item, and 61.3% missed setup at the slow
  corner (D-65).
- **Clock-gate sinks clustered within 50 µm.** The design has 128 clock gates, one
  per gated register bank, and the clock-tree tool treats each gate's input as a
  macro-like sink. With its default clustering diameter of 833 µm it grouped gates far
  apart and moved each one to the centre of the bank it clocks. Clustering within 50 µm
  keeps the gated trees local. The same move exposes a known OpenROAD defect (issue
  #9816, fixed upstream but not in the flow's release): when two gates' banks have the
  same centre, clock-tree synthesis moves both gates there and loses one gate's clock
  input. The flow's disconnected-pin check, LVS and the netlist proofs all catch it, and
  the 61.9% density is a placement on which it does not occur (D-45, D-65).
- **Clock buffers** are the library's 8×, 4×, 2× and 1× buffers, with an 8× root and no
  non-default routing rule for clock nets: with one subtree per clock gate, double
  spacing would cost more routing than it saves. Each leaf buffer is sized for the load it
  actually drives, which makes most leaves 1× buffers where the tool's default picked 8×.
  That cut the clock tree's power by 6.6%.

## Routing

Metal2 to Metal4 alone give one horizontal signal layer. Escapement also routes signals
on **Metal1**, which is horizontal at the same pitch as Metal3 and is accepted by the
precheck. On the 6 × 4 layouts this cut global-route overflow from 5,276 to 76, and every
layout since has relied on it.

Routing on Metal1 is safe only because the flow inserts **no decap cells**. LibreLane adds
fill after detailed routing, and a decap cell carries Metal1 power plates that the router
never saw; in an early layout they shorted signal wires to power in about 4,000 places,
which only LVS detected. Filler cells carry Metal1 only on their rails, and every logic
cell's Metal1 is fully described in its LEF, which was checked against the GDS for every
cell the design uses ([`scripts/m1_fill_overlap.py`](../scripts/m1_fill_overlap.py)). The
design therefore has no decap cells. The static supply drop without them is 0.25 mV at worst ([above](#v342-layout)).

**Design repair** keeps every pin within the library's limits on slew, capacitance and
fanout, by buffering and resizing, once after placement and again after global routing.
Nothing repairs after detailed routing, which lengthens some nets beyond the global
route's estimate, so the second repair works with margins, and four settings make its
picture of each wire accurate:

- **Wire capacitance from extraction.** The resizer's wire model uses twice the
  capacitance in the technology LEF, because extraction of the version 3.0 layout measured a
  median of 0.185 fF/µm on long nets against the LEF's 0.092. Every step that sets wire
  parasitics loads all three corners.
- **Margins for the detours.** After global routing, repair keeps a 50% margin on slew and 40% on
  capacitance and buffers any wire longer than 200 µm, and global routing derates each
  layer's capacity by 20%. Version 3.4 used 40% and 250 µm; with those, version 3.4.1's layout missed the slew limit at the
  ends of one net that detailed routing had taken 1 mm round (2.84 ns against 2.51).
- **A slew limit for repair only.** OpenROAD's repair judges slew at the first corner the
  flow defines, which LibreLane makes the fast one, while slow-corner slew is 2.24 to 2.46
  times fast-corner slew on every pin measured. Against the library's 2.51 ns limit, repair
  would act only on pins already past the limit at the slow corner. The placement and
  routing constraints therefore set a maximum transition of 1.0 ns, which makes repair
  buffer a net while it is still about 1.4 ns at the slow corner. Sign-off keeps the
  library's limits.
- **Buffers before the memories.** The memories' input pins allow only 0.595 ns at the slow
  corner; how they are driven is under SRAM integration, below.

These came out of the work that met the electrical rules for version 3.1 (D-65): version
3.0 was signed off with 15 slow-corner slew violations, one capacitance violation and 155
fanout flags.

## Timing constraints

Placement and routing use [`src/escapement_pnr.sdc`](../src/escapement_pnr.sdc), which
times each latch from its gate, and sign-off uses
[`src/escapement.sdc`](../src/escapement.sdc) with the full latch model. The sign-off
constraints are LibreLane's base set with one change: the clock uncertainty is 0.25 ns for
setup and 0.05 ns for hold. A hold check launches and captures on the same clock edge, so
jitter cancels, skew is propagated with clock reconvergence pessimism removal, and
on-chip variation stays covered by the 5% timing derate. Applying the full setup
uncertainty to hold had put about 4,000 unnecessary delay cells on register self-loops.
The placement and routing constraints add only the 1.0 ns slew limit for design repair
described under Routing.

The reset input is timed like the other inputs, arriving 4 ns (20% of the period) after a
rising edge, but it no longer reaches the registers directly. Two flip-flops take it and
release the chip's internal reset on the second rising edge after `rst_n` rises (D-63), so
the release spreads through the reset tree as an ordinary timed path from one flip-flop.

**Two hold repairs.** Hold is repaired after clock-tree synthesis with a 0.1 ns margin,
and again after global routing with a 0.3 ns margin, where the routed clock feeds are
known. The second matters because routing takes hold slack from paths into the clock-gated
banks, by an amount that depends on how each gate's clock feed is routed; a margin applied
before routing cannot see it. A larger margin after clock-tree synthesis was measured and
rejected: at 0.2 ns it inserted 2,233 hold buffers instead of 289 (D-53).

**Setup margins** of 2.5 ns during placement and 3 ns after global routing keep the hold
repair from adding delay to paths that become critical after routing. With smaller
margins, it put delay cells at the start of exactly those paths (D-44).

**Reading the setup report.** The worst setup paths end at latches. A latch input that
borrows time reports zero slack, which is not a violation: a clock-gate latch, for
example, may pass its input late, because while the clock is low the gate's output is low
whatever the latch holds. The figures below therefore give the worst path into a
flip-flop separately.

## Sign-off results

Version 3.4.2's figures are [above](#v342-layout), beside version 3.4.1's. The rest of its sign-off:

| Aspect | Result |
| --- | --- |
| Die | 1724.16 × 710.64 µm, 8 × 4 tiles; core area 1,208,170 µm² |
| Macros | `RM_IHPSG13_1P_1024x32_c2_bm_bist` (program store) and `RM_IHPSG13_1P_256x32_c2_bm_bist` (tape), 189,671 µm² together |
| Clock | Placed, routed and signed off at 20 ns: rated up to 50 MHz, 25 MHz by default (D-5) |
| Setup | No violations at any corner. The headroom sweep below, which shortens the period and the I/O delays together, latch inputs included, finds what limits the clock |
| Electrical rules | No slew or capacitance violation at any corner. The fanout flags are 8× buffers at the roots of gated clocks, each driving 16 loads. The limit they exceed, 8, is not measured for any cell: it is the library's one default (`default_max_fanout`), the same for its smallest buffer and its largest. Each passes slew and capacitance, the checks that keep the timing within the library's characterised tables, and they are accepted (D-65) |
| Hold buffers | counted in the netlist. LibreLane's `hold_buffer` metric does not count those added after global routing, which are most of them |
| LVS, DRC, antenna | Clean; DRC is KLayout's SG13CMOS5L deck in the Tiny Tapeout precheck, which passes every row ([`scripts/local-precheck.sh`](../scripts/local-precheck.sh), and in CI) |
| Power | 3.05 mW, OpenSTA's default-activity estimate at 20 ns, typical corner; workload measurements in [15-POWER](15-POWER.md) |
| Reproduction | CI's harden from scratch gives the local one's netlist byte for byte and its geometry, as for every version since 3.2 |

Earlier layouts' figures are in [`asic/reports/area.csv`](../asic/reports/area.csv) and the [version 3.4 chain](../asic/reports/v3.4-chain.md).

The corners are `nom_slow_1p08V_125C`, `nom_typ_1p20V_25C` and `nom_fast_1p32V_m40C`.

## Frequency headroom

[`scripts/frequency-headroom.sh`](../scripts/frequency-headroom.sh) runs static timing
analysis on a finished layout with its extracted parasitics, shortening the clock period
(and the I/O delays with it) until setup fails, latch inputs included. The [table above](#v342-layout) gives version 3.4.2's
limits. The fastest clock at the slow corner, version by version:

| Version | 3.0 | 3.1 | 3.2 | 3.3 | 3.4 | 3.4.1 | 3.4.2 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Slow corner | 53.8 MHz | 60.2 MHz | 58.8 MHz | 58.1 MHz | 57.5 MHz | 59.5 MHz | 58.1 MHz |

At the slow corner the 20 ns rating keeps 2.8 ns, 14% of the period, in hand. Version 3.1's gain came from the repair settings under
Routing: long nets that had been left slow were buffered from then on, and a buffered net is also a
faster one. Since then each version has moved by a few tenths of a nanosecond, with a few more registers and a fresh
placement.

The chip is rated at 50 MHz because it is placed, routed and signed off at 20 ns. A clock that
is high for 40% or 60% of the period, instead of half, also passes setup, hold and minimum pulse
width at all three corners (`DUTY=40` and `DUTY=60`). Firmware takes the tick length as a
constant (`CLK_KHZ` in the timing tables, and the tick counts in hand-written programs), so a
different board clock needs rebuilt firmware, not a new chip. The Tiny Tapeout demo board should
run the chip at exactly 50 MHz, which its microcontroller (an RP2350 on the current ttDBv3, an
RP2040 on earlier boards) makes without jitter (100 MHz divided by 2), or 25 or 33 MHz (100
divided by 4, 132 divided by 4). A clock made with a fractional divider jitters, and a short
cycle could fall below the 20 ns the layout is signed off at.

These figures cover the design inside its tiles. The Tiny Tapeout multiplexer and the pads
add delays the flow does not model. They limit what a board can use, not whether the chip
can be made, and the bring-up checklist says what to measure for them on a board
([16-BRING-UP](16-BRING-UP.md)).

## SRAM integration

The macro views are vendored unmodified from IHP-Open-PDK
([`macro/`](../macro/RM_IHPSG13_1P_256x32_c2_bm_bist/README.md)). The integration follows
the published SG13CMOS5L recipe of the [Loom project](https://github.com/thomasgilbert481/tt_um_loom/blob/main/docs/tt_cmos5l_facts.md), adapted to these macros:

1. `MACROS` in the flow configuration is keyed by each instance's flattened path, with a
   liberty file per process corner (`*_typ_*`, `*_fast_*`, `*_slow_*`), because the
   CMOS5L timing corners are all named `nom_*`.
2. `PDN_MACRO_CONNECTIONS` tie `VDD!` and `VDDARRAY!` to VPWR and `VSS!` to VGND.
3. A custom power-grid script aligns the Metal4 stripes with the macros' power columns.
   Tiny Tapeout's pin check requires every Metal4 power port to reach both the top and
   bottom edges of the block.
4. `MAGIC_EXT_ABSTRACT_CELLS` abstracts the macros during LVS extraction. Magic's DRC is
   disabled, because its CMOS5L technology file lacks the SRAM rule exceptions; the
   sign-off DRC is the KLayout deck in the precheck.
5. The macros' BIST and bit-mask pins are tied off. Simulation uses the vendored
   behavioural models.
6. Every switching input of both macros is driven by its own 4× buffer
   (`escapement_mbuf` in [`src/escapement_sram.v`](../src/escapement_sram.v)), and the net
   from the buffer to the pin is marked don't-touch for the resizer. The macro pins allow
   0.595 ns of slew at the slow corner, far less than a standard cell's 2.51 ns, and repair
   judges slew at the fast corner, where these pins pass, so a pin fed from across the core
   could miss at the slow corner unseen. The longest of these nets carry 80 to 137 fF; a 2×
   buffer still missed by 3 ps there. The buffers exist only in synthesis
   (`ESC_MACRO_BUFFERS`): simulation, the formal proofs and the equivalence check see a wire.

## How the layout got here

Versions 1.1 to 1.6 were laid out on 6 × 4 tiles with the two memories split, the store at
the bottom left and the tape at the top right. That layout taught the habits the current one
keeps: Metal1 routing without decap cells, the macro halos, the stripe-aligned power grid,
and two hold repairs. Each version's timing improved through the RTL rather than the flow,
from 28.6 MHz in version 1.4 to the 50 MHz rating of version 1.6 (D-43, D-44).

Version 2 moved to 8 × 4 tiles; a measured analysis of nine hardens showed that the extra
width spread the line unit far from the core, and the tape at the bottom left together with
timing-driven placement closed timing (D-51, D-52). Version 3's monitor reopened the same
problem from the other side, and the east-column floorplan above closed it (D-61).

Version 3.1 kept that floorplan and changed how the flow repairs: version 3.0 had been signed
off with electrical-rule violations, and a series of trial hardens traced them to the
resizer's wire model, the detours of detailed routing, repair that only looked at the fast
corner, and the memories' strict input pins. With all four addressed, the 3.1 layout meets
every electrical rule at every corner and closes 2 ns faster at the slow corner (D-65). Every
6 × 4 harden, adopted or rejected, is recorded with its reason in
[`asic/reports/area.csv`](../asic/reports/area.csv), and so are version 2's frozen layout and
each adopted layout since.
