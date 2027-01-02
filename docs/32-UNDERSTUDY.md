# The understudy

A context stop, a reload or a fault empties the event queue and releases the pins. An edge that was admitted, and
would have been on time, is lost with its program, and the device at the other end sees half a byte. An **understudy**
is a second context that holds the same edges and drives the pins from the clock edge on which the first one ends. Its
normative rules are [§9.1 of the semantics](11-SEMANTICS.md#91-understudy).

[How two contexts stay in step](#how-two-contexts-stay-in-step) ·
[Changing the driver](#two-ways-to-change-the-driver) ·
[Using it](#using-it) ·
[Repairing a fault in use](#finding-and-repairing-a-fault-in-use) ·
[When the host is lost](#when-the-host-is-lost-halfway) ·
[When a copy joins alone](#when-a-copy-joins-alone) ·
[A store at the takeover](#a-store-at-the-takeover) ·
[Which copy may end](#which-copy-may-end) ·
[Done exactly once](#done-exactly-once) ·
[Proof](#proof) ·
[Measurements](#measurements) ·
[Two programs](#two-programs) ·
[Limits](#limits)

Processors have long been doubled against faults. In [delayed lockstep](09-REFERENCES.md#earlier-work) two run the same
program a few cycles apart and their results are compared, and some designs go on with one when the other fails. What
the understudy adds comes from the event queue. An edge is queued ahead of its tick, so when the first copy ends, the
second already holds the edges that come next, and it drives the pins from that clock edge on.

## How two contexts stay in step

Contexts 0 and 1 can form a pair, and so can 2 and 3. The even one is the **lead copy** and the odd one its
understudy, and both run the same program, or [two](#two-programs) that ask for the same pins. The copy whose values
reach the pins is the **driver**. At a start that is the lead copy.

The barrel gives context *k* + 1 its instruction slots one tick after context *k*. If the understudy read the same
counter and the same inputs as the lead copy, that tick would be enough to pull the two apart: a poll could see an
edge the other missed, and every deadline taken from `RDTIME` would differ by one. So the chip shows the understudy
the tick counter and the synchronised inputs of the cycle before. In cycle *t* + 1 it then has in front of it exactly
what the lead copy had in cycle *t*, and it commits the same instruction with the same result. By induction its whole
state is the lead copy's of one tick ago. Nothing has to be compared to keep the two in step, and there is no
resynchronisation that can be late.

Their pin values are one tick apart as well. One more register on the lead copy's side removes the difference:

```mermaid
flowchart LR
    T[tick, inputs] --> L[lead copy]
    T --> D[one tick] --> U[understudy]
    L --> R[one tick] --> M{driver}
    U --> M --> P[pins]
```

![The pair's pin levels tick by tick, around a stop of the lead copy](img/understudy-ticks.svg)

Both inputs of the multiplexer carry the same level and the same output enable in every cycle, so moving its select
changes nothing on the pin. The price is that a pair's pins move one tick later than the program's would alone, 20 ns
at 50 MHz. The delay is the same for every edge and both drivers. A pair also takes two of the four contexts, and [the
estimate](15-POWER.md) for a UART at 25 MHz rises from 1.58 to 2.11 mW.

Three things exist only once, and each needs a rule:

- **The tape.** Both copies execute every store, and only the driver's is written. A lead copy that ends loses none,
  since the understudy makes the same store a tick later. If it ends in the tick after its own store, the same word goes
  to the same address twice, which nothing can tell from once. In the other direction one tick is open. When the
  understudy drives, after a swap or a restart of the lead copy, that copy's store has already passed without effect,
  and a stop of the understudy on the tick of its own loses that store. A program that cannot afford this makes the
  store twice.
- **The mailboxes.** The host addresses the pair as the lead copy. A word it pushes reaches that copy's mailbox and, a
  cycle later, the understudy's. A pop takes a word from both in the same way and returns the driver's. The IRQ the
  host sees is the driver's too, and clearing it clears both.
- **The line unit.** It belongs to the pair and works on the understudy's tick. What the lead copy asks of it waits one
  tick in a register, so both copies ask the same thing at the same edge and the unit takes the request of whichever
  drives. A packet being sent or received when one copy ends goes on, and so does a CRC.

The capture unit and the bus monitor have no such rule. The host library refuses an understudy for a program that uses
them.

## Two ways to change the driver

**The driver ends.** A context stop (`CTX_STOP`) or a fault makes the other copy the driver at that clock edge. This
is what protects a transfer when one copy crashes, and it needs nothing from the host.

**A swap.** `CTX_SWAP` changes the driver while both copies go on running. It is for a copy that runs a new build of
the program, which makes its stores at other ticks than the old one. If the driver changed at an arbitrary tick, a
store near it could be written by both or by neither. The swap therefore waits for a window of 2ⁿ⁺⁴ ticks, *n* from 0
to 15, in which neither copy completed an instruction that acts outside its own context, and changes the driver at the
end of it. Reading the pins or the mailbox status, computing and waiting do not count as acting. An event, a `PUSH`, a
tape load or store and a request to the line unit do, and a `WAITP` or a `POP` does when it ends. With a window longer
than the longest pause inside a transfer, every store of a transfer comes from one build.

The windows start at fixed multiples of their length, so one in which the pair still acted does not count and the swap
comes at the end of the next: at most two windows after the pair last acted. A program that acts in every window is
never swapped, and the host can take the request back.

## Using it

A program can have an understudy if it occupies one context and one page and leaves the capture unit and the bus
monitor alone, which holds for 86 of the 107 library programs. Its certificate carries over: `escert` gives both
copies the bound of the program alone.

```python
from escasm import assemble_file
from eschost import Host
from eschost.live import with_understudy, plan_update

host = Host(xfer)                            # xfer(bytes) -> bytes performs one SPI frame
old = with_understudy(assemble_file("firmware/i2c_eeprom.asm"), page=1)   # the second copy in a page of its own
host.load(old)
host.start()
```

`Host` is the [host library](12-HOST-PROTOCOL.md), and a page is one of the program store's four blocks of 256 words.
From here a crash of either copy is covered. For that alone both could run from one page (`escasm.understudy(image)`).
The second page is for replacing the program while its device stays on the bus, since the new build is written over
the idle copy's words only:

```python
new  = with_understudy(assemble_file("mine/i2c_eeprom_v2.asm"), page=1)
idle = 1 - host.pair_state(0)["driver"]
runs = plan_update(old, new, idle)               # checked, and only the idle copy's page is written
while True:
    host.reload(idle, runs, paged=True)          # the driver goes on; the idle copy starts with the new build
    follow()                                     # wait for a few complete transactions
    host.pair_watch(0)                           # clear the difference flag
    follow()
    if not host.pair_state(0)["differ"]:         # for a build that should behave the same
        break
    runs = []                                    # it started a tick or two beside the other: start it again
host.pair_swap(0, quiet=1024, driver=1 - idle)   # longer than any pause inside a transfer, and only in step
```

The same can be tried without a chip: `python -m esciss PROGRAM.asm --ticks 3000 --understudy --stop 0:300` stops one
copy on the simulator, as in [step 9 of the tutorial](30-TUTORIAL.md#9-stop-it-halfway).

`python scripts/replay.py adb` plays a [recording](../scripts/replay/adb.json) of such a stop. [`adb`](../firmware/adb.asm),
a keyboard from [held-out round 3](../heldout/round3/RESULTS.md), is stopped while it tells the computer that a key has
gone down. Alone it breaks off there, and the computer's next request gets no answer either, so it hears neither of the
key going down nor of its coming up. As a pair the program answers both.

`pair_swap` returns when the other copy drives, and takes the swap back if the pair never pauses for that long. It
rounds `quiet` up to a power of two, from 16 to 524,288 ticks. With `driver` it asks for the swap only if its last look
at the pair shows that copy driving, both live, no difference and no other swap waiting, and raises `NotInStep`
otherwise. The chip does not repeat this check. A copy that goes out of step after that look still gets the pins, so
read the flag once more after the swap.

The chip sets `differ` when the two copies ask for different pin levels or output enables, or ask different things of
the line unit. A rebuild of the same behaviour leaves it clear. For a build that is meant to change an edge the flag
is expected, and the check is the host's own.

The new build finds the tape as the old one left it, so it must be able to read the old layout. Once the other copy
has been reloaded too, swapping back gives the pins to the lead copy again. Whether the two are then in step to the
tick is the next section's subject.

## Finding and repairing a fault in use

The second copy need not be the same program. A suspect one can run there in silence, on the live bus, while a good one
drives. [`scripts/repair.py`](../scripts/repair.py) does this with a real fault. `i2c_eeprom` as released in version
3.4.2 loses a clock when a pin it does not use changes a few ticks before SCL falls, [as an ESP32 found
out](../fpga/esp32/README.md#a-fault-it-found). One such change is enough: of 99 moments tried just before the clock's
falls (`--moments`), 47 broke the program alone and 39 the pair that it drove. The corrected program works at all of
them.

`python scripts/replay.py i2c_eeprom` shows one such change in a few seconds, from a
[recording](../scripts/replay/i2c_eeprom.json) of every pin on every tick. The 3.4.2 program does not acknowledge the
last byte of a write, and the read after it brings back `80` in place of `AD`. With the corrected program driving and
the old one beside it, all four transactions are right. Two more runs stop the driving copy at the same tick, as a pair
and alone. The recorded inputs go to the simulated chip, whose pins have to match the recording on every tick, and a
recording with one bit, edge or program changed is refused.

An I²C controller writes, reads back and reads on, 60 µs apart, two loose wires move, and the host goes through four
steps:

1. **Watch.** The corrected copy drives and the faulty one follows. The difference flag is set, and every transfer is
   right.
2. **Trap.** The host writes the faulty program into the silent copy again, now with a `HALT` where it would lose a
   clock. When the copy has stopped there, the host reads its registers: SCL high in the first look at the pins, low in
   the second.
3. **Replace.** The corrected program goes into the same page and joins the traffic. If it settles a few ticks beside
   the other copy the flag says so, and it is started again; that took 1 to 6 starts.
4. **Hand over.** `pair_swap` gives it the pins between two transfers.

| The same transfers and loose wires | Transfers | Wrong |
| --- | ---: | ---: |
| the 3.4.2 program alone, 4 ms | 4 | 4 |
| the 3.4.2 program driving a pair | 4 | 4 |
| the corrected program alone | 24 | 0 |
| the repair, 15 ms | 90 | 0 |

The longest time from the end of one transfer to the end of the next was 206.6 µs, the same as without a repair. These
are seed 1's figures. Eight seeds gave no wrong transfer on the simulator, and five gave none on the chip's Verilog
with the same host code on its SPI pins ([`test_repair.py`](../test/test_repair.py)).

`python scripts/replay.py repair` replays a short one of 48 transfers from a [recording](../scripts/replay/repair.json),
after the same traffic with the 3.4.2 program alone, whose fourth transfer fails. The recording has every frame that the
host sent. The simulated chip gets them again at the same ticks, each answer has to be the recorded one, and the page
that the host wrote has to hold first the trap and then `i2c_eeprom`, word for word.

On the FPGA an ESP32 is the controller at 400 kHz, and a Pico moves the two pins without a pause. Six runs on 31
December 2026 made 128,258 transfers through all four steps without an error, 16,045 of them reads without an address.
The same traffic broke 329 of 15,269 transfers with the 3.4.2 program alone and 324 of 15,020 with it driving a pair,
and none of 53,276 with the corrected program alone. The longest wait the ESP32 saw between two transfers, 964 µs, was
962 µs before anything moved ([the record](../fpga/results/2026-12-31-repair/RUNLOG.md)).

**What a new copy does not know.** Its registers start empty. The memory's address counter, which a read without an
address relies on, is in a register, so it is 0 until a transfer with an address sets it. The script also hands over
before that, as a control: the difference flag was set, and all of the next 6 transfers were wrong. So clear the flag
only after a transfer that sets everything the program keeps in registers, and do not swap while it is set.

A suspect copy that is already driving is another matter: it can spoil a transfer before anyone knows.

## When the host is lost halfway

The host can crash or be unplugged in the middle of an update. The copy that drives needs nothing from it, so the
device goes on. The next host has to find out where things stand:

```python
host.clear_err()
host.ctx_swap(0, 0, True)                        # take back a swap that may still be waiting
idle = 1 - host.pair_state(0)["driver"]          # either copy: the swap may have gone through
runs = plan_restore(new, idle)                   # from eschost.live: the whole page, checked as plan_update is
```

and from there it goes on as [above](#using-it), from `reload` to `pair_swap`. A list of changed words will not do
here. It is right only for a page that holds what the host believes, and after half an update the page holds neither
program. `plan_restore` therefore gives all 256 words, zeros included.

[`scripts/interrupted.py`](../scripts/interrupted.py) cuts step 3 of the repair and its swap off at every frame of the
host, and in the frames that write the program at every word, with half of the next word sent. Then the next host does
the above, and at the end the copy it wrote is stopped, so that the other takes over once more.

| | Places cut | Finished by the next host | Transfers | Wrong |
| --- | ---: | ---: | ---: | ---: |
| Simulator | 206 | 206 | 9,031 | 0 |
| [FPGA with the ESP32](../fpga/results/2027-01-01-four-pages/RUNLOG.md), three passes | 201 each | all | 297,365 | 0 |

Both install the same 171 words; the host of the simulation sends a few more frames. The longest wait between two
transfers was the same as in an update that nobody cut.

The script also stops the driver of a pair at a random moment, 48 times, and rewrites the page of the stopped copy.
That copy was in step again 3.7 to 9.7 ms after the stop, with two times three transfers of watching included, and
none of 1,589 transfers was wrong. Until then there is no second copy, and a crash of the one left ends the service.

These are the host's to get right, because the chip cannot know them:

- **The image.** It has to be the one the chip runs in its other contexts, with the same configuration. The planners
  compare two images and never see the chip's own configuration.
- **The clock.** A certificate holds for the clock the image was assembled for.
- **The link.** A frame has no checksum. A host that restarts is covered here, a wire that changes bits is not.
- **The tape.** The new program must be able to read what the old one left there.

## When a copy joins alone

Two copies started by one `CTX_START` are in step from the first tick. A copy started beside one that is already
running reads the same bus and usually falls in with it at the next transaction, but it can settle up to one
instruction slot, four ticks, away. An edge timed from a polled input can then move by those few ticks at a takeover,
which is the uncertainty polling has anyway. The new copy's registers and mailboxes start empty, so a word still
waiting in the running copy's mailbox never reaches it: restart a copy while the host has nothing queued. A store is
less forgiving: the two copies make it at different ticks, and a hard stop that falls between them loses it or makes
it twice.

Whether that matters depends on the program. `can_tx` computes a frame's CRC and stuff bits on the tape before it
sends them, so one lost store spoils the frame. In simulation ([`joined.py`](../test/pairs/joined.py)) 26 of 960 hard
stops did so after a copy had joined alone, and none of 480 did when both had been started together, after which the
lead copy drives. `can_tx_lu`, which leaves that work to the line unit, does not have the problem. So for a program
that keeps working state on the tape:

- replace it with a swap, which waits until no store is under way;
- after a crash, start both copies together at the next pause between transfers.

## A store at the takeover

While the lead copy drives, a hard stop loses nothing. While the understudy drives there is one tick at which it can:
the lead copy has made the store a tick earlier, without effect, and if the understudy ends on the tick of its own, the
store is not made ([§9.1](11-SEMANTICS.md#91-understudy)).

[`scripts/takeovers.py`](../scripts/takeovers.py) looks for every such tick. It runs 76 library programs as pairs, all
that can be one and have a test case of their own, against the bus models of the tests. At every tick of the case the
driving copy is stopped, and the run goes on until nothing distinguishes it from the run without the stop: the pins,
the tape, and the registers, queue and mailboxes of the copy that is left.

| Stopped | At | Not as without the stop |
| --- | ---: | --- |
| The lead copy, driving | 9,699,972 ticks | none |
| The understudy, driving | 9,699,972 ticks | 2,345, in 38 programs |

Each of the 2,345 begins with a store that was not made and with nothing else: the understudy's `STT` was due on the
tick of the stop, and after that tick the two runs differ in that one word. What differs later comes from it, as when
the copy that is left reads the word back. Played to the end with the peer free to react, 1,513 spoil their case, 124
change the pins without spoiling it, and 708 leave the pins as they were. [`seen.json`](../scripts/takeovers/seen.json)
has the tick, the word and the outcome of each, and `python scripts/takeovers.py --again` checks the first differences
in a minute.

Another 608 stops at random ticks were played to the end, and all were as without the stop. Without an understudy 297 of
304 broke the case. Around a wrap of the 32-bit tick counter, 600 ticks for each program and direction, 23 more stops of
the understudy showed, all of the same kind. The understudy drove from the first tick in these runs. A swap leads to the
same state in 75 of the programs; the other, `i2s_tx`, never pauses for the 16 ticks that a swap needs.

The simulator is deterministic, which is why a stop need not be followed once nothing differs. It shows these programs
in these cases, not every program for every input.

A program can close the gap where storing the same word again does no harm: it makes the store twice, more than four
ticks apart. Whichever store the stop falls on, the copy that is left makes the other. `i2c_eeprom` now does this for
each byte it receives, at the cost of one instruction, and none of 220,000 stops in its case shows.

On the FPGA the driving copy was stopped as often as the bench could, about 50 times a second, while an ESP32 wrote
and read the memory and two unused pins moved:

| 31 December 2026 and the night after | Hours | Stops | Transfers | Bytes lost | Other errors |
| --- | ---: | ---: | ---: | ---: | ---: |
| `i2c_eeprom` of version 4.0, one store for each byte | 0.75 | 133,690 | 6,406,691 | 11 | 0 |
| with the store made twice | 0.75 | 133,490 | 6,406,780 | 0 | 0 |
| made twice, with swaps too for half of the time and nothing but traffic for a quarter | 10.80 | 809,562 | 91,818,944 | 0 | 1 |

The one error of the night came in the quarter without stops: a byte that had been read right ten times arrived
wrong, with the value that the ESP32's own buffer had held there before. We suspect the ESP32, but the wires were not
recorded. An earlier run of 14 minutes ended with a read that was not acknowledged, whose cause we do not know. [The
record](../fpga/results/2026-12-31-endurance/RUNLOG.md) has all nine runs.

A lost byte is one that still had its old value, though the chip had acknowledged the new one. Storing twice does not
help a program that reads a word back and builds on it, as `can_tx` does. That needs a swap or a fresh start of both
copies, as above.

## Which copy may end

`python -m eschost.takeover PROGRAM.asm`, from `sw`, says for one image what the [proofs](#proof) cover. It looks at the
assembled words, never at the name of the program, and gives one of three answers each for the lead copy and for the
understudy:

- **Proved.** The image meets the proofs' conditions, and either it makes no store or each store has a twin: the same
  store of the same registers on every path, with no wait, no other use of the tape and no change of those registers
  between the two. An end takes at most one of the two. Nobody else may use the word, neither another context nor the
  pair's own line unit: between the two stores they would find the old one, or put in another that the lost store
  should have replaced.
- **Hazard.** An end on the tick of a store takes it. The report names the instruction.
- **Unknown.** No proof covers the image, as with two different programs, with the capture unit or the bus monitor, or
  with a store whose twin does not help because somebody else uses the word.

The pins and the tape are answered apart, because a word that nobody reads cannot show on a pin. The other contexts'
pins and words for the host count too. Their `LDT` and `STT` addresses are followed through the registers, and one that
is received, loaded or read is taken as any address.

The end of the lead copy takes no store, so other contexts may share its words. The tape has one port, and no
instruction or line unit of another context has it in the lead copy's tick or in the next, the understudy's. A store
that is made a tick later, or in both, is the same to them. The capture unit writes in whatever ticks are free, and the
end of a copy changes which, so beside one a pair that uses the tape is `unknown`.

We tried the answers on random programs, a pair beside one or two other contexts or another pair, all on the same three
words, with each copy stopped at every tick of the part that matters. In 1,000 images nothing that was called proved
showed at any stop, and the stops that did show were all in images that were not
([`test_takeover_report.py`](../sw/tests/test_takeover_report.py)). On the chip's Verilog, in lockstep with the
simulator, 172 stops of the lead copy beside two such contexts did not show either. Of 172 stops of the understudy 6
did, each on the tick of a store.

`--json` prints the same with the hash of the image. Timing is `escert`'s question, and a program it does not certify
can end in both copies at once.

```text
$ python -m eschost.takeover ../firmware/spi_tx.asm --require either
pair 0, contexts 0 and 1: timing CHECKED, on the line unit
  the lead copy ends, pins and host words          proved
  the lead copy ends, tape                         proved
  the understudy ends, pins and host words         hazard
      the store at pc 14 is not made if the understudy drives and ends on its tick
      and the program reads the tape (GETL, LINE, SEND)
```

With `--require` the command fails unless the named end is proved, and `load_protected` in the same module refuses an
image before the first word goes to the chip. Given the folder `firmware` it prints a table, which has the replay player
too. Of the 86 library programs that can have an understudy the end of the lead copy is proved for all. The end of the
understudy is proved for 42, for 2 more on the pins alone, and 42 make a store that it can take. All 2,345 stops of the
sweep above fall on a store that the report names, and on none of a program it calls proved.

A copy that was started alone is `unknown` for every program.

## Done exactly once

A store that is lost or made twice matters most where each command may count only once.
[`scripts/once.py`](../scripts/once.py) tries it with a small device of its own, [a counter behind a
UART](../test/pairs/tally.asm) that takes numbered commands. A peer sends them, misses one answer on purpose and repeats
that command under its number. The script counts apart what the peer sent, the answers it took, and each change of the
value on the tape with the command it was made for. The value at the end proves little: a device made to count the
repeated command again and to leave out a later one ends with the right value, and the script fails it.

| In the simulator | | Commands lost or done twice |
| --- | --- | ---: |
| The driving copy stopped at every tick of a session | 20,988 stops of each copy, no difference on the pins or the tape | 0 |
| Another build written into the silent copy and swapped in, and then the driver stopped | 16 sessions, 139 commands | 0 |
| To compare, one copy alone, stopped and started again by the host | 568 stops, and after 521 the peer had to repeat a request | 0 |

`python scripts/once.py --stop 2000` shows one of these stops in a few seconds, inside the answer to command 1. One copy
alone has done the command by then, and the peer asks twelve times and never hears of it. A pair stopped on the same
tick answers, and the rest of the session follows.

So the number makes a repeated command safe, and the understudy makes the repetition unnecessary. The device keeps the
value and the number in one word of the tape and stores it twice. With one store, a stop on its tick loses the command
although the answer says that it was done ([`test_once.py`](../sw/tests/test_once.py)). On the chip's Verilog, in
lockstep with the simulator, twelve of these stops gave the same.

On [the FPGA](../fpga/results/2027-01-01-numbered-commands/RUNLOG.md) an ESP32 was the peer. It sent 50,800 commands in
400 sessions and asked 10,267 times again on purpose, while the driving copy was stopped 8,097 times and started again
beside the other one. Every command was done once and every request answered. One copy alone, stopped in the same way,
left 815 of 10,060 requests without an answer. The program that does a repeated command again was caught in each of its
sessions.

## Proof

Four properties are proved for every program that uses neither the capture unit nor the bus monitor, with the line unit
included.

- **Until one copy ends, the understudy is the lead copy of one tick ago**, register by register, and the pins show the
  same levels whichever drives, with a swap allowed at any edge ([`esc_under.sby`](../formal/esc_under.sby),
  k-induction).
- **When the lead copy ends, the understudy cannot tell.** Two copies of the chip that differ in everything done to the
  lead copy, its program words, stops, restarts and faults, give the understudy the same state, commits and pin values
  ([`esc_under_ni.sby`](../formal/esc_under_ni.sby), k-induction).
- **When the understudy ends, the lead copy cannot tell either**, in the same sense, as long as it loads the same words
  from the tape ([`esc_under_rev.sby`](../formal/esc_under_rev.sby), k-induction).
- **Every store of the pair is written, but for one case**: the understudy drives and ends on the tick of its own store
  (`un_once`, `un_lost` and `un_uend` in `esc_under.sby`, k-induction). The case is real. The solver finds a run from
  reset to it, and the task that looks for it has to fail.

The first two say that the pins after the end of the lead copy are the pins of the run in which it did not end. The
first, third and fourth say the same about the end of the understudy for a program without a store, and for any other
until it loads a word whose store was lost.

All assume that the copies hold the same program words, entry point and configuration, that no other context uses the
line unit when the pair does, and that nothing writes a tape word between the lead copy's load of it and the
understudy's one tick later, when the port is the pair's. For a pair on the line unit they also assume that the copy
that drives asks of the unit what the other asks. They are about one end of one copy, of two that were started
together. A copy that was restarted alone is outside them.

Separate properties cover who drives after each combination of stops, faults, restarts and swaps, the window rule, and
the store rule after both copies restart. A fault in the last was found by reading the specification: every proof and
lockstep run had agreed with a rule under which a pair restarted together could lose one store
([D-95](06-DECISIONS.md#the-understudy)).

## Measurements

On the FPGA bench, 27 to 29 December 2026 and 1 January 2027.

| Test | Takeovers | Result |
| --- | ---: | --- |
| A program that makes its own edges, two pins recorded on 262,144 consecutive ticks | 2,000 stops, 2,000 crashes, 2,000 swaps | every recording's checksums equal the undisturbed run's |
| The same with packets from the line unit | 2,000 of each | the same |
| UART at 115,200 baud for ten minutes, each byte computed from the tick, the lost copy restarted after each | 2,979 stops, 2,926 swaps | 3,662,605 bytes, none wrong, missing or repeated |
| Low-speed USB keyboard on a laptop | 483 stops and 465 swaps, two before every key report | seven runs of seven typed exactly |
| Full-speed USB keyboard on the laptop, 12 Mbit/s | 786 stops and 250 swaps: one between two key reports, one stop with a report still to be sent | seven runs of seven typed exactly |
| Low-speed USB keyboard and an I²C display in one image, a pair each | 67 stops of each pair, one of each at every character; the display's all inside a transfer | every key and all 67 pictures right |
| `spi_flash` erasing, writing and reading 32 KB of a W25Q32 | 264 stops, one in each command, 254 of them inside a transfer | no byte wrong at the ESP32 that reads it back |
| `i2c_burst` writing 4 KB to a 24C256 EEPROM | 128 stops, one for each transfer, 97 of them inside it | no byte wrong at the ESP32 that reads it back |
| `i2c_ctrl` reading 256 bytes of it, each by a random read | 256 stops, one for each read, 195 of them inside a transfer | every byte right |
| 10BASE-T frames of 900 bytes to the laptop | 100 stops, one while each frame is on the wire | 100 of 100 frames arrived; the 40 that were captured had every byte |
| ARP, ping and UDP echo replies over 10BASE-T | 149 stops, one inside each reply | 149 of 149 replies arrived |
| Four [web pages](../fpga/tangprimer25k/README.md#a-web-page) to Chrome over 10BASE-T, 48 frames of 448 bytes and 32 short ones | 80 stops, one inside each frame | all 80 captured, every byte as sent; no part of a page sent twice |
| ESP32 reading and writing `i2c_eeprom` at 400 kHz | 643 stops, 432 of them inside a byte, and 357 swaps | 43,064 transfers without an error |
| The same at 100 kHz | 202 stops, 98 swaps | 8,020 transfers without an error |
| A program rebuilt and swapped in under the ESP32's traffic | 500 updates | 95,112 transfers without an error |
| ESP32 receiving CAN at 250, 500 and 1,000 kbit/s | 2,946 stops, 2,273 of them inside a frame | 3,000 of 3,000 frames right |
| `can_tx_lu` on a bus that the ESP32 fills with its own frames, 500 and 1,000 kbit/s | 4,000 stops, one for each frame | 4,000 of 4,000 frames right at the ESP32 and at a third node |
| The six programs of [held-out round 3](../heldout/round3/RESULTS.md#on-the-fpga), each in the exchange of its brief with a Pico at the other end | 120 stops, 20 for each program, all inside the exchange | 120 of 120 runs right |

To compare, the benches also stopped programs with the understudy switched off on purpose:

| Test, without an understudy | What the stops did |
| --- | --- |
| Recorded pins | all 40 showed in the recording |
| ESP32's I²C bus | 38 of 40 broke a transfer |
| CAN | 52 of 52 cut their frame off |
| Ethernet | 54 of 54 cut their frame off, 24 of them in a web page |
| W25Q32 flash | 16 of 16 broke their page |
| 24C256 EEPROM | 16 of 16 broke their page |
| Held-out round 3 | 24 of 24 broke the exchange |
| USB keyboard and I²C display | the typing and the picture ended at the stop |

The update test had two builds, one of which answers a tick later. At every second update the idle copy got the build
that was not running, and in between one drawn at random. So 376 of the 500 updates ran two different builds side by
side, and the difference flag marked all 376.

The recordings take one sample a tick, so a glitch shorter than that would not show in them. On USB the place of a stop
within a packet was not recorded. The [ESP32 bench](../fpga/esp32/README.md) and the [Pico and laptop
bench](../fpga/tangprimer25k/README.md#takeovers) describe the tests.

## Two programs

Two copies of a program share its mistakes. The understudy can run another program for the same protocol instead, from
its own page, and `differ` then compares the two:

```python
a = assemble_file("firmware/pairs/uart_slots_a.asm")
b = assemble_file("firmware/pairs/uart_slots_b.asm")
host.load(with_understudy(a, 1, b))
```

Both have to ask for the same pins on the same tick, whatever their instructions. For a UART transmitter a set of
[slot rules](../firmware/pairs/uart-slots.md) settles that. A slot of 4,096 ticks, or 8,192 above 45 MHz, begins at
every multiple of its length, and a byte goes out at a fixed tick of a slot. Whether there is a byte to send is decided
once a slot, at a tick that the rules name. If each program looked when it got round to it, a word that arrived between
the two looks would go out from one and not from the other, and neither would be wrong. That correct versions can
decide differently is [a known difficulty](https://doi.org/10.1109/32.41339) of comparing them. A slot follows from the
tick alone, so a program that is restarted alone is in step again from its first slot.

[Program A](../firmware/pairs/uart_slots_a.asm) is `escgen`'s transmitter with a new start. An independent AI session
drafted [program B](../firmware/pairs/uart_slots_b.asm) from the rules and the chip's documentation, under the
authors' supervision and review. It had seen neither program A nor any other UART program of ours. `escert` certifies
both at every 100 kHz from 10 to 50 MHz.

In their first run together the two disagreed from the first byte. The rules had said "tick" without saying whether they
meant an event's deadline or the pin's move one tick later, and each program had taken it its own way. Program A also
began its slots 3 ticks late. It had passed every test beside a copy of itself, which was late too. We corrected the
rules and program A. [The record](../fpga/results/2026-12-29-two-programs/RUNLOG.md) keeps both as they were.

As a pair, each program was the lead copy half of the time:

| Test | RTL of the whole chip, 25, 40 and 50 MHz | FPGA, 25 MHz |
| --- | --- | --- |
| Random words | 96,000 sent and received | 100,000 sent and received |
| One of the two stopped at a random tick and started again alone | 7,006 stops in 48,000 words, none lost | 3,490 stops in 40,002 words, none lost |
| Program A with a bug that makes it crash on some bytes | 3,415 crashes in 28,800 words, none lost | 5,731 crashes in 40,000 words, none lost |
| To compare, the same bug with program B switched off on purpose | 1,677 crashes, 4,386 of 14,400 words lost | 707 crashes, 707 of 5,000 words lost |

In the first two the flag stayed clear, but for the two slots after a start, which do not count. On the RTL every edge
fell on the tick that the rules give it. So did every edge in 1,800 recordings of the FPGA's pin, each of 524,288
consecutive ticks and 1,200 of them with a stop or a swap.

For the flag itself we changed one bit of one word of either program, every bit of every word, 3,520 changes in all.
On the RTL 1,249 of them reach the pin, and the flag went up for each, whichever program had the change. It stayed
clear for the 571 that change nothing in that traffic. The other 1,700 crash, and the other program goes on. The
pair's pin was never wrong with the flag clear. On the FPGA, with the changed program driving, the Pico recorded the
pin for each change. The flag was up for 998 of them, among them all 778 with a wrong pin in the recording. For the
other 2,522 it was clear and the pin right. `python test/pairs/run.py` repeats the runs on the RTL.

### Every page changed

[`scripts/four_pages.py`](../scripts/four_pages.py) runs two such pairs, each sending a stream of its own, with
program A in all four pages. It replaces A with B one copy at a time, always the one that does not drive, and gives it
the pins before it touches the other: by context `AAAA`, `ABAA`, `BBAA`, `BBAB`, `BBBB`. A receiver for each stream
checks every byte. Because no word may arrive in the two slots after a start, each restart needs a pause in its own
stream, so a second run makes the same pauses and changes nothing.

| | Bytes sent and received right | Longest time from one start bit to the next | Longer than a slot |
| --- | ---: | ---: | ---: |
| Simulator, the update | 292 | 491.5 µs, 3 slots | 4 times |
| Simulator, the same pauses | 284 | 491.5 µs, 3 slots | 4 times |
| RTL, the update | 289 | 655.4 µs, 4 slots | 10 times |
| RTL, the same pauses | 288 | 655.4 µs, 4 slots | 4 times |

On the RTL ([`test_four_pages.py`](../test/test_four_pages.py)) the host is on the SPI pins at 2 MHz and the pages are
read back at the end. The extra six there are slots that stayed empty because the host was writing the new program over
the same SPI port. What must not go through is tried on both. A program that can miss a deadline is refused by the
planner. One that keeps every deadline but sends each edge a tick late sets `differ`, so it is not given the pins. A
swap asked for while the pair is never quiet is taken back. Program A drove on through all three.

On [the FPGA](../fpga/results/2027-01-01-four-pages/RUNLOG.md) two UARTs of an ESP32 received the streams on 1 January
2027, while a Pico changed all four pages to B and back again, a thousand times over:

| FPGA, 25 MHz | Bytes sent and received right | Longest time from one byte to the next, of those up to 20 ms |
| --- | ---: | ---: |
| 4,004 pages changed | 307,596 | 1.97 ms, 12 slots |
| The same pauses | 473,259 | 1.48 ms, 9 slots |
| No pause and no change | 456,415 | 1.31 ms, once |

At the end all four pages read back as program B, word for word. MicroPython on the Pico is slower than the host of the
RTL test and feeds the streams over the port through which it writes, so an update sent two thirds of the bytes. The
ESP32 counts a time of more than 20 ms apart and does not keep its length. There were 60, 45 of them in the update, when
the Pico itself stood still.

What two programs do not give:

- The flag says that the two differ and not which one is wrong. A driver that is wrong and does not crash keeps the
  pins until the host acts.
- A driver that is already late when it crashes has been late on the wire. In the RTL runs the start bit of such a
  byte fell up to 36 ticks late, at the takeover, and its other edges on their ticks.
- Two independently written programs can share a mistake, and the flag then stays clear. Running separate versions
  side by side is [N-version programming](https://doi.org/10.1109/TSE.1985.231893). In [an experiment with 27
  versions](https://doi.org/10.1109/TSE.1986.6312924) of one program, more of them failed on the same inputs than
  independent faults would explain, and [the same with coding agents](https://arxiv.org/abs/2606.20158) as the authors
  gave the same result.
- The [proofs](#proof) are about two copies of one program. That a takeover between two programs does not show on the
  pins is tested, as above.

## Limits

- A pair takes two of the four contexts, or all four if the program also uses its partner's slots, as `i2c_eeprom`
  does. The host library builds pairs from one-page programs only.
- Two copies share the program's mistakes, and [two programs](#two-programs) can share one. Both run from one clock,
  and nothing here covers a clock that fails.
- A refused line-unit configuration faults both copies, because the unit is shared.
- Both copies must load the same words. Two that were started together load on consecutive ticks, and no other context
  can write between those. A copy that joined alone can be up to four ticks away, and then a word that another context
  writes may reach only one of them.
- A fault that changes a copy's state without stopping it sets `differ` only once it reaches a pin or a request to the
  line unit. Stores and mailbox words are not compared. The flag also cannot say which copy is right.
