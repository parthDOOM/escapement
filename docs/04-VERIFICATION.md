# Verification

Escapement makes three promises, and this chapter shows how each is checked:

- **Queued events retire on their deadline ticks.** A stop or fault can cancel an
  event, and SEND can drop an out-of-range request at admission.
- **CHECKED excludes admission faults under the certificate's assumptions.** Each
  certificate covers the analysed build and configuration.
- **The checked netlists match the RTL.** Sequential equivalence checks the named
  netlists under the documented memory assumptions.

No single method can show all of this. A test sees only the inputs it tries, a proof
covers only the properties someone wrote down, and both can be fooled by a model that
shares a mistake with the design. So the evidence comes from several independent kinds of
check, each able to catch what the others miss:

| Layer | What it establishes | Where |
| --- | --- | --- |
| Normative specification | One cycle-exact definition of the machine | [11-SEMANTICS](11-SEMANTICS.md) |
| Instruction-set simulator | A second implementation of that definition, in Python | `sw/esciss` |
| Lockstep co-simulation | RTL and simulator agree on every commit and every pin, every tick | `test/cosim` |
| Formal proofs | Safety properties hold in every reachable state, not just in tests, and every instruction does what the specification says | `formal/`, `ifdef FORMAL` blocks in `src/` |
| Instruction checker | A third restatement of the specification, written from it alone, checked against the core in the proofs and in the co-simulation | `formal/esc_isa_check.v` |
| Mutation testing | The tests notice a broken design | `test/mutation` |
| Timing certificates | CHECKED excludes admission faults for all inputs covered by the build's certificate assumptions | `sw/escert` |
| On-chip telemetry, digest and tripwires | The host can compare measured leads and the digest with the certificate and model, and read the tripwire status | [architecture](01-ARCHITECTURE.md) |
| Gate-level simulation | The hardened netlist behaves like the RTL | `test/` with `GATES=yes` |
| Equivalence checking | The hardened netlist equals the RTL for every input sequence | `formal/equiv.sh` |
| Continuous integration | Every check above reruns on each change it depends on | `.github/workflows`, [results page](https://parthdoom.github.io/escapement/#results) |

The [v3.4.1 release results](#in-ci) include the final CI verdicts and the FPGA regression at
`ce3139c`.

The historical overview below uses the version 3.4 chain: every check CI runs, run one after
another on the laptop on commit `bbe63a8`, the merged version 3.4, with the proof tasks
changed after it run again on a later commit, `77dc7c0` ([the chain's
record](../asic/reports/v3.4-chain.md): every step, every proof task and planted bug with its
result and time, the layout's metrics and the power reports; continuous integration on
`2267b0e` and `27b6e49`, which have the same `src/`: the formal workflow (run 47016971952: the
core proof, the bounded check, formal-v2 and the planted bugs), the harden with its precheck,
equivalence and gate-level tests (run 47016971906), the tests (run 47017328160: lint and 1,876
software tests passed, 5 skipped), the firmware mutants (run 47016971992) and the RTL mutants
(run 47017327949) passed).

The checks the chain does not run, because they belong to CI or to the bench, cite their own
runs: mutation testing gives version 3.4's run (47017327949). The planted firmware bug results
below use master's `8050ba3` (run 47673737354), after the puzzle chip's timing fix.

The formal totals use the archived v3.4 record and the subsequent `m13-tick` control. The pad
audit gives the baseline runs on version 3.3 (commit `798c8b7`), and the held-out round was
run on version 3.1.

The table below gives the counts of the v3.4.1 release and of master after it ([in
CI](#in-ci)), with earlier versions' counts in brackets where they differ. The results at a
glance:

| Check | Result |
| --- | --- |
| Formal proofs | 151 passing tasks including all 55 instructions against the specification; all 194 planted bugs make their proof fail, 117 with a counterexample from reset and 77 in the induction step ([release formal CI](https://github.com/parthDOOM/escapement/actions/runs/50208602959); the [v3.4 chain](../asic/reports/v3.4-chain.md): 146 tasks and 170 controls; version 3.4.1 added controls for its full-speed USB receive and its review's fixes) |
| Netlist against RTL | Sequentially equivalent, 337 output bits compared |
| GDS read back (cells by their shapes) | The same 132,497 cells, 131,258 pins and 41,748 nets as the sign-off netlist, and sequentially equivalent to the RTL; a deleted via, a Metal2 short and a short to power are each caught ([below](#the-netlist-read-back-from-the-gds)) |
| Lockstep co-simulation | 108 of 108 lockstep cases on each of the two builds in release and master CI. Earlier, 191 random programs, 100 corner programs and 85 firmware cases: no difference, and the instruction checker satisfied on every commit (on both builds of the RTL, the behavioural RTL and the standard-cell build, in CI on master's `8050ba3`, run 47673737362, with the puzzle chip's timing fix) |
| Timing certificates | 107 of 107 programs certified, 124 contexts, none possible, unknown or refused (91 of 91, 105 contexts, in the release). On version 3.4.1's RTL the measured lead equals the bound in 69 of 86 contexts of the shipped programs' cases ([run](https://github.com/parthDOOM/escapement/actions/runs/51077029192)) and in 98 of 104 of round 2's ([run](https://github.com/parthDOOM/escapement/actions/runs/51127415761)), and is never below it |
| Mutation testing | 1,028 planted RTL faults: 935 caught, 34 proved harmless, 59 excluded with an argument, none surviving ([master RTL mutation CI](https://github.com/parthDOOM/escapement/actions/runs/50657446628); version 3.4: 1,027, 935, 33 and 59, run 47017327949, less 47 edits to proof-only code it also ran; version 3.3: 1,018, 925, 33 and 60, two of whose arguments the 3.4 audit found wrong, now caught by a test) |
| Outside judges (v3.4 corpus) | decoders written by other people agree on 79 of 91 programs, and every control fails. The puzzle chip's own waveform and the netlist recovered from its layout agree with its emulation ([the puzzle chip](26-PUZZLE-CHIP.md)) |
| Planted firmware bugs | 837 timing bugs: 187 refuted with a reproducer, 34 not proven, 616 certified, none certified that can fault ([master firmware mutation CI](https://github.com/parthDOOM/escapement/actions/runs/50657446561), repeating the release run's counts; master's `8050ba3`, run 47673737354, with firmware 91 after its timing fix: 840, 203, 26 and 611, broken down [below](#planted-timing-bugs), before the specification audit changed 54 of the firmware files, and with them the planted sites; version 3.4's run: 824, 196, 26 and 602; version 3.3: 823, 196, 23 and 604) |
| Held-out round (3.1) | eight protocols drawn at random from a public pool by a sealed draw, each certified, co-simulated and judged where a decoder exists; seven made their edges on the FPGA bench, on 3.1 and again on the 3.4.1 release bitstream on 22 December, M-Bus with a live master and the other six with no device attached (the MIL-STD-1553B terminal only idled there), and the S/PDIF per-frame packet is certified only as MAY DROP. The December specification audit later found and fixed a bug in four of them ([below](#the-held-out-round)) |
| Pads and board (3.4.1) | every firmware case outside round 2, 85 of them, still passes with its pins up to three ticks slower each way ([run](https://github.com/parthDOOM/escapement/actions/runs/51077029192)) |
| Held-out round 2 (3.4.1) | the pool's other sixteen, by one author and in simulation: certified at every build handed in, 96 cases on the simulator and in lockstep with the RTL, two marked FAIL for a control they miss. Of 186 planted timing bugs escert refused 48 and certified 138, none of which faulted; the bus models caught 85 of those. A review found faults in the programs afterwards, now fixed ([results](../heldout/round2/RESULTS.md)) |
| Timed contracts (simulation) | a second I²C controller compiled from a contract passes 740 oracle runs against a hostile peer, as does the hand-written one; a rate the template cannot reach is refused with its bound; SPI READ targets pass at their bound and are refused just above it; an admission kernel accepts 39 of 108 programs, none that escert does not certify; a live package reload leaves the other package's pins identical; the generated images match the ISS on the RTL, and all 1,614 runs of the oracle's suites pass through the chip's pins on the release netlist, without delays and with SDF timing at each of the three corners (6,456 runs) ([28-CONTRACTS](28-CONTRACTS.md)) |
| Test suites | 2,738 software tests ([master test CI](https://github.com/parthDOOM/escapement/actions/runs/50657446552); 7 skipped by design: five functions only `modbus_full` has, not run against `modbus_rtu`, and the microscope's two runs on the netlist read back from a hardened GDS, which need that run's files); 12 chip tests on the RTL and on the netlist with SDF timing at three corners; 9 firmware tests through the pins, on the RTL and the netlist |

## How the checks grew

The checks were added as the design grew, and several of them because of something an earlier
check missed. The simulator and the lockstep comparison came first: by 11 October, before this
repository's history begins at version 1.1, the two implementations agreed on every firmware
program and on 1,000 random programs. The version 1.1 release netlist was already proved
equivalent to its RTL. Mutation testing had found its first holes by version 1.3 and moved into
CI with version 1.4, where its first runs showed that a simulator could make every test fail for
the wrong reason. Version 1.5 computed the deadline tests a cycle early for speed, which needed
a new kind of proof. Version 1.6 registered the line unit's outputs and split the equivalence
proof in two. Version 1.7 added live reload, with the proof that contexts cannot disturb each
other. Version 2 built proof tripwires into the chip, and version 3 added the bus monitor with
its own proofs. The last was the proof of what each instruction does, after version 3.2's layout
was settled: a checker written from the specification alone, which found the specification
itself wrong about one flag. Each of these is described in its section below, with what it
found.

## Two implementations of one specification

The simulator (`sw/esciss`) and the RTL (`src/`) are separate implementations of the
specification. They share only the encoding tables in `isa/isa.yaml`. Execution semantics,
timing rules and the certificate checker are never generated from shared code, because a
shared decoder can make two models agree on the same bug. Questions that came up while
implementing each model are recorded with their resolution in
`sw/esciss/SPEC_QUESTIONS.md` and `src/ESC_CORE_SPEC_QUESTIONS.md`.

The co-simulation harness runs both models side by side and compares them on every tick.
It compares each commit (the context, its PC, the instruction, the outcome, and the
registers and flags after the commit) and the pin values and output enables. At the end of
the run it also compares all debug state, the execution digest, the capture state and all
256 tape words. A single differing bit anywhere fails the run.

Three kinds of program are run this way:

- **Random programs** come from a constrained generator (`test/cosim/progen.py`). It mixes
  the data, branch, timer, event, tape, capture and line unit instructions, subroutines and
  mailboxes, and deliberate faults (every ADMIT subcode and illegal words). Programs put
  contexts on either pin bank, point the capture unit at either bank, and collide tape
  loads and stores with capture drains. Each later feature has a generator of its own that adds it to a share of the seeds. One is a host that
pushes mailbox words at random ticks and drains the transmit mailboxes at a random rate. In
another, one context configures the line unit and issues receives, packets, CRC jobs, waits and
OFF, while the other contexts try the same and fault. A third issues MON and GETM from every
context. A program longer than the 256-word
  program page is skipped and counted, at most one seed in 50; any other refusal by the
  assembler fails the run. (Until 3.4.1's review the generator could also put a random tape
  block over the line unit's configuration words, which the assembler refuses as a word
  written twice, and the harness skipped those seeds as if they were too long; they now
  run.)
- **Firmware cases** run the shipped programs, each against independent bus models written
  from the protocol's specification, with host traffic where the program uses it.
- **Directed cases** aim at edges a random mix rarely reaches, such as a SEND into a full
  event queue or a mailbox push and pop at the edges the host uses.

| Final run | Programs | Compared | Mismatches |
| --- | ---: | ---: | ---: |
| Random programs (`make cosim`, 200 seeds), behavioural and standard-cell builds | 191 (9 refused by the assembler: a tape word written twice, see above) | 19,850 commits on each build | 0 |
| Firmware cases with their bus models, behavioural and standard-cell builds | 84 | every commit and pin | 0 |
| Line unit alone against its model, every output every cycle (`make line-test`) | 20 runs (8 seeds, 12 profiles) | 4.0 million edges | 0 |
| Bus monitor alone against its model, every output every cycle (`make mon-test`) | random rules and pin traffic | 200,000 cycles | 0 |

The standard-cell build simulates the RTL with the PDK's own clock-gate and latch cells
(`CELLS=yes`), as it is hardened, so a fault in how a latch bank is written shows up in
simulation rather than only after fabrication.

Larger campaigns were run at earlier versions and still apply to the logic they exercised:

| Campaign | Programs | Commits | Mismatches |
| --- | ---: | ---: | ---: |
| Random programs, version 1.0 | 1,000 | 67,370 | 0 |
| Random programs with tape traffic, version 1.1 | 300 | 21,055 | 0 |
| Random programs with pin bank B, version 1.2 | 1,000 | 68,666 | 0 |
| Random programs with the host reading the tape during the run, version 1.3 | 60 | 7,598 words read | 0 |
| Firmware-shaped line unit programs, version 1.4 | 40 | 61,738 | 0 |
| Random programs with subroutines and mailboxes, version 1.6 | 964 | 111,491 | 0 |
| Line unit alone, version 1.6, clock-gated and plain flip-flop builds | 40 seeds | 8 million edges on each build | 0 |

Each new feature got its own generator, so that every other seed kept the program it had
before. A program with no bank B context, for example, is the same program as in version
1.1, so the earlier campaigns still cover what they covered.

The line unit has two more checks of its own. `make line-test` replays random stimulus
that follows the core's rules into `src/esc_line.v` alone and compares every output with
the simulator's model on every cycle. The stimulus covers configurations from USB-like,
CAN-like and random profiles, packets at offset clocks with jitter, glitches and stuffing
errors, noise, the unit's own pins read back, owner faults, stops, starts and tape writes
from elsewhere. Every job type and every end cause occurs. In the final run that included
555 cell-decoder receives, 489 external-clock receives and 77 with both-edge sampling. The
firmware-shaped programs (`progen.gen_lu_program`) run on the whole chip: receives of the
unit's own packets and of noise, packets at fresh and end-tick deadlines, owner tape loads
and stores that meet the unit's own tape cycles, and another context's traffic beside it.

### Runs of one chip that must look alike

Two models written from one specification agree on whatever the specification has wrong, and so do
proofs written from it. Since 3.4.2 one kind of test needs no reference: it compares two runs of the
same chip that must look the same (`test/cosim/metagen.py`, with programs of its own generator).

| Test | The two runs |
| --- | --- |
| idle | A program that waits for its host, after 2,000 ticks and after up to 2^32 ticks more. What it does next, once it takes its time anew, must be the same |
| restart | A program from START, and the same program as a live reload after any other program that halted, faulted or was stopped |
| ended | A program after nothing, and after others whose packets, receives, captures and monitor rules have ended or been cancelled |

`sw/tests/test_metamorphic.py` runs 120 programs of each on the simulator, and checks that no idle
program the certificate checker certifies faults after the long wait. `test_long_idle` runs 60
idle programs on the RTL in lockstep, moving its tick counter on in steps while the program waits.
They were written on 23 December 2026, after a review had found two such faults by reading (D-86, and
the first part of D-87 and D-88), and found the rest: a capture that outlived a reload, a line unit
that no other context could take, an old receive time and an old EXPECT window that came round again
(D-87 to D-89). Two of the tests put an old rule back, and the comparison must fail. The tests see
only what the generator writes: one context, and waits placed where the program itself holds no old tick.

## Formal proofs

The properties are written in the RTL, inside `ifdef FORMAL` blocks, and proved with
SymbiYosys. Two choices make the proofs cover every program rather than some. The
instruction memory is a free input, so the proofs hold whatever the firmware is. The tick
counter can start at any value, so the 32-bit wrap of the counter is reachable and covered.

Most properties are proved **unbounded**: they hold in every reachable state, after any
number of steps. Three methods are used. PDR (property-directed reachability) searches for
an invariant that implies the property; k-induction shows that k good steps always lead to a
good next step; and assume-guarantee splits a proof into parts that each rely only on what
another part proves.

| Property | Statement | Method |
| --- | --- | --- |
| **P2** | **Never late: no event queue head is ever past its deadline** | Unbounded, assume-guarantee (below) |
| P6 | An admitted event is strictly ahead of its commit tick and of the event already at the queue's tail | PDR |
| P7 | Fixed slots: a commit always belongs to the context that owns that slot | PDR |
| P8 | Every push meets the per-context assumptions; HALT completes only on an empty queue; faults happen only during a run; a commit comes only from a running context, never on a start or stop edge or one where it faults | PDR, with P2 for the lateness part (below) |
| FF | The first-fault record (§8), at every edge with no start or stop: an empty register records the committing instruction's fault or a fault of a line unit CONFIG completing for its owner, the lower-numbered context's when both happen, and nothing for a CONFIG whose owner the host stops at that edge (§6.6, §9); a CONFIG's record is {ADMIT, OWNER or CONFIG, owner, its PC, tick}; a full register keeps its record until a start. Stated from those events, not from the RTL's fault wiring (3.4.1; the review that found D-83 added it) | PDR (one task, 8 s) |
| E1–E3 | What a context does with its own retiring SAMPLE and EXPECT, against a model of §6.3 and §6.4 that decides from the queue's head entry and the tick, not from the RTL's tests, when the head retires: a retiring SAMPLE shifts the pin's synchronised level into `ish` in its direction, after a GETI's clear at the same edge (E1); the expectation checker evaluates exactly the ticks d to d + w of a retired EXPECT, HOLD failing at the first miss and passing at d + w, ARRIVE passing at the first match and failing at d + w, and a fault or stop ends it without evaluating that tick (E2); the pass and fail counts saturate at 255, and the first fail since a start records its tick, the pins, the mask and the level (E3). Every input free but admission (3.4.1; added in review) | k-induction (`esc_ctx.sby kind`, with P2; 27 s) |
| E4 (3.4.2) | A context's queue holds as many LINE entries as SENDs pushed, less those retired, since the last start, stop or fault, so a LINE entry retires only for a SEND | k-induction, in `esc_ctx.sby` |
| B1–B9, D1–D3 | Values computed a cycle early equal their definitions on the cycle that uses them: the deadline tests, the decoded instruction and its operands, and each queue's next head | k-induction (below) |
| R1 | At the edge where a context's DRIVE retires, every pin its mask names on the context's bank takes the event's value and enable, unless at that edge the line unit claims, writes or releases the pin (§6.6: the unit's writes come after a DRIVE's), a faulting or stopping context releases it, or another context's retiring DRIVE names it. The last two never meet a pin the DRIVE may name, since a DRIVE names only owned pins (H4) and a pin has one owner. The bank mapping is restated in the property, not taken from the RTL | PDR (one task, 8 s) |
| P1 | An open-drain pin is never driven high | PDR |
| P3 | A pin no context owns is never driven, in either bank | PDR, in two parts: a pin away from its released level has its output enable set, and an unowned pin never has one set |
| P5 | A faulted context drives none of its pins, in either bank | PDR, in the same two parts |
| P4 | Queue occupancy stays within bounds | PDR |
| H1–H4 | Each queued deadline is at or after the current tick within the forward half-range. Deadlines strictly increase from head to tail. Only a running context has queued events, and a queued DRIVE touches only owned pins | k-induction; H3 and H4 also by PDR, as lemmas for P5 |
| C1–C3 | The capture unit never writes outside its region, never stages more than two records, and records only during a run | PDR |
| C4 | While the host streams a capture, a drain never writes over a record the host has not acknowledged | PDR |
| C5, C7–C12 | What the capture unit records and when (§6.5). A reference model written from §6.5 and §7.6 alone keeps its own staging FIFO, `prev`, `snap`, pointers and flags, and the unit equals it in every cycle: each record's levels (the watched bank during its tick) and its tick mod 2^24 (C5); when a record is generated, as a snapshot, a watched change or the epoch marker, and a third meeting a full FIFO as an overflow (C7); the drain, in FIFO order and at T[ptr], in exactly the cycles the port is free and the drain is not held, during a run (C8) and after stop (C12); `full`, the wrap and `wrapped`, `ovf`, `ovf_tick` and `en` (C9); the stream hold, the host's acknowledge, an enabling CAPT overriding it, and an `rptr` outside the region never holding the drain (C10); what a CAPT sets, and the whole state after its edge (C11). C6 is live reload's | k-induction (`esc_cap.sby kind`, with C1–C4) |
| C13 | The core drives the capture unit as `esc_cap.sby` assumes: a CAPT completes only in a run, never at a start or stop edge; a drain's write is the tape port's write; and a drain happens exactly when §6.5 says, judged from outside the unit: records staged, not held, no start or stop edge, no host write, no line unit access, and no LDT, STT, SEND or LINE commit observed at that edge, whatever its outcome | PDR (one task, 10 s) |
| L1 | The line unit claims only pins its owner owns; it is idle and unconfigured while stopped and once its owner has faulted; a CONFIG never completes at one of its owner's commit edges | PDR, as lemmas for P3, P5 and P8 |
| L2 | The line unit's pin writes and transmit bit, registered in the cycle before a boundary, equal their definitions at the boundary | k-induction, assume-guarantee with the core (below) |
| L4 (3.4.2) | The LINE entry that starts a packet is the one that packet's SEND queued: one is queued exactly while a packet is pending or a cancelled one's entry remains, and no SEND is admitted while it does (D-86) | k-induction, in `esc_line.sby`, assuming E4 |
| S5 (3.4.2) | After the edge at which a context restarts, none of its pins is driven; a line unit it owned has no owner, is idle and unconfigured, and its status and end tick are 0; a monitor it owned has no owner; and a capture it armed is off with nothing staged (D-87) | PDR; the pins with the lemmas for P3 and P5, H4 among them |
| R2 | A LINE entry retires only from the line unit's owner, so the unit sees `line_ret` at the edge the entry retires and a pending packet starts there (§6.6) | PDR (one task, 478 s locally) |
| T2 | What a packet puts on the pins: at every boundary of T1 the unit writes each claimed pin with exactly the level and enable §6.6 gives it, and writes no pin between boundaries. A reference model reads the configuration from W0 to W4 as §6.6's table lists it and numbers the packet's bits (the prefix `prep` + 1 times, the header, the stream, the CRC); it keeps its own CRC register, stuffing run, NRZI level and end-of-packet count, applies the cell patterns, the end of packet, the idle state and the monitor's abort, and takes stream word m from the unit's read of tape address a + m, which must have arrived when bit 32m is sent. Since 3.4.1 it also counts the line bits the monitor matched, and the count an abort reports must be min(k, 511) | k-induction (`esc_line.sby kind`, with T1) |
| T3 | When a receive starts, when it samples and what bit it decodes: the start at the first tick with x = 0 after K = max(1, `idle_min`·`P_int`) idle cycles (at once with an external clock); for the bit timer, the boundaries at resync edges and at timed boundaries and the sample at B + S; for the cell decoder and the external clock, the strobes of §6.6's list with its timer; and the decoded bit (the level after the edge XOR `rxpol`, NRZI against its reference, or the level). | k-induction (`esc_line.sby kind`) |
| T4 | What the receiver does with a decoded bit before it stores it: destuffing and the sync hunt. Once a run has reached N bits (N 1s, or with `any` N equal bits), the next bit must be the stuff bit (0, or the run's complement): it is dropped and the run goes on as in transmission, or it is a stuffing violation, which ends the receive with cause VIOL or, with `diff`, notes STUFF and stops storing. In the hunt, a 1 ends the sync pattern (with the cell decoder, a 1 after a decoded 1) and is not stored. A second reference model, written from §6.6 alone before the RTL was read (`formal/esc_line_rx_ref.v`), takes T3's sample and decoded bit and must agree with the unit, at every sample, on which bits are stored and which are violations, and on the hunt | k-induction (`esc_line.sby kind`, with T3) |
| T5 | The bits a receive stores and its tape writes: bit `count` of the buffer word in the order `lsb` gives, the count, and every write. A word is handed over when its 32nd bit arrives and written to T[a + count/32 − 1] in the owner's first commit cycle after that bit; at the end a word still waiting is written first, in the first owner commit cycle after e, then the part word in the owner's next commit cycle, to T[a + ⌊(count − 1)/32⌋]; the limit `L_max` ends the receive (FULL). The unit's tape write strobe, address and word must equal the model's in every cycle, and so must its count | k-induction (`esc_line.sby kind`) |
| T6 | A receive's CRC and its end: the CRC register from its start value at t0, with each stored bit after the header a CRC bit; the end edge (a violation or the limit without `diff`, the end of SE0 or s + 255 with it, silence with the cell decoder or the external clock), the cause (OK, VIOL, SE0, STUFF, FULL, NOSYNC) and count, and mode RX until the last write; and, since 3.4.1, the status a receive ended by OFF, a fault or a stop keeps | k-induction (`esc_line.sby kind`) |
| T7–T9 | The CONFIG and CRC jobs, against a reference model of §6.6 written from the specification text (`formal/esc_line_job_ref.v`; its header records that its author had read `src/esc_line.v` for T4–T6 the day before, and wrote it from the specification before reopening the job logic), fed the job commits, the tape words the unit read and the owner's pins: the owner, mode CFG, a CONFIG's reads and its completion (T7); the faults, the configuration in force, the claimed pins, the completion's pin writes, the CRC register and the status (T8); and a CRC job's reads, its CRC register, its end and its wire-flag result (T9); since 3.4.1 also the status and CRC register a job ended by OFF, a fault or a stop keeps | k-induction and bounded from reset, with T1–T6 (`esc_line.sby` kind and bmc) |
| T1 | Every timed transmit boundary, of bits and of cells, falls on the tick §6.6 gives it and on no other: the first at the LINE entry's retirement edge d with α = 0, and each next one at B + `P_int` + carry with α' = (α + `P_frac`) mod 256, so B_k = d + k·`P_int` + ⌊k·`P_frac`/256⌋. A reference model counts ticks itself and keeps the next boundary as a tick; the unit counts `el` up from 1 and carries the fraction in `acc` and `ext` | k-induction (`esc_line.sby kind`, with L2) |
| G1–G3 | A clock-gated register bank equals a flip-flop with an enable at every instant; the gated clock is never high while the clock is low, and rises only on a clock edge | k-induction, with an unconstrained clock |
| G4–G5 | A latch bank equals a flip-flop with an enable at every instant, because its input is always the value registered at the write edge | k-induction and PDR (below) |
| S1 | The configuration the core runs with (enabled contexts, entry points, pin ownership, open-drain pins, pin banks) never changes during a run | PDR, on the host interface |
| C6 | The live-write grant preserves the waiting word and its address and uses a free fetch slot. The slot arrives within four cycles while a slot owner stays out of RUNNING without a start, stop or restart. | induction and PDR (below) |
| Y1–Y9 | The tape memory path, against a model of the specification's four users of its one port (`formal/esc_tape_ref.v`), following one address, any address, and its word: every read of it, by an LDT, the line unit or the host, returns the last value written (Y1); no write is lost or reordered, and the port serves one user per cycle (Y2); every access the specification makes is the port's access in the same cycle, and nothing else writes (Y3); a user denied the port waits as the specification says: a capture drain exactly as §6.5 decides, an owner's LDT or STT only in its line unit's access cycles, a host write only while stopped and a host read only where `tape_busy` is low (Y4); `tape_busy` is exactly the set §10 lists (Y5); the line unit's accesses fall in its owner's commit cycles (Y6), with a lemma that a CONFIG or CRC job keeps the slot of the LINE that started it (Y7); the host takes the fetched word in the cycle after its grant and holds it otherwise (Y8); and the memory macro, around the vendor's model, returns the word last written (Y9) | k-induction (`esc_core.sby tape`, k = 4, seconds; every other assertion assumed), PDR on the host side (`esc_host.sby tape`), bounded for the macro (`esc_tape_macro.sby bmc`, 10 cycles, a few minutes); covers `tape_cover` (to depth 12; a received word written to the tracked address is left to the induction and the line unit's covers, since a 32-bit receive takes hundreds of cycles) and `esc_tape_macro.sby cover` |
| X1–X10 | The host interface against a reference model of the host protocol (`formal/esc_host_ref.v`), written from [12-HOST-PROTOCOL](12-HOST-PROTOCOL.md) alone before the RTL was read, then changed in seven places the protocol left open (timing and ambiguities), which it settles as the RTL has them (M1–M7, each marked in the file), with the two places where the RTL differed from the protocol's text as parameters (H1, H2; the proof runs with both at the protocol as it now reads), and bound beside it with every SPI pin and every core-side input free: MISO wherever the protocol defines it, in every cycle the host may sample it (X1); start and stop (X2); a context's stop and start (X3); the interrupt clear (X4); the mailbox push with its word, and the pop (X5); the tape acknowledge (X6); every program store write, with its page, address and word (X7); every tape write (X8); the configuration at the start edge and through the run (X9); and how long a live word waits (X10). A refused command's frame does nothing more (D-82) | k-induction (`formal/esc_host_check.sby kind`, depth 3, about 20 s, in `make formal-props`), with the pins held to the host timing of 12-HOST-PROTOCOL as written; beside it two covers, `cover_spec` (a run starts, and X1 compares a MISO bit, at that timing) and `cover` (every strobe and write reached). The planted bugs (`make formal-teeth`) run against PDR tasks `x1` to `x10`, one property each, which shorten the SCK phases to reach long frames sooner (two clocks for `x1`, one for the others). The timing rules are lower bounds, so with shorter phases a host may still hold one for four clocks and X1's window still opens; `kind` also passes with one-clock phases |
| NI | Two chips that differ in every command and program word aimed at other contexts give context j the same commits, state and pins | k-induction with an invariant, and bounded from reset (below) |
| M1–M7 | The bus monitor's counts never wrap, a rule write that keeps the rules changes none, its record holds until a start or a clear, a violation with no record yet is recorded, and its latch banks hold what was written | k-induction (`formal/esc_mon.sby`) |
| M8–M13 | The bus monitor against a reference model of §6.7 (`formal/esc_mon_ref.v`), written from the specification alone and run beside the unit on the same inputs, every input free. At every cycle after a start: each pin's rise and fall, from `psync` against its value in the cycle before at every edge, and each rule's from-edge and to-edge, pins 13 to 15 never having one (M8); the early and late rules against MIN and MAX, MIN = 0 or MAX = 0 turning its check off (M9); each rule's state: armed with `cnt` = 1 on a from-edge, disarmed on a to-edge or a late violation, otherwise counting up to 65,535, 0 at a write, and an enabled rule's pins, edges and limits as last written (M10); each `nv` counting exactly its rule's violations, saturating at 255, and 0 after a clear even when a violation meets it (M11); the record: valid from the first violation until a start or a clear, a clear winning at its own edge, with the lowest violating rule, its kind, its `cnt` and `now` during the violation's cycle (M12); and GETM's words (M13): the four counts, the record, whose late, rule and interval are the last record's whether or not it is still valid (compared only while valid before 3.4.1), and the record's tick, which is the last record's too (a start or a clear leaves it, and a clear at the edge of a violation takes no record, so it does not move). The core gives the unit `run` without the stop edge and keeps the record's tick; the proof restates that register as the core loads it | k-induction (`formal/esc_mon.sby`, with M1–M7; 2 s) |
| M14–M15 | What the core hands the bus monitor, against §6.7 and §9, every other assertion assumed: against a run flag restated from §9 (0 at reset, 1 after a start, 0 after a stop), the monitor initialises at exactly the start edges, evaluates at every edge of a run and at no other, so none at the stop edge or after it and none lost before it, and its counts and record do not change at a stop edge or outside a run (M14); the record's tick that GETM 2 reads is `now` during the violation's cycle, changes at no other edge, so a start or a clear leaves it, and is 0 until the first record (M15; before 3.4.1 it was checked only while the record stayed valid) | k-induction (`esc_core.sby monh`, depth 4, seconds) |
| TW | The twelve properties watched by the on-chip tripwires imply that the tripwires stay zero | induction (below) |
| ISA | Each of the 55 instructions does exactly what section 7 of the specification says to every field it may change, leaves every other field unchanged, and hands the unit it uses what section 7 says | k-induction, assuming the properties above ([below](#what-each-instruction-does)) |
| F | A committing instruction matches the store word as fetched at its PC and selected page, including the partner's page in span mode. | k-induction (park task) |
| DG1–DG3 | The execution digest against a model of §10.1 written from the specification alone (`formal/esc_digest_check.v`), fed only the core's observation records, outputs, start, stop and run flag, every other assertion assumed: from reset, in every cycle, `dg` is the model's. An edge of a run folds exactly when it is active (a commit observed, an LDT completed at the edge before, or the outputs changed, cycle 0 compared with released outputs), never at a start or stop edge, with the CRC-32 step and `x_t` built bit for bit as §10.1 gives it (pins with bank B as `ob` XOR 0x1F, the commit's outcome, context and 9-bit PC, every value written to r0–r3, GETM's included, and an LDT's loaded value one edge later), and 0xFFFFFFFF at a start (DG1); READ_DBG select 16 returns it (DG2); from reset to the first start it is 0xFFFFFFFF (DG3) | k-induction (`esc_core.sby dg`, depth 4, seconds); bounded from reset to depth 12 (`dg_bmc`, about 9 minutes); every kind of active edge reached (`dg_cover`) |

Every assertion of the core is also checked **bounded from reset**: from a real reset,
with every input free, no assertion fails in the first 20 steps. This catches a property
that holds in theory but is stated about states the chip never starts from, and it gives a
short counterexample when an edit breaks something. The digest's and the tape path's
assertions live in builds of their own, so they are bounded separately: DG1–DG3 from reset
to depth 12 (`esc_core.sby dg_bmc`), where each step past 9 about doubles the solver's time,
and Y1–Y8 to depth 18 (`tape_bmc`, about 2 minutes), past which the solver needs more
than 2.5 GB.

**Assumptions.** The core proofs assume two things about their environment: a reset at the
first step, and S1. S1 is itself proved on the host interface (`formal/esc_host.sby`),
with every SPI pin and core-side input free and the core's run flag modelled exactly as the
core drives it. Removing the host's "only while stopped" check makes that proof fail. Every
other input (instructions, pins, host strobes, mailboxes) is unconstrained.

### Never late, for all time

P2 is the property the whole design rests on, and it is proved in two parts. The
per-context proof (`formal/esc_ctx.sby`) shows by k-induction that a context fed only
admitted pushes never has a queue head past its deadline. Its harness also stops and restarts
the context during a run, as the core does for a live reload, and its `cover` task reaches
both. The core proof shows that every
push the core makes satisfies those assumptions (P6, P8). Together they cover every
reachable state, including the counter's wrap.

The split is drawn so that neither side assumes what the other proves. A late queue head is
itself a fault, so the statement "no fault on a commit" contains P2. The core therefore
proves that no *other* fault coincides with a commit, the per-context proof assumes only
that, and P2 completes the clause. The exception cannot hide a late head, because lateness
depends on state alone, never on the inputs of the same cycle. Stated as one clause, P8 had
not converged after seven hours of PDR; split this way, it proves in under a minute.

### What each instruction does

The core properties cover queue timing and pin ownership. Non-interference has its own
ownership and reload assumptions. The ISA proof additionally checks each instruction's
effects for every program and reachable state. Lockstep co-simulation compares those
effects on the programs it runs.

`formal/esc_isa_check.v` restates section 7 of [11-SEMANTICS](11-SEMANTICS.md), one instruction
at a time, as a checker on the core's commit. In the commit cycle it reads the instruction that
commits and its context's state before the commit. From them it computes, in its own logic,
every field the instruction may change: the four registers, the shift register, the loop
counter, the timer, Z and C, the PC and link register, the outcome and the context's state, the
interrupt flag and code, the first-fault record, the event queue's entries and count, and the
telemetry of section 7.4. In the next cycle it compares each with what the core holds, one
assertion per field. A field the instruction does not list must be unchanged, as the
specification says. The checker was written from the specification, `isa/isa.yaml` and the
commit interface alone, without reading the core's execute logic, so that it cannot share a
misreading with the RTL. Only the encodings are generated (`formal/esc_isa_enc.vh`, from
`isa.yaml` by `scripts/gen_isa_enc.py`).

It covers all 55 instructions. For the data and control instructions (7.1, 7.2), the time
instructions with the four-tick grid on which a waiting instruction is retried (7.3) and
HALT, that is everything they do. For the event instructions EMIT, EMITR, EMITX, EXPECT,
SAMPLE and SEND it includes admission in the order of section 6.2, each refusal's fault
subcode and the exact entry each admitted event puts on the queue. Every illegal word of
every opcode is checked to fault, and so is a jump outside the context's pages. The
first-fault record it checks is the committing instruction's own; when a line unit CONFIG
of another context faults at the same edge, it only requires the record to be that ADMIT.
Which of the two is recorded, and that a CONFIG whose owner the host stops records nothing,
is FF's (above), added in 3.4.1 after D-83 showed the gap.

The other sixteen hand work to a unit outside the context: the pins (GETP, WAITP), the
input history and checker (GETI, GETX), the host mailboxes (POP, PUSH, RXREADY, TXREADY),
the tape and capture unit (LDT, STT, CAPT, GETC), the line unit (LINE, GETL) and the bus
monitor (MON, GETM). For these the checker covers what section 7 says the instruction
does: its result, flags, outcome and faults from the unit's state during the commit cycle,
the mailbox word popped or pushed with the host's access at the same edge, the tape
address and data, the capture configuration a CAPT sets, and which context owns the line
unit and the monitor.

What a unit then does on its own, the line unit's transmissions, the capture unit's
records and the monitor's rules, is sections 6.5 to 6.7, and has its own proofs and
lockstep tests (below); the monitor's are against a model of section 6.7 written from the
specification alone (M8–M13), which proves for all time, with M1–M7, in a few seconds. So
does the tape itself: that a read returns the word last written there is the tape path's
proof (Y1–Y9).

The input history and the expectation checker belong to the context: what a retiring
SAMPLE and EXPECT do to them (§6.3, §6.4) is E1–E3's, against a model of those sections.
Before 3.4.1 no proof stated it, only the lockstep tests: five planted bugs there, such as
a HOLD that passes at its first match, pass the context's proof (`esc_ctx.sby`) without
E1–E3.

Each reference model has been read twice against the text it restates, after 3.4 and in the 3.4.1
review. Six readings had fallen behind the text, all in check code, with the RTL right each time:

- the monitor's model took a record at a clear's edge, so GETM 2's tick moved (M13 now compares it whenever a
  record has been taken);
- the host model left a `WRITE_CFG` group undefined after a short frame (3.4) and bytes 1 to 9 without their
  reset value 0 (3.4.1), so X9 compared nothing there;
- the tape model let `tape_busy` go either way where §10 names it;
- the digest model left `dg` unspecified before the first start;
- the line unit's two models stopped comparing the status and the CRC register once a job was ended by OFF,
  a fault or a stop, which both implementations leave as they were (§6.6 now says so).

 Each model now follows the text, and a planted bug in each gap (`m13-tick`,
`h-rst`, `y-cmd`, `y-edge`, `dg-rst`, `t6-kill`, `t6-off`, `t9-kill`) fails the corrected
check. The 3.4.1 review also corrected §10, which
had counted the host's own writes as busy cycles.

The proof is by k-induction (`sby -f esc_core.sby isa`, depth 4). It assumes the design's other
properties, each proved by its own task, so the induction starts only from states those proofs
allow. A bug that breaks one of them is caught by that property's proof rather than this one,
and two of the planted bugs below are scored that way.

Two states the checker skips rest on such proofs: a commit with a late head or with more than
four queued events, which P2 and the FIFO's bound exclude, and, before version 3.4, a mailbox
instruction seen with a mailbox count of 3. Nothing proved that count unreachable until an
outside review found the gap. `src/esc_ctx.v` now asserts that neither mailbox ever holds more
than two words. The assertion is its own group in the core's PDR task, proved in seconds, and a
planted bug that lets a host push into a full mailbox breaks it. The checker no longer skips
such states, so the four mailbox instructions are checked in every state the proofs allow. The
retry grid spans four ticks, so it has a deeper induction of its own (`isa_grid`, depth 8),
which assumes the rest of the checker; the `isa` task proves the rest without the grid, so
nothing is assumed in a circle.

What a commit hands the line unit and the monitor has a task of its own as well (`isa_hand`,
since 23 December 2026), under the `isa` task's assumptions: alone it proves in seconds, and
inside the `isa` task the search had not ended after 100 minutes. A cover task (`isa_cover`)
reaches each of the checker's 253 cases, such as each instruction with each outcome it can
have, Z set and clear, and every fault subcode, under the same assumptions, so none of them
holds vacuously.

The checker takes the word that commits as the instruction executed. That this word is the
program the context is running is a separate proof in the park task (`park_f*`): the word
that commits is the program store's word at the committing context's own address, page
and PC, as it was when fetched, and the word there now unless a live reload wrote that page
since.

The same checker also runs inside the co-simulation, built without `FORMAL`, on every cycle
of every random, firmware and directed program, so each commit there is checked three ways:
the RTL, the simulator and this restatement of the specification. A misreading in the
checker would show there as a disagreement with the simulator, and it does: with the
checker's own carry for ADD planted wrong, 20 random programs fail on C at every ADD that
carries while the simulator and the RTL still agree. Icarus Verilog reports a failed
assertion without failing the test, so `test/cosim/run_parallel.py` and the mutation
campaign search the simulator's output for the checker's failures (`test/cosim/isa_fail.py`)
and count one as a failed run; under Verilator a failed check also stops the simulation. Bound this way, the checker
adds about a quarter to the co-simulation's time, and in its first full run (191 random
programs, 19,850 commits, and every directed and firmware case) it agreed with both models
on every commit.

Seventy-six planted bugs check that the proof can fail (`make formal-teeth`). Each changes
one instruction's behaviour in the RTL, and each makes the proof fail on the field it
breaks:

| Area | Planted bugs |
| --- | --- |
| Data | the carry of ADD, SUB, SHL and SHR; CMP leaving Z unchanged; MOVHI clearing the low half; AND computing AND-NOT; ADDI and CMPI sign-extending their immediate; LDSH loading the wrong operand; MOV copying the wrong operand; MOVI loading the high half; OR computing XOR, and XOR computing OR; TSTI taking Z from the wrong result; STSH storing the shift register inverted |
| Control | JMP landing one past its target; JZ testing C; JNZ inverted; JNC inverted; JC testing Z; NOP changing Z; DJNZ's count stopping at zero; LDLC dropping bit 0; CALL linking its own address; RET returning one past the link; IRQ's code from the wrong bits; HALT completing with events queued, with an EXPECT window open or with the line unit engaged, or moving the PC |
| Faults | an unlisted opcode accepted; a reserved bit ignored; the first-fault record's tick one late |
| Time | RDTIME one tick ahead; SETT from the wrong operand; ADDT sign-extending its immediate; WAITT waiting a tick too long; ADDTR adding the wrong register; a paired context's HALT retried on the wrong slot |
| Events | a queue taken as full at three entries; an EXPECT with an empty mask admitted; every SAMPLE refused as an event with an empty mask; a pin the line unit has claimed admitted; the ordering test skipped with one entry queued; EXPECT's overlap test applied before any EXPECT; a past deadline reported with the ordering subcode; EMITX's C inverted and a 1 shifted in; EMITR's level from the wrong byte; an entry's payload bit 0 dropped; EXPECT recording the window's start as its end; SEND setting Z on a drop; the wait-full count not saturating; the minimum lead one too high |
| Input | GETP dropping a pin; WAITP's Z on a match; GETI not waiting for a queued SAMPLE; GETX's counts swapped |
| Mailboxes | POP not waiting on an empty mailbox; POP not removing the word; PUSH not waiting on a full one; RXREADY and TXREADY inverted |
| Tape and capture | LDT and STT one address off; STT writing the wrong register; LDT and STT not waiting for the line unit's port; CAPT configured from the wrong operand; GETC leaving Z unchanged |
| Line unit and monitor | LINE's illegal ops from 5, not 4; a CONFIG taking another context's line unit; RECV not waiting while the unit is engaged; GETL's Z inverted and its tick one late; GETM reading the monitor, or the line unit's count and CRC, for a context that does not own it; MON giving the monitor to context 0 |

Seventy-three fail the `isa` or `isa_grid` task. The first-fault timestamp control fails
`isa_ff_tick` at step 6 of `isa_ff_tick_bmc`, which starts from reset. The regular ISA proof
assumes the independently proved first-fault record equality, so that assumption would mask
the planted timestamp error. HALT completing with events queued breaks H3, and EXPECT
recording the window's start as its end breaks the latch-bank check that its register holds
what was written (G5); each is caught where that property is proved, bounded from reset.

Writing the checker also turned up places where the specification was silent, such as the PC
after a fault and Z after a shift by zero; in each the RTL and the simulator already agreed,
and [11-SEMANTICS](11-SEMANTICS.md) now states them (its version 3.2 adds nothing to the
machine). The rest of the checker's choices restate what the specification already says, or
concern what the checker can see rather than the machine. It also found one place where the
specification was wrong: it listed no flags for GETM, which sets Z in the RTL and in the
simulator alike, so the co-simulation could never have noticed. The specification now lists
Z ([D-78](06-DECISIONS.md)).

In the version 3.4 chain on the laptop the `isa` task proved in 58 minutes, `isa_grid` in 9
seconds and `isa_cover` in 13 minutes; in CI on master's `574e268` (run 47638080249) they
took 91 minutes, 16 seconds and 25 minutes. On version 3.4.2 the `isa` task in one piece had not
ended after two hours. Its 59 assertions are now proved in nine parts (`isa_flow` to `isa_unit`),
each under the same assumptions, and side by side the slowest takes five minutes. The search was
hard only for all of them together. `sw/tests/test_formal_parts.py` checks that each assertion is in
exactly one part, since one that is in none is proved by nothing: the first split missed two of the
four registers. The planted bugs still run on the task in one piece, which a counterexample ends in
seconds.

### Values decided a cycle early

To meet timing, the chip computes several values in the cycle before they are used and
keeps them in registers: the retire and late flags of each queue's head (D1, D2), each
queue's next head entry (D3), so that a retiring DRIVE reaches the pins straight from
flip-flops, and, for the context that commits next, the admission and timer tests (B1–B5),
the decoded instruction and its legality (B6, B7) and its two operands (B8, B9). Each is
stated as an equality with its definition on the state of the cycle that uses it, so every
other property reads exactly as it would without the early registers.

B1–B9 are proved by k-induction in a task of their own (`sby -f esc_core.sby ahead`). The
argument is short: a commit follows at least three edges of an uninterrupted run, because
the pipeline's valid bits clear on start and stop, and over those edges the registers are a
delayed copy of their definitions. Every other task assumes B1–B9 instead of proving them
again. Bit-level PDR could not use them otherwise: its invariant is a set of clauses over
the flip-flops, and "this register equals a 32-bit comparison of those registers" has no
compact clause form, even when it holds one edge after any state. Proved as PDR tasks they
had not converged after an hour. The assumption is sound because the `ahead` task proves
them under the same environment.

The task has teeth. Measuring the lead from the current tick instead of the next fails it
with a trace, and computing the tests for the context committing now instead of next fails
the induction step.

### Registers that stop seeing the clock

Version 3.2 put about a thousand more flip-flops behind clock gates (D-74 to D-76) and lets a
waiting context skip its program-store read (D-73). In the proofs every gated bank is an
enable flip-flop, as it has been since D-29, so what has to be shown is that each new enable
covers every edge at which the old register could have changed. A bank whose clock stops at
such an edge would keep a stale value, and nothing else in the proofs would notice. Three
proofs close that gap, each by running the new registers beside the old ones.

- **Each context's banks** (D-75). `formal/esc_ctx.sby` adds a shadow of the single always
  block the four banks replaced, loading from the real registers at every edge, and proves by
  k-induction, with every input free, that each gated register equals its shadow after every
  edge. The one register compared under a condition is the FIFO head, which must match only
  while the FIFO holds an entry: with the FIFO empty it holds no entry, and every reader of it
  is qualified by the head being due, which needs an entry (D1).
- **The pipeline banks** (D-76). The `ahead` task keeps an ungated twin of each pipeline
  register, loading at every edge as the old register did, and proves the two equal wherever
  the stage's valid bit says it holds an instruction (`ahead_s2a` to `ahead_s2c`). B1–B9 then
  carry the equality to the commit. The same task proves the X stage's held select equal to
  the issuing context wherever the stage is valid (`ahead_be`).
- **The parked fetch** (D-73). The `park` task follows one address of the program store, any
  address, and its word, which a program write during the run may change to any value. The
  store's read data, otherwise unconstrained, is that word in the cycle after a read of it.
  The task proves that the hold bank of a context parked at that address holds the word, so
  a parked fetch takes exactly what the store would have returned, including across a live
  reload of the same page.

The banks of D-74 (host, capture unit, bus monitor) need no proof of their own: each enable is
the condition under which the old always block assigned the bank, so the enable flip-flop the
proofs see is the old register. Two sequential equivalence checks (yosys, RTL against RTL)
confirm the rewrites as a whole. With the park and the held select turned off, the chip with
the D-74 banks equals version 3.1 in every register and output (`dprove`, closed by
induction at depth 1). The core with the D-75 banks and the first-fault record equals the core
without them in all 29,067 compared signals (`equiv_induct`), with the FIFO head compared
where it is due, as above.

Span (version 3.1) changed what B7 decides. A branch target with bit 8 set, which names the
partner's page, is legal only for a context that spans, so the registered legality now
depends on the committing context's configuration as well as on the instruction. A tenth
lemma, B7s, states that the registered span flag equals that context's configuration bit,
and B7 is stated with it.

### The line unit

The line unit does a packet's bit-level work on its own, so it needs its own guarantees.
L1 says it stays in its lane: it touches only pins its owner owns, and it is idle once its
owner stops or faults. A CONFIG that turns out invalid faults its owner when it completes,
at an edge where another context may commit, so P8's commit clause is stated per context,
and L1's phase lemma shows that a CONFIG never completes at one of its owner's own commit
edges.

L2 covers the registered outputs. To fit in the clock period, the unit decides a boundary's pin
writes and transmit bit in the cycle before it, and L2 says those registered values equal what
the unit would compute at the boundary itself.

Inside the core proof, PDR did not converge on L2 (one task ran out of memory after an hour), so
it is proved in two parts, like P2. `formal/esc_line.sby` proves L2 for the unit alone by
k-induction, in seconds. It assumes only the rules the core follows when it drives the unit's
inputs: one operation at an edge, from a running context in its own commit cycle, from the owner
(or a CONFIG taking a free unit), never while the unit is busy, SEND only with claimed pins, and
no fault that kills the unit at an operation's edge. The core proves those rules (LI, two PDR
tasks) with no line unit assertion assumed, so the argument is not circular. The induction needs
a few lemmas (a configuration in use is valid, the cell timer stays in range, a packet's state
before its first boundary, when a stream word arrives); without them it starts from states the
unit never reaches, such as a cell timer far beyond its period. The unit is also checked bounded
from reset to depth 40.

### The capture unit

C1 to C4 bound where the capture unit writes: only inside its region, with at most two
records staged, records only during a run, and never over a record the host has not yet
acknowledged. They say nothing about what a record holds or when it reaches the tape, and
that is what `logic_analyzer`, the learning bench and the SUMP bridge read. Before these
proofs only the co-simulation and the bench checked it. C5 and C7 to C12 prove it against the
specification (C6 is live reload's).

A reference model, `formal/esc_cap_ref.v`, was written from §6.5 and §7.6 alone (with §9's
start and stop and §10's host write and acknowledge), before the unit's RTL was read, and
shares no code with it. It takes the specification's own inputs (an LDT or STT commit, a
host write and the line unit's use of the port as three separate causes of a busy port, a
CAPT and its operand, the pins, `now`, the acknowledge) and keeps its own staging FIFO,
`prev`, `snap`, pointers and flags, each line quoting the sentence it follows.
`formal/esc_cap_env.v` drives the unit and the model with the same inputs and proves that
they agree in every cycle: the records staged and their order, so every word a drain writes
(C5); the staged count, so when a record is generated (C7); the drain's cycle and address
during a run (C8) and after stop (C12); the flags, `ptr`, `en` and `ovf_tick` (C9); `rptr`,
the hold, and that an `rptr` outside the region never holds the drain (C10); the
configuration, and everything after a CAPT's edge (C11).

The inputs are free apart from what the core guarantees, which it proves itself (C13, one
PDR task): a CAPT completes only in a run and never at a start or stop edge, and `stop` is
masked by `start`. `now` is free in every cycle, which covers the core's counter and
reaches the epoch marker at once. C13 also closes the gap between the two halves: from
outside the unit, on the observation ports, a drain happens exactly in the cycles §6.5
allows, and its write is the tape port's.

The induction closes at depth 1, in under a second, with C1 to C4 in the same proof and
three lemmas: the second staged record, and while `en` also `snap` and the watched bits of `prev`,
equal the model's. Without them it starts from states where the unit holds a record the
model does not have, and it does not close at depth 8. The same proof runs bounded from
reset to depth 24 (20 seconds), and its cover task reaches each case it is about: an epoch
marker, a watched change, an overflow, a full region with two records staged, a stream
wrap, a held drain, an `rptr` outside the region, a drain at an enabling and at a disabling
CAPT's edge, a drain while stopped, and a drain delayed by each cause of a busy port.

Two sentences of §6.5 allow two readings, and the proof shows that neither choice changes
what the unit does, rather than picking one. "Then `prev <= sync_t` and `snap <= 0`" can
follow step 2 or only a generated record: the model updates `prev` whenever step 2 runs,
the unit only when it generates. They differ only in pins outside the mask, since a
watched change always generates a record, so the proof compares `prev` under the mask.
§9's stop does not name `snap`: the unit clears it and the model keeps it, and nothing
reads it until a CAPT sets it again. The proof found no difference between the unit and
§6.5.

### Latch banks

Register banks that are rarely written are built from latches instead of flip-flops, which
saves area ([architecture](01-ARCHITECTURE.md)). The logic proofs see every
bank as a flip-flop with an enable, and two proofs tie the latch build to that model.
`formal/esc_lreg.sby` proves, with an unconstrained clock, that a latch bank equals the
flip-flop at every instant provided its input is the written value registered at the write
edge (G4). The core proof then shows that every bank's input is such a value (G5): one of
the shared write-data registers, or the host's mailbox word, which the host holds for the
cycle after a push (M1 on the host interface). G4 has teeth: a latch fed straight from the
write data, the design rejected in version 1.1, fails at the first step.

### Live reload and non-interference

The host can replace one context's program while the others keep running ([architecture](01-ARCHITECTURE.md)).
Two things must then be true. The new program words must arrive intact without ever
disturbing a running fetch, and the running contexts must not be able to tell that it
happened.

C6 covers the first. With every submodule cut free and the core's proved "a free slot
reads nothing" as the one assumption, `formal/esc_top.sby` proves by induction that the
grant never meets a fetch the core uses and writes the host's word at the host's address.
The host interface keeps a waiting word, its page and its address unchanged until the
grant (PDR), and the core proves that a free slot comes within four cycles while a slot owner stays out
of RUNNING and the run continues without a restart. A disabled context whose slots are
used by its paired partner contributes no slot of its own.

NI covers the second. `formal/esc_ni_env.v` builds two complete cores that receive the same inputs
on everything a context j can see, but differ freely in every command aimed at the other contexts
and in the program words only those contexts fetch. The proof shows that j's commits, state and pins
are identical in both. It is proved by k-induction with an invariant (`esc_ni_ind.sby kind`) and
checked bounded from reset (`base`).

The claim has a stated scope: j uses neither the capture unit nor a line unit or bus monitor that
another context may own or configure, and the global digest and first-fault record are not compared.

Version 3.4 widened it (`esc_ni_units.sby`, D-81): j may use the line unit and the monitor when no
other context can claim them, that is, when no other context has LINE, or MON, in its commit stage
during the run, in either copy. A unit belongs to its first user in a run and the core refuses every
operation on it from any other context, so the invariant gains one clause per unit: its whole state,
and the core registers that belong to it, are equal in both copies. `formal/ni_units.py` lists that
state from the flattened design for the `kind` and `base` tasks, so no debug port was added.

Its induction runs on the boolector solver, in about four minutes on the laptop; on yices, which the
narrower proof uses, the induction step had not finished after three hours. The task `tooth` drops
the assumption about the other contexts, and the induction fails. The capture unit stays outside:
its drain waits for a free tape port, and every context's LDT and STT makes the port busy
([11-SEMANTICS](11-SEMANTICS.md) §6.5), so its pointer and its overflow depend on the others'
timing. Both copies get the same pins and the same tape read data, so the proof covers the tape only
when no tape word j reads can differ between the copies.

The scope is enforced by the host software, not the hardware: `plan_reload` (`sw/eschost/live.py`)
refuses a reload that changes the configuration, one beside a context that can reach CAPT or GETC,
or that can reach SEND, LINE, GETL or MON while another context (the reloaded one, before or after,
included) can reach that unit's LINE or MON, one that writes a page another running context fetches
from, its partner's page included when it spans, and one where the reloaded context, before or
after, can write the tape (STT, CAPT or LINE) while another running context can read it (LDT, or the
line unit: a CONFIG reads its configuration words, a SEND or a CRC job the words it streams), and
one where the reloaded context owns a bank A pin while another running context reads pins (GETP,
WAITP, SAMPLE, EXPECT, a line-unit reception, or the monitor from either bank): a bank A pin is
bidirectional, so its drive is every bank A context's input. Tape addresses and pin masks come from
registers, so those checks are by instruction, not by address or pin, and refuse some reloads that
would be safe.

This proof shaped version 3 directly: with a bus monitor that any context could read, the induction
failed, and the monitor was given an owner ([bus monitor](22-BUS-MONITOR.md)).

Span widened what j fetches: a spanning j reads its partner's page whenever its program counter's
bit 8 is set. The invariant that ties each of j's fetches to j's own words therefore covers the
whole store address, page and word, in both cores, and a spanning context's live reload counts both
of its pages. The partner is off by definition, so the words j fetches there are still words no
other running context uses.

### Non-interference under a microscope

The proof above is about the RTL, two cores in a miter. `test/microscope` asks the layout
the same question by experiment, and draws the answer where the cells sit. The method is
the one our solution to Jane Street's 2026 ASIC reverse-engineering puzzle used on that
puzzle's chip: simulate a gate netlist many times at once, each copy one bit of an integer,
and see which state each experiment can reach.

**What is simulated.** The netlist is the one `formal/gds_netlist.py extract` reads back
from the final GDS with KLayout, every cell recognised by its shapes against the PDK's
standard-cell layouts and the SRAM macros' GDS, not by its name. `gatesim.py` builds a
cycle-based, bit-parallel simulator from it: the cells' Boolean functions come from the
standard-cell Liberty file, the combinational cells are put in order once and compiled
into one straight-line Python function, and every net holds an integer whose bit i is its
value in copy i. The sequential part is small and the constructor checks it rather than
assumes it. There are three kinds of cell, reached by the clock in three ways:
- flip-flops on `clk`, on `clk` inverted (the pin samples taken at the falling edge, 13 of
  them), or on a gated clock;
- the 128 clock gates of `esc_greg.v`: a latch transparent while `clk` is low, whose output
  and `clk` meet in an and2;
- the 2,656 storage latches of the latch banks (D-40), on gated clocks, transparent while
  they are high.

Any other clock structure is refused. One call is one clock period:
1. the inputs are applied in the low phase, and the clock gates follow their enables;
2. the rising edge updates the flip-flops and the two SRAMs from the values settled before
   it;
3. the latches on open gates copy their inputs in the high phase;
4. the outputs are sampled;
5. the falling edge updates the inverted-clock flip-flops.

The SRAMs follow the vendored behavioural model: a masked write, a write-through read, and
the read register held otherwise. Each copy may read a different address.

The chip is driven through its pins, as `test/test.py` drives the RTL: `chip.py` puts
`eschost`'s synchronous host on an SPI master that toggles `ui_in[2:0]` and samples
`uo_out[0]`. The program and tape words go straight into the SRAMs, because the host's write
path is tested elsewhere and this saves 30,000 cycles; the configuration and the start go
over SPI. The check that the simulator is the chip is the gate-level test's own:
- `uart_tx` is loaded and run, and one SPI read of the execution digest must equal the
  instruction-set simulator's (0x63114ed9);
- as the control, with the program store's read bit 5 left open (stuck at 0), the digest
  must differ.

On the laptop a cycle of all 64 copies takes about 20 to 40 ms.

**The experiment** (`microscope.py`). Four unchanged firmware modules run, one per context,
each in its own page and driving its own bank A pin, none needing an input:
- context 0: `uart_tx` on uio 0;
- context 1: `ws2812_gen` on uio 1, sending a three-LED frame from the tape;
- context 2: `dmx512_tx` on uio 2, sending the same tape words as DMX slots;
- context 3: `uart_tx` at 57,600 baud on uio 3.

Copy 0 runs them as they are. Each of copies 1 to 60 flips one bit of one word of one
context's program, 15 copies a context. A change is kept only if `plan_reload` accepts it
for that context, which is the proof's scope made executable: the changed program
certifies, reaches no unit another context can claim, writes nothing another context
reads, and stays in its own page. So copy i differs from copy 0 exactly as the proof's
copy B may differ from copy A. Every copy gets the same pin inputs, as both cores in the
proof do. Over 20,000 cycles, every flip-flop and latch is compared with copy 0 after
every period. A cell that ever differs in a copy of context c is reached by c, and takes
c's colour.

Two audits read the result:
- **Without names:** context k's pin may differ from copy 0 only in context k's copies.
- **With the sign-off names**, paired with the read-back cells by placement and never used
  for the colouring: every cell named as context k's own state must be reached by k alone.
  That is its registers, timer, queues and mailboxes (`u_core.g_ctx[k]`) and the
  instruction word held while it waits (`u_core.g_park[k]`).

The layout's netlist keeps the latches' names but not the flip-flops', so the second audit
covers the latch banks. The flip-flops are measured and drawn, but not audited by name.

**The control** is copies 61 to 63. In them, context 0 runs a program that writes tape word
1, which contexts 1 and 2 read. `plan_reload` must refuse it. The microscope must then see
context 0 reach cells of contexts 1 and 2, and context 1's pin, because the LED colours it
sends change. A microscope that could not see this real channel would prove nothing by
seeing no other.

**Result** (version 3.4's GDS; the run is deterministic, and two runs gave the same counts):
- Of the 5,493 flip-flops and latches, 1,348 were reached: 275, 259, 239 and 220 by one
  context only (contexts 0 to 3), and 355 by two or more.
- Each context's pin was reached by its own changes alone.
- Every cell named as a context's own that was reached at all was reached by that context
  alone: 717 cells (177, 198, 185 and 157).
- All 355 cells reached by more than one context are flip-flops. The pipeline every context
  passes through is built of flip-flops, but without names they cannot be told apart from
  other flip-flops.
- The control reached 43 latches of context 1, 44 of context 2, and context 1's pin.

Drawn on the die (`figure.py` and the site's v3.4 visualisation), the cells a context keeps
to itself are scattered among the other contexts'. The contexts are kept apart by the
logic, not by the floorplan.

**Repeat on the v3.4.1 GDS** (the local pinned-flow layout, SHA-256 `d99704f0fdac…`,
[physical design](03-PHYSICAL-DESIGN.md#v341-layout)). The same 64-copy, 20,000-cycle
experiment compared 5,497 flip-flops and latches. Of those, 1,351 were reached: 275, 260,
239 and 219 by one context only (contexts 0 to 3) and 358 flip-flops by two or more. Of
the cells named as a context's own (616 per context), 715 were reached, each by its own
context alone (177, 196, 185 and 157). Each context's pin was reached only by its own
changes. The tape-write control again reached 43 latches of context 1, 44 of context 2 and
context 1's pin. No line-unit or monitor latch was reached in the in-scope run. The
[paper](../paper/escapement.pdf) and the site show this result.

**What it is not.** It is a measurement, not a proof: one workload, 60 changes and 20,000
cycles. The 4,145 cells nobody reached include all of the monitor's and the line
unit's latches, and whatever else these four programs never touch. Its value is that it is
independent of the proof in every respect but the scope:
- the netlist is the layout's own, read back from the GDS;
- the semantics are the Liberty file's;
- the question is asked of every state cell at once.

Nothing here is fixed to one layout: the simulator is built from whatever netlist the GDS
reads back to, and it stops on a cell, clock structure or memory it does not model. What
is fixed is the record of a run. Keep each figure and its reported counts tied to the GDS
that produced it. To repeat the experiment:
- `make microscope RUN=<a LibreLane run>` (`test/microscope/run.sh`, needs `PDK_ROOT` and a
  Python with the `klayout` module) runs everything in order:
  1. `formal/gds_netlist.py extract` reads the netlist back from the run's GDS;
  2. `microscope.py` runs the experiment;
  3. `figure.py` redraws `paper/fig/microscope.pdf` and `site/public/data/microscope.json`;
  4. it prints every number the text quotes, which are still updated by hand.
- `figure.py` draws nothing from a run that did not pass.

A verdict also fails for want of evidence, not only on a leak. It fails when:
- a context has no cell named as its own, as when a later version renames
  `u_core.g_ctx[k]`: the name audit would then check nothing and still pass;
- none of a context's named cells is reached;
- a context's own changes never reach its pin;
- the control reaches nothing of context 1 or 2, or leaves context 1's pin unchanged.

`sw/tests/test_microscope.py` checks:
- the simulator's semantics, on small netlists;
- the verdict, on made-up results: one that passes, and seven damaged ones that must each
  fail for their own reason.

With `MICROSCOPE_EXTRACTED`, `MICROSCOPE_LIBERTY` and `MICROSCOPE_DEF` set, it also runs
the digest check and the whole experiment.

### Proof tripwires

Twelve of the proved invariants are also watched by the chip itself. A 12-bit register `tw`
(`esc_core.v`, debug select 27) has one bit per invariant. Bit i sets one clock edge after
the first edge at which its invariant is seen broken, and holds until reset. The proofs say
every bit stays 0, so a set bit on a real chip names a broken invariant. The monitors are
registered first (`tw_q`), because they read the ends of the core's longest paths, and the
bank is a clock-gated `esc_greg` enabled only when a registered monitor fires, so in a
correct chip it is never clocked. Nothing but select 27 reads `tw`, so behaviour,
non-interference and the digest are untouched. The switch `TRIPWIRES = 0` in `project.v`
removes it.

| Bit | Fires when | Property |
| --- | --- | --- |
| 0 | a queue head is past its deadline | P2 never late |
| 1 | an open-drain pin drives high | P1 |
| 2 | a queue holds more than 4 entries | P4 |
| 3 | an unowned pin is driven | P3 |
| 4 | a faulted context drives one of its pins | P5 |
| 5 | a pin is driven while stopped | the P3/P5 strengthening |
| 6 | the line unit claims a pin its owner does not own | L1 |
| 7 | an unowned line unit claims, drives or releases a pin | `lu_bank` group |
| 8 | a commit on a restart edge | S3 (live reload) |
| 9 | a fetch in a cycle given to a host program write | S3 (live reload) |
| 10 | with no context paired, the fetch differs from the unpaired fetch | pair mode |
| 11 | the slot counter disagrees with the tick | B0 (`ahead`) |

Each monitor is its property's negation, written on the same nets. Three checks tie each
bit to its proof:

- The `tw` task of `esc_core.sby` proves, by induction, that the twelve properties as
  written imply `tw == 0`. A monitor that could fire while its property holds fails it.
- A unit test (`test_tripwires_teeth`) forces each monitor's source nets into the
  forbidden state. Its bit, and no other, must set, hold for 1,000 cycles and clear on
  reset. This is what kills a mutant of a monitor.
- The co-simulation reads select 27 at the end of every case against the simulator's 0, so
  a monitor that fires in normal operation fails every case.

`sw/rp2350/bringup.py` reads the tripwires after every bring-up stage and names any bit that
is set.

### Proofs that can fail

A proof that passes whatever the design does proves nothing. Two kinds of check guard
against that.

**Covers.** A cover task reaches the precondition of every property: capture overflow, a
full region, a ring wrap, a drain and a push with two records staged, the line unit driving
its pins and receiving, a CONFIG faulting its owner, a late violation recorded by the bus
monitor and a saturated count; the instruction checker's 253 cases and the fetch proof
have cover tasks of their own. A property whose precondition can never be reached would
hold vacuously, and its cover would fail.

**Planted bugs.** `formal/teeth.sh` (`make formal-teeth`) plants known bugs, one at a time, in a
copy of `src/`, and runs the proof that must catch each. A planted bug counts only if its edit
applied exactly once and the proof fails. The ISA proof's seventy-six are listed with it
[above](#what-each-instruction-does). The documented total is 170: those seventy-six and the
ninety-four below (in the version 3.4 chain, which recorded 169, the non-interference one,
`ni-units`, ran as its own step before it joined `teeth.sh`; [the chain's
record](../asic/reports/v3.4-chain.md) lists every one with its result), among them the host
interface's sixteen (X1 to X10), the monitor's fifteen (M1, M3, M7 to M15), the line unit's
CONFIG and CRC jobs (T7 to T9), the tape path's four (Y3, Y4, Y8), the digest's eleven (DG1,
DG2) and the capture unit's nine (C5 to C13). (The review after version 3.4 added `m13-tick`, a
record taken at a clear's edge, which moves the tick GETM 2 reads.)

Of the 194 the version 3.4.1 release ran, 117 are caught with a counterexample from reset. The
other 77, the 73 in single instructions and `m-own-read`, `t2-count`, `t5-wait` and `ni-units`,
are scored on an induction step that no longer closes, since their bounded base case ends before
the bug can act: they show that the proof depends on what the bug breaks, not that the bug can
be reached from reset. The source now has 207. Those added since the release are for the faults
the review of 23 December found (D-86 to D-89): a cancelled `SEND`'s entry forgotten, by the
line unit and by the core; a queue entry of another kind counted as a packet's; the four things
a context restart releases, each kept; a passed timer forgotten, at a wait and at a write that
should keep it; an old EXPECT window never forgotten; and, in what a commit hands the
line unit and the monitor, a wrong operand bit, swapped operands and a wrong operation.

| Planted bug | Proof | Caught |
| --- | --- | --- |
| L2: the boundary flag registered a cycle late | `esc_line.sby` | step 14 |
| L2: the pin value from the current cell instead of the next | `esc_line.sby` | step 23 |
| L2: the first bit from the wrong end of the prefix | `esc_line.sby` | step 13 |
| The line unit's one-hot owner register stuck at context 0 | `esc_line.sby` | step 3 |
| The CONFIG fault terms sampled at step 0 only | `esc_line.sby` | step 5 |
| NI: any context's stop holds every context's commit | `esc_ni_ind.sby` | step 6 |
| Live reload: two restart bugs found during version 1.7 put back | bounded core check | steps 4 and 5 |
| C6: a live write takes the store port at once | `esc_top.sby` | step 0 |
| C6: a page change moves the page under a waiting word | `esc_host.sby` | step 179 |
| C6: a free slot only ever in slot 0 (the four-cycle wait) | bounded core check | step 7 |
| X1–X10: one bug per command class, 14 in all (the status bits swapped, no host error for an unknown command, a stale tape read, the debug select's high bit dropped, START while running, a context start taken for a context already running, the interrupt clear from the wrong nibble, a pop from an empty mailbox, the acknowledge inverted, program words two apart, the page inverted, tape writes dropped, the configuration from the wrong nibble, a live word still waiting after its write) | `esc_host_check.sby` x1 to x10 | its property fails |
| X7: the 3.4 fix (D-82) undone, at a refused address byte and at a refused word | `esc_host_check.sby` x7 | steps 225 and 245 |
| X9 (3.4.1): context 0 enabled at reset, as if `WRITE_CFG` byte 1 had been written | `esc_host_check.sby` x9 | step 19 |
| M3: the monitor's keep bit ignored, so a clear rewrites a rule | `esc_mon.sby` | step 3 |
| M1: the interval counter starting at 0 (an off-by-one) | `esc_mon.sby` | step 3 |
| M7: the monitor's shared write word dropping a bit | `esc_mon.sby` | step 3 |
| M8: pin 13 seen rising in every cycle | `esc_mon.sby` | step 3 |
| M9: an early violation at cnt = MIN, a good interval | `esc_mon.sby` | step 4 |
| M9: a late violation one tick after MAX | `esc_mon.sby` | step 4 |
| M10: a rule not disarmed by its late violation | `esc_mon.sby` | step 5 |
| M11: late violations not counted | `esc_mon.sby` | step 5 |
| M12: the record's interval taken from rule 0 | `esc_mon.sby` | step 5 |
| M12: a clear losing to a violation at its own edge, so the old record survives it | `esc_mon.sby` bmc | step 6 |
| M13: GETM's record word with its valid and late bits swapped | `esc_mon.sby` | step 5 |
| M13: a record taken at a clear's edge, which moves the tick GETM 2 reads | `esc_mon.sby` bmc | step 7 |
| M13 (3.4.1): a clear reloading the record's late, rule and interval | `esc_mon.sby` bmc | step 6 |
| M14: the monitor given the run without removing the stop edge | `esc_core.sby` monh | step 2 |
| M15: the record's tick loaded a cycle late | `esc_core.sby` monh_bmc | step 11 |
| M15: the record's tick reloaded at every violation | `esc_core.sby` monh_bmc | step 10 |
| M15 (3.4.1): the record's tick reloaded at a start | `esc_core.sby` monh_bmc | step 3 |
| M15 (3.4.1): the record's tick reloaded at a MON clear | `esc_core.sby` monh_bmc | step 8 |
| The monitor's results readable by any context | `esc_ni_ind.sby` | induction fails |
| NI with a unit j uses: another context allowed to claim it (3.4) | `esc_ni_units.sby` tooth | induction fails |
| A MON from a context other than the monitor's owner taking effect | bounded core check | step 6 |
| Park (D-73): a context parked while a program write may still be in flight | `esc_core.sby` park | step 6 |
| The held X select (D-74) loaded from the wrong stage | `esc_core.sby` ahead | step 4 |
| A context's commit bank (D-75) not opened by a start | `esc_ctx.sby` | step 3 |
| The wait-full bank not opened by a start | `esc_ctx.sby` | step 5 |
| The checker bank not opened by a due FIFO head | `esc_ctx.sby` | step 5 |
| The FIFO bank not opened by a push | `esc_ctx.sby` | step 4 |
| E2 (3.4.1): a HOLD expectation passing at its first match, not at the window's end | `esc_ctx.sby` | step 4 |
| E2 (3.4.1): an ARRIVE expectation failing at its first miss, not at the window's end | `esc_ctx.sby` | step 4 |
| E1 (3.4.1): a SAMPLE's bit shifted in the other direction | `esc_ctx.sby` | step 4 |
| E3 (3.4.1): the first-fail record overwritten by a later fail | `esc_ctx.sby` | step 5 |
| E1 (3.4.1): a GETI that does not clear the input history | `esc_ctx.sby` | step 5 |
| E4 (3.4.2): an EXPECT or SAMPLE that retires counted as a packet's entry | `esc_ctx.sby` | step 3 |
| L4 (3.4.2): an OFF forgets that the cancelled SEND's entry is still queued | `esc_line.sby` | step 15 |
| S5 (3.4.2): a restart that leaves the pins driven, the monitor owned, the capture running, the line unit owned | bounded core check | steps 11, 9, 11 and 11 |
| The X stage's pipeline bank (D-76) loaded on the decode stage's valid bit | `esc_core.sby` ahead | step 5 |
| The fetch stage's pipeline bank loaded on the decode stage's valid bit | `esc_core.sby` ahead | step 3 |
| R1: bank B's logical pins mapped one physical pin up, so a bank B DRIVE sets the wrong pin | bounded core check | step 7 |
| R2: SEND admitted from a context that does not own the line unit | bounded core check | step 19 |
| FF (3.4.1): D-83 undone in the first-fault record, so a CONFIG whose owner the host stops at that edge is recorded | bounded core check | step 17 |
| FF (3.4.1): when a CONFIG and an instruction fault at the same edge, the higher-numbered context's fault recorded | bounded core check | step 17 |
| T1: a cell's timer restarting at 2, so every cell is a tick short | `esc_line.sby` | step 24 |
| T1: a packet's first boundary starting with α = 128 instead of 0 | `esc_line.sby` | step 14 |
| T2: with `any`, the stuff bit repeating the run's bit instead of complementing it | `esc_line.sby` | step 21 |
| T2: the CRC sent from its other end | `esc_line.sby` | step 21 |
| T3: the bit timer sampling at B + S + 1 | `esc_line.sby` | step 18 |
| T3: NRZI decoding inverted | `esc_line.sby` | step 18 |
| T3: the cell decoder's strobe test back in 12 bits (the fix above undone) | `esc_line.sby` | step 23 |
| T4: a receive's stuffing run starting at 1, so the first stuff bit is expected a bit early | `esc_line.sby` | step 15 |
| T4: the sync hunt needing two 1s in a row for every strobe, not only the cell decoder's | `esc_line.sby` | step 19 |
| T5: a received word written one tape word too far | `esc_line.sby` | step 24 |
| T6: the receive CRC with polynomial bit 31 flipped | `esc_line.sby` | step 19 |
| T6: SE0 and NOSYNC swapped in the end-of-packet cause | `esc_line.sby` | step 20 |
| T5/T6: the v3.4 fix undone, so a receive that ends before a word's write goes idle | `esc_line.sby` kind | induction fails |
| T2 (3.4.1): the 3.4.1 fix undone, so the monitor's count wraps at 512 instead of stopping at 511 | `esc_line.sby` kind | induction fails |
| T7: a CONFIG reading W2 a cycle early | `esc_line.sby` bmc | step 9 |
| T8: a CONFIG's completion driving the claimed pins with oe = 1, ignoring `idle_drive` | `esc_line.sby` bmc | step 11 |
| T9: the CRC job's wire-flag result taken from the CRC before its last bit | `esc_line.sby` bmc | step 14 |
| T6/T8 (3.4.1): a job ended by a fault or a stop clearing the status count | `esc_line.sby` bmc | step 15 |
| T6/T8 (3.4.1): LINE OFF setting the status cause to VIOL | `esc_line.sby` bmc | step 5 |
| T8/T9 (3.4.1): a job ended by a fault or a stop clearing the CRC register | `esc_line.sby` bmc | step 13 |
| T3 (3.4.1): the four-tick receiver's crossover filter off | `esc_line.sby` bmc | step 22 |
| T3 (3.4.1): the four-tick receiver's bits lasting the cell period, 2 ticks, instead of 4 | `esc_line.sby` bmc | step 24 |
| T3 (3.4.1): its idle test counting cell periods instead of receive periods | `esc_line.sby` bmc | step 23 (a lemma) |
| T3 (3.4.1): its pin history not starting from the pins at the RECV | `esc_line.sby` bmc | step 21 (a lemma) |
| T6 (3.4.1): the end of SE0 read through the crossover filter, a tick late | `esc_line.sby` bmc | step 25 |
| T6 (3.4.1): no VIOL when SE0 does not return to J | `esc_line.sby` bmc | step 26 |
| Y3: the tape port's address mux putting an LDT or STT before the line unit | `esc_core.sby` tape_bmc | step 11 |
| Y3/Y4: a capture drain not waiting for an LDT or STT, so its record is lost | `esc_core.sby` tape_bmc | step 9 |
| Y3/Y4: a capture drain not waiting for a host write, so the write is lost | `esc_core.sby` tape_bmc | step 10 |
| Y5 (3.4.1): `tape_busy` low for a SEND or LINE that reads nothing | `esc_core.sby` tape_bmc | step 5 |
| Y5 (3.4.1): `tape_busy` low at a start or stop edge with a line unit access due | `esc_core.sby` tape_bmc | step 11 |
| Y8: the host taking a fetched tape word in its grant cycle, a cycle early | `esc_host.sby` tape | step 3 |
| DG1: a polynomial tap dropped | `esc_core.sby` dg_bmc | step 6 |
| DG1: the digest folded at the stop edge | `esc_core.sby` dg_bmc | step 7 |
| DG1: an LDT's loaded value not folded | `esc_core.sby` dg_bmc | step 7 |
| DG1: the commit's outcome not folded | `esc_core.sby` dg_bmc | step 6 |
| DG1: `uio_oe` and `uio_out` swapped in `x_t` | `esc_core.sby` dg_bmc | step 8 |
| DG1: PC bit 8 not folded (a spanning context's upper page) | `esc_core.sby` dg_bmc | step 8 |
| DG1: bank B folded raw, not as `ob` XOR 0x1F | `esc_core.sby` dg_bmc | step 3 |
| DG1: only `uio` compared for an output change (16 flip-flops) | `esc_core.sby` dg_bmc | step 8 |
| DG1: the previous outputs kept over a start | `esc_core.sby` dg_bmc | step 9 |
| DG1: every edge folded | `esc_core.sby` dg_bmc | step 3 |
| DG2: READ_DBG select 16 a cycle off | `esc_core.sby` dg_bmc | step 1 |
| DG3 (3.4.1): `dg` 0 after reset, not 0xFFFFFFFF | `esc_core.sby` dg_bmc | step 1 |
| C5: a record's levels taken from `prev` instead of the record's own tick | `esc_cap.sby` | step 4 |
| C7: the epoch marker at tick mod 2^24 = 1 | `esc_cap.sby` | step 5 |
| C8: the drain ignoring a busy port | `esc_cap.sby` | step 4 |
| C9: `ovf_tick` a tick late | `esc_cap.sby` | step 6 |
| C10: the stream hold testing `ptr` + 1 instead of the successor of `ptr` | `esc_cap.sby` | step 4 |
| C10: the host's acknowledge winning over an enabling CAPT at the same edge | `esc_cap.sby` | step 3 |
| C11: a disabling CAPT not suppressing generation at its edge | `esc_cap.sby` | step 4 |
| C12: no drain after stop | `esc_cap.sby` | step 5 |
| C13: the host's tape write left out of the capture unit's busy input | bounded core check | step 11 |

The T1, T2 and T3 bugs keep the unit consistent with itself, so L2 does not see them. The two T1
bugs fail T1's model relation first, and with those lemma lines removed they fail T1's boundary
assertion itself (steps 24 and 21); the T2 bugs fail T2's pin assertion and the T3 bugs T3's sample
and bit assertions directly.

The T4 to T6 bugs fail their own assertions (which bits are stored and the hunt, the CRC and the
cause), except two that fail a lemma first: the stuffing run starting at 1 fails T4's run lemma, and
the word written one too far T5's finish-address lemma; with those lemma lines removed they fail
T4's assertion on the stored bits and violations (step 18) and T5's write assertion (step 24). The
fix's tooth, `t5-wait`, cannot be reached from reset within depth 40, since a word needs 32 stored
bits, about 55 cycles with the fastest strobe; like `m-own-read` it is scored on the induction,
where its basecase passes and the model relation fails. So is `t2-count` (3.4.1), the monitor's
count wrapping again: it needs 512 monitored bits of at least 8 ticks each, and its induction fails
on T2's count assertion.

The six teeth of the four-tick receiver (3.4.1, `f-glitch` to `f-eopj`, added in review on
2026-12-13) fail T3's start and sample assertions and T6's end-edge and cause assertions, except two
that fail a T3 lemma first: the idle count, on the relation between the model's idle cycles and the
unit's, and the history's start, on the relation between the model's pin history and the unit's.
Each capture unit bug also fails its own property with every other assertion removed. Run with all
of them, the hold bug is reported first on C4 or on C10's clause for an `rptr` outside the region,
and the stop bug on that same clause, which their traces also break. The two FF teeth (3.4.1) are
scored by the bounded core check, like R2's: PDR found neither counterexample in 3,000 s, and from
reset both fail at step 17, the first on whether a record is taken and the second on what it holds.

The clock-gate proof has its own: a naive `clk & en` gate fails G3 at the first step.

### Run time

`make formal` proves the core in parallel. `formal/split_core.py` makes one task per
assertion source line from the elaborated design and runs `JOBS` of them at once. A task
proves its assertions without the others as lemmas, so a property that needs a lemma can
take far longer split than together. Assertions tagged with the same `lemma-group` are
therefore proved in one task. The output-enable parts of P3 and P5 both rest on H4, for
example, and together with H3 and H4 they prove in two minutes, while alone P5's part did
not finish in two hours and P3's ran past the three-hour limit on a CI runner.

In CI, on 4-vCPU runners, the 47 core tasks and the 32 other proofs and covers, the instruction
proof among them, pass in one job; on version 3.3, with 46 and 19, it took 3 hours 56 minutes
(master `c064c22`, run 46333134687). In the version 3.4 chain on the laptop the 47 core tasks took
77 minutes three at a time, beside the planted bugs (R2's task, which ran past the chain's one-hour
limit there, proved alone in 21 minutes), and the chain tree's 24 other proofs and covers 89 minutes
one after another.

ABC's PDR gives each property a slice of wall-clock time and retries it in a later pass with a
longer one, so a task's time depends on the machine's speed and load. R2's took 760 to 3,578 s on
five green CI runs, and on master's `1991c4b` (run 47551135011) it was still searching, with no
counterexample, when the job's 5-hour limit stopped it after 2 hours 56 minutes. R2 therefore runs
on rIC3's IC3, as the `faulted` group has since 15 November 2026. rIC3 proves R2 in 118 s on the
laptop, and took 240 s in CI on master's `574e268` (run 47638080249, the job 3 hours 32 minutes).
The `faulted` group, with the restart's pins in it (S5, 23 December), took 1,489 s on a loaded
laptop, where version 3.4.1's took about 1,860 s beside it.

The bounded check from reset, split into 55 tasks covering 77 assertion lines to depth 20
(`formal/split_bmc.py`, the boolector solver, three at a time), passes in a second job, which took 2
hours 9 minutes on version 3.3 (2 hours 39 minutes one at a time in the chain); as one task it had
not finished after 16.8 hours.

A third job runs the twelve proofs of `make formal-v2`: the tripwire, the line unit and the capture
unit from reset, non-interference by induction and from reset for both of its scopes (D-81), and the
tape macro, the tape path, the digest and the monitor from reset. On version 3.3 that job also ran
the planted bugs, and with its four proofs then took 4 hours 12 minutes of its 5-hour limit, so
version 3.4's 169 run in two jobs of their own, every other tooth each (`TEETH_SHARD`); in the
chain, the 168 then in `teeth.sh` took 63 minutes on four workers, 3.96 hours of solver time in all.

T4 to T6 made the line unit's proof longer: locally, on the laptop, `esc_line.sby kind` takes 493 s
(141 s with T1 to T3 alone), its bounded check to depth 40 takes 1,037 s (584 s), and the seventeen
bounded line unit teeth take 453 s (191 s for the twelve before them), with `t5-wait`'s induction 16
s more. With T7 to T9, in the version 3.4 chain and beside nothing else, `esc_line.sby kind` took
171 s and its bounded check 2,105 s. The core proof has grown with the design, from 27 tasks in
version 1.4 to 39 in version 3, 44 in version 3.1, 46 with R1 and R2 and 47 in version 3.4; as one
task (`sby -f esc_core.sby pdr`) it took 34 minutes on one core for version 1.3.

## RTL to netlist equivalence

The proofs above are about the RTL, but the chip is built from the netlist that synthesis,
placement and routing produce. `make equiv` proves that the two are the same machine: the
signed-off netlist of version 3.4 (SHA-256 `944a77f442b08c67…`, from the local harden of
`bbe63a8`, and bit for bit the same from the CI harden of `2267b0e`, run 47016971906, where
the check also passes, in 13.7 s and 356 s) is sequentially equivalent to the RTL in `src/` for every input
sequence after reset; so were version 3.3's (`c7710a8f6e276158…`, the same from its CI harden
and the local one), in CI and locally, and version 3.2's (`90aa97b297b9515a…`).

Both designs are flattened and placed side by side in a **miter**, a circuit that feeds
them the same pins, the same SRAM read data and the same clock, and compares every chip
output, every input of the SRAM macros (address, data and enables) and the reset
synchroniser's output, 337 bits in all, on every step. ABC's `dprove` searches 19 steps for a difference, then matches the RTL's
registers with the netlist's by signal correspondence and closes the proof by induction.
Nothing is matched by name, so the netlist's renamed registers need no mapping, nor do the
registers that reset to one in the RTL and that synthesis builds as reset-to-zero
flip-flops with inverters. The RTL is read with the standard-cell define, as it is
hardened, so the latch banks are the same standard-cell latches in both designs and the
proof covers them as logic.

**Two steps.** Synthesis recodes three small state machines of the line unit (`sk`, `noted`
and `es0_q` in `esc_line.v`) as one-hot, so three of the netlist's registers have no single
partner in the RTL. Signal correspondence closed that gap on its own until version 1.6
added registers to the line unit; after that, the one-step proof of the netlist ended
undecided after 86 minutes, with no difference found. Applying only synthesis's FSM pass to
the RTL reproduced this, and the same flow without the FSM pass proved in 198 s, so the
recoding was the whole cause. The proof therefore takes two steps:

1. `esc_line` alone is sequentially equivalent to `esc_line` after synthesis's FSM pass
   (the same miter at module level: 22 outputs, 156 bits; 10 s);
2. the netlist is sequentially equivalent to the RTL with that `esc_line` in place
   (337 bits; 294 s).

Those times are version 3.1's. On version 3.3, in CI, the two steps took 15.5 s and 451 s;
in the version 3.4 chain the whole check took 4 minutes 47 seconds, its first step closed
by interpolation in under a second.

A module that is equivalent at every output from reset, for every input sequence, changes
nothing around it (every flip-flop and latch bank resets asynchronously, so nothing it
outputs during reset is kept), so together the netlist is equivalent to the RTL.
`formal/equiv.sh` runs both steps, about six minutes in all.

**The reset is cut at the synchroniser.** Since version 3.1 every register and latch bank
takes its asynchronous reset from `rst_n_s`, the output of the two-flip-flop synchroniser
(D-63), instead of from the pin. With that net inside the miter, signal correspondence
matched almost none of the registers, and the first proof of the 3.1 netlist in CI ended
undecided after 2 h 21 min, with no difference found. The proof therefore cuts the net at
the synchroniser's second flip-flop in both designs: the flip-flop's output becomes one
more compared output, and everything `rst_n_s` resets reads a shared free input instead,
held low during the miter's reset like `rst_n`. The synchroniser depends only on `rst_n`,
never on its own output, and the free input can do everything the real net can and more,
so the cut loses nothing. With it, the 3.1 netlist proves in 294 s (D-68). The cut is made
on copies of `project.v` and of the netlist, at the flip-flop: cutting the `rst_n_s` wire
with yosys's `expose -cut` instead followed the wire's aliases (`wire rst_n_s = rst_q[1]`,
the netlist's reset buffers) and compared the free input with itself, which a planted
one-flop synchroniser exposed by passing. That first CI run also showed a gap in the
workflow: a run by hand on the
branch, reported as the proof of this netlist, had been dispatched while the head commit's
harden was still running and took the previous commit's netlist, from before the
synchroniser. The workflow now takes only a harden whose commit has the same `src/` as the
commit it checks, and fails if there is none. With a second RTL tree instead
of a netlist, as the mutation campaign uses it, it runs the one direct proof. Telling
synthesis not to recode would have kept one step, but it changes the netlist, and the
layout it gave was cut short by an OpenROAD clock-tree bug that disconnects a clock gate
(D-45).

**The check has teeth.** On the 3.1 netlist, the synchroniser's second flip-flop loading 1
directly (a one-flop synchroniser) fails at step 5, and the MISO shift register's bit 6 fed
from bit 5's input fails at step 17. When the two-step proof was built, faults injected into
the version 1.6 netlist were found by the proof itself: the output stage of `uio_oe[0]` with two
of its gate's inputs swapped failed at the first compared step, and the MISO shift
register's bit 6 wired to bit 5's input failed at step 17. Step 1 has its own: the CONFIG
step counter made to skip a step on the recoded side fails at step 9.

Faults deep in the line unit need more than a search from reset can reach: the host must
configure a context and start it, the program must configure the line unit, and the unit
must send. In the whole-chip miter a bounded search did not reach the CONFIG step counter's
bit 1 wired to bit 0's input, or the bit position's bit 3 wired to bit 2's, within 75 steps.
So the same miter was also run as a simulation of one concrete session. Both SRAM macros were
modelled as memories holding a small program that configures the line unit from the tape and
sends 64 bits in a loop, and the host reset the chip, wrote the configuration and started
it. The CONFIG fault made the two copies differ a few cycles after START, on the tape
address; the bit-position fault did so eight bits into the first SEND. The unfaulted
netlist showed no difference over the same 1,000 cycles, while its pins changed 166 times.
A difference in the miter is a counterexample, so the proof cannot pass with either fault.

**Scope.** The SRAM macros are hard IP and are not compared, only everything around them.
Cell behaviour comes from the functions in the PDK's liberty file, so this is a statement
about logic; timing is the job of the sign-off analysis
([physical design](03-PHYSICAL-DESIGN.md)). The clock is ideal, one edge per step, so the
clock tree is checked as logic, not as delays. The clock-gate latches have no reset and
start at zero in both designs. Reset is held for the first steps and free afterwards, as is
every other input.

### The netlist read back from the GDS

The proof above is about the netlist the sign-off flow writes, but what is fabricated is the
GDS. Inside the flow, LVS ties the two together: Magic extracts the layout and Netgen
compares it with the netlist, and it is clean ([physical design](03-PHYSICAL-DESIGN.md)).
`make gds-equiv` (`formal/gds_equiv.sh`) reads the submitted GDS a second time, with tools
the flow's LVS does not use, and proves what it reads equal to the RTL. The cells' reference
geometry is the PDK's in both, so this is a second reading of the layout, not of the
library.

**Reading the cells by their shapes.** `formal/gds_netlist.py extract` matches every cell the
top cell places to a reference cell by a hash of its shapes and of its sub-cells' hashes and
placements. Names and texts take no part, so a cell drawn under the wrong name, or a name on
the wrong drawing, is caught. The references are the PDK's standard-cell GDS and the two SRAM
macros' GDS in `macro/`. On version 3.4's GDS, 63 cell types are placed:
- 56 match a reference by geometry, every one under the reference's own name;
- the other seven are the router's via cells, which stay as drawn and join the extraction as
  geometry.

Each matched cell is then replaced by an abstract:
- a standard cell keeps only its Metal1, drawing and pin, with the reference cell's pin
  labels, never the GDS's own;
- a macro keeps only its pin shapes.

Every other text is dropped, except the top cell's Metal4 labels, which name the ports.
KLayout's `LayoutToNetlist` then connects Metal1 through Metal4 by Via1 to Via3.

**Comparing it with the sign-off netlist** (`compare`). Cells are paired by placement, never by
name: the lower-left corner of a cell's placement boundary must be the DEF component's
location, and every DEF component must have a cell there, and the reverse. For each pair:
- the cell the geometry found must be the netlist's cell;
- every net of the netlist must meet exactly one extracted net on its pins, and every
  extracted net exactly one netlist net (the netlist's `assign` aliases count as one net);
- every power pin must be on VPWR or VGND, and no other pin may be on a net a power pin is
  on (3.4.1);
- no wiring may reach a cell's shapes that carry no pin label (3.4.1);
- every port label must name the netlist net of that name.

On version 3.4 the two agree on all of it: 137,997 cells (fill, decap, tap and antenna
included), 126,076 pins and 39,339 nets, every power pin and all 45 port labels. Two bugs in
the comparison itself were found on the way, both by counts that did not add up:
- a macro's bus pins were missed;
- 4,056 instances whose DEF names escape `[` and `]` were not paired, 13,616 pins in all.

The figures above are from the corrected tool.

The 3.4.1 review found a third gap in the comparison by reading it. Power pins take no part
in the net matching, and the power check asked only that power pins sit on VPWR or VGND.
So a signal net shorted to a rail, and to nothing else, still matched: its extracted net was
simply named VPWR. Drawn on the layout of CI's harden of `8df6243` (whose RTL is
`2a59ae3`'s), a 0.16 µm Metal1 bar from a Via1 landing of `net8947` to the rail at its
row's edge:
- compared the same;
- was written out by the writer;
- was proved equal to the RTL by `equiv.sh` (306 s), since its netlist differs from the
  clean one only in that net's name.

The comparison and the writer now refuse a pin other than a power pin on a power net. They
also refuse wiring that reaches a cell's unlabelled shapes, since the pin matching cannot
see a short into a cell either. The clean layout has neither.

On the v3.4.1 CI harden at `7c9ee21`, the read-back paired all 132,497 placed cells, compared
131,258 pins and 41,748 nets, and matched all 45 port labels. The deleted via, signal short
and short to power each failed the comparison. The routed and GDS-extracted netlists both
passed sequential equivalence to the RTL across 337 output bits, with shared SRAM read data.
[GDS CI and proof logs](https://github.com/parthDOOM/escapement/actions/runs/50041804713)

**Writing it out** (`verilog`). The extracted netlist is written as gate-level Verilog:
- cells are named by position and nets by extraction id;
- three names come from structure, because `equiv.sh` cuts there:
  - `rst_n_s` is found as the output of the only pair of flip-flops reset from `rst_n` whose
    first is fed high;
  - each SRAM macro, the only cell of its type, takes its RTL instance's name.

The writer refuses what no netlist can state:
- two outputs on one net, a short;
- an input on a net with no output, SRAM data output or port, an open;
- a pin other than a power pin on a power net, a short to power (3.4.1);
- wiring that reaches a cell's shapes with no pin label, a short into the cell (3.4.1).

The clean layout has none of these.

**The proof.** `formal/equiv.sh` then proves the written netlist sequentially equivalent to
the RTL, as it does the sign-off netlist. On the laptop the whole check (extraction,
comparison, the controls, the Verilog and the proof) takes about six minutes:
- 354 s with two controls on version 3.4's GDS (SHA-256 `fa61a9b4751419895a7…`), the proof
  alone 288 s;
- 405 s with three on the layout of CI's harden of `8df6243` (3.4.1 review), the proof 253 s.

In CI it runs in the `gds` job after the equivalence of the sign-off netlist, on the GDS
that job built. The first run there took 10 minutes, the proof 426 s (run 47551135006).

**The controls.** Three are drawn into the GDS before the comparison, and each must be caught:
- **one Via1 deleted** from the top cell: the comparison reports net `net11138` split between
  `_21169_.C` and `_21157_.B`, at their places, and the writer refuses the open input;
- **a Metal2 bar** drawn between two neighbouring Via1 landings: the comparison reports three
  nets joined, and the writer refuses the short;
- **a Metal1 bar from a signal to a power rail** (3.4.1), from the Via1 landing of a net with
  one standard-cell driver to the rail at its row's edge, touching no other Metal1 shape. On
  the layout of CI's harden of `8df6243` the comparison reports `net8947`'s pins on VPWR, and
  the writer refuses the nine pins on the power net.

The proof is not their judge. Given the first two faulted netlists, `equiv.sh` neither failed
nor passed in an hour, and a bounded search of 40 steps found no difference. The via's fault
does reach the miter, as one more free input, but it needs a state the first steps from reset
do not reach, like the deep line-unit faults above. The third, read without the power check,
it proves equal, as above. A layout fault is caught by the comparison, which names the net and
its place in seconds, and by the writer. The proof is caught by its own controls (the planted
faults above).

**Scope.** The extraction stops at Metal4; that every one of the sign-off netlist's nets is
found whole shows that none of the chip's wiring lies above it. The standard cells are
abstracted to their Metal1, so devices are not extracted, and a fault inside a cell, below
its Metal1, is LVS's job. The macros are abstracted to their pins, as in the equivalence
proof.

### The Tang Primer FPGA synthesis netlist

The 10 December 2026 bench used the Tang Primer 25K bitstream built from `27b6e49`.
The archived bitstream and the constraints match the bench manifest by SHA-256.
Replaying the Gowin synthesis with the manifest's sources and Yosys 0.69+190 reproduced
the archived `synth.json` byte for byte
(`d2a61b82059bf00399030c08eea1e8ef8be3386ea43ada56600f3b4be0f08cd7`).
[Bench run and input hashes](../fpga/results/2026-12-10-spec-audit/RUNLOG.md).

Three sequential miters use the same clock and reset sequence as `make equiv`.
The first proves the line unit's FSM recoding at its 156 output bits. The second
compares the `ESC_NO_CG` board RTL with the checkpoint just before Gowin flip-flop
mapping. It shares the two SRAM read buses and compares 111 bits, including the
logical SRAM requests, the reset synchroniser output, and the digital pad drives
and enables. The third compares that checkpoint with the archived synthesis
netlist using Yosys's Gowin cell models. It shares the three `SPX9` read buses and
compares 198 bits at the board outputs and block RAM inputs. The I/O pad samples
are free inputs, so the comparison covers every sequence of sampled pin values.

At the block RAMs, the checkpoint check verifies the bypass-read and normal-write modes,
the clock, address and data wiring, byte enables and zero-filled storage. It enumerates
all eight combinations of reset, read and write to verify the enables. The tape occupies
one `SPX9` in 36-bit mode and the program store occupies two in 18-bit mode. The connection
to the single-port SRAM contract uses the documented normal-write and bypass-read
behaviour. [Gowin BSRAM & SSRAM User Guide UG285-1.5E, §3.2 and Figure 3-1](https://cdn.gowinsemi.com.cn/UG285E.pdf).

The FPGA and ASIC wrappers implement the same port contract for 256, 512 and
1,024 words. The inductive proof drives the inferred FPGA SRAM and the vendored IHP
functional model with the same free port inputs. It watches an arbitrary address
from the first write and proves that a read returns the word on the next cycle.
The result holds on idle, write and reset cycles. A simultaneous read and write
stores the write without updating the read result. The IHP model leaves unwritten
contents undefined, so data equality starts at the first write to each address.

The connection from `ESC_NO_CG` logic to the hardened RTL uses the existing gated-bank
proofs G1–G3, the latch-bank proof G4 (`esc_lreg.sby`) and the checks that feed the latch banks their
registered data. The new netlist proofs cover digital synthesis behaviour after
reset. The bench run, placement and routing reports supply the hardware and timing
evidence. These proofs are about that bitstream: the RTL has changed since `27b6e49`
(the full-speed USB receive, and the 3.4.1 fixes), so a bitstream built from it needs the
same run. [Proof results and reproduction](../fpga/results/2026-12-10-spec-audit/FPGA-EQUIVALENCE.md).

## Mutation testing

Proofs and tests are only as good as their power to notice a mistake. Mutation testing
measures that power directly: it plants one fault at a time in a copy of the RTL (a
**mutant**) and checks that some test fails. A mutant that no test kills is either harmless
or a hole in the tests.

`test/mutation/run_mutants.py` runs, for each mutant, the test suites that can see the
mutated file, cheapest first, until one fails: the line unit lockstep (for `esc_line.v`),
the lockstep co-simulation, the core unit tests, the host interface tests, the bus monitor
tests, the chip tests and the firmware-through-the-pins tests. The co-simulation runs the
firmware cases with bus models from the campaign's fixed list; running every firmware case
for every mutant would triple the campaign's time, past what a CI job allows. Its
instruction checker runs too, and a failed check kills the mutant like a failed comparison;
the campaign's figures above are from before the checker was bound, and the campaign
with it bound (`b851a8b`) gives the same counts, suite by suite. The suites
simulate the standard-cell build (`CELLS=yes`), so a mutant of a latch bank's input is
visible.

A mutant that every suite misses is then checked formally against the original RTL with
`formal/equiv.sh`. If no input sequence ever makes any chip output differ, it is
**equivalent**, and no test could kill it. If the proof finds a difference, the mutant is a
hole in the tests and gets a new test. If the proof does not decide within 30 minutes, the
mutant is read against the RTL: it is either a hole, or **excluded** with a written
argument in `run_mutants.py` for why it cannot change behaviour. One mutant's proof finishes,
but too close to that limit for every runner: `escapement_host_const_59eede71`
(`escapement_host.v:271`) was proved equivalent in two runs and undecided after 30 minutes in a
third, on the same `src/`, and alone on a laptop its proof takes 1,164 seconds. It gets 60
minutes (`EQUIV_LIMITS` in `run_mutants.py`); every other mutant keeps 30.

**The harness checks itself.** A mutation campaign can report success for the wrong
reasons, so the harness guards against each way that could happen:

- *A suite that cannot run.* Before any mutant is scored, every suite must pass on the
  unmutated RTL. A suite that fails for a tool or model problem would otherwise fail for
  every mutant and read as a kill.
- *A suite or proof that can only say yes.* Each suite must fail on a **canary**, a fault
  it is known to see, and the equivalence check must prove a rewrite that changes nothing
  and refute one that changes an output.
- *A kill for the wrong reason.* Every kill stores its **evidence**: the failing tests and
  the first assertion or mismatch. A **kill audit** reruns a sample of kills with the
  killing suite alone and reads that evidence.
- *A hang.* A suite still running after three times its own time on the unmutated RTL,
  measured in the same run on the same machine, counts as a kill, so a slow runner cannot
  turn a hang into a pass or a busy runner into a kill.
- *A lost mutant.* A final **reconcile** checks that every selected mutant has exactly one
  result, that every kill names a suite and that every exclusion has its argument. In CI
  the summary job runs it over the merged shards and fails on any miss.
- *A stale mutant.* A run first checks that every selected mutant still applies (a
  hand-written one's text found exactly once, a generated one's line unchanged), and stops
  before any suite if one does not.

The line unit lockstep also counts its own replayed edges and the stray tape reads it makes,
and fails a run that replays fewer edges than it generated.

**Where the mutants come from.** The campaign has 1,027 mutants across the whole RTL
(version 3.4), including the line unit, the bus monitor and the program store. 957 are generated
(`test/mutation/generate.py`). Every synthesisable line outside the verification-only
blocks is scanned for classic fault sites: a comparison or logic operator swapped, an
inversion dropped, an arithmetic operator swapped, a constant changed, an `if` condition
negated, or a register that keeps its value instead of taking an assignment. A site is
chosen when a hash of its file, operator and line text falls under a fixed rate (30%), so
editing one line changes only that line's mutants. A generate condition is not mutated,
because it chooses at elaboration what is built, so its mutant only swaps one equivalent
build for another or trips a build guard. Nor is a parameter passed to a module: a width
changed there stops elaboration, which says nothing about the tests. `--rate 1` takes every
site, 3,199 mutants in all; that run is too long for CI and is made locally, on the lines
that change.

The other 70 are written by hand, each aimed at one feature:

- *Eighteen at the values decided a cycle early.* Six at the queue head's retire flag:
  measured against the current tick instead of the next, the entry behind a retiring head
  never tested, an entry pushed into an empty queue with lead 1 never retiring, a test that
  ignores a retirement emptying the queue, an empty queue tested against a lead nobody
  pushed, and a stop or fault that leaves the flag set. Twelve at the core's registered
  tests: computed for the context committing now instead of next, the lead measured from
  the current tick, the queue tail or the window end taken from the wrong context, a timer
  exactly half the range ahead counted as reached, a deadline 2^31 − 1 ticks ahead refused,
  unsigned comparisons in place of the half-range ones (wrong only across the counter's
  wrap), the lead saturating at 17 bits or one below 0xFFFF, and a deadline equal to the
  queue tail or to the open window's end admitted.
- *Eight at pin bank B:* a DRIVE landing one pin off, a released output going low, a
  context reading the other bank, ownership checked against the wrong bank, a fault that
  keeps its bank B pins, inputs that never reach the synchronisers, a digest blind to bank
  B, and capture ignoring the bank bit.
- *Seven at streaming capture:* a drain writing over unacknowledged records, the hold point
  one record late, TAPE_ACK ignored, arming that keeps the old read pointer, a stream that
  stops at the limit instead of wrapping, a drain that loses the port to the host, and
  debug select 20 not showing the read pointer.
- *Eighteen at the latch banks, mailboxes and debug port:* ten at the latch banks (a bank
  latching another port's data, stale data at START, an entry one behind), three at the
  two-slot mailboxes (a ring head that never moves, a push into the slot the host is
  popping), and five at the shared debug read and its slot counter (a stale field, a wrong
  context, swapped fields, slots one context off).
- *Nineteen original ones:* inverted comparisons, off-by-one deadlines and pointers, a
  dropped polynomial term in the digest, a missing GETI wait, broken tape forwarding,
  capture rule changes and clock-gate enable errors.

**Result: 1,027 mutants, none surviving (CI, version 3.4, `27b6e49`, run 47017327949).**
Version 3.3's campaign, 1,018 mutants (master `c064c22`, run 46333134727), left none
either. (Both runs also ran mutants of proof-only code, which are not counted here: see
mutants in check code, below.) On the commit before that, `798c8b7` (run 46235138844, the same `src/`), one mutant outlasted every
test and its equivalence proof's 30 minutes: `p1_fq`'s reset value, which
is read only when `p1_hit` is set, and `p1_hit` resets to 0. It is excluded with that argument,
and the run's results were reconciled with it (`run_mutants.py --recheck`).

| Outcome | Mutants |
| --- | ---: |
| Killed by the lockstep co-simulation | 436 |
| Killed by the line unit lockstep | 291 |
| Killed by the host interface tests | 113 |
| Killed by the core unit tests | 59 |
| Killed by the bus monitor tests | 23 |
| Killed by the chip tests | 12 |
| Killed by the firmware tests through the pins | 1 |
| Proved equivalent (`formal/equiv.sh`): no chip output can differ | 33 |
| Excluded, each with its written argument in `run_mutants.py` | 59 |

Most exclusions change a reset or start value that nothing reads before it is loaded again,
such as the core's operand registers, line unit fields read only in a mode whose entry sets
them, and the host engine's data and address registers. The rest change logic that acts only
when a queue head is past its deadline, which P2 proves never happens, tape reads whose data
nothing takes, and tie-offs of the SRAM macros' configuration pins. The CI campaign runs in
40 shards, dealt longest first by each mutant's time in an earlier run
(`test/mutation/costs.json`), so that no shard reaches the job's 355-minute limit. Until
master's `8ce77ec` those times were version 3.2's, in which `escapement_host_const_59eede71`
was killed in 113 seconds. Since version 3.3 it survives every suite and its proof takes about
an hour, so the dealer put it last in a shard that already held the slowest proofs, and on a
slower runner that shard reached the limit with it unfinished (shard 1 of master's run
47334052756, on `a94d788`). The times are now those of version 3.4's campaign (run
47017327949), and a mutant given a longer proof limit counts as at least that limit, so its
place no longer depends on how fast an older version killed it.

**The exclusions audited (3.4).** Each of the 60 exclusions was read again against the RTL
and, where possible, proved: 34 by a miter of the unit with and without the mutant
(`formal/xaudit/xaudit.sh`, ABC's signal correspondence and PDR), 11 by a proof that the
mutated register's difference is never read (`formal/xaudit/deadval.sh`, k-induction), 3 by
the tape proof (Y1–Y9) run on the mutant, and 2 by P2. Two arguments were wrong: two
tie-offs of the SRAM macros' delay pins matter after all, and no suite checked them; a new
test, `test_sram_macro_ties`, now pins them. Seven hold but are not proved: three core
mutants checked bounded to 22 cycles, and four BIST tie-offs pinned by the same test. The
last, the host's `dbg_ctx` reset value, is visible only in a READ_DBG word the
specification leaves undefined (a context with no slot, read during a run). Each excluded
entry in `run_mutants.py` now carries its verdict and the command that reproduces it. Of
the new mutants in version 3.4's line unit, 13 are killed, two of them only by the
directed receive tests (`test/line/tb_line_rx_tail.v`), and 1 is proved and excluded.
So version 3.4's 59 exclusions are version 3.3's 60, less the two the new test kills, and
that one. The table above counts version 3.4's run; version 3.3's had 436, 284, 110, 59, 23,
12 and 1 killed, 33 equivalent and 60 excluded. Editing a line changes that line's
mutants, so the two runs' other differences are lines changed between them.

**Mutants in check code (a review after 3.4).** The runs of versions 3.3 and 3.4 also
planted mutants in lines no gate is built from: 47 in version 3.4's run and 21 in version
3.3's edit the bus monitor's own proof blocks (in version 3.4, 38 under `ESC_MON_CHECK` in
`esc_mon.v` and 9 under `ESC_MONH_CHECK` in `esc_core.v`), which synthesis never reads, so
each was proved equivalent, as it could only be. The generator's list of verification-only
macros lacked these two and eight others (the capture, digest, host, tape, park, tripwire,
context-environment and non-interference checks), so it scanned more than the synthesisable
lines the paragraph on where the mutants come from describes. The figures in this document
count only the mutants that change the hardware; with the others, version 3.4's run planted
1,074 (80 proved equivalent) and version 3.3's 1,039 (54). The list now holds every such
macro, a test (`sw/tests/test_mutation_generate.py`) fails on any `ifdef` guard it does not
classify, and on the current RTL the generator yields 957 mutants, each the same as before
the change. Version 3.4's 47 took 90 hours of runner time (their test runs and equivalence
proofs, from the run's own record).

### What earlier campaigns found

Each campaign that left survivors showed a hole, and the holes and their fixes shaped the
harness and the tests as they are today.

- **Version 1.3: nothing read the chip between reset and its first START.** With the tests
  as they were, 57 mutants survived. A host can read every debug select over SPI at any
  time, so a wrong reset value is a visible bug; `test_reset_state` now reads all of them
  after reset. Other holes were edge cases random programs rarely reach (the Z flag of OR
  and AND when the operands' sum wraps to zero, a taken branch at PC 255, the digest after
  a STOP that releases driven pins), a power claim with no test (a one-context program
  reads the program store one cycle in four, and a stopped chip never), and the attention
  pin. Nine new tests killed 29 of the survivors. Writing the reset test also showed that
  the unit testbench never gave reset a falling edge, so a clock-gated register's model
  could stay unknown after reset in simulation.
- **Version 1.4: a simulator can fail every test for the wrong reason.** The first run on
  the standard-cell models scored 710 of 711 killed, which was false: the CI simulator,
  Icarus Verilog 12, gives X on the PDK's cell models, so every co-simulation failed within
  seconds. The baseline check now catches that, and CI builds Icarus 13. The real campaign
  then found two holes, closed with core unit tests: a line unit tape access at a stop
  edge, and a debug read within four cycles of a commit after a stop, which returned the
  value from before that commit.
- **Version 1.5: a timeout decided by the runner, not the test.** Compared mutant by
  mutant, 20 mutants changed category between two runs, every one through the pins suite
  running out of time: the fixed limit was only about 1.3 times what the suite took
  unmutated on a busy runner. Since then each suite's limit is three times its own baseline
  time.
- **Version 1.6: random stimulus too thin for rare configurations.** Seven mutants survived
  without being equivalent, each in a line unit case the lockstep reached too rarely. The
  harness had run that suite with 4 seeds where `make line-test` runs 8, and three cases
  need a configuration the random mix almost never builds. The harness now runs the suite
  exactly as `make line-test` does, and the suite ends with profiled runs in which every
  configuration comes from one profile, such as 10BASE-T's end-of-packet symbol or CAN's
  abort monitor sampling just before a boundary. The earlier seeds drive exactly the
  stimulus they drove before, so no earlier kill changed, and all seven were killed.
- **Version 3: two start values the proof could not decide.** The first version 3 run left
  two survivors whose equivalence proofs ran out of time: `s1` at reset and `cq` at a
  start. Both are reloaded long before anything reads them, and both are argued in
  `run_mutants.py`.
- **Version 3.1: a power bug that no output shows.** A mutant that enabled the tape
  macro on every cycle after reset passed every suite. It changes no output, only the
  macro's read energy, and the chip test for the memories' enables (D-29) watched the
  program store alone; in the 8 × 4 build the tape is the only macro of its kind, so
  nothing watched it. The test now checks both macros: never enabled on an idle cycle,
  enabled for the host's own reads, and neither enabled for the other's. It fails on that
  mutant in every one of 1,999 idle cycles.
- **Version 3.1: a debug select retargeted.** Span widened debug select 7 to carry the
  ninth bit of PC and link, and a curated mutant written for the old layout no longer
  applied, which the harness reports as an error rather than a kill. It was rewritten for
  the new layout. Span's longer program-counter line also gave the generator a new mutant,
  a first-fault record whose tick keeps its old value, which no test killed. The unit test
  that forces a late head to check the tripwires now also reads the first-fault record it
  leaves: the cause, the context and the tick of the edge that saw it.
- **Version 3.2: values that take 2³¹ ticks or 65,536 waits to show.** The gated banks
  rewrote many reset and start lines, and since a generated mutant is chosen by its line's
  text, the first version 3.2 run met mutants no campaign had judged. Fourteen written by hand
  no longer applied to the new code and were retargeted with the same faults. Most of the
  generated ones that survived change a value that nothing reads before it is loaded again:
  reset or clear values whose every reader is qualified by a signal loaded on the same edge
  (the commit stage's instruction and admission flags, the line unit's segment register and
  its TX drive's output enable, the host's command, memory address and first-cycle strobes, a
  capture snapshot left by a disarming CAPT), the fetch and X stages' owners left wrong at
  reset or at a START, which reach the pipeline only after the next edge reloads them, and a
  debug read's byte counter stepped one byte early, which the next byte clears. They are
  excluded with those arguments. Three were holes in the tests:
  - A START that set `exp_seen`. Nothing reads it until a run's first `EXPECT`, which it then
    compares with `lee`, the start timer, so it refuses only a deadline 2³¹ or more ticks past
    the start (since 3.4.2, one so far ahead in the first 2³⁰ ticks), beyond any simulation. `test_start_clears_expect_seen` reaches
    that case in 15 ticks by loading the timer with 0x80000000.
  - A loop counter reset to 1. `test_reset_state` read selects 0 to 8 without the clock edges
    that load the debug port's register (D-41), so for those selects it saw that register's
    own reset value, not the contexts'. It now gives each select the edges a READ_DBG frame
    gives it.
  - A full-FIFO wait count that wrapped after 65,535 instead of saturating, a difference only
    from the 65,536th wait on. `test_fifo_full_wait_saturates` makes about 65,600 of them.

  The second run found two mutants the generator should not have made, both on new lines:
  a width in a module's parameter list, which no longer elaborates, and a comparison in an
  `if` read as an assignment (`if (idx <= idx;`). Parameter lists are now left alone, and
  only a `<=` outside every parenthesis is taken for an assignment (`c005a47`, whose full run left no survivor).
- **Version 3.4.1: the reset program page.** The host loader began selecting page 0
  explicitly for a single-page image, so chip tests using that loader stopped exercising
  the reset default. Shard 39 found that changing the default to page 1 survived the
  suites and produced different outputs in the equivalence check. The host suite now
  checks the reset default before its first `IMEM_PAGE` command.
  [Shard 39 log](https://github.com/parthDOOM/escapement/actions/runs/50041804743/job/154639006001)

## Timing certificates

Hardware enforces the admission rules as firmware runs. The certificate checker,
`sw/escert`, analyses the assembled image and its configuration ahead of time.
It treats the firmware as a timed automaton and runs a zone analysis with
difference-bound matrices, covering all six admission fault subcodes
(MASK, OWNER, PAST, ORDER, OVERLAP and CONFIG).
The static pass gives each context one of two results:

- **CHECKED**, with a lower bound on the scheduling **lead**, the number of ticks by which
  every event is queued ahead of its deadline;
- **POSSIBLE**, when the checker cannot exclude an admission fault.

An optional witness search changes a POSSIBLE result to **REFUTED** when it finds
inputs that replay into the fault, or reports **NOT_PROVEN** when the search finds none.
Only CHECKED certifies the analysed build and configuration under the certificate's
assumptions. MAY DROP identifies a SEND whose admission the checker cannot guarantee.
Protocol behaviour is checked by the separate models and wire tests.

All 107 programs are certified for arbitrary bus timing, in 124 contexts. The result assumes the
analysed configuration, including tape configuration words identified as constant. The certified
minimum leads, in ticks, per context:

| Lead | Contexts | Programs |
| ---: | ---: | --- |
| 1 | 9 | `can_tx_lu`, `mdio_manager`, `puzzle_chip` (contexts 0 and 1), `spdif_tx`, `spi_target`, `spi_tx`, `usb_hid` (context 0), `ws2812_lu` |
| 2 | 5 | `combo_uart_i2c` (context 0), `i2c_burst`, `i2c_ctrl`, `i2c_eeprom`, `oled_disp` |
| 3 | 3 | `can_tx`, `jtag_idcode`, `swd_idcode` |
| 4 | 10 | `cec`, `combo_two_banks` (contexts 0 and 1), `onewire`, `onewire_dev`, `profibus_master`, `ps2_device`, `sent_tx` (context 0), `tm1637`, `ws2812` |
| 5 | 3 | `hd44780`, `xy2_100` (contexts 1 and 2) |
| 6 | 2 | `combo_two_banks` (context 3), `ws2812_gen` |
| 7 | 4 | `combo_two_banks` (context 2), `combo_uart_i2c` (context 2), `pwm_audio`, `spi_ctrl` |
| 8 | 3 | `dshot_tx` (context 0), `sdi12_sensor`, `vga_pong` (context 1) |
| 9 | 29 | `dcc_tx`, `dcf77_tx`, `dmx512_tx`, `em4100_tag`, `ev1527_tx`, `flexray_tx`, `j1850_vpw`, `jvc_tx`, `lin_tx`, `midi_tx`, `modbus_full`, `modbus_rtu`, `nec_tx`, `nec_tx_gen`, `oregon_tx`, `panasonic_tx`, `rc5_tx`, `rc6_tx`, `samsung_tx`, `seven_seg`, `sharp_tx`, `sirc_tx`, `swim_host`, `uart_tx`, `uart_tx_gen`, `usbpd_tx`, `wiegand_tx`, `ws2801_tx`, `xy2_100` (context 0) |
| 12 | 6 | `i2s_tx`, `iso7816_reader` (context 0), `joybus_console`, `mbus_slave`, `ps2_host`, `smbus_host` |
| 13 | 5 | `dali`, `eth_tx`, `lin_resp`, `qi_rx`, `udp_tx` |
| 14 | 1 | `mil1553_rt` (context 0) |
| 15 | 1 | `biss_c` |
| 16 | 1 | `iolink_device` |
| 20 | 1 | `dht22` |
| 21 | 2 | `avr_isp`, `sd_spi` |
| 24 | 1 | `rcmm_tx` |
| 26 | 1 | `dmx512_rx` |
| 28 | 5 | `max7219`, `microwire_93c46`, `nrf24_tx`, `snes_pad`, `spi_flash` |
| 29 | 1 | `ssi_master` (context 0) |
| 32 | 1 | `iso7816_reader` (context 1) |
| 33 | 2 | `hdlc` (context 0), `knx_tx` |
| 40 | 1 | `stepper` |
| 57 | 2 | `servo`, `westminster` |
| 179 | 2 | `combo_uart_i2c` (context 1), `uart_rx` |
| 347 | 1 | `sbus_rx` |
| 376 | 1 | `midi_rx` |
| 692 | 1 | `morse` |
| 1,597 | 1 | `vga_pong` (context 0) |
| no queued events | 19 | `can_rx`, `dshot_tx` (context 1), `eth_rx`, `freq_meter`, `hdlc` (context 1), `i2c_timing`, `logic_analyzer`, `mil1553_rt` (context 1), `nec_rx`, `oled_menu`, `oled_pong`, `oled_text`, `quadrature`, `sent_tx` (context 1), `spi_sniff`, `ssi_master` (context 1), `usb_hid` (context 1), `wiegand_rx`, `xy2_100` (context 3) |

A lead of 1 is enough: the event is admitted and applied on its tick. The line unit's
programs show 1 for a specific reason. A `SEND` that is late is dropped rather than faulted,
and where escert cannot rule out such a drop, the lead it proves for an admitted `SEND` is
only 1 tick. For line unit firmware escert also reports when replies leave: every `usb_hid`
reply has its deadline exactly 72 ticks after the end tick recorded for the packet it
answers (75 ticks between the pins), with a lead
of at least 4 ticks on every path where the host keeps to USB timing ([line unit](19-LINE-UNIT.md)).
`replay.asm` computes its deadlines from captured data, so instead of a certificate it is
checked by the replay tests and by the chip's admission rules.

**Certificates hold at other clocks.** Of version 3.4.1's 91 library programs, 82 take timing
from `CLK_KHZ`. (Round 2's sixteen, which do too, are certified at the builds their cases and
hand-ins use, not swept.) At default protocol rates, 74 of those certify at all four of 33,
33.333, 40 and 50 MHz. Three have a fixed clock: `eth_tx` and `udp_tx` at 40 MHz and low-speed
`usb_hid` at 24 MHz. VGA Pong accepts 25.000–25.175 MHz. Four have discrete clocks: `eth_rx` at
40 or 50 MHz, XY2-100 and MIL-STD-1553B from 40 to 50 MHz in 2 MHz steps, and 2.5 Mbit/s FlexRay
from 25 to 50 MHz in 2.5 MHz steps. The nine other library programs count in ticks or follow
another device's clock. These include the S/PDIF transmitter, whose clock must be 128 × fs × its
cell length, and the puzzle chip, whose limits are expressed in core ticks. Converting programs
to `CLK_KHZ` found two clocks rounded the fast way: JTAG's TCK and SWD's SWCLK half periods were
rounded down, so at 33 MHz they ran 2% and 0.6% above their stated rates; they now round up. It
also found programs that held at 25 MHz by tick count alone. `i2c_ctrl` now waits for each
scheduled SCL fall before re-anchoring its bit timeline, so every edge it schedules follows the
previous one at any clock; `nec_tx` drains its queue before its repeat code's stop burst and
before a 1's long space, gaps of more than 2^16 ticks that escert could not otherwise bound, and
uses a 741 kHz assembly floor. The 741 and 155,346 kHz endpoints both certify. At 155,347 kHz
its slot wait exceeds the 24-bit immediate. The hardware rating is 50 MHz. `westminster`'s 0.65
s rest is added in two halves to fit ADDT's 24 bits. Both NEC programs rebuilt for 33 and 50 MHz
also run a frame through the chip's pins, transmitter through an IR receiver model into the
receiver, on the RTL and on the gate-level netlist.

**The checker found real bugs.** It refuted the I2C controller's stuck-bus timeout, which
released the bus with a lead of −4, and a PS/2 frame that started under the previous
frame's queued events when scancodes arrived back to back. No test had reached either. In
both cases the chip would have refused the edge with an ADMIT fault rather than emitting it
late. Both are fixed, and the old versions are regression tests. Run at other clocks, it
found a third, in `i2c_eeprom` below 20 MHz ([real devices](#real-devices)).

**Register intervals.** escert tracks what it knows about each register as an interval. A
`MOVHI` on a register whose value is unknown gives an interval with its high half known,
and a `LINE` whose operand is known down to bits 31:16 to be a CRC job is a job of 0 to 255
ticks that writes no tape word. `can_rx` needed this while it ran a CRC job over exactly the
frame's length, which the frame's own DLC gives. It now checks the CRC from the register the
reception leaves ([CAN](#the-models-against-their-specifications-timing-tables)), and a
unit test keeps the case (`test_a_crc_job_of_input_dependent_length_is_bounded`).

**Shared units.** A context that uses the line unit or the bus monitor must be the unit's
only user, because the first context to configure it owns it and the others fault. escert
flags a combined image in which two contexts use the line unit, or two use the monitor, as
OWNER. A context that reads the monitor without ever configuring it gets a note instead,
since its reads always return 0.

**The checker is tested, not trusted.** On random co-simulation programs, every CHECKED context
runs on the simulator without an admission fault and with telemetry at or above the bound; the
certificates are compared with the RTL's measured leads on every push; planted timing bugs attack
it (below); and its transfer functions have been read against the simulator's, instruction by
instruction, three times. A `CHECKED` that any of these contradicts is a soundness bug.

### Soundness bugs found in escert

Twenty-seven so far, each fixed, with a test in `sw/tests/test_escert.py` that fails on the old
code. No program in the library was found to fault because of one, except where the table says so;
every program was certified again after each fix. escert is not proved, and the rate at which
reading it still finds bugs is the best measure of what `CHECKED` is worth.

| # | What escert had wrong | Found by |
| ---: | --- | --- |
| 1, 2 | two bugs before the first release | random co-simulation programs |
| 3 | one more | the chip's telemetry, on its first run |
| 4 | a `SEND`, `RECV` or CRC before the context's first CONFIG completes was taken to wait; the chip checks ownership first and faults | planted timing bugs |
| 5 | `GETI` kept the Z known before it, so the branch after it was followed one way only | planted timing bugs (a mutant of `dali` reported as unfinished) |
| 6 | `GETM` had no case, so its register kept the value known before | reading every instruction's case after bug 5 |
| 7 | the two faults a completing CONFIG raises, for a pin not owned and for an invalid block, were not modelled (D-70) | the held-out round: a draft S/PDIF transmitter was certified |
| 8 | a configuration block it could not read as constant was checked at its image value. This hid real faults in `eth_tx` and `udp_tx`, which stored a frame of any length the host sent, over their own configuration; both now refuse such a length | the differential campaign (3.4) |
| 9 | the buffer of a `RECV` whose command is built in registers was not counted as written | the same |
| 10 | with 3.4's receive fix (D-80) a `GETL` can complete up to 12 ticks after the packet ends, not 8 | the same |
| 11 | a `GETI` at its last `SAMPLE`'s deadline waits for that `SAMPLE` to retire | the same |
| 12 | tape words read as constants again, inside a loop, after a store at an unknown address | the same |
| 13 | `GETM` writes Z (D-78) | the same |
| 14 | a `SUB` of two times kept as a plain number, not the 32-bit value the register holds | a review after 3.4 |
| 15 | a `LINE` whose operand is unknown may be a `RECV` into any tape word | the same |
| 16 | after `RXREADY`, `GETM` did not end the reading of Z as `RXREADY`'s answer | the same |
| 17 | after `RXREADY`, a `POP` takes the word that Z spoke of | the same |
| 18 | an extended CONFIG after the first makes an `LDT` wait 16 ticks, not 8 | the review of 23 December 2026 |
| 19 | a `GETL` after `LINE OFF` used the cancelled job's end tick | the same |
| 20 | a `WAITT` or `WAITP` on a timer 2^31 ticks or more away, ahead or behind | the same (and see D-88) |
| 21 | 130 long `ADDT`s in a row wrapped the distance to the queue's tail | the same |
| 22 | a paired context's `LDT` straight after its first CONFIG | the same |
| 23 | a program in page 1 to 3 whose store can change its own configuration: the check read page 0 | the same |
| 24 | a `RET` with no `CALL` goes to address 0 | the same |
| 25 | a second `EXPECT` after 2^31 idle ticks | the same |
| 26 | with its state limits reached, a `POP` that may block was certified as if it never waits | the same |
| 27 | a `RECV` the unit refuses ends at its own commit tick, one earlier than assumed | a random generator written for bugs 18 to 25 |

**The differential campaign.** Random programs are certified and every CHECKED context is run on the
simulator; a refusal, or a lead below the bound, is a bug (`test/cosim/escert_diff.py`). For version
3.4, 15,174 programs from 11 generators found bugs 8 to 13: against version 3.3's escert, 279
CHECKED contexts broke their certificate, and with the fixes, of 7,852, none. The generators had no
second CONFIG, no `OFF`, no pages above 0, and no host silent for long, which is where bugs 18 to 25
were. Two more now write those: of 484 programs certified, none broke its certificate, where the
escert before the fixes fails 9 of its first 179.

### Clock-band refresh after the specification audit

The 16 December 2026 v3.4.1 review sweep ran `escert.band` on all 82
`CLK_KHZ` programs at every integer kHz from 4,000 to 50,000, at their default
protocol rates. Of **3,772,082** program-and-clock combinations, the assembler
accepted **3,009,183**, all **CHECKED**, and refused **762,899**. The certified
intervals matched the previous full sweep for every program. Forty-six programs
accepted every clock in the range. The sweep covers those program builds,
clock frequencies and rate defaults. A different clock or protocol rate needs
its own matching CHECKED certificate.

The checker assembles each clock separately. Where only supported instruction
immediates vary across adjacent builds, it can prove their ranges together.
It splits those ranges or checks single clocks when necessary.

The method is not new. It is behavioural cartography
([André and Fribourg, RP 2010](https://doi.org/10.1007/978-3-642-15349-5_5)), which covers
the integer points of a timed automaton's parameter space with tiles proved together, found
by trying a tile and splitting it, here over a single integer parameter, the clock in kHz.
The zone analysis underneath is the one parametric timed automata are checked with
([Hune, Romijn, Stoelinga and Vaandrager, 2002](https://doi.org/10.1016/S1567-8326(02)00037-1)).
That paper also shows that when each parameter only ever bounds a clock from one side (an
L/U automaton), the set of good parameter values is monotone and its edge can be found
directly. Our programs are not shown to have that form (a wait such as `TBIT - T1H` is a
difference of two parameters), so no floor is inferred: every admitted clock is certified.

Both `lin_tx` and `can_rx` certified all 46,001 clocks individually in this run. To reproduce
the sweep from `sw/` in a shell:

```sh
python -m escert.band \
  $(grep -l CLK_KHZ ../firmware/*.asm | sed -e 's|.*/||' -e 's/\.asm$//') \
  --lo 4000 --hi 50000 --json band-results.json
```

<details>
<summary>Certified and refused clocks by program</summary>

The first and last CHECKED frequencies are endpoints within the swept range.
Some programs have gaps between those endpoints.

| Program | First CHECKED (kHz) | Last CHECKED (kHz) | CHECKED | Refused |
| --- | ---: | ---: | ---: | ---: |
| `avr_isp` | 4,251 | 50,000 | 45,750 | 251 |
| `biss_c` | 17,501 | 50,000 | 32,500 | 13,501 |
| `can_rx` | 4,000 | 50,000 | 46,001 | 0 |
| `can_tx` | 8,750 | 50,000 | 41,251 | 4,750 |
| `can_tx_lu` | 22,000 | 50,000 | 28,001 | 18,000 |
| `cec` | 4,000 | 50,000 | 46,001 | 0 |
| `combo_two_banks` | 19,001 | 50,000 | 31,000 | 15,001 |
| `combo_uart_i2c` | 23,000 | 50,000 | 27,001 | 19,000 |
| `dali` | 4,000 | 50,000 | 46,001 | 0 |
| `dcc_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `dcf77_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `dht22` | 4,000 | 50,000 | 46,001 | 0 |
| `dmx512_tx` | 4,000 | 50,000 | 45,596 | 405 |
| `dshot_tx` | 18,200 | 50,000 | 31,801 | 14,200 |
| `em4100_tag` | 4,000 | 50,000 | 23,185 | 22,816 |
| `eth_rx` | 40,000 | 50,000 | 2 | 45,999 |
| `eth_tx` | 40,000 | 40,000 | 1 | 46,000 |
| `ev1527_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `flexray_tx` | 25,000 | 50,000 | 11 | 45,990 |
| `i2c_burst` | 23,000 | 50,000 | 27,001 | 19,000 |
| `i2c_ctrl` | 23,000 | 50,000 | 27,001 | 19,000 |
| `i2c_eeprom` | 4,000 | 50,000 | 46,001 | 0 |
| `i2c_timing` | 4,000 | 50,000 | 46,001 | 0 |
| `j1850_vpw` | 4,000 | 50,000 | 46,001 | 0 |
| `jtag_idcode` | 16,251 | 50,000 | 33,750 | 12,251 |
| `jvc_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `lin_resp` | 4,000 | 50,000 | 46,001 | 0 |
| `lin_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `max7219` | 15,001 | 50,000 | 35,000 | 11,001 |
| `mbus_slave` | 4,000 | 50,000 | 46,001 | 0 |
| `microwire_93c46` | 15,001 | 50,000 | 35,000 | 11,001 |
| `midi_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `mil1553_rt` | 40,000 | 50,000 | 6 | 45,995 |
| `modbus_full` | 4,000 | 50,000 | 46,001 | 0 |
| `modbus_rtu` | 4,000 | 50,000 | 46,001 | 0 |
| `morse` | 4,000 | 50,000 | 46,001 | 0 |
| `nec_rx` | 4,000 | 50,000 | 46,001 | 0 |
| `nec_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `nec_tx_gen` | 4,000 | 50,000 | 46,001 | 0 |
| `nrf24_tx` | 17,001 | 50,000 | 33,000 | 13,001 |
| `oled_disp` | 23,000 | 50,000 | 27,001 | 19,000 |
| `oled_menu` | 4,000 | 50,000 | 46,001 | 0 |
| `oled_pong` | 4,000 | 50,000 | 46,001 | 0 |
| `onewire` | 4,000 | 50,000 | 46,001 | 0 |
| `onewire_dev` | 4,000 | 50,000 | 46,001 | 0 |
| `oregon_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `panasonic_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `ps2_device` | 4,000 | 50,000 | 46,001 | 0 |
| `ps2_host` | 4,000 | 50,000 | 46,001 | 0 |
| `pwm_audio` | 23,897 | 50,000 | 26,104 | 19,897 |
| `qi_rx` | 4,000 | 50,000 | 46,001 | 0 |
| `rc5_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `rc6_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `samsung_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `sbus_rx` | 4,000 | 50,000 | 46,001 | 0 |
| `sd_spi` | 13,601 | 50,000 | 36,400 | 9,601 |
| `sent_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `servo` | 4,000 | 50,000 | 46,001 | 0 |
| `seven_seg` | 4,000 | 50,000 | 46,001 | 0 |
| `sharp_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `sirc_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `snes_pad` | 4,000 | 50,000 | 46,001 | 0 |
| `spi_ctrl` | 19,001 | 50,000 | 31,000 | 15,001 |
| `spi_flash` | 17,001 | 50,000 | 33,000 | 13,001 |
| `stepper` | 5,000 | 50,000 | 45,001 | 1,000 |
| `swd_idcode` | 20,313 | 50,000 | 29,688 | 16,313 |
| `swim_host` | 33,000 | 50,000 | 17,001 | 29,000 |
| `uart_rx` | 4,000 | 50,000 | 46,001 | 0 |
| `uart_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `uart_tx_gen` | 4,000 | 50,000 | 46,001 | 0 |
| `udp_tx` | 40,000 | 40,000 | 1 | 46,000 |
| `usb_hid` | 24,000 | 24,000 | 1 | 46,000 |
| `usbpd_tx` | 20,000 | 50,000 | 30,001 | 16,000 |
| `vga_pong` | 25,000 | 25,175 | 176 | 45,825 |
| `westminster` | 4,000 | 50,000 | 46,001 | 0 |
| `wiegand_rx` | 4,000 | 50,000 | 46,001 | 0 |
| `wiegand_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `ws2801_tx` | 15,000 | 50,000 | 35,001 | 11,000 |
| `ws2812` | 22,052 | 50,000 | 27,949 | 18,052 |
| `ws2812_gen` | 22,052 | 50,000 | 27,949 | 18,052 |
| `ws2812_lu` | 20,000 | 50,000 | 30,001 | 16,000 |
| `xy2_100` | 40,000 | 50,000 | 6 | 45,995 |

</details>

#### Earlier audit and floor guards

The 11 December 2026 sweep used the `clock-floors` certifier on the firmware from
`6790603`. It covered 38 affected images, including the two combined images that
include changed modules, at each integer kHz from 4 to 50 MHz with default protocol
rates. The assembler accepted 1,324,914 builds and refused 423,124. Of the accepted
builds, 1,299,362 were CHECKED. The LIN transmitter certified at all 46,001 clocks
by checking each build separately.

All 25,552 POSSIBLE builds were at clocks the earlier `clock-floors` sweep had
refused. On the same 38 images, that sweep checked 1,301,764 builds. The audit
gained 6,006 checked builds and refused 8,408 that had checked before. The
`dmx512_tx` bit time has no whole number of ticks in its allowed range at 405 of
those clocks. The Ethernet receiver is rated for 40 and 50 MHz, excluding 3. The
`ws2812_lu` 20 MHz floor is a conservative bound for the updated pulse widths,
excluding 8,000. With that guard bypassed in the simulator, at 14 MHz a one
pulse was 571 ns against its 580 ns minimum. The decoder read both test frames
at 12 MHz and at 19 MHz.

The instruction-set simulator reproduced an admission PAST fault for each of
the three programs below its floor. The assembler now guards the bit or
half-period in ticks. The floor tests certify the first admitted clock and
check that assembly refuses the preceding kHz.

| Program | Former POSSIBLE range (kHz) | First CHECKED clock (kHz) |
| --- | ---: | ---: |
| `can_tx` (250 kbaud) | 4,000–8,749 | 8,750 |
| `combo_two_banks` (500 kHz SPI controller) | 16,251–19,000 | 19,001 |
| `ws2812_gen` | 4,000–22,051 | 22,052 |

A repeat of the 4–50 MHz sweep for these three images checked all 100,200 builds
that checked before and refused the 25,552 formerly POSSIBLE builds. Combining
the repeat with the other 35 images gives 1,299,362 CHECKED and 448,676 refused,
with zero POSSIBLE. The standalone SPI controller, which shares the
`combo_two_banks` guard, separately checked all 31,000 builds from 19,001 through
50,000 kHz and refused the 15,001 lower clocks in the sweep.

The clock-floor port and later review also enforce floors from the certified
tick counts. At default rates the boundary tests checked `dshot_tx` at 18,200 kHz,
`ws2801_tx` at 15,000, `can_tx_lu` at 22,000, `jtag_idcode` at 16,251,
`can_rx` at 3,000, `uart_tx` at 2,247, `modbus_full` at 1,988,
`lin_resp` at 1,335, `rc6_tx` at 1,242, `nec_tx` at 741,
`lin_tx` at 653 and `oregon_tx` at 20. The assembler refuses the kHz
immediately below each boundary. These are individual boundary checks.

### Below-4 MHz clock guards

The follow-up sweep checked the fourteen programs with known below-band gaps
at every integer kHz from 1 to 4,000, with default protocol settings. The new
assembler guards retain all **42,388 CHECKED** builds and refuse **13,612**,
including **10,411** builds the assembler previously admitted without a
CHECKED certificate. The prior 4–50 MHz results still
apply because the new assertions pass throughout that range and leave the
assembled instructions, tape and configuration identical.

PS/2 device mode has two uncertified gaps above its first CHECKED clock,
1,750–1,762 kHz and 1,800–1,812 kHz. The guards exclude both gaps and retain
the certified clocks around them. Existing protocol constraints, including
the DMX512 and DCC timing limits, still apply. Require a matching CHECKED
certificate for the exact image before use.

| Program | First CHECKED (kHz) | CHECKED | Refused |
| --- | ---: | ---: | ---: |
| `cec` | 152 | 3,849 | 151 |
| `dcc_tx` | 268 | 3,733 | 267 |
| `dmx512_tx` | 2,942 | 619 | 3,381 |
| `j1850_vpw` | 360 | 3,641 | 359 |
| `jvc_tx` | 741 | 3,260 | 740 |
| `nec_tx_gen` | 741 | 3,260 | 740 |
| `onewire` | 867 | 3,134 | 866 |
| `panasonic_tx` | 722 | 3,279 | 721 |
| `ps2_device` | 1,738 | 2,237 | 1,763 |
| `rc5_tx` | 738 | 3,263 | 737 |
| `samsung_tx` | 741 | 3,260 | 740 |
| `sent_tx` | 1,667 | 2,334 | 1,666 |
| `sharp_tx` | 703 | 3,298 | 702 |
| `sirc_tx` | 780 | 3,221 | 779 |

### Certificates against measurements

`test/cosim/proof_table.py` (`make proof-table`) sets every certified bound beside the leads
the simulator and the RTL actually measure, so each certificate is tested on every run
instead of trusted. A measured lead below its bound would be a bug in escert or in whatever
measured it, and fails the table. The RTL's leads come from the co-simulation itself: with
`COSIM_PROOF_OUT=file`, `test_cosim.py` records the RTL's telemetry and digest for each
firmware case.

The full proof table before the specification audit has 105 contexts across 85 board-model
and host-traffic cases:

| | Contexts |
| --- | ---: |
| Queued events, so a lead was measured | 86 |
| Measured lead equal to the certified bound, to the tick | 68 |
| Measured lead above the bound (`uart_rx` 183 against 179, alone and as `combo_uart_i2c`'s second context; `xy2_100`'s two axes 8 and 7 against 5, `morse` 908 against 692; `pwm_audio` 12 against 7; `i2c_burst` 6 against 2 in both its cases, and `oled_disp` 6 against 2 in both OLED Pong cases; in the held-out round, `mil1553_rt` 16 against 14, `biss_c` 16 against 15 and `spdif_tx` 14 against 1; on the line unit, `usb_hid` 12, `can_tx_lu` 17, `eth_tx` 13, `udp_tx` 13 and `ws2812_lu` 20, each against 1) | 18 |
| Measured lead below the bound | 0 |
| RTL lead or digest different from the simulator's (the last full RTL run; every case whose firmware the specification audit changed has since matched the simulator again in lockstep) | 0 |

Most bounds are exact, which makes the check sharp: a chip that queued one event a tick
closer to its deadline than escert's worst case would fail it.

The table also runs every shipped program on the simulator in the demo board's environment, with
nothing on the Pmods. That is the environment in which bring-up stage 5 checks the same bounds
on the chip and writes `proof.json` ([bring-up](16-BRING-UP.md#stage-5-firmware-digests)).
There, of 105 contexts in 91 programs, 81 queue events; 51 measure exactly their bound, the
puzzle chip's two among them, and none is below it (run 47551135019). The other 30 are looser
(`i2c_ctrl` 33 against 2, for example), because the inputs that produce the worst case, such as
a device on the bus, are absent. The chip on the FPGA bench gives the same counts. In the
version 3.4 bring-up of 3 December (`fpga/tangprimer25k/results/2026-12-03/proof.json`, with
`westminster` from its own run), 79 of the 103 contexts queue events, 49 measure exactly their
bound and none is below it. In that of 4 December, with the puzzle chip
(`results/2026-12-04/proof.json` and `proof-westminster.json`), 81 of 105 queue events and 51
measure exactly their bound, the puzzle chip's two among them, and none is below it.

**Certificates compose.** Each context issues in barrel slots fixed by the configuration,
so another context can reach it only through data: pins, tape and mailboxes, which escert
already treats as unknown inputs. Firmware certified one context at a time therefore stays
certified when the contexts run together, as long as they own disjoint pins, none writes tape
words that another reads as constants, and each shared unit has one user. The two combined
images in the table certify and measure context by context. Building the table found one
imprecision here: a RET was sent to the return address of every CALL in the image, so in an
image with `nec_tx` and `nec_rx` together the receiver's RET reached the transmitter's
routine. A RET now returns only to the CALLs its own context reaches.

### Planted timing bugs

`test/mutation/fw_mutants.py` (`make fw-mutants`) plants the timing bugs firmware authors
make, one per mutant, in the source of each shipped program: a WAITT deleted, an ADDT
deleted, an ADDT's delay cut to a quarter, or a conditional branch inverted. Mutants are
chosen by hashing each program's source lines and the searches are seeded, so the same
firmware always gives the same table, and editing a program changes only its own mutants.
The whole campaign takes over a day on a laptop, so CI runs it in 24 shards
(`.github/workflows/fw-mutants.yaml`) on each change to the firmware, escert, the simulator,
the assembler, the bus models or the instruction set.

Only a site that plants something is drawn. Each candidate mutant is assembled first, and
one whose image is the program's own is not a mutant: a delay of one tick cut to a quarter
is still one tick, and a line inside an `.if` branch the build does not take is not
assembled at all. Until 3.4 the first kind was drawn, and escert certified it, as it
certifies the program: 17 of version 3.4's 602 certified mutants (run 47016971992) are an
`ADDT 1` whose quarter, rounded up, is 1 again, 12 of them among the 307 with a bench (each
passing it, as the program does). The campaign now leaves
them out, and as a safety net any mutant that still assembles to the program's own image
is reported as INVALID, never counted as certified.

A program whose parameter switches it to other code or other constants is mutated again as
that build (3.4). `spi_target` built with `MODE` 1 polls for the falling edge (the image
`MODE` 2 builds too), and `i2c_ctrl` built with `I2C_KHZ` 100 runs Standard-mode timing.
Each build has its own draw of sites, so the falling-edge polls that only the `MODE` 1
build assembles are attacked as well, its own row in the table, and its own benches: the
SPI target's co-simulation bench in modes 1 and 2 at the rated 76-tick period, and an I2C
write and read back against the target model's Standard-mode checker. Each bench passes its
build unmutated, and fails the default build (`sw/tests/test_fw_mutants.py`), so it checks
what the parameter changes.

Each mutant is certified, and then attacked on the simulator, in a way that depends on the
answer:

- **A certified mutant** gets escert's randomised input search, 12 runs of random pins and
  host words, and then the program's own co-simulation benches: its bus models and host
  script, which drive the protocol much further than random inputs do. A few more benches
  are aimed at paths the co-simulation leaves alone: an AVR that never echoes, with the
  next command already waiting; a SWIM byte refused for its parity, and a SWIM line held
  low by a glitch while the host sends; a CEC frame for another device; a DALI query
  answered; a Modbus server whose receiver picks up noise while it replies; a 1-Wire master
  at the datasheet's timing limits (below). A fault in any
  of these would mean escert certified a program that can fault, and fails the run.
- **A mutant escert could not prove** (NOT_PROVEN) gets the same random search. If that finds nothing, more searches follow in turn:

- the benches;
- a host that never pauses, over a run five times as long on fresh seeds (a deleted WAITT may fault only
  once frames follow each other back to back);
- an aimed bench too long to give every mutant (a DCF77 word that comes more than two seconds late, 54
  million ticks);
- the benches that set the program's clock or tape, each building the mutant its own way.

 A fault in that last search is reported beside
  NOT_PROVEN, never as REFUTED, because a different clock makes a different program. If
  escert certifies that build and it faults anyway, the run fails.
- **A crash** of the checker or the simulator on a mutant is reported as ERROR and fails
  the run, without losing the other results.
- **A mutant that does not assemble**, or that assembles to the program's own image, is
  reported as INVALID and never counted as certified.

The breakdown in this section is from the run at `8050ba3`, before the specification audit
changed 54 of the firmware files; the release's counts follow the table.
With firmware 91 (master's run 47673737354, on `8050ba3`) the campaign planted 840 mutants in
88 programs: every program but the logic analyser, which has no mutation sites, and the two
combined images, whose programs are mutated on their own; `spi_target` and `i2c_ctrl` are
also mutated as their `MODE` 1 and `I2C_KHZ` 100 builds, so the table has 90 rows. The eight
held-out programs gave 95 of them: escert refuted 16, could not decide 5 and certified 74,
none of which faults. The four OLED Pong programs are mutated inside their four-page image,
beside the unmutated other three, so the search attacks the whole system.

| escert's answer | Mutants |
| --- | ---: |
| REFUTED: a fault, reproduced on the simulator with concrete inputs | 203 |
| NOT_PROVEN: a fault not excluded, and none found by the searches | 26 |
| CHECKED: no admission fault for any input | 611 |
| CHECKED, yet a search or a bench made it fault | **0** |

At the v3.4.1 release commit `7c9ee21` the campaign ran 837 mutants. It refuted 187 with
reproducers, left 34 unproved and certified 616. No certified mutant faulted in the checks.
Protocol tests rejected 162 of the 311 certified mutants with a bench.
[Release firmware mutation CI](https://github.com/parthDOOM/escapement/actions/runs/50041804717)

Version 3.4's run (47016971992) planted 824 in 87 programs: 196 refuted, 26 not proven and
602 certified. The 16 more are the puzzle chip's 7 (4 refuted, 3 certified; 11 before its
timing fix of 6 December, which moved its lines and so the sites the hash draws), the two
builds' own 20 (11 of `i2c_ctrl` at 100 kHz: 5 refuted, 6 certified; 9 of `spi_target` in
mode 1, all certified), and 11 fewer in seventeen programs drawn again: sites that plant nothing are no
longer drawn (17 of version 3.4's certified mutants were such, above), lines in an `.if`
branch the build does not take are not assembled, and `i2c_ctrl`'s and `spi_target`'s sources
changed with their new builds. The 26 NOT_PROVEN are the same mutants, line for line, as in
version 3.4's run.

In version 3.3's run, which refuted 196 as version 3.4's did, 161 fell to the random search,
15 to the long search whose host never pauses and 20 to a bench, 11 of those to the aimed
benches.

Version 3.4's run had one mutant more than version 3.3's and three NOT_PROVEN more. `eth_tx` and `udp_tx` were
edited for 3.4, each now refusing a length its certificate does not cover, so their mutants
were drawn again. And escert no longer reads a line-unit configuration block as constant when
the program's own `STT` or a reception can change it (the first of the six bugs the
differential campaign found, above), so two mutants of `eth_tx` and one of `udp_tx` are
NOT_PROVEN for that reason, each with no fault found by any search or bench.

**NOT_PROVEN is never counted as safe.** Of the 26, three are those configuration blocks. Of
the other 23, 12 are located exactly: escert holds a
state at the flagged instruction in which every deadline breaks a rule (escert reports the
first such state, not every state there). Ten of these fault on their bench built at its
own clock or tape, another program than the one judged. The eleventh is escert being
cautious: `usbpd_tx` with the first half of a 1 bit cut to a quarter still queues its
edges faster than the line sends them, so the queue never drains as in escert's state,
and on the bench the flagged instruction always has a lead of 98 ticks or more. No search
or bench made the twelfth, in `modbus_full`, fault. Five more fault on their bench built at that
bench's clock. The other six, one of them also in `modbus_full` and two in the held-out `dht22`
and `mbus_slave`, have a bound that straddles a
rule and no fault found anywhere; they are escert being cautious or faults on a path no search
drove, and the campaign does not tell which.

The aimed benches came from this list. In the earlier run, a mutant escert located exactly
but no search reached marked a path no bench drove: an error, or an answer. A bench aimed
at each refuted five of them at the default build. Running the same mutants through the
unit tests found a test that passed with the firmware faulted: a CEC follower that stops
leaves a frame unacknowledged just as a correct one does when the frame is not its own.
The test now checks the fault register as well.

**Protocol checks.** A CHECKED mutant can still break the protocol while satisfying
the admission rules.
Most inverted branches are of this kind, because escert already follows both directions of
a branch whose flag depends on inputs, so inverting one leaves the same timed paths. For a
certified mutant with a bench, the campaign therefore also records the bench's own
protocol check. Of the 312 certified mutants with a bench, the bus models see the
protocol fail in 159 (at the release commit: 311 and 162; version 3.4's run: 307 and 149; version 3.3: 309 and 151): a frame with a bad CRC, a USB device that never enumerates, a
frame never sent. Every unmutated program passes its benches, so each failure is the
mutant's doing. escert and the bus models catch different bugs, and the campaign shows both.

The first run, on version 1.6, found the one CHECKED mutant that faulted: `udp_tx` without
the ADDT before its first `GETL`, the bug in escert described above. With escert fixed,
that mutant is REFUTED. The campaign has also measured escert's precision. A frame loop
that counted its frames against a tape word made escert forget the bit loop's count inside
it, so a 20-bit frame could look like a 1-bit one and the queue seemed to drain; escert now
keeps loop counts longer than register constants, and that program's bound is exact (8,
as the simulator measures). In programs of many counted loops that keeps too many states,
which three mutants of `eth_tx` and `udp_tx` showed by running out of them; escert then
analyses again with the earlier keys, and those mutants certify. A random test of such frame
loops, at the usual key limits and at tiny ones, checks that every certificate holds on the
simulator.

A later run found a bug in escert that could certify a program that faults: `GETI` kept the Z known
before it (bug 5 [above](#soundness-bugs-found-in-escert)). The guard against incomplete analysis
caught it: with `dali`'s test of the start bit's first half inverted, escert never reached the
receiver's bit loop and said NOT_PROVEN, while on the simulator a short glitch on the bus runs
straight into it. The guard notices a lost path only when the path holds an event site no other path
reaches, so the test kept for this bug has none. Reading every instruction's case for bugs of the
same kind then found bug 6.

The 12 mutants left without an answer in the run on version 3.0 were each followed, to a
path that faults or to escert's caution. That, and the ping bench's program `eth_trx`
([FPGA bench](../fpga/tangprimer25k/README.md)), changed escert's precision in four places:

- **Widening.** At a loop head escert joins the states that come back to it, and after a
  few passes widens the join: a bound that keeps moving is pushed out to the next of a fixed
  list of thresholds instead of being followed pass by pass. The list stopped at 2^16. In
  `servo` with its channel loop's exit inverted, only a full queue holds the loop back, so
  its deadlines run at most two 22 ms frames ahead (about 1.1 million ticks); the next
  threshold was 2^31 - 1, past the half-range horizon, so the lead looked like a deadline
  in the past.
  The list now has landmarks at 2^20, 2^24 and 2^28 as well. Adding every power of two
  instead tripled the states of `xy2_100`.
- **Counted loops in shared routines.** A loop whose counter escert knows has a key per
  pass, so a state comes back to the same key only from outside the loop, from a routine
  called at several sites. Widening such a head after four visits, as for other heads,
  lost `qi_rx`'s bit timing with one ADDT removed; it now waits for eight.
- **Constants at the key limit.** When an instruction has collected too many keys, escert
  forgets register constants so that a frame counter cannot multiply them. It now keeps a
  constant that every key there already holds, which cannot multiply anything: in
  `eth_trx`, the operand that a `MOVI` loads just before a `LINE` stays known.
- **Z at the coarse key.** Past a second limit escert drops the loop counter from the key
  too, and it used to drop Z with it. In `eth_trx`, a state in which a `GETL` saw a
  reception end, with the timer at that end, then joined the states that timed out and took
  their branch as well, to a link pulse scheduled from the stale end. Z has three values at
  most, so it is now kept.

With these, every shipped program certifies with the same bounds as before except `morse`,
whose bound rose from 148 to 692 ticks (the simulator measures 908), and the largest
analysis (`udp_tx`) takes 42,995 states. Four of the 12 now certify: `servo` and `qi_rx`
above, and `vga_pong` and `dali`, each with a WAITT deleted. The campaign's searches and
benches attack each like any other certified mutant, and none of them faults. Five more
fault on benches aimed at them: `avr_isp` with a WAITT deleted, when the next command
arrives while the last RESET pulse is still queued; `swim_host` and `modbus_rtu`, each
with a WAITT deleted, when the line glitches; and `dcf77_tx` with either of two branches
inverted, when a word comes more than two seconds late. The last three, `ps2_device`,
`onewire_dev` and `can_tx`, each with a WAITT deleted, stay NOT_PROVEN: no search or bench
has made them fault.

### How strict the bus models are

A firmware case passes when its bus models report nothing, so a model that cannot fail, or
whose limits no case comes near, would pass broken firmware too. The usual measure of such
a check is mutation analysis of the check itself: plant faults in it and see whether a test
notices ([Jahangirova, Clark, Harman and Tonella, ISSTA 2016](https://doi.org/10.1145/2931037.2931062);
[Schuler and Zeller's checked coverage, ICST 2011](https://doi.org/10.1109/ICST.2011.32) is
a cheaper relative). Most of what it would find here can be read off one run instead,
because the models' checks are comparisons. A report (an append to a list named like
`violations` or `errors`, or a raise) that no test reaches is a check nothing trips. And a
comparison `a < b` moved by d, a limit loosened or tightened by d ticks, changes its outcome
somewhere exactly when some evaluation had |a - b| <= d: recording, for every comparison,
the smallest distance seen on each outcome gives the weak-mutation result
([Howden, IEEE TSE 1982](https://doi.org/10.1109/TSE.1982.235571); [Offutt and Lee, IEEE TSE
1994](https://doi.org/10.1109/32.286422)) for every such edit at once. Weak kills are
necessary, not sufficient: a changed outcome must also reach a verdict.

`test/mutation/judge_probe.py` does this without changing a model file: an import hook
rewrites `sw/escmodels` as it loads, so that each comparison records its outcome and
distance and each report counts its hits. A comparison that decides whether a branch
reports is a guard, with a passing and a failing side; where one helper serves several
limits (`i2c`'s `_viol` checks eight), each calling line gets its own record. It then runs
three things: every co-simulation case with the shipped firmware, the unit tests that
import the models, and the 312 certified firmware mutants that have a bench (from master's
fw-mutants run on `8050ba3`, run 47673737354), recording which checks see each one.

**Can each check fail?** Of the 166 report statements in the 56 models, 43 are reached by
some test or bench and 123 by none: no test shows that those checks can fail, and deleting
any of them would go unnoticed. (Two more are reached by the shipped firmware itself, on
purpose: `lin_resp`'s case expects one unanswered header, and `swd_idcode`'s line reset
sets the protocol error flag.) Of the 100 limit checks that some run evaluates (a `<`,
`<=`, `>` or `>=` whose branch reports, each calling line of a shared helper counted on its
own), the shipped cases reach 63, and 63 have never been seen on their failing side by any
test. The margins say how close the shipped programs run: an
SPI target's MOSI set-up is met with 0 ticks to spare, LIN's break is 0.67 ticks over its
13 bits (the program rounds it up on purpose), DALI's frame ends within 0.19% of its limit,
and `sd_spi`'s start-up clock is 3.9% under 400 kHz. A control for each unreached check,
model by model, is the work this sets out.

**After the specification audit.** A fresh report-only probe of the software suite
and the shipped firmware cases reached 114 of 218 report statements. Targeted
negative tests reached 86 additional statements, leaving 18 open. These figures
count report statements, including sites shared by several limits. The earlier
comparison-margin and firmware-mutant results below come from the pre-audit run.

**What the mutants that pass every bench do.** Of the 312, 159 break a protocol the models
see; 153 pass every bench. Each of those was run beside the shipped program and the pins
compared: 92 drive exactly the same pins at the same ticks (on that bench they are the same
program, and no judge could tell them apart); 1 changes the levels, `spdif_tx` with a
configuration poll's ADDT deleted, which only starts the stream earlier, and the receiver
model checks every transition of it; 60 move edges without changing the levels. Read
against each protocol's specification, most of the 60 are legal (a faster bus clock that
still meets every minimum the part states, a longer gap where only a minimum applies, the
PS/2 device's idle between frames cut from 126 to 89 us where 50 is the floor), and a
guard measured the move. Four were gaps in the judges, now closed:

- **1-Wire presence.** The master model sampled the line once, 70 us after it released the
  reset, so a device answering 8 us after the release passed. The DS18B20 datasheet's
  tPDHIGH is 15-60 us and tPDLOW 60-240 us; the master model now checks both at every
  reset, and `onewire_dev` with its presence delay cut to a quarter fails.
- **1-Wire write slots.** The co-simulation's master writes a 1 with 6 us of low, the
  application note's value, so a device that samples the slot after 7.5 us still reads a
  1; the datasheet lets a master hold a 1 low for up to 15 us and has the device sample
  15-60 us after the edge. A unit test already used 15 us, for Read ROM; the campaign now
  has an aimed bench with it, Read ROM and Search ROM, and `onewire_dev` with the wait
  before it samples the master's slot cut to a quarter (a sample about 8 us after the edge)
  fails there. Since the device's fix below, the same bench also reads with 1 us lows
  sampled at 14 us and recovers for only 1 us after a write 0, the datasheet's other
  limits.
- **Stepper ramp.** The bench checked that the ramp down mirrors the ramp up and the unit
  tests estimated the acceleration from two intervals, so a missing delay inside the ramp,
  the same on both sides, passed. Every ramp interval after the first is now checked
  against constant acceleration (within 3%: AVR446's own recurrence is 2.1% off at the
  second interval and less after) and against the recurrence itself, remainder included,
  as the application note defines it (Atmel AVR446, 8017A, section 3.2.2.1), exactly.
  Four of the five stepper mutants now fail; the fifth only shortens the wait before DIR is
  set for the move, from 359 to 355 ticks, which nothing limits.
- **SD clock.** The card model checked every command's CRC and MOSI's timing but not SCK's
  rate. The SD Physical Layer Simplified Specification (3.01, sections 4.3 and 4.4) has the
  host stay at 400 kHz or less until ACMD41 reports the card ready; the model now checks
  that, and `sd_spi` with its half period cut to a quarter fails during start-up.

**Two programs were wrong.** The same reading found two places where the shipped firmware,
not a mutant, breaks its specification:

- `usbpd_tx` started driving the CC line one unit interval, 3.3 us, before the preamble's
  first bit. The USB Power Delivery Specification (3.0, version 1.1, section 5.8.5) has
  tStartDrive at -1 to 1 us. It now drives 0.5 us before; a test reads the chip's output
  enable (the line level alone cannot show it, since CC idles low) and checks tStartDrive,
  tHoldLowBMC (at least 1 us) and tEndDriveBMC (23 us at most); the old program fails it.
  The certificate is unchanged (lead 9). The USB PD specification audit
  ([27-PROTOCOL-AUDIT](27-PROTOCOL-AUDIT.md)) revisits the waveform against Release 3.3.
  The [13 December FPGA regression](../fpga/results/2026-12-13-v341-regression/RUNLOG.md)
  checked the audited bundle against its model digest and lead bound. The CC waveform
  results come from the digital simulations and their decoders.
- `onewire_dev` missed a read slot in Search ROM when the master held the line low for
  1 us, the datasheet's minimum. After each search bit the device waited for the line to rise, then worked out the next bit, up to about 10 us for the last bit of a byte, and only then watched for the next slot. A master that starts that slot 10 us after a write 0
  (the application note's recovery) and releases it 1 us later had come and gone. Every
  bit had the same gap, only shorter: with 1 us of recovery, the datasheet's tREC, the
  device lost slots in Read ROM too. The device now does that work right after its sample,
  while the slot still has 15 us or more to run, and is watching for the next edge two
  instructions after the line rises; Search ROM also keeps the ROM byte in a register,
  shifted once a bit, instead of shifting it again for every bit. Against a master at
  every datasheet minimum (1 us lows, 1 us recovery, 61 us slots) the device now passes
  Search ROM, Read ROM and Read Scratchpad from 8 MHz to 50 MHz, where the old program
  failed at every clock; with AN126's timing it now works from 4 MHz, the lowest clock it
  builds at, where the old program's Search ROM failed below 20 MHz. The certificate is
  unchanged (lead 4). The FPGA bench's runs of `onewire_dev` are of the earlier image.

**Rerunning.** `python test/mutation/judge_probe.py clean`, then `mutants --fw-mutants
FILE --ref COMMIT` (the JSON of a fw-mutants run and the commit it ran on: mutants of a
program changed since are skipped), `waveforms`, `margins` and `report`; with
`JUDGE_PROBE_DIR` set, `python -m pytest -p judge_probe` records the unit tests. It runs on
the laptop, not in CI. Its figures here are for the models as they stood before the
specification audit below, which changed fifteen of them and added a 10BASE-T transmit
judge.

**After the fixes.** The 305 of the 312 mutants whose program had not changed were run
again with the new checks, before the 1-Wire device's fix and with the aimed bench's 15 us
write-1 only (`usbpd_tx`'s seven are left out, since its source changed with the fix
above). The models then saw 163 of them break a protocol, against 155 before: the eight
more were the four stepper mutants, three of `onewire_dev` and `sd_spi` with its half
period cut to a quarter. One of the three `onewire_dev` catches was the bench's mistake,
not the mutant's: with the wait cut in a slot where the device sends a 0, the device lets
go of the line about 23 us after the edge instead of 45, and the bench's master, which
then sampled reads 24 us after the edge, saw a 1. The datasheet only promises a master the
device's 0 for 15 us, so that mutant is legal; the bench now samples at 14 us, as a master
must, and passes it. That leaves seven real catches:
the four stepper mutants, `onewire_dev` with its presence delay cut and with its sample of
the master's slot made early, and `sd_spi`. No mutant seen before is missed now, and every
shipped program still passes its cases.

**Limits.** This finds the gaps a mutant happens to move an edge into. A limit that a
shipped program breaks where no mutant reaches, as `usbpd_tx`'s was until a mutant shortened
it, shows only when each model is read against its specification's timing table, limit by
limit; that is the next step, below.

### The models against their specifications' timing tables

Each of the 28 bus models below was audited against the published specification of its bus: the
edition and clauses it uses, which of their timing limits it enforces, and limits it omits, with
independent scripts measuring the firmware's waveforms, those limits included. The audit changed
fifteen of the models and added a 10BASE-T transmit judge, and the stricter models found
problems in the firmware, its host side and the assembler, each fixed. The table names the
ones the audit gives a heading of their own; some entries, I2C, 1-Wire and the SD card among
them, also change a program within the entry. The audit itself, bus by bus, is
[27-PROTOCOL-AUDIT](27-PROTOCOL-AUDIT.md).

| Bus | Model | Problems with a heading of their own, each fixed |
| --- | --- | --- |
| I2C | `escmodels.i2c` | — |
| 1-Wire | `escmodels.onewire` | — |
| SPI | `escmodels.spi` | — |
| WS2812 | `escmodels.ws2812` | — |
| DMX512 | `escmodels.dmx` | `dmx512_tx` broke Table 6 at most clocks |
| UART | `escmodels.uart` | `uart_tx` could be more than 1% fast; `uart_rx` lost bytes inside V.14's basic range |
| CAN | `escmodels.can` | `can_rx` needed 5 to 11 idle bits between frames; `can_tx`'s bit was one rounded length |
| LIN | `escmodels.lin` | `lin_tx`'s bit was one rounded length, and its delimiter could be short; `lin_resp` missed legal headers, and at its floor sampled the identifier late |
| CEC | `escmodels.cec` | — |
| DALI | `escmodels.dali` | `dali` took a frame ending in a 0 too early |
| PS/2 | `escmodels.ps2` | `ps2_device` did not listen while it sent |
| PS/2 keyboard | `escmodels.ps2kbd` | — |
| SWD | `escmodels.swd` | — |
| Modbus | `escmodels.modbus` | `modbus_rtu` and `modbus_full` took incomplete frames |
| Low-speed USB | `escmodels.usb` | The keyboard used to answer an overlong token or one whose SE0 ended in K |
| 10BASE-T | `escmodels.eth` | Both transmitters could stop maintaining the link while waiting for the host |
| USB Power Delivery | `escmodels.usbpd` | The transmitter drove the first preamble bit high and could omit the last edge |
| MIL-STD-1553B | `escmodels.mil1553` | — |
| SD card in SPI mode | `escmodels.sdcard` | — |
| STM8 SWIM | `escmodels.swim` | — |
| BiSS C | `escmodels.biss` | — |
| JTAG | `escmodels.jtag` | The assembler allowed half-periods at which the scan could fault |
| DCF77 | `escmodels.dcf77` | — |
| DHT22 | `escmodels.dht22` | Fractional clocks could make the host reject a valid reply |
| 93C46 Microwire | `escmodels.eeprom93` | The fastest builds could silently read the previous bit |
| EM4100 | `escmodels.em4100` | A partial host update could stop the stream |
| SPI flash | `escmodels.spiflash` | The programmer could report a false success after a timeout |
| AVR ISP | `escmodels.avr` | Re-entry sent the first enable command with RESET high |

## Protocol coverage

Each program runs against an independent bus model in `sw/escmodels` on the simulator
(`sw/tests/test_firmware.py`). The 85 firmware cases run 87 of the 91 in lockstep on the RTL
(`test/cosim`): `combo_uart_i2c` and `combo_two_banks` run several programs together, the
OLED cases the four OLED programs, and `gen_cosim.asm` and `nec_ir_cosim.asm` two programs
each at a slower timebase. Of the other four, `logic_analyzer` is co-simulated in a directed
test, `vga_pong` runs through the chip's pins on the RTL and the final netlist,
`modbus_full` runs its extra functions on the simulator (below) while `modbus_rtu` is
co-simulated, and the 16-second `westminster` tune runs only on the simulator.

| Protocol | Firmware | Checked against |
| --- | --- | --- |
| UART 8N1 at 115,200 baud (the rate is one constant) | `uart_tx`, `uart_rx` | Receiver and transmitter models held to ITU-T V.14: `uart_tx`'s rate inside the basic range (+1% to -2.5%) at every clock it builds at, every edge at a whole element, full stop elements; `uart_rx` reading the basic range's corners (fast with the stop 12.5% short, slow, nominal) at every gap from its 30-tick floor, and the extended range from 71 ticks; all 256 byte values, back-to-back frames, ±2% peer baud error; `uart_rx` on a real STM32's output at 1,200 to 921,600 baud (`test_real_devices.py`) |
| SPI controller, modes 0 to 3 | `spi_ctrl` | SPI target model held to a 3.3 V 25AA020A's AC table (clock, chip select, MOSI setup and hold; all four modes on the simulator at 19 to 50 MHz, mode 3 on the RTL) |
| I2C controller, Fast mode and Standard mode (`I2C_KHZ` 100), clock stretching, address NACK | `i2c_ctrl` | I2C target model that flags Fast-mode, or Standard-mode, timing violations against UM10204 rev. 7's Table 11, fSCL and the data valid times among them; the Fast-mode image must fail the Standard-mode check |
| I2C bulk writer, Fast mode, clock stretching | `i2c_burst` | SSD1306 display model written from the datasheet, with the UM10204 Fast-mode timing checks |
| I2C bulk writer's stream mode: a frame taken from the mailbox while the chip runs | `i2c_burst` | The same model; a host slower than the bus (SCL held low, never a short phase), a stream of no words, a NACK mid-stream with the next command still served |
| PWM sound: 8-bit samples at 11,025 a second, eight periods of an 88 kHz carrier each | `pwm_audio` | A receiver written from the format that decodes every sample and checks every rise against its schedule; the extremes 0 and 255; a ring that runs dry plays silence and counts it |
| I2C 24C02 EEPROM target, Standard and Fast mode | `i2c_eeprom` | Scripted controller that checks the target's timing against UM10204 rev. 7's Table 11 (set-up, and data valid time unless the target stretches the clock); page roll-over |
| I2C bus timing checker on the bus monitor ([bus monitor](22-BUS-MONITOR.md)) | `i2c_timing` | A bus model that plants timing faults at chosen clock pulses: every report must be a violation by the waveform's own edges, with its rule, kind and interval, and pulses exactly at each limit pass |
| WS2812, WorldSemi's current table (V5 to V6) | `ws2812` | LED chain model: each high and low against the table, a frame only after the 280 µs reset; sigrok's `rgb_led_ws281x` |
| 1-Wire, open-drain with timed sampling | `onewire` | 1-Wire device model (ROM read; the master's side of the DS18B20 timing table: slot, recovery, write and reset lows, a 0 valid only tRDV) |
| CAN 2.0A transmitter, 250 kbit/s | `can_tx` | Receiving node held to Bosch CAN 2.0 part B: it resynchronises with the SLIO bit timing, destuffs, checks CRC-15 and acknowledges, and measures the sender's rate (within 0.05% at five clocks from the 8.75 MHz floor, 43.5-tick bits among them) |
| PS/2 device | `ps2_device` | PS/2 host model against IBM's Figure 8 (T1 to T5): back-to-back scancodes, a host that inhibits after every frame as a real PC does (50 µs of CLK high before each frame), one that terminates a byte after any of the first ten clocks (the byte comes again whole), and one that asks to send |
| JTAG IDCODE read | `jtag_idcode` | TI SSYA002D and LM3S2678 Table 20-12, and AMD UG570. Tests cover reset from all 16 TAP states, capture and shift edges, the 14-tick TCK half-period floor and back-to-back reads. Sigrok decodes both IDCODEs. IEEE 1149.1-2013 requires purchase or subscription |
| SPI target: a 256-byte 25xx-style memory (READ, WRITE) in the tape, modes 0 and 3 up to 416 kHz, and modes 1 and 2 (`MODE`, 3.4) up to 328 kHz | `spi_target` | SPI controller model that checks MISO setup and hold at every sampling edge (at the rated period in modes 0 and 3, the source's own bound: set up period - 51 ticks, held 36); every edge alignment at the rated period, CS_n rising after every bit, back-to-back frames, in all four modes; the default build on a mode 1 bus must fail |
| NEC infrared transmitter with 38 kHz carrier (repeat codes, extended address) and receiver | `nec_tx`, `nec_rx` | Receiver model that demodulates the carrier and checks frequency, duty and the Linux decoder's timing windows; remote-control model with ±10% clock error; transmitter → IR receiver module model → receiver loopback |
| ARM Serial Wire Debug host: JTAG-to-SWD switch, wake from dormant and TARGETSEL (SWD protocol version 2, multi-drop), DPIDR read, DP and AP reads and writes | `swd_idcode` | SW-DP target model from ADIv5.2 (IHI 0031G): WAIT retries, FAULT and ABORT, read parity errors, no-response back-off, turnaround contention, 8 idle cycles after each transaction; dormant state and multi-drop selection, with RP2040's three DPs on one bus (each selected in turn, and no answer without the wake or with a TARGETSEL that names none) |
| UART and I2C concurrently | `combo_uart_i2c` | Both models at once, on separate contexts |
| PS/2 and JTAG on bank A, SPI and UART on bank B, concurrently | `combo_two_banks` | All four models at once; the bank B ones see only the split pins |
| Westminster Quarters, the hour chime of Big Ben, on a buzzer on bank B | `westminster` | Note decoder at a hundredth of real time: all 17 notes in order, each at its pitch (within 0.2%) and length, and every silence to the tick |
| Logic analyser and replay | `logic_analyzer`, `replay` | Tick-exact replay of a captured UART trace; a too-dense trace is refused; streaming capture past the tape's size on the simulator, the RTL (with a host reading during the run) and through the chip's pins |
| UART and MIDI OUT from timing tables | `uart_tx_gen`, `midi_tx` | UART receiver model at 115,200 and 31,250 baud, holding `uart_tx_gen` to V.14's basic range; asserts keep `uart_tx_gen` inside that range and `midi_tx` inside MIDI's ±1% (CA-033) at every clock either builds at |
| DMX512 from a timing table | `dmx512_tx` | DMX receiver model held to ANSI E1.11's transmitter limits (Table 6): start code and 511 slots, the bit time from every edge, break, mark after break, break to break, at most 513 slots, stop bits high |
| WS2812 from a timing table, colours in the tape | `ws2812_gen` | LED chain model: each high and low against WorldSemi's current table (V5 to V6) |
| NEC infrared from a timing table | `nec_tx_gen` | NEC receiver model: carrier, pulse counts, every burst position |
| Seven-segment animation on the demo board's display | `seven_seg` | Every frame on bank B, in order, to the tick |
| VGA Pong, 640x480 at 59.5 Hz with a 25 MHz core clock, on bank B ([VGA Pong](21-VGA-PONG.md)) | `vga_pong` | A monitor's view of the pins: VESA sync timing, every pixel of two frames against a model of the game, black blanking, 14 game steps against the model and stated outcomes; the first frame through the chip's pins on the RTL and the final netlist, with the telemetry equal to the certificate |
| Pong on a 128x64 SSD1306 OLED over I2C, four contexts with one program page each: display engine, game, text and menu | `oled_disp`, `oled_pong`, `oled_text`, `oled_menu` | SSD1306 model with the Fast-mode timing checks; every picture, the whole display RAM, against a model that draws the screens from the firmware's rules and plays the game |
| CAN 2.0A and 2.0B receiver on the line unit: standard, extended and remote frames, CRC-15 checked from the line unit's CRC register | `can_rx` | Bus model playing frames back to back at Bosch's three bits of intermission from nodes 0.5% and 1.58% slow or fast, at 250 kbit/s, 500 kbit/s and 1 Mbit/s, and at the 12-tick floor; bad CRCs, frames cut by an error flag, DLC over 8 |
| DShot600 for four ESCs from one context, 600 kbit/s exactly (42, 42, 41 ticks per bit), and bidirectional DShot | `dshot_tx` | ESC models that check every pulse width, bit period and CRC; frame period to the tick through host updates; at 24 MHz |
| SENT (SAE J2716) sensor, with or without a pause pulse | `sent_tx` | Receiver model that calibrates from the sync pulse and checks the recommended CRC-4 (and the CRC against polynomial division); frames back to back to the tick, values changing mid-run never mixing frames; the community `sae_j2716_sent` decoder, with a pause pulse |
| HDMI-CEC adapter: follower and initiator | `cec` | CEC device model held to HDMI 1.3's CEC supplement: every bit in its windows, acknowledgement of its own address only, broadcast never driven, line errors notified with a 3.6 ms low, sending with arbitration (the loser follows and acknowledges the winning frame, then retries), retransmission after a refusal or a notified error, Table 4's signal free time before every frame (7 to 10 bit periods after its own, 5 to 7 as a new initiator, 3 to 5 for a retry), a host-set logical address; a real Sony TV and Denon amplifier read block for block as the model reads them |
| DALI control gear (IEC 62386-102 commands and queries) | `dali` | Controller model held to IEC 62386-101 edition 2's tables as Renesas reproduces them: the gear driven at nominal and ±10% bit timing and at the receiver's corners (every half bit 333.3 or 500 µs, alternating, or at random between); levels, OFF, RECALL, queries answered 7.5 ms after the forward frame's last edge, every backward-frame interval inside the transmitter's half and double half bit; no frame taken before its stop condition; other addresses, groups, broadcast |
| USB 1.1 low-speed HID keyboard on the line unit | `usb_hid` | USB 2.0 rev. 2.0, 7.1, Table 7-10 and 8.4: device symbol timing, EOP, packet framing and turnaround. Minimum host gaps, receiver EOP down to 17 ticks, reset, keep-alive, dribble, clock stress and planted controls. Sigrok decodes the packets, and Linux enumerates the simulated chip over USB/IP and receives typed text |
| CAN 2.0A at 1 Mbit/s on the line unit | `can_tx_lu` | CAN bus model held to Bosch CAN 2.0 part B (resynchronises, destuffs, checks the CRC-15, acknowledges, measures the rate) at 40 MHz |
| 10BASE-T Ethernet transmitter: link pulses, preamble, SFD, the CRC-32 frame check sequence | `eth_tx` | IEEE 802.3-2012 clauses 4, 7 and 14. Digital Manchester, minimum frame and gap, TP_IDL and normal link pulses during host pauses, with `ook` and `tshark` as outside judges |
| 10BASE-T Ethernet receiver on the line unit's cell decoder, with both-edge sampling | `eth_rx` | At 50 MHz the test frames decode byte for byte with relative clock offsets of 100 or 200 ppm either way and up to 10 ns of jitter per edge. The tests check the FCS against zlib |
| UDP over IPv4 over 10BASE-T | `udp_tx` | The same line checks as `eth_tx`, plus the IPv4 header and checksum, UDP header and payload, and `tshark` |
| LIN commander frames at 19,200 baud | `lin_tx` | Responder-side model held to LIN 2.2A: break and delimiter of at least 13 and 1 nominal bits, sync, identifier parity, enhanced and classic checksums, header and response maxima, the commander's rate within 0.5%; every edge within half a tick of its place at five clocks from the 653 kHz floor |
| Modbus RTU server: functions 03, 06 and 16, exceptions 01 to 03 | `modbus_rtu` | Client bus model from Modbus over Serial Line V1.02: reads and writes, broadcast, the longest frames, bad frames dropped, gaps between characters (a frame with more than t1.5 inside it dropped, at 19200 and 115200 baud), each reply t3.5 after its request and without gaps over t1.5, parity modes, a slow baud rate and clock error |
| S.BUS receiver: 16 channels, two digital channels, frame-lost and failsafe, decoded into the tape | `sbus_rx` | S.BUS sender model: the flags and the S.BUS2 footer, bad frames dropped, not inverted, back to back |
| Eight RC servo pulses per 22 ms frame, widths from the host in microseconds | `servo` | Every width and the frame period, at 8 and 25 MHz |
| Write-only SPI at line rate on the line unit, every mode, 10 Mbit/s at 40 MHz | `spi_tx` | SPI target model held to a W25Q80DV's AC table: SCK's idle level at CS_n edges, its period and phases, CS_n's setup, hold and high time, MOSI set up before and held after each sampling edge |
| SPI sniffer on the line unit's external-clock receiver, the chip only listening | `spi_sniff` | SPI controller model writing to a target, in every mode: each frame bit for bit from MOSI, frames that open with a 1, a clock of 2 ticks a bit, pauses inside a frame, a long quiet |
| WS2812 from one line-unit SEND | `ws2812_lu` | LED chain model: every pulse against WorldSemi's current table (V5 to V6) |
| Frequency, period and duty by reciprocal counting on the capture unit | `freq_meter` | Exact to one tick per gate; resolution below one tick, a gate across an epoch boundary, a signal too fast for it flagged |
| Quadrature encoder, x4, from capture records | `quadrature` | Forward and back, bursts and the sustained rate, an illegal step and an overrun flagged |
| Sony SIRC, RC5, JVC and EV1527 remotes, NMRA DCC and Wiegand 26 output, from timing tables ([Protocols as data](18-PROTOCOLS-AS-DATA.md)) | `sirc_tx`, `rc5_tx`, `jvc_tx`, `ev1527_tx`, `dcc_tx`, `wiegand_tx` | A receiver model for each; lockstep |
| Philips RC-6 mode 0 infrared from a timing table | `rc6_tx` | RC-6 receiver model and sigrok's `ir_rc6` decoder; lockstep at 8 MHz |
| LIN 2.x responder: break and sync, identifier parity, published IDs answered with the enhanced or classic checksum computed on the chip | `lin_resp` | Commander and frame receiver models (LIN 2.x worked values, a 10-bit break and a bad parity not answered, a commander 2% fast or slow, the response space and its rate within a responder's 1.5%, headers at LIN 2.2A's longest, a break where the identifier is expected, and the sample window at the 1.335 MHz floor) and sigrok's `lin` decoder |
| EM4100 logic-level Manchester waveform at RF/64 | `em4100_tag` | EM4100 Figure 6 and EM4200's compatible mode. Tests cover the header, row and column parity, stop bit and uninterrupted repetition during a split host update. Sigrok's `em4100` decoder and eleven off-air captures check decoding |
| Wiegand panel receiver, up to 64 bits | `wiegand_rx` | Reader model at the interface's limits (20 and 100 µs pulses, 200 µs and 20 ms intervals), a stuck line flagged, and the chip's own `wiegand_tx` on another context |
| USB Power Delivery transmitter: BMC, 4b5b, the CRC-32 computed on the chip | `usbpd_tx` | USB PD 3.3 v1.0 chapter 5. The digital CC judge checks rate and drift, preamble polarity, both EOP tails, drive and release, and the 25 µs minimum frame gap. Zlib checks the CRC and sigrok decodes the packets independently |
| DCF77 ordinary-minute time code | `dcf77_tx` | PTB time code and Figure 5. Checks 100/200 ms marks, one-second cadence, the omitted second 59, fixed bits, BCD, zone bits and parity. Firmware computes parity and repeats a missing frame with an IRQ. Sigrok and two off-air recordings check decoding |
| SD card host in SPI mode: CMD0, CMD8, CMD59, ACMD41, CMD58, CMD17, CRC7 and CRC-16 on the chip | `sd_spi` | SD Part 1 v9.10 and SanDisk's SPI timing table. Initial clocks, rate through readiness, eight fill bytes before R1, slow initialization, delayed and corrupted data blocks, and sigrok's `sdcard_spi` decoder |
| 1-Wire device in the DS18B20 role: presence, Read, Match, Skip and Search ROM, scratchpad, both CRC-8s on the chip | `onewire_dev` | Bus master model at AN126 timing and at the device's limits, with AN187's search; sigrok's `onewire_link` and `onewire_network` decoders |
| AVR in-system programmer (ATmega328P serial downloading) | `avr_isp` | Microchip DS40002061B section 28.8 and Table 29-13. Checks RESET, the enable wait and echo, clock and MOSI timing, low/high page loads, RDY/BSY polling and re-entry. Sigrok's `avr_isp` checks the exchange |
| Qi power receiver communications (Baseline Protocol): differential bi-phase, SIG, ID, CFG, CE, RP8, EPT | `qi_rx` | Power Transmitter model written from Qi v1.3: every bit, parity and checksum, tWake, tStart, CE interval, the spacing after a CE, loss of the Power Signal; sigrok's `qi` decoder |
| SPI NOR flash programmer: JEDEC ID, Read Data, Page Program and Sector Erase | `spi_flash` | W25Q80DV Revision H sections 8.5 and 9.6. Checks per-opcode timing, continuous reads and status, page-buffer wrap, and write refusal after a BUSY timeout. Flashrom replay and sigrok check command behavior |
| MAX7219 LED display driver, chains of up to 8, numbers divided into decimal on the chip | `max7219` | MAX7219 chain model written from the datasheet (packet alignment, tCH, tCL, tCP, tDS, tCSW, tLDCK, code B) and sigrok's `max7219` decoder |
| Stepper motion: STEP and DIR with a linear speed ramp (AVR446) computed on the chip | `stepper` | Step/direction model with the A4988's logic timing; the ramp checked against physics (the acceleration from v² = 2As, to 2%); sigrok's `stepper_motor` decoder |
| nRF24L01+ transmitter (Enhanced ShockBurst: auto-acknowledge, retransmits, MAX_RT) | `nrf24_tx` | Radio model written from the Product Specification (SPI commands, registers, Thce, Tpd2stby, Tpece2csn, time on air, ARD and ARC) and sigrok's `nrf24l01` decoder |
| Morse code keyer (ITU-R M.1677-1) | `morse` | Listener written from the Recommendation: every key-down and gap in dots, to 1%; sigrok's `morse` decoder |
| Samsung32, Sharp and Panasonic (Kaseikyo) infrared from timing tables; Sharp's frame and its inverted partner 40 ms later; Panasonic's vendor code and its parity nibble written in the table, the host word holding the rest | `samsung_tx`, `sharp_tx`, `panasonic_tx` | A receiver model for each, written from the datasheet or the IRMP and IRremote figures: carrier, every burst and space, the data byte's complement, Sharp's pair, both Kaseikyo parities; a planted wrong vendor bit seen; IRMP; lockstep at 2 MHz |
| WS2801 LED chain, clock and data, from a timing table | `ws2801_tx` | Chain model: every bit sampled on CKI's rising edge, 24 bits an LED, the 500 µs latch; at 25, 33 and 50 MHz; sigrok's `spi` and `rgb_led_spi` |
| XY2-100 galvo scanner: clock and sync, the X and Y streams and a frame builder in four contexts, parity on the chip | `xy2_100` | Scanner model from the protocol's timing: every 20-bit frame of both axes and its parity; a host figure with every parity; planted parity and late-data bugs caught; sigrok's `xy2-100`; at every clock from 40 to 50 MHz in 2 MHz steps |
| SAE J1850 VPW (the GM OBD-II bus): pulse widths, start and end of frame, the CRC-8 computed on the chip from a nibble table | `j1850_vpw` | Receiver model from Motorola/Freescale and TI VPW application notes: every pulse's width and polarity, SOF, EOD, the 11-byte limit, the full interframe space before a waiting frame, the CRC against the catalogue's CRC-8/SAE-J1850; planted CRC, pulse and spacing bugs caught; sigrok's `sae_j1850_vpw`; lockstep at 4 MHz |
| Oregon Scientific v2.1 sensor (THGR122NX): Manchester with doubled bits, the reading in BCD, the checksum computed on the chip, the message sent twice | `oregon_tx` | Weather-station model: preamble, sync, every doubled bit, the checksum, negative temperatures and low battery; planted checksum and doubling bugs caught; rtl_433 and sigrok's `ook_oregon`; lockstep at 200 kHz |
| FlexRay static frame at 2.5 Mbit/s: TSS, FSS, a BSS before every byte, header CRC-11 and frame CRC-24 computed on the chip | `flexray_tx` | Receiver model with the specification's bit strobing: both CRCs (checked against the specification's examples), the sync and startup indicators, payload lengths; planted CRC, FSS and BSS bugs caught; sigrok's `flexray`; at every clock from 25 to 50 MHz in 2.5 MHz steps |
| STM8 SWIM host: entry, synchronisation, SWIM_CSR write and reads of up to eight bytes | `swim_host` | ST UM0470 rev. 4, sections 3.2–3.6. Checks the 16 µs entry low, both pulse rates, sync width and the 300 ns quiet time. Tests cover immediate ACK and data handoff, parity and missing targets. Sigrok's `swim` checks entry and the byte transcript |
| MIL-STD-1553B remote terminal (held-out round): Manchester II at 1 Mbit/s, receive and transmit of 1 to 32 words, broadcast and selected mode replies | `mil1553_rt` | Revision B clauses 4.3.3–4.5.2. The controller model checks crossings, parity, status fields and the 4–12 µs response window. The 4 µs command gap is tested after silent receive paths at 40–50 MHz in 2 MHz steps |
| S/PDIF transmitter (held-out round): biphase mark on the line unit, preambles, validity, channel status with its CRCC | `spdif_tx` | Receiver model from EBU Tech 3250 (preambles, parity, the block of 192 frames, validity on underrun); sigrok's `spdif` |
| 93xx46 Microwire EEPROM host, x8 and x16 | `microwire_93c46` | Microchip DS20001749L Table 1-2. Tests cover READ, WRITE, ERASE, ERAL, WRAL, EWEN and EWDS, clock and DI timing at deselection, data sampling at the 16-tick half-period and the busy poll. Sigrok's `microwire` and `eeprom93xx` check the transcript |
| DHT22 (AM2302) sensor host | `dht22` | Aosong V1.0 Table 7. Tests cover the start and retry spacing, 10–200 µs response delay, 40 data bits, checksum and final release at minimum, typical, maximum and random timing. Sigrok's `am230x` checks decoded readings |
| BiSS C encoder master, point to point (held-out round): INIT, process data, CDS, CRC-6 and timeouts | `biss_c` | BiSS C rev. D2 and AN3 rev. E3. Tests cover INIT and error recovery, 80 kHz clock floor, stable line delays up to 40 µs, both timeout types and 1–31 data bits. The fixed sample phase has the measured jitter limit described above |
| PS/2 host on the keyboard port (held-out round): request to send, both directions, parity, the slow host holding CLK low | `ps2_host` | Keyboard model from IBM's PS/2 references, 84F9735 and the 101/102-key keyboard's of October 1990 (T1 to T9 at minimum, typical, maximum and random timing; Echo, Reset, Read ID, Set indicators; a keyboard that looks for a request only every 10 ms and answers 20 ms later); sigrok's `ps2` |
| SNES controller reader (held-out round): latch and 16 clocked bits plus the 17th-bit connection test | `snes_pad` | Pad model from the CD4021B data sheet's 5 V limits (the pad's shift register); sigrok's `spi` |
| M-Bus slave, data link layer (held-out round): SND_NKE, SND_UD, REQ_UD2 with RSP_UD, addresses 254 and 255, 8E1 at 300 to 38400 baud | `mbus_slave` | Master model from "The M-Bus: A Documentation" (telegram formats, check sum, no reply sooner than 11 bit times, faulty telegrams unanswered); sigrok's `uart` |

## The held-out round

Every other program is for a protocol someone chose knowing what the chip could do. The held-out
round takes that choice away ([`heldout/`](../heldout/README.md)). On 4 November 2026, at
version 1.6, a pool of 24 protocols was fixed using public specifications or published interface
references. None was in `firmware/` in the role listed (`pool.txt`); three, the PS/2 host, the
DMX512 receiver and the MIDI receiver, are the other end of a protocol `firmware/` had, and the
PS/2 host was drawn. Eight were drawn with `random.Random(seed).sample(range(1, 25), 8)` and a
fresh 128-bit seed, passed as its hex string (`draw.json`; as an integer it gives a different
eight), and the drawn list, with a 256-bit salt, was sealed: its SHA-256 was committed before
any of the eight was written. `sealed.txt` and `draw.json`, now published, let anyone check the
hash and repeat the draw.

The eight were written on 24 November 2026 on version 3.1 (`cb47436`), with the chip,
assembler and simulator as tagged; `src/`, `sw/esciss` and `sw/escasm` were not changed
while the round ran. Each went
through the same steps: the firmware from the specification, with the section of every
timing number cited; a bus model of the device on the other end, written separately
from the firmware, from the specification, the model conventions of `sw/escmodels/` and
the model's interface (its pins, parameters and the checks it makes). The session was instructed
to use those inputs ([its brief](../heldout/BRIEFS.md)). All 25 planted variants failed
their simulator tests. The eight programs were certified and co-simulated. Six had
sigrok decoders for the simulated pins. Bring-up ran 94 of 94 bundles without a fault
on v3.1. Three held-out programs (`spdif_tx`, `ps2_host` and `mbus_slave`)
were compared by first fault. Their recorded state matched in the v3.4 replay check.
Seven programs passed FPGA capture checks against the simulator, protocol limits or
sigrok, and each inverted-pulse control failed. The Pico W acted as the M-Bus
master at logic level. The 1553B terminal stayed idle during bring-up.

All eight fit within their tested scope using the existing ISA. Timed events
placed edges and `WAITP` handled input-driven timing. Registers and program words
constrained the implementations. Two programs span two
pages, and with four registers the M-Bus slave keeps its state in the tape. Where a bit is
a few instructions the protocol sets a clock floor: 40 MHz for the 1553B terminal,
16 MHz for Microwire at its 500 kHz clock, and for S/PDIF exactly 128 × fs × the cell length,
which is at least 8 ticks.

The round found no bug in the chip. It found the `CONFIG` soundness bug in escert
([timing certificates](#timing-certificates), D-70) and a bug in the simulated bring-up
chip, which dropped the pair-mode bits of `WRITE_CFG` byte 10 so that paired programs ran
unpaired in the bring-up tests. In five of the eight, the first firmware that worked on the
simulator could not be proved as written, and was reshaped until escert could prove it.

The round's checks did miss firmware bugs. In December the specification audit
([27-PROTOCOL-AUDIT](27-PROTOCOL-AUDIT.md)) read every model again against current editions.
It found a bug the round had passed in four of the eight programs, each a case the program's
model did not check either:
- the 1553B terminal accepted an overlong command sync and missed commands at the minimum
  gap;
- the BiSS C master skipped INIT;
- the DHT22 host mistimed its start pulse at fractional clocks;
- the Microwire reader could read the previous bit at 50 MHz with a 2.5 V part.

All four are fixed, and their models now check each case.
[`heldout/RESULTS.md`](../heldout/RESULTS.md) records them after the round's table, with
the new sizes and certificates. The other four programs are the round's images.

The pool itself was chosen, not drawn, and `pool.txt` was fixed on 4 November 2026 and has been in
the repository since 5 November while the hardware went on changing (versions 1.7 to 3.1). The round therefore
shows that the chip takes protocols nobody picked to fit it, not that it takes any protocol.
The seal proves that the eight did not change after the draw. That no hardware change in
that time aimed at them rests on the drawn list having been kept private, which the seal
cannot show.
[`heldout/RESULTS.md`](../heldout/RESULTS.md) gives each protocol's specification, limits,
tests, certificate, co-simulation, judge and bench result.

## Real devices

The bus models and the firmware are written from specifications, and so is everything
that checks them. A shared misreading of a specification would pass every test above.
`sw/tests/test_real_devices.py` therefore meets them with devices we did not design:
logic-analyser recordings from [sigrok-dumps](https://github.com/sigrokproject/sigrok-dumps)
(each file and its source are listed in `sw/tests/data/sigrok/README.md`), played onto the
pins at the chip's tick. Recordings start mid-session and carry real lines: noise, edges
moved by demodulators and by sampling, devices outside their specifications. The models that
judge our firmware's own output are strict; each has an opt-in mode for a real line (`hunt`
for Qi, `real_line` for USB PD, EM4100 and DCF77, `inhibits` for a PS/2 host's own CLK
holds), and the strict defaults are unchanged.

| Device | Chip side | Compared |
| --- | --- | --- |
| STM32F103 (Olimex STM32-H103), "Hello World!" at 1,200 to 921,600 baud | `uart_rx`, 1 to 50 MHz | Every byte, no framing error |
| MTK3339 GPS module, NMEA at 9,600 baud | `uart_rx` | Every sentence's checksum; the same bytes as the receiver model |
| PC (minimalmodbus) polling a Brainchild IO-16DO, Modbus RTU 19,200 8E1 | `modbus_rtu` in the module's place | Replies to functions 3, 6 and 16 byte for byte the module's; exception 01 to the other five |
| Cypress FX2 booting from a 24LC02B (Hantek 6022BE) | `i2c_eeprom` in the EEPROM's place | Every bit on the bus but one (below); SCL never stretched past the FX2's |
| Tektronix TDS 744A internal bus, two X24C02 EEPROMs | `i2c_eeprom` as 0x50, beside the real 0x51 | All 14 transactions bit for bit, at 500 kHz |
| An STM32F103 1-Wire master with two DS18B20s | `onewire_dev` as one sensor, beside the real other | Its presence at every reset, its half of four Search ROMs, both its scratchpad reads with the CRC-8 the chip computes; silent while the other is read (a run without the chip fails the same checks) |
| Microchip MCP2515DM-BM, CAN at 125 kbit/s, 25% and 100% bus load | `can_rx` | Every frame, standard and extended, each passing its CRC-15 |
| NEC remotes (Joy-IT, a ceiling light's 16-bit address, Hama as Matsui) | `nec_rx` | The frames and repeat codes esclearn reads from the same recording |
| 13.56 MHz Wiegand reader | `wiegand_rx` | Both 34-bit frames and their parities |
| Sony TV with Denon and Yamaha amplifiers, HDMI-CEC | `cec` | The 13 frames as the CEC model reads them |
| Rako RSR-DALI controller and a ballast | `dali` | Its 9 forward frames |
| Nexus 5 and a no-name receiver on Qi transmitters | Qi transmitter model | 24 packets, every timing rule (Nexus 5); every packet refused for the no-name one, which keys its bits at 545 µs, outside 2 kHz ±4% |
| MacBook, Pixel, ThinkPad and a ZY12PDS sink with chargers and adapters, USB PD | CC receiver model | 492 messages, every CRC-32 and EOP; sigrok's decoder reads the same, but for one GoodCRC whose edges are skewed |
| An xmore 512 MB SD card and another card read over SPI | SD card model | Its CRC7 on CMD0 and on the CSD, and the CRC-16 of the CSD and of four 512-byte blocks |
| flashrom reading, writing and erasing a Macronix MX25L1605D (FT2232H) | W25Q80DV flash model | All 168 pages read, byte for byte; every status read during 84 page programs and 4 sector erases; the programmed pages and the erased sectors |
| A PS/2 keyboard typing into a PC, passive and inhibiting after every frame | `ps2_device` before a host inhibiting as that PC does; PS/2 host model | The 18 make and break codes, every timing rule (the model); the firmware's frames, each 50 µs after CLK is let go |
| An Arduino UNO driving four cascaded MAX7219s with a published test sketch | MAX7219 chain model | Every packet latched into the chip it is for, and exactly the sketch's three intentional errors flagged |
| OpenOCD through an ST-Link and an FTDI adapter initialising a Nordic nRF51822, and writing 20 words into its RAM | SW-DP target model (which judges `swd_idcode`) | The JTAG-to-SWD select, the line reset and every one of 416 requests: each ACK and the DPIDR as the real part's, every real read parity good; no contention but in reads whose data the model, having no memory, cannot know |
| Eleven EM4100 tags, ten on an RDM630 reader and one on a reader coil | Reader model | Every tag's number and parities; for the ten, the number the RDM630 reports on its own UART |
| Pollin DCF1 receiver off the air, 2 and 30 minutes | DCF77 receiver model | Every minute's time and parities |
| Smoothieware and GRBL step/direction, a tams EasyControl DCC command station, a SENT position sensor | Step, DCC and SENT models | 32,000 steps on each of Smoothieware's axes and back to the start, GRBL's 56,903, each within the A4988's timing; accessory and loco packets with their check bytes; 11 frames with their CRCs |

Three firmware bugs and one model bug came out of this, each now covered by a test that
would fail on the old code:

- **`uart_rx` lost bytes sent back to back below about 100 ticks per bit.** The STM32
  starts each byte straight after a stop bit; the firmware pushed a byte before watching
  the line again and missed the next start edge at 460,800 baud on 25 MHz. It now reads
  the data at bit 7's centre, samples the stop bit separately, and pushes a byte while
  the next one's samples are queued. That version read every gap between bytes from 54
  ticks per bit (460,800 baud at 25 MHz, 921,600 at 50 MHz), and every gap but 2 to 2.8
  idle bits from its floor of 28 (`test_uart_rx_every_gap_from_54_ticks_per_bit`). The V.14
  audit (UART, above) found it short of the basic range and rewrote it; the test still
  passes.
- **`i2c_eeprom` faulted below 20 MHz.** Its 320 ns SDA setup, converted to ticks, fell
  under the 7 ticks its two EMITs need, and escert, run at those clocks, said so. The setup
  now has a 7-tick floor and certifies at every clock from 500 kHz; the 25 MHz image is
  unchanged.
- **`ps2_device` began a frame 2 µs after a PC stopped inhibiting.** The PC in the
  capture holds CLK low after every frame, for 250 µs after a break prefix (F0h) and
  525 µs after other bytes, and a device must see CLK high for 50 µs before it begins
  (IBM's T5: a host may inhibit up to 50 µs after the 11th clock). The firmware waited
  for CLK high only, so a byte queued behind another, as every break code is, started at
  once. It now waits for CLK to stay high 50 µs; the host model checks that rule, and can
  inhibit as that PC does.
- **The flash model cleared WEL when a program or erase began.** The W25Q80DV data
  sheet clears it when the program or erase finishes, and the Macronix part reads
  status 03h while busy. `spi_flash` polls BUSY alone, so its results do not change;
  the model now reads as the data sheet and the real part do.

One more bug, in three receivers, came from measuring the sampling point on the simulator
rather than from a device. **`uart_rx`, `sbus_rx` and `modbus_rtu` sampled 3.5 ticks late on
average, 5 at worst.**

- Each takes the start edge's time from an RDTIME after the WAITP that sees the edge.
  `uart_rx` assumed that RDTIME commits one slot later, but a JNZ sits between the two,
  so it is two slots later. `sbus_rx` and `modbus_rtu` copied its constant.
- With the lag counted, the error is only the slot's quantisation: −1.5 to +1.5 ticks for
  an odd number of ticks per bit, −2 to +1 for an even one.
- In `uart_rx`, the earlier deadline left the back-to-back path too slow at the 28-tick
  floor: the floor's sweep had passed only because the samples came late. That path now
  queues data bit 0's sample straight after setting the time, 12 ticks after the RDTIME
  instead of 32, and the floor's sweep passes. (The V.14 audit later rewrote `uart_rx`. It
  takes the edge as observed − 4 and puts each sample at its own nearest tick, so its
  error is −2 to +1 ticks plus under half a tick of rounding. Its anchor case moved from
  28 ticks per bit to 30, its new floor.)
- `test_receivers_sample_at_the_bit_centre` measures the error for every slot phase, for
  the first byte and one back to back, at each program's default rate and its floor. Its
  negative control puts the old constant back and must see +5.
- The other receivers were checked too. `lin_resp` counted its three instructions
  correctly (−0.5 on average). (The LIN audit later moved its RDTIME straight after the
  WAITP; its edge is now placed −2 to +1 ticks from the true one at its floor, and a test
  holds its samples inside LIN 2.2A's window.) The rest sample in windows of microseconds
  or more, or relative to edges they drive themselves.

Where a real device and the chip legitimately differ, the test says so: the FX2's first
read is at the EEPROM's current address, which the 24LC02B data sheet leaves undefined
at power-up (the real one sent 0x00, the firmware starts at word 0); the GPS capture
starts inside a burst, so the firmware, like the receiver model, finds the framing a
sentence later; the Wiegand reader's notes say 36 bits, and it sends 34.

On the FPGA bench ([`fpga/tangprimer25k`](../fpga/tangprimer25k/README.md)), the chip's RTL
meets live equipment instead of recordings. With a laptop's Ethernet port, `eth_tx` sent 20
of 20 frames that the laptop counted without a receive error, `eth_rx` received the laptop's
own traffic with good checksums, and `eth_trx` answered its ARP requests and pings and echoed
its UDP datagrams. With an RP2040's debug port, `swd_idcode` read both cores' identification
registers, and an outside analyser decoded the same values off the wire. With a laptop's USB
port, `usb_hid` enumerated as a keyboard and typed exactly the line it was given, six times out
of six, and a bench probe did the same at full speed. All of these ran last on the version
3.4.1 release bitstream on 22 December ([the run](../fpga/results/2026-12-22-bench/RUNLOG.md)).

## Outside judges

The bus models that check the firmware were written here, from the same specifications as
the firmware, so a misreading shared by both would pass every test above. The recordings in
[Real devices](#real-devices) guard against that for the devices someone recorded. The
outside judges guard against it for nearly every program: programs written by other people,
mostly libsigrokdecode's protocol decoders (sigrok-cli 0.7.2, the version CI installs), read
the pins and must decode what the test asked for.

`test/cosim/judges.py` (`make judges`) runs each co-simulation case on the simulator,
records every pin's level in every tick as the bus models saw it, writes the levels as a
VCD and runs a decoder stack on it: `uart` (with `midi`, `lin` and `modbus` on top), `i2c`
(with `eeprom24xx`), `spi`, `can`, `ps2`, `jtag`, `swd`, `ir_nec`, `ir_rc5`,
`rgb_led_ws281x`, `wiegand`, `cec`, `dali`, `onewire_link` with `onewire_network`, and
`usb_signalling` with `usb_packet`. The decoded payload must equal what the case's host
or bus model asked for, written into the judge; the judge never reads a bus model's own
decoding. For the OLED Pong cases the decoded I2C writes are replayed into the SSD1306's
addressing, and the picture they leave must be the title, or the court the game model draws.
For a receiver, such as `uart_rx`, `can_rx` or `spi_sniff`, the decoder reads the line the
firmware read, and the case checks that the firmware reported the same frames.
`sw/tests/test_sigrok_judge.py` holds 20 more judges, for programs whose tests live in
`sw/tests`: 14 written earlier (USB Power Delivery, LIN responder, RC-6, EM4100, DCF77, SD
card, 1-Wire device, AVR programmer, Qi, SPI flash, MAX7219, stepper, nRF24L01+ and Morse)
and six in the [held-out round](#the-held-out-round) (S/PDIF, Microwire, DHT22, PS/2 host,
SNES pad and M-Bus).

**Beyond sigrok 0.7.2.** Many protocols have no decoder in that release, so the judges also
use readers that are not sigrok-cli's own, each fetched at a pinned commit by
`test/cosim/outside_decoders.sh` or installed from Ubuntu by CI:

- **libsigrokdecode's current decoders** (commit 71f4514), run on sigrok-cli 0.7.2's runtime:
  `ir_irmp` (the IRMP library, which knows 57 remote-control protocols) for SIRC,
  JVC, Samsung, Sharp and Panasonic; `xy2-100`; `sae_j1850_vpw`; `flexray`; `rgb_led_spi`
  for WS2801; `swim`; `sbus_futaba`; `ook` with `ook_oregon`; `timing` for servo pulses;
  `graycode` for the quadrature encoder; and `pwm` for the frequency meter's test signal and
  for `pwm_audio`'s samples.
- **Two community decoders**, for NMRA DCC (FrightRisk/sigrok-DCC-Protocoll) and for SENT
  (enp6s0/sent-decoder).
- **Wireshark's dissectors** (`tshark`) for 10BASE-T and UDP: `ook` undoes the Manchester
  code, and Wireshark checks the frame's FCS and the IPv4 header checksum the chip built.
- **rtl_433**, the receiver used for real 433 MHz sensors, for Oregon Scientific.
- **rc-switch's receiver**, the Arduino library's own interrupt handler compiled off its
  microcontroller (`test/cosim/rcswitch_rx.cpp` replays the edge times into it), for EV1527.

Two programs are read twice, by readers that share no code: SIRC by `ir_sirc` and IRMP,
and Oregon Scientific by rtl_433 and `ook_oregon`. The second pair caught a weakness in the
test rather than the firmware: the case's rolling code was 0xBB, which reads the same with
its two nibbles swapped, so no reader could tell whether the firmware sent them in the right
order. The case now sends 0x3A. rtl_433 forms the sensor's ID as a weather station does and
reports 58, which is 0x3A; `ook_oregon` prints the nibbles in the order they are sent, low
first, as `a3`.

**Every judge has a negative control.** The same recording with one pulse of a line
inverted, in the middle of the traffic, must fail the judge's comparison: a judge that passes
whatever the pins do proves nothing. The controls caught two judges that compared too
little, and both now compare more: the 1-Wire judge read only the network layer's command,
so it now also compares every bit the master read, and the MAX7219 judge skipped the seven
blanked digits of the set-up.

All 62 judges in `judges.py` and all 20 in `test_sigrok_judge.py` agree, and all 82 controls
fail. Together they cover 79 programs in the v3.4 corpus of 91. The v3.3 baseline
(`798c8b7`) covered 80 of 90. The WS2812 timing audit removed one decoder, for
`ws2812_lu`, and v3.4 added the puzzle chip with its own judges. The other twelve:

- The puzzle chip (`puzzle_chip`): no decoder knows its protocol, which existed only in a
  chip's layout. It has judges of its own, from other people too: the puzzle's waveform,
  and the gate netlist of the puzzle's own layout, recovered from its GDS, simulated beside the
  program and proved equal to its reference model ([the puzzle chip](26-PUZZLE-CHIP.md)).
  CI fetches the puzzle's files at a pinned commit for them and runs both on every change.

- DShot: the only decoder we found carries no licence, so we do not run it.
- The held-out MIL-STD-1553B terminal and BiSS C master: sigrok has no decoder for either
  (`ssi32` is a Bosch SPI message protocol, not the encoder interface).
- `modbus_full` has no co-simulation case of its own: its tests run every test of
  `modbus_rtu`, which the Modbus judge does read, and then its extra functions against the
  Modbus client model (`test_modbus.py`).
- VGA Pong and the chime (`westminster`) have no co-simulation case to record, and the
  seven-segment display's multiplexed digits are not a protocol any decoder reads.
- `i2c_timing` and `logic_analyzer` only measure or record a line the test itself drives.
- `eth_rx` receives the 10BASE-T line the test drives, which its case makes hard on purpose
  (a transmitter 100 ppm fast, each edge moved by up to 10 ns, to exercise the both-edge
  sampler); `ook`, which undoes the Manchester code for the transmitters' judges, cannot
  follow that line.
- `ws2812_lu`: sigrok's `rgb_led_ws281x` reads a bit as a 1 when its high lasts over half
  the bit, a rule of its own, not the datasheet's. WorldSemi's current WS2812B table (V5 of
  2019 to V6 of 2025) allows a 1 at half (T1H and T1L are each 580 to 1,000 ns), and the
  line unit's equal cells cannot do better: a 1 above half with T1L at 580 ns or more, and a
  0 whose low stays at 1,000 ns or less, fit no symbol of up to its eight cells. So its 1s are
  two of four 316 ns cells, which the decoder reads as 0. (`ws2812` and `ws2812_gen` time
  each interval apart and keep their 1s 29 ns or more over half, and the decoder reads
  them; the decoder model checks `ws2812_lu`'s every pulse against the table.)

**On hardware too.** On the FPGA bench, `swd_idcode` debugged a real RP2040 while a logic
analyser recorded the two wires (`fpga/tangprimer25k/swdjudge.py`): the target Pico itself,
running gusmanb's LogicAnalyzer firmware beside its debug port, so neither the recorder nor the
decoder is ours. sigrok's `swd` decoder read every access after the wake-up, 15 in all, off the
real wire exactly as the chip reported it to its host. Each SWCLK phase measured the 640 ns the
firmware is built for, and the control (one SWDIO pulse inverted) fails
(fpga/tangprimer25k/README.md, SWD). The same held on the version 3.4.1 release bitstream on 22
December.

Some of the readers have limits that the judges work around, each written in the judge:

- `ps2` emits a frame only at the next frame's first falling clock edge, and loses that
  edge, so frames sent back to back never all decode. The judge decodes each frame on its
  own, followed by one more clock pulse.
- `dmx512` misreads slots sent back to back, so the DMX judge reads the same line with the
  `uart` decoder as 8N2 frames at 250 kbit/s.
- `sae_j2716_sent` ends a frame only at a pulse longer than 100 ticks, so frames sent back
  to back never end; the judge builds `sent_tx` with a pause pulse (`FRAME_UT` = 400, every
  pause at least 128 ticks). The decoder also works out that 100-tick limit as if its
  samples were 1 µs apart, so the judge reads the recording at 1 MS/s. Every SENT edge falls
  on the 3 µs tick grid, so the coarser rate moves no nibble.
- `can` shows a remote frame's CRC bits as data bytes, so after a remote frame's length the
  judge compares nothing more. The CAN cases send identifier 0x7FF, which Bosch's CAN 2.0
  (part B 3.2.1) forbids (the seven high bits all recessive); the decoder warns about
  it, rightly, and the judge allows that one warning.
- IRMP reports some frames only once the pause after them has lasted long enough (the pause
  is how it tells JVC from NEC), longer than these cases run, so the JVC, Samsung, Sharp and
  Panasonic recordings are extended with idle line.
- rtl_433 accepts EV1527 pulses within ±200 µs of its own figures, which cannot tell a
  correct transmitter from a slightly wrong one at that code's 350 µs unit, so EV1527 is
  judged by rc-switch, whose tolerance is relative to the measured sync pulse.
- `swim` reads the sample rate when it starts, which a VCD gives only later, so its judge
  decodes from a sigrok session file made from the VCD.
- The Oregon Scientific message is sent twice with a gap between, so its controls invert a
  pulse a quarter of the way through the edges, inside the first copy, not in the gap.

## Pads and board

The simulations give every pin zero delay: an output reaches the bus model in the tick it is
driven, and a model's answer reaches the input synchroniser in the tick it changes. A real
chip adds its pads and the board on the way out and on the way back; this section assumes
about 10 ns each way, an estimate, since the pads are not characterised (see the limits
below).
A protocol that drives a pin and then samples the answer it causes, such as SPI's MISO after
an SCK edge, I2C's acknowledge, a 1-Wire read slot or a USB turnaround, loses that round trip
from its margin. One with no margin left would pass in simulation and fail on a board.

`test/cosim/pad_audit.py` (`make pad-audit`) runs every co-simulation case on the simulator
with each pin delayed by k ticks in each direction, for k from 0 to 3, so a round trip costs
2k ticks more than in simulation. A tick is 20 ns at the rated 50 MHz and longer at every
lower clock, so one tick each way already covers 10 ns at any clock the chip runs at. A case
passes at k when its protocol check passes, its board reports no error and no context
faults. A check that measures an exact time allows for the delay: `usb_hid`'s replies must
start exactly 75 ticks after the host's end of packet, plus the round trip.

All 84 cases pass with three ticks each way, so no program needs a slower setting for real
pads. The closest is `spi_target` in SPI mode 3 at its rated 416 kHz (a 60-tick SCK period
at 25 MHz). Each MISO bit reaches the pad 36 to 51 ticks after the rising edge before it, so it
is set up at least 9 ticks ahead of the rising edge that samples it: room for the 2 ticks of
setup the controller model needs and three ticks of pad delay each way. An earlier version
prepared the first data bit of a READ after the last address bit's edge, which put that bit on
the pad up to 55 ticks after the edge and failed at two ticks each way; it now has both
candidate bytes loaded and shifted into place before that edge. The audit also
reports each case's fastest pin: the 10BASE-T transmitters change a pin every 50 ns, the line
unit's SPI every 80 ns, and most programs every microsecond or slower. `vga_pong`, which has
no co-simulation case, changes its colour pins at most once per 40 ns pixel, and the only
inputs it samples are its buttons.

## Timed contracts and admission certificates

[28-CONTRACTS](28-CONTRACTS.md) adds checks that judge a program from outside. A contract states one
operation's rules on the wire, with a source for each number. An oracle runs any image on
the ISS against a peer that makes an independent, worst-case choice on every clock inside
the contract's envelope, and judges only the pins, the mailbox and the IRQ. It accepts both
the hand-written I²C controller and one compiled from the contract, at 50 MHz on the
measured profile and at 25 MHz on UM10204 Fast-mode; it rejects three of the four broken
controls in [I2C-REFERENCE](../fpga/tangprimer25k/I2C-REFERENCE.md) and accepts the fourth,
a sample one tick early that stays inside the data window, which only the decoded-image
check there pins down. A compiler ablation that ignores the peer's data-valid time is still
certified CHECKED by escert and passes a target that answers at once, and the oracle refutes
it on its first run with a replayable witness.

An admission certificate binds an image's words, configuration, tape and declared clock, and
gives an abstract state for every reachable instruction; a 333-line kernel checks that the
states are inductive under the ISA's timing rules and that every event admission meets section
6.2 of the semantics. It accepts both I²C controllers and both generated SPI targets, 39 of the
108 programs in `firmware/` in all (the 107 library programs and the replay player), and none
that escert does not certify. In random runs of all 39, with pins that change or stay quiet and
dense or sparse mailbox traffic, every one of 2,162,220 first commit attempts lies inside its
certified state ([the runs](../contracts/results/2026-12-23/soundness-library.txt)). An earlier
kernel merged the states of different queue depths at a wait, and random programs written on 23
December showed that it admitted some that fault; a certificate now keeps one state for each
depth. The kernel follows the RX mailbox where a program checks it: right after RXREADY, the
edge taken with Z = 0 knows a word is waiting, which only the context's own POP can take, so
that POP commits at once and the lead stays known. The kernel's soundness is tested, not proved.

The generated images also run on the RTL. At the core, every case runs on the ISS through the
oracle and on the RTL with a fresh copy of the same closed-loop peer: 34 directed cases over the
two I²C contracts and both SPI builds, about 470,000 cycles, with equal pin channels, replies,
IRQ and fault flag, and the oracle accepting the RTL run; replaying every run of the oracle's
suites the same way, all 1,614 matched over 22.7 million cycles. Through the chip's pins, with
the image loaded and commanded over the SPI host link, six I²C cases match the ISS from the
first START and four SPI runs on bank B pass the oracle on the RTL. On the v3.4.1 release
netlist all 1,614 runs of the suites pass through the pins four times over, in a zero-delay gate
simulation and with the release's SDF delays at 50 MHz at each of the three corners: 6,456 runs,
none failed ([results](../contracts/results/2026-12-21/contract-pins-full.json)) (`make
contract-rtl`, which CI runs on the RTL on every push; 28-CONTRACTS gives the netlist commands).

## Test suites

| Suite | Tests | Result |
| --- | ---: | --- |
| Software (`make sw-test`): assembler, simulator, certificates, models, firmware against bus models, line unit and USB, tape tools, capture export and SUMP bridge, bring-up script, protocols learned from random, specified and real recordings and receivers generated from their tables, firmware and models against real devices, sigrok's decoders as judges, VGA and OLED Pong, the DOOM console's load model, the site's make-it-late audit, the clock-parameterised firmware at 33 to 50 MHz | 2,738 | Pass ([master test CI](https://github.com/parthDOOM/escapement/actions/runs/50657446552); 2,737 at the release commit `ce3139c`), 7 skipped by design: the five tests of functions only `modbus_full` has, which are not run against `modbus_rtu`, and the microscope's two runs on the netlist read back from a hardened GDS (`MICROSCOPE_*`, [above](#non-interference-under-a-microscope)). Without `sigrok-cli` the sigrok tests skip as well, and without the puzzle's files (`PUZZLE_REPO`, `make puzzle-files`) its six; CI provides both |
| Chip level on the RTL (`make test`) | 12 | Pass |
| Chip level on the final gate-level netlist (`make gl-test`) | 12 | Pass; with SDF timing at 20 ns at the three corners, 12 each |
| Co-simulation and line unit lockstep on the RTL with the standard-cell clock gates and latch banks (`CELLS=yes make cosim-parallel line-test`) | all | Pass |
| Co-simulation (`make cosim`): 200 random programs (191 in the run counted here, 9 refused by the assembler for a tape word written twice; all 200 run since the generator's fix in 3.4.1's review), 100 corner programs (3.4), 85 firmware cases with bus models, directed tests | all | Pass |
| Host interface (`make host-test`) | 29 | Pass |
| Core unit tests (`make unit-test`) | 43 | Pass |
| Bus monitor (`make mon-test`) | 1 | Pass |
| Line unit lockstep (`make line-test`) | 20 runs, 4.0 million edges | Pass |
| Newer firmware (SWD, SPI target, NEC, NEC rebuilt for 33 and for 50 MHz, both pin banks at once, VGA Pong) and a protocol learned from the chip's own capture, through the chip pins (`make pin-test`, `make gl-pin-test`) | 9 | Pass on the RTL and on the final netlist |
| Bring-up script on the chip RTL (`make bringup-test`) | 3 | Pass |
| FPGA bench scripts against the simulated chip (`make bench-test`): bring-up through barepico, pin identification, and the Ethernet, USB, SWD, refusal, learning, held-out, puzzle chip and probe benches | 74 | Pass ([release test CI](https://github.com/parthDOOM/escapement/actions/runs/50208602692), on `ce3139c`) |
| The full-speed keyboard probe of the 22 December bench (`test_usbfs_line.py`, in `make bench-test` since): the 20 December model cases, whole lines through the mailbox against the USB host model, and its certificate | 226 | Pass (locally; 7 min 45 s on six workers) |
| Outside judges: decoders written by others on the co-simulation cases (`make judges`), each with its control; 20 more are in the software tests | 62 | Pass; every control fails |
| Pads and board: every co-simulation case outside round 2 with its pins delayed 0 to 3 ticks each way (`make pad-audit`) | 85 × 4 | Pass |
| Lint (`make lint`, Verilator `-Wall`) | — | Clean |

The chip-level tests drive the real pins: they load firmware over SPI, run it, decode the
protocol on the pins, and compare the execution digest with the simulator's prediction. On
the gate-level netlist, a matching digest checks the predicted execution signature.
RTL lockstep compares individual records. Gate-level simulation without SDF is
zero-delay: it shows that the gates compute what the RTL computes, not how fast. Timing,
at the rated 20 ns and at the default 40 ns, comes from static analysis of the routed
netlist with extracted parasitics at three corners ([physical design](03-PHYSICAL-DESIGN.md)),
and the SDF-annotated runs replay the chip tests with those delays.

## Limits

- **What a receive does with its bits is proved.** The proofs carry a DRIVE all the way
  to the pins: no queue head is ever past its deadline (P2), a head is due exactly on the
  tick its deadline names (D1) and retires then unless its context faults or is stopped on
  that edge, and a retiring DRIVE sets its pins' registers at that same edge (R1). A packet
  is proved the same way: a LINE entry from the unit's owner starts a pending packet at
  retirement (R2). Every boundary of its bits and cells falls on the tick §6.6 gives it
  (T1), and at each the unit writes exactly the levels §6.6 gives (T2). A receive is proved
  as far as its decoded bits: when it starts, when it samples and what bit it decodes (T3).
  What the receiver then does with each bit is proved against a second reference model,
  written from §6.6 alone before the RTL was read: destuffing and the sync hunt (T4), the
  bits it stores, the count and every tape write (T5), and the CRC, the end of the receive,
  its cause and its count (T6). The CONFIG and CRC jobs are proved against a third model
  (`formal/esc_line_job_ref.v`, T7–T9), and the line unit lockstep (`make line-test`) and
  the lockstep co-simulation check all of it again.
- **Nine RTL bugs, found by the proofs or by review and fixed.** No program here reached
  any of them; [06-DECISIONS](06-DECISIONS.md) tells each in full.
  - D-79 (2026-11-29, by T2 and T3, after version 3.2's layout; fixed in 3.3): the cell
    decoder's strobe test, computed in 12 bits, wrapped at a timer of 4,094 or 4,095, so an
    edge was not taken as a strobe (tooth `t3-wrap`, T3 fails at step 23); and with `ext`
    the transmit prefetch test, in 13 bits, read one tape word past a stream of 8,176 to
    8,191 bits, which T2's lemmas no longer allow. §6.6's timer text now says what the RTL
    and the ISS both do.
  - D-80 (2026-11-29, by T5 and T6; fixed in 3.4): a receive that ended within three ticks
    of a word's last bit, before the owner's commit cycle wrote the word, lost it. Only the
    external clock and a cell decoder with S of 1 or less end a receive that soon (and the
    co-simulation's corner seed 1000022, with `diff`). The receive now stays busy until the
    word is written, and a part word goes to the next tape word; tooth `t5-wait` fails T5's
    induction.
  - D-83 (2026-12-13, by review; fixed in 3.4.1): a CONFIG completing invalid at the edge
    where the host stopped its owner still wrote the first-fault record. The stop now wins,
    as in §9 and the ISS; `test_v341_ctx_stop_edges` and FF (tooth `ff-stop`) check it.
  - D-85 (2026-12-13, by review; fixed in 3.4.1): a transmit stopped by `abort` at line bit
    512 or later, possible only with `ext`, reported k mod 512, not min(k, 511). The counter
    now saturates and T2 proves it (tooth `t2-count`).
  - D-86 to D-89 (2026-12-23, by review; fixed in 3.4.2): a packet started at a cancelled packet's
    deadline; a context restart left behind what the old program held; a tick the chip kept, a timer or
    a receive's end, counted as ahead again 2^31 ticks later; and so did the end of an EXPECT window.
    These four were faults of the specification, so the simulator, the RTL and every proof written from
    it agreed. The tests that compare the chip with itself, [above](#runs-of-one-chip-that-must-look-alike),
    look for that kind.
- **The units behind sixteen instructions.** The instruction proof checks what an
  instruction hands the pins, mailboxes, tape, capture unit, line unit and bus monitor, and
  what it reads back from them, but not what those units then do on their own. That rests
  on their own proofs and lockstep tests. For the capture unit the proofs now reach its
  records: what each holds, when it is generated and drained, and how the region ends,
  wraps or overflows are proved against a model of §6.5 (C5, C7 to C13). That a word
  written to the tape then reads back is proved through the port (Y1 to Y8) and for the
  memory macro around the vendor's model, bounded to 10 cycles (Y9). The input history and
  the expectation checker are proved against a model of §6.3 and §6.4 (E1–E3, 3.4.1).
- **Pad timing.** CMOS5L pads are not characterised, so timing claims are made at the
  internal tick, not at the package pins. The pad audit above shows the margin each
  protocol has for them, in ticks, not their delay itself.
- **Metastability** is not modelled probabilistically: inputs pass through a two-flop
  synchroniser, and simulation models it as a two-tick delay.
- **The EEPROM** stretches the clock before each acknowledge, which a real 24C02 does
  not. Against two real controllers (a Cypress FX2 at Standard mode, a TDS 744A's slow
  bus) the stretch never outlasted the controller's own low time; its Fast-mode margin is
  measured against our controller model only.
- **Replay** covers one 2^24-tick epoch (0.67 s at 25 MHz).
- **The hardware bench is an FPGA.** The runs on real pins are on an FPGA bench (on version
  3.4 all 91 programs matching the model and their certificates, the puzzle chip also played
  by the Pico as the puzzle's own tester, 21 of them judged after the
  run by replaying the chip's record on the model, the 16-second `westminster` chime in a
  run of its own; two programs `escert` refutes are refused there where it and the model
  said, with no late or unowned edge reaching a pin; [the bench](../fpga/tangprimer25k/README.md);
  on version 3.4.1's RTL, commit `2a59ae3`, on 13 December, all 91 again, 70 by their
  digest and 21 by replay, [the run](../fpga/results/2026-12-13-v341-regression/RUNLOG.md);
  and on the release RTL at `ce3139c`, on 18 December, all 91 with their lead bounds, 70 by
  digest and 21 by replay, and both refusal controls,
  [the release run](../fpga/results/2026-12-18-v341-regression/RUNLOG.md); and on the same
  release bitstream on 22 December, all 91 again,
  [the run](../fpga/results/2026-12-22-bench/RUNLOG.md)).
  The FPGA has plain flip-flops where the layout has clock gates and latch banks, and block
  RAM where it has the SRAM macros; those parts stay covered by the gate-level suites and
  the equivalence proof.

## In CI

Every check above runs on GitHub Actions whenever something it depends on changes, except
two that are run locally: the firmware through the pins on the gate-level netlist
(`make gl-pin-test`) and the SDF-annotated chip tests. The bring-up script on the chip RTL
(`make bringup-test`) runs in the test workflow's chip job (3.4.1). Lint (Verilator, every warning, and ruff) runs in CI on every
change, as the test workflow's first job. The host, core unit and bus monitor suites run in CI as part of
the mutation workflow's baseline. The
[results page](https://parthdoom.github.io/escapement/#results) shows the latest run of each
workflow on master, with its commit and log, failures included.

On `v341` at `ce3139c`, software recorded 2,737 passes and seven skips. The chip RTL tests
passed 12/12, bring-up passed 3/3, lockstep passed 108/108 on both the behavioural RTL and
standard-cell models, and all 91 firmware certificates were CHECKED. The FPGA bench
scripts passed 74/74 against the simulated chip, and the RTL pin tests passed 9/9. The
earlier CEC mutation fixture failure was fixed by finding its target instruction after
the clock-floor assertion moved it. [Release test CI](https://github.com/parthDOOM/escapement/actions/runs/50208602692)

The formal workflow passed all five jobs. Its 151 tasks comprise 82 main tasks including
49 unbounded core tasks, 57 core checks to depth 20 from reset, and 12 additional
`formal-v2` tasks. All 194 controls produced the expected proof failures, 97 in each
shard. A failure can be a counterexample from reset or a failure of the induction step
on the expected assertion. The first-fault tick control fails from reset at step 6.
[Release formal CI](https://github.com/parthDOOM/escapement/actions/runs/50208602959)

The RTL mutation workflow passed all 40 shards and its baseline, canaries and summary.
Of 1,028 mutants, the suites caught 935, equivalence proved 34 to change no output, and
59 were excluded with written arguments. The repaired host test catches the reset-page
mutant. The clean GDS and firmware mutation workflows first ran at `7c9ee21`, before the
test and proof fixes. [RTL mutation CI](https://github.com/parthDOOM/escapement/actions/runs/50208602752) ·
[GDS CI](https://github.com/parthDOOM/escapement/actions/runs/50041804713) ·
[Firmware mutation CI](https://github.com/parthDOOM/escapement/actions/runs/50041804717)

On master at `7f2d6b0`, after the full-speed USB bench record, the test, GDS and both
mutation workflows passed again. The clean harden rebuilt the same layout: the routed
netlist is byte-identical, and the GDS matches the release GDS once its date fields are
zeroed. It passed shuttle precheck, the gate-level chip tests and both netlist
equivalence checks. The RTL and firmware mutation campaigns repeated the counts above.
Software recorded 2,738 passes and seven skips; the extra test is the full-speed USB host
model's 64-byte DATA packet. No formal input changed after `ce3139c`, so its run above
still covers master. [Master test CI](https://github.com/parthDOOM/escapement/actions/runs/50657446552) ·
[Master GDS CI](https://github.com/parthDOOM/escapement/actions/runs/50657446554) ·
[Master RTL mutation CI](https://github.com/parthDOOM/escapement/actions/runs/50657446628) ·
[Master firmware mutation CI](https://github.com/parthDOOM/escapement/actions/runs/50657446561)

On 18 December the regular FPGA bench at `ce3139c` matched all 91 library programs and
their lead bounds at 25 MHz, with 70 direct matches and 21 matched by replay. Two refusal
controls matched the model's fault records. [Release bench](../fpga/results/2026-12-18-v341-regression/RUNLOG.md)

On 22 December the same bitstream ran every bench but the logic-analyser bridge, last run on
version 3.2, in one session at `c40f133` (no RTL, firmware or tool input changed after
`ce3139c`). Each passed: all 91 library programs again, the refusal controls, learning, the
puzzle chip, `load_checked` over the real host link, the held-out round, Pong, DOOM, probing,
measured I²C and the controller compiled from its contract, the connector replay, SWD, live
reload, SPI targets on the wire, USB at low and full speed, and Ethernet with ping and UDP echo.
[Bench record](../fpga/results/2026-12-22-bench/RUNLOG.md)

| Workflow | Runs on | Checks |
| --- | --- | --- |
| `test` | every push | chip tests on the RTL and the bring-up script on it; the software tests, in a job of their own since a runner half as fast as usual took the two halves together past GitHub's 6-hour job limit (master's `1991c4b`, run 47551135019, twice); timing certificates, lockstep co-simulation with the instruction checker, the certificates against the RTL's measured leads (`proof_table.py`), the outside judges and the pad audit, firmware through the pins; the contract images on the RTL and through the pins (`make contract-rtl`); the line unit lockstep on the behavioural RTL (3.4.1); the co-simulation and the line unit lockstep again on the standard-cell models (Icarus Verilog 13). Held-out round 2 has a job of its own, `round2`, on four runners: its cases in lockstep, their certificates against the measured leads, and its outside judges |
| `formal` | a change to `src/` or `formal/` | five jobs: the properties and covers, the instruction proof among them, with the unbounded core proof as one PDR task per assertion group; the bounded check from reset, one task per assertion group (`make formal-bmc`); the tripwire, line unit, non-interference, tape and digest-from-reset proofs and the monitor's checks from reset (`make formal-v2`); and the planted bugs that must make each fail, in two jobs that take every other one (`make formal-teeth` with `TEETH_SHARD=1/2` and `2/2`) |
| `mutation` | a change to `src/`, `test/` (but the firmware campaign, the outside judges, the puzzle and the microscope), the simulator, the assembler, the bus models, the host library, the instruction set or the equivalence script | the whole mutation campaign in 40 shards on the standard-cell models (Icarus Verilog 13), after a baseline of every suite, with the equivalence check of survivors; the shards are dealt by each mutant's time in earlier runs (`test/mutation/costs.json`), the canaries run once beside them, and the summary requires the canaries and exactly one result per mutant |
| `fw-mutants` | a push to any branch that changes the firmware, `escert`, the simulator, the assembler, the bus models, round 2's cases, the instruction set or the campaign's own files | the firmware mutation campaign (`make fw-mutants`) in 24 shards: every planted timing bug against `escert`, and each certified one attacked on the simulator |
| `gds` | a change to the RTL, the macros or the flow, or to what its gate-level tests run (the chip testbench, the host, assembler, simulator and models they use, the instruction set and their two firmware programs) | LibreLane layout, then in the same job the Tiny Tapeout precheck, chip tests on the gate-level netlist, and that netlist against the RTL of its commit (`formal/equiv.sh`); then the GDS read back with KLayout, compared with that netlist and proved equal to the RTL, after its three controls (`formal/gds_equiv.sh`) |
| `equivalence` | by hand, after a change to the proof alone | the newest harden on the branch with the same `src/` against the RTL (`formal/equiv.sh`) |

The site's build reads the latest completed master runs and their available job summaries
(`site/tools/ci_results.py`). It reports when a newer run is in progress and shows the
inline equivalence step of the same layout run, including skipped or unavailable results.
The bounded-check summary distinguishes fresh passes from reused passes. A software test
(`sw/tests/test_ci_summary.py`) keeps the list of `make formal-props` tasks in the summary
equal to the Makefile's (the 3.4.1 review found 14 missing tasks). The formal jobs and
netlist proof use the OSS CAD Suite release pinned in `scripts/versions.txt`. The netlist
proof uses the standard-cell Liberty of the pinned PDK.

The workflows share the repository's 40 runners, which GitHub hands out in the order jobs
are queued. The checks that decide a change (`test`, `formal`, `gds`, `docs`) are queued
first; the two mutation campaigns queue their shards from a short plan job just after them
and fill every runner left, and a campaign skips a commit that has already passed it in
another run, as when a tested branch is fast-forwarded to master. A newer push to a branch
cancels that branch's runs; on master every run completes (D-69).

## Rerunning

```sh
COSIM_CASES=main make sw-test cert test cosim-parallel host-test unit-test lint   # simulation and certificates
COSIM_CASES=round2 make cosim-parallel JOBS=4                    # held-out round 2's cases: hours, some 450 bytes of memory a tick in each simulator (CI: four runners)
make proof-table fw-mutants                                      # certificates against measurements; planted timing bugs
make judges pad-audit                                            # sigrok's decoders as judges (needs sigrok-cli); pins delayed
make pin-test bringup-test                                       # newer firmware through the pins; bring-up script
make gl-test gl-pin-test                                         # the same chip-level checks on the gate-level netlist
CELLS=yes make test cosim-parallel                               # the RTL with the real clock-gate and latch cells
make formal-quick                                                # bounded core check, covers, ahead, never-late, clock gate, latch bank, host and X1-X10, monitor, instructions, tape, digest
ISA=no make cosim-parallel                                       # the co-simulation without the instruction checker (a quarter faster)
make formal JOBS=8                                               # adds the unbounded core proof (CI's first formal job)
make formal-v2 formal-teeth                                      # tripwires, line unit from reset, non-interference, tape, digest and monitor from reset; planted bugs (TEETH_SHARD=1/2: every other one)
make formal SKIP=1                                               # while iterating: skip proofs whose inputs match their last PASS (never for a release)
make equiv                                                       # final netlist equals the RTL (~6 min)
make gds-equiv RUN=runs/wokwi                                    # GDS read back = sign-off netlist = RTL, three controls (~7 min; Python with klayout)
make microscope RUN=runs/wokwi                                   # which contexts reach each flip-flop and latch (~7-13 min)
make puzzle-files && make puzzle-proofs                          # the puzzle chip's files fetched and rebuilt, its proofs and controls (~5 min)
CELLS=yes make mutation JOBS=8                                   # mutation campaign, 8 mutants at a time (hours; CI: 40 shards dealt by cost)
```

The suites run in parallel where they can: `sw-test` uses every core when pytest-xdist is
installed, `cosim-parallel` splits the random programs and the firmware runs across `JOBS`
simulators from one build (without `COSIM_CASES` it runs round 2's 80.6 million ticks too),
`formal` proves the core's assertions as parallel tasks, and the mutation campaign runs `JOBS`
mutants at once.

Every simulation target also runs on Verilator with `SIM=verilator` (5.036 or later).
Icarus stays the default and the reference; CI uses it (version 13: the distribution's
12.0 gives X on the PDK's cell models). Measured on one machine for version 1.3, both
simulators passing every suite:

| Suite | Icarus | Verilator |
| --- | ---: | ---: |
| `bringup-test` | 985 s | 140 s |
| `cosim` (one process) | 193 s | 57 s |
| `cosim-parallel JOBS=8` (version 1.3's cases; today's `main` takes far longer) | 63 s | 30 s |
| `pin-test` | 149 s | 40 s |
| `test`, `host-test`, `unit-test` | 3–24 s | 12–19 s (mostly compilation) |
