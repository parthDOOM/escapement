# Every bench on version 4, 27 and 28 December 2026

Version 4.0 on the FPGA, a Pico W as the host. The library and the demos, the takeovers, the ESP32, USB, Ethernet and the display ran on
the build of 27 December (`chip.fs` SHA-256 `f636c0de77f8a057...`, seed 15, [manifest](chip.MANIFEST)), the build of
[the CAN bench](../2026-12-28-can/RUNLOG.md). I²C, SPI, SWD and the held-out programs ran on another placement of the same
netlist, seed 13 (`20bf9e1e67aa0bfd...`, [manifest](chip-seed13.MANIFEST)), for the reason under
[the image](#the-image-1026-to-1105). The circuits are on [the bench page](../../tangprimer25k/README.md). [`summary.txt`](summary.txt)
has a line for each step of the library's bench and each USB run.

Times are IST. `SHA256SUMS` lists every file here. Folder names, device instances and the laptop's addresses are replaced by
placeholders, and line endings are LF. The packet captures and the bitstream are not in the repository;
`NOT-INCLUDED.sha256` gives the SHA-256 of each.

| Bench | Result | Control |
| --- | --- | --- |
| Library | 107 of 107 programs match the simulator: 84 by their digest on the board, 23 by replay | |
| Refusals, learning, the puzzle chip, `load_checked`, the logic-analyser bridge | All pass | The other puzzle build's reply, 84 of 84; four images refused |
| Takeovers | 12,000 recordings equal to an undisturbed run; 3,662,605 UART bytes through 5,905 takeovers, none wrong | The same stops without an understudy, 40 of 40 seen |
| ESP32 | 146,196 I²C transfers through 1,300 takeovers and 500 updates, UART, infrared and CAN, no error | The same stops without an understudy; wrong rates and a wrong CRC |
| USB, low speed | 12 of 12 lines, seven of them through 948 takeovers | |
| USB, full speed, the program before, one copy | 6 of 6 lines | |
| USB, full speed, a new program with an understudy | 7 of 7 lines through 1,036 takeovers; with one copy 3 of 3 | Both copies stopped: nothing more is typed |
| Ethernet, one copy | 60 of 60 frames sent, 69 of 69 received, 29 of 30 pings, 20 of 20 UDP datagrams | |
| Ethernet with an understudy | 140 of 140 frames of 900 bytes, 100 of them with the stop certainly inside; 149 of 149 replies | 0 of 30 frames |
| Pong, the DOOM console, the SSD1306 probed | All pass | |
| I²C at its timing limits, the timeout boundary, live reload, SPI | All pass on the chip; one limit of the bench's own target not established on the wire | One pulse inverted: 8 of 8 SPI reads wrong |
| SWD | Both cores of an RP2040, and 15 accesses read off the wire | A core that does not exist: no answer |
| Held-out round 1 | 7 of 7 captured programs | |

## The library and the demos, 27 December, 20:58 to 21:48

[`session.py`](session.py) ran these with only the bring-up wiring ([summary](summary.txt)).

- **Faults of 3.4.1** ([log](log-new.txt), [data](fixes-v4.json)): none of the four is left.
- **Firmware** ([log](log-firmware.txt), [replay](log-judge.txt), [proof.json](proof.json)): of 112 bundles, 88 gave the model's digest on
  the board, 84 library programs and four fixtures. 23 library programs matched when their run was replayed on the simulator, and one
  fixture has no prediction and ran without a fault. `can_tx_lu` was corrected the next morning, and the program as it is now
  [ran by itself](can_tx_lu/bringup.log).
- **Refusals** ([log](log-refusal.txt)), **learning** ([log](log-learn.txt), [rc-switch](log-rcswitch.txt)), the **puzzle chip**
  ([log](log-puzzle.txt)), **`load_checked`** ([log](log-loadchecked.txt), [data](loadchecked.json)) and the **logic-analyser bridge**
  ([log](log-sump.txt)).

Three steps failed at first, none of them on the chip. The third batch of firmware stopped because the prediction of `westminster` had four
registers a context where the script reads six, the replay needed that batch's records, and the puzzle chip's files had not been built. With
those put right the batch, the replay and the puzzle chip ran again whole.

## Takeovers, 27 December, 21:01 to 21:26

[`pairbench.py`](pairbench.py) makes the chip's clock itself and samples two pins in each of 262,144 consecutive ticks. A recording counts
as equal if the CRC-32 of each 4,096 ticks is that of an undisturbed run ([results](pairs.jsonl), [log](log-pairs.txt)).

| Program | Stopped | Crashed | Swapped | Stopped without an understudy |
| --- | --- | --- | --- | --- |
| [`pair_edges`](pair_edges.asm), its own edges | 2,000 of 2,000 equal | 2,000 of 2,000 | 2,000 of 2,000 | the recording shows 20 of 20 |
| [`pair_line`](pair_line.asm), packets from the line unit | 2,000 of 2,000 equal | 2,000 of 2,000 | 2,000 of 2,000 | 20 of 20 |

263 takeovers that did not fall inside their recording were left out and done again. [`pair_uart`](pair_uart.asm) sent 3,662,605 bytes in
600 s at 115,200 baud, through 2,979 stops and 2,926 swaps, none wrong, and the difference flag never came on.

## The ESP32, 27 December, 19:31 to 19:39

[The bench](../../esp32/README.md) ran every step in order and passed all ten ([`summary.txt`](esp32/summary.txt), logs in [`esp32/`](esp32/)).
`can` and `canpair` ran again the next morning with the corrected `can_tx_lu` ([that record](../2026-12-28-can/RUNLOG.md)), and the results on
the bench page are from those.

| Step | Takeovers | At the ESP32 |
| --- | --- | --- |
| [I²C, 400 kHz](esp32/i2c400.txt) | 643 stops, 432 of them inside a byte, 357 swaps | 43,064 transfers, 249,326 bytes, no error |
| [I²C, 100 kHz](esp32/i2c100.txt) | 202 stops, 98 swaps | 8,020 transfers, no error |
| [Updates](esp32/update.txt) | 500 | 95,112 transfers, no error; the difference flag up in 376 of the 376 with two builds |
| [Without an understudy](esp32/i2calone.txt) | 40 stops | 38 transfers with an error |
| [UART](esp32/uart.txt) | | Every byte at eight rates up to 921,600 baud; with the ESP32 8% fast 31 of 10,000 right |
| [Infrared](esp32/ir.txt) | | 40 of 40 frames each way, 5 of 5 refused at 125% of their length |
| [CAN received](esp32/canrx.txt) | | 9,000 of 9,000 frames right |

## USB, low speed, 07:57 to 08:04

Five lines with one copy, six with two
takeovers before every key report, and one of 81 characters and 324 takeovers: every line arrived exactly, with no fault
([log](usb/log-usb.txt)). Windows' [own events](usb/log-usb-events.txt) show one arrival and one removal in the runs that were
recorded whole, plain-1 to plain-5 and pair-6. In the others the recorder stopped before the run did.

## USB, full speed, 08:05 to 08:08 and 08:29 to 09:50

The program that the bench had until then typed 6 of 6 lines with one copy ([logs](usbfs/)). It could not have an understudy: its replies left
26 ticks, 6.5 bit times, after the host's packet, which is USB's limit, and an understudy costs a tick.

**First new program, 08:29 to 08:35.** It queued its reply before it looked at the packet's PID and took the reply back if the PID
was wrong. It typed 6 of 6 lines through 936 takeovers ([logs](usbfs-pair/runs-first-program/),
[program](usbfs-pair/first-program.asm)). A test written afterwards, with every other PID byte in the token, found that taking
back came too late: the start of a reply reached the bus. No packet of the bench runs did this.

**Second new program, 09:36 to 09:50**, [`usb_fs_line.asm`](../../tangprimer25k/usb_fs_line.asm). It compares the whole token as one
word before it queues the reply, and takes nothing back.

| Run | Key reports | Takeovers | Result |
| --- | ---: | --- | --- |
| 1 to 5 | 50 each | 377 stops, 123 swaps | 5 of 5 lines exact |
| 6, 108 characters | 218 | 333 stops, 103 swaps | exact |
| 7, with the bus probed | 50 | 76 stops, 24 swaps | exact |
| 99, the control: both copies stopped after report 10 | 10 | | "escap", then nothing |
| one copy, 1 to 3 | 50 each | | 3 of 3 lines exact |

No fault, host error or tripwire, and every copy that started again was in step at its first try. Two attempts before these did not
start ([logs](usbfs-pair/not-started/)): the FPGA had lost its image when the Dock was unplugged, and then the 1.5 kΩ was on D−.
[`usbcols.py`](usbfs-pair/usbcols.py) found that by driving each pin of the chip and asking which Pico wire follows. The PASS or
FAIL of the bench is that of the laptop's window, so the control reads FAIL in `summary.txt`.

**The replies on the wire.** For run 7 and after it the Pico's GP18 and GP19 were on D− and D+ at the chip's end of the cable, and only
listened. In 60 recordings of 4.6 ms at 72 MHz of each kind ([`usbfstime.py`](usbfs-pair/usbfstime.py), [`turns.py`](usbfs-pair/turns.py)),
while the laptop polled the idle keyboard, the time from the end of the host's packet to the start of the reply was:

| | Replies | Bit times |
| --- | ---: | --- |
| One copy ([list](usbfs-pair/timing-one-copy.txt)) | 17 | 5.83 to 6.00 |
| With an understudy ([list](usbfs-pair/timing-pair.txt)) | 22 | 5.67 to 6.33 |

A sample is a sixth of a bit. USB 2.0 (7.1.18.1) allows 6.5 for a device with a socket.

About 1.6 s after a run ends Windows sees an unknown device on the port for half a second. The chip is then in
reset. Not explained.

The simulator showed one more thing. With the understudy driving, one stop in 1,142 repeated a key: it fell in the tick between the
lead's store and the understudy's, and that store was lost ([the understudy](../../../docs/32-UNDERSTUDY.md)). The program makes the
three stores that matter twice.

## Ethernet, 08:51 to 09:14

Both pull-downs were in contact ([check](eth/log-tdpull.txt)) and the link came up.

| Run | Result at the laptop | Log (`eth/`) |
| --- | --- | --- |
| 60-byte frames, one copy | 40 of 40, and 20 of 20 captured | `eth-tx-1`, `cap-tx-1` |
| 900-byte frames with an understudy, the driver stopped once in each | 40 of 40; 60 of 60; 40 of 40 captured | `pair-tx-1`, `pair-tx-2`, `cap-pair-1` |
| the same without an understudy | 0 of 20; 0 of 10 | `control-tx-1`, `cap-control-1` |
| ping and UDP, one copy | 23 of 25 and 13 of 15; after the change below 29 of 30 and 20 of 20 | `ping-plain`, `ping-plain2` |
| ping, UDP and ARP with an understudy, a stop at each reply | replies 47, 48 and 49; after the change 50 and 50; every one arrived | `pair-ping-1` to `-5` |
| receiving | 66 of 75 with a good FCS; after the change 69 of 69 | `eth-rx-1`, `eth-rx-2` |

A frame of 900 bytes lasts 730 µs. In `pair-tx-1` the last stops came up to 832 µs after the last word, after the frame, and in the
other two runs none did; the table on the bench page counts those two. In `pair-ping-1` the stops came after the replies' ends, and
in `pair-ping-2` some did. Runs 3 to 5 have all 149 stops 26 to 61 µs after the last word, and the shortest reply lasts 58 µs.

**The change, 09:05.** Six frames in 72 and nine in 75 came in with a bad FCS. In two of three compared bit by bit
([`bits-1.txt`](eth/bits-1.txt)) every bit was right and one more followed, where the line goes back to rest. RXP rested too low: 1.13 V by
calculation. With 4.7 kΩ in place of one of the two 10 kΩ to 3.3 V it measured 1.2 V, and 317 frames in a row were good.

**The capture.** [`ethcap.ps1`](eth/ethcap.ps1), run as administrator, let Windows' pktmon record the frames, and
[`ethcap.py`](eth/ethcap.py) compared them with what the chip was given: 20 of 20 short and 40 of 40 long frames, every byte as
sent, and none of the control's ten. pktmon records each frame twice.

## The display, 09:58 to 10:07

| Run | Result |
| --- | --- |
| [Pong](display/log-pong.txt) | 381 steps of play, no byte refused by the display, no fault or tripwire |
| [The DOOM console](display/doom-console.log) | 65 s: 768 frames, 170,728 sound words, none dropped. A person then played it, with sound |
| [Known target](probe/judge-pio.log), set to 1,200 and 600 ns | 29 and 14 ticks, 15 apart as set |
| [SSD1306](probe/judge-ssd1306.log) | Clock high 200 ns, data setup 40 ns; low 40 ns and hold 20 ns are the shortest the probe sends |

## The image, 10:26 to 11:05

The controller compiled from [the I²C contract](../../../docs/28-CONTRACTS.md) returned `0x10AA5` for `0xA5` at 50 MHz on the build of
27 December, although the recorder had the right bytes on the bus. The extra bits are the byte before: a `GETI` had read the input shift
register, and the register had not cleared, or not in every bit. The program and the wiring were those of 26 December, when it passed.

[`getimax.py`](image/getimax.py) runs that transaction at one clock after another ([log](image/getimax.log)):

| Image | Reply right | Reply wrong |
| --- | --- | --- |
| 26 December, seed 3 | 50 MHz, 4 of 4 | |
| 27 December, seed 15 | 40, 44, 46, 48, 56 and 60 MHz | 50 MHz, 22 of 22; 52 MHz, 4 of 4; 54 MHz, 2 of 4 |
| seed 13 | 50, 52 and 53 MHz | 54 MHz |

Seeds 13 and 15 are placements of one netlist, [proved equal to the RTL](equivalence.txt).
At 56 and 60 MHz the two programs meet at other ticks and the slow path is not used. nextpnr's estimate for seed 15 is 54.3 MHz, and
the UART programs run on it up to 60; neither shows the fault. Of 73 placements, the seven others with the best estimates (54.2 to
56.0 MHz) fail this transaction at 52 MHz. `build.sh` now uses seed 13.

**Every program at 50 MHz**, 11:27 to 11:51, on seed 13's image ([logs](image/firmware-50mhz/)). The 112 bundles of the library's bench ran at
twice its clock: 107 of 107 library programs match the simulator, 82 by their digest on the board and 25 by [replay](image/firmware-50mhz/judge.log).
Two of the 25, `hd44780` and `sdi12_sensor`, are predicted at 25 MHz. Here the Pico stopped them after the end of their prediction, so
they ran [again](image/firmware-50mhz/late/bringup.log) as recorded runs.

## I²C, SPI and live reload, 10:41 to 10:59

| Run | On the chip | On the wire |
| --- | --- | --- |
| [The chip's emulator of the SSD1306](probe/judge-emu.log) | Rules of 10 and 20 ticks found at 22 and 32, rules of 2 and 12 at 2 and 13 | [4 of 4](probe/witness-emu.log) acknowledgements as the chip reported |
| [Measured I²C](i2c/measured/judge.log), controller written by hand | 3 of 3 cases | [SCL high 800 ns, low 1,900 ns or more](i2c/measured/witness.log); the target's lag 880 ns or less of the 900 allowed |
| [The same](i2c/contract-i2c/judge.log), controller compiled from the contract | 3 of 3 cases | [Clock inside the contract](i2c/contract-i2c/witness.log). The verdict is FAIL for the bench's own target, whose answer comes exactly at its limit of 900 ns, which samples of 20 ns cannot establish |
| [Timeout boundary](i2c/connector/judge-filtered.log) over the connector | Completes at an added hold of 4,920 ticks, times out from 4,997 | The same recording, filtered |
| [Live reload](reload/console-reload.log), four times under traffic | I²C 5 of 5, SPI 15 of 15 | Every command's bytes and clock right, as [without a reload](reload/console-noreload.log) |
| [SPI target](spi/spi-wire.console.txt), modes 0 and 3 | 8 of 8 reads | The same bytes; with one pulse inverted, 8 of 8 wrong |

The recordings of the timeout boundary, at 100 MS/s, flicker for up to 80 ns on rising edges, and the
judge refuses them as they are ([log](i2c/connector/judge.log)). [`spikes.py`](i2c/connector/spikes.py) takes out every level of 50 ns or
less, which a Fast-mode input ignores too, and [counts](i2c/connector/spikes.log) what it took. [`replay.py`](i2c/connector/replay.py) and
[`spi_wire_swapped.py`](spi/spi_wire_swapped.py) name the recorder's two leads the way round they were.

Three wirings were wrong before their runs and found by [`matrix.py`](image/matrix.py) and `usbcols.py`: the bridges missing, then two
jumpers out of J6 ([`badwire`](probe/probe-emu-badwire.log)), and later two rows of the held-out bench.

## SWD, 11:06 to 11:10

Both cores of a second Pico answered with the port's and the access port's identification and a
word of the boot ROM, and a third number, which no port has, got no answer ([log](swd/swd.log)). sigrok's `swd` decoder read the same 15
accesses from [the recordings](swd/judge/), and a different value when one pulse was inverted ([log](swd/judge.log)).

## Held-out round 1, 11:21 to 11:26

With 4.7 kΩ to 3.3 V on each recorded line, all seven captured programs passed ([first half](heldout/heldout-console-A.log),
[Microwire's second](heldout/heldout-console-B.log), [captures](heldout/)).

## The tutorial's program and PulseView's Stop, 28 December, 11:59 to 12:01

The program of [the tutorial](../../../docs/30-TUTORIAL.md#8-on-a-board), copied from its page, gave the digest that the page prints
([log](log-tutorial.txt)). For the other check [`sumpstop.py`](sump/sumpstop.py) sends the bridge the commands of PulseView's driver with a
trigger that does not come. In five seconds the bridge sent no sample, and the driver's reset ended the capture
([log](sump/log-sumpstop.txt)).
