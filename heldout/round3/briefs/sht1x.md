# `sht1x`: humidity and temperature sensor

**Group:** responder. **The chip is the sensor.** A controller reads it over two wires that look like I²C and are not.

**Sources.** Sensirion, *Datasheet SHT1x*, version 4.0, July 2008, sections 2 and 3; Sensirion, *CRC Checksum
Calculation*, version 2, December 2011.

| Pin | Default | Drive |
| --- | ---: | --- |
| `PIN_SCK` | 0 | input, from the controller |
| `PIN_DATA` | 1 | open drain, pulled up on the board |

**Parameters.** `MEAS_US` (default 20,000), the time a measurement takes. `RESET_US` (default 11,000).

## On the wire

- SCK is at most 100 kHz, high and low for at least 4 µs each (ours; the part allows more). DATA from the controller
  is stable 0.1 µs before SCK rises until 0.1 µs after it falls.
- The chip changes DATA only while SCK is low, within 2 µs of the falling edge (ours), and holds it to the next fall.
- **Transmission start:** DATA falls while SCK is high, SCK goes low and high again, DATA rises while SCK is high. It
  is recognised at any time and drops whatever was going on.
- **Command:** three address bits, which must be 000, and five command bits, most significant first. After the fall of
  the 8th clock the chip pulls DATA low, and lets go after the fall of the 9th. Any other address or command gets no
  acknowledgement, and the chip ignores the lines until the next transmission start.

| Command | Byte | What follows |
| --- | --- | --- |
| Measure temperature | `03` | DATA is let go. `MEAS_US` later the chip pulls it low and keeps it low until it is read |
| Measure humidity | `05` | the same |
| Read status | `07` | status byte, then CRC |
| Write status | `06` | the controller sends 8 bits, the chip acknowledges |
| Soft reset | `1E` | status becomes 0. Commands in the next `RESET_US` are not acknowledged |

- **Result:** two bytes and the CRC, each most significant bit first. The first bit of the result is the low level that
  announced it. The controller acknowledges each byte by pulling DATA low in the 9th clock. If it leaves DATA high, the
  transfer is over.
- The value is right-aligned: 14 bits for temperature and 12 for humidity, or 12 and 8 when status bit 0 is 1.
- **Status:** bits 0, 1 and 2 can be written and read back. The rest read 0.
- **CRC:** polynomial x⁸ + x⁵ + x⁴ + 1 over the command and every byte the sensor sends, without acknowledgements. The
  register starts with the low four status bits, reversed, in its upper half. The CRC is sent with its bits reversed.
- **Connection reset:** nine or more clocks with DATA high, then a transmission start. The status survives.

## Host words

| Direction | Word |
| --- | --- |
| To the program | `[31:30]` = 1: temperature in `[13:0]`. = 2: humidity in `[11:0]`. The latest value is used, and both are 0 at the start. At low resolution the program drops the lowest 2 or 4 bits |
| From the program | one word for each command acknowledged and finished: `[7:0]` the command, `[15:8]` the status byte written, `[16]` = 1 if the CRC was read to its end |

## Worked examples (from the CRC note)

- Status 0, humidity `0931`: command `05`, result `09 31`, CRC `1A`.
- Status 1, read status: command `07`, answer `01`, CRC `3D`.

## Bad peer

An unknown command (`1F`), an address other than 0, a transfer given up after the first byte, a transmission start in
the middle of a result, clocks during a measurement. After each, a normal measurement is right.

## Violations the checker must reject

A wrong CRC bit; DATA changed while SCK is high; an acknowledgement for `1F`; a result announced 10% early; a
9th-clock acknowledgement held into the next bit.

**Left out:** the end-of-battery bit, the heater's effect, currents and rise times.
