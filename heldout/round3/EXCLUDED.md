# Considered and left out

The rule numbers are those of the [round's page](README.md#how-the-twelve-were-chosen).

| Task | Rule | Reason |
| --- | ---: | --- |
| HX711 load-cell converter, the chip as the converter | 5 | A data bit is due 0.1 µs after the reader's clock edge |
| ISO/IEC 14443 A, the card's side | 5 | The answer sits on an 847.5 kHz subcarrier in step with the reader's field, which the pins do not carry |
| SD card, native bus | 1 | The library drives SD cards over SPI |
| J1850 PWM | 1 | The library has J1850 VPW |
| MSF, WWVB and JJY time codes, IRIG-B | 1 | Pulse-length time codes like DCF77 |
| Sun, XT and AT keyboards | 1 | UART or PS/2 framing |
| LocalTalk | 1 | HDLC framing with another line code |
| Mega Drive controller | 1 | A console pad read by a select line, like the SNES pad |
| TM1638, HT1621 displays | 1 | The TM1637's family of display buses |
| TI HDQ | 1 | One open-drain wire with host-timed slots, like 1-Wire |
| PlayStation controller, DS3234, APA102 | 1 | SPI |
| Pelco-D, DMX RDM, ccTalk, eBUS, LANC | 1 | UART framing |
| Somfy RTS, HCS301 remotes | 1 | 433 MHz remotes like EV1527 and Oregon Scientific |
| AS-Interface, Interbus, HART | 2 | The standards are sold |
| Intel PECI, MIPI SPMI and RFFE | 2 | No public specification |
| IEEE 1149.7 (cJTAG) | 2 | Sold |
| LPC, eSPI, Hyperbus | 4 | Bits of 30 ns and less |
| ADAT Lightpipe | 4 | Bits of 81 ns |
| Maple bus | 4 | Bits of 0.5 µs |
| IEEE-488 (GPIB) | 3 | 16 signal lines |

Amiga keyboard, DiSEqC, Kansas City cassette, PIC ICSP, AVR TPI, PSI5 and X10 met the rules. They were left out to
keep four tasks in each group, before the random number existed.
