# `unio`: UNI/O master

**Group:** turnaround. **The chip is the master** of a one-wire Manchester bus and works a serial EEPROM on it.

**Sources.** Microchip, *UNI/O Bus Specification*, DS22076D, 2009; Microchip, *11AAXXX/11LCXXX* datasheet, DS22067J,
2011 (command set).

| Pin | Default | Drive |
| --- | ---: | --- |
| `PIN_SCIO` | 0 | driven both ways while the master talks, let go in the slave's bits. Pulled up on the board |

**Parameters.** `BIT_KHZ` (default 50, from 10 to 100).

## On the wire

- Manchester code: a bit period T<sub>E</sub> has its transition in the middle, rising for a 1 and falling for a 0.
  Bytes go most significant bit first, with no gap inside a command.
- **Standby pulse:** SCIO high for 600 µs or more, before a command to another device or after an error. Between two
  good commands to one device 10 µs are enough.
- **Start header:** SCIO low for 5 µs or more, then the byte `55`.
- **After every byte**, the header included, come two bits. In the first the master sends 1 (MAK) to go on or 0 (NoMAK)
  to end. In the second the slave sends 1 (SAK). A bit without a transition is a NoSAK. After the header there is never
  a SAK.
- The master lets go of SCIO for the whole of the SAK bit, and for the eight bits of a byte it reads. The slave's edges
  are up to 0.25 T<sub>E</sub> early or late.
- **Hold:** if the host has no word ready, the master keeps SCIO low from the start of the next MAK bit, for one bit
  period or more, and goes on with a MAK and its SAK bit.
- Without a SAK where one is due, the master ends the command at once and sends a standby pulse before the next.

## Host words

| Direction | Word, one for each byte |
| --- | --- |
| To the program | `[7:0]` the byte, `[8]` first of a command (the program sends the header before it), `[9]` last (NoMAK), `[10]` read this byte, `[11]` standby pulse before the header |
| From the program | `[7:0]` the byte sent or read, `[8]` SAK seen, `[9]` this byte was dropped, because an earlier one got no SAK |

## Worked examples

- Read two bytes from address `0010` of device `A0`: header, `A0 03 00 10`, two bytes read, the second with NoMAK.
- Write enable: header, `A0 96` with NoMAK. Write: header, `A0 6C 00 10` and up to 16 bytes, the last with NoMAK.
- The header at 50 kHz: 5 µs low or more, then eight transitions 20 µs apart: down, up, down, up, down, up, down, up.

## Bad peer

No device at the address, a device that stops answering after a byte, a read bit without a transition, a busy EEPROM
(status bit 0 = 1), a host 300 µs late with a byte. After each, a read returns the right bytes.

## Violations the checker must reject

A transition moved by 0.1 T<sub>E</sub>; a standby pulse of 500 µs; SCIO driven in a SAK bit; a MAK after the last byte;
a SAK reported that was not there.

**Left out:** 12-bit addresses, drift of the bit rate within a command.
