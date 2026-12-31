# The DOOM console, 31 December 2026

Version 4.0 on the FPGA, the image of 28 December (`chip.fs` SHA-256 `20bf9e1e...`, seed 13, its
[manifest](../2026-12-28-bench/chip-seed13.MANIFEST)), at 25 MHz. The [display](../../tangprimer25k/README.md#display-and-sound)
hangs on `uio[2]` and `uio[3]`, and the Pico W counts the edges of the sound pin on its GP26. The sound was
connected and heard. The Pico W runs the game as built on 27 December (`23799b9a...`), whose four chip programs are
the ones that [`console_load.py`](../../../sw/tools/console_load.py) builds today.

Against the [run of 28 December](../2026-12-28-bench/RUNLOG.md#the-display-0958-to-1007), which had 12 pictures a second
and in its worst two seconds 5% of silence, two things are new, both on the Pico's side. It serves the chip's mailboxes
every half millisecond in place of every millisecond, and it reads from the chip and prints:

- the samples that were played as silence because no word had arrived;
- the smallest lead of the display's and of the sound's program;
- the states of the four contexts: 0x95 is the first three running and the fourth, the capture, finished;
- the words that the bus monitor's program has sent, one for each violation.

A script starts a game, walks, turns and fires. Each run is 65 seconds from the game's start.

| Run | Pictures | Pictures a second | Sound words | Samples of silence | Smallest leads, bus and sound | Bus monitor |
| --- | ---: | ---: | ---: | --- | --- | --- |
| [`run-1.txt`](run-1.txt) | 1,129 | 17.4 | 178,717 | 39, all in the first four seconds | 6 and 12 ticks | nothing |
| [`run-2.txt`](run-2.txt) | 1,128 | 17.4 | 178,308 | the same | the same | nothing |
| [`run-3.txt`](run-3.txt) | 1,129 | 17.4 | 178,512 | the same | the same | nothing |

No word was lost, the display refused no byte, and these were all the runs. The sound program takes 2,755.8 words a
second, and the Pico sent it 2,756. A picture took the Pico 15.5 to 20.5 ms to prepare and 38 to 39.5 ms to send. The
capture was not read.
