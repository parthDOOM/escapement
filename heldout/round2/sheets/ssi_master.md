# SSI master for absolute encoders: interface sheet

Pool 15. The chip is the SSI master: it clocks an absolute encoder and reads its position
frame. Specification: SICK AG, *Technical Information: SSI Interface Description,
Synchronous Serial Interface for Absolute Encoders*, 8027422, 2022-02-08. SSI has no
standards body; this is a maker's public description, and the timing below is all of it:
2.2 and Figure 2 (the position is loaded at the clock's first high-low edge; the MSB goes out
at the first low-high edge and each next bit at every next one, valid tv < T/2 after it; the
master stops the clock, high, after the last bit; new values are loaded after tm, 15 to
25 µs), Figure 3 (the clock interval Tp, the master's, always greater than tm), 2.1 (up to
2 MHz), 2.3 (error bits after the position), 2.4 (Gray code), 2.7 (rates by cable length:
under 400 kHz below 50 m), and the product sections' SSI mode (asynchronous: a position
formed every 125 µs, the wait between two clock trains constant to ±20% and at most 600 ms;
synchronous: a position formed from 20 µs after a train and ready 125 µs later, the wait at
least 150 µs).

Written directly by the project, model and program by the same author, not in separate
sessions as round 1's were.

## Pins (bank A)

| Pin | Default | Direction | Line |
| --- | ---: | --- | --- |
| `PIN_CLK` | 0 | output | the clock to the encoder (through an RS-422 driver), idle high |
| `PIN_DATA` | 1 | input | the data from the encoder (an RS-422 receiver's output), high when it is ready |

## Parameters

| Name | Default | Range | Meaning |
| --- | ---: | --- | --- |
| `CTX` | 0 | 0 to 3 | the context that clocks the encoder |
| `CTX_HOST` | 1 | 0 to 3, not `CTX` | the context that answers the host |
| `CLK_KHZ` | 25000 | 4,000 to 50,000 | the chip's clock |
| `BAUD_KHZ` | 500 | up to 2,000, with H (below) 14 or more | the SSI clock at most this fast |
| `BITS` | 25 | 1 to 31 | clocks a train: the encoder's frame, position and error bits |
| `PERIOD_US` | 500 | up to 600,000; the clock high 30 µs or more between trains | a train every `PERIOD_US` |
| `PIN_CLK`, `PIN_DATA` | 0, 1 | 0 to 7, distinct | as above |
| `TAPE` | 0 | 0 to 255 | the tape word that holds the latest frame |

The clock's period is 2H ticks, H = `CLK_KHZ / (2 * BAUD_KHZ)` rounded up, so it is never
faster than asked; H must be 14 or more (893 kHz at 25 MHz, 1.79 MHz at 50 MHz). For a
synchronous encoder the host sets `PERIOD_US` so the clock rests 150 µs between trains.

## Host mailbox

To the program (context `CTX_HOST`): any word asks for the latest frame. From it, one word
for each:

| Bits | Meaning |
| --- | --- |
| [`BITS`] | the data line as the train began: 1 when the encoder was ready |
| [`BITS` − 1:0] | the frame, MSB first as the encoder sent it: position bits, then error bits, Gray or binary as the encoder sends them (the host decodes) |

The word is 0 until the first train.

## What the program does

Context `CTX` never touches the mailbox, so its trains are exactly `PERIOD_US` apart (the
asynchronous rule's constant wait). Each train is `BITS` clocks of 2H ticks; each starts with
the clock falling at T and rising at T + H. The data line is read as each falling edge comes,
a half period after the bit's rising edge, where tv < T/2 has it valid; the last bit is read a
half period after its rising edge. The clock then stays high, and the frame goes to the tape.
Context `CTX_HOST` answers each host word with the tape word.

Left out: Gray decoding and error-bit checks (the frame layout is the encoder's, so the host
decodes it); SSI over 2 MHz; multiple transmission (the encoder repeating its frame for
extra clocks), which the description does not cover.

## What the model checks

`sw/escmodels/ssi.py`, an encoder whose shaft turns, in either mode, its frame a set of Gray
or binary position bits and error bits:

- each train exactly the frame's clocks;
- within a train, 2 MHz at most, each phase 250 ns at least, and the sheet's rate: never
  faster than `BAUD_KHZ`, no more than 10% slower;
- the clock high for more than tm between trains;
- asynchronous: every wait within 20% of the first, and 600 ms at most; synchronous: every
  wait 150 µs at least;
- the master does not drive the data line (the board reports the fight).

It sends each bit `tv_ns` after the rising edge (up to just under T/2) and is ready `tm_ns`
(15 to 25 µs) after the last edge. The cases check that every reply is the frame of the latest
train before the request, bit for bit, at 4, 25, 33.333 and 50 MHz, with 13, 16, 25 and 31
bits, the encoder at its slowest (tv 500 ns at 893 kHz, tm 25 µs with the clock resting only
32 µs) and quickest, and a synchronous encoder.

No sigrok decoder reads this SSI. sigrok's `ssi32` is a different protocol, a framed
control exchange on SPI. Its SPI decoder cannot frame a train either: the first falling edge
carries no bit, and no falling edge follows the last one.
