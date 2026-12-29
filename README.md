# Escapement

**A protocol chip that is never late, and keeps talking when its program stops.**

[Playground](https://parthdoom.github.io/escapement/#play) ·
[Write-up](docs/00-WRITEUP.md) ·
[Verification](docs/04-VERIFICATION.md) ·
[Bench](https://parthdoom.github.io/escapement/fpga/) ·
[Paper](paper/escapement.pdf)

Firmware that bit-bangs a protocol keeps its timing by being fast enough, and when an interrupt or a slow branch gets
in the way, the edge goes out late with nothing to report it. On Escapement a program never drives a pin. It queues an
event, a set of levels with a 32-bit deadline, and the hardware applies the event on the clock edge the deadline
names. If the deadline has already passed, the chip refuses the event, stops the program, releases its pins and
records the instruction and the tick.

![An edge booked on time and a late one refused](docs/img/late-edge.svg)

Since an edge is fixed before it happens, a second context can hold the same edges. This
[understudy](docs/32-UNDERSTUDY.md) runs the program one tick behind the first copy, and when that copy is stopped,
faults or is swapped for a new build, the understudy's events reach the pins from the same clock edge. The device at
the other end gets the rest of its byte on time.

![A program stopped in the middle of a byte, with and without a second copy](docs/img/takeover.svg)

The chip has no UART, I²C or USB block. The library's 107 programs implement [61 protocols](docs/31-PROTOCOLS.md),
among them I²C, SPI, CAN, Modbus, SWD, USB and 10BASE-T Ethernet, and another protocol is another program, loaded over
SPI.

## Architecture

```mermaid
flowchart LR
    Host[Host SPI] <--> Store[Program store<br/>1024 x 32] --> Core[4-context<br/>barrel core]
    Core --> Q[Event queues] --> Pins[13 protocol pins]
    Pins --> Core
    Pins <--> Units[Line unit<br/>Capture unit<br/>Bus monitor]
    Q --> Units
    Core <--> Tape[Tape<br/>256 x 32]
    Units <--> Tape
    Host <--> Tape
```

Four contexts issue in a fixed barrel, one instruction each every four ticks, so a program's timing can be worked out
from its own code whatever its neighbours run. A context can take an idle neighbour's slots and issue every two ticks.
That is still slower than an RP2040 PIO state machine, which issues every tick and reaches higher bit rates.

Bits that come faster than a program can handle go through the line unit, which does NRZI, Manchester, bit stuffing,
CRC and clock recovery under the program's control. The capture unit timestamps pin changes onto the tape, and the bus
monitor checks the intervals between edges against programmed limits.

The host can [replace one program](docs/12-HOST-PROTOCOL.md#live-reload) while the others run.

Before a program runs, `escert` follows every path through it, for any input, and certifies a lower bound on how early
each event is queued. All 107 library programs certify.

An understudy occupies one of the four contexts. It can share the line unit with the copy it follows, but not the
capture unit or the bus monitor, so programs that use those run without one.

The layout is 1.23 mm², 8 × 4 Tiny Tapeout tiles in IHP's 130 nm SG13CMOS5L process, with 42,654 standard cells and
two SRAMs. It is [signed off](docs/03-PHYSICAL-DESIGN.md) at 50 MHz and closes at 61.8 MHz in the slow corner. Sending
a UART at 25 MHz, it draws an estimated 1.58 mW. On the bench's FPGA, a Tang Primer 25K, the same RTL uses 15,043
LUTs, 5,226 flip-flops and three block RAMs, and runs at 50 MHz.

## Evidence

| Property | Established by |
| --- | --- |
| No queued event is ever past its deadline, and a due event reaches the pin registers on its tick | Unbounded proof over every program and reachable state |
| Each of the 53 instructions does what the specification says | Induction against a checker written from the specification |
| The pins are the same whichever copy of a pair drives them | Unbounded proof for copies started together; 12,000 takeovers recorded tick by tick on an FPGA without a difference |
| The RTL is the specified machine | Lockstep with an independent simulator, on every commit and every pin |
| The layout is the RTL | Sequential equivalence, for the routed netlist and for one extracted from the GDS |

258 bugs planted in the RTL each make their proof fail. `escert` is tested rather than proved: of the [timing bugs
planted in the library](docs/33-CERTIFICATES.md#how-far-to-trust-it), none that it certified has faulted. The
programs' pins are also read by decoders from sigrok, Wireshark, IRMP and rtl_433, and recordings of 21 real devices
are played against the programs and their bus models.

On an FPGA the RTL ran every bench between 27 and 29 December 2026. In the runs below the copy that drives the pins was
stopped or swapped while it worked. To compare, we made the same stops with the understudy switched off:

| At the other end | With an understudy | The understudy switched off |
| --- | --- | --- |
| [ESP32's I²C controller](fpga/esp32/README.md) | 1,000 takeovers and 500 live updates in 138,176 transfers, no error | 38 of 40 stops broke a transfer |
| ESP32's CAN controller, up to 1 Mbit/s | 2,946 takeovers, 2,273 of them inside a frame; 3,000 of 3,000 frames right | each of 52 stops cut its frame off |
| [Laptop, 10BASE-T](fpga/tangprimer25k/README.md#ethernet) | 100 of 100 frames of 900 bytes whole, the driving copy stopped in the middle of each | each of 30 stops cut its frame off |
| [Chrome, loading a web page over 10BASE-T](fpga/tangprimer25k/README.md#a-web-page) | 80 of 80 frames captured whole, the driving copy stopped inside each; no part of the four pages sent twice | each of 24 stops cut its frame off |
| The Pico's UART, the pair [two programs written apart](docs/32-UNDERSTUDY.md#two-programs) | 1,777 stops of the program that drove in 40,002 bytes, and 5,731 crashes of one program in another 40,000; every byte received | each of 707 crashes lost its byte |
| [W25Q32 flash chip](fpga/esp32/README.md#a-flash-chip-a-display-and-a-keyboard-28-december-2026) | 264 takeovers while 32 KB were erased, written and read; no byte wrong | each of 16 stops broke its page |
| Laptop, the chip its USB keyboard, and an OLED at once | 67 characters typed and drawn, both driving copies stopped at each; all right | the typing and the picture ended at the stop |

On a CAN wire shared with the ESP32 and a third controller all 14,000 of the chip's frames arrived right, 4,000 of
them through a takeover. As a low-speed and a full-speed USB keyboard the chip typed through 1,984 takeovers. It
debugged both cores of an RP2040 over SWD, and drove DOOM's display and sound. As an instrument it [records for
PulseView](docs/17-INSTRUMENT.md#live-in-pulseview), [learns a remote's protocol](docs/20-LEARN.md) from a recording
and sends it, and [finds the shortest clock](docs/20-LEARN.md#asking-a-device) an I²C device still answers to.

A program can also be made from [a chip's Verilog](docs/34-CHIPS-FROM-VERILOG.md). Four chips that others designed, an
I²C register chip, an SPI PWM driver, an infrared receiver and a 74HC595, were translated this way, and on the FPGA
each program's pins equalled its original's for 12 million steps.

Eight protocols came from a [sealed random draw](heldout/RESULTS.md) over a list of 24 and were written with the chip
frozen. All eight fit, as did the other sixteen in a second round.

## Run it

The [playground](https://parthdoom.github.io/escapement/#play) runs the assembler, `escert` and the simulator in the
browser. Locally, with Python 3.10 or later, GNU Make and Icarus Verilog 13:

```sh
python -m pip install -r test/requirements.txt
make quickstart      # assemble, certify and simulate a UART transmitter, then run it on the RTL
make rerun           # a slice of six checks, each beside its published result
```

The [tutorial](docs/30-TUTORIAL.md) takes a protocol the library does not have from an empty file into the chip.
[Bring-up](docs/16-BRING-UP.md) loads programs on a board, and the [results
page](https://parthdoom.github.io/escapement/#results) links the latest run of every check.

## Authors

parthDOOM, Pranav Jasoliya, Samhita Patil, Gahan Makwana and Dhruv Shah.

AI coding assistants were used strictly as drafting tools for RTL, software, tests and prose, under human
specification and review. All architectural, verification and sign-off decisions belong to the authors, and
correctness is anchored in solver proofs, third-party decoders and real hardware. [How AI was used](docs/29-AI-USE.md)
details the division of work, the independent checks, and the faults they caught.

## Licence

[Apache-2.0](LICENSE) for the design, software, documentation, paper, pictures and video. The memory macros in
[`macro/`](macro/) are IHP's, also Apache-2.0. The device recordings in
[`sw/tests/data/sigrok/`](sw/tests/data/sigrok/README.md) come from sigrok-dumps and are in the public domain.
