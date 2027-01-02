# Host protocol

This is the normative definition of the SPI link between a host and the chip: its timing, its frames and every
command. The chip reports **protocol version 12**. [`src/escapement_host.v`](../src/escapement_host.v) implements it,
and its signals into the core are those of [11-SEMANTICS §10.2](11-SEMANTICS.md#102-core-ports). A model written from
this page is proved equal to that Verilog ([04-VERIFICATION](04-VERIFICATION.md#host-interface-and-bus-monitor)). The
host's side is [`sw/eschost`](../sw/eschost), used from a PC and in the test benches,
[`sw/chost`](36-PROJECTS.md#from-c) in C, and [`sw/rp2350`](../sw/rp2350) for MicroPython on an RP2350 or a Raspberry
Pi Pico.

The link is SPI mode 0 on four pins, sampled with the chip's own clock, so the design has a single clock domain. Every
response begins with a status byte, so any frame tells the host whether the chip is running, has recorded a fault or
wants attention.

[Physical layer](#physical-layer) ·
[Framing](#framing) ·
[Commands](#commands) ·
[Tape during a run](#reading-the-tape-during-a-run) ·
[Live reload](#live-reload) ·
[Replacing without a gap](#replacing-a-program-without-a-gap) ·
[A session](#a-session) ·
[Versions](#protocol-versions)

## Physical layer

| Pin | Signal |
| --- | --- |
| `ui_in[0]` | CS_n (active low, frames a transaction) |
| `ui_in[1]` | SCK |
| `ui_in[2]` | MOSI |
| `uo_out[0]` | MISO |
| `uo_out[1]` | IRQ: any context IRQ pending, or a fault recorded. IRQ_CLEAR ends the first; a recorded fault holds the pin high until the next START or a reset |
| `uo_out[2]` | RUN: the core is running |

`ui_in[7:3]` and `uo_out[7:3]` are protocol pin bank B and no part of the host interface. IRQ and RUN show the present
state. MISO is a dedicated output that the chip always drives, so on a bus with other SPI devices it needs a tri-state
buffer enabled by CS_n.

SPI **mode 0** (CPOL 0, CPHA 0): MSB first; the host samples MISO and the chip samples MOSI on SCK rising edges. The
chip oversamples CS_n, SCK and MOSI through 2-flop synchronisers in the core clock domain.

Host timing requirements, in core clock periods T (20 ns at the rated 50 MHz, 40 ns at 25 MHz):

- SCK high ≥ 4T and SCK low ≥ 4T, so f_SCK ≤ f_clk/8: 6.25 MHz at 50 MHz, 3.125 MHz at 25 MHz.
- CS_n falling to the first SCK rise ≥ 4T. The last SCK fall to CS_n rising ≥ 4T.
- CS_n high between frames ≥ 4T.

MISO changes between 2T and 4T after the SCK rising edge that ends a bit. Its first bit is valid within 4T after CS_n
falls. A host that takes MISO later than 2T after the rise reads the next bit, as [an ESP32's SPI
unit](../fpga/results/2027-01-02-c-host/RUNLOG.md#one-bit-late) did until its delay was set.

## Framing

A frame is CS_n low, then one command byte, then command-specific bytes. Byte n of the MISO stream is the response to
byte n−1 of the MOSI stream; **byte 0 of every response is the status byte**:

| Bit | Meaning |
| --- | --- |
| 7 | running |
| 6 | IRQ pending on any context |
| 5 | first-fault register valid |
| 4 | host error (sticky; cleared by CLEAR_ERR) |
| 3:0 | protocol version: `0xC` |

The chip refreshes the status byte while synchronised CS_n is high and holds it when that signal goes low. While CS_n
is high, SCK is ignored and MISO shows status bit 7.

Raising CS_n ends the frame at any point; a partial word is discarded. Bytes after the end of a command's payload are
ignored, and the response to them is 0x00.

**The end of a byte**, where the commands below decide and act, is the core clock edge after the eighth synchronised
SCK rise of that byte. A strobe to the core (START, STOP, CTX_STOP, ...) is high in the cycle after it.

**Host error** is set when the chip refuses something or cannot answer in time:

- an unknown command, whose frame is ignored from there on;
- START, WRITE_CFG or WRITE_TAPE during a run; CTX_STOP, CTX_START or CTX_SWAP outside one;
- CTX_START of a context that is disabled or RUNNING, or CTX_SWAP of a pair without an understudy;
- MBX_PUSH into a full mailbox;
- a program word, or a command that would move its address, while an earlier word still waits to be written ([live
  reload](#live-reload));
- a tape word that could not be fetched before it was sent ([below](#reading-the-tape-during-a-run)).

A refused command does nothing else, whatever follows in its frame, and words accepted before a refusal stay accepted.
STOP while stopped is no error, nor is CTX_STOP, during a run, of a context that is not RUNNING. Host error and all
configuration bytes are 0 after reset.

## Commands

Transferred words are big-endian. The host can send any value for a dummy byte. In a context mask byte bit k stands
for context k and bits 7:4 are ignored; a zero mask has no effect where the command is allowed.

In a response that carries words the first starts at byte 3, counting the status byte as byte 0. Bytes 1 and 2 are
0x00, except for MBX_POP, whose valid flag is byte 2.

| Code | Name | MOSI after the command | MISO after the status byte | Notes |
| --- | --- | --- | --- | --- |
| 0x00 | STATUS | 3 × dummy | ctx_state, {rx_full[3:0], tx_empty[3:0]}, irq_pending[3:0] | `ctx_state` has context k at bits 2k+1:2k: 0 IDLE, 1 RUNNING, 2 HALTED, 3 FAULTED. Each byte is taken at the end of the byte before it, so with the status byte they are four moments, not one snapshot |
| 0x10 | WRITE_IMEM | addr, then words (4 bytes each) | zeros | Writes addr, addr+1, … in the page IMEM_PAGE selects; the address wraps inside the page. During a run each word is written in a free fetch slot ([live reload](#live-reload)) |
| 0x11 | READ_IMEM | addr, dummy, then 4 dummy bytes per word | words from addr, addr+1, … in that page | Only while stopped: during a run the words read are undefined, and host error is set only if a live word still waits |
| 0x12 | WRITE_CFG | up to 15 [configuration bytes](#configuration-bytes) | zeros | Only while stopped; during a run, host error at the command byte and nothing written. Takes effect at the next START |
| 0x13 | WRITE_TAPE | addr, then words (4 bytes each) | zeros | As WRITE_IMEM, into the tape. Only while stopped; during a run, host error at the command byte and nothing written |
| 0x14 | READ_TAPE | addr, dummy, then 4 dummy bytes per word | words from addr, addr+1, … | As READ_IMEM, from the tape, during a run too ([below](#reading-the-tape-during-a-run)); the address wraps at 256. Host error while a live word waits |
| 0x15 | TAPE_ACK | rptr | zeros | The host has read the capture records before `rptr`: sets the capture unit's `rptr` at the end of the byte ([11-SEMANTICS §6.5](11-SEMANTICS.md#65-capture-unit)), which only a stream capture uses. Running or stopped |
| 0x20 | START | — | — | One-cycle `start` pulse at the end of the command byte; ignored, with host error, during a run |
| 0x21 | STOP | — | — | One-cycle `stop` pulse at the end of the command byte |
| 0x22 | CTX_STOP | ctx mask | zeros | Stops the masked contexts at the end of the mask byte. During a run only |
| 0x23 | CTX_START | ctx mask | zeros | Restarts the masked contexts from their entry points. During a run only, and each masked context enabled and not RUNNING, else host error and none starts |
| 0x24 | IMEM_PAGE | page (bits 1:0) | zeros | The program-store page that WRITE_IMEM and READ_IMEM address, 0 after reset. Running or stopped; while a live word waits, host error and no change |
| 0x25 | CTX_SWAP | cancel (bit 5), pair (bit 4: 0 for contexts 0 and 1, 1 for 2 and 3), n (bits 3:0) | zeros | The other context of the pair drives after a quiet window of 2^(n + 4) ticks ([below](#replacing-a-program-without-a-gap)). A new swap replaces one that waits; with cancel it only takes that back. During a run only, and of a pair with an understudy, else host error. If one of the two has stopped or faulted the swap is ignored without an error, so the host reads select 28. Bits 7:6 are ignored |
| 0x30 | READ_DBG | {ignored, sel[4], ctx[1:0], sel[3:0]}, dummy, 4 dummy | word (4 bytes) | One word of the chip's state: the map is in [11-SEMANTICS §10](11-SEMANTICS.md#10-observation-interface). The select is taken at the end of the select byte and the word at the end of the dummy byte, which is long enough for a read of a register to settle. During a run selects 0–8, 11 and 12 show the context as of its last commit slot, and nothing of use for a context whose partner has its slots |
| 0x40 | MBX_PUSH | ctx, 4-byte word | zeros | Pushes to that context's RX mailbox. If it is full at the end of the last byte, host error, and the word is dropped. Bits 7:2 of the ctx byte are ignored |
| 0x41 | MBX_POP | ctx, dummy, 4 dummy | valid (0x01 or 0x00), word (4 bytes) | Takes the head of the TX mailbox as it is at the end of the ctx byte and pops it if the mailbox is nonempty; after valid 0x00 the word is undefined. Bits 7:2 of the ctx byte are ignored |
| 0x50 | IRQ_CLEAR | ctx mask | zeros | Clears `irq_pending` of the masked contexts. For the odd context of a pair with an understudy, clears the pair's difference flag |
| 0x51 | CLEAR_ERR | — | — | Clears host error. Its own status byte still shows the flag as it was |

### Configuration bytes

| Byte | Contents |
| --- | --- |
| 1 | `ctx_enable` (bits 3:0) |
| 2 to 5 | the entry points of contexts 0 to 3 |
| 6 | `pin_owned[7:0]` |
| 7, 8 | `pin_owner[15:8]`, `pin_owner[7:0]`: the owner of pin p is at bits 2p+1:2p |
| 9 | `pin_od`: the open-drain pins of bank A |
| 10 | `ctx_pair` (bits 7:4), `ctx_bank` (bits 3:0) |
| 11 | `pin_owned[12:8]` (bits 4:0) |
| 12, 13 | `pin_owner[25:24]` (bits 1:0), `pin_owner[23:16]` |
| 14 | `ctx_page`: context k's page at bits 2k+1:2k |
| 15 | `ctx_under` (bits 5:4), `ctx_span` (bits 3:0) |

[11-SEMANTICS §4](11-SEMANTICS.md#4-architectural-state) says what each field does. Bits not listed are ignored. Each
byte is stored as it arrives, so a shorter frame writes the bytes it delivers and leaves the rest as they were. A host
that sends all 15 never inherits a setting from the program before.

## Reading the tape during a run

READ_TAPE fetches each word in a cycle in which none of the core, the line unit and the capture unit uses the tape
port ([11-SEMANTICS §10.2](11-SEMANTICS.md#102-core-ports), `tape_busy`), so a host read never delays an instruction,
a line unit access or a capture record. A word's fetch is requested when its address is set (the address byte, then
each prefetch) and must happen before the word is sent (data that arrives only in the cycle it is sent counts as not
fetched). The first word has the dummy byte for that, 64 core cycles at the fastest SCK. Each later one is requested
when the word before it begins and has four bytes, 256 cycles. A fetch misses its window only if the tape port is busy
throughout it. If a word was not fetched in time, **host error** is set and the word sent is undefined: the host
clears the error and reads again.

**Streaming capture.** The firmware arms the capture unit with CAPT bit 26 (stream) over a region `[base, lim)`. The
host then repeats, during the run:

1. READ_DBG select 17 (capture status) for `ptr` and the flags `ovf`, `full`, `wrapped`.
2. READ_TAPE of the words from its own `rptr` up to `ptr`, around the region.
3. TAPE_ACK with the new `rptr`: the old one plus the number of words read, around the region.

The capture unit never writes over a word between `rptr` and `ptr`. If the host falls behind for so long that the
region and the staging FIFO fill, generation stops with `ovf` set and `ovf_tick` the tick of the first lost record.
The rate a host can sustain is set by its SPI link: each record costs 4 bytes of READ_TAPE plus a share of the status
read and of TAPE_ACK. At the fastest SCK, 32 bits take 256 core clocks, so the bound is 195,000 records a second at 50
MHz, less that share.

## Live reload

One context `k` gets a new program while the others continue. `Host.reload` performs these steps:

1. **Stop.** CTX_STOP with bit `k`, with host error clear before it. The core discards `k`'s commit for that edge,
   clears its FIFO, releases its pins and ends any line unit job it owns. No fault or IRQ is recorded.
2. **Write.** IMEM_PAGE, then WRITE_IMEM of the changed words. A completed word waits in the host interface and is
   written in the next cycle whose fetch slot belongs to a context that is not RUNNING, so no running context's fetch
   is delayed. While `k` stays stopped and owns its slots, that is within four cycles, long before another frame can
   end a byte. If every context is RUNNING the word waits, and a STOP writes it at once.
3. **Check.** Read host error after the page and the words. If it is set, keep `k` stopped and load again.
4. **Restart.** CTX_START with bit `k`. The start waits for the edge before `k`'s first slot of a frame: slot `k`, or
   for a paired context slot min(k, k^2). `k` begins there with its registers reset, its timer at the frame's first
   tick and its PC at the entry point, and what it held is released: its pins, the line unit and the monitor if it
   owned them, and a capture it armed, whose last records the host must have read by then. `k` sees exactly what a run
   started at that frame shows it, so its timing certificate holds unchanged ([11-SEMANTICS
   §9](11-SEMANTICS.md#9-reset-start-and-stop)).
5. **Check** host error for the restart. The context may already have halted when a STATUS arrives.

The waiting word uses the interface's one address register, which READ_TAPE shares. While it waits, WRITE_IMEM,
READ_IMEM and READ_TAPE are refused with host error at their address byte, IMEM_PAGE at its page byte, and a second
word at its fourth byte. The rest of the refused frame is ignored (response 0x00). The waiting word is still written
where it was aimed, in its own page.

READ_IMEM can verify the words after the next STOP. The execution digest folds every commit, so it depends on when the
reload happened.

### What the host must check

The chip does not check that a reload leaves the other contexts alone. `eschost.live.plan_reload` does, before
anything is sent. The configuration stays as it is, since WRITE_CFG works only while stopped, and the planner accepts
a reload only when:

- no changed word is in a page another enabled context fetches from (both pages, if that one spans). A one-page image
  is every context's page, so it can be reloaded only while no other context is enabled;
- no other enabled context can reach an instruction of the capture unit, or uses the line unit or the monitor while
  the reloaded context, before or after, can claim it;
- no other enabled context reads the tape, with LDT or through the line unit, while the reloaded context can write it;
- while the reloaded context owns a bank A pin, no other enabled context on bank A reads pins, and none uses the
  monitor. Those pins read back what drives them; a wire on the board from a pin to another context's input is for the
  host to know;
- the reload changes no word set by `.tape`, since the host writes the tape only while stopped;
- every tape word that `escert` takes as constant for the new program, such as a line unit's configuration, keeps one
  value for the whole run of the running image, whichever context might have written it, `k`'s old program included,
  since the restarted context finds the tape as the run left it;
- `escert` certifies the new program.

For a 4.0 chip pass `before_342=False`. The default assumes a chip up to 3.4.1, whose restart left the line unit, the
monitor and a capture behind, and refuses the programs that this could reach.

## Replacing a program without a gap

In a reload the context's pins are released until the new program drives them. A program with an
[understudy](32-UNDERSTUDY.md) in a page of its own can be replaced while its device stays on the bus: the copy that
does not drive gets the new build, and then takes over.

The host addresses the pair as its even context: the mailboxes and the IRQ of both are there, and for the odd one
STATUS shows a full RX mailbox, an empty TX mailbox and no IRQ, so MBX_PUSH to it is a host error and MBX_POP finds
nothing. READ_DBG select 28 shows which copy drives, which are live, the difference flag, and whether a swap waits
(`Host.pair_state`).

1. Read select 28 for the driver. Plan the new build for the other context (`eschost.live.plan_update`), and reload
   that one as above. The driver goes on. A host that does not know what the page holds, such as one that restarted in
   the middle of an update, writes the whole page ([`plan_restore`](32-UNDERSTUDY.md#when-the-host-is-lost-halfway)).
2. Let the new copy follow whole transactions, clear the difference flag (IRQ_CLEAR of the odd context,
   `Host.pair_watch`), and read it again after at least two more. A new build of the same behaviour leaves it clear.
   If it is set, restart the new copy and watch again. A build that is meant to move an edge sets it too, and then
   needs a check of the host's own.
3. CTX_SWAP (`Host.pair_swap`). The driver changes after a whole window of 2^(n + 4) ticks in which neither copy
   completed an instruction that acts outside its own context ([11-SEMANTICS §9.1](11-SEMANTICS.md#91-understudy)).
   Both go on running. The chip swaps two copies that differ as well, so for a build that should do the same read select
   28 once more right before the command (`pair_swap` with `driver`), and again after it: the two frames are not one
   step, and a copy can go wrong between them.
4. Reload the old copy the same way and swap back, and both run the new build under the even context. A copy that
   joined alone can be up to four ticks off ([why it matters](32-UNDERSTUDY.md#when-a-copy-joins-alone)); only one
   CTX_STOP and one CTX_START of both, in a pause between transfers, puts them in step to the tick.

With a window longer than any wait inside a transfer, a whole transfer belongs to one build, and a word that the
program reads, changes and writes back is counted once. A loop that only asks for work, of its mailbox or its pins,
counts as quiet, and so does a `WAITP` or a `POP` until it ends. A program that acts in every window is never swapped:
`pair_swap` then takes the swap back and reports it. CTX_STOP of the driver (`Host.pair_switch`) changes over at once,
wherever the two are, and a store at that moment may be lost or made twice.

The new build finds the tape as the old one left it and must be able to read it. On the line unit both builds must use
the same configuration words, since the unit keeps those of the copy that drives. What the other copy asks of the unit
changes nothing, so it can start at any time, in the middle of a packet too.

## A session

1. STATUS, and check the version.
2. STOP.
3. For each page: IMEM_PAGE, WRITE_IMEM, and READ_IMEM to compare. WRITE_TAPE and READ_TAPE likewise for any initial
   tape contents; the SRAM powers up undefined.
4. WRITE_CFG.
5. START.
6. During the run: MBX_PUSH and MBX_POP, READ_DBG for telemetry, and IRQ_CLEAR when IRQ asserts.
7. STOP. Then READ_TAPE for capture records, if they were not streamed during step 6, and READ_DBG select 16 for the
   execution digest. Once every context has stopped, the digest is final and can be compared with the simulator's
   prediction for the same image ([11-SEMANTICS §10.1](11-SEMANTICS.md#101-execution-digest)).

`Host.load` does steps 2 to 4. A deselected Tiny Tapeout design is powered down and loses everything, so the host
repeats the session after every reselect.

### Byte by byte

The program waits for a word from the host, adds one and sends it back: `POP r0`, `ADDI r0, 1`, `PUSH r0`, `HALT`.
These are the frames of its session on the chip's RTL, at the fastest SCK.

| | MOSI | MISO |
| --- | --- | --- |
| STATUS | `00 00 00 00` | `0c 00 0f 00`: stopped, version 12, all transmit mailboxes empty |
| IMEM_PAGE 0 | `24 00` | `0c 00` |
| WRITE_IMEM from 0 | `10 00 38000000 14000001 39000000 02000000` | `0c 00`, then zeros |
| READ_IMEM from 0 | `11 00 00`, then 16 × `00` | `0c 00 00 38000000 14000001 39000000 02000000` |
| WRITE_CFG, context 0 on, entry point 0, no pins | `12 01`, then 14 × `00` | `0c`, then zeros |
| START | `20` | `0c` |
| STATUS | `00 00 00 00` | `8c 01 0f 00`: running, context 0 RUNNING |
| MBX_PUSH to context 0 | `40 00 00000041` | `8c`, then zeros |
| MBX_POP from context 0 | `41 00 00 00000000` | `8c 00 01 00000042`: valid, 0x42 |
| STATUS | `00 00 00 00` | `8c 02 0f 00`: context 0 HALTED |
| STOP | `21` | `8c` |

With the library, which needs only a function that exchanges one frame:

```python
from escasm import assemble
from eschost import Host

host = Host(xfer)            # xfer(bytes) -> bytes, one frame with CS_n low
host.load(assemble("""
.entry 0, main
main:
    POP  r0
    ADDI r0, 1
    PUSH r0
    HALT
"""))
host.start()
host.mbx_push(0, 0x41)
host.mbx_pop(0)              # 0x42, or None while the mailbox is empty
```

## Protocol versions

| Version | Chip | Adds |
| --- | --- | --- |
| 12 | 4.0 | Understudies: configuration byte 15 bits 5:4, CTX_SWAP, and debug select 28. Selects 11 and 12 read r4 and r5; before, they held the expectation checker's first failure, and part of select 10 its counts |
| 11 | 3.1 to 3.4.2 | Span: configuration byte 15 bits 3:0. Select 7 shows bit 8 of the PC and of `lr`, and select 14 bit 8 of the faulting PC |

Every version adds commands or configuration bytes, and except for those three debug selects changes nothing an older
host uses. A chip ignores configuration bytes and bits it does not implement, so a host has to look at the version:
`Host.load` refuses an image that needs a newer chip than the one that answers. Versions 5 to 10 are in [the
history](history/HOST-PROTOCOL.md).
