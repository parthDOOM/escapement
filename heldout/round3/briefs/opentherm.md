# `opentherm`: boiler

**Group:** responder. **The chip is the slave**, a boiler asked and told things by a room thermostat.

**Source.** The OpenTherm Association, *OpenTherm Protocol Specification*, version 2.2, February 2003, sections 3.4 and
4, and data item 0 in 5.3.

| Pin | Default | Drive |
| --- | ---: | --- |
| `PIN_RX` | 0 | input, high while the line is active |
| `PIN_TX` | 1 | output, high to make the line active, low at rest |

**Parameters.** `BIT_US` (default 1,000), the bit time. All other times scale with it, so a simulation can be shorter.
`REPLY_US` (default 25,000), the time from the end of the master's stop bit to the chip's start bit
when a bit is 1,000 µs.

## On the wire

- Manchester code. A 1 goes from active to idle in the middle of the bit, a 0 from idle to active.
- A frame is a start bit 1, 32 bits, and a stop bit 1, most significant bit first. The middle transitions of
  neighbouring bits are 900 to 1,150 µs apart when received, and exactly 1,000 µs apart when sent.
- The 32 bits are parity (bit 31, making the number of ones even), message type (30 to 28), four zeros, data item
  (23 to 16) and value (15 to 0).
- The answer starts 20 to 800 ms after the master's frame ends. The master waits at least 100 ms after an answer.

| The master sends | The item is | The chip answers |
| --- | --- | --- |
| READ-DATA (000) | in the table | READ-ACK (100) with the value |
| WRITE-DATA (001) | in the table and writable | WRITE-ACK (101) with the value received, which it stores |
| WRITE-DATA (001) | in the table, read only | DATA-INVALID (110) with the value received |
| INVALID-DATA (010) | in the table | DATA-INVALID (110) with the value received |
| any of the three | not in the table | UNKNOWN-DATAID (111) with value 0 |
| type 011 to 111 | | nothing |

- Item 0 answers a READ-DATA with the upper byte of the request and the lower byte of the table's value.
- A frame with wrong parity, a missing transition, a transition outside its window or a stop bit of 0 gets no answer.

## Host words

| Direction | Word |
| --- | --- |
| To the program | an entry of the table: `[31]` = 1, `[24]` writable, `[23:16]` item, `[15:0]` value. A second word for an item replaces the first. At least 16 items |
| From the program | `[31:28]` = 1: a value the master wrote, `[23:16]` item, `[15:0]` value. = 2: a frame rejected, `[1:0]` = 0 parity, 1 coding, 2 stop bit |

## Worked examples

- READ-DATA for item 25 is `80190000`. With 52.5 °C in the table (`3480`, 8.8 fixed point) the answer is `40193480`.
- READ-DATA for item 0 with master status `03` is `00000300`. With slave status `02` the answer is `40000302`.
- An item that is not there, 26: request `801A0000`, answer `701A0000`.

## Bad peer

One flipped bit, a frame cut after 10 bits, a glitch of a tenth of a bit, a stop bit of 0, a type of 011, a new frame
40 ms after an answer. After each, the next proper request is answered.

## Violations the checker must reject

Wrong parity in the answer; an answer 15 ms or 850 ms after the request; a middle transition 12% early; an answer to a
frame with wrong parity; the value of another item.

**Left out:** the current and voltage levels, OpenTherm/Lite, the short-circuit feature.
