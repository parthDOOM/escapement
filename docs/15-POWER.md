# Power

A protocol engine waits far more than it works. A UART at 115,200 baud changes its pin at most once in 217 ticks at 25
MHz, and the program that drives it is idle for most of them. What the chip draws while it waits therefore matters
more than what it draws while it computes, and most of the power work went there.

The figures are estimates for the signed-off layout of version 4.0, at the typical corner, 1.2 V and 25 °C. The
switching activity comes from a gate-level simulation of a real program, and the wires are the ones extracted from the
layout.

[What it draws](#what-it-draws) ·
[What waiting costs](#what-waiting-costs) ·
[What a program can do](#what-a-program-can-do) ·
[What keeps it low](#what-keeps-it-low) ·
[How it is measured](#how-it-is-measured) ·
[Limits](#limits) ·
[Reproduce](#reproduce)

## What it draws

| Workload | 25 MHz | 50 MHz | Version 3.4.2, 25 MHz | Change |
| --- | ---: | ---: | ---: | ---: |
| Sending a UART at 115,200 baud | 1.58 mW | 3.13 mW | 2.19 mW | −28% |
| Capturing a UART into the tape, program halted | 1.24 mW | 2.47 mW | 1.81 mW | −31% |
| Stopped, program loaded | 0.85 mW | 1.70 mW | 1.41 mW | −39% |

Sending a 10BASE-T frame, which needs 40 MHz, takes 3.73 mW, against 4.54 mW for version 3.4.2. It is the highest
total we have estimated. For each cycle it takes 93 pJ, a UART 63, a stopped chip 34, and four programs at once
([below](#what-waiting-costs)) 143. Leakage is 9 µW in every
case, so power follows the clock. The UART takes slightly less than twice as much at 50 MHz, because its bits still
last as long and its program still fetches as often. The changes are computed before rounding.

| At 25 MHz | Sending a UART | Capturing | Stopped |
| --- | ---: | ---: | ---: |
| Flip-flops and latches | 0.575 mW | 0.454 mW | 0.413 mW |
| Clock tree | 0.499 mW | 0.441 mW | 0.435 mW |
| Logic | 0.491 mW | 0.344 mW | 0.006 mW |
| Memories | 0.018 mW | 0.002 mW | < 0.001 mW |
| **Total** | **1.583 mW** | **1.241 mW** | **0.854 mW** |

Leakage is part of each row, and the first row includes the latches of the clock gates. In the capture the program has
halted, but the chip still runs: the time counter counts, and the capture unit compares the pins in every cycle.

## What waiting costs

| Running at 25 MHz | Power |
| --- | ---: |
| One context in a `WAITP` that nothing ends | 1.53 mW |
| Four contexts in it | 2.14 mW |
| A UART | 1.58 mW |
| The same UART with an [understudy](32-UNDERSTUDY.md) | 2.11 mW |
| Two UARTs, a string of 60 LEDs and DMX512, one in each context | 3.57 mW |

A single context that waits costs 0.67 mW more than a stopped chip, because the pipeline and the time counter then
run, and each further one 0.20 mW. The UART adds only 0.06 mW to that wait, 1.583 mW against 1.528. An understudy
costs a third more, since it is a second context that runs the whole program.

Nothing is read from the memories while a context waits. Its instruction would be the same every time, so the core
keeps the word and tries it again from there. The UART reads the program store 116 times in 8,000 cycles, where
fetching in every slot would take 2,000. In the last row the four programs read it 2,124 times, which is 0.32 mW, 9%
of the total.

## What a program can do

- **Run at the lowest clock that fits.** Power follows the clock, about 0.063 mW for each MHz while a UART is sent.
  Most of the library's programs can be [certified for a slower one](33-CERTIFICATES.md#every-clock-from-4-to-50-mhz).
- **Halt instead of waiting.** A context that is off or has halted commits nothing, and one that waits costs 0.20 mW
  or more.
- **Let a unit watch the pins.** Recording a line with the capture unit and no program takes 1.24 mW, less than one
  context that polls and records nothing (1.53 mW).

## What keeps it low

**Registers are clocked only when they change.** The chip has 146 clock gates, and 5,275 of its 5,460 storage cells
are behind one. A register in this process costs about 1.3 µW at 25 MHz for being clocked, whether its value changes
or not, so an enable that merely writes the old value back saves nothing. Of the 185 flip-flops that still see every
edge, 52 hold the 13 pins: the falling-edge sample, the two synchroniser stages and the monitor's value of the cycle
before. The two later stages of the falling-edge sample are clocked only while the line unit has an owner. Another 12
watch the [tripwires](04-VERIFICATION.md#proof-tripwires), and the rest are control bits of the pipeline, the slot
counter, live reload and the host link. With the latch in each of the 146 gates, 331 cells are clocked in every cycle,
and they are the 0.41 mW that a stopped chip spends in its storage.

The gates are built from a latch and an AND of the standard-cell library, since the process's own gate cells are on
its flow's exclusion list. That the gated clock has no short pulse, and that a gated register equals one with an
enable, is [proved](04-VERIFICATION.md#values-decided-early-clocks-held-still) with the clock left free. Three banks
may hold an old value while nothing reads them, such as the registers of an understudy that the image does not have,
and the proof covers that too.

**Memories are read only for a word that is used**: the program store for a running context that is not waiting, the
tape for a load, a store, the line unit, the capture unit or the host. An unselected SRAM takes no switching power. A
read costs 48 pJ in the program store, which has 1,024 words, and 26 pJ in the tape, which has 256.

**Small clock buffers.** At 25 MHz the clock tree takes as much power in a stopped chip as all the registers together.
The part before the gates never stops, so the size of its buffers sets the floor. Without the largest buffer sizes a
stopped chip went from 0.89 to 0.69 mW on one placement ([physical design](03-PHYSICAL-DESIGN.md)). Both are estimates
made after the clock tree, before routing, so they compare with each other and not with the 0.85 mW of the finished
layout.

Half of the storage cells are latches. They were chosen for area, 27 µm² against 49, and make little difference here,
because their clocks were gated already.

[Earlier versions](history/POWER.md) has the way from 8.61 mW, on the first netlist, step by step.

## How it is measured

`scripts/power-workload.sh` runs a workload of [`test/power.py`](../test/power.py) on the netlist and records every
net for 8,000 cycles, 320 µs at 25 MHz. At 50 MHz it takes 16,000 cycles, the same time, and for the Ethernet frame
2,500. OpenSTA then computes the power from that activity, the cells' Liberty data and the extracted wires.

**The memories are counted separately.** Liberty gives an SRAM's energy for each combination of its enables, and
OpenSTA multiplies the pins' probabilities as if they were independent. Here they are not: a read raises `A_MEN` and
`A_REN` together. A read in a quarter of the cycles was priced as one in a sixteenth. `scripts/sram_energy.py` counts
each clock edge of each memory with the enables it had, and its result replaces OpenSTA's switching power for them.
The two memories leak 0.5 µW by the same file. The workload script runs it and writes the result to
`power/WORKLOAD.sram`, beside OpenSTA's `WORKLOAD.rpt`. On the first netlist, where both memories read in every cycle,
the two methods agree to the last digit.

## Limits

- These are estimates of one corner, 1.2 V and 25 °C, computed from the layout and not measured. Switching energy
  grows with the square of the voltage, so at 1.32 V it is about a fifth higher, and leakage grows with temperature.
- The simulation has no delays, so glitches in the logic are not counted, and the logic's share is somewhat too low.
- The memories' energy is what the vendor's Liberty file says.
- The pads are not included. The block ends at its pins, and what the pads and the wires on a board take depends on
  the shuttle and the load.
- The workloads are steady states, and each window is 62.5 to 320 µs long. The host link is quiet in all of them, so
  neither its traffic nor a live reload is included.

## Reproduce

```sh
scripts/power-workload.sh runs/NAME final                     # the first table at 25 MHz
CLK_NS=20 POWER_PERIOD=20 POWER_CYCLES=16000 scripts/power-workload.sh runs/NAME final                 # 50 MHz
CLK_NS=25 POWER_PERIOD=25 POWER_CYCLES=2500 scripts/power-workload.sh runs/NAME final eth_tx          # 10BASE-T
scripts/power-workload.sh runs/NAME final wait1 wait4 uart_pair four                                 # waiting
python3 scripts/clock_gating.py runs/NAME/final/nl/tt_um_escapement.nl.v                              # what is gated
```
