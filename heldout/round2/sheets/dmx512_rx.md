# DMX512 receiver: interface sheet

Pool 10. The chip is the receiver: it reads a DMX512-A line and keeps the universe in the tape.
`firmware/` already sends DMX512 (`dmx512_tx`), and `sw/escmodels/dmx.py` is the receiver model
that judges that sender; this round's new parts are the receiving program and a sender model to
judge it, `sw/escmodels/dmx_source.py`. Specification: ANSI E1.11-2024 (DMX512-A) as this
repository already reads it in `dmx.py` and `dmx512_tx.asm` (the standard itself, a free ESTA
download behind a registration, was not opened again for this round): Table 5's slot, Table 7's
receiver timing, 8.1's 513 slots, and 9.1 on framing errors.

Written directly by the project, model and program by the same author, not in separate
sessions as round 1's were.

## Pins (bank A)

| Pin | Default | Direction | Line |
| --- | ---: | --- | --- |
| `PIN_RX` | 0 | input | the DMX line at logic level (after the RS-485 receiver) |

## Parameters

| Name | Default | Range | Meaning |
| --- | ---: | --- | --- |
| `CTX` | 0 | 0 to 3 | the context |
| `CLK_KHZ` | 25000 | 20,000 to 50,000 | the chip's clock |
| `PIN_RX` | 0 | 0 to 7 | as above |
| `TAPE` | 0 | a tape address | 129 words: the universe |

## Host mailbox

From the program, one word a packet, once the next BREAK ends it: [7:0] the START Code,
[25:16] the slots taken (the START Code among them, 513 at most), [31] set if a framing error
cut the packet short.

Tape: a NULL START Code packet's slots from word `TAPE` on, four a word, the lowest slot in the
low byte (the START Code in word `TAPE`'s low byte, data slot n in byte n mod 4 of word `TAPE +
n / 4`): `dmx512_tx.asm`'s layout, so a universe received can be sent on unchanged. A packet
with another START Code (RDM's 0xCC, text 0x17, ...) is counted, not stored.

## What the program does

It reads each slot as `uart_rx.asm` reads a character: WAITP finds the start bit's edge, and
SAMPLE events take the start bit, the 8 data bits and the first stop bit at their centres, each
at its own nearest tick from the edge. A first stop bit sampled low is a framing error or the
start of a BREAK: still low 87 us after the edge, it is a BREAK; otherwise the rest of the packet
is discarded (9.1). After a BREAK the line must stay high 7 us (the MARK AFTER BREAK) for the
packet's slots to be taken. Table 7's minimums are 88 and 8 us; the program takes a little less,
so a BREAK or MAB at exactly the minimum is taken whatever the few ticks it takes to see an
edge. The last packet is reported while the next MAB runs.

Slots may come back to back, so each slot's work fits the 1.5 bits (6 us) between the first stop
bit's centre and the next start bit: 28 instructions at most, so 20 MHz at least.

Left out: the second stop bit (not checked: a receiver takes one), the BREAK's maximum of 1 s and
the break-to-break limits (packets are taken whatever their rate), RDM's responses (a receiver
does not answer).

## What the model checks

`sw/escmodels/dmx_source.py` sends packets from a script: BREAK, MARK AFTER BREAK, bit time
and marks between slots as given, a first stop bit low where asked (a framing error), and lows
shorter than a BREAK. Its own self-test runs it into `dmx.py`'s receiver with Table 7's limits.
The cases work out from the script which packets a receiver must take and what it must keep:
every report and every tape word is checked. They run a whole universe back to back; the
shortest BREAK and MAB with 3.92 us bits; 4.08 us bits with marks; a framing error, another START
Code, a MAB of 6 us, a 60 us low, and a 598-slot packet; at 20 MHz, the slowest clock; and at
50 MHz on context 3, pin 7, the universe at tape word 0x80 (which wraps past word 255).
