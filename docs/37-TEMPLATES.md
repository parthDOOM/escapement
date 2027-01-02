# Templates

Each section is one template of [`esc`](36-PROJECTS.md): what it makes of the chip, its first run as `esc simulate`
prints it, one mistake with the message it gets, and what it does not do. `scripts/sdk.py guide` writes this page from
runs of its own.

[UART transmitter](#uart-transmitter) · [I2C EEPROM](#i2c-eeprom) · [UART receiver](#uart-receiver) · [MIDI
output](#midi-output) · [SPI memory](#spi-memory) · [I2C controller](#i2c-controller) · [Infrared
receiver](#infrared-receiver) · [LED chain](#led-chain) · [Logic analyser](#logic-analyser) · [I2C timing
monitor](#i2c-timing-monitor) · [A signal of your own](#a-signal-of-your-own) · [I2C controller from a
contract](#i2c-controller-from-a-contract)

## UART transmitter

Sends the bytes that its host gives it, 8 data bits, no parity, one stop bit. To print text, talk to a serial port or
replace a device that reports over serial.

```sh
esc new uart-send my-project
esc simulate my-project
```

```text
other end: a model of a UART receiver, 8N1 at 115,200 baud
  1. sent 48 69 21, received 48 69 21
  2. sent 00 FF 80 A5, received 00 FF 80 A5
```

| To set | At first | |
| --- | --- | --- |
| `clock_hz` | 25,000,000 | the chip's clock, 4,000,000 to 50,000,000 |
| `tx` | 0 | pin: the line it sends on, high at rest; push-pull |
| `baud` | 115,200 baud | bits a second; 115,200 baud |

**A mistake.** The project expects a space where the program sends an exclamation mark.

```text
peer.mismatch: peer.json: step 1, byte 3, 438.84 us
  expected 20
  found    21
```

The timing is `CHECKED` in both runs. To put it right: correct `expect`, or `send`.

- 115,200 baud only.
- No flow control: the receiver has to keep up.

## I2C EEPROM

A 24C02 on someone's I²C bus: 256 bytes of your data, pages of 8, at the address you give it. To test an EEPROM
driver, give a board its identification data or replace a 24C02.

```sh
esc new i2c-eeprom my-project
esc simulate my-project
```

```text
other end: a model of an I2C controller in Fast mode, which also checks the bus's timing
  1. 0x50 probe: N
  2. 0x51 read 4 at 16: A A A, 4A 41 4E 45
  3. 0x51 write 01 02 at 16: A A A A
  4. 0x51 read 4 at 16: A A A, 01 02 4E 45
  5. 0x51 write 01 02 03 at 30: A A A A A
  6. 0x51 read 1 at 24: A A A, 03
  the chip's memory from 16: 01 02 4E 45
  the chip's memory from 30: 01 02
```

| To set | At first | |
| --- | --- | --- |
| `clock_hz` | 25,000,000 | the chip's clock, 20,000,000 to 50,000,000 |
| `scl` | 2 | pin: the bus's clock, which the chip also holds low to gain time; open-drain |
| `sda` | 3 | pin: the bus's data; open-drain |
| `address` | 0x51 | the 7-bit address it answers to, 0x08 to 0x77 |
| `contents.bin` | | its first 256 bytes |

**A mistake.** The EEPROM gets another address, and the controller goes on asking at the old one.

```text
$ esc set my-project address=0x52
$ esc simulate my-project
peer.mismatch: peer.json: step 2, acknowledgement 1, 62.24 us
  expected A
  found    N
```

The timing is `CHECKED` in both runs. To put it right: `esc set FOLDER --and-peer`

- Standard and Fast mode, up to 400 kHz.
- It stretches the clock before each acknowledgement and each bit that it sends, which a real 24C02 does not.
- What is written is lost when the chip is stopped.
- It also uses the time slots of context 2, which stays off.

## UART receiver

Gives its host each byte that arrives, 8 data bits, no parity, one stop bit, and flags one without a stop bit. To read
a serial port or log what a device prints.

```sh
esc new uart-receive my-project
esc simulate my-project
```

```text
other end: a model of a UART sender, 8N1 at 115,200 baud, and a host that reads every 20 us
  1. sent 48 69 21, the host got 48 69 21
  2. sent 41 without stop bits, the host got 41! FF
  3. sent 00 FF 80 A5, the host got 00 FF 80 A5
```

| To set | At first | |
| --- | --- | --- |
| `clock_hz` | 25,000,000 | the chip's clock, 4,000,000 to 50,000,000 |
| `rx` | 1 | pin: the line it listens to, high at rest; input |
| `baud` | 115,200 baud | bits a second, 9,600 baud to 1,000,000 baud |

**A mistake.** The sender is set to half the rate.

```text
peer.mismatch: peer.json: step 1, byte 1, 169.48 us
  expected 48
  found    80
```

The timing is `CHECKED` in both runs. To put it right: one rate for both: `esc set FOLDER baud=57600`, or the sender's
`baud`.

- At least 30 clock periods in a bit.
- The sender's rate may be 1% high to 2.5% low.
- The chip keeps two bytes for its host. If the host reads too slowly, bytes are lost.
- While the line stays low after a missing stop bit, the program takes it for the next start bit: an FF follows.

## MIDI output

Sends the MIDI bytes that its host gives it, at 31,250 baud. To play notes on a synthesiser or test a MIDI input.

```sh
esc new midi-send my-project
esc simulate my-project
```

```text
other end: a model of a UART receiver, 8N1 at 31,250 baud
  1. sent 90 3C 64, received 90 3C 64
  2. sent 80 3C 00, received 80 3C 00
```

| To set | At first | |
| --- | --- | --- |
| `clock_hz` | 25,000,000 | the chip's clock, 4,000,000 to 50,000,000 |
| `tx` | 0 | pin: to the current loop's driver, high at rest; push-pull |
| `baud` | 31,250 baud | bits a second; 31,250 baud |

**A mistake.** An ordinary serial port at 38,400 baud stands where MIDI gear belongs.

```text
peer.mismatch: peer.json: step 1, byte 1, 1536.40 us
  expected 90
  found    C8
```

The timing is `CHECKED` in both runs. To put it right: MIDI is 31,250 baud, which not every serial port can be set to.

- It sends bytes and knows no messages: running status is the host's business.
- A MIDI socket needs the two resistors and, for 3.3 V, the values of MIDI CA-033.

## SPI memory

A serial memory on someone's SPI bus: 256 bytes of your data, read with 03 and written with 02, one address byte. To
test an SPI memory driver or preload data for another board.

```sh
esc new spi-memory my-project
esc simulate my-project
```

```text
other end: a model of an SPI controller in mode 0 at 397 kHz, which also checks MISO's timing
  1. read from 16: 4A 41 4E 45
  2. write 11 22 from 255
  3. read from 255: 11 22
  4. write, its last byte cut off 33 44 from 32, 5 bits of the last byte
  5. send 9F 00 00: FF FF FF
  the chip's memory from 0: 22
  the chip's memory from 32: 33 00
  the chip's memory from 255: 11
```

| To set | At first | |
| --- | --- | --- |
| `clock_hz` | 25,000,000 | the chip's clock, 25,000,000 to 50,000,000 |
| `sck` | 4 | pin: the controller's clock; input |
| `mosi` | 5 | pin: data from the controller; input |
| `miso` | 6 | pin: data to the controller, let go when CS_n is high; push-pull |
| `cs` | 7 | pin: CS_n, low during a frame; input |
| `mode` | 0 | the SPI mode; 0 and 3 are one program, 1 and 2 another, 0 to 3 |
| `contents.bin` | | its first 256 bytes |

**A mistake.** The controller's clock is set to 600 kHz. The program's own edges are still on time, and the answer
comes too late.

```text
peer.mismatch: peer.json: step 1, byte 1, 49.64 us
  expected 4A
  found    FF
```

The timing is `CHECKED` in both runs. To put it right: 416 kHz at most, or `esc set FOLDER clock_hz=50000000`, which
allows 833 kHz.

- SCK up to a 60th of the chip's clock, 416 kHz at 25 MHz; in modes 1 and 2 a 76th.
- CS_n at least 1 us before the first edge, and high for 4 us between frames.
- No status register, no write enable, no identification: 05, 06 and 9F get no answer.
- What is written is lost when the chip is stopped.

## I2C controller

Reads and writes one register at a time in a device on an I²C bus, as its host tells it. To read a sensor, write a
device's registers or find out whether a device answers.

```sh
esc new i2c-controller my-project
esc simulate my-project
```

```text
other end: a model of an I2C device at 0x42, which holds the controller to Fast mode's timing
  1. 0x42 read register 5: A A A, 5A
  2. 0x42 write C3 to register 2: A A A
  3. 0x42 read register 2: A A A, C3
  4. 0x43 read register 5: N N N, FF
  5. 0x42 read register 0: A A A, 10
```

| To set | At first | |
| --- | --- | --- |
| `clock_hz` | 25,000,000 | the chip's clock, 6,000,000 to 50,000,000 |
| `scl` | 2 | pin: the bus's clock; open-drain |
| `sda` | 3 | pin: the bus's data; open-drain |
| `speed_khz` | 400 kHz | the fastest the bus may be clocked; 400 kHz or 100 kHz |

**A mistake.** The device is a Standard-mode part, and the controller runs in Fast mode.

```text
peer.mismatch: peer.json: the bus's timing
  expected within UM10204's limits
  found    t=321: tHD;STA 20.0 ticks < 100.0
```

The timing is `CHECKED` in both runs. To put it right: `esc set FOLDER speed_khz=100`

- One byte a command.
- 400 kHz needs a clock of 23 MHz or more.
- One controller on the bus: it does not arbitrate.
- If the clock stays low for 100 us it lets go, reports 0xEE and stops until its host starts it again.

## Infrared receiver

Decodes the NEC code of a remote control behind a receiver module: address, command and repeat. To read a remote
control.

```sh
esc new ir-receive my-project
esc simulate my-project
```

```text
other end: a model of an NEC remote at 100% of its speed, through a receiver module
  1. a frame, address 0x04, command 0x08: 0x04: 0x08
  2. a repeat code: repeat
  3. a damaged frame, address 0x04, command 0x09: nothing reported
  4. a frame, address 0x1234, command 0xC3: 0x1234: 0xC3
```

| To set | At first | |
| --- | --- | --- |
| `clock_hz` | 25,000,000 | the chip's clock, 1,000,000 to 50,000,000 |
| `ir` | 1 | pin: the module's output, low during a burst; input |

**A mistake.** The remote's clock is 20% fast.

```text
peer.mismatch: peer.json: step 1, the report, 69719.08 us
  expected 0x04: 0x08
  found    nothing
```

The timing is `CHECKED` in both runs. To put it right: nothing on the chip's side: this is outside what receivers of
this code accept, and the program drops it as they do.

- NEC frames of 32 bits alone.
- It needs the module: it does not remove the 38 kHz carrier.
- A frame whose check does not fit is dropped without a word.

## LED chain

Drives a chain of WS2812B LEDs: a first colour, and a step that is added from LED to LED. To light an LED strip or
test a chain of NeoPixels.

```sh
esc new led-chain my-project
esc simulate my-project
```

```text
other end: a model of a WS2812B chain, which also checks each pulse against the datasheet
  1. 3 LEDs from 00FF10, each 000001 more: 00FF10 00FF11 00FF12
  2. 1 LED from 800000, each 000000 more: 800000
  3. 0 LEDs from FFFFFF, each 000000 more: none lit anew
```

| To set | At first | |
| --- | --- | --- |
| `clock_hz` | 50,000,000 | the chip's clock, 23,000,000 to 50,000,000 |
| `data` | 0 | pin: to the first LED's data input; push-pull |

**A mistake.** The colours are expected as red, green, blue.

```text
peer.mismatch: peer.json: step 1, LED 1, 408.00 us
  expected FF0010
  found    00FF10
```

The timing is `CHECKED` in both runs. To put it right: these LEDs take green first.

- A colour and a step, and no picture of single LEDs.
- 3.3 V is below what an LED at 5 V is promised to read as high: put a level shifter between.
- The LEDs' supply is not the chip's.
- Below 44.75 MHz the second checker finds no proof for it.

## Logic analyser

Records every change on the pins you choose, each with its tick, and drives nothing. To record signals, see what a bus
does or measure the time between edges.

```sh
esc new logic-analyser my-project
esc simulate my-project
```

```text
other end: eight wires whose levels change at the times given
  1. 10 us later 0E: recorded 0E at 30.08 us
  2. 2 us later 0C: recorded 0C at 32.08 us
  3. 5 us later 8C: no record
  4. 700,000 us later 8F: recorded 8F at 700,037.08 us
```

| To set | At first | |
| --- | --- | --- |
| `clock_hz` | 25,000,000 | the chip's clock, 1,000,000 to 50,000,000 |
| `watch` | 0x0F | the pins whose changes are recorded, pin 0 lowest, 0x01 to 0xFF |
| `records` | 256 | how many records fit; then it stops, 2 to 256 |

**A mistake.** Only pin 0 is watched, and a change of pin 1 is expected in the record.

```text
$ esc set my-project watch=0x01
$ esc simulate my-project
peer.mismatch: peer.json: step 2, the record, 32.00 us
  expected 0C
  found    none
```

The timing is `CHECKED` in both runs. To put it right: `esc set FOLDER watch=3`

- 256 records at most: the first is the levels at the start, and one more is used every 2^24 ticks, 0.67 s at 25 MHz.
- A record has the levels of all eight pins, but only a change on a watched one makes it.
- Inputs are 3.3 V.

## I2C timing monitor

Listens to an I²C bus between other devices and reports each pulse or data change that is too short. To check an I²C
bus's timing or find a clock pulse that is too short.

```sh
esc new i2c-monitor my-project
esc simulate my-project
```

```text
other end: an I2C bus between other devices, one clock pulse a step
  1. low 6,500 ns, setup 1,000, high 4,200: nothing reported
  2. low 6,500 ns, setup 1,000, high 4,000: nothing reported
  3. low 6,500 ns, setup 1,000, high 3,980: reported high 3,980 ns
  4. low 6,500 ns, setup 1,000, high 4,200: nothing reported
  5. low 6,500 ns, setup 220, high 4,200: reported setup 220 ns
  6. low 6,500 ns, setup 1,000, high 4,200: nothing reported
```

| To set | At first | |
| --- | --- | --- |
| `clock_hz` | 50,000,000 | the chip's clock, 20,000,000 to 50,000,000 |
| `scl` | 0 | pin: the bus's clock; input |
| `sda` | 1 | pin: the bus's data; input |
| `high_ns` | 4,000 ns | the least time that SCL has to be high, 100 ns to 100,000 ns |
| `low_ns` | 4,700 ns | the least time that SCL has to be low, 100 ns to 100,000 ns |
| `setup_ns` | 250 ns | the least time from a change of SDA to SCL's rise, 20 ns to 100,000 ns |
| `period_ns` | 10,000 ns | the least time from one rise of SCL to the next, 100 ns to 500,000 ns |

**A mistake.** A clock pulse of 3,980 ns is expected to pass. Standard mode asks for 4,000.

```text
peer.mismatch: peer.json: step 3, the report, 51.84 us
  expected nothing
  found    high
```

The timing is `CHECKED` in both runs. To put it right: the bus has to change.

- It measures in whole ticks: what is short by less than one, 20 ns at 50 MHz, may pass.
- It reports four limits, and says nothing about what is sent.
- While its host is slow, violations are counted and only the first is described.

## A signal of your own

Sends words from its host as pulses on one wire, as a table of your own describes them. To send a remote control's
code that no library has or make a one-wire signal from its timing.

```sh
esc new own-signal my-project
esc simulate my-project
```

```text
other end: a receiver of 16 bits, each a pulse and a gap, 20% either way
  1. sent A53C, received A53C
  2. sent 0001, received 0001
```

| To set | At first | |
| --- | --- | --- |
| `clock_hz` | 25,000,000 | the chip's clock, 1,000,000 to 50,000,000 |
| `table.json` | | the signal: its pulses, and the order in which a word becomes them ([what a table can say](18-PROTOCOLS-AS-DATA.md#what-a-table-can-say)) |

**A mistake.** The table sends the lowest bit first, and the receiver is built for the highest.

```text
peer.mismatch: peer.json: step 1, the word
  expected A53C
  found    3CA5
```

The timing is `CHECKED` in both runs. To put it right: `"order": "msb"` in `table.json`, or the receiver's `order`.

- It sends on one wire and waits for nothing but its host: an answer is beyond a table.
- Three instructions, 12 ticks, are the least for a bit.
- The receiver in the project knows pulses that are followed by a gap, and not a Manchester code.

## I2C controller from a contract

Reads and writes one register at a time, with a program made for the timing that you write down for both sides of the
bus. To talk to a device that is slower than the standard allows or find out what an I²C bus can still do.

```sh
esc new i2c-contract my-project
esc simulate my-project
```

```text
other end: the device of the contract, as slow as it may be, and a judge of every rule
  1. 0x42 read register 5: A A A, 5A; rules kept
  2. 0x42 write C3 to register 2: A A A; rules kept
  3. 0x42 read register 5, each clock held 5 us: A A A, A7; rules kept
  4. 0x43 read register 5: N N N, FF; rules kept
  5. 0x42 read register 5, the clock never let go: gives up; rules kept
```

| To set | At first | |
| --- | --- | --- |
| `clock_hz` | 25,000,000 | the chip's clock, 20,000,000 to 50,000,000 |
| `scl` | 2 | pin: the bus's clock; open-drain |
| `sda` | 3 | pin: the bus's data; open-drain |
| `contract.json` | | what each side of the bus owes the other, each rule with its bound and source ([contracts](28-CONTRACTS.md)) |

**A mistake.** The contract asks for the reply within 100 ns of the STOP. The program is made and is on time at its
pins, and the host gets its word later.

```text
peer.mismatch: peer.json: step 1, the rule controller.reply, 133.28 us
  expected max 100 ns
  found    3 ticks, 120 ns
```

The timing is `CHECKED` in both runs. To put it right: a reply time that the judge has seen kept, as 2 us.

- One byte a command.
- One controller on the bus: it does not arbitrate.
- A contract that no such program can keep is refused with the rule that stands in the way.
- The steps show that the rules are kept in these transactions, and not in every one.
