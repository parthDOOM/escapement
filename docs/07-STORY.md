# How Escapement was built

The other chapters describe the chip as it is. This one tells how it got that way: which
idea came first, what was tried and dropped, and why each version added what it added.
The decisions themselves, with the alternatives that lost, are recorded one by one in
[06-DECISIONS](06-DECISIONS.md).

I came to this from the firmware side. More than once I have watched a protocol driven from
software miss its timing, with nothing to say so until the device at the other end
misbehaved, and when the Jane Street competition offered a way to put a chip into
fabrication, that failure was the one I wanted to design out.

## The question

The [Jane Street protocol emulator competition](https://blog.janestreet.com/protocol-emulator-asic-competition/)
asks for a chip, built through Tiny Tapeout on IHP's 130 nm process, that can speak
digital protocols: be a UART, an I2C target, an SPI device, whatever a test bench needs.
The obvious design is a small processor that bit-bangs its pins in software. Its weakness
is equally obvious to anyone who has debugged one: a processor that bit-bangs is right
only as long as it is fast enough, and when it is not, an edge comes out late and nothing
notices.

The first design worked on a different question. Instead of "how fast can the chip
toggle a pin?", it asked "how can the chip know, at the moment a program asks for an
edge, whether that edge will be on time?". The answer was to separate deciding from
doing. A program decides early and hands over an event with an absolute deadline; a
timing unit does the edge on exactly that tick, or refuses the event at once if the
deadline cannot be met. Everything since has been built on that idea.

## Cutting to the core

An early proposal, in September 2026, wrapped that idea in much more: weighted scheduling
between programs, arbitrary capture and replay, and timing claims that rested on cell
counts nobody had measured. A review found that its pieces did not fit together. The
scheduler assumed a pipeline that the instruction set could not keep fed, and the replay
feature had no storage budget. Timestamped I/O survived as the thesis, and nearly
everything else was cut.

The rebaseline of 4 October set the shape that the chip still has:

- **A program store in SRAM.** The process kit includes single-port SRAM macros, and a
  256 × 32 macro takes about 50,000 µm², against roughly 700,000 µm² for the same storage
  in flip-flops. That one fact made a real instruction memory affordable.
- **A fixed four-slot barrel.** Four contexts take strict turns, so no program can slow
  another down, and the timing of a program can be worked out from the program alone.
- **EMITX**, which sends the next bit of a shift register to a pin, so a serial bit loop
  is three instructions instead of a branch per bit.
- **EXPECT and telemetry.** Input checks went into the same deadline queue as outputs,
  and the chip measures its own scheduling margin, so a static timing certificate can be
  checked against the hardware.
- **Open-drain level semantics.** On an open-drain pin the event's value is the bus level
  wanted, so I2C data needs no inversion and an open-drain pin can never be driven high.
- **A host link sampled with the chip's own clock**, so the design has one clock domain.
- **The name.** A clock's escapement releases exactly one tick at a time, which is what
  admission does.

## Two implementations of one specification

Before any RTL, the machine was written down as a cycle-exact specification,
[11-SEMANTICS](11-SEMANTICS.md). Two implementations were then written from it independently:
the Python instruction-set simulator and the RTL, in separate AI-assisted sessions that could
not read each other's code (both the same kind of assistant, so a shared misreading is possible:
[29-AI-USE](29-AI-USE.md)). By 11 October their tick-by-tick traces agreed on every firmware
program with its bus models and on a thousand random programs. The two implementers' written
questions about the specification differed on one point, whether a context's checker evaluates
at the edge where the context faults, and the specification was settled in favour of cancelling
it.

That arrangement became the backbone of the verification: the simulator is the reference
model for the RTL, the two run in lockstep in co-simulation, and a disagreement is always
a bug in one of them or in the specification. The admission rule also earned its place
before any layout existed by catching four firmware scheduling errors: late first-bit
deadlines in I2C and SPI, a stale deadline
after a 1-Wire reset, and an off-by-one in a re-anchor.

## Growing a step at a time

The first public release, version 1.1, came on 17 October. It added the **tape**, a
second SRAM shared by firmware loads and stores and a capture unit that records pin
changes with their ticks, and the **execution digest**, a 32-bit signature of a whole run
that the simulator predicts exactly. With those, the chip could record and replay a
waveform, and a whole run could be checked against the model with one read. The layout from
the competition's own CI matched the local one in every reported metric, which made
reproducibility a standing rule.

Later releases added capabilities and exercised the firmware library through regression
tests:

- **Version 1.2** (18 October) noticed that the host link left five dedicated inputs and
  outputs unused, and turned them into **pin bank B**. Each context chooses its bank, so
  compatible firmware can run on either, and the chip went from 8 to 13 logical lines
  across 18 package pins.
- **Version 1.3** (20 October) let the host read the tape **during** a run, so a capture
  could stream for as long as the host kept up, and made sure no record is ever
  overwritten before the host has read it.
- **Version 1.4** (27 October) added the **line unit**. Low-speed USB at 24 MHz leaves four
  instructions per bit, too few for NRZI, bit stuffing and a CRC, so a small configurable
  block took over the bit work while firmware kept the packets. A USB keyboard written for
  it enumerated on a real Linux kernel through USB/IP, and the certificate checker proved
  every reply has its deadline exactly 72 ticks after the end tick recorded for the
  host's packet (75 ticks between the pins). The extra logic made the
  design 11% larger, and moving rarely written registers from flip-flops into latches
  brought it back below the previous version's size.

## Learning to be fast

Version 1.4 met timing only up to 28.6 MHz at the slow corner, and the longest paths all
had the same shape: a 32-bit comparison of a deadline with the tick counter, followed by
a pin update in the same cycle. Versions 1.5 (1 November) and 1.6 (5 November) removed
that shape. Each comparison is now made a cycle early and kept in a register, which is
safe because the values compared change only at a context's own commit, four cycles
before they are used; the proofs check in every cycle that the early answer equals the
late one. Version 1.5 reached 38.6 MHz. Version 1.6 decoded instructions and read operands
a stage earlier too, and was signed off at 20 ns: the chip has been rated for 50 MHz since.

## On hardware

On 8 November version 1.6 went onto an FPGA: the chip's own RTL,
built for a Sipeed Tang Primer 25K, driven by a Raspberry Pi Pico W playing the host. A
staged bring-up script, rehearsed earlier against a simulated board with planted faults,
ran every firmware and compared each one's telemetry with its certificate. It passed.

Around the same time the bus models met real devices. Recordings of real hardware, from a
USB Power Delivery charger to a DS18B20 temperature sensor, an SD card and a DCC model
railway command station, became test oracles: the chip's firmware and models were judged
against what real devices actually did. The recordings found real bugs: the UART receiver
lost a byte sent straight after a stop bit by an STM32 at 460,800 baud, and the I2C
EEPROM firmware, standing in for a real 24LC02B, faulted at clocks below 20 MHz. Both were
fixed, and the second showed the admission rule doing its job: the firmware was refused
with a fault, not run with a late edge.

## Two programs, then four, side by side

Version 1.7 asked how much a single context could do and how freely programs could be
changed. **Pair mode** lets a context take an idle partner's slot and run twice as fast,
with a fetch prediction that is checked at commit, so a wrong guess costs a slot and never
a wrong result. **Live reload** lets the host stop one context, rewrite its program and
restart it while the others run. That raised a question the earlier proofs could not
answer: could the reload disturb a neighbour? A **non-interference proof**, comparing two
copies of the chip that differ only in what is aimed at other contexts, showed that it
cannot, within a stated scope.

On 9 November the competition's rules page confirmed that 8 × 4 tiles were allowed.
**Version 2** used the larger die for **program pages**, a 1,024-word store in four pages
so four full-size programs can run with no linking, and for **proof tripwires**, twelve
proved invariants built into the chip as sticky flags that should never set. Moving to
8 × 4 also brought the project's most useful physical finding. The bigger die did not make
routing easier, because the chip is limited by wiring on its four metal layers, not by
cell area, and only two of those layers run horizontally, one of them shared with the
cells' own pins and power rails. The first 8 × 4 layouts overflowed them. A measured analysis led to a new floorplan and to timing-driven
placement, and timing closed with margin at 20 ns.

## Version 3: listening as well as speaking

The last round of hardware work turned the chip's exactness outward. The line unit, which
could already send 10BASE-T Ethernet, learned to **receive** with three strobe sources: a
recovered clock, a **cell decoder** for Manchester codes and an **external clock** for
sniffing clocked buses. A margin calculation showed that 10BASE-T at 50 MHz needs
edges placed to half a tick, so the chip gained a **half-tick sampler** on the falling
clock edge, the only place it looks at a pin between ticks. And a **bus timing monitor**
began checking other devices' setup, hold, width and period against their datasheets.

Two checks shaped version 3 directly. The non-interference proof failed once the monitor
was added, because any context could read state that every other context could shape; the
fix was an **owner** for the monitor, the same rule the line unit already had. And a test
that judged I2C timing from the waveform itself, rather than from the model, found that
the RTL and the model both measured intervals one tick short, a bug the lockstep
comparison could never have seen because the two agreed.

The full monitor did not fit the version 2 floorplan: with the tape at the far left, the
logic spread across the die and its horizontal traffic overflowed again. Version 3 moved
both memories into one column on the east side, so the logic is a single rectangle with no
macro in its horizontal paths. A decorative layout-art macro, which stranded rows in that
floorplan, was removed.

Version 3.1 is a small step in hardware. A context whose partner is switched off can now
**span** both of their pages, enough for a Modbus device with its whole data model, and the
reset is released through a two-flip-flop synchroniser after a duty-cycle check found the
raw reset reaching some latches too late. The larger change was in the layout: version 3.0
had been signed off with slew, capacitance and fanout violations left standing, and a
series of measured trial hardens traced them to the repair step's picture of the wires and
of the slow corner. Version 3.1 meets every electrical rule at every corner. On the FPGA
bench the same RTL answered a laptop's ping over 10BASE-T and enumerated on its USB port as a
keyboard.

Then the chip was asked to serve a real program rather than a protocol test. The bench
Pico ran DOOM and handed every frame and sound to the chip, which drove an OLED and a laptop's
headset jack through four contexts at once. It needed two pieces of firmware and no hardware:
a PWM sound player and a stream mode for the I2C writer, so a frame could go out of the
mailbox while the Pico drew the next ([25-DOOM-CONSOLE](25-DOOM-CONSOLE.md)).

The last bench runs closed two gaps between what the simulator had shown and what the pins had.
The refusal, the idea the chip started from, had only ever been seen in simulation. On 24
November two programs that ask for a late edge and an unowned pin were refused on the FPGA
build, where the certificate checker had said they would be. The builds of versions 3.2, 3.3,
3.4 and 3.4.1 refused them too, on 27 and 29 November, 3 December and 18 and 22 December. And
learning, until then checked against recordings in software, ran on the chip's own capture: a
Pico played a 433 MHz remote's recorded frames into a pin, the chip captured them, and the
transmitter and receiver generated from what it learned ran on the same chip.

The last test was of the claim itself. Every program until then was for a protocol someone
had chosen knowing what the chip could do. On 4 November, with version 1.6, a pool of 24
protocols had been fixed and eight drawn from it at random, the drawn list sealed by a hash
committed before any was written. The seal was opened on 24 November, once version 3.1 was
tagged, and the eight were written on its chip, assembler and simulator unchanged: a MIL-STD-1553B terminal, an S/PDIF
transmitter, a Microwire EEPROM master, a DHT22 host, a BiSS C master, a PS/2 host, a SNES
pad reader and an M-Bus slave. All eight fit. The chip had no bug to show; the certificate
checker had one, a `CONFIG` it never checked the way the chip does, and it was fixed
([heldout/RESULTS](../heldout/RESULTS.md)).

Version 3.2 was for power alone. Version 3.1 still clocked 1,738 flip-flops at every
edge, whether or not anything wrote them, and a waiting context read its `WAIT` from the
program store again in every slot. Version 3.2 put those registers behind clock gates that
open only when the register is written, and parked a waiting context on the word it already
held. Its first layouts lost timing margin to a latch on the TX pin claim and to a chain of
97 buffers that a repair step of the layout tool built; a flip-flop and one flow setting won
it back. A stopped chip went from 3.36 to 1.27 mW, and nothing a program sees changed
(D-73 to D-77).

The last proof was of the instruction set itself. Every earlier proof said what the chip never
does, and that ADD adds rested on the two models agreeing. Once version 3.2's layout was
settled, a checker restating all 55 instructions was written from the specification alone, in a
session that had not read the core's execute logic. The core was proved against it at every
commit, in four tiers from the data instructions to the ones that drive the shared units, with
planted bugs in every instruction to show the proof could fail. It found no bug in the chip. It
found one in the specification: GETM had always set the Z flag in both models, but its row
listed no flag, a slip the co-simulation could never see because the two models agreed (D-78).
The same checker now also runs inside the co-simulation, as a third reading of every commit.

The line unit was proved next, against reference models of what it sends and when it
samples, the parts its tests had covered only by simulation. Those proofs found two corners
where the RTL departed from the specification: a 12-bit sum in the cell decoder that wrapped
after a long silence, and a 13-bit comparison that made one stray tape read at the end of a
very long stream. No program had reached either. The RTL was fixed rather than the
specification, and version 3.3 is that fix, hardened again: the same storage cells, 0.2 ns of slow
corner margin given up to a fresh placement, and every proof, the tests and the 90-program
bench repeated on it (D-79).

## Version 3.4: looking for what was left

With version 3.3 released, the question changed from whether the chip worked to where a bug
could still be hiding. Every part of the design that no proof yet held to the specification was
listed, and each got a search of its own in the same form. A second statement of that part was
written from the specification alone, before the RTL was read, and proved against the design in
every cycle, with planted bugs to show the proof could fail. What a receive does after decoding
a bit, the line unit's CONFIG and CRC jobs, the capture unit, the bus monitor and what the core
hands it, the tape port, the execution digest and the host interface were each covered this way.

Two searches found bugs in the chip. The receive proofs found that a receive ending within
three ticks of a word's last bit, before the owner's commit cycle wrote that word, lost it;
only the external clock and a cell decoder with an early sample point end a receive that
soon, and no program here did. The fix keeps the receive busy until the word is written and
costs one flip-flop (D-80). The host proof found that a command refused during live reload
refused only its byte, so later words of the same frame could still be written into a
running program; now a refused command ignores the rest of its frame, with no new state
(D-82). The other searches found no bug in the chip, only two slips in the documents: the
digest's list of folded values left out GETM, and the host protocol gave READ_DBG's capture
point a byte early. Questions the specification had left open, such as what a stop pulse
does outside a run, were answered in its text as both implementations already behaved.

Three more searches looked at the checks rather than the chip. A new generator for the
co-simulation aims at the specification's corners, and reaches the receive bug that the
existing random programs never had. A differential campaign ran 15,174 random programs
through the timing certifier and then the simulator, and found six ways escert could
certify a bound the simulator then broke; it certifies none of them now, and two shipped
programs, the Ethernet and UDP transmitters, now refuse a length their certificate did not
cover. The sixty mutants excluded from the mutation campaign were audited one by one: 50
are now proved harmless, 2 are killed by a new test, 7 hold but are not proved, and 1
changes a word the specification leaves undefined. The non-interference proof was widened
as well, so a context may be reloaded beside a neighbour that uses the line unit or the
monitor, as long as only one context can claim each (D-81). Version 3.4 is version 3.3 with
the two fixes, hardened again: 39,699 cells, signed off at 20 ns with 2.6 ns in hand at the
slow corner, the same power at 25 MHz within 0.04 mW, all 146 proof tasks passing and each of 169
planted bugs caught by its proof.

## Version 3.4.1: full-speed USB

The USB keyboard had always been low speed, 16 ticks a bit at 24 MHz. Full speed is 12 Mb/s,
four ticks a bit at 48 MHz, and the transmitter could already make it: two cells of two
ticks with the same level make one NRZI bit. The receiver could not. Its bit timer needs at
least eight ticks a bit, a bound that protects every other protocol's tape timing, so
version 3.4.1 gives the receiver a four-tick timer for exactly one configuration instead of
lowering the bound for all.

The first try read one pin and failed in simulation at the jitter limit, where the two pins'
thresholds cross at different moments and the line shows SE0 or SE1 for a tick; the receiver
now reads both pins a tick late and passes over such a crossover (D-84). Two directed
co-simulations of the whole chip answer an IN token and complete a SETUP/ACK exchange within
USB's turnaround limit. On the FPGA bench, firmware written for the run took the release
build through a real Windows enumeration as a full-speed keyboard, and its key presses
arrived; two days later it typed whole lines. Measurements at the connector are still to do.

A review of the version found two corner cases of the line unit that no program reaches, a
context stop on the edge where its configuration completed invalid, and a transmit abort
past bit 511, and both were fixed in it (D-83, D-85).

On 22 December every bench but the logic-analyser bridge ran again on the release bitstream, one
after another in one session: the programs, the refusal, learning, the puzzle chip, the held-out
round, Pong, DOOM, SWD, USB at both speeds and Ethernet, and for the first time on real pins the
timed contracts, admission by certificate and a live reload. Each passed. What failed first was
the bench itself: an analyser that pulled its nets down, a resistor on the wrong side, a
reversed pair, lines left floating, and harness bugs, each found and fixed without touching the
chip.

## What stayed the same

Through all of this the central promise did not change, and neither did the working
rule: every claim gets a second, mechanical check. Each feature arrived with its proof or
its test, and each proof with a planted fault that shows it can fail. The bugs those
checks found are recorded in [04-VERIFICATION](04-VERIFICATION.md).
