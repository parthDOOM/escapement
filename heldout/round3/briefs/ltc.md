# `ltc`: SMPTE time code

**Group:** stream. **The chip is the reader** of the time code on an audio track.

**Source.** SMPTE 12M-1-2008, *Time and Control Code*, section 9.

| Pin | Default | Drive |
| --- | ---: | --- |
| `PIN_LTC` | 0 | input, from a comparator, either way round |

**Parameters.** `BIT_MIN_NS` (default 370,000), the shortest bit to expect. Bits are up to 1.6 times that long, which
takes in 24, 25 and 30 frames a second. A simulation can use shorter bits.

## On the wire

- Biphase mark: the level changes at every bit boundary, and a 1 has another change in the middle. The polarity means
  nothing.
- A codeword is 80 bits, sent from bit 0. Bits 64 to 79 are the sync word 0011 1111 1111 1101. The next codeword follows
  without a gap.
- The reader is not told the rate. Bits last anything from `BIT_MIN_NS` to 1.6 times that, change by up to 1% from one
  to the next, and the middle change is up to 0.5% of a bit off the middle.
- **Backwards:** when the tape runs backwards the bits come in the opposite order, and the sync word reads
  1011 1111 1111 1100. The reader reports the codeword in its usual order and says that it was read backwards.

## Host words

| Direction | Word |
| --- | --- |
| From the program | three words for each codeword: bits 0 to 31, bits 32 to 63 (bit n of the code in bit n mod 32), then `[0]` = 1 for backwards and `[31]` = 1 if codewords were lost since the last one |

A codeword counts when a sync word is 80 bits after the last one or, after a start or an error, when 80 good bits
include one. If the host does not take the words, whole codewords are lost, never parts.

## Worked example

- 01:23:45:12 without user bits or flags: `[3:0]` = 2, `[9:8]` = 1, `[19:16]` = 5, `[26:24]` = 4, `[35:32]` = 3,
  `[42:40]` = 2, `[51:48]` = 1, `[57:56]` = 0. The words are `04050102` and `00010203`.

## Bad peer

Silence, a missing change at a bit boundary, an extra change a quarter into a bit, a cut in the middle of a codeword, a
change of speed from 24 to 30 frames a second, a change of direction. The codeword after the next whole one is right,
and no wrong codeword is reported. (The code has no check bits: a 1 that loses its middle change is a good 0.)

## Violations the checker must reject

One wrong user bit; a codeword reported twice; a codeword made of the halves of two; a backwards codeword reported as
forwards; a loss not reported.

**Left out:** speeds other than play, vertical interval time code, the analogue input.
