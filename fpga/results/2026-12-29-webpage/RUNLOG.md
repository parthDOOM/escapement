# A web page over 10BASE-T, its sender stopped in every frame, 29 December 2026

Version 4.0 on the FPGA, the image of 28 December (`chip.fs` SHA-256 `20bf9e1e...`, seed 13, its
[manifest](../2026-12-28-bench/chip-seed13.MANIFEST)), a Pico W as the host, and the [Ethernet
circuit](../../tangprimer25k/README.md#ethernet). Chrome 159 on a Windows 11 laptop opens `http://169.254.0.42/`.

The Pico is the web server: it answers ARP, speaks TCP and writes the page, 4,728 bytes in 12 segments. The chip runs
[`eth_trx.asm`](../../tangprimer25k/eth_trx.asm), unchanged, and puts every frame on the wire: preamble, Manchester
code and FCS.

TCP repeats what is lost, so a page that loads does not show that no frame was cut. [`webcheck.py`](webcheck.py)
therefore compares the Pico's list of sent frames, each with its CRC-32, with Windows' own capture of the port.

## The recorded runs

| Run | Understudy | Frames sent | Stopped on the way | Of those in the capture, byte for byte | Segments of the page sent twice |
| --- | --- | ---: | ---: | ---: | ---: |
| [plain-1](runs/plain-1.verdict.txt) | none, no stops | 22 | | | 0 |
| [two-1](runs/two-1.verdict.txt) | yes | 23 | 23 | 23 | 0 |
| [two-2](runs/two-2.verdict.txt) | yes | 21 | 21 | 21 | 0 |
| [one-1](runs/one-1.verdict.txt), to compare | switched off | 39 | 12 | 0 | 12 of 12 |
| [plain-2](runs/plain-2.verdict.txt) | none, no stops | 20 | | | 0 |
| [two-3](runs/two-3.verdict.txt) | yes | 19 | 19 | 19 | 0 |
| [two-4](runs/two-4.verdict.txt) | yes | 17 | 17 | 17 | 0 |
| [one-2](runs/one-2.verdict.txt), to compare | switched off | 44 | 12 | 0 | 12 of 12 |

With the understudy 80 frames were stopped, 48 with a segment of the page and 32 short ones for ARP and TCP, 12 to 292
µs after the frame's first bit. The first copy was the one stopped 37 times, the second 43. In the two runs to
compare, a frame of the page was stopped the first time it was sent and left alone the second, so that the page could
end. In every run the page put together from the capture is the Pico's.

`runs/` has the Pico's log and the verdict of each run, and `captures/` lists the captured frames. The laptop's
addresses are left out, and so are the raw captures, which contain them. The scripts are the ones that ran, with their
paths changed to this repository's. `webrun.py build` makes the Pico's modules, and they are the ones that ran, byte
for byte.

## Before them

**The bias.** RXP first rested at 1.1 V, and in four page loads 5 of the laptop's frames came in with a bad FCS. With
4.7 kΩ in place of one 10 kΩ, as on 28 December, it rested at 1.2 V, and in five loads none did. These loads are not
logged.

**Asking before repeating.** While the chip sends, or the Pico reads a frame out, the chip cannot receive, so an
acknowledgement can be missed although the frame arrived. The server used to send the segment again after 1.5 s. Now
it asks first, with an empty segment as TCP's keep-alive does, and repeats only what the laptop says it lacks.

**Where a stop falls.** The Pico used to push the frame, wait and push the stop with its interrupts on. An interrupt,
most likely its USB port's, delayed 9 of 85 stops past the end of a frame of the page, by up to 131 µs
(`rehearsal/two-101` to `two-108`). Now the frame's last words, the wait and the stop are one compiled loop with the
interrupts off, and the RP2040's timer measures the stop. In the runs above each stop of a page's frame is within 1 µs
of its plan. Three rehearsals in between, in `rehearsal/broken-timer`, log wrong times: the first code for it counted
writes, the second subtracted the timer's values wrongly.

**A slow start.** In `two-1` the page began 52 s after Chrome had opened. After each frame the Pico told the chip to
free its receive buffer, although Chrome's request could already be in it, and the next frame from Windows would then
overwrite the request before it was read. The captures list only the chip's own traffic, so that frame is our
explanation and not a recording. From `plain-2` on the Pico frees the buffer only when a frame had come in before the
send, and those four pages began 3 to 13 s after Chrome had opened.
[`session1/ethweb.py`](session1/ethweb.py) is the server of the first four runs.

## Ping, with the stops measured

The [149 replies of 28 December](../2026-12-28-bench/RUNLOG.md#ethernet-0851-to-0914) had their stops placed by
counting writes, with the interrupts on, so a late one would not have been seen. [`pingshot.py`](pingshot.py) repeats
those runs with the new timing:

| Run | Replies sent | At the laptop | Stops, after the reply's first bit | Pings answered | UDP datagrams back intact |
| --- | ---: | ---: | --- | ---: | ---: |
| [shot-1](ping/shot-1.log) | 50 | 50 | 12 to 55 µs | 24 of 25 | 25 of 25 |
| [shot-2](ping/shot-2.log) | 49 | 49 | 12 to 56 µs | 23 of 25 | 25 of 25 |
| [shot-3](ping/shot-3.log) | 50 | 50 | 12 to 55 µs | 24 of 25 | 25 of 25 |

The shortest reply lasts 57.6 µs, so every stop was inside its reply. The laptop's port counted no error. The four
pings without an answer are requests that the chip did not take in. The logs' "after the last word" is wrong by the 4
µs that the chip takes from there to the first bit, measured in the simulator. The 900-byte frames of 28 December had
their stops measured: the last came after 697 µs of 730.
