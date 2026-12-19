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

The three complete ISS cases cover 132 SCL waits. The addressed target returns `0xA5` with or without the optional payload write. With no target answering `0x43`, the controller returns `0x0FFF`, reporting four target NACKs and a pulled-up read byte. In both successful target-model runs the reply was visible six ticks before the observed STOP. Keep mailbox visibility and wire completion as separate milestones. General transaction correctness still needs a peer model that can vary timing independently at every phase and a compositional bound on the full path through STOP or recovery.
