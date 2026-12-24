# Hardware bench: Pico W + Tang Primer 25K Dock

The chip's RTL running on an FPGA, driven through its 24 Tiny Tapeout pins, its clock and its
reset by a Raspberry Pi Pico W that runs the repository's own bring-up script
(`sw/rp2350/bringup.py`). `barepico.py` stands in for the Tiny Tapeout demo board's firmware,
so the script runs unchanged.

| Part | Board |
| --- | --- |
| Host | Raspberry Pi Pico W (RP2040, MicroPython 1.24.1), soldered headers |
| Chip | Sipeed Tang Primer 25K Dock (GW5A-LV25MG121NC1/I0), loaded over its onboard USB debugger |
| Build | `fpga/escapement_board.v` with `ESC_NO_CG` and `fpga/escapement_sram_fpga.v`, as in `fpga/README.md` |

## Result, 2026-12-23 (version 3.4.2)

The bitstream of the RTL at `a36e185` ([the record](../results/2026-12-23-bench/RUNLOG.md)). The same programs
ran on it and on the version 3.4.1 release bitstream, on the same board and wires. Version 3.4.1 showed
the four faults that version 3.4.2 fixes, and version 3.4.2 none. All 107 library programs matched the model
and kept their certified leads, 84 by digest and 23 by replay. Both refusals, learning, the puzzle chip,
`load_checked`, the SUMP bridge, live reload, held-out round 1, USB at low and full speed and Ethernet passed.
Pong, DOOM, probing, measured I²C, the connector replay, SWD and the SPI targets' wire check were not run
again, because nothing version 3.4.2 changed affects them.

## Result, 2026-12-22 (version 3.4.1)

Every bench on this page, which leaves out the [logic-analyser
bridge](results/2026-11-28-sump/README.md) (run on versions 3.2 and 3.4.2), ran on the version 3.4.1
release bitstream of 18 December (RTL of `ce3139c`, `chip.fs` `1d004ab3…0e21f`), one after
another in one session, and each passed. The [record](../results/2026-12-22-bench/RUNLOG.md)
gives every command, input hash and raw output, and every failed attempt with its cause: several
benches first failed on the breadboard or in the bench's harness, and no fix touched the chip or
its programs.

| Bench | Result |
| --- | --- |
| wiring and bring-up stages 0–4 | PASS: all 26 signals; chip clock 25.0063 MHz |
| every program (stage 5) | PASS: all 91 library programs match the model and their certificates, 70 by digest on the board and 21 by replay; 74 of 96 bundles by digest with the fixtures |
| [refusal](#the-chip-refuses) | PASS: both refused at the model's pc and tick, no pin driven |
| [learning](#learned-on-the-bench) | PASS: 8 of 8 frames received; rc-switch reads the learned transmitter's word |
| [puzzle chip](#the-puzzle-chip) | PASS: 113 of 113 sequences on each image, control 42 of 42 |
| `load_checked` over the real host link | PASS: one admitted, four refused with no frame sent ([contracts](../../docs/28-CONTRACTS.md#on-the-fpga-bench)) |
| [held-out round](#held-out-round-on-the-bench-2026-11-25) | PASS: 7 of 7 captured programs, with a pull-up on each recorded line |
| OLED Pong, [DOOM](#doom-console-2026-11-23) | PASS: DOOM 65 s, 181,418 sound words and 817 frames, none dropped or lost |
| [probing](#probing-a-device) | PASS: the PIO ground truth, an SSD1306 and the chip's own emulator, with an outside recording |
| [measured I²C](#measured-controller-and-a-target-at-the-timing-limits), hand-written and compiled from the contract | PASS on the chip in all three cases; the witness could not establish one bench-target limit with the compiled controller |
| [connector replay](I2C-REFERENCE.md) | PASS: both guards hold; boundary between 4,920 and 4,997 ticks on the connector |
| [SWD](#swd-the-chip-debugs-an-rp2040-2026-11-17) | PASS: both cores; the control fails |
| live reload, SPI targets on the wire | PASS: four reloads with every I²C command served; 8 of 8 SPI READs at 8 addresses, modes 0 and 3 |
| [USB](#usb-keyboard-2026-11-22) | PASS: 6 of 6 lines at low speed, 6 of 6 at full speed |
| [Ethernet](#version-341-2026-12-22) | PASS: transmit 20 of 20; receive 32 of 32; ping 9 of 10; UDP echo 19 of 20, with a pull-down added on each transmit line |

## Earlier runs

Each run's folder has its logs, raw telemetry and the hashes of what was loaded. "Matched" means that the program's whole
state equals the model's, by the digest on the board or by [`replay_check.py`](../../docs/16-BRING-UP.md#2-build-the-bundles-on-the-pc)
afterwards.

| Run | Version | Library programs | Also | Record |
| --- | --- | --- | --- | --- |
| 18 December | 3.4.1 (`ce3139c`) | 91 of 91 matched | both refusals | [run](../results/2026-12-18-v341-regression/RUNLOG.md) |
| 13 December | 3.4.1 (`2a59ae3`) | 91 of 91 matched | OLED Pong, DOOM, measured I²C at 50 MHz | [run](../results/2026-12-13-v341-regression/RUNLOG.md) |
| 10 December | 3.4 | 91 of 91 matched | this bitstream's synthesis netlist is [proved equal to its RTL](../results/2026-12-10-spec-audit/FPGA-EQUIVALENCE.md) | [run](../results/2026-12-10-spec-audit/RUNLOG.md) |
| 4 and 6 December | 3.4 (`27b6e49`) | 91 of 91 matched | the puzzle chip, for the first time | [4](results/2026-12-04/RUNLOG.md), [6](results/2026-12-06/RUNLOG.md) |
| 3 December | 3.4 (`27b6e49`) | 90 of 90 matched | refusals, learning, Pong, DOOM | [run](results/2026-12-03/RUNLOG.md) |
| 29 November | 3.3 (`798c8b7`) | 69 of 90 matched, the other 21 without a fault | refusals, learning | [files](results/2026-11-29) |
| 26 to 28 November | 3.2 (`57db3c3`) | 69 of 90 matched, the other 21 without a fault | refusals, learning, the [logic-analyser bridge](results/2026-11-28-sump/README.md), [`westminster`](results/2026-11-28-westminster/README.md) | [files](results/2026-11-26) |
| 21 to 25 November | 3.1 | all within their certificates, 80 programs, then 89 with the held-out eight | ping, USB keyboard, DOOM, refusals, learning and the held-out round, each for the first time | [21](results/2026-11-21), [22](results/2026-11-22), [24](results/2026-11-24), [25](results/2026-11-25-heldout) |
| 19 November | 3 | 79 within their certificates | | [files](results/2026-11-19) |
| 15 to 17 November | 3 | 71 within their certificates | 10BASE-T each way, SWD | [15](results/2026-11-15), [16](results/2026-11-16), [17](results/2026-11-17) |
| 8 November | 1.6 (`d3b5dbc`) | 48 within their certificates | the first run on this bench | [files](results/2026-11-08) |

Before version 3.4, a program that neither halts nor settles into a pattern the Pico can store was compared only on its
first fault. Those programs are now bundled as `replay`: the board stops each after 1,000,000 ticks and records its state,
and the laptop runs the model to the same digest and compares the whole record.

What these runs taught, and is still true:

- **A certificate that fails can be right.** The ping program `eth_trx` ran without a fault on 19 November, but escert would
  not certify it. It had a real one: after waiting on a slow host, it counted its next deadline from before the wait.
- **The half-tick sampler needs falling-edge flip-flops.** Yosys built it from an inverter in a LUT, which took its clock off
  the global network. `build.sh` now maps it onto the FPGA's `DFFNC` cells first, and refuses a build whose clock leaves the
  global network or misses setup.
- **A loose host-link jumper looks like lost loads.** The readback check catches every one, and reseating CS_n, SCK, MOSI, MISO
  and ground cured it.
- **A failure on exactly the pins one bench uses is usually its wiring,** left bridged or unplugged from the last bench.

## What a bench run does not show

Three parts of the chip are not on the FPGA, so no bench run covers them:

- **The hardened netlist.** It comes from a different synthesis tool and cell library.
- **The clock gates and latch banks.** `ESC_NO_CG` makes them plain flip-flops.
- **The IHP SRAM macros.** Block RAM with the same timing contract replaces them.

Those stay covered by the gate-level suites, the RTL-to-netlist equivalence checks and timing
signoff.

## Files

| File | What |
| --- | --- |
| `tangprimer25k.cst` | Dock pins: the 24 Tiny Tapeout pins on the three Pmod sockets, clk and rst_n on the 40-pin header |
| `build.sh` | `pinid`, `chip` and `bundles` builds, each with a MANIFEST |
| `clkskew.py` | nextpnr post-route check: clock delay to every sink |
| `pinid.v`, `pinid.py` | wiring check: the FPGA sends each signal's index on its pin; the Pico decodes every GPIO |
| `barepico.py` | the demo board's `tt` object on plain MicroPython GPIO, for `bringup.py` |
| `ethbench.py` | 10BASE-T at 40 MHz with a laptop (Ethernet, below): `eth_tx` sending numbered frames, `eth_rx` receiving the laptop's, the receive line check, and `eth_trx` answering ARP, ping and UDP echo |
| `eth_link.asm`, `eth_rx_bench.asm` | the receive bench: `eth_rx` in context 0, link pulses from timed pin events in context 1 |
| `eth_edges.asm` | the receive line check: the capture unit on RXP, with the same link pulses |
| `eth_bundles.py` | their bundles (`build.sh bundles` runs it) |
| `usb_fs_line.asm`, `test_usbfs_line.py` | the full-speed keyboard probe that typed lines on 22 December (USB keyboard, below), and its 96 model cases, 128 line cases and certificate as tests |
| `udpecho.py` | UDP echo from the laptop while `ethbench.ping()` runs: numbered datagrams of bytes drawn for the run, each checked on its return |
| `ethdemo.ps1` | the transmit demo, end to end: the laptop's counters and a pktmon capture, PASS or FAIL |
| `test_pinid.py`, `test_barepico.py` | software tests: pinid.v simulated through pinid.py; bring-up through barepico's wiring on the simulated chip |
| `test_ethbench.py` | software test: `ethbench.py` on the simulated chip, every frame decoded from TD+ and TD- and checked with its CRC; the receive bench and the line check against a simulated link partner |
| `swdbench.py`, `test_swdbench.py` | the SWD bench (`swd_idcode` debugging a second Pico) and its test through the bare Pico against the RP2040 model |
| `swdjudge.py` | the SWD bench judged by an outside analyser and sigrok's `swd` decoder (runs on Windows; sigrok-cli in WSL) |
| `heldoutbench.py`, `heldoutjudge.py`, `test_heldoutbench.py` | the held-out round's programs on the bench (below): the Pico W's side, including an M-Bus master; the judge of the two-channel analyser's captures (Windows, with sigrok-cli in WSL); and their tests against the simulated chip and on captures made from the ISS |
| `usbbench.py`, `test_usbbench.py` | the USB keyboard bench (`usb_hid` at 24 MHz on a laptop's USB port, below) and its test through the bare Pico against the USB host model |
| `puzzle_bundles.py`, `puzzlebench.py`, `test_puzzlebench.py` | the puzzle chip's bench (The puzzle chip, below): its two images, 113 sequences and the model's expectations, built into `build/puzzle/`; the Pico plays them into the chip and judges every reading, the laptop judges them again from the model; its test on the simulated chip, with a control for each check |
| `late_bundles.py`, `refuse_owner.asm`, `latebench.py`, `test_latebench.py` | the refusal bench (The chip refuses, below): two programs escert refutes, built into `build/refused/`, run on the chip and checked against the model, with the pins and the tripwires; its test on the simulated chip |
| `learnhost.py`, `learnbench.py`, `test_learnbench.py` | the learning bench (Learned on the bench, below): the laptop's steps, the Pico's steps, and the whole loop on the simulated chip |
| `probetarget.py`, `probebench.py`, `probe_bundles.py`, `probewitness.py`, `test_probebench.py` | probing a device (Probing a device, below): the Pico's PIO ground-truth target; the Pico's side of the searches (the ground truth, the display, the chip's own emulator); the trial programs and emulator images for the Pico and the laptop's judge of a console; the outside analyser's judgement of the emulator run; the tests on the simulated chip, with a control for each check |
| `bench.ps1` | Windows helper: build, deploy, load, run (the Dock's USB goes to WSL with usbipd-win) |
| `hierarchy.sh`, `hierarchy.py` | block-level LUT, flip-flop and bus counts of the FPGA build |
| `results/`, [`../results/`](../results/) | each run's logs, telemetry, manifests and captures ([earlier runs](#earlier-runs)) |

## Running it

Tools: OSS CAD Suite (yosys, nextpnr-himbaechel, gowin_pack, openFPGALoader) and `mpremote`.
`build.sh bundles` needs a Python 3 with PyYAML (the assembler's). It takes `PYTHON`, else the first
of `python3` and the virtual environments in your home folder that has it.

    fpga/tangprimer25k/build.sh pinid && fpga/tangprimer25k/build.sh chip && fpga/tangprimer25k/build.sh bundles

1. MicroPython on the Pico W (RPI_PICO_W 1.24.1 UF2), then copy `sw/rp2350/bringup.py`,
   `sw/eschost/protocol.py`, `barepico.py`, `pinid.py`, `ethbench.py` and `build/bundles/*.json` with any `*.phases` and `*.folds` beside them (into `bundles/`)
   onto it. `bench.ps1 deploy` does this and checks every file by sha256.
2. Wire it with both boards unplugged (below). Each board has its own USB to the same computer.
3. `openFPGALoader -b tangprimer25k build/pinid/pinid.fs`, then on the Pico `import pinid; pinid.run()`.
   It must print `WIRING: PASS`; otherwise it names each wire that is swapped, open, shorted or
   bridged. The Pico drives nothing in this step.
4. `openFPGALoader -b tangprimer25k build/chip/chip.fs`. It can report `DONE` with the design not
   running: on 23 December 2 of 15 loads left every output at 0, and loading the file again cured it.
   `uo_out` must read `11111000` while `rst_n` is low, which bring-up stage 1 checks. Then
   `import barepico, bringup; bringup.run(io=barepico.open_io(), keep_going=True)`.
   Never run bring-up with pinid loaded: both drive pins.
5. Stage 5 leaves its telemetry in `proof.json` on the Pico, and with it the record of each
   program bundled as `replay` (the 23 that neither halt nor settle into a pattern the Pico
   can hold), which stage 5 prints as `rec`. Copy `proof.json` off the Pico and judge those
   on the laptop:
   `python sw/rp2350/replay_check.py proof.json build/bundles --out replay.log --proof-out proof.json`
   runs the model to the chip's digest and compares the whole record there
   ([bring-up, section 2](../../docs/16-BRING-UP.md#2-build-the-bundles-on-the-pc)).

Bitstreams load into the FPGA's SRAM: a power cycle clears them.

## Wiring

Every signal is 3.3 V on both boards and no power wire is used. Lay the Dock component side up
with the 40-pin header J3 on the far edge and the three Pmod sockets facing you: J6 on the left,
J5 in the middle, J4 on the right.

The Dock prints no pin numbers on its Pmod sockets, and Sipeed's schematic numbers them 1 to 12
with pins 1 and 2 = 3V3, 3 and 4 = GND (not the standard Pmod numbering in the `.cst` comments).
The table goes by position, looking into the openings. **Column 1 (both rows) is 3V3 and stays
empty for bring-up.** Column 2 is GND, columns 3 to 6 are signals, and bit 0 is the top row's
rightmost hole.
**J3 pin 11 is +5V** and stays bare; pin 12 is J3's only GND. J3 pin 1 is at the left end of the
inner row (the board marks 1, 2, 39 and 40); odd pins are the inner row.

| # | Suggested colour | Pico pin | Signal | Dock | Hole (facing the socket) | Ball / Sipeed pin |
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
| 30 | black | 3 GND | GND (twist with clk) | J3 | pin 12 (outer row, col 6) | GND |
| 31 | white | 1 GP0 | clk 25 MHz | J3 | pin 9 (inner row, col 5) | L3 |
| 32 | grey | 34 GP28 | rst_n | J3 | pin 10 (outer row, col 5) | L4 |

Leave open for bring-up: Pico pins 30 RUN, 33 AGND, 35 ADC_VREF, 36 3V3(OUT), 37 3V3_EN,
38 GND, 39 VSYS and 40 VBUS. Leave column 1 on all three Pmod sockets open. Use only pins
9, 10 and 12 on J3.
Pin positions were checked against Sipeed's Dock schematic (v1.0, 2023, and Rev v1.1,
2025-08-28), its interactive BOM (pad positions) and litex-boards' Dock connector table.

## Ethernet (10BASE-T), 2026-11-16

The chip sends and receives 10BASE-T Ethernet on this bench, with a laptop's Ethernet port, through resistors, capacitors and a patch cable cut open at one end. Each direction runs as its own program load: `firmware/eth_tx.asm` to send,
`firmware/eth_rx.asm` to receive. The bitstream is the version 3 build of the result above
(`build/chip`, from commit fa0491a).

| Direction | Result | Evidence |
| --- | --- | --- |
| Transmit | PASS: 20 of 20 test frames arrived intact. Windows' packet capture shows each one with its text `escapement eth_tx 1` to `20`, and the port counts no receive error. With the cable unplugged, the same run gives 0 of 20. | `ethdemo.ps1`, filmed; `results/2026-11-17/` (log and capture) |
| Receive | PASS: 20 of 20 frames the laptop sent by itself were received with a good FCS: DHCP Discover (342 bytes), ARP probes, IGMP, SSDP and IPv6 multicast, each from the laptop's own MAC address. With the laptop's Energy-Efficient Ethernet, Green Ethernet and Power Saving Mode on, 10 of 10 in 30 s. | `results/2026-11-16/eth-rx.log` |
| Receive line | clean: 50 and 100 ns runs only, as many low as high, no missed edge | `results/2026-11-16/eth-edges.txt` |

| Transmit | Receive |
| --- | --- |
| ![The transmit bench: the Pico W, the Dock, and the breadboard with the green pair to the laptop](../../docs/img/eth-tx-bench.jpg) | ![The receive bench: the same, with the orange pair's bias network added on the breadboard](../../docs/img/eth-rx-bench.jpg) |

![The breadboard with the transmit and receive networks, November 2026](../../docs/img/eth-board.jpg)

![The bench of 22 December, which answered ping and UDP echo: the cut cable, its green and orange pairs into the breadboard, the Dock and the Pico W](../../docs/img/eth-bench-2026-12-22.jpg)

**The clock.** Each Manchester half-bit is exactly 2 ticks, so the chip runs at 40 MHz for
Ethernet, not the bench's usual 25 MHz. The Pico's PWM divides its system clock by a whole
number, so `ethbench` first sets the system clock to 160 MHz, which the RP2040's PLL makes
exactly from the 12 MHz crystal, and the PWM divides it by 4 with a 50% duty. The FPGA builds pass setup timing at 51 MHz or
more in nextpnr. 10BASE-T allows each
station's bit rate to be 100 ppm off, so two stations can be 200 ppm apart; the receiver resynchronises at every cell boundary and
decodes frames from a transmitter 200 ppm off either way (`sw/tests/test_eth_rx.py`). The
transmitter's own rate is only as good as the crystal behind the chip's clock. Tiny Tapeout
measured the demo board's at +92 ppm, inside the 100 ppm with little to spare, and other boards
will differ, so on the demo board Ethernet wants a dedicated 40 MHz oscillator on the clock pin,
as their FAQ recommends.

### Transmit

A network port normally reaches the cable through a transformer, which blocks the pins' DC
level and isolates the board. This bench uses a capacitor on each line instead. The
capacitors block the DC level; the laptop's own transformer provides the isolation. That is
enough for a bench link to one laptop, but not for long cables, and never for a PoE port.

| From | Through | To |
| --- | --- | --- |
| J6 top row, col 6: uio[0], TD+ | 33 to 47 Ω, then 100 nF ceramic | cable green-white (T568B pin 3) |
| J6 top row, col 5: uio[1], TD- | 33 to 47 Ω, then 100 nF ceramic | cable green (T568B pin 6) |
| TD+, on the chip side of its resistor | 1 kΩ | GND (since 22 December; needed by `eth_trx`) |
| TD-, on the chip side of its resistor | 10 kΩ | GND (the same) |

Unplug wires 22 and 23 (the Pico's GP9 and GP18) from those two holes first, and plug them back
for bring-up. The other end of the cable goes into the laptop. No ground wire goes to the
cable. With 3.3 V outputs the laptop sees about 1.3 to 1.5 V peak, below the 2.2 V the standard
asks of a transmitter but well above the 585 mV every receiver must accept. The circuit sends
on pins 3 and 6, as a switch port does, which is where a laptop receives.

`eth_tx` sends a link pulse every 16 ms while idle. In the FPGA bench run, the laptop reported
a 10 Mb/s link from the pulses alone. `ethbench` pushes each frame into `eth_tx`'s mailbox
from a precomputed table of GPIO writes. A MicroPython viper loop writes the GPIO register
through a pointer and took 0.9 ms per 60-byte frame on the bench.
The program sends link pulses through host pauses and enforces the 96-bit
interpacket gap ([timing audit][timing-audit]).

[timing-audit]: ../../docs/04-VERIFICATION.md#the-models-against-their-specifications-timing-tables

On the bench:

- **The line unit's SEND OK does not mean the frame arrived.** It reports that the frame left
  the pins. The laptop's own counters, or a capture, are the end-to-end check, and
  `ethdemo.ps1` uses both.
- **Polarity.** TD+ goes to pin 3 and TD- to pin 6. This laptop received nothing from a
  reversed pair.
- **A twisted pair all the way.** The two wires from the Dock to the cable are twisted together,
  as the pair is inside the cable.
- **Hold the released lines.** `eth_trx` releases TD+ and TD- between frames and around its
  switch to receive. With nothing on them the lines float, and on 22 December its frames did
  not reach the laptop, while `eth_tx`'s did on the same wiring. A pull-down on each line
  (1 kΩ on TD+, 10 kΩ on TD-, the parts at hand) fixed it ([below](#version-341-2026-12-22)).

### Receive

`eth_rx` was written for a line receiver (a comparator) behind a transformer. This bench has
neither: the laptop's transmit pair reaches one FPGA pin through a coupling capacitor and a
bias network, and the pin's own input threshold acts as the comparator.

    laptop TX+  orange-white ──┬──┤├ 100 nF ──[100 Ω]──┬── J6 top col 4 (uio[2], RXP)
                            [100 Ω]                    ├──[1.5 kΩ ∥ 10 kΩ ∥ 10 kΩ]── J6 col 1 (3V3)
    laptop TX-  orange ────────┴──┤├ 100 nF ── GND     └──[1 kΩ ∥ 1.5 kΩ]── GND
    GND: J4 bottom row, col 2

Unplug wire 24 (the Pico's GP19) from J6 top col 4 first. The 100 Ω across the pair terminates
it. The divider holds the idle pin at about 1.12 V, which reads high; the laptop's signal
swings around that, and the pin's input diodes clip the bottom of the swing. J6 column 1 is the
one 3V3 hole the bench uses, for the bias resistor alone.

The bias is set by the pin, not by the standard's thresholds (the versions below). This is a
bench circuit for a short cable to one laptop. A receiver for anything else needs the
comparator and the transformer.

#### How the receive circuit got there

The pin switches somewhere between 0.8 and 2.0 V, which is all the GW5A's datasheet promises, so the bias was found by
trial, judged by the line check (below) and then by the receive count:

| Version | What the pin showed |
| --- | --- |
| 1 kΩ series, bias 2.0 V | never low: the swing did not reach the switching point |
| 100 Ω series, bias 2.0 V | frames arrived and lost sync, lows of 25 ns and highs of 75 |
| bias 1.32 V | lows of 25 to 50 ns, some missed |
| bias 0.94 V, 16 November | only 50 and 100 ns runs; 20 of 20 frames good |
| bias 1.12 V, 22 November | 25 of 25 good, where 0.94 V now gave 13 of 38 |

So this input switches between about 1.0 and 1.2 V, and the point moved between the two days on one board: another board
may need another bias. The line check shows which way to move it; the receive count shows when to stop.

`eth_rx` needs the chip's line unit, and the chip has one. So `eth_rx_bench.asm` runs `eth_rx`
in context 0 and `eth_link.asm` in context 1: link pulses made of timed pin events (`EMIT`),
16 ms apart, which keep the laptop's link up so that it sends. After each
frame, `eth_rx` arms again only once the Pico has popped the frame's words, and the Pico's link
takes about 0.7 s for a 342-byte frame. A frame that arrives meanwhile is missed, never
corrupted.

The receive bench samples RXP on both clock edges (`BOTH = 1`, `eth_rx`'s default). Its
falling-edge register is the one this FPGA build does not time (the result above). It received
every frame here. The bundle `eth_rx_bench_one` samples once a tick instead, but it was tried
only on the unfixed line.

**Link pulses need a low lead.** With link pulses made of timed pin events, the laptop's link flapped, up for about a second
and down for two. `eth_link` and `eth_trx` now drive both pins low for 100 ns before each pulse, and the link holds. The two
kinds of pulse are the same at the pins in simulation, so the difference is in the analogue circuit, which was not measured.

### What this is, and is not

The chip does the Ethernet link layer: whole frames in and out at 10 Mb/s half duplex, each
checked or sealed with its CRC-32. What the laptop sent were internet protocol packets (DHCP,
ARP, IGMP, IPv6), and they arrived byte for byte. But taking part in a network needs more:

- **A protocol stack.** Something has to answer ARP, keep an IP address, and reply to a ping.
  On this bench that would be the host's job (the Pico), as the chip hands it each frame.
- **Both directions in one load.** `eth_tx` and `eth_rx` each take the chip's one line unit for
  as long as they run. A program that sends and receives must reconfigure the unit between
  frames. 10BASE-T is half duplex, so that is allowed: `eth_trx.asm` does it, and with
  `ethbench.ping()` it answers ARP, ping and UDP echo (port 7) in simulation and on the
  bench (below).
- **A faster host link.** The bit-banged SPI drains a large frame in about 0.7 s. That is fine
  for a ping, but not for real traffic.

### Ping, 2026-11-22

`ethbench.ping()` loads `eth_trx` at 40 MHz and has the Pico
act as the protocol stack for 169.254.0.42, a link-local address beside the laptop's own. The
time of a reply, 150 to 310 ms, is almost all the host link: each request crosses the bit-banged SPI into the Pico and each
reply crosses back. The first run answered 7 of 10 pings before the link dropped (the flap above). The same load also
answers UDP echo (port 7, RFC 862), which `udpecho.py` sends from the
laptop; `test_ethbench.py` checks the path end to end on the simulated chip.

### Version 3.4.1, 2026-12-22

Every Ethernet bench ran again, last in the session of 22 December, on the version 3.4.1
release bitstream ([the record](../results/2026-12-22-bench/RUNLOG.md), item 25). The laptop's
port counters are the end-to-end evidence: the chip is the only other end of the cable.

| Bench | Result |
| --- | --- |
| Transmit, `eth_tx` | 20 of 20 frames counted by the laptop with no error, in three runs. Without the bench's 8 s settle, the first frame left before the laptop had the link up and 19 of 20 arrived. |
| Receive, `eth_rx_bench` | 32 of 32 received frames with a good FCS (mDNS, DHCP, DHCPv6, SSDP), at a bias of about 1.2 V; 27 of 29 at 1.1 V. The bench reads each frame out over the slow host link and misses those that arrive meanwhile. |
| Ping, `eth_trx` | 9 of 10 replies, 150 to 310 ms (the first waited for the ARP exchange); the laptop counted 10 unicast frames and no error |
| UDP echo, `eth_trx` | 19 of 20 datagrams echoed intact, 149 to 180 ms: the first UDP echo on the bench |
| Chip side of ping and UDP | 87 frames received, 1 with a bad FCS; 2 ARP replies, 9 echo replies, 19 UDP echoes, 30 frames sent; no tripwire |

Four faults were found in the breadboard before these passed, and none in the chip or its programs. They are worth checking
first:

1. The bias network's up and down groups swapped: RXP idles at 2.14 V and the line check sees no edge.
2. A pair that makes no contact: 100 Ω across it, the termination alone, where the laptop's transformer reads 7 to 11 Ω.
3. A reversed pair: every frame's FCS is bad, and the frames' bits read right once inverted.
4. Lines that float when `eth_trx` releases them: the chip reports its replies sent and the laptop counts none, until each TD
   line has a pull-down.

On version 3.4.2, on 23 December, transmit gave 20 of 20 and receive 25 of 25 good; ping answered 8 of 10 twice, and UDP echo
19 and 18 of 20 ([record](../results/2026-12-23-bench/RUNLOG.md)). The analogue levels at the laptop's connector were not
measured.

### The line check

`eth_edges.asm` arms the capture unit on RXP and sends link pulses. The capture fills the
tape with the edges of the first frame the laptop sends, and `ethbench.edges()` measures the
high and low runs. A clean line at 40 MHz shows only 2- and 4-tick runs (50 and 100 ns), as many
low as high. A run over 5 ticks means an edge was missed, which `eth_rx` cannot decode. The
check names the likely fix: a bias above the pin's switching point makes the lows short, and
an open coupling capacitor lets only the edges through. It times runs in whole ticks of 25 ns, so a skew of a few ns can
move every run by a tick: on 22 November it read the highs 29 to 38 ns short at a bias that then decoded 25 of 25 frames. It
finds missed edges and gives the direction to move the bias; the receive count says when to stop. The laptop takes 5
to 9 s to bring the link up, so the check waits up to 60 s for a frame.

### Commands

With `chip.fs` loaded and the files deployed:

    .\bench.ps1 eth                         # transmit: 10 frames, one a second
    .\bench.ps1 eth -Opts "count=60"        # 60 frames
    .\ethdemo.ps1                           # transmit, end to end: 20 frames, PASS or FAIL
                                            # (as administrator, with a pktmon capture)
    .\bench.ps1 ethedges                    # the receive line check
    .\bench.ps1 ethrx -Opts "seconds=60"    # receive: every frame for 60 s, with its FCS
    .\bench.ps1 ethping -Opts "seconds=150" # answer ARP, ping and UDP echo for 169.254.0.42
    ping -n 10 169.254.0.42                 # from the laptop, while ethping runs
    python udpecho.py 20                    # UDP echo from the laptop, while ethping runs

For transmit, Wireshark (display filter `eth.type == 0x88b5`) shows each frame. Each one is
broadcast, from 02:00:00:00:00:01, with EtherType 0x88B5 (IEEE local experimental) and the text
`escapement eth_tx <n>`. For receive, the laptop needs no setup. Once the link is up it sends
its own traffic: DHCP, ARP, multicast.

## SWD: the chip debugs an RP2040, 2026-11-17

`swd_idcode.asm` is an Arm Serial Wire Debug host in firmware. Here it talks to a second
Raspberry Pi Pico through that Pico's 3-pin debug header, as a debug probe would. The bench
Pico W only pushes host commands to the chip's mailbox and reads the replies; every SWCLK and
SWDIO edge comes from the chip, at 25 MHz with SWCLK at 781 kHz.

The RP2040's debug port is multi-drop (SWD protocol version 2): core 0, core 1 and a rescue
port share the two wires, they start dormant, and a probe must wake them and select one
before any of them answers. `swd_idcode` gained that for this bench. Command bit 30 sends the
SWD-to-dormant and dormant-to-SWD sequences and a line reset, and a DP write to 0xC is sent
as TARGETSEL, which no target acknowledges. The sequences are the ones OpenOCD sends.

| Run | What the chip read | Result |
| --- | --- | --- |
| Core 0 (TARGETSEL 0x01002927) | DPIDR 0x0BC12477; DLPIDR 0x00000001 (protocol version 2, instance 0); AHB-AP IDR 0x04770031; the boot ROM word at 0x10, 0x0301754D (`Mu`, 0x01, ROM version 3: RP2040-B2) | PASS |
| Core 1 (TARGETSEL 0x11002927) | The same, with DLPIDR 0x10000001: instance 1, so the chip selects between the ports | PASS |
| Control: TARGETSEL naming instance 2, which does not exist | No port answers the DPIDR read (ACK 111, the pull-up) | fails, as it must |

Log: `results/2026-11-17/swd.log`. Nothing is written to the target and no core is halted:
the session reads the debug port, powers up the debug domain, and reads one ROM word through
the AP.

**Judged from outside.** `swdjudge.py` runs the same session one step at a time while a
second recorder takes down SWCLK and SWDIO: the target Pico itself, running gusmanb's
LogicAnalyzer firmware (v6.0, 25 MS/s) beside its debug port, driven by that project's
command-line client. sigrok's `swd` decoder then reads each step from the recording. In every
step after the wake-up (15 of 16), the decoder took off the wire exactly the data the chip
reported to its host (DPIDR 0x0BC12477 through the ROM word) or the data the host asked it to
write, each with ACK OK. Every SWCLK high and low phase measured 640 ns, which is H = 16 ticks
at 25 MHz, to within the 40 ns sample. The control fails as it must: the DPIDR recording with
one SWDIO pulse inverted no longer decodes to the chip's value. The wake-up step is judged on
its clock only, because sigrok's decoder (0.7.2) has no dormant state or TARGETSEL; the next
step shows its effect. Log and recordings (VCD): `results/2026-11-17/swd-judge/`.

    python fpga\tangprimer25k\swdjudge.py --la COM12 --host COM8 --tc <TerminalCapture.exe> --out <dir>

The analyser's GP2 (pin 4, capture channel 0) shares a breadboard row with SWCLK.
GP3 (pin 5, capture channel 1) shares one with SWDIO. The target's debug GND provides
the common ground.

![The SWD bench: the Dock and the bench Pico W (right), the target Pico (left), and the breadboard where SWCLK and SWDIO reach both its debug header and the GPIOs it samples them on](../../docs/img/swd-bench.jpg)

In simulation the same host routine runs against a model of the RP2040's three ports on one
bus (`sw/escmodels/swd.py`, `test_swdbench.py`), and `sw/tests/test_firmware.py` checks the
firmware alone: each port selected in turn, and no answer without the wake or with a
TARGETSEL that names none.

**Wiring.** Unplug the Pico W's wires 26 (GP21) and 27 (GP22) at the Dock, then:

| Target Pico debug pin | To |
| --- | --- |
| SWCLK | J6 bottom row, col 6 (uio[4]) |
| SWDIO | J6 bottom row, col 5 (uio[5]) |
| GND | the Pico W's pin 38 (GND) |

The target is powered from its own USB. If it runs MicroPython too, two Picos answer to
`mpremote`, and `bench.ps1` then needs `-Port` for the bench host:

    .\bench.ps1 load chip
    .\bench.ps1 swd -Port COM8
    .\bench.ps1 swd -Port COM8 -Opts "targetsel=0x11002927"     # core 1

Afterwards plug wires 26 and 27 back in; `.\bench.ps1 pinid` (with `pinid.fs` loaded) then
finds all 26 wires again.

**On version 3.4.1, 22 December.** The release bitstream ran the same session with the same values, and the outside decoder
agreed ([record](../results/2026-12-22-bench/RUNLOG.md), item 18). The first attempt read no answer: SWCLK and SWDIO were
crossed at the breadboard.

## USB keyboard, 2026-11-22

`firmware/usb_hid.asm` makes the chip a USB 1.1 low-speed keyboard (1.5 Mb/s). On this bench
the chip's two data pins go to a laptop's USB port through two resistors, Windows enumerates
the chip as a keyboard, and the chip types a line of text into a window. The chip has no USB
hardware. Its line unit does the bit work (NRZI coding, bit stuffing, the CRCs, SYNC and the
end-of-packet), and the firmware does everything above it: the enumeration requests, the
descriptors, the address change and the key reports ([19-LINE-UNIT](../../docs/19-LINE-UNIT.md#a-usb-keyboard)).
Every reply leaves the pins exactly 75 ticks after the end of the computer's packet, and
`escert` proves it on time on every path through the program where the computer keeps to USB's
timing. The bench Pico W pushes the key reports
into the chip's mailbox and does nothing else on the bus.

| Run | What the chip typed | Windows | Result |
| --- | --- | --- | --- |
| 1 to 5 | `escapement usb_hid` and a six-digit number drawn on the laptop for that run: 26 characters, 52 key reports (each key pressed, then released) | a "USB Input Device", status OK, with the product string `Escapement` read from the chip | PASS, 5 of 5 |
| 6 | the same, followed by `the quick brown fox jumps over the lazy dog 0123456789. escapement types this through usb_hid on the fpga bench, 22 nov 2026`: 151 characters, 302 key reports | the same | PASS |

`bench.ps1 usb` judges each run from the laptop's side. It draws the number, opens a window to
take the line, and watches Windows' device list for the chip (`USB\VID_1209&PID_0001`) while
the Pico starts it. The run passes only if the window receives exactly the line the chip was
given, so a dropped, doubled or wrong key fails it, and so does a keyboard that never
enumerates. Windows listed the chip 7 to 9 s after the run began, a time that includes loading
the program over the bit-banged host link. Log: `results/2026-11-22/usb-keyboard.log`.

**The clock.** Low-speed USB allows 25 ns of jitter on each data edge, so `usb_hid` runs at
24 MHz, where a bit is exactly 16 ticks (D-37). The Pico's PWM divides its system clock by a
whole number, so `usbbench` first sets the system clock to 144 MHz, which the RP2040's PLL
makes exactly from its 12 MHz crystal, and divides by 6 with a 50% duty.

**The circuit.**

| From | Through | To |
| --- | --- | --- |
| USB D+ (green) | 27 Ω | J6 top row, col 6 (uio[0]) |
| USB D− (white or grey) | 27 Ω | J6 top row, col 5 (uio[1]) |
| USB D−, on the cable side of its 27 Ω | 1.5 kΩ | the Pico W's GP9 (the Dock end of wire 22) |
| USB GND (black) | | the Pico W's pin 38 (GND) |
| USB VBUS (red) | | nothing: taped off |

The cable is an ordinary USB cable cut open at its far end; its plug goes into the laptop.
Unplug wires 22 and 23 (the Pico's GP9 and GP18) from J6's col 6 and col 5 first. Wire 22 then
supplies the pull-up, and wire 23 stays loose. The 27 Ω resistors are the series resistance
a low-speed driver normally has, and both boards keep their own USB power, so the 5 V line
from the laptop is not used.

The 1.5 kΩ resistor from D− to 3.3 V is how a low-speed device tells the computer that it has
been plugged in. Tied to a fixed 3.3 V, it would announce the keyboard as soon as the Dock had
power, while the chip was still stopped, and Windows gives up on a device that does not answer
its first requests. So the pull-up hangs from a Pico pin instead. `usbbench` drives GP9 high
once `usb_hid` is running, which is the moment Windows sees the keyboard plugged in, and drives
it low again at the end, so the keyboard is unplugged cleanly before the chip stops.

![The USB bench: the laptop, the Dock and the bench Pico W, and the breadboard with the USB cable's two data lines and their resistors](../../docs/img/usb-bench.jpg)

![The USB bench close up: the cut USB cable (bottom), the breadboard with the two 27 Ω resistors and the 1.5 kΩ pull-up, and the wires to the Dock's J6 and the Pico](../../docs/img/usb-board.jpg)

In simulation `test_usbbench.py` runs the same bench path: `usbbench` on the bare Pico's wiring,
`usb_hid` on the simulated chip at 24 MHz, and the USB host model of `sw/escmodels/usb.py` on
D+ and D−, which enumerates the keyboard as Linux does and checks every packet's timing and
CRC. It also checks that a keyboard nobody polls is reported as not enumerated, and that a
system clock the PWM cannot divide to 24 MHz is refused. The firmware's own tests and the run
on a real Linux kernel are in [19-LINE-UNIT](../../docs/19-LINE-UNIT.md#on-a-real-linux-kernel).

Full
speed (12 Mb/s) needs 4 ticks a bit at 48 MHz. The line unit has a four-tick
receive for it ([line unit](../../docs/19-LINE-UNIT.md)), used in the full-speed runs below. VID:PID 1209:0001 is the pid.codes test ID, for test environments only.

**Since then.** Six of six again on version 3.4.1 ([22 December](../results/2026-12-22-bench/RUNLOG.md), item 23) and on
version 3.4.2 ([23 December](../results/2026-12-23-bench/RUNLOG.md)), each line received exactly.

### Full speed, 2026-12-20

On the v3.4.1 release build (`ce3139c`), Windows enumerated the chip as a full-speed HID
keyboard, listing `HID\VID_1209&PID_0001` as an OK HID Keyboard Device, and received an X
press and release from it. The firmware is a set of probes written for this bench, built up
from a single SETUP/ACK through descriptors and address assignment to key reports. Each image
was CHECKED and passed the USB host model of `sw/escmodels/usb.py` before it ran. The final
probe passed six consecutive runs. The [run log](../results/2026-12-20-usb-full-speed/RUNLOG.md)
has every step, the probe sources and the raw results.

The circuit is the low-speed one with the pull-up moved, since a full-speed device announces
itself on D+:

| From | Through | To |
| --- | --- | --- |
| USB D+ (green) | 27 Ω | J6 top row, col 6 (uio[0]) |
| USB D− (white or grey) | 27 Ω | J6 top row, col 5 (uio[1]) |
| USB D+, on the cable side of its 27 Ω | 1.5 kΩ | the Pico W's GP9 (the Dock end of wire 22) |
| USB GND (black) | | the Pico W's pin 38 (GND) |
| USB VBUS (red) | | nothing: taped off |

The Pico sets its system clock to 144 MHz and divides by 3 for the chip's 48 MHz. For the
report runs, wires 24 (GP19) and 23 (GP18) went to D+ and D− on the cable side of the
resistors, with J6 col 4 left empty. A passive PIO sampler on those two pins recorded the
host's tokens independently of the chip.

CHECKED covers the pins here, and not the replies. `escert` marks every one of these programs'
replies MAY DROP, which means it cannot show that a reply is always started in time; a late one
would be dropped, not sent late. The replies' timing was tested instead, with the host model and
on the wire. The sampler has them begin 5.5 to 7.0 bit times after the host's packet: the model's
slowest reply is at 6.5, and the wire adds up to half a bit. USB 2.0 (7.1.18.1) allows 7.5 at the plug
for a device whose cable is wired in, as this one's is, and 6.5 for a device with a socket. Windows
accepted every one. A library keyboard at full speed would need to answer earlier. The
run did not measure analogue edge rates or voltage levels.

    .\bench.ps1 load chip
    .\bench.ps1 deploy
    .\bench.ps1 usb                          # a line with a fresh number, PASS or FAIL
    .\bench.ps1 usb "and some more text"     # letters, digits, space and . , - = ; /

When the window titled "escapement keyboard" opens, it should have the focus: the chip types
into whichever window has it. Plug wires 22 and 23 back into J6 for bring-up.

#### A line typed at full speed, 2026-12-22

On 22 December the same build typed whole lines at full speed, judged as the low-speed bench
judges them ([record](../results/2026-12-22-bench/RUNLOG.md), item 24): five lines of 24
characters and Enter, and one of 165 characters and Enter in 332 reports in 5.79 s, each
received exactly. It passed again on version 3.4.2 on 23 December. The probe is the 20 December one with two changes: it stops
after a number of acknowledged reports the bench sets for each line, and it takes one mailbox word per report
instead of two, because waiting for the Pico's late second word made it miss Windows' polls. A run passes only if Windows
lists the keyboard as OK, the window receives exactly the line and Enter, every report is acknowledged with no fault,
and no modifier key is left held. The circuit is the one above.

The probe is a bench program here, `usb_fs_line.asm`, not a library program: it stops after a
set number of reports and was built up for this bench, so a full-speed keyboard in the
library is still to do. It assembles to the image that ran on the bench, word for word.
`test_usbfs_line.py` runs the gates above as tests (`make bench-test`): the 96 model cases,
the 128 line cases and the certificate. The runners of 22 December, for the Pico
(`usbfsline.py`) and the laptop (`run-line.py`, `line-window.ps1`), are in the
[record's `usbfs/` folder](../results/2026-12-22-bench/usbfs/).

![The full-speed USB bench on 22 December: the cut USB cable into the breadboard, the Pico W and the Dock](../../docs/img/usb-fs-bench.jpg)

## DOOM console, 2026-11-23

![DOOM on the bench: the OLED showing the game, the sound circuit above it, and the jumpers to the Dock](../../docs/img/doom-console.jpg)

The bench Pico W runs the shareware DOOM (rp2040-doom, with a backend that sends its output
to the chip) and the chip is its input/output processor: `i2c_burst` streams the frames to an
SSD1306, `pwm_audio` plays the sound into a laptop's headset jack, `i2c_timing` watches the
I2C bus, and `logic_analyzer` can record the sound pin, one program per context and page
([25-DOOM-CONSOLE](../../docs/25-DOOM-CONSOLE.md)). The Pico drives the chip's host link
from a PIO program at SCK = 3.125 MHz, the chip's 25 MHz clock divided by eight (the protocol's
limit), and the 32 jumpers of the bring-up wiring stay as they are.

| Measure | Result |
| --- | --- |
| Host link alone, the Pico at 250 MHz | 35,413 words a second pushed, 400 blocks of 256 words summed back by the chip, none lost and no host error |
| Panel | 12.4 frames a second, every I2C transaction acknowledged |
| Sound | 11,023 samples a second, set by `pwm_audio`'s timing (2,268 ticks a sample at 25 MHz); the Pico, reading the pin, sees the 88 kHz carrier, its duty moving with the sound |
| Host link, in play | 2,791 words a second; 2,488 frames and 557,287 words in a three-minute run on version 3.4, none lost or dropped (version 3.1: 2,760 a second; 2,342 frames and 523,797 words) |
| Memory | the game's zone never below 24,236 of its 54,404 bytes free, in both logged runs |

The game ran its demo loop and was played from the laptop's keyboard and mouse. Log: `results/2026-12-03/doom-console.txt`,
the Pico's status lines over the whole three-minute run.

**The circuit.** Everything taps the breadboard rows of the bring-up wiring, so no jumper
moves: the Pico leaves its own pins on those rows as inputs without pulls.

| From | Through | To |
| --- | --- | --- |
| OLED SCL | | the row of the Pico W's GP19 (wire 24, uio[2]) |
| OLED SDA | | the row of the Pico W's GP20 (wire 25, uio[3]) |
| OLED VCC | | J6 col 1 (3.3 V) |
| OLED GND | | J4 bottom row, col 2 |
| the row of the Pico W's GP26 (wire 28, uio[6]) | 1 kΩ | node A |
| node A | 33 nF (three 100 nF in series) | GND |
| node A | 10 kΩ | node M |
| node M | 1.5 kΩ | GND |
| node M | | the headset plug's sleeve (the microphone contact) |
| GND, the Pico W's pin 38 | | the plug's second ring (ground); its tip and first ring are taped off |

The OLED module carries its own I2C pull-ups. The filter pole is about 5.2 kHz with the
resistor divider connected and the laptop disconnected. The loaded signal level depends
on the laptop's microphone input. Windows' "Listen to this device" plays it through the
speakers. [Filter calculation](../../docs/25-DOOM-CONSOLE.md#the-sound).

**Order.** Load the chip's bitstream into the Dock first (`.\bench.ps1 load chip`), then
start the Pico. Handling the boards can lose the bitstream, which lives in the FPGA's
configuration RAM; the Pico then reads a STATUS of 0x00 and stops before the game starts.

**On version 3.4.1, 22 December.** A 65-second scripted run on the release bitstream dropped no word and lost no frame:
181,418 sound words and 817 frames in 832 I²C bursts ([record](../results/2026-12-22-bench/RUNLOG.md), item 12).

## The puzzle chip

Firmware 91 makes the chip behave as the chip of Jane Street's 2026 ASIC reverse-engineering
puzzle ([the puzzle chip](../../docs/26-PUZZLE-CHIP.md)): a Star Battle board goes in one cell
per clock, and a 16-byte reply and a success flag come out. Stage 5 runs it like any program,
with its inputs idle, so it shows the image and the certificate, not the behaviour. Here the
Pico plays the puzzle's tester instead (`puzzlebench.py`, `.\bench.ps1 puzzle`): it drives the
puzzle chip's clock, reset, enable and data bit on bank B inputs 0 to 3 (`ui_in[3]` to
`ui_in[6]`), and reads the byte on `uio[7:0]` and success on bank B output 4 (`uo_out[7]`)
just before every rising edge.

`puzzle_bundles.py` builds two images, one for each value of the net the puzzle's layout
leaves undriven (`net_589`, which changes only the reply to a board whose stars touch), and
113 input sequences: the 17 the simulator's tests use (the solution, every reply, gaps, short
and long frames, resets mid-frame and mid-reply, random activity) and 96 more from
`test/puzzle/stimuli.py` (near misses, boards whose counts are right but whose stars touch,
random boards, raw activity). With each sequence goes what the reference model
(`sw/escmodels/starchip.py`, proved equal to the netlist recovered from the puzzle's layout)
says the chip shows before each rising edge from the second edge of the sequence. The
sequences run back to back after one START, each after two periods of reset.

| Check | 6 December 2026 |
| --- | --- |
| all compared readings match the model | 113 of 113 sequences, 18,960 stimulus periods and 18,847 compared readings per image |
| the control: on each sequence whose reply `net_589` changes, the chip shows its own image's value, not the other | 42 of 42 on each image |
| no context faulted; each context's smallest lead at or above its certificate's bound; the proof tripwires clear | leads 1 and 1 (bounds 1 and 1), tripwires clear |
| the clock as played no faster than the firmware's rating, or the run proves nothing | shortest period 439 us, low 171 us, high 264 us (rated 5.68, 1.48 and 0.40 us) |
| judged again on the laptop: `puzzle_bundles.py judge` runs the model itself from the sequences and reads the observations from the console | 226 of 226 runs equal to the model; the control in 84 of 84 |

It gave the same on version 3.4.1 on [22 December](../results/2026-12-22-bench/RUNLOG.md) and on version 3.4.2 on [23
December](../results/2026-12-23-bench/RUNLOG.md). The Pico, in
MicroPython, plays the clock at about 2.3 kHz, so this bench shows the behaviour, not the
rated speed: the firmware's rating, a period down to 5.68 us (about 176 kHz), is checked in
simulation at every alignment with its two loops, one tick past each limit failing
(`sw/tests/test_puzzle_chip.py`). The observations are printed, not stored: the Pico's flash holds the puzzle's
files only once the bundles are cleared.

    python fpga\tangprimer25k\puzzle_bundles.py fpga\tangprimer25k\build\puzzle
    .\bench.ps1 puzzle            # copies them, runs the bench, keeps its console, judges it again

## The chip refuses

Two programs ask the chip for something it must not do, to show the refusal happens on the FPGA build where the model and the certificate checker said it would, and that nothing late or unowned reaches a pin. `late_bundles.py` builds them into `build/refused/`, away from the bring-up's stage 5,
which expects every bundle it finds to pass.

| Bundle | What it asks for | escert, before the run | What the model predicts |
| --- | --- | --- | --- |
| `uart_tx_late` | `uart_tx.asm` with a bit 5 ticks long (BAUD = 5 MHz at 25 MHz): its second edge is due before it can be queued | REFUTED | ADMIT, PAST, context 0, pc 8 (first fault 0x83300008), tick 35 |
| `refuse_owner` | `refuse_owner.asm`: context 0 owns uio[0] and asks for a DRIVE on uio[1], which no context owns | REFUTED | ADMIT, OWNER, context 0, pc 3 (0x83200003), tick 15 |

`latebench.run()` (`.\bench.ps1 late`) then, for each bundle:

1. checks escert's verdict and finding, carried in the bundle;
2. loads and starts it, and compares the chip's first-fault record (READ_DBG 14), fault tick
   (15), digest (16) and every context's state and registers with the model's;
3. while the run is still on, swaps the Pico's pull-ups on the program's pins for pull-downs:
   each must read 0, so the faulted context let go of its pin and the unowned pin was never
   driven;
4. reads the proof tripwires (READ_DBG 27), which must be 0: the chip's own monitors saw no
   FIFO head past its deadline, no unowned pin driven and no faulted context driving.

Wiring: the bring-up's, with nothing but the Pico W's GPIOs on uio[0] and uio[1]; a pull-up
there would read as a driven pin.

**Result, 2026-11-24.** Both programs were refused on the FPGA build exactly where escert and
the model said, and neither reached a pin it should not have:

| Bundle | escert, before the run | The chip | Digest | Pins, pulled down during the run | Tripwires |
| --- | --- | --- | --- | --- | --- |
| `refuse_owner` | REFUTED, OWNER at pc 3 | ADMIT OWNER, context 0, pc 3, tick 15: the model's | 0xc7b0c24e, the model's | uio[1:0]: none driven | 0 |
| `uart_tx_late` | REFUTED, PAST at pc 8 (lead -14 ticks) | ADMIT PAST, context 0, pc 8, tick 35: the model's | 0x56b72a7a, the model's | uio[0]: none driven | 0 |

Log: `results/2026-11-24/late.log`. The same two programs were refused with the same cause, instruction, tick and digest on
every version since: 3.2, 3.3, 3.4, 3.4.1 and [3.4.2](../results/2026-12-23-bench/RUNLOG.md). Version 3.2
changed how a waiting context fetches (D-73), which is the path a late
event takes.

## Learned on the bench

`esclearn` learns a protocol from a recording, and `escgen` turns what it learned into a
certified transmitter and receiver. Here the recording is made by the chip itself, with its
own capture unit, of a transmitter it was never programmed for: a PT2262 433 MHz socket
remote (`sw/tests/data/sigrok/pt2262_abcd.sr`, buttons A to D, from sigrok-dumps). The Pico
plays the remote's frames onto uio[2] from a PIO program at one microsecond a cycle; the chip
never sees the file, only the pin.

`.\bench.ps1 learn [REC.sr]` runs the whole loop, the Pico's steps in `learnbench.py` and the
laptop's in `learnhost.py`:

| Step | Where | What |
| --- | --- | --- |
| source | laptop | the first frame of each distinct word in the recording, as (level, microseconds) segments: four frames of 50 segments, 40.4 ms each |
| capture | Pico + chip | `logic_analyzer` records uio[7:0] into the whole tape while the four frames play back to back; read once after STOP, so reading never stretches a gap: 201 records, the line's level at START and 200 edges |
| learn | laptop | `esclearn` on the chip's capture; the words it decodes must include the recording's four; `escgen` writes a transmitter on uio[3] and a receiver on uio[2], escert must certify both (CHECKED), and `make_bundle.py` builds them |
| receive | Pico + chip | the learned receiver hears the frames played again; every word it pushes must be its frame's word |
| transmit | Pico + chip | the learned transmitter sends 0x0A8888, an address the recording never has, twice, as a remote repeats its frames; the Pico times every mark on uio[3] |
| judge | laptop | the marks decoded with the learned model, and by rc-switch's receiver when `outside_decoders.sh` has built it; each must read the word sent (until 15 December rc-switch's reading was printed but did not decide the verdict) |

Wiring: the bring-up's, with nothing else on uio[2] (GP19) and uio[3] (GP20). The DOOM
console's OLED sits on those two rows, so its SCL and SDA come off for this run.

**Result, 2026-11-24.** The whole loop passed on the FPGA build:

| Step | Result |
| --- | --- |
| capture | 201 records: the level at START and the 200 edges of the four frames |
| learn | pulse width, 25 bits a frame, idle low; zero = 290 µs mark, 970 µs space; one = 920 µs mark, 340 µs space; 9.85 ms between frames. The capture decodes to the recording's four words |
| programs | transmitter 23 words, CHECKED with a lead of at least 9 ticks; receiver 67 words, CHECKED |
| receive | 8 of 8 frames (two rounds of four) pushed as their own word |
| transmit | 0x0A8888 sent twice; the learned model reads 0x0A8888 from the frames the Pico timed |

The chip starts a frame 64 ticks (2.6 µs) after it takes the word from its mailbox, sooner
than MicroPython returns from the push to start timing, so the Pico times only the tail of the
first frame and all of the second. Files: `results/2026-11-24/learn.log`, and in `learn/` the playback (`source.json`), the
chip's capture, the learned table, both generated programs and the timed marks.

The loop passed again on every version since, up to [3.4.2](../results/2026-12-23-bench/RUNLOG.md): 8 of 8 frames received,
and the word read back. Only the measured gap between frames moves, by a few tens of microseconds, with the Pico's playback.
Since version 3.4 the transmitter has a judge besides the learned model: rc-switch's receiver reads the word sent.

## Probing a device

This bench asks a device what timing it will accept. The chip places every edge on an exact tick,
so it can send an I2C address byte with one phase shortened to a chosen number of ticks and
see whether the target still acknowledges. A search over that number finds the shortest
phase the target takes. Done for four phases, it gives the target's acceptance window as
measured, not as its datasheet promises. The display on the OLED Pong wiring, an SSD1306
module at 0x3C, is the device asked.

The window is then turned back into a device. `escprobe.emulate` makes a chip program that
answers an address only when the measured minimums are kept, so the chip can stand in for
the part. The same probe, run against that stand-in, has to find the same window.

**The trial programs.** `sw/escprobe/i2c.py` generates one program per probed quantity:

| Mode | What is shortened | Everything else |
| --- | --- | --- |
| `low` | the SCL low phase before each rise, 2 + v ticks, only on bits whose SDA level does not change, so neither setup nor hold enters it | long |
| `high` | the SCL high phase, 1 + v ticks | long; SDA changes 10 ticks after each fall |
| `setup` | the time from SDA changing to SCL rising, 1 + v ticks | long |
| `hold` | the time from SCL falling to SDA changing, 1 + v ticks | long |

The value v (0 to 127) comes with each command from the Pico, so a search never reloads the
chip. The program adds v to its timer one bit at a time (test the bit, skip or add its
weight), which is the firmware guide's form for a computed delay. escert can then bound every
path, and all four programs are certified CHECKED with a lead of at least 28 ticks. An ADDTR
of the whole value would have no certificate. Each transaction starts with nine clocks and a
STOP, which frees a target that a refused trial left holding SDA. Then come the START, the
eight address bits with the probed timing, a ninth clock in which SDA is sampled half way
through the high phase, and a STOP. Every phase not being probed is 232 ticks long.

**The search.** `sw/escprobe/search.py` (on the Pico as `probesearch.py`) tries every value
five times. It checks that the longest value is accepted and the shortest is not, bisects
between them, and then walks down from the bisection's answer until a value is refused on
every try. The result is the lowest value accepted on every try. It is called sharp when the
value below it was refused on every try, and a fuzzy edge when some tries in between went
either way. Every trial is sent twice, once to the target and once to 0x55, an address nothing on the bus answers. A single
acknowledgement at 0x55 fails the run, because a target that acknowledges anything would
otherwise look as if it accepted every timing. Two answers are refused, not reported as
numbers. "Rejects hi" means the target refused even the longest value. "Accepts lo" means it
took the shortest value the probe can send, so the result is a bound and not a measurement.

**The ground truth.** Before the display is believed, the probe has to find a window that was
set on purpose. `probetarget.py` runs an I2C target on the Pico's PIO (block 1, state machine
4) at 0x0C. It counts every SCL low phase of the address at the Pico's system clock, and
acknowledges only if all eight lasted at least a set time. It is set to two times in turn,
and the probe's two thresholds must differ by the difference set, to within a tick. A probe
measuring itself would return the same answer for both.

| Run, 5 December 2026 | Set | Thresholds | Apart (set) | Verdict |
| --- | --- | --- | --- | --- |
| 25 MHz, the display not answering: the bus on the Pico's pull-ups alone | 1200, 600 ns | 13 ticks (sharp); the shortest the probe sends | 11 (15) | FAIL, as it should |
| the same bus | 2400, 1800 ns | 42 (sharp), 28 (one tick fuzzy) | 14 (15) | PASS |
| 25 MHz, the display answering | 1200, 600 ns | 29, 14 (both sharp) | 15 (15) | PASS |
| 50 MHz, the display answering | 1200, 600 ns | 57, 27 (both sharp) | 30 (30) | PASS |

In the first run the display was not answering, so the bus had only the Pico's weak pull-ups, on
which SCL and SDA take 930 to 980 ns to rise, and a 600 ns window lay inside the rise. Once the display answered, its
pull-ups brought the rise down to
130 ns, and the probe found the PIO's window exactly. In
none of the runs did 0x55 get an acknowledgement.

**The display.** With the ground truth passing, the probe asked the SSD1306 the same
questions, five tries a value, at both clocks:

| Quantity | 25 MHz (40 ns a tick) | 50 MHz (20 ns a tick) | Fast-mode minimum (UM10204) |
| --- | --- | --- | --- |
| SCL high | 200 ns, sharp (160 refused 5 of 5) | 200 ns, sharp (180 refused 5 of 5) | 600 ns |
| data setup | at most 40 ns (the shortest sent) | 40 ns, sharp (20 refused 5 of 5) | 100 ns |
| SCL low | at most 80 ns (the shortest sent) | at most 40 ns (the shortest sent) | 1,300 ns |
| data hold | at most 40 ns (the shortest sent) | at most 20 ns (the shortest sent) | 0 |

The part takes far less than the bus specification asks a controller to give. Two of the
four are measurements; the other two are bounds, because the part took the shortest phase
the chip can make. The numbers are the chip's: the phase as the chip released and pulled the
lines. At the display's own pins SCL rises over about 130 ns, so the high phase it sees is
shorter than 200 ns and the low phase longer, by about that much. The two clocks agree where
both measure, which is a second check that the probe measures the part: the SCL high edge
lies between 160 and 200 ns at 25 MHz and between 180 and 200 ns at 50 MHz.

The 50 MHz runs need the Pico at 100 MHz, since the chip's clock is a whole divider of the
Pico's system clock (`probebench.SYS_FOR`). The FPGA build's timing report gives 51 MHz as
its limit; the ground truth at 50 MHz, exactly 30 ticks apart, shows the build kept up.

**The display emulated.** `escprobe.emulate` reads the window from the bench's console and
writes an I2C target in which two of the chip's units do the work:

- The bus timing monitor checks the window. Each measured minimum is one of its rules,
  exact to the tick: SCL high is the rise to the fall, at least 10 ticks; data setup is an
  SDA edge to SCL's rise, at least 2. A quantity known only as a bound gets no rule, because
  nothing shorter was ever seen refused.
- The capture unit reads the bits. It records every change of SCL and SDA with its tick into
  a ring on the tape, and the program follows the records. A bit is then read from the
  record of SCL's rise however short the phases around it are. Polling the pins, which is
  done on a four-tick grid, would miss a two-tick low phase that the real part accepts.

At the eighth rise the program has the whole byte and compares it with its address. It
watches the eighth fall on the pin, reads the monitor's violation counts, and acknowledges
only if no rule was broken since the START. The program is 118 words, runs paired (a commit
every two ticks), and escert certifies it CHECKED. On the instruction-set simulator it
acknowledges 22 to 24 ticks after the eighth fall, or 64 to 68 ticks after the eighth rise when
the high phase is short and the rise's record is still being read at the fall, whichever is
later. With Fast mode's shortest high phase that is 0.68 us, inside the 0.9 us a part is
allowed. It does not see a STOP during the eighth high phase, does not answer a read, and
judges data bytes by the address byte's window, which was never measured on data.

| On the simulator (`sw/tests/test_escprobe_emulate.py`) | Result |
| --- | --- |
| the probe against the emulator of the 50 MHz window | high 10 ticks and setup 2, sharp; low and hold the shortest sent: the bench's numbers |
| the control: the window moved to low 7, high 13, setup 5, hold 4 | each found exactly |
| the control: the same program with no rules | nothing refused, so the rules do the refusing and not the reading |
| the chip's own Fast-mode controller, `i2c_ctrl` at 50 MHz, writing an address, a register and a data byte | all three acknowledged; another address none; a window needing 60 ticks of high none |

Run against `i2c_ctrl`, the emulator also measures the controller. The largest minimum it
still meets is its shortest phase on the bus: low 78 ticks, hold 20 and setup 58, which are
its documented T_LOW, T_DAT and T_LOW less T_DAT at 50 MHz, and high 58. Against the measured
display that leaves 48 ticks on the high phase and 56 on setup.

**The emulator on the bench.** With one chip, the probe and the emulator share it. Each image
holds the probe on context 0, driving SCL and SDA on uio[2] and uio[3], and the emulator on
context 1. The emulator reads both lines and owns only uio[7], which is wired to SDA, and it
answers 0x3D, since the display keeps 0x3C on the same bus. The probe runs the measured
window and, as the control, the window with one minimum moved by 10 ticks:

| Run, 5 December 2026, 50 MHz | Rule | Threshold | Apart (set) |
| --- | --- | --- | --- |
| SCL high | 10, then 20 ticks | 19 (one tick fuzzy), 29 (sharp) | 10 (10) |
| data setup | 2, then 12 ticks | 5, 16 (sharp) | 11 (10, a tick allowed) |
| SCL low, data hold | none | the shortest sent, as on the part | |

Both moved windows moved the thresholds as set, and with no rule the emulator took the
shortest phases the probe sends, as the part did. The fixed offset is reported, not judged:
9 ticks on SCL high, which is SCL's rise of 180 ns on this bus as the chip's own inputs see
it, and 3 on setup.

An outside recorder then watched the wire. A second Pico running gusmanb's LogicAnalyzer
firmware has its GP2 on SCL's row and GP3 on SDA's. `probewitness.py` replays each SCL high
run at its threshold and one value below while the analyser records, and judges each
recording:

| Witness | 25 MS/s | 50 MS/s |
| --- | --- | --- |
| the address byte on SCL's eight rises | 0x7A (0x3D, write), all 4 recordings | the same |
| the acknowledgement on the wire, against the chip's report | agrees, 4 of 4 | agrees, 4 of 4 |
| the controls: SDA held high through the ninth clock; an address bit flipped | both fail | both fail |
| SCL high on the wire at the threshold, rule 10 and rule 20 | 200 to 240 and 400 to 440 ns | 220 and 420 ns |
| the same, one value below | 200 and 400 ns | 180 to 200 and 400 ns |
| the acknowledgement after the eighth fall | 1,120 and 960 ns | 1,060 and 980 ns |

The two rules' thresholds lie 200 ns apart on the wire, the 10 ticks set, seen by an
instrument the chip does not control. At 25 MS/s a 220 ns phase falls on 200 or 240 ns
depending on where the samples land, which is why the column shows both. The high phases on
the wire are shorter than the chip's by the rise to the analyser's threshold. At 25 MS/s one tick is less than a sample
and at 50 MS/s it is one sample, so the one-tick step between a threshold and the value
below is shown, not judged. 25 and 50 MS/s ran cleanly; at 100 MS/s the analyser stopped answering.

Wiring: the OLED Pong wiring with the display powered, and for the emulator a wire from the
Dock's uio[7] (J6 bottom row, column 3) to SDA's row, plus the analyser's GP2 and GP3 on the
SCL and SDA rows. The library's bundles do not fit in the Pico's flash beside the bench's
own files, so for these runs `bundles/` and `puzzle/` were cleared; `.\bench.ps1 deploy` and
`.\bench.ps1 puzzle` put them back.

    .\bench.ps1 probe pio                                   # the ground truth, 1200 and 600 ns
    .\bench.ps1 probe ssd1306 -Opts "f_chip=50_000_000"     # the display, all four quantities
    .\bench.ps1 probe emu -Opts "f_chip=50_000_000"         # the chip probing its own emulator
    python fpga\tangprimer25k\probewitness.py --console build\probe-emu-<time>.log --la COMx --host COMy --tc <TerminalCapture.exe> --out <dir> --rate 50000000

Each `probe` run keeps its console, with every trial on it, and `probe_bundles.py judge` judges
it again on the laptop from the trials alone. Files: `results/2026-12-05-probe/`. Three of the
consoles kept there, those of the ground truth, are from before `judge` needed the clock and the
pulse widths on the console, so it cannot judge them again; their thresholds are printed in
them.
**On version 3.4.1, 22 December** ([record](../results/2026-12-22-bench/RUNLOG.md), items 13 and 14) the ground truth was the
same. The display's SCL high time read 11 ticks at 50 MHz, from 10. The emulator's thresholds moved by 2 or 3 ticks
together, and stayed as far apart as before.

### Measured controller and a target at the timing limits

The controller's `I2C_KHZ=0` mode takes clock-low, clock-high and data-hold times
in core ticks. The laptop derives them from the probe's four results at the same
core clock, adds two ticks of margin, and certifies the assembled controller.
The Fast-mode bench profile also enforces the low, high, setup and period floors.
The probe observes address-byte acceptance. The bench sends a register address
and data byte, then reads a byte after a repeated START. [NXP UM10204 Rev. 7.0, Table 11](https://www.nxp.com/docs/en/user-guide/UM10204.pdf#page=44).

The paired target on context 1 observes SCL and SDA on uio[2] and uio[3]. It drives
uio[6] and uio[7] open-drain, returns `0xA5` and reports the received register and
data and the final NACK. Keep the OLED wiring and its powered 3.3 V pull-ups.
Jumper the top and bottom of J6 column 4 for SCL and column 3 for SDA. The bench
checks both jumpers before launching a transaction. For an outside capture,
connect analyser GP2 to SCL, GP3 to SDA and its ground to the bench ground.

```powershell
.\bench.ps1 probe measured -Port COM8
python .\probewitness.py --measured --host COM8 --la COM12 --tc <TerminalCapture.exe> --out <capture-directory>
```

The Pico runs at a 50 MHz core clock and checks three certified bundles. The late
data and stretch cases expect four ACKs, the read byte `0xA5` and a final NACK.
The timeout case expects IRQ `0xEE` with no completed command. The independent
capture decodes the two completed transfers and records minimum SCL low, high
and period, and the target's data lag and setup at the analyser's sample resolution.
[11 December bench results](../results/2026-12-11-i2c-measured/RUNLOG.md).

**On version 3.4.1, 22 December.** The hand-written controller passed again with its
witness (reply 0xA5, SCL low ≥ 1,940 ns, high ≥ 820 ns, target lag ≤ 880 ns), and so did the
controller compiled from `contracts/i2c-measured-50mhz.yaml`, on the chip in all three cases
and with SCL inside the contract's minima on the wire. The witness could not establish the
bench target's 900 ns lag limit with the compiled controller, whose clock meets the target's
polling one tick later: the target's answer lands on exactly 900 ns, on the ISS too
([record](../results/2026-12-22-bench/RUNLOG.md), items 15 and 16).

## Held-out round on the bench, 2026-11-25

The held-out round ([`heldout/RESULTS.md`](../../heldout/RESULTS.md)) wrote eight protocols
drawn at random from a public pool by a sealed draw. Here each one runs on the chip with no device on the other
end of its bus: only the two boards, and a second Pico as a logic analyser (for M-Bus, the
Pico W also acts as the bus master). All eight passed: seven by their captures, and the 1553B
terminal, which makes no edge without a bus controller, by bring-up alone.

First, bring-up passed all six stages, and in stage 5 the eight held-out programs passed with
the rest: five by the model's digest, and `mbus_slave`, `ps2_host` and `spdif_tx` by their first fault (the
captures below judge them). Then
[`heldoutjudge.py`](heldoutjudge.py) ran each program while the analyser recorded two of its
pins, and judged each capture in up to three ways:

- **Against the ISS.** The instruction-set simulator runs the same program image with the same
  host words, the pins pulled up as the Pico W pulls them. Every edge the analyser saw after
  the trigger must be one the ISS made, at the same time within two samples plus 100 ppm (the
  two crystals), and none may be missing.
- **Against the protocol's limits**, from the specification each program cites, such as the
  CD4021B's minimum pulse widths for the SNES pad.
- **By sigrok**, where a decoder can judge a run with no device.

Every capture also has a control, the same capture with one pulse inverted, which each judge
must refuse.

| Program | Channel 0 | Channel 1 | Result |
| --- | --- | --- | --- |
| `spdif_tx` | uio[0], the line | uio[1], a marker the Pico drives | sigrok `spdif`: two pushed words came out as valid samples, in order, among some 380 silent sub-frames flagged not valid; unit interval 320 ns |
| `dht22` | uio[0], DQ | | ISS; the start signal low for 1 ms, then released; the reply "no response" |
| `snes_pad` | uio[0], latch | uio[1], clock | ISS; a 12 us latch, 17 clocks of 6 us phases within the CD4021B's 5 V limits; the reply 0 (no pad) |
| `biss_c` | uio[0], MA | uio[1], SL | ISS; MA at 250 kHz, 13 clocks with no ACK, MA left high; the replies "no ACK" and 0 |
| `ps2_host` | uio[0], CLK | uio[1], DATA | ISS; the request to send (CLK low 105 us, DATA low at 100 us), the 15 ms wait for a keyboard, the 100 us inhibit that ends it; the reply "no device clock" |
| `microwire_93c46` | uio[0], CS, then uio[2], DI | uio[1], SK | ISS for each capture; sigrok `microwire` and `eeprom93xx` on the two captures of each command merged on SK: EWEN, WRITE 0x05 0x1234, READ 0x05 (0xFFFF, the pull-up) |
| `mbus_slave` | uio[0], master to slave | uio[1], slave to master | live, with the Pico W as the master: sigrok `uart` (8E1) read 20 characters sent and 28 answered (E5h, then a 27-byte RSP_UD), no reply to another address or to a bad checksum, each reply 22.0 bit times after its telegram |

`am230x` prints nothing for a start signal that no sensor answers, and sigrok has no BiSS,
SNES or PS/2-request decoder, so those four are judged by the ISS and their limits alone. The
1553B terminal waits for a bus controller and makes no edge here, so stage 5's digest alone
judges it. The logs and every capture (as VCD) are in
[`results/2026-11-25-heldout/`](results/2026-11-25-heldout); `judge-four/` also keeps the
first S/PDIF attempt, which failed for the reason given below.

**M-Bus with the Pico W as its master.** M-Bus at logic level is 8E1 serial at 2400 baud,
half duplex. `heldoutbench.mbus_master` bit-bangs each telegram on uio[0], the slave's
receive line, timing every bit from the telegram's start against the microsecond timer with
interrupts off, so that no error builds up. It leaves uio[1], the slave's reply, to the
analyser, and collects the slave's notes to its host from the mailbox. The four telegrams are
SND_NKE and REQ_UD2 to the slave's address, SND_NKE to another address, and REQ_UD2 with a
wrong checksum. The physical layer, which a TSS721 transceiver would add, is not tested.

**What the bench taught the judge.** Four things shaped the S/PDIF capture.

- The bit-banged host link pushes a mailbox word in about 9.4 ms, far longer than a 41 us
  S/PDIF frame. So the Pico pushes one word and then pulses uio[1] low as a marker, a pin the
  S/PDIF program does not own, and the analyser triggers on the marker.
- The word goes out on the line about two frames after the push, before the marker. The
  capture therefore keeps 8,000 samples before the trigger, the most the analyser takes:
  20,000 never triggered.
- The analyser's rising-edge trigger fires at once on a line that rests high, so every
  trigger here is a falling edge.
- sigrok's `spdif` decoder never synchronises from some starting points in a running stream
  ("Unknown Preamble", then a Python ValueError), so the judge then starts it one sub-frame
  later.

**Wiring.** The analyser has headers on only two of its inputs, GP2 and GP3, besides its debug
port, so it has two channels.

| Analyser | To |
| --- | --- |
| GP2 (pin 4), channel 0 | uio[0]: wire 22's net (the Pico W's GP9, J6 top row col 6) |
| GP3 (pin 5), channel 1 | uio[1]: wire 23's net (the Pico W's GP18, J6 top row col 5) |
| debug header GND | the Pico W's pin 38 (GND) |

Each channel shares its pin's net through a breadboard, with no solder. Take the wire's end out
of its Dock hole and put it in a free breadboard row; bridge that row back to the same Dock hole
with a male-to-male jumper; put the analyser's wire in the row too. Microwire needs its DI line
as well: after the first half of its captures, channel 0 moves to uio[2] (wire 24, the Pico
W's GP19, J6 top row col 4), spliced the same way. With `pinid.fs` loaded, `.\bench.ps1 pinid`
must still find all 26 wires through the splices.

    .\bench.ps1 load chip
    .\bench.ps1 deploy
    python fpga\tangprimer25k\heldoutjudge.py --la COM12 --host COM8 --tc <TerminalCapture.exe> --out <dir> --mw-half A
    (move channel 0 to uio[2], run pinid, load chip again)
    python fpga\tangprimer25k\heldoutjudge.py --la COM12 --host COM8 --tc <TerminalCapture.exe> --out <dir> --only microwire_93c46 --mw-half B

The Pico W runs at 100 MHz, from which its PWM makes the chip's 25 MHz exactly.
[`test_heldoutbench.py`](test_heldoutbench.py) runs the Pico W's side against the simulated
chip, and each judge on captures made from the ISS.

### Version 3.4.1, 2026-12-22

The seven captured programs passed again on the release bitstream
([record](../results/2026-12-22-bench/RUNLOG.md), items 9 and 10), after two attempts that failed in five programs. The
analyser's inputs pull their nets down, against the Pico W's equally weak
internal pull-up, so each recorded line idled near the logic threshold and picked up its
neighbour's edges. **A recorder on a line the Pico W only pulls up needs a pull-up of its own.**

### Version 3.4.2, 2026-12-23

All seven passed on version 3.4.2 ([record](../results/2026-12-23-bench/RUNLOG.md), item 14), with a
1.5 kΩ pull-up to 3.3 V on each recorded line.

![The held-out bench: the Dock (top left), the Pico W under its jumpers (bottom left), and the recorder Pico (right). The brown and red wires bring uio[0] and uio[1] to the breadboard, each with a 1.5 kΩ pull-up](../../docs/img/heldout-bench-2026-12-23.jpg)

## Why the clock is on L3

The clock enters on ball L3 (J3 pin 9), a clock-capable pin. nextpnr-0.11.1-47 cannot put the
neighbouring L4 (GCLKT_4) on the GW5A-25's global clock network: a build with the clock there fell
back to general routing, with 5.5 ns of clock skew and 191 hold violations. From L3 the clock goes
through a BUFG to all of its clock pins (5,281 on version 3.4.2) with 0.000 ns measured skew
(`clkskew.py`).

nextpnr has flagged hold at the block RAM address pins: 40 flags when this was first measured,
8 in the bitstream of 19 November, none in those of 21 November. A single counter feeding a block
RAM gets the same 40 flags, also with the clock on the Dock's own oscillator pin, which the router
puts entirely on global resources: they come from the tool's block RAM timing model, not the design.
`build.sh chip` therefore allows timing failures only after its own checks pass (clock on the
global network, skew at most 0.05 ns, setup at 25 MHz, no hold flag anywhere else), and bring-up
stage 3 exercises both block RAMs on the board.

Two more pins sit on clock-capable balls: `rst_n` on L4 (GCLKT_4) and `ui_in[3]` on C11
(GCLKT_13). For a net from such a ball, nextpnr first tries the dedicated clock wiring, which
reaches flip-flop clock, enable and reset pins but not LUT inputs. Both signals also feed logic,
so the build log warns "Failed to route net ... using dedicated routing" for those few
connections (5 for `rst_n`, 2 for `ui_in[3]`), and the general router then routes them like any
other signal. The warnings are expected, and bring-up checks both signals on the board: stage 1
the reset, stage 4 every bank B input, `ui_in[3]` among them.
