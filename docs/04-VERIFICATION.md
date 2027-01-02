# Verification

A protocol on this chip can fail because the machine was specified wrongly, because the layout is not that machine, or
because the program is wrong. The checks below are aimed at the first two. [Certificates](33-CERTIFICATES.md) and
[protocol tests](31-PROTOCOLS.md#how-they-are-tested) are aimed at the third.

```mermaid
flowchart LR
    S[Specification] -->|"lockstep, proofs"| R[RTL]
    R -->|equivalence proof| N[Routed netlist]
    N -->|"read back, compared,<br/>proved again"| G[GDS]
    R -->|equivalence proof| F[FPGA netlist] --> B[Bench]
    L["Look-alike runs,<br/>reading"] --> S
```

Each labelled arrow is a check on this page. A specification that is wrong passes every arrow after it, so it has
checks of its own. The checks are tested as well: faults are planted in the RTL for the proofs and the test suites, in
the programs for `escert`, and in the GDS for the read-back.

[Results](#results) ·
[Lockstep](#two-implementations-of-one-specification) ·
[Proofs](#formal-proofs) ·
[Equivalence](#rtl-to-netlist-equivalence) ·
[Microscope](#non-interference-under-a-microscope) ·
[Mutation](#mutation-testing) ·
[Test suites](#test-suites) ·
[Faults found](#faults-found-in-the-chip) ·
[Limits](#limits) ·
[Rerunning](#rerunning)

## Results

Version 4.0. Runs under `escapement-lab` are ours too: it is a second public repository, with the same design, for
jobs too long to repeat on every push.

| Check | Result | Command |
| --- | --- | --- |
| [Formal proofs](#formal-proofs) | 176 tasks pass. 261 planted bugs each make their proof fail, 148 with a counterexample from reset and 113 in the induction step ([run](https://github.com/parthDOOM/escapement/actions/runs/53103291355)) | `make formal formal-v2 formal-teeth` |
| [Lockstep](#two-implementations-of-one-specification) | RTL and simulator agree on every commit and pin of 198 random programs, 100 aimed at corners, the directed cases, and the library's 182 cases with their bus models ([run](https://github.com/parthDOOM/escapement/actions/runs/52443035417)) | `make cosim-parallel` |
| [Netlist against RTL](#rtl-to-netlist-equivalence) | Sequentially equivalent, 337 bits compared ([run](https://github.com/parthDOOM/escapement/actions/runs/52443035620)) | `make equiv` |
| [GDS read back](#the-netlist-read-back-from-the-gds) | The sign-off netlist's 138,034 cells (42,654 standard cells, 95,378 fillers and the two SRAMs), 136,379 pins and 42,365 nets, and sequentially equivalent to the RTL. A deleted via, a short and a short to power are each caught | `make gds-equiv` |
| [RTL mutation](#mutation-testing) | 1,146 planted faults: 1,059 caught, 26 proved equivalent, 61 excluded with an argument, 57 of those with a proof ([run](https://github.com/parthDOOM/escapement/actions/runs/52325176776)) | `make mutation` |
| Chip tests | Through the pins, 12 of 12 pass on the RTL and 11 of 11 on the netlist, without delays and with them at three corners. The other one checks that a stopped chip reads its memories only for the host, by watching their enable pins inside the RTL. 9 firmware tests pass on the RTL and the netlist | `make test gl-test pin-test gl-pin-test` |
| [Certificates](33-CERTIFICATES.md) | 107 of 107 programs. No lead measured on the RTL is below its bound | `make cert proof-table` |
| [Timing bugs in firmware](33-CERTIFICATES.md#how-far-to-trust-it) | 1,023 planted. `escert` found a run that faults for 233, could not settle 33, and certified 757 as still on time. No search made one of those fault | `make fw-mutants` |
| [Outside decoders](31-PROTOCOLS.md#outside-decoders) | All 89 checks agree with the chip and reject a damaged recording. They cover 86 of the 107 programs: 81 of the 91 outside the second held-out round and 5 of its 16 | `make judges sw-test` |
| [Slower pins](31-PROTOCOLS.md#slower-pins) | 180 of 182 cases pass with every pin three ticks late each way; the USB keyboard passes with two, and an SSI encoder at the limit of its clock allows none | `make pad-audit` |
| [Timed contracts](28-CONTRACTS.md) | All 1,614 runs of the contract suites pass on the RTL, on the netlist, and at three corners ([run](https://github.com/parthDOOM/escapement-lab/actions/runs/51947910487)) | `make contracts contract-rtl` |
| [Translated chips](34-CHIPS-FROM-VERILOG.md#how-it-is-checked) | Four programs made from other people's Verilog equal their originals on the RTL in 102,000 steps and 2,744 alignments of the clocks. Of 348 originals changed in one cell, 316 differ on the pins, as their netlists do | `make chips-test` |
| [A link of our own](35-PALLET.md#how-it-is-checked) | Two complete chips on one wire: through 1,500 single stops and 13,607 stops with restarts, every word as worked out and no beat off its tick. Without understudies, 200 of 200 stops ended it | `python test/pallet/run.py` |
| Software tests | 3,710 pass, none skipped ([run](https://github.com/parthDOOM/escapement/actions/runs/53130163723)) | `make sw-test` |

## Two implementations of one specification

[11-SEMANTICS](11-SEMANTICS.md) defines the machine cycle by cycle. The simulator (`sw/esciss`) and the RTL (`src/`)
implement it separately and share only the instruction encodings in `isa/isa.yaml`. The two were drafted in separate
AI sessions that could not read each other's code, under the authors' supervision and review. The decoders are
separate too, because one generated for both would make both agree on its bugs. Questions that came up while writing
each are recorded with their answers in [`SPEC_QUESTIONS.md`](../sw/esciss/SPEC_QUESTIONS.md) and
[`ESC_CORE_SPEC_QUESTIONS.md`](../src/ESC_CORE_SPEC_QUESTIONS.md).

The lockstep harness runs both and compares every commit (context, address, instruction, outcome, registers and flags)
and every pin and output enable on every tick. At the end of a run it also compares the debug state, the digest, the
capture state and all 256 tape words. A third reading of the specification, the [instruction
checker](#what-each-instruction-does), watches each commit at the same time.

| Programs | Run | Compared |
| --- | ---: | ---: |
| Random, from a constrained generator | 198 | 18,698 commits |
| Random, aimed at corners of the specification | 100 | 204,609 commits |
| Library cases with bus models and host traffic | 85, and 97 of the second held-out round | every commit and pin |
| Line unit alone, against its model | 20 | every output on 4.0 million edges |
| Bus monitor alone, against its model | 1 | every output on 200,000 cycles |

The random programs mix every kind of instruction with subroutines, mailbox traffic and deliberate faults, on both pin
banks. Separate generators cover the line unit used by several contexts at once, bus monitor rules, live reload,
programs that span two pages, and pairs with an understudy. A sign-off run with fresh seeds added 1,197 random and 600
corner programs, 1.5 million commits, without a difference, in four jobs
([1](https://github.com/parthDOOM/escapement-lab/actions/runs/51812779508/job/160181432331),
[2](https://github.com/parthDOOM/escapement-lab/actions/runs/51812779508/job/160181432293),
[3](https://github.com/parthDOOM/escapement-lab/actions/runs/51812779508/job/160181432281),
[4](https://github.com/parthDOOM/escapement-lab/actions/runs/51812779508/job/160181432294)). All but the round 2 cases
run a second time with the process's own clock gate and latch cells in place of their behavioural models, as the chip
is built.

### Runs of one chip that must look alike

Two models written from one document agree on its mistakes, and so do proofs written from it. One kind of test needs
no reference. It runs the same chip twice under conditions that must not matter, and compares the runs
([`metagen.py`](../test/cosim/metagen.py)):

| Test | The two runs |
| --- | --- |
| idle | A program that waits 2,000 ticks for its host, and the same one after up to 2³² ticks more, which pass by moving the tick counter on while it waits |
| restart | A program started with the chip, and the same one loaded after another that halted, faulted or was stopped |
| ended | A program after nothing, and after others whose packets, receives, captures and monitor rules have ended or been cancelled |

We wrote these after a review had found faults in the specification itself, and they found more of the same kind
([below](#faults-found-in-the-chip)). They see what their generator writes, which is one context at a time.

## Formal proofs

The properties sit in the RTL and in reference models under [`formal/`](../formal), and SymbiYosys proves them. The
program memory is a free input, so a proof holds for any firmware, and the tick counter may start at any value, so its
wrap is covered. Pins, host commands and mailbox traffic are free as well, and so is the configuration: pairs, spans
and understudies included. Two things are assumed of the environment: a reset at the first step, and that the
configuration does not change during a run, which is proved on the host interface (S1).

Most properties are **unbounded**: they hold in every reachable state after any number of cycles. PDR searches for an
invariant that implies the property. *k*-induction shows that *k* good steps always lead to another. Where neither
closes on the whole core, the proof is split so that each part assumes only what another part proves. Every assertion
of the core is also checked from a real reset for the first 20 cycles, which catches a property that is true of states
the chip never reaches and says nothing about the ones it does. (The tape path is checked for 18 cycles and the digest
for 12, where the solver's cost doubles with each step.)

### Never late

| | Property | Method |
| --- | --- | --- |
| **P2** | **No queue head is ever past its deadline** | *k*-induction on one context, with P6 and P8 proved on the core |
| P6 | An admitted event is ahead of its commit tick and of the event at the queue's tail | PDR |
| P8 | Every push satisfies what P2 assumes. A commit comes only from a running context, never at a start, a stop or its own fault. HALT completes only on an empty queue | PDR |
| H1, H2 | Queued deadlines are within half the counter's range ahead of now, and increase from head to tail | *k*-induction |
| P4 | A queue holds at most four events | PDR |
| P7 | A commit belongs to the context whose slot it is | PDR |
| R1 | When a DRIVE retires, its pins take its values and enables at that edge, unless the line unit claims the pin or its context ends there | *k*-induction |
| R2 | A line unit entry retires only from the unit's owner, so its packet starts at the deadline | PDR |

P2 is about one context fed only admitted events, and the core proof shows that this is what each context is fed. The
division has to be drawn with care, because a late head is itself a fault, and the clause "no fault at a commit" would
contain P2. The core therefore proves that no *other* fault meets a commit, and P2 completes the clause. Lateness
depends on state alone, never on the inputs of the same cycle, so the exception cannot hide a late head.

### Pins and ownership

| | Property | Method |
| --- | --- | --- |
| P1 | An open-drain pin is never driven high | PDR |
| P3 | A pin that no context owns is never driven | PDR |
| P5 | A faulted context drives none of its pins | PDR |
| H3, H4 | Only a running context has queued events, and a queued DRIVE names only pins it owns | *k*-induction and PDR |
| FF | The first-fault record holds the first fault and nothing else, including when two faults, or a fault and a stop, meet at one edge | *k*-induction |
| S5 | A restarted context drives no pin, and leaves no line unit, monitor or capture behind | PDR |
| PN1–PN8 | The pin registers, ownership, synchronisers and the choice of driver equal a model of the specification in every state | *k*-induction |

### What each instruction does

[`esc_isa_check.v`](../formal/esc_isa_check.v) restates section 7 of the specification one instruction at a time. In
the cycle of a commit it computes, in its own logic, every field the instruction may change: registers, flags, the
timer and the flag that it has passed, loop counter, address, outcome, fault record, queue entries and telemetry. In
the next cycle it compares each with the core, and a field the instruction does not list must be unchanged. It was
drafted from the specification in an AI session that had not read the core's execute logic, under the authors'
supervision and review. Illegal words of every opcode must fault, and so must a jump outside the context's pages.

Fifteen of the 53 instructions hand work to something outside the context: pins, mailboxes, tape, capture unit, line
unit or monitor. For those the checker covers what is handed over and what comes back, and the unit's own proofs below
cover the rest. A separate proof shows that the word executed is the one in the program store at the context's page
and address, even while the host is writing other words.

The induction assumes the core's other properties, each proved by its own task, so a bug that breaks one of those is
caught there. The checker's 60 assertions are proved in nine parts, with the hand-overs and the retry of waiting
instructions in two more, and a test checks that every assertion is in exactly one. 253 cover statements reach the
cases that matter, among them each instruction with each outcome and every fault subcode, so none of it holds for want
of a case.

The checker also runs in simulation, on every commit of every lockstep program, where a misreading of its own would
show as a disagreement with the simulator. Writing it found one: the specification listed no flags for `GETM`, which
sets Z in the RTL and the simulator alike.

### Values decided early, clocks held still

| | Property | Method |
| --- | --- | --- |
| D1–D3 | The retire and late flags of each queue head, and the next head, equal their definitions in the cycle that uses them | *k*-induction |
| B0–B9 | So do the slot counter, the deadline tests, the decoded instruction and its operands | *k*-induction |
| CG | Every clock-gated bank of the core equals a copy clocked at every edge, or, for three banks that may go stale unread, equals it whenever something reads them | *k*-induction |
| G1–G3 | The clock gate gives a clean clock, and a gated bank equals flip-flops with an enable | *k*-induction, clock free |
| G4, G5 | A latch bank equals flip-flops with an enable, because its input is always a value registered at the write edge | *k*-induction and PDR |

At 50 MHz a 32-bit comparison and its consequence do not fit in one cycle, so the chip makes the comparison a cycle
ahead and registers the answer. The proof is short: a commit follows at least three edges of an uninterrupted run, and
over those the registers are a delayed copy of their definitions. Every other proof can then read the design as if the
early registers were not there.

A clock gate that misses one term of its enable leaves a stale value that no functional property need notice, so each
gated bank has an ungated twin in the proof. The logic proofs treat latches as flip-flops, and G4 and G5 are what
allows that. A plain `clk & en` gate fails G3 at the first step, and a latch fed straight from the write data fails
G4.

### The line unit

| | Property | Method |
| --- | --- | --- |
| L1, L2 | The unit drives only pins its owner owns and is idle without an owner; its registered outputs equal their definitions at the boundary | PDR; *k*-induction |
| L4, E4 | The entry that starts a packet is the one its `SEND` queued, also after a cancelled packet | *k*-induction |
| T1 | Every bit and cell boundary of a transmission falls on the tick the specification gives, fractional periods included | *k*-induction |
| T2 | At each boundary the pins take the level the specification gives: prefix, header, data, CRC, stuffing, NRZI, cells and end of packet. Between boundaries nothing is written | *k*-induction |
| T3 | When a receive starts, when it samples, and what bit it reads | *k*-induction |
| T4 | Destuffing, stuffing violations and the hunt for the sync pattern | *k*-induction |
| T5 | Which bits are stored, the count, and every tape write, by cycle, address and word | *k*-induction |
| T6 | The receive CRC, the end of the receive and its cause | *k*-induction |
| T7–T9 | The CONFIG and CRC jobs: reads, faults, configuration in force, pins, result and status | *k*-induction |

T1 to T9 compare the unit with [reference models](../formal) drafted from the specification in AI sessions, under the
authors' supervision and review. The session for T4 to T6 had not read the RTL. The one for T7 to T9 had read the unit
the day before, for the others, and the model's header says so. The proofs assume the rules the core keeps when it
drives the unit, such as one request at an edge and only from the owner, and the core proves those rules without
assuming anything about the unit.

### Capture unit, tape and digest

| | Property | Method |
| --- | --- | --- |
| C1–C4 | The capture unit writes only inside its region, stages at most two records, records only during a run, and never overwrites a record the host has not acknowledged | PDR |
| C5, C7–C12 | What each record holds, when it is made and written, and how the region ends, wraps or overflows, equal a model of the specification | *k*-induction |
| C13 | The core drives the unit as those proofs assume, and a record is written exactly in the cycles the specification allows | PDR |
| Y1–Y8 | Following any one tape address: every read returns the last word written, no write is lost, the port has one user a cycle, and whoever is refused waits as specified | *k*-induction |
| Y9 | The memory macro, around its vendor's model, returns the word last written | bounded, 10 cycles |
| E1 | What a retiring `SAMPLE` does to the input history | *k*-induction |
| DG1–DG3 | The execution digest equals a model that sees only commits, tape loads and outputs, and is what the host reads | *k*-induction |

### Host interface and bus monitor

| | Property | Method |
| --- | --- | --- |
| X1–X11 | Against a model of the [host protocol](12-HOST-PROTOCOL.md): every bit the host may sample, and every start, stop, write, mailbox access, interrupt clear and swap. A refused command does nothing more | *k*-induction |
| S1, MW | The configuration is constant during a run, and a pushed word stays on the port for the two cycles in which the core takes it | PDR |
| M1–M13 | Every edge, interval, violation, count and record of the bus monitor equals a model of the specification | *k*-induction |
| M14, M15 | The core starts and stops the monitor at the right edges and stamps its record with the right tick | *k*-induction |

The host model was written from the protocol document before the RTL was read. In seven places the document had left
timing open, and there the model was changed to follow the RTL, each marked in [the file](../formal/esc_host_ref.v).
The pins follow the timing the document asks of a host.

### Live reload and non-interference

| | Property | Method |
| --- | --- | --- |
| C6 | A program word written during a run arrives unchanged, in a store cycle no fetch uses, within four cycles of a slot falling free | *k*-induction and PDR |
| NI | Two chips that differ only in the commands and program words aimed at other contexts give context *j* the same commits, state and pins | *k*-induction |

NI is proved on two copies of the core side by side. Context *j* may use the line unit or the monitor if no other
context can claim it. It may not use the capture unit, whose writes wait for a tape port that every context can keep
busy, nor read tape words that another context changes. [`plan_reload`](../sw/eschost/live.py) holds the host to that
scope: it refuses a reload that could reach a unit, a tape word, a pin input or a program page another context depends
on. Addresses and masks come from registers, so it judges by instruction and turns down some reloads that would be
safe.

### An understudy

| | Property | Method |
| --- | --- | --- |
| UN | Until one copy of an understudy pair ends, the understudy is the lead copy of one tick ago, and the pins are the same whichever drives, with a swap allowed at any edge | *k*-induction |
| UE | Nothing done to the lead copy, by its program, a stop, a restart or a fault, reaches the understudy | *k*-induction |
| UR | Nothing done to the understudy reaches the lead copy, as long as that loads the same words from the tape | *k*-induction |
| US | In step, every store of the pair is written, whichever copy ends and at whichever edge, unless the understudy drives and ends on the tick of its own store. It is written by one copy alone, or by both, the same word, if the lead copy drives and ends in the tick after its store | *k*-induction, and a run from reset to the store that is lost |
| Y10 | The pair's tape store is written exactly when its context drives after that edge | *k*-induction |
| Y11 | A swap changes the driver only at the end of a whole quiet window, and at most two windows after the pair last acted | *k*-induction |

UN and UE together say that the pins after the end of the lead copy are those of the run in which it did not end. UN, UR
and US say it of the end of the understudy, up to a load of the word whose store was lost. They cover
every program that uses neither the capture unit nor the bus monitor. [The understudy](32-UNDERSTUDY.md#proof) gives
their assumptions, and PN1 to PN8 above cover who drives after each combination of stops, faults, restarts and swaps.

### Proof tripwires

Twelve of the invariants are also watched on the chip. A register with one bit for each sets the bit a clock after its
invariant is first seen broken and holds it until reset, so on a chip that behaves as proved it reads zero.
[Bring-up](16-BRING-UP.md) reads it after every stage and names any bit that is set.

| Bit | Fires when | Property |
| --- | --- | --- |
| 0 | a queue head is past its deadline | P2 |
| 1 | an open-drain pin drives high | P1 |
| 2 | a queue holds more than four events | P4 |
| 3 | an unowned pin is driven | P3 |
| 4 | a faulted context drives a pin | P5 |
| 5 | a pin is driven while stopped | P3, P5 |
| 6 | the line unit claims a pin its owner does not own | L1 |
| 7 | an unowned line unit claims, drives or releases a pin | L1 |
| 8 | a commit falls on a restart edge | live reload |
| 9 | a fetch falls in a cycle given to a host write | C6 |
| 10 | with no context paired, the fetch differs from the unpaired one | pair mode |
| 11 | the slot counter disagrees with the tick | B0 |

A proof shows that the properties imply a zero register. A unit test forces each condition in turn and checks that its
bit alone sets, and the lockstep runs read the register at the end of every case.

### Proofs that can fail

A proof can pass because its precondition never happens or because its property says nothing. Cover tasks reach the
precondition of every property. Against the second, [`teeth.sh`](../formal/teeth.sh) plants 261 bugs in a copy of the
RTL, one at a time, and runs the proof that has to catch each. A bug counts only if its edit applied exactly once and
the proof failed on an assertion.

| Aimed at | Examples |
| --- | --- |
| Instructions, 83 bugs | `ADD` losing its carry; `WAITT` waiting a tick too long; `GETL` a tick late; an illegal opcode accepted; a queue called full at three |
| Line unit | a boundary a tick off; NRZI inverted; a CRC polynomial bit wrong; a receive that ends before its last word is written; a cancelled packet's entry forgotten |
| Host interface | `START` accepted while running; the page register inverted; a refused command's frame still writing |
| Tape, capture, digest | the port given to the wrong user; a lost host write; a record with the wrong tick; a pin bank left out of the digest |
| Bus monitor | an interval off by one; two edges on one tick overlooked; a clear that loses to a violation |
| Pins, faults, restarts | bank B mapped one pin up; the wrong fault recorded when two meet; a restart that leaves a pin driven |
| Understudy | reading this tick instead of the last; the lead copy's end reaching the understudy; a driver that has ended; both copies' stores written; a swap in a window already begun |
| Clock gates | an enable that misses a term or opens on the wrong one |

148 of them give a counterexample from reset. The other 113, most of them in single instructions, break the induction
step. Those show that the proof depends on what the bug breaks, and leave open whether it can be reached from reset.

### Running them

One after the other the proofs take a four-processor runner about 40 hours, so CI deals them and the planted bugs to
seventeen jobs by the time each took before ([`costs.json`](../formal/costs.json)): 49 unbounded core tasks to four
jobs, 67 other proofs and covers to four, 60 checks from reset to three, and the planted bugs to six. Splitting the
core's assertions into separate tasks makes a property that needs a lemma much slower, so those that rest on the same
lemma stay together.

## RTL to netlist equivalence

[`equiv.sh`](../formal/equiv.sh) proves that the routed netlist and the RTL give the same outputs for every input
sequence after reset. Both are flattened into one circuit that feeds them the same pins, clock and SRAM read data, and
compares every output of the chip, every input of the SRAMs and the reset synchroniser: 337 bits at every step. ABC
searches 19 steps for a difference, then pairs the registers of the two designs by their behaviour and closes the
proof by induction. Nothing is matched by name.

Two parts of the design needed care.

- **Recoded state machines.** Synthesis turns three small state machines of the line unit into one-hot form, and their
  registers then have no partner in the RTL. So the line unit is first proved equal to itself after that one pass (204
  bits), and the netlist is compared with the RTL holding the recoded unit.
- **The reset.** Every register resets from the output of a two-stage synchroniser, and with that net inside the proof
  almost no registers can be paired. The proof cuts it at the synchroniser's second flip-flop: the flip-flop's output
  is one more compared bit, and what it resets reads a free input common to both designs, which can do everything the
  real net can. Cutting the wire by name was wrong, since it compared the free input with itself. A planted one-stage
  synchroniser passed, and that is how we found out (D-68).

Faults planted in earlier netlists fail the proof: a one-stage synchroniser, a wrong bit in the output shift register,
two gate inputs swapped. For a fault deep in the line unit ABC's search is too short to print a counterexample,
because the host must first configure a context and the program must send. Two such faults were run through the same
circuit in simulation. Its compared bits differed, and a circuit that can differ is one the proof cannot pass.

The SRAMs are taken as given, cell behaviour comes from the process's Liberty file, and the clock is ideal. Timing
belongs to [sign-off](03-PHYSICAL-DESIGN.md).

### The netlist read back from the GDS

What is manufactured is the GDS, not the netlist. Inside the flow, Magic and Netgen compare the two.
[`gds_equiv.sh`](../formal/gds_equiv.sh) reads the GDS a second time with KLayout and proves that what it finds is the
RTL.

**Reading.** Each placed cell is identified by a hash of its shapes, without its name, against the process's standard
cells and the two SRAM layouts. A cell drawn wrongly under the right name is caught. On version 4's layout 59 of the
66 cell types match a reference, the two memories among them, each under its own name, and the other seven are the
router's vias. Cells are then reduced to their pins, and the wiring is traced from Metal1 to Metal4.

**Comparing.** Cells are paired with the sign-off netlist by position. Every pair must be the same cell, every net of
one must be exactly one net of the other, every power pin must be on its rail and no other pin may be, and no wire may
touch an unlabelled part of a cell. All 138,034 cells, 136,379 pins, 42,365 nets and 45 ports agree.

**Proving.** The traced netlist is written out as Verilog and goes through the equivalence proof above.

Three faults are drawn into the GDS on every run: a deleted via, a Metal2 bar between two nets, and a Metal1 bar from
a signal to a supply rail. The comparison names the nets and the place of each within seconds. The third exists
because an earlier version of the comparison missed exactly that. It matters that the comparison catches them, because
the equivalence proof does not decide the first two within an hour and passes the third: a logic netlist has no
supplies, so the shorted net still looks like one net with one driver.

The trace stops at the cells' Metal1, so a fault inside a cell is left to the flow's own check, and the SRAMs are
compared at their pins.

### The Tang Primer FPGA synthesis netlist

The [bench](../fpga/tangprimer25k/README.md) is evidence about the chip only if its image is the chip. The two images
of the [runs since 27 December](../fpga/results/2026-12-28-bench/RUNLOG.md) are placements of one netlist, and that
netlist is proved equivalent to the RTL, by the method and in the three steps of [an earlier
image](../fpga/results/2026-12-10-spec-audit/FPGA-EQUIVALENCE.md): the line unit's recoding, the logic up to flip-flop
mapping, and the mapping onto the FPGA's cells. The FPGA has flip-flops where the chip has gated clocks and latches,
which G1 to G4 show to be the same, and block RAM where the chip has SRAM macros, with the same port behaviour proved
for both wrappers.

## Non-interference under a microscope

The non-interference proof is about the RTL. [`test/microscope`](../test/microscope) puts the same question to the
layout by experiment: which flip-flops and latches can one context's program reach?

A cycle simulator is built from the netlist read back from the GDS, with the cell functions of the Liberty file. It
runs 64 copies of the chip at once, each net holding one bit per copy. Four unmodified programs run in every copy, one
per context: a UART, a WS2812 string, DMX512 and a second UART. Copy 0 runs them as they are. Each of the next 60 has
one bit of one context's program flipped, chosen so that `plan_reload` would accept the change. After every one of
20,000 cycles each state cell is compared with copy 0, and a cell that ever differs has been reached by that copy's
context. The simulator is checked first: a UART run must give the digest the instruction-set simulator predicts, and
must not with one read bit of the program store stuck at 0.

On version 4's GDS:

| | Cells |
| --- | ---: |
| Flip-flops and latches | 5,460 |
| Reached by one context only | 275, 250, 240 and 224 |
| Reached by two or more, all of them flip-flops | 357 |
| Latches named as one context's own | 648 for each |
| Of those, reached by that context | 177, 193, 185 and 160 |
| Of those, reached by any other | 0 |

Each context's pin was reached by its own copies alone. The control is a change that `plan_reload` refuses, a store to
a tape word that two other contexts read, and there the experiment sees 43 and 44 cells of those contexts and one of
their pins move.

The 357 are what the contexts share. Most are the pipeline's instruction, decode and operand registers and the
write-data registers that feed every context's latches, and 32 are the execution digest. Eight belong to one context
and were reached by another. They are bits of the register that holds the head of a context's queue, which loads the
shared write data while the queue is empty. Nothing reads it then, and the proof compares it only while the queue
holds an event.

This is a measurement of one workload and not a proof. The other 4,114 cells include all 192 of the monitor's and line
unit's latches, which these four programs never use. What it adds is independence: the netlist comes from the layout,
the semantics from the cell library, and the question is asked of every state cell.

## Mutation testing

The planted bugs above test the proofs. [`run_mutants.py`](../test/mutation/run_mutants.py) tests the tests. It plants
one fault at a time in the RTL and runs every suite that can see the file, cheapest first, until one fails.

Of the 1,146 faults, 67 are written by hand, aimed at features such as the early comparisons, pin bank B, streaming
capture and the latch banks. The others are generated across the whole RTL: an operator swapped, an inversion dropped,
a constant changed, a condition negated, a register that keeps its value. A hash of the source line picks 30% of the
possible sites, so editing one line changes only that line's faults.

A fault that every suite misses goes to the equivalence proof. If no input sequence can make an output differ, it is
equivalent and no test could catch it. If the proof finds a difference, the suites have a hole and get a new test. If
it does not decide, the fault is either a hole or excluded with a written argument. 61 are excluded, each with its
argument in the harness, and for 57 the argument has a [proof of its own](../formal/xaudit). They mostly change a
reset value that nothing reads before it is loaded, or logic that acts only on a late queue head, which P2 rules out.

A campaign can also succeed for the wrong reason, so the harness checks itself:

- Every suite must pass on the unmodified RTL first, on the same machine. Without this a broken simulator counts as a
  suite that catches everything, which happened to us once.
- Every suite must fail on a fault it is known to see, and the equivalence proof must accept a harmless rewrite and
  refuse a harmful one.
- Each catch stores the test and message that made it, and a sample is run again and read.
- A suite that takes three times its own normal time counts as a catch, measured in the same run.
- A fault whose edit no longer applies stops the campaign, and the summary requires exactly one result for each.

On version 4 the first runs left 13 faults that no test caught and that did change something. Twelve were holes: swaps
while the program loops on instructions that touch nothing outside it, a pair that ends in the middle of a line unit
job, full-speed USB settings, register numbers that do not exist, and state after a reset or a stop. All twelve now
have a test. The thirteenth was a fault that did not compile, and was repaired and caught.

## Test suites

| Suite | Tests | Runs |
| --- | ---: | --- |
| Software (`make sw-test`): assembler, simulator, `escert`, bus models, every program, host library and its C version, `esc` and its templates, bench scripts' models, site tools | 3,710 | None is skipped |
| Chip (`make test`, `make gl-test`) | 12 | Through the real pins: load over SPI, run, decode the pins, compare the digest. 11 of them run on a netlist too. The other one finds the memories' enable pins by their names in the RTL, which a netlist does not keep |
| Firmware through the pins (`make pin-test`, `make gl-pin-test`) | 9 | SWD, SPI target, NEC at three clocks, both pin banks, VGA Pong, a learned protocol |
| Core (`make unit-test`), host interface (`make host-test`), monitor (`make mon-test`) | 41, 30, 1 | On the RTL, also as the baseline of the mutation campaign |
| Bring-up script (`make bringup-test`) | 3 | The board script against the RTL |
| Installed package (`python scripts/sdk.py try WHEEL`) | 53 steps | The [package](36-PROJECTS.md#the-package) in an empty environment, without a checkout: what has to work and what has to fail, on Linux and Windows |
| FPGA bench scripts (`make bench-test`) | 389 | Every bench against a simulated chip |
| Lint (`make lint`) | | Verilator with every warning, clean |

Gate-level runs without delays show that the gates compute what the RTL computes. With the layout's extracted delays
the same chip tests pass at 20 ns at the slow, typical and fast corners, which adds a dynamic check to the static
timing analysis.

## Faults found in the chip

Each entry is a fault in the RTL or the specification that a finished check had passed. The last one touched a program
of the library at its own settings: `i2c_timing` would have missed data that changed on the very tick of the clock's
rise. None of the others was reached by one. [The decisions](06-DECISIONS.md) tell each in full.

| Fixed in | Fault | Found by | Why the checks had passed |
| --- | --- | --- | --- |
| 3.4.1 | A CONFIG that failed on the edge where the host stopped its owner still recorded a fault (D-83) | review | No property stated the record at that edge; FF does |
| 3.4.1 | A transmission aborted after 511 bits reported its bit count modulo 512 (D-85) | review | T2 did not cover the count; it does now |
| 3.4.2 | A packet could start at the deadline of a cancelled one (D-86) | review | The specification had the fault too |
| 3.4.2 | A restarted context inherited pins, a unit or a capture from the program before it (D-87) | review, then the look-alike runs | The same |
| 3.4.2 | A timer that had passed counted as ahead again 2³¹ ticks later (D-88) | review, then the look-alike runs | The same |
| 3.4.2 | So did the end of an input check, an instruction version 4 no longer has (D-89) | the look-alike runs | The same |
| 4.0 | A tape store was lost if the lead copy's CONFIG faulted at that edge (D-95) | reading, before layout | The simulator had the fault too, and two proofs took the RTL's own answer as the rule |
| 4.0 | A stopped chip's pin registers, with the outputs already off, followed the driver for one more edge (D-95) | reading | No property looked at the levels after a stop; PN5 does |
| 4.0 | A pair restarted together could lose one tape store at a later stop (D-95) | reading | The specification had the fault too |
| 4.0 | The bus monitor saw no interval between edges of two pins on one tick, so it did not report data that changed together with the clock (D-101) | writing down the monitor's limits | The same |

Six of the ten were invisible to every comparison with the specification. That is why the look-alike runs exist, and
why version 4's RTL was read from end to end against the specification before it was laid out. Earlier faults are in
the [history](history/README.md#what-the-checks-taught-us).

## Limits

- **The specification.** Everything here except the look-alike runs measures the chip against one document.
- **The pads.** Timing claims hold at the pin registers. This process's pads are not characterised, so the [pin
  audit](31-PROTOCOLS.md#slower-pins) gives each protocol's margin in ticks and not the pads' delay.
- **Metastability.** Inputs pass two flip-flops, which simulation treats as a two-tick delay without a probability.
- **The memory macros.** Their insides come from the vendor's model, and Y9 is a bounded check around it.
- **`escert`** is tested and [not proved](33-CERTIFICATES.md#how-far-to-trust-it).
- **The bench** is an FPGA. The chip's clock gates, latches and SRAMs rest on the gate-level runs and the equivalence
  proofs.

## Rerunning

`make rerun` takes a slice of six checks (the quick start, certificates, software tests, lockstep, outside decoders
and planted timing bugs) and prints each beside its published result. It needs sigrok-cli and the other decoders,
which the container has. A GitHub Codespace on this repository opens in it.

```sh
docker build -f .devcontainer/Dockerfile -t escapement-rerun .
docker run --rm -v "$PWD:/work" -w /work escapement-rerun make rerun
```

In full:

```sh
make sw-test cert test host-test unit-test mon-test lint          # software and RTL tests
COSIM_CASES=main make cosim-parallel                              # lockstep; CELLS=yes for the standard-cell build
COSIM_CASES=round2 make cosim-parallel JOBS=4                     # the second held-out round: hours
COSIM_CASES=judges make cosim-parallel JOBS=4                     # its second judges; SIM=verilator is quicker
COSIM_CASES=round3 make cosim-parallel JOBS=4                     # the third round's checkers
make proof-table fw-mutants judges pad-audit contracts contract-rtl
make formal formal-v2 formal-teeth JOBS=8                         # SKIP=1 reuses proofs whose inputs have not changed
CELLS=yes make mutation JOBS=8                                    # hours; CI uses 80 runners
make equiv gl-test gl-pin-test                                    # the netlist in runs/wokwi
make gds-equiv microscope RUN=runs/wokwi                          # needs Python with klayout
```

`SIM=verilator` runs any simulation on Verilator, three to seven times faster on the long suites. Icarus Verilog 13 is
the reference, because version 12 gives unknown values on the process's cell models.

On GitHub each workflow runs when something it depends on changes, and the [results
page](https://parthdoom.github.io/escapement/#results) shows the latest run of each with its log, failures included.

| Workflow | What it runs |
| --- | --- |
| `test` | software, chip, lockstep on both builds, certificates against measured leads, outside decoders, pin audit, contracts, the second held-out round and its second judges, the third round's programs before their checkers |
| `formal` | every proof, cover and planted bug |
| `gds` | the layout from scratch, the Tiny Tapeout precheck, gate-level chip tests, equivalence, the GDS read back and its three controls |
| `mutation`, `fw-mutants` | the two campaigns, in 80 and 24 shares |

The firmware tests on the netlist and the runs with extracted delays are not part of these workflows. They were run
once on this layout (the contracts in [this
run](https://github.com/parthDOOM/escapement-lab/actions/runs/51947910487)).
