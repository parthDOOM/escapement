# Architecture

[11-SEMANTICS](11-SEMANTICS.md) defines every behaviour here cycle by cycle, and is the authority where the two
differ.

| | |
| --- | --- |
| Contexts | 4, in a fixed barrel, one instruction each every 4 ticks |
| State of a context | program counter, six 32-bit registers, deadline register `tmr`, shift register `sh`, input history `ish`, 16-bit loop counter, flags Z and C, one-level link register |
| Event queue | 4 entries a context |
| Program store | 1,024 × 32 SRAM, four pages of 256 words |
| Tape | 256 × 32 SRAM, shared by programs, units and host |
| Pins | 13 for protocols: 8 bidirectional, 5 with separate input and output |
| Shared units | one line unit, one capture unit, one bus timing monitor |
| Host link | SPI mode 0 at up to an eighth of the chip's clock; a two-word mailbox each way for each context |
| Clock | one, rated to 50 MHz |

```mermaid
flowchart LR
    Host[Host] <--> HI[Host interface<br/>commands, mailboxes]
    HI --> PS[Program store] --> Core[Barrel core<br/>four contexts]
    Core --> Q[Event queues]
    Time[Tick counter] --> Q
    Q --> Copy[Pair registers<br/>lead and understudy] --> Pins[Pin banks<br/>with ownership]
    Pins --> In[Synchronisers<br/>half-tick sampler] --> Core
    In --> Units
    subgraph Units[Shared units]
        LU[Line unit]
        Cap[Capture unit]
        Mon[Bus monitor]
    end
    Core <-->|configure, read back| Units
    Q -->|packet starts| LU --> Copy
    Tape[Tape]
    Core <--> Tape
    LU <--> Tape
    Cap --> Tape
    HI <--> Tape
    Core --> Obs[Telemetry, digest,<br/>tripwires] --> HI
```

## Time

One 32-bit counter, `now`, counts clock cycles from the start of a run, and every deadline is an absolute value of it.
An absolute deadline means the same however long the program took to compute it, so the time spent deciding never
leaks into when the edge happens.

Deadlines are compared modulo 2³², and one less than half the range away counts as ahead: 43 s at 50 MHz, 86 s at 25
MHz. Within that horizon a wrap changes nothing. A program that waits longer than that for its host is covered by one
flag in each context, which remembers that the timer has passed until the program sets it again.

## Contexts

### The barrel

| Tick | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Context 0 | fetch | read | decode | commit | fetch | read | decode | commit |
| Context 1 | | fetch | read | decode | commit | fetch | read | decode |
| Context 2 | | | fetch | read | decode | commit | fetch | read |
| Context 3 | | | | fetch | read | decode | commit | fetch |

One instruction commits per tick, and a context fetches its next one after its last has committed. So there is nothing
to forward and nothing to stall on, and the timing of a program follows from its own code. A context that waits keeps
its slot and one that is off leaves it empty. The free slot is not given to whoever could use it, because that
program's timing would then depend on what the others do.

An instruction that waits (for a tick, a pin, a mailbox word, room in the queue or the line unit) keeps its address
and is retried in the context's next slot. A pin that a program polls is therefore seen with a grain of four ticks. An
edge that has to be placed or measured to the tick goes through an event or the capture unit.

### Pair mode

Contexts 0 and 2 are partners, and so are 1 and 3. If its partner is off, a context can take the partner's slots and
issue every two ticks. It then fetches while its previous instruction is still being decoded. By that time the
instruction before that has committed, so flags, loop counter and link register are final and a branch resolves
exactly. The one guess is that the previous instruction completes and does not wait. The fetched address travels with
the word, and a word whose address turns out wrong is discarded. A load from the tape costs one extra slot, and an
instruction that waits is retried every four ticks, as without pairing, except `HALT`, every two.

Issuing in every tick would put the commit logic, which is the slowest path, in front of the next instruction's
decode, and would mean forwarding between them. Two is where the pipeline stays as simple as with four
([D-46](history/DECISIONS.md)).

### Pages

Each context fetches from the 256-word page its configuration names. Four programs assembled separately can each start
at address 0, with no linker and no risk that one overwrites another, and two contexts can also share a page. A
context whose partner is off can **span** into the partner's page as well and run a program of 512 words. Taking the
slots and taking the page are separate choices. Seven programs of the library span, `modbus_full` with 420 words among
them.

## Events

| Kind | Made by | At its deadline |
| --- | --- | --- |
| DRIVE | `EMIT`, `EMITR`, `EMITX` | The named pins take their values and output enables, all on one tick |
| SAMPLE | `SAMPLE` | One synchronised input is shifted into `ish` |
| LINE | `SEND` | The line unit starts a packet |

All three share the context's queue in one order, so at most one entry of a context retires on a tick.

**Admission** runs at the commit, in this order: wait for room in the queue; for a DRIVE, check that its pins are
named, owned and not claimed by the line unit; check that the deadline is ahead of now and of the queue's tail. A
failure faults the context, except that a late `SEND` is dropped and clears Z.

**Retirement** happens at the clock edge that ends the deadline's tick. `HALT` waits for the queue to empty and for a
line unit the context is using.

A 32-bit comparison followed by a pin does not fit in 20 ns, so both ends are decided a cycle early and registered:

- For the context that commits next: whether its timer is ahead of the next tick and of its queue's tail, whether the
  timer has been reached, the lead, the decoded instruction and both operands.
- For each queue: whether the next head is due or late, and its kind and payload, so that a DRIVE goes from flip-flop
  to pin register.
- In the line unit: its pin writes and transmit bit.

Each early value is proved equal to its definition in the cycle that uses it
([verification](04-VERIFICATION.md#values-decided-early-clocks-held-still)).

## Pins

Bank A is the eight bidirectional pins `uio[7:0]`, each push-pull or open-drain. Bank B is what the host link leaves
of the dedicated pins: five outputs `uo_out[7:3]` paired with five inputs `ui_in[7:3]`, always push-pull.

An instruction names eight **logical** pins, and the configuration decides which bank a context sees as those eight.
The translation sits at the edge of the core, so a program moves between banks unchanged if it needs at most five pins
and no open drain. `combo_two_banks` runs PS/2 and JTAG on bank A and SPI and a UART on bank B at the same time,
eleven signals in all.

Each pin has at most one **owner**, a context or a pair with an understudy, set while the chip is stopped, and
admission checks it on every DRIVE. A context that faults or is stopped releases its pins. On an open-drain pin the
value in an event is the level asked for: 0 pulls low and 1 lets go. No state of the registers drives such a pin high.

### Seeing the inputs

Every input passes two flip-flops, a delay of two ticks. `WAITP`, `GETP`, `SAMPLE`, the capture unit and the monitor
all read the same synchronised value, so the delay cancels out of any interval between two edges. A pulse shorter than
a tick can fall between samples.

10BASE-T needs finer sight. Its bits have an edge in the middle, 50 ns after the boundary, and with the jitter the
standard allows one sample a tick cannot tell the two apart. Every protocol pin is therefore also sampled on the
falling clock edge, and the line unit's decoder uses both samples to place an edge to half a tick. Nothing else looks
between ticks. The falling-edge sample then passes two rising-edge flip-flops, with half a period to the first and a
full period to the second.

## The understudy

Contexts 0 and 1, or 2 and 3, can run two copies of one program. The hardware this takes is small, because the barrel
already runs context *k* + 1 one tick behind context *k*:

- a view of the tick counter and the inputs that is one tick old, so that the understudy sees what its lead saw;
- two copies of the pair's pin levels, with one more register on the lead's, and a multiplexer that picks the copy
  whose context drives;
- a rule for each thing that exists only once. The tape takes the driver's stores, the host's mailbox words go to
  both, and the line unit takes the request of whichever drives.

If the driver stops or faults, the multiplexer turns at that edge. A host command turns it while both go on, after a
window in which neither acted. A pair's pins move one tick later than the same program's would alone. An understudy
can be combined with pair mode if both copies use it: contexts 0 and 1 then take the slots of 2 and 3 as well, and the
pair issues every two ticks with the whole barrel to itself. [The understudy](32-UNDERSTUDY.md) covers how it is used,
proved and measured.

## The tape and the capture unit

The tape has one port, given in this order: the line unit, the committing program's load or store, captured records,
the host. The first two meet only when both belong to the same context, because the line unit uses only its owner's
commit cycles and one context commits in a tick. So no user makes another context wait, and a wait of the owner's for
its own unit is counted in its certificate. During a run the host can read the tape but not write it.

The **capture unit** writes a 32-bit record when a watched pin changes: eight pin levels and the low 24 bits of the
tick. Records go to a region of the tape, once through or as a ring, through a two-record buffer. If the buffer would
overflow, capture stops and notes the tick, so a recording never has a silent gap. A marker every 2²⁴ ticks lets the
absolute time be rebuilt. When the host streams a capture it acknowledges what it has read, and an unread record is
not overwritten.

The same 256 words are an EEPROM's contents, a logic analyser's buffer, a packet or the source of a replay, depending
on the program. See [the tape and digest](13-TAPE-AND-DIGEST.md) and [capture and replay](17-INSTRUMENT.md).

## The line unit

The line unit does what has to happen on every bit when a bit is only a few instructions long. It belongs to the first
context that configures it, until the run ends or that context restarts. It sits behind clock gates that stay shut
while it is idle.

**Sending**, it builds a packet from a prefix, a header, tape words and a CRC of any width up to 32 bits, and applies
NRZI, bit stuffing or a pattern of cells for each bit. The bits are paced by its own timer, which counts in 1/256
ticks, or by another device's clock. It can read the line back and stop at the first bit that differs, which is how a
CAN sender loses arbitration.

**Receiving**, it takes the moment to sample from one of these:

| Strobe | How | Used for |
| --- | --- | --- |
| Recovered clock | A timer restarted by every edge samples in the middle of the bit | USB, CAN, UART-like lines |
| Cell decoder | After each mid-bit edge it ignores edges for about three quarters of a bit, which skips the boundary | 10BASE-T, with the half-tick sampler |
| External clock | Each chosen edge of a second pin samples the first | SPI, listening between two other devices |
| Four-tick timer | Reads both pins and passes over a one-tick crossover | full-speed USB at 48 MHz only |

It removes stuffed bits, finds the sync pattern, writes up to 1,024 bytes to the tape and keeps the CRC. It also
records the tick on which the packet ended, and `GETL` puts that tick in `tmr`. A reply can then be scheduled a fixed
time after the packet it answers, whatever the program did in between. [The line unit](19-LINE-UNIT.md) has the
configurations.

## The bus timing monitor

The monitor checks traffic between other devices without a program watching. It holds four rules of one shape: the
next edge of pin B comes between MIN and MAX ticks after an edge of pin A, up to 65,535 ticks. Setup, hold, pulse
width, period and timeout are all such rules. Either limit can be left out. Each rule counts its violations, and the
unit keeps the first one with its tick and measured interval. The rules go on when the owner halts or faults. Like the
line unit it belongs to its first user, and reads from any other context return zero. See [the bus
monitor](22-BUS-MONITOR.md).

## What the chip records about itself

- **Telemetry.** For each context: the smallest lead, the most events ever queued, and how often an event waited for
  room. `escert` bounds the first from the program alone, so every run tests a
  [certificate](33-CERTIFICATES.md#bounds-against-measurements).
- **First fault.** Its cause, context, address and tick.
- **Digest.** Every commit, loaded register and pin change is folded into a 32-bit signature that the simulator
  predicts from the same program and inputs. One read over SPI compares a whole run. Different runs can collide, so
  the lockstep tests compare the records themselves.
- **Tripwires.** Twelve proved properties are also watched by the chip, each with a flag that holds until reset. A
  manufacturing defect that breaks one is then reported by name ([the list](04-VERIFICATION.md#proof-tripwires)).

## The host

The link uses the six dedicated pins that bank B leaves: SPI in on `ui_in[2:0]`, and MISO, an interrupt and a run flag
on `uo_out[2:0]`. With the two banks that is all 24 of a Tiny Tapeout design's signal pins. The SPI pins are sampled
with the chip's own clock, which keeps the design to one clock domain and limits SCK to an eighth of it. [The host
protocol](12-HOST-PROTOCOL.md) lists the commands.

The host loads and reads back both memories while the chip is stopped. During a run it exchanges mailbox words, reads
status and the tape, swaps the two copies of a pair, and **reloads** a single context: it stops the context, writes
the new program into store cycles that no running context uses, and starts it again at its place in the barrel,
exactly as at the start of a run. The certificate of the new program holds unchanged.

What the other contexts see of this is proved to be nothing, within a scope that the hardware does not enforce and the
host library does. It refuses a reload beside a context that

- fetches from the page being written;
- can use the capture unit;
- uses the line unit or the monitor when the reloaded context could claim it;
- reads tape words the reloaded context can write;
- reads pins of bank A, or watches any with the monitor, when the reloaded context owns one of bank A. Those pins are
  bidirectional, so what one context drives is another's input. Bank B's inputs are separate package pins that no
  context drives.

A reload releases the context's pins, and an [understudy](#the-understudy) keeps them driven.

## Power

- **Clock gates.** Nearly every register is loaded only when it changes, through 146 clock gates built from standard
  cells.
- **Latches.** Banks that are written rarely are latches, 27.2 µm² a bit against 49.0 for a flip-flop: 2,784 of the
  chip's 5,460 storage cells. Each copies a value registered at the write edge, so readers cannot tell the difference.
- **Memories on demand.** Each SRAM is selected only in a cycle that uses it. A context that waits holds its
  instruction word and does not fetch it again.

[Power](15-POWER.md) has the measurements.

## Reset, start and stop

Reset releases the pins and empties every queue and mailbox. A start puts each enabled context at its entry address
with its registers cleared, so every run begins alike, and leaves the tape as it was. A stop halts all contexts,
empties the queues and releases the pins. The digest, telemetry, tape and the monitor's counts stay for the host to
read, and records already captured are still written. A fault stops one context, empties its queue and releases its
pins; the others go on. Tiny Tapeout cuts the power of a design that is not selected, so the host loads both memories
again whenever the chip is selected.

## Changes in the last three versions

| Version | Change |
| --- | --- |
| 4.0 | The understudy, the swap, and a line unit a pair can share (D-90, D-96, D-98); six general registers, up from four (D-97); a packet sent on another device's clock (D-91); clock gates on most of the registers that still ran free (D-92); `EXPECT` and `GETX`, which no program used, removed, which leaves 53 instructions (D-94) |
| 3.4.2 | Four faults fixed: a cancelled packet's deadline, what a restart leaves behind, and two ticks that counted as ahead again after half the counter's range (D-86 to D-89) |
| 3.4.1 | The four-tick receive timer for full-speed USB (D-84); two faults fixed (D-83, D-85) |

[06-DECISIONS](06-DECISIONS.md) gives the reasons and the alternatives, and [the history](history/README.md) the
versions before.

## Source files

| File | Block |
| --- | --- |
| [`project.v`](../src/project.v) | Tiny Tapeout top level: pins, memories, host interface, core, half-tick sampler |
| [`escapement_host.v`](../src/escapement_host.v) | SPI interface and commands |
| [`escapement_sram_big.v`](../src/escapement_sram_big.v), [`escapement_sram.v`](../src/escapement_sram.v) | Program store and tape around their macros |
| [`esc_core.v`](../src/esc_core.v) | Pipeline, decode and execute, admission, tape port, first fault, digest, tripwires |
| [`esc_ctx.v`](../src/esc_ctx.v) | One context: registers, queue, telemetry, mailboxes |
| [`esc_pins.v`](../src/esc_pins.v) | Synchronisers, banks, ownership, pin registers, the pair's copies and driver |
| [`esc_line.v`](../src/esc_line.v) | Line unit, and the registers that let a pair share it |
| [`esc_cap.v`](../src/esc_cap.v), [`esc_mon.v`](../src/esc_mon.v) | Capture unit, bus timing monitor |
| [`esc_greg.v`](../src/esc_greg.v) | Clock gates, and gated banks in flip-flops and latches |
