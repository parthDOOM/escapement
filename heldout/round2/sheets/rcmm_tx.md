# RC-MM infrared transmitter: interface sheet

Pool 22. The chip sends Philips RC-MM infrared messages on an IR LED, making the 36 kHz
carrier itself. Philips' own specification is not public. The source is SB-Projects
knowledge base, "Philips RC-MM Protocol" (sbprojects.net, last updated 17 July 2025):
- a 36 kHz carrier, its duty cycle 1:3 or 1:4;
- a header of a 416.7 µs mark (15 carrier periods) and a 277.8 µs space (10);
- 2 bits a symbol, most significant first: a 166.7 µs mark (6 periods) and a space of 277.8,
  444.4, 611.1 or 777.8 µs (10, 16, 22 or 28 periods) for 00, 01, 10, 11;
- 12 or 24 bits a message (the modes and OEM format);
- a signal-free time of 3.36 ms (1 ms when no RC-5 or RC-6 is about) and a repetition time
  of 27.778 ms.

The page's text does not say how the last symbol's space ends. A pulse-position code needs a
mark there, so the program closes each message with a symbol mark of 6 periods, and the
model expects it.

Written directly by the project, model and program by the same author, not in separate
sessions as round 1's were.

## Pins (bank A)

| Pin | Default | Direction | Line |
| --- | ---: | --- | --- |
| `PIN_IR` | 0 | output | the IR LED's drive, high for light |

## Parameters

| Name | Default | Range | Meaning |
| --- | ---: | --- | --- |
| `CTX` | 0 | 0 to 3 | the context the program runs in |
| `CLK_KHZ` | 25000 | 4,000 to 50,000 | the chip's clock |
| `PIN_IR` | 0 | 0 to 7 | as above |

## Host mailbox

To the program, one word a message: [23:0] the bits, [24] 1 for a 24-bit message (otherwise
the 12 in [11:0]). The host may give several at once. The program sends nothing back.

## What the program does

Everything is counted in carrier periods of 1/36 kHz, rounded to whole ticks (0.1% at
4 MHz). A mark's period is the LED on for a quarter of it, then off; a space is the LED off.
Each message is the header, 6 or 12 symbols, and the closing mark. Messages start at least
27.778 ms apart, which leaves more than the signal-free time after the longest (24 bits of
11s: 439 periods, 12.2 ms by the page's own symbol timings, though its feature list gives
3.5 to 6.5 ms for a message).

Left out: the mode and field layout of the bits (the host's to compose: keyboard, mouse,
game pad, extended and OEM modes are all just 12 or 24 bits on the air); a receiver.

## What the model checks

`sw/escmodels/rcmm.py`, a receiver:
- every carrier pulse 0.20 to 0.34 of a period (1:3 or 1:4 read either way);
- periods inside a mark within 1% of 1/36 kHz (and a tick for the chip's rounding: the
  model's window, as the page gives no tolerance);
- a header mark of 15 periods and a space of 10;
- symbol marks of 6, symbol spaces of 10, 16, 22 or 28 periods within a quarter period;
- 6 or 12 symbols, the closing mark;
- 3.36 ms of nothing after a message;
- messages 27.778 ms apart at least (the repetition time read as a floor, the model's
  reading).

The cases check every message decoded against the host's: 12-bit keyboard, mouse and game pad
messages, an OEM message, all zeros and all ones in both lengths, several given at once, at
4, 25, 33.333 and 50 MHz.

No sigrok decoder reads RC-MM (this install has ir_nec, ir_rc5 and ir_rc6).
