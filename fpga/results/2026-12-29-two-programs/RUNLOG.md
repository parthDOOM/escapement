# Two programs as one pair, 29 December 2026

Version 4.0 on the FPGA, the image of 28 December (`chip.fs` SHA-256 `20bf9e1e...`, seed 13, its
[manifest](../2026-12-28-bench/chip-seed13.MANIFEST)), and a Pico W with the [bring-up's
wiring](../../tangprimer25k/README.md#wiring) and nothing else. The chip runs at 25 MHz from the Pico's clock.

Lead and understudy run two UART transmitters that share [one page of rules](../../../firmware/pairs/uart-slots.md) and
no code. [Program A](../../../firmware/pairs/uart_slots_a.asm) is `escgen`'s with a new start.
[Program B](../../../firmware/pairs/uart_slots_b.asm) was drafted in an independent AI session from the page and the
chip's documentation, under the authors' supervision and review. The session had seen neither program A nor any other UART program of ours.

The Pico reads the bytes with its own UART. For the recordings its PIO also takes the pin once in every tick of the
chip, for 524,288 ticks, and [`twobench.py`](twobench.py) holds every edge to its tick in the page. That finds no glitch
shorter than a tick, and cannot tell a pin that is driven high from one that is let go and pulled up.

## Before the bench

In the simulator the two disagreed at the first byte, for two reasons:

- The page said "tick" and not whether it meant the deadline of an event or the tick on which the pin moves, one later.
  Program A took the first and program B the second.
- Program A took context 0 to commit at the ticks that are multiples of 4. It commits one tick before them, and A's
  slots began 3 ticks late. A beside a copy of itself had passed every test, since both were late.

The page now says which tick it means, and program A follows it. Program B is as its author delivered it, but for the
page's file name in two comments. [`before/`](before) has the page and program A as they were, and the bench script of `run-1`.

## The runs

[`run-1.log`](run-1.log), 10:47 to 10:55, has every line of the first six parts below, and [`run-3.log`](run-3.log),
11:21 to 11:26, of the last. No run showed a fault or a tripwire that the test did not plant.

| Part | Done | Result |
| --- | --- | --- |
| Recordings | 1,800, each program leading in half: 600 undisturbed, 600 with the program that drives stopped, 600 with a swap. 485 of the 1,200 acts fell inside a byte, to 32 ticks | all 57,482 bytes right, every edge on its tick, the difference flag clear |
| To compare, the understudy stopped first on purpose | 40 stops of the program left | bytes missing in all 40 |
| Random words | 100,000, half of them pushed straight after the one before | all received, the flag clear at all 1,564 reads |
| Stops | 3,490 at random ticks in 40,002 words, 1,777 of them of the program that drove; the one that was stopped started again alone | all received, the flag clear at all 3,865 reads |
| Crashes | Program A with a planted bug that makes it late on a byte with six ones or more. 5,731 crashes in 40,000 words, the pin given back to it by a swap after each | all received |
| To compare, the understudy switched off on purpose | 707 crashes in 5,000 words | 707 bytes lost |
| Planted bugs | each of the 3,520 single-bit changes of the two programs, the changed one driving | [below](#the-planted-bugs) |

`alone` in the log is the run with the understudy switched off. `escert` refuses the program with the planted bug.

## The planted bugs

For each change the Pico recorded the pin for 163,840 ticks and read the flag.

| The flag | The recording | The changed program | Changes |
| --- | --- | --- | ---: |
| up | a wrong pin | goes on | 775 |
| up | a wrong pin | crashes | 3 |
| up | fewer than four bytes could be sent, in five recordings | goes on | 164 |
| up | the pin right | goes on | 56 |
| clear | the pin right | crashes, and the other goes on | 1,647 |
| clear | the pin right | goes on | 875 |

With the flag clear the pin was never wrong. In the 56 the recording misses what the flag saw: a pin that is not driven
and held high by the pull-up, or bytes that go out some slots late. The simulated chip, which sees both, has all 56 as
wrong.

These numbers are from the third try. In `run-1` a pause of the Pico's could leave a recording with no byte in it, and
the script took that for a right pin. It had 902 recordings with a wrong pin, the flag up in all. [`run-2.log`](run-2.log)
repeated short recordings and still ended in two FAILs. One change has "the pin wrong, no flag" with no word sent in any
of its five recordings; tried alone, with words, it raised the flag 40 times in 40. And one of 20 stops, in each half of
the comparison, lost no byte. The pauses came from the Pico clearing its memory in the middle of a recording. It now
does so before each, and a stop that comes after both bytes are out is repeated. `run-3` also took 600 more recordings
of the undamaged pair, all right, with bytes missing in all 40 of the comparison.

## To repeat it

```sh
python fpga/results/2026-12-29-two-programs/two_bundles.py     # two/, as it is here
```

Copy `two/` and `twobench.py`, compiled with `mpy-cross` for the Pico's memory, beside the bring-up's modules, and run
`import twobench as t; t.edges(300); t.talk(50000); t.stops(20000); t.crash(20000); t.bugs("a"); t.bugs("b")`, each
call after a soft reset. The same tests on the RTL are `python test/pairs/run.py`.
