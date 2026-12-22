# KNX TP1 sender: interface sheet

Pool 17. The chip is a sender on a KNX TP1 bus, through a transceiver in analog mode (one that
leaves the bit coding to its host): it waits for the bus to be free, sends the host's
telegram with its check field, hears the acknowledgement, and repeats as the data link layer
does. The KNX Association's own specification is not public. What was used:

- KNX Association, *Serial Data Transmission and KNX Protocol* (KNX Tutor Seminar course
  material, Serial Data Transmission_E0808f, 2013), 2.3.7 (the telegram: control field
  1 0 R 1 P P 0 0, R 0 in a repetition, the priorities; source, receiver, the length octet; the
  check field, odd parity over all characters; IACK CCh, INACK 0Ch, BUSY C0h; CSMA/CA; system
  and alarm priority and repetitions sent once the bus is free, lower priorities 3 bit times
  later (t1); characters start-stop with even parity and one stop bit, 2 bit times apart (t4),
  13 each; a break of one character after the telegram, the next for the acknowledgement;
  50 bit times of bus idle after it (t3)) and 2.3.8 (9.6 kbit/s; a 0 is a pulse 35 µs into a
  104 µs bit);
- onsemi, *NCN5121 Transceiver for KNX Twisted Pair Networks*, NCN5121/D Rev. 5 (January
  2026): "KNX Bus Interfacing" (each bit period 104 µs, logic 0 an active pulse of 35 µs),
  the analog mode, and the Set Repetition Service (after BUSY, repeat once the bus has been
  idle 150 bit times; after INACK, a corrupt acknowledgement or none within 30 bit times, once
  it has been idle 50; 3 of each by default).

Written directly by the project, model and program by the same author, not in separate
sessions as round 1's were.

## Pins (bank A)

| Pin | Default | Direction | Line |
| --- | ---: | --- | --- |
| `PIN_TX` | 0 | output, with a pull-down on the board | to the transceiver's driver: high for an active pulse |
| `PIN_RX` | 1 | input | from its receiver: low while a pulse is on the bus, anyone's |

The NCN5121 says its analog-mode pins are inverted without saying against what. The sheet
defines the two lines by function, and a board with the other polarity adds an inverter.

## Parameters

| Name | Default | Range | Meaning |
| --- | ---: | --- | --- |
| `CTX` | 0 | 0 to 3 | the context the program runs in |
| `CLK_KHZ` | 25000 | 4,000 to 50,000 | the chip's clock |
| `PIN_TX`, `PIN_RX` | 0, 1 | 0 to 7, distinct | as above |
| `TAPE` | 0 | 0 to 227 | the tape words the program uses: `TAPE` to `TAPE` + 28 |

## Host mailbox

To the program, a telegram a character a word, the control field first, without the check
field: [7:0] the character, [8] 1 on the last. At most 22 characters, so 23 with the check
field: the longest standard telegram.

From the program, one word for each telegram:

| Bits | Meaning |
| --- | --- |
| [7:0] | the last acknowledgement: CCh (IACK), 0Ch (INACK), C0h (BUSY), 00h when none came or it was malformed |
| [15:8] | the transmissions begun, those cut short by lost arbitration included |

1000h answers a telegram of more than 22 characters, which is not sent.

## What the program does

- Bus access: it waits until the bus has been idle 50 bit times, counted again from the end
  of any pulse, and 3 more for a low priority telegram (P P 01 or 11) that is not a repetition.
- Each bit is 1/9600 s: TX goes high at the bit's start for a 0 and low 35 µs later, and RX is
  read 17 µs in.
- A bit the bus did not carry as sent ends the transmission: a 1 heard as a 0 is lost
  arbitration, a 0 heard as a 1 a bus that did not take it. The telegram goes again, unchanged,
  once the bus is free.
- After the check field it watches for the acknowledgement up to 30 bit times past the stop
  bit, and reads it 15 µs into each bit.
- Repetitions, with R 0 and the check field changed to match: after INACK, a malformed
  acknowledgement or none, up to 3, once the bus has been idle 50 bit times; after BUSY, up
  to 3, once it has been idle 150.

Left out: receiving telegrams (the chip is a sender), sending acknowledgements, extended
frames, and polling telegrams.

## What the model checks

`sw/escmodels/knx.py`, the bus with the devices that acknowledge, answering each whole
telegram as the case says (IACK, INACK, BUSY, none, or CCh with its parity wrong), and a rival
sender if the case asks:

- every pulse 34 to 36 µs (the sources give 35 µs with no tolerance; the chip's is a whole
  number of ticks), and within 2 µs of its character's start plus a whole number of bits;
- every character a start bit, eight data bits, even parity and a stop bit, the next one
  13 bit times later, no sooner;
- every telegram whole: control field 1 0 R 1 P P 0 0, L + 8 characters for the length
  field's L, the check field right; cut short only by a lost arbitration;
- the bus idle before each telegram: 50 bit times, 150 after a BUSY, and 3 more for a low
  priority telegram that is not a repetition;
- against the rival: no 0 of the chip's where the rival sends a 1, and no pulse at all after
  the chip has sent a 1 against the rival's 0.

The cases check every attempt on the bus and every reply against the rules above: IACK at
once; INACK, none and a malformed acknowledgement then IACK; BUSY until the program gives up;
INACK until it gives up; a rival that wins in the control field, with the receiver 5 µs slow;
a telegram too long, refused, then the longest one; at 4, 25, 33.333 and 50 MHz.

No sigrok decoder reads KNX TP1.
