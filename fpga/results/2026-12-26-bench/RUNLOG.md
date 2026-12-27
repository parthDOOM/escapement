# The benches on version 4, 26 December 2026

One image of version 4 on the Tang Primer 25K Dock, with the Pico W as its host. It ran every bench that the earlier
versions had, and for the first time programs with an understudy. The ESP32's part of the same day has [a record of
its own](../2026-12-26-esp32/). Failed attempts are described where they happened, and their files are here too.

Times are IST. `SHA256SUMS` lists every file here. Folder names, device instances and MAC addresses other than the
chip's own are replaced by placeholders, and line endings are LF. Recorder captures, USB traces, the bitstream and the
bundles are not in the repository; `NOT-INCLUDED.sha256` gives the SHA-256 of each.

| Part | Identity |
| --- | --- |
| Host | Raspberry Pi Pico W (RP2040), MicroPython 1.24.1 |
| Chip | Tang Primer 25K Dock, `chip.fs`, SHA-256 `129edc2a…`: 15,084 LUTs, 59.23 MHz ([manifest](chip.MANIFEST), [place and route](chip-pnr.log), [clock skew](clkskew.txt)) |
| Image and RTL | The netlist that went into place and route is proved equal to the RTL, in [three steps](equivalence.txt) |
| Outside recorder | A second Pico running gusmanb's LogicAnalyzer |
| Clock | 25 MHz unless noted |

The RTL is that of the version 4 layout but for one later correction to the bus monitor
([D-101](../../../docs/06-DECISIONS.md#the-bus-monitor)). Five library programs have been corrected since as well:
`i2c_eeprom`, `uart_rx`, `sbus_rx`, `modbus_rtu` and `modbus_full`.

## Summary

| # | Bench | Result |
| --- | --- | --- |
| 1 | wiring | All 26 signals on the expected GPIOs |
| 2 | the faults that version 3.4.2 fixed | 8 of 8 cases as the model |
| 3 | bring-up stages 0 to 4 | PASS, chip clock 24.9938 MHz |
| 4 | every library program (112 bundles) | 107 of 107 match the model and keep to their certificates |
| 5 | refusals | Both refused where `escert` and the model say |
| 6 | learning from a recording | 8 of 8 frames received, the learned transmitter's word read back |
| 7 | the puzzle chip | 226 of 226 sequences, control 84 of 84 |
| 8 | `load_checked` over the host link | One admitted, four refused with nothing sent |
| 9 | the logic-analyser bridge | 2,000 samples, every interval as set |
| 10 | takeovers, recorded tick by tick | 12,000 of 12,000 without a difference, control 40 of 40 |
| 11 | a UART through takeovers, ten minutes | 3,662,189 bytes, none wrong, missing or repeated |
| 12 | USB keyboard, low speed | 12 of 12 lines, six of them through 844 takeovers |
| 13 | USB keyboard, full speed | 7 of 7 lines typed; four more runs typed nothing because the bench's window had no focus |
| 14 | Ethernet | 60 of 60 frames sent, 31 of 31 received, 48 of 50 pings and 34 of 35 UDP datagrams answered |
| 15 | OLED Pong, DOOM | Both PASS |
| 16 | probing a device | The known target, an SSD1306 and the chip's emulator of it |
| 17 | measured I²C, connector replay, live reload, SPI on the wire | PASS on the chip; one limit of the bench's own target not established on the wire |
| 18 | SWD | Both cores of an RP2040, and 15 accesses read off the wire |
| 19 | held-out round 1 | 7 of 7 captured programs |

## 1 to 9. The library and the demos, 07:25 to 07:48

[`session.py`](session.py) ran these in one go, with only the bring-up wiring ([summary](summary.txt)).

- **Faults of 3.4.1** ([log](log-new.txt), [data](fixes-v4.json)): a `SEND` after a cancelled one, at three distances;
  a restart that has to let go of the old program's pin, line unit and capture; waits of 1 and 50 s at 50 MHz.
- **Firmware** ([log](log-firmware.txt), [replay](log-judge.txt), [proof.json](proof.json)): of 112 bundles, 88 gave
  the model's digest on the board, 84 library programs and four fixtures. 23 library programs matched when their run
  was replayed on the simulator, and one fixture has no prediction and ran without a fault.
- **Refusals** ([log](log-refusal.txt)), **learning** ([log](log-learn.txt)), the **puzzle chip**
  ([log](log-puzzle.txt)) and **`load_checked`** ([log](log-loadchecked.txt), [data](loadchecked.json)). rc-switch was
  not built on this laptop, so in the session the learned model alone read the learned transmitter. rc-switch read the
  same recorded marks afterwards, with the same word.
- **Logic-analyser bridge** ([log](log-sump.txt)): sigrok-cli refused its first of two attempts ("Invalid channel").

## 10 and 11. Takeovers, 07:58 to 08:22

[`pairbench.py`](pairbench.py) makes the chip's clock itself and samples two pins in each of 262,144 consecutive
ticks, 10.5 ms. A recording counts as equal if the CRC-32 of each 4,096 ticks is that of an undisturbed run
([results](pairs.jsonl), [log](log-pairs.txt)).

| Program | Stopped | Crashed | Swapped | Stopped without an understudy |
| --- | --- | --- | --- | --- |
| [`pair_edges`](pair_edges.asm), its own edges | 2,000 of 2,000 equal | 2,000 of 2,000 | 2,000 of 2,000 | the recording shows 20 of 20 |
| [`pair_line`](pair_line.asm), packets from the line unit | 2,000 of 2,000 equal | 2,000 of 2,000 | 2,000 of 2,000 | 20 of 20 |

Every takeover fell between 5% and 90% of its recording. 270 that did not were left out and done again. After each,
the driver, the live contexts and the fault flag were as expected.

[`pair_uart`](pair_uart.asm) sent 3,662,189 bytes in 600 s at 115,200 baud, through 2,981 stops and 2,930 swaps, the
other copy restarted after each. The difference flag never came on.

A level is sampled once a tick. A glitch shorter than that, or a pin let go for one tick while its own capacitance
holds it, would not show.

**The first run failed, through the bench** (07:28). Its six causes: the two pins floated until the program first
drove them, so no two reference recordings agreed, and the Pico now holds them low; the UART reader waited for a pause
that this program never makes; the recording shrank from 64 to 16 KB in the Pico's broken-up memory; a crash command
takes 9.4 ms to send and could end after the recording, which would have counted as good, and such cases are now left
out; the Pico sometimes pauses for 25 ms, against a limit of 30; and one call does not exist in this MicroPython.

## 12 and 13. USB keyboards, 08:41 to 08:58

**Low speed** at 24 MHz ([log](log-usb.txt)). Six runs of `usb_hid` alone and six with an understudy, each line and
Enter exact. In the latter the bench hands the pins over twice before every key report, 104 times in five runs and 324
in one of 81 characters, and watches each restarted copy until it is in step. Windows' own [device
events](log-usb-events.txt) are the same with and without takeovers.

**Full speed** at 48 MHz ([log](log-usbfs.txt), [runs](usbfs/runs/)). Runs 1, 2 and 7 to 11 typed their line exactly,
the longest 108 characters in 218 reports, all acknowledged. In runs 3 to 6 the keyboard was enumerated and configured
too, but the bench's text window could not come to the front within 25 s, and the bench types nothing until it does.

About 1.7 s after a full-speed run that typed, when the keyboard has been unplugged and the chip is in reset, Windows
reports an unknown device on the port for half a second. We have not found out why. The low-speed runs do not show it.

## 14. Ethernet, 09:37 to 10:04

The chip at 40 MHz. The laptop's port counters are the end-to-end evidence.

| Run | Result |
| --- | --- |
| [transmit 1](eth/eth-tx-1.log) | 9 of 10: the first frame left before the laptop had the link up |
| [transmit 2](eth/eth-tx-2.log), after 8 s | 29 of 30 |
| [receive](eth/eth-rx-1.log), 60 s | 31 frames, 31 with a good FCS; the [line check](eth/eth-edges-1.log) missed no edge |
| ping 1, b and c | None answered. The chip had sent its replies and the laptop counted none |
| [the same on version 3.4.2](eth/ping-342-a-1.log) | None answered either |
| [ping e](eth/ping-v4-e-1.log) ([laptop](eth/ping-v4-e-laptop.log)) | 9 of 10, and 20 of 20 UDP |
| [ping f](eth/ping-v4-f-1.log) ([laptop](eth/ping-v4-f-laptop.log)) | 39 of 40, and 14 of 15 UDP |
| [transmit 3](eth/eth-tx-3.log) | 40 of 40 |
| [transmit 4](eth/demo-20/ethdemo.log), with a packet capture | 20 of 20, every byte as the bench made it |

The pull-down on TD+ was not in contact. [`tdpull.py`](diag/tdpull.py) has the chip drive both lines high and let go:
TD+ kept its level for more than 3 ms ([log](log-tdpull.txt)). With the resistor's ground reconnected it fell within
16 µs, and the pings were answered. In between, ping d ended when the Pico ran out of memory before the first echo;
`ethbench.py` now builds its table in smaller pieces.

Every request the chip took in was answered, and the laptop counted all 85 replies. The three that are missing were
sent while the Pico was reading out an earlier frame. One received frame, a broadcast before the first ping, had a bad
FCS. The 60 frames are those of transmit 3 and 4.

## 15. Pong and DOOM, 10:18 to 10:25

OLED Pong: title, countdown, a paddle moved by its button, 380 steps of play, back to the title. The display refused
no byte ([log](log-pong.txt)). DOOM: 65 s of scripted play, 766 pictures and 170,255 sound words, none dropped or lost
([log](doom/doom-console.log)). It was then played by hand, with the sound heard.

## 16 and 17. I²C and SPI, 10:23 to 10:49

At 50 MHz but for the known target.

| Run | On the chip | On the wire |
| --- | --- | --- |
| [Known target](probe/judge-pio.log), set to 1,200 and 600 ns | 29 and 14 ticks, 15 apart as set | |
| [SSD1306](probe/judge-ssd1306.log) | Clock high 220 ns, data setup 40 ns; low 40 ns and hold 20 ns are the shortest the probe sends | |
| [The chip's emulator of it](probe/judge-emu.log) | Rules of 10 and 20 ticks found at 23 and 33, rules of 2 and 12 at 3 and 13 | [4 of 4](probe/witness-emu.log) acknowledgements as the chip reported |
| [Measured I²C](measured/judge.log), controller written by hand | 3 of 3 cases | [SCL high 820 ns, low 1,960 ns or more](measured/witness.log); the target's lag 880 ns or less of the 900 allowed |
| [The same](contract-i2c/judge.log), controller compiled from the contract | 3 of 3 cases | [Clock inside the contract](contract-i2c/witness.log). The verdict is FAIL for the bench's own target, whose answer comes exactly at its limit of 900 ns, which samples of 20 ns cannot establish |
| [Timeout boundary](connector/judge.log) over the connector | Completes at an added hold of 4,920 ticks, times out from 4,997 | The same recording |
| [Live reload](reload/console-reload.log), four times under traffic | I²C 5 of 5, SPI 15 of 15 | Every command's bytes and clock right, as [without a reload](reload/console-noreload.log) |
| [SPI target](reload/spi-wire.console.txt), modes 0 and 3 | 8 of 8 reads | The same bytes; with one pulse inverted, 8 of 8 wrong |

The first attempts met three wiring faults: the two bridges crossed, two jumpers out of their holes, and the
recorder's leads swapped. [`matrix.py`](diag/matrix.py), in which the chip pulls one pin low at a time, showed the
second, which the wiring check cannot see. The files with `badwire` and `swapped` in their names are from before.

## 18. SWD, 10:53 to 11:15

The chip woke the debug port of a second Pico, selected each core in turn and read the port's and the access port's
identification and a word of the boot ROM ([log](swd/swd.log)). A third number, which no port has, got no answer.
sigrok's `swd` decoder read the same 15 accesses from [the recordings](swd/judge/), and a different value when one
pulse was inverted ([log](swd/judge.log)). The recorder is the target Pico itself. The judge's first four attempts
failed on it: twice its leads were in the wrong rows, and twice it gave no capture at all until it was restarted with
the chip in reset.

## 19. Held-out round 1, 11:16 to 11:24

With 4.7 kΩ to 3.3 V on each recorded line, all seven captured programs passed ([first half](heldout-console-A.log),
[Microwire's second](heldout-console-B.log), [captures](heldout/)). The eighth, the 1553B terminal, makes no edge
without a bus controller and is judged in bring-up.
