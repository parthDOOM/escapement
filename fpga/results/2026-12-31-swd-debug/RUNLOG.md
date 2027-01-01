# Debugging both cores of an RP2040, 31 December 2026

Version 4.0 on the FPGA, the image of 28 December (`chip.fs` SHA-256 `20bf9e1e...`, seed 13, its
[manifest](../2026-12-28-bench/chip-seed13.MANIFEST)), running the library's
[`swd_idcode`](../../../firmware/swd_idcode.asm) at 25 MHz. The target is a second Pico on its three-pin debug header,
with the [wires](../../tangprimer25k/README.md#swd) of the session of 28 December. The Pico W runs
[`swddebug.py`](../../tangprimer25k/swddebug.py), which asks the chip for one access to a debug port at a time.

Each run does this, on both cores:

1. The core is halted in whatever it is running. r0 to r15 and xPSR are read, and it goes on.
2. It is halted again. A program of eight halfwords is written into its RAM and read back. The program counts in r0
   and stores each count. It takes six single steps, and after each the address, r0 and, from the first store on, the
   stored count have to be the ones the program gives.
3. It runs to the breakpoint, after a number of rounds drawn from the run's seed. The debug fault register has to
   name the breakpoint, and the address, r0 and the stored count have to be right.

Then both cores count without end and each is halted in turn. Two reads of its counter have to agree while two reads
of the other core's differ. At the end the script asks the target to reset itself. It did not look whether that
happened, but each of runs 2 to 5 found both cores outside our programs again, at the addresses of run 1, `0x1002be12`
in the flash and `0x184` in the boot ROM. After run 5 nobody looked.

The script has since been changed. It keeps both cores halted while it asks for the reset, asks each core afterwards,
tries the same after an error, and passes only if both were seen to start again and the chip was stopped. That version
ran on [1 January](../2027-01-01-swd-recovery/RUNLOG.md). "Passed" below is the verdict of the script of 31 December,
on the debugging.

| Run and seed | Rounds to the breakpoint, core 0 and core 1 | Result |
| --- | ---: | --- |
| [`run-1.txt`](run-1.txt) | 3,399 and 8,693 | passed |
| [`run-2.txt`](run-2.txt) | 3,551 and 7,107 | passed |
| [`run-3.txt`](run-3.txt) | 855 and 3,668 | passed |
| [`run-4.txt`](run-4.txt) | 975 and 1,004 | passed |
| [`run-5.txt`](run-5.txt) | 615 and 4,842 | passed |

These were all the runs. No recorder was on the wires: sigrok's reading of them is from
[28 December](../2026-12-28-bench/RUNLOG.md).
