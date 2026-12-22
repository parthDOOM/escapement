# I2S transmitter (Philips format, 16-bit stereo): interface sheet

Pool 2. The chip is the controller transmitter: it generates SCK and WS and sends SD. The
other end is a receiver in target mode. Specification: NXP UM11732, *I2S bus specification*,
Rev. 3.0, 17 February 2022 (a reconstruction of the Philips specification of February 1986,
revised 5 June 1996).

Written directly by the project, model and program by the same author, not in separate
sessions as round 1's were.

## Pins (bank A)

| Pin | Default | Direction | Line |
| --- | ---: | --- | --- |
| `PIN_SCK` | 0 | output, push-pull | SCK, the continuous serial clock |
| `PIN_WS` | 1 | output, push-pull | WS, word select: 0 left (channel 1), 1 right (channel 2) |
| `PIN_SD` | 2 | output, push-pull | SD, serial data |

## Parameters

| Name | Default | Range | Meaning |
| --- | ---: | --- | --- |
| `CTX` | 0 | 0 to 3 | the context the program runs in |
| `CLK_KHZ` | 25000 | 4,000 to 50,000 | the chip's clock |
| `FS_HZ` | 16000 | up to `CLK_KHZ * 1000 / 960` | the sample rate, each channel |
| `PIN_SCK`, `PIN_WS`, `PIN_SD` | 0, 1, 2 | 0 to 7, distinct | as above |
| `UNDER` | 0xFF | a tape word | the count of silent frames sent |

SCK's period is 2H ticks, H = `CLK_KHZ * 1000 / (64 * FS_HZ)` rounded to the nearest tick,
so the rate is the nearest the chip's clock allows: 16,276 Hz for 16 kHz at 25 MHz, 48,828 Hz
for 48 kHz at 50 MHz. H must be at least 15 (the program refuses to build below it).

## Host mailbox

To the program, one word per frame: the left sample in [31:16], the right in [15:0], 16-bit
two's complement. The program sends nothing back. Its first word starts the clock; from then
on SCK and WS never stop. A frame for which no word has arrived in time (by halfway through
the frame before) is sent as silence, (0, 0), and counted in tape word `UNDER`. A host keeps
the mailbox from running dry by pushing whenever it has room (two words).

## What the program does

Philips I2S (UM11732 sections 3 and 4): each frame is 32 SCK periods, the left word then the
right, 16 bits each, MSB first; WS changes one clock period before each word's MSB, with the
previous word's LSB. SD and WS change after SCK falls, so the receiver latches them on the
rising edge. As the controller, it keeps a fixed mark/space ratio (1:1).

Left out: other word lengths (the specification lets transmitter and receiver differ; this
sends 16), the left- and right-justified variants, target mode (SCK and WS from elsewhere), a
master clock (MCLK, not part of I2S), and mono.

## What the model checks

`sw/escmodels/i2s.py`, a receiver that latches SD and WS on SCK's rising edges:

- SCK steady (every period within a tick of the first) and continuous (no gap of 1.5T);
- SCK HIGH and LOW each at least 0.35T (Table 3);
- SD and WS change after a rising edge, never in its tick (hold thtr >= 0), and within 0.8T
  of it (delay tdtr, measured from the rising edge, Table 3 note [5]);
- every word is 16 bits between WS changes, left then right;
- SCK's period is 1 / (32 FS_HZ) within 5% (the sheet's rate; the specification does not set
  one).

The cases check the decoded frames against the host's words in order, that silence appears
only where the host fell behind, and that `UNDER` counts it.
