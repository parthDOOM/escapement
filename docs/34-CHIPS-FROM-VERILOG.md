# Chips from their Verilog

`escrtl` reads the Verilog of a small chip and writes an Escapement program that does the same on the pins. Four chips
that other people designed for Tiny Tapeout run this way: an I²C register chip, an SPI PWM driver, an infrared
receiver and a 74HC595 shift register. On the FPGA bench each program was compared with its original, the author's own
Verilog in the same FPGA, for 12 million steps, and the pins were the same in every one. The cost is speed: one
clock of the original takes the program 146 to 340 ticks, so the I²C chip runs on a bus of up to 20 kHz.

The library's programs start from a protocol's specification. This began with the question whether a program could
also start from a chip that already speaks the protocol. Its Verilog says what every output does at every clock, and
the original can be run beside the program to judge it.

[The four chips](#the-four-chips) · [Using it](#using-it) · [How a program is made](#how-a-program-is-made) ·
[Two programs](#two-programs-in-step) · [Checks](#how-it-is-checked) · [On the FPGA bench](#on-the-fpga-bench) ·
[Other designs](#other-published-designs) · [Limits](#limits) · [Earlier work](#earlier-work)

## The four chips

| Chip | What it does | Instructions | Ticks a step | At 50 MHz |
| --- | --- | ---: | ---: | --- |
| [`i2c_regs`](../test/chips/i2c_regs), Jonas Nilsson | Eight bytes of memory, an I/O pin and a PWM level behind I²C address 0x70 | 431, or 498 as [two programs](#two-programs-in-step) | 340, or 196 | an I²C bus at 10 kHz, or 20 kHz |
| [`spi_pwm`](../test/chips/spi_pwm), Ivan Krasin | Seven PWM outputs, set over SPI | 230 | 202 | a clock of 247 kHz; its author gives 1 kHz |
| [`rc5`](../test/chips/rc5), Jean Thomas | Receives an RC-5 remote control and counts its volume keys on a 7-segment digit | 93 | 146 | 342 kHz; its author gives 562 Hz |
| [`hc595`](../test/chips/hc595), Hirosh Dabui | The 74HC595 shift register with its output latches | 48 | 88 | 568,000 changes of its pins a second |

A step is one clock of the original or, for `hc595`, which has no clock that always runs, one change of its inputs.
All four sources are Apache-2.0 and stand in [`test/chips/`](../test/chips) as their authors published them, each with
its commit. The I²C chip is one half of its design. The other half rolls dice on a display and shares nothing with it
but the clock.

The programs copy each chip as its author wrote it. This `hc595` shifts on the falling edge of its clock, where the
part it is named after uses the rising one, and so does its program.

They are in [`firmware/chips/`](../firmware/chips) and are not counted among the library's 107 programs or its 61
protocols.

## Using it

```text
$ make translate CHIP=test/chips/rc5
rc5: 93 words, 19 tape words, a step every 146 ticks: 342,465 clocks a second at 50 MHz
checked on 6000 steps against the netlist of the original: every output equal
the inputs took 27 of the design's 27 decisions both ways; its outputs showed 3 different words
certified for all inputs: no output can be late
the source and its netlist agree on all of them
```

The folder holds the Verilog and a `chip.yaml` that names its files, its clock and the pin of each port. Without one,
`escrtl` writes it from Tiny Tapeout's `info.yaml` or from the source alone, to be looked over and changed. The
program goes to `chip.asm` in the same folder. The command needs Yosys and Icarus Verilog and took 37 seconds here.
From `sw/`, `python -m escrtl` takes the options, among them a longer search for a faster program.

## How a program is made

```mermaid
flowchart LR
    V[Verilog] --> Y[Yosys] --> N[Registers and their<br/>next values] --> S[Search among<br/>many programs] --> P[Program]
    N --> M[Model] --> C{Same on<br/>the pins?}
    P --> C
    V --> I[Icarus Verilog] --> C
```

Yosys turns the source into a netlist of adders, comparisons, multiplexers and registers. For every register `escrtl`
works out one expression, its next value in terms of all the registers and pins before the clock edge. A step of the
program computes these and then sets the outputs.

A multiplexer in the netlist becomes a branch, so a step runs only the part of the logic its inputs call for. From the
infrared receiver:

```verilog
if (active) begin
    ...
    counter <= counter-1;
```

```asm
    ; rc5_counter <= add(rc5_counter, 4'd15)
    LDT    r4, r1, 1              ; rc5_counter
    ADDI   r4, 15
    SHL    r4, 28
    SHR    r4, 28
    STT    r4, r1, 1
```

The counter has four bits, so taking one away is adding 15, and the two shifts clear what is carried out of them. `r1`
holds the chip's one-bit registers in its upper bits. Its low byte is always 0, which makes it the base address of the
tape.

What costs time is where each value lives. A context has six registers, and a value on the tape needs a load before it
is used and a store after it changes, as the counter does here. All four programs run in [pair
mode](01-ARCHITECTURE.md#pair-mode), where a load also takes two slots instead of one. `escrtl` writes 500 programs
that differ in which registers of the chip stay in the machine's, which partial results are worked out once, and which
small functions become a table. It keeps the one whose longest path is shortest. The number of programs and the seed
of the search are fixed, so the same source gives the same program on any computer, unless the time limit of two
minutes ends the search of a large design first.

**Outputs with a deadline.** Different inputs take different paths, and the paths take different times. In a chip that
keeps its own time, such as `i2c_regs`, the program samples its pins every 340 ticks and gives the outputs of each
step a deadline at a fixed tick after the sample. They change on that tick whichever path was taken, and
[`escert`](33-CERTIFICATES.md) certifies for all inputs that none can be late.

**A clock on a pin.** The other three programs step on what happens at their pins: a rising edge of the clock for
`rc5` and `spi_pwm`, any change for `hc595`. They set the outputs when they are worked out, so the delay after the
edge depends on the path. The inputs of these chips are on one pin bank and the outputs on the other, and a context
works on one bank. A second context therefore copies the outputs from the tape to the pins, over and over, each time
with a deadline. That none of these events is late is what `escert` certifies here. How fast the clock may be comes
from `escrtl`, which adds up the longest path back to the wait, and that gives the ticks in the table.

**Several clocks.** `hc595` shifts on one pin's edge, copies to its outputs on another's, and clears on the level of a
third. Its program keeps the pins of the step before and compares: a clock that was high and is low has fallen. The
clear is tested first and wins, as in the source.

**Reset and power-on.** A reset is an input like the others, read once a step, whether the source has it wait for the
clock or not. What the source leaves without a starting value, such as the memory of `i2c_regs`, starts at 0. Icarus
shows such a value as undefined until it is written, and the comparison then accepts either level.

## Two programs in step

A context has at most 512 instructions, two of the four pages of the program store, and the longest path decides the
speed. A chip that keeps its own time can be divided between two programs, which together have up to the store's 1,024
instructions. Both begin each step on the same tick and each works out its own registers. From the other's it needs
only the values before the step, which lie on the tape and are replaced at a tick by which both have finished reading.
The two never wait for each other, because the longest paths through both are known. Each does a part of the chip's
work, so this is not an [understudy pair](32-UNDERSTUDY.md), where either program can go on alone.

The search then also decides which program works out what, and depends more on where it starts. For `i2c_regs` we let
it start from 22 seeds and try 2,500 programs from each, under four minutes on 24 cores:

```sh
# in sw/
python -m escrtl ../test/chips/i2c_regs --two --trials 2500 --starts 22 --seconds 2000 \
    -o ../firmware/chips/i2c_regs_pair.asm
```

The searches do not exchange anything, and of equal results the lowest seed wins, so the order in which the cores
finish does not matter.

A step went from 340 ticks to 196, and the fastest I²C bus from 10 kHz to 20.

## How it is checked

`escrtl` writes no program that differs from the netlist in 1,000 steps on the simulator. With `--check`, as `make
translate` calls it, there are 6,000 steps, and Icarus Verilog runs the author's source and Yosys's netlist on the
same inputs. The inputs come from a search that looks for ones that take each decision of the design both ways.

The four chips go through more, on the complete RTL of Escapement, with `make chips-test`:

| Check | Result |
| --- | --- |
| Lists of traffic and random inputs, 102,000 steps in all, against Icarus on the source | no output differs, nor for the I²C chip as two programs |
| Another rhythm of the inputs. `rc5` and `spi_pwm`: 14 clock periods from the shortest up × 3 lengths of the high phase × 28 starting ticks against Escapement's own clock, 1,176 each. `hc595`, without a high phase: 14 × 28 = 392. Together 2,744 | no output differs |
| To compare, a clock faster than the program allows | wrong from 74, 110 and 184 ticks a step (`hc595`, `rc5`, `spi_pwm`; allowed 88, 146 and 202) |
| To compare, 348 changes of one cell in the originals, each translated | on 3,000 to 8,000 steps of these lists 316 differ from the unchanged original and 29 do not, each as its netlist does; 3 programs no longer fit |

These chips can only show faults in what they contain, so a generator writes random Verilog as well, with memories,
derived clocks and signed arithmetic. It found three faults in `escrtl`: a register multiplied in place was cleared
first, a design's register named `r1` shared a tape word with one of `escrtl`'s own, and one-bit registers were saved
a second time after some had changed. Each is fixed and has a test. After that 11,367 programs from 3,984 designs
matched their netlists. To run it for a minute on new designs:

```sh
# in the repository's root
python test/chips/fuzz.py hunt 100000 1 yosys 60
```

## On the FPGA bench

A second image for the FPGA has the four authors' Verilog, unchanged, on the pins the programs use. The Pico plays the
same inputs to each, takes the pins once in every step, and compares two checksums of them for each block.

The two images run one after the other, so their clocks need not be locked together. The Pico makes the 50 MHz clock
and counts its ticks from the moment the chip starts. For `i2c_regs`, whose clock is no pin, a divider in the second
image gives the original one clock every 344 ticks, and the programs step every 340 or 196. The Pico changes the
inputs once in each of these steps, so step *n* has the same inputs in all three.

| 29 December 2026, 50 MHz | Result |
| --- | --- |
| 2,000 blocks of 6,000 steps for each chip | the program's pins equal to the original's in all 12 million steps of each chip, and of the I²C chip as two programs |
| The Pico's own I²C controller, 2,000 reads and writes of up to 8 bytes | every byte right at 10 kHz with one program and at 20 kHz with two; only address 0x70 answers |
| To compare, originals changed in one cell on purpose | on 24,000 steps a chip, longer than the lists above, 332 of 345 differ on the pins, 16 more than there; the other 13 do not differ in the netlist either |
| To compare, a bus faster than that | one program fails at 14 kHz; two still pass 500 transfers at 22 kHz and fail at 24 |

[The record](../fpga/results/2026-12-29-chips/RUNLOG.md) has the logs. It also keeps six earlier runs that do not count:
in five the bench script still had mistakes, and one stopped when a program read back wrong after loading.

## Other published designs

To see how far this goes we ran it on 511 designs of one or two tiles from 17 Tiny Tapeout shuttles. From the first 15
we took those whose title or description names a protocol or a small logic part, from the last two all of them, and
nowhere the designs drawn in Wokwi.

| Outcome | Designs |
| --- | ---: |
| Translated, and the program's outputs equal to the netlist's on Escapement's RTL | 175 |
| Too large, or no program found in 40 seconds | 86 |
| More pins than Escapement has | 143 |
| Analog or inout pins | 24 |
| The source is incomplete or does not synthesise | 61 |
| Refused for another reason, such as a loop without a register | 22 |

No translated program differed in the 1,500 steps that each was run for. We wrote `escrtl` with the first 15 shuttles
at hand and fetched the last two only then; they have 69 of the 175. After the three faults above were fixed, all 511
were run again, and these are the results of that run. 27 of the 175 are pairs.

Those steps took 5,352 of the designs' 8,188 decisions both ways. In 19 of the 175 designs no output moved, so for
those the result says little. [`survey.csv`](../test/chips/survey.csv) has every design with its source, commit and
outcome. The comparison is with the netlist, which is what silicon would be made from. For 149 of the 175 the author's
source also ran under Icarus: 136 agreed with their own netlist, and 13 simulate differently from it.

## Limits

- **Size.** 512 instructions for a program, 1,024 for a pair, and 256 words of tape for everything the chip remembers.
- **Speed.** The author of the I²C chip asks for a clock of 10 MHz or more. The program takes 147,000 steps a second
  and the pair 255,000. The chip samples SCL and SDA at its clock and believes an edge after three equal samples, so
  it needs several steps for each bit. On the bench the pair worked at 22 kHz, with 11.6 steps to a bit, and failed at
  24 kHz, with 10.6. That rules out a bus at the usual 100 kHz. SDA also has to hold for longer than a step after SCL
  falls, because the original reads a change of both within one of its clocks as a stop. On the bench it held for 8
  µs.
- **A clock from outside that is too fast** makes the program miss edges, and nothing reports it. The comparison looks
  at the pins once a step, so it does not measure the delay from an edge to the outputs.
- **Contexts.** `hc595`, `rc5` and `spi_pwm` use both pin banks and so two contexts, each in pair mode, which takes
  every slot of the barrel. The two programs of a pair do the same. `i2c_regs` as one program is one context with a
  partner's slots, and leaves two contexts free.
- **No understudy.** An [understudy](32-UNDERSTUDY.md#using-it) needs a program of one context and one page. The first
  three have two contexts, and `i2c_regs` has 431 instructions, more than a page of 256.
- **Pins.** Eight bidirectional pins (bank A), five inputs and five outputs (bank B).
- **Only a clock's edges count.** A chip that uses the delay of its own gates, as a ring oscillator does, is refused.
- **Verilog with its words.** A netlist after synthesis has lost which bits form a number, and `escrtl` gets nowhere
  with it. [The puzzle chip](26-PUZZLE-CHIP.md#from-verilog), of which only a layout was published, had to be written
  down again before it could be translated. It then became [a fifth program](../test/puzzle/small/chip.asm), of 364
  instructions.
- **Testing.** Matching on the inputs tried is not a proof of equivalence. A certificate covers when the outputs
  change, not what they are.

## Earlier work

Others have made software from hardware descriptions. These are the works we found closest to this one:

- [POLIS](https://doi.org/10.1109/43.766731) (Balarin et al., 1999) turns state machines into programs for
  microcontrollers by way of a graph of tests and assignments, from which it estimates size and running time. A step
  in `escrtl` has the same shape.
- [VTOC](https://www.cl.cam.ac.uk/~djg11/pubs/A008_djgreaves.pdf) (Greaves, 2000) and
  [Verilator](https://www.veripool.org/verilator/) translate Verilog into C and C++, for fast simulation.
- [FakePGA](https://hackaday.com/2022/12/31/want-to-play-with-fpgas-use-your-pico/) (Tomoiagă, 2022) runs Verilator's
  C++ on an RP2040 and connects the design's ports to the pins.

`escrtl` writes for a machine that places outputs at deadlines, so the longest path of a step can be bounded for every
input before the program runs. In a chip that keeps its own time the tick of an output does not depend on the path at
all. Yosys reads the Verilog. The translation to instructions, the search and the checks are ours, in
[`sw/escrtl/`](../sw/escrtl), 5,300 lines of Python.
