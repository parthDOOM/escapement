# Physical design

This chapter describes how the RTL becomes a layout: the floorplan, placement, the clock
tree, routing, the timing constraints and the sign-off results. Escapement is built with
the Tiny Tapeout flow for IHP's SG13CMOS5L 130 nm process, pinned to the release of the
`ttihp27a` shuttle (LibreLane 3.1.0.dev4, OpenROAD, IHP-Open-PDK `89d42ee`; every pin is
listed in [05-TOOLCHAIN](05-TOOLCHAIN.md)). It occupies **8 × 4 tiles**, a die of
1724.16 × 710.64 µm. The flow configuration is [`src/config.json`](../src/config.json),
whose comments give the reason for each setting; the decisions behind them, with the
alternatives that were measured and rejected, are in [06-DECISIONS](06-DECISIONS.md).

## v3.4.1 layout

The v3.4.1 layout was hardened locally from the release RTL with the pinned `ttihp27a`
flow that CI uses: tt-gds-action `df73a1e`, LibreLane 3.1.0.dev4, support tools `bd9a819`
and IHP-Open-PDK `89d42ee` (GDS SHA-256 `d99704f0fdac…`, the [README's render](../docs/img/usb-full-die-annotated.png)).
Three settings in `src/config.json` differ from v3.4, each answering a failure of an
earlier attempt on the same RTL:

- **Placement density 61.9%** (61.7% in v3.4). At 61.7% clock-tree synthesis dropped the
  clock input of one clock gate, context 3's `lee` bank, and the disconnected-pin check
  stopped the flow: OpenROAD #9816 again ([D-45](06-DECISIONS.md), [tool bugs](24-TOOL-BUGS.md)).
  At 61.9% every one of the 128 gates kept its clock.
- **Repair after global routing: wires buffered above 200 µm (250 µm in v3.4), with a 50%
  slew margin (40%).** With the v3.4 values the routed layout missed the slow-corner slew
  limit at the two ends of one net that detailed routing had detoured to about 1 mm
  (2.84 ns against 2.51 ns).

The layout has 42,113 standard cells (13,632 of them timing-repair buffers), 67.26% core
utilisation including the SRAMs, and 2.46 m of detailed-route wire; v3.4 has 39,699 cells
and 64.80% by the same measures. At the 20 ns sign-off period all three corners pass setup
with no slew or capacitance violation, and the worst hold slack is +0.134 ns at the fast
corner (+0.245 typical, +0.330 slow). The library's default max-fanout check reports 12
flags at each corner. Routed DRC, LVS and antenna checks found no error, and no critical
pin is disconnected. At 50% duty cycle every point tested passed, down to 17.0, 10.5 and
7.0 ns at the slow, typical and fast corners; the sweep did not search below them. The
20 ns point passed at all three corners with 40%, 50% and 60% duty cycles. On the routed
netlist the nine firmware tests through the pins passed, and the 12 chip tests passed with
SDF timing at 20 ns at each corner. An 8 ns run of the digest check failed as expected.

The local layout was finished by re-running repair from the global-route checkpoint.
The from-scratch harden at `7c9ee21` reproduced the reported routed metrics and the
byte-identical netlist. Its submission GDS has SHA-256 `6367be9e057e…` and differs from
the local GDS only in the library and structure timestamps. CI passed shuttle precheck,
gate-level chip tests, routed-netlist equivalence and GDS read-back equivalence.
The pin tests, SDF and duty-cycle sweeps, and IR replay use the local artifacts.
[Submission artifact and CI checks](https://github.com/parthDOOM/escapement/actions/runs/50041804713)

A static IR replay on this layout, with the routed DEF, nominal extracted parasitics,
ideal 1.2 V block supplies, vectorless activity and the fast timing corner, gives a worst
drop of 0.300 mV on VPWR and 0.298 mV on VGND, with both SRAMs at 1.2 V. It checks this
block's static supply network only; transient droop and the package, board and shuttle
supply network lie outside that model.

An earlier local layout of `2a59ae3`, made on 12 December with development builds of
LibreLane (`22d63680`) and OpenROAD (`8b6347ca`), is kept only as a dated trial with its
tools named; the detailed sections below record v3.4.

## What limits this layout

The die is larger than the design needs: the standard cells and the two memories fill
67.3% of the core in version 3.4.1 (64.8% in version 3.4). The limit is wiring, not area. A Tiny Tapeout block in
this process has four signal layers below the top metal. Of Metal2 to Metal4 only Metal3
runs horizontally, and Metal1, the other horizontal layer, is shared with the cells' own
pins and power rails ([routing](#routing)). On a die more than twice as wide as it
is tall, nearly all routing congestion is horizontal, so every layout decision in this
chapter is, in the end, about keeping horizontal wires short. Two measurements show it.
Moving from 6 × 4 to 8 × 4 tiles did not make routing easier: the first 8 × 4 layouts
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

- **Density 61.7%, timing-driven.** Global placement weights the nets on critical paths, so
  the core's commit logic packs together instead of spreading over hundreds of
  micrometres; on the first 8 × 4 floorplans this alone was worth 2.16 ns of setup (D-52).
  The density was chosen among nearby values: 60% and 61% each produced a placement that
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
  the 61.7% density is a placement on which it does not occur (D-45, D-65).
- **Clock buffers** are the library's 8×, 4×, 2× and 1× buffers, with an 8× root and no
  non-default routing rule for clock nets: with one subtree per clock gate, double
  spacing would cost more routing than it saves. Each leaf buffer is sized for the load it
  actually drives, which makes most leaves 1× buffers where the tool's default picked 8×.
  That cut the clock tree's power by 6.6% and left 9 fanout flags in version 3.2 (17 in
  version 3.4), all at the roots of gated clocks (Sign-off results, below).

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
design therefore has no decap cells. The v3.4 static, vectorless estimate at a
20 ns period and with ideal block-level supply sources gives 0.295 mV worst VPWR
drop (0.25 mV on version 3.3).

**Design repair** keeps every pin within the library's limits on slew, capacitance and
fanout, by buffering and resizing, once after placement and again after global routing.
Nothing repairs after detailed routing, which lengthens some nets beyond the global
route's estimate, so the second repair works with margins, and four settings make its
picture of each wire accurate:

- **Wire capacitance from extraction.** The resizer's wire model uses twice the
  capacitance in the technology LEF, because extraction of the version 3.0 layout measured a
  median of 0.185 fF/µm on long nets against the LEF's 0.092. Every step that sets wire
  parasitics loads all three corners.
- **Margins for the detours.** After global routing, repair keeps 40% margins on slew and
  capacitance and buffers any wire longer than 250 µm, and global routing derates each
  layer's capacity by 20%.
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

Version 3.4.1's figures are in [its layout section](#v341-layout) above. The figures here are for version 3.4, from the local harden of commit `bbe63a8` with
[`scripts/local-harden.sh`](../scripts/local-harden.sh), the flow CI's harden runs (the CI
harden of `2267b0e`, run 47016971906, which has the same `src/`, produced the same netlist). Version 3.4 is version 3.3 with the line unit's
receive fix, which costs one flip-flop (D-80), and the host's refusal of a whole frame, about
40 cells (D-82); the wider non-interference proof (D-81) changes no RTL. The figures in
brackets are version 3.3's.

| Aspect | Result |
| --- | --- |
| Die | 1724.16 × 710.64 µm, 8 × 4 tiles; core area 1,208,170 µm² |
| Standard cells | 39,699 (593,194 µm²; 39,638), of which 5,621 flip-flops, latches and clock-gate latches (2,837, 2,656 and 128; 3.3: 2,835 flip-flops: the receive fix, D-80, adds one register, and synthesis one more), and 88 buffers before the memories' inputs |
| Macros | `RM_IHPSG13_1P_1024x32_c2_bm_bist` (program store) and `RM_IHPSG13_1P_256x32_c2_bm_bist` (tape), 189,671 µm² together |
| Utilisation | 64.8% (64.5%) |
| Clock | Placed, routed and signed off at 20 ns: rated up to 50 MHz, 25 MHz by default (D-5) |
| Setup | No violations at any corner. Worst path into a flip-flop at 20 ns: +2.691 ns at the slow corner (+2.834), from the tape memory's output. At the typical and fast corners it is +6.513 and +6.287 ns (+6.321 and +6.144), on another path: from a pin, whose input delay is 20% of the period, to the half-tick sampler's falling-edge flip-flop at half the period. That path keeps about 30% of the period as slack, so it loses only 0.3 ns for each nanosecond taken off the period, and it is not the one that limits the clock: the headroom sweep below, which shortens the period and the I/O delays together, latch inputs included, finds the memory path failing first at every corner, at 17.3, 10.8 and 7.1 ns |
| Hold | No violations. Worst slack: +0.128 ns at the fast corner (+0.253 ns typical, +0.433 ns slow; 3.3: +0.207, +0.360, +0.624) |
| Hold buffers | 3,367 delay cells: 355 inserted after clock-tree synthesis and 3,012 after global routing, which repairs hold to a 0.3 ns margin (D-53); version 3.3's netlist has 3,128, 3.2's 3,002, 3.1's 3,063 and 3.0's 3,931 (counted in the netlists: each step's for versions 3.4, 3.3 and 3.2, the released ones for 3.1 and 3.0). LibreLane's `hold_buffer` metric reads 3, although the step after global routing adds 3,012 delay cells; it read 5 for version 3.3, 71 for 3.2, 12 for 3.1 and 259 for 3.0, so it is not a count of the hold buffers in the chip |
| Electrical rules | Met. Max slew and max capacitance: no violation at any corner. Max fanout: 17 flags at every corner (13 on 3.3, 9 on 3.2), all of them roots of gated clocks, 8× buffers driving 16 loads (the four FIFO entries of every context, and the core's queued FIFO entry, each 58 bits; on 3.3 those of contexts 0, 1 and 3 and the queued entry). The limit they exceed, 8, is not measured for any cell: it is the library's one default (`default_max_fanout`), the same for its smallest buffer and its largest. Each of the seventeen passes slew and capacitance, the checks that keep the timing within the library's characterised tables, and they are accepted (D-65) |
| Routing | 2.33 m of wire (2.39), 304,693 vias; global-route overflow 0; detailed-route DRC 0 |
| LVS | Clean (0 errors, 0 net or device differences) |
| DRC | Clean (KLayout SG13CMOS5L deck in the Tiny Tapeout precheck) |
| Antenna | 0 violations (54 diodes: 23 inserted after global routing, 31 after detailed routing; 3.3: 62) |
| Static VPWR drop | 0.295 mV worst at 20 ns (0.25 mV on v3.3), with default activity and ideal block-level supply sources |
| Power | 3.02 mW (the flow's estimate at 20 ns, typical corner; version 3.3 3.08 mW, 3.2 2.99 mW, 3.1 7.36 mW); workload measurements in [15-POWER](15-POWER.md) |
| Precheck | The `ttihp27a` shuttle's precheck passes, every row (run locally on this layout with [`scripts/local-precheck.sh`](../scripts/local-precheck.sh); CI's precheck on `2267b0e`, run 47016971906, passes every row too, and so does the newer precheck of the pins of 3 December on `eca573c`, run 47098541572) |
| Gate level | The 9 firmware tests through the pins pass on this netlist, and the 12 chip tests pass with SDF timing at 20 ns at all three corners; Icarus leaves out two interconnect delays of 3 ps, the wires into the output pins `uo_out[3]` and `uo_out[5]` (five of 3 to 6 ps on 3.3; [24-TOOL-BUGS](24-TOOL-BUGS.md#sdf-annotation-in-icarus-verilog-13)). As a control, the digest test on the slow-corner SDF at 8 ns fails (the I/O pins go unknown before the program halts), so the delays are live; at 12 ns it still passed on version 3.2, as on version 2, because the simulation exercises only this program's paths and lets the latches borrow time freely, where timing analysis is worst-case. The netlist is proved equivalent to the RTL ([04-VERIFICATION](04-VERIFICATION.md#rtl-to-netlist-equivalence)) |
| Reproduction | The local harden's netlist has SHA-256 `944a77f442b08c67…` (the CI harden of `2267b0e`, run 47016971906, the same, bit for bit, and again on the pins of 3 December, the CI harden of `eca573c`, run 47098541572: [05-TOOLCHAIN](05-TOOLCHAIN.md)); version 3.3's (`c7710a8f6e276158…`) was the same from its CI harden of `798c8b7` and the local one, and version 3.2's (`90aa97b297b9515a…`) was the same from both of its CI hardens (`50d1b52` and `1d644e8`) and the local one |

The corners are `nom_slow_1p08V_125C`, `nom_typ_1p20V_25C` and `nom_fast_1p32V_m40C`.

## Frequency headroom

[`scripts/frequency-headroom.sh`](../scripts/frequency-headroom.sh) runs static timing
analysis on a finished layout with its extracted parasitics, shortening the clock period
(and the I/O delays with it) until setup fails, latch inputs included. It checks the periods
it is given, by default a step either side of version 3.4's limits; another layout needs its
own points. It gives the fastest clock each corner supports:

| Corner | Shortest passing period | Clock | Fails at | Version 3.3 | Version 3.2 | Version 3.1 | Version 3.0 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Slow, 1.08 V, 125 °C | 17.4 ns | 57.5 MHz | 17.3 ns | 58.1 MHz | 58.8 MHz | 60.2 MHz | 53.8 MHz |
| Typical, 1.20 V, 25 °C | 10.9 ns | 91.7 MHz | 10.8 ns | 92.6 MHz | 93.5 MHz | 97.1 MHz | 86.2 MHz |
| Fast, 1.32 V, −40 °C | 7.2 ns | 138.9 MHz | 7.1 ns | 140.8 MHz | 140.8 MHz | 147.1 MHz | 129.9 MHz |

The sweep reads the signed-off netlist (SHA-256 `944a77f442b08c67…`). Hold slack stays at its
sign-off value at every passing point: 0.433, 0.253 and 0.128 ns. At the slow corner the 20 ns
rating keeps 2.6 ns, 13% of the period, in hand.

Version 3.0 gained on its predecessors mostly from the repair settings under Routing: long nets
that were left slow at the slow corner were buffered from then on, and a buffered net is also a
faster one. Version 3.2 is 0.4 ns slower than 3.1 at the slow corner, with 221 more storage
cells and 38 more clock gates (D-73 to D-76) in the same die. Its first layout was 1.3 ns
slower still, from a single latch on the line unit's transmit-pin path and a chain of buffers
the resizer built, and both were removed (D-77).

Version 3.3 is 0.2 ns slower than 3.2 at the slow corner and 0.1 ns at the typical one, with
the same storage cells and clock gates and a fresh placement. Version 3.4 is 0.2 ns slower than
3.3 at the slow corner and 0.1 ns at the other two, with two more flip-flops, the host's
refusal logic and again a fresh placement. At every corner the path that limits it is still the
one from the tape memory's output into a flip-flop.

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