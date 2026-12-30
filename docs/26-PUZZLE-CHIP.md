# The puzzle chip

One program, [`puzzle_chip`](../firmware/puzzle_chip.asm), makes Escapement stand in for another chip, pin for pin:
the one of Jane Street's [reverse-engineering puzzle](https://blog.janestreet.com/can-you-reverse-engineer-an-asic/)
of August 2026. The puzzle gave out a layout in SkyWater 130 nm and a waveform, without a netlist or a description. We
recovered the netlist from the layout, and the program is held to that netlist.

![The puzzle chip's board and reply](img/puzzle-chip.svg)

The puzzle is closed and its [results](https://blog.janestreet.com/asic-puzzle-results/) are published. The picture,
like the program, gives the answer away.

[`escrtl`](34-CHIPS-FROM-VERILOG.md) translates small chips whose Verilog exists. Here there was only the layout, so
the program is written from the rules that the netlist turned out to hold. [What it takes to translate the chip after
all](#from-verilog) is further down.

[What the chip does](#what-the-chip-does) ·
[The program](#the-program) ·
[How fast](#how-fast) ·
[The netlist and the model](#the-netlist-and-the-model) ·
[What judges the program](#what-judges-the-program) ·
[From Verilog](#from-verilog) ·
[Running it](#running-it)

## What the chip does

It judges Star Battle boards. A board has 11 × 11 cells and is valid when every row, every column and each of the
eleven regions holds exactly two stars and no two stars touch, even diagonally.

After a reset each rising edge of `clk` with `enable` high takes `I` as the next cell, row by row, while `O[7:0]` and
`success` stay 0. The first rising edge after the one that took the 121st cell shows the verdict on `success` and the
first byte of the reply on `O`. Each later edge shows the next byte, whatever `enable` is. A reply has 16 bytes,
filled up with zeros. After the last one `O` stays 0 and `success` stays as it is until a reset, which clears both at
once.

| Board | Reply | `success` |
| --- | --- | --- |
| valid | `(* TWO STARS *)` | high |
| every count right, but stars touch | `TWO"NOT TOUCH`, or another text ([below](#the-net-that-nothing-drives)) | low |
| no star | `EMPTY SKY` | low |
| 121 stars | `BIG BANG` | low |
| any other | `TRY AGAIN` | low |

An exhaustive search ([`unique_board.py`](../test/puzzle/unique_board.py)) finds one valid board.

### The net that nothing drives

One net of the layout, `net_589` in our netlist, joins two inputs and no output. The authors write that it was a bug
in their layout, which they caught in an LVS pass and left in as an extra easter egg. It reaches the pins only in the
reply to touching stars. The authors' text is `TWO NOT TOUCH`, and no value of the net gives it: at 0 the reply is
`TWO"NOT TOUCH`, and at 1 it is `TWO NOT TOUCJ` with the bytes 0x02 and 0x10 after it. A wire without a driver has no
defined level, and the published waveform never gets to this reply, so the files do not decide between the two. The
program takes 0, and 1 when it is built with `FLOAT` set to 1. Each build is held to the netlist with the same value.

## The program

A context sees the pins of one bank, and the chip's 13 signals need both, so two contexts share the work through the
tape:

| Context | Pins | Job |
| --- | --- | --- |
| 0 | Bank B: `clk`, `rst_n`, `enable` and `I` on `ui_in[3]` to `ui_in[6]`, `success` on `uo_out[7]` | Takes the cells, checks the board, and writes the byte that `O` should show to a word on the tape |
| 1 | Bank A: `O[7:0]` on `uio[7:0]` | Copies that word to the pins every 10 ticks |

Both are in [pair mode](01-ARCHITECTURE.md#pair-mode): the two other contexts stay off, and each of these runs an
instruction every two ticks instead of four. Together they are 148 of a page's 256 words. On the tape they use 226:
the table of the cells (121), the counters (22), the replies (80), two flags and the byte for `O`.

**Two stars that touch** show in one `AND`. Register `r0` holds the cells taken so far, with an empty column after
each row, so a row is 12 bits long and the four neighbours that came before a cell are always the same four bits. For
a star:

```text
.equ NBR, (1 << 1) | (1 << 11) | (1 << 12) | (1 << 13)   ; left, upper right, above, upper left

    SHL   r0, 1
    ADDI  r0, 1              ; the new cell is a star
    MOVI  r3, NBR
    AND   r3, r0             ; Z = 1: it touches none
```

An empty cell only shifts. At the end of a row one more shift puts in the empty column, which keeps the last cell of a
row from being a neighbour of the first cell of the next.

**The counts** are on the tape. The table names, for each cell, the counter of its column and of its region, and marks
the last cell of a row, a column, a region and the board. A star adds one to both counters. A row, column or region is
checked when its last cell has come, and a wrong count is remembered in one flag. After the 121st cell the verdict
takes the number of stars and two flags.

**A reset** is asynchronous on the chip. The program looks at `rst_n` whenever it waits for an edge, and while it
works on a cell it does not, for up to 132 ticks. It clears the byte for `O` first, because that still has to go
through the other context, and then `success`.

## How fast

The limits are counts of ticks and hold at any clock of the chip:

| | Ticks | At 25 MHz | At 50 MHz | What sets it |
| --- | ---: | ---: | ---: | --- |
| Shortest period | 142 | 5.68 µs, 176 kHz | 2.84 µs, 352 kHz | A star in the last cell of a full board, which ends a row, a column and a region, and then the verdict |
| Shortest high phase | 10 | 0.40 µs | 0.20 µs | One pass of the loop that looks for the edge, five instructions |
| Shortest low phase | 37 | 1.48 µs | 0.74 µs | A reset on its way through both contexts to `O` |

The three inputs beside the clock change with its falling edge, as in the puzzle's waveform, so the low phase is also
the setup time of `enable` and `I`. A reset lasts at least one period; a shorter pulse can fall between two looks and
be missed. `O` and `success` have settled before the next rising edge, where a tester reads them. An edge with
`enable` low is held to the same limits.

A program that polls a clock is only as good as the alignments it was tested at. Our first version, with a period of
248 ticks, was tested with the clock started at every tick of the loop, and that was not enough. The checker starts
its loop again after each edge it sees. Where it looks for the next one therefore depends on the length of the phases
and not on the start, and every test had met one of the five possible positions. In others a reset reached `O` 40
ticks too late.

The tests now make two sweeps. One holds the high phase at 10 ticks while the low phase goes from 132 to 141, and the
other holds the low phase at 37 while the high phase goes from 105 to 114, so each begins at the shortest period. The
ten lengths move the checker. Each runs at 20 starts, which move the copying context and the grid on which a wait for
the end of a reset retries, and with five sequences: the valid board, a full board on the first edge after a reset, a
full board on the second, a reset inside a reply, and a reset one period long. All 2,000 runs agree with the model,
and one tick past any of the three limits some run fails. A further run at the shortest period took every high phase
from 10 to 105 ticks, at four starts each, and its 1,920 runs agree as well.

The [certificate](33-CERTIFICATES.md) covers the other half, that no event is late whatever the inputs do. Both
contexts have a bound of one tick, because each asks for its pins to change as soon as its instructions allow, and the
bench measures one.

## The netlist and the model

The rules are written down twice. The [model in Python](../sw/escmodels/starchip.py) judges the program, and the [one
in Verilog](../test/puzzle/starchip_ref.v) is proved equal to the netlist. The Python one is compared with the netlist
too, on 118 sequences for each value of `net_589`. For the proof a miter gives the Verilog and the netlist the same
inputs. The first step is a reset, and from then on `rst_n`, `enable` and `I` are free in every step:

| | What is shown | How |
| --- | --- | --- |
| A | `success` is always equal, and `O` is equal except while the reply `(* TWO STARS *)` is showing | 1-induction |
| B | Exactly one board is valid | Exhaustive search |
| C | `O` is equal then too, for every sequence that sends this board's cells | 1-induction |

The winning reply needs a part of its own because the chip does not store it in the clear. The netlist decodes it with
an 8-bit checksum of the board, so its bytes are right only after the right board. By B that is the only board they
can follow, and the three together cover every input sequence. A and C are proved for both values of `net_589`, in
about ten seconds each. The step holds because of an invariant that ties the counters of the two designs to each
other, which is proved along with the outputs. Five controls have to fail and do, each with a counterexample: a cell
moved to another region, the other value of `net_589`, a changed letter in the reply, and a gate of the netlist
inverted, once in A and once in C.

One trap was in the tools. The counter of the reply's bytes has no reset in the netlist. That is harmless, since every
edge before the reply clears it, and the invariant says so. But Yosys's `proc_rom` made a ROM of a reply table,
`memory_dff` then drew the counter into the ROM's read port, and the induction step got a second copy of it that no
invariant mentioned. We run `proc -norom`.

**The puzzle's files are not here**, since their repository has no licence. [`fetch.sh`](../test/puzzle/fetch.sh)
clones [it](https://github.com/janestreet/asic-puzzle-2026) and the SkyWater cells at fixed commits and extracts the
netlist again with KLayout: 728 logic cells, 69 of them flip-flops, among 1,618 with the taps, decoupling cells and
diodes. Its hash has to be the one the proofs were made with.

## What judges the program

| Judge | Where | What has to fail |
| --- | --- | --- |
| The model | Simulator, 17 sequences: every reply, near misses, short and long boards, resets inside a board and inside a reply, random inputs | A build with one star's cell in another region |
| The recovered netlist, gate by gate | Simulator, the same 17, for both values of `net_589` | The netlist with the other value |
| The puzzle's own waveform, slowed down from its 10 ns period to one the program can follow | Simulator. It holds two boards, both answered `TRY AGAIN` | A build with one letter changed |
| The model, at the rated clock | RTL in [lockstep](04-VERIFICATION.md#two-implementations-of-one-specification) with the simulator, the valid board | As in the first row |
| The model | [FPGA bench](../fpga/tangprimer25k/README.md#the-puzzle-chip), 113 sequences for each build | The other build's reply to touching stars |

The model and the netlist are compared with `O` and `success` just before every rising edge.

On the bench a Pico W plays the puzzle's tester. On 27 December 2026, on version 4, all 226 runs gave what the model
says, 18,847 readings for each build. In 42 of the 113 sequences the reply depends on `net_589`, and there each build
showed its own text and not the other's. No context faulted. The Pico, in MicroPython, makes a clock of about 2.3 kHz,
so this shows what the chip answers, and the simulator shows how fast.

## From Verilog

Could `escrtl` have made the program? Not from what the layout gives. From the recovered gates it found no program in
the time we gave it: after synthesis the counters are loose bits, and nothing says which of them belong together. From
the model we wrote for the proof, the smallest program had 4,486 words, where 512 fit, because it compares all 22
counters in one step.

Someone has to find the rules first, and then write them for a machine that does one thing after another.
[`starchip_small.v`](../test/puzzle/small/starchip_small.v) differs from the model in four ways:

- **Counts are judged as they change.** One number says how many columns and regions hold exactly two stars, and a
  flag whether a finished row did not. The verdict is a comparison with 22.
- **The columns' counters turn** by one place with every cell, so the current one is always in the same two bits. Only
  the region's has to be looked up.
- **An empty column follows each row**, as in our own program, so a cell's four earlier neighbours are the same four
  bits everywhere.
- **One table of 128 words** gives the region of each cell while the board comes in, and the text of the reply
  afterwards.

It is [proved](../test/puzzle/small/prove.sh) equal to the model for every input after a reset, and so to the
recovered netlist with `net_589` at 0. The induction takes eleven seconds, and three planted mistakes fail it. `make
translate CHIP=test/puzzle/small` then writes a certified program:

| | Our program | Translated |
| --- | ---: | ---: |
| Instructions | 148 | 364 |
| Words on the tape | 226 | 142 |
| Shortest period of `clk` at 50 MHz | 2.84 µs | 19.1 µs, two steps of 478 ticks |
| The 17 sequences on the simulator | all right | all right |

It takes a step at every change of its pins, falling edges included, because the reset waits for no clock. With a step
at each rising edge only, a reset in the middle of a reply cleared the outputs one clock late, the one difference in
the 17. The bench ran our own program.

## Running it

The [playground](https://parthdoom.github.io/escapement/#play) has the program at its rated clock, with boards to
choose from. From the repository:

```sh
make puzzle-files                                    # fetches the puzzle and extracts the netlist; needs klayout
make puzzle-proofs                                   # A and C, the small Verilog, and eight controls: five minutes
make translate CHIP=test/puzzle/small                # the program from Verilog; needs Yosys and Icarus Verilog
export PUZZLE_REPO=$PWD/test/puzzle/build/puzzle     # the netlist and the waveform as judges, too
cd sw
python -m escert ../firmware/puzzle_chip.asm
python -m pytest tests/test_puzzle_chip.py tests/test_puzzle_tools.py tests/test_puzzle_translated.py
```
