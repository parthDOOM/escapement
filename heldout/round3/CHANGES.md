# Changes to the plan

The rules, the briefs and the pool stay as they were published on 31 December 2026, and so do their hashes. What was
done differently is listed here, under the day it was decided. This page was published with the results.

- **31 December 2026, before the draw: a second session writes the checkers and the programs.** The
  [rules](README.md#what-this-cannot-show) say that one session of an AI assistant drafts the briefs, the checkers and
  the programs. That session drafted the briefs. The checkers and the programs are left to another one that has not
  worked on this project before. It works in a separate copy of the repository, with the published versions of the
  files in [`MANIFEST.json`](MANIFEST.json). Whoever writes a program still writes its checker too, so that limit
  stands.
- **31 December 2026, before the draw: the harness.** `checkers/score.py` and `checkers/rtl.py` are the [second
  judges'](../judges/README.md) scripts for this folder. `COSIM_CASES=round3` runs the cases on the chip's Verilog.
- **1 January 2027, after the draw: the checker of `ds1302` corrected before there was a program.** Its hashes had
  been committed. It rejected a bit that begins on IO just after CE has fallen, even when IO is free again within the
  2 µs the brief allows. No device can avoid that. The committed version is kept as `checkers/ds1302_v1.py`, and the
  first hand-in is scored with both.
- **1 January 2027: a case of the checker of `ds1302` corrected after the first score.** In one case our host's word
  came too late for the checker to judge the run at 47 MHz, and the row was *incomplete*. We made the pause before it
  longer. No rule changed. The version that gave the first score is kept as `checkers/ds1302_v2.py`, and the same
  program is scored with both.
- **1 January 2027: the checker of `c2` ran once on the program before the hand-in was committed.** This breaks the
  rule that the hand-in is fixed first. A script had written the hand-in to the wrong folder, and the scoring that was
  started with it ran all the same. The program had been committed before that run and was not changed after it. The
  hand-in was committed as the script had written it, with the builds and the hash it already had. The 20 random
  exchanges of that run came from the seed of the checker's controls. The result is kept as
  `results/c2-before-handin.json`. The first score was made after the hand-in, with the seed the rules ask for. We had
  seen four failing rows by then, and corrected neither the program nor the checker before it.
- **1 January 2027: the checker of `c2` corrected after the first score.** In a build that accepts only 7 zeros in
  WAIT, a random session asked for more and went on without a reset. One row failed for that. Random sessions now stay
  within `WAIT_MAX`. The version that gave the first score is kept as `checkers/c2_v1.py`. Both score the first
  hand-in, and both score the corrected program `c2-2`.
- **1 January 2027: the checker of `unio` corrected after the first score.** One row failed because the run was too
  short for a master that waits for two standby pulses where an error and our host's wish for one meet. The brief
  allows that. And a case is new: our host late by a bit or less. We had counted its lateness from the answers it
  gets, and this program gives them only in a hold or at the end, so the shortest hold had never been asked for. No
  rule changed. The version that gave the first score is kept as `checkers/unio_v1.py`, and the same program is scored
  with both.
- **After the round: the pages and the sweep it used.** The round worked with `docs/11`, `docs/14`, `docs/32` and
  `scripts/takeovers.py` as they were at the commits in [`MANIFEST.json`](MANIFEST.json) and in the round's own
  history. The repository has later versions of them, and [`check_round3.py`](../check_round3.py) checks the published
  bundle against the commit that published it. The chip, its instruction set, the assembler, the simulator and `escert`
  are the same.
- **After the round: the scoring scripts.** A program that makes the chip stop with a fault is now a failure and no
  longer a bench error, here and in [`judges/score.py`](../judges/score.py). No row of either round met it.
