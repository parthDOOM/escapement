# The chip on an FPGA

The RTL that is hardened for the chip also runs on an FPGA board, at up to 50 MHz, with firmware driving real devices on
real pins. From 27 December 2026 to 2 January 2027 version 4 ran there on two benches:

| Bench | At the other end |
| --- | --- |
| [Tang Primer 25K](tangprimer25k/README.md) | A Pico W that loads the chip and checks it, a laptop's USB and Ethernet ports, displays and a second Pico: the whole library, 12,000 takeovers recorded tick by tick, two independently written programs as one pair, four translated chips beside their originals, [our own control link](../docs/35-PALLET.md), USB keyboards at both speeds, a web page over Ethernet, an RP2040 debugged, Pong and DOOM, and [projects](../docs/36-PROJECTS.md#on-a-board) loaded with one command |
| [ESP32](esp32/README.md) | Espressif's I²C, CAN, UART and infrared hardware, a flash chip, an EEPROM and a display; and the ESP32 as the chip's host, with the [C library](../docs/36-PROJECTS.md#from-c) |

The [records](results) have every run with its logs, and the [bench page](https://parthdoom.github.io/escapement/fpga/)
of the site draws every wire.

[What differs from the chip](#what-differs-from-the-chip) ·
[Size](#size) ·
[A ULX3S bitstream](#a-ulx3s-bitstream) ·
[Its pins](#its-pins)

## What differs from the chip

| On the chip | On the FPGA | Why the behaviour is the same |
| --- | --- | --- |
| Clock gates and latch banks ([D-29a](../docs/history/DECISIONS.md#power-and-timing-margin), [D-40](../docs/history/DECISIONS.md#version-14-the-line-unit)) | Plain flip-flops, with `ESC_NO_CG` | The proofs of the logic run on the same flip-flops, and [`esc_greg.sby`](../formal/esc_greg.sby) proves a gate equal to its enable flip-flop |
| IHP's SRAM macros: 1,024 words of program and 256 of tape | Block RAM, in [`escapement_sram_fpga.v`](escapement_sram_fpga.v) | It keeps the timing of the macros' wrapper: a read gives its word in the next cycle and holds it, a cycle that writes reads nothing, and a write wins over a read |

The RTL simulations run with models of the gates and latches. `test/line/run.py --no-cg` runs the line unit's tests on
the flip-flops too.

In simulation the FPGA build of version 4.0 passes the 11 tests of the whole chip that apply to it and the nine
firmware tests through the pins, each against the digest of the reference model. `FPGA=yes` skips one more,
`test_store_reads_only_for_the_host_while_stopped`, which watches enable pins that only the IHP macros have. To repeat
it, copy `src/`, put `escapement_sram_fpga.v` in place of `escapement_sram.v`, empty `escapement_sram_big.v`, and in
`test/` run:

```sh
export FPGA=yes COMPILE_ARGS=-DESC_NO_CG
make SRC_DIR=<the copy>
make SRC_DIR=<the copy> COCOTB_TEST_MODULES=test_firmware_pins
```

## Size

On the bench's Gowin GW5A-25 the chip takes 15,043 of 23,040 LUTs (65%), 5,226 flip-flops and three block RAMs, and
runs at 50 MHz ([how it is built](../docs/05-TOOLCHAIN.md#fpga-image)). [`estimate.sh`](estimate.sh) synthesises it for
three other families:

| Family | Logic | Flip-flops | Block RAM | Boards that fit |
| --- | ---: | ---: | --- | --- |
| Xilinx 7-series | 11,206 LUTs | 5,474 | 1 RAMB36 and 1 RAMB18 | Artix-7 35T and larger (Digilent Basys 3, Arty A7, Nexys A7, Cmod A7-35T); Spartan-7 25 (Arty S7-25) |
| Lattice ECP5 | 15,731 LUT4 (473 CCU2C counted as two each) | 5,226 | 3 DP16KD | LFE5U-25F and larger (ULX3S, OrangeCrab 25F) |
| Lattice iCE40 | 14,682 LUT4 | 5,228 | 10 RAM40 | None. The UP5K has 5,280 and the HX8K 7,680 |

These are for version 4.0 with Yosys from the OSS CAD Suite of 4 October 2026, the one in
[`versions.txt`](../scripts/versions.txt). `synth_xilinx` keeps the modules apart, so about 250 flip-flops survive there
that the other two merge or remove. In all three families the 13 falling-edge flip-flops of the half-tick pin sampler
become the family's own falling-edge cells, and the clock stays on its global network.

## A ULX3S bitstream

[`build.sh`](build.sh) takes the whole chip through Yosys and nextpnr-ecp5 for a Radiona ULX3S, with a constraint of
25 MHz on the clock, in about two minutes. The result has been built and timed, and not run on a board.

```sh
fpga/build.sh ulx3s 25k           # fpga/build/ulx3s/escapement.bit (12k, 25k, 45k or 85k)
openFPGALoader -b ulx3s fpga/build/ulx3s/escapement.bit
```

| Board | Logic | Flip-flops | Block RAM | Clock after routing |
| --- | ---: | ---: | ---: | ---: |
| Radiona ULX3S 25F (LFE5U-25F) | 15,825 of 24,288 LUT4 (65%) | 5,226 (21%) | 3 of 56 | 34.3 MHz |
| Radiona ULX3S 85F (LFE5U-85F) | 15,825 of 83,640 (18%) | 5,226 (6%) | 3 of 208 | 32.3 MHz |

That is nextpnr's estimate (0.11.1-47, with Yosys 0.69+190), without a warning, and enough for every program at 25 MHz
and for low-speed USB at 24. The design is larger than the 12,000 LUTs of the 12F. nextpnr builds for that board all the
same, because its die is a 25F.

## Its pins

[`escapement_board.v`](escapement_board.v) puts the chip's 24 Tiny Tapeout pins, its clock and its reset on the board's
headers. The host is an RP2040 or RP2350 board with the [bring-up script](../docs/16-BRING-UP.md), as on the Tiny
Tapeout demo board. It drives `clk`, `rst_n`, CS_n, SCK and MOSI, and reads MISO, IRQ and RUN. Every pin is 3.3 V, and
the two boards need a common ground.

| Signal | ULX3S header pin |
| --- | --- |
| `clk` | gp[0], which can take a clock |
| `rst_n` | gn[0] |
| `ui_in[0]` CS_n, `[1]` SCK, `[2]` MOSI | gn[1], gn[2], gn[3] |
| `uo_out[0]` MISO, `[1]` IRQ, `[2]` RUN | gp[1], gp[2], gp[3] |
| `ui_in[3]` to `[7]`, bank B in | gn[4] to gn[8] |
| `uo_out[3]` to `[7]`, bank B out | gp[4] to gp[8] |
| `uio[0]` to `[7]`, bank A, three-state as on the chip | gp[22] to gp[25], gn[22] to gn[25] |

[`ulx3s.lpf`](ulx3s.lpf) keeps off the pins that the board shares with its ESP32 (gp and gn 11 to 13) and with its ADC
(14 to 17).
