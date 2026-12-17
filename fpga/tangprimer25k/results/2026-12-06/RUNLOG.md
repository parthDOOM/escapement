# Bench run, 2026-12-06 (version 3.4, the puzzle chip paired)

The puzzle chip (firmware 91) after its timing fix of 6 December: both contexts paired, the
reset's tape word cleared first, and the rating restated as a period of 142 ticks (5.68 us),
a high phase of 10 (0.40 us) and a low phase of 37 (1.48 us) (`docs/26-PUZZLE-CHIP.md`, "How
the rating was found wrong"). Times are IST. The chip bitstream is version 3.4's, the one of
the 3 and 4 December runs (`chip.fs` sha256 `fb1d4f119f60e974…`, from `27b6e49`,
`chip.MANIFEST`). The bundles were built from `d365cfc` with the fix uncommitted, the
working tree of the commit that brings it; `puzzle.sha256` holds the three files' hashes. No
other program changed, so this run is of the puzzle chip alone.

1. **Chip loaded** (`load-chip.log`), 21:38, the Dock's debugger attached to WSL.
2. **Bundles** (`puzzle_bundles.py build/puzzle`), 21:39: the two images (net_589 taken as 0
   and as 1), 148 words and 201 tape words each, both contexts paired (pair mask 3) and
   certified with a lead of 1; 113 sequences, 18,960 clock periods, 42 whose reply net_589
   changes; the rated clock 142, 10 and 37 ticks.
3. **The puzzle chip** (`puzzle.log`, the console; `puzzle-judge.log`), 21:40:
   `bench.ps1 puzzle`. On each image, 113 of 113 sequences matched the model across all
   18,847 readings from the second rising edge of each sequence. All 42 control
   sequences showed the image's own value of net_589. No fault, leads 1 and 1
   (certificates 1 and 1), proof tripwires clear. The clock as
   played: shortest low phase 171 us, high 264 us, period 439 us on the first image and
   441 us on the second (about 2.3 kHz; the rating is the simulation's to check). The
   laptop's judge, running the model itself from the sequences: 226 runs, none different
   from the model, the control in 84 of 84: PASS.

So the paired program behaves as the puzzle's chip on the FPGA build of version 3.4, judged
by the model on both values of net_589, at the same leads as its certificates.
