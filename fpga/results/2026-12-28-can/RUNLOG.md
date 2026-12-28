# CAN bench, 28 December 2026

Version 4.0 on the FPGA build of 27 December (`chip.fs` SHA-256 `f636c0de77f8a057...`, `build.sh` with seed 15), a Pico W as the
host, an ESP32 and a second Pico on one CAN wire ([the bench](../../esp32/README.md)). [`summary.txt`](summary.txt) has a line a run,
`logs/` everything said on the three ports.

## `can` and `canpair`

`can_tx` sent 10,000 of 10,000 frames, and its three controls failed as they must. `canpair` ran twice, with the `can_tx_lu` of 27
December and with today's. Each time 3,000 of 3,000 frames arrived right through 2,946 takeovers, 2,278 and 2,273 of them inside a
frame. Without an understudy 51 and 52 of 52 stopped frames were lost.

## `canshare`

The chip sends 2,000 frames a run while the ESP32 always has its next one waiting, and in two runs the third node too.

| Program, pull-up | Log | Of the chip's 2,000 frames, those missing at the receivers |
| --- | --- | --- |
| of 27 December, 4.7 kΩ | `canshare-earlier-program-4k7.txt` | 0 to 5 with two senders, 2 and 168 with three |
| the same, 1.5 kΩ | `canshare-earlier-program-1k5.txt` | 0 to 5 with two senders, 0 and 8 with three |
| first correction, 1.5 kΩ | `canshare-first-correction.txt` | 1 in two of the seven runs, reported as not acknowledged |
| final, 1.5 kΩ | `canshare-cut-short.txt` | 0 at the third node; 3 in one run at the ESP32 |
| **final, 1.5 kΩ** | `canshare.txt` | **0 in all seven runs** |

The program of 27 December told the host that all but two of the missing frames had been acknowledged. All frames of the ESP32 arrived
right in every run, 3.0 million in all.

`canshare-cut-short.txt` was stopped by a time limit of ours in its fifth run. In its third, at 1 Mbit/s, the ESP32 missed three frames
that the third node received and acknowledged. Espressif's driver resets the CAN unit after some bus errors, because the hardware needs
it (`twai_hal.h`). We think that the ESP32 missed the repeated frames during such a reset, and have not shown it.

## What a failed frame looks like

[`canflag.py`](canflag.py) records the wire 12.5 or 25 million times a second around each frame of the chip and keeps the recordings with
an error flag. With the program of 27 December 8 of 3,000 had one (`canflag-earlier-program.txt`). In each, the ESP32's frame had begun
8 to 27 ticks before the chip's, too late for the chip to see it. In seven a flag covers the end of the CRC delimiter and the ACK slot,
which the program took for an acknowledgement. In the eighth nobody acknowledged and the flag comes after the ACK delimiter. With the
final program 9 of 5,000 had one, and all 5,000 frames arrived once at both receivers (`canflag.txt`).
