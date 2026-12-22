# PROFIBUS DP master, data link side: interface sheet

Pool 23. The chip is a PROFIBUS DP master's data link (FDL) on an RS-485 line. It sends the
host's requests and returns the stations' responses, and it does the link's work: framing,
the FCS, the synchronisation pause, the driver, the slot time and retries. The host composes
the DP services on top: Diagnosis (SAP 60), Set_Prm (61), Chk_Cfg (62), Data_Exchange,
Global_Control (58).

The PROFIBUS standard (IEC 61158, EN 50170) is not public, and neither PI's specification
nor a free complete description was found. The sources:
- the open-source DP master profirust (github.com/rahix/profirust, main branch, read December
  2026):
  - `src/consts.rs`: SD1 10h, SD2 68h, SD3 A2h, SC E5h, ED 16h; the DP SAPs;
  - `src/fdl/telegram.rs`: SD1 for 3 octets, SD3 for 11, SD2 otherwise with LE and LEr equal;
    the FCS the sum of DA to the last data octet modulo 256; bit 7 of DA and SA announcing a
    DSAP and an SSAP; a request's FC, the SDN types expecting no reply;
  - `src/fdl/parameters.rs`: the slot time in bits, 100 up to 187.5 kbit/s and 200 at
    500 kbit/s; min TSDR 11 bits; the retry limit, 1 by default;
  - `src/fdl/active.rs`: "Wait for 33 bit times since last bus activity. This synchronization
    pause is required before every transmission."; the slot time counted from the last bus
    activity;
  - `src/phy/serial.rs`: 8 data bits, even parity, one stop bit;
- Siemens, *SIMATIC NET FDL Programming Interface* (2001): the bus parameters' names and
  meanings.

profirust is an implementation, not the standard; where it and the standard might differ
this round could not check.

Written directly by the project, model and program by the same author, not in separate
sessions as round 1's were.

## Pins (bank A)

| Pin | Default | Direction | Line |
| --- | ---: | --- | --- |
| `PIN_RX` | 0 | input | the RS-485 receiver: idle high, a start bit low |
| `PIN_TX` | 1 | output | the transmitter's data, idle high |
| `PIN_DE` | 2 | output | the transmitter's driver enable |

## Parameters

| Name | Default | Range | Meaning |
| --- | ---: | --- | --- |
| `CTX` | 0 | 0 to 3 | the context; at 270 words it also takes the page of context `CTX` XOR 2, which must not be in use |
| `CLK_KHZ` | 25000 | 4,000 to 50,000 | the chip's clock |
| `BAUD` | 500000 | 9,600 to 500,000 bit/s, with a bit 48 ticks or more and within 0.5% of the rate | the line's rate |
| `SLOT_BITS` | 200 | up to 65535 / bit ticks | the slot time (TSL), bit times |
| `MAX_RETRY` | 1 | 1 to 15 | the retries after no valid response |
| `PIN_RX`, `PIN_TX`, `PIN_DE` | 0, 1, 2 | 0 to 7, distinct | as above |
| `TAPE` | 0 | 0 to 117 | the tape words used: `TAPE` to `TAPE` + 138 |

500 kbit/s needs 24 MHz or more; 1.5 Mbit/s and over are left out.

## Host mailbox

To the program, a request an octet a word: DA, SA, FC, then DSAP and SSAP if DA and SA have
bit 7 set, then the data. [7:0] the octet, [8] 1 on the last; 3 to 60 octets.

From the program, a status word for each request, then the response's octets (DA to the last
data octet) four to a word, the first in [31:24]:

| Bits | Meaning |
| --- | --- |
| [7:0] | the response's octets (0 for SC or none) |
| [8] | the response was SC (E5h) |
| [9] | no valid response after the retries |
| [10] | no response expected (SDN: FC types 0, 4, 6) |
| [15:12] | the transmissions |

1000h answers a request of under 3 or over 60 octets, which is not sent.

## What the program does

- **Sending:** the line idle 33 bit times first (TSYN, counted again from any low). Then the
  telegram (SD1, SD2 or SD3 by length, the FCS, ED), its characters back to back, the driver
  on from a bit before the first start bit to the last stop bit's end.
- **Receiving:** the response's first start bit is awaited until the slot time after the
  request's end. Each character is sampled 0.4 of the way into its bits from its own start
  bit. The response ends when no start bit follows within 1.4 bit times.
- **Retries:** a response that is not SC, or SD1, SD2 or SD3 with LE equal to LEr, even parity,
  stop bits, the right length, FCS and ED, or none at all, is retried up to `MAX_RETRY` times,
  each after TSYN.

Left out:
- the token ring: the program is the only master and never sends or takes SD4;
- 1.5 Mbit/s and over: a character's start bit must be caught right after the last stop bit,
  which needs 48 ticks a bit;
- telegrams over 60 octets: DP allows 244 data octets; 60 covers the DP services' requests
  and small stations' data;
- the DP state machines themselves (the host's).

## What the model checks

`sw/escmodels/profibus.py`, a DP station at address 5 answering as the case says (SD1, SD2,
SD3 or SC, after TSDR), with faults planted per request: silent, a wrong FCS, a wrong parity.
It checks:
- every character's edges within a quarter bit of their places (the model's window), start,
  even parity and stop;
- characters back to back (within a bit: the model's reading);
- every telegram's delimiter, LE and LEr, FCS and ED;
- the line idle 33 bit times before each telegram;
- the slot time before sending again after a request with no response;
- the driver off within a bit of the last stop bit, and never on while the station answers.

The cases check every request on the line, retries included, and every report:
- a station brought up (FDL status, Diagnosis, Set_Prm and Chk_Cfg answered SC, data exchange
  in SD2 and SD3, Global_Control as SDN);
- a response missing once, then a wrong FCS and a wrong parity until the program gives up;
- a station that is not there;
- a request too short;
- 9.6, 93.75, 187.5 and 500 kbit/s at 4, 25, 33.333 and 50 MHz, the station answering at
  11 and 60 bit times, with 1 and 3 retries.

sigrok's `uart` decoder reads the line's characters, but there is no PROFIBUS FDL decoder in
this install.
