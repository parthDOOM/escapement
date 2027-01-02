# Projects taken to the board with `esc deploy`, 2 January 2027

[The bench](../../tangprimer25k/README.md) with its 32 wires and nothing else: version 4.0 on the FPGA (`chip.fs`
SHA-256 `20bf9e1e...`, seed 13, its [manifest](../2026-12-28-bench/chip-seed13.MANIFEST)) at 25 MHz, and a Pico W with
MicroPython 1.24.1 as host, clock and other end. `esc` was installed from its wheel into an empty environment. The
projects are the [templates](../../../docs/37-TEMPLATES.md) as `esc new` makes them, the EEPROM's with `"mode":
"standard"`. Times are IST.

| Time | Project | The other end | Result |
| --- | --- | --- | --- |
| 07:55 | [`uart-send`](uart.txt) | the Pico's UART, 115,200 baud | 7 of 7 bytes, twice |
| 07:55 | [the same, one expected byte changed on purpose](uart.txt) | the same | fails at step 1, byte 3: 20 expected, 21 found |
| 07:55 | [`i2c-eeprom` in Fast mode](eeprom.txt) | MicroPython's I²C controller | refused before the port was opened: this controller is slower |
| 07:55 | [`i2c-eeprom`](eeprom.txt) | the same, 100 kHz | 6 of 6 transactions, twice |
| 07:55 | [the same with other, shorter contents](eeprom.txt) | the same | 2 of 2; the cells that only the first contents had filled read 00 |
| 07:55 | [the first again, one expected byte changed on purpose](eeprom.txt) | the same | fails at step 2, byte 4: 46 expected, 45 found |
| 07:56 | [`midi-send`](midi.txt) | the Pico's UART, 31,250 baud | 6 of 6 bytes |
| 07:56 | [`i2c-eeprom`, over and over](cable.txt) | MicroPython's I²C controller, 100 kHz | 7 loads passed; the Pico's USB cable was pulled in the eighth |
| 07:57 | [the cable back in](cable.txt) | both | `i2c-eeprom` and `uart-send` pass |
| 08:14 | [`i2c-eeprom` at 0x52, the controller still asking at 0x51](address.txt) | MicroPython's I²C controller, 100 kHz | fails at step 2, acknowledgement 1: nobody at 0x51 answers any of its steps |
| 08:14 | [the same image, the controller asking at both](address.txt) | the same | 6 of 6: 0x51 not acknowledged before and after 0x52 was read, and a byte written at 0x52 reads back |
| 08:14 | [the same, its controller moved with `--and-peer`](address.txt) | the same | 6 of 6 transactions |

In every run that reached the chip the board's answers equal the simulator's, every program and tape word read back as
written, and the chip reports no fault. Its least lead was 9 ticks with the UART and with MIDI and 2 with the EEPROM.

The cable came out after the tape was written and before it was compared. `esc` ended with status 4, said that the chip
was stopped and its tape not yet compared, and tried nothing again. With the Pico gone, `esc doctor` and `esc deploy`
name the missing port. After its return `esc monitor` says that nothing is deployed, and the next `esc deploy` loads
everything anew.
