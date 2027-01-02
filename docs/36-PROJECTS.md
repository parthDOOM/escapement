# Projects

A project is a folder that says what a device on the wire has to do and what its other end has to see. The package
`escapement` builds the chip's program from it, checks the program's timing for every input, and runs it in the
simulator against a model of the other end. It needs Python 3.10 or later and PyYAML, and neither a checkout nor
hardware. With a [board](#on-a-board), the same project runs in the chip's logic, against a real receiver.

```sh
python scripts/sdk.py build dist              # in a checkout: the wheel
python -m pip install dist/*.whl
esc new uart-send my-uart                     # anywhere
esc simulate my-uart
```

```text
my-uart: uart-send at 25 MHz
  build      19 words, image 5c85fc88ff398b7d
  timing     CHECKED: context 0 CHECKED, every event 9 ticks ahead or more
  admission  ADMITTED
  other end  PASS: a model of a UART receiver, 8N1 at 115,200 baud
    1. sent 48 69 21, received 48 69 21
    2. sent 00 FF 80 A5, received 00 FF 80 A5
```

The same runs [in the browser](https://parthdoom.github.io/escapement/#try), where a project can be changed and
downloaded as a file for this command.

[The templates](#the-templates) · [An EEPROM](#an-eeprom) · [The files](#the-files) · [What the answers
mean](#what-the-answers-mean) · [In one file](#in-one-file) · [On a board](#on-a-board) · [From Python](#from-python)
· [From C](#from-c) · [The package](#the-package)

## The templates

`esc list` shows them, and `esc list i2c driver` those that fit: by task, name, `--clock`, `--pins` or `--on-board`.
Each makes a project that works, with the other end it needs.

<!-- templates: scripts/sdk.py table -->
| Template | The chip | Pins | Clock, MHz | Second checker | `esc deploy` |
| --- | --- | --- | --- | --- | --- |
| `uart-send` | Sends the bytes that its host gives it, 8 data bits, no parity, one stop bit. | tx 0 | 25 (4 to 50) | admitted | tang-primer-25k |
| `i2c-eeprom` | A 24C02 on someone's I²C bus: 256 bytes of your data, pages of 8, at the address you give it. | scl 2, sda 3 | 25 (20 to 50) | admitted | tang-primer-25k |
| `uart-receive` | Gives its host each byte that arrives, 8 data bits, no parity, one stop bit, and flags one without a stop bit. | rx 1 | 25 (4 to 50) | admitted | no |
| `midi-send` | Sends the MIDI bytes that its host gives it, at 31,250 baud. | tx 0 | 25 (4 to 50) | admitted | tang-primer-25k |
| `spi-memory` | A serial memory on someone's SPI bus: 256 bytes of your data, read with 03 and written with 02, one address byte. | sck 4, mosi 5, miso 6, cs 7 | 25 (25 to 50) | admitted | no |
| `i2c-controller` | Reads and writes one register at a time in a device on an I²C bus, as its host tells it. | scl 2, sda 3 | 25 (6 to 50) | admitted | no |
| `ir-receive` | Decodes the NEC code of a remote control behind a receiver module: address, command and repeat. | ir 1 | 25 (1 to 50) | admitted | no |
| `led-chain` | Drives a chain of WS2812B LEDs: a first colour, and a step that is added from LED to LED. | data 0 | 50 (23 to 50) | admitted | no |
| `logic-analyser` | Records every change on the pins you choose, each with its tick, and drives nothing. | listens to all eight | 25 (1 to 50) | not covered | no |
| `i2c-monitor` | Listens to an I²C bus between other devices and reports each pulse or data change that is too short. | scl 0, sda 1 | 50 (20 to 50) | not covered | no |
| `own-signal` | Sends words from its host as pulses on one wire, as a table of your own describes them. | one, in its table | 25 (1 to 50) | no proof found | no |
| `i2c-contract` | Reads and writes one register at a time, with a program made for the timing that you write down for both sides of the bus. | scl 2, sda 3 | 25 (20 to 50) | admitted | no |
<!-- end of templates -->

The second checker is [a question of its own](#what-the-answers-mean). [Templates](37-TEMPLATES.md) has for each one its
first run, what can be set, a mistake with its message, and its limits.

## An EEPROM

`esc new i2c-eeprom my-eeprom` makes a 24C02 that someone's driver can read and write: 256 bytes from `contents.bin`, at
address 0x51. `peer.json` is the controller. Its six transactions ask at an address where nobody is, read, write, read
back, and write across the end of a page.

```text
$ esc simulate my-eeprom
...
  other end  PASS: a model of an I2C controller in Fast mode, which also checks the bus's timing
    1. 0x50 probe: N
    2. 0x51 read 4 at 16: A A A, 4A 41 4E 45
    3. 0x51 write 01 02 at 16: A A A A
    4. 0x51 read 4 at 16: A A A, 01 02 4E 45
    5. 0x51 write 01 02 03 at 30: A A A A A
    6. 0x51 read 1 at 24: A A A, 03
    the chip's memory from 16: 01 02 4E 45
    the chip's memory from 30: 01 02
```

The target and the controller have an address each, as on a real bus. If only the target's changes, the controller finds
nobody:

```text
$ esc set my-eeprom address=0x52
$ esc simulate my-eeprom
peer.mismatch: peer.json: step 2, acknowledgement 1, 62.24 us
  expected A
  found    N
  next: this step asks 0x51 and the project's target is at 0x52: change one of the two (esc set ... --and-peer sends the steps that expect an answer to the target)
```

The timing is `CHECKED` in both runs. It stays so at 12 MHz as well, where a bus in Fast mode no longer works with this
program, because the chip answers too late for the controller. The template therefore takes 20 to 50 MHz, and
a run against the other end is a check of its own.

An EEPROM made in this way stretches the clock, which a real 24C02 does not do, and forgets what was written when the
chip is stopped. Its program uses the time slots of a second context, which stays off.

An earlier version of this program lost a clock when a pin that it does not use changed at the wrong moment. In a
checkout, `python scripts/replay.py repair` shows [how a host finds that fault and replaces the
program](32-UNDERSTUDY.md#finding-and-repairing-a-fault-in-use) while the controller goes on, from a recording made on
the simulator. On the FPGA six such repairs went on under [128,258 transfers of an
ESP32](../fpga/results/2026-12-31-repair/RUNLOG.md), none of them wrong.

## The files

`project.json` has the template, the chip's clock, its pins and the template's settings. `peer.json` has the other end
and its steps, each with what is expected. Numbers are whole, and bytes are pairs of hexadecimal digits. A field that is
unknown, missing, given twice or out of range is refused by its name, and nothing is rounded: a clock that the program
cannot take is an error and not a near miss.

The expectations are yours. Nothing fills them in from a run, and a run that differs ends with status 1 and the first
byte that is wrong:

```text
peer.mismatch: peer.json: step 1, byte 3, 438.84 us
  expected 20
  found    21
```

## What the answers mean

Each is a separate question, and the record (`--json`) keeps them apart.

| | |
| --- | --- |
| `timing` | [`escert`](33-CERTIFICATES.md) on the exact image: every pin event of each context is queued ahead of its deadline, for any input. It says nothing about what is sent. An image that is not `CHECKED` is not run |
| `admission` | The [small second checker](28-CONTRACTS.md#admission-certificates) on the same image. `UNSUPPORTED` means that the image uses something that it does not cover, `NOT_PROVED` that it found no proof. Neither is a fault of the program |
| `peer` | The steps of `peer.json`, as the other end saw them. `PASS` needs every step, every byte and no fault of the chip |
| `hardware` | `NOT_RUN` after a simulation, `RUN` after a [deploy](#on-a-board), with the board, its image and what was read back, and `SIMULATED` if the board was a simulated one |
| `replacement` | Always `NOT_ASSESSED`. Whether this image may replace one that is running depends on both, and the [host library](32-UNDERSTUDY.md#using-it) checks it when it plans the update |

`esc check --json` is a record that names the project, the image, the clock, the design and the tools by their hashes.
`esc check --against RECORD` fails if any of them is no longer the same. Nothing is taken from an old record.
A command that fails puts the reason into the same object, as `problem`.

`esc` leaves with 0 if all is as expected, 1 if the other end saw something else, 2 if the project is not valid, 3 if
the timing, the admission or the board's design is not established and 4 if the installation, a tool or the board
failed.

## In one file

```sh
esc export my-eeprom --out my-eeprom.esc
esc verify my-eeprom.esc                      # on another machine
esc import my-eeprom.esc copy-of-it
```

The file is a zip with the project, the program and image made from it, the library's source, the certificate if the
image was admitted, and what the other end saw. The same project gives the same bytes on every system. No time, folder
or user name is in it. `--without-data` leaves out the initial data and everything that would show it, and such a file
cannot be verified.

`esc verify` takes nothing in the file on trust. It checks names, sizes and hashes before it unpacks anything, builds
the image again and compares it, checks the timing again, admits the certificate again, and runs the steps again. No
file in it is executed. A project whose other end fails can be exported as well, to keep the failure: it is verified
as what it is, and `esc` then leaves with 1.

- A file that was damaged on its way fails at its hash.
- A file whose manifest was written anew after a change fails where the change matters, as at the image or the run.
- Results made with other tools, or for another version of the chip's design, are not compared. `esc` says which version
  made them, and `esc import` gives the project to check anew.
- A file in which everything was made anew is another valid project. The hashes say that a file is whole, and not who
  made it.

## On a board

| Template | Simulator and browser | Tang Primer 25K with a Pico W |
| --- | --- | --- |
| `uart-send`, `midi-send` | yes | `esc deploy`, with the Pico's UART as the receiver |
| `i2c-eeprom` | yes | `esc deploy`, with MicroPython's I²C controller on the Pico, in Standard mode at 100 kHz |

The chip is the FPGA build of the [bench](../fpga/tangprimer25k/README.md), and a Raspberry Pi Pico W with MicroPython
makes its clock, holds its host port and is the other end of its wires. Nothing is installed on the Pico: `esc` sends
it a [small program](../sw/escapement/bridge.py) that lives in its memory.

```sh
python -m pip install "escapement-sdk[board]"                 # the wheel, with pyserial
esc board tang-primer-25k                                     # the wiring, wire by wire
esc board tang-primer-25k --loaded chip.fs --record my-board.json
esc doctor --board my-board.json --port COM8
esc deploy my-uart --board my-board.json --port COM8
```

`esc doctor` only looks. It opens no port that is not a Pico's, interrupts no program on it, takes no pin and changes no
file. A Pico that is busy is reported as busy.

**The record says what is in the board.** The chip's host port gives a protocol version, and two designs can share
one. So the record names the FPGA image by its SHA-256. An image that we ran is known to the board's profile; for one
that you built, `--is 4.0` says what it holds. A project is made and checked for one design, and `esc deploy` refuses
a board whose record names another before it opens the port. It also refuses an image that is not `CHECKED` and
admitted, a clock at which this FPGA image was not run, and a pin where the board has no receiver.

```text
$ esc deploy my-uart --board my-board.json --port COM8
  image           19 words, 5c85fc88ff398b7d, CHECKED and ADMITTED at 25 MHz
  board           Sipeed Tang Primer 25K Dock with a Raspberry Pi Pico W, holding Escapement 4.0 (20bf9e1e67aa0bfd): ...
  now             the chip runs nothing
  then            reset and stop the chip; write 19 program words and the settings; read the words back; start
  and             send 7 bytes and compare what the board's receiver gets
  taken as given  the board holds the design that its record names: the chip's port does not say
                  the chip's clock is what the Pico's divider makes of its crystal: it is not measured
                  the settings are as they were sent: the chip does not give them back
go on? [y/N]
```

Until the answer, nothing on the board has changed. Then the program and the tape are written and read back, and the
chip starts only if every word is right. The steps of `peer.json` follow. The Pico's own UART decodes the line of a
UART, and MicroPython's controller makes each transaction with an EEPROM. What they receive counts, and not what was
read back. The record has both answers side by side, the board's and the simulator's. The chip goes on running, and
`esc monitor` reads its state, its first fault and its least lead at any time.

If the cable is pulled or an answer does not come, `esc` says what was last confirmed and tries nothing again. The next
`esc deploy` resets the chip and loads everything anew.

These three templates ran [on the bench](../fpga/results/2027-01-02-deploy/RUNLOG.md): every answer of the board equal
to the simulator's, two expectations changed on purpose and both reported at their byte, and a cable pulled in the
middle of a load, after which the next one passed. An EEPROM moved to another address left its old one without an
answer.

[The tests](../sw/tests/test_escapement_board.py) go through all of this on a [simulated
board](../sw/tests/pico_mock.py), which has the chip's host port and the instruction set simulator behind a Pico's
prompt: the refusals, a cable pulled at each step of a load, a memory with a stuck bit, a receiver that gets a wrong
bit, and an EEPROM whose second image has to cover every cell of the first.

## From Python

```python
from escapement import Project, Simulator

project = Project.open("my-uart")
project.check().require_checked()
run = Simulator().run(project)
run.require_expected()
print(run.transactions)
```

The command only calls this library, so both give the same record. [`escapement.deploy`](../sw/escapement/deploy.py) has
`deploy`, `monitor` and `doctor`.

## From C

[`sw/chost`](../sw/chost) is a host for a microcontroller: two files of C99 without a heap or an operating system. You
give it one function that exchanges a frame over SPI, and it has the chip's status, program, tape, mailboxes and first
fault.

```sh
esc header my-uart --name my_uart --out my_uart.h     # refused unless the image is CHECKED and admitted
```

```c
static uint8_t buf[ESC_BUFFER(16)];
esc_host chip;
esc_result r;
if ((r = esc_open(&chip, exchange, NULL, buf, sizeof buf)) || (r = esc_load(&chip, &my_uart, 25000000)) || (r = esc_start(&chip)))
    return r;                                          /* esc_says(r) says what it was */
r = esc_push(&chip, 0, 'H');                           /* ESC_FULL: ask again later */
```

[`example.c`](../sw/chost/example.c) has an `exchange` over four pins. The code cannot repeat the two checks of the
image. Before it sends anything it compares the image's checksum and the clock it was checked for with the clock you
name. Then it asks for the protocol version, writes, reads the program and the tape back, and starts nothing by itself.
It never waits and never tries again: how long a frame may take is up to your function.

| Target | Compiler | Code | Most stack in one function |
| --- | --- | ---: | ---: |
| ESP32 | Espressif's GCC 14.2.0 | 2,037 bytes | 80 bytes |
| RP2040, the Pico | Clang for Cortex-M0+ | 2,518 | 96 |
| RP2350, the Pico 2 | Clang for Cortex-M33 | 2,496 | 80 |

[The tests](../sw/tests/test_chost.py) compile it on a PC and compare it with the Python host: the same bytes for every
command, the same reading of random and of broken answers, a load into buffers from 16 bytes up, a stop at each frame of
a load that fails, and a UART program on the simulated chip. On [an
ESP32](../fpga/esp32/README.md#the-c-host-2-january-2027) it loaded and ran three templates on the FPGA.

Take MISO at SCK's rise or just before it: the chip has [the next bit](12-HOST-PROTOCOL.md) there 2 clock periods later.
The ESP32's own SPI unit looks later than that until `SPI_MISO_DELAY_MODE` is set to half a period.

## The package

It carries copies of the assembler, the checkers, the simulator, the bus models and the templates' programs, as listed
in [`packaged.txt`](../sw/escapement/packaged.txt), with the SHA-256 of each. `esc --version` prints one hash over all
of them, which is the same in a checkout of the same sources. An installed package uses its own copies alone: a file
that is missing or changed is an error, even beside a checkout that has it.

[`scripts/sdk.py`](../scripts/sdk.py) builds the source distribution, makes the wheel from that alone and compares its
contents with the list. Its `try` installs the wheel into an empty environment and goes through what has to work and
what has to fail. CI does this on Linux and Windows.
