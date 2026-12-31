# Bring-up

`sw/rp2350/bringup.py` takes a chip on a Tiny Tapeout demo board from power-on to a comparison of the program library
with the simulator. It runs in stages, prints PASS or FAIL for each with a diagnosis, and stops at the first failure.
The [tables](#the-stages) say what to measure next.

It has run against a simulated board with 28 injected faults, against the RTL of the whole chip, and on [an
FPGA](../fpga/tangprimer25k/README.md) that carries that RTL. On 27 December 2026 version 4 passed there with all 107
programs of the library at 25 MHz (`westminster` from [a bundle of its own](#building-the-bundles)), and the next day
all 107 matched at 50 MHz as well. [Where the script has run](#where-the-script-has-run) says what each of the three
leaves out.

[Equipment](#equipment) ·
[Building the bundles](#building-the-bundles) ·
[Running it](#running-it) ·
[One program of your own](#one-program-of-your-own) ·
[The stages](#the-stages) ·
[Delay and speed](#measuring-delay-and-speed) ·
[What a pass does not show](#what-a-pass-does-not-show) ·
[Where it has run](#where-the-script-has-run) ·
[The board's firmware](#the-boards-firmware)

## Equipment

| Item | Notes |
| --- | --- |
| Tiny Tapeout demo board with the chip on its carrier | The ETR board (ttDBv3, RP2350B), with a release of tt-micropython-firmware that [lists the shuttle](#the-boards-firmware) |
| PC and USB cable | Python 3.10 or later with this repository, `pip install -r test/requirements.txt mpremote` |
| Oscilloscope | For the clock pin, `uo[0]` and the uio pins when a stage fails, and for the [delays](#measuring-delay-and-speed) |
| Logic analyser, eight channels, 100 MS/s or more | For the host link, and to compare a trace of uio with the model's, whose ticks are 40 ns |

All I/O is 3.3 V. Before power-on, unplug all three Pmods and switch every input DIP switch off. The script needs to
see each uio pin at 1 when the chip does not drive it, and the board's firmware refuses to drive a ui pin that reads
high.

Power goes in through the USB-C port at the top right. Two LEDs light, marked USB and 3v3, and the board draws 180 to
200 mA from the 5 V supply. It reads the chip's ROM and then counts in binary on the 7-segment display with the
factory test project, which shows that the board, the multiplexer and another project on the same chip work before
this one is selected.

A firmware update (hold BOOT while plugging in, then copy the UF2 file) erases every file on the board, `config.ini`
included, so it comes before the copying below.

## Building the bundles

A bundle is one program with its configuration, its [certificates](33-CERTIFICATES.md) and the model's prediction of
what the chip will hold afterwards.

```sh
python sw/rp2350/make_bundle.py bundles            # one JSON file per program, for the board
python sw/rp2350/make_bundle.py traces --trace     # for the PC: also NAME.pins.csv, the model's uio trace
```

A program gets a bundle only if every context it enables is CHECKED. Stage 5 looks for those records again before it
loads anything. They describe the image in the bundle, so a program or a parameter that has changed needs a new one.

The simulator runs each program as the board will, with the RP's pull-ups on uio and `ui[7:3]`, the inputs of bank B,
held low, and predicts one of three things:

| Kind | Bundles | The program | What is compared |
| --- | ---: | --- | --- |
| `halt` | 4 | ends | The [digest](13-TAPE-AND-DIGEST.md), and each context's state, PC and r0 to r5, the first fault and the uio levels |
| `steady` | 80 | settles into a pattern that repeats, usually a wait for the host or for an edge | The same after a STOP, with the digest anywhere on the model's orbit |
| `replay` | 23 | does neither within what the board can store | The same, on the PC, after the run |

**Steady.** A waiting instruction is tried again in every slot of its context, and each try folds into the digest, so
the digest depends on when the STOP arrives. The bundle has the digest at a tick `t0`, after the pattern has begun,
and the values that one period folds. The board applies those folds until it reaches the chip's digest, and gives up
at the run length it measured. A match means that the chip did what the model did up to `t0` and then repeated the
pattern until it was stopped. In 18 programs the pattern lies inside a timed wait and ends with it, so the bundle
names that tick too. The board stops the chip a millisecond after `t0`, reckoned at the slowest clock it accepts, and
a STOP that could have come after the end fails the program without judging the chip.

**Replay.** Some programs look at a mailbox on a timer, count something that never repeats, or have a period longer
than 8,192 ticks, as `vga_pong` does with a new picture in every frame. The board runs each for 1,000,000 ticks, stops
it, and writes what the chip holds and the window of ticks in which the STOP landed to `proof.json`. `replay_check.py`
then runs the model over the same image. Every commit and every pin change alters the digest, so the chip's digest
names the stretch of the run in which it stopped, and there the whole record must agree. A 32-bit digest can also
occur by chance elsewhere, as one of `vga_pong` did, 800,000 ticks early. Only a stretch inside the window counts.

The digest has no tick numbers in it. Timing enters through what a program reads, such as the time or the outcome of a
wait, through the window of the STOP, and through the least lead that the chip measured, which stage 5 holds against
the certificate.

`westminster`, a tune of 16 s, is too long for `make_bundle.py`, and the [FPGA
bench](../fpga/tangprimer25k/results/2026-11-28-westminster/README.md) has a bundle of its own for it. The 107 bundles
above are the library's other 106 programs and the logic analyser in its streaming form.

## Running it

```sh
mpremote fs cp sw/eschost/protocol.py :protocol.py
mpremote fs cp sw/rp2350/bringup.py :bringup.py
mpremote fs cp sw/rp2350/escapement_demo.py :escapement_demo.py    # optional
mpremote fs cp -r bundles :
mpremote repl
>>> import bringup
>>> bringup.run()
```

| Call | Effect |
| --- | --- |
| `bringup.run()` | Stages 0 to 5, up to the first failure |
| `bringup.run(keep_going=True)` | From stage 3 on, continues after a failure. Later stages need 0 to 2, so those always stop it |
| `bringup.run(optional=True)` | Adds stage 6 |
| `bringup.run(stages=(3,))` | Stages 0 to 2 and the ones listed |
| `bringup.run(quick=True)` | A tenth of the link's repetitions, no walking zero or checkerboard in stage 3, and a quarter of the samples in stage 4 |
| `bringup.run(fast=False)` | The slower of the [two ways to a pin](#the-boards-firmware) for the host link |
| `bringup.run(bundles="dir")` | Bundles from another directory |

`bringup.LAST.results` keeps the results. The bundles take about 0.6 MB on the board. On the FPGA bench 112 of them
ran in 14 minutes, copying included, and most of that is loading. Each run of stage 5 writes a new `proof.json` over
the last, and the replay programs are judged from it on the PC:

```sh
mpremote fs cp :proof.json proof.json
python sw/rp2350/replay_check.py proof.json bundles --out replay.log --proof-out proof-judged.json
```

It prints `replay ok` or `replay FAIL` for each and exits nonzero if any differs. `python test/cosim/proof_table.py
--board proof-judged.json` then sets the leads that the chip measured beside [the certificates and the
simulators](33-CERTIFICATES.md#bounds-against-measurements).

This is stages 0 to 4 on the FPGA bench on 27 December, where a Pico W takes the place of the demo board, and four of
the lines that stage 5 printed that morning. A demo board shows its own SDK, shuttle and times.

```text
[0] board and project ...
[0] PASS  RP2040, SDK bare-pico, shuttle fpga
[1] clock and reset ...
[1] PASS  PWM 25000000 Hz (RP 125000000 Hz), uo = 11111000 in and after reset, uio released
[2] host link ...
[2] PASS  STATUS 0c 00 0f 00 x 201; one pin write 38714 ns; SCK half period about 67996 ns (fast) and 324785 ns (slow)
[3] memories ...
[3] PASS  data lines at 2 addresses, 4 patterns x 256 words, in the four program pages and the tape; spaces independent; tape reads during a run while the core uses the port
[4] pins and clock rate ...
[4] PASS  uio[7:0] toggle as driven; chip clock 24.9906 MHz from a 25000-tick period; STOP releases pins; all 8 inputs read correctly; bank B: 5 outputs toggle and release high, 5 inputs read correctly; streaming capture: 16 edges through an 8-word ring
bring-up PASSED

    avr_isp.asm            steady ok    digest 0x3fdc8d33 = model at tick 57564; min lead 0:33 (cert 21)
    can_rx.asm             steady ok    digest 0x1600586f = model at tick 56256
    cec.asm                replay rec   digest 0x890fd3ce after about 1000000 ticks: recorded, judged against the model by replay_check.py; min lead 0:13 (cert 4)
    uart_tx.asm            halt   ok    digest 0x63114ed9 model 0x63114ed9; min lead 0:9 (cert 9)
```

`min lead 0:33 (cert 21)` is context 0: the closest it came to a deadline was 33 ticks, and its certificate promises
at least 21.

`escapement_demo.run("bundles/uart_tx.json")` runs a single bundle and prints its telemetry, and
`escapement_demo.prove()` runs `uart_tx` in the same way, sets the clock to 24 MHz, reloads the chip as a USB
keyboard, and types the result into the computer it is plugged into. It needs the cable and resistors of
`firmware/usb_hid.asm` on `uio[1:0]`, which come off again before the stages.

### One program of your own

A single program needs no stages. Its bundle is built, copied and run like this:

```sh
python sw/rp2350/make_bundle.py mine/board mine/pulse.asm
mpremote fs cp sw/eschost/protocol.py sw/rp2350/bringup.py sw/rp2350/escapement_demo.py mine/board/pulse.json :
mpremote exec "import escapement_demo; escapement_demo.run('pulse.json')"
```

The [tutorial](30-TUTORIAL.md) writes `pulse.asm` and shows what this prints.

## The stages

After stage 2 and every later one, the script also reads the [proof tripwires](04-VERIFICATION.md#proof-tripwires).
`tripwires set after stage N` names an invariant that the proofs cover and that this chip broke. Report it with that
line.

### Stage 0: board and project

Gives the RP control of the inputs, checks that `tt_um_escapement` is in the board's shuttle index, and enables it.
Then it drives `ui[2:0]` with five patterns and reads the pins back. The chip is already clocked and sees them as
traffic on its host link, which the reset of stage 1 clears.

| Message | Meaning | Next |
| --- | --- | --- |
| not in this board's shuttle index | The board's firmware does not list the design | Update it, and check which chip is on the carrier |
| enable() did not select | The multiplexer did not take the selection | Power-cycle, and look at `tt.shuttle.enabled` at the REPL |
| ui[2:0] reads ... after driving ... | A DIP switch is on, or something else drives the pin | Switch them all off, and scope the ui pin it names |

### Stage 1: clock and reset

Starts the project clock with `tt.clock_project_PWM(25000000)` and checks the frequency that the firmware reports.
That shows only what the RP was asked for: stage 2 needs the clock to arrive, and stage 4 measures it.

With `rst_n` low, `uo_out` must read `0xF8`, which is MISO, IRQ and RUN low and the five outputs of bank B released
high. It must read the same after reset, when MISO shows the running bit. The RP's pull-ups on uio then go on, and
every pin must read 1, since the chip drives none after reset.

| Message | Meaning | Next |
| --- | --- | --- |
| clock_project_PWM(25000000) reports ... Hz | The firmware set another clock | Look in `config.ini` for a `[tt_um_escapement]` section with `clock_frequency` or `rp_clock_frequency` |
| uo_out = ... while rst_n is low, or after reset | An output is stuck or shorted, or another design is selected | Scope the `uo` pins it names. MISO high after reset means the running bit is set |
| uio pins ... read 0 with only the RP pull-ups | Something pulls the pin low | Unplug the Pmod. If it is still low, the chip drives it or it is shorted |

### Stage 2: host link

Everything else goes through [the SPI link](12-HOST-PROTOCOL.md) on `ui[2:0]` and `uo[0]`. The RP drives it pin by pin
and reads MISO just before each rise of SCK.

1. It times 500 pin writes. The high phase of SCK is one pin write and must last 4 core clocks, 160 ns. The script
   asks for 320, at any clock.
2. STATUS right after reset has one right answer, `0c 00 0f 00`: protocol version 12, every context IDLE, every TX
   mailbox empty, no interrupt.
3. An unknown command, 0x99, must set the host error, and CLEAR_ERR must clear it, which shows that MOSI arrives.
4. The digest reads `0xFFFFFFFF` after reset, and debug select 9 of each context `0xFFFF0000`: no event yet, so the
   least lead is `0xFFFF`, and no wait on a full queue.
5. STATUS and a debug read are repeated 200 times at the fast rate, and 10 times with 50 µs after each pin change. The
   log's `x 201` is the first STATUS and the 200.

| Message | Meaning | Next |
| --- | --- | --- |
| one pin write takes ... ns | The board is faster than the margin allows | `bringup.run(fast=False)` |
| MISO is always 0 | No answer | Scope the clock pin, check that `rst_n` is high, and that CS_n and SCK toggle at the chip |
| MISO is always 1 | `uo[0]` is stuck or floats high | Scope it, and compare with stage 1 |
| one bit late, or one bit early | The sampling phase | Logic analyser on all four lines. MISO changes within 4 clocks of a rise of SCK, and the RP must read it before the next one |
| protocol version ... | An earlier Escapement or another design answers. Version 11 is 3.1 to 3.4.2 | Check the selection of stage 0 |
| did not decode STATUS, or unknown command did not set host error | MOSI is stuck high, or low | Scope `ui[2]` at the chip |
| N of M frames wrong | Intermittent | Only at the fast rate: the phase of SCK or the slew of MISO is marginal. At both: noise, ground or a loose wire |

### Stage 3: memories

The program store is one macro of 1,024 words with four pages, and the tape one of 256. Each page is tested as a
memory of its own.

1. **Data lines.** Twelve words, one at a time, at addresses 0x00 and 0xFF. Each data bit takes both values and each
   pair of bits differs in at least one word, and with only two addresses in use an address fault cannot pass for a
   data fault.
2. **Address lines.** Word `a` holds `a`, `~a`, `a`, `~a` in its four bytes. If an address line has no effect, address
   `a` returns the word written to another address, and the word says which.
3. **Cells.** A walking one, and in a full run a walking zero and a checkerboard.
4. **During a run.** The host reads 32 words of the tape while a program uses the tape's port in two of every three
   instructions.

In steps 2 and 3 each page has a mask of its own, and all five memories are written before any is read, so a page that
returns another's words is caught, with the page bits at fault. A pattern that fails is read again, which separates a
wrong cell from an unstable read.

| Message | Meaning | Next |
| --- | --- | --- |
| data bits ... never read 1, or 0 | A data line is stuck | The same fault in every memory is in the shared path from the host |
| data bits always equal (shorted) | Two data lines are bridged | The same |
| address bit(s) ... have no effect | An address line is stuck or open | In one memory only, it is that macro's own path |
| addresses alias across bit groups ... | Two address lines are bridged | The same |
| it reads page q's words | The page select has no effect | IMEM_PAGE or the page decoder, not the macro. Report the chip |
| some words are not any address's word | Cell faults | Rerun in full, note which words, check the supply |
| two reads of the same contents differ | Unstable reads | Supply, temperature or read timing. Rerun after a power cycle, and compare chips |
| tape read during a run: N of 32 words wrong | The words were right while the chip was stopped, so the fault is in the sharing of the port | Read the same words after a STOP, and report the chip |
| a tape read during a run was not fetched before it was due | The host's request is never granted | The same |

### Stage 4: pins and clock rate

Small programs, kept in the script as machine words, run on bank A and then on bank B.

- **Outputs.** One owns all eight uio pins and drives `0x55` and `0xAA` in turn, 12,500 ticks each. The RP reads the
  levels 400 times. It then times eight periods of `uio[0]`, which gives the chip's clock to better than 0.1%. After
  STOP every pin must read 1 again.
- **Inputs.** Another owns no pin and copies the inputs into r0. The RP drives 20 patterns on uio and reads r0 back.
- **Bank B.** The same two on `uo[7:3]` and `ui[7:3]`, the inputs with 14 patterns. Logical pins 5 to 7 do not exist
  in bank B and must read 0.
- **Streaming capture.** The logic analyser streams `uio[0]` into a ring of eight words while the RP makes 16 edges
  and acknowledges the records after each. All 17 records, the first level and the edges, must arrive in order.

| Message | Meaning | Next |
| --- | --- | --- |
| Pins ... never read 1, or 0 | The output driver is dead, or something stronger holds the pin | Scope it: a square wave, 1 kHz at 25 MHz, opposite to its neighbours |
| Pins i and i+1 always read the same | Neighbours are shorted | Inspect the carrier and the Pmod header |
| the chip runs at ... MHz | The clock at the chip is not 25 MHz | Scope the clock pin, and check what else sets the RP's clock |
| uio[0] did not toggle | No output at all | Check that RUN, `uo[2]`, is high |
| after STOP, uio pins, or bank B outputs, ... read 0 | STOP did not release the pins | Scope the pin across the STOP frame |
| Input i stuck, or follows pad j | A fault in the input path | Scope the pad while the RP drives it. For bank B, first check the DIP switches |
| Outputs Bi (uo[n]) never read 1, or 0 | An output of bank B is dead or held | Scope `uo[n]` |
| Logical pins 5..7 read 1 | The context did not go to bank B | Byte 10 of WRITE_CFG did not arrive |
| streaming capture overflowed | The ring filled although every record was acknowledged | TAPE_ACK does not reach the capture unit. `READ_DBG` 20 has `rptr`, which it moves |
| streaming capture: ... records lost | Edges are missing | Capture the same edges with `logic_analyzer`, which stops when full |

### Stage 5: the library

For each bundle the script stops the chip, writes and reads back every program page that the bundle has, 256 words
each, and all 256 words of the tape. A bundle may have all four pages. Six of these have two, for a program that
spans, and the rest one. It then sends the whole configuration, so that nothing of the program before stays in force,
and starts. A `halt` program is polled until no context runs. A `steady` one is stopped a millisecond after `t0`, and
a `replay` one after its million ticks.

Each program prints one line, and the stage fails if any differs.

| Message | Meaning | Next |
| --- | --- | --- |
| CERTIFICATE REQUIRED | The bundle has no CHECKED certificate for each enabled context | Build it again |
| LOAD FAILED | The words read back differ | Run stage 3 in full |
| chip and model differ at the end: ... | The run diverged | Capture uio from START and compare it with `traces/NAME.pins.csv`. The first edge that differs shows where |
| same end state, different history | A commit, a register or a pin differed on the way, or the digest itself is wrong | The same capture. If the pins agree throughout, suspect the digest's logic |
| not on the model orbit | No digest of the pattern matched within the run | The same, and compare the clock rate of stage 4, which sets how far the search goes |
| past the prediction's end | The STOP may have come after the program's timed wait had ended. The program fails, though the chip was not judged | A slow host. Run the program again alone |
| uio levels ..., model ... | The registers agree and a pad does not | The results of stage 4, or a load on the pin |
| ctx k min_lead m below the certified b | An event was queued closer to its deadline than the certificate allows for any input | Report the program and its bundle: the certificate checker or the chip is wrong |
| ctx k queued no event, the model's lead is ... | The chip's lead counter shows no event where the model queued one | The same |
| `replay FAIL digest ... not reached by the model` | The model never held the chip's digest up to the end of the window | The run diverged: the same capture |
| `replay FAIL ... leaves digest ... before the STOP` | The digest matched too early in the run | The clock rate or the time of a frame is wrong |

### Stage 6, optional: a UART from outside

Runs `uart_tx` and receives its bytes with the RP's own UART on `uio[0]` at 115,200 baud. MicroPython insists on a
transmit pin too, so the script gives it `ui[7]`, which this program does not read. It needs `uart_tx.json` among the
bundles. Afterwards the script closes the UART and drives `ui[7]` low again. Garbled bytes point at the bit timing or
the pad, and none at all at an undriven `uio[0]`.

## Measuring delay and speed

The layout's timing ends at the block's pins. What the multiplexer and the pads add is not in it, and can be measured
once stage 4 has passed.

**Delay from the clock to a pin.** This leaves the square wave of stage 4 running on uio:

```python
b = bringup.LAST
b.load(bringup.SQUARE, bringup.SQUARE_CFG)
b.host.start()
```

Trigger an oscilloscope on `uio[0]` and look at the clock pin beside it. Each edge follows a rising edge of the clock
by the whole way in and out: the pad and the multiplexer on the way in, the clock tree, the output flip-flop, and the
multiplexer and the pad on the way out. The delay in nanoseconds stays the same when the clock changes. Measured at 25
and at 33 MHz (`b.io.set_clock(33000000)`), one that is shorter than a period reads the same both times. The
difference between two pins, measured in the same way, is the skew that a protocol sees.

**Speed.** The chip is rated for 50 MHz, and the script runs at 25 unless told otherwise:

```python
bringup.F_CLK = 50000000
bringup.run(stages=(3, 4))
```

Stages 3 and 4 then exercise the memories, the host link and the pins at the rated speed. Stage 5 works at 50 MHz too,
with the same bundles, because they count in ticks. A timed wait is over in half the time, though, so over a slow link
the STOP can arrive after the end of the shortest ones, in `hd44780` and `sdi12_sensor`, and stage 5 then reports that
it did not judge the run. Stage 6 needs 25 MHz for its baud rate. On the FPGA bench stages 0, 1, 2 and 5 have run at
50 MHz, where all 107 programs matched and those two were run once more, recorded for the PC ([the
record](../fpga/results/2026-12-28-bench/RUNLOG.md)). Stages 3 and 4 have run at that clock on the simulated board.
The frequency at which a stage begins to fail is the limit of the paths it uses, at that supply and temperature.

The board makes its clock by dividing the RP's own by a whole number, so every cycle has the same length. At 25 and 50
MHz it divides 100 MHz, at 33 MHz it divides 132, and at 40 MHz 80. These divisors are even, which also makes the
clock high for half of each cycle. The FPGA bench divides 125 MHz by 5 instead, and its clock is high for two fifths.
For a frequency without such a divisor, 33.333 MHz for one, the firmware uses a fractional divider, which mixes cycles
of two lengths.

## What a pass does not show

- **Most receivers wait.** The board has nothing connected, so a program that needs a peer runs up to its first wait.
  A controller sends what it can, and a receiver's decoding is not exercised. The [FPGA
  bench](../fpga/tangprimer25k/README.md) and the [ESP32 bench](../fpga/esp32/README.md) have the peers, wiring and
  scripts for that, and any input can be [recorded and replayed](13-TAPE-AND-DIGEST.md).
- **No understudy takes over.** The library's programs run without one. [The understudy](32-UNDERSTUDY.md) describes
  how takeovers were tested on the bench.
- **Levels only.** The RP reads a pin as 0 or 1. Drive strength, slew and thresholds need an oscilloscope. The clock
  specification of Tiny Tapeout gives 66 MHz as the limit of its input pads, for those of another process.
- **One supply and one temperature.** The memories and the latches are the parts most worth a second run at another.
- **A slow link.** The protocol allows SCK up to an eighth of the clock. MicroPython is far slower: on the bench a bit
  took 144 µs, and loading and reading back one program about 5 s.

## Where the script has run

| Where | What it shows | What it leaves out |
| --- | --- | --- |
| [Simulated board](../sw/tests/test_bringup.py), in the software tests | Every stage passes with the whole library, and the RP and the chip never drive a pin together. Each of 28 faults of the board or the chip fails the stage that should catch it, with its diagnosis: a DIP switch, a stuck MISO or MOSI, an earlier chip, shorted address lines of a memory, a dead output, a clock at half rate, a tripwire. Stale bundles, a wrong register bit, a fault in the digest alone and a lead below its certificate fail stage 5 | The chip is a model of the host interface around the simulator |
| [The chip's RTL](../test/bringup/test_bringup_rtl.py), `make bringup-test` | The same script passes on the whole chip with four programs, and refuses a stale bundle. `BRINGUP_FIRMWARE=all` runs them all | The board is simulated |
| [FPGA bench](../fpga/tangprimer25k/README.md) | On version 4, stages 0 to 4 pass, and all 107 library programs match, `westminster` among them, 84 by their digest on the board and 23 by replay. The script then read back r0 to r3 and left r4 and r5 to the digest. Five of the programs, `i2c_eeprom`, `uart_rx`, `sbus_rx`, `modbus_rtu` and `modbus_full`, were [corrected](00-WRITEUP.md#7-on-the-bench) that evening, and the corrected ones matched at 50 MHz the next day | The SRAM macros, clock gates, latches and pads, for which the FPGA has its own |

## The board's firmware

The script uses the board through tt-micropython-firmware, and was written against the source of its release v3.1.1.
It also keeps to what v2.0.4 has, the last release for the older RP2040 boards, whose shuttles end at `tt08`. On 29
December 2026 the latest release was v3.1.3, and the changes since v3.1.1 are to its release workflow, not to the code
that the script calls.

- **The shuttle.** A release carries an index of each shuttle it knows. That of `ttihp27a` was not published by then,
  so stage 0 needs a later release than v3.1.3. The index is a file, `/shuttles/ttihp27a.json`, and once it is
  published it can also be copied to the board by hand from `index.tinytapeout.com`.
- **Selecting a design.** `enable()` stops the clock, resets a design that is loaded for the first time, and starts
  the clock at the design's rate from the index, 25 MHz here. A section for the design in `config.ini` overrides that.
- **Two ways to a pin.** `tt.ui_in[1] = 1` reads, changes and writes the port through a Python object.
  `write_ui_in_byte` and `read_uo_out_byte` are one register access each. The fast link uses the second, the slow one
  the first.
- **A bit is an object.** `tt.uo_out[0]` takes `int()`, and `& 1` raises `TypeError`.

Sources: [tt-micropython-firmware](https://github.com/TinyTapeout/tt-micropython-firmware) (`demoboard.py`,
`project_mux.py`, `pins/`, `util/platform/`), its [microcotb](https://github.com/psychogenic/microcotb) at `81f2498`,
MicroPython's [`machine`](https://docs.micropython.org/en/latest/library/machine.html) and
[`mpremote`](https://docs.micropython.org/en/latest/reference/mpremote.html), and Tiny Tapeout's [demo board
guide](https://tinytapeout.com/guides/get-started-demoboard-etr/) and [clock
specification](https://www.tinytapeout.com/specs/clock/).
