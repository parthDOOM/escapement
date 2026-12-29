# UART transmitter in slots: what a program must do

For two programs that run as a lead and its understudy ([32-UNDERSTUDY](../../docs/32-UNDERSTUDY.md)). Both follow
this page, so their pins agree on every tick. How a program does it is its own affair.

## Frame

Asynchronous serial, 8N1 (ITU-T V.14 clause 4): one start bit (low), eight data bits with the least significant first,
one stop bit (high). The line is high between frames. The pin is `PIN_TX`, push-pull.

## Parameters

| Name | Value |
| --- | --- |
| `CTX` | context, default 0. The program is not paired and fits one page |
| `PIN_TX` | pin, default 0 |
| `CLK_KHZ` | clock, default 25000. 10000 to 50000 |
| `BIT` | `(CLK_KHZ * 1000 + 57600) // 115200` ticks |
| `SLOT` | 4096 ticks, and 8192 where `CLK_KHZ` is over 45000 |

## Time

A slot begins at every tick *T* that is a multiple of `SLOT`. A frame belongs to one slot:

| Tick from which the pin shows it | Pin |
| --- | --- |
| *T* + 128 | low: the start bit |
| *T* + 128 + `BIT` × (*i* + 1), *i* = 0 to 7 | data bit *i* |
| *T* + 128 + `BIT` × 9 | high: the stop bit, and the line then stays high |

An event's deadline is a tick earlier: the pin moves on the tick after it. (As a pair the two programs move it one tick
later still, both alike.)

A slot without a word leaves the pin high. The program does not drive the pin before its first slot and drives it high
from *T* of that slot on.

## Host

A word from the host is one byte, in bits 7 to 0. Bits 31 to 8 can hold anything and are ignored.

- Whether a slot has a word is decided once, by the state of the receive mailbox on the tick at which the
  instruction right after a `WAITT` for *T* completes: the context's second commit slot from *T* on. A word that comes
  later belongs to the next slot.
- The program takes the word out of the mailbox by *T* + 32.
- It sends nothing to the host, and leaves the tape, the line unit, the capture unit and the monitor alone.
- The mailbox holds two words. The host pushes one only after it has seen room, and none in the two slots after a start
  or a restart.

## Start

After a start or a restart the program begins at a slot of its own choice, the second that begins after it at the
latest. The two programs can choose differently, so the host clears the difference flag two slots after the start. A
program never halts and never faults, and serves every later slot, across the wrap of the 32-bit tick counter too.
