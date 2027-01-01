<!--
The page Tiny Tapeout prints in the shuttle's datasheet. It is typeset outside this repository, so its links are full
addresses. The documentation starts at ../README.md.
-->

## How it works

Escapement runs serial protocols as programs. It has no UART, SPI or I2C block, and a new protocol is a new program,
loaded over SPI. A program does not drive a pin. It queues each change with a 32-bit deadline, and the hardware makes
the change on the clock tick the deadline names. If the deadline has already passed, the chip refuses the change, stops
the program, releases its pins and records the instruction and the tick. A late edge never reaches a pin.

Four contexts, each running a program of its own, take turns on one processor, so every context issues one instruction
every four ticks whatever the others do, or every two if it also has the turns of a context that is switched off. The
programs share a memory of 1,024 instructions and a data memory of 256 words, the tape. There are 13 protocol pins in
two banks:

- **Bank A**, `uio[7:0]`: eight bidirectional pins, each push-pull or open-drain.
- **Bank B**, `uo[7:3]` and `ui[7:3]`: five pins, each split into an output and an input.

A context works on one bank and drives only the pins the host gave it, so several protocols can run at once.

A second context can run the same program one tick behind the first, as its understudy. If the first copy crashes or
is stopped, the understudy's queued changes reach the pins from that clock edge on, and the transfer finishes. A new
build of the program can be loaded into the idle copy and take over while the other device stays on the bus. The
understudy can also be a second program, written separately for the same pins, since two copies share a mistake.

Three units do what a program is too slow for:

- The **line unit** sends and receives packets: NRZI, Manchester, bit stuffing, CRC and clock recovery.
- The **capture unit** writes every pin change to the tape with its tick, which makes the chip a logic analyser.
- The **bus monitor** checks the time between edges against up to four limits, such as the setup and hold times of
  I2C, and records the first violation.

The [library](https://github.com/parthDOOM/escapement/blob/master/docs/31-PROTOCOLS.md) has 107 programs for 61
protocols, among them UART, SPI, I2C, CAN, 1-Wire, SWD, infrared remotes, USB and 10BASE-T Ethernet. A checker,
`escert`, certifies each program before it is loaded: for no input does the chip refuse one of its changes. The RTL
ran on an FPGA with a laptop's USB and Ethernet ports, an ESP32's I2C, CAN and UART controllers, a flash chip, an
EEPROM and a display ([results](https://github.com/parthDOOM/escapement/blob/master/fpga/tangprimer25k/README.md)).

The design clock is 25 MHz and the layout is signed off at 50 MHz. All programs but these run at 25 MHz:

| Program | Clock |
| --- | --- |
| `usb_hid`, a low-speed USB keyboard | 24 MHz |
| `eth_tx` and `udp_tx`, 10BASE-T senders | 40 MHz |
| `eth_rx`, a 10BASE-T receiver | 40 or 50 MHz |
| `mil1553_rt`, a MIL-STD-1553B terminal, and `xy2_100`, for a laser scanner | 40 to 50 MHz, in steps of 2 MHz |
| `swim_host`, the STM8's debug port | 33 to 50 MHz |
| `spdif_tx`, digital audio | Sets the sample rate: 49.152 MHz for 48 kHz |

## How to test

This runs a UART transmitter on the demo board and compares the chip with the simulator. Unplug the Pmods and switch
all input DIP switches off. On a computer with Python 3.10 or later, in a copy of the
[repository](https://github.com/parthDOOM/escapement):

```sh
python -m pip install pyyaml mpremote
python sw/rp2350/make_bundle.py bundles firmware/uart_tx.asm firmware/seven_seg.asm
mpremote fs cp sw/eschost/protocol.py sw/rp2350/bringup.py sw/rp2350/escapement_demo.py :
mpremote fs cp -r bundles :
mpremote exec "import escapement_demo; escapement_demo.run('bundles/uart_tx.json')"
```

The last line it prints is `THE CHIP MATCHES THE MODEL`. During the run `uio[0]` sends `U`, `K`, `!` and a line feed
at 115,200 baud. The comparison covers the program's registers, the pins and a 32-bit digest of everything the chip
did.

The seven-segment display shows a program that keeps running:

```sh
mpremote exec "import escapement_demo; escapement_demo.show('bundles/seven_seg.json')"
```

One lit segment at a time runs down the left side, back along the bottom and into the decimal point, a step every 160
ms. The other three segments show the host port: while the chip runs, the top one (MISO) and the lower right one (RUN)
stay lit, and the upper right one (interrupt or fault) is dark.

[Bring-up](https://github.com/parthDOOM/escapement/blob/master/docs/16-BRING-UP.md) tests the clock, the memories,
every pin and the whole library, and says what to measure when a stage fails. The
[tutorial](https://github.com/parthDOOM/escapement/blob/master/docs/30-TUTORIAL.md) writes a new protocol from an
empty file.

**From another host.** Any microcontroller can load the chip over SPI mode 0: CS_n on `ui[0]`, SCK on `ui[1]`, MOSI on
`ui[2]`, MISO on `uo[0]`, with SCK at most an eighth of the chip's clock. Reset the design with CS_n high, then send
STOP, the program, any data it needs on the tape, the configuration (entry points, pins and banks) and START, as the
[host protocol](https://github.com/parthDOOM/escapement/blob/master/docs/12-HOST-PROTOCOL.md) describes. `uo[2]` is
high while programs run, and `uo[1]` goes high for an interrupt or a fault. The chip always drives MISO, so on a
shared SPI bus it needs a tri-state buffer. A deselected design loses its memories and has to be loaded again.

## External hardware

The two tests above need only the demo board. All pins are 3.3 V logic. These are the pins the programs use unless
told otherwise:

| To connect | Pins | Needs |
| --- | --- | --- |
| UART | `uio[0]` sends (`uart_tx`), `uio[1]` receives (`uart_rx`) | |
| I2C devices, an SSD1306 display | `uio[2]` SCL, `uio[3]` SDA | Pull-ups to 3.3 V, such as 4.7 kΩ |
| WS2812 LEDs | `uio[0]` | A level shifter, if the LEDs run from 5 V |
| 1-Wire devices | `uio[1]` | A 4.7 kΩ pull-up |
| Infrared | `uio[0]` sends (`nec_tx`), `uio[1]` receives (`nec_rx`) | An LED with a driver, a 38 kHz receiver module |
| CAN | `uio[0]` TXD, `uio[1]` RXD | A 3.3 V transceiver |
| A computer, as a USB keyboard | `uio[0]` D+, `uio[1]` D− | 27 Ω in series with each, 1.5 kΩ from D− to 3.3 V |
| 10BASE-T | `uio[0]` and `uio[1]` send, `uio[2]` receives | The resistors and capacitors of the [FPGA bench](https://github.com/parthDOOM/escapement/blob/master/fpga/tangprimer25k/README.md), and a 40 MHz oscillator within 100 ppm on the clock pin |
| HDMI-CEC, DALI | `uio[0]` | An interface to the bus's own levels |

VGA and OLED Pong take their paddle buttons on `ui[7:4]`, active high, and on the OLED `ui[3]` returns to the title
([Pong](https://github.com/parthDOOM/escapement/blob/master/docs/21-PONG.md)).

### Tiny Tapeout's common pinouts

A program's pins are parameters of the assembler, so it moves to the pins that Tiny Tapeout recommends without a
change to its code. The settings go in a small file in `firmware/`, in front of the program, and `.bank n` puts
context *n* on bank B. `uart_rx` runs on context 1, so this moves it to the demo board's serial input:

```text
.bank 1
.equ uart_rx.RX_PIN, 0
.include "uart_rx.asm"
```

| Pinout | Pins | Program and settings |
| --- | --- | --- |
| UART to USB through the demo board | `ui[3]` RX, `uo[4]` TX | `uart_rx` as above; `uart_tx` with `.bank 0` and `.equ uart_tx.PIN, 1` |
| SPI, top row (also the SPI RAM and QSPI Pmods) | `uio[0]` CS, `uio[1]` MOSI, `uio[2]` MISO, `uio[3]` SCK | `spi_flash` with `.equ spi_flash.CS_PIN, 0`, and in the same way `MOSI_PIN` 1, `MISO_PIN` 2 and `SCK_PIN` 3; `spi_ctrl` has the same four |
| Audio Pmod | `uo[7]` | `westminster` with `.equ westminster.PIN, 4` |
| I2C, top row | `uio[2]` SCL, `uio[3]` SDA | `i2c_ctrl` and `i2c_eeprom` as they are |
| Tiny VGA | `uo[3]` vsync, `uo[4]` to `uo[6]` R0, G0, B0, `uo[7]` hsync | `vga_pong` as it is. The pins of the high colour bits carry the host port, which tints the picture |
