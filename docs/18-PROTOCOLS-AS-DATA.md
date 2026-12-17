# Protocols as data

A transmit-side protocol is mostly a timing table: which pins, what idle levels, which
symbols last how long, and how a frame is built from them. `sw/escgen` turns such a
table into firmware in the same idioms as the hand-written programs, and refuses the
result unless the timing certificate checker proves it never schedules an edge late.
The generated program is ordinary firmware: it runs on the simulator and the chip, it
co-simulates against the RTL, and it can be edited by hand afterwards.

```
python -m escgen                       # every protocols/*.yaml -> firmware/<name>.asm
python -m escgen protocols/midi_tx.yaml
python -m escgen --check-only          # the files in firmware/ are up to date
python -m escgen protocols/nec_tx_gen.yaml --rx   # its receiver, nec_tx_gen_rx.asm
```

## A table

MIDI OUT is UART framing at 31,250 baud ([`protocols/midi_tx.yaml`](../protocols/midi_tx.yaml)):

```yaml
name: midi_tx
title: MIDI OUT, 31.25 kbaud 8N1; one MIDI byte per host mailbox word
refs: ["MIDI 1.0 Electrical Specification Update (CA-033, 2014), ...: 31.25 (+/- 1%) Kbaud, ..."]
pins:
  OUT: {pin: 0, idle: 1}
constants:
  BIT: (CLK_KHZ * 1000 + 15625) // 31250   # 800 ticks at 25 MHz, to the nearest tick
asserts:
  - "CLK_KHZ * 100000 >= 3093750 * BIT, a rate of 30937.5 baud or more: ..."
  - "CLK_KHZ * 100000 <= 3156250 * BIT, a rate of 31562.5 baud or less: ..."
symbols:
  start: [[{OUT: 0}, BIT]]
  bit:   [[{OUT: data}, BIT]]
  stop:  [[{OUT: 1}, BIT]]
frame: [start, {bits: 8, order: lsb, symbol: bit}, stop]
source: {kind: mailbox}
```

- **Symbols** are lists of phases, `[levels, duration]`. A phase sets its pins at the
  current deadline and lasts `duration` ticks. A pin level of `data` takes the next bit
  of the unit being sent (one `EMITX`), so a symbol whose width or level depends on the
  data needs no branch. A level of `carrier` sends whole carrier pulses for the phase
  (the table's `carrier: {period, high}`), for infrared and other burst codes.
- **The frame** is the sequence for one unit: symbols, and fields of `bits` data bits.
  In a plain field each bit is sent as a symbol with one data phase; in a `choose` field
  each bit picks one of two symbols, which is how pulse-distance codes such as NEC are
  written.
- **The source** says where units come from: the host mailbox (one word per packet),
  the tape (a fixed range, or a count in the first word followed by that many words),
  or constants (sent once, then the context halts). `units_per_word` sends several
  units from each word. **Packets** add symbols before and after each packet, and an
  optional acknowledgement to the host.
- **Durations** are assembler expressions over `CLK_KHZ`, so one table serves any clock;
  the tests run long protocols at a reduced clock. A duration with only a minimum rounds
  up, one with only a maximum down, and one with a window to the nearest tick (integer
  division rounds down, which at a clock that is not a round number puts a minimum a
  fraction of a tick short: `dmx512_tx`'s mark after break was 11.97 us at 33.333 MHz).
  An uneven window takes the nearest tick unless that falls outside it: V.14 allows a
  UART 1% fast but 2.5% slow, so `uart_tx_gen`'s bit is one tick longer where the nearest
  is more than 1% fast.
  **Asserts** (`asserts`, a list of `"EXPR, message"`) become `.assert` lines after the
  constants and refuse a clock at which a duration cannot be met in whole ticks:
  `dmx512_tx` keeps its bit inside E1.11's 3.92 to 4.08 us, so it builds at 4 MHz and
  not at 4.1, and `midi_tx` keeps its rate within the 1% MIDI allows. An assert's message
  may not contain `;`, which the assembler reads as the start of a comment.

## What it generates

Every edge is a DRIVE event at an absolute deadline: the program only keeps the event
queue ahead of the output, so the timing of the pins does not depend on instruction
timing. Packets that start after a wait (for the host, or after a pass over the tape)
re-anchor the schedule a fixed lead after the current time. The generator tracks which
pin levels are known, so a phase that changes nothing becomes a wait, not an event.
`escert` then proves a minimum lead for every event site or the table is refused, with
the instruction where the proof fails.

With `--rx` the same table gives a receiver instead (`sw/escgen/rx.py`): it measures each
mark and space edge to edge, decides each bit on the first run where its two symbols
differ, and pushes the word the transmitter would have been given. It handles pulse codes
on one pin, which five of the shipped tables are (NEC, Samsung, JVC, Sony SIRC, EV1527),
and refuses the others with the reason. [Record it, speak it](20-LEARN.md#receiving-it-too)
describes it with a table learned from a real remote.

## The tables

| Table | Protocol | Source | Checked against |
| --- | --- | --- | --- |
| `uart_tx_gen` | UART 8N1, 115,200 baud (ITU-T V.14: the bit inside +1% to -2.5% of nominal, kept there by its asserts) | One byte per host word | UART receiver model; ISS and RTL in lockstep |
| `midi_tx` | MIDI OUT, 31.25 kbaud (MIDI 1.0, CA-033: +/- 1%; the bit to the nearest tick, kept inside 1% by its asserts) | One byte per host word | UART receiver model at 31,250 baud; lockstep |
| `dmx512_tx` | DMX512 (ANSI E1.11): 100 µs break, 12 µs mark after break (rounded up), start code and 511 slots of 8N2 at 250 kbit/s (the bit to the nearest tick, kept inside 3.92 to 4.08 µs by its asserts) | Tape words 0 to 127, four slots each, refreshed continuously | DMX receiver model held to E1.11's transmitter limits (Table 6): every slot, the bit time from every edge, break, mark after break, break to break, slot count, stop bits; lockstep at a 5 MHz timebase |
| `ws2812_gen` | WS2812B (WorldSemi V5 to V6): 355 / 725 ns high, 975 / 605 ns low, 1.33 µs bit, 300 µs latch | LED count in tape word 0, colours after it | WS2812 decoder with datasheet windows; lockstep |
| `nec_tx_gen` | NEC infrared: 38 kHz carrier at 1/3 duty, 9 ms leader, 4.5 ms space, 32 pulse-distance bits, stop burst, 40 ms quiet | One raw 32-bit frame per host word, acknowledged | NEC receiver model: carrier frequency and duty, pulse counts, every burst at its nominal distance; lockstep at a 2.5 MHz timebase |
| `sirc_tx` | Sony SIRC 12-bit infrared: 40 kHz carrier, a start burst, pulse-width bits | One frame per host word | SIRC receiver model (`escmodels/ir.py`); sigrok's `ir_sirc` and IRMP; lockstep |
| `rc5_tx` | Philips RC5 infrared: 36 kHz carrier, 14 Manchester bits (start, field, toggle, address, command) | One frame per host word | RC5 receiver model; lockstep |
| `rc6_tx` | Philips RC-6 mode 0 infrared: 36 kHz carrier, 6t leader and 2t space, start and mode bits, the double-width trailer (toggle), 8 address and 8 command bits | One frame per host word | RC-6 receiver model and sigrok's `ir_rc6` decoder; certified from 1.242 MHz, lockstep at 8 MHz |
| `jvc_tx` | JVC infrared: 38 kHz carrier, 8.4 ms burst, 4.2 ms space, 16 pulse-distance bits | One frame per host word | JVC receiver model; IRMP; lockstep |
| `ev1527_tx` | EV1527 433 MHz OOK remote (keys an RF module): sync, 24 bits of 1T and 3T levels | One code per host word | EV1527 receiver model; rc-switch's receiver; lockstep at 2 MHz |
| `dcc_tx` | NMRA DCC packet for a booster: 58 / 100 µs half-periods (to the nearest tick, kept inside S-9.1's transmitted 55 to 61 and 95 to 123 µs by its asserts), 14-one preamble, address, instruction and check byte | One packet per host word | DCC decoder model; a community sigrok decoder; lockstep at 4 MHz |
| `wiegand_tx` | Wiegand 26-bit reader output: 50 µs pulses 1 ms apart on DATA0 / DATA1 | One frame per host word (the host computes the parities) | Wiegand receiver model; lockstep |
| `samsung_tx` | Samsung32 infrared: 38 kHz carrier at 1/3 duty, 4.5 ms leader and 4.5 ms space, 32 pulse-distance bits (the custom code, a data byte and its complement), stop burst, 40 ms quiet | One raw 32-bit frame per host word, acknowledged | Samsung receiver model; IRMP; lockstep at 2 MHz |
| `sharp_tx` | Sharp infrared: 38 kHz carrier, 15 pulse-distance bits (5 address, 8 command, expansion, check), then the same frame 40 ms later with command, expansion and check inverted | One host word holds both frames, two units of 15 bits | Sharp receiver model, which pairs the frames; IRMP; lockstep at 2 MHz |
| `panasonic_tx` | Panasonic infrared (Kaseikyo): 37 kHz carrier, a unit T of 432 µs, 8T leader and 4T space, 48 pulse-distance bits, stop burst, 74 ms quiet | One host word per frame (address, command, parity), acknowledged; Panasonic's vendor code and its parity nibble are in the table | Kaseikyo receiver model, both parities; IRMP; lockstep at 2 MHz |
| `ws2801_tx` | WS2801 LED chain, clock and data: 24 bits an LED, sampled on the rising clock edge, at 500 kHz; 600 µs latch | LED count in tape word 0, colours after it, sent continuously | WS2801 chain model; sigrok's `spi` and `rgb_led_spi`; lockstep at 25 MHz |

**What the table can say.** A frame is a list of symbols and fields, so bits that never
change can be written as symbols rather than taken from the host. A Kaseikyo frame is 48
bits, more than a host word holds, but its first 20 are the vendor's: Panasonic's 0x2002
and its parity nibble. `panasonic_tx` spells those 20 bits out as `zero` and `one` symbols
and takes the other 28 from the host, so one word is one frame and the table, not the
host, holds what makes it a Panasonic frame. Changing the vendor is an edit to that line,
and a test plants one wrong vendor bit and checks that the receiver model sees another
vendor and a failed parity.

Against the hand-written programs for the same protocols:

| | Hand-written | Generated |
| --- | --- | --- |
| UART | `uart_tx`: 20 words, certified lead ≥ 9 ticks | `uart_tx_gen`: 18 words, ≥ 9 |
| WS2812 | `ws2812`: 28 words, ≥ 10 | `ws2812_gen`: 29 words, ≥ 6 |
| NEC | `nec_tx`: 73 words, ≥ 9 | `nec_tx_gen`: 42 words, ≥ 9 |

The generated WS2812 bit loop is the hand-written one instruction for instruction
(seven instructions in a 33-tick bit at 25 MHz). The hand-written programs do more around the
protocol: `ws2812` computes a colour gradient on chip, `nec_tx` adds repeat codes, the
108 ms slot and the address and command inverses. A table describes the line; work like
that stays in hand-written code.

## Limits

- Receivers for pulse codes on one pin only. Other receivers, and clocked buses with a
  target that answers (I2C, SPI, SWD), stay hand-written: they need decisions on input
  during a frame that a timing table does not describe.
- A data phase drives only its data pins; other pins change in their own phases.
- Fields up to 32 bits, units taken from bit 0 of the source word up; a `choose` field
  is sent LSB first and needs the mailbox or constant source (it counts bits in r3).
- One carrier per table.
- A symbol has to be long enough for its instructions: four ticks per instruction per
  context (two paired), plus whatever the event queue has banked. The checker decides; for example
  DMX512 needs a clock of at least about 4 MHz.
