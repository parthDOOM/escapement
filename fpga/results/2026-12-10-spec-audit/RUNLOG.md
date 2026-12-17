# FPGA bench run, 2026-12-10

Hardware was a Pico W running MicroPython 1.24.1 on COM8 and a Tang Primer 25K Dock.
The wiring test found all 26 signals on the expected GPIOs. The resumed bench ran at
a configured 25 MHz and measured 24.9844 MHz. [Wiring check](pinid.txt),
[resumed bring-up](bringup-batch-0-resume.log).

The bench used the verified v3.4 SRAM bitstream from the 4 December run, built from
`27b6e49`. The current worktree's 11 active FPGA Verilog inputs match that revision
after preprocessing for synthesis and removing comments, and the pin constraints
match byte for byte. The earlier session ended during a fresh routing attempt and
its first bring-up stopped during stage 3. The resumed run reloaded the verified
bitstream before starting again. [Chip manifest](chip.MANIFEST),
[RTL comparison](rtl-provenance.txt), [resumed load](load-chip-resume.log).

The bundle build used `spec-audit` at `e910b74` with the local audit changes.
All 91 library programs reassembled to the staged instructions and tape. The
saved Westminster prediction was reused after checking the words, tape,
configuration and certificate against the current build. Two batches of 48
bundles fit the Pico's flash. The first ran stages 0–5 and the second repeats
stages 0–2 before running stage 5. The staged files and each proof copy are
verified by SHA-256. [Bundle manifest](bundles.MANIFEST), [input hashes](inputs.sha256),
[Westminster prediction](../../tangprimer25k/results/2026-11-28-westminster/westminster.json).

## Results

**PASS. All 91 library programs matched the model and met their checked lead
bounds.** Stage 5 ran 96 bundles, including five bench fixtures. The bring-up
also passed the board, clock, reset, host-link, SRAM, pin and streaming capture
checks.

| Batch | Stages passed | Direct matches | Replay matches | Fault and lead checks only |
| --- | --- | ---: | ---: | ---: |
| 0 | 0–5 | 38 | 9 | 1 |
| 1 | 0–2 and 5 | 36 | 12 | 0 |
| **Total** | | **74** | **21** | **1** |

The `eth_trx` fixture has no digest prediction. It ran without a fault and
reported 25 ticks of lead against a 13-tick bound. Westminster halted with
digest `0x6531100e` and met its 57-tick certificate. [Batch 0 console](bringup-batch-0-resume.log),
[batch 1 console](bringup-batch-1.log), [replay verdicts](replay.log).

The merged proof contains all 96 entries. The two Pico proof files were copied
and checked before their temporary directories were removed. The Pico's root
listing and free block count matched their values before deployment.
[Raw telemetry](proof-raw.json), [checked proof](proof.json).

The 11 December equivalence run replayed this build's archived Gowin synthesis
netlist and checked the FPGA and IHP SRAM wrappers. [FPGA equivalence record](FPGA-EQUIVALENCE.md).
