# Instruction set

A program does not write to pins. It puts a tick in `tmr`, queues an event for that tick, and goes on to work out the
next one. The 53 instructions serve that pattern: arithmetic and branches, waits, queued events, and moves between the
registers, the tape and the host. None is specific to a protocol. Each is one 32-bit word.

[Programmer's model](#the-programmers-model) ·
[Encoding](#encoding) ·
[Instructions](#instructions) ·
[Admission and faults](#admission-and-faults) ·
[Timing rules](#timing-rules) ·
[Assembly](#assembly) ·
[Example](#example-receiving-a-byte)

[`isa/isa.yaml`](../isa/isa.yaml) holds every encoding, and the assembler, the simulator and the proofs read it from
there. The RTL decoder's constants are typed by hand, and the [instruction
proof](04-VERIFICATION.md#what-each-instruction-does) checks them against the file. What each instruction does in each
cycle is in [11-SEMANTICS](11-SEMANTICS.md) §7.

## The programmer's model

| State of a context | |
| --- | --- |
| `r0` to `r5` | 32-bit general registers |
| `tmr` | 32-bit deadline register. Every event takes its tick from it |
| `sh` | 32-bit shift register that `EMITX` sends bits from |
| `ish` | 32-bit register that `SAMPLE` events fill and `GETI` reads |
| `lc` | 16-bit loop counter for `DJNZ` |
| Z, C | zero; carry or borrow |
| PC, link | word address in the program page, 8 bits, or 9 in a program that spans two pages. One level of `CALL` |

A context commits one instruction every 4 ticks, or every 2 in [pair mode](01-ARCHITECTURE.md#pair-mode), whatever the
other contexts do. A tick is one clock cycle.

Instructions name pins as eight logical pins. On bank A these are `uio[7:0]`. On bank B pins 0 to 4 are the outputs
`uo_out[7:3]` and inputs `ui_in[7:3]`. The configuration chooses the bank, so the code is the same on either. The
[tape](13-TAPE-AND-DIGEST.md) is a separate memory of 256 words that every context can load from and store to.

## Encoding

The opcode is in bits [31:24] and the payload in [23:0]. Payload bits that a format does not use must be zero. A word
with a nonzero reserved bit or an unlisted opcode faults as ILLEGAL. `0x00000000` and `0xFFFFFFFF` are among these, so
a program that runs into words of all zeros or all ones stops there.

| Format | Payload fields |
| --- | --- |
| N | none |
| I8 | `[7:0] code` |
| R | `[19], [23:22] rd`, `[18], [21:20] rs` |
| RD / RS | `[19], [23:22] rd` / `[18], [21:20] rs` |
| I16 | `[19], [23:22] rd`, `[15:0] imm` |
| SH | `[19], [23:22] rd`, `[4:0] n` |
| B | `[8:0] target` (a word address in the context's page; bit 8, the partner's page, only when the context spans, and ILLEGAL otherwise) |
| L16 | `[15:0] imm` |
| T24 | `[23:0] imm` (unsigned ticks) |
| P | `[23:16] mask`, `[15:8] value`, `[7:0] oe` |
| PR | `[23:16] mask`, `[13], [15:14] rs`, `[7:0] oe` |
| PX | `[23:16] mask`, `[15] dir`, `[7:0] oe` |
| PS | `[18:16] pin`, `[15] dir` |
| PW | `[23:16] mask`, `[15:8] value` |
| TM | `[19], [23:22] ra`, `[18], [21:20] rb`, `[7:0] imm` |

A register field is three bits, the high one apart from the other two and zero for `r0` to `r3`. The numbers 6 and 7
name no register and fault as ILLEGAL. `dir` is `LSB` (0) or `MSB` (1) first. Immediates are unsigned.

| Instruction | Word | |
| --- | --- | --- |
| `EMIT 0x02, 0x00, 0x02` | `0x28020002` | opcode 28, mask 02, value 00, output enable 02: drive pin 1 low on tick `tmr` |
| `ADDI r5, 9` | `0x14480009` | register 5 is binary 101, its low two bits in [23:22] and its high bit in [19] |

## Instructions

An instruction marked **W** can wait. It then keeps its address and is tried again four ticks later, or two for a
`HALT` in pair mode. Z and C change only where a row says so. Z means that the whole 32-bit result is zero, unless the
row gives another meaning.

### Data

| Op | Instruction | Format | Effect | Flags |
| --- | --- | --- | --- | --- |
| 08 | `MOV rd, rs` | R | rd = rs | Z |
| 09 | `MOVI rd, imm16` | I16 | rd = imm, zero-extended | Z |
| 0A | `MOVHI rd, imm16` | I16 | rd[31:16] = imm, the low half kept | Z, of all 32 bits |
| 0B | `ADD rd, rs` | R | rd = rd + rs | Z, C = carry |
| 14 | `ADDI rd, imm16` | I16 | rd = rd + imm | Z, C = carry |
| 0C | `SUB rd, rs` | R | rd = rd − rs | Z, C = 1 if rd < rs |
| 10 | `CMP rd, rs` | R | rd − rs, result discarded | Z, C = 1 if rd < rs |
| 15 | `CMPI rd, imm16` | I16 | rd − imm, result discarded | Z, C = 1 if rd < imm |
| 0D / 0E / 0F | `AND` / `OR` / `XOR rd, rs` | R | bitwise | Z |
| 11 | `TSTI rd, imm16` | I16 | Z = 1 if rd AND imm is 0 | Z |
| 12 | `SHL rd, n` | SH | logical shift left by n; C = the last bit shifted out | Z, C |
| 13 | `SHR rd, n` | SH | logical shift right by n; C = the last bit shifted out | Z, C |
| 16 | `LDSH rs` | RS | sh = rs | |
| 17 | `STSH rd` | RD | rd = sh | |

A 32-bit constant takes `MOVI` for the low half and then `MOVHI` for the high half. There is no immediate subtraction:
`ADDI` only adds. Comparisons are unsigned. A shift by 0 leaves rd as it was and clears C.

### Control

| Op | Instruction | Format | Effect |
| --- | --- | --- | --- |
| 01 | `NOP` | N | nothing |
| 18 | `JMP t` | B | PC = t |
| 19 to 1C | `JZ` / `JNZ` / `JC` / `JNC t` | B | branch if the flag condition holds |
| 1E | `LDLC imm16` | L16 | lc = imm |
| 1D | `DJNZ t` | B | lc = lc − 1, then branch if lc is not 0. After `LDLC 0` a loop runs 65,536 times |
| 1F | `CALL t` | B | link = PC + 1, PC = t |
| 04 | `RET` | N | PC = link |
| 03 | `IRQ code` | I8 | raise a host interrupt with an 8-bit code; it stays raised until the host clears it |
| 02 | `HALT` **W** | N | stop once the context's queue is empty and no line unit job of its own is under way, and cancel a receiver that still waits for a packet; the pins keep their last state |

### Time and input

| Op | Instruction | Format | Effect |
| --- | --- | --- | --- |
| 20 | `RDTIME rd` | RD | rd = the tick on which this instruction commits |
| 21 | `SETT rs` | RS | tmr = rs |
| 22 | `ADDT imm24` | T24 | tmr = tmr + imm |
| 24 | `ADDTR rs` | RS | tmr = tmr + rs |
| 23 | `WAITT` **W** | N | complete at the first slot at or after tick `tmr` |
| 30 | `GETP rd` | RD | rd[7:0] = the context's eight synchronised input pins, the other bits 0 (Z) |
| 31 | `WAITP mask, value` **W** | PW | complete when the masked inputs equal `value` (Z = 1), or at tick `tmr` (Z = 0); a match wins a tie |
| 32 | `GETI rd` **W** | RD | wait until no SAMPLE is still queued, then rd = ish and ish = 0 (Z) |

### Events

Every event instruction queues one entry with deadline `tmr`, and waits while the context's queue (four entries) is
full. `SEND` also waits while the line unit has a job, or while the entry of a cancelled packet is still queued.

With `LSB`, `EMITX` sends bit 0 of `sh` and shifts right, and `SAMPLE` shifts right and puts the new bit in bit 31 of
`ish`. Eight samples therefore end in bits 31 to 24. With `MSB`, `EMITX` sends bit 31 and shifts left, and `SAMPLE`
shifts left and puts the new bit in bit 0.

| Op | Instruction | Format | Queued event |
| --- | --- | --- | --- |
| 28 | `EMIT mask, value, oe` **W** | P | DRIVE: set the value and output enable of the masked pins |
| 29 | `EMITR mask, rs, oe` **W** | PR | DRIVE with the value taken from rs[7:0] |
| 2A | `EMITX mask, dir, oe` **W** | PX | DRIVE every masked pin with the next bit shifted out of `sh`; C = that bit |
| 2C | `SAMPLE pin, dir` **W** | PS | SAMPLE: shift that input bit into `ish` |
| 2D | `SEND rs` **W** | RS | LINE: the line unit starts a packet, described by rs[23:0], and with the extended configuration rs[29:24]; Z = 1, or Z = 0 if it was dropped as late (below) |

### Tape and capture

| Op | Instruction | Format | Effect |
| --- | --- | --- | --- |
| 34 | `LDT ra, rb, imm8` **W** | TM | ra = tape[(rb[7:0] + imm) mod 256] |
| 35 | `STT ra, rb, imm8` **W** | TM | tape[(rb[7:0] + imm) mod 256] = ra |
| 36 | `CAPT rs` | RS | configure the capture unit from rs: [31] enable, [26] stream, [25] watch bank B, [24] ring, [23:16] watched pins, [15:8] limit, [7:0] base |
| 37 | `GETC rd` | RD | rd = capture status: [31] enabled, [30] overflow, [29] full, [28] wrapped, [9:8] records staged, [7:0] write pointer (Z) |

`LDT` and `STT` wait only while the context's own line unit uses the tape port. A capture's region runs from the base
up to, not including, the limit, and is the whole tape when the two are equal. `CAPT` with bit 31 clear ends the
capture.

### Host mailboxes

| Op | Instruction | Format | Effect |
| --- | --- | --- | --- |
| 38 | `POP rd` **W** | RD | take one word from the context's receive mailbox |
| 39 | `PUSH rs` **W** | RS | put one word in the context's transmit mailbox |
| 3A | `RXREADY` | N | Z = 1 if the receive mailbox is empty |
| 3B | `TXREADY` | N | Z = 1 if the transmit mailbox is full |

Both set Z = 1 when the mailbox is *not* ready, so `JNZ` branches when a `POP` or `PUSH` would go through at once.

### Line unit

The [line unit](19-LINE-UNIT.md) does the per-bit work of packets between the tape and the pins. The first context
whose CONFIG completes owns it until the run ends or that context restarts. Any other context that uses it faults as
ADMIT/OWNER, and so does a RECV, CRC or `SEND` before a CONFIG has taken effect.

| Op | Instruction | Format | Effect |
| --- | --- | --- | --- |
| 3C | `LINE rs` **W** | RS | rs[31:28] selects the job: 0 OFF; 1 RECV into tape word rs[7:0], at most rs[12:8] bytes (units of 32 bytes in long mode; 0 means 32); 2 CRC over rs[15:8] bits from word rs[7:0], and with rs[16] the result in the order it is sent; 3 CONFIG from three tape words at rs[7:0], or five when W2 bit 25 is set; 4 to 15 fault ILLEGAL. Waits while a job runs, except OFF |
| 3D | `GETL rd` **W** | RD | when the job has ended: rd = status, `tmr` = the tick it ended, Z = 1. If tick `tmr` comes first: rd = status, Z = 0. The end of the job wins a tie |

### Bus timing monitor

The [monitor](22-BUS-MONITOR.md) holds four rules of the form "the next edge of pin B comes MIN to MAX ticks after an
edge of pin A". It is owned like the line unit.

| Op | Instruction | Format | Effect |
| --- | --- | --- | --- |
| 3E | `MON rd, rs` | R | write rule rd[30:29] from rd and rs (below), or clear the counts and the record |
| 3F | `GETM rd, sel` | I16 | rd = monitor or line unit state, chosen by `sel` (below) (Z) |

The rule written by MON:

| Register | Bits | Field |
| --- | --- | --- |
| rd | [31] | enable the rule |
| rd | [30:29] | rule number, 0 to 3 |
| rd | [28:25], [24:23] | from-pin (physical pin 0 to 12) and its edge: 1 rise, 2 fall, 3 either, 0 none |
| rd | [22:19], [18:17] | to-pin and its edge |
| rd | [16] | keep: write no rule, only clear |
| rd | [15:0] | MIN ticks (0: no minimum) |
| rs | [31] | clear every count and the record |
| rs | [15:0] | MAX ticks (0: no maximum) |

GETM `sel`: 0 reads the four violation counts, rule k in bits [8k+7:8k]; 1 the record of the first violation, `{[31]
valid, [30] late, [17:16] rule, [15:0] interval}`; 2 that violation's tick; 3 the line unit's whole received bit
count; 4 the line unit's whole CRC register. Selects 0 to 2 return the monitor's state only to its owner, and 3 and 4
the line unit's only to that unit's owner; any other context, and any other `sel`, reads 0. A MON from a context that
is not the owner faults ADMIT/OWNER.

## Admission and faults

An event is admitted only if

- for a DRIVE, it names at least one pin, and only pins that the context owns and the line unit has not claimed;
- for a `SEND`, the context owns the line unit and has configured it to transmit;
- its deadline is after the tick on which it commits and after the deadline of the event before it in the queue, by
  less than 2³¹ ticks.

Otherwise the context faults, and the subcode says which check failed. The exception is a `SEND` whose deadline has
passed: the packet is dropped, and Z = 0 tells the program. A `SEND` usually answers a packet, and a missing answer is
something the protocol already retries.

`SAMPLE`, `GETP` and `WAITP` need no ownership, because any context may read any pin of its bank. Pins 5 to 7 of bank
B do not exist and read 0.

| Cause | Trigger |
| --- | --- |
| ILLEGAL (1) | an unlisted opcode, a nonzero reserved bit, a register numbered 6 or 7, a branch into the partner's page without `.span`, or a `LINE` job numbered 4 to 15 |
| PC_RANGE (2) | sequential execution, or a CALL's return address, past word 255 of the page (past word 511 for a spanning context) |
| ADMIT (3) | an event or unit request refused; subcodes MASK (1), OWNER (2), PAST (3), ORDER (4), CONFIG (6, an invalid line unit configuration). 5 is unused |
| LATE_HEAD (4) | an event at the head of the queue found past its deadline; unreachable, and proved so |

A fault empties the context's queue, releases its pins and stops it. The first fault of a run is recorded with its
cause, subcode, context, address and tick. The other contexts carry on.

## Timing rules

- **Queue early.** An event commits at least one tick before its deadline. A program that waits for tick `tmr` and
  then emits at `tmr` is always refused, because the tick has come.
- **Waits are coarse, events are exact.** A wait ends 0 to 3 ticks after its condition holds.
- **Pins have fixed delays.** A DRIVE with deadline *d* shows on the pin from cycle *d* + 1. A program sees an input
  two ticks late, so the delay cancels between any two input edges.

## Assembly

```sh
# in sw/
python -m escasm ../mine/rx.asm -l     # writes mine/rx.json and prints a listing
```

The assembler takes labels, constants, expressions and these directives:

| Directive | Meaning |
| --- | --- |
| `.equ NAME, expr` | a constant |
| `.default NAME, expr` | a constant that an including file may set first: a module's parameter |
| `.include "file"` | assemble another file here, with its own namespace for labels and constants |
| `.org expr`, `.word expr` | set the address, from names defined above it; place a raw word |
| `.entry ctx, label` | context `ctx` is enabled and starts at `label` |
| `.own pin, ctx` | context `ctx` owns its logical pin `pin` (`B0` to `B4` name bank B pins) |
| `.od pin` | bank A pin `pin` is open-drain |
| `.bank ctx` | context `ctx` uses bank B (before its `.own` lines) |
| `.pair ctx` | [pair mode](01-ARCHITECTURE.md#pair-mode): context `ctx` also takes the slot of its partner, context ctx XOR 2, which must not be enabled |
| `.span ctx` | context `ctx` may use 512 words, its own page and its partner's; the partner must not be enabled; one per source |
| `.tape addr, words...` | initial tape words, loaded by the host before the run |
| `.tapeb addr, bytes...` | initial tape bytes from `addr`, packed little-endian (USB descriptors, for example) |
| `.assert expr, message` | stop the assembly unless `expr` is nonzero; the message is the text after the first comma, so it may hold commas |
| `.if expr`, `.else`, `.endif` | assemble one branch or the other; nestable; `expr` may use only names defined above it, and the branch not taken defines nothing |

Expressions use `+ - * // % << >> & | ^ ~`, parentheses, and comparisons that give 1 or 0 and can be chained, as in
`25000 <= CLK_KHZ <= 25175`. `LSB` and `MSB` are keywords and cannot be names. With `.assert` a program states what it
needs of its parameters: the 10BASE-T transmitter does not assemble unless `CLK_KHZ` is 40000. With `.if` a parameter
chooses code: `spi_target` polls for the rising or the falling edge according to its SPI `MODE`.

To give each context a page of its own, `escasm.paged()` puts up to four assembled images into one. It refuses images
that enable the same context, own the same pin or set the same tape word differently, and any image in the page a
spanning program needs. [OLED Pong](21-PONG.md#on-an-oled) is four programs combined this way.

An [understudy](32-UNDERSTUDY.md#using-it) needs no directive. The host library makes the second copy from the
assembled image.

## Example: receiving a byte

A UART receiver at 115,200 baud. The start bit is found by polling, which is good to four ticks, and the data bits are
read by events, each on its own tick.

```asm
.equ RX,  1 << 1
.equ BIT, 217                 ; 115,200 baud at 25 MHz
.entry 0, main

main:
    RDTIME r1
    SETT   r1
idle:
    ADDT   0xFFFFFF           ; look for 0.67 s at a time
    WAITP  RX, 0              ; the line goes low: Z = 1. Tick tmr first: Z = 0
    JNZ    idle
    RDTIME r1                 ; 10 to 13 ticks after the edge
    ADDI   r1, 3 * BIT // 2 - 9
    SETT   r1                 ; the middle of the first data bit
    LDLC   8
bit:
    SAMPLE 1, LSB             ; queued: reads pin 1 on tick tmr
    ADDT   BIT
    DJNZ   bit
    GETI   r0                 ; waits for the last sample
    SHR    r0, 24             ; LSB first fills ish from the top
    PUSH   r0                 ; waits for the host if its mailbox is full
    WAITT                     ; the middle of the stop bit
    JMP    idle
```

`WAITP` returns with Z = 1 when the line is low and with Z = 0 when `tmr` comes first. `RDTIME` then runs 10 to 13
ticks after the edge: two for the synchroniser, up to three for the slot, and eight for the two instructions. From
there on the deadlines are sums, and the loop's own speed no longer matters. The 9 subtracted is the average of 11.5
less the two ticks by which a `SAMPLE` looks back. From a sender at the exact rate, each sample is then within one and
a half ticks of the middle of its bit. Saved as `mine/rx.asm`, it certifies:

```text
$ python -m escert ../mine/rx.asm
ctx 0: CHECKED, min_lead >= 300 (8 event sites, 52 states)
```

[`uart_rx.asm`](../firmware/uart_rx.asm) in the library also checks the stop bit, and the [firmware
guide](14-FIRMWARE-GUIDE.md) and the [tutorial](30-TUTORIAL.md) go further.
