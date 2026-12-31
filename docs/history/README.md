# Earlier versions

Escapement grew from version 1.0 in October 2026 to 3.4.2 on 24 December, and each release was hardened, proved and
tested again as a whole. Versions 1.0 to 3.3 are here, with [their decisions](DECISIONS.md). For version 4.0 and the
releases just before it, see [the architecture](../01-ARCHITECTURE.md) and [the current
decisions](../06-DECISIONS.md), which also tell [how it started](../06-DECISIONS.md#how-it-started).

## What each version added

| Version | Date | Added |
| --- | --- | --- |
| 1.0 | 11 October | Four contexts, events with absolute deadlines, admission. Not released |
| 1.1 | 17 October | The tape, the capture unit and the execution digest; clock-gated register banks |
| 1.2 | 19 October | Bank B: the five idle pin pairs become protocol pins. Not released |
| 1.3 | 20 October | Capture streams to the host during a run |
| 1.4 | 26 October | The line unit, and the low-speed USB keyboard on it; most register banks become latches |
| 1.5 | 1 November | Deadline tests decided a cycle early; rated at 33 MHz |
| 1.6 | 5 November | Decode and operands a stage earlier; rated at 50 MHz. The first version to run on the FPGA bench |
| 1.7, 2 | 12 November | Pair mode, live reload with its non-interference proof, four program pages, proof tripwires; the move to 8 × 4 tiles. Not released |
| 3.0 | 16 November | Manchester and external-clock receive, the half-tick sampler, the bus timing monitor |
| 3.1 | 23 November | Programs that span two pages, a reset synchroniser, every electrical rule met. The first held-out round was written on it |
| 3.2 | 27 November | Registers clocked only when written, waiting contexts parked |
| 3.3 | 30 November | Every instruction proved against the specification; two decode tests of the line unit, found by proving its bit timing, corrected |

What each version changed for a program, rule by rule, is in [Changes to the semantics](SEMANTICS.md), and for a host
in [Host protocol versions 5 to 10](HOST-PROTOCOL.md). [The protocol audit](PROTOCOL-AUDIT.md) of December 2026 is the
record of what the first bus models had missed, and of the faults this had hidden in the programs. [Earlier runs
of the FPGA bench](BENCH.md) lists the runs on hardware since version 1.6.

Every released version keeps its source, its results and its README under its
[tag](https://github.com/parthDOOM/escapement/releases). [How AI was used](../29-AI-USE.md) covers these versions too.

## Layout

| Version | Tiles | Cells | Utilisation | Rated | Slow corner holds to | Programs |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1.1 | 6 × 4 | 23,978 | 55.2% | 25 MHz | | 12 |
| 1.3 | 6 × 4 | 25,931 | 59.7% | 25 MHz | | 24 |
| 1.4 | 6 × 4 | 27,972 | 58.2% | 25 MHz | 28.6 MHz | 30 |
| 1.5 | 6 × 4 | 28,961 | 59.5% | 33 MHz | 38.6 MHz | 31 |
| 1.6 | 6 × 4 | 32,239 | 65.9% | 50 MHz | 50.8 MHz | 48 |
| 3.0 | 8 × 4 | 37,230 | 61.9% | 50 MHz | 53.8 MHz | 71 |
| 3.1 | 8 × 4 | 38,514 | 62.6% | 50 MHz | 60.2 MHz | 82 |
| 3.2 | 8 × 4 | 39,588 | 64.4% | 50 MHz | 58.8 MHz | 90 |
| 3.3 | 8 × 4 | 39,638 | 64.5% | 50 MHz | 58.1 MHz | 90 |
| 4.0, for comparison | 8 × 4 | 42,654 | 66.0% | 50 MHz | 61.8 MHz | 107 |

Every trial layout, adopted or not, is in [`asic/reports/area.csv`](../../asic/reports/area.csv) with its reason. Four
problems shaped the ones above.

**Routing, not area, was always the limit.** Between the cells and the top metal this process has one free horizontal
signal layer. The first layouts did not route until signals were also allowed on Metal1, which cut the global router's
overflow from 5,276 to 76, and which is only safe without decoupling cells: their Metal1 plates shorted signals to
power in about 4,000 places, and only the layout-against-schematic check saw it (D-30).

**Speed came from the RTL.** The limit in version 1.4 was a 32-bit deadline comparison in the same cycle as a pin
update. Versions 1.5 and 1.6 moved the comparisons, the decode and the operand reads a cycle earlier, where their
inputs are already final, and took the slow corner from 28.6 to 50.8 MHz (D-43, D-44).

**A wider die was harder to route at first.** On 8 × 4 tiles the placer spread the logic into the new space and
stretched the line unit's paths across it. Version 2 anchored the unit beside the tape. Version 3's bus monitor broke
that arrangement, and putting both memories in one column at the east edge left the logic a single block, the
floorplan version 4.0 still has (D-51, D-61).

**Version 3.0 was signed off with electrical violations**: 15 pins over the slew limit at the slow corner, one over
its capacitance and 155 fanout flags. The repair tool had underestimated every wire by half and judged slew at the
fast corner. Version 3.1 corrected both and has no slew or capacitance violation at any corner, as every version since
(D-65).

## Power

Estimated from gate-level activity after clock-tree synthesis, at 1.2 V, 25 °C and 25 MHz, with estimated wires ([every
step](POWER.md)). The figures compare versions with each other and are lower than those of a routed layout.

| Version | Sending a UART | Capturing | Stopped |
| --- | ---: | ---: | ---: |
| 1.1 as first written | 8.61 mW | 8.45 mW | 7.99 mW |
| 1.1 as released | 2.92 mW | 2.58 mW | 2.23 mW |
| 1.4 | 3.13 mW | 2.82 mW | 2.48 mW |
| 1.6 | 3.60 mW | 3.29 mW | 2.93 mW |
| 3.0 | 4.42 mW | 3.97 mW | 3.38 mW |
| 3.1 | 4.42 mW | 3.95 mW | 3.36 mW |
| 3.2 | 1.85 mW | 1.54 mW | 1.27 mW |

The first netlist used 93% of its busy power when stopped, because every flip-flop saw every clock edge and both
memories were read in every cycle. Gating the large register banks and reading the memories on demand took two thirds
of it away (D-29). Features then added clocked storage until version 3.2 extended the gates to nearly every register
and let a waiting program hold its instruction instead of fetching it again (D-73 to D-77).

## Bench

The FPGA bench has run since version 1.6. Each folder holds that run's logs and the hashes of what was loaded.

| Run | Version | First seen there |
| --- | --- | --- |
| [8 November](../../fpga/tangprimer25k/results/2026-11-08) | 1.6 | 48 programs within their certificates |
| [15](../../fpga/tangprimer25k/results/2026-11-15), [16](../../fpga/tangprimer25k/results/2026-11-16) and [17 November](../../fpga/tangprimer25k/results/2026-11-17) | 3.0 | 10BASE-T in both directions; SWD into an RP2040 |
| [21](../../fpga/tangprimer25k/results/2026-11-21), [22](../../fpga/tangprimer25k/results/2026-11-22), [24](../../fpga/tangprimer25k/results/2026-11-24) and [25 November](../../fpga/tangprimer25k/results/2026-11-25-heldout) | 3.1 | ping; the USB keyboard; DOOM; the refusals; a learned remote; the held-out programs |
| [26](../../fpga/tangprimer25k/results/2026-11-26) and [28 November](../../fpga/tangprimer25k/results/2026-11-28-sump/README.md) | 3.2 | live capture in PulseView |
| [29 November](../../fpga/tangprimer25k/results/2026-11-29) | 3.3 | 90 programs without a fault |

## What the checks taught us

Each mutation campaign that left survivors showed a hole, and the holes shaped the tests and the harness.

| Version | What had been missed | What was added |
| --- | --- | --- |
| 1.3 | Nothing read the chip between reset and its first start | A test that reads every debug register after reset |
| 1.4 | A simulator that gave unknown values on the process's cells failed every test, so 710 of 711 faults read as caught | Every suite must pass on the unmodified design first |
| 1.5 | Whether a hang was caught depended on the runner's speed | Limits measured in the same run |
| 1.6 | Random stimulus was too thin for rare line unit configurations | Runs that stay in one profile, such as 10BASE-T's |
| 3.1 | A design that read the tape on every cycle passed everything, since only power showed it | A test that watches the enables of both memories |
| 3.2 | Values that take 2³¹ ticks or 65,536 waits to appear | Directed tests that start close to them |

The proofs of version 3.3 found two faults in the line unit that no test had reached: a strobe test that wrapped at a
timer of 4,094, and a transmission that read one tape word too many for a stream of over 8,175 bits (D-79). Version
3.4 fixed two more that proofs had found. A receive that ended within three ticks of a word's last bit lost that word
(D-80), and a refused host write during a run refused only one word of its frame (D-82).

[Every check of version 3.4](../../asic/reports/v3.4-chain.md), run in one sequence, is on record with its result and
its time.

## Shuttle flow

| Versions | Action | Support tools | LibreLane | PDK |
| --- | --- | --- | --- | --- |
| 1.2 to 1.6 | `3412659` | `d66cf17` | 3.1.0.dev3 | `2bbec755` |
| 3.0 | `e7a50f8` | `9d13ff3` | 3.1.0.dev4 | `89d42ee` |
| 3.1 to 3.4 | `e7a50f8` | `0922544` | 3.1.0.dev4 | `89d42ee` |
| 3.4.1, 3.4.2 | `df73a1e` | `bd9a819` | 3.1.0.dev4 | `89d42ee` |
| 4.0 | `cb8b422` | `18d8371` | 3.1.0 | `e73adb4` |

The first row is the flow from before the shuttle's own; `FLOW=pre` in the local scripts still runs it. The move of 3
December was checked on version 3.4: the generated settings were identical, the stricter precheck passed, and CI's
layout on the new pins had the same netlist, bit for bit. Since version 3.0 every layout hardened from scratch in CI
has given the same netlist as the local one.
