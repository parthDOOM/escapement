# The puzzle chip

In August 2026 Jane Street published a reverse-engineering puzzle: the layout of a small chip
in the open SkyWater 130 nm process, a GDS file with no netlist and no description, and a
waveform of the chip answering one input ([Can you reverse engineer an
ASIC?](https://blog.janestreet.com/can-you-reverse-engineer-an-asic/), Anish Singhani and
Benjamin Devlin; results in [Results from the ASIC
puzzle](https://blog.janestreet.com/asic-puzzle-results/), October 2026). The chip turned
out to judge Star Battle boards. Our solution recovered its gate netlist from the layout,
simulated it, and found the board it accepts and the messages it can give.

Firmware 91, `firmware/puzzle_chip.asm`, makes Escapement behave as that chip, pin for pin,
at a clock of up to about 176 kHz. It is the same kind of work as every other program here,
emulating a device from its specification, except that the specification was never written
down: it is the netlist recovered from a layout. So the program is held to that netlist
itself, to a reference model proved equal to the netlist, and to the puzzle's own waveform.

The names in this repository are neutral (`puzzle_chip`, the model `starchip`). The puzzle,
its files and the reverse engineering are Jane Street's and its solvers'; the puzzle closed
before this program was written, and its results are published. The program contains the
board the chip accepts, so it gives the puzzle's answer away.

## What the chip does

The chip has four inputs (`clk`, `rst_n`, `enable` and the data bit `I`) and nine outputs (the
byte `O[7:0]` and `success`). After a reset, each rising clock edge with `enable` high takes
`I` as the next cell of an 11 × 11 board, row by row. The edge after the 121st cell shows a
verdict on `success` and the first byte of a 16-byte reply on `O`, and each later edge the next
byte, until a reset. A board is valid when every row, every column and every one of eleven
irregular regions holds exactly two stars and no two stars touch, even diagonally. The
replies are:

| Board | Reply | `success` |
| --- | --- | --- |
| valid | `(* TWO STARS *)` | high |
| no star | `EMPTY SKY` | low |
| all 121 cells stars | `BIG BANG` | low |
| every count right, but some stars touch | `TWO"NOT TOUCH` when `net_589` reads 0 (see below) | low |
| anything else | `TRY AGAIN` | low |

Exactly one board is valid (part B below), and it is the solution.

**The undriven net.** One net of the layout, `net_589`, joins two cell inputs and is driven by
nothing. The puzzle's authors say in their results post that this was a bug in their
layout, caught in an LVS pass and left in as an extra easter egg. Its value decides the
touching reply's text: with 0 the reply is `TWO"NOT TOUCH`, with 1 it is `TWO NOT TOUCJ`
followed by the bytes `0x02` and `0x10` (bytes 3, 12, 13 and 14 differ). Nothing else
depends on it. The layout leaves `net_589` undriven, and the published files do not decide
its value: the puzzle's waveform never reaches the touching reply, so it passes with either.
The firmware's default build takes 0, the value our solution's netlist happened to keep when
the waveform could not decide it, and the build with `.equ puzzle_chip.FLOAT, 1` takes 1.
Both builds are held to every check below.

## How the program works

A context sees one pin bank, and the chip's inputs and its byte output do not fit one bank,
so two contexts share the work through the tape:

| Context | Bank | Job |
| --- | --- | --- |
| 0, the checker | B | Watches `clk` and `rst_n` on B0 and B1, reads `enable` and `I` on B2 and B3, checks the board, drives `success` on B4 (`uo_out[7]`), and writes the byte `O` should show into a tape word |
| 1, the mirror | A | Copies that tape word onto `uio[7:0]`, push-pull, every 10 ticks |

The checker polls. On a rising edge with `enable` high it shifts the cell into a register
that holds the last rows with an empty column after each row, so the left, upper-left, upper
and upper-right neighbours are fixed bits of it and one AND says whether a new star touches
another. A table on the tape, one word per cell, names the cell's column and region counters
and flags the end of a row, the last cell of a column and the last cell of a region; a star
bumps its two counters, and a row, column or region is checked as soon as it is complete. The
verdict is the star count, a "bad count" flag and a "touching" flag; the reply is copied from
the tape one byte per edge. A low `rst_n` at any poll goes back to the reset state at once,
as the chip's asynchronous reset does: the reset writes 0 to the tape word first, since `O`
is the output that takes longer to clear (the checker sees `rst_n`, writes the word, and the
mirror copies it out), and only then clears `success`.

Both contexts are paired (`.pair`, idiom 15 of the [firmware guide](14-FIRMWARE-GUIDE.md)):
each also takes the slot of the context two above it, which stays off, so each commits an
instruction every 2 ticks instead of 4. The program uses two of the chip's four contexts
anyway, so pairing costs nothing, and it halves each of the times the rating is made of: the
checker's poll loop (10 ticks), its work per cell, and the mirror's copy loop.

**Rated timing.** In ticks of the chip's clock (40 ns at 25 MHz), the emulated clock may
have a period down to 142 ticks (5.68 µs, about 176 kHz), a high phase down to 10 ticks
and a low phase down to 37 ticks (`CLK_PERIOD`, `CLK_HIGH`, `CLK_LOW` in the program). The
low phase is also the setup time of `enable` and `I`, and the time a low `rst_n` takes to
clear `O` and `success`.

Where the checker's poll falls when an edge comes is not set by where the clock starts alone:
the checker restarts its poll loop a fixed time after each edge it sees, so the phases before
an edge set it too. The mirror's loop runs free, so the start moves it, and the start also
sets the phase the checker's polls keep for the whole frame, through the `WAITP` that waits
for the end of a reset: a wait retries on a 4-tick grid, not every 2 ticks.

Each limit is therefore held fixed while the period takes 10 consecutive values, so that the
other phase covers the checker's 10-tick poll loop, each at 20 starts, which covers the
mirror's 10-tick loop and the 4-tick grid together, on the solution, a full board sent after
an idle edge and again on the first edge after the reset, a reset during the reply and a
reset one edge long. One tick past each limit some alignment misses the model, so the numbers
are the bound and not a margin below it. The tests cover periods 142 to 151; when the numbers
were found, both limits were also checked, once, at every period from 152 to 201 ticks and
from 284 to 293, and with high phases of 30 to 90 ticks at 142 to 151.

The 20 starts came from a second miss while these numbers were found: with 10 starts the
low phase seemed to hold at 36 ticks, until one run in a thousand at a period of 144 cleared
`O` a tick late; with 20 starts, which reach the `WAITP` grid, 36 fails and 37 holds.

**How the rating was found wrong.** Until 6 December the program was unpaired and rated a period
of 248 ticks (9.92 µs), a high phase of 20 and a low phase of 65, and its tests swept only the
start of the clock. That moved the mirror but never the checker, so each test reached one of the
checker's five poll positions. Building the site's playground case, a full board sent on the
first edge after the reset showed its reply one edge late at 248 ticks. In the search for the
new limit, a reset during the reply failed to clear `O` in time at 256 ticks with the shortest
low phase, while the same low phase passed with a period of 768 ticks. The trace showed why. The
reset reached `O` through three loops in turn (the checker's 20-tick poll, four instructions
clearing `success` before the tape word, and the mirror's 16-tick copy). With the checker's poll
just missing the edge, `O` cleared up to 77 ticks after `rst_n` fell. With the shortest high
phase, when the checker was still finishing the edge before, it took up to 105. The rating had
held only where the tests happened to land.

The fix is in the program, not the number: both contexts paired, the tape word cleared
first, and the tests made to move the checker as well as the mirror. A reset now clears `O`
within 37 ticks once the high phase is 30 ticks or more, and within 51 with the shortest high
phase, which the rated period only allows with a low phase of 132 ticks or more. The program
is the same 148 words: the reset's first six instructions reordered, and the two deadline
constants and the mirror's step shortened for the 2-tick slots (`LAT` 13 to 7, `MLEAD` 5 to
3, the mirror's 16 ticks to 10); pairing itself is a setting the host loads, not code.

Both contexts are certified: `escert` answers CHECKED for each, with a lead of at least one
tick (context 0: 55 event sites, 15,806 states; context 1: one), and one tick less on either
context's deadline constant (`LAT`, `MLEAD`) is not certified, so both leads are exact. The
program is 148 words; it loads 201 tape words and uses 226, its counters, flags and output byte
among them.

## The judges

| Check | What it compares | Its control (must fail) |
| --- | --- | --- |
| Model equals netlist (parts A, B, C) | The reference model against the recovered netlist, on every input sequence after a reset, by proof | A region moved, the other `net_589` value, a gate in the success cone inverted, the success text changed: each gives a counterexample |
| Firmware against the model | The program on the ISS against the model, before every rising edge: 17 sequences (the solution, touching boards, near misses, the other replies, short and long frames, resets mid-frame and mid-reply, random inputs) | A descriptor that moves one of the solution's stars into another region must answer `TRY AGAIN` |
| Firmware against the netlist | The same sequences against the recovered netlist itself, simulated gate by gate, for both `net_589` values | The netlist with the other `net_589` value must differ on a touching board |
| Firmware against the puzzle's waveform | `example_inputs.vcd`, every event time-scaled to the emulated clock, judged by the outputs the waveform itself records (it shows `TRY AGAIN` twice) | A build whose reply has a changed byte must differ |
| Timing | The rated limits at every alignment | One tick past each limit must fail |
| Co-simulation | The program on the RTL against the ISS, commit by commit, with the solution sent at the rated clock and the model judging the pins | The pin check is the model and driver of the row "Firmware against the model", whose control must fail there; the lockstep comparison is the one the RTL mutation campaign holds to its planted faults on its 47 bus-model cases, which do not include this one (every case there costs every mutant its time) |
| Certificate | Every event ahead of its deadline, for any input | The firmware mutants: of the timing bugs planted in the program, none that can fault may be certified |

**The proof that the model is the netlist.** `test/puzzle/starchip_ref.v` restates the chip as
readable RTL (the counters, the touching test and the replies as tables), and
`test/puzzle/equiv_puzzle.sh` builds a miter of it and the recovered netlist that gives both
the same inputs on every step, `rst_n` low on the first. Part A proves `success` always
equal, and `O` equal except while the success reply shows; part C proves `O` equal as well,
for every sequence that sends the solution's cells; part B (`unique_board.py`, an exhaustive
search) proves that the solution is the one valid board, so the success reply shows only
after it. Together they give equal outputs on every input sequence. Parts A and C hold by
1-induction, the step strengthened by an invariant that relates the two designs' counters,
both asserted in the base case and in the step, and each proves in about ten seconds.
ABC's `ind` was first calibrated on two small designs, one 1-inductive and one only
2-inductive, to read its depth correctly.

One tool pitfall is worth knowing: Yosys's `proc_rom` turns a case table into a ROM, and
`memory_dff` then merged the netlist's unreset byte counter into that ROM's read port, which
leaves the induction step a free copy of the counter. The flow runs `proc -norom`.

**Where the puzzle's files come from.** Nothing of the puzzle is kept here: Jane Street's
repository has no licence, and the netlist is derived from its GDS. `test/puzzle/fetch.sh`
clones [their repository](https://github.com/janestreet/asic-puzzle-2026) and the Sky130
standard-cell library at pinned commits, checks the files' SHA-256, and rebuilds the netlist
with KLayout (`extract_puzzle.py`, the solution's extraction: the routing layers merged,
vias joined, each cell pin placed on the net its LEF shapes touch). The rebuilt netlist must
hash to the one the proofs were run on, so a newer KLayout or library cannot change what the
judges judge without failing. CI runs this, the tests that need the files and
`test/puzzle/prove_all.sh` (the four proofs and the five controls) on every change. The
first run there (run 47525055278) took 9 seconds to install KLayout, fetch and rebuild, and
4 minutes 45 seconds for the proofs and controls, 202 s of it the control that changes one
character of the reference model's success text; the tests that need the files ran among
the other software tests. On the laptop the three take about 7 seconds, 36 seconds and 4.5
minutes.

**On the FPGA bench** (version 3.4; [the bench](../fpga/tangprimer25k/README.md#the-puzzle-chip)).
The Pico plays the puzzle's tester (`fpga/tangprimer25k/puzzlebench.py`): it drives `clk`,
`rst_n`, `enable` and `I`, and samples `O` and `success` just before each rising edge. On
6 December the paired program ran 113 sequences on each build: the 17 tests above and
96 sequences from `test/puzzle/stimuli.py`. The judge compares readings from the second
rising edge of each sequence, after the reset prefix. All 18,847 compared readings
matched the reference model across 18,960 stimulus periods per build. The control holds:
on each of the 42 sequences whose reply `net_589`
changes, each build shows its own value and not the other's. No context faulted, both
contexts' smallest leads were 1, their certificates' bound, and the proof tripwires stayed
clear. The laptop judges the readings again, running the model itself, and finds all 226
runs equal. The Pico plays the clock at about 2.3 kHz, so the bench shows the behaviour; the
rated clock is the simulation's to check, as above. The unpaired program of 4 December gave
the same results on the same bitstream, and there the bring-up's stage 5 also ran it with
its inputs idle: its digest was the model's. On version 3.4.1, on 13 December, stage 5 ran
the paired program the same way, digest equal to the model's and both leads 1, their bound
([the run](../fpga/results/2026-12-13-v341-regression/RUNLOG.md)). On 22 December the
puzzle bench itself ran on the version 3.4.1 release bitstream: 113 of 113 sequences as the
model says on each image, the control 42 of 42 on each, leads 1 and 1, and 226 of 226 runs
equal to the model in the laptop's judge, with the clock's shortest period 409 µs
([the run](../fpga/results/2026-12-22-bench/RUNLOG.md), item 7).

## Rerunning it

```
make puzzle-files              # the puzzle's files, fetched and rebuilt (needs Python with klayout)
PUZZLE_REPO=test/puzzle/build/puzzle make sw-test    # the judges that need them, with the rest
make puzzle-proofs             # parts A and C for both net_589 values, and the five controls
python -m escert firmware/puzzle_chip.asm
```

Without `PUZZLE_REPO` the six tests that need the puzzle's files skip; everything else,
including the co-simulation case and part B, needs none.
