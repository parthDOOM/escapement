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

All four injection phases continued at a 4,999-tick hold and timed out at 5,000 ticks in this setup. With the peer holding SCL indefinitely, the controller had already released SCL and released SDA 18 ticks after the first host-visible IRQ sample. For the command inserted at tick 200, the ISS records controller SCL release at tick 570, IRQ visible at tick 5,580, and SDA release at tick 5,598. These are bounded ISS observations for one point in the address phase. The phase relationship between the peer, input synchronizer and `WAITP` matters when deriving the general bound. The next proof slice is to establish that relationship, then connect it to the read-bit `SAMPLE` rule and whole-transaction completion. [ISA timing and WAITP priority](../../docs/11-SEMANTICS.md)
