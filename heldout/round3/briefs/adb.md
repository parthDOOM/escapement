# `adb`: Apple Desktop Bus device

**Group:** responder. **The chip is a device** on the one-wire bus of Macintosh keyboards and mice.

**Sources.** Microchip, *AN591: Apple Desktop Bus*, 1994; Apple, *Inside Macintosh: Devices*, chapter 5, *ADB Manager*
(register 3 and the special handler IDs, tables 5-2 and 5-4).

| Pin | Default | Drive |
| --- | ---: | --- |
| `PIN_ADB` | 0 | open drain, pulled up on the board |

**Parameters.** `ADDR` (default 3), the address after a reset. `HID` (default 1), the handler ID.

## On the wire

- A bit is 100 µs: low 35 µs and high 65 µs for a 1, low 65 µs and high 35 µs for a 0. AN591's text gives the 1's
  numbers for both, its figure 3 shows them as here. The host's times are within 3%. Ours are within 1% (ours).
- **Command:** the host holds the line low for 800 µs (attention) and high for 70 µs, sends eight bits, most significant
  first, and a stop bit 0. The bits are address (4), command (2: 11 talk, 10 listen, 00 other) and register (2).
  `x0` is reset and `x1` is flush.
- **Talk:** 160 to 240 µs after the line rises at the end of the command's stop bit, the addressed device sends a start
  bit 1, two bytes and a stop bit 0. With nothing to say it stays silent.
- **Listen:** the host sends the same format after the same pause.
- **Service request:** a device that has data and was not addressed holds the line low for 300 µs from the start of the
  command's stop bit. It does so on every command until it is asked to talk.
- **Collision:** the device sends a 1 or lets go of the line and finds it still low. It stops at once, keeps its data
  and remembers the collision.
- **Reset:** the line low for 2.8 ms or more, or a reset command. Address, handler and service requests go back to their
  first values, and waiting data is dropped. A low of 776 to 824 µs is an attention. In between nothing is promised.

**Register 0** holds two bytes from the host word. **Register 3** has bit 14 = 1, bit 13 = service requests enabled,
bits 11 to 8 = address, bits 7 to 0 = handler ID. In the answer to a talk the address field is a number of the
program's own choice, so that two devices with one address collide.

**Listen to register 3** with handler ID `FE` changes the address, if the last talk of register 3 had no collision. With
`00` it changes the address and bit 13. Any other handler ID changes nothing. **Flush** drops the data in register 0.

## Host words

| Direction | Word |
| --- | --- |
| To the program | `[15:0]` data for register 0. The program takes the next word when this one has been sent or dropped |
| From the program | `[31:28]` = 1: register 0 was sent, `[15:0]` its data. = 2: data the host wrote to register 2, `[15:0]`. = 3: the address is now `[3:0]`. = 4: reset |

## Worked examples

- Talk register 0 of device 2 is `2C`. Talk register 3 of device 3 is `3F`, and listen register 3 is `3B`.
- Listen register 3 with data `08FE` moves device 3 to address 8.

## Bad peer

A command cut off after four bits, a listen without data, an attention with no command, another device talking at the
same time, a command for another address. After each, a talk of register 0 is right.

## Violations the checker must reject

A start bit 130 µs or 270 µs after the command; a bit 6% too long; a service request from the device addressed; a
service request of 200 µs; data sent on after a collision.

**Left out:** talk registers 1 and 2, handler `FD` (the activator), self-test, power-on key.
