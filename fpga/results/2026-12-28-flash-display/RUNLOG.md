# A flash chip, a display and a keyboard, 28 December 2026

Version 4.0 on the FPGA build with seed 13 (`chip.fs` SHA-256 `20bf9e1e67aa0bfd...`,
[manifest](../2026-12-28-bench/chip-seed13.MANIFEST)), a Pico W as the host, an ESP32, a Winbond W25Q32 on a module, an SSD1306 display and
a laptop's USB port ([the bench](../../esp32/README.md#a-flash-chip-a-display-and-a-keyboard-28-december-2026)). [`summary.txt`](summary.txt)
has a line a run, `logs/` everything said on the ports. Times are IST.

## The flash module

It came with another device's firmware in it. Before the runs the Pico alone erased all of it, wrote and read back 4 MB twice, the second
time with every bit the other way round, and erased its 1,024 sectors one by one. No word was wrong
([log](logs/module-check.txt)). The one BAD in that log is a page timed at 14 ms. The Pico's own memory clean-up was inside that time, and with it
kept out the slowest of the 16,384 pages took 1.1 ms.

## `monitor`

`i2c_timing` drives nothing. It watches the bus while the ESP32 writes to the display. The Pico records the same two wires, a sample for each
tick of the chip ([log](logs/monitor.txt)).

| The ESP32's clock | Limits set | Clocks | Reported | Shortest high and low, chip and recording |
| --- | --- | ---: | --- | --- |
| 100 kHz | Standard-mode | 70,326 | nothing | in the recording 126 and 128 ticks |
| 400 kHz | Standard-mode | 138,942 | clock high too short 138,842 times | 32 and 34 ticks, the same in both |
| 400 kHz, again | Standard-mode | 138,942 | 138,819 times | 32 and 34, the same in both |
| 400 kHz | Fast-mode | 282,897 | nothing | in the recording 32 and 34 |
| 100 kHz | Fast-mode | 70,326 | nothing | in the recording 126 and 128 |
| held low | Standard-mode | | one report, after 1,000 µs | |

A tick is 40 ns. The 100 and 123 clocks without a report fit what the [program](../../../firmware/i2c_timing.asm) says of itself: a violation
in the four ticks between its last read and its clear is lost. At 1,963 reports a run and about 67 ticks a clock that would be some 117.

The first attempt ([log](logs/monitor-buffer-full.txt)) sent twice as much at 400 kHz in one go. The Pico keeps 2,730 reports, and its buffer
was full after 193,502 clocks.

## `sniff`

The ESP32 reads the flash, and `spi_sniff` listens on the same wires ([log](logs/sniff.txt)). At 1, 5 and 10 MHz it gave back 746 of 746
frames, 18,049 bytes each time, and nothing of the 54 frames sent with /CS high. With one bit of frame 400 changed, frame 400 alone was
reported as different. Then the ESP32 erased a sector and wrote 4,096 bytes, and the chip heard the erase and every byte.

## `flash` and `flashpair`

`spi_flash` erased, wrote and read two sectors. The ESP32 read the same 8,192 bytes, and the chip read 4,096 that the ESP32 had written
([log](logs/flash.txt)).

With an understudy the driving copy was stopped once in each of 264 commands over eight sectors: 254 stops fell inside a transfer, and 21 of
those while its clock ran. The ESP32 read all 32,768 bytes as sent. With the understudy switched off, each of 16 stops left its page broken
([log](logs/flashpair.txt)).

## `usboled`

One image has `usb_hid` and `i2c_burst`, each with an understudy, so all four contexts are in use. Every character goes to the laptop as a
key and to the display as a picture of 32 bytes, and the copy that drives each is stopped on the way ([log](logs/usboled.txt)).

| Line | At the laptop | Pictures, compared byte for byte on the wire | Display stops inside a transfer | inside a byte |
| --- | --- | ---: | ---: | ---: |
| `escapement 518096`, the number drawn for the run | exact | 17 of 17 | 17 of 17 | 16 |
| `escapement types this line and draws it 0123456789` | exact | 50 of 50 | 50 of 50 | 40 |
| `escapement`, the understudies switched off | `escap`, then nothing | the transfer cut off | | |

Windows saw the keyboard arrive once and leave once a line. Where the keyboard's stops fell within a USB packet was not recorded.

Two attempts came before it.

- **[16:14](logs/usboled-no-laptop.txt).** The cut USB cable had been plugged in while the Dock still ran its own start-up image. Windows gave the
  port up, and D+ stayed high from the laptop's side. On another port, plugged in after the chip was loaded, the keyboard came up at once.
- **[16:30](logs/usboled-arrival-count.txt).** Both lines arrived exactly and all 67 pictures were right. The bench wanted one Windows event for
  an arrival, but a keyboard is three devices to Windows, which come and go together. It now compares their times.

## The display's limits again

The [probe of the morning](../2026-12-28-bench/RUNLOG.md#the-display-0958-to-1007) had run at 50 MHz on the placement that then
[read a wrong value at that clock](../2026-12-28-bench/RUNLOG.md#the-image-1026-to-1105). On this one it finds the same limits.

| Phase | Morning, seed 15 | [17:39](logs/probe.txt), seed 13 | [17:36](logs/probe-with-esp32.txt), seed 13, the ESP32 on the bus |
| --- | --- | --- | --- |
| Clock high | 200 ns; 180 refused | the same | 240 ns; 220 refused |
| Data setup | 40 ns; 20 refused | the same | the same |
| Clock low, data hold | 40 and 20 ns, the shortest the probe sends | the same | the same |

The ESP32's pins and wires load the clock line. It rises later, and more of the high phase that the chip sends is lost.
