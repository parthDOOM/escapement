# ESP32 bench

An ESP32 is the device at the other end of the wire. Its I²C, CAN and UART controllers and its infrared capture and
pulse units are Espressif's hardware, so what they accept has been accepted by a design that is not ours. The bench runs
the library's programs against them, and stops, swaps and rewrites those programs while the traffic goes on
([the understudy](../../docs/32-UNDERSTUDY.md)).

![The bench](../../docs/img/esp32-bench.jpg)

![ESP32 bench circuit](wiring.svg)

## Result, 26 December 2026

Version 4.0, one run of every step in order on the FPGA build that ran the
[other benches](../tangprimer25k/README.md) that day. [The record](../results/2026-12-26-esp32/) has each step's log and
every row it measured.

| Step | What runs | Result | Control |
| --- | --- | --- | --- |
| `i2c400` | the ESP32 reads and writes `i2c_eeprom` at 400 kHz while the driving copy is stopped or swapped | 1,000 takeovers, 402 of the 643 stops inside a byte; 42,642 transfers, 246,804 bytes, no error | `i2calone` |
| `i2c100` | the same at 100 kHz | 300 takeovers, 8,106 transfers, no error | `i2calone` |
| `update` | one of two builds is written into the idle copy and swapped in, under traffic; one of them answers a tick later. Every second update writes the other build, the rest one drawn at random | 500 updates, 91,996 transfers, no error; the other build flagged 376 times of 376 | `i2calone` |
| `i2calone` | the same stops without an understudy | | the ESP32 saw 39 of 40 |
| `uart` | `uart_tx_gen` and `uart_rx` at 25 and 50 MHz, eight rates from 9,600 to 921,600 baud, byte by byte and in bursts sent back without a pause | every byte | the ESP32 8% fast: 30 of 10,000 bytes right |
| `ir` | `nec_tx` timed pulse by pulse by the ESP32; its frames to `nec_rx` at 93, 100 and 107% of their length | 40 of 40 each way; carrier period 26,312 to 26,325 ns against 26,316 for 38 kHz | frames at 125% refused |
| `can` | `can_tx` at 250 kbit/s, 0 to 8 random bytes | 10,000 of 10,000 acknowledged and right, no bus error | nobody acknowledges; a wrong CRC; a bit rate 5% fast: each reported |
| `canpair` | `can_tx` at 250 kbit/s and `can_tx_lu` at 500 kbit/s and 1 Mbit/s, the driving copy stopped once in each frame | 2,946 takeovers, 2,279 inside a frame; 3,000 of 3,000 frames right | the same stops without an understudy: 52 of 52 frames lost |
| `canrx` | the ESP32 sends standard and extended frames to `can_rx` at 250, 500 and 1,000 kbit/s | 9,000 of 9,000 right | |

In the 250 kbit/s part of `canpair` the two copies start together after each stop, because `can_tx` keeps its frame on the
tape. In the others the stopped copy joins the running one alone.

CAN runs on one open-drain wire that stands in for the bus and both transceivers. The chip is its only transmitter in
`can` and `canpair` and does not acknowledge in `canrx`, so arbitration against another sender is not tested here.

## A fault it found

The first I²C run failed: 890 of 26,696 transfers went wrong, and as many without any takeover. In each the chip had
lost one clock. `i2c_eeprom` waited for SCL to fall by comparing all eight pins with the last value and looked again when
they differed. Two pins that this step leaves open were floating, and a change on either cost the program the sample in
which SCL was low.

| `i2c_eeprom` | Unused pins | Transfers | With an error |
| --- | --- | ---: | ---: |
| as released in 3.4.2 | floating | 8,250 | 205 |
| as released in 3.4.2 | held | 24,373 | 0 |
| without the second look | floating | 24,432 | 0 |
| without the second look | held | 24,676 | 0 |

The program now tests SCL and SDA alone, and a software test moves the other six pins at random. No other program in the
library waited that way.

## Wiring

The ESP32 joins the Pico W's rows of the [bring-up wiring](../tangprimer25k/README.md#wiring), whose jumpers all stay in.

| ESP32 pin | Pico W pin | Chip | Pull-up to 3.3 V |
| --- | --- | --- | --- |
| D22 | GP19 | `uio[2]`, SCL | 4.7 kΩ |
| D21 | GP20 | `uio[3]`, SDA | 4.7 kΩ |
| D25 | GP21 | `uio[4]`, CAN | 1.5 kΩ |
| RX2 (16) | GP9 | `uio[0]` | |
| TX2 (17) | GP18 | `uio[1]` | |
| GND | GND | GND | |

The 3.3 V comes from the Pico W's pin 36. The ESP32 has its own USB cable, so its VIN and 3V3 pins stay unconnected.

With two 3.3 V CAN transceivers, wire TXD to `uio[4]` and RXD to `uio[5]` on the chip's side and to D25 and D26 on the
ESP32's, leave out the 1.5 kΩ, and add `--xcvr` to the commands.

## Running it

Load the FPGA and MicroPython 1.24.1 as for [the other benches](../tangprimer25k/README.md#running-it). `prep.py` needs
`arduino-cli` with the esp32 core 4.0.0, and `pip install pyserial mpremote mpy-cross==1.24.1.post3`.

```sh
python prep.py esp32      # with nothing on the ESP32's pins: writes escbench, which tests itself
python prep.py pico       # the 42 certified programs and the Pico's modules, checked by SHA-256
python run.py             # every step; stops if a wire is wrong
python run.py canpair     # one step
python run.py --sim       # a short run of every step on the simulated board
```

| File | |
| --- | --- |
| `escbench/` | the ESP32's program: one command a line, one JSON object back |
| `espside.py` | the Pico's part: loads the chip, stops and swaps the copies, and records all pins at 2 MHz around each stop to see where it fell |
| `run.py`, `prep.py` | the steps and what must hold in each; the set-up |
| `bundles.py`, `echo_tx.asm` | the chip programs, each certified before it is packed |
| `sim.py` | the simulated chip, and the repository's bus models in place of the ESP32 |
| `espdata.py`, `escbench/logic.h` | the test data that all three sides compute for themselves |
