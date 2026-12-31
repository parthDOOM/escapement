# Held-out round 2: results

Round 2 wrote all sixteen protocols left on the [pool](../pool.txt) after round 1, in pool order,
on the base commit of [the round's rules](README.md). Every one was written and every one runs:
each program is certified by `escert` at every build it was handed in with, and each passes its
cases on the instruction-set simulator. Each case has two controls made by the harness, not by
a writer. Four cases miss a control the harness requires, three of SMBus and one of ISO 7816, listed below with the causes. The table at the
end gives every check's outcome, read by script from the harness's own output in
[`results/`](results).

Read this round for what it is. The round's rules ([`README.md`](README.md)) describe two
blind sessions per protocol, one writing the device model and the cases, the other the program,
neither seeing the other's work. That is not how this round was run: the separate-session process was dropped before
the first program was written, and our AI coding assistant drafted each protocol's model, cases,
interface sheet and program, all four, in a single session, from the public sources named for each.
Dhruv Shah and Gahan Makwana led the round, and parthDOOM reviewed its work
([How AI was used](../../docs/29-AI-USE.md)). So these results show that
the chip takes these sixteen protocols, certified and tested. They do not show what round 1's
separation was meant to show, that a program written without sight of its judge passes that
judge. The copies made for separate sessions ([`copies/`](copies)) were never used.

## What differs from the written rules

| The rule ([`README.md`](README.md)) | What happened |
| --- | --- |
| Two sessions per protocol, each in its own stripped copy; the program's writer sees only the sheet | One session wrote model, cases, sheet and program; not blind |
| A batch's results are committed and published before the next batch starts | Set aside: all sixteen were finished first, then committed together |
| The hours are each session's logged working time | Not logged per program. All sixteen were written on 22 December 2026: `i2s_tx` and `sdi12_sensor` by about 00:35, the other fourteen from about 15:00 to 19:30 (by the files' times) |
| 5. The guarantee on hardware (FPGA bring-up stage 5) | Not run in this round: no bench session |
| 6. An outside witness: a logic analyser not part of the bench, with sigrok decoders | sigrok's decoders read the simulated pin trace (`--judge`), not a recording from a separate analyser, for the five protocols that have one: `i2s`, `mdio`, `i2c` (SMBus), `dmx512` and `midi` on `uart` |
| 7. A real part where one is on the bench | Not run in this round |

The simulator, `escert` and the RTL did not change. The assembler had one fix, which changes no
image (under Toolchain findings). The test setup had the fixes below.

## Fixes to the test setup

**The host on the RTL.** The lockstep co-simulation runs a case's host against the RTL as well as the simulator. A host
that decides when to push from what it sees (`HostFeed`, which waits for room in the mailbox)
can push at a different tick on the RTL. The RTL then differs from the simulator because of the
host, not the chip. The fix replays the simulator's pushes: `escmodels.host.Replay.follow`
records the simulator host's pushes, and `test/cosim/test_cosim.py` hands them to the RTL's
host. Every round-2 case uses it; round 1's and the shipped programs' cases are unchanged.

**The host's results on the RTL.** The RTL run records the words the host's twin pops, but
never runs the host's own step. Two hosts build their results in that step from what they read:
SMBus's driver and ISO 7816's reader. On the RTL theirs stayed empty, so every SMBus case
failed its RTL check while the two runs agreed commit for commit and word for word.
`escmodels.host.Replay.rebuild` now runs such a host's step again over the words its RTL twin
popped, so the results come from the RTL's own words, and `test/cosim/test_cosim.py` calls it
for a host that sets `REBUILD`. SSI's check counts the host's pushes, which the host also
records in its step, so on the RTL it saw replies to no requests; `Replay.follow` now makes the
twin's record the pushes it replays. The harness self-test checks both, each with a control:
one word read differently gives different results, and one reply missing fails SSI's check. The harness also now runs a program's RTL cases side by
side, each in its own simulator process with its own results file; the comparisons are the
same.

**The bench's bundles.** The bring-up script judges each program on the board by a digest the
Pico predicts, or, for a program that never settles into a pattern it can hold, by recording
the run and replaying it on the model (`sw/rp2350/make_bundle.py`'s `NO_PREDICT`). Two of the
sixteen never settle: the ISO 7816 reader reads the time in every poll window, and the SSI
master's train comes every 12,500 ticks at its defaults, past the longest pattern searched
for. Both are now judged by replay, as 21 library programs are.

**The parallel runner's case names.** `test/cosim/run_parallel.py` reads the cases files
without running them. It took every quoted key at the start of a line for a case, so a case
whose parameters are written over several lines also gave it names such as `PIN_RST`. Five
of the sixteen cases files have one (`hd44780`, `hdlc`, `iso7816_reader`, `profibus_master`,
`ssi_master`), and in CI each would have started a job for a case that does not exist. It now parses the files and reads the `CASES` keys. The harness self-test
checked, before the round, that no round-2 case was registered; it now checks that the runner
finds exactly the cases `fw_cases` registers.

**The judges.** The rules say the outside judges run a cases file's `JUDGES` in CI. `make
judges` read only `test/cosim/judges.py`'s own list, so it would have run none of them. It now
adds each registered cases file's judges: five, for `i2s_tx`, `mdio_manager`, `smbus_host`,
`dmx512_rx` and `midi_rx`.

**A job of their own in CI.** Round 2's cases are 80.6M ticks; ISO 7816's eight alone are
27.8M, about two hours on the RTL, where the slowest job of the verification run today takes
about six minutes. So they run in CI in their own job (`round2` in
`.github/workflows/test.yaml`), split four ways, every fourth case to a runner. Each runner
runs the lockstep co-simulation, the certificates against measurements and the outside judges
on its share. The verification job runs every other case. `COSIM_CASES` (`main`, `round2`, or
`all` by default) and `COSIM_SHARD` choose which, through `fw_cases`, so every tool sees the
same cases (`test/cosim/case_scope.py`). The planted timing bugs run them with every other
program, as before. They still run on every push, as the rules say. The pad and board timing
audit was never promised for them, and does not run them.

## The controls missed

Each case's check must catch two controls: one bit wrong on the busiest line for one pulse,
and the clock shown to the device at half or at twice the chip's speed (one of the two is
enough). Four cases miss one. The harness counts each as a failure, and it is left that way.

- **SMBus host: the bit control in `smbus_all`, `smbus_stretch_two` and `smbus_bad_pec`.** The
  busiest line is SCL. The pulse lands in a high phase of SCL and pulls it low, which is a
  target stretching the clock, legal in SMBus. The host waits it out, and nothing on the bus is
  wrong.
- **ISO 7816 reader: both clock controls in `iso7816_50mhz_ctx2`.** A card has no time of its
  own: it counts in cycles of the CLK the reader drives (an etu is 372 of them), so a chip
  running at another speed than it claims drives CLK at another rate, and the card follows it.
  The one limit a changed clock can break is CLK's own, 1 to 5 MHz. This case drives CLK at
  2.5 MHz, and shown at half or twice the speed it is 1.25 or 5 MHz, both allowed.

Other controls are missed where the harness's rule allows it, the other of the two clock controls being caught:

- **HD44780: the half-speed clock.** The HD44780U has no maximum times, and the program reads
  the busy flag rather than counting time, so a slower chip still obeys every rule. The
  twice-speed control is caught in every case.
- **SMBus host: the half-speed clock in every case**, the three above among them. The 100 kHz
  class allows a clock of 10 to 100 kHz and a high phase of up to 50 us, so a host running at
  half speed still keeps every limit. Twice the speed is over 100 kHz, caught in every case.
- **ISO 7816 reader: the twice-speed clock in its other seven cases**, for the reason above:
  CLK at twice its rate is still within 5 MHz. The half-speed control is caught in each, where
  CLK falls below 1 MHz.

Two misses were the models', and the models were changed. In `iol_com3_50mhz` and
`pb_startup_25mhz` the flipped bit landed on the chip's own transmission while its driver was
on, and the IO-Link master and PROFIBUS station models read what the chip sent from its
transmit pin, so they never saw the flip. A real receiver reads the line. Both models now read
the received line (RX) whenever they decode the chip's characters, and with that every case of
both passes and every control in them is caught.

[Second judges](../judges/README.md), written on 31 December, tell the legal disturbances above from illegal ones.

## Found after the hand-in

- **KNX TP1 sender: no lower clock guard.** A sweep of every program at every clock from 1 to
  50 MHz, in steps of 250 kHz, assembling each and asking `escert`, found one program that
  builds where `escert` cannot certify it. `knx_tx` assembled from 2,350 kHz, and up to
  2,680 kHz (279 ticks a bit) `escert` found a possible late edge. Its sheet promises 4 to 50
  MHz, and every hand-in build and case is inside that. The program now refuses a bit shorter
  than 280 ticks (2,684 kHz), where `escert` certifies it, and `sw/tests/test_escert.py`
  checks the floor as it does the library's. No image changed: the default, the seven cases'
  and the five hand-in builds assemble to the same words. The other fifteen programs are
  certified at every clock they accept.

## Toolchain findings

- **The assembler: an `.assert` message cannot hold a comma.** The operand splitter splits on
  every comma before the message's quotes are stripped, so `.assert X, "a, b"` is refused as
  three operands. Found by `iolink_device`, whose message was reworded at the time. Fixed
  as this round's rules require: `.assert` now splits at the first comma only
  (`sw/escasm/asm.py`, with a test in `sw/tests/test_escasm.py`). Every build was assembled
  with the assembler before and after the fix, and all 383 images are byte-identical: the
  108 programs at their defaults, the 181 cosim cases' images, and the 94 hand-in builds of
  this round. So every certificate stands as issued.
- **`escert`: four programs were restructured to be provable**, none for a bug in `escert`.
  Each time, its documented over-approximation could not bound a time:
  - a delay read from the tape (`ADDTR` of a tape word) is unbounded to it, since the tape is
    an input; `rcmm_tx` branches to four fixed spaces instead;
  - a comparison between two times does not refine its zone; `rcmm_tx` waits with
    `SETT`/`WAITT` instead of comparing;
  - a loop whose count comes from the receive path or the tape is uncounted; `iolink_device`
    calls its checks once a frame for the 1 to 3 frames instead;
  - a loop head entered with very different leads is widened to a landmark (−65536); `knx_tx`
    enters each character alike (a `WAITT` at its head, the timeline kept a lead ahead), which
    made 33 and 50 MHz certify.

## The sixteen

One row a program, in pool order, every figure read from the harness's output in [`results/`](results). Words is the program's length (two for `hd44780`, whose context 3 build, its pins moved, is one word shorter). Min lead is the smallest lead `escert` certifies, in ticks, over the program's builds. Controls caught counts the cases whose controls met the rule: the bit control, and the clock at half or at twice the speed. Mutants is the planted timing bugs (`test/mutation/fw_mutants.py`): `escert` must refuse every one that can fault. Verdict is the harness's: every check passed.

| Pool | Program | Words | Contexts | Builds CHECKED | Min lead | ISS cases | Controls caught | RTL lockstep | Mutants | Outside judge | Verdict |
| ---: | --- | ---: | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2 | `i2s_tx` | 54 | 1 | 7 of 7 | 10 | 5 of 5 | 5 of 5 | pass | pass | pass | PASS |
| 3 | `sdi12_sensor` | 333 | 1 (span) | 9 of 9 | 8 | 10 of 10 | 10 of 10 | pass | pass | none | PASS |
| 4 | `mdio_manager` | 61 | 1 | 7 of 7 | 1 | 6 of 6 | 6 of 6 | pass | pass | pass | PASS |
| 5 | `iso7816_reader` | 184 | 2 | 6 of 6 | 12 | 8 of 8 | 7 of 8 | pass | pass | none | FAIL |
| 7 | `hdlc` | 180 | 2 | 6 of 6 | 6 | 7 of 7 | 7 of 7 | pass | pass | none | PASS |
| 8 | `smbus_host` | 185 | 1 | 6 of 6 | 2 | 7 of 7 | 4 of 7 | pass | pass | pass | FAIL |
| 10 | `dmx512_rx` | 107 | 1 | 5 of 5 | 16 | 5 of 5 | 5 of 5 | pass | pass | pass | PASS |
| 11 | `midi_rx` | 117 | 1 | 4 of 4 | 104 | 5 of 5 | 5 of 5 | pass | pass | pass | PASS |
| 12 | `tm1637` | 45 | 1 | 7 of 7 | 4 | 7 of 7 | 7 of 7 | pass | pass | none | PASS |
| 13 | `hd44780` | 74, 75 | 1 | 6 of 6 | 5 | 5 of 5 | 5 of 5 | pass | pass | none | PASS |
| 15 | `ssi_master` | 23 | 2 | 6 of 6 | 26 | 5 of 5 | 5 of 5 | pass | pass | none | PASS |
| 17 | `knx_tx` | 153 | 1 | 5 of 5 | 30 | 7 of 7 | 7 of 7 | pass | pass | none | PASS |
| 18 | `iolink_device` | 315 | 1 (span) | 6 of 6 | 16 | 5 of 5 | 5 of 5 | pass | pass | none | PASS |
| 20 | `joybus_console` | 129 | 1 | 4 of 4 | 12 | 5 of 5 | 5 of 5 | pass | pass | none | PASS |
| 22 | `rcmm_tx` | 58 | 1 | 4 of 4 | 24 | 4 of 4 | 4 of 4 | pass | pass | none | PASS |
| 23 | `profibus_master` | 270 | 1 (span) | 6 of 6 | 3 | 5 of 5 | 5 of 5 | pass | pass | none | PASS |

The planted bugs behind the Mutants column are 186: `escert` found a run that faults for 42 and could
not prove 6, so it refused 48. It certified the other 138, and none of those faulted in the
searches; the bus models caught 85 of them as broken protocol.

In [`results/`](results), only `iso7816_reader`, `smbus_host` and `ssi_master` list their RTL cases by
name; the other thirteen records, made by an earlier harness, give one pass for all of a program's
cases. [CI's round 2 job](https://github.com/parthDOOM/escapement/actions/runs/51127415761) ran
all 96 cases on the RTL afterwards, by name, and every one passed.

## After the round

The figures above and the files in [`results/`](results) are the round's, and stay as they were. On 23
December 2026, the day after the hand-in, the programs, their models and the harness were reviewed
against the specifications, and what the review found is corrected in the repository. The faults in the programs
had passed every case of the round, so they are also a measure of what the cases missed.

**Faults in the programs.**
[`sw/tests/test_firmware_faults.py`](../../sw/tests/test_firmware_faults.py) holds the shortest
run that shows each one; they fail on the round's programs.

| Program | What was wrong, and is fixed |
| --- | --- |
| `sdi12_sensor` | With a host that stopped answering, it could hold the line. It took answers that came early, and `?` without its `!` |
| `iso7816_reader`, `rcmm_tx` | A saved time was compared in a way that goes wrong once it is more than 2^31 ticks old |
| `smbus_host` | Bits of a byte cut short stayed for the next one; a target that held SDA low was not clocked on before the STOP |
| `hdlc` | After the host was late, the rest of the lost frame went out as a new one (a new mark on a frame's first byte prevents it); a frame one bit longer than whole octets passed as whole |
| `dmx512_rx` | After a report that had to wait for the host, it began reading in the middle of a packet. At 20 MHz, a full universe followed by the shortest mark lost the next packet |
| `midi_rx` | Too slow at 8 MHz for a sender 1% fast; a framing error kept the message and the running status |
| `hd44780`, `knx_tx` | Tried for ever, and told the host nothing, with no display or no bus connected; they now give up and say so |
| `ssi_master` | The word it answers from before the first frame was never set, so it could read as a position |
| `iolink_device` | Did not return to STARTUP on an unexpected message type; a deadline compared wrongly across the timer's wrap; one word of its state not initialised |
| `joybus_console` | Too slow at 20 MHz, the lowest clock it accepts: bytes of 0 were read wrong, and up to 23 MHz with a controller 5% fast |
| `profibus_master` | With 15 retries allowed, the count of transmissions did not fit its field in the status word; 14 is now the most |

**Checks the models and the harness did not make.** Several models stated a limit in their text
and did not check it, or did not report an exchange cut off by the end of the run. They now do
both, and check that a line is left at its resting level where the protocol gives it one. The
harness now certifies the image of every case, not only the hand-in builds: that added
`hdlc_rx`, `hdlc_rx_errors`, `i2s_tx_26k_25mhz_ctx2` and `sdi12_25mhz_ctx1`, all CHECKED. The
models' own tests are in [`sw/tests/test_model_faults.py`](../../sw/tests/test_model_faults.py),
each with a device or a program that breaks the limit.

**Cases.** Two changed what they expect, `hdlc_tx_late_host` for the new mark and the MIDI framing
error, and one is new, `hdlc_tx_late_rest`, which makes 97. All 97 pass on the simulator against the
stricter models, and every program is certified at every build.

## Notes on each

Each program's interface sheet ([`sheets/`](sheets)) gives its sources, with revisions, what
it does, what it leaves out, and what its model checks. In short:

- **I2S transmitter** (`i2s_tx`): NXP UM11732 Rev. 3.0 (2022). The controller transmitter,
  with SCK and WS generated and SD sent; a frame the host is late with goes out as silence,
  counted in the tape.
- **SDI-12 sensor** (`sdi12_sensor`): SDI-12 v1.4 (2023). The sensor's link layer, with
  break, marking and the response timing; the commands' meanings beyond `a!`, `?!` and `aAb!`
  are the host's. At 333 words it spans two pages.
- **MDIO manager** (`mdio_manager`): IEEE 802.3 clause 22, from secondary sources, the
  standard's text not being at hand. Clause 45 frames and preamble suppression are left out.
- **ISO 7816-3 reader** (`iso7816_reader`): ETSI TS 102 221 V18.4.0 (2026) in place of
  ISO/IEC 7816-3, which is not free. ATR and T = 0, both conventions, the error signal and
  character repetition. PPS, other F and D, and T = 1 are left out.
- **HDLC** (`hdlc`): RFC 1662. Sender and receiver with flags, bit stuffing and the 16-bit FCS
  (by a nibble table in the tape). The 32-bit FCS and NRZI are left out.
- **SMBus host with PEC** (`smbus_host`): SMBus 3.2 (2022), the 100 kHz class. An operation
  engine with clock stretching, the timeout and the PEC. Arbitration and Host Notify are left
  out.
- **DMX512 receiver** (`dmx512_rx`): ANSI E1.11. BREAK and MAB detection, slots into the tape;
  the second stop bit is not checked.
- **MIDI receiver** (`midi_rx`): MIDI 1.0 (with CA-033 for the line). Running status expanded,
  real-time messages passed through, SysEx carried.
- **TM1637** (`tm1637`): Titan Micro TM1637 datasheet V2.4. A byte engine (START, STOP, read)
  with which the host makes every transfer the datasheet shows. One rate under 250 kHz for all
  bytes.
- **HD44780U, 4-bit** (`hd44780`): Hitachi ADE-207-272(Z) Rev. 0.0. Initialization by
  instruction, then each transfer after the busy flag reads 0 and tADD has passed. The 8-bit
  bus is left out.
- **SSI master** (`ssi_master`): SICK 8027422 (2022). Two contexts: one clocks the encoder at
  an exact period and keeps the latest frame in the tape, never touching the mailbox; the
  other answers the host. At most 1.79 MHz at 50 MHz (escert refused a faster clock loop).
- **KNX TP1 sender** (`knx_tx`): the KNX Association's tutor course E0808f and onsemi's
  NCN5121/D Rev. 5. Bus access with the priorities' waits, arbitration, the acknowledgement,
  and repetitions after INACK, BUSY or none. Receiving is left out.
- **IO-Link Device** (`iolink_device`): IO-Link Interface and System Specification V1.1.4
  (2024). The pool's line names COM1; the program does one rate of the three, COM2 by default,
  and is tested at all three. Wake-up, startup, PREOPERATE and OPERATE with TYPE_0 and
  TYPE_2_1, Fallback and TDSIO. ISDU, Events and output Process Data are left out. COM2 needs
  7.68 MHz and COM3 46.08 MHz: below that a message cannot be checked and its answer built
  before tA. 315 words, so it spans two pages.
- **Joybus console** (`joybus_console`): no specification is published. The N64brew wiki and
  a GameCube description by measurement (int03.co.uk, 2004). Commands of up to 3 bytes, each
  answer bit timed from its own edge. Needs 20 MHz.
- **RC-MM transmitter** (`rcmm_tx`): no specification is published. SB-Projects' description
  (2025). 12- and 24-bit messages with the 36 kHz carrier made by the chip; a closing mark the
  description's text does not state.
- **PROFIBUS DP master, the data link** (`profibus_master`): IEC 61158 is not public. The
  open-source profirust stack and Siemens' FDL interface manual. The FDL request engine (SD1,
  SD2, SD3, SC, TSYN, the slot time, retries), with the DP services composed by the host. Up to
  500 kbit/s (from 24 MHz) and 60 octets each way. The token ring is left out. 270 words, so it
  spans two pages. Its guard keeps the bit time within 0.5 % of the rate, so at 33.333 MHz it
  refuses its default 500 kbit/s (66.67 ticks a bit); `sw/tests/test_escert.py`, which
  certifies every clock-parameterised program at 33.333 MHz, checks that refusal and certifies
  it there at 93.75 kbit/s.
