# One I²C transaction, tick by tick

The controller [`i2c_ctrl`](../../firmware/i2c_ctrl.asm) writes a byte to a register and reads one back while the
target stretches the clock as it likes. This page works out, for the assembled program at 50 MHz, when each edge and
each sample falls, how long a stretched clock is served, and the latest tick at which the transaction can end. The
simulator, the RTL and the routed netlist agree with it, and a real wire moves one of its limits.

| Question | Answer |
| --- | --- |
| How long may the target hold SCL low? | Up to 4,997 ticks after the controller lets go, 99.94 µs, it is always served. From 5,001 on, never |
| When is a bit read? | 40 to 48 ticks after SCL rises and 19 before it falls again |
| What if SCL never rises? | The controller raises an interrupt and lets go of both lines 18 ticks later |
| How long can the whole transaction take? | 241,542 ticks, 4.83 ms, if every clock is stretched to the limit |
| And on the bench? | A hold of 4,920 ticks was served, and one of 4,997 was not |

## The transaction

The host sends one word, `0x42405A03`: target `0x42`, register `0x40`, data `0x5A`, write it and then read. On the bus
that is START, `84 40 5A`, a repeated START, `85` and the target's answer, `A5` here, and STOP. The target
acknowledges its four bytes and the controller answers the fifth with a NACK. The host gets one word back, the status
bits and the byte: `0x00A5`.

SCL is `uio[2]` and SDA `uio[3]`, both open-drain. A tick is 20 ns. SCL stays low for 88 ticks and high for at least
30 after the controller has seen it rise, SDA moves 12 ticks after SCL falls, and a period is at least 125 ticks.
These are Fast-mode limits and those measured on a real display, whichever is longer ([the
bench](README.md#measured-controller-and-a-target-at-the-timing-limits)).

[`i2c_reference.json`](i2c_reference.json) names the recordings of 13 December 2026 in which this ran on the FPGA.
`replay_measured_i2c.py` rebuilds those programs with today's assembler, compares their hashes, and judges the four
recordings and the simulator by one rule. A recording with its last NACK turned into an ACK is refused.

## Local wait timing

Let *d* be the deadline of the event that releases SCL. The pin follows in cycle *d* + 1. The program then waits for
that tick (`WAITT`), adds 5,000 ticks to its timer (`ADDT`) and waits for SCL to be high (`WAITP`). Context 0 commits
in every fourth cycle, those whose number is 3 modulo 4, so the first look at SCL comes 8 ticks after the first such
cycle from *d* on. It sees the pin as it was two cycles before. The last look is at the first commit cycle from *d* +
5,000 on, and because `WAITP` checks the pin before the time, a match there still counts.

How long a hold that leaves depends on where *d* falls between commits. Holds are counted from the cycle in which the
controller's release shows on the pin:

| *d* mod 4 | Longest hold served | Shortest hold given up |
| ---: | ---: | ---: |
| 0 | 5,000 | 5,001 |
| 1 | 4,999 | 5,000 |
| 2 | 4,998 | 4,999 |
| 3 | 4,997 | 4,998 |

From the commit *c* that ends the wait, everything follows at fixed distances:

| Tick | SCL rose, reading a bit | Tick | SCL never rose |
| --- | --- | --- | --- |
| *c* + 8 | `RDTIME` takes the time | *c* + 9 | Interrupt `0xEE` shows |
| *c* + 38 | SDA is taken from the pin | *c* + 12 | `RDTIME` takes the time |
| *c* + 57 | SCL falls | *c* + 27 | Both lines are released |

SDA is therefore read right if it has settled when SCL rises and holds until 19 ticks before SCL falls. The release at
*c* + 27 is the controller's own. A target that still holds SCL keeps the wire low.

`i2c_bit_timing.py` compares these formulas with a tick-by-tick evaluation of 60,072 cases, every hold from 0 to past
the limit in every phase, and with the simulator. A glitch of one cycle on SDA in the first bit read changes `A5` into
`25` only in the cycle predicted. `i2c_timeout_boundary.py` measures the limit in the simulator, 17 holds and an
endless one for each of four arrival times of the command.

## Every wait in the program

The program waits for SCL in six places, and the argument above needs each to be reached in the same way: release,
`WAITT`, `ADDT 5000`, `WAITP`, with nothing else queued. `i2c_wait_sites.py` decodes the assembled words, follows both
sides of every branch and each call, and confirms that no other path leads in. A copy with a jump straight to a
`WAITP` is refused.

| Address | The clock of | Waits, write then read | Waits, read |
| ---: | --- | ---: | ---: |
| 35 | the repeated START | 1 | 1 |
| 60 | the STOP | 1 | 1 |
| 84 | a bit written | 32 | 24 |
| 97 | the target's acknowledgement | 4 | 3 |
| 120 | a bit read | 8 | 8 |
| 135 | the controller's NACK | 1 | 1 |

A read sends no data byte and only selects the register. When a wait gives up, all six branch to the same few
instructions.

## Transaction timing bounds

Each stretch of program between two waits starts by reading the clock, so a longer hold moves everything after it by
the same amount, in steps of 4 ticks, and changes no distance inside. The worst case is then the one in which every
hold ends at the last moment:

| | Clocks | Reply to the host by | STOP by | If a clock is held for ever: interrupt by | both lines released by |
| --- | ---: | ---: | ---: | ---: | ---: |
| Write, then read | 47 | 241,536 | 241,542 | 241,512 | 241,530 |
| Read | 38 | 195,332 | 195,338 | 195,308 | 195,326 |

Ticks count from the commit that takes the command. The controller must be idle at that point, with both lines high,
room for the reply, no second controller on the bus, and a target that lets go of SDA in the bits that are not its
own. At these limits the two transactions take 4.83 ms and 3.91 ms.

`i2c_transaction_bound.py` computes this from the decoded program for all 24 patterns of acknowledgements, which are
the only inputs that change its path, and compares every release, wait and reply with the simulator in six
transactions, 255 waits in all. A copy that does not read the clock before its first bit is refused.

## The data and the next command

The same decoding shows which level each bit has and who drives it, and that the reply is put together right. The
status bits come out oldest first and the byte most significant bit first, for every one of the 256 bytes on each of
the 24 patterns (6,144 cases, `i2c_transaction_data.py`). Two altered programs, one that answers the byte read with an
ACK and one that puts the status bits in the wrong place, are refused.

A second command that is already waiting is taken 2 ticks after the STOP, and its START comes 90 ticks after the STOP,
1.8 µs, where Fast mode asks for 1.3. Nothing of the first command remains, since the read register and the status are
cleared on the way. Four pairs of commands with different answers and different stretching show the same in the
simulator.

## The same cases on the RTL and the netlist

`i2c_witness_bundle.py` writes the assembled program, the host's commands, the target's holds and every change on the
wire into one file of eight cases, and replays it. Four are correct runs: a hold of 4,999 ticks, which is served at
this phase, one of 5,000, which is not, one without end, and two commands back to back. In the other four, one
instruction of the program is changed, and the first difference must be the right one:

| Change | First difference | Tick |
| --- | --- | ---: |
| The first bit is read a tick early | The sample comes at 10,730 and not 10,731 | 10,730 |
| No repeated START | A clock edge where it belongs | 9,428 |
| ACK after the byte read | SDA low in the controller's bit | 11,900 |
| SDA still driven after giving up | SDA low at the release | 5,598 |

The RTL core gives the same in all eight, over 86,000 cycles, both with the behavioural clock gates and with the
process's own cells: each change of the wire, each mailbox word, the tick of each sample and the interrupt. The four
altered programs go wrong at the same ticks.

Five of the cases also run on the whole chip through its pins, on the RTL and on the netlist of the [version 4
layout](../../docs/03-PHYSICAL-DESIGN.md) without delays: the four correct ones and the one that leaves SDA driven.
With the chip at 50 MHz the program goes in over SPI and is read back, the commands and replies pass through the
mailbox, and from the first START on both lines and the interrupt pin change at the simulator's ticks.

## On the wire

The bench puts a target on context 1 that holds SCL at the second address bit for a set number of ticks
([`i2c_limit_target.asm`](i2c_limit_target.asm)), with the controller unchanged, and a second Pico records both lines
at 100 MHz. On 26 December 2026, on version 4 ([record](../results/2026-12-26-bench/connector/judge.log)):

| Hold (ticks) | Simulator | Wire | SCL low for longer by, ±20 ns |
| ---: | --- | --- | ---: |
| 0 | served | served | 0 |
| 4,920 | served | served | 98,400 ns |
| 4,997 | served | gave up | 99,950 ns |
| 4,999 | served | gave up | 99,990 ns |
| 5,000 | gave up | gave up | 100,010 ns |
| 5,080 | gave up | gave up | 101,590 ns |

The run of 22 December gave the same six answers. On this wire the limit lies between 4,920 and 4,997 ticks, below the
4,999 of the arithmetic at this phase. The likely cause is the pull-up. The controller counts the time SCL takes to
rise as part of the hold, and the analyser records levels only, so it did not measure that time. A design that counts
on 4,997 ticks has to take its own rise time off it.

The [I²C contract](../../docs/28-CONTRACTS.md) states the same transaction as limits that any controller can be judged
by, and this one passes. It refuses three of the four changed programs above and accepts the bit read a tick early,
which is still inside the time in which the target's bit is valid. Only the comparison on this page notices that.

## Running it

From the top of the repository, each in under a minute:

```sh
cd fpga/tangprimer25k
python replay_measured_i2c.py     --out replay.json
python i2c_bit_timing.py          --out bit-timing.json
python i2c_timeout_boundary.py    --out timeout-boundary.json
python i2c_wait_sites.py          --out wait-sites.json
python i2c_transaction_bound.py   --out transaction-bound.json
python i2c_transaction_data.py    --out transaction-data.json
python i2c_witness_bundle.py      --export witness-bundle.json      # --replay FILE checks a file
```

On the core, and on the whole chip through its pins. `CELLS=yes` and `GATES=yes` need the process kit, and the second
also a netlist in `test/gate_level_netlist.v` ([how](../../test/README.md#on-a-netlist)):

```sh
export I2C_WITNESS_BUNDLE=$PWD/witness-bundle.json
(cd ../../test/cosim && make -B COCOTB_TEST_MODULES=test_i2c_witness)                       # CELLS=yes: the process's cells
(cd ../../test && CLK_NS=20 make -B COCOTB_TEST_MODULES=test_i2c_witness_pins)              # GATES=yes: the netlist
```

With the bench wired as for the [measured
controller](README.md#measured-controller-and-a-target-at-the-timing-limits), its display fitted for the pull-ups:

```sh
python i2c_connector_replay.py prepare witness-bundle.json plan
python i2c_connector_replay.py capture plan/connector-plan.json captures --host COM8 --la COM12 --tc TerminalCapture.exe
python i2c_connector_replay.py judge   plan/connector-plan.json captures
```
