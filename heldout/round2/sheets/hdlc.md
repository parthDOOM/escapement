# HDLC framing (flags, bit stuffing, CRC-16/X.25): interface sheet

Pool 7. The chip is both ends' framing on a bit-synchronous link: a sender and a receiver,
each side clocking its own data. Specification: RFC 1662, *PPP in HDLC-like Framing* (STD 51,
July 1994), the HDLC framing of ISO 3309 as the Internet uses it; ISO/IEC 13239 itself was
not at hand. Used: the flag and frame delimiting (3.1), the FCS (3.1 and appendix C), zero-bit
insertion (5.2), invalid frames (5.3), time fill (5.4) and bit order (5.5). RFC 1662 leaves the
electrical layer and the encoding to the equipment (5.5): this sheet fixes them as NRZ, with a
clock wire beside each data wire.

Written directly by the project, model and program by the same author, not in separate
sessions as round 1's were.

## Pins (bank A)

| Pin | Default | Direction | Line |
| --- | ---: | --- | --- |
| `PIN_TXC` | 0 | output | the sender's clock |
| `PIN_TXD` | 1 | output | the sender's data, changed while TXC is low, read on its rising edge |
| `PIN_RXC` | 2 | input | the receiver's clock, from the far end |
| `PIN_RXD` | 3 | input | the receiver's data, read on RXC's rising edge |

## Parameters

| Name | Default | Range | Meaning |
| --- | ---: | --- | --- |
| `CTX_TX`, `CTX_RX` | 0, 1 | 0 to 3, distinct | the sender's and the receiver's contexts |
| `CLK_KHZ` | 25000 | 4,000 to 50,000 | the chip's clock |
| `BAUD` | 64000 | `CLK_KHZ * 1000 / 78` at most | the sender's bit rate |
| `RX_BAUD` | `BAUD` | `CLK_KHZ * 1000 / 200` at most | the fastest rate the receiver is to take |
| `PIN_TXC` to `PIN_RXD` | 0 to 3 | 0 to 7, distinct | as above |
| `TAPE`, `TABLE` | 0xD0, 0xC0 | tape addresses | 3 words; the FCS's 16-word table |

The sender's bit is 2H ticks, H = `CLK_KHZ / (2 * BAUD)` rounded up (never faster than asked),
H at least 39 (escert refutes 38): 320 kbit/s at 25 MHz, 641 kbit/s at 50 MHz. The receiver
needs 200 ticks a bit (its slowest bit is 42 instructions): 125 kbit/s at 25 MHz, 250 kbit/s at
50 MHz.

## Host mailbox

The sender's context: to it, one word a byte, [7:0] the byte and [8] set on a frame's last.
It sends nothing back: it counts frames sent (`TAPE + 1`) and frames aborted (`TAPE + 2`) in the
tape, which the host reads over its link, so it never waits on the host.

The receiver's context: from it, each byte as it completes ([7:0]), the FCS's two among them,
then at the frame's end a status word: [15:0] the frame's byte count, [31:24] 1 good, 2 the
FCS wrong, 3 aborted, 4 not a whole number of octets, 5 under 4 octets. A good frame's last two
bytes are its FCS. The host must take a word per byte time.

## What the program does

The sender sends flags while it has nothing; given a byte, it starts the frame (the flag
before it is the last idle one), and for each byte steps the FCS (a nibble at a time from a
16-entry table in the tape) and sends the 8 bits LSB first, a 0 after every five 1s. After the
byte marked last it sends the FCS, complemented, low octet first, stuffed, then flags. If the
host has no byte when the frame needs one, the frame is aborted: eight 1s, then flags.

The receiver reads a bit at each rising edge of RXC: a 0 after five 1s is dropped, a 0 after
six is a flag, a seventh 1 an abort. Bits go into a byte LSB first; a complete byte is passed
on and stepped into the FCS. At a flag the frame is judged: no bytes (flags back to back, or
idle) is nothing; else the bits since the last byte must be the flag's own six, the frame 4
octets or more, and the FCS's residue 0xF0B8. After an abort, or at the start, it waits for a
flag. Mark idle (1s) after a frame is no abort.

Left out: the 32-bit FCS, NRZI and other encodings, the shared-zero flag (RFC 1662 5.1 says it
SHOULD NOT be used; the sender never sends it, and the receiver takes it as two flags), address and control fields (the
host's), and any clock recovery: both clocks are wires.

## What the model checks

`sw/escmodels/hdlc.py`: `HdlcTap` reads the chip's sender, and checks that its data changes
only while its clock is low, that its clock runs at the sheet's rate (never faster, 5% slower
at most) with its halves within a tick of each other, and that every frame has whole octets, 4
at least, and a good FCS; it counts aborts. `HdlcSource` clocks frames into the chip's
receiver from a script: flags, mark idle, good frames, and frames with a wrong FCS, extra bits,
too few octets, or cut short by an abort.

The cases check the sender's frames on the line and its tape counts (an abort when the host is
late), the receiver's bytes and status words for good frames and each error, both at once on
one link (full duplex), the receiver and the sender at their fastest, and the sender wired to
the receiver. The receiver works at any rate its far end clocks it at, up to its limit, so the
harness's clock control is caught by the sender's side in the receiver's cases, which run full
duplex for that reason.
