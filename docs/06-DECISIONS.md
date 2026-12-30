# Design decisions

What we chose for version 4.0 and the releases just before it, what we turned down, and what each choice cost. The
code cites these numbers. D-1 to D-79 have [a line each](#earlier-decisions) at the end and their full text in [the
history](history/DECISIONS.md). A missing number belonged to a decision that was withdrawn or merged into another.

[How it started](#how-it-started) ·
[What shaped the chip](#what-shaped-the-chip) ·
[Version 4.0](#version-40) ·
[Versions 3.4 to 3.4.2](#versions-34-to-342) ·
[Earlier decisions](#earlier-decisions)

## How it started

We came to this from the firmware side, having watched more than one protocol driven from software miss its timing
with nothing to say so until the device at the other end misbehaved. The [Jane Street
competition](https://blog.janestreet.com/protocol-emulator-asic-competition/) offered a way to put a chip into
fabrication, and that was the failure we wanted to design out. So the first question was not how fast the chip can
toggle a pin, but how it can know, at the moment a program asks for an edge, whether that edge will be on time. The
answer was to separate deciding from doing: a program hands over an event with an absolute deadline, and a timing unit
does it on exactly that tick or refuses it at once.

An early proposal, in September 2026, wrapped that idea in much more: weighted scheduling between programs, arbitrary
capture and replay, and timing claims that rested on cell counts nobody had measured. A review found that its pieces
did not fit together. The scheduler assumed a pipeline that the instruction set could not keep fed, and the replay
feature had no storage budget. Timestamped I/O survived, nearly everything else was cut, and the decisions start from
there. The name came with it: a clock's escapement releases exactly one tick at a time, which is what admission does.

Before any RTL, the machine was written down as a cycle-exact specification ([11-SEMANTICS](11-SEMANTICS.md)), and the
simulator and the RTL were drafted from it in separate AI sessions that could not read each other's code, under the
authors' supervision and review. Their written questions about the specification differed on one point, whether a
context's output check still runs at the edge where the context faults. We settled that it does not. Before any layout
existed, the admission rule had already caught four scheduling errors in the firmware: late first-bit deadlines in I2C
and SPI, a stale deadline after a 1-Wire reset, and an off-by-one in a re-anchor.

## What shaped the chip

| We chose | Instead of | Because |
| --- | --- | --- |
| An edge has an absolute deadline, and a late one is refused (D-9) | timing by counted instructions, as in the RP2040's PIO and TI's PRU | the program's own speed no longer decides when a pin moves, and a deadline that cannot be met is reported before the edge |
| Four contexts in fixed turns (D-3), and as an option a partner's turns too (D-46) | an instruction in every tick, or free slots for whoever wants them | nothing has to be forwarded, and no program can shift another. The price is a lower top bit rate than PIO's |
| No hardware for a single protocol (D-4), but one unit configured by coding rules (D-33) | a UART, I²C or USB block | a new protocol is a program. One unit sends and receives USB, CAN and Ethernet, whose bits leave a program too few instructions |
| A program's timing is certified before it runs (D-11) | tests alone | the chip refuses a late edge only once it happens. The certificate says beforehand whether any input can cause one |
| A late reply is dropped (D-34) | a fault, as for every other late event | the line sets a reply's deadline, so one noisy packet could otherwise stop a device, where the protocol just asks again |
| One shared memory, the tape (D-24) | separate buffers for data, capture and replay | it holds 256 records, where a capture buffer in flip-flops of the same cost would hold 16 |
| A program can be replaced while others run (D-48), and since version 4 without letting go of its pins (D-90) | stopping the chip | a device on the bus does not notice an update |

## Version 4.0

### The understudy

[The understudy](32-UNDERSTUDY.md) describes the mechanism, its proof and its measurements. The copy that starts out
driving is the *lead copy*, and the other is its understudy. These are the choices behind it.

**D-90 A second context repeats the program and takes over its pins.** A context stop, a reload or a fault used to end
whatever was on the line. Two contexts can now run one program, and when the one that drives the pins ends, the other
drives them from the same clock edge.

- *One tick behind.* Two copies in the same cycle would need two commit stages. The pipeline already serves
  neighbouring contexts a tick apart, so it is enough to show the understudy the counter and the inputs of the cycle
  before. Nothing has to be compared or corrected to keep the two in step.
- *The lead copy's pins wait a tick.* That is one register on each pin. Letting the understudy's queue look a tick ahead
  would have saved the tick, but the two copies would no longer hold the same state, and the proof rests on that.
- *Each copy keeps its own pin levels.* With one set for both, an edge that a new build of the program moves by a tick
  could fall between the two and never be made.
- *Only the copy that drives writes the tape.* A copy that has just been restarted would otherwise write over words in
  use.
- *No command for a takeover.* `CTX_STOP` and `CTX_START` already say everything, and one configuration bit a pair
  turns the understudy on.
- *The two need not be the same program.* Identical copies share the program's mistakes. Two [independently written
  ones](32-UNDERSTUDY.md#two-programs) work as a pair if fixed rules decide on which tick each edge falls, and the chip
  flags the first tick on which they ask for different pins.

Running a delayed copy is an old way to [detect a fault](https://patents.google.com/patent/WO2008119756A1/en) and to
[carry on after one](https://patents.google.com/patent/US10802932B2/en), and plant controllers keep a second unit
ready. Here both copies end in one pin register, so the takeover is exact to the tick, and that is proved for every
program that uses neither the capture unit nor the bus monitor.

**D-98 A pair shares the line unit.** At first an understudy was only for programs that make their own edges, which
left out USB, Ethernet and the fast CAN and SPI transmitters. The unit now works on the understudy's tick, so that
both copies' requests reach it at the same edge. A second line unit would have been simpler and would have allowed two
independent packets as well, but the unit is 15.5% of the core's area and sharing it added 4.2% to the chip's cell
area in synthesis. The capture unit and the monitor are not shared, so a program that uses either has no understudy.

**D-96 A swap waits for a quiet window.** A takeover by a stop loses nothing while the copies are in step. A new build
loaded into the understudy is not in step: it stores to the tape at other ticks, and a change of driver near a store
could write it twice or not at all. `CTX_SWAP` therefore changes the driver at the end of a window in which neither
copy completed an instruction that acts outside its context.

- *Letting both copies write for a while* was the other way, and it counts twice: two copies that each read a counter,
  add one and write it back add two.
- *Windows start on a fixed grid of the tick counter*, which costs 14 flip-flops for both pairs. A timer for each pair
  would cost up to 19 each. In return a swap can take two windows instead of one.

**D-95 Three faults of the understudy, found by reading.** Before the layout we read the whole RTL against the
specification, the parts older than 4.0 included. All three faults were in the understudy.

- *A store lost when the lead copy's CONFIG faults.* The understudy's store is written only if it drives after that
  edge. The RTL and the simulator counted a stop of the lead copy as its end, but not a fault of its CONFIG. Two
  proofs took the RTL's own answer as the rule and could not see it. Y10 now derives the rule from the driver flag.
- *Levels that moved after a stop.* The pin registers of a stopped chip followed the driver's copy for one more edge.
  The outputs were already off.
- *A store lost after a joint restart.* Stop the lead copy, let the understudy finish alone, start both, and stop the
  understudy at a store: the lead copy had reached that store a tick earlier, when it did not drive and so wrote
  nothing, and the understudy's was discarded. The specification said so, and the RTL and the simulator followed it.
  When both restart together, the lead copy now drives again, as after a start.

The third could not be found by comparing two models written from one text, nor by a proof against that text. It came
from asking of each rule what a user would lose by it.

### Registers and instructions

**D-97 Six general registers a context, up from four.** The first held-out round put protocols we had not chosen on
the chip, and they ran short of registers and program words before they ran short of time. The M-Bus slave had to keep
its state on the tape. At the time, 80 of the 108 programs in `firmware/` (the library's 107 and the replay player)
used all four registers. `r4` and `r5` are equal to the others in every instruction.

- *What they buy.* The low-speed USB keyboard had needed two contexts, one of them at double rate. It now runs in one
  context at the normal rate, answers 96 ticks after the host's packet where USB allows 104, and can have an
  understudy with two contexts still free. The I²C timing monitor, [`i2c_timing`](../firmware/i2c_timing.asm), keeps
  its violation counts in `r4` while it clears the checker for the next record. In the takeover bench, the
  [packet program](../fpga/results/2026-12-28-bench/pair_line.asm) uses all six.
- *What they cost.* 4.8% more cell area in synthesis. Storage is the smaller part: a context reads three operands at
  once, and every register adds an input to three 32-bit multiplexers. Removing `EXPECT` had freed more than that.
- *Old programs keep their encoding.* A register field gains a third bit from bits that had been 0. The numbers 6 and
  7 name no register and fault.
- *Eight registers* were tried first, before the pair shared the line unit. They added 10.5% to the core's cells, and
  the one layout that routed left a clock gate without its clock ([a tool
  fault](24-TOOL-BUGS.md#gone-with-the-current-versions)). With the shared line unit the estimated utilisation was
  72%, more than we have ever routed on this die.
- *Extra registers with fewer uses*, only as a source and a target, would have saved between a fifth and a quarter of
  the added area. A programmer and `escert` would then both have to know which register an instruction accepts.

**D-94 `EXPECT` is gone.** It was the first design's input check: after an edge of its own, a program asked that some
pins hold a level, or reach it, within up to 127 ticks. No program used it. `WAITP` with its timeout does the job,
since a program that asks for an answer nearly always waits for it, and since version 3 the bus monitor times any two
pins in the background, up to 65,535 ticks. `EXPECT` held 15% of a context's state and a 32-bit comparison in the
admission path, and one of the four faults of version 3.4.2 was its own (D-89). `GETX`, which read its counts, went
with it, and the cells after synthesis shrank by 10%. No other encoding moved, so every program that does not use the
two assembles to the same words.

### The line unit

**D-91 Transmit on another device's clock.** The unit could receive on a peer's clock at two ticks a bit but transmit
only on its own, so an answer on the controller's clock was left to firmware, at 32 ticks a bit. One configuration bit
now takes the bit boundaries from the clock pin. It costs two flip-flops. Each bit leaves a tick after the edge is
seen, so that the pin writes are known a cycle ahead, as with the timer. It does not help an answer that depends on
the request, such as a memory read, where the time goes into deciding the answer: 24 to 32 ticks after the request's
last bit.

### The bus monitor

**D-101 Two edges on one tick are an interval of zero.** A rule of the bus monitor started at an edge of its first pin
and looked for the second pin's edge on the ticks after it. When both came on the same tick it saw no interval, so a
setup rule reported data that changed one tick before the clock and was silent when it changed with the clock. The
specification, the simulator and the RTL agreed, and we saw it only while writing down the monitor's limits. A rule
with a minimum now counts such a pair as an interval of 0.

- *Leaving it to the program* was the alternative, with a note in the manual. No program could have made up for it,
  since the monitor gave no sign.
- *The order of the two edges is unknown*, as they are less than a tick apart. A bus that may legally move the second
  pin just before the first is therefore reported too, and the program can tell such a case by the 0 in the record.
- *A period is left alone.* Its two edges are one edge of one pin, which ends one interval and starts the next.

### Power and source

**D-92 Clock the last registers only when they change.** Version 3.4.2 left 412 flip-flops on the free clock, and the
understudy added 66, which raised a stopped chip's power by a tenth. Most of them change rarely. The upper 28 bits of
the time counter, for example, change when the low four turn over. Behind gates of their own, they leave 185 of the
chip's 2,676 flip-flops on the free clock. Three of the banks may hold a stale value while nothing reads them, and
[`esc_gate.sby`](../formal/esc_gate.sby) proves that every bank equals a copy clocked at every edge whenever its
readers look. One more gate above each context's banks was measured and left out: it saved 5% in a stopped chip, cost
4% in a running one and added 5% to the wire.

With the smaller clock buffers of D-99, a stopped chip draws 39% less than version 3.4.2 and one that sends a UART 28%
less ([power](15-POWER.md)).

**D-93 One place for each thing.** Before adding to the design again, we read it from end to end and rearranged it
without changing its behaviour. Everything between the pads and the contexts, which the core had held in several
places, became one module, `esc_pins`. One module, `esc_cg` in `esc_greg.v`, makes every clock gate that serves an
`always` block, where five files each had a switch of their own. The program store is only the macro the chip has,
without the builds from smaller ones. Each step was proved equal to the file before it, register by register.

One behaviour did change. Strobe source 3 of the line unit is the receiver for full-speed USB and works only with that
protocol's settings (D-84). With any others it used to act as source 0, which hid a wrong configuration. Such a CONFIG
now faults.

### Layout

**D-99 Leave the router room, and keep hold repair off slow paths.** The first layouts with six registers and the
understudy ended with overflow or missed timing, and the fallback was to give the registers up. Replaying the flow
from one placement showed that the logic was not the cause: at the same places it asked for only 2 to 7% more wires
than the layout with four registers. Three repair settings from version 3.4.1 were. Correcting them took the slow
corner from 47.9 to 61.4 MHz with the registers in, or 61.8 in the final layout ([the settings and the
layouts](03-PHYSICAL-DESIGN.md#the-routing-change-in-version-40)). The clock tree lost its 8× buffers in the same
round, because a report cell by cell put 59% of a stopped chip's power in the part of the tree that never stops.

**D-100 Sign off on the shuttle's current flow, LibreLane 3.1.0.** On 23 December the shuttle's action moved to it
from a pre-release and now asks for at least that version for this process. The layout we had, made with 3.1.0.dev4,
passed the new precheck, so keeping it was the alternative. We made it again, so that anyone who runs the shuttle's
flow on this source runs the tools it was signed off with.

An earlier trial of these tools had passed only with workarounds in the checks of the supply grid and its voltage
drop. Two corrections replace them, and both checks are on. The new OpenROAD took the supply stripes over the memories
for shorts, because IHP's outline of each memory blocks a strip where the memory has no metal, and we give it [an
outline without that block](03-PHYSICAL-DESIGN.md#checks-switched-off-or-replaced). The flow's power report has to be
told which corner it is for, which one short script does.

The same RTL and settings came out with 4% more cells and a slow-corner limit of 60.3 instead of 61.4 MHz. The final
layout, made after the monitor change of D-101, also reserves 0.3 ns for hold after global routing instead of 0.2,
because at 0.2 one path into a clock gate ended with 0.004 ns. It holds to 61.8 MHz with a smallest hold slack of
0.051 ns, for another 4% of cell area.

**D-102 The layout's checks run in a second job.** They used to follow the layout on the same machine (D-69), so that
they would not wait in GitHub's queue behind the mutation campaign. A layout takes 282 minutes there on one machine and
326 on another, its checks about 40, and GitHub stops a job after six hours. The second job takes the layout that the
first one saved, so the netlist it proves is still the one just built. It can also be run again without the layout.

**D-103 The software tests run on three machines.** On one they took 5 hours 22 minutes of the same six, and the tests
of `escrtl` were still to come. Each machine now runs every third test, so a new test is shared out without anyone
listing it, and long tests that stand together in a file end up on different machines.

## Versions 3.4 to 3.4.2

[Verification](04-VERIFICATION.md#faults-found-in-the-chip) lists the faults among these with how each was found.

### Version 3.4

**D-80 A receive ends after its words are written.** A received word is handed over at its 32nd bit and written in the
owner's next commit cycle. If the receive ended in between, the word was lost. The proof of the receiver found it; no
test had ended a receive so close to the end of a word, which takes an external clock or a cell decoder with a sample
point of 1 or less. Only making the end wait for the write would still have dropped a part word behind it. So the unit
writes both, the second in the commit cycle after. That costs one flip-flop and keeps the unit busy for at most one
slot longer.

**D-81 Reload beside a program that uses a shared unit.** The non-interference proof first covered only contexts that
use no shared unit, so the planner refused a reload beside any program on the line unit or the monitor. The core
already faults every operation on a unit from a context that does not own it, so the only way in is to claim it first.
The proof now covers a context that uses either unit as long as no other context can claim it, and the planner checks
that. The RTL did not change: a script lists each unit's state from the flattened design, where new debug ports were
the alternative. The capture unit stays outside. Its records wait for a free tape port, which every context's loads
and stores occupy, so its timing does depend on the others.

**D-82 A refused host command ignores the rest of its frame.** During a run the chip can refuse a word that the host
writes to the program store. It used to refuse only that word: later words of the frame were still written, from a
wrong address, over a program that might be running. The host software never sends such a frame, but a host that
streams writes into a running chip can. We could have added a flip-flop that marks the frame refused, or documented
the behaviour, which no host could use because it cannot know when a slot frees. Instead the command turns into the
one an unknown command gets, and the rest of the frame is ignored. That needs no new state, and the rule for the host
becomes simple: after a host error nothing else of that frame has happened, so clear the error and send it again.

### Version 3.4.1

**D-84 Full-speed USB receive with a four-tick bit timer.** At 48 MHz a full-speed bit is four ticks. The transmitter
could already make one out of two cells of the same level, but the receiver needed at least eight ticks a bit.
Lowering that bound would have weakened the rule that gives every one-cell protocol's transmitter time to fetch its
next word. So strobe source 3, which until then acted as source 0, selects a four-tick timer for that one
configuration.

The first version read one pin, and failed in simulation when the two pins' thresholds were skewed: at a differential
crossing both can read alike for a tick. The receiver now reads both pins a tick late, and where the pair is not a
valid level and differs from its neighbours on both sides, it takes the one before. The end of the packet is still
read without the delay, because a reply is timed from it. The cost is two 2-bit registers and their comparison. In
simulation a prepared answer to a token leaves 26 ticks after it, which is the 6.5 bit times that USB 2.0 allows a
device with a detachable cable.

**D-83 A context stop wins over its CONFIG's fault.** A CONFIG that is invalid faults its context nine or seventeen
ticks after the instruction. If the host stopped the context at that very edge, the context halted as it should, but
the first-fault register recorded the fault, sometimes instead of another context's real one. We changed the RTL and
not the specification, because a stop already wins over a commit at the same edge, and a record that names a context
which did not fault misleads the host.

**D-85 An aborted transmission's bit count stops at 511.** The status field has nine bits, and the RTL's counter
wrapped, so a mismatch at bit 512 read as one at bit 0. The specification asks for the smaller of the index and 511.
That is the value a reader can interpret, so the RTL now follows it, for one comparison.

### Version 3.4.2

The next four faults were in the specification, and the simulator and the RTL carried them out alike. They came from a
review and from tests that need no reference: two runs of the same chip that must look the same ([look-alike
runs](04-VERIFICATION.md#runs-of-one-chip-that-must-look-alike)). The fixes took ten flip-flops in all.

**D-86 A `SEND` waits for a cancelled one's entry.** Cancelling a packet that has not started leaves its entry in the
queue until its deadline. The next `SEND` was admitted beside it, and its packet started at the old deadline. Taking
an entry out of the middle of the queue would need a second port on it, and skipping the start would need a count. One
flip-flop marks that a cancelled entry is queued, and a `SEND` waits while it is set.

**D-87 A restart releases what the context held.** A program that halts by itself keeps its pins, its line unit and
its monitor, which is what `HALT` means. A reload then started a new program, whose certificate assumes a fresh start,
with the old one's pins driven and its capture still writing records into the tape. Telling the host to stop the
context first would have made the certificate depend on the host. The restart now does what a stop does, and also
resets a monitor or a capture the context owned. Four flip-flops remember who armed the capture.

**D-88 A timer that has passed stays passed.** Ticks are compared over half the counter's range, so a tick 2³¹ or more
in the past, 43 s at 50 MHz, counts as ahead again. A program that set its timer, waited a minute for its host and
then waited for the timer would wait up to 43 s more. A rule that every program sets its timer again is one a program
can break, and a wider counter costs bits in every comparison. Every wait already compares the timer, so one flag for
each context remembers that it was once reached. A further flip-flop, which the contexts share, tells a timer that
passed long ago from a recent one, and keeps the flag right when a program adds to it. A tick that a program keeps in
a register and writes back later is still compared over half the range, and `escert` reports where a program can do
that.

**D-89 The end of an `EXPECT` window is forgotten.** The same comparison, applied to the end of the last input check,
could stop a program that had waited too long between two checks. Version 4.0 removed the instruction (D-94).

## Earlier decisions

Their full text is in [the history](history/DECISIONS.md), as it was written at the time.

| | Decision |
| --- | --- |
| D-1 | RTL in Verilog; assembler, simulator, checker and tests in Python; the encodings in one file, `isa/isa.yaml` |
| D-2 | Programs in an SRAM macro. In flip-flops, 256 words would have filled 76% of the die of that time |
| D-3 | Four contexts take fixed turns, so there are no hazards and no forwarding |
| D-4 | No hardware for a single protocol. The line unit (D-33) is configured by coding rules |
| D-5 | Rated at the slow corner. Programs ship for 25 MHz, and most can be rebuilt for another clock |
| D-9 | Events carry absolute deadlines, wait in a queue for each context, and are refused if they cannot be met |
| D-10 | The host speaks SPI, sampled in the chip's one clock domain, with two-word mailboxes |
| D-11 | A separate program, `escert`, bounds each program's timing in advance; the chip measures the same numbers |
| D-13 | 6 × 4 tiles, the most the rules then allowed. Replaced by 8 × 4 (D-49) |
| D-14 | On an open-drain pin the value is the bus level: 1 releases it, and nothing can drive it high |
| D-15 | Each context records its smallest lead, its fullest queue and its waits on a full one |
| D-16 | The library's protocols are chosen to stress the timing in different ways |
| D-18 | The demo board's RP2350 is the reference host |
| D-19 | Magic's DRC is off, because its rules lack the memories' exceptions; KLayout's deck signs off |
| D-20, D-26 | `GETI` waits for samples that are still queued, so it never returns a word without its last bit |
| D-23 | The router's thread count is set explicitly |
| D-24 | One tape memory serves as device storage, capture buffer and replay source |
| D-25 | A 32-bit digest over every commit, register result and pin change, compared with the simulator's |
| D-28 | Clock uncertainty is 0.05 ns for hold and 0.25 ns for setup |
| D-29 | Rarely written registers sit behind clock gates, and the memories are read only on demand |
| D-30 | Signals may use Metal1, and there are no decoupling cells |
| D-31 | The five unused input and output pairs form a second pin bank |
| D-32 | The host reads the tape during a run, in cycles the core leaves free |
| D-33 | A line unit configured by coding rules, and not a USB engine |
| D-34 | A `SEND` that comes too late is dropped and does not fault |
| D-35 | The first context to configure the line unit owns it for the run |
| D-36 | The line unit uses the tape only in its owner's commit cycles |
| D-37 | Low-speed USB runs at 24 MHz, where a bit is exactly 16 ticks |
| D-38 | The line unit's configuration words cannot be read as debug registers |
| D-39 | One counter serves the line unit in every mode |
| D-40 | Rarely written banks are latches that copy a value registered at the write edge |
| D-41 | Debug reads share the commit stage's multiplexers |
| D-42 | A mutation campaign counts nothing until every suite passes on the unmodified design |
| D-43, D-44 | Deadline tests, decode, operands and pin writes are decided a cycle early, into registers |
| D-45 | The netlist is proved in two steps, around the state machines that synthesis recodes, and a layout that leaves a clock gate without its clock is rejected |
| D-46 | A context may take the instruction slots of a partner that is switched off |
| D-48 | One context can be stopped, rewritten and restarted while the others run |
| D-49 | 8 × 4 tiles, four program pages, and tripwires that watch proved properties on the chip |
| D-50 | The program store is one 1,024 × 32 macro |
| D-51 | The tape at the bottom left. Replaced by D-61 |
| D-52 | Timing-driven placement |
| D-53 | Hold margins after the clock tree and after global routing. D-99 narrowed the second |
| D-54 | The faults of a CONFIG are decided a cycle early |
| D-55 | Version 3 adds receive and the bus monitor, and nothing else in silicon |
| D-56 | One receiver with a choice of strobe: the bit timer, the line's own edges, or a clock pin |
| D-57 | The protocol pins are also sampled on the falling edge, for the line unit's cell decoder |
| D-58 | The monitor has four rules of one shape, with 16-bit intervals |
| D-59 | The first context to write a monitor rule owns the monitor for the run |
| D-60 | Long counts and CRCs are read with `GETM`, where a trailer word on the tape was the alternative |
| D-61 | Both memories stand in one column at the east edge |
| D-62 | Rated at 50 MHz, although the shuttle allows 60 |
| D-63 | Reset is released by two flip-flops in the chip |
| D-64 | A program can also use the page of a partner that is switched off, 512 words in all |
| D-65 | Slew and capacitance limits are met at every corner; the library's fan-out limit is waived where they are |
| D-66, D-67 | DOOM runs on the Pico W with the chip as its input and output, and its frames stream through a mailbox |
| D-68 | The netlist proof cuts the reset at the synchroniser's flip-flop |
| D-69 | In CI the short checks queue first, and a campaign does not repeat for a commit it has passed |
| D-70 | `escert` checks each CONFIG by the chip's own rules |
| D-71 | A push to a branch that changes only documentation runs no tests |
| D-72 | The layout job retries only after OpenROAD's placement crash |
| D-73 | A waiting context holds its instruction and does not fetch it again |
| D-74 to D-76 | The host's, the units', the contexts' and the pipeline's registers load only when they are written |
| D-77 | The bit by which the line unit claims its pins is a flip-flop, so that no latch starts a long path; no rebuffering after the clock tree |
| D-78 | `GETM` sets Z. The specification had left it out |
| D-79 | Two tests in the line unit are a bit wider, as the specification had them |
