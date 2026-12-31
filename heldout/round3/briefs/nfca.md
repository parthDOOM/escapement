# `nfca`: NFC reader, sending at 106 kbit/s

**Group:** stream. **The chip is the reader's transmitter.** It switches a 13.56 MHz field off for the short pauses that
carry the data to a card.

**Source.** ECMA-340, *NFCIP-1*, second edition, December 2004, sections 9.2.1 and 11.2.1 and annex A.

| Pin | Default | Drive |
| --- | ---: | --- |
| `PIN_MOD` | 0 | output, high during a pause |

**Parameters.** `PAUSE_NS` (default 2,500, from 2,000 to 3,000).

## On the wire

- A bit lasts 128/f<sub>c</sub> with f<sub>c</sub> = 13.56 MHz, 9.4395 µs. The clock of the chip is no multiple of it.
  Every pause starts within one tick of its place, counted from the start of the frame, and ends within one tick of
  `PAUSE_NS` later.
- **1:** a pause in the middle of the bit. **0:** no pause, except that a 0 after another 0, or after the start of
  the frame, has one at its beginning.
- **Frame:** a start bit, which is a pause at its beginning, the data, and the end: a 0 and then a bit without a pause.
- **Short frame:** 7 bits, least significant first, no parity. **Standard frame:** bytes, least significant bit first,
  each with a parity bit that makes the number of ones odd.
- **CRC**, two bytes at the end of a standard frame when the host asks: x¹⁶ + x¹² + x⁵ + 1 on reversed bits, starting
  from `6363`, low byte first.
- Two frames start at least 7,000/f<sub>c</sub> = 516.2 µs apart, and at least 1,172/f<sub>c</sub> = 86.4 µs lie
  between the end of one and the start of the next.

## Host words

| Direction | Word |
| --- | --- |
| To the program | `[7:0]` a byte, `[8]` short frame, `[9]` last byte, `[10]` add the CRC after it |
| From the program | one word for each frame: `[8:0]` the number of bytes sent with the CRC, `[31]` = 1 if the host was late |

If the host is late with a byte, the frame ends there without a wrong bit: the program sends the end, and drops words up
to the one marked last.

## Worked examples

- `26` as a short frame has the bits 0 (start), 0110010, 0 and a bit without a pause. Its pauses are at 0, 1, 2.5, 3.5,
  5, 6.5 and 8 bits from the start.
- The CRC of `00 00` is sent as `A0 1E`, that of `12 34` as `26 CF`.

## Bad peer

A host late with the third byte, a frame of one byte, 64 bytes, two frames asked for at once, a short frame between two
long ones. After each, a frame with a CRC is right.

## Violations the checker must reject

One pause moved by half a bit; a pause of 1.8 µs; even parity; an error of a hundredth of a bit for each bit that adds
up; two frames 400 µs apart.

**Left out:** the card's answer, 212 and 424 kbit/s, the shape of the field.
