# v3.4.1 release FPGA regression

18 December 2026. The Tang Primer 25K Dock and Pico W used the regular bench wiring.
The freshly built bitstream used RTL from `ce3139c`, including the core timing fixes
after the 13 December run. All eleven input hashes, the constraints and the bitstream
matched the [build manifest](chip.MANIFEST). The router reported 57.99 MHz maximum,
with 0.000 ns clock skew and no hold flags, for a 25 MHz build.

The first reset probe read all J5 outputs low with both the new and the December 13
bitstream. The wiring bitstream then identified all 26 signals at their expected GPIOs.
After reloading the release bitstream, reset and host SPI passed, the measured clock
was 25.0094 MHz, and full SRAM and both pin-bank checks passed. The host read all 16
streamed edges through the eight-word capture ring. The initial reset failure did
not recur on the successful load. [Wiring](pinid.txt) · [Bring-up](bringup-25mhz.txt)

All 91 library programs matched the model and met their certified lead bounds.
Of 96 total bundles, 74 matched directly on the board and 21 matched by offline replay.
The remaining `eth_trx` fixture passed its fault and lead checks. The bundle builder
regenerated the library and fixture predictions at the release commit and reused
Westminster's saved model digest after confirming that its assembled words, configuration,
initial tape and certificate were identical. `wiegand_rx` was the only bundle with
different instruction words from December 13. The Pico listing and flash free-block
count matched before and after both batches.
[Bundle hashes](bundles.sha256) · [Batch 0](bringup-batch-0.txt) · [Batch 1](bringup-batch-1.txt) ·
[Replay](replay.txt) · [Checked telemetry](proof.json)

Two deliberate refusal cases matched the model's fault reason, tick, PC and digest.
The unowned write faulted at tick 15 and the late write at tick 35. Both left their
watched pins undriven and recorded zero proof tripwires. [Refusal controls](refusal-25mhz.txt)

The physical measured-I²C, DOOM, OLED Pong and 48 MHz smoke results have their own
[December 13 record](../2026-12-13-v341-regression/RUNLOG.md). This run used the regular
wiring for firmware regression and the refusal controls. USB enumeration and Ethernet
cable runs use separate fixtures.
