# An RP2040 debugged, and seen to restart, 1 January 2027

The bench, FPGA image and wires of [31 December](../2026-12-31-swd-debug/RUNLOG.md): `chip.fs` SHA-256 `20bf9e1e...`,
seed 13, loaded right before, running [`swd_idcode`](../../../firmware/swd_idcode.asm) at 25 MHz. The target is a
Raspberry Pi Pico with MicroPython 1.24.1. The Pico W's files had the hashes in [`on-the-pico.txt`](on-the-pico.txt),
[`swddebug.py`](../../tangprimer25k/swddebug.py) among them.

The debugging is as on that day, with the same seeds. What is new is the end. Both cores stay halted while the script
asks the target for a reset, then each is asked whether it was reset, and at last the chip is stopped. A run passes
only if all of that is seen. Each command was `.\bench.ps1 swddebug -Port COM8 -Opts "seed=N"`.

| Run | Seed | Both cores seen to restart | Result | Exit status |
| --- | ---: | --- | --- | ---: |
| [`first.txt`](first.txt) | 1 | yes | passed | 0 |
| [`run-1.txt`](run-1.txt) | 1 | yes | passed | 0 |
| [`run-2.txt`](run-2.txt) | 2 | yes | passed | 0 |
| [`run-3.txt`](run-3.txt) | 3 | yes | passed | 0 |
| [`run-4.txt`](run-4.txt) | 4 | yes | passed | 0 |
| [`run-5.txt`](run-5.txt) | 5 | yes | passed | 0 |
| [`control.txt`](control.txt), the reset left out on purpose | 6 | no, both stayed halted | **failed**, as it has to | 1 |
| [`after-control.txt`](after-control.txt) | 7 | yes | passed | 0 |

**The target's own clock.** Before and after the runs we read how long the target had been up, over its USB port and
not over SWD ([`target.txt`](target.txt)). It was 72.0 s before run 1, and after each of runs 1 to 5 and 7 between 2.0
and 2.1 s.

**The control.** The script ran with the function that asks for the reset replaced by one that does nothing, and with
the check that `bench.ps1` makes. Neither core reported a reset. The next run found them at `0x20040002` and
`0x20041002`, in the programs that the control had left in their RAM, where every run after a reset found `0x1002be12`
and `0x184`.

These were all the runs ([`exits.txt`](exits.txt)). A lost link and a chip that does not stop were tried on a [model
of the target](../../tangprimer25k/test_swddebug.py) only, not on the boards. No recorder was on the wires.