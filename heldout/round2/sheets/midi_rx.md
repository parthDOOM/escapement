# MIDI receiver (31,250 baud, running status): interface sheet

Pool 11. The chip is MIDI IN: it receives MIDI 1.0 and gives the host whole messages.
`firmware/` already sends MIDI (`midi_tx`); this round's new parts are the receiving program and
a MIDI OUT model to judge it, `sw/escmodels/midi_source.py`. Specification: the MIDI 1.0
Electrical Specification Update (CA-033, 2014), as `midi_tx.asm` cites it, for the line; for
the messages, the MIDI 1.0 Detailed Specification (a members' download from midi.org, not
opened) as The MIDI Association's public *Summary of MIDI 1.0 Messages* and secondary sources
give its rules: data byte counts, running status, Real-Time bytes anywhere, System Common and
SysEx ending running status.

Written directly by the project, model and program by the same author, not in separate
sessions as round 1's were.

## Pins (bank A)

| Pin | Default | Direction | Line |
| --- | ---: | --- | --- |
| `PIN_IN` | 0 | input | MIDI IN at logic level (after the opto-isolator), idle high |

## Parameters

| Name | Default | Range | Meaning |
| --- | ---: | --- | --- |
| `CTX` | 0 | 0 to 3 | the context |
| `CLK_KHZ` | 25000 | 8,000 to 50,000 | the chip's clock |
| `PIN_IN` | 0 | 0 to 7 | as above |
| `TAPE` | 0xFE | a tape address | the count of stray data bytes |

## Host mailbox

From the program, one word each:

| Word | Meaning |
| --- | --- |
| `status << 16 \| d1 << 8 \| d2` | a whole channel or System Common message, its status always there (running status expanded); a data byte the message does not take is 0 |
| `0xF8..0xFF << 16` | a Real-Time byte, as it comes, even inside another message |
| `0x01000000 \| byte` | a SysEx data byte (0xF0 and 0xF7 come as messages; any other status ends a SysEx too) |
| `0x02000000 \| byte` | a byte whose stop bit was low: not taken |

A data byte with no status to belong to is dropped and counted at tape word `TAPE`.

## What the program does

It reads each byte as `uart_rx.asm` reads a character: WAITP finds the start bit's edge,
SAMPLE events take the 10 bits at their centres from it, each at its own nearest tick. A status
starts a message: channel statuses (0x80 to 0xEF) become the running status and take two data
bytes, 0xCn and 0xDn one; 0xF0 opens a SysEx; 0xF1 and 0xF3 take one data byte, 0xF2 two, 0xF4
to 0xF7 none, and all of 0xF0 to 0xF7 end the running status. A Real-Time byte is passed on
at once and changes nothing. When a message has its data bytes it is passed on, and with running
status the next data byte starts another. A byte's work fits the half bit between the stop bit's
centre and the next start bit, so the program needs 8 MHz.

Left out: MIDI THRU, the active sensing timeout (300 ms of silence after an 0xFE: the host's),
and any meaning of the messages.

## What the model checks

`sw/escmodels/midi_source.py` sends bytes as 8N1 frames at a given rate (31,250 baud and CA-033's
1% either way), back to back or with gaps, a stop bit low where asked; its self-test reads it with
`uart.py`. The cases work out the host's words from the bytes with a parser written from the
rules, not from the program, and check every word and the stray count: notes with running
status, clocks and active sensing inside messages, one-data-byte messages, pitch bend; SysEx with
a clock inside, every System Common type, stray data bytes; senders 1% slow and fast, a framing
error; at 8, 25 and 50 MHz. sigrok's uart and midi decoders read the first case's line and must
give its fifteen messages in their own words.
