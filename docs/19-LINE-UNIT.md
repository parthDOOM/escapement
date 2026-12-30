# The line unit

A context has four instructions in a low-speed USB bit, and at 1 Mbit/s six in a CAN bit, too few to encode one. The
line unit does the work of the bit: NRZI, stuffing, cell patterns, CRC and clock recovery. Three or five configuration
words describe the code of the line, and a program hands it whole packets. Apart from a receive timer for full-speed
USB, nothing in it belongs to one protocol. One unit serves the chip and belongs to one context at a time.

![Ten bits as the line unit sends them for USB, CAN, 10BASE-T, SPI and WS2812](img/line-unit-codes.svg)

It keeps the chip's timing rule. A packet starts at a deadline like any other event, and a received packet leaves the
tick on which it ended, so an answer can start a fixed number of ticks after the question. [§6.6 of the
semantics](11-SEMANTICS.md#66-line-unit) defines every field and every tick.

[Jobs](#jobs) ·
[Configuration](#configuration) ·
[Two programs and a wire](#two-programs-and-a-wire) ·
[In the library](#in-the-library) ·
[Sending](#sending) ·
[Receiving](#receiving) ·
[Answering](#answering) ·
[A USB keyboard](#a-usb-keyboard) ·
[CAN back to back](#receiving-can-frames-back-to-back) ·
[Verification](#verification) ·
[Limits](#limits)

## Jobs

| Instruction | Job | Takes |
| --- | --- | --- |
| `LINE` 3, CONFIG | Load three configuration words from the tape, or five. The first one also makes the context the unit's owner | 9 ticks, or 17 |
| `SEND` | Send a packet at tick `tmr`. The operand has the header byte, the number of bits, the first tape word and whether to append the CRC | the packet |
| `LINE` 1, RECV | Wait for a packet and store it on the tape, up to a limit | until it ends |
| `LINE` 2, CRC | Run the CRC over up to 255 bits of the tape. A flag asks for the result in the order it is sent | a tick a bit |
| `LINE` 0, OFF | End any job at once, release the pins and forget the configuration. The context stays the owner | none |

The unit does one job at a time. Except for OFF, a `LINE` or `SEND` waits until the running one is over, but it
replaces a receiver still waiting for a packet. `GETL` waits for the end of a job, or until tick `tmr` if that comes
first. It returns the status and, with Z = 1, sets `tmr` to the tick on which the job ended. The status holds the job,
the cause, the low nine bits of the number of bits stored and the upper half of the CRC register. `GETM` reads the
whole count and all 32 bits of the CRC.

A `SEND` that comes too late for its deadline sends nothing and returns Z = 0. A device that missed its turn on a
shared bus then stays silent, and its program goes on.

## Configuration

| Part | Choices |
| --- | --- |
| Pins | One pin, or two that carry complementary levels or data and clock. The line idles high or low, driven or released. The receive pin of a single line can be another one than it drives |
| Bit | One to eight cells, each from 2 to 4,095 ticks and a fraction in 1/256 tick, with one pattern of levels for a 0 and one for a 1, whose lowest bit is the first cell. A bit of one cell needs 8 ticks |
| Line code | NRZ or NRZI, either bit first. After *N* ones a 0 is stuffed, or after *N* equal bits their complement, *N* up to 7 |
| Frame | A prefix byte other than 0 sent up to eight times, a header byte, up to 8,191 bits from the tape and the CRC. On a pair, then up to three symbols of SE0 and one of the idle level, or up to three of a high level |
| CRC | Any polynomial of up to 32 bits, starting from zeros or ones, inverted or not when sent. Prefix and header are outside it |
| Receiver | What marks a bit (below), the sample point, the idle time before a start, and whether a sync pattern is dropped |

Cells, clock patterns, a low idle level, repeated prefixes, the last three receivers below, a CRC of more than 16 bits
and a packet of more than 127 need the five-word form. A cell whose length is not a whole number of ticks lasts one of
the two nearest whole numbers. Each cell starts less than a tick early, and this does not add up over a packet.
Rounding the length to 1/256 tick does, by at most 1/512 of a tick a cell. The shortest bit it can send is two cells
of 2 ticks, 12.5 Mbit/s at 50 MHz. A plain level can go out at that rate as two equal cells, which is what SPI does.

### The words

A program sets the fields with shifts, as the examples below do. The [semantics](11-SEMANTICS.md#66-line-unit) name and
define each.

| Word | Fields |
| --- | --- |
| 1 | data pin [2:0], second pin [5:3], receive pin [8:6], pair [9], NRZI [10], low bit first [11], stuffing after *N* [14:12] ones or equal bits [15], symbols of SE0 [17:16], driven when idle [18], drop the sync pattern [19], take the pins to send [20], prefix [31:24] |
| 2 | bit or cell in ticks [11:0] and in 1/256 tick [19:12], sample point *S* [31:20] |
| 3 | CRC polynomial, left-aligned [15:0], CRC starts from ones [16], is sent inverted [17], header byte [18], resynchronise on falling edges only [19], stop at a difference [20], idle bits before a start [24:21], five words [25] |
| 4 | cells less one [2:0], levels of a 0 [10:3] and of a 1 [18:11], clock on the second pin [19], its levels [27:20] and its idle level [28] |
| 5 | the polynomial's upper half [15:0], prefixes less one [18:16], a high end of packet instead of SE0 [19], idle low [20], what marks a bit [22:21], its polarity [23], half-tick samples [24], receive limit in units of 32 bytes [25], send on another device's clock [26] |

## Two programs and a wire

A link of our own: packets of 32 bits in Manchester code at 1 Mbit/s, with a preamble, a start byte and a CRC-8. A bit
is 25 ticks at 25 MHz, so half a bit is 12½. The sender takes words from its host:

```asm
.entry 0, main
.own   0, 0
.equ   CFG, 0xF0
.tape  CFG, (0x55 << 24) | (1 << 20) | (1 << 18) | (1 << 11)  ; prefix 0x55; drive pin 0, idle too; low bit first
.tape  CFG + 1, (128 << 12) | 12                              ; a cell of 12 + 128/256 ticks
.tape  CFG + 2, (1 << 25) | (1 << 18)                         ; five words; a header byte
.tape  CFG + 3, (0b10 << 11) | (0b01 << 3) | 1                ; two cells: a 1 is low-high, a 0 high-low
.tape  CFG + 4, 0x0700                                        ; CRC-8: x^8 + x^2 + x + 1

main:  MOVI   r0, CFG
       MOVHI  r0, 0x3000
       LINE   r0                  ; CONFIG
       ADDT   0xFFFFFF
       GETL   r1
       MOVI   r3, 0xA000          ; append the CRC, 32 bits from tape word 0,
       MOVHI  r3, 0x00D5          ; after the header 0xD5
       MOVI   r0, 0
next:  POP    r2
       STT    r2, r0, 0
       RDTIME r1
       SETT   r1
       ADDT   16
       SEND   r3                  ; starts 16 ticks after RDTIME
sent:  ADDT   0xFFFFFF
       GETL   r1
       JNZ    sent
       JMP    next
```

The receiver drops everything up to the two 1s that end 0xD5, and stores the word and its CRC. Its period in the
second word is a whole bit, where the sender's is a cell. A good packet leaves 0 in the CRC register, so one
comparison checks the job, the cause, the length and the CRC:

```asm
.entry 0, main
.equ   CFG, 0xF0
.tape  CFG, (1 << 19) | (1 << 11)                             ; pin 0; drop the sync pattern; low bit first
.tape  CFG + 1, (19 << 20) | 25                               ; a bit of 25 ticks; ignore edges for 19
.tape  CFG + 2, 1 << 25
.tape  CFG + 3, 1                                             ; two cells
.tape  CFG + 4, (1 << 21) | 0x0700                            ; the cell decoder; the same CRC-8

main:  MOVI   r0, CFG
       MOVHI  r0, 0x3000
       LINE   r0                  ; CONFIG
       ADDT   0xFFFFFF
       GETL   r1
       MOVI   r3, 0
arm:   MOVI   r0, 0x0600
       MOVHI  r0, 0x1000
       LINE   r0                  ; RECV to tape word 0, at most six bytes
wait:  ADDT   0xFFFFFF
       GETL   r1
       JNZ    wait
       MOVI   r2, 0
       MOVHI  r2, 0x1028          ; RECV, cause OK, 40 bits, CRC register 0
       CMP    r1, r2
       JNZ    arm
       LDT    r2, r3, 0
       PUSH   r2
       JMP    arm
```

[A test](../sw/tests/test_line_ext.py) takes both programs from this page, certifies them, sends words from one to the
other and damages a packet, which the receiver drops.

## In the library

| Program | Line | Configuration | Bit |
| --- | --- | --- | --- |
| `usb_hid` | USB keyboard, 1.5 Mbit/s | A wire pair, NRZI, stuffing after six 1s, prefix 0x80, the packet's PID as header, CRC-16, two bits of SE0 | 16 ticks at 24 MHz |
| `can_tx_lu` | CAN sender, up to 1 Mbit/s | Complement after five equal bits, CRC-15, read back and stop at a difference | 25 ticks at 25 MHz |
| `can_rx` | CAN receiver, up to 1 Mbit/s | The same code, timed from recessive-to-dominant edges only, sampled at 75% | from 12 ticks |
| `eth_tx`, `udp_tx` | 10BASE-T | Pair, two cells, prefix 0x55 seven times, header 0xD5, CRC-32, three bits high at the end. A second configuration sends the link pulse | 4 ticks at 40 MHz |
| `eth_rx` | 10BASE-T | Cell decoder on both clock edges, CRC-32 | 4 or 5 ticks at 40 or 50 MHz |
| `spi_tx` | SPI controller that only writes, any mode | Two equal cells, the clock's pattern on the second pin | 4 ticks |
| `spi_sniff` | SPI between two other devices | Clocked by SCK | 2 ticks or more |
| `ws2812_lu` | LED strip, up to 330 LEDs in one packet | Four cells of 316 ns, in time order `1000` and `1100`, idle low | 1.264 µs |
| `spdif_tx` | S/PDIF, 48 kHz at 49.152 MHz | NRZI. The program writes the half bits of the biphase code to the tape | 8 ticks a half bit |
| `mil1553_rt` | MIL-STD-1553B replies, 1 Mbit/s | Pair of complements. The program writes the half bits | 20 to 25 ticks a half bit |

The last two show how to send a code whose frames contain symbols that no bit pattern gives, such as a 1553 sync: the
stream is then a list of cells.

## Sending

Bits come from the tape 32 at a time, each word fetched before it is needed, so a packet has no gaps between words.
Stuffing runs over everything from the prefix to the CRC and adds a last stuff bit if the packet ends on a full run.

**Read back.** On a single line with one cell a bit, the unit can compare its receive pin with each bit it drives, at
the sample point. At the first difference it returns the line to idle and ends with cause MISMATCH and the number of
the bit. This is how `can_tx_lu` loses arbitration.

**On another device's clock.** A device that answers on its controller's clock cannot use its own bit period. With
`txs` the packet still starts at the `SEND`'s deadline, and every cell after the first follows an edge of the second
pin, rising or falling, which is then an input. The data changes four ticks after the clock edge reaches the chip. A
controller that samples half a clock period after its shifting edge therefore needs a half period longer than that,
plus its own setup time. If the clock stops the packet waits, and only OFF, a stop or a fault ends it
([D-91](06-DECISIONS.md#the-line-unit)). No library program uses it yet.

## Receiving

| What marks a bit | Ticks a bit | A packet starts | It ends |
| --- | --- | --- | --- |
| **Bit timer**, restarted by every edge or only by falling ones, which samples *S* ticks after each boundary | 8 or more | at the first 0 after an idle line | with SE0 on a pair; on one pin, at a stuffing violation or at the limit |
| **Four-tick timer** for full-speed USB, 12 Mbit/s at 48 MHz | 4 | the same | with SE0, and with an error unless the idle level follows |
| **Cell decoder** for two-cell codes with an edge in the middle of every bit | 4 or more | the same | after 1½ bits without such an edge |
| **External clock** on the second pin, either edge | 2 or more | when armed | after 1½ configured periods without a clock edge |

What follows is the same for all four: decoding, removing stuff bits, dropping the sync pattern, storing and the CRC.
The sync pattern ends with the first 1, or with the cell decoder at the first two 1s in a row, as an Ethernet preamble
does. Silence ends a packet only after its first bit, and the limit or a stuffing violation ends any packet on a
single line. Each full word goes to the tape while the next one is already filling. The limit counts in bytes up to
32, or in units of 32 bytes up to 1,024. A packet that reaches it is cut there and its status says FULL.

**The four-tick timer** reads both pins. While a pair switches, one tick can show both low or both high, and the
receiver passes over such a tick. It works only with full speed's configuration, and a CONFIG that asks for it with
any other faults.

**The cell decoder** needs no phase-locked loop, because every bit brings its own edge. After an edge it has taken as
the middle of a bit it ignores the line for *S* ticks, about three quarters of a bit. The edge that may come at the
bit boundary falls inside that time, and the next one it sees is the next middle.

A 10BASE-T bit is only 5 ticks long at 50 MHz. The decoder can therefore also use the chip's [sample on the falling
clock edge](01-ARCHITECTURE.md#seeing-the-inputs) and count in half ticks. `eth_rx` ignores edges for eight half ticks
of 10 ns. The boundary is due 50 ns after a middle and the next middle 100 ns after it. If no edge is more than 10 ns
from its place, the boundary comes after at most 70 ns, which is seven half ticks or fewer wherever the samples fall,
and the middle after at least 80 ns, which is eight or more. With one sample a tick the same argument allows 5 ns, and
at 40 MHz with both edges 6.25 ns. The simulator agrees: every frame decodes at these limits, and at 50 MHz the first
ones fail at 10.5 ns. A clock with uneven halves costs half of the offset: 9 ns remain at a duty of 40%. The receiver
test of IEEE 802.3 (14.3.1.3.1) moves edges by 13.5 ns, which `eth_rx` does not pass.

**The external clock** and the data go through the same synchronisers, so they keep their order. The configured period
only decides when the silence is long enough, so 1½ of it has to be longer than any pause inside a packet. `spi_sniff`
arms the receiver when chip select falls, and the first clock edge must come at least 16 ticks later.

## Answering

`GETL` puts the end of the packet in `tmr`. `ADDT` and `SEND` then place the reply a fixed time after it, whatever the
program did in between ([idiom 10](14-FIRMWARE-GUIDE.md#idioms)). What counts as the end depends on the receiver: the
tick on which SE0 is over, the tick on which the silence has lasted 1½ bits, or the sample that broke the stuffing
rule or filled the buffer.

On the pins the reply comes three ticks later than the program asks, two for the input synchronisers and one for the
pin register, or four for an understudy pair. `escert` knows the unit and says for each `SEND` whether it can
be late ([certificates](33-CERTIFICATES.md#method)).

## A USB keyboard

[`usb_hid`](../firmware/usb_hid.asm) is a low-speed HID boot keyboard in 254 instructions and one context. The line
unit handles bits and packets, and the program does the rest: descriptors, the address, data toggles, bus reset and
the reports, which its host sends as two mailbox words each.

- **Replies** start 96 ticks after the end of the host's packet and 99 at the pins, or 100 with an understudy. That is
  6.19 or 6.25 bit times, where USB allows 2 to 6.5. The certificate covers all four places from which the program
  replies.
- **Tokens** are recognised by comparing one word. When the host assigns an address, a CRC job computes the CRC-5 of
  the IN token the keyboard will receive from then on, and the program keeps the finished word.
- **The receiver is armed again** before the program looks at a packet, since the host may send the next one two bit
  times later. If a token comes where an ACK was expected, it is answered as a token.
- **Requests** for data that the tables do not have get a STALL. The program accepts every request in the other
  direction, and does nothing with an LED report or a `SET_IDLE`.

The clock is 24 MHz. At 25 MHz a bit would be 16⅔ ticks and the time between two edges up to 27 ns off. USB 2.0
(7.1.13.1.1) allows a low-speed source 25 ns between consecutive edges and 10 ns between paired ones, beside the
tolerance of its clock.

On the bench, a Windows laptop enumerated it and got the typed line exactly in 12 runs of 12, seven of them with 948
takeovers between a pair of copies ([live devices](31-PROTOCOLS.md#live-devices)). The [bench
page](../fpga/tangprimer25k/README.md#usb-keyboard) has the wiring, and also a full-speed keyboard that types at 12
Mbit/s. In [another run](../fpga/esp32/README.md#a-flash-chip-a-display-and-a-keyboard-28-december-2026) it typed
beside a program that drew on a display, and `spi_sniff` followed an ESP32's SPI at 10 MHz. The USB IDs are the test
pair 1209:0001 of pid.codes, for use on a bench only.

### On a real Linux kernel

`escusbip` plugs the simulated chip into a running kernel through USB/IP. The kernel's host controller driver sends
its requests over a socket, and the bridge carries out each one as USB packets on the pins of the simulator. Every
descriptor and key the kernel sees has come from the firmware through the line unit.

```text
# python -m escusbip 'The quick brown fox: 0123456789, jumps; over the lazy dog?!'
attached to vhci_hcd port 0 as a low-speed device
enumerated in 3.4 s as 1-1; input device /dev/input/event0
Bus 001 Device 002: ID 1209:0001 Generic pid.codes Test PID
typed 'The quick brown fox: 0123456789, jumps; over the lazy dog?!'; the kernel reported 'The quick brown fox: 0123456789, jumps; over the lazy dog?!'
usb 1-1: new low-speed USB device number 2 using vhci_hcd
hid-generic 0003:1209:0001.0001: input,hidraw0: USB HID v1.11 Keyboard [Escapement] on usb-vhci_hcd.0-1/input0
PASS
```

It runs from `sw/` as root and needs the kernel module `vhci_hcd`, which Microsoft's WSL2 kernel 6.6 has.

## Receiving CAN frames back to back

A CAN node may start a frame three bits after the last one. The reception of a frame ends two bits before the frame
does, at the fifth of its seven closing bits, which breaks the stuffing rule. That leaves five bits, about 130 ticks
at 1 Mbit/s and 25 MHz, and a CRC job over the longest frame would take 118 of them.
[`can_rx`](../firmware/can_rx.asm) does without the job, because every stored bit has already gone through the CRC
register.

A good frame leaves 0 in the register at the end of its CRC field. What is stored after that is `1011111` if a node
acknowledged, and otherwise one to six 1s, depending on the bits the CRC ended with. The final value is therefore one
of seven. The program arms the receiver on a second buffer, reads the frame's length from its first bits, and compares
the register with the value that belongs to the number of bits stored after the CRC. It has kept up with frames three
bits apart from senders 1.58% fast or slow, the most CAN allows, at every rate tried up to 1 Mbit/s at 25 MHz.

## Verification

The [lockstep tests](04-VERIFICATION.md) compare the RTL of the unit with the simulator's model on 4.0 million clock
edges, every output on every one, and again as part of the whole chip. [Nine groups of
proofs](04-VERIFICATION.md#the-line-unit) compare it with models written from the specification: every boundary and
level of a transmission, and every sample, stored bit, tape write and CRC of a reception.

The programs are judged by bus models written from each standard, by sigrok's decoders and by the devices of [the
bench](31-PROTOCOLS.md#how-they-are-tested).

## Limits

- **One unit, half duplex.** Two programs that need it cannot run side by side, and one that sends and receives
  reconfigures it in between if the two directions need different words. USB does not, 10BASE-T does. OFF does not
  give the unit to another context; only the end of the run or a restart of its owner does. An understudy pair
  [shares it](32-UNDERSTUDY.md).
- **Packets live on the tape.** 256 words hold 1,024 bytes, configuration and other programs' data included, so a
  full-size Ethernet frame does not fit.
- **The program judges the CRC.** The unit computes it and does not compare it. A CRC is sent from its highest power
  down and starts from all zeros or all ones.
- **Stuffing covers the whole packet.** HDLC, whose flags are not stuffed, and CAN FD, whose CRC field has a rule of
  its own, do not fit it.
- **A single line with the bit timer has no end by silence.** Without stuffing, a reception there ends only at its
  limit.
- **Symbols of more than two cells can only be sent.** The unit cannot receive WS2812.
- **The cell decoder** needs packets that begin with Manchester bits. MIL-STD-1553B begins with a sync that is not, so
  `mil1553_rt` receives with timed samples.
- **At the pins** the unit gives logic levels. USB needs its series resistors and pull-up, CAN a transceiver, and
  10BASE-T a transformer or capacitors and a biased receiver.
