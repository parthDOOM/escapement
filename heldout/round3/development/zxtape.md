# How `zxtape` was written

[`firmware/zxtape.asm`](../../../firmware/zxtape.asm) was written after the [checker](../checkers/zxtape.py) had been
committed, by the same session. The checker was not run on it before the [hand-in](../handins/zxtape.json).

**Tried with.** [`zxtape_try.py`](zxtape_try.py) records the pin and then loads the recording as the Spectrum does: it
counts pilot pulses, finds the two short ones and tells a bit by the sum of its two pulses. It compares each edge with
exact fractions. It uses the judges' `bench.py` and nothing of the checker. Seven recordings: the brief's example, a
block of one byte, the header and data of the FAQ with their parity bytes `F1` and `A3`, a byte that comes late, whole
pilots of 3,223 and of 8,063 pulses at `SPEED` 50, bytes without a mark, and a block at the speed of a real tape.

**Attempts.** Three versions.

1. `escert` refused the first: the first edge of a block was queued one instruction too late.
2. The second was `CHECKED`, and its recordings were right. Its edges were up to a whole tick early, which the brief
   allows, because it rounded each to the tick below.
3. The third begins the running fraction at one half. Its edges are within half a tick of their places.

**Size.** 106 words, or 109 with a longer set of pilots or a clock that leaves fractions in each pulse, one context, no
tape word. The lead is at least 16 ticks at every build. There is no MAY DROP.

**Not run.** The build with no parameter set is certified, but no whole block of it was simulated: one header block
takes about 5 seconds, 125 million ticks. The whole pilots ran at `SPEED` 50 alone, and a real tape's speed with three
pilot pulses alone.

**Our choices.** The rest after a block is 1 ms / `SPEED` and two ticks. Our host is told of a block after that rest.
For a block that was cut off it gets the parity of the bytes that went out.
