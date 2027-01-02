# Escapement: design write-up

A UART at 115,200 baud promises that every bit lasts 8.68 µs. A microcontroller that makes the bits in firmware keeps
the promise on average, and loses it when an interrupt lands badly. The failure is hard to reproduce, and the device
at the other end is usually the first to notice. We have chased enough of these edges to want a chip on which they
cannot happen, for protocols we had not thought of when it was built.

## 1. An edge has a deadline

Each program has a 32-bit deadline register, `tmr`, which holds a tick of the chip's counter. Every event takes its
deadline from it. The bit loop of `uart_tx`:

```asm
bit:
    EMITX TX, LSB, TX         ; pins, bit order, pins to drive: queue the next bit for tick tmr
    ADDT  BIT                 ; move tmr on by one bit, 217 ticks at 25 MHz
    DJNZ  bit
```

A program issues one instruction every four ticks, so the loop takes 12 ticks for a bit that lasts 217. It soon fills
its four-entry queue, and `EMITX` waits for room. From then on the queue sets the pace, and nothing about the loop's
own timing reaches the pin.

**Admission** happens when the instruction commits. The pins an event drives must belong to the context, and the
deadline must be ahead of the current tick and of the last event queued. An event that fails any of these faults the
context: its queue is emptied, its pins are released, and a record keeps the cause, the program counter and the tick.
`SEND`, which launches a packet, is the exception. If its deadline has passed it is dropped, and the program reads that
from a flag, since packet protocols recover from a missing reply but not from a late one.

Deadlines are compared modulo 2³², with less than 2³¹ ticks counting as ahead, so nothing happens when the counter
wraps, every 86 s at 50 MHz.

**Retirement** happens on the clock edge whose tick equals the deadline. Admission has kept every late event out, so
the head of a queue is never past due. The chip still checks, and the proof in section 6 shows that the check can
never fire. At 50 MHz a 32-bit comparison and a pin update do not fit in one 20 ns cycle, so each comparison is made a
cycle early and registered, and a second proof shows that the early answer is always the right one.

The ticks between admission and deadline are the event's **lead**. The chip records the smallest lead of a run, which
lets a measured run be set against the bound certified for its program (section 4). The
[architecture](01-ARCHITECTURE.md) covers the machine in full, and the [semantics](11-SEMANTICS.md) define it cycle by
cycle.

## 2. Four contexts

Each context has a program counter, six 32-bit registers, an event queue and a fixed slot in a four-cycle barrel. A
waiting context keeps its slot and an idle one leaves it empty, so no program can shift another's instructions. That
costs speed: a context starts an instruction every four ticks, 12.5 million a second at 50 MHz, even when it runs
alone. The program store holds 1,024 instructions in four pages of 256. Contexts 0 and 2 are partners, and so are 1
and 3: when one of two partners is off, the other can take its slots, its page, or both.

Eight of the 13 protocol pins are bidirectional and five are split into an input and an output. Each has one owner. On
a pin configured as open-drain an event can only pull low or release, so no program can drive an I²C line high.

A context has four instructions in a low-speed USB bit at 24 MHz, too few to apply NRZI, stuff a bit and update a CRC.
The [line unit](19-LINE-UNIT.md) does that work for one context at a time, on packets that start at a deadline like
any other event. When it receives, it recovers the bit clock, checks the CRC, and records the tick on which the packet
ended, from which the program counts its reply. The [capture unit](17-INSTRUMENT.md) and the [bus
monitor](22-BUS-MONITOR.md) watch pins without a program's help.

Pin timing, refusal, packet coding, capture and bus checks are on the chip. The host, any microcontroller that speaks
SPI mode 0, loads and starts programs over [the host link](12-HOST-PROTOCOL.md) and exchanges data through mailboxes
and the **tape**, a 256-word memory shared by all of them.

The host can also reload one context while the others run. We proved that a running program cannot tell, provided it
does not use the capture unit and shares no pins, data or units with the one being replaced. The host library enforces
those conditions, not the chip.

## 3. When the program stops

An admitted edge is on time, but it is lost if its program ends first: a stop, a reload or a fault empties the queue
and releases the pins in the middle of whatever was being sent. In version 4, the current design, the next context can
hold an **understudy**, a second copy of the program that runs beside the first, the **lead copy**. Contexts 0 and 1
can form such a pair, and so can 2 and 3.

The barrel already runs the understudy's instructions one tick after the lead copy's. If the understudy is also shown
the counter and the inputs of the tick before, it sees exactly what the lead copy saw and repeats it, waits and polls
included, so there is nothing to compare and nothing to resynchronise. The lead copy's pin values pass through one more
register, which delays them by a tick and so lines the two up. The pin multiplexer then chooses between equal values,
and changing its select has no effect on the wire.

A pair's edges reach the pins one tick later, 20 ns at 50 MHz, and it takes two of the four contexts. To be replaced
while it runs, the program also needs a second page. A UART at 25 MHz draws an estimated 2.11 mW with an understudy and
1.58 mW without.

![A pair's pin levels tick by tick, around a stop of the lead copy](img/understudy-ticks.svg)

The copy whose values reach the pins is the driver, and the mailboxes and the tape have to look the same to both. A
word the host pushes reaches the lead copy's mailbox and, one tick later, the understudy's, and the host reads only the
driver's replies. The tape is a single memory that both read, one tick apart, and only the driver writes. They get the
same word unless another context changes it within that tick, so a pair should not share tape words that change with
another context.

The driver changes in one of two ways. If it stops or faults, the other copy drives from that clock edge. To replace
the program, the host stops the copy that does not drive, writes a new build into it, starts it again and asks for a
swap. The chip changes over at the end of a window in which neither copy acted on anything outside itself. The host
picks the window, from 16 to 524,288 ticks, to be longer than any pause inside a transfer. Everything a transfer stores
then comes from one build.

On the FPGA we recorded the pins of a pair on 262,144 consecutive ticks around each of 12,000 stops, crashes and
swaps, half of them with the line unit transmitting. The checksums of every recording matched those of an undisturbed
run. A UART transmitter at 115,200 baud then sent a byte every 4,096 ticks for ten minutes and through 5,905
takeovers, 3,662,605 bytes with none wrong, missing or repeated.

The second copy is also a place to look for a fault. `i2c_eeprom` as released in version 3.4.2 loses a clock when a pin
it does not use changes at the wrong moment. We ran it in silence beside the corrected program, which served an ESP32
at 400 kHz while two such pins moved. The chip flagged that the two differed. A `HALT` written into the silent copy
stopped it where it lost the clock, with the clock high at one look and low at the next in its registers. The corrected
program then took that page and, between two transfers, the pins. Six [such
repairs](32-UNDERSTUDY.md#finding-and-repairing-a-fault-in-use) on the FPGA went on under 128,258 transfers, none of
them wrong. Under the same traffic the faulty program broke 329 of 15,269 alone and 324 of 15,020 when it drove a pair,
so the suspect has to be the silent copy: one that drives can spoil a transfer before anyone knows. `python
scripts/replay.py` replays one such fault, and stops with and without an understudy, from recordings of the
simulator.

If [the host is lost halfway](32-UNDERSTUDY.md#when-the-host-is-lost-halfway) through an update, the driver goes on, and
the next host writes the other copy's whole page and finishes. We cut an installation of 171 words off at each of 206
places on the simulator, and at each of 201 on the FPGA, three times over. Every one was finished and no transfer was
wrong.

All four pages can change under traffic too. On the FPGA [two pairs](32-UNDERSTUDY.md#every-page-changed), each sending
a UART stream to an ESP32, went from one program to another and back while 4,004 pages were replaced, with all 307,596
bytes right. Each restart there needs a pause in its own stream. While the host fed the streams at most 2 ms passed
between two bytes. It stood still 45 times for more than 20 ms, and the streams waited for it.

A lost or doubled store matters most where a command may count only once. We gave a counter on the chip [numbered
commands](32-UNDERSTUDY.md#done-exactly-once) from an ESP32, which asks again when it misses an answer. All 50,800 were
done once and every request was answered, through 8,097 stops of the driving copy. One copy alone left 815 of 10,060
requests without an answer under such stops.

Three things a pair does not cover by itself:

- **Mistakes in the program.** Identical copies share them, as they share the clock. A pair can instead run [two
  independently written programs](32-UNDERSTUDY.md#two-programs), and the chip raises a flag on the tick at which they
  ask for different pins.
- **The tape, once a copy has rejoined alone.** A copy restarted while the other runs may settle up to four ticks, one
  turn of the barrel, away from it, and a hard stop can then lose or repeat a word stored on the tape. `can_tx` builds
  its frame there. In simulation 26 of 960 such stops spoiled a frame, against none of 480 when both copies had
  started together.
- **A store while the understudy drives.** The lead copy makes each store a tick earlier, without effect. If the
  understudy is stopped within that tick, the store is lost. On the simulator we stopped each copy, while it drove, at
  every tick of a test case of 76 programs, 9,699,972 ticks. No stop of the lead copy left a trace; 2,345 of the
  understudy did, in 38 programs, each by the loss of one store. On the FPGA an ESP32 found 11 bytes missing after
  133,690 stops of a memory's driving copy. The program now makes each store twice, and in a night with 809,562 stops
  and 345,674 swaps the ESP32 found none missing ([all three](32-UNDERSTUDY.md#a-store-at-the-takeover)). [A
  report](32-UNDERSTUDY.md#which-copy-may-end) names the stores of a program that can be lost this way. Of the 92
  programs that can have an understudy, 48 have none.

A swap avoids the last two, because it waits for the window.

[The understudy](32-UNDERSTUDY.md) covers its use, its proofs and every measurement, and [D-90 to
D-98](06-DECISIONS.md#the-understudy) the alternatives we rejected.

## 4. Writing a protocol

A transmitter can be a [table of symbols and durations](18-PROTOCOLS-AS-DATA.md), from which `escgen` writes the
program. Receivers and two-way buses are written in [assembly](14-FIRMWARE-GUIDE.md), and the
[tutorial](30-TUTORIAL.md) takes one protocol from an empty file into the chip. Either way
[`escert`](33-CERTIFICATES.md) analyses the assembled image as a timed automaton. It works out which times and
deadlines are possible together at each instruction, and follows both sides of every branch that depends on an input:

```text
$ python -m escert firmware/uart_tx.asm
ctx 0: CHECKED, min_lead >= 9 (41 event sites, 140 states)
```

On every path, for any input, each event is queued at least nine ticks early. When `escert` cannot establish that, it
names the instruction and searches for inputs that make the simulator fault there. All 107 library programs certify.
Because a late `SEND` is dropped and does not fault, a program can certify and still carry the warning MAY DROP, which
says that one of its packets might not go out. Four of the 107 do.

A certificate is for one image at one clock. For the 98 programs that take the clock as a parameter we certified every
integer kHz from 4 to 50 MHz, 3,617,447 images in all. The assembler refuses another 890,651, where a bit time or a
loop no longer fits.

`make_bundle.py` packs the image with its certificate and the simulator's prediction of the run, and the [bring-up
script](16-BRING-UP.md) loads it and compares. The chip folds every commit, every value written to a general register
and every pin change into a 32-bit [digest](13-TAPE-AND-DIGEST.md), so one word read back over SPI compares a whole
run with its prediction.

The same machinery supports further tools:

- [`esclearn`](20-LEARN.md) derives a timing table from a recording. On the bench the chip captured frames of a 433
  MHz remote, replayed from a recording, and the transmitter made from them sent a valid frame for an address the
  remote never sent. [PulseView](17-INSTRUMENT.md#live-in-pulseview) can take such recordings too, as from any logic
  analyser.
- A [probe](20-LEARN.md#asking-a-device) measures an I²C device: it finds the shortest clock phases that the device
  still answers to.
- [Timed contracts](28-CONTRACTS.md) compile I²C and SPI programs from rules on the wire, or return the bound that makes
  a rule unreachable.
- An [admission kernel](28-CONTRACTS.md#admission-certificates) of 337 lines checks a certificate when a program is
  loaded, for a host that does not want to trust `escert`. It accepts 41 of the library's programs.

[`esc`](36-PROJECTS.md) puts these tools behind one command. A project says what a device has to do and what its other
end has to see. `esc` builds the program, certifies it, runs it against a model of that other end, in the browser too,
and takes it to a board. There are [twelve templates](37-TEMPLATES.md), from an EEPROM on someone's bus to a signal of
one's own. The chip's host can be a [C library](36-PROJECTS.md#from-c) of 2.0 to 2.5 KB on a microcontroller.

A program can also start from a chip instead of a specification. [`escrtl`](34-CHIPS-FROM-VERILOG.md) takes the netlist
that Yosys makes of a small design and works out, for every register, its next value from the registers and pins before
the clock edge. One step of the program computes these values and then sets the outputs. `escrtl` writes 500 programs
that differ in what they keep in registers and what on the tape, and takes the one whose longest path is shortest. In a
chip with a clock of its own, the outputs of a step share a deadline, so they change on the same tick whichever path was
taken. Four chips that others designed for Tiny Tapeout, among them an I²C register chip and an SPI PWM driver, matched
their originals in the same FPGA for 12 million steps each. The price is speed: the I²C chip keeps up with a bus of 20
kHz.

We also tried [511 published designs](34-CHIPS-FROM-VERILOG.md#other-published-designs) from 17 Tiny Tapeout shuttles,
on 15 of which we had picked those whose title or description names a protocol or a small logic part. 175 became
programs, and each gave the outputs of its design's netlist for 1,500 steps, in which the outputs of 156 moved. The
author's source also ran for 149 of the 175, and 13 of those simulate differently from their own netlist.

[Pallet](35-PALLET.md) is a protocol of our own, made to use what the chip guarantees. A controller sends a motor a
command over one wire every 15 µs and gets the speed back in the same beat, at 12.5 Mbit/s, the highest rate of the line
unit. Every command starts on its tick for any input, and at both ends an understudy goes on when a program is stopped.

## 5. Protocols we did not choose

In November 2026 we listed 24 protocols with public specifications and drew eight at random. The
[list](../heldout/pool.txt) was committed, and the draw sealed under a hash, before any of the eight was written. The
hardware changed for three more weeks. Those changes are in the history, and none was made for a protocol on the list.
The eight were then written without a change to the chip, the assembler or the simulator. Each was tested against a
model of the far device, and program and model were drafted in separate AI sessions under the authors' supervision and
review.

[All eight fit](../heldout/RESULTS.md), among them a MIL-STD-1553B terminal, an S/PDIF transmitter and an M-Bus slave.
A later audit against the specifications found a fault in four of the programs that the round's checks had missed, and
all four are fixed.

[A second round](../heldout/round2/RESULTS.md) took the other sixteen, so that nothing on the list was left out. All
sixteen fit, certify and pass their cases. One AI session drafted both the programs and their tests, under the authors'
supervision and review, so a review against the specifications followed. It found faults in thirteen programs that their
own tests had passed, and all are fixed. Two programs keep the round's FAIL mark, because some of their tests do not
catch a control the rules require. [Second judges](../heldout/judges/README.md), written after that review with their own
far ends and their rules taken again from the specifications, fail the handed-in version of all thirteen and pass all
sixteen programs as they are now.

[A third round](../heldout/round3/RESULTS.md) came after the hardware was final. We published twelve new tasks with
their briefs on 31 December 2026, and a public random number of the next day, named in advance, picked six: Apple
Desktop Bus, the DS1302 clock chip, Silicon Labs' C2, UNI/O, ZX Spectrum tape and an NFC reader's transmitter. Dhruv
and Gahan, who had led the second round, led this one. An AI assistant that had not worked on the project before
drafted a checker and then the program for each, under the authors' supervision and review. All six certify, match the
RTL in lockstep and run on the FPGA, where a Pico W played the other end and recorded the pins. Each ran there with an
understudy too, and went on through 20 of 20 stops of the copy that drove, in the middle of an exchange. In the
simulator a stop at any tick of a short exchange left no trace.

## 6. Checking it

The machine is defined in one document. The RTL and the simulator were drafted from it in separate AI sessions, under
the authors' supervision and review, and share only the instruction encodings. In
[lockstep](04-VERIFICATION.md#two-implementations-of-one-specification) they must agree on every commit and every pin
on every tick, over random programs and the library's own.

Simulation covers the programs it runs, so the central claims are proved with the program memory left as a free input,
which makes them hold for any program:

- **On time.** No queue head is ever past its deadline, and a due event sets its pin registers on that tick, unless
  the line unit has claimed the pin.
- **Instructions.** Each of the 53 instructions changes exactly the state the specification says, checked at every
  commit against a separate restatement of it.
- **Takeover.** Until the lead copy ends, the understudy's state is the lead copy's of one tick before. Once it ends,
  nothing it did can reach the understudy. The same holds the other way round, until the lead copy loads a word whose
  store was lost, and no store can be lost but the one in section 3.
- **Netlist.** The routed netlist is sequentially equivalent to the RTL, and so is a netlist we extract from the
  finished GDS with tools the flow does not use.

Each kind of check is itself tested with planted faults:

- **Proofs.** A proof can pass because it says nothing, so 261 bugs are planted in the RTL one at a time, and each
  makes its proof fail.
- **Test suites.** They face 1,146 planted faults of their own. Each is either caught or shown, by proof or written
  argument, to change no behaviour.
- **`escert`.** We changed the waits, delays and branches of the library's programs in [1,023
  places](33-CERTIFICATES.md#how-far-to-trust-it), one at a time. Many such changes send the wrong thing on time, and
  `escert` judges only the timing. It certified 757, and no search made one of those fault. For 233 it produced a run
  that faults, and 33 it could not settle.

The chip also watches twelve of the proved properties as it runs, so a manufacturing defect that breaks one is
[reported by name](04-VERIFICATION.md#proof-tripwires).

A mistake in `escert` cannot produce a late edge, because the chip checks every deadline itself and does not consult
it. `escert` is tested and not proved. The tests, reviews of its code and new protocols have turned up [28
cases](33-CERTIFICATES.md#mistakes-found-in-escert-all-fixed) in which it certified something it should not have. All
are fixed, each with a test, and the library was certified again after every fix. One of them had hidden a real fault
in the two Ethernet transmitters.

A mistake in the specification would pass all of this, because the RTL, the simulator and the proofs then agree on it.
So the specification has checks of its own. Four such faults were found and fixed in version 3.4.2, the release before
this one, and two more in version 4. We now also compare the chip with itself, running the same program after a short
wait and a very long one, or after a restart and from reset, where a difference is a fault whatever the document says.

The same trap exists for protocols, where a program and its bus model can share a misreading. So [decoders written by
other people](31-PROTOCOLS.md#outside-decoders) read the pins of 86 of the library's programs, and [recordings of 21
real devices](31-PROTOCOLS.md#recordings-of-real-devices) are held against the programs and models. To allow for the
pads and the board, the library's 182 test cases are [repeated](31-PROTOCOLS.md#slower-pins) with the pins up to three
ticks slower in each direction, and 180 pass. The low-speed USB keyboard tolerates two ticks, or 83 ns, and an SSI
encoder at the limit of its clock none.

[Verification](04-VERIFICATION.md) has every property and the command that checks it, and the [AI-use
page](29-AI-USE.md) lists what the assistants did and what the authors decided.

## 7. On the bench

![The FPGA bench](img/bench-setup.jpg)

The RTL runs on a Tang Primer 25K, with a Pico W in place of the demo board that carries a Tiny Tapeout chip. These are
the runs of 27 December 2026 to 2 January 2027 on version 4:

| Bench | Result |
| --- | --- |
| Library | 107 of 107 programs match the simulator; no measured lead below its certificate |
| Refusal | A late event and a write to a pin the program does not own, both refused at the predicted instruction, neither edge on a pin |
| [Two independently written programs](32-UNDERSTUDY.md#two-programs), one UART | 40,002 bytes through 3,490 stops of either program, 1,777 of them of the one that drove, and 40,000 through 5,731 crashes of one program. None lost. With the second program switched off, each of 707 crashes lost its byte |
| [Four translated chips](34-CHIPS-FROM-VERILOG.md#on-the-fpga-bench) | The program's pins equal to the original's in 12 million steps of each. To test the comparison we changed one cell of an original, in 345 ways: 332 show on the pins, and the other 13 change no output of the netlist either |
| [A faulty program replaced](32-UNDERSTUDY.md#finding-and-repairing-a-fault-in-use) while an ESP32 uses it, six times | 128,258 transfers, none wrong, the same traffic having broken 329 of 15,269 with the faulty program alone |
| [Every page changed](32-UNDERSTUDY.md#every-page-changed) under two UART streams | 4,004 pages replaced in 44 s; 307,596 bytes received right by the ESP32, and all four pages read back |
| [Numbered commands](32-UNDERSTUDY.md#done-exactly-once) from an ESP32, some sent twice | 50,800 commands, each done once, and 91,471 requests, each answered, through 8,097 stops. One copy alone left 815 of 10,060 unanswered |
| [A night of takeovers](32-UNDERSTUDY.md#a-store-at-the-takeover) under the ESP32's transfers, 10.8 hours | 809,562 stops and 345,674 swaps in 91,818,944 transfers, no store missing. One byte was read wrong, in the quarter of the time without stops |
| [Pallet](35-PALLET.md#on-the-bench), our own control link | 104,000,000 beats of 15 µs through 252,150 stops, 125,716 of them of the copy that drove, every drive as the far end worked it out. One run before these failed after 7.6 million beats, with 17 damaged frames. With the second copies switched off, each of 40 stops ended the control |
| [Six protocols drawn from a public pool](../heldout/round3/RESULTS.md#on-the-fpga) | The exchange of each brief with the other end played live, every edge in its place. 120 of 120 runs the same with the driving copy stopped inside. With the understudy switched off, each of 24 stops broke the exchange |
| ESP32: UART, NEC infrared, CAN | Every byte at eight rates up to 921,600 baud; 40 of 40 frames each way; 10,000 frames sent and 9,000 received without an error |
| USB keyboard, low speed | 12 of 12 runs typed exactly; seven of them with 948 takeovers between key reports |
| USB keyboard, full speed | 10 of 10 runs typed exactly at 12 Mbit/s; seven of them with 1,036 takeovers, half of them with a key report still to be sent |
| USB keyboard and OLED at once, all four contexts | 67 characters typed on a laptop and drawn on the display, both driving copies stopped at each: every key and every picture right |
| W25Q32 flash | 32 KB erased, written and read through 264 takeovers, no byte wrong. With the understudy switched off, each of 16 stops broke its page |
| [24C256 EEPROM](../fpga/esp32/README.md#an-eeprom-1-january-2027) | All 32 KB written by the chip and read by an ESP32, and read by the chip byte by byte, none wrong. 4 KB written through 128 stops and 256 bytes read through 256, none wrong. With the understudy switched off, each of 16 stops broke its page. What was stored was still there after all power had been off |
| Listening to an ESP32 | Its SPI traffic with the flash heard right at up to 10 MHz, 746 of 746 frames. Its 400 kHz I²C clock reported as too fast for Standard-mode and within Fast-mode's limits |
| 10BASE-T | 100 of 100 frames of 900 bytes reached a laptop whole, the sending copy stopped inside each, and so did 149 of 149 replies to ping, ARP and UDP. With the understudy switched off, each of 30 stops cut its frame off |
| [Web page](../fpga/tangprimer25k/README.md#a-web-page) over 10BASE-T, the Pico as the server | Chrome loaded four pages, the sending copy stopped inside every frame. The laptop's capture has all 80 frames as they were sent, and no part of a page twice. With the understudy switched off, none of 24 frames arrived, and TCP sent each again |
| SWD | Both cores of an RP2040 halted, their registers read, programs written into their RAM, stepped and stopped at a breakpoint, in 12 of 12 runs, the last 7 of them with a reset at the end and both cores seen to restart. An outside decoder read the 15 accesses that identify a core as the chip did |
| [Projects taken to the board](36-PROJECTS.md#on-a-board) by `esc deploy` | A UART and a MIDI transmitter and an EEPROM, loaded, read back and run against the Pico's UART and I²C controller, every answer as in the simulator. After a cable was pulled in the middle of a load, the next load passed |
| [The C library](../fpga/esp32/README.md#the-c-host-2-january-2027) on an ESP32 as the chip's host | Three programs loaded, started and fed; 4,328 bytes through the mailboxes, none wrong. A load cut off at any of its 63 frames, or with a bit turned over in any of its 28 read-backs, left the chip stopped |

![The keyboard, display and flash bench](img/flash-display-bench.jpg)

[The ESP32](../fpga/esp32/README.md) also found a fault that every earlier check had passed. While `i2c_eeprom` waited
for SCL to fall it compared all eight pins, so a change on an unrelated one could cost it a clock. With two unused
pins floating, 205 of 8,250 transfers failed. The corrected program carried 146,196 transfers without an error: 43,064
at 400 kHz and 8,020 at 100 kHz through takeovers, and 95,112 through live updates.

On 28 December the chip shared [one CAN wire](../fpga/esp32/README.md#a-bus-with-three-senders-28-december-2026) with
the ESP32, which always had its next frame waiting, and a third controller, which sent too in two of the seven runs.
All 14,000 of the chip's frames arrived right at both, 4,000 of them through a takeover. The first attempts lost
frames that the chip had reported as delivered: `can_tx_lu` took another node's error flag for an acknowledgement. It
now watches the bus to the end of the frame and repeats what a node rejects.

The FPGA replaces the chip's SRAM macros and clock gates, so those rest on the gate-level tests and the equivalence
proof. CAN ran on one open-drain wire, without transceivers. The full-speed keyboard was written for this bench and is
not among the 107 library programs. On the wire its replies start 5.7 to 6.3 bit times after the host's packet, where
USB allows 6.5. The [bench page](../fpga/tangprimer25k/README.md) has the wiring and the records of each run.

## 8. Layout

The layout targets IHP's SG13CMOS5L, a 130 nm CMOS process, and takes 8 × 4 tiles of a Tiny Tapeout shuttle.

![The version 4 layout by block](img/die-blocks.png)

| | |
| --- | --- |
| Area | 1724 × 711 µm, 1.23 mm²; 42,654 standard cells, a 1,024 × 32 and a 256 × 32 SRAM; 66.0% utilisation |
| Timing | Signed off at 20 ns at three corners; the slow corner (1.08 V, 125 °C) holds to 16.2 ns, 61.8 MHz |
| Checks | No setup, hold, slew, capacitance, DRC, LVS or antenna violation |
| Power, 25 MHz | 1.58 mW sending a UART and 0.85 mW stopped, against 2.19 and 1.41 mW for version 3.4.2 |
| Power, 40 MHz | 3.73 mW sending 10BASE-T, against 4.54 mW |

Routing limits the design before area does, because only two of the signal layers run horizontally on a layout more
than twice as wide as it is tall. Both SRAMs therefore share a column at the east edge, and the logic is one block
with no macro in its paths. The power figures are from gate-level activity on the routed layout at the typical corner.
Most of the saving comes from clocking registers only when they are written, and from a clock tree of smaller buffers.
[Physical design](03-PHYSICAL-DESIGN.md) covers the floorplan and the flow, and [power](15-POWER.md) how the figures
are measured.

## 9. Earlier work

The RP2040's PIO and TI's PRU keep time by counting instructions. An edge comes out when the program reaches it, so
the timing holds if every path to it takes the right number of cycles, and nothing reports one that does not.

Giving an output a time of its own is older than this chip. XMOS processors have timed ports, and precision-timed
(PRET) machines have deadline instructions. The [ARTIQ](https://m-labs.hk/artiq/manual/rtio.html) system for physics
experiments raises an exception when an output is scheduled in the past, and [timestamp
peripherals](https://doi.org/10.1145/3610579.3611084) have been built from the RP2040's PIO. Delayed lockstep and hot
standby are older still, and keep processors and plant controllers running through a fault. [N-version
programming](https://doi.org/10.1109/TSE.1985.231893) runs independently written versions of a program and compares
them. Escapement brings these together at the pin. The [references](09-REFERENCES.md#earlier-work) give the other
sources.

## 10. Limits

- The guarantee holds at the pin registers. The pads of this process are not characterised, so their delay is outside
  it, and so is the board's.
- A context issues one instruction every four ticks, or every two with its partner's slots. That sets a floor on the
  clock for some protocols (40 MHz for MIL-STD-1553B) and a ceiling on the rate of others.
- Inputs pass a two-tick synchroniser, and a pulse shorter than a tick can be missed.
- One line unit and one bus monitor serve all four contexts, each held by its first user for the run.
- A fault releases the program's pins. Recovering a bus left in the middle of a transaction is the host's job.
- USB and 10BASE-T need external resistors and capacitors, and 10BASE-T its own 40 MHz oscillator to stay within 100
  ppm.

## Documents

| | |
| --- | --- |
| Programming | [Projects](36-PROJECTS.md) and [templates](37-TEMPLATES.md) · [Tutorial](30-TUTORIAL.md) · [Firmware guide](14-FIRMWARE-GUIDE.md) · [Instruction set](02-ISA.md) · [Toolchain](05-TOOLCHAIN.md) · [Timing tables](18-PROTOCOLS-AS-DATA.md) · [Chips from their Verilog](34-CHIPS-FROM-VERILOG.md) · [Pallet, a link of our own](35-PALLET.md) |
| Hardware | [Architecture](01-ARCHITECTURE.md) · [Understudy](32-UNDERSTUDY.md) · [Semantics](11-SEMANTICS.md) · [Line unit](19-LINE-UNIT.md) · [Bus monitor](22-BUS-MONITOR.md) · [Tape and digest](13-TAPE-AND-DIGEST.md) · [Physical design](03-PHYSICAL-DESIGN.md) · [Power](15-POWER.md) |
| Using a chip | [Bring-up](16-BRING-UP.md) · [Host protocol](12-HOST-PROTOCOL.md) · [Datasheet](info.md) · [FPGA build](../fpga/README.md) · [ESP32 bench](../fpga/esp32/README.md) |
| Evidence | [Verification](04-VERIFICATION.md) · [Certificates](33-CERTIFICATES.md) · [Contracts](28-CONTRACTS.md) · [Protocols and their tests](31-PROTOCOLS.md) |
| Background | [Decisions](06-DECISIONS.md) · [Earlier versions](history/README.md) · [Protocol audit](history/PROTOCOL-AUDIT.md) · [Tool bugs](24-TOOL-BUGS.md) · [AI use](29-AI-USE.md) · [References](09-REFERENCES.md) |
| Demonstrations | [Learning a protocol](20-LEARN.md) · [Logic analyser](17-INSTRUMENT.md) · [DOOM](25-DOOM-CONSOLE.md) · [Pong](21-PONG.md) · [Puzzle chip](26-PUZZLE-CHIP.md) |

## Credits

With thanks to these videos:

- [Designing Silicon From Scratch](https://youtu.be/q6ytRHaTEXI) by Breaking Taps.
- [FPGAs Aren't Processors (Unless You Want Them to Be)](https://youtu.be/d3nuepnbmC4) by Excessive Overkill.
