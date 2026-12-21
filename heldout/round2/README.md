# Held-out round 2: the rest of the list

The [first held-out round](../README.md) tested the claim that Escapement takes protocols it
was not designed for. Twenty-four protocols, each with a public specification and none of them
in [`firmware/`](../../firmware), were listed in [`pool.txt`](../pool.txt) on 4 November 2026
and its hash committed on 5 November, before any of them was written. Eight were drawn at
random, written, and judged ([`RESULTS.md`](../RESULTS.md)).

This round writes the other sixteen, all of them. Nobody chooses which protocols are tried,
because none is left out: when it is done, every protocol on a list fixed before the first was
written has been attempted, and each outcome is published, failures included. There is no draw
this time, so the question round 1 left open, how its seed was picked, does not arise.

The list is still our own, written by this project on 4 November. What keeps it honest is that
it was public with its hash before round 1 drew from it, and that nothing on it can now be
dropped.

## The sixteen

In pool order. None is in `firmware/` at the base commit (below) in the role listed. Two have the
other side there: `firmware/` sends DMX512 and MIDI (`dmx512_tx`, `midi_tx`), and
`sw/escmodels/dmx.py` is the receiver that judges the DMX512 sender. For those two, the receiver
is the new program, and the model session writes the sender the receiver is judged against.

| Pool | Protocol | The chip plays | Outside decoder at libsigrokdecode `71f4514` |
| ---: | --- | --- | --- |
| 2 | I2S transmitter (Philips format, 16-bit stereo) | transmitter | `i2s` |
| 3 | SDI-12 sensor (1200 baud, break and marking) | sensor | none |
| 4 | MDIO, IEEE 802.3 clause 22 manager | manager | `mdio` |
| 5 | ISO 7816-3 smart card reader, T=0, ATR | reader | none |
| 7 | HDLC framing (flags, bit stuffing, CRC-16/X.25) | sender and receiver | none |
| 8 | SMBus host with PEC (CRC-8) | host | `i2c` (the bytes; the PEC is checked by the model) |
| 10 | DMX512 receiver | receiver | `dmx512` on `uart` |
| 11 | MIDI receiver (31,250 baud, running status) | receiver | `midi` on `uart` |
| 12 | TM1637 LED display driver (two-wire, not I2C) | controller | none |
| 13 | HD44780 LCD, 4-bit parallel interface | controller | none |
| 15 | SSI absolute encoder (synchronous serial interface) | master | `ssi32` on `spi` |
| 17 | KNX TP1 (9600 bit/s, bit coding and ack) | sender (the model acknowledges) | none |
| 18 | IO-Link device, COM1 (4.8 kbit/s) | device | none |
| 20 | Nintendo 64 / GameCube controller (joybus, 4 us bits) | console side | none |
| 22 | Philips RC-MM infrared | transmitter | `ir_irmp` (if it decodes RC-MM; checked before the first is written) |
| 23 | Profibus DP framing on RS-485 (11-bit characters) | master | none |

The roles follow the pool's own wording where it names one (a sensor, a receiver, a device);
otherwise the chip plays the side that starts each exchange, and the model plays the other.
Every protocol is in reach of the chip's 13 protocol pins; electrical layers (RS-485, the KNX
and IO-Link transceivers, the card's contacts) are outside the chip, as in round 1, and the
bench works at logic level.

## Fixed before the first is written

This file, the harness (`heldout/round2/`), and the base commit are committed and public
before any of the sixteen is started. At the base commit the chip's RTL is version 3.4.1's,
the design submitted for the shuttle, and it does not change during the round. The assembler, the instruction-
set simulator and `escert` are frozen at the same commit; if the round finds a bug in one of
them, the fix is made, listed in the results with the program that found it, and every shipped
program is certified again, as round 1's `escert` fix was.

## Who writes, and what each writer can see

Dhruv and Gahan drive the round. The firmware, models and tests are written with an AI coding
assistant, each part by its own fresh session, and the hours in the results are its logged
working time.

For each protocol, two sessions:

1. **The model session** writes the bus model of the device on the other end of the wire
   (`sw/escmodels/`), from the public specification. It fixes the model's interface itself,
   from the specification, and writes a one-page interface sheet: the pins, the parameters,
   the words the host and the program exchange through the mailboxes, and what the model
   checks. The model fails loudly on any timing the specification forbids. The same session
   writes the cases the program will be judged by: what the host asks for, what the device
   does, and what the host must get back. So the side that never sees the program decides
   what a correct program does; in round 1 the firmware's side wrote its own tests.
2. **The firmware session** writes one program and hands it in with the builds it claims to
   be certified at. It gets the specification, the interface sheet, the chip's documents, the
   assembler, the simulator and `escert`, and nothing else: no model and no case.

Each session works in its own copy of the repository, extracted from the base commit with
everything else left out (`harness.py copy`), and with no history to read. The firmware
session's copy holds the documents, the instruction set, the assembler, the simulator,
`escert`, the board and host-script classes of `sw/escmodels/` (no device model), this file
and its own protocol's interface sheet. The model session's copy holds `sw/escmodels/`, whose
models of other protocols show the conventions, and this file. Neither holds `firmware/` or a
test. The documents describe round 1 and its results, as the published write-up does, and
nothing of round 2 but this file and the sheet. In round 1 these were rules a session was told to
follow; here they hold by construction: each copy is opened on a machine that holds nothing
else of the project. Each copy's file list, with every file's SHA-256, is recorded in
`copies/`. What each session is told, and each protocol's file names, are in
[`BRIEFS.md`](BRIEFS.md).

The firmware session hands in once. The harness then runs its program against the model it
never saw. A failure is published as a failure; if a second hand-in follows, it is listed
separately, and the first is the result.

## What each program must pass

The same harness for all sixteen, committed with this file:

1. **The certificate.** The program assembles, and `escert` says CHECKED at each stated clock:
   every timed event is admitted before its deadline, for every input.
2. **The model, on the simulator.** Every case, with no error from the case's check and no
   fault on the chip. Each case has two controls, which the harness makes, not either
   writer, and which the case's check must catch: one bit wrong on the wire (the busiest
   line inverted for one pulse in the middle of the traffic, as the chip and the device both
   see it), and the clock off by two (the device shown the chip at half and at twice its
   speed; at least one of the two must be caught, since some protocols allow a slower
   master). A case that misses a control has a check too weak to judge by, and fails.
3. **Lockstep co-simulation.** The chip's RTL runs the program beside the simulator, every
   commit compared, with the instruction checker on.
4. **Planted timing bugs.** The firmware mutation campaign (`make fw-mutants`) plants its
   timing bugs in the program. `escert` may refuse a mutant or certify it, but none it
   certifies may fault under the searches and the model.
5. **The guarantee on hardware.** On the FPGA bench, bring-up stage 5 runs the program on the
   chip and reads the smallest lead each context measured. It must never be below the bound
   `escert` proved, the check every shipped program passes.
6. **An outside witness.** A logic analyser that is not part of the bench records the pins.
   Where libsigrokdecode has a decoder (the table above), it reads the recording and must
   decode the intended exchange, with a control recording that must fail. Where none exists,
   the model reads the recording, and the results say which judge each protocol had.
7. **A real part, where one is on the bench.** A device that answers is a stronger judge than
   any model. Where the bench has one, the program drives it. For a part on an I2C bus (the
   SMBus host's), the chip's own probe (`sw/escprobe`) first measures the part's timing
   window, so the results can give the program's margin against what the part needs rather
   than what its datasheet promises.

## The hand-in and the harness

A protocol is four files, each from the writer named:

| File | Writer | What it holds |
| --- | --- | --- |
| `sheets/NAME.md` | model | the interface sheet |
| `sw/escmodels/NAME.py` | model | the bus model |
| `cases/NAME.py` | model | `PROGRAM`, the program's file name; `CASES = {case: (parameters, ticks, factory)}`, one case to a line, each factory as `test/cosim/fw_cases.py` defines one (the board, the host script, the check); optionally `JUDGES`, sigrok judges as `test/cosim/judges.py` defines them |
| `firmware/PROGRAM` | firmware | the program, its clock a `.default CLK_KHZ` and its other parameters `.default` names |
| `handins/NAME.json` | firmware | `{"program": PROGRAM, "builds": [parameters, ...]}`: the builds it is to be certified at |

Once the program is in `firmware/`, its cases join the co-simulation cases, so the lockstep
co-simulation, the proof table, the outside judges and the planted timing bugs run them as
they run every shipped program, in CI on every push from then on.

    python heldout/round2/harness.py copy firmware NAME DIR   # the firmware session's copy
    python heldout/round2/harness.py copy model NAME DIR      # the model session's copy
    python heldout/round2/harness.py check NAME --rtl --mutants --judge
    python heldout/round2/harness.py selftest --rtl --judge

`check` writes `results/NAME.json`. `selftest` runs the checks on three programs of round 1
(`dht22`, `ps2_host`, `mbus_slave`) as if they were hand-ins, each of which must pass with its
controls caught; on a broken hand-in (`ps2_host` holding CLK low for its request to send 45
us, where more than 60 us is needed), which the simulator check must fail; and on a late one
(`i2c_ctrl` with a historic bug that queued an edge 4 ticks late), which `escert` must
refuse. `sw/tests/test_heldout_round2_harness.py` runs the same on every push.

## Batches

The sixteen are written in four batches of four, in pool order:

| Batch | Protocols (pool number) |
| ---: | --- |
| 1 | I2S transmitter (2), SDI-12 sensor (3), MDIO manager (4), ISO 7816-3 reader (5) |
| 2 | HDLC (7), SMBus host with PEC (8), DMX512 receiver (10), MIDI receiver (11) |
| 3 | TM1637 driver (12), HD44780 LCD (13), SSI encoder master (15), KNX TP1 sender (17) |
| 4 | IO-Link device (18), N64/GameCube console side (20), RC-MM transmitter (22), Profibus DP master (23) |

A batch's four results, failures included, are committed and published before the next batch
starts. The rules and the harness do not change between batches; a bug a batch finds in the
assembler, the simulator or `escert` is fixed as described above and listed with the program that
found it.

Programs are written in pool order. The results, in [`RESULTS.md`](RESULTS.md), give for each:
the specification and its revision, the hours, the program's size and contexts (by script, from
the assembled image), the certificate, each check above with its outcome, and what the chip
could not do. If the round stops before the sixteenth, the results say where.
