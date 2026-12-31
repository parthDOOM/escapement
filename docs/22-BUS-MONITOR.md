# The bus timing monitor

The monitor times the edges that other devices make. It checks up to four rules on every tick, counts what breaks them
and keeps the first case with its tick, while the programs do something else. [§6.7 of the
semantics](11-SEMANTICS.md#67-bus-timing-monitor) defines it.

[A rule](#a-rule) ·
[One rule in a program](#one-rule-in-a-program) ·
[A program for a whole bus](#a-program-for-a-whole-bus) ·
[How exact it is](#how-exact-it-is) ·
[Who may use it](#who-may-use-it) ·
[Verification](#verification) ·
[Limits](#limits)

## A rule

> the next edge of pin B comes at least MIN and at most MAX ticks after an edge of pin A

Either edge can be a rise, a fall or both, A and B can be the same pin, and 0 turns a limit off. The timing figures of
a data sheet have this form:

| Figure | From | To | Limit |
| --- | --- | --- | --- |
| Setup time | data, any edge | clock, the sampling edge | MIN |
| Hold time | clock, the sampling edge | data, any edge | MIN |
| Pulse width | a pin rises, or falls | the same pin falls, or rises | MIN, MAX |
| Clock period | clock rises | clock rises | MIN, MAX |
| Answer, or a stuck line | the edge that asks | the edge that answers | MAX |

A MIN is judged at the edge of B. If B has no edge within MAX ticks, the rule reports that at once and does not wait
for the edge. After either, or a good interval, it waits for the next edge of A. For a period, where A and B are the
same edge, each one ends an interval and starts the next. An edge of A in the middle of an interval starts the
interval again, so a setup time counts from the last change of the data. Edges of two different pins on the same tick
are an interval of 0, which breaks any MIN.

A rule can watch any of the 13 inputs: pins 0 to 7 are `uio[0]` to `uio[7]`, and 8 to 12 are `ui_in[3]` to `ui_in[7]`.
The outputs `uo_out[3]` to `uo_out[7]` are not among them, but a pin of bank A that the chip drives is read back like
any other, so a rule can also time a device's answer to the chip's own edge.

**The results** are a count for each rule, which stops at 255, and one record: which rule, too early or too late, the
tick, and the interval. The tick is two later than the edge at the pin, as in a capture. It keeps the first violation
until the program clears it. If two rules break on one tick, it takes the lower number, and both count. A program
reads all of it with `GETM` and writes rules and clears with [`MON`](02-ISA.md#bus-timing-monitor).

## One rule in a program

The data of an SPI bus has to be stable for at least 5 ticks before the clock rises, 100 ns at 50 MHz. This program
waits for the first bit that is not, and tells the host:

```asm
.entry 0, main
.equ SCK,  0
.equ MOSI, 1
.equ MIN,  5                                    ; 100 ns at 50 MHz
.tape 0, (1 << 31) | (0 << 29) | (MOSI << 25) | (3 << 23) | (SCK << 19) | (1 << 17) | MIN

main:  MOVI  r3, 0
       LDT   r0, r3, 0
       MON   r0, r3             ; rule 0: from MOSI, either edge, to SCK, rising; r3 = 0: no MAX, no clear
wait:  GETM  r1, 1              ; the record
       MOV   r2, r1
       SHL   r2, 1              ; C = its valid bit
       JNC   wait
       GETM  r2, 2              ; the tick
       PUSH  r1
       PUSH  r2
       HALT
```

On a bus whose fourth bit came 4 ticks early instead of 10, the host received `0x80000004`: rule 0, an interval of 4.
The second word was tick 377, two after the rise of the clock on the pin.

## A program for a whole bus

[`i2c_timing`](../firmware/i2c_timing.asm) sits on a bus between two other devices and drives nothing. The minimums
are those of Standard mode. The specification sets no longest clock low, so the 1 ms is our own limit for a stuck bus.
Each is a parameter:

| Rule | From | To | Limits | Ticks at 50 MHz |
| --- | --- | --- | --- | --- |
| 0, clock high | SCL rises | SCL falls | at least 4.0 µs | 200 |
| 1, clock low | SCL falls | SCL rises | at least 4.7 µs, at most 1 ms | 235, 50,000 |
| 2, data setup | SDA changes | SCL rises | at least 250 ns | 12 |
| 3, period | SCL rises | SCL rises | at least 10 µs | 500 |

It loads the rules from the tape and then only looks for a record:

```text
poll:
    GETM  r0, 1              ; the record
    MOV   r1, r0
    SHL   r1, 1              ; C = its valid bit
    JNC   poll
    GETM  r1, 2              ; its tick
    GETM  r4, 0              ; the counts
    MON   r2, r3             ; r2 = keep the rules, r3 = clear the record and the counts
    PUSH  r0
    PUSH  r1
    PUSH  r4
    JMP   poll
```

- It tests the valid bit and not the word, because a clear leaves the rest of the record as it was.
- It clears before it sends. The mailbox holds two words, so the third `PUSH` waits for the host, and what breaks a
  rule in that time belongs in the next report. Only a violation in the four ticks between reading the counts and
  clearing them is lost.
- Its `MON` has the *keep* bit set. Writing a rule again would stop an interval that is being measured.

The simulator played it a bus with four faults, with the limit for a stuck clock set to 100 µs. They break six rules,
because a short pulse also shortens its period, and the host received five reports:

| Record | Tick | Counts | Meaning |
| --- | ---: | --- | --- |
| `0x80000096` | 4,122 | `0x00000001` | The clock was high for 150 ticks, 3.0 µs |
| `0x80030190` | 4,372 | `0x01000000` | The period with that pulse was 400 ticks |
| `0x800100c8` | 8,322 | `0x01000100` | The clock was low for 200 ticks. The period broke its rule on the same tick |
| `0x80020005` | 12,322 | `0x00010000` | The data changed 5 ticks before the clock rose |
| `0xc0011388` | 22,062 | `0x00000100` | The clock had been low for 5,000 ticks and was still low |

A start or stop condition changes SDA while the clock is high. Rule 2 then measures from there to the next rise, which
on a working bus is long.

Two more programs use the monitor. On the [DOOM console](25-DOOM-CONSOLE.md) `i2c_timing` watches the bus of the
display that the chip itself drives. The [emulated display](20-LEARN.md#asking-a-device) reads the counts before it
acknowledges a byte, and so refuses the timing that the real one was measured to refuse.

## How exact it is

Every pin passes the same two flip-flops, so their delay cancels in an interval. The difference between two pads,
[measured on the board](16-BRING-UP.md#measuring-delay-and-speed), does not. What is left is the tick itself. Each
edge counts from the first tick that sees it, and an interval of *D* ticks reads as one of the two whole numbers
around *D*. With MIN rounded down and MAX rounded up, a bus that keeps its limits is therefore not reported. In return
a violation may be missed by up to one tick, and by the part of a tick that the rounding took. For the setup time
above, 250 ns or 12.5 ticks, that is 1.5 ticks or 30 ns. A pulse shorter than a tick may not be seen at all.

Two edges on one tick came less than a tick apart, and nobody can tell which was first. The monitor reports them,
since for a setup or hold time one order is as bad as the other. On a bus that lets B move just before A, an interval
of 0 can be such a legal case, and the record shows it as 0.

## Who may use it

The first context to execute a `MON` owns the monitor until the run ends or that context restarts. `MON` from any
other context faults, and its `GETM` of the monitor reads 0. Without an owner, one program could learn from the counts
what another one was watching, and [non-interference](04-VERIFICATION.md#live-reload-and-non-interference) would not
hold. `escert` does not certify an image in which more than one context can reach a `MON`.

The host cannot read the monitor. The owner has to keep running and pass the results on: the rules go on when it halts
or faults, but then nothing can read them. While a program uses the monitor, the host library [reloads no
context](12-HOST-PROTOCOL.md#live-reload) that owns a pin of bank A or may use the monitor itself.

## Verification

The unit's RTL has been compared with its model on [200,000 random cycles](04-VERIFICATION.md), and is
[proved](04-VERIFICATION.md#host-interface-and-bus-monitor) equal to a second model that was written from the
specification alone, for all time and every input.

`i2c_timing` is judged by the waveform. Its [test](../sw/tests/test_i2c_timing.py) makes I²C traffic with faults at
chosen clock pulses, works out from the edges alone which rules they break, and expects those reports and no others.
Pulses of exactly the legal length are among them, and so is data that changes on the tick of the clock's rise. With a
host that reads nothing until the traffic is over, every violation still has to be counted once.

On the [bench](../fpga/esp32/README.md#a-flash-chip-a-display-and-a-keyboard-28-december-2026) it listened to an ESP32
that wrote to a display. At 400 kHz against Standard-mode's limits it reported 138,842 and 138,819 of 138,942 clocks,
and the shortest high and low were those of a recording made beside it, to the tick. The rest fits the four ticks in
which the program cannot count. Against Fast-mode's limits it reported none of 282,897, and a clock held low came up
after 1 ms.

## Limits

- **Four rules.** All of I²C's figures need more, so a program takes the four that matter, or changes them in turn.
- **65,535 ticks**, 1.3 ms at 50 MHz and 2.6 at 25, is the longest limit. A longer interval still passes a MIN.
- **One record.** Violations that come before the program has cleared it are counted and not described.
- **No understudy.** A program that uses the monitor [cannot have one](32-UNDERSTUDY.md).
- **Whole ticks.** The monitor does not use the half-tick sample of the line unit's cell decoder.
