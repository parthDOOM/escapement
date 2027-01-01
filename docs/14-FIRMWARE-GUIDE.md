# Firmware guide

How to tell whether a protocol fits the chip, and the idioms the [library](../firmware) is written with. The
[tutorial](30-TUTORIAL.md) writes a first program from nothing, and [02-ISA](02-ISA.md) lists the instructions.
Whatever a program does, `python -m escert file.asm` says whether every edge is queued in time
([certificates](33-CERTIFICATES.md)).

[Three ways to a program](#three-ways-to-a-program) ·
[Time in a program](#time-in-a-program) ·
[Does it fit?](#does-it-fit) ·
[Idioms](#idioms)

## Three ways to a program

| The protocol is | Start from |
| --- | --- |
| a transmitter that is only timing (framed serial, pulse widths, bursts), or the receiver of a pulse code | a table. `python -m escgen` makes and certifies the program ([protocols as data](18-PROTOCOLS-AS-DATA.md)) |
| a small chip whose Verilog exists | the Verilog. `escrtl` translates it, at a much lower clock than the chip's own ([chips from their Verilog](34-CHIPS-FROM-VERILOG.md)) |
| anything else: receivers, two-way buses, devices with state | assembly, with the idioms below |

## Time in a program

A context commits an instruction every 4 ticks, or every 2 when paired, which here always means [pair
mode](01-ARCHITECTURE.md#pair-mode). An instruction that has to wait is tried again every 4, except a paired `HALT`,
every 2. A tick is 40 ns at 25 MHz and 20 ns at 50 MHz.

A program does not change a pin. It queues the change for the tick in `tmr`, up to four of them ahead, and the pin
then keeps the time by itself. A full queue makes the program wait. An event whose tick has come stops it, or for a
`SEND` drops the packet. So the code that queues an event only has to be at least one tick early, and how early does
not show on the pin.

Programs that take their timing from the parameter `CLK_KHZ` can be built for another clock:

```text
.equ nec_tx.CLK_KHZ, 50000
.include "nec_tx.asm"
```

Certify every build. A delay that fits at one clock can outgrow a 16-bit constant, the 24 bits of `ADDT`, a field of
the line unit or the gap that `escert` can bound at a faster one, and a slower one can leave too few ticks for a bit.
[Every clock from 4 to 50 MHz](33-CERTIFICATES.md#every-clock-from-4-to-50-mhz) has the range of each library program.

## Does it fit?

- **Instructions.** One takes 4 ticks, or 2 paired. A bit loop of three (`EMITX`, `ADDT`, `DJNZ`) sends 2 Mbit/s at 25
  MHz, and twice that at 50 MHz or paired.
- **Reaction.** An answer to an input edge takes 28 ticks, or 18 paired (idiom 4): 1.1 µs at 25 MHz, and 360 ns paired
  at 50 MHz.
- **A bus that cannot wait.** A target on such a bus has to finish each bit within one of the bus's clock periods. In
  `spi_target` the longest way from one poll of the clock to the next is 15 instructions, 60 ticks, which limits it to
  416 kHz at 25 MHz. Where the bus allows stretching, use idiom 8.
- **Bits too short for instructions.** Below a few instructions a bit, use the line unit: USB, 10BASE-T, CAN at 1
  Mbit/s.
- **Registers.** Six for each context. `LDT` and `STT` address from a register, so keep one at 0 for fixed tape words.
- **Program words.** 256 to a page. `can_tx` (193) and `can_rx` (178) do not fit one page together, and run side by
  side on two.
- **Contexts.** A slow protocol in one never changes another's timing, so each is certified by itself.

## Idioms

| For | Idioms |
| --- | --- |
| Keeping a rhythm, and starting one again | 1, 2, 3 |
| Answering an edge, reading at the right instant | 4, 6, 8, 16 |
| Data that shapes the waveform | 5, 7 |
| Packets and the line unit | 10, 18 |
| Host and other contexts | 11, 19 |
| Code that `escert` can bound | 12, 13, 14 |
| Room: pins, slots, words | 9, 15, 20 |
| Checking a bus, taking over a program | 17, 21 |

**1. Accumulate for periodic streams.** For a fixed bit rate, add a constant to `tmr` for each bit (`ADDT BIT`). When
the queue fills, the loop is paced by the hardware. (`uart_tx`, `ws2812`, `ps2_device`, `jtag_idcode`)

**2. Take a new time base after anything unbounded.** After a `WAITP`, a `POP`, a `PUSH` or a loop whose length
depends on data, `tmr` may be long past:

```text
RDTIME r1
ADDI   r1, LAT
SETT   r1
EMIT   ...            ; 3 instructions after RDTIME, 12 ticks: LAT must be at least 13 (7 if paired)
```

`LAT` is 4 ticks for each instruction from the `RDTIME` to the `EMIT`, and at least one more. If it is too short the
event is refused, and never sent late. The queue has to be empty, or its last deadline earlier still (idiom 3).

Ticks compare over half the 32-bit range, 43 s at 50 MHz. `tmr` itself is safe beyond that: once it has passed it
stays passed until the program writes it, and an `ADDT` to it knows that it had ([up to 86
s](11-SEMANTICS.md#73-time-and-input)). A tick that a program saves in a register and writes back later is not.
Compare such a tick by the time elapsed (`RDTIME`, `SUB`), or take a new base.

**3. Drain before the next transaction.** If a transaction ends with events still queued and the next one starts from
`RDTIME`, its first deadline can lie before the last one's, and the chip refuses it (ADMIT/ORDER). End each
transaction with `WAITT`, with `tmr` at the last event's deadline. That empties the queue. A packet that a `SEND` has
started is still going out then, and `GETL` waits for its end. `escert` found this fault in `ps2_device` and
`jtag_idcode`, which had passed all their tests because none sent two requests back to back. `swd_idcode` does the
same inside a packet: each segment starts on an empty queue with its own time base, and is certified on its own.

**4. Make `WAITP` exact, and name only the pins you mean.** `WAITP` ends on a match or when `tmr` comes. With `tmr`
far ahead it completes in the first slot that sees the edge. `ADDT 0xFFFFFF` after each `EMIT` does that, as long as
each answer takes a new time base first. Added again and again to the same one, it would run past half the counter's
range.

The answer to an edge reaches the pin within 28 ticks, or 18 in a paired context: two for the synchroniser, up to
three for the slot, five instructions (`JNZ`, `RDTIME`, `ADDI`, `SETT`, `EMIT`), a lead of two, and one for the pin
register.

The mask matters. `i2c_eeprom` once compared all eight pins while it waited for SCL, and a change on an unrelated pin
that fell on the wrong tick cost it a clock. No test had moved the other pins. Two that floated on the bench showed
it.

**5. Let data choose the edge.** `EMITX` drives its pins with the bit shifted out, so a waveform that depends on data
needs no branch: WS2812 pulse widths, open-drain I²C, SPI, JTAG.

**6. Sample inputs at exact ticks.** `SAMPLE` at a computed deadline has no slot to round to: the middle of a UART
bit, a CAN acknowledge, JTAG's TDO before the rising edge. `GETI` waits until every queued sample has landed.

**7. Compose, then play.** Where a frame needs computation, build its bits on the tape first, without a deadline, and
then play them with one `EMITR` a bit. `can_tx` computes its CRC and stuff bits this way and runs at 250 kbit/s. The
[line unit](19-LINE-UNIT.md) does both while it sends, and `can_tx_lu` reaches 1 Mbit/s in 73 words instead of 193.

**8. Stretch, then think.** An I²C target may hold SCL low. `i2c_eeprom`, which runs paired, does so within 18 ticks
of the falling edge, and does the slow work while the bus waits.

**9. Put each protocol on the bank that suits it.** Bank A's pins are bidirectional and can be open-drain, for I²C,
PS/2, 1-Wire or anything that turns a line around. Bank B's go one way and are always driven: clocks, selects, data
out, data in. A module moves without a change:

```text
.bank 2
.equ spi_ctrl.CTX, 2
.equ spi_ctrl.SCK_PIN, 0         ; B0 = uo_out[3]
.equ spi_ctrl.MISO_PIN, 2        ; B2 = ui_in[5], an input: not owned
.include "spi_ctrl.asm"
```

A released output of bank B is high, from reset until the program's first `EMIT` on it, so an active-high line on this
bank needs a device that tolerates that.

**10. Reply from the line.** With the line unit, `GETL` sets `tmr` to the tick on which the packet ended. `ADDT TURN`
and `SEND` then start the reply exactly TURN ticks after it, whatever ran in between. From `usb_hid`:

```text
next: ADDT  FAR
      GETL  r1                ; Z = 1: a packet has ended, and tmr is its last tick
      JNZ   next              ; Z = 0: only a timeout
      LINE  r4                ; receive again at once
      ...                     ; which packet was it?
      LDT   r0, r3, INCMD
      ADDT  TURN
      SEND  r0                ; TURN ticks after the end of the host's packet
```

- *Receive again first*, before deciding what the packet was, so that one that follows quickly is not missed. A path
  back to `GETL` that has not done so reads the old packet again.
- *Keep the decision short.* A late `SEND` is dropped and not faulted, and leaves no trace in the telemetry, so a test
  may not show that a path is too long. The certificate does: `escert` gives the lead of every `SEND`, or says that it
  may be dropped.
- *Answer what comes.* While the program waits for an acknowledgement, any other packet is the host's next one. Handle
  it and do not wait again.

**11. Keep the host out of the timed context.** A `POP` waits for the host. A timed loop may pop only after `RXREADY`
has seen a word: nobody else takes words from that mailbox, so it is still there, and `escert` certifies the `POP` as
one that does not wait (`servo`, `pwm_audio`).

A frame that is built while values arrive can still mix two sets of them. Give the host a context of its own, which
stores what it gets on the tape, and let the timed context read the tape once a frame. A single `STT` cannot be seen
half done, so a frame that fits one word needs nothing more (`sent_tx`). For a longer one build the next frame in a
second buffer, change a pointer, and leave the old buffer alone for one frame period (`dshot_tx`, four motors from one
context).

**12. Time a length that depends on data by its bits.** `ADDTR` with a computed value has no certificate. Add the part
that is always there, then test each bit of the value and add its weight (`TSTI r1, 1`, `JZ`, `ADDT UT`, then 2, 4, 8
for a nibble). Every path then adds a constant, and the bound stays exact (`sent_tx`, `pwm_audio`).

**13. Leave on failure.** A subroutine that checks a time window and returns the result in Z joins both outcomes where
it returns, and `escert` can no longer tell on which of them a register holds a fresh edge. Jump to the abort path
from inside instead (`edge` in `cec`).

**14. Start a distant reply close to its deadline.** A reply 7.5 ms ahead that is queued at once leaves its events far
in front of the clock. The chip does not mind, but in a loop `escert` loses its bound on the lead. Compute the reply,
`WAITT` until shortly before it, and queue it then (`dali`).

**15. Pair a busy context.** `.pair CTX` gives a context the slots of its partner, CTX XOR 2, which must stay off:

```text
.pair 0                          ; context 2 stays off
.equ swd_idcode.CTX, 0
.include "swd_idcode.asm"
```

The code does not change and has to be certified again. In simulation the slowest clock at which a program still works
halves where instructions were the limit (SWD, JTAG, WS2812, DShot, I²C Fast mode, SPI, CAN) and stays where the time
went into waiting (UART, SENT, PS/2, CEC, 1-Wire). A wait is still retried every 4 ticks, and the instruction after an
`LDT` still commits 4 ticks later. A constant that counts instructions, as in the next idiom, has to be halved.

**16. Count the lag from an input edge.** A `WAITP` commits 2 to 5 ticks after the edge that ends it: two for the
synchroniser, up to three for the slot. Each instruction after it adds 4 (2 if paired), branches included. An `RDTIME`
*k* instructions after the `WAITP` therefore reads the edge's tick plus 3.5 + 4*k* on average, and once that is
subtracted, an error of ±1.5 ticks remains.

- The `JNZ` that handles the timeout counts as an instruction. `uart_rx` once left it out, and other receivers had
  copied its constant.
- A `SAMPLE` looks through the same synchroniser, so with deadline *d* it reads the pin as it was at *d* − 2. A sample
  meant for the pin *x* ticks after the edge gets the deadline `RDTIME` − (3.5 + 4*k*) + *x* + 2. `uart_rx`,
  `sbus_rx`, `modbus_rtu` and `modbus_full` do this, with the half ticks rounded, and read every bit within two ticks
  of its middle. Their test compares that instant with the edge on the pin. An earlier one had looked at the deadline
  alone, and passed while the pin was read two ticks early.

Where the exact interval matters more than a quick reaction, use the capture unit, which stamps every change with its
tick and all with the same delay. `freq_meter` measures to one tick that way.

**17. Check the other side with the monitor.** A figure from a datasheet is a rule of the [bus
monitor](22-BUS-MONITOR.md): a setup time goes from a data edge to the sampling clock edge with a MIN, a hold time the
other way round, a pulse width from a rise to a fall of the same pin, a period from one rise to the next, and a
timeout has only a MAX. Round a minimum down to whole ticks and a maximum up, so that a bus within its limits never
reports. Edges of two pins on one tick are an interval of 0 and break any minimum.

Write the rules once with `MON`, and look with `GETM`, which sets Z from what it reads: `GETM r0, 0` and a `JZ` pass
on while nothing has been counted. In the record test the `valid` bit (bit 31: `SHL r0, 1` moves it to C) and not the
whole word, because a cleared record keeps its other fields. Clear with a `MON` whose *keep* bit is set, which leaves
a rule in the middle of an interval alone (`i2c_timing`).

**18. Choose the strobe by how the line is clocked.** For the line unit's receiver:

- a line with frequent edges in a known rhythm (USB, CAN, UART-like) uses the bit timer; full-speed USB has one of its
  own;
- a line with an edge in the middle of every bit (Manchester, 10BASE-T) uses the cell decoder, with S at about three
  quarters of a bit. Where a bit is only a few ticks long, as in 10BASE-T, jitter can make a boundary look like a
  mid-bit edge at one sample a tick; both-edge sampling tells them apart, and then the period and S count half ticks
  (`eth_rx`);
- a bus with its own clock (SPI) uses the external clock. That receiver starts as soon as it is armed, so arm it at
  chip select (`spi_sniff`).

A packet can also be *sent* on another device's clock, with `txs` ([19-LINE-UNIT](19-LINE-UNIT.md)).

**19. Give each program its own page.** Four programs assembled separately can each start at address 0.
`escasm.paged()` places them and refuses two that claim the same context, pin or tape word. It does not see two that
want the line unit or the monitor; `escert` reports those, and on the chip the second faults. Programs that work
together do so through the tape, so keep the addresses they share in one place and test that they agree, as
`test_oled_pong.py` does for the four programs of [OLED Pong](21-PONG.md#on-an-oled).

**20. Span two pages when one is not enough.** `.span ctx` gives a context 512 words, its own page and that of its
partner, which has to stay off. The program has to start in its own page. Nothing else changes. `modbus_full` serves
the whole Modbus data model in 420 words, and `modbus_rtu` the holding registers alone in one page.

**21. Leave room for an understudy.** A second copy can [take over a program's pins](32-UNDERSTUDY.md) if the program
leaves the capture unit and the monitor alone. The host library makes the copy from an image of one context and one
page, paired or not. Three habits make the takeover cleaner:

- *Keep the state of an unfinished transfer in registers.* The copies share the tape, and one that joined later stores
  at other ticks. A hard stop between the two loses a store or makes it twice. `can_tx` builds its frame on the tape
  and can lose one that way; `can_tx_lu` cannot.
- *Store twice what may be stored twice.* While the understudy drives, a stop on the tick of its store loses that
  store. A second `STT` of the same word a few instructions later is then made by the other copy. `i2c_eeprom` does
  this for each byte that it receives. The two have to be more than four ticks apart, as far as copies that joined
  alone can be, and nobody may use the word in between, neither the program nor another context.
  `python -m eschost.takeover` [lists the stores](32-UNDERSTUDY.md#which-copy-may-end) that have no such second one.
- *Have a pause between transfers.* A swap needs a stretch in which neither copy completes anything but arithmetic,
  branches, `RDTIME`, `WAITT`, `GETP` and tests of the mailbox. A `WAITP` or a `POP` that is still waiting does not
  break it, and one that ends does.
