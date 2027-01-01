# Stops, swaps and rewritten programs for hours, 31 December 2026 and 1 January 2027

The same bench, image and wires as in [the repair](../2026-12-31-repair/RUNLOG.md): version 4.0 on the FPGA at 25 MHz,
a Pico W as its host, and an ESP32 that writes to `i2c_eeprom` at 400 kHz and reads it back, 60 µs apart, with a read
without an address after every fourth read. The Pico moves two unused pins. The ESP32 compares every byte with its own
copy and ends with a read of all 256. The step is `python run.py soak`.

A host stops the driving copy at a random moment, restarts it and lets it get into step, or swaps the two, or first
writes the program anew into the silent copy's page. Each copy drives half of the time. Every run is here, in order:

| Log | `i2c_eeprom` | Hours | Takeovers | Of them stops | Transfers | Wrong bytes | Other errors |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [`1-first`](1-first.txt) | stores a byte once | 0.07 | 4,418 | 2,195 | 568,586 | 0 | 0 |
| [`2-failed`](2-failed.txt) | once | 0.23 | 15,364 | 7,673 | 1,985,864 | 1 | 0 |
| [`3-stops-once`](3-stops-once.txt), stops alone | once | 0.06 | 10,365 | 10,365 | 502,750 | 1 | 0 |
| [`4-stops-once`](4-stops-once.txt), stops alone | once | 0.18 | 31,082 | 31,082 | 1,505,205 | 5 | 0 |
| [`5-once`](5-once.txt), stops alone | once | 0.75 | 133,690 | 133,690 | 6,406,691 | 11 | 0 |
| [`6-twice`](6-twice.txt), stops alone | twice | 0.75 | 133,490 | 133,490 | 6,406,780 | 0 | 0 |
| [`7-failed`](7-failed.txt) | twice | 0.23 | 26,993 | 23,131 | 1,924,080 | 0 | 1 |
| [`8-four-kinds`](8-four-kinds.txt) | twice | 0.03 | 5,018 | 3,969 | 286,363 | 0 | 0 |
| [`9-night`](9-night.txt) | twice | 10.80 | 1,155,236 | 809,562 | 91,818,944 | 1 | 0 |

`once` is the program of version 4.0. Runs 3 to 5 went on after a lost store and the last two after any error; the
others end at the first. [`check.py`](check.py) computes the table's numbers and everything below from the logs.

## Lost stores

The traffic follows from a seed, so what the memory held before any transfer can be computed. In runs 2 to 5 the ESP32
counted 18 wrong bytes, and 17 of them are in the logs. Each of the 17 was the value from before the last write, at
the first read after that write: a store was lost. The eighteenth, in run 4, was counted without a line in the log,
and we cannot say what it was. This is [the known gap](../../../docs/32-UNDERSTUDY.md#a-store-at-the-takeover) at a
stop of the understudy on the tick of its own store. In run 5 it took one stop in about 12,000.

The program then got a second store of the same byte. After that no store was seen lost in 970,152 stops, 809,562 of
them in the night. A byte that is overwritten before the ESP32 reads it would escape this, with either program.

## The night

10.8 hours without a pause, half a minute of each of four kinds in turn:

| | Stops | Swaps | Transfers | Wrong | Longest from one end to the next |
| --- | ---: | ---: | ---: | ---: | ---: |
| nothing but the traffic | 0 | 0 | 22,904,394 | 1 | 959 µs |
| stops | 464,669 | 0 | 22,989,264 | 0 | 959 µs |
| stops, swaps, and swaps after a restart | 258,559 | 259,357 | 22,989,063 | 0 | 959 µs |
| the same, the page written anew before each restart | 86,334 | 86,317 | 22,934,419 | 0 | 959 µs |

The chip recorded no fault, both program pages read back as written, the 256 bytes were the same on both sides, and
the chip's 32-bit tick counter wrapped 226 times.

**The wrong byte** came at 00:22 in the traffic alone, 2.0 s after the last stop or swap, with both copies in step.
Transfer 28,113,559 read 15 bytes from address 46, and the last of them, at address 60, was 181 instead of 125. No bus
error was reported. It was not a lost store: 181 is not the value before the last write, and the same byte had been
read right ten times since that write, the last time 26 transfers earlier. It was written again before the next read,
so we do not know what the memory held.

181 is what the ESP32's own 16-byte buffer still had at that place from its last read of 15 bytes or more, 18
transfers earlier. So we suspect that the ESP32 reported the read as complete without having delivered its last byte.
A chance match of one byte is 1 in 256, and we looked at a few other explanations first. Nothing recorded the wires,
so this is not shown. A similar fault [is known in Espressif's
driver](https://github.com/espressif/esp-idf/issues/19050) when its interrupt runs on the other core, which it does
not here. The bench counts the run as failed.

## The read that was not acknowledged

Run 7 ended at transfer 1,898,319, a read from address 191, in a half minute of stops, swaps and rewritten pages. The
ESP32 reported "I2C hardware timeout detected" and a missing acknowledgement. Its second attempt succeeded, and 14.6
ms passed between the ends of two transfers instead of 0.96. No byte was wrong, and the chip recorded no fault. The
log does not say which operation the host was at, because the bench kept no list of them yet. It has one since run 8.
The same mix ran for a quarter of the night, 172,651 takeovers, and for another quarter without the rewriting, and the
error did not come again. We do not know its cause.

## To repeat it

`python run.py soak --hours=N` with [the bench's set-up](../../esp32/README.md#running-it); `--once` takes version
4.0's program and `--kind=0` stops alone. ESP32-D0WD-V3 revision 3.1, Arduino core 4.0.0 (ESP-IDF 6.1.1). The FPGA
image is `chip.fs` with SHA-256 `20bf9e1e...`, [seed 13](../2026-12-28-bench/chip-seed13.MANIFEST). The bench's
scripts changed between the runs, and those in the repository made the night.
