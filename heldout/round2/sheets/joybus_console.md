# Joybus console: interface sheet

Pool 20. The chip is the console on a Nintendo 64 or GameCube controller port: it sends the
host's commands on the one data line and reads the controller's answers. Nintendo has
published no specification. The sources are public descriptions made by measurement, and
where they give no tolerance the model's windows are its own (below):

- N64brew wiki, "Joybus Protocol", revision 5942 (5 October 2026): the line high at rest, a
  device not sending leaving it alone; a Zero, a One and the Controller Stop Bit 4 µs, the
  Console Stop Bit 3 µs; commands of 8-bit bytes then the Console Stop Bit, answers of one
  byte or more then the Controller Stop Bit; the command table (0x00 Info and 0xFF Reset,
  1 out and 3 back; 0x01 Controller State, 1 and 4; 0x02 Read Controller Accessory, 3 and
  33; 0x43 GameCube Long Poll, 3 and 10; 0x40 Short Poll, 8 back); no answer to an
  unsupported command; an accessory read answered within about 62.5 µs. Its figures
  Joybus_Bits.svg (the Stop Bits' halves, read from the drawing: the console's 1 µs low and
  2 µs high, the controller's 2 µs and 2 µs) and Controller-response.svg (the N64 answer's
  bit order).
- J. (int03.co.uk), "Nintendo Gamecube Controller Protocol" (8 March 2004): an
  open-collector line with a pull-up; a 0 is 3 µs low then 1 µs high, a 1 is 1 µs low then
  3 µs high; the leftmost bit first.

Written directly by the project, model and program by the same author, not in separate
sessions as round 1's were.

## Pins (bank A)

| Pin | Default | Direction | Line |
| --- | ---: | --- | --- |
| `PIN_DATA` | 0 | open drain, with the pull-up on the board | the controller's data line |

## Parameters

| Name | Default | Range | Meaning |
| --- | ---: | --- | --- |
| `CTX` | 0 | 0 to 3 | the context the program runs in |
| `CLK_KHZ` | 25000 | 20,000 to 50,000 | the chip's clock |
| `PIN_DATA` | 0 | 0 to 7 | as above |
| `TAPE` | 0 | 0 to 221 | the tape words used: `TAPE` to `TAPE` + 34 |

## Host mailbox

To the program, one word a command: [31:8] up to 3 command bytes, the first in [31:24];
[7:6] how many (1 to 3); [5:0] the answer bytes to read (0 to 33).

From the program, for each command: a status word, [7:0] the bytes read, [8] fewer than
asked (no answer within 100 µs of the Console Stop Bit, no next bit within 8 µs, or a bit
held low), [9] no Controller Stop Bit after them; then the bytes read, four to a word, the
first in [31:24], the last word padded with zeros.

## What the program does

Each bit it sends starts with the line pulled low; a 1 lets it go after 1 µs, a 0 after
3 µs; the next bit 4 µs after the first edge. Then the Console Stop Bit, low 1 µs, and the
line left alone. It reads each answer bit from that bit's own falling edge: high again within
2 µs is a 1, still low a 0. The controller's clock therefore does not matter. All the
per-bit bookkeeping is done in the bit's low phase, so the program keeps up at 20 MHz and
over.

Left out: commands of more than 3 bytes (0x03 and 0x05 writes, 35 and 10 bytes), the 1 ms
reset pulse, and interpreting the answers (the host's).

## What the model checks

`sw/escmodels/joybus.py`, a controller that answers the commands it is given (N64, GameCube,
or one with an accessory), after a delay, with its own clock off by a factor. It decodes the
console's pulses by their low time and checks:

- a 1 low 0.5 to 1.5 µs, a 0 low 2.5 to 3.5 µs;
- 3.5 to 4.5 µs from one falling edge to the next;
- whole bytes and the Console Stop Bit, low like a 1;
- the console not pulling the line during the answer.

The ±0.5 µs windows are the model's: the sources give 1, 3 and 4 µs with no tolerance.

The cases check every command the controller decoded and every word of every report:
- N64 Info, three states, Reset, and an unknown command (no answer);
- GameCube Info, two polls and a long poll;
- a 33-byte accessory read from a controller 5% slow that answers 60 µs late;
- a controller 5% fast that answers at once;
- more bytes asked than the controller sends;
- at 20, 25, 33.333 and 50 MHz.

No sigrok decoder reads Joybus.
