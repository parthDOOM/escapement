# MDIO, IEEE 802.3 clause 22 manager: interface sheet

Pool 4. The chip is the station management entity (STA): it sources MDC and reads and writes
the registers of one or more PHYs over MDIO. Specification: IEEE Std 802.3, clause 22, the
management interface. The standard's own text was not at hand while this was written. The
frame and the timing figures are those every reading of clause 22 gives, and were checked
against two sources: the Wikipedia article *Management Data Input/Output* (frame, 400 ns MDC
period, 10 ns setup and hold, PHY output 0 to 300 ns after the rising edge), and IEEE 802.3
interpretation 2-07/02 (2002), which quotes clause 22.2.2.11 of the 1998 edition: "MDC is an
aperiodic signal that has no maximum high or low times", and rules that a PHY may not need
MDC cycles after a frame to act on a write. The 160 ns minimum high and low times are from the
same reading of clause 22 and were not found in either source; the program's half period is
at least 280 ns, so they hold with room.

Written directly by the project, model and program by the same author, not in separate
sessions as round 1's were.

## Pins (bank A)

| Pin | Default | Direction | Line |
| --- | ---: | --- | --- |
| `PIN_MDC` | 0 | output, push-pull | MDC, the management clock, idle low |
| `PIN_MDIO` | 1 | three-state: driven by the STA, released for the PHY's bits and between frames | MDIO, with a pull-up on the board |

## Parameters

| Name | Default | Range | Meaning |
| --- | ---: | --- | --- |
| `CTX` | 0 | 0 to 3 | the context the program runs in |
| `CLK_KHZ` | 25000 | 4,000 to 50,000 | the chip's clock |
| `MDC_KHZ` | 800 | up to `CLK_KHZ / 28` | MDC at most this fast |
| `PIN_MDC`, `PIN_MDIO` | 0, 1 | 0 to 7, distinct | as above |

MDC's period is 2H ticks, H = `CLK_KHZ / (2 * MDC_KHZ)` rounded up, so MDC is never faster than
asked: 781 kHz for 800 kHz at 25 MHz. H must be at least 14 (the program refuses to build
below it), so MDC is at most 893 kHz at 25 MHz and 1.79 MHz at 50 MHz, under the 2.5 MHz clause
22 allows. The program also refuses a period under 400 ns.

## Host mailbox

To the program, one word per frame: the frame from ST to the last data bit, as it goes on the
line, MSB first:

| Bits | Field | Read | Write |
| --- | --- | --- | --- |
| [31:30] | ST | 01 | 01 |
| [29:28] | OP | 10 | 01 |
| [27:23] | PHYAD | the PHY's address | the PHY's address |
| [22:18] | REGAD | the register | the register |
| [17:16] | TA | ignored | 10 |
| [15:0] | DATA | ignored | the value |

The program sends the preamble (32 ones) and then the word. When bit 29 is set (a read) it
drives the first 14 bits, releases MDIO, and pushes back one word: what the line carried in
the frame's last 18 bits. [17] is TA's first bit (1: nobody drives it), [16] TA's second (0
when a PHY answers, 1 when none does), [15:0] the register (0xFFFF from an empty address).
When bit 29 is clear (a write) it drives all 32 bits and pushes nothing. The host gives ST and
TA, so a frame is exactly the word it sent.

## What the program does

Each bit is a period of 2H ticks starting with MDC's falling edge at T: the STA's bit goes out
at T + 1 and MDC rises at T + H, where the PHY samples it (setup H − 1 ticks, hold H + 1). A bit
the PHY drives is sampled at T + 2H − 1, the tick before the next rising edge, 2H − 1 ticks
after the edge the PHY answered: at least 540 ns, beyond its 300 ns. MDC stops low between
frames, with MDIO released (IDLE).

Left out: clause 45 frames (ST 00) are not checked, though the word layout would carry them;
preamble suppression; MDC faster than CLK/28.

## What the model checks

`sw/escmodels/mdio.py`, a PHY at one address (several can share the bus), with registers:

- MDC: at least 400 ns from one rising edge to the next, at least 160 ns high and 160 ns low;
- MDIO while the STA drives it: no change within 10 ns of a rising edge of MDC (setup and
  hold; at the chip's ticks, none in the edge's own tick);
- every frame: 32 preamble ones, ST 01, OP read or write, a write's TA 10, a read's first TA
  bit not driven low; 32 bits, not cut short;
- the STA does not drive MDIO while the PHY does (the board reports the fight);
- the sheet's rate: within a frame, MDC never faster than `MDC_KHZ` and no more than 10%
  slower.

It answers a read of its address 0 to 300 ns after each rising edge (`delay_ns`) and takes a
write at the frame's last rising edge. The cases check every frame on the line, every reply
and every register written against the host's words, with one PHY or two, an address nobody
answers, the PHY at both ends of its window and the fastest MDC the program allows.
