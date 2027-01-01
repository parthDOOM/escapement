# How `nfca` was written

[`firmware/nfca.asm`](../../../firmware/nfca.asm) was written after the [checker](../checkers/nfca.py) had been
committed, by the same session. The checker was not run on it before the [hand-in](../handins/nfca.json).

**Tried with.** [`nfca_try.py`](nfca_try.py) records the pin and reads it as a card does: a pause in the first half of a
bit, in the second, or none. It uses the judges' `bench.py` and nothing of the checker, and takes its CRC from Python's
`binascii`. Six recordings: the brief's worked examples and a frame of one byte at 20, 25, 33.333 and 50 MHz with pauses
of 2, 2.5 and 3 µs, a byte that comes late, and 64 bytes followed by a short frame.

**Attempts.** Three versions. `escert` refused the first two, and the recordings of the third were right at the first run.

1. To look for the next word when the parity bit begins, the first set its deadline back by a bit from a register.
   `escert` keeps no bound on the time after that. It was not run.
2. The second waits once in each bit, where the bit begins. It was `CHECKED` from 27 MHz up. At 25 MHz with pauses of 2.5 µs
   `escert` could not exclude that the first pause of a byte is queued 6 ticks too late.
3. The third has less to do between a host's word and that pause. It is `CHECKED` at all seven builds, with a lead of at
   least 16 ticks, and at 20 MHz with 1.

**Size.** 162 words, one context, no tape word, no MAY DROP.

**Our choices.** After a frame of up to four bytes the program waits 423 µs, after a longer one 88 µs. That keeps both
spacings of the brief and is longer than needed after two to four bytes. Our host is told of a frame after that wait. A
short frame counts as one byte.
