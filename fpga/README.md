# FPGA build

The same RTL that is hardened for the chip, built for an FPGA so that firmware can be run against real devices on real
pins. What it did there is on the pages of the [FPGA bench](tangprimer25k/README.md) and the [ESP32
bench](esp32/README.md).

Two substitutions turn the chip's design into an FPGA design, and both keep the chip's behaviour:

- `ESC_NO_CG` builds plain flip-flops in place of the clock gates and latch banks (D-29a,
  D-40). The formal proofs of the logic see the same plain flip-flops (their `FORMAL`
  build selects them), so the FPGA runs the logic that is proved; the RTL simulations keep
  the behavioural clock gates and latches (`test/line/run.py --no-cg` runs the line unit's
  tests on this build too), and `formal/esc_greg.sby` proves a gate equal to its enable
  flip-flop.
- `escapement_sram_fpga.v` infers block RAM in place of the IHP SRAM macros (the 1,024-word
  program store and the 256-word tape), with the macro wrapper's timing contract: a read
  gives its word from the next cycle and holds it, a write cycle reads nothing, and a write
  wins over a read.

In simulation the FPGA build of version 4.0 passes all 11 chip tests that apply to it and all 9
firmware-through-the-pins tests, each against the reference model's execution digest. One more chip
test, `test_store_reads_only_for_the_host_while_stopped`, watches the enable pins of the IHP macros,
which block RAM does not have, and `FPGA=yes` skips it. To rerun: copy `src/`, replace
`escapement_sram.v` with `fpga/escapement_sram_fpga.v`, empty `escapement_sram_big.v`, and in
`test/` run

```sh
export FPGA=yes COMPILE_ARGS=-DESC_NO_CG
make SRC_DIR=<the copy>
make SRC_DIR=<the copy> COCOTB_TEST_MODULES=test_firmware_pins
```

## Size

Yosys synthesis of the whole chip, version 4.0, for three FPGA families (`fpga/estimate.sh`,
OSS CAD Suite 2026-10-04 as pinned in `scripts/versions.txt`):

| Family | Logic | Flip-flops | Block RAM | Boards that fit |
| --- | ---: | ---: | --- | --- |
| Xilinx 7-series | 11,206 LUTs | 5,474 | 1 RAMB36 and 1 RAMB18 | Artix-7 35T and larger (Digilent Basys 3, Arty A7, Nexys A7, Cmod A7-35T); Spartan-7 25 (Arty S7-25) |
| Lattice ECP5 | 15,731 LUT4 (473 CCU2C counted as two each) | 5,226 | 3 DP16KD | LFE5U-25F and larger (ULX3S, OrangeCrab 25F) |
| Lattice iCE40 | 14,682 LUT4 | 5,228 | 10 RAM40 | none: the UP5K (5,280) and HX8K (7,680) are too small |

On the bench's Gowin GW5A-25 the image takes 15,043 of 23,040 LUTs (65%), 5,226 flip-flops and
three block RAMs, and runs at 50 MHz ([how it is built](../docs/05-TOOLCHAIN.md#fpga-image)).

`synth_xilinx` keeps the module hierarchy unless told to flatten, so about 250 flip-flops that
the other two families merge or remove across module boundaries survive there. In all three the
13 falling-edge flip-flops of the half-tick pin sampler map to the family's own falling-edge
cell (`FDCE_1`, `SB_DFFNR`, an ECP5 slice with its clock inverted), so the clock stays on the
global network.

## A ULX3S bitstream

`fpga/build.sh` synthesises, places and routes the whole chip for a Radiona ULX3S with the
open-source flow (Yosys and nextpnr-ecp5), with a 25 MHz constraint on the clock:

```sh
fpga/build.sh ulx3s 25k           # fpga/build/ulx3s/escapement.bit (12k, 25k, 45k or 85k)
openFPGALoader -b ulx3s fpga/build/ulx3s/escapement.bit
```

| Board | Logic | Flip-flops | Block RAM | Clock after routing |
| --- | ---: | ---: | ---: | ---: |
| Radiona ULX3S 25F (LFE5U-25F) | 15,825 of 24,288 LUT4 (65%) | 5,226 (21%) | 3 of 56 | 34.3 MHz |
| Radiona ULX3S 85F (LFE5U-85F) | 15,825 of 83,640 (18%) | 5,226 (6%) | 3 of 208 | 32.3 MHz |

Both meet 25 MHz, and so 24 MHz for the USB firmware, with no place-and-route warnings
(OSS CAD Suite 2026-10-04: Yosys 0.69+190, nextpnr 0.11.1-47); each build takes about
two minutes. The design does not fit the 12F's rated 12k LUTs. nextpnr still builds
for it, because the 12F is a 25F die, but use a 25F or larger.

The ULX3S bitstream is built and timed, and has not been run on a board. The design ran on the Tang Primer 25K.

`escapement_board.v` puts the chip's 24 Tiny Tapeout pins, its clock and its reset on the
board's headers: `uio[7:0]` (bank A, three-state as on the chip), `uo_out[7:3]` and
`ui_in[7:3]` (bank B), and the SPI host interface on `ui_in[2:0]` and `uo_out[2:0]`. The
host is an RP2040 or RP2350 board running the bring-up script and host library
(`sw/rp2350`), as on the Tiny Tapeout demo board: it drives `clk`, `rst_n`, CS_n, SCK and
MOSI, and reads MISO, IRQ and RUN. Every pin is 3.3 V; connect the grounds.

| Signal | ULX3S header pin |
| --- | --- |
| `clk` | gp[0] (a clock-capable pin) |
| `rst_n` | gn[0] |
| `ui_in[0]` CS_n, `[1]` SCK, `[2]` MOSI | gn[1], gn[2], gn[3] |
| `uo_out[0]` MISO, `[1]` IRQ, `[2]` RUN | gp[1], gp[2], gp[3] |
| `ui_in[3]` to `[7]` (bank B in) | gn[4] to gn[8] |
| `uo_out[3]` to `[7]` (bank B out) | gp[4] to gp[8] |
| `uio[0]` to `[7]` (bank A) | gp[22] to gp[25], gn[22] to gn[25] |

`ulx3s.lpf` keeps off the ESP32's pins (gp/gn 11 to 13) and the ADC's (14 to 17).

## On hardware

[`tangprimer25k/`](tangprimer25k/README.md) is the bench: a Raspberry Pi Pico W runs the repository's bring-up script
against the chip on a Sipeed Tang Primer 25K Dock (Gowin GW5A-25). From 27 to 31 December 2026 version 4 ran all of it
([record](results/2026-12-28-bench/RUNLOG.md)): the whole library, 12,000 takeovers recorded tick by tick, two
independently written programs as one pair, four translated chips beside their originals, our own control
link, USB keyboards at both speeds, Ethernet and a web page, a debug probe, Pong and DOOM. The [ESP32 bench](esp32/README.md) puts Espressif's
I²C, CAN, UART and infrared hardware on the same wires. The [bench page](https://parthdoom.github.io/escapement/fpga/)
of the site draws every wire.
