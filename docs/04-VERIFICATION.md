# Verification

The claims checked here:

- **Queued events retire on their deadline ticks.** A stop or fault can cancel an
  event, and SEND can drop an out-of-range request at admission.
- **CHECKED excludes admission faults under the certificate's assumptions.** Each
  certificate covers the analysed build and configuration.
- **The checked netlists match the RTL.** Sequential equivalence checks the named
  netlists under the documented memory assumptions.

The checks are independent of each other, so each can catch what another misses:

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

The results are version 3.4.2's unless a row names another version, and [In CI](#in-ci) links the runs. Earlier
versions' results are in their release tags, in the [bench records](../fpga/results/) and in the [version 3.4
chain](../asic/reports/v3.4-chain.md), which ran every check in turn and lists each proof and planted bug with its time.

| Check | Result |
| --- | --- |
| Formal proofs | 162 passing tasks including all 53 instructions against the specification; all 207 planted bugs make their proof fail, 123 with a counterexample from reset and 84 in the induction step ([formal CI](https://github.com/parthDOOM/escapement/actions/runs/51469330037)) |
| Netlist against RTL | Sequentially equivalent, 337 output bits compared |
| GDS read back (cells by their shapes) | The same 132,730 cells, 131,245 pins and 41,723 nets as the v3.4.2 sign-off netlist, and sequentially equivalent to the RTL; a deleted via, a Metal2 short and a short to power are each caught ([below](#the-netlist-read-back-from-the-gds)) |
| Lockstep co-simulation | 200 random programs, 100 corner programs and the firmware and directed cases, on the behavioural RTL and again on the standard-cell build, and round 2's cases on the behavioural RTL: no difference, and the instruction checker satisfied on every commit ([run](https://github.com/parthDOOM/escapement/actions/runs/51469330070)) |
| Timing certificates | 107 of 107 programs certified, 124 contexts, none possible, unknown or refused. The lead measured on the RTL equals the bound in 69 of 86 contexts of the shipped programs' cases and in 99 of 105 of round 2's, and is never below it ([run](https://github.com/parthDOOM/escapement/actions/runs/51469330070)) |
| Mutation testing | 1,045 planted RTL faults: 948 caught, 35 proved equivalent, 62 excluded with an argument, none left ([RTL mutation CI](https://github.com/parthDOOM/escapement/actions/runs/51469330011)); version 3.4.1: 1,028, 935, 34 and 59 |
| Outside judges | decoders written by other people agree on 79 of the 91 programs outside round 2, and every control fails ([run](https://github.com/parthDOOM/escapement/actions/runs/51469330070)). The puzzle chip's own waveform and the netlist recovered from its layout agree with its emulation ([the puzzle chip](26-PUZZLE-CHIP.md)) |
| Planted firmware bugs | 1,024 timing bugs: 234 refuted with a reproducer, 35 not proven, 755 certified, none certified that faulted ([run](https://github.com/parthDOOM/escapement/actions/runs/51469330048)) |
| Held-out round | eight protocols drawn at random from a public pool by a sealed draw, written on version 3.1, each certified, co-simulated and judged where a decoder exists. Seven were judged on the FPGA bench, M-Bus with a live master and the other six with no device attached; the S/PDIF per-frame packet is certified only as MAY DROP. The December specification audit later found and fixed a bug in four of them ([below](#the-held-out-round)) |
| Pads and board | every firmware case outside round 2, 85 of them, still passes on version 3.4.2 with its pins up to three ticks slower each way ([run](https://github.com/parthDOOM/escapement/actions/runs/51469330070)) |
| Held-out round 2 (written on 3.4.1) | the pool's other sixteen, in simulation, each program and its tests written in the same session: certified at every build handed in, 96 cases on the simulator and in lockstep with the RTL (and again on version 3.4.2, [run](https://github.com/parthDOOM/escapement/actions/runs/51469330070)), two marked FAIL for a control they miss. Of 186 planted timing bugs escert refused 48 and certified 138, none of which faulted; the bus models caught 85 of those. A review found faults in the programs afterwards, now fixed ([results](../heldout/round2/RESULTS.md)) |
| Timed contracts (simulation) | a second I²C controller compiled from a contract passes 740 oracle runs against a hostile peer, as does the hand-written one; a rate the template cannot reach is refused with its bound; SPI READ targets pass at their bound and are refused just above it; an admission kernel accepts 39 of 108 programs, none that escert does not certify; a live package reload leaves the other package's pins identical; the generated images match the ISS on the RTL, and all 1,614 runs of the oracle's suites pass through the chip's pins on the release netlist, without delays and with SDF timing at each of the three corners (6,456 runs, on version 3.4.1's; on version 3.4.2's the directed cases passed at the same timings, and nothing it changed affects those images) ([28-CONTRACTS](28-CONTRACTS.md)) |
| Test suites | 3,117 software tests, 7 skipped by design; 12 chip tests on the RTL, on the netlist, and on the netlist with SDF timing at three corners; 9 firmware tests through the pins, on the RTL and the netlist ([below](#test-suites)) |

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
  assembler fails the run.
- **Firmware cases** run the shipped programs, each against independent bus models written
  from the protocol's specification, with host traffic where the program uses it.
- **Directed cases** aim at edges a random mix rarely reaches, such as a SEND into a full
  event queue or a mailbox push and pop at the edges the host uses.

| Run ([CI](https://github.com/parthDOOM/escapement/actions/runs/51469330070)) | Programs | Compared | Mismatches |
| --- | ---: | ---: | ---: |
| Random programs (`make cosim`, 200 seeds), behavioural and standard-cell builds | 200 | 20,839 commits on each build | 0 |
| Programs aimed at the specification's corners, both builds | 100 | 178,757 commits on each build | 0 |
| Firmware cases with their bus models, both builds | 85, and round 2's 96 on the behavioural build | every commit and pin | 0 |
| Line unit alone against its model, every output every cycle (`make line-test`) | 20 runs (8 seeds, 12 profiles) | 4.0 million edges | 0 |
| Bus monitor alone against its model, every output every cycle (`make mon-test`) | random rules and pin traffic | 200,000 cycles | 0 |

The standard-cell build simulates the RTL with the PDK's own clock-gate and latch cells
(`CELLS=yes`), as it is hardened, so a fault in how a latch bank is written shows up in
simulation rather than only after fabrication.

Earlier versions ran larger campaigns, 3,364 random programs in all between versions 1.0 and 1.6, also without a
mismatch. Each new feature got its own generator, so that every other seed kept the program it had before.

The line unit has two more checks of its own. `make line-test` replays random stimulus
that follows the core's rules into `src/esc_line.v` alone and compares every output with
the simulator's model on every cycle. The stimulus covers configurations from USB-like,
CAN-like and random profiles, packets at offset clocks with jitter, glitches and stuffing
errors, noise, the unit's own pins read back, owner faults, stops, starts and tape writes
from elsewhere. Every job type and every end cause occurs. The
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
| E1 | What a context does with its own retiring SAMPLE, against a model of §6.3 that decides from the queue's head entry and the tick, not from the RTL's tests, when the head retires: a retiring SAMPLE shifts the pin's synchronised level into `ish` in its direction, after a GETI's clear at the same edge. Every input free but admission (3.4.1; added in review) | k-induction (`esc_ctx.sby kind`, with P2; 27 s) |
| E4 (3.4.2) | A context's queue holds as many LINE entries as SENDs pushed, less those retired, since the last start, stop or fault, so a LINE entry retires only for a SEND | k-induction, in `esc_ctx.sby` |
| B0n, B1–B9, D1–D3 | Values computed a cycle early equal their definitions on the cycle that uses them: the next tick each context is given, an understudy's a tick behind (B0n, 4.0), the deadline tests, the decoded instruction and its operands, and each queue's next head | k-induction (below) |
| R1 | At the edge where a context's DRIVE retires, every pin its mask names on the context's bank takes the event's value and enable, unless at that edge the line unit claims, writes or releases the pin (§6.6: the unit's writes come after a DRIVE's), a faulting or stopping context releases it, or another context's retiring DRIVE names it. The last two never meet a pin the DRIVE may name, since a DRIVE names only owned pins (H4) and a pin has one owner. The bank mapping is restated in the property, not taken from the RTL | k-induction with two lemmas, every other property assumed (one task, 3 s; [below](#run-time)) |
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
| MW | A word the host pushes stays on the mailbox port for the two cycles after the push. The core reads it there instead of keeping a copy (D-40), and an understudy takes it a cycle after its lead (4.0) | PDR, on the host interface (`esc_host.sby prove`) |
| C6 | The live-write grant preserves the waiting word and its address and uses a free fetch slot. The slot arrives within four cycles while a slot owner stays out of RUNNING without a start, stop or restart. | induction and PDR (below) |
| Y1–Y9 | The tape memory path, against a model of the specification's four users of its one port (`formal/esc_tape_ref.v`), following one address, any address, and its word: every read of it, by an LDT, the line unit or the host, returns the last value written (Y1); no write is lost or reordered, and the port serves one user per cycle (Y2); every access the specification makes is the port's access in the same cycle, and nothing else writes (Y3); a user denied the port waits as the specification says: a capture drain exactly as §6.5 decides, an owner's LDT or STT only in its line unit's access cycles, a host write only while stopped and a host read only where `tape_busy` is low (Y4); `tape_busy` is exactly the set §10 lists (Y5); the line unit's accesses fall in its owner's commit cycles (Y6), with a lemma that a CONFIG or CRC job keeps the slot of the LINE that started it (Y7); the host takes the fetched word in the cycle after its grant and holds it otherwise (Y8); and the memory macro, around the vendor's model, returns the word last written (Y9) | k-induction (`esc_core.sby tape`, k = 4, seconds; every other assertion assumed), PDR on the host side (`esc_host.sby tape`), bounded for the macro (`esc_tape_macro.sby bmc`, 10 cycles, a few minutes); covers `tape_cover` (to depth 12; a received word written to the tracked address is left to the induction and the line unit's covers, since a 32-bit receive takes hundreds of cycles) and `esc_tape_macro.sby cover` |
| X1–X11 | The host interface against a reference model of the host protocol (`formal/esc_host_ref.v`), written from [12-HOST-PROTOCOL](12-HOST-PROTOCOL.md) alone before the RTL was read, then changed in seven places the protocol left open (timing and ambiguities), which it settles as the RTL has them (M1–M7, each marked in the file), with the two places where the RTL differed from the protocol's text as parameters (H1, H2; the proof runs with both at the protocol as it now reads), and bound beside it with every SPI pin and every core-side input free: MISO wherever the protocol defines it, in every cycle the host may sample it (X1); start and stop (X2); a context's stop and start (X3); the interrupt clear (X4); the mailbox push with its word, and the pop (X5); the tape acknowledge (X6); every program store write, with its page, address and word (X7); every tape write (X8); the configuration at the start edge and through the run (X9); how long a live word waits (X10); and a swap of a pair's driver, with its window, refused while stopped or for a pair without an understudy (X11, 4.0). A refused command's frame does nothing more (D-82) | k-induction (`formal/esc_host_check.sby kind`, depth 3, about 20 s, in `make formal-props`), with the pins held to the host timing of 12-HOST-PROTOCOL as written; beside it two covers, `cover_spec` (a run starts, and X1 compares a MISO bit, at that timing) and `cover` (every strobe and write reached). Both covers run with the frame engine's clock gate held open, which takes about a minute where the gated build ran for 90 minutes without finishing; `kind_open` proves the open build against the same model, so a trace of one that reaches a strobe is a trace of the other. The planted bugs (`make formal-teeth`) run against PDR tasks `x1` to `x10`, one property each, which shorten the SCK phases to reach long frames sooner (two clocks for `x1`, one for the others). The timing rules are lower bounds, so with shorter phases a host may still hold one for four clocks and X1's window still opens; `kind` also passes with one-clock phases |
| NI | Two chips that differ in every command and program word aimed at other contexts give context j the same commits, state and pins | k-induction with an invariant, and bounded from reset (below) |
| M1–M7 | The bus monitor's counts never wrap, a rule write that keeps the rules changes none, its record holds until a start or a clear, a violation with no record yet is recorded, and its latch banks hold what was written | k-induction (`formal/esc_mon.sby`) |
| M8–M13 | The bus monitor against a reference model of §6.7 (`formal/esc_mon_ref.v`), written from the specification alone and run beside the unit on the same inputs, every input free. At every cycle after a start: each pin's rise and fall, from `psync` against its value in the cycle before at every edge, and each rule's from-edge and to-edge, pins 13 to 15 never having one (M8); the early and late rules against MIN and MAX, MIN = 0 or MAX = 0 turning its check off (M9); each rule's state: armed with `cnt` = 1 on a from-edge, disarmed on a to-edge or a late violation, otherwise counting up to 65,535, 0 at a write, and an enabled rule's pins, edges and limits as last written (M10); each `nv` counting exactly its rule's violations, saturating at 255, and 0 after a clear even when a violation meets it (M11); the record: valid from the first violation until a start or a clear, a clear winning at its own edge, with the lowest violating rule, its kind, its `cnt` and `now` during the violation's cycle (M12); and GETM's words (M13): the four counts, the record, whose late, rule and interval are the last record's whether or not it is still valid (compared only while valid before 3.4.1), and the record's tick, which is the last record's too (a start or a clear leaves it, and a clear at the edge of a violation takes no record, so it does not move). The core gives the unit `run` without the stop edge and keeps the record's tick; the proof restates that register as the core loads it | k-induction (`formal/esc_mon.sby`, with M1–M7; 2 s) |
| M14–M15 | What the core hands the bus monitor, against §6.7 and §9, every other assertion assumed: against a run flag restated from §9 (0 at reset, 1 after a start, 0 after a stop), the monitor initialises at exactly the start edges, evaluates at every edge of a run and at no other, so none at the stop edge or after it and none lost before it, and its counts and record do not change at a stop edge or outside a run (M14); the record's tick that GETM 2 reads is `now` during the violation's cycle, changes at no other edge, so a start or a clear leaves it, and is 0 until the first record (M15; before 3.4.1 it was checked only while the record stayed valid) | k-induction (`esc_core.sby monh`, depth 4, seconds) |
| UN (4.0) | An understudy keeps step with its lead (§9.1): until one of the pair stops, faults or restarts, everything the understudy holds in cycle t + 1 is what its lead held in cycle t, and the pads show the pair's levels whichever context drives, a swap at any edge included | k-induction (`esc_under.sby kind2`, about 10 minutes; [below](#an-understudy)) |
| UE (4.0) | Nothing the lead does reaches its understudy: two chips that differ in the lead's program, stops, restarts and faults give the understudy the same state, commits and copy of the pins | k-induction and bounded from reset (`esc_under_ni.sby`, 7 and 25 minutes; [below](#an-understudy)) |
| PN1–PN8 (4.0) | The pin registers against a model of §5, §6.3, §6.6, §8, §9 and §9.1 (`formal/esc_pins_env.v`), in every state, whether a pair is in step or not: what each pin and each copy of a pair's pins holds (PN1, PN2), which contexts are live and when the copies are said to differ (PN3), who drives after a stop, a fault, a restart of one or both and a swap (PN4), what the pads show (PN5), the synchronisers (PN6), what each context reads, an understudy a cycle later (PN7), and who owns what (PN8) | k-induction (`esc_pins.sby kind`, 25 s), every input free but for what H4, L1 and S1 give |
| Y10 (4.0) | An STT of a pair with an understudy writes the tape exactly when its context drives after its commit edge, and after a restart of both the lead drives, so in step no store is lost or made twice | k-induction (`esc_core.sby tape`), with two lemmas: a running context of the pair is live, and the driver is live if either one is |
| Y11 (4.0) | A swap changes the driver only after a whole window of 2^(n+4) ticks in which the pair completed no instruction, at most two windows after the last one it completed or after the request, and only while both contexts are live | k-induction (`esc_core.sby tape`) |
| CG (4.0) | Every gated register bank of the core and the pins (the time counter, the pins, the digest's copy of them, the understudy's registers, the last commit's record, the half-tick samples) equals a copy clocked at every edge, or, for the three that may hold a stale value while nothing reads them, equals it whenever a reader looks | k-induction (`esc_gate.sby kind`, 22 s) |
| TW | The twelve properties watched by the on-chip tripwires imply that the tripwires stay zero | induction (below) |
| ISA | Each of the 53 instructions does exactly what section 7 of the specification says to every field it may change, leaves every other field unchanged, and hands the unit it uses what section 7 says | k-induction, assuming the properties above ([below](#what-each-instruction-does)) |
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

It covers all 53 instructions. For the data and control instructions (7.1, 7.2), the time
instructions with the four-tick grid on which a waiting instruction is retried (7.3) and
HALT, that is everything they do. For the event instructions EMIT, EMITR, EMITX,
SAMPLE and SEND it includes admission in the order of section 6.2, each refusal's fault
subcode and the exact entry each admitted event puts on the queue. Every illegal word of
every opcode is checked to fault, and so is a jump outside the context's pages. The
first-fault record it checks is the committing instruction's own; when a line unit CONFIG
of another context faults at the same edge, it only requires the record to be that ADMIT.
Which of the two is recorded, and that a CONFIG whose owner the host stops records nothing,
is FF's (above), added in 3.4.1 after D-83 showed the gap.

The other fifteen hand work to a unit outside the context: the pins (GETP, WAITP), the
input history (GETI), the host mailboxes (POP, PUSH, RXREADY, TXREADY),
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

The input history belongs to the context: what a retiring SAMPLE does to it (§6.3) is E1's, against
a model of that section. Before 3.4.1 no proof stated it, only the lockstep tests: planted bugs
there, such as a SAMPLE that shifts the wrong way, pass the context's proof (`esc_ctx.sby`) without E1.

Each reference model has been read twice against the text it restates. Six readings had fallen behind the text, all in
check code, with the RTL right each time. Each model now follows the text, and a planted bug in each gap (`m13-tick`,
`h-rst`, `y-cmd`, `y-edge`, `dg-rst`, `t6-kill`, `t6-off`, `t9-kill`) fails the corrected check.

The proof is by k-induction (`sby -f esc_core.sby isa`, depth 4). It assumes the design's other
properties, each proved by its own task, so the induction starts only from states those proofs
allow. A bug that breaks one of them is caught by that property's proof rather than this one,
and two of the planted bugs below are scored that way.

Two states the checker skips rest on such proofs: a commit with a late head or with more than
four queued events, which P2 and the FIFO's bound exclude. `src/esc_ctx.v` also asserts that neither mailbox ever holds
more than two words, so the four mailbox instructions are checked in every state the proofs allow; a planted bug that
lets a host push into a full mailbox breaks it. The
retry grid spans four ticks, so it has a deeper induction of its own (`isa_grid`, depth 8),
which assumes the rest of the checker; the `isa` tasks prove the rest without the grid, so
nothing is assumed in a circle.

What a commit hands the line unit and the monitor has a task of its own as well (`isa_hand`,
since 23 December 2026), under the `isa` task's assumptions: alone it proves in seconds, and
inside the `isa` task the search had not ended after 100 minutes. A cover task (`isa_cover`)
reaches each of the checker's 248 cases, such as each instruction with each outcome it can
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
and count one as a failed run. The checker adds about a quarter to the co-simulation's time.

Eighty-three planted bugs check that the proof can fail (`make formal-teeth`). Each changes
one instruction's behaviour in the RTL, and each makes the proof fail on the field it
breaks:

| Area | Planted bugs |
| --- | --- |
| Data | the carry of ADD, SUB, SHL and SHR; CMP leaving Z unchanged; MOVHI clearing the low half; AND computing AND-NOT; ADDI and CMPI sign-extending their immediate; LDSH loading the wrong operand; MOV copying the wrong operand; MOVI loading the high half; OR computing XOR, and XOR computing OR; TSTI taking Z from the wrong result; STSH storing the shift register inverted |
| Control | JMP landing one past its target; JZ testing C; JNZ inverted; JNC inverted; JC testing Z; NOP changing Z; DJNZ's count stopping at zero; LDLC dropping bit 0; CALL linking its own address; RET returning one past the link; IRQ's code from the wrong bits; HALT completing with events queued or with the line unit engaged, or moving the PC |
| Faults | an unlisted opcode accepted; a reserved bit ignored; the first-fault record's tick one late |
| Time | RDTIME one tick ahead; SETT from the wrong operand; ADDT sign-extending its immediate; WAITT waiting a tick too long; ADDTR adding the wrong register; a paired context's HALT retried on the wrong slot |
| Events | a queue taken as full at three entries; a mask of only pin 0 refused as empty; every SAMPLE refused as an event with an empty mask; a pin the line unit has claimed admitted; the ordering test skipped with one entry queued; a past deadline reported with the ordering subcode; EMITX's C inverted and a 1 shifted in; EMITR's level from the wrong byte; an entry's payload bit 0 dropped; SEND setting Z on a drop; the wait-full count not saturating; the minimum lead one too high |
| Input | GETP dropping a pin; WAITP's Z on a match; GETI not waiting for a queued SAMPLE |
| Mailboxes | POP not waiting on an empty mailbox; POP not removing the word; PUSH not waiting on a full one; RXREADY and TXREADY inverted |
| Tape and capture | LDT and STT one address off; STT writing the wrong register; LDT and STT not waiting for the line unit's port; CAPT configured from the wrong operand; GETC leaving Z unchanged |
| Line unit and monitor | LINE's illegal ops from 5, not 4; a CONFIG taking another context's line unit; RECV not waiting while the unit is engaged; GETL's Z inverted and its tick one late; GETM reading the monitor, or the line unit's count and CRC, for a context that does not own it; MON giving the monitor to context 0; what a commit hands either unit with a wrong operand bit, swapped operands or a wrong operation |

Eighty fail the induction step. The first-fault tick and HALT with events queued are scored
bounded from reset, each where its own property is proved (FF and H3), because the instruction proof assumes those.

Writing the checker found one place where the specification was wrong: it listed no flags for GETM, which sets Z in the
RTL and in the simulator alike, so the co-simulation could never have noticed. The specification now lists
Z ([D-78](06-DECISIONS.md)). It also found places where the text was silent, such as the PC after a fault and Z after a
shift by zero; the RTL and the simulator already agreed, and [11-SEMANTICS](11-SEMANTICS.md) now states them.

The checker's 58 assertions are proved in nine parts (`isa_flow` to `isa_unit`), each under the same assumptions; side
by side the slowest takes five minutes, where all of them together had not ended after two hours.
`sw/tests/test_formal_parts.py` checks that each assertion is in exactly one part, since one that is in none is proved
by nothing. The planted bugs run on the task in one piece, which a counterexample ends in seconds.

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
proofs see is the old register. Two sequential equivalence checks, RTL against RTL, confirmed the rewrites as a whole.

Version 4.0 gates most of the registers that were left (D-92). `formal/esc_gate.sby` keeps an ungated twin of each new bank
and proves the two equal (CG). Three banks may go stale while nobody reads them: the understudy's inputs in an image without an
understudy, the half-tick samples while the line unit has no owner, and the live flags outside a run. For those the proof
compares at every edge where something reads the bank.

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
equal the model's. The same proof runs bounded from
reset to depth 24 (20 seconds), and its cover task reaches each case it is about, such as an epoch
marker, an overflow, a stream wrap, a held drain and a drain delayed by each cause of a busy port.
Where §6.5 allows two readings, the proof shows that neither choice changes what the unit does.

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

The task `tooth` drops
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
WAITP, SAMPLE, a line-unit reception, or the monitor from either bank): a bank A pin is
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

### An understudy

Version 4.0 lets a context repeat another's program one tick behind and take its pins over when that one ends
([11-SEMANTICS](11-SEMANTICS.md) §9.1). The claim to prove is about the wire: for any program without the shared units, the pins
after the lead stops are the pins of the run in which it did not stop. It follows from two proofs.

- **Until the lead ends, the two are one run, a tick apart** (UN). `formal/esc_under_env.v` holds one core and keeps its
  registers of the cycle before. The invariant equates each register of the understudy, now, with the lead's a cycle ago:
  every flip-flop of the context, each pipeline stage, the parked fetch, the mailbox strobes and the pair's two copies of the pins.
  The host may swap the driver at any edge, and the pads show the same levels.
- **When the lead ends, the understudy cannot tell** (UE). `formal/esc_ni_env.v`, the environment of the reload proof, builds two
  cores in which the lead's program, stops, restarts and faults are free and different. The understudy's state, commits and
  copy of the pins are the same in both.

Both proofs take the pair as the host loads it: the same program words, entry point, bank and pairing for both contexts; no
LINE, SEND, GETL, MON, GETM, CAPT or GETC; a push or a pop only when the port shows room or a word. They also take one word from
the tape for both contexts' loads, since nothing can write between two reads in consecutive cycles.

UN assumes that neither context restarts, and so says nothing about how a pair comes back into step. A reading of the
specification found a fault there that every proof and every lockstep run agreed with (D-95): a store lost when an understudy that
drove a pair in step was stopped at that store. The pin model (PN4) and Y10 cover restarts now, and
`test_v4_understudy_keeps_every_store` restarts a pair that way and stops each context in turn at every tick around two stores.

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
sends change.

**Result** on the v3.4.2 GDS (the local pinned-flow layout, SHA-256 `b67fdac69bbb…`,
[physical design](03-PHYSICAL-DESIGN.md#v342-layout)). The run is deterministic.
- Of the 5,507 flip-flops and latches, 1,343 were reached: 275, 250, 240 and 224 by one
  context only (contexts 0 to 3), and 354, all of them flip-flops, by two or more.
- Each context's pin was reached by its own changes alone.
- Of the cells named as a context's own (616 per context), 715 were reached, each by its own
  context alone (177, 193, 185 and 160).
- The control reached 43 latches of context 1, 44 of context 2, and context 1's pin.
- No line-unit or monitor latch was reached.

Drawn on the die (`figure.py`, the [paper](../paper/escapement.pdf) and the site), the cells a context keeps
to itself are scattered among the other contexts'. The contexts are kept apart by the
logic, not by the floorplan. The v3.4 and v3.4.1 layouts gave the same picture.

**What it is not.** It is a measurement, not a proof: one workload, 60 changes and 20,000
cycles. The 4,164 cells nobody reached include all of the monitor's and the line
unit's latches, and whatever else these four programs never touch. Its value is that it is
independent of the proof in every respect but the scope:
- the netlist is the layout's own, read back from the GDS;
- the semantics are the Liberty file's;
- the question is asked of every state cell at once.

`make microscope RUN=<a LibreLane run>` (`test/microscope/run.sh`, needs `PDK_ROOT` and a
Python with the `klayout` module) reads the netlist back, runs the experiment, redraws the figures and prints every
number the text quotes. The simulator is built from whatever netlist the GDS reads back to, and stops on a cell, clock
structure or memory it does not model. A verdict also fails for want of evidence: when no cell is named as a context's
own or none of them is reached, when a context's changes never reach its pin, or when the control reaches nothing.
`sw/tests/test_microscope.py` checks the simulator's semantics on small netlists, and the verdict on made-up results,
one that passes and seven damaged ones that must each fail for their own reason.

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

**Covers.** A cover task reaches the precondition of every property: capture overflow, a
full region, a ring wrap, a drain and a push with two records staged, the line unit driving
its pins and receiving, a CONFIG faulting its owner, a late violation recorded by the bus
monitor and a saturated count; the instruction checker's 248 cases and the fetch proof
have cover tasks of their own. A property whose precondition can never be reached would
hold vacuously, and its cover would fail.

**Planted bugs.** `formal/teeth.sh` (`make formal-teeth`) plants 207 known bugs, one at a time, in a
copy of `src/`, and runs the proof that must catch each. A planted bug counts only if its edit
applied exactly once and the proof fails, on an assertion and not on an error. The script holds every edit with the proof
it must break. Eighty-three are the instruction proof's, listed [above](#what-each-instruction-does). The others:

| Properties | What is planted |
| --- | --- |
| Line unit, transmit (L2, T1, T2) | a boundary a cycle or a tick off, the pin value from the wrong cell, the prefix, stuff bit or CRC taken from the wrong end, the monitor's count wrapping instead of stopping at 511 |
| Line unit, receive (T3 to T6) | samples a tick off, NRZI inverted, stuffing and sync hunt miscounted, a word written one too far, the CRC's polynomial or the end's cause wrong, a receive that ends before its last word is written (D-80), and six in the four-tick receiver |
| Line unit jobs and ownership (T7 to T9, L4, E4) | a configuration word read early, a completion ignoring `idle_drive`, a job ended by OFF, a fault or a stop losing its status, a cancelled SEND's entry forgotten (D-86) |
| Host interface (X1 to X11) | one per command class: swapped status bits, no error for an unknown command, START while running, a pop from an empty mailbox, program words two apart, the page inverted, a refused command's frame still writing (D-82), a swap taken for a pair without an understudy |
| Tape path and capture (Y3 to Y8, C5 to C13) | the port given to the wrong user, a lost drain or host write, `tape_busy` low when it should be high, a record's levels or epoch marker from the wrong tick, no drain after stop |
| Bus monitor (M1 to M15) | an interval off by one, limits taken a tick wrong, violations not counted, a clear losing to a violation, the record's tick moved by a start or a clear |
| Digest (DG1 to DG3) | a polynomial tap dropped, an edge folded that should not be, a value or a pin bank not folded, the wrong value after reset |
| Contexts (E1, D-73 to D-76) | a SAMPLE shifted the wrong way, a GETI that keeps the history, a gated bank not opened by a start or a push, a context parked while a write is in flight |
| Reload, restart and non-interference (C6, S5, NI) | a live write that takes the port at once, a restart that leaves pins, line unit, monitor or capture behind (D-87), a stop that holds every context's commit, a unit another context may claim |
| Pins and faults (R1, R2, FF) | bank B mapped one pin up, SEND from a context that does not own the unit, the wrong fault recorded when two meet |
| Time (D-88) | a passed timer forgotten at a wait or a write |
| Understudy (UN, UE, PN1 to PN8, Y10, Y11) | an understudy that reads this tick, this cycle's inputs or its lead's mailbox strobe, or owns only its own pins; pads that take the lead's levels a tick early; the lead's DRIVE or its end reaching the understudy's copy; the driver changing to a context that has ended, or not going back to the lead after a restart of both; both contexts' stores written, or neither's; a swap that ignores the pair's instructions or takes a window already begun |
| A transmit on a peer's clock (T1, T2, T8, L2) | the wrong edge, both edges, the wrong pin, the bit timer still running, a clock edge lost, the configuration bit dropped or honoured with `diff` |
| Clock gates of the core (CG) | an enable that misses a term or opens on the wrong one |

Of the 207, 123 are caught with a counterexample from reset. The
other 84, the 80 in single instructions and `m-own-read`, `t2-count`, `t5-wait` and `ni-units`,
are scored on an induction step that no longer closes, since their bounded base case ends before
the bug can act: they show that the proof depends on what the bug breaks, not that the bug can
be reached from reset. A few of the line unit's fail a lemma before the property they aim at; with the lemma removed they
fail the property itself.

The clock-gate proof has its own: a naive `clk & en` gate fails G3 at the first step.

### Run time

`make formal` proves the core in parallel. `formal/split_core.py` makes one task per
assertion source line from the elaborated design and runs `JOBS` of them at once. A task
proves its assertions without the others as lemmas, so a property that needs a lemma can
take far longer split than together. Assertions tagged with the same `lemma-group` are
therefore proved in one task. The output-enable parts of P3 and P5 both rest on H4, for
example, and together with H3 and H4 they prove in two minutes, while alone P5's part did
not finish in two hours.

ABC's PDR gives each property a slice of wall-clock time and retries it in a later pass with a
longer one, so a task's time depends on the machine's speed and load. Two groups whose times swung too widely, R2 and
`faulted`, run on rIC3's IC3 instead: R2 takes 118 s on the laptop.

Version 3.4.2's restart releases the context's pins (D-87), and that made R1 hard for PDR. The property
now needs to know that no DRIVE of a context retires at the edge where it restarts. ABC proved R1 in 24 s on version
3.4.1, and on version 3.4.2 was still searching at CI's three-hour limit. `formal/esc_core_R1.vh` states the two facts it
needs: a context that is not running has an empty event queue, and a context about to restart is not running.
`split_core.py` proves both in the same task as R1, by k-induction with the other tasks' assertions
assumed, in 3 s. A planted bug that drops one context's output enables on one tick in sixteen makes the task fail.

One after the other, version 4's proofs take a 4-vCPU runner about 40 hours, and a job there ends after six. So CI deals each
group of them to several jobs (`SHARD=K/N`) by the time each proof took there before (`formal/costs.json`), three side by
side in a job:

| Jobs | Proofs |
| --- | --- |
| 4 | the 50 core tasks |
| 4 | the 47 other proofs and covers, and the 18 of `make formal-v2`: the tripwire, the line unit and the capture unit from reset, non-interference by induction and from reset for both of its scopes (D-81), the understudy's proofs with a cover and their checks from reset, and the tape macro, the tape path, the digest and the monitor from reset |
| 3 | the bounded check from reset to depth 20, one task per assertion group (`formal/split_bmc.py`, the boolector solver); as one task it had not finished after 16.8 hours |
| 6 | the planted bugs, every sixth each (`TEETH_SHARD`) |

The line unit's check from reset goes 32 steps deep. Its assertions are proved for any number of steps by induction, and the
check from reset is where the planted bugs must show: the deepest of them shows at step 26.

## RTL to netlist equivalence

`make equiv` proves that the RTL and the routed netlist are the same machine: the signed-off netlist of version 3.4.2 (SHA-256 `465360ed06f5…`, from the local harden and, byte for byte the same, from
[CI's](https://github.com/parthDOOM/escapement/actions/runs/51469330239)) is sequentially equivalent to the RTL in `src/` for every input sequence after reset.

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
partner in the RTL, and the proof in one step does not decide. It therefore takes two:

1. `esc_line` alone is sequentially equivalent to `esc_line` after synthesis's FSM pass
   (the same miter at module level: 23 outputs, 157 bits);
2. the netlist is sequentially equivalent to the RTL with that `esc_line` in place
   (337 bits).

A module that is equivalent at every output from reset, for every input sequence, changes
nothing around it (every flip-flop and latch bank resets asynchronously, so nothing it
outputs during reset is kept), so together the netlist is equivalent to the RTL.
`formal/equiv.sh` runs both steps, in about nine minutes on the laptop.

**The reset is cut at the synchroniser.** Every register and latch bank
takes its asynchronous reset from `rst_n_s`, the output of the two-flip-flop synchroniser
(D-63). With that net inside the miter, signal correspondence
matched almost none of the registers. The proof therefore cuts the net at
the synchroniser's second flip-flop in both designs: the flip-flop's output becomes one
more compared output, and everything `rst_n_s` resets reads a shared free input instead,
held low during the miter's reset like `rst_n`. The synchroniser depends only on `rst_n`,
never on its own output, and the free input can do everything the real net can and more,
so the cut loses nothing (D-68). It is made on copies of `project.v` and of the netlist, at the flip-flop. Cutting the
wire by name instead followed its aliases and compared the free input with itself, which a planted
one-flop synchroniser exposed by passing.

**The check has teeth.** On version 3.1's netlist, a one-flop synchroniser fails at step 5 and the MISO shift register's
bit 6 fed from bit 5's input at step 17. On version 1.6's, two of `uio_oe[0]`'s gate inputs swapped fail at the first
compared step. In step 1, the CONFIG step counter made to skip a step fails at step 9. Faults deep in the line unit are
out of reach of a bounded search from reset, since the host must first configure and start a context and the program must
configure the unit and send. For two of those the same miter was run as a simulation of one such session, with both SRAMs
modelled as memories, and the copies differed within a few cycles of START and eight bits into the first SEND; the
unfaulted netlist showed no difference. A difference in the miter is a counterexample, so the proof cannot pass with
either fault.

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
macros' GDS in `macro/`. On the v3.4.2 GDS, 55 of the 62 cell types placed match a reference by
geometry, each under the reference's own name. The other seven are the router's via cells, which stay as drawn and join
the extraction as geometry.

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

On the v3.4.2 layout the two agree on all of it: 132,730 cells (fill, decap, tap and antenna
included), 131,245 pins and 41,723 nets, every power pin and all 45 port labels. The netlist written from the GDS is
proved equivalent to the RTL. CI's harden of the same version gives the same.

The comparison had bugs of its own. Counts that did not add up exposed two, bus pins of the macros missed and escaped
instance names not paired. The 3.4.1 review found a third by reading: a signal shorted to a supply rail, and to nothing
else, still compared the same and was proved equal to the RTL, because the extracted net was simply named VPWR. The
comparison and the writer now refuse any pin but a power pin on a power net, and wiring that reaches a cell's unlabelled
shapes.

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
the RTL, as it does the sign-off netlist. The whole check (extraction, comparison, the controls, the Verilog and the
proof) takes about fifteen minutes beside other work on the laptop. In CI it runs in the `gds` job, on the GDS that job
built.

**The controls.** Three are drawn into the GDS before the comparison, and each must be caught:
- **one Via1 deleted** from the top cell: the comparison reports the net split between two pins, at their places, and the
  writer refuses the open input;
- **a Metal2 bar** drawn between two neighbouring Via1 landings: the comparison reports the nets joined, and the writer
  refuses the short;
- **a Metal1 bar from a signal to a power rail**, touching no other Metal1 shape: the comparison reports the signal's
  pins on the supply, and the writer refuses them.

The equivalence proof is not their judge: given the first two faulted netlists it neither failed nor passed in an hour,
and it proves the third equal. A layout fault is caught by the comparison, which names the net and
its place in seconds, and by the writer.

**Scope.** The extraction stops at Metal4; that every one of the sign-off netlist's nets is
found whole shows that none of the chip's wiring lies above it. The standard cells are
abstracted to their Metal1, so devices are not extracted, and a fault inside a cell, below
its Metal1, is LVS's job. The macros are abstracted to their pins, as in the equivalence
proof.

### The Tang Primer FPGA synthesis netlist

The netlist that ran on the 10 December 2026 bench, built from `27b6e49`, was proved against the RTL too. Replaying the
synthesis from the bench manifest reproduced it byte for byte, and three sequential miters then link it to the RTL: the
line unit's FSM recoding (156 bits), the board RTL against the checkpoint before Gowin flip-flop mapping (111 bits), and
that checkpoint against the archived netlist through Yosys's Gowin cell models (198 bits). The block RAMs' wiring and
modes are checked against the documented behaviour, and the FPGA and IHP memory wrappers are proved to keep the same port
contract. G1 to G4 connect the FPGA's plain flip-flops to the hardened RTL's gated banks and latches. The proofs are
about that bitstream; the RTL has changed since, and later bitstreams were checked by running them.
[Proof results and reproduction](../fpga/results/2026-12-10-spec-audit/FPGA-EQUIVALENCE.md).

## Mutation testing

Mutation testing plants one fault at a time in a copy of the RTL (a **mutant**) and checks that some test fails.

`test/mutation/run_mutants.py` runs, for each mutant, the test suites that can see the
mutated file, cheapest first, until one fails: the line unit lockstep (for `esc_line.v`),
the lockstep co-simulation, the core unit tests, the host interface tests, the bus monitor
tests, the chip tests and the firmware-through-the-pins tests. The co-simulation runs the
firmware cases with bus models from the campaign's fixed list; running every firmware case
for every mutant would triple the campaign's time, past what a CI job allows. The instruction checker runs too, and a
failed check kills the mutant like a failed comparison. The suites
simulate the standard-cell build (`CELLS=yes`), so a mutant of a latch bank's input is
visible.

A mutant that every suite misses is then checked formally against the original RTL with
`formal/equiv.sh`. If no input sequence ever makes any chip output differ, it is
**equivalent**, and no test could kill it. If the proof finds a difference, the mutant is a
hole in the tests and gets a new test. If the proof does not decide within 30 minutes, the
mutant is read against the RTL: it is either a hole, or **excluded** with a written
argument in `run_mutants.py` for why it cannot change behaviour, and with a proof of that argument where one exists
(`formal/xaudit`).

**The harness checks itself.** It guards against each way a campaign could report success for the wrong reason:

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

**Where the mutants come from.** Of the campaign's 1,045 mutants, 70 are written by hand and the rest generated
(`test/mutation/generate.py`), across the whole RTL. Every synthesisable line outside the verification-only
blocks is scanned for classic fault sites: a comparison or logic operator swapped, an
inversion dropped, an arithmetic operator swapped, a constant changed, an `if` condition
negated, or a register that keeps its value instead of taking an assignment. A site is
chosen when a hash of its file, operator and line text falls under a fixed rate (30%), so
editing one line changes only that line's mutants. Generate conditions and module parameters are left alone, because a
change there builds something else or nothing. `--rate 1` takes every site, over 3,000 mutants; that run is too long for
CI and is made locally, on the lines that change.

The hand-written ones each aim at one feature: eighteen at the values decided a cycle early (a test against the wrong
tick, the wrong context or the wrong queue entry, a half-range comparison made unsigned), eight at pin bank B, seven at
streaming capture, eighteen at the latch banks, mailboxes and debug port, and nineteen at the original core (off-by-one
deadlines and pointers, a dropped polynomial term in the digest, a missing GETI wait).

**Result for version 3.4.2.** Of the 1,045, 948 are caught, 35 proved equivalent and 62 excluded ([run](https://github.com/parthDOOM/escapement/actions/runs/51469330011)), 54 of
the 62 with a proof of their own. A first [run](https://github.com/parthDOOM/escapement/actions/runs/51314581089) had left four. A new lockstep case, `test_a_restart_keeps_a_capture_unit_it_never_armed`, catches one
of the four. The other three are proved to change no output: the timer-passed flag's value after a start and after a
restart, which the first commit overwrites, and one host interface constant whose whole-chip proof had run out of its
hour and which the interface alone proves in 76 s.

That run also caught a mutant that `run_mutants.py` listed as unobservable. The argument said that a program sees only
the high half of the line unit's CRC register, but `GETM 4` reads all of it. The entry is gone, with two others that
made the same claim, and a directed case (`crc_whole`) now catches all three.

Most exclusions change a reset or start value that nothing reads before it is loaded again,
such as the core's operand registers, line unit fields read only in a mode whose entry sets
them, and the host engine's data and address registers. The rest change logic that acts only
when a queue head is past its deadline, which P2 proves never happens, tape reads whose data
nothing takes, and tie-offs of the SRAM macros' configuration pins. For version 3.4 each was read again against the RTL
and proved where possible. Two arguments turned out wrong, about tie-offs of the SRAM macros' delay pins, and a new test
now pins those (`test_sram_macro_ties`). Each entry in `run_mutants.py` carries its verdict and the command that
reproduces it.

### What earlier campaigns found

Each campaign that left survivors showed a hole, and the holes shaped the harness and the tests:

- **Nothing read the chip between reset and its first START** (1.3). `test_reset_state` now reads every debug select
  after reset.
- **A simulator can fail every test for the wrong reason** (1.4). Icarus Verilog 12 gives X on the PDK's cell models, so
  710 of 711 mutants read as killed. The baseline check now catches that, and CI builds Icarus 13.
- **A timeout decided by the runner, not the test** (1.5). Each suite's limit is now three times its own baseline time.
- **Random stimulus too thin for rare configurations** (1.6). The line unit suite now ends with runs that take every
  configuration from one profile, such as 10BASE-T's or CAN's.
- **A power bug that no output shows** (3.1). A mutant that read the tape on every cycle passed every suite; the enable
  test now watches both memories.
- **Values that take 2³¹ ticks or 65,536 waits to show** (3.2). Directed tests now reach a timer long past, the
  saturating wait count and each context's own reset values.
- **The reset program page** (3.4.1). The host suite now checks it before its first `IMEM_PAGE` command.
- **What a restart does to a capture it never armed** (3.4.2). A directed lockstep case now checks that a restarted
  context leaves another context's capture running.

## Timing certificates

Hardware enforces the admission rules as firmware runs. The certificate checker,
`sw/escert`, analyses the assembled image and its configuration ahead of time.
It treats the firmware as a timed automaton and runs a zone analysis with
difference-bound matrices, covering all five admission fault subcodes
(MASK, OWNER, PAST, ORDER and CONFIG).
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

**Certificates hold at other clocks.** Most programs take their timing from `CLK_KHZ` and are certified over a range of
clocks ([below](#every-clock-from-4-to-50-mhz)). Some have few legal clocks: `eth_tx` and `udp_tx`
40 MHz, low-speed `usb_hid` 24 MHz, VGA Pong 25.000 to 25.175 MHz, `eth_rx` 40 or 50 MHz, XY2-100 and MIL-STD-1553B 40
to 50 MHz in 2 MHz steps, and 2.5 Mbit/s FlexRay 25 to 50 MHz in 2.5 MHz steps. The rest count in ticks or follow
another device's clock. Converting programs to `CLK_KHZ` found half periods rounded the fast way in JTAG and SWD, and
programs that held at 25 MHz by tick count alone; all are fixed.

**The checker found real bugs.** It refuted the I2C controller's stuck-bus timeout, which
released the bus with a lead of −4, and a PS/2 frame that started under the previous
frame's queued events when scancodes arrived back to back. No test had reached either. In
both cases the chip would have refused the edge with an ADMIT fault rather than emitting it
late. Both are fixed, and the old versions are regression tests. Run at other clocks, it
found a third, in `i2c_eeprom` below 20 MHz ([real devices](#real-devices)).

**Register intervals.** escert tracks what it knows about each register as an interval. A
`MOVHI` on a register whose value is unknown gives an interval with its high half known,
and a `LINE` whose operand is known down to bits 31:16 to be a CRC job is a job of 0 to 255
ticks that writes no tape word (`test_a_crc_job_of_input_dependent_length_is_bounded`).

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
| 25 | a second `EXPECT` (removed in 4.0) after 2^31 idle ticks | the same |
| 26 | with its state limits reached, a `POP` that may block was certified as if it never waits | the same |
| 27 | a `RECV` the unit refuses ends at its own commit tick, one earlier than assumed | a random generator written for bugs 18 to 25 |

**The differential campaign.** Random programs are certified and every CHECKED context is run on the
simulator; a refusal, or a lead below the bound, is a bug (`test/cosim/escert_diff.py`). For version
3.4, 15,174 programs from 11 generators found bugs 8 to 13: against version 3.3's escert, 279
CHECKED contexts broke their certificate, and with the fixes, of 7,852, none. The generators had no
second CONFIG, no `OFF`, no pages above 0, and no host silent for long, which is where bugs 18 to 25
were. Two more now write those: of 484 programs certified, none broke its certificate, where the
escert before the fixes fails 9 of its first 179.

### Every clock from 4 to 50 MHz

The 98 programs whose timing derives from `CLK_KHZ` were certified at every integer kHz from
4,000 to 50,000, at their default protocol rates, on version 3.4.2. Of 4,508,098 pairs of program
and clock, the assembler accepts **3,617,447**, all **CHECKED**, and refuses **890,651**.
52 programs accept every clock in the range, and 89 certify at all four of 33, 33.333, 40 and
50 MHz. The 82 programs that version 3.4.1 swept keep the ranges they had. Another clock or
protocol rate needs its own certificate.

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

To reproduce the sweep from `sw/` in a shell (about 130 core-hours):

```sh
python -m escert.band \
  $(grep -l CLK_KHZ ../firmware/*.asm | sed -e 's|.*/||' -e 's/\.asm$//') \
  --lo 4000 --hi 50000 --json band-results.json
```

<details>
<summary>Certified and refused clocks by program</summary>

Some programs have gaps between the first and last clock.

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
| `dmx512_rx` | 20,000 | 50,000 | 30,001 | 16,000 |
| `dmx512_tx` | 4,000 | 50,000 | 45,596 | 405 |
| `dshot_tx` | 18,200 | 50,000 | 31,801 | 14,200 |
| `em4100_tag` | 4,000 | 50,000 | 23,185 | 22,816 |
| `eth_rx` | 40,000 | 50,000 | 2 | 45,999 |
| `eth_tx` | 40,000 | 40,000 | 1 | 46,000 |
| `ev1527_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `flexray_tx` | 25,000 | 50,000 | 11 | 45,990 |
| `hd44780` | 4,000 | 50,000 | 46,001 | 0 |
| `hdlc` | 12,800 | 50,000 | 37,201 | 8,800 |
| `i2c_burst` | 23,000 | 50,000 | 27,001 | 19,000 |
| `i2c_ctrl` | 23,000 | 50,000 | 27,001 | 19,000 |
| `i2c_eeprom` | 4,000 | 50,000 | 46,001 | 0 |
| `i2c_timing` | 4,000 | 50,000 | 46,001 | 0 |
| `i2s_tx` | 14,848 | 50,000 | 35,153 | 10,848 |
| `iolink_device` | 7,661 | 50,000 | 42,340 | 3,661 |
| `iso7816_reader` | 20,000 | 50,000 | 30,001 | 16,000 |
| `j1850_vpw` | 4,000 | 50,000 | 46,001 | 0 |
| `joybus_console` | 20,000 | 50,000 | 30,001 | 16,000 |
| `jtag_idcode` | 16,251 | 50,000 | 33,750 | 12,251 |
| `jvc_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `knx_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `lin_resp` | 4,000 | 50,000 | 46,001 | 0 |
| `lin_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `max7219` | 15,001 | 50,000 | 35,000 | 11,001 |
| `mbus_slave` | 4,000 | 50,000 | 46,001 | 0 |
| `mdio_manager` | 20,801 | 50,000 | 29,200 | 16,801 |
| `microwire_93c46` | 15,001 | 50,000 | 35,000 | 11,001 |
| `midi_rx` | 8,000 | 50,000 | 42,001 | 4,000 |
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
| `profibus_master` | 23,881 | 50,000 | 19,360 | 26,641 |
| `ps2_device` | 4,000 | 50,000 | 46,001 | 0 |
| `ps2_host` | 4,000 | 50,000 | 46,001 | 0 |
| `pwm_audio` | 23,897 | 50,000 | 26,104 | 19,897 |
| `qi_rx` | 4,000 | 50,000 | 46,001 | 0 |
| `rc5_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `rc6_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `rcmm_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `samsung_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `sbus_rx` | 4,000 | 50,000 | 46,001 | 0 |
| `sd_spi` | 13,601 | 50,000 | 36,400 | 9,601 |
| `sdi12_sensor` | 4,000 | 50,000 | 46,001 | 0 |
| `sent_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `servo` | 4,000 | 50,000 | 46,001 | 0 |
| `seven_seg` | 4,000 | 50,000 | 46,001 | 0 |
| `sharp_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `sirc_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `smbus_host` | 4,000 | 50,000 | 46,001 | 0 |
| `snes_pad` | 4,000 | 50,000 | 46,001 | 0 |
| `spi_ctrl` | 19,001 | 50,000 | 31,000 | 15,001 |
| `spi_flash` | 17,001 | 50,000 | 33,000 | 13,001 |
| `ssi_master` | 13,001 | 50,000 | 37,000 | 9,001 |
| `stepper` | 5,000 | 50,000 | 45,001 | 1,000 |
| `swd_idcode` | 20,313 | 50,000 | 29,688 | 16,313 |
| `swim_host` | 33,000 | 50,000 | 17,001 | 29,000 |
| `tm1637` | 4,000 | 50,000 | 46,001 | 0 |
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

**Below 4 MHz.** Fourteen programs are also swept at every integer kHz from 1 to 4,000. The
assembler accepts 42,388 of those builds, all CHECKED, and refuses 13,612. PS/2 device mode has two
gaps above its first clock, 1,750–1,762 kHz and 1,800–1,812 kHz.

<details>
<summary>Clocks below 4 MHz by program</summary>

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

</details>

### Certificates against measurements

`test/cosim/proof_table.py` (`make proof-table`) sets every certified bound beside the leads
the simulator and the RTL actually measure, so each certificate is tested on every run
instead of trusted. A measured lead below its bound would be a bug in escert or in whatever
measured it, and fails the table. The RTL's leads come from the co-simulation itself: with
`COSIM_PROOF_OUT=file`, `test_cosim.py` records the RTL's telemetry and digest for each
firmware case.

On version 3.4.2's RTL ([run](https://github.com/parthDOOM/escapement/actions/runs/51469330070)), over the 85 cases with board models and host traffic:

| | Contexts |
| --- | ---: |
| Queued events, so a lead was measured | 86 |
| Measured lead equal to the certified bound, to the tick | 69 |
| Measured lead above the bound | 17 |
| Measured lead below the bound | 0 |
| RTL lead or digest different from the simulator's | 0 |

In round 2's 96 cases, 99 of 105 leads equal the bound, six are above it and none is below.
Most bounds are exact, which makes the check sharp: a chip that queued one event a tick
closer to its deadline than escert's worst case would fail it.

The table also runs every shipped program on the simulator in the demo board's environment, with
nothing on the Pmods. That is the environment in which bring-up stage 5 checks the same bounds
on the chip and writes `proof.json` ([bring-up](16-BRING-UP.md#stage-5-firmware-digests)). More bounds are loose there,
because the inputs that produce the worst case, such as a device on the bus, are absent; on the FPGA bench as on the
simulator, none is below its bound ([the run on version 3.4.2](../fpga/results/2026-12-23-bench/RUNLOG.md)).

**Certificates compose.** Each context issues in barrel slots fixed by the configuration,
so another context can reach it only through data: pins, tape and mailboxes, which escert
already treats as unknown inputs. Firmware certified one context at a time therefore stays
certified when the contexts run together, as long as they own disjoint pins, none writes tape
words that another reads as constants, and each shared unit has one user. The two combined
images in the table certify and measure context by context.

### Planted timing bugs

`test/mutation/fw_mutants.py` (`make fw-mutants`) plants the timing bugs firmware authors
make, one per mutant, in the source of each shipped program: a WAITT deleted, an ADDT
deleted, an ADDT's delay cut to a quarter, or a conditional branch inverted. Mutants are
chosen by hashing each program's source lines and the searches are seeded, so the same
firmware always gives the same table, and editing a program changes only its own mutants.
The whole campaign takes over a day on a laptop, so CI runs it in 24 shards
(`.github/workflows/fw-mutants.yaml`) on each change to the firmware, escert, the simulator,
the assembler, the bus models or the instruction set.

Only a site that plants something is drawn: a mutant whose image is the program's own is reported as INVALID, never
counted as certified. A program whose parameter switches it to other code is mutated again as
that build: `spi_target` with `MODE` 1 polls for the falling edge, and `i2c_ctrl` with `I2C_KHZ` 100 runs Standard-mode
timing. The four OLED Pong programs are mutated inside their four-page image, beside the unmutated other three.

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
- **A mutant escert could not prove** (NOT_PROVEN) gets the same random search, then the benches, a host that never
  pauses over a run five times as long, benches aimed at one path, and benches that set the program's clock or tape. A
  fault in that last search is reported beside NOT_PROVEN, never as REFUTED, because a different clock makes a different
  program. If escert certifies that build and it faults anyway, the run fails.
- **A crash** of the checker or the simulator on a mutant is reported as ERROR and fails
  the run, without losing the other results.
- **A mutant that does not assemble**, or that assembles to the program's own image, is
  reported as INVALID and never counted as certified.

On version 3.4.2, with the library at 107 programs ([run](https://github.com/parthDOOM/escapement/actions/runs/51469330048)):

| escert's answer | Mutants |
| --- | ---: |
| REFUTED: a fault, reproduced on the simulator with concrete inputs | 234 |
| NOT_PROVEN: a fault not excluded, and none found by the searches | 35 |
| CHECKED: no admission fault for any input | 755 |
| CHECKED, yet a search or a bench made it fault | **0** |

**NOT_PROVEN is never counted as safe.** When the 26 of an earlier run were followed up one by one, 15 faulted on a bench
built at another clock or tape, and nothing made the other 11 fault. Those are escert being cautious or faults on a path
no search drove, and the campaign does not tell which.

**Protocol checks.** A CHECKED mutant can still break the protocol while satisfying
the admission rules. Most inverted branches are of this kind, because escert already follows both directions of
a branch whose flag depends on inputs. For a certified mutant with a bench, the campaign therefore also records the
bench's own protocol check: the bus models see the protocol fail in 232 of 444, for example a frame with a bad CRC, a
USB device that never enumerates, or a frame never sent. Every unmutated program passes its benches, so each failure is
the mutant's doing. escert and the bus models catch different bugs, and the campaign shows both.

**What the campaign changed.** It found bugs 4 and 5 of the [table above](#soundness-bugs-found-in-escert), the first
the one certified mutant that ever faulted. Mutants that escert located but no search reached marked paths no bench
drove, and benches were aimed at them. Mutants left without an answer showed where escert was too cautious: at a loop
head it now widens a moving bound through more thresholds, it waits longer before widening a loop in a routine called
from several places, and past its key limits it keeps loop counts, constants that every state agrees on, and Z. With
these every shipped program certifies, the largest context's analysis at 56,488 states.

### How strict the bus models are

A firmware case passes when its bus models report nothing, so a model that cannot fail, or
whose limits no case comes near, would pass broken firmware too. The usual measure of such
a check is mutation analysis of the check itself: plant faults in it and see whether a test
notices ([Jahangirova, Clark, Harman and Tonella, ISSTA 2016](https://doi.org/10.1145/2931037.2931062);
[Schuler and Zeller's checked coverage, ICST 2011](https://doi.org/10.1109/ICST.2011.32) is
a cheaper relative). Most of what it would find can be read off one run instead, because the models' checks are
comparisons: a report that no test reaches is a check nothing trips, and the smallest distance seen on each side of a
comparison gives the weak-mutation result ([Howden, IEEE TSE 1982](https://doi.org/10.1109/TSE.1982.235571); [Offutt and Lee, IEEE TSE
1994](https://doi.org/10.1109/32.286422)) for every loosened or tightened limit at once. Weak kills are
necessary, not sufficient: a changed outcome must also reach a verdict.

`test/mutation/judge_probe.py` does this without changing a model file: an import hook
rewrites `sw/escmodels` as it loads, so that each comparison records its outcome and
distance and each report counts its hits. It runs on the laptop, not in CI.

**Can each check fail?** Before the December specification audit, tests reached 43 of 166 report statements. After it,
the software suite and the firmware cases reached 114 of 218, and targeted negative tests reached 86 more, which leaves
18 that no test has tripped. These figures count report statements, some shared by several limits.

**What the mutants that pass every bench do.** On an earlier run, 153 of 312 certified firmware mutants passed every
bench. Beside the shipped program, 92 of those drive exactly the same pins at the same ticks, one starts a stream
earlier, and 60 move edges. Read against each specification most of the 60 are legal, such as a faster bus clock that
still meets every minimum. The others showed gaps in four judges, now closed:

- **1-Wire:** the master model now checks when a device answers a reset and for how long, and an aimed bench holds a
  written 1 low for the full 15 µs the datasheet allows.
- **Stepper:** every interval of the ramp is checked against constant acceleration and against AVR446's recurrence.
- **SD card:** the model checks that the clock stays at 400 kHz or less until the card is ready.

**Two shipped programs were wrong.** `usbpd_tx` started driving the CC line 3.3 µs before the preamble, where USB PD
allows 1 µs. `onewire_dev` missed read slots when the master used the datasheet's minimum times, because it worked out
its next bit after the line rose; it now does so while the slot is still running, and passes at every datasheet minimum
from 8 to 50 MHz. Both are fixed, with tests that fail on the old programs.

**Limits.** This finds the gaps a mutant happens to move an edge into. A limit that a
shipped program breaks where no mutant reaches shows only when each model is read against its specification's timing
table, limit by limit, which is the audit below.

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
(`sw/tests/test_firmware.py`), and nearly all of them again in lockstep on the RTL (`test/cosim`): the 85 firmware cases
and round 2's 96 run all but four of the 107. Of those, `logic_analyzer` is co-simulated in a directed
test, `vga_pong` runs through the chip's pins on the RTL and the final netlist,
`modbus_full` runs its extra functions on the simulator while `modbus_rtu` is
co-simulated, and the 16-second `westminster` tune runs only on the simulator. Round 2's sixteen protocols and what
checked each are in [its results](../heldout/round2/RESULTS.md); the table gives the others.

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

- **`uart_rx` lost bytes sent back to back** below about 100 ticks per bit: the STM32 starts each byte straight after a
  stop bit, and the firmware pushed a byte before watching the line again.
- **`i2c_eeprom` faulted below 20 MHz.** Its 320 ns SDA setup fell under the 7 ticks its two EMITs need, and escert, run
  at those clocks, said so. The setup now has a 7-tick floor and certifies at every clock from 500 kHz.
- **`ps2_device` began a frame 2 µs after a PC stopped inhibiting**, where IBM's T5 asks for 50 µs of CLK high.
- **The flash model cleared WEL when a program or erase began**, and the real part clears it at the end.

One more bug, in three receivers, came from measuring the sampling point on the simulator. **`uart_rx`, `sbus_rx` and
`modbus_rtu` sampled 3.5 ticks late on average, 5 at worst**, because each counted one instruction slot too few between
seeing the start edge and reading the time. With the lag counted, the error is only the slot's quantisation, at most 2
ticks. `test_receivers_sample_at_the_bit_centre` measures it for every slot phase, for the first byte and one back to
back, and its control puts the old constant back and must see +5.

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
of six, and a bench probe did the same at full speed. Ethernet and USB
ran last on version 3.4.2, on 23 December ([the run](../fpga/results/2026-12-23-bench/RUNLOG.md)), and SWD on version 3.4.1,
on 22 December ([the run](../fpga/results/2026-12-22-bench/RUNLOG.md)).

## Outside judges

The recordings in [Real devices](#real-devices) catch a misreading that the firmware and its bus model share, for the devices someone recorded. The outside judges catch it for nearly every program: programs written by other people,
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
and Oregon Scientific by rtl_433 and `ook_oregon`.

**Every judge has a negative control.** The same recording with one pulse of a line
inverted, in the middle of the traffic, must fail the judge's comparison. The controls caught two judges that compared too
little, for 1-Wire and the MAX7219, and both now compare more.

All 62 judges in `judges.py` and all 20 in `test_sigrok_judge.py` agree, and all 82 controls
fail. Together they cover 79 of the 91 programs outside round 2, which has [judges of its
own](../heldout/round2/RESULTS.md). The other twelve:

- The puzzle chip (`puzzle_chip`) has other judges, also from other people: the puzzle's waveform,
  and the gate netlist of the puzzle's own layout, recovered from its GDS, simulated beside the
  program and proved equal to its reference model ([the puzzle chip](26-PUZZLE-CHIP.md)).
- DShot: the only decoder we found carries no licence, so we do not run it.
- MIL-STD-1553B and BiSS C: sigrok has no decoder for either.
- `modbus_full`: its tests run every test of `modbus_rtu`, which a judge does read, and then its extra functions against
  the client model.
- VGA Pong, `westminster` and the seven-segment display: no recording, or no protocol a decoder reads.
- `i2c_timing` and `logic_analyzer` only measure or record a line the test itself drives.
- `eth_rx`: its line is made hard on purpose, with a fast transmitter and moved edges, and `ook` cannot follow it.
- `ws2812_lu`: sigrok's decoder reads a 1 when its high lasts over half the bit, a rule of its own. WorldSemi's current
  table allows a 1 at half, and the line unit's equal cells cannot do better. The LED model checks its every pulse
  against that table.

**On hardware too.** On the FPGA bench, `swd_idcode` debugged a real RP2040 while a logic
analyser recorded the two wires (`fpga/tangprimer25k/swdjudge.py`): the target Pico itself,
running gusmanb's LogicAnalyzer firmware beside its debug port, so neither the recorder nor the
decoder is ours. sigrok's `swd` decoder read every access after the wake-up, 15 in all, off the
real wire exactly as the chip reported it to its host. Each SWCLK phase measured the 640 ns the
firmware is built for, and the control (one SWDIO pulse inverted) fails
(fpga/tangprimer25k/README.md, SWD). The same held on the version 3.4.1 release bitstream on 22
December. It was not repeated on version 3.4.2: nothing that version changed affects this program.

Some readers have limits that the judges work around, and each is explained in the judge's code: `ps2` and the SENT
decoder lose frames sent back to back, `dmx512` misreads such slots, so that line is read as 8N2 UART, IRMP reports some
frames only after a long pause, and rtl_433's tolerance is too wide for EV1527, which rc-switch judges instead.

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

All 85 cases outside round 2 pass with three ticks each way ([run](https://github.com/parthDOOM/escapement/actions/runs/51469330070)), so no program needs a slower setting for real
pads. The closest is `spi_target` in SPI mode 3 at its rated 416 kHz (a 60-tick SCK period
at 25 MHz). Each MISO bit reaches the pad 36 to 51 ticks after the rising edge before it, so it
is set up at least 9 ticks ahead of the rising edge that samples it: room for the 2 ticks of
setup the controller model needs and three ticks of pad delay each way. An earlier version failed at two ticks each way
and was rewritten. `vga_pong`, which has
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
certified state ([the runs](../contracts/results/2026-12-23/soundness-library.txt)). The kernel keeps one state for each
queue depth, and follows the RX mailbox where a program checks it: right after RXREADY, the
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
none failed ([results](../contracts/results/2026-12-21/contract-pins-full.json)). That suite takes 13
hours and was not repeated on version 3.4.2's netlist, because nothing the version changed affects these
images: they run the same, instruction for instruction, on both versions' simulators, and the netlist is
proved equal to its RTL. The directed cases did run again on version 3.4.2: on the RTL (`make
contract-rtl`, which CI runs on every push), and through the pins of its netlist without delays and with SDF timing at the
three corners (28-CONTRACTS gives the commands).

## Test suites

| Suite | Tests | Result |
| --- | ---: | --- |
| Software (`make sw-test`): assembler, simulator, certificates, models, firmware against bus models, line unit and USB, tape tools, capture export and SUMP bridge, bring-up script, learned protocols and their receivers, firmware and models against real devices, sigrok's decoders as judges, VGA and OLED Pong, the DOOM console's load model, the site's make-it-late audit, the firmware at 33 to 50 MHz | 3,117 | Pass (on the laptop), 7 skipped by design: the five tests of functions only `modbus_full` has, which are not run against `modbus_rtu`, and the microscope's two runs on a netlist read back from a hardened GDS (`MICROSCOPE_*`, [above](#non-interference-under-a-microscope)). Without `sigrok-cli` the sigrok tests skip as well, and without the puzzle's files (`PUZZLE_REPO`, `make puzzle-files`) its six; CI provides both |
| Chip level on the RTL (`make test`) | 12 | Pass |
| Chip level on the final gate-level netlist (`make gl-test`) | 12 | Pass on the v3.4.2 netlist without delays; with its SDF timing at 20 ns at the three corners, 12 each |
| Co-simulation and line unit lockstep on the RTL with the standard-cell clock gates and latch banks (`CELLS=yes make cosim-parallel line-test`) | all | Pass |
| Co-simulation (`make cosim`): 200 random programs, 100 corner programs, 85 firmware cases with bus models, directed tests; round 2's 96 cases in a job of their own | all | Pass |
| Host interface (`make host-test`) | 29 | Pass |
| Core unit tests (`make unit-test`) | 45 | Pass |
| Bus monitor (`make mon-test`) | 1 | Pass |
| Line unit lockstep (`make line-test`) | 20 runs, 4.0 million edges | Pass |
| Newer firmware (SWD, SPI target, NEC, NEC rebuilt for 33 and for 50 MHz, both pin banks at once, VGA Pong) and a protocol learned from the chip's own capture, through the chip pins (`make pin-test`, `make gl-pin-test`) | 9 | Pass on the RTL and on the final netlist |
| Bring-up script on the chip RTL (`make bringup-test`) | 3 | Pass |
| FPGA bench scripts against the simulated chip (`make bench-test`): bring-up through barepico, pin identification, and the Ethernet, USB, SWD, refusal, learning, held-out, puzzle chip and probe benches | all | Pass |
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
- **Ten RTL bugs, found by the proofs or by review and fixed.** No program here reached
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
  - D-82 (by X7; fixed in 3.4): a program write refused during live reload refused only its byte, so a later word of the
    same frame could still be written into a running program. A refused command now ignores the rest of its frame, and
    two planted bugs undo the fix.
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
- **The units behind fifteen instructions.** The instruction proof checks what an
  instruction hands the pins, mailboxes, tape, capture unit, line unit and bus monitor, and
  what it reads back from them, but not what those units then do on their own. That rests
  on their own proofs and lockstep tests. For the capture unit the proofs now reach its
  records: what each holds, when it is generated and drained, and how the region ends,
  wraps or overflows are proved against a model of §6.5 (C5, C7 to C13). That a word
  written to the tape then reads back is proved through the port (Y1 to Y8) and for the
  memory macro around the vendor's model, bounded to 10 cycles (Y9). The input history is
  proved against a model of §6.3 (E1, 3.4.1).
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
- **The hardware bench is an FPGA.** On version 3.4.2 all 107 library programs match the model and their certificates
  there, 84 by the digest on the board and 23 by replaying the chip's record on the model afterwards, and two programs
  `escert` refutes are refused where it and the model said, with no late or unowned edge reaching a pin
  ([the run](../fpga/results/2026-12-23-bench/RUNLOG.md), [the bench](../fpga/tangprimer25k/README.md)).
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

Version 3.4.2 passed every workflow on 24 December, all at `b6236f5`:

- **Tests** ([run](https://github.com/parthDOOM/escapement/actions/runs/51469330070)): the software, chip, lockstep, certificate, lead, pad and judge jobs, and round 2's.
- **Formal** ([run](https://github.com/parthDOOM/escapement/actions/runs/51469330037)): all 162 tasks, which are 92 main tasks with 50 unbounded core tasks among
  them, 58 bounded checks and 12 `formal-v2` tasks; and all 207 controls failed as they should.
- **Harden** ([run](https://github.com/parthDOOM/escapement/actions/runs/51469330239)): from scratch it gave the local harden's netlist and geometry, and passed the
  precheck, the gate-level chip tests, both netlist equivalence checks and the GDS reader's controls.
- **Mutation** ([RTL](https://github.com/parthDOOM/escapement/actions/runs/51469330011), [firmware](https://github.com/parthDOOM/escapement/actions/runs/51469330048)): the counts [above](#mutation-testing).

The FPGA bench ran on version 3.4.2 the evening before, and showed the four faults of version 3.4.1 on its bitstream and
none of them on version 3.4.2's ([record](../fpga/results/2026-12-23-bench/RUNLOG.md)). Pong, DOOM, probing, measured
I²C, the connector replay, SWD and the SPI targets' wire check last ran on version 3.4.1, on [22
December](../fpga/results/2026-12-22-bench/RUNLOG.md). Nothing version 3.4.2 changed affects them: their programs are
unchanged, and on the simulators of both versions, with a quiet bus and with random inputs, every commit and every pin
agreed.

| Workflow | Runs on | Checks |
| --- | --- | --- |
| `test` | every push | chip tests on the RTL and the bring-up script on it; the software tests, in a job of their own; timing certificates, lockstep co-simulation with the instruction checker, the certificates against the RTL's measured leads (`proof_table.py`), the outside judges and the pad audit, firmware through the pins; the contract images on the RTL and through the pins (`make contract-rtl`); the line unit lockstep on the behavioural RTL; the co-simulation and the line unit lockstep again on the standard-cell models (Icarus Verilog 13). Held-out round 2 has a job of its own, `round2`, on four runners: its cases in lockstep, their certificates against the measured leads, and its outside judges |
| `formal` | a change to `src/` or `formal/` | seventeen jobs, each a share dealt by measured time: the properties and covers, the instruction proof among them, with the tripwire, line unit, non-interference, tape and digest-from-reset proofs and the monitor's checks from reset (`make formal-props formal-v2`, four); the unbounded core proof, one task per assertion group (`make formal-pdr`, four); the bounded check from reset, one task per assertion group (`make formal-bmc`, three); and the planted bugs that must make each fail (`make formal-teeth`, six). A last job puts the shares together for the results page |
| `mutation` | a change to `src/`, `test/` (but the firmware campaign, the outside judges, the puzzle and the microscope), the simulator, the assembler, the bus models, the host library, the instruction set or the equivalence script | the whole mutation campaign in 80 shards on the standard-cell models (Icarus Verilog 13), after a baseline of every suite, with the equivalence check of survivors; the shards are dealt by each mutant's time in earlier runs (`test/mutation/costs.json`), the canaries run once beside them, and the summary requires the canaries and exactly one result per mutant |
| `fw-mutants` | a push to any branch that changes the firmware, `escert`, the simulator, the assembler, the bus models, round 2's cases, the instruction set or the campaign's own files | the firmware mutation campaign (`make fw-mutants`) in 24 shards: every planted timing bug against `escert`, and each certified one attacked on the simulator |
| `gds` | a change to the RTL, the macros or the flow, or to what its gate-level tests run (the chip testbench, the host, assembler, simulator and models they use, the instruction set and their two firmware programs) | LibreLane layout, then in the same job the Tiny Tapeout precheck, chip tests on the gate-level netlist, and that netlist against the RTL of its commit (`formal/equiv.sh`); then the GDS read back with KLayout, compared with that netlist and proved equal to the RTL, after its three controls (`formal/gds_equiv.sh`) |
| `equivalence` | by hand, after a change to the proof alone | the newest harden on the branch with the same `src/` against the RTL (`formal/equiv.sh`) |

The site's build reads the latest completed master runs and their available job summaries
(`site/tools/ci_results.py`). It reports when a newer run is in progress and shows the
inline equivalence step of the same layout run, including skipped or unavailable results.
The bounded-check summary distinguishes fresh passes from reused passes. A software test
(`sw/tests/test_ci_summary.py`) keeps the list of `make formal-props` tasks in the summary
equal to the Makefile's. The formal jobs and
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
CELLS=yes make mutation JOBS=8                                   # mutation campaign, 8 mutants at a time (hours; CI: 80 shards dealt by cost)
```

The suites run in parallel where they can: `sw-test` uses every core when pytest-xdist is
installed, `cosim-parallel` splits the random programs and the firmware runs across `JOBS`
simulators from one build (without `COSIM_CASES` it runs round 2's 80.6 million ticks too),
`formal` proves the core's assertions as parallel tasks, and the mutation campaign runs `JOBS`
mutants at once.

Every simulation target also runs on Verilator with `SIM=verilator` (5.036 or later), three to seven times faster on the
long suites. Icarus stays the default and the reference; CI uses version 13, since the distribution's
12.0 gives X on the PDK's cell models.
