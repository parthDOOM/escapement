# Host protocol (normative)

The SPI command set between a host and Escapement is implemented by `src/escapement_host.v` and driven by
`sw/eschost` (from a PC, and in the cocotb test benches) and by the MicroPython host for
an RP2350 or a Raspberry Pi Pico (`sw/rp2350`). The chip reports **protocol version 12**.

The link is deliberately plain: SPI mode 0 on four pins, sampled with the chip's own
clock, so the design has a single clock domain. Every response begins with a status byte,
so a host learns whether the chip is running, has a fault or wants attention from any
frame it sends.

**Versions.** Each version of the protocol adds commands or configuration bytes and
changes nothing an older host sends. A host reads the version from the status byte, and
`sw/eschost` refuses to load an image that needs a newer chip: a paired image onto a chip
below version 9, which would run it unpaired at half its rate, a paged image onto a
chip below version 10, a spanning image onto a chip below version 11, where the
spanning context would fault at the end of its own page, and an image with an understudy onto a
chip below version 12. The host sends the 13 base and
bank B configuration bytes on every chip. Older chips ignore the bytes and bits they do
not implement. The host appends the page and span bytes only on versions that support
them.

| Version | Chip | Adds |
| --- | --- | --- |
| 5 | 1.0 | The base command set |
| 6 | 1.1 | WRITE_TAPE and READ_TAPE (0x13, 0x14) for the tape ([11-SEMANTICS](11-SEMANTICS.md) §7.6); a 5-bit READ_DBG select, reaching the digest and capture registers |
| 7 | 1.2 | Four optional WRITE_CFG bytes for pin bank B ([11-SEMANTICS](11-SEMANTICS.md) §5) |
| 8 | 1.3 to 1.6 | READ_TAPE during a run and TAPE_ACK (0x15), for streaming capture ([11-SEMANTICS](11-SEMANTICS.md) §6.5). The line unit needs no command: firmware uses it, and the host sees it through READ_DBG selects 21, 25 and 26 |
| 9 | 1.7 | WRITE_CFG byte 10 bits 7:4 set pair mode ([11-SEMANTICS](11-SEMANTICS.md) §3); live reload: CTX_STOP and CTX_START (0x22, 0x23) and WRITE_IMEM during a run (below) |
| 10 | 2 and 3 | Program pages: WRITE_CFG byte 14 sets each context's page, and IMEM_PAGE (0x24) selects the page that WRITE_IMEM and READ_IMEM address ([11-SEMANTICS](11-SEMANTICS.md) §3). Version 3's additions (the monitor, the receive strobes) are used from firmware and need no command |
| 11 | 3.1 | Span: WRITE_CFG byte 15 bits 3:0 let a context whose partner is off also fetch from the partner's page, for a 512-word program ([11-SEMANTICS](11-SEMANTICS.md) §3). READ_DBG select 7 gains PC[8] and lr[8], select 14 the faulting PC's bit 8 |
| 12 | 4.0 | Understudies: WRITE_CFG byte 15 bits 5:4 make context 1 or 3 repeat context 0 or 2 and take over its pins ([11-SEMANTICS](11-SEMANTICS.md) §9.1). READ_DBG select 28 shows who drives, and CTX_SWAP (0x25) changes it. The mailboxes and IRQ of the pair are those of context 0 or 2, and IRQ_CLEAR of context 1 or 3 clears its difference flag |

## Physical layer

| Pin | Signal |
| --- | --- |
| `ui_in[0]` | CS_n (active low, frames a transaction) |
| `ui_in[1]` | SCK |
| `ui_in[2]` | MOSI |
| `uo_out[0]` | MISO |
| `uo_out[1]` | IRQ: any context IRQ pending, or a fault recorded |
| `uo_out[2]` | RUN: the core is running |

`ui_in[7:3]` and `uo_out[7:3]` are not part of the host interface: they are protocol pin
bank B.

SPI **mode 0** (CPOL 0, CPHA 0): MSB first; the host samples MISO and the chip samples
MOSI on SCK rising edges. The chip oversamples CS_n, SCK and MOSI through 2-flop
synchronisers in the core clock domain (no second clock domain).

Host timing requirements, in core clock periods T (40 ns at 25 MHz):

- SCK high ≥ 4T and SCK low ≥ 4T, so f_SCK ≤ f_clk/8 (3.125 MHz at 25 MHz, 6.25 MHz at the rated 50 MHz; 1 MHz is typical).
- CS_n falling to the first SCK rise ≥ 4T. The last SCK fall to CS_n rising ≥ 4T.
- CS_n high between frames ≥ 4T.

MISO changes within 4T after the SCK rising edge that ends a bit. Its first bit is valid
4T after CS_n falls.

## Framing

A frame is CS_n low, then one command byte, then command-specific bytes. Byte n of the
MISO stream is the response to byte n−1 of the MOSI stream; **byte 0 of every response
is the status byte**:

| Bit | Meaning |
| --- | --- |
| 7 | running |
| 6 | IRQ pending on any context |
| 5 | first-fault register valid |
| 4 | host error (sticky; see CLEAR_ERR) |
| 3:0 | protocol version: `0xC` (the table above lists earlier values) |

Raising CS_n ends the frame at any point; a partial word is discarded. Bytes after the
end of a command's payload are ignored (response 0x00). An unknown command sets host
error and ignores the rest of the frame.

The chip refreshes the status byte while synchronised CS_n is high and holds it when
that signal goes low. "The end of a
byte", where the commands below decide and act, is the core clock edge after the eighth
synchronised SCK rise of that byte; a strobe to the core (START, STOP, CTX_STOP, ...) is
high in the cycle after it. STATUS's bytes 1–3 are each taken at the end of the byte
before them, so they are not one snapshot. While CS_n is high, SCK is ignored and MISO
shows status bit 7 (running). In a context mask byte (CTX_STOP, CTX_START, IRQ_CLEAR)
bits 7:4 are ignored. A zero mask has no effect when the command is allowed in the
current run state. All configuration
bytes and host error are 0 after reset.

## Commands

Transferred words are big-endian. The host can send any value for a dummy byte.

| Code | Name | MOSI after command | MISO (after the status byte) | Notes |
| --- | --- | --- | --- | --- |
| 0x00 | STATUS | 3 × dummy | ctx_state, {rx_full[3:0], tx_empty[3:0]}, irq_pending[3:0] | |
| 0x10 | WRITE_IMEM | addr, then words (4 bytes each) | zeros | Writes addr, addr+1, … in the host's page (v2, IMEM_PAGE; the address wraps inside the page). While stopped as in v1.6; during a run (v1.7) each word is written in a free fetch slot (live reload, below) |
| 0x11 | READ_IMEM | addr, dummy, then 4 dummy bytes per word | words from addr, addr+1, … in the host's page (v2) | Readback verification of a loaded image; while stopped (during a run the words read are undefined, and host error is not set) |
| 0x12 | WRITE_CFG | ctx_enable, entry0, entry1, entry2, entry3, pin_owned[7:0], pin_owner[15:8], pin_owner[7:0], pin_od, then optionally ctx_bank (bits 3:0) and ctx_pair (bits 7:4, v1.7), pin_owned[12:8], pin_owner[25:24], pin_owner[23:16], then optionally (v2) ctx_page (bits 2k+1:2k: context k's page), then optionally (3.1) ctx_span (bits 3:0) and ctx_under (bits 5:4, 4.0) | zeros | 9, 13, 14 or 15 bytes; only while stopped (during a run: host error at the command byte, nothing written). Each byte is stored as it arrives, so a frame of another length writes the bytes it delivers and leaves the rest. Takes effect at the next START. Bytes 10–13 (v1.2) configure bank B, and byte 10's high nibble pair mode (v1.7); a 9-byte frame leaves them unchanged (0 after reset), a v1.1 chip ignores them, and a v1.2 to v1.6 chip ignores byte 10 bits 7:4. Byte 14 (v2): a shorter frame leaves it unchanged (0 after reset: every context on page 0), and an older chip ignores it. Byte 15 (3.1): context k spans if bit k is set and context k ^ 2 is not enabled; a shorter frame leaves it unchanged (0 after reset), and an older chip ignores it. Its bits 5:4 (4.0): pair p has an understudy if bit 4 + p is set and contexts 2p and 2p + 1 are both enabled; an older chip ignores them |
| 0x13 | WRITE_TAPE | addr, then words (4 bytes each) | zeros | As WRITE_IMEM, into the tape; only while stopped. While running, sets host error at the command byte and drops the frame at the first refused word |
| 0x14 | READ_TAPE | addr, dummy, then 4 dummy bytes per word | words from addr, addr+1, … | As READ_IMEM, from the tape, at any time (v1.3; below) |
| 0x15 | TAPE_ACK | rptr | zeros | v1.3: the host has read the capture records before `rptr`; sets the capture unit's `rptr` at the end of the byte ([11-SEMANTICS](11-SEMANTICS.md) §6.5). Allowed while running or stopped |
| 0x20 | START | — | — | One-cycle core `start` pulse at the end of the command byte; ignored (host error) while running |
| 0x21 | STOP | — | — | One-cycle core `stop` pulse |
| 0x22 | CTX_STOP | ctx mask (bits 3:0) | zeros | v1.7: stops the masked contexts at the end of the mask byte; during a run only, else host error |
| 0x23 | CTX_START | ctx mask (bits 3:0) | zeros | v1.7: restarts the masked contexts from their entry points; during a run only, and each masked context enabled and not RUNNING, else host error and none starts |
| 0x24 | IMEM_PAGE | page (bits 1:0) | zeros | v2: the program-store page the following WRITE_IMEM and READ_IMEM address (0 after reset). Running or stopped; while a live word waits, host error and no change (as for a new address) |
| 0x25 | CTX_SWAP | pair (bit 4), cancel (bit 5), n (bits 3:0) | zeros | 4.0: the other context of the pair drives after 2^(n + 4) ticks in which neither completes an instruction (below); with cancel, a swap that waits is taken back. During a run only, and of a pair with an understudy, else host error. Bits 7:6 are ignored |
| 0x30 | READ_DBG | {1'b0, sel[4], ctx[1:0], sel[3:0]}, dummy, 4 dummy | dbg_rdata (4 bytes) | Bit 7 of the select byte is ignored. The select is taken at the end of the select byte and the word at the end of the dummy byte; the map is in 11-SEMANTICS §10 (sel 16 digest, 17 capture status, 18 capture config, 19 overflow tick, 20 capture `rptr`; v1.4: 21 line unit status, 25 its end tick, 26 its owner and mode; v2: 27 the proof tripwires). Selects 0–8 read during a run show the context's registers as of its last commit slot, at most four cycles old |
| 0x40 | MBX_PUSH | ctx, 4-byte word | zeros | Push to that context's RX mailbox; host error if full (word dropped) |
| 0x41 | MBX_POP | ctx, dummy, 4 dummy | valid (0x01 or 0x00), word (4 bytes) | Takes the TX mailbox head as it is at the end of the ctx byte and pops it if the mailbox is nonempty; after valid 0x00 the word is undefined |
| 0x50 | IRQ_CLEAR | ctx mask (bits 3:0) | zeros | Clears irq_pending for the masked contexts |
| 0x51 | CLEAR_ERR | — | — | Clears host error |

## Tape reads during a run

READ_TAPE fetches each word in a cycle in which none of the core, the line unit and the
capture unit uses the tape port ([11-SEMANTICS](11-SEMANTICS.md) §10, `tape_busy`), so a host read
never delays an instruction, a line unit access or a capture record. A word's fetch is requested when its
address is set (the address byte, then each prefetch) and must happen before the word is
sent (data that arrives only in the cycle it is sent counts as not fetched), at least one
SPI byte later (64 core cycles at the fastest SCK). A fetch can miss that window if
the tape remains occupied throughout it. If a word was not fetched in time,
**host error** is set and the word sent is undefined: the host clears the error and
reads again. Reads while stopped behave as in v1.2.

**Streaming capture.** The firmware arms the capture unit with CAPT bit 26 (stream) over
a region `[base, lim)`. The host then repeats, during the run:

1. READ_DBG sel 17 (capture status) for `ptr`, and the flags `ovf`, `full`, `wrapped`.
2. READ_TAPE of the words from its own `rptr` up to `ptr`, around the region.
3. TAPE_ACK with the new `rptr` (the old `rptr` plus the number of words read, around
   the region).

The capture unit never writes over a word between `rptr` and `ptr`. If the host falls
behind for long enough that the region and the staging FIFO fill, generation stops with
`ovf` set and `ovf_tick` the tick of the first lost record ([11-SEMANTICS](11-SEMANTICS.md)
§6.5). The rate a host can sustain is set by its SPI link: each record costs 4 bytes of
READ_TAPE plus a share of the status read and TAPE_ACK.

## Live reload

One context `k` gets a new program while the others continue. Start with a running chip
and a clear host error flag.

1. CTX_STOP with bit `k`. When the core consumes the stop strobe, it discards `k`'s commit
   for that edge, clears its FIFO, releases its pins and ends any line
   unit job it owns. No fault or IRQ is recorded. Check host error before sending writes.
2. WRITE_IMEM of the changed words. On chips that support pages, select the destination
   and check host error before writing. Use page 0 for a single-page image.
   During a run a completed word waits in the host
   interface and is written in the next cycle whose fetch slot belongs to a context that is
   out of RUNNING, so no running context's fetch is delayed. With `k` stopped and still
   owning its slots, the grant comes within four cycles if the run continues without a
   restart. A disabled context can lend its slots to a paired partner. While a word is
   still waiting, a second word or a command that moves the address (READ_IMEM, READ_TAPE,
   another WRITE_IMEM) sets host error and is not carried
   out: the rest of its frame is ignored (response 0x00), as for an unknown command, so no
   later word of that frame is written. Any word accepted before the refusal still
   writes to its original address. WRITE_TAPE stays stopped-only.
3. Check host error after the address, page and word writes. If there was an error, keep
   `k` stopped and complete the load before restarting.
4. CTX_START with bit `k`. The start waits for the edge before `k`'s first slot of a frame
   (slot `k`; a paired context, slot min(k, k^2)): `k` restarts there with its registers
   reset, its timer at the frame's first tick, PC at its entry point. It sees exactly what a
   run started at that frame shows it, so its timing certificate holds unchanged. From chip
   version 3.4.2 the restart also releases what `k` held: its pins, the line unit and the monitor if
   it owned them, and a capture it armed, which ends. On an earlier chip send CTX_STOP first
   (`Host.reload` does, on every chip). There a stop releases the pins and ends a line unit job, but the
   line unit and the monitor stay `k`'s until the next START, and a capture runs on into the tape.
5. Check host error for the start command. The context may already have halted by the
   time a subsequent STATUS arrives.

Pins, bank and pairing stay as configured: the new program must use the same configuration
(WRITE_CFG stays stopped-only). The program words of running contexts must not change (both
pages of a spanning one, 3.1). `sw/eschost` checks both before sending anything.
`eschost.live.plan_reload` accepts a reload only when:

- no changed word is in a page another enabled context fetches from;
- no other enabled context can reach an instruction of the capture unit, or uses the line unit or the monitor
  while the reloaded context, before or after, can claim it;
- no other enabled context reads the tape, with LDT or through the line unit, while the reloaded context can
  write it;
- no other enabled context reads pins while the reloaded context owns a bank A pin;
- the reload changes no word set by `.tape`, since the host writes the tape only while stopped;
- every tape word escert takes as constant for the new program, such as a line unit's configuration, keeps
  one value for the whole run of the running image, since the restarted context finds the tape as the run
  left it;
- escert certifies the new program;
- unless told that the chip is version 3.4.2 or later (`before_342=False`; VERSION does not say), nothing
  in the plan depends on what an earlier chip's restart leaves behind: a program that uses the tape does
  not follow, in its context, one that can arm a capture, and none takes the line unit or the monitor
  after another context's program that could have.

**An update without a gap (4.0).** A program with an understudy in a page of its own can be replaced while its
device stays on the bus. Read select 28 for the driver; plan the new program for the other context
(`eschost.live.plan_update`) and reload that one as above, while the driver goes on. Let it watch whole transactions,
clear the difference flag, and look at it again after more traffic: a new build of the same behaviour shows none. Then CTX_SWAP
(`Host.pair_swap`) hands over the pins and the tape once both contexts have waited for 2^(n + 4) ticks, and both go on running. Reload the
old one the same way and swap back, so that the lead drives a pair in step again.

The swap falls between two events, so a word that the program reads, changes and writes back is counted by one context.
With 2^(n + 4) ticks longer than any wait inside a transfer, a whole transfer belongs to one build, which matters when
the new one stores other words or at other times than the old. The new build must be able to read what the old one left on the tape, and the
tape is not converted. A program that only asks for work in a loop (its mailbox, its pins) counts as waiting. One that stores, drives or uses a unit in every window is
never quiet: `pair_swap` then takes the swap back and reports it. CTX_STOP of the driver (`Host.pair_switch`) changes over at once, wherever the two are, and a store at that moment may be lost or made
twice ([11-SEMANTICS](11-SEMANTICS.md) §9.1).

A pair may use the line unit (`eschost.live.with_understudy` refuses only the capture unit and the monitor). While the old copy drives, what the new one asks of the
unit changes nothing, so the new one can start at any time, in the middle of a packet too; it sees the unit as the old copy keeps it, and the difference flag shows until the two agree. So: reload,
clear the flag, watch it over at least two whole messages; if it is set, restart the new copy and watch again; if it stays clear, swap. The unit keeps the
configuration of the copy that drives, so both builds must use the same configuration words.

The module's docstring gives the reasons. `Host.reload` then performs the sequence using
CLEAR_ERR for the stage checks. CLEAR_ERR returns the status before clearing the flag. READ_IMEM
can verify the words after the next STOP. The execution digest folds every commit, so it depends
on when the reload happened.

## Typical session

1. STATUS, and check the version: 0xC runs every image; an older chip runs an image
   that does not use what came after it (the table at the top).
2. STOP.
3. WRITE_IMEM with the image, then READ_IMEM to compare. On chips that support pages,
   select each destination with IMEM_PAGE. For a single-page image select page 0.
   WRITE_TAPE / READ_TAPE likewise for any initial tape contents (the SRAM powers up
   undefined).
4. WRITE_CFG.
5. START.
6. During the run: MBX_PUSH/POP, READ_DBG for telemetry, and
   IRQ_CLEAR when IRQ asserts.
7. STOP. Then READ_TAPE for capture records (or stream them during step 6; above), and
   READ_DBG sel 16 for the execution
   digest: once every context has stopped, it is final and can be compared with the
   ISS's prediction for the same image (11-SEMANTICS §10.1).

A deselected Tiny Tapeout design is powered down and loses everything, so the host
repeats the session after every reselect.
