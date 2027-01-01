# An EEPROM written, read and probed, 1 January 2027

The bench, image and wires of [the flash and the display](../2026-12-28-flash-display/RUNLOG.md): version 4.0 on the
FPGA (`chip.fs` SHA-256 `20bf9e1e...`, seed 13, its [manifest](../2026-12-28-bench/chip-seed13.MANIFEST)), a Pico W as
its host and an ESP32. A module sold as AT24C256 takes the display's place on SCL and SDA
([circuit](../../esp32/eeprom.svg)). Its chip is marked `24C256N`, and the 3.3 V comes from the Dock. It answers at
0x50, and also at 0x58, which these runs never use. Times are IST.

| Time | Run | Result |
| --- | --- | --- |
| 17:15 | [`first-try.txt`](first-try.txt) | stopped at the check of the wires, before anything was sent to the memory: its ground wire was in a 3.3 V pin |
| 17:30 | [`eeprom.txt`](eeprom.txt) | pass |
| 17:32 | [`eepair.txt`](eepair.txt) | pass |
| 17:35 | [`probe.txt`](probe.txt) | pass |
| 17:39 | [`eekeep.txt`](eekeep.txt) | pass |

## `eeprom`

`i2c_burst` fills the memory at 400 kHz, two transfers to a page of 64 bytes. After each transfer the Pico has the chip
ask for the address until the memory answers again. It refused 2,048 times in 1,024 transfers, while it was storing.
The ESP32 read all 32,768 bytes, none wrong. Then the ESP32 wrote the last 8,192 bytes, the longest write taking 2.7
ms, and `i2c_ctrl` read all 32,768, each by a random read of its own. None was wrong and no read was refused.

## `eepair`

Both programs again, now with an understudy, and the copy that drives stopped once in each transfer at a random moment.

| | Stops | Inside a transfer | Of those inside a byte | Result |
| --- | ---: | ---: | ---: | --- |
| `i2c_burst` writes 4,096 bytes | 128 | 97 | 55 | no transfer refused; the ESP32 reads every byte right |
| `i2c_ctrl` reads 256 bytes | 256 | 195 | 158 | every byte right |

Each copy was the one stopped in half of them. To compare, `i2c_burst` ran with the understudy switched off and was
stopped once in each of 16 pages: all 16 were wrong.

## `probe`

The four programs of [the probe](../../tangprimer25k/README.md#probing-a-device), the chip at 50 MHz, the ESP32 lifted
out of the breadboard because its pins load the clock line.

| Phase | Shortest accepted, five times of five | One tick shorter |
| --- | --- | --- |
| Clock high | 180 ns, 9 ticks | refused five times of five |
| Clock low | 40 ns | the probe sends nothing shorter |
| Data setup | 20 ns | the same |
| Data hold | 20 ns | the same |

The address that nobody has was asked as often, 75 times, and never acknowledged. The numbers are this module's, at the
chip's pins. They include the time the clock line takes to rise.

## `eekeep`

The Dock, the Pico W and the ESP32 were unplugged, which takes all power from the memory, and the FPGA was loaded
again. The ESP32 and `i2c_ctrl` each read the 23,552 bytes that `eepair` had not overwritten. None was wrong.
