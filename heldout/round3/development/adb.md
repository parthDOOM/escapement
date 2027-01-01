# How `adb` was written

[`firmware/adb.asm`](../../../firmware/adb.asm) was written after the [checker](../checkers/adb.py) had been
committed, by the same session. The checker was not run on it before the [hand-in](../handins/adb.json).

**Tried with.** [`adb_try.py`](adb_try.py) plays three sessions at a clock of choice and prints what the chip does on
the line and tells its host. We read the output beside the brief. It uses the judges' `bench.py` and nothing of the
checker.

1. The worked examples: a service request, the word, register 3, a listen to register 2, a move with `FE`, a reset.
2. Collisions in registers 0 and 3, `FE` after one, a move with `00` that turns service requests off.
3. Half a command, an attention alone, a listen without data, a flush, a reset command with three words waiting.

**Attempts.** Two versions of the program before the hand-in.

1. `escert` did not certify the first. The eight bits of a command are read by queued samples, and a line that only
   twitches could bring the stop bit's fall while the last sample was still queued. The service request that follows
   would then have been refused as late. Our sessions had not been run yet, and they have no such line.
2. The second waits for each sample before it looks for the next edge. It is `CHECKED` at 4, 8, 25, 33.333 and 50 MHz
   and in context 2 on another pin, with a lead of at least 13 ticks, and there is no MAY DROP.
   In the same step we cleaned the address out of a listen's data, which had left bits in unused places of a register.

The sessions then ran as the brief asks at 8 MHz and 33,333 kHz. One of them was wrong itself: it meant to hold the
line low at the release of a 1, and held it during a low of ours, where nobody can see it.

**Size.** 233 of a page's 256 words, one context, no tape word, no line unit. The state is in one register.

**Our choices.** The start bit comes 200 µs after the line rises. The line has 15 µs to rise after each release. The
word leaves the mailbox at the stop bit of a command and not when it arrives. A reset also drops the words still in
the mailbox.
