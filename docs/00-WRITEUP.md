# Escapement: a protocol engine that is never late

Escapement is a programmable protocol engine for IHP's 130 nm SG13CMOS5L process, built for Tiny
Tapeout on 8 × 4 tiles. Four hardware contexts run firmware that schedules pin writes at absolute
clock ticks. Admission checks whether a write can meet its deadline. The RTL proof shows that a
retiring write updates the pin registers on its deadline tick. Sequential equivalence relates the
RTL to the named ASIC netlists. The firmware library has 107 programs for 62 protocols ([the
list](31-PROTOCOLS.md)), from UART and I2C to a USB keyboard and 10BASE-T Ethernet, and three units
for what firmware cannot do bit by bit: a line unit, a capture unit and a bus timing monitor.

Eight of those programs are for protocols drawn at random from a public pool of 24, the draw
sealed by a hash committed before any was written, and all eight fit. The pool's other sixteen
were written in a second round by one author, without the first round's separation of writer and
judge. All sixteen are certified and pass their cases in lockstep with the RTL. Two carry the
round's own FAIL for a control they miss, and none has run on the FPGA bench ([round
2](../heldout/round2/RESULTS.md)).

Every hardware result here is from FPGA builds of the chip's RTL,
each result naming its version, on which the chip has answered a laptop's ping, typed into it as a
USB keyboard, and been DOOM's display and sound processor. There it has also refused the late and
unowned edges its certificate checker foretold, and learned a remote's protocol from its own capture
of the remote's recorded frames.

I built it because I have chased late edges through my own code, and the competition was
the chance to make a chip that refuses them.

## 1. A promise about time

A protocol is mostly a promise about time. A UART at 115,200 baud promises that every bit lasts
8.68 µs; an I2C target promises to hold its data steady for a minimum time after the clock
falls; a USB device promises to answer a packet within a few bit times. A microcontroller that
speaks a protocol in firmware keeps these promises by being fast enough on average. When it is
not, because an interrupt arrived at the wrong moment or a loop took one path too many, the edge
comes out late and nothing notices. The failure depends on timing that tests rarely reproduce,
so it is found, if at all, by the device at the other end.

The competition asked for a chip that emulates protocols. Escapement's answer is to make
time the one thing the hardware is exact about and to leave everything else to firmware.
The chip knows nothing about UART or I2C; it knows how to put a change on a pin at a given
tick, how to check an input at a given tick, and how to refuse a request it cannot honour.
A protocol, or a device nobody planned for, is then a new program rather than a new chip,
and the timing of every program rests on the same small piece of hardware.

## 2. Deciding an edge, and making it

Firmware schedules a pin write by queuing an **event** with a value and a deadline
taken from the 32-bit tick counter. The deadline names the same tick however long
the program took to compute it. Admission checks whether that tick is still available.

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

At **admission**, a full queue makes the instruction wait. Otherwise the deadline must
be strictly ahead of the commit tick and the remaining queue tail on the 32-bit
timebase. The forward half-range is less than 2^31 ticks, about 43 s at 50 MHz.
DRIVE and EXPECT require a nonzero mask. DRIVE also checks ownership and line-unit
claims. An EXPECT must start after the previous EXPECT window ends. A failed
admission check faults the context and releases its pins.

SEND waits while its line unit is engaged. A SEND with an out-of-range commit deadline
drops the packet and clears Z once its queue-space and line-unit checks have passed.
A SEND with an in-range deadline still has to follow the queue tail
([event queue semantics](11-SEMANTICS.md#6-event-fifo-and-event-engine)).
At the other end of the queue, **retirement** applies the head event on the clock edge
whose tick equals its deadline. Because admission has already refused anything that could
not be on time, a head event can never be found past due. The chip still checks for that
case, and the formal proof shows the check can never fire.

Stop or fault can cancel a due event. A retiring DRIVE updates its owned output
registers on its deadline tick, with line-unit pin operations taking priority. These
hardware checks apply to arbitrary firmware under the core proof's reset and stable
run-configuration assumptions.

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
queue. In the unpaired **barrel**, a running context gets a fetch slot every four ticks,
at cycles t where t mod 4 equals its context number. A valid instruction commits at the
end of cycle t+3. A wait stays in its owner's slots, so another program cannot take over
that time. In this schedule the next fetch comes after the previous commit, so no
forwarding is needed between those instructions.

A few protocols want more throughput from one program. When a context's partner is
switched off, **pair mode** lets it use both slots and issue every two ticks, with a fetch
prediction that is checked against the context's PC in the execute stage before
commit. A wrong guess leaves an empty commit slot. The program store holds 1,024 words in four **pages** of 256, and each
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
edges.

The claim has a stated scope. j may use the line unit and the bus monitor, but
only a unit no other context can claim: each belongs to its first user in a run, and
nothing another context does reaches a unit it does not own. j does not use the capture
unit, whose drain waits for a tape port that every context's loads and stores take, so
what it shows depends on the others' timing. No program word is written into a page j
fetches from: its own page, and its partner's when j spans. And both copies see the same
pins and the same tape, so j reads no pin and no tape word the reloaded context can change:
a bank A pin is bidirectional, so one context's drive is another's input.

The hardware does not enforce this scope; the host software does. Its reload planner (`plan_reload` in
`sw/eschost/live.py`) refuses any reload outside it:

- one that changes the configuration, pairing and span included;
- one beside a context that can reach a capture instruction;
- one beside a context that uses the line unit or the monitor, while another context, the reloaded one
  before or after included, can claim it;
- one that writes a page another running context fetches from, its partner's page included when it
  spans.

A program to be reloaded during a run is therefore given a page of its own.

Two more refusals follow from what the proof assumes. It gives both copies the same tape read
data, so the planner refuses a reload in which the reloaded context, before or after, can write
the tape while another running context can read it, whether with a load or through the line
unit, which reads its configuration and the words it sends from the tape. The proof also gives
both copies the same pins, so the planner refuses to reload a context that owns a bank A pin
beside a context that reads pins (with an input instruction, a line-unit reception or the
monitor). Tape addresses and pin masks come from registers, so those checks are by instruction,
not by address or pin, and refuse some reloads that would be safe.

(Version 3.4's first planner counted only loads as tape reads and made no pin check; an outside
review built a reload it accepted that changed a running WS2812 program's colours. A second
review found that a restart left behind what a program that had halted by itself still held:
driven pins, the line unit, the monitor, a capture still writing to the tape. From version 3.4.2 the
restart releases them.)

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
checker proves the constant. Every reply from the 249-instruction USB keyboard has a
deadline 72 ticks after the end tick the line unit records for the host's packet.
The unit takes that tick from its synchronised input. The host model sees a 75-tick gap
between the pins, or 4.69 bit times, inside USB's 2 to 6.5. A reply may drop if a busy
line unit leaves its deadline stale.

A 10BASE-T bit is 100 ns, two Manchester halves of 50 ns, and at 50 MHz one sample per tick cannot tell an
edge at the bit boundary from one in its middle once the standard's jitter is added. Every
protocol pin is therefore also sampled on the falling clock edge, and the decoder locates
each edge to within half a tick.

Version 3.4.1 adds full-speed USB, 12 Mb/s, four ticks a bit at a 48 MHz clock. The transmitter
already managed it; the receiver gains a four-tick bit timer for that one configuration, and
reads both pins a tick late so that the one-tick SE0 or SE1 of a differential crossover is not
taken as a bit
([D-84](06-DECISIONS.md#version-341-usb-full-speed-receive-and-two-fixes-found-in-review)). Two
directed co-simulations of the whole chip exercise it. One is a preloaded reply to an IN token,
which comes 26 ticks after the token's end of packet in every slot phase, the whole of USB's 6.5
bit times. The other is a SETUP/ACK exchange. A wrong address, PID or CRC gets no reply.

On the FPGA bench, the release build at 48 MHz enumerated on a Windows laptop as a full-speed HID
keyboard ([20 December](../fpga/results/2026-12-20-usb-full-speed/RUNLOG.md)) and typed whole lines
into a window, 6 of 6 exactly, the longest 165 characters and Enter in 332 reports ([22
December](../fpga/results/2026-12-22-bench/RUNLOG.md)). The firmware was written for that bench, and
each image was CHECKED and passed the USB host model before it ran. Its replies are marked MAY DROP:
their timing was tested with the host model, not proved. On the wire the Pico's capture of 20
December has replies 5.5 to 7.0 bit times after the packet, up to half a bit past the limit, and
Windows accepted them all. A full-speed keyboard in the firmware library and measurements at the
connector are still to do.

**The tape and the capture unit.** A second SRAM, the **tape**, is shared by the firmware, the
line unit, the capture unit and the host by a fixed rule. A load or store uses the port in its
own commit cycle. The line unit uses it only in its owner's slots, so only the owner's own loads
and stores can wait for it, and the certificate counts that wait. The capture unit takes any
cycle without a load or store, and the host the cycles left after that. No user of the tape
makes another context wait.

The capture unit records the pin levels and the tick whenever a watched pin changes, and the
host reads records during a run, so a capture streams for as long as the host keeps up. A record
has the same shape as a DRIVE event, so a recorded waveform replays tick for tick. PulseView
records from the chip through its existing logic analyser driver. On the FPGA bench that driver
captured two test waves from the chip at 1 MHz with every edge on its sample, until the bench's
bit-banged host link fell behind after 2.9 ms (on version 3.2, [the
run](../fpga/tangprimer25k/results/2026-11-28-sump/README.md)).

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
the same cycle.

That rules out a late event, and two more properties show that the event reaches the pins on its
tick. A head is due exactly on the tick its deadline names, and retires then unless its context
faults or is stopped. A retiring DRIVE sets the registers of the pins it names at that same
edge. A pin the line unit claims or writes then is the exception, because the specification
orders those writes after a DRIVE.

A packet is carried the same way. Its LINE entry retires only from the line unit's owner, so the
unit starts on that edge. From there the unit is compared with a reference model that knows only
the specification's bit timing (written beside the RTL, inside `src/esc_line.v`, but sharing
none of its logic). Every boundary of the packet's bits and cells falls on the tick the
specification gives it and on no other, and at every boundary the unit writes exactly the levels
the specification gives, from the configuration words, the stream words it read and its own CRC,
stuffing, NRZI and end of packet.

A receive is held to a model of its own, and starts, samples and decodes each bit where the
specification says. A second model, also written from the specification alone, takes each
decoded bit on through destuffing, the sync hunt, the stored bits and tape writes, the CRC and
the end of the receive.

The same approach covers the two other interfaces whose behaviour the specification defines
cycle by cycle. The bus timing monitor is compared in every cycle with a model of its
specification. The host interface is compared, at every point the chip or the host can observe,
with a model of the host protocol that was written from the protocol document alone, before the
interface's RTL was read. Seven points the document left open, timing among them, were then
settled as the RTL has them, each marked in the model; the two places where the RTL differed
from the document's text are switches, and the proof runs with both as the document now reads.

The guarantee needs other properties beside these. An open-drain pin is never driven high, and a
faulted context drives none of its pins. A live program write never touches a running context's
fetch. Every decision made a cycle early equals the one made on time. Every user of the shared tape
port reads the word last written and waits for the port as the specification says. The execution
digest is the one the specification defines. Every property and its method is listed in
[04-VERIFICATION](04-VERIFICATION.md#formal-proofs).

**Every instruction does what the specification says.** Never late says what the chip never
does; it does not say that ADD adds. A separate checker restates each of the 55 instructions
from the specification alone. It says what the instruction must do to its context's registers,
flags, PC, event queue and telemetry, and which operation and operands it must hand the line
unit or the monitor. The checker is proved against the core at every commit, for every program
and every reachable state. That the word committed is the program's word at the context's own PC
is proved beside it.

The proof found one error, and it was in the specification, not the chip: GETM sets
the Z flag in both the RTL and the simulator, from the value it reads, as GETP, GETI, GETX and
GETC do, but the specification listed it as leaving Z alone. The co-simulation could not see
this, because its two models agree. The same checker also runs inside the co-simulation, so
every simulated commit is checked against the specification as well as against the simulator.

**The netlist is the design.** The gate-level netlist from the sign-off flow is proved
sequentially equivalent to the RTL, so the properties hold for the netlist itself. Yosys
flattens both designs into a miter that gives them the same pins, the same clock and the same
SRAM read data, a shared free input. The miter compares 337 bits on every step: every chip
output, every input of the SRAM macros (address, data and enables) and the reset synchroniser's
output. ABC's `dprove` searches 19 steps for a difference, then matches the two designs'
registers by signal correspondence and closes the proof by induction. The RTL is read with the
standard-cell define, as it is hardened, so the latch banks and clock gates are the same library
cells in both designs and the miter covers them as logic. A separate proof shows that each of
those banks equals a flip-flop with an enable at every instant. In it the clock is left
unconstrained, and the gated clock is never high while the clock is low and rises only on a
clock edge, so it cannot glitch. The gate-level chip tests also run with SDF delays from the
routed layout at 20 ns at all three corners.

**Tripwires.** Twelve of the proved properties, never late among them, are also built into
the chip as small monitors that set a sticky flag the first time their property is seen
broken. The proofs say no flag can ever set. A manufacturing defect or a wrong assumption
about the environment that breaks one of these twelve properties therefore shows up as a
named flag rather than as a puzzling failure; one that breaks none of them is not seen
this way.

The archived v3.4 record contains 146 passing proof, cover and bounded-check tasks, including
R2's separate retry. Its 169 planted controls exercise the proofs' ability to fail. The later
`m13-tick` check brings the documented total to 170. The release's formal run plants 194:
version 3.4.1 added controls for its full-speed USB receive and its review's fixes. 117 of them
fail with a counterexample from reset. The other 77, the 73 in single instructions among them,
fail in the induction step. That shows that the proof no longer closes, and leaves open whether
the bug can be reached ([release formal
CI](https://github.com/parthDOOM/escapement/actions/runs/50208602959)).

## 6. Checking the checks

Proofs cover the properties that were written down. The rest of the design is checked by
methods chosen so that each can catch what the others miss.

**Two implementations of one specification.** The machine is defined once, cycle by
cycle, in a normative specification ([11-SEMANTICS](11-SEMANTICS.md)), and implemented
twice: in the RTL and in a Python instruction-set simulator that shares nothing with it but
the instruction encodings, so the two cannot agree on a bug through shared code. A
co-simulation runs both side by side and compares commit records, pins on every tick,
and debug-visible state and all 256 tape words at the end. The v3.4 run compared 191 random programs, 100 programs aimed
at the specification's corners and 85 firmware cases, each against independent bus models, on both the behavioural RTL and the
standard-cell build, and found no difference. The instruction checker of section 5 runs
inside it as a third opinion on every commit, written from the specification by itself.

**The digest.** The chip folds commits, general-purpose register writes and sampled
output changes into a 32-bit execution digest. After a board run the host reads it over
SPI and compares it with the simulator's prediction. Different traces can produce the
same signature. Lockstep compares the records directly.

**Certificates, and the chip checking them.** A static analyser, `escert`, runs a zone
analysis over every path of a firmware and proves a lower bound on how early each event is
queued before its deadline. CHECKED excludes admission faults for the analysed build
and configuration under the certificate's assumptions, for arbitrary bus timing.
MAY DROP identifies a SEND whose successful admission is conditional. Examples include
`can_tx_lu`, `spi_tx`, `ws2812_lu` and `spdif_tx`. The two Ethernet transmitters have
proved leads of 13 ticks for frames and 48 for link pulses. `usb_hid` replies are proved
on time on a quiet line. A wait for an engaged line unit can leave a reply's deadline
stale.

Planted bugs and the measured leads exercise the checker's soundness. The held-out round found a
gap in its treatment of a line-unit configuration (section 10). The checker analyses each
context alone, as the barrel allows. A commit moves time by four ticks, or two in pair mode.
WAITT resumes at the first eligible slot at or after its deadline. A wait for an input or a
mailbox word can take any amount of time. The pins, the tape and the mailboxes are unknown
inputs. The checker reads tape words holding a line-unit configuration as constants that the
host must preserve during the run. The chip measures the minimum lead of each context as it
runs. In the VGA Pong firmware, the certificate proves that every edge of the video signal is
queued at least 1,597 ticks early in the sync context and 8 ticks early in the picture context.
The simulator, the RTL, the gate-level netlist and the FPGA all measure exactly 1,597 and 8.

All 107 programs are certified under the assumptions above, in 124 contexts. On the RTL of
version 3.4.1, the shipped programs' 85 co-simulation cases measure 86 finite bounds: 69 exactly,
17 with a larger lead, none with a smaller one. Round 2's 96 cases measure 104: 98 exactly and
none smaller ([the](https://github.com/parthDOOM/escapement/actions/runs/51077029192)
[runs](https://github.com/parthDOOM/escapement/actions/runs/51127415761)).

`escert` is itself a program, and unproved. Twenty-seven soundness bugs have been found in it, by
planted bugs, random programs, the held-out round and reviews, and each has a test that fails on
the old code ([the list](04-VERIFICATION.md#soundness-bugs-found-in-escert)).

In the [v3.4.1 clock-band sweep](04-VERIFICATION.md#clock-band-refresh-after-the-specification-audit),
82 programs were assembled at every integer kHz from 4 to 50 MHz with their
default protocol rates. All 3,009,183 admitted builds were CHECKED and the
assembler refused 762,899. A separate [low-clock sweep](04-VERIFICATION.md#below-4-mhz-clock-guards)
covered 14 programs at 1–4,000 kHz with default protocol settings. The guards preserve
the 42,388 CHECKED builds and reject 10,411 previously admitted builds that lacked a
CHECKED certificate.

**Planted timing bugs.** A checker that accepted everything would pass that test too, so
escert is attacked the way the RTL's tests are. A campaign plants the timing bugs firmware
authors make, one at a time in each shipped program (a wait deleted, a delay cut to a
quarter, a branch inverted), and attacks each mutant on the simulator with random inputs,
its bus models and a host that never pauses. With firmware 91, of 840 mutants, escert
certified 611, none of which faulted under any search; refuted 203, each with inputs that
reproduce the fault; and could not decide 26, which are never counted as safe. A certificate
is about timing, not function: 159 of the certified mutants still break their protocol, and the
bus models catch them. The campaign also found three bugs in escert itself.

The v3.4.1 release campaign at `7c9ee21` ran 837 mutants. escert refuted 187 with
reproducers, left 34 unproved and certified 616, none of which faulted in the checks.
Protocol checks rejected 162 of the 311 certified mutants they exercised.
[Firmware mutation CI](https://github.com/parthDOOM/escapement/actions/runs/50041804717)

**Mutation testing.** To check the tests themselves, faults are planted in the RTL one at a time
across every module and simulated on the PDK's standard-cell models. A fault the tests do not
notice is a hole in the tests, to be closed with a new test, proved to change no output, or
excluded with a written argument. At `ce3139c`, the v3.4.1 campaign planted 1,028 faults. The
suites caught 935, equivalence proved 34 to change no output, and 59 were excluded with written
arguments. A new host check catches a change to the default program page at reset. [Release RTL
mutation](https://github.com/parthDOOM/escapement/actions/runs/50208602752)

The same revision passed 2,737 software tests with seven skipped, 108 lockstep cases in
each of two builds, and all 91 timing certificates. All 151 formal proof, cover and
bounded-check tasks passed, and all 194 controls produced the expected proof failures.
[Release test CI](https://github.com/parthDOOM/escapement/actions/runs/50208602692) ·
[Release formal CI](https://github.com/parthDOOM/escapement/actions/runs/50208602959)
On master at `7f2d6b0` the test, GDS and both mutation workflows passed again with the
same results and the same layout, and with one more software test, 2,738 in all
([verification](04-VERIFICATION.md#in-ci)).

**Real devices as oracles.** Models written from datasheets can share a misreading with the
firmware they test, so recordings of real hardware, from a USB Power Delivery charger to a model
railway's command station, are used as oracles too. They found three bugs. A UART receiver lost
a byte sent straight after a stop bit at 460,800 baud. An I2C EEPROM program faulted below 20
MHz. A PS/2 device began a frame 2 µs after a PC stopped inhibiting the clock, where a device
must wait 50 µs. A test that judged I2C timing from the waveform itself, not from the model,
found monitor intervals one tick short in both the RTL and the simulator, which lockstep
comparison cannot see because the two agreed. All four are fixed, and each has a test that fails
on the old code.

**Outside judges.** For every program whose protocol someone else's software can read,
that software reads the pins of its simulated run and must decode what the test asked for:
sigrok's decoders, the IRMP infrared library, Wireshark's dissectors, the rtl_433 receiver
and rc-switch's receiver code. The decoders agree on 79 of the 91 programs in v3.4.
The [verification chapter](04-VERIFICATION.md#outside-judges) lists the other twelve.
The puzzle chip ([firmware 91](26-PUZZLE-CHIP.md)) has judges of its own: the gate
netlist recovered from its layout and the puzzle's own waveform. Each judge has a
control: the same recording with one pulse inverted must fail it. The same runs are
repeated with every pin delayed by up to three ticks each way, 60 ns at 50 MHz, a margin
meant to cover the pads and the board, whose delay on this process has not been
characterised, and every protocol still works.

## 7. The layout

Version 3.4.1 occupies 8 × 4 Tiny Tapeout tiles, 1724.16 × 710.64 µm, with 42,113 standard
cells, a 1,024 × 32 program store and a 256 × 32 tape, at 67.3% utilisation. Wiring limits it,
not cell area. Four metal layers carry signals. Two of them run horizontally, and one of those
is shared with the cells' own pins and rails. Each SRAM blocks three of the four over its
footprint, so the floorplan puts both memories in one column on the east side and leaves the
logic a single rectangle.

The layout is signed off at 20 ns at all three corners, so the chip is rated for clocks up to 50
MHz. It was hardened locally with the pinned shuttle flow, passes setup at every corner at 20 ns
with +0.134 ns of fast-corner hold slack, and is clean for slew, capacitance, DRC, LVS and
antenna. It needed a placement density of 61.9% and a shorter repair wire limit ([the v3.4.1
layout record](03-PHYSICAL-DESIGN.md#v341-layout)). The from-scratch CI harden at `7c9ee21`
reproduced the layout geometry and byte-identical netlist, and passed shuttle precheck and both
netlist equivalence checks. Setup at the slow corner passes down to 17.0 ns. (Version 3.4, with
39,699 cells at 64.8%, passed down to 17.4 ns with +0.128 ns of hold slack.) For versions 3.3
and 3.4 the CI and local builds also produced identical netlists (v3.4's CI run 47016971906 used
`2267b0e`).

Power follows one rule: pay only for work. A register that is not being written does not see the
clock. Most of the large banks are latches, 44% smaller in area than flip-flops. Each memory is
selected only in the cycles that read it, and a context waiting on a `WAIT` reissues its held
instruction instead of reading the program store again. The first netlist spent 93% of its busy
power doing nothing.

The figures come from gate-level simulation of the routed layout, with the wiring extracted from
its routes, at the typical corner. At 25 MHz version 3.4.1 uses 2.22 mW sending a UART and 1.42
mW stopped, and at the rated 50 MHz 4.41 and 2.84 mW. Sending a 10BASE-T frame through the line
unit, at the 40 MHz it needs, takes 4.59 mW. The first v1.1 release, measured the same way, used
3.25 and 2.33 mW.

Measured the way every earlier version was, after clock-tree synthesis with the wiring estimated
from placement, version 3.2, whose clock gating versions 3.3 to 3.4.1 keep, uses 1.85 and 1.27 mW
against 4.42 and 3.36 mW for version 3.1. Those estimates leave out the routed wires' load, so they
are compared only with each other, never with the routed figures above. What a stopped chip still
spends goes to the registers that must keep running, such as the pin synchronisers and the host
link, and to the clock tree and its gates ([power](15-POWER.md)).

## 8. On the bench

The chip's RTL runs on an FPGA. Every hardware measurement in this write-up is from this
bench; the layout's figures above come from sign-off analysis and gate-level simulation.
A Sipeed Tang Primer 25K plays the chip, and a Raspberry Pi Pico W plays the Tiny Tapeout demo board, running the repository's
bring-up script unchanged through a small shim. The script tests the link, every memory and every pin, then runs
every firmware and compares the chip's digest, state and measured leads with the model's
prediction and the certificate.

![The bench: a Raspberry Pi Pico W wired to a Sipeed Tang Primer 25K Dock](img/bench-setup.jpg)

On 22 December 2026 every bench in this section ran on the version 3.4.1 release bitstream (RTL
of `ce3139c`), one after another in one session, and each passed ([the
record](../fpga/results/2026-12-22-bench/RUNLOG.md); [the
bench](https://parthdoom.github.io/escapement/fpga/)). Several first failed on the breadboard or
in the bench's harness; the record gives each failure, how it was found and the fix, and no fix
touched the chip or its programs. All 91 library programs ran at 25 MHz. Each matched the
reference model and kept its certified lead, as on every run since version 3.4 ([18
December](../fpga/results/2026-12-18-v341-regression/RUNLOG.md) the last before it). Round 2's
sixteen have not run on the bench.

70 of the 91 match by the digest the board predicts and checks, `westminster`, a 16-second
chime, among them. The other 21 neither halt nor settle into a pattern the board can hold. The
board runs each of those for 40 ms, stops it and records its digest, state, registers, pins and
first fault. The laptop then replays the model to the point where its digest is the chip's, and
finds the whole record equal there ([bring-up](16-BRING-UP.md#2-build-the-bundles-on-the-pc)).
(On versions 3.1 to 3.3 the board judged those 21 only by their first fault.)

The puzzle chip, firmware 91, is also played by the Pico as the puzzle's own tester would play
it: 113 input sequences on each value of the net its layout leaves undriven. The judge compared
18,847 readings of the output byte and success flag per image, starting at each sequence's
second rising edge. All matched the reference model ([the puzzle
bench](../fpga/tangprimer25k/README.md#the-puzzle-chip)).

The chip talks 10BASE-T Ethernet with a laptop through resistors, capacitors and a patch cable
cut open at one end. On version 3.4.1, on 22 December, `eth_tx` sent 20 of 20 frames in three
runs, counted by the laptop with no error. `eth_rx_bench` received 32 of 32 of the laptop's
frames with a good check sequence. `eth_trx`, with the Pico as the IP stack, answered 9 of 10 of
the laptop's pings and echoed 19 of 20 UDP datagrams intact. Ping needed one addition to the
circuit, a pull-down on each transmit line (1 kΩ and 10 kΩ), which holds the lines while the
chip has released them. Without it `eth_trx`'s frames did not reach the laptop, though
`eth_tx`'s did.

On versions 3 and 3.1 `eth_tx` also sent 20 of 20. `eth_rx` received 20 of 20, and then 25 of 25
with the receive threshold's bias at 1.12 V (fewer at a lower bias: 41 of 47 at 1.04 V, 13 of 38
at 0.93 V). `eth_trx` answered 7 of 10 pings ([the Ethernet
bench](../fpga/tangprimer25k/README.md#ethernet-10base-t-2026-11-16)).

The chip also debugged a real RP2040 over Serial Wire Debug, both of its cores. sigrok's `swd`
decoder saw every access in a third-party analyser's recording exactly as the chip reported it
([the SWD bench](../fpga/tangprimer25k/README.md#swd-the-chip-debugs-an-rp2040-2026-11-17)).

Through two resistors, `usb_hid` enumerated on a laptop's USB port as a low-speed keyboard and typed the
line it was given, six runs out of six, the longest 151 characters ([the USB
bench](../fpga/tangprimer25k/README.md#usb-keyboard-2026-11-22)). Clocked at 48 MHz, the chip
typed lines as a full-speed (12 Mb/s) keyboard too, six of six, the longest 165 characters and
Enter. The full-speed firmware was written for the bench, and every image was CHECKED with its
replies marked MAY DROP (section 4); a full-speed keyboard in the library and measurements at
the connector are still to do. All of these ran on version 3.4.1 on 22 December; SWD and
low-speed USB had first run on versions 3 and 3.1 in November, and full-speed USB first sent a
key on 20 December ([the full-speed run](../fpga/results/2026-12-20-usb-full-speed/RUNLOG.md)).
The DOOM console below ran on versions 3.1, 3.4 and 3.4.1.

The bench also ran the timed contracts and the admission kernel of
[28-CONTRACTS](28-CONTRACTS.md), which until then had run only in simulation. The I²C controller
compiled from a timed contract gave the hand-written controller's outcomes on the chip, late
data, a stretched clock and a timeout, with its clock inside the contract's minima on an
outside recording. `load_checked` ran unchanged on the laptop with every frame going over the
real host link: it admitted one image, and refused four (no certificate, a certificate with a
state removed, another image's certificate, a different clock) without sending the chip a
frame. And with the I²C pair running, the SPI target beside it was replaced live four times,
switching SPI mode each time, while every I²C command was served inside the contract's
minima and every SPI READ returned the tape at its address
([the record](../fpga/results/2026-12-22-bench/RUNLOG.md)).

The refusal has run on real pins too. `escert` refutes two programs, one with an edge due before
it can be queued and one driving a pin it does not own. The chip refused both at the instruction
and tick the model named, and neither edge reached a pin, last on version 3.4.1 on 22 December
([the refusal bench](../fpga/tangprimer25k/README.md#the-chip-refuses)).

## 9. What it does

**Record it, speak it.** Point the chip at a transmitter it has never seen, such as an infrared
remote. The capture unit records the waveform, `esclearn` works out the protocol's timing table,
`escgen` turns the table into certified firmware, and the chip then sends new messages in that
protocol, such as a button the remote never sent. The same table gives a receiver, which reads
frames that were never recorded, and a recording that fits no model is refused with the reason
([20-LEARN](20-LEARN.md)). On the bench the chip learned a 433 MHz socket remote this way, from
its own capture of the remote's recorded frames, which the Pico played into a pin. It then sent
an address the remote never had, and rc-switch, a decoder written by other people, read it back
from the pin. That has held since version 3.4, last on version 3.4.1 on 22 December ([the
learning bench](../fpga/tangprimer25k/README.md#learned-on-the-bench)).

**Pong, on two screens.** Two contexts generate VGA at 640 × 480 and 59.5 Hz at 25 MHz: one makes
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
version 3.4, the logs report 557,287 sound words and 2,488 frames with zero lost or
dropped (523,797 and 2,342 on version 3.1). On version 3.4.1 a scripted 65-second run
recorded 817 frames and 181,418 sound words on 22 December (765 and 170,458 on 13 December),
with zero I2C errors, lost frames or dropped words in its telemetry
([25-DOOM-CONSOLE](25-DOOM-CONSOLE.md)).

![DOOM on the OLED, the chip's RTL on the FPGA bench driving it](img/doom-console.jpg)

**Programs added after version 3.** After 14 November 2026, additions included OLED Pong,
DOOM audio, XY2-100 in four cooperating contexts, a FlexRay frame with both CRCs computed
on the chip, and the puzzle emulation. Version 3.1 added span for the full Modbus data
model. Version 3.4.1 added the four-tick full-speed USB receive mode (section 4).

## 10. Protocols it was not designed for

The project fixed a pool of 24 candidates on 4 November 2026 using public specifications or
published interface references. It excluded programs already in the firmware; three entries, the
PS/2 host, the DMX512 receiver and the MIDI receiver, are the other end of a protocol the library
already had, and the PS/2 host was among the eight drawn. Eight were drawn from it at random, by
Python's `random.sample` with a fresh 128-bit seed, and the SHA-256 of the drawn list, with a
256-bit salt, was committed before any was written: the pool was public, and the draw was sealed.
The experiment covers a random sample from the chosen pool. The seal commits to the list. The
hardware-selection claim depends on the list being kept private during development. The hash was
committed on 5 November; the list was opened on 24 November to write the eight, and the sealed
file was published on 25 November.

Version 3's hardware was completed, and version 3.1's span added, while the list was sealed. Until
the seal was opened, only the project's owner could read the drawn list; the draw itself was run
by a session that knew nothing of the project. The eight were written on 24 November on version
3.1, with the chip, assembler and simulator as tagged `v3.1`: a MIL-STD-1553B remote terminal, an
S/PDIF transmitter, a Microwire 93C46 EEPROM master, a DHT22 sensor host, a BiSS C encoder master,
a PS/2 host, a SNES pad reader and an M-Bus slave.

Each was tested against a bus model of the device on the other end, written by a separate
session instructed to use the specification and supplied interface. All 25 planted variants were
caught. All eight programs were certified and co-simulated. Six had outside decoders for the
simulated pins. Seven passed FPGA capture checks, on version 3.1 and again on the version 3.4.1
release bitstream on 22 December: the M-Bus slave answered a live master, and the other six were
judged on the chip's side of the bus, with no device attached. The 1553B terminal stayed idle
during bring-up.

All eight fit within their tested scope using the existing ISA. Registers and program words
constrained the designs. Two programs span two pages, and where a bit is only a few
instructions the protocol sets a floor on the clock, 40 MHz for the 1553B terminal.

Each program has limits, which its results state:

- **1553B terminal:** runs at 40 to 50 MHz, misses the specification's full receiver tolerance (every
  crossing moved by 150 ns), and leaves out RT-to-RT transfers and several mode functions.
- **S/PDIF transmitter:** its frame rate follows the clock (48 kHz needs 49.152 MHz), it sends 16-bit
  samples only, and its per-frame SEND carries MAY DROP.
- **Microwire master:** needs 16 MHz or more for a 500 kHz clock, and reads one word per command.
- **BiSS C master:** clocks at most at the chip's clock / 72, 347 kHz at 25 MHz, and does no control
  communication or multi-slave chains.
- **M-Bus slave:** stretches each reply stop bit by about 30 ticks, takes telegrams of at most 64
  characters and does no secondary addressing.
- **SNES reader, DHT22 host, PS/2 host:** one pad, the tested sensor format, and no keyboard commands, which
  are left to the host computer.

The round found a missing line-unit configuration check in escert. Its reported
certificates use the corrected checker. The later specification audit corrected gaps shared
by the firmware and bus models for 1553B, BiSS C, DHT22 and Microwire. The pool, the seed,
the salt and the seal are published, so the draw can be repeated and the seal checked ([the
results](../heldout/RESULTS.md), [the seal](../heldout/README.md)).

The second round wrote the other sixteen on version 3.4.1, 22 December. One AI session wrote
each protocol's model, cases and program, so it shows that the chip takes them, not that a
program written blind passes its judge. Of 186 timing bugs planted in them, escert refused 48
and certified 138. None of the certified ones faulted in the searches, and the bus models caught
85 of them as broken protocol. A review the next day found faults in the programs that their own
cases had not shown, among them a sensor that could hold its bus for a host that had stopped,
and checks the models stated but did not make. Both are fixed, and the
[results](../heldout/round2/RESULTS.md#after-the-round) list them.

## 11. Limits

The deadline guarantee applies at the digital registers that drive the pins. A queued head is
due on its deadline tick. Stop or fault can cancel a due event. A retiring DRIVE sets its owned
pin registers on that tick, with line-unit writes and releases taking priority. Stop, reset,
fault release and line-unit control can also change a pin's value or output enable.

Value and enable are two registers that meet in a gate, so a released pin first driven high can read low
for as long as one arrives before the other. In version 3.4.1's layout that is at most 0.63 ns, on
`uo_out[6]` at the slow corner, and under 0.18 ns on every other pin (worst case from the layout's delay
files, before the pad).

A LINE entry from the owner starts a pending packet at retirement. The packet's bit and cell
boundaries and levels follow the specification. The receive proofs cover when it starts, when it
samples and what bit it decodes. What the receiver then does with each bit is proved against a
second reference model written from the specification alone: destuffing, the sync hunt, the bits it
stores and the tape writes, its CRC, and the end-of-packet cause and count. The CONFIG and CRC jobs
are proved against a third model of the specification, and the unit's lockstep test and the
co-simulation, which compares every pin on every tick, check all of it again.

The receive proofs found a bug, fixed in version 3.4: a receive that ended within three ticks of a
completed word's last bit, before the owner's commit cycle wrote that word, lost the word. Now the
receive stays busy until the word is written, and a part word after it goes to the next tape word.

The transmit and decode proofs found two other places where the RTL departed from the
specification, both fixed in version 3.3. The cell decoder's 12-bit strobe test could wrap at
timer values of 4,094 or 4,095, so an edge there was not taken as a strobe. With `ext`, a 13-bit
prefetch test made one tape read past the last word of a stream of 8,176 to 8,191 bits. That
read changed no pin, but could make one load or store of the owner wait. Both tests are wider
now, and version 3.3 is version 3.2 with those two fixes, hardened again
([04-VERIFICATION](04-VERIFICATION.md#limits), D-79).

A review of version 3.4.1 found two more, reached by no program here and fixed in that version.
A context stop of the line unit's owner, on the edge where its CONFIG completed invalid, still
recorded the CONFIG's fault, though the specification lets the stop win (D-83). The
transmitter's 9-bit monitor count wrapped at 512 instead of stopping at 511, so an abort past
bit 511 reported the wrong bit (D-85). The T2 reference check covers the corrected count.

A review of the released version on 23 December found four more, which need an unusual program
or host. A SEND cancelled by an OFF left its queue entry behind, and the next packet started at
the cancelled one's deadline. A context restart kept what the old program held: its pins, the line
unit, the monitor and a running capture. And ticks are compared over half the 32-bit range, so a tick
the chip kept from more than 2^31 ticks ago, 43 s at 50 MHz, an ordinary wait for a host, counted as
ahead again: a deadline that had passed was waited for, and a program that checked its bus with
EXPECT after such a wait was stopped. All four were in the specification, so the simulator, the RTL and
the proofs agreed on them. Tests that compare the chip with itself found the last ones: the same
program after a short and a long wait, and after a restart and from the start. The source
fixes them as version 3.4.2 ([11-SEMANTICS](11-SEMANTICS.md)), each with a property and
planted bugs; the layout and bench figures in this write-up are version 3.4.1's.

The digital input model uses a two-tick synchroniser and a separate falling-edge sample
for line-unit modes that use the half-tick sampler. Pulses between samples may be missed.
Intervals between edges observed through the same rising-edge sampling path are quantised
to one tick in the model. The supplied clock and the delays through the pads, multiplexer
and external circuit affect elapsed times at the connector. The non-interference result
requires the stated ownership and reload rules, including exclusive claims on shared units
and the exclusion of capture for the protected context.

Certificates cover the assembled image and configuration under their stated assumptions.
Ordinary FPGA bundles require a `CHECKED` certificate for each enabled context. The
core's checks on deadlines and ownership also apply to deliberately uncertified diagnostic
programs. The FPGA bench exercises physical pins and the host interface. Gate-level tests,
equivalence under the documented memory assumptions and routed timing analysis apply to the
named ASIC netlists. The SRAM wrapper proof with the vendor model is bounded to 10 cycles
([verification limits](04-VERIFICATION.md#limits)).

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

A context issues one instruction every 4 ticks, or every 2 when it pairs with a neighbour, so
where a bit takes a few instructions the protocol sets a floor on the clock or a ceiling on its
rate. The 1553B terminal needs 40 MHz, and the BiSS C master clocks at most at the chip's clock
/ 72 (section 10). A PIO state machine issues one instruction per cycle and reaches higher bit
rates.

`escert` and the admission kernel are tested, not proved. The kernel is 333 lines and accepts 39
of the 108 programs in `firmware/`, none that `escert` does not certify. `escert` is held to its
claims by the planted timing bugs of section 6, and by the simulator's attacks on every one of
them it certifies.

Timed contracts and live reload ran in simulation, the contract images also on the v3.4.1
netlist with SDF timing, and on the FPGA bench; there each reload landed between I²C
transactions, so a reload in the middle of one is covered by simulation only
([contracts](28-CONTRACTS.md)).

## 12. Check it yourself

`make quickstart` takes `uart_tx` from its source to the chip's RTL in about a minute:
assembled, certified, simulated, read by sigrok's UART decoder, refused a schedule it cannot
keep, then loaded over the SPI host port with the chip's digest compared with the
simulator's. Each headline claim above rests on a check that can be rerun; all but the last
two, the held-out round and the bench, run in continuous integration:

| Claim | Checked by | Rerun |
| --- | --- | --- |
| No queued head is past its deadline | the unbounded core proof, one PDR task per assertion group (`formal/esc_core.sby`) | `make formal` |
| Every instruction does what the specification says | the instruction checker, proved at every commit (`formal/esc_isa_check.v`, `esc_core.sby` isa) | `make formal-props` |
| The proofs can fail | 194 planted bugs in the release's formal run, 117 with a counterexample and 77 in the induction step. Each prevents its proof from passing. | `make formal-teeth` |
| The signed-off netlist is the design | sequential equivalence of the sign-off netlist and the RTL (`formal/equiv.sh`) | `make equiv` |
| A program can be swapped beside a running one | the non-interference proof (`formal/esc_ni_ind.sby`) | `make formal-v2` |
| The RTL is the machine the specification defines | lockstep co-simulation against the instruction-set simulator | `make cosim-parallel` |
| Every program is certified, and the chip measures the bound | `escert`, and each bound beside the lead the RTL measures | `make cert proof-table` |
| The certificate checker refuses what can fault | 837 planted firmware timing bugs in the release's campaign | `make fw-mutants` |
| The tests notice a broken design | 1,028 planted RTL faults in v3.4.1 | `make mutation` |
| The programs speak the protocol, not our model of it | decoders written by other people, each with a control that must fail | `make judges` |
| The protocols survive pad and board delays | every case outside round 2 with its pins up to three ticks slower each way | `make pad-audit` |
| The layout meets 20 ns, slew and capacitance at every corner, with the library's 12 fanout flags accepted | the CI harden's sign-off reports, summarised in [physical design](03-PHYSICAL-DESIGN.md#v341-layout) | `make harden` |
| It takes protocols it was not designed for | eight drawn at random from a public pool by a sealed draw, each from its specification to the bench (only M-Bus with a live device there) | [the held-out round](../heldout/RESULTS.md) |
| It runs on real pins | the FPGA bench: six bring-up stages, every program, Ethernet, SWD and USB with real equipment, the DOOM console, the refusal, and a protocol learned on the chip | [the bench](../fpga/tangprimer25k/README.md) |

[Verification](04-VERIFICATION.md) gives each result in full, the workflow that produces it
and how long it takes; the [results page](https://parthdoom.github.io/escapement/#results)
shows the latest run of each on master.

## 13. How it got here

The first version already had the central idea, and each later one added a capability
while keeping it intact. [07-STORY](07-STORY.md) tells that history with the reasons behind
each step, and [06-DECISIONS](06-DECISIONS.md) records every decision with the alternatives
that were rejected. [29-AI-USE](29-AI-USE.md) describes how AI assistants were used, who worked
with them, and how their work was checked.
