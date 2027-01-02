# The C host on an ESP32, 2 January 2027

[`sw/chost`](../../../sw/chost) on an ESP32 as the chip's host. Version 4.0 on the FPGA (`chip.fs` SHA-256
`20bf9e1e...`, seed 13, its [manifest](../2026-12-28-bench/chip-seed13.MANIFEST)) at 25 MHz. The Pico W makes the clock
and the reset and is the other end of the chip's pins, with its own UART and MicroPython's I²C controller. It leaves
CS_n, SCK and MOSI to the ESP32 ([wires and steps](../../esp32/README.md#the-c-host-2-january-2027)). The sketch is
built with GCC 15.2.0, from the library and three images as `esc header` writes them. Times are IST.

| Time | Run | Result |
| --- | --- | --- |
| 08:42 | [`first-try.txt`](first-try.txt) | no load: every answer came one bit late |
| 08:44 | [`ways.txt`](ways.txt) | the port driven in five ways |
| 08:44 | [`second-try.txt`](second-try.txt) | 32 of 33: the bench expected a program word to be refused during a run, and the chip takes one |
| 08:45 | [`run-1.txt`](run-1.txt) | 33 of 33 |
| 08:45 | [`run-2.txt`](run-2.txt) | 33 of 33 |

## One bit late

The chip moves MISO on between 2 and 4 of its clock periods after SCK rises, 80 to 160 ns at 25 MHz. The ESP32's SPI
unit, as Arduino's core 4.0.0 sets it up for mode 0, takes the level later than that, so it read the version as 8 in
place of 12. The library then sent nothing that changes the chip. With `SPI_MISO_DELAY_MODE` at 1, 2 or 3 the unit reads
every answer right from 200 kHz to 3 MHz, and so does the loop of [`example.c`](../../../sw/chost/example.c), which
looks just before SCK rises. The two runs use mode 2, half an SCK period, and keep mode 0 as the comparison.

## What ran

| | Result |
| --- | --- |
| A chip in reset, another clock, an image with one bit changed | refused, the last two before the first frame |
| A UART transmitter, and an EEPROM with 256 words on the tape, loaded with buffers of 16, 67 and 1,027 bytes, at 1 to 3 MHz and pin by pin | read back right each time; with 67 bytes at 3 MHz 0.90 and 12.20 ms |
| The exchange fails at each of the 63 frames of a load | 63 loads end there, the chip stopped |
| One bit turned over in an answer, one frame after the other | each of the 28 frames that read something back finds it, the chip stopped |
| Bytes through `esc_push`, as fast as the mailbox takes them | 4,008 of 4,008 at the Pico's UART; a full mailbox was reported over 400 times and no word was lost |
| A tape word written during the run | refused, reported, cleared, and the program goes on |
| The EEPROM read and written by the Pico's I²C controller | right, and `esc_read_tape` finds the written byte during the run |
| Bytes from the Pico's UART through `esc_pop` | 320 of 320 |
