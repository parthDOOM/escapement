# Changes to the plan

The rules, the briefs and the pool stay as they were published on 31 December 2026, and so do their hashes. What was
done differently is listed here, under the day it was decided. This page was published with the results.

- **31 December 2026, before the draw: a second session writes the checkers and the programs.** The
  [rules](README.md#what-this-cannot-show) say that one session of an AI assistant drafts the briefs, the checkers and
  the programs. That session drafted the briefs. The checkers and the programs are left to another one that has not
  worked on this project before. It works in a separate copy of the repository, with the published versions of the
  files in [`MANIFEST.json`](MANIFEST.json). Whoever writes a program still writes its checker too, so that limit
  stands.
- **31 December 2026, before the draw: the harness.** `checkers/score.py` and `checkers/rtl.py` are the
  [second judges'](../judges/README.md) scripts for this folder. `COSIM_CASES=round3` runs the cases on the chip's
  Verilog.
- **1 January 2027, after the draw: the checker of `ds1302` corrected before there was a program.** Its hashes had been
  committed. It rejected a bit that begins on IO just after CE has fallen, even when IO is free again within the 2 µs
  the brief allows. No device can avoid that. The committed version is kept as `checkers/ds1302_v1.py`, and the first
  hand-in is scored with both.
- **1 January 2027: a case of the checker of `ds1302` corrected after the first score.** In one case our host's word came
  too late for the checker to judge the run at 47 MHz, and the row was *incomplete*. We made the pause before it longer.
  No rule changed. The version that gave the first score is kept as `checkers/ds1302_v2.py`, and the same program is
  scored with both.
