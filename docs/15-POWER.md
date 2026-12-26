# Power: measure first, then cut what dominates

A protocol engine spends most of its time waiting, so its power while waiting matters more than
its power while busy. The first changes that cut power were clock-gated register banks,
memories read only on demand, and a hold margin that stopped thousands of needless delay cells
(D-28, D-29 and D-40). Version 3.2 carried the same clock gating to nearly every remaining
register, and a waiting context no longer reads the program store (D-73 to D-76). The decisions
are in [06-DECISIONS](06-DECISIONS.md).

Every number comes from OpenROAD and OpenSTA on the project's own layout databases at the
typical corner (1.20 V, 25 °C), at 25 MHz unless specified otherwise. "Measured" means
the switching activity of a gate-level simulation, fed to OpenSTA's power report, with SRAM energy counted on read and write
edges in place of OpenSTA's macro subtotal. The scripts are in `scripts/`.

Two kinds of figure appear, and they are not comparable. The first table is for signed-off layouts, with the wiring extracted
from their routes. Sections 1 to 4 compare versions as each change was made, with the wiring estimated from placement, which
gives less for the same design.

The windows are 320 µs at 25 and 50 MHz, with the UART at 115,200 baud at both, and 62.5 µs at 40 MHz for the Ethernet
transmitter, which sends one 60-byte frame in it:

| Workload | v3.4 | v3.4.1 | v3.4.2 | v3.4.2 against v3.4.1 |
| --- | ---: | ---: | ---: | ---: |
| UART sending, 25 MHz | 2.154 mW | 2.219 mW | 2.194 mW | −1.1% |
| logic analyser capturing, 25 MHz | 1.765 mW | 1.824 mW | 1.807 mW | −0.9% |
| idle (stopped), 25 MHz | 1.375 mW | 1.422 mW | 1.410 mW | −0.8% |
| UART sending, 50 MHz | 4.27 mW | 4.405 mW | 4.356 mW | −1.1% |
| logic analyser capturing, 50 MHz | 3.52 mW | 3.635 mW | 3.594 mW | −1.1% |
| idle (stopped), 50 MHz | 2.75 mW | 2.836 mW | 2.806 mW | −1.1% |
| Ethernet transmit, 40 MHz | 4.47 mW | 4.591 mW | 4.541 mW | −1.1% |

At 25 MHz the v3.4.2 totals divide as follows (OpenSTA's rows, leakage included, with the SRAM
energy counted edge by edge in place of its macro row), with version 3.4.1's in brackets:

| Version 3.4.2 (3.4.1) | uart_tx (sending) | logic analyser (capturing) | idle (stopped) |
| --- | ---: | ---: | ---: |
| flip-flops and latches | 0.906 mW (0.893) | 0.759 mW (0.747) | 0.718 mW (0.706) |
| clock tree | 0.788 mW (0.815) | 0.697 mW (0.720) | 0.686 mW (0.710) |
| logic | 0.483 mW (0.493) | 0.349 mW (0.355) | 0.006 mW (0.006) |
| SRAM macros (counted edge by edge) | 0.0175 mW (0.0175) | 0.0015 mW (0.0015) | 0 (0) |
| **total** | **2.194 mW (2.219)** | **1.807 mW (1.824)** | **1.410 mW (1.422)** |

Version 3.4.2's ten added flip-flops cost 0.012 mW in every workload. Its clock tree and logic draw less,
0.024 to 0.037 mW, in a layout with 2.40 m of wire where version 3.4.1's has 2.46 m, so the total falls by about 1%.

Both layouts have 6% more standard cells than v3.4's. Each 50 MHz workload costs about 1.99 times its 25 MHz figure, since
nearly all of the power is internal and switching power, which scale with the clock; leakage is about 0.01 mW in every
workload. The Ethernet frame costs the most although its clock is slower, most of the extra in flip-flops, latches
and logic. The first routed release, v1.1, measured the same way, used **3.25 mW** sending UART, **2.86 mW** capturing and
**2.33 mW** stopped.

## 1. Where the power went

A 115,200 baud UART changes a pin every 217 clocks. We ran three workloads on the post-CTS gate-level netlist of v1.1 as first written and fed the switching activity from simulation to OpenSTA's `report_power`
(`scripts/power-workload.sh`):

| v1.1 before D-29 | uart_tx (sending) | logic analyser (capturing) | idle (stopped) |
| --- | ---: | ---: | ---: |
| flip-flops (internal) | 5.07 mW | 5.04 mW | 5.02 mW |
| clock tree | 1.67 mW | 1.67 mW | 1.67 mW |
| SRAM macros | 1.30 mW | 1.30 mW | 1.30 mW |
| logic | 0.57 mW | 0.44 mW | 0.00 mW |
| **total** | **8.61 mW** | **8.45 mW** | **7.99 mW** |

A stopped chip burned 93% of the power of a busy one. Logic, the part that does the
work, was under 7%. Three causes, none of them about the work:

1. **Every flip-flop sees every clock edge.** 3,799 flops at about 1.3 µW each,
   whether or not they change. Most of them are written rarely. A context's FIFO entry
   is written at most once per 4 ticks, a mailbox word once per host transfer, and an
   architectural register only by its own context's commits. The synthesised "hold"
   path is a multiplexer that writes the old value back every cycle.
2. **Both SRAMs read every cycle.** The macro's liberty charges 26.0 pJ per read edge,
   which is 0.65 mW per macro at 25 MHz, and 0 for a cycle with `A_MEN`, `A_REN` and
   `A_WEN` all low. The program store read on all four barrel slots, even for contexts
   that were idle or halted. The tape read every cycle, even with no LDT in flight.
3. **Hold buffers.** 4,514 delay cells (106k µm²) protected register self-loops against
   a jitter margin that does not apply to hold checks (D-28 below). They are mostly an
   area and congestion problem, not a power problem.

## 2. What changed

### D-29a: clock-gated register banks (`src/esc_greg.v`)

`esc_greg` is a register bank with an enable. In the layout the enable stops the bank's
clock, through the textbook latch-based gate: a latch transparent while `clk` is low
holds `en` through the high phase, so `gclk = clk & en_latched` cannot glitch. The
PDK's own clock-gate cells are on its LibreLane exclusion lists, so the gate is built
from two allowed cells, instantiated by name (`sg13cmos5l_dllrq_1`,
`sg13cmos5l_and2_1`) so that synthesis cannot restructure the clock path.

The banks are the registers written least often: r0–r3, sh, tmr, lee, ish, the
first-failure record, the FIFO entries and the mailbox words. Version 1.1 had 68 gates over about 2,600 flip-flops, and
versions 3.2 to 3.4.2 have 128 (`scripts/clock_gating.py` counts them in a netlist). Each enable is
exactly the condition under which the old always block assigned the bank, with the same
priority (reset, then start, then that edge's effects), so the change is invisible
architecturally:

- **Proved equivalent and glitch-free.** `formal/esc_greg.sby` proves for all time, by
  k-induction with an unconstrained clock (`multiclock on`), that the gated bank equals
  an enable flip-flop at every instant (G1). It also proves that the gated clock is
  never high while `clk` is low (G2) and rises only at a rising edge of `clk` (G3). A
  naive `clk & en` gate fails G3 at step 1, so the proof has teeth.
- **Every other proof and model is unchanged.** Under `FORMAL` the banks elaborate as
  plain enable flops (the single-clock proofs P2, H1–H4 run on the same logic), and
  `ESC_NO_CG` turns every bank back into enable flops for the whole chip.
- **Simulation.** The lockstep co-simulation, the unit, host and chip-level suites, and the gate-level workload
  simulations all pass with the gates in.

### D-40: latch banks (`esc_lreg` in `src/esc_greg.v`)

In most of those banks (2,656 bits today) the storage is a latch (`sg13cmos5l_dlhrq_1`, 27.2 µm²)
instead of a flip-flop (49.0 µm²). It is transparent while its gated clock is high and
copies the value written at the last edge from one flip-flop register per write port,
shared by the four contexts. The gate already stopped these banks' clocks, so the change
buys area, 13% of the design, not power. `formal/esc_lreg.sby` proves the latch bank equal
to an enable flip-flop under its input contract, and the core proof shows every bank
meets it (docs/04-VERIFICATION.md).

### D-29b: SRAMs read only on demand

- **Program store.** It is read only for a slot whose context is RUNNING (`imem_re =
  f_valid` in `esc_core.v`). A slot that is not running is never committed, so its
  instruction is never needed. A one-context program leaves the macro idle three
  cycles in four, and a halted chip leaves it idle.
- **Tape.** It is read only for an LDT commit (writes are unchanged), and from v1.4 for the line unit's own accesses.
- **Host.** Either macro reads for the host only during READ_IMEM / READ_TAPE (`mem_re`
  in `escapement_host.v`; the first word is sampled a full SPI byte after its address
  is set).

The wrapper (`escapement_sram.v`) deasserts `A_MEN` on a cycle with no access. Read data
holds, as the timing contract always said it does between reads.

### D-28: hold margin, not power, but it pays for the gates

LibreLane's base SDC applies the 0.25 ns clock uncertainty to setup and hold. On the
v1.0 post-CTS database (`scripts/hold_sweep.tcl`), 3,554 endpoints were within the
resizer's 0.1 ns margin at the fast corner, and that population became the 4,044 hold
buffers. Almost all of them sit in a narrow band of slack. With 0.05 ns of hold
uncertainty, 82 remain. `src/escapement.sdc` splits the two (0.25 ns setup, 0.05 ns
hold) and documents why: a hold check launches and captures on the same edge, so jitter
cancels, skew is propagated with CRPR, and on-chip variation is the 5% derate, which
stays.

## 3. Results

Post-CTS, typical corner, 25 MHz. The workload columns use switching activity from
gate-level simulation of the same netlist. "Static" is OpenSTA's default activity
estimate, which LibreLane prints in its power report.

| design | cells after CTS | utilisation after CTS | hold buffers | static | uart_tx | logic analyser | idle |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| v1.1 before | 32,299 | 66.1% | 4,514 | 7.55 mW | 8.61 mW | 8.45 mW | 7.99 mW |
| + D-28 only | 27,025 | 57.5% | 197 | 7.21 mW | n/m | n/m | n/m |
| + D-29a, tape gating | 23,326 | 54.7% | 486 | 2.77 mW | 3.56 mW | 3.42 mW | 2.89 mW |
| + D-29b fetch/host gating (v1.1) | 23,484 | 54.7% | 383 | 2.44 mW | 2.92 mW | 2.58 mW | 2.23 mW |
| v1.2: pin bank B (D-31), hold margin 0.2 ns | 25,399 | 58.3% | 1,515 | 2.48 mW | 3.01 mW | 2.67 mW | 2.30 mW |
| v1.3: streaming capture (D-32) | 25,383 | 58.9% | 1,614 | 2.57 mW | 3.11 mW | 2.77 mW | 2.39 mW |
| v1.4: line unit (D-33), latch banks (D-40, D-41) | 27,461 | 57.4% | 1,453 | 2.64 mW | 3.13 mW | 2.82 mW | 2.48 mW |
| v1.5: tests a cycle early (D-43) | 27,726 | 57.6% | 1,523 | 2.68 mW | 3.18 mW | 2.87 mW | 2.53 mW |
| **v1.6: decode and operands a stage earlier, 50 MHz layout** | **30,752** | **63.3%** | **2,148** | 3.09 mW | **3.60 mW** | **3.29 mW** | **2.93 mW** |
| change, before → v1.6 | −5% | | −52% | −59% | **−58%** | **−61%** | **−63%** |
| version 3 (8 × 4) | 32,676 | 56.2% | 257 | 3.58 mW | 4.42 mW | 3.97 mW | 3.38 mW |
| version 3.1: span, reset synchroniser, electrical rules | 34,511 | 57.4% | 246 | 3.43 mW | 4.42 mW | 3.95 mW | 3.36 mW |
| **version 3.2: registers clocked only when written, waiting contexts parked (D-73 to D-77)** | **35,631** | **59.4%** | **383** | **1.32 mW** | **1.85 mW** | **1.54 mW** | **1.27 mW** |

n/m = not measured. Versions 1.2 to 1.6 each added a few per cent for the logic they brought. The largest step, 13 to 16% in
version 1.6, is the price of the shorter cycle: 213 more flip-flops that see every clock edge, mostly decoded instructions
and queue heads kept in registers. Version 3 added clocked storage for its new units, and version 3.2 put that behind gates
([below](#4-version-32-clock-only-what-is-written)). Between two layouts of the same RTL the busy workloads move by about 2%.

SRAM reads in the 8,000-cycle windows, both macros together, counted edge by edge
(`scripts/sram_energy.py`):

| | uart_tx | logic analyser | idle |
| --- | ---: | ---: | ---: |
| before | 16,000 reads (1.30 mW) | 15,986 reads + 14 writes (1.30 mW) | 16,000 reads (1.30 mW) |
| final | 2,000 reads (0.16 mW) | 14 writes (1.5 µW) | none (0) |

The logic analyser's firmware is four instructions: arm the
capture unit, then `HALT`. From then on the hardware records every edge into the tape
with no instruction fetch at all. In the old design both memories still read 16,000
words to do nothing.

## 4. Version 3.2: clock only what is written

By version 3.1 the chip had grown to 5,398 storage cells, and 1,738 of its flip-flops still saw
every clock edge. In a stopped chip they and their clock leaves cost 2.74 mW of the 3.36, and
the clock trunk another 0.41. Grouped by what they hold, the free-running registers were the
contexts' state (1.08 mW), the host interface (0.30), the pipeline (0.29), the bus monitor
(0.25), the capture unit (0.24), the pins and their synchronisers (0.23) and smaller groups.
Each flip-flop cost about 1.3 µW plus 0.26 µW of leaf clock, whether it changed or not. A
waiting context added 0.30 mW more, because it fetched its `WAIT` from the program store again
in every one of its slots.

Four workloads beyond the standard three show the cost of waiting directly. In `run_halted` the
chip runs with its one context halted, so nothing is fetched. In `wait1` one context sits in a
long `WAIT`; in `wait4` four contexts do; in `fifo4` four contexts are blocked on full FIFOs:

| mW, 25 MHz, estimated wiring | idle | run_halted | wait1 | wait4 | fifo4 | uart_tx | logic analyser |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| version 3.1 | 3.36 | 3.92 | 4.30 | 5.23 | 5.36 | 4.42 | 3.96 |
| after D-73 and D-74 | 2.66 | 2.92 | 2.99 | 3.35 | 3.51 | 3.06 | 2.94 |
| version 3.2 (with D-75 to D-77) | 1.27 | 1.52 | 1.71 | 2.42 | 2.90 | 1.85 | 1.54 |
| change from 3.1 | −62% | −61% | −60% | −54% | −46% | −58% | −61% |

The middle row shows the two halves of the work. The park removes the program-store reads of a waiting context
(wait4: 8,000 reads in the window, 1.21 mW, to none), and gating the rarely written banks takes another 0.6 to 1.0 mW off
every workload. Gating the per-context and pipeline banks then halves what was left.
In `uart_tx` the store is now read 116 times in the window instead of 2,000, because the
program spends most of its time parked in a `WAIT`.

What a stopped version 3.2 still spends is mostly what must run: the pins and their synchronisers, nine flip-flops per
context, the host link, the clock trunk and the clock gates themselves.

The gated banks cost power only when their work happens, which is why the savings shrink
as the chip gets busier. With four FIFOs full, each context's FIFO bank clocks at every edge, because the
head's due and late tests run on each one. So `fifo4`, the busiest workload, saves
the least (46%), and an idle or lightly loaded chip saves the most (about 60%).

## 5. Version 4.0: the registers that still ran

Version 3.4.2 left 412 flip-flops on the free clock, and the understudy added 66. Clocking most of them only when they change leaves 182
([D-92](06-DECISIONS.md#version-40-the-understudy-and-an-answer-on-another-devices-clock)). With the method of section 3 (the post-CTS database, 25 MHz, activity
from gate-level simulation) the power is:

| | idle | uart_tx |
| --- | ---: | ---: |
| version 3.4.2 | 1.268 mW | 1.845 mW |
| with the understudy, before the gates | 1.391 mW | 1.985 mW |
| **with the gates** | **0.925 mW** | **1.560 mW** |
| change from 3.4.2 | −27% | −15% |

The registers' own power falls most, from 0.720 to 0.428 mW in a stopped chip. The gates replace enable multiplexers, so the cell area
after clock-tree synthesis stays where it was (548,054 µm² against 548,923).

A register can be left stale only if nobody reads it meanwhile. The understudy's registers stop while an image has none, the
commit's record between commits, and the half-tick samples while the line unit has no owner. The line unit reads those samples
only with a configuration in force, which is always two edges or more after it took the unit (`fresh_h` in `src/esc_line.v`).

## 6. How to read the timing report with clock gates

The worst setup path ends at a clock-gate latch, with slack measured to the latch's
opening edge (the falling edge, 20 ns) and up to 19.9 ns of borrowing available. The
true limit is the closing edge, and borrowing is harmless for a clock gate: while `clk`
is low the AND output is low whatever the latch passes. A low headline "setup slack" is
this reporting convention, not a slow path.

## 7. Limits of these numbers

- One corner (typical), no IR-drop interaction; placement-estimated parasitics, except
  for the signed-off figures at the top, which use the parasitics extracted from their routes.
- Zero-delay gate-level simulation counts no glitch power, which slightly flatters
  logic for every row alike. Logic is a small share in every row.
- SRAM power is whatever the vendor liberty says: state-dependent internal power on
  `A_CLK` (26.0 pJ read, 33.4 pJ write, 0 when unselected). We did not characterise
  the macro.
- **OpenSTA misprices correlated macro pins.** It evaluates `when : "A_MEN & !A_WEN &
  A_REN"` from per-pin probabilities multiplied as if independent. After D-29b, A_MEN
  and A_REN come from the same read-enable, so a 25% read duty is priced at 6.25%:
  43 µW instead of 162.5 µW for uart_tx. `scripts/sram_energy.py` counts every rising
  A_CLK of each macro from the VCD with its (MEN, WEN, REN) state and uses the liberty's
  energy for that state. It matches OpenSTA exactly (1,300.4 µW) where the pins are
  uncorrelated (the old design), and replaces OpenSTA's Macro row in the table above.
- Workload windows are 8,000 cycles (320 µs) after start (16,000 cycles at 50 MHz, the
  same 320 µs; 2,500 cycles, one frame, for `eth_tx`). They are representative of
  steady state for these programs, not of every program.

## 8. Reproduce

```sh
scripts/local-harden.sh --tag NAME [--to OpenROAD.ResizerTimingPostCTS]
scripts/power-workload.sh runs/NAME            # static + 3 workloads -> runs/NAME/power/
openroad hold_sweep.tcl                        # env vars in its header
sby -f formal/esc_greg.sby                     # G1-G3
sby -f formal/esc_gate.sby                     # the gated banks of version 4.0
```
