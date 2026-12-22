# SMBus host with PEC (CRC-8): interface sheet

Pool 8. The chip is the host: the SMBus controller, with Packet Error Checking.
Specification: *System Management Bus (SMBus) Specification* Version 3.2, 12 January 2022
(SBS Implementers Forum, smbus.org): Table 2's AC timing for the 100 kHz class, the timeouts
of 4.2.2 and Notes 3 to 6, the bus protocols of 6.5, and PEC (6.4).

Written directly by the project, model and program by the same author, not in separate
sessions as round 1's were.

## Pins (bank A)

| Pin | Default | Direction | Line |
| --- | ---: | --- | --- |
| `PIN_SCL` | 0 | open drain, the board's pull-up | SMBCLK |
| `PIN_SDA` | 1 | open drain, the board's pull-up | SMBDAT |

## Parameters

| Name | Default | Range | Meaning |
| --- | ---: | --- | --- |
| `CTX` | 0 | 0 to 3 | the context |
| `CLK_KHZ` | 25000 | 4,000 to 50,000 | the chip's clock |
| `PIN_SCL`, `PIN_SDA` | 0, 1 | 0 to 7, distinct | as above |
| `LATE_MS` | 5 | 1 to 9 | the host's longest pause inside a message |

The program's timing, rounded up to ticks: SDA changes 400 ns after SCL falls (2 ticks at
least); SCL low 5.2 us (tLOW 4.7), let go and then high 4.8 us from the rise it sees (tHIGH 4.0,
and never near the 50 us maximum), so SCL runs at 100 kHz at most; tHD:STA 4.4 us (4.0),
tSU:STA 4.8 (4.7), tSU:STO 4.4 (4.0), tBUF 5.0 (4.7). Read bits are sampled 2.4 us into the
high phase. At slow clocks the sample and the high phase take a few ticks more (16 and 32 at
least: 8 us high at 4 MHz).

## Host mailbox

To the program, one word an operation, `op << 8 | byte`:

| op | Operation | Reply |
| ---: | --- | --- |
| 1 | START (a repeated START inside a message), then the address byte | the byte, its ACK |
| 2 | write the byte | the byte, its ACK |
| 3 | read a byte and ACK it | the byte |
| 4 | read a byte and NACK it (the last) | the byte |
| 5 | write the PEC | the PEC, its ACK |
| 6 | read the PEC, NACK it, and check it | the PEC, [9] set if wrong |
| 7 | STOP | none |

A reply is [7:0] the byte on the line and [8] the ACK bit's level (0 ACK, 1 NACK). Also:
`0x400` when a target held SCL low past 25 ms (tTIMEOUT,MIN), in place of the reply: the
program ends the message with a START and a STOP once SCL is let go, which every device takes as
the end; `0x800` when no operation came within `LATE_MS` inside a message: the program ended it
with a STOP, so its own clock extension stays under tLOW:CEXT (10 ms a byte); `0x1000 | byte` for
an operation other than START outside a message (ignored). With these the host builds every
SMBus protocol with and without PEC: Quick Command, Send and Receive Byte, Write and Read
Byte and Word, Process Call, Block Write and Block Read. After a NACK the host sends STOP.

## What the program does

Every byte is nine clocks of one routine: the controller's bits or 1s (let go) for the
target's, then the ACK bit; SDA is sampled in every high phase, so the routine returns what the
line carried either way. SCL is let go and its rise is watched for, so a target may stretch
the clock; the high phase is timed from the rise seen. The PEC (x^8 + x^2 + x + 1, from 0 at the
first START) takes in every byte on the line, addresses and the repeated START's included, not
the PEC itself, a bit at a time MSB first.

Left out: the 400 kHz and 1 MHz classes, arbitration with another controller, Host Notify and
the Alert Response Address, the ARP, and Write/Read 32 and 64 (a host can build the last two
from the operations: they are long Write and Read Word).

## What the model checks

`sw/escmodels/smbus.py`, an SMBus device with a command table (byte, word, block and Process
Call commands; Send Byte, Receive Byte and Quick Command without one), checks the controller
against Table 2's 100 kHz class: SCL at most 100 kHz, tLOW, tHIGH (4.0 to 50 us), tSU:DAT,
tHD:STA, tSU:STA, tSU:STO, tBUF, and tLOW:CEXT (the controller's own low time, 10 ms a byte at
most). It checks a written PEC, NACKs a wrong one and does not act on its message, and sends its
own PEC when the controller ACKs its last byte (once wrong, if asked). It can stretch SCL after
every byte, or hold it low 30 ms once, after which it resets and needs a STOP before the next
message.

The cases run every protocol with PEC and without, two devices and an address nobody answers, a
device that stretches, a wrong PEC from the device, a timeout, a host that pauses inside a
message, at 4, 25 and 50 MHz; sigrok's i2c decoder reads the first case's every START, byte and
STOP.

The harness's bit control inverts SCL from its middle edge to the next. When that edge is a
rise, the high phase becomes a low one: to every device that is a target stretching the clock,
which SMBus allows, and the message goes on unchanged, so the control is not caught; when it is
a fall, the low phase turns high and the control is caught.
