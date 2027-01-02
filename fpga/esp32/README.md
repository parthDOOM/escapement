# ESP32 bench

An ESP32 is the device at the other end of the wire. Its I²C, CAN and UART controllers and its infrared capture and
pulse units are Espressif's hardware, so what they accept has been accepted by a design that is not ours. The bench
runs the library's programs against them, and stops, swaps and rewrites those programs while the traffic goes on ([the
understudy](../../docs/32-UNDERSTUDY.md)).

![The bench](../../docs/img/esp32-bench.jpg)

![ESP32 bench circuit](wiring.svg)

## Results, 27 and 28 December 2026

Version 4.0. Every step ran in order on 27 December, and `can` and `canpair` again on 28 December with the corrected
`can_tx_lu` ([below](#another-fault-on-the-shared-bus)), on an FPGA build of the [other
benches](../tangprimer25k/README.md). The records have each step's log ([all
steps](../results/2026-12-28-bench/RUNLOG.md#the-esp32-27-december-1931-to-1939),
[CAN](../results/2026-12-28-can/RUNLOG.md)).

| Step | What runs | Result | To compare |
| --- | --- | --- | --- |
| `i2c400` | the ESP32 reads and writes `i2c_eeprom` at 400 kHz while the driving copy is stopped or swapped | 1,000 takeovers, 432 of the 643 stops inside a byte; 43,064 transfers, 249,326 bytes, no error | `i2calone` |
| `i2c100` | the same at 100 kHz | 300 takeovers, 8,020 transfers, no error | `i2calone` |
| `update` | one of two builds is written into the idle copy and swapped in, under traffic; one of them answers a tick later. Every second update writes the other build, the rest one drawn at random | 500 updates, 95,112 transfers, no error; the other build flagged 376 times of 376 | `i2calone` |
| `i2calone` | the same stops with the understudy switched off on purpose | | 38 of 40 stops broke a transfer |
| `uart` | `uart_tx_gen` and `uart_rx` at 25 and 50 MHz, eight rates from 9,600 to 921,600 baud, byte by byte and in bursts sent back without a pause | every byte | the ESP32 set 8% too fast, so that bytes must garble: 31 of 10,000 bytes right |
| `ir` | `nec_tx` timed pulse by pulse by the ESP32; its frames to `nec_rx` at 93, 100 and 107% of their length | 40 of 40 each way; carrier period 26,312 to 26,325 ns against 26,316 for 38 kHz | frames at 125% refused |
| `can` | `can_tx` at 250 kbit/s, 0 to 8 random bytes | 10,000 of 10,000 acknowledged and right, no bus error | nobody acknowledging, a wrong CRC and a bit rate 5% fast, each made on purpose and each reported |
| `canpair` | `can_tx` at 250 kbit/s and `can_tx_lu` at 500 kbit/s and 1 Mbit/s, the driving copy stopped once in each frame | 2,946 takeovers, 2,273 inside a frame; 3,000 of 3,000 frames right | the understudy switched off: each of 52 stops cut its frame off |
| `canrx` | the ESP32 sends standard and extended frames to `can_rx` at 250, 500 and 1,000 kbit/s | 9,000 of 9,000 right | |

In the 250 kbit/s part of `canpair` the two copies start together after each stop, because `can_tx` keeps its frame on
the tape. In the others the stopped copy joins the running one alone.

CAN runs on one open-drain wire that stands in for the bus and the transceivers. In `can` and `canpair` the chip is its
only sender.

## A bus with three senders, 28 December 2026

![The shared CAN bus](../../docs/img/can-bus-bench.jpg)

![Shared bus circuit](bus.svg)

`canshare` puts `can_tx_lu` on a bus where the ESP32 always has its next frame waiting, and in two of the runs a third
node too. The third node is a Raspberry Pi Pico with [can2040](https://github.com/KevinOConnor/can2040), a CAN
controller in software by Kevin O'Connor. Each node acknowledges the others. The ESP32 checks the chip's frames, and
the third node checks the chip's and the ESP32's. It listens in all seven runs. What it sends itself in two of them
was not compared.

| Run | The chip's frames, right at both receivers | Beside them |
| --- | ---: | --- |
| 250 kbit/s | 2,000 of 2,000 | 31,164 frames of the ESP32 |
| 500 kbit/s | 2,000 of 2,000 | 60,422 |
| 1 Mbit/s | 2,000 of 2,000 | 114,340 |
| 500 kbit/s, the driving copy stopped 2,000 times | 2,000 of 2,000 | 138,645 |
| 1 Mbit/s, the driving copy stopped 2,000 times | 2,000 of 2,000 | 260,158 |
| 500 kbit/s, three senders | 2,000 of 2,000 | 10,148, and 66,725 of the third node |
| 1 Mbit/s, three senders | 2,000 of 2,000 | 48,497, and 93,730 of the third node |

All 663,374 frames of the ESP32 arrived right. It gave way about 58,900 and 48,300 times in the runs with three
senders. 24 frames failed on the wire, and the chip sent them again. [The record](../results/2026-12-28-can/RUNLOG.md)
has every run of the day, the failed ones included.

A frame fails when two nodes start out of step. `can_tx_lu` looks at the bus for the last time about 20 ticks before it
starts, which at 1 Mbit/s is most of a bit, and does not see a start in between. A node that then reads a wrong bit
signals an error, and the sender has to repeat the frame.

## A flash chip, a display and a keyboard, 28 December 2026

![The flash and display bench](../../docs/img/flash-display-bench.jpg)

![Flash and display circuit](flash-display.svg)

A W25Q32 flash chip and an SSD1306 display join the ESP32 on the chip's pins, and two more pins go to a laptop's USB
port. [The record](../results/2026-12-28-flash-display/RUNLOG.md) has every run, the failed ones included.

| Step | What runs | Result | To compare |
| --- | --- | --- | --- |
| `usboled` | `usb_hid` types on the laptop while `i2c_burst` draws the same characters on the display, each with an understudy. Both driving copies are stopped at every character | two lines of 17 and 50 characters exact; 67 of 67 pictures right on the wire, each through a stop inside its transfer | the understudies switched off: the stops at the sixth character end the typing and cut the picture off |
| `flash` | `spi_flash` erases, writes and reads the W25Q32 | the ESP32 reads the chip's 8 KB, and the chip the ESP32's 4 KB, none wrong | |
| `flashpair` | the same over 32 KB, the driving copy stopped once in each of 264 commands | 254 stops inside a transfer; no byte wrong at the ESP32 | the understudy switched off: each of 16 stops broke its page |
| `sniff` | `spi_sniff` listens while the ESP32 reads the flash at 1, 5 and 10 MHz | 746 of 746 frames right at each clock, none taken of 54 sent with /CS high; then every byte of 4 KB that the ESP32 writes | one bit changed in one frame on purpose: that frame alone differs |
| `monitor` | `i2c_timing` listens while the ESP32 writes to the display at 100 and 400 kHz | at 400 kHz against Standard-mode's limits it reports 99.9% of the clocks as too short, and the shortest to the tick as the Pico recorded it | the same traffic against Fast-mode's limits, 282,897 clocks: no report |

| [![The display during `usboled`](../../docs/img/flash-display-poster.jpg)](../../docs/img/flash-display.mp4) | ![The display after `usboled`](../../docs/img/flash-display-oled.jpg) |
| --- | --- |
| [Video](../../docs/img/flash-display.mp4) | The line it typed on the laptop |

`usboled` has all four contexts at work. `i2c_timing` misses a clock that falls in the four ticks between reading its
counts and clearing them, about the 0.1% that is left. Of the 254 stops of `flashpair`, 21 came while the flash's clock
was running and the rest while the program waited for the host with /CS low.

## An EEPROM, 1 January 2027

![The EEPROM bench](../../docs/img/eeprom-bench.jpg)

![EEPROM circuit](eeprom.svg)

A 24C256, an I²C memory of 32 KB, joins the ESP32 on SCL and SDA. Both the chip and the ESP32 write it and read it, so
each checks what the other stored. [The record](../results/2027-01-01-eeprom/RUNLOG.md) has the logs.

| Step | What runs | Result | To compare |
| --- | --- | --- | --- |
| `eeprom` | `i2c_burst` fills the memory at 400 kHz and the ESP32 reads it. The ESP32 writes 8 KB, and `i2c_ctrl` reads all 32 KB, each byte by a random read of its own | no byte wrong either way | |
| `eepair` | both with an understudy, the driving copy stopped once for each of 128 writes and 256 reads | 292 stops inside a transfer, 213 of them inside a byte; no byte wrong | the understudy switched off: each of 16 stops broke its page |
| `eekeep` | the memory is read after all power has been off | none of 23,552 bytes wrong, for the ESP32 and for the chip | |

While the memory stores what it was sent it does not acknowledge. After each of the 1,024 transfers of `eeprom` the
chip asked for its address until it did, and was refused 2,048 times. With the ESP32 out of the breadboard the chip also
[probed the memory's timing](../../docs/20-LEARN.md#asking-a-device).

## The C host, 2 January 2027

Here the ESP32 is the chip's host and not its other end. It runs [`sw/chost`](../../docs/36-PROJECTS.md#from-c), loads a
UART transmitter, a UART receiver and an EEPROM, and starts, feeds and reads them. The Pico W keeps the clock and the
reset and is the other end. All 33 checks passed in two runs ([the record](../results/2027-01-02-c-host/RUNLOG.md)):

- 4,008 bytes through the C host's mailbox reached the Pico's UART, and 320 came back the other way, none wrong.
- The Pico's I²C controller read the EEPROM and wrote to it, and the C host found the byte on the tape during the run.
- A load that was cut off at any of its 63 frames, or had a bit turned over in any of its 28 read-backs, left the chip
  stopped.

The wires of the [Dock and the Pico](../tangprimer25k/README.md) stay as they are. Put these five in with every board
unplugged, and nothing else on the ESP32. While they are in, no other bench and no `esc deploy` may run: there the Pico
drives the first three.

| ESP32 | Row of the Pico W's pin | Signal |
| --- | --- | --- |
| GND | 3, GND | ground |
| D5 | 2, GP1 | CS_n |
| D18 | 4, GP2 | SCK |
| D23 | 5, GP3 | MOSI |
| D19 | 14, GP10 | MISO |

```sh
python chostrun.py flash      # the images, the sketch, and onto the ESP32
python chostrun.py run
```

## A fault it found

The bench's first I²C run failed: 890 of 26,696 transfers went wrong, and as many without any takeover. In each the
chip had lost one clock. `i2c_eeprom` waited for SCL to fall by comparing all eight pins with the last value and
looked again when they differed. Two pins that this step leaves open were floating, and a change on either cost the
program the sample in which SCL was low.

| `i2c_eeprom` | Unused pins | Transfers | With an error |
| --- | --- | ---: | ---: |
| as released in 3.4.2 | floating | 8,250 | 205 |
| as released in 3.4.2 | held | 24,373 | 0 |
| without the second look | floating | 24,432 | 0 |
| without the second look | held | 24,676 | 0 |

The program now tests SCL and SDA alone, and a software test moves the other six pins at random. No other program in
the library waited that way.

### Repaired in use, 31 December 2026

The same fault is the subject of `run.py repair`. The corrected program serves the ESP32 while the faulty one runs in
the silent copy, is trapped where it loses the clock, and is replaced, in [four
steps](../../docs/32-UNDERSTUDY.md#finding-and-repairing-a-fault-in-use). This time the Pico moves the two unused pins
on purpose.

| Six runs | Transfers | With an error |
| --- | ---: | ---: |
| as released in 3.4.2, alone | 15,269 | 329 |
| as released in 3.4.2, driving a pair | 15,020 | 324 |
| the corrected program alone | 53,276 | 0 |
| the repair, from the faulty copy to the corrected one taking the pins | 128,258 | 0 |

`run.py cuts` lets the host die in the middle of that update, after each of its frames and each word of the program it
writes. In three passes on 1 January 2027 the next host finished all 603 of them from [the image
alone](../../docs/32-UNDERSTUDY.md#when-the-host-is-lost-halfway), and none of the ESP32's 297,365 transfers was wrong.

The swap is asked for only when every stage before it has passed, from the start, with the ESP32 ready and without an
error. The Pico looks at the pair twice more, the second time in the frame right before the command. Otherwise the copy
that drives keeps the pins and the step fails. A copy that goes wrong after the last look would still get them, since
the chip makes no such check, and the next stage is there to see it. Tried with a program that was kept from reaching
the page, the swap was refused and the ESP32 went on without an error. The runs of 31 December had passed each of these
stages before their swaps, but the script that made them would have gone on after a failed one.

In [two further controls](../results/2027-01-01-repair-controls/RUNLOG.md), an incomplete memory fill stopped the
repair before the trap, and a disagreement introduced between the Pico's two checks stopped the swap. The Pico sent
no swap frame in the second case. After another repair it sent one. The earlier records cover
[31 December](../results/2026-12-31-repair/RUNLOG.md) and [1 January](../results/2027-01-01-four-pages/RUNLOG.md).

### Every page changed, 1 January 2027

`run.py four` puts [two pairs of UART transmitters](../../docs/32-UNDERSTUDY.md#every-page-changed) on `uio[0]` and
`uio[1]`, and the ESP32 listens to both, with a UART of its own for each. While they send, the Pico replaces all four
program pages with another program and back. 4,004 pages changed and 307,596 bytes arrived right, and in the whole run
1,243,412. With one bit changed and one byte left out on purpose, the ESP32 reported just those.

### Each command done once, 1 January 2027

In `run.py tally` the chip is [a counter that takes numbered commands](../../docs/32-UNDERSTUDY.md#done-exactly-once),
and the ESP32 sends them over its UART, repeating one in eight on purpose. Through 8,097 stops of the driving copy all
50,800 commands were done once and none of 91,471 requests went without an answer. With one copy alone 815 of 10,060 did
([the record](../results/2027-01-01-numbered-commands/RUNLOG.md)).

### Stopped for a night, 31 December 2026

`run.py soak` keeps the same traffic going and stops, swaps and rewrites the copies as often as it can. It found that
the program of version 4.0 loses a byte in about one of 12,000 stops
([why](../../docs/32-UNDERSTUDY.md#a-store-at-the-takeover)). With a second store of each byte it ran
for 10.8 hours without a pause:

| | Stops and swaps | Transfers | Wrong |
| --- | ---: | ---: | ---: |
| stops, swaps and rewritten pages | 1,155,236 | 68,912,746 | 0 |
| in between, nothing but the traffic | 0 | 22,904,394 | 1 |

Another 1,804 transfers, before the first half minute and after the last, make it 91,818,944. The longest time between
two transfers was 959 µs in both. The wrong byte had been read right ten times before, and we suspect the ESP32's own
driver. An earlier run of 14 minutes ended with a read that was not acknowledged, and we do not know why. [The
record](../results/2026-12-31-endurance/RUNLOG.md) has all nine runs.

## Another fault, on the shared bus

`can_tx_lu` did not repeat a frame that another node had rejected. It read the ACK slot and took a dominant level
there for an acknowledgement, but an error flag looks the same. In the first runs up to 5 frames in 2,000 were lost
with two senders and 168 with three, and the chip had reported each as delivered. The 168 came at 1 Mbit/s with a
pull-up of 4.7 kΩ, on which the wire rises slowly. With 1.5 kΩ there were 8.

The program now watches the bus to the last bit of the end of frame, as Bosch's CAN 2.0 asks of a sender (part B 5),
and sends the frame again if a node objects. A software test puts an error flag at five places after the CRC, with and
without an acknowledgement, and the earlier program fails it each time. `can_tx`, written for a bus without another
sender, still judges by the ACK slot alone.

## Wiring

The ESP32 joins the Pico W's rows of the [bring-up wiring](../tangprimer25k/README.md#wiring), whose jumpers all stay
in.

| ESP32 pin | Pico W pin | Chip | Pull-up to 3.3 V |
| --- | --- | --- | --- |
| D22 | GP19 | `uio[2]`, SCL | 4.7 kΩ |
| D21 | GP20 | `uio[3]`, SDA | 4.7 kΩ |
| D25 | GP21 | `uio[4]`, CAN | 1.5 kΩ |
| RX2 (16) | GP9 | `uio[0]` | |
| TX2 (17) | GP18 | `uio[1]` | |
| GND | GND | GND | |

The 3.3 V comes from the Pico W's pin 36. The ESP32 has its own USB cable, so its VIN and 3V3 pins stay unconnected.

For the steps with the flash and the display the ESP32's D25 and the 1.5 kΩ come off, its D18, D23, D19 and D5 go to
GP21, GP22, GP26 and GP27, and wires 22 and 23 leave the Dock for [the USB
cable](../tangprimer25k/README.md#usb-keyboard) ([circuit](#a-flash-chip-a-display-and-a-keyboard-28-december-2026)).
The flash takes 3.3 V, not 5 V, and so does the EEPROM, which has it from the Dock here and whose A0, A1, A2 and WP go
to ground. Load the FPGA before the USB cable goes into the laptop: the Dock's start-up image pulls the data lines, and
Windows then gives the port up.

With two 3.3 V CAN transceivers, wire TXD to `uio[4]` and RXD to `uio[5]` on the chip's side and to D25 and D26 on the
ESP32's, leave out the 1.5 kΩ, and add `--xcvr` to the commands.

For `canshare` a second Pico joins the CAN row with GP2 (pin 4) and the ground. Its program runs from RAM, so its
flash is left alone: hold BOOTSEL, plug it in and copy `thirdnode.uf2` to it ([how to build
it](third_node/CMakeLists.txt)).

## Running it

Load the FPGA and MicroPython 1.24.1 as for [the other benches](../tangprimer25k/README.md#running-it). `prep.py` needs
`arduino-cli` with the esp32 core 4.0.0, and `pip install pyserial mpremote mpy-cross==1.24.1.post3`.

```sh
python prep.py esp32      # with nothing on the ESP32's pins: writes escbench, which tests itself
python prep.py pico       # the 56 certified programs and the Pico's modules, checked by SHA-256
python run.py             # every step; stops if a wire is wrong (canshare needs the third node)
python run.py canpair     # one step
python run.py usboled monitor sniff flash flashpair    # with the flash and the display
python run.py eeprom eepair    # with the EEPROM; eekeep after its power has been off
python run.py tally             # numbered commands, each done once while copies stop
python run.py four              # every program page changed under two UART streams
python run.py soak --hours=8       # stops, swaps, new pages and plain traffic in turn; counts every error
python run.py --sim       # a short run of every step but canshare, on the simulated board
```

The ESP32 can send events between replies. For example, ending an I²C job during the initial fill produces a
`filled` event with its own `ok` field. The host waits for the acknowledgement naming `off` and checks that it
received the final counters, confirmation that the job stopped and the memory report.

In `python run.py --sim repair` the deliberately faulty target can hold SDA low after STOP. If the simulated
controller still cannot finish after the shutdown wait and has recorded a bus violation, the bench detaches it
with `aborted=true` and `read_at_end=false`. The violation remains in the result. A timeout without a recorded
violation fails the step. A successful repair requires a completed final read.

| File | |
| --- | --- |
| `escbench/` | the ESP32's program, one command per line and one JSON object per reply or event |
| `espside.py` | the Pico's part: loads the chip, stops and swaps the copies, and records all pins at 2 MHz around each stop to see where it fell |
| `espmore.py` | its part for the flash, the EEPROM, the display and the listeners |
| `esprepair.py` | its part for `repair`, `cuts` and `soak` |
| `espfour.py` | its part for `four` and `tally` |
| `run.py`, `prep.py` | the steps and what must hold in each; the set-up |
| `third_node/` | the third CAN node, for a Pico; can2040 is fetched when it is built |
| `chostrun.py`, `chost/`, `chostpico.py` | the bench of the C host, its sketch, and the Pico's part |
| `bundles.py`, `echo_tx.asm` | the chip programs, each certified before it is packed |
| `sim.py` | the simulated chip, and the repository's bus models in place of the ESP32 |
| `espdata.py`, `escbench/logic.h` | the test data that every side computes for itself |
