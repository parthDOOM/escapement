# The understudy

A context stop, a reload or a fault empties the event queue and releases the pins. An edge that was admitted, and
would have been on time, is lost with its program, and the device at the other end sees half a byte. An **understudy**
is a second context that holds the same edges and drives the pins from the clock edge on which the first one ends. Its
normative rules are [§9.1 of the semantics](11-SEMANTICS.md#91-understudy).

## How two contexts stay in step

Contexts 0 and 1 can form a pair, and so can 2 and 3. The even one is the **lead** and the odd one its understudy, and
both run the same program.

The barrel gives context *k* + 1 its instruction slots one tick after context *k*. If the understudy read the same
counter and the same inputs as the lead, that tick would be enough to pull the two apart: a poll could see an edge the
other missed, and every deadline taken from `RDTIME` would differ by one. So the chip shows the understudy the tick
counter and the synchronised inputs of the cycle before. In cycle *t* + 1 it then has in front of it exactly what the
lead had in cycle *t*, and it commits the same instruction with the same result. By induction its whole state is the
lead's of one tick ago. The two never exchange anything, so there is no comparison that can be wrong and no
resynchronisation that can be late.

Their pin values are one tick apart as well. One more register on the lead's side removes the difference:

```mermaid
flowchart LR
    T[tick, inputs] --> L[lead]
    T --> D[one tick] --> U[understudy]
    L --> R[one tick] --> M{driver}
    U --> M --> P[pins]
```

Both inputs of the multiplexer carry the same level and the same output enable in every cycle, so moving its select
changes nothing on the pin. The price is that a pair's pins move one tick later than the program's would alone, 20 ns
at 50 MHz. The delay is the same for every edge and both drivers.

Three things exist only once, and each needs a rule:

- **The tape.** Both copies execute every store, and only the driver's is written. While the two are in step the tape
  gets every store exactly once, and a lead that ends loses none, since the understudy makes the same store a tick
  later. In the other direction one tick is open. When the understudy drives, after a swap or a restart of the lead,
  the lead's store has already passed without effect, and a stop of the understudy in the tick between the two loses
  that store. A program that cannot afford this makes the store twice.
- **The mailboxes.** The host addresses the pair as the lead. A word it pushes reaches the lead's mailbox and, a cycle
  later, the understudy's. A pop takes a word from both in the same way and returns the driver's. The IRQ the host
  sees is the driver's too, and clearing it clears both.
- **The line unit.** It belongs to the pair and works on the understudy's tick. What the lead asks of it waits one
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

From here a crash of either copy is covered. For that alone both could run from one page (`escasm.understudy(image)`).
The second page is for replacing the program while its device stays on the bus, since the new build is written over
the idle copy's words only:

```python
new  = with_understudy(assemble_file("mine/i2c_eeprom_v2.asm"), page=1)
idle = 1 - host.pair_state(0)["driver"]
host.reload(idle, plan_update(old, new, idle), paged=True)   # the driver goes on; the idle copy gets the new build
# ... let it follow a few complete transactions ...
host.pair_watch(0)                                           # clear the difference flag, then more traffic
assert not host.pair_state(0)["differ"]                      # for a build that should behave the same
host.pair_swap(0, quiet=1024)                                # longer than any pause inside a transfer
```

`pair_swap` returns when the other copy drives, and takes the swap back if the pair never pauses for that long. It
rounds `quiet` up to a power of two, from 16 to 524,288 ticks.

The chip sets `differ` when the two copies ask for different pin levels or output enables, or ask different things of
the line unit. A rebuild of the same behaviour leaves it clear. For a build that is meant to change an edge the flag
is expected, and the check is the host's own.

The new build finds the tape as the old one left it, so it must be able to read the old layout. Once the other copy
has been reloaded too, swapping back gives the pins to the lead again. Whether the two are then in step to the tick is
the next section's subject.

## When a copy joins alone

Two copies started by one `CTX_START` are in step from the first tick. A copy started beside one that is already
running reads the same bus and usually falls in with it at the next transaction, but it can settle up to one
instruction slot, four ticks, away. An edge timed from a polled input can then move by those few ticks at a takeover,
which is the uncertainty polling has anyway. The new copy's registers and mailboxes start empty, so a word still
waiting in the running copy's mailbox never reaches it: restart a copy while the host has nothing queued. A store is
less forgiving: the two copies make it at different ticks, and a hard stop that falls between them loses it or makes
it twice.

Whether that matters depends on the program. `can_tx` computes a frame's CRC and stuff bits on the tape before it
sends them, so one lost store spoils the frame. In simulation 26 of 960 hard stops did so after a copy had joined
alone, and none of 480 did when both had been started together, after which the lead drives. `can_tx_lu`, which leaves
that work to the line unit, does not have the problem. So for a program that keeps working state on the tape:

- replace it with a swap, which waits until no store is under way;
- after a crash, start both copies together at the next pause between transfers.

## Proof

Two properties are proved for every program that uses neither the capture unit nor the bus monitor, with the line unit
included.

- **Until one copy ends, the understudy is the lead of one tick ago**, register by register, and the pins show the
  same levels whichever drives, with a swap allowed at any edge ([`esc_under.sby`](../formal/esc_under.sby),
  k-induction).
- **When the lead ends, the understudy cannot tell.** Two copies of the chip that differ in everything done to the
  lead, its program words, stops, restarts and faults, give the understudy the same state, commits and pin values
  ([`esc_under_ni.sby`](../formal/esc_under_ni.sby), k-induction).

Together they say that the pins after a takeover are the pins of the run in which it did not happen. Both assume that
the copies hold the same program words, entry point and configuration, that no other context uses the line unit when
the pair does, and that nothing writes a tape word between the lead's load of it and the understudy's one tick later.
For a pair on the line unit the second also assumes that the lead, as long as it drives, asks of the unit what the
understudy asks.

The second property is about the end of the lead. When the understudy drives and ends, the first holds up to that
edge. That the lead goes on undisturbed is tested and not proved: in lockstep, and on the bench, where the understudy
drove at 2,000 of the 4,000 stops on the shared CAN bus.

Separate properties cover who drives after each combination of stops, faults, restarts and swaps, the window rule, and
the store rule after both copies restart. A fault in the last was found by reading the specification: every proof and
lockstep run had agreed with a rule under which a pair restarted together could lose one store
([D-95](06-DECISIONS.md#the-understudy)).

## Measurements

On the FPGA bench, 27 to 29 December 2026.

| Test | Takeovers | Result |
| --- | ---: | --- |
| A program that makes its own edges, two pins recorded on 262,144 consecutive ticks | 2,000 stops, 2,000 crashes, 2,000 swaps | every recording's checksums equal the undisturbed run's |
| The same with packets from the line unit | 2,000 of each | the same |
| UART at 115,200 baud for ten minutes, each byte computed from the tick, the lost copy restarted after each | 2,979 stops, 2,926 swaps | 3,662,605 bytes, none wrong, missing or repeated |
| Low-speed USB keyboard on a laptop | 483 stops and 465 swaps, two before every key report | seven runs of seven typed exactly |
| Full-speed USB keyboard on the laptop, 12 Mbit/s | 786 stops and 250 swaps: one between two key reports, one stop with a report still to be sent | seven runs of seven typed exactly |
| Low-speed USB keyboard and an I²C display in one image, a pair each | 67 stops of each pair, one of each at every character; the display's all inside a transfer | every key and all 67 pictures right |
| `spi_flash` erasing, writing and reading 32 KB of a W25Q32 | 264 stops, one in each command, 254 of them inside a transfer | no byte wrong at the ESP32 that reads it back |
| 10BASE-T frames of 900 bytes to the laptop | 100 stops, one while each frame is on the wire | 100 of 100 frames arrived; the 40 that were captured had every byte |
| ARP, ping and UDP echo replies over 10BASE-T | 149 stops, one inside each reply | 149 of 149 replies arrived |
| Four [web pages](../fpga/tangprimer25k/README.md#a-web-page) to Chrome over 10BASE-T, 48 frames of 448 bytes and 32 short ones | 80 stops, one inside each frame | all 80 captured, every byte as sent; no part of a page sent twice |
| ESP32 reading and writing `i2c_eeprom` at 400 kHz | 643 stops, 432 of them inside a byte, and 357 swaps | 43,064 transfers without an error |
| The same at 100 kHz | 202 stops, 98 swaps | 8,020 transfers without an error |
| A program rebuilt and swapped in under the ESP32's traffic | 500 updates | 95,112 transfers without an error |
| ESP32 receiving CAN at 250, 500 and 1,000 kbit/s | 2,946 stops, 2,273 of them inside a frame | 3,000 of 3,000 frames right |
| `can_tx_lu` on a bus that the ESP32 fills with its own frames, 500 and 1,000 kbit/s | 4,000 stops, one for each frame | 4,000 of 4,000 frames right at the ESP32 and at a third node |

To compare, the benches also made such stops with the understudy switched off, where a stop has to do damage. The
recordings showed 40 of 40 stops. On the ESP32's I²C bus 38 of 40 stops broke a transfer, on CAN each of 52 cut its
frame off, and so did each of 54 on Ethernet, 24 of them in frames of a web page. Each of 16 on the flash broke its
page, and a stop of both the keyboard's and the display's copy ended the typing and the picture. The update test has two
builds, one of which answers a tick later. The idle copy got the other build at every second update and one drawn at random in between, so 376 of the 500 updates ran
two different builds side by side, and the difference flag marked all 376. The recordings take one sample a tick, so a
glitch shorter than that would not show in them. On USB the place of a stop within a packet was not recorded. The
[ESP32 bench](../fpga/esp32/README.md) describes the bus tests.

## Limits

- A pair takes two of the four contexts, or all four if the program also uses its partner's slots, as `i2c_eeprom`
  does. The host library builds pairs from one-page programs only.
- Both copies run the same program from the same clock. An understudy covers a copy that is stopped, faults or is
  replaced, not a mistake in the program or a clock that fails.
- A refused line-unit configuration faults both copies, because the unit is shared.
- Both copies must load the same words. If a context outside the pair writes a tape word between the lead's load and
  the understudy's, one tick later, the two go apart, and nothing in the chip prevents it.
- A fault that changes a copy's state without stopping it sets `differ` only once it reaches a pin or a request to the
  line unit. Stores and mailbox words are not compared. The flag also cannot say which copy is right.
