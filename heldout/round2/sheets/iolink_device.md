# IO-Link Device: interface sheet

Pool 18. The chip is an IO-Link Device behind a transceiver: it is woken by the Master,
answers on one transmission rate, serves Direct Parameter page 1, follows the MasterCommands
through STARTUP, PREOPERATE and OPERATE, and in OPERATE sends 8 bits of input Process Data
from the host. Specification: IO-Link Community, *IO-Link Interface and System Specification*
V1.1.4 (June 2024), public. Used:
- 5.3.3.1 and Figure 21 (the UART frame);
- Table 9 (COM1 4,8, COM2 38,4, COM3 230,4 kbit/s; the eye diagram's r 0,65 and s 0,22);
- Table 10 (TWU 75 to 85 µs; TREN at most 500 µs);
- 7.3.2 and Table 42 (the rate search; TDSIO 60 to 300 ms);
- 7.3.2.3 (Fallback);
- 7.3.3 (the Device message handler: MaxUARTframeTime; no answer to a checksum error or the
  wrong M-sequence type);
- A.1 (MC, CKT, CKS, the checksum and its compression);
- A.2 (TYPE_0, TYPE_2_1);
- A.3 (t1, t2, tA);
- Tables A.7 to A.10;
- B.1 (Direct Parameter page 1, the MasterCommands).

Written directly by the project, model and program by the same author, not in separate
sessions as round 1's were.

## Pins (bank A)

| Pin | Default | Direction | Line |
| --- | ---: | --- | --- |
| `PIN_RX` | 0 | input | the transceiver's receiver: the C/Q line as UART levels, idle high, a start bit low; the wake-up pulse low |
| `PIN_TX` | 1 | output | the transceiver's transmit data, idle high |
| `PIN_EN` | 2 | output | the transceiver's driver enable: high while the Device sends |

## Parameters

| Name | Default | Range | Meaning |
| --- | ---: | --- | --- |
| `CTX` | 0 | 0 to 3 | the context; at 315 words it also takes the page of context `CTX` XOR 2, which must not be in use |
| `CLK_KHZ` | 25000 | COM1 4,000 to 50,000; COM2 7,680 to 50,000; COM3 46,080 to 50,000 | the chip's clock |
| `COM` | 2 | 1, 2 or 3 | the Device's one transmission rate |
| `VENDOR_ID`, `DEVICE_ID` | 0x0888, 0x0A0B0C | 16 and 24 bits | page 1's identification (a real Device's are assigned) |
| `PIN_RX`, `PIN_TX`, `PIN_EN` | 0, 1, 2 | 0 to 7, distinct | as above |
| `TAPE` | 0 | 0 to 193 | the tape words used: `TAPE` to `TAPE` + 62 |

The program refuses a clock that cannot check a message and build its answer before tA, or
whose bit time misses the rate by more than 0.9% (an edge would leave the eye over 11 bits).

## Host mailbox

To the program: each word is the input Process Data, [7:0]. Until the first one the Device
reports its Process Data invalid (PD status 1). From the program, one word for each
MasterCommand: [7:0] the command, [10:8] the state after it (0 SIO, 1 STARTUP, 2 PREOPERATE,
3 OPERATE). If the host's mailbox is full the word is dropped.

## What the program does

- **Wake-up:** in SIO, RX low for 50 µs and high again by 120 µs is a wake-up request (a COM1
  start bit, 208 µs, is not), and the Device is ready at once.
- **Receiving:** a Master message is read frame by frame, each sampled mid-bit from its start
  bit. It ends when no start bit follows within 1.5 bit times of a stop bit: 2 frames for a
  read, 3 for a write.
- **No answer:** a frame without start, stop and even parity, or a message of the wrong length,
  checksum (seed 52h, compressed per A.1) or M-sequence type. The program then waits for 12
  quiet bit times.
- **Message types:** TYPE_0 in STARTUP and PREOPERATE, TYPE_2_1 in OPERATE.
- **Page 1:** reads return the page's octet (page 2 and other channels: 0). Writes store
  MasterCycleTime, RevisionID and DeviceID and ignore the rest. MasterCommand 97h, 9Ah and
  99h change the state after the answer.
- **The answer:** 8 bit times after the last stop bit (tA 1 to 10). Its frames are LEAD ticks
  apart (t2), the driver on half a bit before and off at the last stop bit's end. In OPERATE it
  carries the Process Data.
- **Back to SIO:** 150 ms after a wake-up with no valid message (TDSIO), or 450 ms after
  Fallback (after 3 MasterCycleTimes, 398,4 ms at most, and before TFBD, 500 ms), checked to
  within 65536 ticks.

Left out: ISDU, Events, output Process Data, M-sequence types other than TYPE_0 and
TYPE_2_1, an SIO switching output (ProcessDataIn's SIO bit is 0).

## What the model checks

`sw/escmodels/iolink.py`, a Master port. It sends the wake-up pulse, tries COM3, COM2 and COM1
with TDMT between them, and sends each message's frames back to back. It checks:

- nothing sent outside an answer window, and the driver never on while the Master sends;
- each frame start, D0 to D7, even parity and stop, every edge within the eye (−0,22 to
  +0,35 bit times of its place);
- tA 1 to 10 bit times, t2 at most 3, the CKS checksum, the driver off from 0,22 bit times
  before the last stop bit's end to a bit time after.

The cases say for every message whether and how it should be answered, from the rules above:
- the rate search at each rate;
- startup reading page 1, MasterIdent, PREOPERATE, MasterCycleTime and OPERATE;
- Process Data changed by the host mid-run, and invalid when it gave none;
- a checksum error, the wrong type, messages of 1 and 4 octets, writes to read-only and
  read-write addresses, page 2 and the diagnosis channel;
- Fallback still answered 3 cycles later and silent after 460 ms;
- TDSIO;
- clocks of 4, 8, 25, 33.333 and 50 MHz, with and without the receiver's echo of the Device.

No sigrok decoder reads IO-Link.
