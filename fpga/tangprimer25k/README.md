# FPGA bench

The chip's RTL in an FPGA, with every one of its pins on a wire. A Raspberry Pi Pico W makes the clock and the reset,
holds the host port, and runs the same [bring-up script](../../docs/16-BRING-UP.md) that a Tiny Tapeout demo board
runs. Around the two stand the devices that the chip talks to: a laptop's USB and Ethernet ports, an OLED display,
another Pico's debug port and [an ESP32](../esp32/README.md).

![The FPGA bench](../../docs/img/bench-setup.jpg)

[Results](#results) · [Setting it up](#setting-it-up) · [Wiring](#wiring) · [Library and refusals](#the-library) ·
[Takeovers](#takeovers) · [Translated chips](#chips-from-their-verilog) · [Pallet](#pallet) ·
[Learning](#learned-on-the-bench) · [Puzzle chip](#the-puzzle-chip) · [USB](#usb-keyboard) · [Ethernet](#ethernet) ·
[SWD](#swd) · [Display and sound](#display-and-sound) · [Probing](#probing-a-device) · [Held-out
round](#held-out-round) · [Held-out round 3](#held-out-round-3) · [The image](#the-image) · [Files](#files) · [Earlier
runs](#earlier-runs)

## Results

27 December 2026 to 2 January 2027, version 4.0. The library and the recordings show that the circuit does what the
simulator predicts. The benches with a device show that hardware we did not design accepts what it does. The [ESP32's
results](../esp32/README.md#results-27-and-28-december-2026) are on its own page.

[The record](../results/2026-12-28-bench/RUNLOG.md) has the logs, with the attempts that failed. The web page and the
pings through takeovers have [a record of their own](../results/2026-12-29-webpage/RUNLOG.md), and so do the [two
programs in one pair](../results/2026-12-29-two-programs/RUNLOG.md), the [translated
chips](../results/2026-12-29-chips/RUNLOG.md), [Pallet](../results/2026-12-31-pallet/RUNLOG.md), the [debugging over
SWD](../results/2026-12-31-swd-debug/RUNLOG.md), [DOOM](../results/2026-12-31-doom/RUNLOG.md), the [probed
EEPROM](../results/2027-01-01-eeprom/RUNLOG.md#probe) and [held-out round
3](../results/2027-01-01-round3/RUNLOG.md). Two [placements of one netlist](#the-image) ran the benches.

| Bench | Result | To compare |
| --- | --- | --- |
| [Library](#the-library) | 107 of 107 programs match the simulator at 25 MHz, 84 by their digest on the board and 23 by replay, and all 107 [again at 50 MHz](#the-image). No measured lead below its certificate | |
| [Refusals](#the-chip-refuses) | A late event and a pin that is not the program's, refused at the predicted instruction and tick. Neither edge on a pin | |
| [Takeovers](#takeovers) | 12,000 recordings of two pins, tick by tick, equal to an undisturbed run | The understudy switched off: 40 of 40 stops seen |
| [UART through takeovers](#takeovers) | 3,662,605 bytes in ten minutes and 5,905 takeovers, none wrong, missing or repeated | |
| [Two programs in one pair](#two-programs) | 237,484 bytes received, none lost or wrong, through 3,490 stops, 5,731 crashes, and 1,200 stops and swaps recorded tick by tick | The second program switched off: 707 of 707 crashes lost their byte |
| [Chips from their Verilog](#chips-from-their-verilog) | Four programs equal to the original chips, whose own Verilog ran in the same FPGA, for 12 million steps each | 345 originals changed in one cell on purpose: 332 differ on the pins, 13 neither there nor in the netlist |
| [Pallet](#pallet), our own 12.5 Mbit/s link | 104,000,000 beats of 15 µs through 252,150 stops, every drive as worked out. An earlier run failed with 17 damaged frames | The second copies switched off: 40 of 40 stops ended the control |
| [Learning](#learned-on-the-bench) | 8 of 8 frames received, and the learned transmitter's word read back | |
| [Puzzle chip](#the-puzzle-chip) | 226 of 226 sequences | All 84 runs whose reply depends on the image show its own answer and not the other image's |
| [USB, low speed](#usb-keyboard) | 12 of 12 lines typed exactly, seven of them through 948 takeovers | |
| [USB, full speed](#full-speed) | 10 of 10 lines typed exactly, seven of them through 1,036 takeovers | Both copies stopped on purpose after ten key reports: nothing more is typed |
| [Ethernet](#ethernet) | 200 of 200 frames sent, 69 of 69 received, 29 of 30 pings and 20 of 20 UDP datagrams answered | |
| [Ethernet through takeovers](#stopped-inside-a-frame) | 100 of 100 frames of 900 bytes and 149 of 149 replies arrived, each with a stop while it was on the wire | The understudy switched off: each of 30 stops cut its frame off |
| [A web page](#a-web-page) | Chrome loaded four pages. All 80 frames arrived whole, each with a stop inside it, and no part of a page was sent twice | The understudy switched off: 24 frames stopped, none arrived |
| [SWD](#swd) | Both cores of an RP2040 halted, stepped and stopped at a breakpoint in 12 of 12 runs, in the last 7 also reset and seen to restart, and 15 accesses read off the wire by sigrok | A port that does not exist does not answer; a recording with one pulse inverted reads differently; with the reset left out the run fails |
| [Pong and DOOM](#display-and-sound) | 381 steps of play; 3,386 pictures and 535,537 sound words in three games, none lost | |
| [Probing](#probing-a-device) | The limits of a known target, of an SSD1306, of the chip's emulator of it and of a 24C256 | An address nobody has is never acknowledged; a limit moved by 10 ticks moves the answer |
| [Held-out round](#held-out-round) | 7 of 7 captured programs | Each capture with one pulse inverted on purpose is refused |
| [Held-out round 3](#held-out-round-3) | Six protocols, the other end played live: every edge in its place, and 120 of 120 runs the same with the driving copy stopped inside an exchange | The understudy switched off: 24 of 24 stops broke the exchange. Programs broken on purpose: 10 of 10 refused |
| [Contracts](../../docs/28-CONTRACTS.md#on-the-fpga-bench) | Compiled I²C controller and SPI target, a program replaced four times beside a running one, admission by certificate | [As described there](../../docs/28-CONTRACTS.md#on-the-fpga-bench) |
| [Logic-analyser bridge](../../docs/17-INSTRUMENT.md#live-in-pulseview) | 2,000 samples through PulseView's driver, every interval exact | |

**What an FPGA cannot show.** Its netlist comes from another synthesis tool, it has flip-flops where the chip has
gated clocks and latches, and block RAM where the chip has SRAM macros. Those rest on the [gate-level tests and the
equivalence proofs](../../docs/04-VERIFICATION.md). Levels, slew rates and thresholds are the FPGA's and not the
chip's, and no bench here measured them.

## Setting it up

| Part | |
| --- | --- |
| Chip | Sipeed Tang Primer 25K Dock (GW5A-LV25MG121NC1/I0), loaded through its own USB debugger |
| Host | Raspberry Pi Pico W with MicroPython 1.24.1 |
| Second Pico | Only as an [outside recorder](https://github.com/gusmanb/logicanalyzer), as the target of SWD and as the far end of [Pallet](#pallet) |
| Tools | OSS CAD Suite (Yosys, nextpnr-himbaechel, gowin_pack, openFPGALoader), `mpremote`, Python 3 with PyYAML |

```sh
fpga/tangprimer25k/build.sh pinid       # a bitstream that checks the wiring
fpga/tangprimer25k/build.sh chip        # the chip
fpga/tangprimer25k/build.sh bundles     # the library, assembled and certified, with the model's predictions
```

On Windows [`bench.ps1`](bench.ps1) does the rest, with the FPGA tools in WSL and the Dock's USB passed to it by
usbipd-win. Run it from this folder.

### Running it

1. Wire the two boards [as below](#wiring) with both unplugged. Each then has its own USB cable to the same computer.
2. Check the wiring. The FPGA sends each signal's index on its pin and the Pico reads all of them. It names every wire
   that is swapped, open, shorted or bridged.

```powershell
.\bench.ps1 deploy        # scripts and bundles to the Pico, each checked by its SHA-256
.\bench.ps1 load pinid
.\bench.ps1 pinid         # WIRING: PASS
```

3. Load the chip and run the bring-up. Never run it while `pinid` is loaded: both drive the same pins.

```powershell
.\bench.ps1 load chip
.\bench.ps1 bringup       # stages 0 to 5
.\bench.ps1 proof         # what the 23 replay programs left, for the laptop to judge
python ..\..\sw\rp2350\replay_check.py build\proof-<time>.json build\bundles --out replay.log --proof-out proof-judged.json
```

A [project of your own](../../docs/36-PROJECTS.md#on-a-board) goes to this bench with `esc deploy`, which needs none of
these files on the Pico ([its runs](../results/2027-01-02-deploy/RUNLOG.md)).

Without `bench.ps1`, copy the files that it lists under `Deploy-Files`, load a bitstream with `openFPGALoader -b
tangprimer25k build/chip/chip.fs`, and on the Pico run `import pinid; pinid.run()` or `import barepico, bringup;
bringup.run(io=barepico.open_io(), keep_going=True)`. [`barepico.py`](barepico.py) stands in for the demo board's
firmware.

- **A load can report DONE and not run.** Every output then reads 0. With
  `rst_n` low, `uo_out` must read `11111000`, and bring-up stage 1 checks that. Loading the file again cured it.
- **The bitstream is lost with the power.** Handling the boards can be enough.
- **The Pico's flash is small.** The bundles do not fit beside the files of every bench. Clear `bundles/` or `puzzle/`
  on the Pico if a copy fails, and `deploy` or `puzzle` puts them back.
- **With two Picos plugged in**, name the host with `-Port COM8`.

## Wiring

Every signal is 3.3 V on both boards, and no power wire is used. Lay the Dock with its components up, the 40-pin
header J3 at the far edge and the three Pmod sockets towards you: J6 on the left, J5 in the middle, J4 on the right.

The sockets have no pin numbers on the board, and Sipeed's schematic numbers them differently from the Pmod standard,
so the table goes by position, looking into the openings. Column 1 is 3.3 V in both rows and stays empty, column 2 is
ground, and columns 3 to 6 are signals. **J3 pin 11 is +5 V and stays bare**; pin 12 is its only ground. J3's inner
row has the odd pins, with pin 1 at the left end.

| # | Colour | Pico pin | Signal | Dock | Hole | Ball / Sipeed pin |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | black | 8 GND | GND | J4 | top row, col 2 | GND / 3 |
| 2 | brown | 2 GP1 | ui_in[0] CS_n | J4 | top row, col 6 | G11 / 11 |
| 3 | red | 4 GP2 | ui_in[1] SCK | J4 | top row, col 5 | D11 / 9 |
| 4 | orange | 5 GP3 | ui_in[2] MOSI | J4 | top row, col 4 | B11 / 7 |
| 5 | yellow | 6 GP4 | ui_in[3] | J4 | top row, col 3 | C11 / 5 |
| 6 | green | 7 GP5 | ui_in[4] | J4 | bottom row, col 6 | G10 / 12 |
| 7 | blue | 9 GP6 | ui_in[5] | J4 | bottom row, col 5 | D10 / 10 |
| 8 | purple | 10 GP7 | ui_in[6] | J4 | bottom row, col 4 | B10 / 8 |
| 9 | grey | 11 GP8 | ui_in[7] | J4 | bottom row, col 3 | C10 / 6 |
| 10 | black | 13 GND | GND | J5 | top row, col 2 | GND / 3 |
| 11 | black | 18 GND | GND | J5 | bottom row, col 2 | GND / 4 |
| 12 | brown | 14 GP10 | uo_out[0] MISO | J5 | top row, col 6 | A11 / 11 |
| 13 | red | 15 GP11 | uo_out[1] IRQ | J5 | top row, col 5 | E11 / 9 |
| 14 | orange | 16 GP12 | uo_out[2] RUN | J5 | top row, col 4 | K11 / 7 |
| 15 | yellow | 17 GP13 | uo_out[3] | J5 | top row, col 3 | L5 / 5 |
| 16 | green | 19 GP14 | uo_out[4] | J5 | bottom row, col 6 | A10 / 12 |
| 17 | blue | 20 GP15 | uo_out[5] | J5 | bottom row, col 5 | E10 / 10 |
| 18 | purple | 21 GP16 | uo_out[6] | J5 | bottom row, col 4 | L11 / 8 |
| 19 | grey | 22 GP17 | uo_out[7] | J5 | bottom row, col 3 | K5 / 6 |
| 20 | black | 23 GND | GND | J6 | top row, col 2 | GND / 3 |
| 21 | black | 28 GND | GND | J6 | bottom row, col 2 | GND / 4 |
| 22 | brown | 12 GP9 | uio[0] | J6 | top row, col 6 | F5 / 11 |
| 23 | red | 24 GP18 | uio[1] | J6 | top row, col 5 | G7 / 9 |
| 24 | orange | 25 GP19 | uio[2] | J6 | top row, col 4 | H8 / 7 |
| 25 | yellow | 26 GP20 | uio[3] | J6 | top row, col 3 | H5 / 5 |
| 26 | green | 27 GP21 | uio[4] | J6 | bottom row, col 6 | G5 / 12 |
| 27 | blue | 29 GP22 | uio[5] | J6 | bottom row, col 5 | G8 / 10 |
| 28 | purple | 31 GP26 | uio[6] | J6 | bottom row, col 4 | H7 / 8 |
| 29 | grey | 32 GP27 | uio[7] | J6 | bottom row, col 3 | J5 / 6 |
| 30 | black | 3 GND | GND, twisted with the clock | J3 | pin 12 (outer row, col 6) | GND |
| 31 | white | 1 GP0 | clk | J3 | pin 9 (inner row, col 5) | L3 |
| 32 | grey | 34 GP28 | rst_n | J3 | pin 10 (outer row, col 5) | L4 |

The positions were checked against Sipeed's schematics (v1.0 of 2023 and v1.1 of 28 August 2025), its interactive bill
of materials and the connector table of litex-boards. The sections below name wires by the numbers in this table.
After a bench that moved some, `load pinid` and `pinid` show whether all are back.

What went wrong most often was a wire. A loose jumper on the host port looks like a lost program load, and the
readback catches it. A failure on exactly the pins that one bench uses is usually a wire left bridged or unplugged by
the bench before. The wiring check cannot see a jumper that has left its row when a bridge still feeds that row.

## The library

`.\bench.ps1 bringup` runs every program for as long as its bundle says and compares the chip with the simulator:
registers, pins, the first fault and a 32-bit digest of the whole run. [Bring-up](../../docs/16-BRING-UP.md) explains
the three kinds of comparison. Nothing is connected to the pins here, so most receivers wait. The benches below and
the ESP32 give them something to receive.

### The chip refuses

[`late_bundles.py`](late_bundles.py) builds two programs that `escert` refutes. `uart_tx_late` is the UART with a bit
of 5 ticks, whose second edge is due before the program can queue it. `refuse_owner` drives a pin that no context
owns. `.\bench.ps1 late` runs both, and while they stand refused the Pico changes its pull-ups on their pins to
pull-downs. Each pin has to read 0, or something is driving it. Nothing else may be connected to `uio[0]` and
`uio[1]`.

| Program | `escert`, before the run | The chip | Digest |
| --- | --- | --- | --- |
| `uart_tx_late` | REFUTED: past its deadline at address 8, lead −14 | Refused at address 8, tick 35 | 0x56b72a7a, the model's |
| `refuse_owner` | REFUTED: pin not owned, at address 3 | Refused at address 3, tick 15 | 0xc7b0c24e, the model's |

No pin was driven, and the chip's own [tripwires](../../docs/04-VERIFICATION.md) stayed clear.

## Takeovers

The Pico makes the chip's clock, so it can sample two pins once in every tick.
[`pairbench.py`](../results/2026-12-28-bench/pairbench.py) records 262,144 consecutive ticks of a program with an
[understudy](../../docs/32-UNDERSTUDY.md), and in the middle of the recording stops the copy that drives, makes it
fault, or swaps the two. The recording has to equal that of an undisturbed run in every sample.

| Program | Stopped | Crashed | Swapped | To compare: stopped with the understudy switched off |
| --- | ---: | ---: | ---: | ---: |
| Edges of its own | 2,000 equal | 2,000 equal | 2,000 equal | 20 of 20 differ |
| Packets from the line unit | 2,000 equal | 2,000 equal | 2,000 equal | 20 of 20 differ |

A third program sends a UART byte every 4,096 ticks at 115,200 baud. In ten minutes the bench stopped the driving copy
2,979 times and swapped the two 2,926 times, starting the other copy again each time, and the Pico received 3,662,605
bytes in unbroken order.

One sample a tick cannot show a glitch shorter than a tick, or a pin that is let go for one tick while its own
capacitance holds the level.

### Two programs

Here lead copy and understudy are [two independently written UART
transmitters](../../docs/32-UNDERSTUDY.md#two-programs), and
[`twobench.py`](../results/2026-12-29-two-programs/twobench.py) sends them random bytes at 25 MHz.

| 29 December 2026 | Done | Result |
| --- | --- | --- |
| The pin recorded on 524,288 consecutive ticks | 600 undisturbed, 600 with a stop, 600 with a swap | every edge on its tick |
| Bytes at random moments | 100,000 | all received, the difference flag clear |
| One program stopped at a random tick, then started again alone | 3,490 times in 40,002 bytes | all received |
| One program with a bug that makes it crash on some bytes | 5,731 crashes in 40,000 bytes | all received |
| To compare, the same bug with the second program switched off on purpose | 707 crashes in 5,000 bytes | 707 bytes lost |
| One bit changed in the program that drives, the pin recorded | 3,520 changes in turn | the flag up for 998, among them all 778 with a wrong pin; the pin right in the 2,522 with the flag clear |

## Chips from their Verilog

[`escrtl`](../../docs/34-CHIPS-FROM-VERILOG.md) made programs from the Verilog of four chips. `build.sh originals` puts
that Verilog, unchanged, into an image of its own, one chip at a time on the pins its program uses. The Pico plays both
the same inputs with [`chipbench.py`](chipbench.py), at 50 MHz and at the shortest step each program allows.

```powershell
.\bench.ps1 load originals; .\bench.ps1 chips -Opts "n=2000"
.\bench.ps1 load chip;      .\bench.ps1 chips -Opts "n=2000"
```

It needs no part beside the two boards. The I²C lines rise on the Pico's own pull-ups in 0.8 µs, which the script
measures first. Its I²C controller has to hold SDA for 8 µs after SCL falls, longer than MicroPython sets it to, so the
script writes the controller's register itself. [The record](../results/2026-12-29-chips/RUNLOG.md) has every part of
the run.

## Pallet

The chip is the controller of [our own control link](../../docs/35-PALLET.md), a command and an answer on one wire every
15 µs, and [`palletfar.py`](palletfar.py) on a second Pico is the far end and its motor. Beside the bring-up's wiring,
with nothing else on the row of wire 22:

- the second Pico's GP2 (pin 4) to the row of wire 22
- the second Pico's GND (pin 3) to a ground row
- 1 kΩ from the row of wire 22 to the Pico W's 3.3 V (pin 36)

<img src="../../docs/img/pallet-bench.jpg" width="440" alt="The Pallet bench">

[`palletbench.py`](palletbench.py) and [`chipbench.py`](chipbench.py) go into `/pb` on the Pico W, compiled with
`mpy-cross`, and the two files that `pallet_bundles.py` makes into `/pallet`. The second Pico, with MicroPython 1.24.1,
needs `palletfar`. [`palletrun.py`](palletrun.py) on the laptop runs both boards:

```sh
python palletrun.py all        # wire, calm, stops, alone: 6 minutes. --quick: half a minute
```

| 31 December 2026 | Beats | Result |
| --- | ---: | --- |
| Undisturbed, the motor's load changed every 1,024 beats | 4,000,000 | every drive and number as the far end worked them out |
| One of the four copies stopped at a random moment and started again within 3 ms, 252,150 times in 13 runs, 125,716 of them the copy that drove | 104,000,000 | the same, no frame damaged, no answer lost |
| The first run of that kind | 8,000,000 | right for 7,588,867 beats, then 17 damaged frames. We suspect a loose contact |
| To compare, second copies switched off | | 40 of 40 stops ended the control |

[The record](../results/2026-12-31-pallet/RUNLOG.md) has the damaged frames bit by bit.

## Learned on the bench

The chip records a transmitter it has no program for, and then speaks its protocol ([the
method](../../docs/20-LEARN.md)). The transmitter is a PT2262 remote for 433 MHz sockets, buttons A to D, from a
[recording of the real one](../../sw/tests/data/sigrok/README.md). The Pico plays it onto `uio[2]`, and the chip never
sees the file.

`.\bench.ps1 learn [REC.sr]`, with nothing else on `uio[2]` and `uio[3]`:

| Step | Where | Result |
| --- | --- | --- |
| Capture | chip | 201 records: the level at the start and the 200 edges of four frames |
| Learn | laptop | Pulse width, 25 bits, a 0 of 290 and 970 µs, a 1 of 920 and 340 µs. The capture gives the recording's four words |
| Generate | laptop | A transmitter of 24 words and a receiver of 67, both CHECKED |
| Receive | chip | Each of the four frames, played twice, reported as its own word |
| Transmit | chip | An address that the recording does not have, sent twice on `uio[3]` |
| Judge | laptop | The learned model and [rc-switch](https://github.com/sui77/rc-switch) read that word from the marks the Pico timed |

The chip starts a frame 2.6 µs after it takes the word from its mailbox, sooner than MicroPython can begin to time it.
The Pico therefore times the end of the first frame and all of the second.

## The puzzle chip

`puzzle_chip` makes the chip behave as the one of [Jane Street's reverse-engineering
puzzle](../../docs/26-PUZZLE-CHIP.md). The Pico plays the tester: it drives the puzzle's clock, reset, enable and data
on `ui_in[3]` to `ui_in[6]` and reads `uio[7:0]` and `uo_out[7]` just before every rising edge.

```powershell
python puzzle_bundles.py build\puzzle
.\bench.ps1 puzzle            # copies the files, runs the bench and judges its console again on the laptop
```

[`puzzle_bundles.py`](puzzle_bundles.py) builds two images, one for each value of the net that the puzzle's layout
leaves undriven, and 113 input sequences: the 17 of the simulator's tests and 96 near misses, touching stars, random
boards and random activity. All 226 runs gave what the model says, and in the 42 sequences whose reply depends on that
net each image showed its own text. Both contexts kept their certified lead of one tick. The Pico plays the clock at
about 2.3 kHz, so this shows what the chip answers and not [how fast](../../docs/26-PUZZLE-CHIP.md#how-fast).

## USB keyboard

[`usb_hid`](../../docs/19-LINE-UNIT.md#a-usb-keyboard) makes the chip a low-speed keyboard, and the laptop's USB port
is wired to two of its pins. The Pico gives it the keys and is not on the bus.

| From | Through | To |
| --- | --- | --- |
| USB D+ (green) | 27 Ω | J6 top row, col 6: `uio[0]` |
| USB D− (white or grey) | 27 Ω | J6 top row, col 5: `uio[1]` |
| USB D−, on the cable's side of its 27 Ω | 1.5 kΩ | the Pico's GP9, the Dock end of wire 22 |
| USB GND (black) | | the Pico's pin 38 |
| USB 5 V (red) | | nothing: taped off |

![The USB bench](../../docs/img/usb-bench.jpg)

![The USB breadboard](../../docs/img/usb-board.jpg)

The cable is an ordinary one, cut open. Take wires 22 and 23 out of the Dock first; 23 stays loose. The 1.5 kΩ is how
a low-speed device announces itself. From a fixed 3.3 V it would do so before the chip runs, and Windows gives up on a
device that does not answer, so it hangs from a Pico pin that goes high when `usb_hid` has started and low before it
stops.

```powershell
.\bench.ps1 load chip
.\bench.ps1 deploy
.\bench.ps1 usb                          # a line with a number drawn for this run
.\bench.ps1 usb "and some more text"     # letters, digits, space and . , - = ; /
```

The chip types into whichever window has the focus, and the bench opens one for it. A run passes only if that window
receives exactly the line, so a dropped, doubled or wrong key fails it. Windows lists the device as
`USB\VID_1209&PID_0001`, the pid.codes test pair, with the product string `Escapement` read from the chip.

The chip runs at 24 MHz, where a bit is 16 ticks. The Pico's system clock is set to 144 MHz, which its PLL makes
exactly, and divided by 6.

In seven of the 12 runs the keyboard had an understudy, and the bench handed the pins over twice before every key
report ([`usbpair.py`](../results/2026-12-28-bench/usb/usbpair.py)). Windows' device events are the same in both.

The same program also typed [beside an OLED
display](../esp32/README.md#a-flash-chip-a-display-and-a-keyboard-28-december-2026) that showed each character, with an
understudy for both.

### Full speed

At 12 Mbit/s a bit is 4 ticks of 48 MHz, 144 divided by 3. [`usb_fs_line.asm`](usb_fs_line.asm) is a keyboard for this
bench and not a library program: it stops after a number of reports that the bench sets. The circuit differs in one
wire, because a full-speed device announces itself on D+: the 1.5 kΩ goes to D+ in place of D−, again on the cable's
side.

![The full-speed USB bench](../../docs/img/usb-fs-bench.jpg)

| 28 December 2026 | Runs typed exactly | Key reports | Takeovers |
| --- | ---: | ---: | --- |
| With an understudy | 7 of 7 | 518 | 786 stops, 250 swaps |
| One copy | 3 of 3 | 150 | |
| To compare, both copies stopped on purpose after the tenth report | the first five letters | 10 | |

There are two takeovers a report, and where in a USB packet they fell was not recorded. The first, a swap or a stop at
random, comes while the laptop polls an empty mailbox. The second is a stop right after the report has been pushed, so
the copy left over sends it. The stopped copy starts again each time and is watched for 25 ms. Every report was
acknowledged, and Windows saw the keyboard arrive once and leave once a run. The scripts are in [the
record](../results/2026-12-28-bench/RUNLOG.md).

**The replies** start 5.8 to 6.0 bit times after the host's packet with one copy, and 5.7 to 6.3 with an understudy,
where USB 2.0 (7.1.18.1) allows 6.5 for a device with a socket. That is measured at the chip's end of the cable, on 17
and 22 replies, with the Pico's GP18 and GP19 listening to D− and D+ 72 million times a second, a sixth of a bit
apart. In the model of the bus they take 21 or 23 ticks, 22 or 24 with an understudy, at four ticks a bit.

`escert` certifies the program's pins but marks its replies MAY DROP: it cannot show that each one starts in time, and
a late one would be left out. Their timing is tested instead, on the wire and with the [model of a USB
host](../../sw/escmodels/usb.py). `make bench-test` repeats the 96 cases of the enumeration, the 128 of the line, an
understudy's takeovers at random ticks, tokens with each of the 255 other PIDs, and the certificate.

## Ethernet

The chip sends and receives 10BASE-T frames through a patch cable cut open at one end, and with
[`eth_trx.asm`](eth_trx.asm), which switches the line unit between the two directions, it answers a laptop's pings. A
Manchester half bit is 2 ticks, so the chip runs at 40 MHz, a quarter of the 160 that the Pico is set to.

| From | Through | To |
| --- | --- | --- |
| J6 top row, col 6: `uio[0]`, TD+ | 47 Ω, then 100 nF ceramic | cable green-white (T568B pin 3) |
| J6 top row, col 5: `uio[1]`, TD− | 47 Ω, then 100 nF ceramic | cable green (pin 6) |
| TD+, on the chip's side of its resistor | 1 kΩ | GND |
| TD−, on the chip's side of its resistor | 10 kΩ | GND |

```text
laptop TX+  orange-white ──┬──┤├ 100 nF ──[100 Ω]──┬── J6 top row, col 4: uio[2], RXP
                        [100 Ω]                    ├──[1.5 kΩ ∥ 10 kΩ ∥ 4.7 kΩ]── J6 col 1 (3.3 V)
laptop TX−  orange ────────┴──┤├ 100 nF ── GND     └──[1 kΩ ∥ 1.5 kΩ]── GND
```

| Transmit | Receive |
| --- | --- |
| ![The transmit bench](../../docs/img/eth-tx-bench.jpg) | ![The receive bench](../../docs/img/eth-rx-bench.jpg) |

![The Ethernet bench](../../docs/img/eth-bench-2026-12-22.jpg)

Take wires 22, 23 and 24 out of the Dock first. The circuit sends on pins 3 and 6 as a switch does, and no ground wire
goes to the cable. A network port has a transformer. Here the capacitors block the DC level and the laptop's own
transformer isolates, which is enough for a short cable to one laptop, and **never for a port that supplies power**.

- **The transmitter** gives the laptop about 1.3 to 1.5 V peak. The standard asks for 2.2 V, and for a receiver that
  accepts 585 mV.
- **The receiver has no comparator.** The FPGA pin's own threshold decides, somewhere between the 0.8 and 2.0 V of its
  data sheet. The divider biases the line at 1.2 V. With 10 kΩ in place of the 4.7, 1.13 V by calculation, 9 of 75
  frames had a bad FCS on 28 December, and 6 of 72 in a ping run; at 1.2 V none of 317 did. Another board may need
  another value.
- **The pull-downs matter.** `eth_trx` lets the pair go between frames. Without them its replies do not reach the
  laptop, although `eth_tx` works on the same wires.

```powershell
.\bench.ps1 eth -Opts "count=60"        # send 60 frames, one a second
.\ethdemo.ps1                           # send 20, with the laptop's counters and a packet capture (administrator)
.\bench.ps1 ethedges                    # the receive line: high and low times of the first frame
.\bench.ps1 ethrx -Opts "seconds=60"    # receive for a minute, each frame with its FCS
.\bench.ps1 ethping -Opts "seconds=150" # answer ARP, ping and UDP echo as 169.254.0.42
ping -n 10 169.254.0.42                 # on the laptop meanwhile
python udpecho.py 20                    # numbered datagrams of random bytes, each checked on its return
```

What counts as sent is what the laptop's port counted; the line unit reports only that a frame has left the pins. In a
capture the frames have EtherType 0x88B5 and the text `escapement eth_tx <n>`. For receiving, the laptop's own DHCP,
ARP and multicast traffic is enough.

The Pico is the network stack. It reads each frame out over a bit-banged link, which takes 0.7 s for one of 342 bytes,
and a frame that comes meanwhile is missed. The ping without an answer is of that kind. Every request that the chip
took in was answered, and the laptop counted all 52 replies. A ping's reply took 146 to 276 ms, almost all of it on
that link.

When it does not work, `ethedges` helps. A good line has only runs of 50 and 100 ns, as many low as high.

### Stopped inside a frame

`eth_tx` and `eth_trx` with an [understudy](../../docs/32-UNDERSTUDY.md), both copies running from the same page.
[`ethpair.py`](../results/2026-12-28-bench/eth/ethpair.py) pushes a frame, waits a random time and stops the copy that
drives. The other one sees the frame out and reports it. Then both start again together. Before about half of the
frames a swap makes the understudy the driver, so that both copies are the one stopped.

| Sent | Stops | At the laptop |
| --- | --- | --- |
| 100 frames of 900 bytes, 730 µs each | at 0.2 to 0.7 ms | 100, no error; 40 of them captured, every byte as sent |
| 149 replies to ARP, ping and UDP, 58 to 69 µs each | 12 to 56 µs after the first bit | 149, no error |
| To compare, 30 frames of 900 bytes with the understudy switched off | the same | none, each cut off by its stop |

With the stops in every reply the laptop had 71 of 75 pings and all 75 datagrams answered. The four are requests that
the chip did not take in, since after each reply both copies start again and the Pico is busy.

The replies are short, and an interrupt of the Pico's can hold a stop back by 0.1 ms or more. So
[`pingshot.py`](../results/2026-12-29-webpage/pingshot.py) sends the last words, waits and stops with the interrupts
off, and the RP2040's timer measures where the stop fell.

| Symptom | Cause |
| --- | --- |
| No edge at all | The bias resistors swapped, or a pair without contact. Across the pair a laptop's transformer reads 7 to 11 Ω, the termination alone 100 |
| Lows too short or missing | The bias is above the pin's threshold |
| Every FCS bad | The pair is reversed |
| The chip reports replies and the laptop counts none | A pull-down without contact |
| The first frame missing | The laptop takes 5 to 9 s to bring the link up |

10BASE-T allows each station 100 ppm. Tiny Tapeout measured its demo board's clock at +92, so there Ethernet needs a
40 MHz oscillator of its own on the clock pin.

### A web page

Chrome opens `http://169.254.0.42/`, and the page comes in 12 frames. The Pico is the web server and speaks TCP. The
chip runs `eth_trx` with an understudy, and the Pico stops the sending copy inside every frame, those of ARP and of
TCP's handshake included. To compare, the understudy is switched off and each frame of the page is stopped the first
time it is sent.

[![The page with the understudy, and with it switched off](../../docs/img/eth-page-poster.jpg)](../../docs/img/eth-page.mp4)

TCP repeats what is lost, so a loaded page does not show that every frame arrived.
[`webcheck.py`](../results/2026-12-29-webpage/webcheck.py) compares the CRC-32 of each frame the Pico sent with the
frames that Windows captured:

| | Stopped on the way | Captured, every byte as sent | Parts of the page sent twice |
| --- | ---: | ---: | ---: |
| With the understudy, four pages | 80 | 80 | 0 |
| To compare, two pages with the understudy switched off | 24 | 0 | 24 |

The [clip](../../docs/img/eth-page.mp4) starts one page of each kind together, at the speed they came. The left one is
complete after 6 s. On the right each frame of the page is lost once and sent again, which takes 22 s. In the left
page the bars show where in its frame one copy was stopped and the other went on.

```powershell
cd ..\results\2026-12-29-webpage
python webrun.py pico       # build the modules and copy them to the Pico
python webrun.py two 1      # one page with the stops, captured and judged (administrator)
python webrun.py one 3      # the same with the understudy switched off
```

## SWD

[`swd_idcode`](../../firmware/swd_idcode.asm) is a debug probe. Here it talks to a second Pico through its three-pin
debug header, at a clock of 781 kHz. The two cores of an RP2040 and a rescue port share the wires and start dormant,
so the chip first wakes them and then selects one.

| Target Pico | To |
| --- | --- |
| SWCLK | J6 bottom row, col 6: `uio[4]` |
| SWDIO | J6 bottom row, col 5: `uio[5]` |
| GND | the Pico W's pin 38 |

![The SWD bench](../../docs/img/swd-bench.jpg)

Take wires 26 and 27 out of the Dock first. The target runs from its own USB.

```powershell
.\bench.ps1 swd -Port COM8                                  # core 0
.\bench.ps1 swd -Port COM8 -Opts "targetsel=0x11002927"     # core 1
.\bench.ps1 swddebug -Port COM8                             # debugs both cores
python swdjudge.py --la COM12 --host COM8 --tc <TerminalCapture.exe> --out <dir>
```

| Selected | What the chip read |
| --- | --- |
| Core 0 | DPIDR 0x0BC12477, DLPIDR 0x00000001, the access port's IDR 0x04770031, and the boot ROM's word at 0x10, 0x0301754D: an RP2040-B2 |
| Core 1 | The same, with DLPIDR 0x10000001 |
| A port that does not exist | No answer, as it must be |

For [`swdjudge.py`](swdjudge.py) the target Pico also runs the recorder, with its GP2 on SWCLK and GP3 on SWDIO.
sigrok's `swd` decoder read the same 15 accesses from the wire that the chip reported to its host, and another value
when one pulse was inverted. It has no dormant state, so the wake-up is judged on its clock alone.

[`swddebug.py`](swddebug.py) debugs both cores, one after the other. It halts a core in whatever it is running, reads r0
to r15 and xPSR, and lets it go. Then it writes a program that counts into the core's RAM and takes it through six
steps, checking the address, the register and the counter, and on to a breakpoint after a number of rounds drawn for
the run. At the end both cores count and each is halted in turn. Its counter has to stand still while the other core's
goes on. Then both are halted, the target is asked to reset itself, and each core is read again to see whether it did.
After an error the script tries the same, over whichever core's port still answers. A core that was not reset stays
halted, because the program in it may be ours. The run passes only if the steps went right, both cores were seen to
start again and the chip was stopped. Otherwise it says what is missing, and `bench.ps1` ends with an error.

All [five runs](../results/2026-12-31-swd-debug/RUNLOG.md) of 31 December passed, with an earlier script that did not
look whether the target started again. The present one passed [all
seven](../results/2027-01-01-swd-recovery/RUNLOG.md) of 1 January, and the target's own clock, read over its USB port,
showed each restart too. With the reset left out on purpose the run failed. A lost link and a chip that does not stop
were tried on a model of the target only.

The chip runs `swd_idcode` unchanged, and the Pico W decides which registers of the target to read and write. An access
takes some 35 ms, nearly all of it in the slow bring-up link between the Pico W and the chip.

## Display and sound

An SSD1306 display on the rows of wires 24 (SCL) and 25 (SDA), with 3.3 V from J6 column 1 and ground from J4's bottom
row, column 2. It has its own pull-ups, and no jumper moves.

- **[Pong](../../docs/21-PONG.md#playing-it)**, four programs that play the game on the chip.
- **[DOOM](../../docs/25-DOOM-CONSOLE.md)**, with the Pico running the game and the chip its picture and sound. The
  sound goes from the row of wire 28 through [a filter](../../docs/25-DOOM-CONSOLE.md#the-sound) into a headset jack.
  Load the chip first: without it the Pico reads a status of 0x00 and stops before the game starts.

## Probing a device

The chip asks an I²C target what timing it will still accept ([the idea, and the results of an SSD1306 and a
24C256](../../docs/20-LEARN.md#asking-a-device)). It sends the target's address with one phase shortened to a chosen
number of ticks and looks for the acknowledgement.

| Mode | Shortened | The other phases are 232 ticks |
| --- | --- | --- |
| `low` | SCL low before each rise, 2 + *v* ticks | Only on bits whose SDA does not change, so neither setup nor hold enters |
| `high` | SCL high, 1 + *v* | SDA changes 10 ticks after each fall |
| `setup` | From SDA's change to SCL's rise, 1 + *v* | |
| `hold` | From SCL's fall to SDA's change, 1 + *v* | |

The value *v*, 0 to 127, comes with each command, so a search needs no reload. It tries each value five times. After a
bisection it walks down until a value is refused every time, and reports the lowest one accepted every time, or that
even the shortest was accepted, which is then a bound and not a measurement. Every trial is repeated with 0x55, an
address nobody has, and one acknowledgement there fails the run. Nine clocks and a stop before each trial free a
target that still holds SDA.

```powershell
.\bench.ps1 probe pio                                   # a target whose limit is known
.\bench.ps1 probe ssd1306 -Opts "f_chip=50_000_000"     # the display
.\bench.ps1 probe eeprom -Opts "f_chip=50_000_000"      # an EEPROM at 0x50; take the ESP32 off the bus first
.\bench.ps1 probe emu -Opts "f_chip=50_000_000"         # the chip probes its own emulator of it
.\bench.ps1 probe measured                              # a controller built from the limits found
```

**A target whose limit is known.** The Pico's PIO plays a target at 0x0C that acknowledges only if every SCL low phase
lasted a set time. Set to 1,200 and 600 ns, it was found at 29 and 14 ticks of 40 ns, exactly the 15 apart that the
two settings are. The bus needs the display's pull-ups for this. On the Pico's own, a line takes almost 1 µs to rise,
and the probe then rightly fails.

**The emulator.** [`escprobe.emulate`](../../sw/escprobe/emulate.py) turns the display's limits into a target that
runs on context 1 beside the probe and answers 0x3D on `uio[7]`, which a wire joins to SDA. With the rule for SCL's
high phase moved from 10 to 20 ticks the probe's answer moved by 10, and by 11 with that for data setup moved from 2 to
12. For the high phase the answers lie 12 ticks above the rules, since it begins for the emulator only when SCL has
risen; for the setup they lie at most 1 above.

**From outside.** [`probewitness.py`](probewitness.py) replays a trial at its limit and one below while a second Pico
records both lines, and compares the acknowledgements on the wire with those the chip reported. They agreed in four
recordings of four. With an acknowledgement taken away, or an address bit flipped, on purpose, the comparison fails.

### Measured controller and a target at the timing limits

`i2c_ctrl` can take its clock's phases in ticks. Here they come from the display's limits with two ticks added and
never below Fast mode's, and the certified result talks to [a target](i2c_limit_target.asm) on context 1 that is as
late as Fast mode allows. Join the top and bottom holes of J6's column 4 for SCL and of column 3 for SDA, and keep the
display for its pull-ups. The bench tests both joins first.

The controller writes a register and reads a byte after a repeated start. It read the late answer and the stretched
clock right and gave up on a clock held low, in the version written by hand as in the one [compiled from a
contract](../../docs/28-CONTRACTS.md#the-i²c-controller). `probewitness.py --measured` records the wire meanwhile. [A
separate page](I2C-REFERENCE.md) follows one such transaction tick by tick, up to the hold at which the controller
gives up.

## Held-out round

The eight protocols of the [first held-out round](../../heldout/RESULTS.md) have no device here, except that the Pico
plays an M-Bus master. A second Pico records two of the chip's pins while each program runs, and
[`heldoutjudge.py`](heldoutjudge.py) judges the recording:

- against the simulator, with the same program and host words: every edge there, within two samples and 100 ppm, and
  none more;
- against the limits of the protocol's specification;
- by sigrok, for S/PDIF, Microwire and M-Bus.

| Program | Recorded | What the recording shows |
| --- | --- | --- |
| `spdif_tx` | the line | Two pushed words as valid samples, among some 380 silent sub-frames marked invalid |
| `dht22` | DQ | The start signal, low for 1 ms, then the reply "no response" |
| `snes_pad` | latch, clock | A latch of 12 µs and 17 clocks |
| `biss_c` | MA, SL | 13 clocks at 250 kHz without an answer, then MA high |
| `ps2_host` | CLK, DATA | The request to send, 15 ms of waiting, the inhibit that ends it |
| `microwire_93c46` | CS and SK, then DI and SK | Write enable, a write and a read, as sigrok's two decoders read them |
| `mbus_slave` | both directions | 20 characters from the Pico and 28 back, each reply 22.0 bit times after its telegram, and none to another address or a bad checksum |

The eighth, `mil1553_rt`, waits for a bus controller, makes no edge and is judged by its digest in bring-up.

![The held-out bench](../../docs/img/heldout-bench-2026-12-23.jpg)

The recorder has two channels: GP2 on the row of wire 22 and GP3 on that of wire 23. For the second half of Microwire,
GP2 moves to the row of wire 24. **Each recorded line needs a pull-up of its own to 3.3 V, 1.5 to 4.7 kΩ.** The
recorder's inputs pull down as weakly as the Pico pulls up, and without the resistor a line rests near the threshold
and picks up its neighbour's edges.

```powershell
python heldoutjudge.py --la COM12 --host COM8 --tc <TerminalCapture.exe> --out <dir> --mw-half A
# move GP2 to uio[2]
python heldoutjudge.py --la COM12 --host COM8 --tc <TerminalCapture.exe> --out <dir> --only microwire_93c46 --mw-half B
```

## Held-out round 3

The six protocols of the [third round](../../heldout/round3/RESULTS.md) run here with the bring-up's wires, one
resistor of 4.7 kΩ from the row of wire 23 (`uio[1]`) to 3.3 V, and no other device. The Pico W is the other end.
[`round3bench.py`](round3bench.py) plays the exchange of a task's brief in the simulator, with the model of the other
end that the task's checker has, and sends the Pico that model's pin changes. The Pico's PIO plays them to the chip and
samples the pins, both in step with the chip's clock, which it also makes. Where the chip is the master, the model's
answers wait for the chip's own edges. The host's words come over the usual link, each after the answers that it
follows.

```sh
python round3bench.py run COM8 build/round3/run            # six programs, 27 or 28 runs each, about seven minutes
python round3bench.py judge ../results/2027-01-01-round3   # the published recordings again, without the boards
```

| Program | Pins | Chip's clock | Edges of the chip | Furthest from the simulator's |
| --- | --- | ---: | ---: | --- |
| [`adb`](../../firmware/adb.asm) | `uio[1]` | 25 MHz | 72 | 7 ticks |
| [`ds1302`](../../firmware/ds1302.asm) | `uio[3]` to `uio[5]` | 50 MHz | 99 | 9 ticks |
| [`c2`](../../firmware/c2.asm) | `uio[4]`, `uio[5]` | 25 MHz | 453 | 0 |
| [`unio`](../../firmware/unio.asm) | `uio[1]` | 25 MHz | 449 | 0.5 tick |
| [`zxtape`](../../firmware/zxtape.asm) | `uio[1]` | 25 MHz | 124 | 0.2 tick |
| [`nfca`](../../firmware/nfca.asm) | `uio[1]` | 25 MHz | 168 | 0.5 tick |

A tick is 40 ns at 25 MHz and 20 ns at 50. `adb` and `ds1302` answer edges that they wait for or poll for, so their own
edges move by a few ticks with where one falls. The four address bits in `adb`'s register 3 come from the tick counter
and differ in every run, as its brief has it.

Each program also ran with an understudy, and then 20 times more with its driving copy stopped at a moment drawn within
the exchange. All 120 runs passed both judges. The same stop without an understudy broke the exchange 24 times of 24.
To test the judges, ten programs broken on purpose ran as well, and all were refused. The
[record](../results/2027-01-01-round3/RUNLOG.md) has every recording.

## The image

`build.sh chip` builds [`escapement_board.v`](../escapement_board.v) around the chip's own sources, with flip-flops
for the gated register banks (`ESC_NO_CG`) and [block RAM](../escapement_sram_fpga.v) for the SRAMs. It refuses an
image unless nextpnr's estimate meets 50 MHz, the clock reaches every flip-flop on the global network within 0.05 ns,
and the 13 falling-edge flip-flops of the half-tick sampler are timed. The netlist takes 15,043 LUTs (65%), 5,226
flip-flops and 3 block RAMs, and is [proved equal to the
RTL](../../docs/04-VERIFICATION.md#the-tang-primer-fpga-synthesis-netlist).

**The estimate is not enough.** nextpnr places the netlist differently for every seed, and what it promises is not
what the board does. We therefore measured the placements on the board with two tests: the library's UART programs
with the ESP32 at rising clocks, and [the I²C controller compiled from a
contract](../../docs/28-CONTRACTS.md#on-the-fpga-bench), whose reply shows an input register that is not cleared in
time.

| Seed | Estimate | UART right up to | Compiled I²C controller |
| ---: | ---: | ---: | --- |
| 13, which `build.sh` uses | 53.3 MHz | 53 MHz | right up to 53 MHz |
| 15 | 54.3 MHz | 60 MHz | right up to 48 MHz, wrong at 50, 52 and 54 |
| 44 | 56.0 MHz | | wrong at 52 MHz |

Seed 13's image ran I²C at its timing limits, SPI, live reload, SWD, the held-out round, [the flash, display and
keyboard](../esp32/README.md#a-flash-chip-a-display-and-a-keyboard-28-december-2026) and everything from 29 December
on, and seed 15's everything else. The right answers on seed 15's stand, since a path that is too slow does not
produce them. A refusal could come from such a path, so [the SSD1306's limits](#probing-a-device) were
measured on both images, [with the same
result](../results/2026-12-28-flash-display/RUNLOG.md#the-displays-limits-again). Seed 13's image also ran every
library program at 50 MHz, twice the clock of the library's bench.

- **The clock enters on ball L3.** nextpnr 0.11.1 cannot take the neighbouring L4 to the global clock network of this
  FPGA. With the clock there it used general wires, with a skew of 5.5 ns and 191 hold violations.
- **Expected warnings.** `rst_n` and `ui_in[3]` also sit on clock-capable balls. nextpnr first tries the clock wiring
  for them and says "Failed to route net ... using dedicated routing" where it leads to logic, and then routes them as
  any other signal.
- **Hold flags at the block RAM's address pins** come and go with the placement. A single counter in front of a block
  RAM gets them too, so they are the tool's model of the RAM. Bring-up stage 3 tests every address on the board.

## Files

| | |
| --- | --- |
| Build | `build.sh`, `tangprimer25k.cst` (pins), `gw5a.lut` and `gw5a_cells.v` (the FPGA's delays, for the mapper), `clkskew.py`, `hierarchy.sh` (size by block) |
| Windows helper | `bench.ps1` |
| Bring-up | `pinid.v`, `pinid.py`, `barepico.py` |
| Refusals | `late_bundles.py`, `refuse_owner.asm`, `latebench.py` |
| Translated chips | `originals.v`, `chip_bundles.py`, `chipbench.py`, `chiprehearse.py` (the bench without the boards) |
| Pallet | `palletrun.py` (laptop), `palletbench.py` (Pico W), `palletfar.py` (second Pico), `pallet_bundles.py`, `palletrehearse.py` (the bench without the boards) |
| Learning | `learnhost.py` (laptop), `learnbench.py` (Pico) |
| Puzzle chip | `puzzle_bundles.py`, `puzzlebench.py` |
| USB | `usbbench.py`, `usb_fs_line.asm` |
| Ethernet | `ethbench.py`, `eth_bundles.py`, `eth_rx_bench.asm` and `eth_link.asm` (receive, and link pulses beside it), `eth_edges.asm` (line check), `eth_trx.asm`, `udpecho.py`, `ethdemo.ps1` |
| SWD | `swdbench.py`, `swddebug.py`, `swdjudge.py` |
| Probing | `probe_bundles.py`, `probebench.py`, `probetarget.py`, `probewitness.py`, `i2c_limit_target.asm` |
| Reference transaction | `i2c_*.py`, `replay_measured_i2c.py`, `i2c_reference.json` ([page](I2C-REFERENCE.md)) |
| Held-out rounds | `heldoutbench.py`, `heldoutjudge.py`; `round3bench.py` (laptop), `round3pico.py` (Pico W) |
| Records | [`results/`](results/) and [`../results/`](../results/) |

`make bench-test` runs these scripts, all but round 3's, against the simulated chip, with the wiring of the bare Pico
and models of the devices. The tests are the `test_*.py` files here, and for each check they also break something on
purpose that it has to notice.

## Earlier runs

The runs since version 1.6, and what they taught, are in [the history](../../docs/history/BENCH.md).
