# Earlier runs of the FPGA bench

The [bench](../../fpga/tangprimer25k/README.md) has run every version since 1.6. Each run's folder has its logs, raw
telemetry and the hashes of what was loaded. "Matched" means that a program's whole state equals the model's, by the
digest on the board or by [replay](../16-BRING-UP.md#building-the-bundles) afterwards.

| Run | Version | Library programs | Also | Record |
| --- | --- | --- | --- | --- |
| 26 December 2026 | 4.0 | 107 of 107 matched | every bench on one image, 12,000 takeovers recorded, and an ESP32 at the other end of the wire | [run](../../fpga/results/2026-12-26-bench/RUNLOG.md), [ESP32](../../fpga/results/2026-12-26-esp32) |
| 23 December | 3.4.2 (`a36e185`) | 107 of 107 matched | the four faults of 3.4.1 side by side, refusals, learning, the puzzle chip, admission by certificate, the logic-analyser bridge, live reload, the held-out round, USB at both speeds, Ethernet | [run](../../fpga/results/2026-12-23-bench/RUNLOG.md) |
| 22 December | 3.4.1, its release bitstream | 91 of 91 matched | every bench but the logic-analyser bridge | [run](../../fpga/results/2026-12-22-bench/RUNLOG.md) |
| 20 December | 3.4.1 | | the first full-speed USB keyboard | [run](../../fpga/results/2026-12-20-usb-full-speed/RUNLOG.md) |
| 18 December | 3.4.1 (`ce3139c`) | 91 of 91 matched | both refusals | [run](../../fpga/results/2026-12-18-v341-regression/RUNLOG.md) |
| 13 December | 3.4.1 (`2a59ae3`) | 91 of 91 matched | OLED Pong, DOOM, measured I²C at 50 MHz | [run](../../fpga/results/2026-12-13-v341-regression/RUNLOG.md) |
| 11 December | 3.4 | | the first measured I²C controller | [run](../../fpga/results/2026-12-11-i2c-measured/RUNLOG.md) |
| 10 December | 3.4 | 91 of 91 matched | the first image whose netlist was [proved equal to its RTL](../../fpga/results/2026-12-10-spec-audit/FPGA-EQUIVALENCE.md) | [run](../../fpga/results/2026-12-10-spec-audit/RUNLOG.md) |
| 4 and 6 December | 3.4 (`27b6e49`) | 91 of 91 matched | the puzzle chip, for the first time | [4](../../fpga/tangprimer25k/results/2026-12-04/RUNLOG.md), [6](../../fpga/tangprimer25k/results/2026-12-06/RUNLOG.md) |
| 5 December | 3.4 | | probing: the known target, an SSD1306 and the emulator of it | [files](../../fpga/tangprimer25k/results/2026-12-05-probe) |
| 3 December | 3.4 (`27b6e49`) | 90 of 90 matched | refusals, learning, Pong, DOOM | [run](../../fpga/tangprimer25k/results/2026-12-03/RUNLOG.md) |
| 29 November | 3.3 (`798c8b7`) | 69 of 90 matched, the other 21 without a fault | refusals, learning | [files](../../fpga/tangprimer25k/results/2026-11-29) |
| 26 to 28 November | 3.2 (`57db3c3`) | 69 of 90 matched, the other 21 without a fault | refusals, learning, the [logic-analyser bridge](../../fpga/tangprimer25k/results/2026-11-28-sump/README.md), [`westminster`](../../fpga/tangprimer25k/results/2026-11-28-westminster/README.md) | [files](../../fpga/tangprimer25k/results/2026-11-26) |
| 21 to 25 November | 3.1 | 80 programs, then 89 with the held-out eight, all within their certificates | ping, the USB keyboard, DOOM, refusals, learning and the held-out round, each for the first time | [21](../../fpga/tangprimer25k/results/2026-11-21), [22](../../fpga/tangprimer25k/results/2026-11-22), [24](../../fpga/tangprimer25k/results/2026-11-24), [25](../../fpga/tangprimer25k/results/2026-11-25-heldout) |
| 19 November | 3 | 79 within their certificates | | [files](../../fpga/tangprimer25k/results/2026-11-19) |
| 15 to 17 November | 3 | 71 within their certificates | 10BASE-T each way, SWD | [15](../../fpga/tangprimer25k/results/2026-11-15), [16](../../fpga/tangprimer25k/results/2026-11-16), [17](../../fpga/tangprimer25k/results/2026-11-17) |
| 8 November | 1.6 (`d3b5dbc`) | 48 within their certificates | the first run | [files](../../fpga/tangprimer25k/results/2026-11-08) |

Before version 3.4, a program that neither halts nor settles into a pattern that the Pico can store was compared only
by its first fault. Those programs are now stopped after a million ticks, and the laptop runs the model to the same
digest and compares the whole record.

## What it taught

- **A certificate that fails can be right.** The ping program `eth_trx` ran without a fault on 19 November, and
  `escert` would not certify it. After waiting for a slow host it counted its next deadline from before the wait.
- **The half-tick sampler needs falling-edge flip-flops.** Yosys built it from an inverter in a LUT, which took its
  clock off the global network. `build.sh` now maps it to the FPGA's own falling-edge flip-flops first and refuses a
  build in which that has not worked.
- **An inverted level with a recorder on it needs a pull-up.** In December five of seven held-out captures failed
  until each recorded line had a resistor to 3.3 V, because the recorder's inputs pull down as weakly as the Pico
  pulls up.
- **Link pulses need a low lead.** With pulses made of timed events the laptop's link came and went, up for about a
  second and down for two. The programs now drive both lines low for 100 ns before each pulse. The two kinds are the
  same at the pins in simulation, so the difference lies in the circuit, which was not measured.

## Finding the bias for Ethernet

The FPGA pin that receives 10BASE-T has no comparator in front of it, and its data sheet puts the threshold somewhere
between 0.8 and 2.0 V. The bias was found by trial:

| Circuit | What the pin showed |
| --- | --- |
| 1 kΩ in series, bias 2.0 V | Never low |
| 100 Ω in series, bias 2.0 V | Frames came and lost sync, with lows of 25 ns and highs of 75 |
| Bias 1.32 V | Lows of 25 to 50 ns, some missing |
| Bias 0.94 V, 16 November | Runs of 50 and 100 ns only; 20 of 20 frames good |
| Bias 1.12 V, 22 November | 25 of 25 good, where 0.94 V now gave 13 of 38 |

The threshold had moved between the two days on one board. The line check shows which way to move the bias, and the
count of good frames when to stop.

The full text of the bench page as it stood at version 3.4.2, with these runs told in detail, is [at that
tag](https://github.com/parthDOOM/escapement/blob/v3.4.2/fpga/tangprimer25k/README.md).
