# Protocols as data

Most of a transmitter is a timing table: the pins, their idle levels, how long each symbol lasts, and how symbols make
a frame. `sw/escgen` turns such a table into a program and refuses it unless [`escert`](33-CERTIFICATES.md) certifies
that no edge can be late. Sixteen of the library's programs come from tables in [`protocols/`](../protocols). Three
have `_gen` in their names, since the library also has one written by hand.

[From a table to a program](#from-a-table-to-a-program) ·
[A protocol of your own](#a-protocol-of-your-own) ·
[What a table can say](#what-a-table-can-say) ·
[The tables](#the-tables) ·
[Receivers](#a-receiver-from-the-same-table) ·
[With an understudy](#with-an-understudy) ·
[Beside programs written by hand](#beside-programs-written-by-hand) ·
[Limits](#limits)

```sh
# in sw/
python -m escgen ../protocols/midi_tx.yaml            # writes firmware/midi_tx.asm
python -m escgen ../protocols/nec_tx_gen.yaml --rx --out ../mine   # its receiver, mine/nec_tx_gen_rx.asm
python -m escgen --check-only                         # the sixteen in firmware/ are what the tables give
```

## From a table to a program

[`midi_tx.yaml`](../protocols/midi_tx.yaml), MIDI OUT at 31,250 baud, with its reference and the messages of its
asserts shortened:

```yaml
name: midi_tx
title: MIDI OUT, 31.25 kbaud 8N1; one MIDI byte per host mailbox word
refs: ["MIDI 1.0 Electrical Specification Update (CA-033, 2014) ..."]
context: 0
pins:
  OUT: {pin: 0, idle: 1}
constants:
  BIT: (CLK_KHZ * 1000 + 15625) // 31250          # 800 ticks at 25 MHz, to the nearest tick
asserts:
  - "CLK_KHZ * 100000 >= 3093750 * BIT, a rate of 30937.5 baud or more ..."
  - "CLK_KHZ * 100000 <= 3156250 * BIT, a rate of 31562.5 baud or less ..."
symbols:
  start: [[{OUT: 0}, BIT]]
  bit:   [[{OUT: data}, BIT]]
  stop:  [[{OUT: 1}, BIT]]
frame: [start, {bits: 8, order: lsb, symbol: bit}, stop]
source: {kind: mailbox}
```

It gives a program of 19 instructions. The first four drive the idle level, 16 ticks after the start, and the rest are
these:

```asm
packet:
    POP   r0                          ; one word per packet (waits for the host)
    RDTIME r3
    ADDI  r3, 64
    SETT  r3
    EMIT  P_OUT, 0, P_OUT             ; start
    ADDT  BIT
    LDSH  r0                          ; 8 bits, LSB first
    LDLC  8
bit1:
    EMITX P_OUT, LSB, P_OUT           ; data bit
    ADDT  BIT
    DJNZ  bit1
    EMIT  P_OUT, P_OUT, P_OUT         ; stop
    ADDT  BIT
    WAITT                             ; the packet's final phase has ended
    JMP   packet
```

Each edge is an event with a deadline of its own, so the time an instruction takes moves none of them. After a wait
for the host the schedule starts afresh, 64 ticks ahead, so the certified lead of 9 ticks is that of the very first
edge. A phase that leaves its pins at a level already known becomes a longer step of the deadline and not an event.
After a data bit the level is not known, so the stop bit always has one.

`escgen` certifies the program at 25 MHz, and for another clock the assembled image is certified again. At 94 kHz a
bit is 3 ticks, which is within MIDI's 1%, but no loop of three instructions can keep up.
`build(load("../protocols/midi_tx.yaml"), CLK_KHZ=94)` refuses it and names the instruction that falls behind:

```text
midi_tx: not CHECKED: ctx 0: POSSIBLE at pc 12: PAST lead in [-6, -6]
```

The result is ordinary firmware. It runs in lockstep with the RTL like the rest of the library, and it can be taken
over and edited by hand.

## A protocol of your own

`esc new own-signal my-remote` is the [project](36-PROJECTS.md) for this section: the table below as `table.json`, and a
receiver that is described apart from it. It also runs [in the browser](https://parthdoom.github.io/escapement/#try).

A remote for window blinds that exists nowhere but on this page. A long pulse starts the frame, a 0 is 300 µs high and
900 low, a 1 the other way round, and the host gives 16 bits at a time. Saved as `mine/blinds_tx.yaml`:

```yaml
name: blinds_tx
title: An invented remote for window blinds, 16 bits, one word per frame
pins:
  TX: {pin: 0, idle: 0}
constants:
  T: CLK_KHZ * 3 // 10                     # 300 us
symbols:
  start: [[{TX: 1}, 12 * T], [{TX: 0}, 4 * T]]
  zero:  [[{TX: 1}, T], [{TX: 0}, 3 * T]]
  one:   [[{TX: 1}, 3 * T], [{TX: 0}, T]]
  end:   [[{TX: 1}, T], [{TX: 0}, 40 * T]]
frame: [start, {bits: 16, order: msb, choose: [zero, one]}, end]
source: {kind: mailbox}
```

The same table gives both ends of the wire:

```text
# in sw/
$ python -m escgen ../mine/blinds_tx.yaml --out ../mine
blinds_tx.yaml: ../mine/blinds_tx.asm (35 words, CHECKED)
$ python -m escgen ../mine/blinds_tx.yaml --out ../mine --rx
blinds_tx.yaml: ../mine/blinds_tx_rx.asm (66 words, CHECKED)
```

One image can hold the two, the transmitter on pin 0 and the receiver on pin 1:

```asm
.equ blinds_tx_rx.CTX, 1
.equ blinds_tx_rx.PIN, 1
.include "blinds_tx.asm"
.include "blinds_tx_rx.asm"
```

With the pins joined, a word that the host gives to context 0 comes back from context 1. In the simulator `a53c`,
`0001` and `ffff` did. Had the two symbols been 300 and 600 µs, `escgen` would have written the transmitter and
refused the receiver, because within its tolerance a 0 could pass for a 1.

## What a table can say

- **Symbols** are lists of phases, `[levels, duration]`. A level is 0, 1, `data` or `carrier`. `data` takes the next
  bit of the word, so the width or the level of a pulse can follow the data without a branch. `carrier` sends pulses
  for the length of the phase, for infrared. The table sets their period and width, and a phase that is not a whole
  number of periods is refused.
- **A frame** is a sequence of symbols and fields. A field sends up to 32 bits, each as one symbol with a data phase,
  or with `choose` as one of two symbols, which is how pulse-distance codes such as NEC are written.
- **The source** of the words is the host's mailbox, the tape or a list of constants. From the tape it is a fixed
  range of up to 256 words, or as many as the first one says, up to 255. With any source `units_per_word` makes
  several frames from a word, from bit 0 up.
- **Packets** can have symbols before and after them, and can tell the host when they have been sent.
- **Pins** can be open drain, and a table can use bank B. The program runs in one context, neither paired nor
  spanning.
- **Durations** are expressions of the clock, `CLK_KHZ`, so one table serves any of them. How one is rounded to whole
  ticks is part of the expression. The tables here round a minimum up, a maximum down and a window to the nearest.
- **Asserts** hold the result to the standard. `dmx512_tx` keeps its bit within the 3.92 to 4.08 µs of ANSI E1.11, so
  it builds at 4 MHz and not at 4.1, where neither 16 nor 17 ticks fit.

What never changes in a frame can be spelled out as symbols. A Panasonic frame has 48 bits, more than a word holds,
and the first 20 are the vendor's code and its parity. `panasonic_tx` writes those as `zero` and `one`, and one word
from the host is one frame.

The full list of keys is at the head of [`escgen`](../sw/escgen/__init__.py).

## The tables

[Protocol tests](31-PROTOCOLS.md#how-they-are-tested) has what each was tested against, and
[certificates](33-CERTIFICATES.md#every-clock-from-4-to-50-mhz) the clocks at which each is certified.

| Table | Line | One word is | Receiver from the table |
| --- | --- | --- | --- |
| `uart_tx_gen` | UART 8N1, 115,200 baud | A byte | No |
| `midi_tx` | MIDI OUT, 31,250 baud | A byte | No |
| `dmx512_tx` | DMX512: break, mark, start code and 511 slots at 250 kbit/s | Four bytes of the 512, from the tape | No |
| `ws2812_gen` | WS2812B LED string, up to 255 LEDs | An LED, from the tape | No |
| `ws2801_tx` | WS2801 LED string, up to 255 LEDs, clock and data at 500 kHz | An LED, from the tape | No |
| `nec_tx_gen` | NEC infrared, 38 kHz | A frame | 63 instructions |
| `samsung_tx` | Samsung infrared, 38 kHz | A frame | 63 |
| `jvc_tx` | JVC infrared, 38 kHz | A frame | 64 |
| `sirc_tx` | Sony SIRC infrared, 40 kHz, 12 bits | A frame | 54 |
| `sharp_tx` | Sharp infrared, 38 kHz: a frame and its inverse 40 ms later | Both frames | No |
| `panasonic_tx` | Panasonic infrared, 37 kHz | A frame without the vendor's code | No |
| `rc5_tx` | Philips RC-5 infrared, 36 kHz, Manchester | A frame | No |
| `rc6_tx` | Philips RC-6 infrared, mode 0, 36 kHz, with the double-width toggle bit | A frame | No |
| `ev1527_tx` | EV1527 remote, 433 MHz on-off keying of an RF module | A code | 66 |
| `dcc_tx` | NMRA DCC for model railways, to a booster | A packet of address, instruction and check byte | No |
| `wiegand_tx` | Wiegand card reader, 26 bits on two wires | A frame, its parity bits included | No |

## A receiver from the same table

`--rx` makes a program that listens instead. It is made on demand, so none is among the library's programs, and it is
refused like a transmitter if `escert` does not certify it. It measures each mark and space from edge to edge, decides
a bit where its two symbols differ, and gives the host the word that the transmitter would have been given. A length
may be 25% and 60 µs off, unless the table says otherwise, and the build is refused if the two lengths that decide a
bit could then be confused. For infrared it reads the output of a receiver module and not the carrier. Most modules
pull the line low for a mark, which is `.equ nec_tx_gen_rx.IDLE, 1`. A table has a receiver if its code is on one pin
and every symbol ends with an edge. For the other tables `escgen` names the reason: equal bits of a UART or a
Manchester code run into each other, a WS2812 pulse is too short to time by polling, Panasonic's fixed bits do not fit
a page, Sharp and DMX512 have several frames in a word, DCC has several fields with the highest bit first, and two
pins are one too many. [Learning a remote](20-LEARN.md#receiving-it-too) shows one made from a recording, and what it
accepts.

## With an understudy

Every table's program can have an [understudy](32-UNDERSTUDY.md), since none uses the capture unit or the bus monitor.
`eschost.live.with_understudy` puts the second copy beside the first, and [a test](../sw/tests/test_escgen.py) has
`escert` certify the pair for all sixteen and for the five receivers. The three that read the tape repeat for ever.
They have a pause after each packet, the latch of the LEDs or DMX512's break, in which a swap can take effect, and
none of the sixteen stores anything on the tape.

## Beside programs written by hand

| | By hand | From a table |
| --- | --- | --- |
| UART | `uart_tx`: 20 instructions, lead at least 9 ticks | `uart_tx_gen`: 19, at least 9 |
| WS2812 | `ws2812`: 30, at least 4 | `ws2812_gen`: 30, at least 6 |
| NEC | `nec_tx`: 73, at least 9 | `nec_tx_gen`: 43, at least 9 |

The bit loop of the two WS2812 programs is the same, seven instructions in the 33 ticks of a bit at 25 MHz. The rest
differs because the programs by hand do another job or more of one. `uart_tx` sends four fixed bytes and halts.
`ws2812` computes a gradient of colours, and `nec_tx` adds repeat codes, the 108 ms frame and the inverted address and
command. A table describes the line and nothing behind it.

## Limits

- **Two-way buses.** I²C, SPI or SWD need decisions on what the other side does in the middle of a frame, which a
  table cannot express. Those programs are [written by hand](14-FIRMWARE-GUIDE.md), and for some I²C and SPI ones a
  [timed contract](28-CONTRACTS.md) can be compiled.
- **`choose` fields** take their word from the host or from constants and not from the tape. The generator counts the
  bits and the tape words in r3, and does not use r4 and r5.
- **One carrier** in a table, and a phase with `data` or `carrier` changes no other pin.
- **Short symbols.** An instruction takes four ticks, and the four events of the queue bridge only a short stretch
  that is faster than the loop. At 25 MHz the shortest bit in these tables is that of `ws2812_gen`, 33 ticks for three
  edges, and its loop takes 28.
