# Architecture

This chapter is a guided tour of the machine. It explains what each block does, why it is
built that way, and how the blocks share one sense of time. The exact, cycle-by-cycle
definition of every behaviour described here is in [11-SEMANTICS](11-SEMANTICS.md).

## The problem, and the one idea

A protocol is mostly a promise about time. A UART at 115,200 baud promises that each bit
lasts 8.68 µs. An I2C target promises to hold its data line steady for a minimum time
after the clock falls. A USB device promises to answer a packet within a fixed number of
bit times. A chip that speaks many protocols in firmware, as a microcontroller does when
it bit-bangs, has to keep all of these promises at once, and it usually keeps them by
being fast enough on average. When it is not fast enough, for example because an
interrupt arrived at the wrong moment, the edge simply comes out late, and nothing in the
system notices.

Escapement is built around a different arrangement. A program never drives a pin
directly. Instead it prepares an **event**, which says what the pins should become and the
exact clock tick at which that should happen, and hands the event to a small timing unit.
The timing unit checks the event at admission. A pin change it admits takes effect at
the clock edge ending the deadline cycle unless a stop or fault cancels it. A deadline
that fails the timing checks faults the context. When a SEND deadline fails the check
against the current tick, the packet is dropped and the program reads Z = 0. The proof
for every program is in [04-VERIFICATION](04-VERIFICATION.md).

The rest of the chip is built around that one idea. Checking an input, sampling a bit,
recording a waveform and measuring the chip's own timing all use the same timebase and
the same queue discipline. The result is a chip that "knows time, not protocols": UART,
SPI, I2C, CAN, USB and the rest are all firmware, and a protocol nobody planned for is a
new program rather than a new chip.

## A tour in one picture

```mermaid
flowchart LR
    Host[Host link<br/>SPI, 4 pins] --> HI[Host interface<br/>commands, mailboxes]
    HI --> PS[Program store<br/>four pages of 256 words]
    PS --> Core[Core<br/>four contexts in a barrel]
    Core --> Q[Event queues<br/>one per context]
    Time[Tick counter<br/>32 bits] --> Q
    Q --> Pins[Pin banks A and B<br/>with ownership]
    Pins --> In[Input sampling<br/>two-flop synchronisers,<br/>half-tick sampler]
    In --> Core
    In --> Cap[Capture unit]
    In --> Mon[Bus timing monitor]
    In --> LU
    Core <--> Tape[Tape<br/>256 words]
    Cap --> Tape
    HI <--> Tape
    Q --> LU[Line unit<br/>packet bit work]
    LU <--> Tape
    LU --> Pins
    Core --> Obs[Telemetry, digest,<br/>tripwires]
    Obs --> HI
```

Reading the picture from left to right: a **host**, such as a microcontroller or a PC
with a USB-to-SPI adapter, loads programs into the **program store** and starts them. The
**core** runs up to four programs at once, one per **context**. Events wait in each
context’s **event queue**. At the deadline, a DRIVE changes the pins, a LINE event can
start a packet, and SAMPLE and EXPECT use sampled inputs. The pin banks feed the
**input sampling** circuits before the protocol logic reads them. Alongside the core sit
four helpers that share the same timebase: the **tape**, a second memory for data and
recordings; the **capture unit**, which records pin changes onto the tape; the **line
unit**, which does the per-bit work of packet protocols such as USB, CAN and Ethernet; and
the **bus timing monitor**, which checks sampled edge intervals on either bank, including
pins the chip drives.
Finally, the chip measures itself, and the host can read those measurements at any time.

The sections below take these blocks one at a time.

## Time

The chip has one clock and one 32-bit **tick counter**, `now`, which counts clock cycles
from the start of a run. Every deadline in the machine is an absolute value of this
counter, not a delay relative to "now". This choice is what makes the guarantee
possible: an absolute deadline means the same thing however long the program took to
compute it, so the time a program spends deciding what to do next never leaks into when
its edges happen.

At the default clock of 25 MHz a tick is 40 ns; the chip is rated for clocks up to 50 MHz,
where a tick is 20 ns. The counter wraps after 2^32 ticks (171.8 s at 25 MHz), so a
deadline is accepted only if it lies less than half the counter's range ahead (85.9 s at
25 MHz, 42.9 s at 50 MHz). Within that horizon, "before" and "after" are always
unambiguous, even across a wrap.

## The core: four programs, no interference

### The barrel

The core runs four **contexts**, each with its own program counter, registers and event
queue. In the unpaired **barrel**, cycle t belongs to context t mod 4. A running owner
fetches in its slot, and a valid instruction reaches its commit edge at the end of
cycle t+3. Each unpaired context gets one slot every four ticks.

Slots stay with their owners even while they wait. A waiting instruction can be
retried in its owner's slot, and an idle owner's slot stays empty. The next fetch of
an unpaired context comes after its previous commit, so the pipeline keeps its cadence
without forwarding between those instructions. Shared units or inputs can still
affect whether an instruction completes. Pair mode uses a checked fetch prediction
to give one context two slots.

Each context holds four 32-bit general registers `r0`-`r3`; a 32-bit shift register
`sh` for serialising and deserialising bits; a 16-bit loop counter `lc`; the 32-bit
deadline register `tmr`, from which every event takes its tick; an 8-bit program counter
and link register; the flags Z and C; and a 32-bit input shift register `ish`, which the
SAMPLE events of the next section fill.

Some instructions have to wait for something: WAITT for a tick, WAITP for a pin level,
POP for a mailbox word, an event instruction for space in its queue. A waiting
instruction keeps its program counter and retries four ticks later. Paired HALT is the
exception and retries after two ticks. Events apply pin changes on an exact tick.

### Pair mode

Four ticks per instruction is enough for most protocols, but a few need more instruction throughput
in a single program. When a context's **partner**, the context numbered k XOR 2, is switched off for
a run, the configuration can let context k use its partner's slots as well. It then issues every two
ticks instead of four. In this **pair mode** the context fetches its next instruction while the
previous one is still in flight, so the fetch address is a prediction. Two slots apart there is
still no hazard: an instruction reaches its decode stage a cycle after the one before it has
committed, whereas issuing in every cycle would put the commit logic, the slowest path, in front of
that stage's own compares.

The next fetch is made while the instruction before it is being decoded. That instruction's own
predecessor has committed by then, so its flags and loop counter are final and a branch, a call or a
return resolves exactly; the one guess is that the instruction completes rather than waits. The
fetched address travels with the instruction and must equal the context's program counter when it
reaches the decode stage. A mismatched fetch is discarded.

A waiting HALT can use the paired fetch to retry at the same PC. A fault stops subsequent commits
from that context. The paired fetch that would follow an in-flight LDT is skipped, since the load
lands an edge after its commit. The WAITT prediction leaves out its timer comparison, since that
32-bit compare would sit on the program store's address path ([D-46](06-DECISIONS.md)).

### Program pages

The program store holds 1,024 words of 32 bits, divided into four **pages** of 256 words.
Each context fetches from the page its configuration names, and its 8-bit program counter
selects a word within that page. With one page per context, four programs written and
assembled separately can each start at address 0 and use a full 256 words, with no
linking step and no risk of one overwriting another. Several contexts may also share a
page, for example two contexts running cooperating halves of one program. Every
instruction encoding and branch target is the same with or without pages; only the
store's address is wider.

A program longer than one page can **span** two. A context whose partner (the context it would
pair with) is switched off may take the partner's page as well as its slots. Its program counter
and link register then have 9 bits: bit 8 selects the partner's page, so the program has 512
words and runs straight on from word 255 to word 256, and branch targets reach the whole range.
Span is enabled per context and is independent of pair mode, so a context can take its partner's
page, its slots or both. A context that does not span behaves exactly as before, its execution
digest included (D-64). `modbus_full`, a 420-word Modbus RTU device, was the first of the
library's seven spanning programs (the others are `mil1553_rt`, `mbus_slave` and `spdif_tx` of
the first held-out round, and `sdi12_sensor`, `iolink_device` and `profibus_master` of the
second).

The store is a single-port IHP SRAM macro. The core reads it for fetches that need to
access memory. A waiting context can retry from its held instruction word, keeping
that SRAM access idle. The host can read the program store while the core is stopped.

## Events: how an edge is scheduled

An **event** is an entry in a context's queue that has a deadline, taken from the
context's `tmr` register, and a job to do at that deadline. Each context's queue holds
four events, and there are four kinds:

| Kind | Made by | What happens at the deadline |
| --- | --- | --- |
| DRIVE | EMIT, EMITR, EMITX | The masked pins take their new values and output enables, all on the same tick |
| EXPECT | EXPECT | The context's checker starts watching the masked inputs: they must **hold** a level for a window, or **arrive** at it within the window (up to 127 ticks) |
| SAMPLE | SAMPLE | One synchronised input bit is shifted into `ish` |
| LINE | SEND | The line unit starts sending a packet |

A typical transmitter therefore looks like this: compute the next bit, advance `tmr` by
one bit time, and EMIT the bit. The program runs ahead of the pins, filling the queue,
and the queue releases each bit on its exact tick.

All four kinds share the context's one queue, in one order: admission (below) orders the entries
by deadline whatever their kind, so at most one entry of a context retires on any tick. An
EXPECT holds its entry only until its deadline. It then retires like any other entry and starts
the context's **checker**, a separate unit that watches the masked inputs for the rest of the
window while the entries behind it retire on their own ticks, so a program can drive a clock
edge, or release a line, inside the window that checks the answer.

Since a context has one checker, the OVERLAP rule applies between EXPECTs only: a window must
have closed before the next EXPECT's deadline, while DRIVEs and SAMPLEs may fall anywhere in it.
A failed expectation updates the checker without faulting the context. GETX reads the counts and
flags. The host reads the first failure's tick, mask, expected level and observed inputs through
READ_DBG selects 11 and 12.

HALT waits for an empty FIFO and an inactive checker, and for any engaged line unit it owns.
None of the 107 firmware programs uses EXPECT. The unit tests, the simulator's tests and the
random programs of the co-simulation exercise it. EXPECT checks the answers to the chip's own
edges; the timing of edges between other devices is the [bus timing
monitor's](22-BUS-MONITOR.md) job.

**Admission** checks an event before it enters the queue. The instruction waits if the
queue is still full after retirement on its commit edge. A DRIVE or EXPECT must name
at least one pin, and a DRIVE can name only pins its context owns and the line unit has
not claimed. The deadline must be ahead of the current tick and the last remaining
entry on the 32-bit timebase. An EXPECT must also start after the previous EXPECT window
ends. A failed check faults the context, flushes the queue, and releases its pins. The
other contexts carry on. A SEND whose deadline fails the check against the current tick
drops the packet and sets Z = 0, as described in [the admission rules](11-SEMANTICS.md#62-admission-at-the-commit-edge-e_c-of-an-emit-emitr-emitx-expect-sample-or-send).

**Retirement** is the other end of the queue. On the clock edge whose tick equals the
deadline of the event at the head of the queue, that event is applied unless a stop or
fault cancels it. The event at the head of the queue is never past due. The chip still
checks for that case and would report it as a
LATE_HEAD fault, but the formal proof shows the check can never fire.

Both decisions involve comparing 32-bit ticks, and at 50 MHz there is no time to make
such a comparison and then drive a pin within the same cycle. The chip therefore makes
each comparison one cycle early and keeps the answer in a register. In the stage before
the commit it works out what the context that commits next will need:

- whether its timer lies ahead of the next tick, of its queue's tail and of the end of its last EXPECT
  window;
- whether the timer has been reached, for WAITT;
- the event's lead, saturated to 16 bits, for the telemetry;
- the instruction, decoded into one bit per instruction, with its legality;
- both operands, read from the register bank.

 Each
queue likewise decides in the cycle before whether its next head retires or is late, and
registers that head's kind and payload, and the line unit registers its transmit pin
writes and its configuration faults a cycle ahead. Which context occupies each stage is
held in small registers counted beside the tick. Timer and operand writes follow the
context's commit cadence, while queue retirement and stop or fault can also change the
state used by a later commit. The proofs state each register as an equality with its
definition in every cycle that uses it, prove the equalities by k-induction and assume them elsewhere
([verification](04-VERIFICATION.md), B0 to B9 and D1 to D3). Versions 1.5 and 1.6
introduced these registers (382 flip-flops between them) and raised the rating from 25 to
50 MHz ([D-43 and D-44](06-DECISIONS.md)).

## Pins

### Two banks, one view

The chip has 13 protocol pins in two **banks**. Bank A is the eight bidirectional pins
`uio[7:0]`, each of which can be push-pull or open-drain. Bank B uses the dedicated inputs
and outputs that the host link leaves free: five outputs `uo_out[7:3]` paired with five
inputs `ui_in[7:3]`, so each bank B pin is a split pin with a separate wire for each
direction. The 13 logical lines use 18 package pins.

Every instruction refers to eight **logical** pins, and each context is configured to see
one bank as those eight pins. The translation sits at the edge of the core, so decoding,
admission and the event queues use the same rules for both banks. A firmware module
can move between them unchanged if its signal count and electrical assumptions fit
both. Bank B outputs are push-pull, and logical indices 5–7 have no pins on bank B.
Both banks can be busy at once:
the example program `combo_two_banks.asm` runs PS/2 and JTAG on bank A while SPI and UART
run on bank B, eleven signals at the same time.

Each physical pin has at most one **owner** context, set while the chip is stopped. Only
the owner can drive a pin, and admission enforces this for every DRIVE event. A context
that faults releases its pins, so a broken program cannot hold a bus.

On an **open-drain** pin, the value in an event is the bus level being asked for: 0
pulls the line low and 1 lets it go. There is no way to drive an open-drain pin high from
any register state, so I2C's "never drive SDA high" rule holds by construction, and
firmware never needs to invert data before sending it.

### Seeing the inputs

Signals from outside the chip can change at any moment, not just on clock edges. Every
pin therefore passes through a **two-flop synchroniser**, modelled as a two-tick delay
from the rising-edge sample. WAITP, GETP, EXPECT, SAMPLE, the capture unit and the
bus monitor read the same synchronised view. For two edges observed through this
path, the fixed delay cancels and the measured interval is quantised to one tick in
the digital model. A pulse can fall between samples.

One block needs a finer view. A 10BASE-T Ethernet bit lasts 100 ns and is split into two
50 ns halves; at 50 MHz, one sample per 20 ns tick is too coarse to tell an edge at the
bit boundary from one in the middle of the bit, once the standard's allowed jitter is
added. The chip therefore also samples every protocol pin on the **falling** clock edge
and passes that sample through its own synchroniser. The line unit's decoder can then
place each edge to within half a tick (10 ns at 50 MHz). This **half-tick sampler** is the
only place the chip looks at a pin between ticks, and only the line unit uses it. Its
falling-edge flip-flops are followed by two rising-edge ones, so a sample has one and a
half periods to settle before the line unit reads it, half a period more than the
rising-edge view; how static timing covers its half-period paths is in
[physical design](03-PHYSICAL-DESIGN.md#sign-off-results).

## The tape and the capture unit

The **tape** is a second SRAM of 256 words of 32 bits. It has four users, firmware, the
capture unit, the line unit and the host, and they share its one port by a fixed rule. The
only wait it causes is an owner's own load or store waiting for its line unit, which the
owner's timing certificate counts; no user makes another context wait.

- **Firmware** reads and writes it with LDT and STT. A context uses the tape only in its
  own commit cycle, and only one context commits per cycle, so two programs never collide
  on it.
- The **capture unit** records pin changes. When a watched pin changes, it writes a
  32-bit record holding the eight pin levels and the low 24 bits of the tick, into a
  region of the tape that the program chooses, used as a linear buffer or as a ring. A
  small two-record buffer lets these writes slip into any cycle in which no program is
  using the tape. If the buffer would ever overflow, capture stops and records when it
  stopped, so a recording is never silently missing a change. Every 2^24 ticks it also
  writes an "epoch" record, so absolute time can be rebuilt from the records alone.
- The **host** writes the tape only while the chip is stopped, but can read it at any
  time, in cycles the core does not need. In streaming mode the host acknowledges each
  record it has read, and the capture unit never overwrites a record that has not been
  acknowledged. A capture can therefore stream to the host for as long as the host keeps
  up.

The tape is a deliberate generalisation. One memory serves as a device's storage (an
EEPROM's contents, for example), as a logic analyser's buffer and as the source of a
replay. A replay uses the record's levels and reconstructed tick to build a DRIVE
event, with a chosen pin mapping, output enables and tick offset. The replay events
must pass admission.
[13-TAPE-AND-DIGEST](13-TAPE-AND-DIGEST.md) explains the format and
[17-INSTRUMENT](17-INSTRUMENT.md) how the chip is used as an instrument.

## The line unit

Some protocols ask for more work per bit than a context can do in its time. At 24 MHz a
low-speed USB bit lasts 16 ticks, which is four instructions, and in that time the
firmware would have to apply NRZI coding, insert a stuffed bit after six ones and update
a CRC. The **line unit** is a small piece of hardware that does this per-bit work, while
the firmware stays in charge of whole packets. There is one line unit, used by one
**owner** context at a time: the first context to configure it in a run, until the next
start.

When **transmitting**, a SEND event starts a packet at its deadline. The unit sends an
optional sync pattern and header, then data bits read from the tape, then the CRC, with
NRZI, bit stuffing or symbol coding applied as configured, and finally an end-of-packet
signal, on one pin or on a differential pair. Its CRC engine handles any width up to 32
bits, so the same unit computes USB's CRC-5 and CRC-16, CAN's CRC-15 and Ethernet's
CRC-32. A read-back check can stop a packet at the first bit that does not appear on the
line as sent, which is how a CAN transmitter loses arbitration correctly.

When **receiving**, the unit needs to know when to sample each bit, and it can take that
**strobe** from one of three sources, chosen when it is configured:

1. **A recovered clock.** A bit timer is restarted by every edge on the line and samples
   in the middle of the bit. This suits UART-like, USB and CAN signals, where edges are
   frequent enough to keep the timer in step. Version 3.4.1 adds a four-tick timer for
   one configuration, full-speed USB at 12 Mb/s with a 48 MHz clock; it reads both pins
   and ignores the one-tick SE0 or SE1 of a differential crossover
   ([D-84](06-DECISIONS.md#version-341-usb-full-speed-receive-and-two-fixes-found-in-review)).
2. **A cell decoder** for two-cell codes such as Manchester, where every bit has an edge
   in its middle. After each mid-bit edge the decoder ignores edges for about three
   quarters of a bit, so it skips the boundary edges, and the next edge it accepts is the
   next bit's middle. This is how 10BASE-T is received, and it is the user of the
   half-tick sampler described above.
3. **An external clock** on a second pin, for clocked buses such as SPI: each edge of the
   chosen polarity on the clock pin samples the data pin. This lets the chip listen to a
   bus between two other devices.

Whatever the source, the unit can remove stuffed bits and find the sync pattern. It
writes the bits to the tape, accumulates the CRC for firmware or the host to check,
and records the tick on which the packet ended. A
packet ends on the protocol's end marker, or after one and a half bit times with no
strobe. A receive can be up to 1,024 bytes long, enough for an Ethernet frame carrying a
ping.

The recorded end tick is what makes certified replies possible. The firmware's GETL
waits for the packet and then sets `tmr` to its end tick, so a reply's deadline can be
written as "the end of the received packet plus a constant". That deadline is exact to
the tick, whatever the program did in between, and the certificate checker can prove it.
[19-LINE-UNIT](19-LINE-UNIT.md) shows this on a USB keyboard whose every reply is proved
to have its deadline exactly 72 ticks after the end tick recorded for the host's packet
(75 ticks measured between the pins, because the unit records that tick from its
synchronised input).

The line unit reads and writes the tape only in its owner's commit cycles, so it changes
nothing about the other contexts' timing. It sits behind clock gates that stay closed
while it is idle, so a program that never uses it pays for it in area only.

## The bus timing monitor

EXPECT lets a program check that another device answers **its own** edges in time. It
cannot check the timing of traffic between two other devices, such as an I2C target's
data hold time against a clock it did not generate. The **bus timing monitor** does that.

The monitor watches the synchronised pins continuously and holds four **rules**. Each
rule has the form "the next edge of pin B comes between MIN and MAX ticks after an edge of
pin A", where each edge can be rising, falling or either. One rule shape covers the usual
datasheet figures:

- a **setup time** is a rule from a data edge to the next clock edge, with a minimum;
- a **hold time** is a rule from a clock edge to the next data edge, with a minimum;
- a **pulse width** is a rule from a rising to a falling edge of the same pin;
- a **period** is a rule from one rising edge to the next, with a minimum and a maximum;
- a **timeout**, such as a stuck clock, is a rule with only a maximum.

Intervals are counted in ticks with 16 bits, so a rule can measure up to 65,535 ticks
(1.31 ms at 50 MHz). An edge that comes too early, or a MAX that passes with no edge,
is a violation. Each rule counts its violations, and the monitor keeps a record of the
first one: which rule, whether it was early or late, the tick, and the interval
measured. A program sets the rules with MON and reads the results with GETM, and like the
line unit the monitor belongs to the first context that configures it in a run. Another
context's MON faults, and its GETM reads zeros, so a program loaded beside the owner can
neither change the rules nor read what they caught.

The monitor extends what the chip certifies from its own edges to other people's: the
`i2c_timing` firmware watches an I2C bus and reports a device that breaks its datasheet.
[22-BUS-MONITOR](22-BUS-MONITOR.md) describes it in full.

## Watching itself

A chip that promises timing should be able to show that it kept the promise. Escapement
measures itself in four ways.

**Telemetry.** Whenever an event is admitted, the chip computes its **lead**, the number
of ticks between the commit and the deadline. For each context it keeps the smallest lead
seen in the run, the largest number of events ever waiting in the queue, and how often an
event instruction had to wait for space. The certificate checker, `escert`, predicts
bounds on the same quantities from the program alone. Reading the telemetry after a run
therefore checks the certificate against the hardware: a measured value outside its
certified bound would mean a bug in one of the two. In co-simulation, the measured lead
equals the certified bound exactly for most programs and is never below it.

**Faults.** The chip records the first fault of a run: its cause and subcode, the
context, the program counter and the tick. Each EXPECT checker also counts passes and
failures and keeps the details of its first failure.

**The execution digest.** On every clock edge where something happens (an instruction
commits, a register is loaded, or a pin changes) the chip folds what happened into a
32-bit signature. After a run, one read over SPI returns the signature, and the
instruction-set simulator predicts it exactly from the same programs and inputs. The
signature checks the run on the chip, netlist or FPGA against that prediction. Different
traces can produce the same signature, so lockstep tests compare the records directly.

**Proof tripwires.** Twelve of the properties proved about the design, including "never
late", "an open-drain pin is never driven high" and "an unowned pin is never driven", are
also built into the chip as small monitors. Each sets a sticky flag the first time its
property is seen broken. The proofs say none can ever set, so on a correct chip they read
zero for ever. They cost little: the flags are clocked only when a monitor fires. On a
fabricated chip, a manufacturing defect or a wrong assumption about the environment that
breaks one of these twelve properties would show up as a named flag rather than as a
puzzling failure; one that breaks none of them is not seen this way.

## The host link and live reload

The host talks to the chip over SPI mode 0 on four pins: `ui_in[2:0]` for the clock,
chip select and data in, and `uo_out[0]` for data out. The chip samples these pins with
its own clock instead of using the SPI clock directly, so the whole design has a single
clock domain, which keeps both the timing analysis and the proofs simple. The cost is a
limit on speed: the SPI clock may run at up to one eighth of the chip's clock. Two more
outputs report status: `uo_out[1]` is an interrupt line, raised when a context asks for
attention or a fault is recorded, and `uo_out[2]` shows that the chip is running.

Through this link the host loads and verifies both memories, configures contexts and
pins, starts and stops runs, reads any status register, and exchanges data with running
programs through **mailboxes**, which hold two 32-bit words in each direction for each
context. [12-HOST-PROTOCOL](12-HOST-PROTOCOL.md) lists the commands.

The host can also replace one program while the others keep running. It stops one context,
writes the new program into the store in cycles where no running context fetches, and starts the
context again. The restart is aligned to the barrel's rotation and begins exactly as the start
of a run would, so the new program's timing certificate holds unchanged. A **non-interference
proof** backs this up. It compares two copies of the chip that receive the same inputs on
everything a context j can see, but differ freely in every command aimed at the other contexts
and in the program words only those contexts fetch, and it shows that j's commits, state and
pins are identical in both. So a program can be swapped next to a running one without moving a
single edge of it.

The claim has a stated scope. j may use the line unit and the monitor only when no other context
can claim them; each belongs to its first user in a run, and no other context can touch a unit
it does not own. j does not use the capture unit, because its drain shares the tape port with
every context's loads and stores. The global digest and first-fault record are not compared. The
proof also assumes that no program word is written into a page j fetches from, and it gives both
copies the same pins and tape, so j must read no pin and no tape word the reloaded context can
change.

The host software refuses a reload outside this scope. It refuses one that changes the configuration, or
that writes a page another running context fetches from (its own page, or a spanning context's two). It
also refuses one that runs beside a context that

- can reach a capture instruction;
- uses the line unit or the monitor while another context can claim it;
- reads the tape (a load or the line unit) while the reloaded context can write it;
- reads pins while the reloaded context owns a bank A pin.

 A program to be reloaded during a run is
therefore given a page of its own.

## Paying only for work

The design tries to make idle hardware cost as little power as possible
([15-POWER](15-POWER.md)).

- **Clock gating.** Almost every register sits behind a clock gate built from standard
  cells: the general registers, queue entries, mailboxes, checker records and the monitor's
  rule settings, and since version 3.2 also each context's control state, the host's and
  the capture unit's settings and the pipeline stages, which load only when they hold an
  instruction. A gated bank sees the clock only in a cycle in which it is written. A formal proof shows that each gated bank behaves exactly like an ordinary
  register with an enable, and that its gated clock cannot glitch.
- **Latches instead of flip-flops.** In most of those banks the storage is a latch, which
  is 44% smaller in area than a flip-flop. Each latch copies a value written at the last
  clock edge, so reads see the same thing they would see from a flip-flop.
- **Memories read only on demand.** The program store is read only when a running context
  fetches, and the tape only when someone uses it. In every other cycle the memory is
  deselected and draws no read energy. A context waiting on a `WAIT` is parked: it reissues
  the instruction it holds instead of fetching it again in each of its slots, until the wait
  ends or a stop, a restart, a fault or a write into its program page clears the park.

## Reset, start and stop

Reset stops every context, clears the pins, empties every queue and mailbox and clears
the fault record. A **start** puts every enabled context into a known state, with its
registers cleared and its program counter at its entry point, so that every run begins
identically; the tape keeps its contents, so data loaded before a run survives into it.
A **stop** halts every context, empties the queues and releases every pin. When a single
context faults, only its own queue is emptied and only its own pins are released. Tiny
Tapeout powers a design down when another design is selected, so the host reloads both
memories whenever the chip is selected again.

## How the architecture grew

The first version already had the central idea: four contexts, events with absolute deadlines, and
admission instead of lateness. Each later version added capabilities while keeping that idea intact.
Version 1.1 added the tape, capture and the digest, so the chip could record and replay, and check
itself in one read. Version 1.2 turned the spare dedicated pins into bank B, increasing the number
of logical lines from eight to thirteen. Version 1.3 let the host stream a capture during a run.
Version 1.4 added the line unit for packet protocols. Versions 1.5 and 1.6 moved timing decisions a
cycle earlier to reach 50 MHz.

Version 1.7 added pair mode and live reload, with the non-interference proof. Version 2 moved to a
larger 8×4-tile die and added program pages and proof tripwires. Version 3 added the line unit's
three receive strobes, the half-tick sampler and the bus timing monitor.

Version 3.1 let a program span two pages, released reset through a two-flip-flop synchroniser, and
met every electrical rule of the layout. Version 3.2 changed nothing a program sees: it clocked only
the registers being written and parked waiting contexts, and a stopped chip's power fell by 62%.
Versions 3.3 and 3.4 fixed bugs that proofs against the specification found: two decode tests in the
line unit too narrow for long strobes and streams (3.3), a receive that ended just after a word and
lost it, and a refused host command that let the rest of its frame through (3.4). Version 3.4.1
added the four-tick receive timer for full-speed USB (D-84) and fixed two line-unit corner cases its
review found: a context stop now wins over its CONFIG's fault (D-83), and a monitor abort's bit
count stops at 511 (D-85). [07-STORY](07-STORY.md) tells this story with the reasons behind each
step, and [06-DECISIONS](06-DECISIONS.md) records every decision and the alternatives that were
rejected.

## Where each block lives

| File | Block |
| --- | --- |
| `src/project.v` | Tiny Tapeout top level: pins, memories, host link, core, and the half-tick pin sampler |
| `src/escapement_host.v` | Host SPI interface and command decoder |
| `src/escapement_pstore.v` | Program store: four pages behind one 1,024-word address |
| `src/escapement_sram.v`, `src/escapement_sram_big.v` | SRAM macro wrappers that select the macro only on demand |
| `src/esc_core.v` | Barrel pipeline, decode and execute, admission, pins and synchronisers, first-fault record, digest, tripwires |
| `src/esc_ctx.v` | Per-context state: event queue, checker, telemetry, mailboxes |
| `src/esc_cap.v` | Capture unit |
| `src/esc_line.v` | Line unit |
| `src/esc_mon.v` | Bus timing monitor |
| `src/esc_greg.v` | Clock-gated register banks, in flip-flops and in latches |
