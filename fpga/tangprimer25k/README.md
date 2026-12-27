# FPGA bench

The chip's RTL in an FPGA, with every one of its pins on a wire. A Raspberry Pi Pico W makes the clock and the reset,
holds the host port, and runs the same [bring-up script](../../docs/16-BRING-UP.md) that a Tiny Tapeout demo board
runs. Around the two stand the devices that the chip talks to: a laptop's USB and Ethernet ports, an OLED display,
another Pico's debug port and [an ESP32](../esp32/README.md).

![The FPGA bench](../../docs/img/bench-setup.jpg)

[Results](#results) · [Setting it up](#setting-it-up) · [Wiring](#wiring) · [Library and refusals](#the-library) ·
[Takeovers](#takeovers) · [Learning](#learned-on-the-bench) · [Puzzle chip](#the-puzzle-chip) · [USB](#usb-keyboard) ·
[Ethernet](#ethernet) · [SWD](#swd) · [Display and sound](#display-and-sound) · [Probing](#probing-a-device) ·
[Held-out round](#held-out-round) · [The image](#the-image) · [Files](#files) · [Earlier versions](#earlier-versions)

## Results

26 December 2026, version 4.0. One image ran everything here, and [the record](../results/2026-12-26-bench/RUNLOG.md)
has the logs, with the attempts that failed. The [ESP32's results](../esp32/README.md#result-26-december-2026) are on
its own page.

| Bench | Result | Control, which has to fail |
| --- | --- | --- |
| [Library](#the-library) | 107 of 107 programs match the simulator, 84 by their digest on the board and 23 by replay. No measured lead below its certificate | |
| [Refusals](#the-chip-refuses) | A late event and a pin that is not the program's, refused at the predicted instruction and tick. Neither edge on a pin | |
| [Takeovers](#takeovers) | 12,000 recordings of two pins, tick by tick, equal to an undisturbed run | The same stops without an understudy, 40 of 40 seen |
| [UART through takeovers](#takeovers) | 3,662,189 bytes in ten minutes and 5,911 takeovers, none wrong, missing or repeated | |
| [Learning](#learned-on-the-bench) | 8 of 8 frames received, and the learned transmitter's word read back | |
| [Puzzle chip](#the-puzzle-chip) | 226 of 226 sequences | The other build's reply, 84 of 84 |
| [USB, low speed](#usb-keyboard) | 12 of 12 lines typed exactly, six of them through 844 takeovers | |
| [USB, full speed](#full-speed) | Enumerated in 11 of 11 runs and typed exactly in 7. In the other four the bench's window had no focus, and the bench types nothing without it | |
| [Ethernet](#ethernet) | 60 of 60 frames sent, 31 of 31 received, 48 of 50 pings and 34 of 35 UDP datagrams answered | |
| [SWD](#swd) | Both cores of an RP2040, and 15 accesses read off the wire by sigrok | A port that does not exist; a recording with one pulse inverted |
| [Pong and DOOM](#display-and-sound) | 380 steps of play; 766 pictures and 170,255 sound words, none lost | |
| [Probing](#probing-a-device) | The limits of a known target, of an SSD1306 and of the chip's emulator of it | An address nobody has; a limit moved by 10 ticks |
| [Held-out round](#held-out-round) | 7 of 7 captured programs | Each capture with one pulse inverted |
| [Contracts](../../docs/28-CONTRACTS.md#on-the-fpga-bench) | Compiled I²C controller and SPI target, a program replaced four times beside a running one, admission by certificate | [As described there](../../docs/28-CONTRACTS.md#on-the-fpga-bench) |
| [Logic-analyser bridge](../../docs/17-INSTRUMENT.md#live-in-pulseview) | 2,000 samples through PulseView's driver, every interval exact | |

Five library programs have been corrected since that day, and so has the bus monitor with its program `i2c_timing`
([write-up, section 7](../../docs/00-WRITEUP.md#7-on-the-bench)).

**What an FPGA cannot show.** Its netlist comes from another synthesis tool, it has flip-flops where the chip has
gated clocks and latches, and block RAM where the chip has SRAM macros. Those rest on the [gate-level tests and the
equivalence proofs](../../docs/04-VERIFICATION.md). Levels, slew rates and thresholds are the FPGA's and not the
chip's, and no bench here measured them.

## Setting it up

| Part | |
| --- | --- |
| Chip | Sipeed Tang Primer 25K Dock (GW5A-LV25MG121NC1/I0), loaded through its own USB debugger |
| Host | Raspberry Pi Pico W with MicroPython 1.24.1 |
| Second Pico | Only as an [outside recorder](https://github.com/gusmanb/logicanalyzer) and as the target of SWD |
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

Without `bench.ps1`, copy the files that it lists under `Deploy-Files`, load a bitstream with `openFPGALoader -b
tangprimer25k build/chip/chip.fs`, and on the Pico run `import pinid; pinid.run()` or `import barepico, bringup;
bringup.run(io=barepico.open_io(), keep_going=True)`. [`barepico.py`](barepico.py) stands in for the demo board's
firmware.

- **A load can report DONE and not run.** On 23 December this happened in 2 of 15 loads: every output read 0. With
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
[`pairbench.py`](../results/2026-12-26-bench/pairbench.py) records 262,144 consecutive ticks of a program with an
[understudy](../../docs/32-UNDERSTUDY.md), and in the middle of the recording stops the copy that drives, makes it
fault, or swaps the two. The recording has to equal that of an undisturbed run in every sample.

| Program | Stopped | Crashed | Swapped | Stopped without an understudy |
| --- | ---: | ---: | ---: | ---: |
| Edges of its own | 2,000 equal | 2,000 equal | 2,000 equal | 20 of 20 differ |
| Packets from the line unit | 2,000 equal | 2,000 equal | 2,000 equal | 20 of 20 differ |

A third program sends a UART stream without a pause at 115,200 baud. In ten minutes the bench stopped the driving copy
2,981 times and swapped the two 2,930 times, starting the other copy again each time, and the Pico received 3,662,189
bytes in unbroken order.

One sample a tick cannot show a glitch shorter than a tick, or a pin that is let go for one tick while its own
capacitance holds the level.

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

In six of the twelve runs the keyboard had an understudy, and the bench handed the pins over twice before every key
report ([`usbpair.py`](../results/2026-12-26-bench/usbpair.py)). Windows' device events are the same in both.

### Full speed

At 12 Mbit/s a bit is 4 ticks of 48 MHz, 144 divided by 3. [`usb_fs_line.asm`](usb_fs_line.asm) is a keyboard for this
bench and not a library program: it stops after a number of reports that the bench sets. The circuit differs in one
wire, because a full-speed device announces itself on D+: the 1.5 kΩ goes to D+ in place of D−, again on the cable's
side.

![The full-speed USB bench](../../docs/img/usb-fs-bench.jpg)

The seven lines, the longest of 108 characters in 218 reports, arrived exactly, with every report acknowledged and no
fault. The scripts are in [the record](../results/2026-12-26-bench/usbfs/).

`escert` certifies this program's pins but marks its replies MAY DROP: it cannot show that each one starts in time,
and a late one would be left out. Their timing was tested instead, with the [model of a USB
host](../../sw/escmodels/usb.py) and on the wire, where they begin 5.5 to 7.0 bit times after the host's packet ([20
December](../results/2026-12-20-usb-full-speed/RUNLOG.md)). USB 2.0 (7.1.18.1) allows 7.5 at the plug for a device
with its cable wired in, as here, and 6.5 for one with a socket. `make bench-test` repeats the 96 cases of the model,
the 128 of the line and the certificate.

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
                        [100 Ω]                    ├──[1.5 kΩ ∥ 10 kΩ ∥ 10 kΩ]── J6 col 1 (3.3 V)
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
  data sheet and on this board between about 1.0 and 1.2. The divider biases the line at 1.12 V. Another board may
  need another value.
- **The pull-downs matter.** `eth_trx` lets the pair go between frames. Without them its replies do not reach the
  laptop, although `eth_tx` works on the same wires. This has failed twice, once through a resistor with a loose end.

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
and a frame that comes meanwhile is missed. The two pings and the datagram without an answer are of that kind: every
request that the chip took in was answered, and the laptop counted all 85 replies. A reply takes 139 to 293 ms, almost
all of it on that link.

When it does not work, `ethedges` helps. A good line has only runs of 50 and 100 ns, as many low as high.

| Symptom | Cause |
| --- | --- |
| No edge at all | The bias resistors swapped, or a pair without contact. Across the pair a laptop's transformer reads 7 to 11 Ω, the termination alone 100 |
| Lows too short or missing | The bias is above the pin's threshold |
| Every FCS bad | The pair is reversed |
| The chip reports replies and the laptop counts none | A pull-down without contact |
| The first frame missing | The laptop takes 5 to 9 s to bring the link up |

10BASE-T allows each station 100 ppm. Tiny Tapeout measured its demo board's clock at +92, so there Ethernet needs a
40 MHz oscillator of its own on the clock pin.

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
python swdjudge.py --la COM12 --host COM8 --tc <TerminalCapture.exe> --out <dir>
```

| Selected | What the chip read |
| --- | --- |
| Core 0 | DPIDR 0x0BC12477, DLPIDR 0x00000001, the access port's IDR 0x04770031, and the boot ROM's word at 0x10, 0x0301754D: an RP2040-B2 |
| Core 1 | The same, with DLPIDR 0x10000001 |
| A port that does not exist | No answer, as it must be |

Nothing is written to the target's memory and no core is halted. For [`swdjudge.py`](swdjudge.py) the target Pico also
runs the recorder, with its GP2 on SWCLK and GP3 on SWDIO. sigrok's `swd` decoder read the same 15 accesses from the
wire that the chip reported to its host, and another value when one pulse was inverted. It has no dormant state, so
the wake-up is judged on its clock alone.

## Display and sound

An SSD1306 display on the rows of wires 24 (SCL) and 25 (SDA), with 3.3 V from J6 column 1 and ground from J4's bottom
row, column 2. It has its own pull-ups, and no jumper moves.

- **[Pong](../../docs/21-PONG.md#playing-it)**, four programs that play the game on the chip.
- **[DOOM](../../docs/25-DOOM-CONSOLE.md)**, with the Pico running the game and the chip its picture and sound. The
  sound goes from the row of wire 28 through [a filter](../../docs/25-DOOM-CONSOLE.md#the-sound) into a headset jack.
  Load the chip first: without it the Pico reads a status of 0x00 and stops before the game starts.

## Probing a device

The chip asks an I²C target what timing it will still accept ([the idea and the results of an
SSD1306](../../docs/20-LEARN.md#asking-a-device)). It sends the target's address with one phase shortened to a chosen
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
.\bench.ps1 probe emu -Opts "f_chip=50_000_000"         # the chip probes its own emulator of it
.\bench.ps1 probe measured                              # a controller built from the limits found
```

**A target whose limit is known.** The Pico's PIO plays a target at 0x0C that acknowledges only if every SCL low phase
lasted a set time. Set to 1,200 and 600 ns, it was found at 29 and 14 ticks of 40 ns, exactly the 15 apart that the
two settings are. The bus needs the display's pull-ups for this. On the Pico's own, a line takes almost 1 µs to rise,
and the probe then rightly fails.

**The emulator.** [`escprobe.emulate`](../../sw/escprobe/emulate.py) turns the display's limits into a target that
runs on context 1 beside the probe and answers 0x3D on `uio[7]`, which a wire joins to SDA. With the rule for SCL's
high phase moved from 10 to 20 ticks the probe's answer moved by 10, and the same for data setup. Its answers lie
above the rules by a fixed amount, 13 ticks for the high phase, which begins for the emulator only when SCL has risen,
and 1 for the setup.

**From outside.** [`probewitness.py`](probewitness.py) replays a trial at its limit and one below while a second Pico
records both lines, and compares the acknowledgements on the wire with those the chip reported. They agreed in four
recordings of four. Its controls, an acknowledgement taken away and an address bit flipped, both fail.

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

## The image

`build.sh chip` builds [`escapement_board.v`](../escapement_board.v) around the chip's own sources, with flip-flops
for the gated register banks (`ESC_NO_CG`) and [block RAM](../escapement_sram_fpga.v) for the SRAMs. It refuses an
image unless it meets 50 MHz, the clock reaches every flip-flop on the global network within 0.05 ns, and the 13
falling-edge flip-flops of the half-tick sampler are timed.

| Image | LUTs | Flip-flops | Block RAM | Clock |
| --- | ---: | ---: | ---: | ---: |
| 26 December, which ran the results above | 15,084 (65%) | 5,226 | 3 | 59.2 MHz |
| The present RTL, after [the monitor's correction](../../docs/06-DECISIONS.md#the-bus-monitor) | 15,043 (65%) | 5,226 | 3 | 57.3 MHz |

The netlist of each is [proved equal to the
RTL](../../docs/04-VERIFICATION.md#the-tang-primer-fpga-synthesis-netlist).

- **The clock enters on ball L3.** nextpnr 0.11.1 cannot take the neighbouring L4 to the global clock network of this
  FPGA. With the clock there it used general wires, with a skew of 5.5 ns and 191 hold violations.
- **Expected warnings.** `rst_n` and `ui_in[3]` also sit on clock-capable balls. nextpnr first tries the clock wiring
  for them and says "Failed to route net ... using dedicated routing" where it leads to logic, and then routes them as
  any other signal.
- **Hold flags at the block RAM's address pins** come and go with the placement; both images have none. A single
  counter in front of a block RAM gets them too, so they are the tool's model of the RAM. Bring-up stage 3 tests every
  address on the board.

## Files

| | |
| --- | --- |
| Build | `build.sh`, `tangprimer25k.cst` (pins), `gw5a.lut` and `gw5a_cells.v` (the FPGA's delays, for the mapper), `clkskew.py`, `hierarchy.sh` (size by block) |
| Windows helper | `bench.ps1` |
| Bring-up | `pinid.v`, `pinid.py`, `barepico.py` |
| Refusals | `late_bundles.py`, `refuse_owner.asm`, `latebench.py` |
| Learning | `learnhost.py` (laptop), `learnbench.py` (Pico) |
| Puzzle chip | `puzzle_bundles.py`, `puzzlebench.py` |
| USB | `usbbench.py`, `usb_fs_line.asm` |
| Ethernet | `ethbench.py`, `eth_bundles.py`, `eth_rx_bench.asm` and `eth_link.asm` (receive, and link pulses beside it), `eth_edges.asm` (line check), `eth_trx.asm`, `udpecho.py`, `ethdemo.ps1` |
| SWD | `swdbench.py`, `swdjudge.py` |
| Probing | `probe_bundles.py`, `probebench.py`, `probetarget.py`, `probewitness.py`, `i2c_limit_target.asm` |
| Reference transaction | `i2c_*.py`, `replay_measured_i2c.py`, `i2c_reference.json` ([page](I2C-REFERENCE.md)) |
| Held-out round | `heldoutbench.py`, `heldoutjudge.py` |
| Records | [`results/`](results/) and [`../results/`](../results/) |

`make bench-test` runs all of these scripts against the simulated chip, with the wiring of the bare Pico and models of
the devices, and with a control for each check.

## Earlier versions

| Run | Version | |
| --- | --- | --- |
| [23 December](../results/2026-12-23-bench/RUNLOG.md) | 3.4.2 | 107 of 107 programs. The four faults that this version corrects, shown on 3.4.1 and gone here |
| [22 December](../results/2026-12-22-bench/RUNLOG.md) | 3.4.1 | 91 of 91 programs, and every bench but the logic-analyser bridge |

The runs since version 1.6, and what they taught, are in [the history](../../docs/history/BENCH.md).
