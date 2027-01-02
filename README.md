# Escapement

**A protocol chip that is never late, and keeps talking when its program stops.**

[Playground](https://parthdoom.github.io/escapement/#play) ·
[Write-up](docs/00-WRITEUP.md) ·
[Verification](docs/04-VERIFICATION.md) ·
[Bench](https://parthdoom.github.io/escapement/fpga/) ·
[Paper](paper/escapement.pdf)

Firmware that bit-bangs a protocol keeps its timing by being fast enough. When an interrupt or a slow branch gets in
the way, the edge goes out late and nothing reports it. On Escapement a program never drives a pin. It queues an
event, a set of pin levels with a 32-bit deadline counted in ticks of the chip's clock, and the hardware applies the
event on the clock edge the deadline names. If the deadline has already passed, the chip refuses the event, stops the
program, releases its pins and records the instruction and the tick.

![An edge booked on time and a late one refused](docs/img/late-edge.svg)

Since an edge is fixed before it happens, a second copy of the program can queue the same edges. This
[understudy](docs/32-UNDERSTUDY.md) runs one tick behind the first copy, and when that copy is stopped, crashes or is
swapped for a new build, the understudy drives the pins from that clock edge on. The device at the other end gets the
rest of its byte on time. Because two identical copies share the program's own mistakes, a pair can also run [two
independently written programs](docs/32-UNDERSTUDY.md#two-programs).

![A program stopped in the middle of a byte, with and without a second copy](docs/img/takeover.svg)

The chip has no UART, I²C or USB block. Its 113 programs, a library of 107 and six from the [third held-out
round](heldout/round3/RESULTS.md), implement [67 protocols](docs/31-PROTOCOLS.md), among them I²C, SPI, CAN, Modbus,
SWD, USB and 10BASE-T Ethernet. Another protocol is another program, loaded over SPI.

## Architecture

```mermaid
flowchart LR
    Host[Host SPI] <--> Store[Program store<br/>1,024 instructions] --> Core[4-context<br/>barrel core]
    Core --> Q[Event queues] --> Pins[13 protocol pins]
    Pins --> Core
    Pins <--> Units[Line unit<br/>Capture unit<br/>Bus monitor]
    Q --> Units
    Core <--> Tape[Tape<br/>256 data words]
    Units <--> Tape
    Host <--> Tape
```

Four hardware contexts issue in a fixed barrel, one instruction each every four ticks. A program's timing can
therefore be worked out from its own code whatever its neighbours run, and the host can [replace one
program](docs/12-HOST-PROTOCOL.md#live-reload) while the others carry on. A context can take an idle neighbour's slots
and issue every two ticks. That is still slower than an RP2040 PIO state machine, which issues every tick and reaches
higher bit rates.

Three units work beside the contexts:

- The **line unit** handles bits that come faster than a program can. It does NRZI, Manchester, bit stuffing, CRC and
  clock recovery under the program's control.
- The **capture unit** timestamps pin changes onto the tape, a 256-word memory shared by the programs and the host.
- The **bus monitor** checks the intervals between edges against programmed limits.

An understudy occupies one of the four contexts. A program can have one if it uses a single context, fits in one
256-instruction page of the program store, and leaves the capture unit and the bus monitor alone. That holds for 92 of
the 113.

The layout is 1.23 mm², 8 × 4 Tiny Tapeout tiles in IHP's 130 nm SG13CMOS5L process, with 42,654 standard cells and
two SRAMs. It is [signed off](docs/03-PHYSICAL-DESIGN.md) at 50 MHz and closes at 61.8 MHz in the slow corner. On
a 25 MHz clock it draws an estimated 1.58 mW while a program sends over a UART. On the bench's FPGA, a Tang Primer
25K, the same RTL uses 15,043 LUTs, 5,226 flip-flops and three block RAMs, and runs at 50 MHz.

## New protocols

**Writing a program.** A transmitter can be written as a [table of symbols and durations](docs/18-PROTOCOLS-AS-DATA.md),
which is turned into a program. Receivers and two-way buses are written in [assembly](docs/14-FIRMWARE-GUIDE.md). Before
a program runs, [`escert`](docs/33-CERTIFICATES.md) follows every path through it, for any input, and certifies a lower
bound on how early each event is queued. All 113 programs certify.

**Protocols drawn at random.** To see how the chip does on protocols it was not designed for, we listed 24 with public
specifications and drew [eight at random](heldout/RESULTS.md), sealing the draw under a committed hash before any of
them was written. All eight fit without a change to the chip, among them a MIL-STD-1553B terminal, an S/PDIF
transmitter and an M-Bus slave. So did the other sixteen in a [second round](heldout/round2/RESULTS.md). Later
reviews against the specifications found mistakes in four of the eight and thirteen of the sixteen that their own tests
had passed. All are fixed, and [second judges](heldout/judges/README.md) for the sixteen catch each of the thirteen as
it was handed in.

With the hardware final, we published a [pool of twelve more](heldout/round3/README.md), and a public random number of
the next day picked six: Apple Desktop Bus, the DS1302 clock chip, Silicon Labs' C2, UNI/O, ZX Spectrum tape and an NFC
reader's transmitter. An AI assistant that had never seen the project drafted them, in a round led by the authors of
the second. [All six run](heldout/round3/RESULTS.md) on the chip's Verilog and on the FPGA, each against a live other
end, and each went on through 20 of 20 stops of its driving copy in the middle of an exchange.

**Programs from Verilog.** A program can also be made from [a chip's source](docs/34-CHIPS-FROM-VERILOG.md). Four chips
that others designed, an I²C register chip, an SPI PWM driver, an infrared receiver and a 74HC595, were translated this
way, and on the FPGA each program's pins equalled its original's for 12 million steps. The I²C chip keeps up with a bus
of 20 kHz. Of 511 published Tiny Tapeout designs, 175 became programs that matched them for 1,500 steps in simulation,
and most of the others need more pins or more logic.

**A protocol of our own.** [Pallet](docs/35-PALLET.md) is a control link for a motor on one wire, with a command and its
answer every 15 µs at 12.5 Mbit/s, the highest rate at which the line unit sends. Each command starts on its own tick
for any input. On the FPGA the link and its speed regulator went on through 252,150 stops in 104 million beats, 125,716
of them of a copy that drove. With the understudies switched off, each of 40 stops ended the control.

## Evidence

| Property | Established by |
| --- | --- |
| No queued event is ever past its deadline, and a due event reaches the pin registers on its tick | Unbounded proof over every program and reachable state |
| Each of the 53 instructions does what the specification says | Induction against a checker written from the specification |
| The pins are the same whichever copy of a pair drives them | Unbounded proof for copies started together; 12,000 takeovers recorded tick by tick on an FPGA without a difference |
| The RTL is the specified machine | Lockstep with a simulator written separately from the same specification: every instruction and every pin, over random programs and the library |
| The layout is the RTL | Sequential equivalence, for the routed netlist and for one extracted from the GDS |

- **Bugs planted in the RTL.** A proof can pass because it says nothing, so we planted 261 bugs, and each makes its
  proof fail.
- **Mistakes planted in the programs.** The chip refuses a late edge whatever `escert` says. To test `escert` itself,
  we changed the library's waits, delays and branches in [1,023 places](docs/33-CERTIFICATES.md#how-far-to-trust-it),
  one at a time. Many such changes send the wrong thing on time, and `escert` judges only the timing. It certified 757
  of them, and none of those could be made to miss a deadline. For 233 it produced a run that faults, and 33 it could
  not settle.
- **Other people's decoders.** sigrok, Wireshark, IRMP, rtl_433 and others read the pins of [86 of the library's
  programs](docs/31-PROTOCOLS.md#outside-decoders).
- **Recordings.** Those of [21 real devices](docs/31-PROTOCOLS.md#recordings-of-real-devices) are played against the
  programs and their bus models.

## On the bench

The RTL ran on the FPGA with real devices from 27 December 2026 to 2 January 2027. In the runs below the copy that
drives the pins was stopped or swapped while it worked, and the other took over. To compare, we also stopped programs
with the understudy switched off:

| At the other end | Takeovers | Result | Understudy switched off |
| --- | --- | --- | --- |
| [ESP32's I²C controller](fpga/esp32/README.md) | 1,000, and 500 live updates | 138,176 transfers, no error | 38 of 40 stops broke a transfer |
| ESP32's CAN controller, up to 1 Mbit/s | 2,946 | 3,000 of 3,000 frames right | 52 of 52 stops cut a frame off |
| [Laptop, 10BASE-T](fpga/tangprimer25k/README.md#ethernet) | 100, one inside each frame | 100 of 100 frames whole | 30 of 30 stops cut a frame off |
| [Chrome, a web page over 10BASE-T](fpga/tangprimer25k/README.md#a-web-page) | 80, one inside each frame | 80 of 80 frames whole | 24 of 24 stops cut a frame off |
| Pico's UART, [two independently written programs](docs/32-UNDERSTUDY.md#two-programs) | 1,777, and 5,731 crashes of one program | 80,002 bytes, none lost | 707 of 707 crashes lost a byte |
| [W25Q32 flash chip](fpga/esp32/README.md#a-flash-chip-a-display-and-a-keyboard-28-december-2026) | 264 | 32 KB erased, written and read, no byte wrong | 16 of 16 stops broke a page |
| [24C256 EEPROM](fpga/esp32/README.md#an-eeprom-1-january-2027) | 384 | 4 KB written and 256 bytes read, none wrong | 16 of 16 stops broke a page |
| Laptop and OLED, the chip as USB keyboard and display driver at once | 67 in each program | 67 characters typed and drawn, all right | typing and drawing ended at the stop |

A faulty program can be found and replaced the same way while its device goes on. An EEPROM program that loses a clock
when an unrelated pin moves ran in silence beside the corrected one. The chip flagged the difference, a trap in the
silent copy showed the lost clock, and the corrected program took its place and then the pins. In six such repairs none
of the ESP32's 128,258 transfers was wrong. Under the same traffic the faulty program alone broke 329 of 15,269. [How it
is done](docs/32-UNDERSTUDY.md#finding-and-repairing-a-fault-in-use)

The chip also:

- sent 14,000 CAN frames on a wire shared with the ESP32 and a third controller, all received right, 4,000 of them
  through a takeover;
- typed as a low-speed and a full-speed USB keyboard through 1,984 takeovers;
- debugged both cores of an RP2040 over SWD: halted them, stepped them and stopped them at a breakpoint;
- drove DOOM's display and sound;
- ran projects that [`esc deploy`](docs/36-PROJECTS.md#on-a-board) had loaded, every answer as in the simulator, and was
  loaded, started and fed by an ESP32 through the [C library](fpga/esp32/README.md#the-c-host-2-january-2027), 4,328
  bytes without an error;
- recorded for [PulseView](docs/17-INSTRUMENT.md#live-in-pulseview), [learned a remote's protocol](docs/20-LEARN.md)
  from a recording and sent it, and [found the shortest clock](docs/20-LEARN.md#asking-a-device) an I²C device still
  answers to.

## Use it

- **Try it in your browser.** [Try a peripheral](https://parthdoom.github.io/escapement/#try): [twelve of
  them](docs/37-TEMPLATES.md), from an EEPROM on someone's I²C bus to a signal of your own. Change its address or its
  bytes, see what the other end sees, and download the project.
- **Use it from Python.** [Projects](docs/36-PROJECTS.md): the package `escapement` is built from this repository as a
  wheel, and its command `esc` builds, checks and simulates the same project on any machine with Python.
- **Connect a board.** [`esc deploy`](docs/36-PROJECTS.md#on-a-board) takes a project to the [FPGA
  bench](fpga/tangprimer25k/README.md), and [bring-up](docs/16-BRING-UP.md) is for a Tiny Tapeout demo board. From a
  microcontroller, a [C library](docs/36-PROJECTS.md#from-c) of 2 KB runs the chip.

## Run it

The [playground](https://parthdoom.github.io/escapement/#play) runs the assembler, `escert` and the simulator in the
browser. Locally, with Python 3.10 or later, GNU Make and Icarus Verilog 13:

```sh
python -m pip install -r test/requirements.txt
make quickstart      # assemble, certify and simulate a UART transmitter, then run it on the RTL
make rerun           # a slice of six checks, each beside its published result
python scripts/replay.py    # three transfers that fail, the same three protected, and a repair in use, from recordings
```

`make quickstart` needs nothing else, and `replay.py` only Python and PyYAML. The outside decoders that `make rerun`
calls, and pytest-xdist, without which its software tests use one core, are in the [dev
container](.devcontainer/Dockerfile), which a GitHub Codespace opens with.

The [tutorial](docs/30-TUTORIAL.md) takes a protocol the library does not have from an empty file into the chip.
[Bring-up](docs/16-BRING-UP.md) loads programs on a board, and the [results
page](https://parthdoom.github.io/escapement/#results) links the latest run of every check.

## Authors

parthDOOM, Pranav Jasoliya, Samhita Patil, Gahan Makwana and Dhruv Shah.

AI coding assistants were used as drafting tools for RTL, software, tests and prose, for layout trials, and to
condense specifications, under human specification and review. All architectural, verification and sign-off decisions
belong to the authors, and correctness is anchored in solver proofs, third-party decoders and real hardware. [How AI
was used](docs/29-AI-USE.md) lists what the assistants did, what the authors decided, the independent checks, and the
faults they caught.

## Licence

[Apache-2.0](LICENSE) for the design, software, documentation, paper, pictures and video. The memory macros in
[`macro/`](macro/) are IHP's, also Apache-2.0. The device recordings in
[`sw/tests/data/sigrok/`](sw/tests/data/sigrok/README.md) come from sigrok-dumps and are in the public domain.
