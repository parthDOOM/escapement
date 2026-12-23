# Measured I²C reference transaction

The reference is the December 13 measured-timing build with a 50 MHz core clock and open-drain pins. The Pico supplies one mailbox command to the controller. The controller writes `0x5A` to register `0x40` at target address `0x42`, issues repeated START, receives `0xA5`, sends NACK, and ends with STOP. The normal result includes the ACK status and the returned byte. [Executable fixture](i2c_reference.json) · [Archived wire and FPGA evidence](../results/2026-12-13-v341-regression/RUNLOG.md#measured-i2c)

## Reference requirements

| Item | Requirement or assumption | Evidence and scope |
| --- | --- | --- |
| Identity | Use the recorded build manifest and regenerate the `late-data`, `stretch`, and `timeout` bundles from the archived SSD1306 probe window. Each bundle must have its recorded SHA-256, including the assembled words, tape, configuration and two CHECKED lead bounds. | The image hash identifies the bytes used by the archived run. The current ISA simulator provides a separate replay. |
| Clock and wiring | 50 MHz, 20 ns per tick. Controller SCL/SDA use `uio[2:3]` and target SCL/SDA use `uio[6:7]`, with each pair joined. The analyser samples the resolved SCL and SDA. The ISS fixture uses ideal pull-ups and joins both open-drain participants. | The four recorded captures have one-sample timing uncertainty. The resolved traces give no unique decomposition into participant drives. |
| Entry and mailbox | One command enters an idle controller with space for its reply. The replay inserts it into the RX mailbox at ISS tick 200. | Insertion and consumption occur on different model edges. The replay's terminal tick is a host-visible observation, distinct from the STOP edge or the internal IRQ instruction. |
| Successful transcript | START, `84 40 5A`, repeated START, `85 A5`, final NACK and STOP. The target ACKs each of the four transmitted bytes. The controller gives the host `0xA5`. The target reports `0x405A` and the final NACK. | Both the sampled wire and ISS must give this transcript for the successful reference cases. The existing bench judge's SCL minima and data timing checks apply to the archived samples with their uncertainty. |
| NACK behavior | A target NACK goes into the ACK status byte. The firmware continues the sequence selected by the command. | The existing wrong-address ISS test exercises this path. The normal transcript's NACK is sent by the controller after the read byte. The offline negative control changes that one NACK to an ACK and is rejected. |
| SCL timeout | The firmware waits for a sampled SCL rise using its 5,000-tick timeout. On timeout, IRQ `0xEE` is pending, there is no normal reply, and the controller releases both of its outputs. | The archived timeout has telemetry only. The ISS replay observes the controller's output enables independently of the target's. A peer can still hold a released line low. |

The reference timing comes from the controller's measured profile with Fast-mode minima enabled in the bundle builder. Its probe measured address acceptance on the SSD1306. The programmable bench target and captured transactions exercise the ACK and data phases separately. The evidence is scoped to this profile and operation. [Profile construction](../../sw/escprobe/controller.py) · [Controller instructions](../../firmware/i2c_ctrl.asm) · [Existing measured-mode tests](../../sw/tests/test_i2c_measured.py)

## Reproduce offline

From the repository root, using the checkout's Python with PyYAML installed:

```sh
python fpga/tangprimer25k/replay_measured_i2c.py --out reference-replay.json
python fpga/tangprimer25k/i2c_timeout_boundary.py --out timeout-boundary.json
```

The first command checks all three bundle identities and four original wire captures, replays the three outcomes on the ISS, and plants a wrong final ACK in a copy of one capture. The output contains capture hashes and decoded intervals, the labelled bench observations, and the ISS's transition records. Each ISS transition is a triple of tick, resolved `uio` levels and participant output-enable bits. Its `digital_wire` entries use simulator ticks. Recorded `wire` entries use the analyser's sample intervals.

The second command assembles the measured **controller alone** at the same timings. An independent model of the peer holds SCL low through the second address bit while the controller drives SDA low. It tries all integer release delays from 4,992 through 5,008 ticks after the controller releases SCL, plus a permanently held SCL, for each of four mailbox injection ticks. The four injections cover input delivery at four tick residues. In this program the stretched bit reached two distinct absolute ticks on those runs.

All four injection phases continued at a 4,999-tick hold and timed out at 5,000 ticks in this setup. With the peer holding SCL indefinitely, the controller had already released SCL and released SDA 18 ticks after the first host-visible IRQ sample. For the command inserted at tick 200, the ISS records controller SCL release at tick 570, IRQ visible at tick 5,580, and SDA release at tick 5,598. These are bounded ISS observations for one point in the address phase.

## Local wait and read-bit timing

Let `d` be the deadline at which the controller retires the SCL release. The pins reflect the release in cycle `d + 1`. Assume the release was admitted and retires as scheduled, the context reaches `WAITT` by its first eligible commit at or after `d`, and the context runs unpaired without a stop, fault or competing event. The read path has an empty event queue after the release retires. Assume an open-drain peer whose SCL goes high once, in cycle `r >= d + 1`, and stays high until the controller's next fall. A peer holding SCL low through the timeout gives the recovery case. The time variables below are lifted to absolute cycle numbers across wrap. The timer distances used here are shorter than the signed half-range. [ISA timing and WAITP priority](../../docs/11-SEMANTICS.md)

For context 0 let `slot(x)` be the first cycle at or after `x` whose index is 3 modulo 4. `WAITT`, `ADDT` and `WAITP` take successive commit slots, so `WAITP` first checks at `slot(d) + 8`. The two-stage input synchronizer makes the pin rise visible in cycle `r + 2`. The first matching slot is therefore `slot(max(slot(d) + 8, r + 2))`. The timeout slot is `slot(d + 5000)`. A match on that same slot succeeds because `WAITP` tests the pin before evaluating expiry. This gives the following bounds for `r - (d + 1)`, the peer hold measured after the controller's release becomes visible.

| `d mod 4` | Last matching hold (ticks) | First timeout hold (ticks) |
| ---: | ---: | ---: |
| 0 | 5,000 | 5,001 |
| 1 | 4,999 | 5,000 |
| 2 | 4,998 | 4,999 |
| 3 | 4,997 | 4,998 |

The earlier ISS trial used `d = 569`, which has residue 1. In that trial the last matching rise reaches the synchronized input exactly on the timeout slot at tick 5,571. The formula gives a conservative 4,997-tick hold across all four release phases. On timeout at slot `c`, `JNZ` commits at `c + 4` and the IRQ commits at `c + 8`. The IRQ is visible during `c + 9`. `RDTIME` reads `c + 12`, and the release retires 14 ticks later. The pins reflect that release at `c + 27`, even if the peer continues holding SCL low.

For a matched **read** bit, let `c` be the completing `WAITP` slot. `RDTIME` reads `c + 8`, and the `SAMPLE` is admitted at `c + 20` for retirement at `c + 40`. It shifts the SDA input from cycle `c + 38` because it reads the synchronized pin value. The falling SCL event retires at `c + 56` and appears on the output in cycle `c + 57`. Over the four phases, the SDA input cycle falls 40–48 ticks after the resolved SCL rise and 19 ticks before the output fall. The sampled bit follows for either data value whenever SDA has settled by the SCL rise and remains stable through the sampled cycle. Connector thresholds and analog rise times require their own timing budget.

Reproduce this slice with:

```sh
python fpga/tangprimer25k/i2c_bit_timing.py --out bit-timing.json
```

The checker matches the relevant decoded firmware blocks and compares the equations with direct modular, per-slot evaluation on 60,072 normalized cases. The cases include three origins, four release phases per origin, 5,005 finite holds and one indefinite hold per phase. Every longer hold has the same low input through the timeout slot. The ISS cross-check covers three boundary cases on the address write, plus 32 read bits from four complete transfers against the independent register target. A synthetic one-cycle SDA glitch on the first read bit changes `0xA5` to `0x25` only on the predicted raw input cycle. This is a local instruction argument with bounded execution evidence.

## Entry conditions at every SCL wait

The measured binary has six reachable `WAITP` sites. Each is reached only through a successful SCL-release `EMIT`, `WAITT`, and `ADDT 5000`. Its next instruction is the branch that reads the wait's Z flag. The checker decodes the exact assembled words and walks both sides of conditional branches, tracking the ISA's single link register through `CALL` and `RET`. It checks that each stage after the `EMIT` has only the immediately preceding instruction as a predecessor. The same check rejects a test image whose main-loop jump enters a `WAITP` directly.

| Wait PC | Use | Visits with payload write | Visits without payload write |
| ---: | --- | ---: | ---: |
| 35 | Repeated START setup | 1 | 1 |
| 60 | STOP setup | 1 | 1 |
| 84 | Write data bits | 32 | 24 |
| 97 | Target ACK bits | 4 | 3 |
| 120 | Read data bits | 8 | 8 |
| 135 | Controller's final NACK | 1 | 1 |

If `EMIT` completes at slot `e`, the admission certificate excludes a late deadline, so its release deadline `d` is after `e`. That places the next commit slot `e + 4` at or before `slot(d)`. The `WAITT` can therefore complete at `slot(d)`. At the release's retirement the queue has drained through `d`, because the release was its newest entry and admission orders deadlines. The decoded suffix enqueues nothing before the `WAITP`. The first attempt is consequently at `slot(d) + 8` with an empty queue and timer `d + 5000`. This argument assumes continued execution of the same image, no host stop or reload during the sequence, and the existing admission and retirement guarantees. It also applies on any later visit to these sites under those conditions.

On a timeout, all six branches join the same recovery block with the queue empty. The recovery publishes IRQ `0xEE` at `c + 9` and sets both controller drives to release at `c + 27`, where `c` is the completing wait slot. Either drive may already be released. The stuck-clock witnesses keep the peer's SCL drive active so that controller release can be checked while the wire is still low.

Reproduce the decoded control-flow and ISS checks with:

```sh
python fpga/tangprimer25k/i2c_wait_sites.py --out wait-sites.json
```

The three complete ISS cases cover 132 SCL waits. The addressed target returns `0xA5` with or without the optional payload write. With no target answering `0x43`, the controller returns `0x0FFF`, reporting four target NACKs and a pulled-up read byte.

## Transaction timing bounds

Start with the controller idle on the `POP` in its mailbox loop, both wires high and the event FIFO empty. Give the controller one register command with the repeated-start read enabled, with or without the one-byte payload write. Keep TX mailbox space available until the reply. Assume the same image, slot schedule, and event guarantees as above. No other controller, host stop or reload intervenes. On each SCL rise the peer may choose a separate hold after the controller releases SCL. It starts a hold while SCL is already low and, after releasing SCL, leaves it high until the next controller fall. A hold of at most 4,997 ticks is accepted at every phase. A hold that remains low at the synchronized timeout check takes the recovery path. For a wire STOP the peer also leaves SDA released through the STOP sequence.

The checker follows the decoded image from the cycle after the command's `POP` commits. It tracks the loop counter, link register, deadline arithmetic and pending events, and enumerates the 16 or 8 possible sequences of sampled target ACK/NACK bits. Payload data does not select scheduling branches. At each matched SCL wait the FIFO is empty. The checker requires a fresh `RDTIME`-based anchor before a later instruction can use the timer again. For fixed ACK decisions, shifting a matched wait to a later slot moves its next segment by the same multiple of four ticks. Relative deadlines and their rounding within the segment remain the same. Thus a schedule that places every match in its last eligible slot bounds all independent hold choices that take that path. At any first timeout, the prefix has the same bound and the checked recovery block adds 9 ticks to IRQ visibility and 27 to guaranteed release of the controller's drives. Lifted times apply as the tick counter wraps, since each compared distance is checked inside the signed half-range.

| Command path | SCL waits | Reply visible by (ticks) | STOP by (ticks) | IRQ visible by first timeout (ticks) | Both controller drives released by first timeout (ticks) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Write payload, then read | 47 | 241,536 | 241,542 | 241,512 | 241,530 |
| Set register, then read | 38 | 195,332 | 195,338 | 195,308 | 195,326 |

One tick is 20 ns. The STOP bounds are 4.83084 ms and 3.90676 ms. Both paths publish a normal mailbox reply six ticks before the scheduled STOP edge. Recovery bounds cover controller drive release even if the peer still holds the wire low.

Reproduce the calculation and the ISS cross-check with:

```sh
python fpga/tangprimer25k/i2c_transaction_bound.py --out transaction-bound.json
```

The cross-check accounts for 255 wait visits in six ISS cases. For each command shape it checks a successful transfer with separately programmed hold lengths and a 4,997-tick hold, a permanent hold at the final STOP wait after the same earlier holds, and an all-NACK transfer with no addressed target. It compares the predicted SCL-release deadlines, wait completion slots, reply and STOP observations, and timeout milestones. A synthetic image with the first write-bit re-anchor replaced by a constant load is rejected. The bounds concern the modeled binary and entry conditions.

## Returned data and command reuse

The digital peer envelope extends the timing assumptions above. On a target ACK slot or read-data clock, the resolved SDA bit is settled by the SCL rise and stays stable through the controller's raw input sample. The controller releases SDA for every such phase. The peer leaves SDA released on controller-driven phases, including START, repeated START, the final controller NACK and STOP. The checker supplies each read byte independently of the target ACK bits. This lets it check the firmware's reporting rule even for a mixed ACK/NACK sequence. It makes no assumption that an actual register target would continue to provide data after it has declined its address.

The checker follows the decoded image's clock phases and tests the controller's drives against the expected address, register, optional write byte, repeated START, read direction, final NACK and STOP. For an ACK, `GETP` reads the synchronized SDA at `c + 8`, so its raw input is `c + 6`. A read bit uses the earlier `c + 38` raw input result. Both input cycles are after the latest possible rise `c - 2` and before the next falling SCL. Re-anchoring moves each sample and following fall with the matching slot. The preceding setup completes before the release and the queue is empty at the wait, so a longer accepted hold leaves the SDA ownership and bit order unchanged. This composes the bit checks across independent SCL holds, including the common 4,997-tick limit. The digital calculation borrows the established admission, event retirement, synchronization and wraparound semantics.

The decoder checks 6,144 reply cases for the two reference command words. It evaluates all 256 read bytes on each of the 16 ACK/NACK paths with the payload or eight without it. It checks the ACK accumulator's chronological order, the eight samples shifted MSB first, the `GETI` after the final sample, and the actual `PUSH` value. The oldest NACK bit occupies the high bit of the used status field, and the byte occupies bits 7–0. Two rejecting controls change the final controller NACK to ACK and put the accumulated status in the wrong reply bits.

For a second command, keep TX space available and have the peer release both wires after STOP. The first command's `GETI` clears its sample register and its final event retires before the next `POP`. The new command overwrites the command register and clears the ACK accumulator before use. An already-queued second command is consumed two ticks after wire STOP, with its START 90 ticks (1.80 µs) after STOP. A later arrival postpones START. The result assumes the first transaction completes successfully. A timeout takes the IRQ and halt path described above.

Four two-command ISS witnesses queue the second command while the first is still running, exercise both command orders, vary stretch across all clock phases, and drive mixed ACK/NACK and different read bytes in each pair. The peer supplies low SDA bits at the last low tick of stretched phases. The checker compares the resolved wire transcript and mailbox words independently and observes both STOP-to-POP and STOP-to-START intervals. These are digital checks for the declared fixture. Analog settling, connector timing and additional command shapes remain outside this result.

```sh
python fpga/tangprimer25k/i2c_transaction_data.py --out transaction-data.json
```

## Portable witness bundle

The witness bundle records the exact assembled controller image, including its context and pin configuration, and hashes that complete image. It includes the 50 MHz timebase, reset and start convention, host enqueue ticks, commands and per-clock peer holds. Replay uses the bundled image and stimulus to run the ISS again. The open-drain peer reacts to the controller's SCL drive. The recorded wire levels are observations of their interaction.

Digital traces record each change in controller drive, peer drive or resolved level, plus the recognized wire events, mailbox results, sample retirement ticks and IRQ. The checker compares a fresh run with both the protocol property and the saved trace. On the second address bit, a hold of 4,999 ticks after controller release completes the transfer. A hold of 5,000 ticks raises IRQ `0xEE` at tick 5,580. The indefinitely held case reaches the same IRQ and both controller drives are released by tick 5,598. The peer can still hold the resolved SCL low. The bundle also carries a two-command witness with mixed ACK/NACK bits and independent stretches.

Four controls modify copies of the controller image. The bundle records the first observed discrepancy and its core tick for each.

| Control | First discrepancy | Core tick |
| --- | --- | ---: |
| Read sample one tick too early | First SAMPLE retires at 10,730 instead of 10,731 | 10,730 |
| Omit repeated START | A clock edge appears where the transcript requires repeated START | 9,428 |
| Drive ACK after the last read bit | SDA is low in the controller NACK slot | 11,900 |
| Timeout leaves SDA driven | SDA is still driven at the controller release bound | 5,598 |

The four archived analyser captures carry their original hashes, sample rates, channel mapping and one-sample uncertainty. Their transition lists can reconstruct the sampled SCL and SDA arrays for the existing wire judge. Both participants' drive state and exact host event times are unknown for these captures. The archived timeout has telemetry only and has no corresponding sampled trace in the bundle.

```sh
python fpga/tangprimer25k/i2c_witness_bundle.py --export witness-bundle.json
python fpga/tangprimer25k/i2c_witness_bundle.py --replay witness-bundle.json
```

## RTL witness replay

The co-simulation harness loads the same configuration and instruction words from the bundle. The open-drain peer is fresh for every case and chooses its input drive in response to RTL outputs. The checker compares the controller, peer and resolved-bus transitions, START and STOP, mailbox consumption and replies, sample retirement, IRQ and final fault and sample state with the saved ISS observations. It then runs the wire and timeout properties on the RTL observations. A mismatch in a recorded channel reports the first differing entry in that channel.

All eight cases matched across 86,000 cycles per build with Icarus Verilog 13, using both the behavioural RTL and `CELLS=yes` with the pinned IHP clock-gate and latch models. The 4,999-tick hold completed and the 5,000-tick hold timed out in both. The four control images matched the ISS discrepancies and their ticks. The ISA checker reported no failures. These runs use the co-simulation core and SRAM harness with a cycle-level host mailbox interface.

From `test/cosim`, give the bundle and output file as absolute paths. Add `CELLS=yes PDK_ROOT=<path>` to use the IHP cell models.

```sh
set -o pipefail
I2C_WITNESS_BUNDLE=/path/to/witness-bundle.json \
I2C_WITNESS_RTL_OUT=/path/to/witness-rtl.json \
make COCOTB_TEST_MODULES=test_i2c_witness WAVES=0 2>&1 | tee witness-rtl.log
python -c 'from pathlib import Path; from isa_fail import failures; assert not failures(Path("witness-rtl.log").read_text())'
```

## Routed-netlist witness replay

The pin harness uses the whole-chip routed netlist from the v3.4.1 release, SHA-256 `3901bdcd8a079659da48796885581e135e8e1055791e95496cbebcb2a0c1902b`. It loads and reads back all 149 used program words over SPI at a 50 MHz core clock. The peer reacts to the controller's I²C pin outputs. Starting at the first observed START, the checker compares the controller drives, peer drives, resolved bus transitions, wire events and IRQ pin tick with the ISS witness. It reads reply words and pending IRQ status over SPI. The SPI host's transfers set the command arrival and reply polling times. Sample retirement and other internal observations are checked by the separate RTL harness. [Master GDS run](https://github.com/parthDOOM/escapement/actions/runs/50516612350)

Five pin projections matched in the zero-delay gate simulation. The 4,999-tick hold returned `0xA5`. Both the 5,000-tick and indefinite holds raised IRQ `0xEE` with an empty reply mailbox, and the controller released both pins at the expected deadline. The second SPI command queued before the first STOP, the next START followed 90 ticks later, and replies were `0x0A81` and `0x0336`. The deliberate bad recovery image raised the same IRQ and kept SDA driven at the release deadline, matching its failing witness. All five cases had zero proof tripwires. The connector measurements are [below](#connector-replay-fixture).

From `test/`, use the verified netlist and the pinned IHP PDK.

```sh
CLK_NS=20 I2C_WITNESS_BUNDLE=/path/to/witness-bundle.json \
I2C_WITNESS_PIN_NETLIST=/path/to/tt_um_escapement.v \
I2C_WITNESS_PIN_OUT=/path/to/witness-netlist.json \
make GATES=yes GL_NETLIST=/path/to/tt_um_escapement.v PDK_ROOT=/path/to/pdk \
    COCOTB_TEST_MODULES=test_i2c_witness_pins WAVES=0
```

## Connector replay fixture

The bench-only target can hold SCL on the second address clock, the position used in the digital boundary witnesses. The six paired images preserve every controller instruction and its execution configuration. Both contexts have CHECKED two-tick lead certificates. The ISS calibration distinguishes when the controller releases SCL from when the target releases it. Later clocks use the target's unstretched path. The original December 13 bundles are byte-identical with the new option disabled.

| Trial | Ideal added SCL hold (ticks) | ISS verdict | Required connector outcome |
| --- | ---: | --- | --- |
| Unstretched reference | 0 | Complete | Complete |
| Lower guard | 4,920 | Complete | Complete |
| Envelope edge | 4,997 | Complete | Record the observed outcome |
| Last digital match | 4,999 | Complete | Record the observed outcome |
| First digital timeout | 5,000 | Timeout | Record the observed outcome |
| Upper guard | 5,080 | Timeout | Timeout |

Build the fixtures from the portable bundle, then run the capture once the host Pico, Tang Primer and analyser are connected. The wiring uses the existing OLED pull-ups and the straight J6 bridges at column 4 for SCL (`uio[2]` to `uio[6]`) and column 3 for SDA (`uio[3]` to `uio[7]`). Use analyser GP2 on SDA and GP3 on SCL with a common ground. Load the release FPGA bitstream matching the [18 December build manifest](../results/2026-12-18-v341-regression/chip.MANIFEST) and use the repository's `probebench` on the host Pico. The runner checks the wiring and verifies the staged bundles by hash.

```sh
python fpga/tangprimer25k/i2c_connector_replay.py prepare witness-bundle.json connector-plan
python fpga/tangprimer25k/i2c_connector_replay.py capture connector-plan/connector-plan.json captures --host COMx --la COMy --tc /path/to/TerminalCapture.exe
python fpga/tangprimer25k/i2c_connector_replay.py judge connector-plan/connector-plan.json captures
```

At 100 MS/s the judge records the second SCL low width with ±10 ns sampling uncertainty. The difference from the unstretched capture carries ±20 ns. Two resolved signals show connector low time and the transfer's wire outcome. They leave the separate controller and target release ticks unknown. The three cases near the boundary therefore record their observed verdicts, while the two guard settings establish the wider bracket.

On 22 December 2026 the six trials ran on the wire ([record](../results/2026-12-22-bench/RUNLOG.md), item 17).
Both guards hold: 4,920 ticks completes and 5,080 times out. The three trials between them all
timed out, 4,997 and 4,999 among them, which complete in simulation. So at this connector the boundary lies
between 4,920 and 4,997 ticks. The likely cause is SCL's rise through its pull-up, which the controller sees as
part of the hold. A design that relies on the 4,997-tick figure must take its own rise time off it.

## Judged from outside, and a second implementation

[docs/28-CONTRACTS.md](../../docs/28-CONTRACTS.md) writes this transaction as a timed contract and judges controllers by their pins alone, against a peer that makes an independent worst-case choice on every clock. This controller passes it, at 50 MHz on the measured profile and, built for Fast-mode, at 25 MHz on UM10204 Fast-mode limits. A second controller compiled from the same contract passes the same runs. Of the four controls above, the contract oracle rejects three; it accepts the read sample one tick early, which stays inside the window where the target's bit is valid. The exact sample tick is pinned only by the decoded-image check on this page.
