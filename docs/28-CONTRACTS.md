# Timed contracts

A [certificate](33-CERTIFICATES.md) says that a program's edges are never late. It does not say that they are the
right edges, or that they suit the device at the other end. A contract does. It states one operation on a bus as a
list of times: what the other device may do, and what the chip has to do in return. Four tools work from it, or from
the program it leads to:

| Tool | Question | Answer |
| --- | --- | --- |
| [The judge](#the-judge) | Does this program keep the contract, seen from its pins? | Yes, or the first broken rule and a run that repeats it |
| [The compiler](#the-compiler) | Is there a program for this contract? | A program, or the limit that rules it out |
| [The admission check](#admission-certificates) | Can the host rule out timing faults in this image itself, without trusting `escert`? | Yes, from a certificate that travels with the image, or a refusal |
| [Packages](#packages) | Can one program be replaced while another runs? | Yes, or what they share |

They cover two operations so far: a register read and write as an I²C controller, and a memory read as an SPI target.

[A contract](#a-contract) ·
[The judge](#the-judge) ·
[The compiler](#the-compiler) ·
[Admission certificates](#admission-certificates) ·
[Packages](#packages) ·
[On the RTL and the chip](#on-the-rtl-and-the-chip) ·
[Limits](#limits) ·
[Running it](#running-it)

## A contract

It is a YAML file. A rule has one bound, a unit and a source:

```yaml
clock_hz: 50000000
controller:                      # what the chip must do on the wire
  t_high:    {min: 600 ns,  source: "UM10204 rev. 7, Table 11, Fast-mode tHIGH (T_HI_M = 30 ticks)"}
  t_su_dat:  {min: 100 ns,  source: "UM10204 rev. 7, Table 11, Fast-mode"}
peer:                            # what the target may do
  hold:       {max: 99.94 us, source: "this contract: any SCL hold up to this long is served",
               assumption: "measured from the controller's SCL release; one choice per clock"}
timeout:
  after:          {max: 100.02 us, source: "firmware/i2c_ctrl.asm: 100 us stuck-clock timeout"}
  irq: 0xEE                      # the code the chip raises
```

Times become ticks in exact fractions, a minimum rounded up and a maximum down. For the chip's own rules that is the
strict side. For the other device it is the lenient one, by less than a tick, where a time is not a whole number of
ticks: at 25 MHz the latest data comes after 22 ticks and not 22.5, and the shortest half period of SCK is 63 ticks
and not 62.5. The same programs also pass every run with 23 and 62.

The loader refuses a time without a unit, a rule with two bounds or without a source, and a rule whose name no check
reads, since a misspelt rule would otherwise pass unnoticed. `python -m esccontract rules CONTRACT` prints them as a
table.

| Contract | Clock | Limits taken from |
| --- | --- | --- |
| [`i2c-measured-50mhz`](../contracts/i2c-measured-50mhz.yaml) | 50 MHz | UM10204's Fast mode, and what the hand-written controller had on the bench: a clock low for 1,760 ns and data held for 240. It is named after a probed display, which [needs less](20-LEARN.md#asking-a-device) in every phase and so sets none of the limits |
| [`i2c-fast-25mhz`](../contracts/i2c-fast-25mhz.yaml) | 25 MHz | UM10204 rev. 7, Table 11, Fast mode |
| [`i2c-fmplus-50mhz`](../contracts/i2c-fmplus-50mhz.yaml) | 50 MHz | The same table, Fast mode Plus. The table sets only a shortest period, 1 µs. We add that a bit may take no longer than that, to ask for the full rate |
| [`spi-read-mode0-50mhz`](../contracts/spi-read-mode0-50mhz.yaml), [`mode3`](../contracts/spi-read-mode3-50mhz.yaml) | 50 MHz | SCK up to 400 kHz, our choice; chip select and MISO release as [`spi_target`](../firmware/spi_target.asm) states them |

**The I²C operation.** The chip is the controller. One word from the host names a target, a register and what to do.
The controller sends the address and the register, then a data byte if asked, then, if asked, a repeated START and the
address again, and reads one byte. The reply carries the target's acknowledge bits and the byte. A refused byte is
reported there and does not end the command early. A clock that the target holds for up to 99.94 µs is waited for.
From 100.02 µs on the controller has to give up: raise an IRQ within another 0.5 µs and let go of both lines within 1
µs. At 25 MHz the figures are 99.88, 100.04, 1 and 2 µs. The 4 ticks between the longest hold served and the shortest
refused are left open on purpose, because the program looks at the clock every 4 ticks.

**The SPI operation.** The chip is the target. The controller at the other end lowers CS, sends 0x03 and an address,
and clocks out bytes from there on, from 255 back to 0, until it raises CS. The memory is the tape, one byte in the
low bits of each of its 256 words. After any other command MISO stays high until CS rises.

## The judge

It never reads the program. It runs an image on the simulator against a device that makes the most of what the
contract allows, records the pins, the mailbox and the IRQ, and checks every rule on the record.

**The I²C target** makes three choices for each clock, each anywhere between nothing and the contract's maximum: how
long it holds SCL low after the controller lets go, when its own bit is on SDA after SCL falls, and when it lets go of
SDA after its last bit. Until its bit is due it drives the opposite value. That is legal, and it catches a controller
that samples early.

| Runs | For each I²C program |
| ---: | --- |
| 16 | The four forms of the command, all bytes acknowledged and all refused, with the latest and with the earliest target |
| 256 | Every value of the byte read |
| 132 | The longest hold that must be served, on one clock after another: 19 to set the register, 28 to write a byte, 38 to read, 47 to write and read, repeated START and STOP included |
| 132 | The shortest hold that must time out, on each of them |
| 132 | A clock that is never let go, on each of them |
| 40 | Two commands, the second sent up to 4,000 ticks after the first, with a random choice on every clock and any of the bytes refused. The pause between STOP and START is checked here |
| 32 | The longest served hold on every clock at once: four forms, all bytes acknowledged or all refused, and the command arriving at each of the four ticks of the context's slot |
| **740** | |

**The SPI controller** picks each half period of SCK, the lead and lag of CS and the pause between frames, at the
minimum or above it. The judge checks each bit at the rising edge, that MISO is still for 100 ns before and 200 ns
after it, that it rests outside the data, and that it rests again 4 µs after CS rises. Rest is high: a pin of bank B
that nobody drives is a high output. There are 67 runs: 11 with one frame of each kind (a read, one that wraps, one
cut off inside a byte, and two other commands), 16 that together start at all 256 addresses, and 40 random sequences
of three frames.

**What the judge can miss.** We planted four faults in the hand-written controller. The judge rejects a missing
repeated START, an acknowledge in place of the last refusal, and a recovery that keeps SDA low. It accepts a sample
taken one tick early, and rightly, since the target's bit is still valid there. A contract says what must hold on the
wire and leaves the program its freedom inside that.

## The compiler

It fills in a template: for each contract it works out the shortest times that the contract and the instructions
allow, and tries the fastest candidate first. `escert` has to certify it, and the judge has to pass it.

| Verdict | Meaning |
| --- | --- |
| PASS | Certified, and every run passed |
| BOUND | No program of this template can keep the contract. The answer names the chain of times that is too long |
| REFUTED | Certified, but a legal device breaks it. The run is saved, and `replay` repeats it |
| TIMEOUT | No candidate was certified within the budget. No contract here ended so |

### The I²C controller

The program is built differently from [`i2c_ctrl`](../firmware/i2c_ctrl.asm), which was written by hand. Every byte,
sent or received, runs through one routine of nine clocks, and each clock both drives SDA and samples it. No branch
depends on the bus, except that a wait can time out.

| Contract | Verdict | Words | Longest command, all 47 clocks held as long as is served |
| --- | --- | ---: | --- |
| measured, 50 MHz | PASS | 144 | 241,305 ticks, 4.83 ms |
| Fast mode, 25 MHz | PASS | 144 | 120,985 ticks, 4.84 ms |
| Fast mode Plus with a 1 µs bit | BOUND: 65 ticks, 1.3 µs | none | |
| the same with a 1.3 µs bit | PASS | 144 | 238,109 ticks, 4.76 ms |

The first two rows are contract files. The third becomes the fourth with `--edit "controller.t_period_max=1300 ns"`.

The times hold for any target the contract allows, not only for the runs. A [check of the decoded
program](../sw/esccontract/structure.py) shows that every wait has the same form, that the timer is set again from the
clock after each wait, and that no branch depends on what the target sends. A target that is later at one clock then
moves everything after it by whole slots of four ticks and changes nothing else, and the run in which every clock is
latest is the longest.

Without any stretching, from the host's word to the reply:

| Command | 50 MHz: compiled | 50 MHz: by hand | 25 MHz: compiled | 25 MHz: by hand |
| --- | ---: | ---: | ---: | ---: |
| write a byte, then read | 6,680 ticks | 6,900 | 3,860 ticks | 3,800 |
| read | 5,412 | 5,628 | 3,132 | 3,092 |
| write a byte | 4,016 | 4,084 | 2,336 | 2,280 |
| set the register | 2,748 | 2,812 | 1,608 | 1,572 |

The hand-written controller has 149 words and passes 708 runs under each of the two contracts. The other 32 give the
longest command, and the check of the decoded program does not accept it: it cannot rule out that one of its branches
depends on the bus. The compiled one is 2 to 4% faster at 50 MHz and 1 to 3% slower at 25. At 50 MHz one of its bits
takes 132 ticks and one by hand 136, because the compiler counts the ticks that the wait adds in any case towards the
period. At 25 MHz both take 72, and it loses a little between the bytes.

**Why 1 µs is refused.** At 50 MHz 1 µs is 50 ticks. The low phase needs 25 of them for tLOW, 0.5 µs. The high phase
needs 21, so that the sample and the falling edge can still be queued after the program has read the time, and up to
19 pass before it has: 11 until the wait first looks at the clock, up to 3 for the context's turn and 8 for two
instructions, and another 8 for the branch on the timeout and the reading itself. That makes 65. The compiler counts
the worst alignment here: the program it writes for 1.3 µs takes 64, so the true limit is a tick lower. It belongs to
this template, which takes four ticks for an instruction. In [pair mode](01-ARCHITECTURE.md#pair-mode) it would take
two, but the template does not use it.

**Why the target is part of the contract.** Take the Fast mode Plus contract with a slower target, whose bit may come
0.9 µs after the clock falls, and let the bit take 3 µs. The compiler makes the low phase longer and passes. Told to
ignore the target (`--ignore-peer`), it writes a program that `escert` certifies, since every edge is on time, and
that works with a target that answers at once. The judge's latest target breaks it at the first acknowledge.

### The SPI target

It takes MOSI at the rising edge and changes MISO after it has seen the falling edge, as the modes define it. How long
after is not judged, only that the bit is there 100 ns before the next rising edge. The hand-written
[`spi_target`](../firmware/spi_target.asm) changes MISO just after the rising edge and serves both modes with one
image. The compiled one for mode 3 serves mode 0 too: it first waits for a low clock, which mode 0 has from the start.
The one for mode 0 starts by waiting for a high clock, takes the resting level of mode 3 for the first edge, and
fails.

| | Mode 0 | Mode 3 | `spi_target` |
| --- | ---: | ---: | ---: |
| Words | 105 | 115 | 211, with writing |
| Shortest period of SCK that passes, at 50 MHz | 120 ticks, 416 kHz | 120 ticks | 60 ticks, 833 kHz |

The 120 ticks are a chain that starts with the last bit of the address. That edge can be seen 29 ticks late, when a
wait has just timed out. Reading the tape and loading the first byte takes 64 ticks, the first bit 22 more to the pin,
and the contract asks for it 5 ticks before the next rising edge. With 118 ticks, two halves of 59, the compiler
refuses, and its own program, run there anyway, breaks that last rule. The hand-written target is twice as fast
because it reads SCK and CS together every 12 ticks, where the template waits for SCK and has to leave the wait to
look at CS. It fails at 58, two halves of 29.

## Admission certificates

[`escert`](33-CERTIFICATES.md) has 2,600 lines, and whoever loads an image has to believe its answer or run it again.
[`escproof`](../sw/escproof) splits the work. A producer that nobody has to trust finds a certificate, and a
[kernel](../sw/escproof/kernel.py) of 337 lines checks it on the host when the image is loaded. For the compiled I²C
controller the certificate has 145 states in 19 KB, and the check takes 5 ms on a laptop, where `escert` takes 0.3 s.

**The certificate** lists, for every instruction the program can reach, the states it can be reached in: where the
timer stands against the clock, which registers hold a time, what is queued and when it is due, the return address,
and whether a word waits in the mailbox. Times are intervals counted from that instruction.

**The kernel** checks that the first state is listed, that every step from a listed state leads into a listed one, and
that in each of them an event may be queued: its deadline is ahead of the clock and later than the last one queued,
and its pins belong to the context ([semantics, 6.2](11-SEMANTICS.md)). It does no search, so it is short and always
ends. What it shows is what `escert` calls CHECKED: no event is late, out of order or on a foreign pin, whatever the
inputs do. Whether the program speaks its protocol is the judge's question.

**The binding** is one SHA-256 over the program words, the configuration, the tape and the clock. `load_checked`
computes it again from the image in hand, compares the clock with the one its caller states for the board, runs the
kernel on every context in use, and only then loads the image and reads the program and the tape back. A refusal sends
nothing. The tests refuse, among others, one changed instruction bit, a moved entry point, a changed tape word,
another image's certificate, a different clock, a missing state, a state made tighter than the program keeps, and nine
that are malformed.

**What it still trusts.** The host cannot read the configuration back and cannot measure the clock. The kernel takes
the simulator's instruction decoder and its own timing rules as given. The certificate lists all four.

**How far it reaches.** `escert` certifies all 107 programs of the library, and the kernel admits 41 of them, among
them the I²C EEPROM, whose context has a second one's time slots. It keeps less in a state than `escert` does. 46
programs need more: how a register and the timer stand to each other, or which of two events is due first where paths
meet. The other 20 use what it leaves out: seven span two pages, two of them with the line unit, nine more use the line
unit, three the capture unit and one the monitor. Of [held-out round 3](../heldout/round3/RESULTS.md)'s six programs it
admits three.

**Whether the kernel is right** is tested and not proved:

- Each of the 44 programs ran four times for 40,000 ticks against random pins and random mailbox traffic. Each
  instruction had to commit on the tick that the schedule gives it, with the simulator's state in a certified one. A
  wait counts once however long it lasts. All 606,355 instructions did.
- The EEPROM also ran against an I²C controller in Standard and in Fast mode, alone and with an
  [understudy](32-UNDERSTUDY.md), through more than 85% of its instructions.
- Random programs are made of queued events, waits and loops whose paths meet in different states. Of 5,988 in one
  context it admitted 906, of 5,984 in a context with a second one's slots 956, and of 12,000 pairs of two programs 301.
  None of these faulted, with the input low, high or changing at random. (`escert` leaves one of them open, because
  after a `GETI` that had to wait for its sample it allows for any alignment, where the kernel keeps the exact one.)
- Four kernels with one timing rule changed on purpose each fail these tests.
- A certified lead narrowed by one tick is refused.

The [software tests](../sw/tests/test_escproof.py) repeat a part of this. Earlier kernels made two mistakes, both fixed,
each with a test. One merged states with different numbers of queued events. The other started an understudy a tick too
early, so that of two different programs in one pair the second could be admitted and late.

## Packages

A [package](../packages) names a contract, a context and a program page, and the label at which the program idles if
it may be replaced while others run. [`packages.py`](../sw/eschost/packages.py) compiles each and checks the whole
image as it will run: `escert` certifies every context, the admission kernel accepts it, and the [reload
rules](12-HOST-PROTOCOL.md#what-the-host-must-check) show that replacing the one disturbs no other. Two packages that
ask for one page or one context are refused.

**Replacing one** takes five steps: check the rules for the new program, see that the context is at its idle wait with
nothing queued, stop it and look again, write the words that differ, start it. Its pins, bank, page and entry point
have to stay the same. The new program begins with empty registers, queue and mailboxes and finds the tape as it was.

In the [experiment](../sw/eschost/reload_experiment.py) the compiled I²C controller serves twelve commands on context
0 while the SPI target on context 1 is changed four times between its mode 0 and mode 3 builds, 79 words each time, in
the pauses between frames. With six random schedules, 24 replacements, every change on the I²C pins, some 1,400 to
1,700 in a run, and every reply comes on the same tick as in a run without any replacement. All 90 SPI frames are
right in the mode then loaded. If nothing is replaced, each group of mode 3 frames fails.

An update is refused if it writes into the I²C program's page, changes the pins, or comes in the middle of a frame. If
a frame begins between the look and the stop, the context stays stopped with its queue cleared and MISO high, and the
host is told. The I²C side goes on.

The simulator writes the new words between two ticks. On the chip each word waits for a slot in which no running
context fetches, and a [proof](04-VERIFICATION.md#live-reload-and-non-interference) shows that the other contexts do
not notice. From the stop to the start the replaced program answers nobody. Where that is too long, an
[understudy](12-HOST-PROTOCOL.md#replacing-a-program-without-a-gap) takes over without a gap.

## On the RTL and the chip

| What ran | Where | Result |
| --- | --- | --- |
| All suites of both passing I²C contracts (740 runs each) and both SPI contracts (67 each), 1,614 runs | The RTL of version 4, beside the simulator | All pass, 22.7 million cycles |
| The same 1,614 through the chip's pins: image and commands over the host link, the judge's devices on the pins | A netlist of version 4, without delays and with extracted delays at three corners | [All pass](https://github.com/parthDOOM/escapement-lab/actions/runs/51947910487), 6,456 runs, in our second repository |
| Ten directed cases through the pins | The RTL, and the netlist of the final layout, without delays and with extracted delays at three corners | All pass, 50 runs |

At the core every pin change, reply and IRQ has to come on the simulator's tick, and the judge has to pass the RTL's
record as well. Through the pins that holds for I²C from the first START on. An SPI run is judged and not compared,
because the host link sets the start of the program only to within a frame. The larger set ran on the layout before
the final one. The RTL of the two differs only in the [bus monitor](22-BUS-MONITOR.md), which no contract program
uses.

The [records of 27 December](../contracts/results/2026-12-27) have the runs of this page in full, and those of [2
January](../contracts/results/2027-01-02) the kernel's.

### On the FPGA bench

Version 4 on 27 and 28 December 2026, at 50 MHz unless noted:

| | Result |
| --- | --- |
| Compiled I²C controller, against a target on the same chip | Late data and a stretched clock both read right, and a held clock timed out. On the wire SCL is high for 620 ns or more, low for 2,000 and has a period of 2,700, where the contract asks for 600, 1,760 and 2,500 |
| Compiled SPI target, modes 0 and 3 | Eight reads at eight addresses, right at the Pico and on the wire |
| Four replacements of the SPI target while I²C runs | All five I²C commands and all 15 SPI reads right. Each takes 0.70 s, because the Pico clocks the host link in software; the chip takes up to [6.25 MHz](12-HOST-PROTOCOL.md) there |
| `load_checked` through the real host link, 25 MHz | `uart_tx` admitted. Four refused with nothing sent: no certificate, a state missing, another image's certificate, the wrong clock |

A second Pico recorded the wires. It could not confirm one thing about the bench's own *target*, whose late answer
comes exactly at the 900 ns that Fast mode allows, too close for samples 20 ns apart. The Pico makes SCK in software,
at less than 4 kHz, so the bench shows the behaviour of the SPI target and not its 416 kHz.

## Limits

- **The judge tests.** It tries the extremes of a contract and random choices, not every device. The structure check
  extends its longest I²C command to all of them. The admission certificate covers every run, but only the timing of
  events.
- **MISO is never let go.** The SPI contracts use bank B, whose outputs cannot float, so two such targets need a gate
  to share a wire. `spi_target` on bank A does let go.
- **The wire takes time to rise.** The judge has ideal pull-ups. On the bench the hand-written controller [timed
  out](../fpga/tangprimer25k/I2C-REFERENCE.md) at a hold of 4,997 ticks, 99.94 µs, that it serves in simulation,
  probably because it also counts the time SCL takes to rise. A board has to take its rise time off the hold it
  promises to serve. The contract carries the rise time and marks it as unchecked.
- **One template for each operation.** BOUND speaks for the template. `spi_target` shows that a different program can
  be twice as fast.
- **The kernel** admits a good third of the library. Its answer to the rest means only that it cannot tell.

## Running it

`esc new i2c-contract my-bus` is a [project](37-TEMPLATES.md#i2c-controller-from-a-contract) with an I²C contract to
change, whose judge measures every rule in each transaction that you write down. It also runs [in the
browser](https://parthdoom.github.io/escapement/#try). Everything on this page runs from the repository root:

```sh
export PYTHONPATH=sw
python -m esccontract compile contracts/i2c-measured-50mhz.yaml --out out/measured --compare    # and by hand
python -m esccontract compile contracts/i2c-fmplus-50mhz.yaml --out out/fmplus                  # BOUND
python -m esccontract compile contracts/i2c-fmplus-50mhz.yaml --out out/slow-target --ignore-peer \
  --edit "controller.t_period_max=3 us" --edit "peer.data_valid=900 ns" --edit "peer.release=900 ns"   # REFUTED
python -m esccontract replay contracts/i2c-fmplus-50mhz.yaml \
  --image out/slow-target/i2c-fmplus-50mhz.image.json --witness out/slow-target/witness.json           # its choices are in the witness

python -m escproof certify out/measured/i2c-measured-50mhz.image.json --clock 50000000 --out cert.json
python -m escproof admit out/measured/i2c-measured-50mhz.image.json cert.json --clock 50000000
python -m escproof corpus                               # every program in firmware/, and the template replay
python contracts/results/kernel_soundness.py            # the 39, against random input
python contracts/results/kernel_soundness.py random     # the random programs

make contracts                                          # these compiles and more, the corpus, the replacements: 16 minutes
make contract-rtl                                       # a selection: 34 cases at the core and ten through the pins
CONTRACT_RTL_SUITE=full make contract-rtl               # the first part with all 1,614 runs
```
