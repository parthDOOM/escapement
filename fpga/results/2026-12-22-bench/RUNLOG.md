# The benches on version 3.4.1, 22 December 2026

One bench session ran the hardware benches of the Tang Primer 25K Dock and the Pico W, one after
another, on the version 3.4.1 release bitstream. The logic-analyser bridge (SUMP, for PulseView)
was not among them: it last ran on version 3.2, on [28
November](../../tangprimer25k/results/2026-11-28-sump/README.md). The session covered wiring,
bring-up, all 91 library programs, the refusal controls, learning, the puzzle chip,
`load_checked` over the real host link, held-out round 1, OLED Pong, the DOOM console, probing,
measured I²C, the controller compiled from the I²C contract, the connector replay, SWD, live
reload of one package while another runs, SPI targets on the wire, USB at low and full speed,
and Ethernet. Every item passed. Several passed only after a fault in the bench's own circuit or
harness was found and fixed; each is described where it happened, and every attempt's files are
kept.

The repository was at `c40f133` (branch `i2c-contract`). Times are IST. Every file named
below is in this folder; `SHA256SUMS` lists them all. Local directory names in the logs are
replaced by placeholders (`<bench>`, `<repo>`, `<local>`, `<python>`, `<home>`,
`<bench-archive>`), the laptop's MAC address by `LAPTOP-MAC`, the addresses in frames with a
bad checksum by `xx:xx:xx:xx:xx:xx`, line endings are LF, and the few notes typed into the
logs by hand during the run (lines starting `---`) no longer name who made a wiring change;
nothing else in the files changed. Raw captures, binary traces and flash images are not in
the repository; `NOT-INCLUDED.sha256` gives the SHA-256 of each, and of two consoles with their
original CRLF line endings (the checksum lists in `reload/` name those). Three files describe the
bitstream rather than the run: `chip-pnr.log` and `clkskew.txt` are the release build's own
place-and-route log and clock-skew check, and `hierarchy.json` is
`fpga/tangprimer25k/hierarchy.sh` run on 22 December at `c40f133`, whose RTL inputs equal the
build's.

| Part | Identity |
| --- | --- |
| Host | Raspberry Pi Pico W (RP2040), MicroPython 1.24.1 |
| Chip | Tang Primer 25K Dock, loaded by `openFPGALoader -b tangprimer25k` |
| Outside recorder | a second Pico running gusmanb LogicAnalyzer, read by TerminalCapture 6.0.0.1 |
| Bitstream | the 18 December release build, `chip.fs` `1d004ab3d8f48038d9c83f039437f7dde7359bb446638f64425882e21ce0e21f` ([manifest](chip.MANIFEST)) |
| Bundles | the 18 December set; all 98 files match [`bundles-2026-12-18.sha256`](bundles-2026-12-18.sha256) on the laptop and again on the Pico |

No RTL input changed after the release build: the eleven RTL inputs hash to the manifest's
values, and `git diff ce3139c c40f133 -- firmware/ sw/escasm sw/esciss sw/escert sw/rp2350`
is empty, so the 18 December bundles still apply.

## Summary

| # | Bench | Result |
| --- | --- | --- |
| 1 | wiring (`pinid.fs`) | PASS: all 26 signals on the expected GPIOs |
| 2 | bring-up stages 0–4, 25 MHz | PASS: chip clock 25.0063 MHz |
| 3 | every library program (stage 5, 96 bundles) | PASS: 91 of 91 library programs match the model and their certificates |
| 4 | refusal controls | PASS: both refused where escert and the model say |
| 5 | offline replay judge | PASS: 21 of 21 |
| 6 | learned on the bench | PASS: 8 of 8 frames received; rc-switch reads the learned transmitter's word |
| 7 | the puzzle chip | PASS: 113 of 113 sequences on each image; control 42 of 42 on each |
| 8 | `load_checked` over the real host link | PASS: one admission, four refusals that send no frame |
| 9–10 | held-out round 1 on the bench | PASS 7 of 7, on attempt 3 (two failed attempts: the analyser's input pull-downs) |
| 11 | OLED Pong | PASS |
| 12 | DOOM console | PASS: 65 s, 0 dropped, 0 errors, 0 lost |
| 13 | probing: PIO ground truth and an SSD1306 | PASS |
| 14 | probing the chip's own emulator, with an outside recording | PASS |
| 15 | measured I²C, hand-written controller | PASS, with the outside witness |
| 16 | I²C controller compiled from the contract | PASS on the chip; the outside witness could not establish one bench-target limit |
| 17 | connector replay of the I²C timeout boundary | PASS: both guards hold |
| 18 | SWD: the chip debugs an RP2040 | PASS: both cores; the control fails as it must |
| 19, 21 | live reload of one package while the other runs | PASS: four reloads of the SPI context, I²C package served every command |
| 20 | SPI READ targets on the wire, modes 0 and 3 | PASS: 8 of 8 at 8 addresses; every control fails |
| 22 | back to normal wiring | PASS |
| 23 | USB low-speed keyboard | PASS 6 of 6 |
| 24 | USB full-speed keyboard types a line | PASS 6 of 6 |
| 25 | Ethernet (10BASE-T) | PASS: transmit 20 of 20 (three runs); receive 32 of 32 good; ping 9 of 10; UDP echo 19 of 20 |
| 26 | Pico W flash cleaned | its listing and free blocks equal the session's start |

## 1. Wiring, 07:24 — PASS

`pinid.fs` loaded ([load-pinid.log](load-pinid.log)), then `pinid.run()` on the Pico:
`WIRING: PASS, all 26 signals on the expected GPIOs` ([pinid.log](pinid.log)). The USB
attach of the Dock's debugger to WSL needs a running WSL session; one was kept open for the
whole bench.

## 2. Bring-up stages 0–4 at 25 MHz, 07:24–07:26 — PASS

`bringup.run(io=barepico.open_io(sys_hz=125000000), stages=[0,1,2,3,4], proof=None)`
([bringup-25mhz.log](bringup-25mhz.log)):

| Stage | Result |
| --- | --- |
| 0 board and project | RP2040, SDK bare-pico, shuttle fpga |
| 1 clock and reset | PWM 25,000,000 Hz from a 125 MHz system clock; `uo = 11111000` in and after reset; uio released |
| 2 host link | STATUS `0b 00 0f 00`; one pin write 36,318 ns; SCK half period about 67.8 µs (fast) and 323 µs (slow) |
| 3 memories | data lines at 2 addresses, 4 patterns × 256 words in the four program pages and the tape; spaces independent; tape reads during a run |
| 4 pins and clock | uio[7:0] toggle as driven; chip clock 25.0063 MHz from a 25,000-tick period; STOP releases pins; all 8 inputs; bank B 5 outputs and 5 inputs; streaming capture, 16 edges through the 8-word ring |

## 3–5. Every library program, refusal, replay, 07:26–07:40 — PASS

[`bench.py`](bench.py) (the 18 December driver with today's folders) copied each batch of 48
bundles into a temporary Pico folder, ran stage 5 with `keep_going=True`, copied the proof back
and checked its hash, and removed the folder ([deploy-batch-0.log](deploy-batch-0.log),
[bringup-batch-0.log](bringup-batch-0.log), [bringup-batch-1.log](bringup-batch-1.log),
[run-firmware.log](run-firmware.log)).

| Batch | Result |
| --- | --- |
| 0 | 38 of 48 match the model and their certificates; 9 within their certificates, recorded for replay; `eth_trx` (no prediction) runs without a fault within its certificate |
| 1 | 36 of 48 match; 12 within their certificates, recorded for replay |

[`judge.py`](judge.py) then ran each of the 21 replay records on the model to the chip's
digest: 21 of 21 match. Over the 96 bundles: library steady 66, replay 21, halt 4; fixtures
steady 3, halt 1, none 1; no digest mismatch; every certificate CHECKED and every observed
lead at or above its bound. **All 91 library programs pass**, as on 18 December
([proof.json](proof.json), [proof-batch-0.json](proof-batch-0.json),
[proof-batch-1.json](proof-batch-1.json)).

The two refusal controls ([refusal-25mhz.log](refusal-25mhz.log)):

| Bundle | escert | The chip | The model | Digest | Pins | Tripwires |
| --- | --- | --- | --- | --- | --- | --- |
| `refuse_owner` | REFUTED, OWNER at pc 3 | ADMIT OWNER, ctx 0, pc 3, tick 15 | the same | `0xc7b0c24e` = model | none driven | 0 |
| `uart_tx_late` | REFUTED, PAST at pc 8 (lead −14) | ADMIT PAST, ctx 0, pc 8, tick 35 | the same | `0x56b72a7a` = model | none driven | 0 |

The Pico's listing and free flash blocks were the same before and after
([pico-before.txt](pico-before.txt), [pico-after.txt](pico-after.txt)).

## 6. Learned on the bench, 07:40–07:43 — PASS

The PT2262 recording `sw/tests/data/sigrok/pt2262_abcd.sr` was played into the chip, which
captured it; the laptop learned the protocol from the chip's capture and wrote a transmitter
and a receiver; both were loaded and judged ([learn.log](learn.log), files in
[`stage/learn/`](stage/learn/)).

| Step | Result |
| --- | --- |
| capture | 4 frames on uio[2], 201 records |
| learn | pulse width, 25 bits, idle low; zero 290 µs mark / 970 µs space; one 920 / 340 µs; gap 9,817 µs; decodes to the recording's 4 words |
| programs | transmitter 23 words on uio[3], CHECKED, lead ≥ 9; receiver 67 words on uio[2], CHECKED |
| receive | 8 of 8 frames pushed as their own word |
| transmit | `0x0a8888` sent twice, 43 marks timed |
| judge | the learned model reads `0xa8888`; rc-switch, an outside decoder built in the `make rerun` container, reads `0x111150` (24 bits), the same bits in its order |

The first attempt, through `mpremote mount`, ran out of Pico RAM reading the tape; the run
was repeated as `bench.ps1 learn` runs it, with the files copied to the Pico and checked by
SHA-256. The temporary folder was removed afterwards ([pico-after-learn.txt](pico-after-learn.txt)).

## 7. The puzzle chip, 07:43–07:44 — PASS

`puzzle_bundles.py` built both images (148 words, 201 tape words, contexts 0 and 1 CHECKED,
lead 1) and 113 sequences, 42 of which differ when `net_589` is 1 ([puzzle-build.log](puzzle-build.log)).

| Check | `puzzle_chip` (net_589 = 0) | `puzzle_chip_float1` (net_589 = 1) |
| --- | --- | --- |
| sequences as the model says before every rising edge | 113 of 113 | 113 of 113 |
| control: the 42 sequences whose reply depends on net_589 show the image's value | 42 of 42 | 42 of 42 |
| fault, leads, tripwires | none; min lead 1 (bound 1); 0 | the same |

The laptop judge, which runs the model itself from the sequences, found 226 runs, none
different from the model, control 84 of 84 ([puzzle-judge.log](puzzle-judge.log),
[puzzle-console.log](puzzle-console.log)).

## 8. `load_checked` over the real host link, 07:44 — PASS

[`loadchecked_bench.py`](loadchecked_bench.py) runs `escproof.load_checked`, unchanged, on the
laptop, with a `protocol.Host` whose every frame goes over the Pico W's REPL and its
`bringup.Link` into the chip; the proxy counts frames ([loadchecked.log](loadchecked.log),
[loadchecked.json](loadchecked.json)).

| Case | Result | Frames |
| --- | --- | ---: |
| `uart_tx` with its 25 MHz certificate | admitted; 20 words loaded and read back; START; context 0 halted, its expected end; no fault | 5 + run/status |
| `biss_c` with no certificate | refused: no certificate | 0 |
| `uart_tx`, certificate with the state at one PC removed | refused by the kernel: "PC 9: successor 10 has no certified state" | 0 |
| `uart_tx` with `nec_rx`'s certificate | refused: bound to a different image | 0 |
| `uart_tx`'s 25 MHz certificate, board declared 50 MHz | refused: declared clock differs from the board's | 0 |
| afterwards | READ_IMEM 0..19 equals `uart_tx`'s words | — |

Each refusal sent nothing to the chip, which still held the admitted image. The first
attempt ran out of Pico RAM importing `bringup` through a mount; the runner then used the
Pico's own copies (byte-identical).

## 9–10. Held-out round 1 on the bench, 07:58–08:18 — PASS 7 of 7

`fpga/tangprimer25k/heldoutjudge.py`, unchanged, through
[`heldout_driver.py`](heldout_driver.py), which only prefixes the judge's first command with a
change into a temporary Pico folder. The seven bundles of 18 December were copied there and
checked by SHA-256 ([heldout-deploy.txt](heldout-deploy.txt), [heldout-local.txt](heldout-local.txt)).
The outside recorder's channel 0 was on uio[0] and channel 1 on uio[1].

**Attempts 1 and 2 failed** the same way ([heldout-attempt1/](heldout-attempt1/),
[heldout-attempt2/](heldout-attempt2/)): `snes_pad` passed, but `spdif_tx` and `ps2_host`
triggered before the run, `dht22` replied `0xffff0002` (the ISS `0xffff0001`), `biss_c`
replied `0x4, 0x0` (the ISS `0x2, 0x0`) with SL edges the ISS does not have, and `mbus_slave`'s
mailbox stayed full. The diagnosis ([biss-probe.txt](biss-probe.txt),
[coupling-test-1.txt](coupling-test-1.txt), [pinid-2.log](pinid-2.log)): the wiring check
passed with no bridge and there was no resistive path between nets, but in the `biss_c`
capture SL was a full-swing copy of MA about 4 ns behind on every edge. With the recorder's
lead on uio[1] unplugged, `biss_c` answered `0x2, 0x0` three times of three; with it plugged
in, `0x4, 0x0`. The recorder's inputs pull their nets down against the Pico W's equally weak
internal pull-up, so each recorded net idled near the logic threshold and coupled edges
flipped it. This is the bench's circuit, not the chip.

**Attempt 3** added an external pull-up from each recorded net to 3.3 V (its value was not
recorded). Both lines then read high 2,000 of 2,000 times against the Pico W's pull-down, and
the wiring check passed again ([pinid-3.log](pinid-3.log)). Results
([heldout-console-3.log](heldout-console-3.log), [heldout/heldoutjudge.log](heldout/heldoutjudge.log)):

| Program | Result |
| --- | --- |
| `spdif_tx` | PASS: sigrok `spdif`, 2 valid samples in 378 sub-frames, both captures |
| `dht22` | PASS: `0xffff0001` (no response), as the ISS |
| `snes_pad` | PASS: `0x0` |
| `biss_c` | PASS: `0x2, 0x0` (no ACK, no data), as the ISS |
| `ps2_host` | PASS: `0x80000002` (no device clock) |
| `mbus_slave` | PASS: the Pico W as master; 20 characters sent, 28 answered; reply delays 22.0 and 22.0 bit times |
| `microwire_93c46` | PASS: EWEN, WRITE 0x05 0x1234, READ 0x05, each captured twice (CS and SK, then DI and SK, with a third pull-up on uio[2]) and merged on SK; ISS and sigrok `microwire` with `eeprom93xx` agree ([heldout/heldoutjudge-halfA.log](heldout/heldoutjudge-halfA.log)) |

Each capture is judged against the ISS (every edge within two samples plus 100 ppm), the
protocol's limits, and sigrok where it has a decoder, each with a one-pulse-inverted control
that must fail. The eighth held-out program, the 1553B terminal, makes no edge without a bus
controller and is judged by its digest in item 3.

## 11. OLED Pong, 08:24 — PASS

An SSD1306 on uio[2] (SCL) and uio[3] (SDA). The image from today's checkout equals the
13 December bundle (679 program words, 175 tape words), so the 13 December runner was reused
([pong/](pong/), [pong-files.sha256](pong-files.sha256)). All 1,024 program words and 256 tape
words written and verified; 0 OLED NACKs; the game started after the countdown; the paddle
command moved the left paddle from 40 to 24; 381 steps of play; Esc returned to the title; no
fault, no tripwire: `OLED PONG BENCH PASS` ([oled-pong.log](oled-pong.log)).

## 12. DOOM console, 08:25–08:31 — PASS

The Pico W's whole 2 MiB flash was backed up first, each 8 KiB chunk checked by the SHA-256 the
Pico computed ([doom/backup.log](doom/backup.log), [pico_flash_backup.py](pico_flash_backup.py)),
then the DOOM console firmware (`doom_console_with_wad.uf2`, `40cb989e…a99cf`, the one of 3 and
13 December) was flashed ([doom/flash.log](doom/flash.log)). A 65-second scripted run (enter a
game, move, fire): 32 status lines, every one with 0 dropped, 0 errors and 0 lost; final
status 181,418 sound words to the chip, panel 817 frames in 832 I²C bursts
([doom/doom-console.log](doom/doom-console.log)). The Pico was then restored and its flash
hash equals the backup's ([doom/restore.log](doom/restore.log)).

## 13. Probing a device, 08:31–08:32 — PASS

`probe_bundles.py` built 10 bundles, each CHECKED ([probe/build.log](probe/build.log)).

| Run | On the Pico | Laptop judge |
| --- | --- | --- |
| PIO ground truth, 25 MHz: the Pico's PIO target acknowledges SCL low ≥ 1,200 ns, then ≥ 600 ns | low 29 ticks (1,160 ns), sharp; low 14 ticks (560 ns), sharp; 15 apart as set | the same, PASS ([judge-pio](probe/judge-pio.log)) |
| SSD1306 at 0x3C, 50 MHz | low 2 ticks (40 ns), accepts the lowest; high 11 ticks (220 ns), fuzzy; setup 2 ticks (40 ns), sharp; hold 1 tick, accepts the lowest | the same, PASS ([judge-ssd1306](probe/judge-ssd1306.log)) |

## 14. Probing the chip's own emulator, with an outside recording, 08:46–08:48 — PASS

Two J6 bridges join uio[2] to uio[6] (SCL) and uio[3] to uio[7] (SDA); the wiring check
reports exactly those bridges ([pinid-7.log](pinid-7.log), [wiring-c2-check.txt](wiring-c2-check.txt)).
The emulator, on context 1, answers 0x3D under set rules:

| Quantity (rule) | Threshold found |
| --- | --- |
| high, rule 10 / rule 20 | 22 ticks / 32 ticks, fuzzy; 10 apart, set 10 apart |
| setup, rule 2 / rule 12 | 3 ticks, sharp / 14 ticks, fuzzy; 11 apart, set 10 apart |
| hold, no rule | accepts the lowest |
| low, no rule | accepts the lowest |

Probe and judge PASS ([probe/probe-emu.log](probe/probe-emu.log), [probe/judge-emu.log](probe/judge-emu.log)).
The outside recording at 50 MS/s, at each high rule's threshold and one value below, shows the
acknowledgement on the wire agreeing with the chip's report 4 of 4 ([probe/witness-emu.log](probe/witness-emu.log)).

## 15. Measured I²C, hand-written controller, 08:48–08:49 — PASS

The bundles are byte-identical to the 13 December ones. 50 MHz core clock
([measured/](measured/)).

| Case | Chip | Wire (50 MS/s) |
| --- | --- | --- |
| late-data | reply 0xA5; target 0x405A and the final NACK; no fault; leads 8 and 2 (bounds 2, 2) | `84 40 5A`, Sr, `85 A5` NACK; SCL low ≥ 1,940 ns, high ≥ 820 ns, period ≥ 2,780 ns; target lag ≤ 880 ns |
| stretch | the same | the same bytes; the stretch lag 100,960 ns |
| timeout | no reply; IRQ 0x1EE; no fault; bus idle | — |

Probe, judge and witness PASS.

## 16. The I²C controller compiled from the contract, 08:49–08:50 — PASS on the chip

[`contract_i2c_bundles.py`](contract_i2c_bundles.py) puts the controller that `esccontract`
compiles from `contracts/i2c-measured-50mhz.yaml` on context 0 and the measured bench's target
on context 1; each image CHECKED; on the ISS it gives the hand-written controller's three
outcomes exactly ([contract-i2c/](contract-i2c/)).

| Case | Chip (Pico and laptop judge: PASS) | Wire (50 MS/s) |
| --- | --- | --- |
| late-data | reply 0xA5; target 0x405A and the final NACK; leads 1 and 2 (bounds 1, 2) | `84 40 5A`, Sr, `85 A5` NACK; SCL high ≥ 640 ns, low ≥ 2,040 ns, period ≥ 2,700 ns (contract minima 600, 1,760, 2,500) |
| stretch | the same | the same; stretch lag 100,960 ns |
| timeout | IRQ 0x1EE, no reply, no fault | — |

The witness's verdict is FAIL on one check, kept as it gave it: "late-data: target lag does
not establish the 900 ns maximum". It checks the bench *target*, not the controller. On the
ISS ([lag_check.py](lag_check.py), [contract-i2c/lag-check.txt](contract-i2c/lag-check.txt)) the
target's largest SDA change after an SCL fall is 44 ticks (880 ns) with the hand-written
controller and 45 ticks (900 ns) with the compiled one: its SCL falls meet the target's
polling one tick later, so the fixture's deliberately late answer lands exactly on Fast-mode's
900 ns limit, which a 20 ns sample cannot establish. The chip matched the model.

## 17. Connector replay of the I²C timeout boundary, 08:52–08:53 — PASS

`i2c_connector_replay.py`: six trials, each both contexts CHECKED and byte-identical to the
20 December plan's; recorder at 100 MS/s ([connector/](connector/)).

| Trial | Hold (ticks) | ISS | Required | Connector | Added SCL low on the wire |
| --- | ---: | --- | --- | --- | ---: |
| unstretched | 0 | complete | complete | complete | 0 |
| below-guard | 4,920 | complete | complete | complete | 98,400 ns |
| envelope-edge | 4,997 | complete | record | timeout | 99,940 ns |
| last-match | 4,999 | complete | record | timeout | 99,990 ns |
| first-timeout | 5,000 | timeout | record | timeout | 100,010 ns |
| above-guard | 5,080 | timeout | timeout | timeout | 101,630 ns |

Both guards hold. The added low equals the hold × 20 ns within the sampling. On the physical
connector the boundary lies between 4,920 and 4,997 ticks: the likely cause is the SCL rise
through the pull-ups and wiring, which the ideal model takes as instant; the recorder sees logic
levels only, so the rise itself was not measured.

## 18. SWD: the chip debugs an RP2040, 09:05–09:09 — PASS

The chip drives the recorder Pico's own debug port: SWCLK on uio[4], SWDIO on uio[5]
([swd/](swd/)). The first attempt read ACK 7 (no answer) on every session; its recording, set
beside the 17 November one, showed the two lines exchanged at the breadboard. With them
swapped:

| Run | What the chip read | Result |
| --- | --- | --- |
| core 0 (TARGETSEL 0x01002927) | DPIDR 0x0BC12477; DLPIDR 0x00000001; AHB-AP IDR 0x04770031; boot ROM word 0x0301754D (RP2040-B2) | PASS |
| core 1 (TARGETSEL 0x11002927) | the same, DLPIDR 0x10000001 | PASS |
| control (TARGETSEL 0x21002927) | no port answers (ACK 7) | fails, as it must |

sigrok's `swd` decoder read every access after the wake-up off the wire as the chip had it,
each ACK OK, every SWCLK phase ≥ 640 ns less a sample; the control with one SWDIO pulse
inverted decodes to 0x0bc12077 and fails ([swd/judge-2.log](swd/judge-2.log)).

## 19 and 21. Live reload of one package while the other runs, 09:11–09:44 — PASS

[`reload/reload_bench.py`](reload/reload_bench.py) with [`reload/reloadhost.py`](reload/reloadhost.py)
on the Pico, at 50 MHz ([reload/plan.json](reload/plan.json)): context 0 runs the I²C controller
compiled from `contracts/i2c-measured-50mhz.yaml`, context 1 the bench target (through the J6
bridges), context 2 the SPI READ target compiled from the SPI contracts (bank B). Both
deployments, with the SPI target in mode 0 and in mode 3, are escert CHECKED on all three
contexts, and `plan_reload` accepts replacing context 2 either way (79 words).

Each run: load with read-back, START, then five rounds of one I²C command, recorded at 50 MS/s,
and three SPI READs by the Pico W. In the reload run, between rounds, context 2 is checked at its
idle point and replaced live (CTX_STOP, WRITE_IMEM, CTX_START), mode 0 → 3 → 0 → 3 → 0. A
control run does the same without reloading.

Attempts 1–3 did not reach a verdict (files in `reload/`): the Pico ran out of RAM parsing the
deployment's JSON (now a binary image loaded in 32-word blocks, each read back); the bench
target halts after one transaction (now restarted before each command); and tick-for-tick
equality between rounds is not to be expected on the bench, so each round is judged by its bytes
and the contract's clock minima, with the control run giving the spread. Attempt 4 passed, but
its SPI tape was constant (every byte 0xA5: the generator was re-created for every byte), so
it did not show the SPI target using the address sent. It was rerun with a tape of 167 distinct
bytes as attempt 5 ([reload/reload_bench5.py](reload/reload_bench5.py)):

| | Control, no reload | Four live reloads |
| --- | --- | --- |
| I²C replies | 5 of 5: 0xA5, target 0x405A and the final NACK | 5 of 5, the same |
| SCL on the wire (contract minima 600 / 1,760 / 2,500 ns) | high ≥ 640, low ≥ 2,040, period ≥ 2,700 ns | the same |
| START to STOP over five rounds | spread 780 ns | spread 1,260 ns |
| SPI READs equal to the tape | 15 of 15, mode 0 | 15 of 15, in the mode the context ran after each reload |
| reloads | — | 4; context 2 found at its idle wait each time; 79 words each; about 699 ms over the bit-banged host link; running, no host error, no fault after each |
| end | no fault, no tripwire | no fault, no tripwire |

The reloads land between I²C transactions (a host frame takes milliseconds, a transaction about
139 µs); a replacement during a transaction is covered by the ISS experiment
(`eschost.reload_experiment`), not by this bench ([reload/result-5.json](reload/result-5.json),
[reload/result-noreload-5.json](reload/result-noreload-5.json)).

## 20. SPI READ targets on the wire, modes 0 and 3, 09:23–09:28 — PASS

[`reload/spi_wire.py`](reload/spi_wire.py): the same deployment images, the recorder on SCK and
MISO at 12.5 MS/s, four two-byte READs per mode at addresses drawn from a seed, judged on the
wire alone against `contracts/spi-read-mode{0,3}-50mhz.yaml` ([reload/spi-wire.json](reload/spi-wire.json)).

| Mode | Address | Tape | Pico read | Wire | Min after a rise | Min before a rise | Control |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | 0x29 | A0 EE | A0 EE | A0 EE | 97,840 ns | 175,440 ns | fails |
| 0 | 0xF8 | 7B A6 | 7B A6 | 7B A6 | 97,840 ns | 172,800 ns | fails |
| 0 | 0x85 | 1F 61 | 1F 61 | 1F 61 | 97,360 ns | 173,440 ns | fails |
| 0 | 0x12 | 3F 72 | 3F 72 | 3F 72 | 95,360 ns | 173,840 ns | fails |
| 3 | 0x00 | A5 4D | A5 4D | A5 4D | 96,400 ns | 174,320 ns | fails |
| 3 | 0x4A | 21 1F | 21 1F | 21 1F | 99,760 ns | 171,520 ns | fails |
| 3 | 0xF0 | 47 DE | 47 DE | 47 DE | 99,280 ns | 177,040 ns | fails |
| 3 | 0xBF | 0E 0E | 0E 0E | 0E 0E | 94,880 ns | 176,960 ns | fails |

In both modes the target sent the tape's bytes at the address sent and moved MISO only at the
SCK falls, never near a rise. The margins show the target at the Pico W's pace (an SCK period of
about 200 µs), not at the contract's 400 kHz limit. Two earlier attempts had too short a
recording window and exposed the constant tape of item 19.

## 22. Back to normal wiring, 10:02–10:04 — PASS

`WIRING: PASS, all 26 signals on the expected GPIOs`, no bridge ([pinid-8.log](pinid-8.log)).

## 23. USB low-speed keyboard, 10:18–10:22 — PASS 6 of 6

The README's circuit; `bench.ps1 usb` ([usb/](usb/)): the laptop draws a six-digit number,
`usb_hid` runs at 24 MHz, the Pico switches the pull-up on, and the run passes only if the
window receives exactly the line. Run 1 failed with no USB traffic: one wire of the circuit was
on the wrong side of a 27 Ω resistor. After the fix:

| Run | Result |
| --- | --- |
| 2–6 | PASS ×5: 26 characters in 52 reports each; Windows lists "USB Input Device" `VID_1209&PID_0001`, status OK, product `Escapement`, after 7.3–8.2 s |
| 7 | PASS: 151 characters, 302 reports, no fault |

## 24. USB full-speed keyboard types a line, 10:49–11:35 — PASS 6 of 6

Until now the full-speed bench sent one key, X, pressed and released (20 December). Here the
FPGA types a whole line at 12 Mb/s, checked like the low-speed bench ([usbfs/](usbfs/)).

**The probe.** [`usbfs/prepare-line.py`](usbfs/prepare-line.py) starts from the 20 December
probe ([`hid-report-resume.asm`](../2026-12-20-usb-full-speed/hid-report-resume.asm),
byte-identical, asserted) and makes two changes, the whole diff
([usbfs/hid-line.asm](usbfs/hid-line.asm)):

1. it halts after `REPORT_LIMIT` acknowledged reports, a tape word the harness sets per line,
   instead of after two;
2. it takes one mailbox word per report instead of two.

Before every bench run: the 20 December model cases on the new image (96 of 96); 128 line cases
with the host model (`escmodels.usb`): two lines of 50 and 112 reports × address 1 and 28 ×
phase × gap × a lost ACK × an LED request × a slow pusher; the reports the host receives must
type the line exactly with alternating DATA0/DATA1, the device must halt with every report
acknowledged, and a lost ACK must give the same report again; escert CHECKED
([usbfs/prepare-line.log](usbfs/prepare-line.log)). The certificate notes equal the 20 December
image's but one: the report loop's mailbox wait, unbounded with two `POP`s, is bounded at 266
ticks with one ([usbfs/cert-compare.txt](usbfs/cert-compare.txt)).

**The harness.** [`usbfs/stage/usbfsline.py`](usbfs/stage/usbfsline.py) on the Pico loads and reads
back the image, sets the limit, attaches the D+ pull-up and pushes one word per report; it
refuses any report with a modifier other than none or left Shift, or more than one key.
[`usbfs/line-window.ps1`](usbfs/line-window.ps1) arms only when its text box has the focus and no
modifier key is held, and asks the Pico to stop (it then sends an all-up report) if the box loses
the focus. [`usbfs/run-line.py`](usbfs/run-line.py) passes a run only if Windows lists the
keyboard as OK, the box receives exactly the line and Enter, the pushed words are the line's,
every report is acknowledged with no fault, host error or tripwire, and no modifier key is held
afterwards.

| Run | Result |
| --- | --- |
| 1–2 | FAIL: a harness bug pushed the tape's last block as key reports (Windows key + W, Volume Up, and others); Widgets took the focus. Fixed, and the modifier guard and stop request were added |
| 3 | FAIL before attaching: a slice MicroPython lacks |
| 4 | FAIL: the Windows key from runs 1–2 was still held in Windows, so "e" and "s" acted as shortcuts; released, and the window and runner now check modifiers |
| 5 | FAIL: the whole line typed, no Enter (the Pico ran out of RAM printing its log) |
| 6 | FAIL: the whole line typed, then the last key repeated and no Enter: with two `POP`s per report the context waited on the 2-word mailbox for the Pico's late second word, missed the host's polls, and Windows stopped polling the endpoint. Change 2 above |
| 7–11 | **PASS ×5**: "escapement fs hid" + a six-digit number + Enter, 24 characters in 50 reports, typed 0.84–0.93 s after arming |
| 12 | FAIL: the Pico ran out of RAM keeping its push log (332 reports) |
| 13 | **PASS**: a 165-character line and Enter in 332 reports, typed in 5.79 s |

The chip was right in every run; each failure was the harness or the Pico's RAM, except run 6,
which the probe change fixed. Not measured: analogue edge rates, levels and turnaround at the
connector.

## 25. Ethernet (10BASE-T), 12:15–13:53 — PASS

The README's circuit; `eth_tx`, `eth_rx_bench` and `eth_trx` at 40 MHz ([eth/](eth/)). The
laptop's port counters are the end-to-end evidence (no capture tool on it; the chip is the only
other end of the cable).

**Transmit**: the chip reported every frame sent in every run; the laptop counted 19 of 20 in
runs 1–3 and **20 of 20, 0 errors** in runs 4, 5 and 7. Runs 1–3 sent the first frame 20 ms
after the link pulses started, before the laptop had the link up; with `settle_ms=8000` (the
demo's default) every frame arrived. Run 6, after the receive pair had been reworked, counted
8 of 10; the green pair's contact was checked (7 Ω) and run 7 gave 20 of 20.

**Receive** first showed no edge at all. Three faults of the breadboard were found with a
multimeter and fixed in turn:

1. the bias network's up and down groups were swapped (the receive node at 2.14 V, not 1.1 V);
2. the orange pair made no contact in the breadboard (100 Ω across it, the termination alone,
   where the laptop's transformer winding reads about 7–11 Ω);
3. the orange pair was reversed: every bit decoded inverted. Inverting the bad frames' bits
   offline turned 14 of 31 into the laptop's own traffic; without inversion none matched.

Then receive 3: **32 frames, 32 with a good FCS** (mDNS, DHCP, DHCPv6, SSDP, all from the
laptop) ([eth/eth-rx-3.log](eth/eth-rx-3.log)). The bench reads each frame out over the host link
and misses frames that arrive meanwhile, so this is 32 of 32 received frames good, not every
frame the laptop sent.

**Ping** then failed: the chip received every ARP request and reported its replies sent, but
the laptop counted none. `eth_trx` sending `eth_tx`'s own broadcast test frames reached the
laptop 0 of 10 times, while `eth_tx` on the same wiring reached it 20 of 20. `eth_trx` is
unchanged since 22 November, when ping last passed, and its five ping tests pass on the
simulator. With the recorder's leads on TD+ and TD−, `eth_trx`'s frames arrived; with no leads
and the receive pair disconnected, they did not. So the cause was the load on the TD lines, not
reception: with nothing to hold them while the chip has released them, the TD lines float.
`eth_tx` tolerates that and `eth_trx` does not; why the two differ was not measured. **A
pull-down on each TD line (TD+ 1 kΩ, TD− 10 kΩ to ground)** fixed it:

| Run | Result |
| --- | --- |
| receive 6, bias 1.1 V | 29 frames, 27 with a good FCS |
| `eth_trx` broadcast | the laptop counted 10 of 10, 0 errors |
| **ping** `ping -n 10 169.254.0.42` | **9 of 10 replies**, 150–310 ms (the first with the ARP exchange) ([eth/eth-ping-4-laptop.log](eth/eth-ping-4-laptop.log)) |
| **UDP echo** `udpecho.py 20` | **19 of 20 datagrams echoed intact**, 149–180 ms ([eth/eth-udpecho-1-laptop.log](eth/eth-udpecho-1-laptop.log)) |
| chip side | received 87, bad FCS 1, ARP replies 2, echo replies 9, UDP echoes 19, sent 30; tripwires clear ([eth/eth-ping-4-chip.log](eth/eth-ping-4-chip.log)) |

Ping on 22 November gave 7 of 10; UDP echo had not been run on the bench before. The chip and its
programs needed no change; every fault was in the breadboard. Not measured: analogue levels at
the laptop's connector.

## 26. Pico W cleanup, 13:55–13:57

Every file the session added to the Pico W was removed; its listing and its 165 free flash
blocks equal the session's start ([pico-cleanup-before.txt](pico-cleanup-before.txt),
[pico-cleanup-after.txt](pico-cleanup-after.txt)).
