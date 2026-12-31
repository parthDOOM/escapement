# `zxtape`: ZX Spectrum tape

**Group:** stream. **The chip is the recorder**: it plays blocks into the EAR socket of a ZX Spectrum.

**Source.** *16K / 48K ZX Spectrum Reference*, World of Spectrum FAQ, "Tape Data Structure".

| Pin | Default | Drive |
| --- | ---: | --- |
| `PIN_EAR` | 0 | output |

**Parameters.** `SPEED` (default 1), a divisor for every time, so that a simulation can be shorter. `PILOT` (default
0): if not 0, the number of pilot pulses of every block.

## On the wire

- Times are in T states of 1/3.5 µs. A pulse is the time between two changes of level. The level changes at the end of
  every pulse and at no other time.
- **Block:** the pilot, 8,063 pulses of 2,168 T for a header (first byte below 128) or 3,223 for data, a pulse of 667 T,
  one of 735 T, then the bytes and one more change of level.
- **Bit:** two equal pulses, of 855 T for a 0 and 1,710 T for a 1. Bytes go most significant bit first.
- **Last byte:** the exclusive or of all others, the first byte included. The program works it out.
- Every edge is within one tick of its place, counted from the block's first edge.
- After a block the level rests for at least 1 ms (ours), or longer if the host sends nothing.

## Host words

| Direction | Word |
| --- | --- |
| To the program | `[7:0]` a byte, `[8]` first of a block, `[9]` last of a block (the parity byte follows by itself) |
| From the program | one word for each block: `[7:0]` the parity byte, `[8]` = 1 if the host was late and the block was cut off |

If the host is late with a byte, the program stops changing the level at once, drops bytes up to the next one marked
as first, and reports the cut-off block. It never stretches a pulse.

## Worked examples

- Block `FF 01`: 3,223 pilot pulses, 667, 735, then 24 bits: `FF`, `01` and the parity `FE`.
- A header block has 19 bytes: `00`, 17 bytes of name and lengths, and the parity.

## Bad peer

A host 1 ms late in the middle of a block, a block of one byte, two blocks back to back, a byte without the mark of a
first one before it. After each, a whole block is right.

## Violations the checker must reject

One pilot pulse missing; the two sync pulses swapped; one half of a 1 with the length of a 0; a wrong parity bit; an
error of one tick for every pulse that adds up.

**Left out:** turbo loaders, the tape's rise times.
