# The benches on version 3.4.2, 23 December 2026

One evening's session on the Tang Primer 25K Dock and the Pico W, on a bitstream built from the
version 3.4.2 RTL. It covers what the release changed and what depends on it: the four RTL faults
on both versions side by side, bring-up, all 107 library programs, the refusals, learning, the
puzzle chip, admission by certificate, the logic-analyser bridge, live reload, held-out round 1,
USB at low and full speed, and Ethernet. Every item passed on version 3.4.2. Several first attempts
stopped in the bench's own scripts; each is described where it happened and its files are kept.

Not run again: OLED Pong, the DOOM console, probing, measured I²C, the controller compiled from the
contract on its own, the connector replay, SWD and the SPI targets' wire check. Nothing version 3.4.2
changed affects them, so their results stay those of [22 December](../2026-12-22-bench/RUNLOG.md) on version
3.4.1. That was checked: the 27 program images those benches load were run on the simulators of both versions,
each with a quiet bus and with two sets of random pins and host words, and every commit and every pin
agreed in all 81 runs (40,000 ticks each, DOOM's 400,000; [`oldnew.py`](oldnew.py)).

Times are IST. The repository was at `a36e185` (branch `audit-sam`); the only differences in the bench's
inputs were two documents ([identity.txt](identity.txt)). `SHA256SUMS` lists every file here. Folder names,
serial numbers and the laptop's MAC address are replaced by placeholders and line endings are LF.
Raw captures and traces are not in the repository; `NOT-INCLUDED.sha256` gives the SHA-256 of each.

| Part | Identity |
| --- | --- |
| Host | Raspberry Pi Pico W (RP2040), MicroPython |
| Chip | Tang Primer 25K Dock, loaded by `openFPGALoader -b tangprimer25k` |
| Outside recorder | a second Pico running gusmanb LogicAnalyzer, read by TerminalCapture 6.0.0.1 |
| Version 3.4.2 | `chip-3.4.2.fs`, SHA-256 `2c4b57cf…` ([manifest](chip.MANIFEST), [place and route](chip-pnr.log), [clock skew](clkskew.txt), and its [blocks](hierarchy.json), counted afterwards from the same RTL by `hierarchy.sh`) |
| Version 3.4.1, the control | the release bitstream of 18 December, SHA-256 `1d004ab3…` |
| Programs | 116 files, each checked against [`bundles.sha256`](bundles.sha256) on the laptop and by SHA-256 on the Pico |

## Summary

| # | Bench | Result |
| --- | --- | --- |
| 1 | wiring | PASS: all 26 signals on the expected GPIOs |
| 2 | the four RTL faults | version 3.4.1 shows all four, version 3.4.2 none |
| 3 | bring-up stages 0–4, 25 MHz | PASS: chip clock 24.9906 MHz |
| 4 | every library program (112 bundles) | PASS: 107 of 107 match the model and keep to their certificates |
| 5 | refusals | PASS: both refused where escert and the model say |
| 6 | learned on the bench | PASS |
| 7 | the puzzle chip | PASS: 113 of 113 sequences on each image |
| 8 | `load_checked` over the real host link | PASS: one admission, four refusals that send no frame |
| 9 | the logic-analyser bridge (SUMP) | PASS on attempt 3; last run on version 3.2 |
| 10 | Ethernet (10BASE-T) | PASS: transmit 20 of 20; receive 25 of 25 good; ping 8 of 10 twice; UDP echo 19 and 18 of 20 |
| 11 | USB low-speed keyboard | PASS: 6 of 6 lines |
| 12 | USB full-speed keyboard | PASS: 6 lines; two more runs stopped by the test window |
| 13 | live reload of one package while the other runs | PASS: four reloads, no I²C edge moved |
| 14 | held-out round 1 | PASS: 7 of 7 |
| 15 | closing check | wiring and bring-up PASS |

## 1–2. The four faults, 19:24–19:27

[`fixes_bench.py`](fixes_bench.py) runs the same programs on each bitstream, on the same board and wires
([3.4.1](log-old.txt), [3.4.2](log-new.txt); [fixes-3.4.1.json](fixes-3.4.1.json),
[fixes-3.4.2.json](fixes-3.4.2.json)). What each version should show was predicted by the simulator's
two versions before the session.

| Case | Version 3.4.1 | Version 3.4.2 |
| --- | --- | --- |
| a SEND after a cancelled one, 0 and 8 instructions apart | its frame starts at the wrong deadline | as the model |
| the same, 20 instructions apart (no fault expected) | as the model | as the model |
| a restart, the old program's pin | still driven | released |
| a restart, the line unit | still claimed: the next program faults | free |
| a restart, a capture that was running | 66 of 256 tape words overwritten | none |
| waits of 1 s at 50 MHz (no fault expected) | as the model | as the model |
| waits of 50 s at 50 MHz, longer than 2^31 ticks | the programs fault | they carry on |

## 3–8. The library and the demos, 19:27–19:48

- **Bring-up** ([log](log-bringup.txt)): host link, all four program pages and the tape, every pin, both
  banks, streaming capture.
- **Firmware** ([log](log-firmware.txt), [replay](log-judge.txt), [proof.json](proof.json)): of 112
  bundles, 88 gave the model's digest on the board (84 library programs and four bench fixtures),
  23 library programs that depend on when the host answers matched when their run was replayed on the
  simulator, and one fixture has no prediction and ran without a fault. Every measured lead kept to
  its certificate. Held-out round 2's sixteen programs ran on the board for the first time; without
  a device attached, most of them only idle or time out.
- **Refusals** ([log](log-refusal.txt)): a program that drives a pin it does not own and one whose edge is
  late, each refused at the instruction and tick the model gives, with no edge on a pin.
- **Learning** ([log](log-learn.txt)): the receiver learned from the chip's own recording read all
  eight frames played to it. rc-switch was not built on this laptop, so the learned model alone
  judged the learned transmitter; rc-switch judged it on 22 December.
- **Puzzle chip** ([log](log-puzzle.txt)): 226 runs, none different from the model, and the control
  84 of 84.
- **`load_checked`** ([log](log-loadchecked.txt)): one program admitted and run; a missing, an altered
  and a swapped certificate and a wrong clock each refused with no frame sent.

## 9. The logic-analyser bridge, 19:49–20:01

sigrok-cli's `ols` driver, the one PulseView uses, captured two square waves through the chip: 40 edges
exactly 50 samples apart and edges exactly 500 apart, as on 28 November ([log](log-sump.txt)).

1. **19:49, marked FAIL by the script.** The capture was right; the check read one byte a sample where
   sigrok-cli writes four. The bridge then kept the Pico's port, as it does until a reset, so the next
   step could not copy files. The Pico W was unplugged and plugged back.
2. **19:51, FAIL.** After the replug, the first load of the chip reported success but every output read
   0, in reset too (11111000 is right), so the four-fault check and this one failed. The same file
   loaded again worked. The script has since read the outputs in reset after each load, and at 20:55
   it met the same state once more and loaded again by itself ([log](log-ethload.txt)). That is 2 of
   the session's 15 loads of this file whose result was seen. The cause was not found; both came
   straight after the wiring check's bitstream, as did several good loads. In both, the outputs read
   0 with reset held, where the design holds five of them high, so the design was not running.
3. **20:00, PASS**, with the four-fault check repeated on version 3.4.2 first, also PASS.

[log-loadloop.txt](log-loadloop.txt) is a script written to repeat the loads. It hung on its own calls to
the Pico and was dropped; the loads were repeated by hand.

## 10. Ethernet, 20:17–20:23

The README's circuit, `eth_tx`, `eth_rx_bench` and `eth_trx` at 40 MHz ([eth/](eth/)). The laptop's port
counters are the end-to-end evidence.

| Run | Result |
| --- | --- |
| [transmit](eth/eth-tx-1.log) | the laptop counted 20 of 20 frames, 0 errors |
| [receive](eth/eth-rx-1.log), 60 s | 25 frames, 25 with a good FCS |
| ping and UDP echo, run 1 ([laptop](eth/eth-pingudp-laptop-1.log), [chip](eth/eth-ping-1.log)) | 8 of 10 and 19 of 20 |
| ping and UDP echo, run 2 ([laptop](eth/eth-pingudp-laptop-2.log), [chip](eth/eth-ping-2.log)) | 8 of 10 and 18 of 20 |

Every reply the chip sent was counted by the laptop, 29 of 29 and 28 of 28, so what was lost were
requests: the chip received 2 frames of 64 and 3 of 69 with a bad FCS. Windows' summary of the second
ping says 9 received; one of those is its own "Destination host unreachable", and the chip counted 8.

## 11–12. USB keyboards, 20:36–20:46

**Low speed** ([usb/](usb/)): run 1 stopped before the chip ran, a helper file missing on the Pico. Runs 2
to 7 each typed their line exactly, five of 26 characters with Enter and one of 81.

**Full speed**, 12 Mb/s at a 48 MHz core clock ([usbfs/runs/](usbfs/runs/)): run 1 stopped before the chip
ran, for the same kind of reason. Runs 2, 3, 5, 7, 8 and 9 passed every check, the longest line 108
characters and Enter in 218 reports. Runs 4 and 6 are marked FAIL: the window had received the
whole line and Enter ([run 4](usbfs/runs/run4/window-trace.txt), [run 6](usbfs/runs/run6/window-trace.txt)),
then took its own closing for a lost focus and asked the Pico to stop before the last key release. The
host error in their status is that stop's tape write during a run, which the chip refuses. The window
script was changed before run 8.

## 13. Live reload, 20:55–20:57

The I²C controller compiled from its contract runs beside an SPI target, and the SPI target is replaced
between modes 0 and 3 while the controller keeps serving ([reload/](reload/)).

| | Control, no reload | Four reloads |
| --- | --- | --- |
| I²C commands | 5 of 5 | 5 of 5 |
| SPI reads equal to the tape | 15 of 15 | 15 of 15 |
| faults, tripwires | none | none |

Every SCL and SDA edge, 94 and 40 a command, lies within a sample of the first command's, with and without
reloads. A reload writes 79 words in 699 ms over the bit-banged host link. Each reload falls between two
I²C commands, not inside one. With its two bridges in, the wiring check at 20:55 reports the four joined
pins and nothing else.

## 14. Held-out round 1, 21:10–21:16

`heldoutjudge.py` through [`heldout_driver.py`](heldout_driver.py), with a 1.5 kΩ pull-up to 3.3 V on each
recorded line. [Attempt 1](heldout-console-1.log) found no programs, copied into the wrong folder on the
Pico. [Attempt 2](heldout-console-2.log) passed `spdif_tx`, `dht22`, `snes_pad`, `biss_c`, `ps2_host` and
`mbus_slave` and recorded Microwire's first half; [the second half](heldout-console-3B.log) passed with the
recorder moved to its data line. M-Bus answers a live master, the Pico W; the other six have no device
attached.

## 15. Closing check, 21:16

The wiring check and bring-up passed again, chip clock 25.0031 MHz ([log](bringup-25mhz.log)), and the
session's files were removed from the Pico.
