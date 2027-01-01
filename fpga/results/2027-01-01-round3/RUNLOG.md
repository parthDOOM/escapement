# Held-out round 3 on the FPGA, 1 January 2027

Version 4.0 on the FPGA (`chip.fs` SHA-256 `20bf9e1e...`, seed 13, its
[manifest](../2026-12-28-bench/chip-seed13.MANIFEST)) and a Pico W, with the bring-up's wires, 4.7 kΩ from `uio[1]` to
3.3 V and no other device. [`round3bench.py`](../../tangprimer25k/round3bench.py) says how a run is made and judged,
and [the bench page](../../tangprimer25k/README.md#held-out-round-3) has the table. The programs are those of the
round's last hand-ins. Times are IST.

| Time | Run | Result |
| --- | --- | --- |
| 22:23 to 22:31 | all six programs, 167 runs | pass, except that the recording of three `ds1302` runs was full before their end |
| 22:33 | `ds1302` again, 28 runs, with a longer recording | pass; these are the recordings kept here |

[`results.txt`](results.txt) has the two judges' verdict on each program, and [`ds1302-first.txt`](ds1302-first.txt)
that of the first 28 runs of `ds1302`, in which both judges found nothing wrong up to where the recording ends.

`NAME.bin.gz` is a recording and `NAME.json` what went with it: the words the chip gave its host and when, when the
host's words went out, the moment of the stop, and the chip's state at the end. `NAME-pair` has an understudy,
`NAME-stopN` the stop of the driving copy, `NAME-aloneN` the same stop without an understudy, `NAME-brokenN` a program
broken on purpose. For one pin the recording is the count at each change, in steps of 30 ns. For two and three it is
the pins at every 40 and 20 ns.

## While the bench was built

Between 21:45 and 22:20 the bench failed in ways of its own, and each was put right before the runs above:

- The Pico hung while it read a job over a mounted folder. Jobs now go over the serial link, and a watchdog restarts it.
- The recorder's program was overwritten in the Pico's PIO by the player's, so changes were missing.
- The host's words came before the chip had room for them, or after they were due. Each now waits for the answers
  before it.
- The Pico let go of a line with a dip of 10 ns, which its own trigger took for a start.
- In `ds1302` one of our host's words raced with a transfer, and 2 of 10 runs with a stop differed, one of them before
  the stop came. The pauses around the host's words are longer since, in the simulator's run as well.
- `adb`'s open-drain line rose 1.3 µs late on the Pico's own pull-up, and its service request then measured 301.3 µs,
  where the checker allows 301.1. With the resistor the line rises within 3 ticks.
