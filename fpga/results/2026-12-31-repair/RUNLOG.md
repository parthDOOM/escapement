# A faulty program found and replaced while an ESP32 uses it, 31 December 2026

Version 4.0 on the FPGA, the image of 28 December (`chip.fs` SHA-256 `20bf9e1e...`, seed 13, its
[manifest](../2026-12-28-bench/chip-seed13.MANIFEST)) at 25 MHz, with the Pico W as its host. An ESP32's I²C controller
writes to the chip as a 24C02 at 400 kHz and reads it back, 60 µs apart. After every fourth read it reads on without
sending an address, which works only if the memory has kept its place. The ESP32 compares every byte with its own copy.

The faulty program is `i2c_eeprom` as released in version 3.4.2. It loses a clock when a pin it does not use changes
at the wrong moment, as [this bench found](../../esp32/README.md#a-fault-it-found) on 26 December. Now the Pico moves
two such pins on purpose, `uio[0]` at 1,913 Hz and `uio[1]` at 1,409 Hz, and holds them still for comparison. The
step is `python run.py repair`:

1. The faulty program serves alone, then drives a pair whose second copy is the corrected program. The corrected
   program serves alone.
2. The corrected copy drives and the faulty one runs in silence. The chip's difference flag is set.
3. The host writes the faulty program with a `HALT` at the suspect place into the silent copy and reads that copy's
   registers when it has stopped.
4. The corrected program goes into the same page, joins the traffic, and takes the pins between two transfers.

Six runs passed one after the other:

| All with the two pins moving for 3 s and more | Transfers | With an error |
| --- | ---: | ---: |
| 3.4.2 alone | 15,269 | 329 |
| 3.4.2 driving a pair | 15,020 | 324 |
| the corrected program alone | 53,276 | 0 |
| steps 2 to 4 | 128,258 | 0 |

| Run | Transfers in steps 2 to 4 | Without an address | The trap caught it after | SCL before, after | Longest wait from one transfer to the next |
| --- | ---: | ---: | ---: | :---: | ---: |
| 18:11:21 | 21,215 | 2,653 | 37 ms | 1, 0 | 962 µs |
| 18:11:54 | 21,257 | 2,658 | 39 ms | 1, 0 | 963 µs |
| 18:12:20 | 21,521 | 2,694 | 37 ms | 1, 0 | 963 µs |
| 18:12:47 | 21,386 | 2,675 | 39 ms | 1, 0 | 962 µs |
| 18:13:13 | 21,338 | 2,670 | 42 ms | 1, 0 | 964 µs |
| 18:13:40 | 21,541 | 2,695 | 43 ms | 1, 0 | 963 µs |

The longest wait is from the end of one transfer to the end of the next as the ESP32 sees it, its own driver included.
Before the pins moved and any program was replaced it was 962 µs too, 963 µs in two runs. In each run the corrected
copy was in step after its first start, and the 256 bytes were the same on the chip's tape, read over the bus at the
end, and in the ESP32.

[`repair.txt`](repair.txt) has every run of the day. The first three did not pass:

| Run | |
| --- | --- |
| 18:09:19 | The FPGA had loaded without starting: every output read 0. The image was loaded again |
| 18:09:51 | The faulty program made errors before the two pins moved. They were floating beside the clock line, and the ESP32's error messages filled its serial line |
| 18:10:38 | The repair went through, 21,107 transfers without an error. The faulty program still made errors before the two pins moved, because the four other unused pins were floating |

After that the Pico pulled the unused pins up. The faulty program then made no error until the two moved, in all six
runs.

Before them the ESP32 tested itself ([`selftest.txt`](selftest.txt)). After them its older steps ran once with the same
programs: [1,000 takeovers](i2c400.txt), 42,715 transfers without an error; [500 programs written into the silent
copy](update.txt), 60,193 without an error; and [the memory without an understudy](i2calone.txt), 38 transfers broken
by 40 stops.

## The host lost halfway

`python run.py cuts` ends step 4 early, in the same evening and with the same wires. The host of the installation stops
after each of its 33 frames in turn, and in the frames that write the program after each of the 112 words, with half of
the next one sent. The next host knows only the certified image. It takes back a swap that may be waiting, reads which
copy drives, writes the whole page of the other copy, watches it and gives it the pins. Then it stops that copy, and the
other one has to take over.

| Run | Installations cut off | Finished | The ESP32's transfers | With an error | Longest wait |
| --- | ---: | ---: | ---: | ---: | ---: |
| 18:28:32 | 145 | 145 | 66,072 | 0 | 963 µs |
| 18:29:13 | 145 | 145 | 66,009 | 0 | 962 µs |
| 18:29:46 | 145 | 145 | 65,786 | 0 | 962 µs |

In 137 of the 145 the next host found one copy running, and in one the swap had already gone through. All runs are in
[`cuts.txt`](cuts.txt), with a first one at 18:26 that failed. Its list of changed words had been computed for the
program with the trap, while the page held the one without. The copy that got this mixture stopped, and the one that
drove went on: 3,700 transfers without an error to the end of the run. The list is now computed for the right program.
