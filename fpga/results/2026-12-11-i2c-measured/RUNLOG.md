# Measured I2C controller on the Tang Primer 25K

11 December 2026. The Pico W ran the bench at a 50 MHz core clock on the
verified `27b6e49` v3.4 FPGA build. The original Pico, SSD1306 and analyser
wiring stayed in place. J6 column 4 joined uio[2] to uio[6] for SCL, and column
3 joined uio[3] to uio[7] for SDA. The jumper check confirmed that each pair
pulled low together. [Bitstream manifest](../2026-12-10-spec-audit/chip.MANIFEST).

The controller used the 5 December SSD1306 probe record plus the Fast-mode
floors. Its scheduled low, high and hold were 88, 30 and 12 ticks. The Pico
verified the three uploaded bundle hashes. Both contexts in each image had a
two-tick certified lead. [Probe record](../../tangprimer25k/results/2026-12-05-probe/probe-ssd1306-20261205-223214.log) · [Bundle hashes](bundles.sha256).

| Case | FPGA result | Independent wire capture at 50 MS/s |
| --- | --- | --- |
| Unstretched late ACK and read data | Read `0xA5` with four ACKs and a final NACK | Longest target data-valid lag 880 ns against the 900 ns limit |
| Stretch with late data | Read `0xA5` with four ACKs and a final NACK | Shortest target data setup 420 ns |
| Stretch past the controller's 100 µs timeout | IRQ `0xEE`, no reply, both wires idle after the run | |

The target reported register `0x40` and data `0x5A` on both completed runs.
No context recorded a first fault or violated its certified lead. The analyser
decoded `84 40 5A` before the repeated START and `85 A5` after it. Across the
two captures the shortest SCL low, high and period were 1.96, 0.84 and 2.84 µs.
The timing checks account for one 20 ns analyser sample of uncertainty.
[NXP UM10204 Rev. 7.0, Table 11](https://www.nxp.com/docs/en/user-guide/UM10204.pdf#page=44) · [Bench console](bench.log) · [Independent measurements](witness.json).

The first wired capture decoded both transfers and measured an unstretched
SDA rise 1.14 µs after SCL fell. In the final unstretched fixture, the falling
edge was scheduled one core tick earlier, and the open-drain SDA release used
a delay 13 ticks shorter than that falling edge. The stretched profile kept
its original scheduling.
`witness.json` records both sets of captures.

The bench and capture commands are in the [Tang Primer procedure](../../tangprimer25k/README.md#measured-controller-and-a-target-at-the-timing-limits).
