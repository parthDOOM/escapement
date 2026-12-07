# Bench run, 2026-12-04 (version 3.4, firmware 91)

The order of the day's runs on the Pico W + Tang Primer 25K bench, what each left here, and
what happened between them. Times are IST. The chip bitstream is version 3.4's (`chip.fs`
sha256 `fb1d4f119f60e974…`, from `27b6e49`, `chip.MANIFEST`), the one of the 3 December run:
since `27b6e49` the RTL has changed only in comments and in assertions that exist for the
proofs alone, and an unused layout-art module was removed. The
bundles were built with `build.sh bundles`' commands on the laptop's Windows Python, WSL
being busy (`bundles.MANIFEST`). The commit the manifest names was the working branch's
before it was rebased onto the review of version 3.4, so it is not in this repository's
history; every one of the 91 programs assembles to the same image on the rebased branch. Its
"sw/firmware modified" is two uncommitted test files under `sw/tests/`, no firmware or
bundle tool. Since the 3 December run, `i2c_ctrl`, `spi_target` and `mbus_slave` changed and `puzzle_chip` (firmware 91) is new,
so this run is of all 91 library programs as they are now.

1. **Deploy** (`deploy.log`): 111 files, each checked by sha256, `puzzlebench.py` among them.
2. **Wiring check** (`load-pinid.log`, `pinid.txt`): PASS, all 26 signals on the expected GPIOs.
3. **Chip loaded** (`load-chip-1.log`). **Bring-up** (`bringup-1.log`): stage 1 FAILED, `uo_out`
   read `00000000` while rst_n was held low, where the chip shows `11111000`. The load log is
   the same as on 3 December. The chip was loaded again (`load-chip.log`) and stages 0 to 2
   passed at once; the cause of the first failure is not known.
4. **Bring-up** (`bringup.log`, `proof-raw.json` as the board wrote it): every stage PASS;
   stage 5: 73 of 95 bundles match the model's digest on the board (69 library programs,
   `puzzle_chip` among them with idle inputs, and four bench programs), 21 recorded for replay,
   and `eth_trx`, which has no prediction, without a fault within its certificate.
   **Replay check** (`replay.log`, `proof.json` with the verdicts): 21 of 21 match the model.
5. **`westminster`** (`westminster.log`, `proof-westminster.json`), its bundle of 28 November,
   whose words and tape are the current image's: PASS, digest `0x6531100e` = model, lead 57
   (cert 57). Its run rewrote the Pico's `proof.json`; stage 5's was already copied.
6. **The Pico's flash.** The puzzle's files (about 110 KB) did not fit beside the bundles
   (20 KB free), so `bundles/`, `bundles_w/` and `proof.json` were removed from the Pico, each a
   copy of a file here (the bundles verified by sha256 at deploy, `proof.json` by sha256 before
   removal). `bench.ps1 deploy` puts the bundles back.
7. **The puzzle chip** (`puzzle.log`, the console; `puzzle-judge.log`): `bench.ps1 puzzle`.
   On each image (net_589 taken as 0, then as 1), 113 sequences (18,960 clock periods) played
   into the chip by the Pico, every one as the model says before every rising edge; the
   control, 42 sequences whose reply net_589 changes, showed the image's own value each time;
   no fault, leads 1 and 1 (certificates 1 and 1), tripwires clear. The clock as played:
   shortest low phase 169 us, high 237 us, period 415 us (about 2.4 kHz; the firmware is
   rated to 9.92 us, which the simulation's timing tests check, not this bench).
   The laptop's judge (`puzzle_bundles.py judge`), which runs the model itself from the
   sequences, first FAILED with 72 differences: it paired observations with sequences by
   name, and names repeat in the set (`near_miss`, `random_board`, `raw` ...). Fixed to pair by
   order and require the names to agree (a test now covers it); on the same console it
   passes: 226 runs, none different from the model, the control in 84 of 84.

So all 91 library programs match the model on this bench and stay within their
certificates: 69 by their digest on the board, 21 by replay and `westminster` by its digest;
and firmware 91 behaves as the puzzle's chip, judged by the model, on both values of net_589.
