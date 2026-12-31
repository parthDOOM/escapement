# `iec`: Commodore serial bus

**Group:** turnaround. **The chip is the computer**, the controller of the bus between a C64 and its disk drive.

**Source.** J. Derogee, *IEC disected*, 24 February 2008, with J. Butterfield's description from *Compute!*, 1983, and
the timing table and diagrams on pages 9 to 11.

| Pin | Default | Drive |
| --- | ---: | --- |
| `PIN_ATN` | 0 | open drain |
| `PIN_CLK` | 1 | open drain, shared |
| `PIN_DATA` | 2 | open drain, shared |

All three are pulled up on the board. A line is *true* when it is low.

**Parameters.** None.

## On the wire

- **Byte:** the talker holds CLK low and the listener DATA low. The talker lets CLK go, the listener lets DATA go when
  it is ready, however long that takes. The talker pulls CLK low 40 µs later, within 200 µs. Then come eight bits,
  least significant first: DATA is set up for 20 µs or more with CLK low, and CLK is high for 60 µs or more. A 1 is
  DATA high.
- **Acknowledgement:** with CLK low after the last bit, the listener pulls DATA low within 1 ms. If not, that is a frame
  error. The next byte starts 100 µs later or more.
- **Last byte (EOI):** the talker leaves CLK high for more than 200 µs after the listener is ready. The listener pulls
  DATA low for 60 µs or more and lets it go, and the talker goes on within 60 µs. As a listener, the chip signals after
  250 µs and holds DATA for 80 µs.
- **Commands** are bytes with ATN low. When ATN falls, a device answers within 1 ms by pulling DATA low. If none does,
  no device is present. `20` + n is listen, `40` + n talk, `3F` unlisten, `5F` untalk, `60` + c, `E0` + c and `F0` + c
  the secondary addresses. ATN is let go 20 µs or more after the last acknowledgement.
- **Turnaround** after a talk command and its secondary address: the chip pulls DATA low, lets ATN go, and 20 to 100 µs
  later lets CLK go. The device pulls CLK low, holds it for 80 µs or more, and is the talker.

## Host words

| Direction | Word |
| --- | --- |
| To the program | `[31:28]` = 1: send byte `[7:0]`, with ATN low if `[8]`, as the last byte if `[9]`, and let ATN go afterwards if `[10]`. = 2: turn around. = 3: receive one byte. = 4: let all lines go |
| From the program | one word for each: `[31:28]` as asked, `[7:0]` the byte received, `[8]` it was the last, `[9]` no device, `[10]` frame error, `[11]` nothing came for 65 ms (ours) |

## Worked example

- Read the drive's error channel: `48` and `6F` with ATN, turn around, receive until the last byte, `5F` with ATN.

## Bad peer

No device, a device that stops acknowledging, one that takes 30 ms to be ready, one that goes silent as a talker, a file
that is not there (it lets CLK and DATA go after the turnaround). After each, the error channel can be read.

## Violations the checker must reject

A bit with CLK high for 30 µs; a byte started before the listener was ready; an EOI not answered; CLK let go before ATN
in the turnaround; both ends holding CLK after it.

**Left out:** SRQ, the reset line, fast loaders, the faster timing of the VIC-20.
