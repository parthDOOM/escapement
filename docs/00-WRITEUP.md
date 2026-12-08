# Escapement: a protocol engine that is never late

Escapement is a programmable protocol engine for IHP's 130 nm SG13CMOS5L process, built
for Tiny Tapeout on 8 × 4 tiles. Four hardware contexts run firmware that schedules pin
changes at absolute clock ticks, and each change is checked at the moment it is
scheduled: if its deadline can still be met it happens on exactly that tick, and if not
the program stops with a fault that names the reason. A late edge is not one of the
possible outcomes. That property is proved formally for every program, for all time, and
the gate-level netlist that goes to fabrication is proved equivalent to the RTL the proof
is about. Around this one guarantee sit 91 firmware programs, from UART and I2C to a USB
keyboard and 10BASE-T Ethernet, and three units for what firmware cannot do bit by bit: a
line unit, a capture unit and a bus timing monitor. Eight of those programs are for
protocols drawn at random from a public pool of 24, the draw sealed by a hash committed
before any was written, and all eight fit. Every hardware result here is from an FPGA
build of the same RTL, on which the chip has answered a laptop's ping, typed into it as a
USB keyboard, and been DOOM's display and sound processor. There it has also refused the
late and unowned edges its certificate checker foretold, and learned a remote's protocol
from its own capture of the remote's recorded frames.

I built it because I have chased late edges through my own code, and the competition was
the chance to make a chip on which they cannot happen.

## 1. A promise about time

A protocol is mostly a promise about time. A UART at 115,200 baud promises that every bit
lasts 8.68 µs; an I2C target promises to hold its data steady for a minimum time after
the clock falls; a USB device promises to answer a packet within a few bit times. A
microcontroller that speaks a protocol in firmware keeps these promises by being fast
enough on average. When it is not, because an interrupt arrived at the wrong moment or a
loop took one path too many, the edge comes out late and nothing notices: the failure
depends on timing that tests rarely reproduce, and is found, if at all, by the device at
the other end.

The competition asked for a chip that emulates protocols. Escapement's answer is to make
time the one thing the hardware is exact about and to leave everything else to firmware.
The chip knows nothing about UART or I2C; it knows how to put a change on a pin at a given
tick, how to check an input at a given tick, and how to refuse a request it cannot honour.
A protocol, or a device nobody planned for, is then a new program rather than a new chip,
and the timing of every program rests on the same small piece of hardware.

## 2. Deciding an edge, and making it

A program never drives a pin. It prepares an **event**, which says what the pins should
become and the tick at which that should happen, and hands it to its context's event
queue. The deadline is absolute, a value of the chip's 32-bit tick counter, not a delay
from "now". This is the choice everything else rests on: an absolute deadline means the
same thing however long the program took to compute it, so the time a program spends
deciding what to do next never leaks into when its edges happen.

```mermaid
sequenceDiagram
    participant P as Program
    participant Q as Event queue
    participant Pin as Pins
    P->>Q: EMIT at tick t (t ahead of now, after the queue's tail)
    Note over Q: admitted
    Q-->>Pin: applied on the clock edge where now = t
    P->>Q: EMIT at tick u (u already passed)
    Note over Q: refused: ADMIT fault, subcode PAST
    Q-->>P: the context stops, its pins are released
```

The check happens at **admission**, when the event enters the queue. An event is admitted
only if its deadline is strictly after the current tick and strictly after the last event
already queued, only if it names at least one pin and touches only pins its context owns,
and, for an EXPECT, only if it comes after the window of the previous EXPECT has closed.
"Strictly after" is taken within half the counter's range: a deadline must lie less than
2^31 ticks ahead, 43 s at 50 MHz, so the comparison stays correct across the 32-bit wrap.
If any rule fails, the event
is not queued, the context stops with a fault whose subcode (PAST, ORDER, OWNER, MASK or
OVERLAP) names the rule, its pins are released, and the other three contexts carry on.
The one exception is a whole packet for the line unit (SEND, section 5): if it cannot
start on time it is dropped instead, nothing of it reaches a pin, and the program reads
Z = 0 and carries on ([11-SEMANTICS](11-SEMANTICS.md) §6.2).
At the other end of the queue, **retirement** applies the head event on the clock edge
whose tick equals its deadline. Because admission has already refused anything that could
not be on time, a head event can never be found past due. The chip still checks for that
case, and the formal proof shows the check can never fire.

Every edge a program asks for therefore either happens on its tick or is refused, visibly,
before it can be late. A program that falls behind its own schedule, because a computation
took longer than the gap between two bits, faults at a known point instead of sending a
stretched bit, and this holds whether or not anyone has analysed the program.

At the rated 50 MHz there is no time to compare two 32-bit ticks and then drive a pin
within one 20 ns cycle, so the chip makes each comparison a cycle early and keeps the
answer. The compared values change only at the context's own commit, four cycles before
the answer is used (two in pair mode), and the proofs check that every early answer equals the one made on
time.

## 3. Four programs that cannot disturb one another

```mermaid
flowchart LR
    Host[Host SPI] --> Ctl[Host interface + mailboxes]
    Ctl --> IMEM[Program SRAM 1024x32<br/>four pages]
    IMEM --> Core[4-context barrel core]
    Core --> Q[Per-context event queues]
    Time[32-bit tick counter] --> Q
    Q --> Pins[Bank A: 8 pins<br/>Bank B: 5 split pins]
    Pins --> Sync[Input side]
    Sync --> Core
    Sync --> Cap[Capture unit]
    Sync --> Mon[Bus timing monitor]
    Core <--> Tape[Tape SRAM 256x32]
    Cap --> Tape
    Q --> LU[Line unit]
    LU <--> Tape
    LU --> Pins
    Sync --> LU
```

The core runs four **contexts**, each with its own program counter, registers and event
queue, in a fixed rotation called a **barrel**: in cycle t the context numbered t mod 4
fetches, and its instruction commits three cycles later. Each context therefore issues one
instruction every four ticks whatever the others do. The barrel is there for isolation
rather than speed: a busy context cannot slow a quiet one, so the timing of a program can be
worked out from that program alone, and a certificate computed for one program still holds
when four run together. It also keeps the plain barrel free of hazards and stalls, since a
context's next instruction starts only after its previous one commits; pair mode, next, is
the one exception, and it checks its guess.

A few protocols want more throughput from one program. When a context's partner is
switched off, **pair mode** lets it use both slots and issue every two ticks, with a fetch
prediction that is checked at commit, so a wrong guess costs an empty slot and never a
wrong result. The program store holds 1,024 words in four **pages** of 256, and each
context fetches from the page its configuration names, so four programs assembled
separately can each start at address 0 with no linking step. A program too long for one
page can **span** its partner's page as well, when that partner is off.

The 13 protocol pins form two **banks**: bank A is the eight bidirectional pins, push-pull
or open-drain, and bank B turns the five dedicated outputs and inputs that the host link
leaves free into split pins. Each context sees one bank through eight logical pins, so a
firmware module runs on either bank unchanged, and which logical pin it uses is an
assembler parameter, so a board's pinout ([info](info.md)) changes settings, not code.
Each physical pin has one owner context, and admission refuses a DRIVE on a pin its
context does not own. On an open-drain pin an event names the bus level it wants, so no
register state can drive the pin high, and I2C's "never drive SDA high" rule holds by
construction.

The host can stop one context, rewrite its program and restart it while the others run.
A **non-interference proof** compares two copies of the chip that see the same inputs on
everything a context j can observe but differ freely in every command and program word
aimed at the other contexts, and shows that j's commits, state and pins are the same in
both. A program can therefore be swapped beside a running one without moving one of its
edges. The claim has a stated scope. j may use the line unit and the bus monitor, but
only a unit no other context can claim: each belongs to its first user in a run, and
nothing another context does reaches a unit it does not own. j does not use the capture
unit, whose drain waits for a tape port that every context's loads and stores take, so
what it shows depends on the others' timing. No program word is written into a page j
fetches from: its own page, and its partner's when j spans. And both copies see the same
pins and the same tape, so j reads no pin and no tape word the reloaded context can change:
a bank A pin is bidirectional, so one context's drive is another's input. The hardware does not enforce
this scope; the host software does. Its reload planner (`plan_reload` in
`sw/eschost/live.py`) refuses any reload outside it: one that changes the configuration,
pairing and span included; one beside a context that can reach a capture instruction, or
that uses the line unit or the monitor while another context, the reloaded one before or
after included, can claim it; and one that writes a page another running context fetches
from, its partner's page included when it spans. A program to be reloaded
during a run is therefore given a page of its own. The proof gives both copies the same tape
read data, so the planner also refuses a reload in which the reloaded context, before or
after, can write the tape while another running context can read it, with a load or through
the line unit, which reads its configuration and the words it sends from the tape; and the
same pins, so it refuses a reload of a context that owns a bank A pin beside a context that
reads pins (an input instruction, a line-unit reception or the monitor). Tape addresses and
pin masks come from registers, so those checks are by instruction, not by address or pin,
and refuse some reloads that would be safe. (Version 3.4's first planner counted only loads
as tape reads and made no pin check; an outside review built a reload it accepted that
changed a running WS2812 program's colours.)

## 4. Work that firmware cannot do bit by bit

Firmware is fast enough for most protocols, but not for all of the per-bit work some of
them ask for, and a chip that knows only time would be a poor instrument. Three units do
what a program cannot do per bit, all on the same timebase and the same queue discipline.

**The line unit.** At 24 MHz a low-speed USB bit lasts 16 ticks, four instructions: too few
for firmware to apply NRZI coding, stuff a bit after six ones and update a CRC. The line
unit does that work for one context while the firmware stays in charge of whole packets,
and the LINE event a SEND makes starts a packet at its deadline like any other event. When receiving, the
unit recovers the bit clock (UART-like, USB, CAN), decodes Manchester cells (10BASE-T) or
follows an external clock pin, checks the CRC, writes the bits to the tape and records the
tick on which the packet ended. That tick makes certified replies possible: the firmware
sets its deadline to "end of the host's packet plus a constant", and the certificate
checker proves the constant. A 187-instruction USB keyboard's every reply is proved to
have its deadline 72 ticks after the end tick the line unit records for the host's packet.
The unit takes that tick from its synchronised input, so between the pins the gap is 75
ticks, 4.69 bit times, inside USB's 2 to 6.5.

A 10BASE-T bit is 100 ns, two Manchester halves of 50 ns, and at 50 MHz one sample per tick cannot tell an
edge at the bit boundary from one in its middle once the standard's jitter is added. Every
protocol pin is therefore also sampled on the falling clock edge, and the decoder locates
each edge to within half a tick.

**The tape and the capture unit.** A second SRAM, the **tape**, is shared by the firmware,
the line unit, the capture unit and the host by a fixed rule. A load or store uses the port
in its own commit cycle; the line unit uses it only in its owner's slots, so only the
owner's own loads and stores can wait for it, and the certificate counts that wait; the
capture unit takes any cycle without a load or store, and the host the cycles left after
that. No user of the tape makes another context wait. The capture unit records the pin levels and the tick whenever a
watched pin changes, and the host reads records during a run, so a capture streams for as
long as the host keeps up. A record has the same shape as a DRIVE event, so a recorded
waveform replays tick for tick. PulseView records from the chip through its existing logic
analyser driver: on the FPGA bench that driver captured two test waves from the chip at
1 MHz with every edge on its sample, for as long as the bench's host link kept up with
them ([the run](../fpga/tangprimer25k/results/2026-11-28-sump/README.md)).

**The bus timing monitor.** EXPECT lets a program check that another device answers its
own edges in time; the monitor checks traffic between other devices, which the chip only
watches. Its four rules share one shape, "the next edge of pin B comes at least MIN and at
most MAX ticks after an edge of pin A", which covers setup and hold times, pulse widths,
clock periods and timeouts, checked on every tick with no help from the program. The
`i2c_timing` firmware uses it to report an I2C device that breaks its datasheet.

## 5. Proving the promise

The central claims are proved with SymbiYosys, on properties written into the RTL. The
program memory is a free input of the proofs, so they cover every program anyone will
ever load, and the tick counter may start anywhere, so the 32-bit wrap is reachable.

**Never late.** The statement "no queue head is ever past its deadline" is proved
unbounded by an assume-guarantee split. A per-context proof shows by k-induction that a
queue fed only with admitted events never has a late head; the core proof shows by PDR that
every event the core pushes satisfies those assumptions. The split is drawn so that neither
side assumes what the other proves, and together they cover every reachable state, counter
wrap included. A late head is itself a fault, so "no fault on a commit" contains the
property; the core therefore proves that no *other* fault coincides with a commit, the
per-context proof assumes only that, and never late completes the clause. The exception
cannot hide a late head, because lateness depends on state alone, never on the inputs of
the same cycle. Not late is not yet on time, so two more properties carry an event to the
pins: a head is due exactly on the tick its deadline names and retires then unless its
context faults or is stopped, and a retiring DRIVE sets the registers of the pins it names
at that same edge, apart from a pin the line unit claims or writes then, which the
specification orders after a DRIVE. A packet is carried the same way: its LINE entry
retires only from the line unit's owner, so the unit starts on that edge, and a reference
model that knows only the specification's bit timing (written beside the RTL, inside
`src/esc_line.v`, but sharing none of its logic) shows that every boundary of the
packet's bits and cells falls on the tick the specification gives it and on no other. The
same model goes on to what is sent: at every boundary the unit writes exactly the levels
the specification gives, from the configuration words, the stream words it read and its
own CRC, stuffing, NRZI and end of packet. A receive is held to a model of its own: it
starts, samples and decodes each bit where the specification says, and a second model,
also written from the specification alone, takes each decoded bit on through destuffing,
the sync hunt, the stored bits and tape writes, the CRC and the end of the receive. The
same approach covers the two other interfaces whose behaviour the specification defines
cycle by cycle: the bus timing monitor is compared in every cycle with a model of its
specification, and the host interface with a model of the host protocol, written from the
protocol document alone before the interface's RTL was read, at every point the chip or
the host can observe. Seven points the document left open, timing among them, were then
settled as the RTL has them, each marked in the model; the two places where the RTL
differed from the document's text are switches, and the proof runs with both as the
document now reads.
Every property and its method is listed in
[04-VERIFICATION](04-VERIFICATION.md#formal-proofs). Around it sit the other properties the guarantee needs, among them that an
open-drain pin is never driven high, a faulted context drives none of its pins, a live
program write never touches a running context's fetch, every decision made a cycle
early equals the one made on time, every user of the shared tape port reads the word last
written and waits for the port as the specification says, and the execution digest is the
one the specification defines.

**Every instruction does what the specification says.** Never late says what the chip
never does; it does not say that ADD adds. A separate checker restates each of the 55
instructions, from the specification alone, as the effect it must have on its context's
registers, flags, PC, event queue and telemetry, and on the unit it hands work to, and it is
proved against the core at every commit, for every program and every reachable state. That
the word committed is the program's word at the context's own PC is proved beside it. The
proof found one error, and it was in the specification, not the chip: GETM sets the Z flag
in both the RTL and the simulator, from the value it reads, as GETP, GETI, GETX and GETC
do, but the specification listed it as leaving Z alone. The co-simulation could not see this, because
its two models agree. The same checker also runs inside the co-simulation, so every
simulated commit is checked against the specification as well as against the simulator.

**The netlist is the design.** The gate-level netlist from the sign-off flow is proved
sequentially equivalent to the RTL, so the properties hold for the netlist itself and not
only for the source. Yosys flattens both designs into a miter that gives them the same
pins, the same clock and the same SRAM read data, a shared free input, and compares 337
bits on every step: every chip output, every input of the SRAM macros (address, data and
enables) and the reset synchroniser's output. ABC's `dprove` searches 19 steps for a
difference, then matches the two designs' registers by signal correspondence and closes the
proof by induction. The RTL is read with the standard-cell define, as it is hardened, so the
latch banks and clock gates are the same library cells in both designs and the miter covers
them as logic. That those banks behave as ordinary enabled flip-flops is a separate proof:
each equals a flip-flop with an enable at every instant, and the gated clock, with the
clock itself left unconstrained, is never high while the clock is low and rises only on a
clock edge, so it cannot glitch. The gate-level chip tests also run with SDF delays from
the routed layout at 20 ns at all three corners.

**Tripwires.** Twelve of the proved properties, never late among them, are also built into
the chip as small monitors that set a sticky flag the first time their property is seen
broken. The proofs say no flag can ever set. A manufacturing defect or a wrong assumption
about the environment that breaks one of these twelve properties therefore shows up as a
named flag rather than as a puzzling failure; one that breaks none of them is not seen
this way.

Every proof runs in continuous integration on each change it depends on, and planted
faults show that the proofs can fail, since a proof that passes whatever the design does
proves nothing. In the final run, version 3.4's chain, all 146 proof tasks pass, and each of
169 planted bugs makes its proof fail; CI on master's `1991c4b` runs 170, one added by the
review after version 3.4, and each bites.

## 6. Checking the checks

Proofs cover the properties that were written down. The rest of the design is checked by
methods chosen so that each can catch what the others miss.

**Two implementations of one specification.** The machine is defined once, cycle by
cycle, in a normative specification ([11-SEMANTICS](11-SEMANTICS.md)), and implemented
twice: in the RTL and in a Python instruction-set simulator that shares nothing with it but
the instruction encodings, so the two cannot agree on a bug through shared code. A
co-simulation runs both side by side and compares every commit, register, pin, queue and
memory on every tick. In the final run it compared 191 random programs, 100 programs aimed
at the specification's corners and 85 firmware cases, each against independent bus models, on both the behavioural RTL and the
standard-cell build, and found no difference. The instruction checker of section 5 runs
inside it as a third opinion on every commit, written from the specification by itself.

**The digest.** On every clock edge where something happens, the chip folds what happened
into a 32-bit execution digest, and the simulator predicts it exactly. After a run, the
host reads the digest over SPI and compares it with the simulator's. A 32-bit signature
lets a difference through with odds of about 2^−32, so it complements the lockstep
comparison rather than replacing it, and it is what a run on a board can be checked with.

**Certificates, and the chip checking them.** A static analyser, `escert`, runs a zone
analysis over every path of a firmware and proves a lower bound on how early each event is
queued before its deadline. A program whose contexts are all certified can never be refused
at admission, under any of its five rules, for any input and with no assumption about the
timing of the devices it talks to, provided that `escert`'s analysis is sound; a SEND it
cannot prove admitted is reported as MAY DROP in the certificate, and six programs have
one (the packet is then dropped, never late: `can_tx_lu`, `eth_tx`, `udp_tx`, `spi_tx`,
`ws2812_lu` and `spdif_tx`). In `usb_hid` every reply is proved on time, and the
certificate notes that one may still be dropped if the line unit is busy with a packet the
program did not wait for. That has no
formal proof. Planted bugs and the leads the chip measures test it without proving it, and
the held-out round found a gap in it, a line-unit configuration it never checked
(section 10). It analyses each context alone, as the barrel allows: a commit moves time by
four ticks, or two in pair mode; each wait moves it as the specification says, a WAITT to
the first slot at or after its deadline and a wait for an input or a mailbox word by any
amount; and the pins, the tape and the mailboxes are unknown inputs, apart from tape words
holding a line-unit configuration, which are read as constants the host must not change
during the run. The chip measures the same quantity while it runs, the
minimum lead of every context, so the certificate and the chip check each other. In the VGA Pong firmware, for example, the
certificate proves that every edge of the video signal is queued at least 1,597 ticks
early in the sync context and 8 ticks early in the picture context, and the simulator, the
RTL, the gate-level netlist and the FPGA all measure exactly 1,597 and 8. All 91 programs
are certified for every input, by the checker as corrected after the held-out round
(section 10), and in the co-simulated cases the lead the RTL measures
equals the bound in 64 of 84 contexts and exceeds it in the rest; it is never below. A
program's timing comes from its clock, so the 82 programs that take it from `CLK_KHZ` were
also built at every whole kHz from 4 to 50 MHz and certified at every clock their own
asserts admit (3,011,585 builds, all CHECKED), a run of clocks at a time, by the method
known as behavioural cartography ([how](04-VERIFICATION.md#timing-certificates)).

**Planted timing bugs.** A checker that accepted everything would pass that test too, so
escert is attacked the way the RTL's tests are. A campaign plants the timing bugs firmware
authors make, one at a time in each shipped program (a wait deleted, a delay cut to a
quarter, a branch inverted), and attacks each mutant on the simulator with random inputs,
its bus models and a host that never pauses. With firmware 91 and its clock floors, of 830 mutants,
escert certified 605, none of which faulted under any search; refuted 200, each with inputs
that reproduce the fault; and could not decide 25, which are never counted as safe. A certificate
is about timing, not function: 153 of the certified mutants still break their protocol, and the
bus models catch them. The campaign also found three bugs in escert itself.

**Mutation testing.** To check the tests themselves, faults are planted in the RTL one at
a time across every module and simulated on the PDK's standard-cell models; a fault the
tests do not notice is a hole in the tests, to be closed with a new test, proved to change
no output, or excluded with a written argument. The final campaign, on version 3.4, planted 1,027
faults: 935 were caught by a test, 33 were proved to change no output, and 59 are excluded,
most of them reset or start values that nothing reads before they are reloaded. None
survives. Version 3.4's audit of version 3.3's 60 exclusions found two of the arguments
wrong, tie-offs of the SRAM macros' delay pins that no suite checked, and a new test now
catches both.

**Real devices as oracles.** Models written from datasheets can share a misreading with the
firmware they test, so recordings of real hardware, from a USB Power Delivery charger to a
model railway's command station, serve as oracles too. They found a UART receiver that lost
a byte sent straight after a stop bit at 460,800 baud, an I2C EEPROM program that faulted
below 20 MHz, and a PS/2 device that began a frame 2 µs after a PC stopped inhibiting the
clock, where a device must wait 50 µs. A test that judged I2C timing from the waveform
itself, not from the model, found monitor intervals one tick short in both the RTL and the
simulator, which lockstep comparison cannot see because the two agreed. All four are fixed, and each has a test that
fails on the old code.

**Outside judges.** For every program whose protocol someone else's software can read,
that software reads the pins of its simulated run and must decode what the test asked for:
sigrok's decoders, the IRMP infrared library, Wireshark's dissectors, the rtl_433 receiver
and rc-switch's receiver code. They agree with all 80 of the 91 programs they can read (the other eleven have no outside decoder or nothing for one to read). The
puzzle chip ([firmware 91](26-PUZZLE-CHIP.md)), an emulation of a chip known only from its layout, has judges of
its own: the gate netlist recovered from that layout and the puzzle's own waveform. Each judge has a
control: the same recording with one pulse inverted must fail it. The same runs are
repeated with every pin delayed by up to three ticks each way, 60 ns at 50 MHz, a margin
meant to cover the pads and the board, whose delay on this process has not been
characterised, and every protocol still works.

## 7. The layout

Version 3.4 occupies 8 × 4 Tiny Tapeout tiles, 1724.16 × 710.64 µm, with 39,699 standard
cells, a 1,024 × 32 program store and a 256 × 32 tape, at 64.8% utilisation. It is limited
by wiring, not cell area: four metal layers carry signals, only one of them horizontally,
and each SRAM blocks three of them over its footprint, so the floorplan puts both memories
in one column on the east side and leaves the logic a single rectangle.

The layout is signed off at 20 ns at all three corners, so the chip is rated for clocks up
to 50 MHz. The slow corner passes setup down to 17.4 ns, and the worst hold slack, at the
fast corner, is +0.128 ns. Every electrical rule is met at every corner, LVS, DRC and
antenna checks are clean and the shuttle's precheck passes; for versions 3.3 and 3.4 the CI
harden and the local one produced the same netlist bit for bit (version 3.4's on `2267b0e`,
run 47016971906).

Power follows one rule: pay only for work. A register that is not being written does not
see the clock, most of the large banks are latches, 44% smaller in area than flip-flops,
each memory is selected only in the cycles that read it, and a context waiting on a `WAIT`
reissues its held instruction instead of reading the program store again. The first
netlist spent 93% of its busy power doing nothing. In gate-level simulation of its signed-off
layout, with the wiring extracted from its routes, version 3.4 uses 2.15 mW sending a UART
and 1.38 mW stopped, at 25 MHz and the typical corner, and 4.27 and 2.75 mW at the rated
50 MHz; sending a 10BASE-T frame through the line unit, at the 40 MHz it needs, takes
4.47 mW. Measured the way every earlier
version was, after clock-tree synthesis with the wiring estimated from placement, version 3.2,
whose clock gating 3.3 and 3.4 keep, uses 1.85 and 1.27 mW against 4.42 and 3.36 mW for version 3.1; what a stopped chip still spends goes to the registers that must keep running,
such as the pin synchronisers and the host link, and to the clock tree and its gates
([power](15-POWER.md)).

## 8. On the bench

The chip's RTL runs on an FPGA. Every hardware measurement in this write-up is from this
bench; the layout's figures above come from sign-off analysis and gate-level simulation.
A Sipeed Tang Primer 25K plays the chip, and a Raspberry Pi Pico W plays the Tiny Tapeout demo board, running the repository's
bring-up script unchanged through a small shim. The script tests the link, every memory and every pin, then runs
every firmware and compares the chip's digest, state and measured leads with the model's
prediction and the certificate.

![The bench: a Raspberry Pi Pico W wired to a Sipeed Tang Primer 25K Dock](img/bench-setup.jpg)

Version 3.4's RTL, the same Verilog that is hardened for silicon, runs all 91 programs, and
every one matches the reference model and stays within its timing certificate, on 4 December
2026 ([the run](../fpga/tangprimer25k/README.md#result-2026-12-04-version-34-firmware-91);
[the bench](https://parthdoom.github.io/escapement/fpga/)), as the 90 before the puzzle chip did
in two runs on 3 December. 69 match by the digest the board predicts and checks, and
`westminster`, a 16-second chime, in a run of its own. The other 21
neither halt nor settle into a pattern the board can hold: the board runs each for 40 ms,
stops it and records its digest, state, registers, pins and first fault, and the laptop
replays the model to the point where its digest is the chip's and finds the whole record
equal there ([bring-up](16-BRING-UP.md#2-build-the-bundles-on-the-pc)). On versions 3.1 to
3.3 the board judged those 21 only by their first fault, so the earlier runs showed 69
programs matching the model and 21 running without a fault within their certificates. The
puzzle chip, firmware 91, is also played by the Pico as the puzzle's own tester would play it:
113 input sequences, on both values of the net its layout leaves undriven, and every byte and
success flag before every rising edge is the one the reference model gives
([the puzzle bench](../fpga/tangprimer25k/README.md#the-puzzle-chip)).

Versions 3 and 3.1 talk 10BASE-T Ethernet with a laptop through resistors, capacitors and
a patch cable cut open at one end: on version 3.1 `eth_tx` sent 20 of 20 frames intact;
`eth_rx` received 20 of 20 of the laptop's own frames with a good check sequence on version
3, and on version 3.1 25 of 25 with the receive threshold's bias at 1.12 V (fewer at a lower
bias: 41 of 47 at 1.04 V, 13 of 38 at 0.93 V); and `eth_trx` answered its pings, with the Pico as the IP stack
([the Ethernet bench](../fpga/tangprimer25k/README.md#ethernet-10base-t-2026-11-16)).

The chip also debugged a real RP2040 over Serial Wire Debug, with sigrok's `swd` decoder
seeing every access in a third-party analyser's recording exactly as the chip reported it
([the SWD bench](../fpga/tangprimer25k/README.md#swd-the-chip-debugs-an-rp2040-2026-11-17)),
and, through two resistors, `usb_hid` enumerated on a laptop's USB port and typed the
number it was given, six runs out of six, on version 3.1
([the USB bench](../fpga/tangprimer25k/README.md#usb-keyboard-2026-11-22)). The keyboard was
rerun on version 3.3 with the same result, unlogged; its log is from the version 3.1 run. The
DOOM console below ran on version 3.1 and again, logged, on version 3.4.

The refusal has run on real pins too: two programs that `escert` refutes, one with an edge
due before it can be queued and one driving a pin it does not own, were refused at the
instruction and tick the model named, and neither edge reached a pin
([the refusal bench](../fpga/tangprimer25k/README.md#the-chip-refuses)).

## 9. What it does

**Record it, speak it.** Point the chip at a transmitter it has never seen, such as an
infrared remote. The capture unit records the waveform, `esclearn` works out the protocol's
timing table, `escgen` turns the table into certified firmware, and the chip then sends new
messages in that protocol, such as a button the remote never sent. The same table gives a
receiver, which reads frames that were never recorded, and a recording that fits no model
is refused with the reason ([20-LEARN](20-LEARN.md)). On the bench the chip learned a 433 MHz
socket remote this way from its own capture of the remote's recorded frames, which the
Pico played into a pin, then sent an address the remote never had, which rc-switch, a decoder
written by other people, read back from the pin on version 3.4
([the learning bench](../fpga/tangprimer25k/README.md#learned-on-the-bench)).

**Pong, on two screens.** Two contexts generate VGA at 640 × 480 and 60 Hz: one makes
the syncs, the other draws a framebuffer from the tape and runs the game in the vertical
blank, and the certificate proves no edge is ever late ([21-VGA-PONG](21-VGA-PONG.md)). On
the bench the same game runs on an OLED as four programs that talk only through queues on
the tape ([23-OLED-PONG](23-OLED-PONG.md)).

![A frame of VGA Pong, drawn from the pins of a simulated run](img/vga-pong.png)

![The OLED on the bench, showing the PONG title screen](img/bench-oled.jpg)

**DOOM, with the chip as its input/output processor.** A Raspberry Pi Pico W runs the
shareware DOOM and hands every frame and sound to the chip over the host link. One context
streams the frames to the OLED over I2C, a second plays the sound as pulse-width modulation,
a third checks the I2C bus and a fourth can record the sound pin. In a three-minute run on
version 3.4, 557,287 sound words and 2,488 frames went over the link with none lost or
dropped (523,797 and 2,342 on version 3.1). It needed two pieces of firmware and no
hardware ([25-DOOM-CONSOLE](25-DOOM-CONSOLE.md)).

![DOOM on the OLED, the chip's RTL on the FPGA bench driving it](img/doom-console.jpg)

**Protocols without new hardware.** Version 3's hardware was complete on 14 November 2026;
the versions since have fixed bugs, added span and cut power, but added no protocol
hardware. Since then OLED Pong with its I2C burst writer, the DOOM console's sound player and nine more protocols have been
added with no hardware change, from an XY2-100 laser-scanner link in four cooperating
contexts to a FlexRay frame with both of its CRCs computed on the chip. Version 3.1's one
new capability, span, came for a Modbus device with its whole data model, and every earlier
program runs on it unchanged.

## 10. Protocols it was not designed for

Every program above is for a protocol someone chose knowing what the chip could do. The
held-out round takes that choice away. On 4 November 2026 a pool of 24 protocols was fixed
and published, each with a public specification and none in the firmware. Eight were drawn
from it at random, by Python's `random.sample` with a fresh 128-bit seed, and the SHA-256
of the drawn list, with a 256-bit salt, was committed before any was written: the pool was
public, and the draw was sealed. The pool itself was
chosen, and it has been in the repository while the hardware went on changing, so the round
shows that the chip takes protocols nobody picked to fit it, not that it takes any protocol.
The seal proves the eight did not change after the draw; that no later hardware change aimed
at them rests on the list having been kept private, not on the seal. The hash was committed
on 5 November; the list was opened on 24 November to write the eight, and the sealed file
was published on 25 November. Version 3's hardware was completed, and version 3.1's span
added, while the list was sealed. Until the seal was opened, only the project's owner could
read the drawn list; the draw itself was run by a session that knew nothing of the project.
The eight were written on 24 November on version 3.1, with the chip, assembler and
simulator as tagged `v3.1`: a MIL-STD-1553B remote terminal, an S/PDIF transmitter, a Microwire
93C46 EEPROM master, a DHT22 sensor host, a BiSS C encoder master, a PS/2 host, a SNES pad
reader and an M-Bus slave. Each was tested against a bus model of the device on the other
end, written by a separate session from the specification and an interface it was given,
and barred from the firmware and its tests; then certified, co-simulated on the RTL, read by an outside decoder
where one exists, and run on the FPGA bench.

All eight fit, each with stated limits, and no instruction was missing. What ran short was
registers and program words, not timing: two programs span two pages, and where a bit is
only a few instructions the protocol sets a floor on the clock, 40 MHz for the 1553B
terminal; every program states its floor in its source, and the assembler refuses a build
below it. Each program's limits, as its results state them: the 1553B terminal runs at 40
to 50 MHz, misses the specification's full receiver tolerance (every crossing moved by
150 ns), and leaves out RT-to-RT transfers and several mode functions; the S/PDIF
transmitter's frame rate follows the clock (48 kHz needs 49.152 MHz) and it sends 16-bit
samples only; the Microwire master needs 16 MHz or more for a 500 kHz clock and reads one
word per command; the BiSS C master clocks at most at the chip's clock / 72, 347 kHz at
25 MHz, and does no control communication or multi-slave chains; the M-Bus slave stretches
each reply stop bit by about 30 ticks, takes telegrams of at most 64 characters and does no
secondary addressing; the SNES reader reads one pad; and the DHT22 and PS/2 hosts have none,
though the PS/2 host leaves the keyboard commands themselves to the chip's own host. The round found no bug in the chip. It found one in escert, which had never
checked that a line-unit configuration is valid and drives only pins its context owns; it
now does, and every certificate reported here is from the corrected checker. The pool, the
seed, the salt and the seal are published, so the draw can be repeated and the seal
checked ([the results](../heldout/RESULTS.md), [the seal](../heldout/README.md)).

## 11. Limits

The guarantee is about the chip's own edges, at the registers that drive its pins. For a
DRIVE it is proved all the way: no head is ever late, a head retires on the tick its
deadline names, and a retiring DRIVE sets its pins' registers at that edge. For a packet
the timing is proved too: its LINE entry retires on its tick and only from the line unit's
owner, so the unit starts at that edge, and every boundary of its bits and cells falls on
the tick the specification gives it, and there the unit writes exactly the levels the
specification gives. A receive is proved as far as its decoded bits: when it starts, when
it samples and what bit it decodes. What the receiver then does with each bit is proved
against a second reference model written from the specification alone: destuffing, the
sync hunt, the bits it stores and the tape writes, its CRC, and the end-of-packet cause and
count. The CONFIG and CRC jobs are proved against a third model of the specification, and
the unit's lockstep test and the co-simulation, which compares every pin on every tick,
check all of it again.
The receive proofs found a bug, fixed in version 3.4: a receive that ended within three
ticks of a completed word's last bit, before the owner's commit cycle wrote that word, lost
the word. Only the external clock and a cell decoder with a sample point of 1 or less end a
receive that soon. Now the receive stays busy until the word is written, and a part word
after it goes to the next tape word. The transmit and
decode proofs found two other places where the RTL departed from the specification, both fixed in version 3.3: the cell
decoder's 12-bit strobe test wrapped once its timer had passed 4,093 (with a sample point
of 4,094 or more, or with both-edge decoding after about 2,046 ticks without an edge), so
an edge there was not taken as a strobe; and with `ext` a 13-bit prefetch test made one
tape read past the last word of a stream of 8,176 bits or more, which changed no pin but
could make one load or store of the owner wait. Both tests are wider now, and version 3.3
is version 3.2 with those two fixes, hardened again ([04-VERIFICATION](04-VERIFICATION.md#limits),
D-79). Its
inputs pass through two-flop synchronisers, so an input change reaches the logic two ticks
after the clock edge that first samples it, and a pulse shorter than a tick may not be
seen, as on any synchronous design. Every input sees the same delay and each edge is seen
on the first tick that samples it, so an interval between two input edges is measured to
within one tick. Deadlines are exact in ticks; in seconds they are as accurate as the clock
the board supplies, and its jitter moves each edge by as much. The non-interference result
holds within its stated scope, for a context that does not use the capture unit and is the
only one that can claim any other unit it uses.
Certificates cover the programs they were computed for, at every clock from 4 to 50 MHz
each admits with its default rates; other rates were checked only at 25 MHz, up to the
highest each program admits, and that a floor stays on the same tick count at every clock
and rate is checked, not proved. A program or build without a certificate is still never
late, only possibly refused. The FPGA bench tests the design, its firmware and its
host interface on real pins; the hardened netlist, and the clock gates, latch banks and
SRAM macros that the FPGA build replaces, are covered by the gate-level suites, the
equivalence proofs and timing sign-off.

The design has fixed capacities. One line unit and one bus timing monitor serve all four
contexts, each owned by one context in a run. A fault stops its context and releases that
context's pins; the chip does nothing to bring a bus it left mid-transaction back to a
known state, which is left to the device at the other end and to the host. Each context
has four general registers and a 256-word page, 512 when it spans. The chip runs at
25 MHz by default and is rated up to 50 MHz. Its pads are Tiny Tapeout's plain digital
I/O, so 10BASE-T and USB need the external parts the bench used, the resistors and
capacitors of section 8. 10BASE-T also allows each station's bit rate only 100 ppm of
error, and Tiny Tapeout measured their demo board's clock at +92 ppm, so for Ethernet the
clock pin is best driven by a dedicated 40 MHz oscillator.

## 12. Check it yourself

`make quickstart` takes `uart_tx` from its source to the chip's RTL in about a minute:
assembled, certified, simulated, read by sigrok's UART decoder, refused a schedule it cannot
keep, then loaded over the SPI host port with the chip's digest compared with the
simulator's. Each headline claim above rests on a check that runs in continuous integration
and can be rerun:

| Claim | Checked by | Rerun |
| --- | --- | --- |
| No edge is ever late, for every program | the unbounded core proof, one PDR task per assertion group (`formal/esc_core.sby`) | `make formal` |
| Every instruction does what the specification says | the instruction checker, proved at every commit (`formal/esc_isa_check.v`, `esc_core.sby` isa) | `make formal-props` |
| The proofs can fail | 170 planted bugs, each of which must make its proof fail (`formal/teeth.sh`) | `make formal-teeth` |
| The signed-off netlist is the design | sequential equivalence of the sign-off netlist and the RTL (`formal/equiv.sh`) | `make equiv` |
| A program can be swapped beside a running one | the non-interference proof (`formal/esc_ni_ind.sby`) | `make formal-v2` |
| The RTL is the machine the specification defines | lockstep co-simulation against the instruction-set simulator | `make cosim-parallel` |
| Every program is certified at every clock it admits, and the chip measures the bound | `escert`, `escert.band` at every kHz from 4 to 50 MHz, and each bound beside the lead the RTL measures | `make cert proof-table` |
| The certificate checker refuses what can fault | 830 planted firmware timing bugs | `make fw-mutants` |
| The tests notice a broken design | 1,027 planted RTL faults | `make mutation` |
| The programs speak the protocol, not our model of it | decoders written by other people, each with a control that must fail | `make judges` |
| The protocols survive pad and board delays | every case with its pins up to three ticks slower each way | `make pad-audit` |
| The layout meets 20 ns and every electrical rule at every corner | the CI harden's sign-off reports, summarised in [physical design](03-PHYSICAL-DESIGN.md#sign-off-results) | `make harden` |
| It takes protocols it was not designed for | eight drawn at random from a public pool by a sealed draw, each from its specification through the bench | [the held-out round](../heldout/RESULTS.md) |
| It runs on real pins | the FPGA bench: six bring-up stages, every program, Ethernet, SWD and USB with real equipment, the DOOM console, the refusal, and a protocol learned on the chip | [the bench](../fpga/tangprimer25k/README.md) |

[Verification](04-VERIFICATION.md) gives each result in full, the workflow that produces it
and how long it takes; the [results page](https://parthdoom.github.io/escapement/#results)
shows the latest run of each on master.

## 13. How it got here

The first version already had the central idea, and each later one added a capability
while keeping it intact. [07-STORY](07-STORY.md) tells that history with the reasons behind
each step, and [06-DECISIONS](06-DECISIONS.md) records every decision with the alternatives
that were rejected.
