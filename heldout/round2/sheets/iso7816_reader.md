# ISO 7816-3 smart card reader, T = 0, ATR: interface sheet

Pool 5. The chip is the reader (the interface device, or terminal): it clocks the card, resets
it, reads its answer to reset (ATR) and carries T = 0's characters both ways. Specification:
ETSI TS 102 221 V18.4.0 (2026-05), *Smart Cards; UICC-Terminal interface; Physical and logical
characteristics*, which specifies the electrical layer, the character frame and T = 0 as
ISO/IEC 7816-3 does (clauses 5.1, 7.2.1, 7.2.2). ISO/IEC 7816-3 itself, which TS 102 221
refers to for the reset, was not at hand. The reset figures used here (RST low for 400 clock
cycles at least, an answer 400 to 40,000 cycles after RST rises) are ISO/IEC 7816-3's as
secondary sources give them.

Written directly by the project, model and program by the same author, not in separate
sessions as round 1's were.

## Pins (bank A)

| Pin | Default | Direction | Line |
| --- | ---: | --- | --- |
| `PIN_IO` | 0 | open drain, the board's pull-up | I/O (contact C7) |
| `PIN_CLK` | 1 | output, push-pull | CLK (contact C3) |
| `PIN_RST` | 2 | output, push-pull | RST (contact C2) |

Vcc (C1) and the card's ground (C5) are the board's, outside the chip, as are the level
shifters a 5 V or 1.8 V card needs.

## Parameters

| Name | Default | Range | Meaning |
| --- | ---: | --- | --- |
| `CTX`, `CTX_CLK` | 0, 1 | 0 to 3, distinct | the contexts: I/O and RST; CLK |
| `CLK_KHZ` | 25000 | 20,000 to 50,000 | the chip's clock |
| `CP` | 20 | even, 20 or more, CLK 1 to 5 MHz | CLK's period in ticks: 1.25 MHz at 25 MHz |
| `PIN_IO`, `PIN_CLK`, `PIN_RST` | 0, 1, 2 | 0 to 7, distinct | as above |
| `RST_CLKS` | 500 | 400 or more | RST low at a reset, in CLK cycles |
| `TRIES` | 5 | 1 or more | attempts at a character the card refuses |
| `TAPE` | 0xE0 | a tape address | three words, below |

The clock context takes five instructions a period, so CLK is at most `CLK_KHZ / 20`: 1.25 MHz
at 25 MHz, 2.5 MHz at 50 MHz. An etu is 372 CLK periods (F = 372, D = 1, the default: the
program takes no part in a PPS exchange).

## Host mailbox

To the program, one word each:

| Word | Meaning |
| --- | --- |
| `0x01000000` | reset the card: RST low for `RST_CLKS` cycles, then high; the next character is taken as TS |
| `0x02000000 \| byte` | send the byte |

From the program:

| Word | Meaning |
| --- | --- |
| `byte` | a character from the card, its parity right (TS as '3B' or '3F') |
| `0x100 \| levels` | the first character after a reset was no TS |
| `0x200 \| levels` | the card refused a byte `TRIES` times: given up; until the next reset the program drops send words and the line |

Tape: `TAPE` the state (0 direct convention, 1 inverse, 2 waiting for TS, 3 stopped), `TAPE +
1` the error signals sent, `TAPE + 2` the refusals seen.

The program carries characters. T = 0's commands and procedure bytes (TS 102 221 7.2.2.3), and
the answer to reset's structure, are the host's: it knows how many characters the answer has
from T0 and the TDi bytes, which command reads and which writes, and what each procedure byte
asks of it. This is the split of a reader IC and its host.

## What the program does

At power-up I/O is let go, RST is low and CLK runs (the clock context). A reset holds RST low
`RST_CLKS` cycles and raises it. The first character after it is TS: '3B' sets the direct
convention (a 1 high, LSB first), '3F' the inverse (a 1 low, MSB first), and every character
after it is read and sent in that convention.

A character (7.2.1): a start bit, 8 data bits, even parity, each bit an etu. Receiving, WAITP
finds the start bit's leading edge and SAMPLE events take the bits at (n + 0.5) etu; a
character whose parity is wrong is refused, I/O low from 10.5 to 12 etu (7.2.2.4), and not
passed on. Sending, it waits 12 etu from the last leading edge either way (7.2.2.1), sends the
bits at whole etu, lets I/O go at 10 etu and looks at it at 11: low means the card refused the
character, which is sent again at 13 etu, 2 etu after the refusal, up to `TRIES` times.

Left out: PPS and every F and D but the default; T = 1; the waiting times WWT and the ATR's
40,000 cycles, which are coarse (2.9 s and 32 ms at 1.25 MHz) and left to the host; clock stop;
Vcc and its classes; the deactivation sequence; CLK above `CLK_KHZ / 20`.

## What the model checks

`sw/escmodels/iso7816.py`, a card that counts time in its CLK's cycles, answers a reset with
a given ATR in either convention, then runs T = 0 for READ BINARY and UPDATE BINARY (NULL bytes,
the ACK or a byte at a time, '6C' for a wrong length, '90 00'); it can send a character with
its parity wrong once, and refuse a reader's character a given number of times:

- CLK: 1 to 5 MHz, high 40 to 60% of the period;
- a reset: RST low for 400 cycles of a running clock at least, I/O let go by then;
- every character of the reader's: each edge at (n ± 0.2) etu, the parity even, at least
  12 etu between leading edges either way, and after a refusal, sent again no sooner than
  13 etu after the refused one began (2 etu after the refusal seen at 11);
- its error signal on the card's characters: low from (10.5 ± 0.2) etu for 1 to 2 etu, on
  every character sent with its parity wrong and on no other;
- the reader never pulls I/O low while the card sends a 1.

The cases check each answer to reset (with TCK), each response and status word, the host's
notes, and the tape's counts, in both conventions, with TS 102 221's example ATR, card and
reader characters refused, a give-up and warm reset, NULL bytes, a byte at a time, '6C', at 25,
33.333 and 50 MHz, on contexts 2 and 3, and with the earliest and latest answers.
