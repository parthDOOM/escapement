# v3.4.1 FPGA regression

13 December 2026. The bench used a Tang Primer 25K Dock and a Pico W on the original
host-link and display wiring. The [48 MHz FPGA bitstream](chip.MANIFEST) came from
the local USB full-speed sign-off build. The bitstream hash and all eleven FPGA RTL
input hashes matched the manifest. The RTL inputs matched `usb-full` at `2a59ae3759a468089184d12801f34e15b4246f16`.
The manifest's `repo` line, `938078b`, is the commit of the private sign-off snapshot the
build ran from; it is not in the public history, so the hashes above are what tie the
bitstream to `2a59ae3`.
The Pico passed a host-link check and a short SRAM check with its PWM set to 48 MHz.
[RTL hashes](rtl-hashes.log) · [SRAM load](load.log) · [48 MHz bring-up](bringup-48mhz.log)

At 25 MHz, the full SRAM test passed. The first GPIO check failed on the four pins
linked by the measured-I2C bridges. A weak-pull check confirmed that uio[2] tracked
uio[6] and uio[3] tracked uio[7]. After removing the bridges, both pin banks passed
input and output checks. STOP released the pins, and the host read all 16 edges from
an eight-word streaming capture ring. The measured core clock was **24.9969 MHz**.
[Memory and first pin check](bringup-25mhz.log) · [Coupling check](j6-weak-pull.log) ·
[Pin and capture rerun](bringup-pins-25mhz.log)

## Firmware

**All 91 library programs matched the model and met their certified lead bounds.**
The bench ran 96 bundles in two batches of 48. All 96 assembled images, configuration
words, initial tape contents and certificates matched the 10 December audit bundles
when checked against the current branch. Their saved digest predictions, including
Westminster's, were reused. The 21 replay cases were judged with the current Python
model. Both uploads and proof copies were checked by SHA-256. The Pico's file listing
and available blocks matched before deployment and after cleanup.
[Bundle verification](check-bundles.log) · [Bundle hashes](bundles.sha256) ·
[Batch 0](bringup-batch-0.log) · [Batch 1](bringup-batch-1.log)

| Check | Result |
| --- | ---: |
| Direct digest matches | 74 |
| Model replay matches | 21 |
| Fault and lead check only, `eth_trx` fixture | 1 |

[Batch 0 raw proof](proof-batch-0.json) · [Batch 1 raw proof](proof-batch-1.json) ·
[Combined telemetry](proof-raw.json) · [Checked proof](proof.json) · [Replay verdicts](replay.log)

Full-speed USB host enumeration, HID reports and connector measurements are a
separate bench session planned for 18 December or later.

## OLED Pong

The four-context OLED Pong image ran on the same FPGA and SSD1306 wiring at 25 MHz.
The Pico loaded and verified all 1,024 program words and 256 tape words in 32-word
blocks. The test used FPGA state and I²C acknowledgements. The title queues drained,
a button press ran the countdown and started the game, and an up press moved the
left paddle from 40 to 26. At step 380 the score was 0–0. Esc returned to the title and
both queues drained. The OLED reported zero NACKs, and the FPGA's first-fault register
and proof tripwires read zero. The host stopped the core after the title redraw. The
Pico's file listing and free flash blocks matched the pre-run baseline.
[OLED Pong run](oled-pong.log)

## DOOM console

The Pico W ran the same shareware console UF2 as the 3 December bench
(SHA-256 `40cb989e74ac9cfafa373c0ae4607ad07620107e2597857b2984bc884a0a99cf`).
The first boot reported `0xFF` on the FPGA host link during image loading.
After reloading the verified v3.4.1 SRAM bitstream and restarting the Pico,
the 25 MHz bench passed the 65-second console smoke run with scripted input.
In 31 status reports, the console reached **765 OLED frames**, 780 I2C bursts
and **170,458 audio words**, with zero I2C errors, lost frames or dropped
audio words. FPGA telemetry counted 175 PWM edges per millisecond in the last
report. The checks used console and FPGA telemetry for the display and digital
audio paths, and the run was verified at the bench. The Pico's full flash was restored and its SHA-256 matched the
pre-run backup. [DOOM console log](doom-console.log)

## Measured I2C

The v3.4.1 FPGA ran the three certified bundles at 50 MHz using the same SSD1306
probe record as the 11 December run. All three Pico bundle hashes matched the current
assembly. The jumper check passed after correcting the two crossed J6 bridges.
The late-data and clock-stretch cases returned `0xA5` with the expected target report
and final NACK. The timeout returned IRQ code `0xEE` with the pending bit set and no
reply. Both wires returned to idle, no context faulted, and every observed lead met
the two-tick certificate. [Bench and judge log](i2c-measured.log)

Four independent wire captures decoded `84 40 5A`, repeated START, then `85 A5`
with a final NACK. The capture used the observed analyser mapping, GP2 for SDA and
GP3 for SCL. The initial 50 MS/s late-data trace read 900 ns at 20 ns resolution.
Two complete 100 MS/s repeats put that lag at 890 and 880 ns, respectively, against
a 900 ns limit including one 10 ns sample of uncertainty. The stretch captures used
50 MS/s to cover the full transfer. The shortest target setup was 400 ns. Across
the four complete captures the shortest SCL low, high and period were 1.95, 0.84
and 2.83 us. The FPGA was stopped with zero proof tripwires and both bus lines
idle. [Wire results and raw capture hashes](i2c-measured-witness.json)

The four captures are in [`i2c-captures/`](i2c-captures/), numbered in the order they
were taken, byte for byte the files the witness's SHA-256 values name. Each holds the
sample rate and one 0/1 level per sample for SDA and SCL, from 1,000 samples before the
trigger: 76,000 samples each, 0.76 ms at 100 MS/s and 1.52 ms at 50 MS/s.
`measured_transfer()` and `measured_violations()` in
[`probewitness.py`](../../tangprimer25k/probewitness.py) turn each into its witness entry.
