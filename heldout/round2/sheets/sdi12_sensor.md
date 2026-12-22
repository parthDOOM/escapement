# SDI-12 sensor: interface sheet

Pool 3. The chip is a sensor's SDI-12 interface: the link layer, with the commands that need
no measurement answered in the chip and the rest answered by its host. The other end is an
SDI-12 data recorder. Specification: SDI-12 Support Group, *SDI-12: A Serial-Digital
Interface Standard for Microprocessor-Based Sensors*, Version 1.4, 20 February 2023
(public domain).

Written directly by the project, model and program by the same author, not in separate
sessions as round 1's were.

## Pin (bank A)

| Pin | Default | Direction | Line |
| --- | ---: | --- | --- |
| `PIN` | 0 | both: released, or driven while the sensor answers | the data line at logic level: 1 marking, 0 spacing |

SDI-12's data line is one wire with negative logic (3.1: marking -0.5 to 1.0 V, spacing 3.5
to 5.5 V). The pin carries the logic state, so a level shifter or the interface circuit of
appendix A sits between it and the bus. Released, the line is pulled to marking.

## Parameters

| Name | Default | Range | Meaning |
| --- | ---: | --- | --- |
| `CTX` | 0 | 0 to 3 | the context; it also takes its partner's page (the program is 333 words) |
| `PIN` | 0 | 0 to 7 | the data line |
| `CLK_KHZ` | 25000 | 4,000 to 50,000 | the chip's clock |
| `ADDR` | 0x30 ("0") | 0-9, A-Z, a-z | the address at power-up (4.3) |
| `BRK_US` | 9000 | 8,000 to 11,500 | spacing this long is a break (7.0: never under 6.5 ms, always over 12 ms) |
| `RESP_US` | 9000 | 8,500 to 14,500 | the response's first start bit after the command's last stop bit (7.0: 8.33 ms - 0.40 to 15 ms + 0.40) |
| `GAP_MS` | 3 | 2 to 20 | a longer gap between a command's characters ends it unanswered (the recorder's is 1.66 ms at most) |

## Host mailbox

Words carry their kind in [31:24].

To the program:
- **1**, set the address to the character in [7:0] (0-9, A-Z, a-z; others are ignored).
- **2**, the answer to the command last passed up: [7:0] is n, the length of its body (what
  follows the address, before `<CR><LF>`), 0 to 120; then ceil(n / 4) words, four bytes
  each, the first in [31:24]. It must arrive by `RESP_US` - 1 ms after the command; a later
  one is dropped, and the recorder retries.
- **3**, send a service request (4.4.6), `a<CR><LF>`, now.

From the program:
- **1**, a command for this sensor: [7:0] is n, its length with the address and `!`; then
  ceil(n / 4) words, four characters each, the first in [31:24].
- **2**, the address was changed by `aAb!`: [7:0] is the new address.

## What the program does

- **Break and wake (7.0):** spacing for `BRK_US` is a break; then 7.93 ms (8.33 - 0.40) of
  marking, then it looks for an address. Asleep, nothing else wakes it.
- **Characters (4.1):** 1200 baud, start, 7 data bits LSB first, even parity, stop. A
  character with a start, stop or parity error ends the command unanswered; the sensor stays
  awake for the retry (7.2). A stop bit that is spacing and goes on for `BRK_US` is a break.
- **Address (4.3, 7.0):** a command for another address sends it to standby. `?` is
  accepted only as `?!`.
- **Answers:** `a!` and `?!` with `a<CR><LF>`, `aAb!` with `b<CR><LF>` (b valid; the host is
  told), in the chip. Every other command for this address goes to the host; the program
  sends `a`, the host's body, `<CR><LF>`. Without an answer it sends nothing.
- **Response timing (7.0):** the line is driven marking from the command's end; the first
  start bit comes `RESP_US` after the command's last stop bit; characters follow with no
  gap; the line is released at the end of the last stop bit (7.5 ms allowed).
- **Standby (7.0):** after 96 ms of marking awake (the recorder may send without a break
  for 87 ms; the sensor must sleep by 100.4 ms).

Left out: the meaning of every command but `a!`, `?!` and `aAb!` (measurements, data,
identification, CRCs, metadata and the high-volume commands are the host's: the program
carries them, and the host writes the bodies, CRCs included); concurrent measurements across
sensors (the program is one sensor); a response longer than 120 characters; and the
electrical layer (3.0).

## What the model checks

`sw/escmodels/sdi12.py`, a data recorder that plays a script (breaks, marking, commands, waits)
and decodes everything the sensor sends:

- each response's first start bit 8.33 ms - 0.40 to 15 ms + 0.40 after the command;
- at most 1.66 ms of marking between a response's characters;
- each character's edges on its 1200-baud bit boundaries (within 10% of a bit), start
  spacing, stop marking, parity even; printable, the address first, `<CR><LF>` last;
- the sensor never drives the line against the recorder (the board reports the fight); a
  case sends the next break 7.9 ms after a response, which catches a sensor that has not let
  go.

The cases check each exchange: which commands are answered and with what, which are not (to
another address, asleep, after a short spacing, with a parity error, unknown to the host),
the service request, and what the host is passed and told.
