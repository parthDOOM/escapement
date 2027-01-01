# How `unio` was written

[`firmware/unio.asm`](../../../firmware/unio.asm) was written after the [checker](../checkers/unio.py) had been
committed, by the same session. The checker was not run on it before the [hand-in](../handins/unio.json).

**Tried with.** [`unio_try.py`](unio_try.py) is a memory on the bus that looks at the line at a quarter and three
quarters of each bit. It uses the judges' `bench.py` and nothing of the checker. Nine sessions at 25, 33.333 and 50 MHz
and at 37, 50 and 100 kbit/s: reads, a write, a missing device, a device that stops after a byte, a host that is late,
and a read of 230 bytes.

**Attempts.** Two versions of the program.

1. The first shared its half bits, its acknowledge and its byte handling between callers. `escert` did not certify it.
   It merges what reaches a shared routine from different places, and it bounds a `GETI` by everything that can have
   gone before. We do not know whether that version could really fault. It was not run.
2. The second has the half bits written out, and a `WAITT` in each acknowledge. It is `CHECKED` at all seven builds, with
   a lead of at least 12 ticks and no MAY DROP. Its sessions came out right at the first run. Three of them looked wrong
   at first, for two mistakes in our slave.

**The host's words come late.** `escert` takes every `PUSH` for one that may wait for ever. A program that told its host
of each byte at once would have no certificate. So the words wait on the tape and go out in a hold or after the command.
The brief does not say when they are due.

**What departs from the brief.** After 200 bytes without a hold or an end the program holds to empty the tape, even if
the next word is there. The brief knows a hold only for a host that is late. None of the checker's cases is that long.

**Size.** 166 words, or 220 where a half bit is not a whole number of ticks, one context, and up to 201 tape words.

**Our choices.** A header is low for 6 µs. The next command begins 11 µs or more after the last, and 601 µs or more after
an error. Each store on the tape is made twice, for an understudy ([docs/11](../../../docs/11-SEMANTICS.md) §9.1).
