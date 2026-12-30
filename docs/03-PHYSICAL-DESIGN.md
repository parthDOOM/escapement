# Physical design

Version 4.0 is laid out in IHP's SG13CMOS5L, a 130 nm process, as an 8 × 4 tile block of the Tiny Tapeout `ttihp27a`
shuttle. The flow is the shuttle's, LibreLane 3.1.0 with OpenROAD, at the revisions pinned in
[05-TOOLCHAIN](05-TOOLCHAIN.md#versions). The settings are in [`src/config.json`](../src/config.json), each with its
reason beside it. Numbers of the form D-61 are decisions: from D-80 in [06-DECISIONS](06-DECISIONS.md), before that in
[the earlier ones](history/DECISIONS.md).

[Results](#sign-off-results) ·
[Floorplan](#floorplan) ·
[Changes to the flow](#what-differs-from-the-standard-flow) ·
[Constraints](#timing-constraints) ·
[Clock limits](#clock-limits) ·
[Memories](#the-memories) ·
[Reproducing it](#reproducing-it)

## Sign-off results

![The version 4.0 layout](img/usb-full-die-annotated.png)

| | 4.0 | 3.4.2 |
| --- | ---: | ---: |
| Standard cells, without filler | 42,654 | 42,080 |
| Standard-cell area | 607,271 µm² | 621,416 µm² |
| Core used, memories included | 66.0% | 67.1% |
| Latches, flip-flops, clock gates | 2,784, 2,676, 146 | 2,656, 2,851, 128 |
| Timing-repair cells, hold delays among them | 12,198, 2,720 | 13,490, 3,435 |
| Clock buffer area | 23,047 µm² | 37,605 µm² |
| Wire, vias | 2.54 m, 339,543 | 2.40 m, 317,866 |
| Longest net | 1.28 mm | 2.04 mm |
| Worst setup slack into a flip-flop at 20 ns: slow, typical, fast | +3.81, +7.08, +6.64 ns | +2.90, +6.54, +6.33 ns |
| Worst hold slack: slow, typical, fast | +0.133, +0.072, +0.051 ns | +0.322, +0.134, +0.038 ns |
| Setup, hold, slew, capacitance, DRC, LVS and antenna violations | 0 | 0 |
| Fan-out flags | 23 | 17 |
| Worst static supply drop: VPWR, VGND | 0.210, 0.164 mV | 0.250, 0.206 mV |

The corners are slow (1.08 V, 125 °C), typical (1.20 V, 25 °C) and fast (1.32 V, −40 °C). Without the repair cells
version 4.0 is larger, by about 1,870 cells: the understudy and two more registers a context, less `EXPECT`, and about
700 that the flow's newer Yosys adds. Its repair needs 1,290 fewer. With 95,378 filler cells and the two memories, the
finished layout has 138,034 cells.

**Setup.** At the slow corner the worst path into a flip-flop runs a full cycle, from the tape's SRAM. At the other
two it is half a cycle: an input pin arrives 4 ns after the rising edge and the half-tick sampler takes it on the
falling edge at 10 ns. The fast corner has less slack there than the typical one because its clock reaches the sampler
sooner.

The table leaves out latches, because static timing reports zero slack for any latch that borrows from its open phase,
however little it borrows. The most any of them borrows at 20 ns is 3.7 ns of the 10.2 ns it may, at the slow corner
in the latch of a clock gate, and the borrowed time is counted in the path that follows. The [clock
limits](#clock-limits) include the latches.

**Hold.** The slack of 0.051 ns is at the latch of a clock gate, the one for a configuration word of the line unit.
Four endpoints have less than 0.15 ns: this latch, two more like it, and a data input of the program store. These
figures already include 0.05 ns of clock uncertainty and 5% on every delay; without those two allowances the smallest
is 0.25 ns.

**Fan-out.** The flags compare each net with the library's default limit of 8 loads, which is the same for its
smallest buffer as for its largest. Twenty-two are 4× buffers at the root of a gated clock with 16 loads, and one is a
4× buffer of the clock tree with 11. All 23 are within the slew and capacitance limits, which are measured for each
cell, so we accept them (D-65).

**Supply.** The drop is a static analysis of the block's own grid, from an ideal 1.2 V at its power pins and the
flow's default activity. It leaves out the package, the shuttle's supply network and the droop within a cycle, which
we have not simulated and which matters more in a block without decoupling cells ([why there are
none](#metal1-for-signals-and-no-decoupling-cells)). The current is small: the program that draws the most of those we
measured, 10BASE-T at 40 MHz, takes 3.73 mW, or 93 pJ a cycle.

**Function.** The routed netlist and the netlist read back from the GDS are each proved equivalent to the RTL, and the
chip tests pass on the netlist with its extracted delays at all three corners
([verification](04-VERIFICATION.md#rtl-to-netlist-equivalence)). The Tiny Tapeout precheck passes.
[15-POWER](15-POWER.md) has the power figures.

## Floorplan

![Floorplan](img/floorplan.svg)

Wiring limits this block, not area. The process has four metal layers below the top metal, of which Metal3 is the only
free horizontal one: Metal1 also runs horizontally, but the cells' pins and supply rails are on it. On a block 2.4
times as wide as it is tall, most traffic is horizontal, and the floorplan exists to keep it short.

Both memories stand in one column at the right edge with their signal pins facing each other. All the logic is then
one region with no macro between any two parts of it, and the line unit and the core reach the tape and the program
store through the same channel. The program store is a single 1,024 × 32 macro. Four of 256 words leave no room
between their halos, and two of 512 congest the channel (D-50, D-61).

A macro's halo removes the cell rows 50 µm to its side and 60 µm above and below. The macros also sit flush against
the core's edge. Together these prevent short strips of rows behind a macro, whose cells could only be reached across
it.

The Metal4 supply stripes, 2.1 µm wide, run the full height of the block, as the shuttle requires, and so pass over
the memories. Their pitch of 67.44 µm and offset of 48.84 µm put every stripe that crosses a memory on one of its own
supply columns of the same net ([`src/pdn_cfg.tcl`](../src/pdn_cfg.tcl)).

[The write-up](00-WRITEUP.md#8-layout) shows where each block of the logic was placed.

## What differs from the standard flow

The shuttle's action and its tools run unmodified, pinned by commit. What is ours is in five files of
[`src/`](../src): the settings, two constraint files, a script for the supply grid, and a short one that tells the
flow's power report which corner it is for. In brief:

- **Supply of the memories.** Our script lets the supply stripes run through both memories, and checks that they
  connect ([below](#their-supply)). Where the stripes cross, the memories' LEF blocked Metal4 that the GDS does not have,
  and we leave those blockages out.
- **Constraints.** The clock uncertainty for hold is 0.05 ns instead of 0.25 ([below](#timing-constraints)).
- **Memory inputs.** Each input that switches has a buffer of its own ([below](#the-memories)).
- **Checks.** Magic DRC is off, and KLayout's DRC runs in the precheck ([below](#checks-switched-off-or-replaced)).
- **Placement, clock tree and routing.** The settings in this table.

The first column of values is what a design gets from the [Tiny Tapeout
template](https://github.com/TinyTapeout/ttihp-verilog-template/blob/3b87b05b738e62103995470f655c4d218d6407fb/src/config.json)
for this process, or from LibreLane where the template sets nothing. Clock period, input and output delays, derates
and the sign-off corners are the standard ones.

| | Standard | Here | Why |
| --- | --- | --- | --- |
| **Synthesis** | `DELAY 4` | `AREA 0` | `DELAY 4` adds about 100,000 µm² of buffers |
| **Placement** density | 60% | 70% | The shortest wires of five densities tried from 60 to 74%, with no overflow in global routing |
| Timing-driven | no | yes | Keeps the logic that decides a context's next state together instead of spread over 700 µm (D-52) |
| Halo of a memory | 10 µm | 50 and 60 µm | [Floorplan](#floorplan) |
| **Clock** buffers | 16×, 8×, 4×, 2× | 4×, 2×, 1× | A bank of 32 registers has nine clock buffers, so their size sets what the clock costs. On one placement, 4× instead of 8× took a stopped chip from 0.89 to 0.69 mW, estimated after the clock tree |
| Clusters of clock gates | within 833 µm | within 50 µm | A gate stays beside the bank it clocks |
| Double spacing of clock wires | upper half of the tree | none | With a tree for every gated bank it takes too many tracks |
| **Routing** layers | Metal2 to Metal4 | Metal1 to Metal4 | [A second horizontal layer](#metal1-for-signals-and-no-decoupling-cells) |
| Decoupling cells | yes | none | The same |
| Tracks held back in global routing | 30% | 10% | [Clock wires take the direct way](#the-routing-change-in-version-40) |
| Antenna repair rounds | 3 | 15 | One layout needed 11 to clear its last violation |
| **Repair** of slew and load after global routing | off | on, to 50 and 40% below the limits | Detailed routing makes some nets longer than planned, and nothing repairs after it |
| Repair of setup and hold after global routing | off | on, with margins of 5 and 0.3 ns | Routing takes hold slack from the paths into gated banks. The setup margin keeps the added delay off slow paths |
| Setup margin after the clock tree | 0.05 ns | 2.5 ns, without rebuffering | The margin has the same purpose. Rebuffering once put 97 buffers in series on one net (D-77) |
| Longest unbuffered wire | no limit | 250 µm | A net planned short and routed long keeps its slew |
| Wire capacitance for repair | the technology LEF's | twice that | Extraction of a finished layout gave a median of 0.185 fF/µm on long nets, against 0.092 in the LEF (D-65) |

The memories add their own settings, [below](#the-memories), and the supply stripes follow them.

### The routing change in version 4.0

With version 3.4.2's settings, six registers and the understudy did not meet timing. The layout below on the left
finished with 0.86 ns too little setup time at the slow corner and 0.06 ns too little hold at the fast one. The one in
the middle has version 4.0's. Both were made with LibreLane 3.1.0.dev4. The RTL, the density and the clock buffers are
the same, and the four settings at the top of the table are the only difference. The one on the right is the version
4.0 layout. It was made with LibreLane 3.1.0, has the corrected bus monitor of D-101, and reserves 0.1 ns more for
hold.

![The clock's root nets in three layouts](img/clock-trunk.svg)

| | 3.4.2's settings | 4.0's | The 4.0 layout |
| --- | ---: | ---: | ---: |
| Tracks held back in global routing | 20% | 10% | 10% |
| Longest unbuffered wire after global routing | 200 µm | 250 µm | 250 µm |
| Hold and setup margins of the last repair | 0.3 and 3 ns | 0.2 and 5 ns | 0.3 and 5 ns |
| Buffers added after global routing | 3,932 | 1,520 | 1,590 |
| Overflow left after the last repair | 308 | 0 | 0 |
| Hold delays in the netlist | 4,219 | 1,686 | 2,720 |
| Wire | 2.78 m | 2.36 m | 2.54 m |
| Clock limit at the slow corner | 47.9 MHz | 61.4 MHz | 61.8 MHz |

The cause was a loop between three steps. The repair after global routing split nets longer than 200 µm, although the
one after placement had already accepted anything up to 250 µm, and its new cells crowded the middle of the block.
With a fifth of the tracks held back, the global router saw no room there and took the clock's root nets round by the
edges, at up to three times the length they needed. The clock then reached different registers at very different
times, hold repair added thousands of delay cells to compensate, and those cells crowded the same region again. Some
landed on slow paths: 13 of them on the worst one, 9.6 ns of its delay.

We replayed these steps from one finished placement with a dozen combinations of settings. The 250 µm limit and 10%
held back, together, ended the detours and the overflow, and the wider setup margin moved the remaining delay cells
off slow paths. The 0.1 ns came last. With 0.2 ns reserved, detailed routing took all but 0.004 ns of it from one path
into a clock gate. With 0.3 ns the smallest slack is 0.051, for 1,385 more delay cells after global routing and 4%
more cell area.

### Metal1 for signals, and no decoupling cells

Allowing signals on Metal1 took the global router's overflow on an early layout from 5,276 to 76, and every layout
since relies on it. LibreLane fills empty sites after routing, and the library's decoupling cells carry Metal1 supply
plates that the router has never seen. In one early layout they shorted signals to a supply in about 4,000 places; LVS
caught it. The block is therefore filled with plain filler cells, whose Metal1 is only the rails.
[`scripts/m1_fill_overlap.py`](../scripts/m1_fill_overlap.py) checks the Metal1 of every cell type used against the
LEF the router reads (D-30).

### A tool fault that depends on placement

When the banks of two clock gates have the same centre, OpenROAD's clock-tree synthesis could leave one gate without
its clock ([#9816](https://github.com/The-OpenROAD-Project/OpenROAD/issues/9816)). The OpenROAD in LibreLane 3.1.0 has
the fix; with earlier ones another density was the way out (D-45). The flow stops when it finds the open pin, and LVS
and the equivalence proof would also fail. All 146 gates keep their clock.

### Checks switched off or replaced

| Check | State | What covers it |
| --- | --- | --- |
| Magic DRC | off | Its rules for this process lack the exceptions for the foundry's memories, and Tiny Tapeout's own [SRAM example](https://github.com/TinyTapeout/ttihp-cmos5l-sram-example) turns it off too. Sign-off DRC is KLayout's SG13CMOS5L deck, run by the shuttle's precheck |
| KLayout DRC and the comparison of the two GDS writers, inside the flow | off, as in the template | The precheck runs the first. We ran the second on this layout: the files from Magic and KLayout agree on all 28 layers |
| Metal4 blockages in the memories' LEF | 32 left out of each, where supply stripes cross. The rest of the file is IHP's, supply pins included | The memories' GDS has no metal there, which [`macro/open_gap.py`](../macro/open_gap.py) checks before it writes the LEF. OpenROAD's supply check and Magic's overlap check then report nothing |
| LVS inside the memories | they are black boxes | IHP's macros are not LVS-clean on their own. Their connections are checked |

## Timing constraints

Sign-off uses [`src/escapement.sdc`](../src/escapement.sdc), LibreLane's standard constraints with one change: the
clock uncertainty is 0.25 ns for setup and 0.05 ns for hold. A hold check launches and captures on the same edge, so
the jitter that the larger figure allows for cancels. Skew is propagated from the real tree, and the 5% derate still
covers variation. With 0.25 ns on both, the flow had added some 4,000 delay cells to registers that feed themselves
(D-28).

Placement and routing use [`src/escapement_pnr.sdc`](../src/escapement_pnr.sdc), which adds two settings:

- Latches are timed from their gate, like flip-flops, and the setup checks at their inputs are left out. With the full
  latch model, one buffer changes the arrival times through thousands of latches, and hold repair did not finish.
  Sign-off has the full model (D-40).
- Slew is limited to 1.0 ns instead of the library's 2.51 ns. The limit dates from an OpenROAD whose repair measured
  slew at the fast corner alone, while the same edge takes 2.24 to 2.46 times as long at the slow one (D-65). The
  current one [looks at every corner](24-TOOL-BUGS.md#gone-with-the-current-versions).

Inputs, reset included, arrive 4 ns after a rising edge, and outputs are due 4 ns before one. Inside the chip, reset
is released by two flip-flops on the second edge after `rst_n` rises, so its release is an ordinary timed path (D-63).

## Clock limits

[`scripts/frequency-headroom.sh`](../scripts/frequency-headroom.sh) shortens the clock period on the finished layout,
and the input and output delays with it, until a setup check fails.

| Corner | Passes at | Fails at | Clock limit |
| --- | ---: | ---: | ---: |
| Slow | 16.2 ns | 16.1 ns, by 0.090 ns | 61.8 MHz |
| Typical | 10.25 ns | 10.2 ns, by 0.027 ns | 97.8 MHz |
| Fast | 6.85 ns | 6.8 ns, by 0.016 ns | 146.7 MHz |

The limit is the failing period plus what it fell short by. The path that fails ends at a flip-flop and takes a full
cycle at all three corners, and it scales one to one with the period; the half-cycle path from the pin gains from the
shorter input delay and is not the one that fails. At the failing period every latch still has at least 1.2 ns of
borrowing left.

The slow corner's limit was 58.1 MHz in version 3.4.2 and 59.5 MHz in 3.4.1. The rating is 50 MHz because the block is
placed, routed and signed off at 20 ns. At that period setup, hold and pulse width also pass at every corner with a
clock that is high for 40% or 60% of the time.

The chip needs a clock without a short cycle. The Tiny Tapeout demo board's microcontroller makes 50, 33 or 25 MHz by
dividing 100 or 132 MHz by a whole number; a fractional divider would mix cycles of two lengths. Firmware takes the
length of a tick as a constant, so a different clock needs a rebuild and no other change.

These limits are for the block. The shuttle's multiplexer and pads add delay that the flow does not model, and
[16-BRING-UP](16-BRING-UP.md) says how to measure it on a board.

## The memories

The two SRAMs are IHP's macros, copied without changes but for [the LEF](#checks-switched-off-or-replaced) from
IHP-Open-PDK, which takes them for SG13CMOS5L from its SG13G2 kit ([origin and
hashes](../macro/RM_IHPSG13_1P_256x32_c2_bm_bist/README.md)). The way they are placed, powered and extracted follows
the recipe that the [Loom project](https://github.com/thomasgilbert481/tt_um_loom/blob/main/docs/tt_cmos5l_facts.md)
published for this process.

- Each has a timing library for each corner. The fast library is for −55 °C, as IHP supplies none for −40 °C.
- Self-test and bit-mask pins are tied off.
- Every switching input has a 4× buffer of its own that repair may not touch. A memory input allows 0.595 ns of slew
  at the slow corner, a quarter of what a standard cell allows, and the repair of earlier OpenROADs, which looked at
  the fast corner, missed pins over that limit (D-65).

The buffers exist only in synthesis. Simulation and the proofs see a wire, and the equivalence proof covers the
difference.

### Their supply

A Tiny Tapeout block has its supply stripes on Metal4, the layer of the memories' own supply pins. OpenROAD's
generator cuts its stripes at a macro. The macro is then left without supply, and the stripes no longer reach both
edges of the block, as the shuttle requires. [`src/pdn_cfg.tcl`](../src/pdn_cfg.tcl), adapted from Loom's, releases
the two memories while the grid is built, so the stripes are never cut. A memory has one supply for its array and one
for its periphery, and the same stripe connects both to `VPWR`.

The script then checks the result, and stops the flow unless

- every stripe over a memory lies inside supply pins of its own net, but for the 6.64 µm between the memory's two
  supplies, which it crosses over empty space;
- every supply pin of a memory has a stripe. Here each of the six has six;
- all shapes of `VPWR` are connected, and all of `VGND`.

On the finished layout the flow's voltage-drop report finds both nets connected again, and LVS matches.

## Reproducing it

```sh
scripts/local-harden.sh --tag NAME          # the shuttle's flow, on every core of this machine
scripts/local-precheck.sh runs/NAME         # the Tiny Tapeout precheck
scripts/frequency-headroom.sh runs/NAME     # the clock limits
scripts/compare-runs.sh runs/A runs/B       # netlist, metrics and geometry of two runs
```

The layout above was made on our laptop. Its netlist has SHA-256 `b0e816477eff…`, and its GDS, once the dates in it
are zeroed, `e63f7affa707…` ([`site/tools/gds_layout.py`](../site/tools/gds_layout.py)). [GitHub's
run](https://github.com/parthDOOM/escapement/actions/runs/52144095612) on the same sources made the same layout, and
that is the one in the release.

[`asic/reports/area.csv`](../asic/reports/area.csv) has every adopted layout since version 1.0, and the rejected ones
up to version 1.7 with the other two drawn above. [Earlier versions](history/README.md#layout) tells how the floorplan
came about.
