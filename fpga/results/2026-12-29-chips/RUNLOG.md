# Four chips from their Verilog, 29 December 2026

Version 4.0 on the FPGA, the image of 28 December (`chip.fs` SHA-256 `20bf9e1e...`, seed 13, its
[manifest](../2026-12-28-bench/chip-seed13.MANIFEST)), and a Pico W with the [bring-up's
wiring](../../tangprimer25k/README.md#wiring) and nothing else. The chip runs at 50 MHz from the Pico's clock.

The originals are in a second image, [`originals.v`](../../tangprimer25k/originals.v) ([its manifest](originals.MANIFEST)):
the four authors' files unchanged, on the pins that [their translations](../../../docs/34-CHIPS-FROM-VERILOG.md) use, one
at a time. The Pico's PIO puts out one input word a step and takes GP9 to GP27 once a step.
[`chipbench.py`](../../tangprimer25k/chipbench.py) keeps two checksums of what it took, over the chip's output pins.

## The runs

| Part | Originals, [`originals.log`](originals.log), 19:46 to 19:54 | Translations, [`translations.log`](translations.log), 20:03 to 20:15 |
| --- | --- | --- |
| Four lists of 6,000 steps for each chip | as Icarus Verilog runs the source | the same |
| 2,000 blocks of 6,000 steps for each chip, pieces of the lists cut and joined at random | checksums kept on the Pico; 3,443,889 pin changes | every checksum equal |
| The Pico's own I²C controller at 10 kHz, 2,000 reads and writes | 5,518 bytes right, only address 0x70 answers | the same |
| To compare, clocked faster than the program allows, 2 ticks at a time | | right down to 78, 114 and 190 ticks a step (`hc595`, `rc5`, `spi_pwm`; allowed 88, 146 and 202) |
| To compare, translations of originals with one cell changed on purpose | | 332 of 345 differ on the pins; the other 13 do not differ in the netlist either, on these lists |

SDA and SCL take 0.8 µs to rise on the Pico's own pull-ups.

`translations.log` has the I²C chip as one program and as two, then 244 ticks a step. A longer search gave the pair of
196 ticks that is now in [`firmware/chips/`](../../../firmware/chips). Its runs, 20:36 to 20:40:

| I²C chip | Result |
| --- | --- |
| Two programs, four lists and 10 kHz ([`pair-1.log`](pair-1.log)) | as Icarus runs the source; 2,000 transfers right, and 500 each at 14, 17 and 20 kHz |
| 2,000 blocks ([`pair-blocks.log`](pair-blocks.log)) | every checksum equal to the original's |
| 20 kHz ([`pair-20kHz.log`](pair-20kHz.log)) | 2,000 transfers right |
| 22 kHz ([`pair-22kHz.log`](pair-22kHz.log)) | 500 transfers right |
| 24 kHz ([`pair-2.log`](pair-2.log)) | too fast: transfers fail |
| One program at 14 kHz ([`one-14kHz.log`](one-14kHz.log)) | too fast: transfers fail |

The simulated bench had passed one program at 14 kHz and the pair at 24.

[`all.log`](all.log) is one more pass over everything with 200 blocks and 200 transfers a chip, and with the pair at 20
kHz, which `chipbench.py` has done since.

`pair-1`, `pair-2` and `one-17kHz` end in a `MemoryError` of the Pico's, before the next test had begun. The script now
clears its memory before each.

## Runs that do not count

[`before/`](before) has the runs in which the bench script was still wrong. The Pico held pins of one chip while the
next one drove them, so the first lists of the I²C chip gave 6,232 pin changes instead of 6,164. The I²C blocks did not
fill the chip's memory first, and their pieces were too short to hold a transfer. MicroPython's `I2C.scan()` makes a
faster clock of its own than the one asked for, and found nothing.

`run-195516` stopped because a program read back wrong at two words. That was over the bring-up's slow host link, and
400 more loads over the fast one that `chipbench.py` now uses did not repeat it. We do not know the cause. The script
reads every program back, loads it again if it differs, and says so; it did not have to in the runs above.

## To repeat it

```sh
fpga/tangprimer25k/build.sh originals
.\bench.ps1 load originals; .\bench.ps1 chips -Opts "n=2000"     # in fpga/tangprimer25k, on Windows
.\bench.ps1 load chip;      .\bench.ps1 chips -Opts "n=2000"
```

[`chips/`](chips) has the programs as the Pico loaded them, with the checksums that Icarus's outputs give for each list.
The lists and the changed originals are left out; `chip_bundles.py --bugs` makes them again. A line with a local path was
taken out of each log.
