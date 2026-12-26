# The line unit

The line unit moves packets between the tape and the pins and does the line coding on the
way: NRZI, bit stuffing, a sync prefix, a CRC of any width up to 32 bits, and an
end-of-packet signal. Each bit can be a pattern of cells (Manchester, pulse-width codes),
and the second pin can carry a clock, so USB, CAN, 10BASE-T Ethernet frames, SPI at
10 Mb/s and LED strips are all configurations of the same block. On receive it takes its
bit strobe from one of three sources: a clock recovered from the line's own edges (with a
four-tick timer for full-speed USB since 3.4.1, below), a cell decoder for Manchester
codes, or an external clock on a second pin.

The division of labour is simple: firmware handles packets, the line unit handles bits.
The unit also keeps the chip's timing model. A packet starts as an event at an absolute
deadline, and a reception reports the tick on which its packet ended, so a reply can be
scheduled a fixed number of ticks after the host's packet, exact to the tick.

The normative definition is [11-SEMANTICS §6.6](11-SEMANTICS.md#66-line-unit-v14-one-global),
and the RTL is `src/esc_line.v`, checked against the simulator's model on every cycle.

```
python -m escert firmware/usb_hid.asm      # the reply-timing certificate (below)
sudo python -m escusbip "some text"        # from sw/, on Linux: a real kernel types through the chip
```

## Why a line unit

At 24 MHz a low-speed USB bit is 16 ticks, and a context commits one instruction every
4 ticks: four instructions per bit. NRZI, stuffing and a running CRC-16 cost more than
that per bit, so low-speed USB cannot be done in software on this chip (CAN
transmission can, at modest bit rates: `firmware/can_tx.asm`).
A small datapath does the bit work, and one block serves several roles:

- **line coder** for transmission (`SEND`), with a read-back check that stops a packet at
  the first bit that reads back wrong (CAN arbitration and acknowledgement);
- **receiver** (`LINE` RECV): a strobe for each bit (below), destuffing, a hunt for the
  sync pattern, the CRC, and the received bits written to the tape;
- **CRC engine** on tape data (`LINE` CRC), which the USB firmware uses to compute its
  own token CRC-5 when the host gives it an address.

Two design rules come from the rest of the chip:

- **A reply is on time or not at all.** After the queue-space and line-unit checks,
  a `SEND` whose deadline is outside the strictly forward half-range of the commit
  tick completes with Z = 0 and no queued packet. A deadline inside that range still
  has to follow the remaining queue tail. Firmware can schedule a reply from the
  receive end tick that `GETL` copies to `tmr`.
- **One owner.** The first context whose `LINE` CONFIG commits owns the line unit until
  the run ends or that context restarts (3.4.2), and only the line unit drives the pins it claims. The other contexts keep
  their own pins and timing.

## Programming model

| Instruction | Effect |
| --- | --- |
| `LINE rs` **W** | `rs[31:28]` = 0 OFF, 1 RECV (buffer word `rs[7:0]`, limit `rs[12:8]` bytes, or units of 32 bytes in long mode), 2 CRC (word `rs[7:0]`, `rs[15:8]` bits, `rs[16]` result in sent order), 3 CONFIG (three words at `rs[7:0]`, five with `ext`). Waits while a job is running, except OFF. An OFF before a packet has started cancels it; its queue entry stays until its deadline, and a `SEND` waits for that (3.4.2). |
| `SEND rs` **W** | a packet at deadline `tmr`: header `rs[23:16]`, append CRC `rs[15]`, `rs[14:8]` stream bits from word `rs[7:0]`. Z = 1 if queued, 0 if dropped as late. |
| `GETL rd` **W** | waits for the job to end, then `rd` = status and `tmr` = its end tick, Z = 1; or at `tmr` first, `rd` = status, Z = 0 (a timeout). |
| `GETM rd, 3` / `GETM rd, 4` | the whole received bit count (14 bits) and the whole 32-bit CRC register, for the owner; the status word has room for only 9 and 16 bits of them |

The status word holds the last job (RECV, CRC, CONFIG, SEND), its cause (OK, stuffing
violation, SE0, buffer full, no sync, read-back mismatch), a bit count and the CRC
register. A good USB DATA packet, for instance, ends with cause OK, 8 bits per byte and
the CRC-16 residual 0x800D. A long receive or a CRC-32 does not fit those fields, which
is what the two GETM selects are for.

A configuration is three tape words, or five with the extended part ([11-SEMANTICS](11-SEMANTICS.md) §6.6: symbol coding, a clock pattern, a CRC wider than 16 bits): pins (`d`, `n` for a differential pair, `r` for
receive), NRZI, bit order, stuffing (N equal bits, then a 0 or their complement),
end-of-packet SE0 length, idle drive, a sync byte, a bit period in ticks and 1/256 tick,
a sample point, and a CRC polynomial with its start value and inversion. The USB
low-speed profile in `firmware/usb_hid.asm`:

| Word | Fields |
| --- | --- |
| W0 | D− data, D+ complement, differential, NRZI, LSB first, stuff after 6 ones, 2 bit times of SE0, sync skip on receive, claim the pins, prefix 0x80 (the SYNC field) |
| W1 | 16 ticks per bit (1.5 Mb/s at 24 MHz), sample 8 ticks into each bit |
| W2 | CRC-16 0x8005, all-ones start, inverted, header byte (the PID) outside the CRC; a second block with CRC-5 0x2800 for the token computation |

The CRC is general. Tests check it against the catalogue check values for CRC-5/USB,
CRC-15/CAN, CRC-16/USB, CRC-16/IBM-SDLC, CRC-16/XMODEM, CRC-16/IBM-3740, CRC-8/SMBUS
and CRC-8/MAXIM-DOW.

**Clock.** USB low speed allows 25 ns of jitter per data transition (USB 2.0, TDDJ1). At
25 MHz a bit is 16⅔ ticks, and the 1/256-tick period makes edges land up to 40 ns early,
so the USB firmware runs at 24 MHz, where a bit is exactly 16 ticks. The chip itself runs
at 25 MHz by default and is rated up to 50 MHz.

## A USB keyboard

`firmware/usb_hid.asm` is a self-contained low-speed HID boot keyboard in 249
instructions:

- **Context 0** takes its partner's slot. It serves the descriptor and status tables,
  tracks data toggles, applies SET_ADDRESS after the status stage, and handles bus reset.
  Reads absent from the request table get STALL.
- **Context 1** feeds key reports from its host mailbox into the tape, two words per
  report.

The keyboard demonstration keeps one fixed configuration. SET_IDLE completes its
status stage and reports still come from the mailbox on IN polls. The firmware
acknowledges a valid LED SET_REPORT transfer and discards its payload. The host-to-device
path also acknowledges some requests through the same generic status stage.

Each reply's deadline is 72 ticks after the receiver's recorded packet end. The host
model sees 75 ticks at the pins, or 4.69 bit times, inside USB's 2 to 6.5. The firmware
re-arms reception when a packet ends, handles a new token in place of an expected ACK,
and restarts endpoint 1's toggle on its SET_CONFIGURATION and CLEAR_FEATURE(ENDPOINT_HALT)
paths (USB 2.0 9.4.5). The line unit computes the address-dependent token CRC-5.

VID:PID 1209:0001 is the pid.codes test ID. It is not unique and must not be used
outside test environments.

## A CAN receiver

`firmware/can_rx.asm` (178 instructions) receives every frame on a CAN bus, standard and
extended identifiers, data and remote frames, and hands each to the host with its CRC
checked. It listens only: it drives no pin and never acknowledges, like an analyser in
listen-only mode, so another node on the bus must acknowledge.

- The configuration has no prefix and no NRZI: MSB first, a complement after five equal
  bits, CRC-15 (`poly` 0x8B32), a resync on every recessive-to-dominant edge (`fall`) and
  a sample at 75% of each bit. A reception starts on the start-of-frame edge after one
  idle bit, and ends at the first stuffing violation, which in a good frame is the sixth
  recessive bit: the ACK delimiter and five end-of-frame bits.
- The firmware re-arms the receiver into the other of two buffers first, so the next frame
  is caught however soon it starts.
- It then reads the frame's format and DLC from the stored bits, so it knows how many bits
  run from SOF to the end of the CRC (19 + 8n + 15 standard, 39 + 8n + 15 extended). Every
  stored bit also went through the CRC register, which a good frame leaves at 0 at the end
  of its CRC field. The bits stored after that are fixed: the CRC delimiter, the ACK slot
  and the recessive bits up to the stuffing violation (1011111 with the ACK slot dominant,
  otherwise one to six 1s). So the register a good frame leaves is one of eight values,
  picked by how many bits were stored past the CRC field, and the firmware compares it
  with a table of them. No second pass over the bits is needed.
- Only then does it parse and push the frame, so a host that drains slowly costs frames,
  never corrupts them. Frames back to back at Bosch's three bits of intermission are all
  caught at every rate up to 1 Mbit/s at 25 MHz, from senders up to 1.58% fast or slow,
  and at 250 kbit/s from 11 ticks a bit (an assert keeps 12).

The first version ran the CRC engine over exactly SOF to the CRC field before re-arming, which
took up to about 240 ticks. Frames back to back were caught at 250 kbit/s, but at 500 kbit/s the
bus had to leave two more idle bits, and at 1 Mbit/s eight more. escert learnt to bound that CRC
job, whose operand is known only down to bits 31:16 (`MOVHI`), as 0 to 255 ticks that write no
tape word ([verification](04-VERIFICATION.md#timing-certificates)); a unit test keeps that case.

## Symbols and cells: the extended configuration

A configuration whose W2 has `ext` carries two more words, W3 and W4
([§6.6](11-SEMANTICS.md#66-line-unit-v14-one-global)); without it everything above holds
as written. One mechanism covers what would otherwise be separate blocks: each line bit becomes a **symbol** of up to eight **cells**, with one cell pattern
for a 0 and one for a 1, and the cell period is W1's period (2 ticks or more).

| Profile | Cells, patterns | Other fields | Result |
| --- | --- | --- | --- |
| 10BASE-T frame | 2 cells of 2 ticks at 40 MHz; 0 = high-low, 1 = low-high (802.3 Manchester) | prefix 0x55 seven times, SFD 0xD5 as the header, CRC-32 (`poly_hi` 0x04C1, `poly` 0x1DB7) from all ones, inverted, LSB first; end symbols L = 1 for 3 bit times; released when idle | preamble, SFD, frame, FCS and TP_IDL from one `SEND` |
| 10BASE-T link pulse | as above | no prefix, header or data; one end symbol | one 100 ns pulse per `SEND` |
| SPI controller, mode 0 | 2 cells; data held for both | `clk`: `n` carries the clock pattern 0 then 1, idle low (`cidle`) | MOSI and SCK at one bit per 4 ticks (10 Mb/s at 40 MHz) |
| WS2812 | 4 cells of 316 ns; 0 = high one cell, 1 = high two | idle low (`ilow`) | a whole LED string from one `SEND` |

Streams can be up to 8191 bits (the SEND operand's bits 29:24 extend the length), with
the next tape word fetched halfway through the current one, so 4-tick bits never wait
for the tape. The CRC register is 32 bits; a 16-bit configuration uses its top half.
A RECV with more than one cell ends at once (cause VIOL) unless it uses one of the
two-cell receive configurations below.

`firmware/eth_tx.asm` is a 10BASE-T transmitter: link pulses every 16 ms while idle, and
each frame the host sends through the mailbox as one packet, from 60 to 960 bytes before
FCS. The host supplies the padding. A length outside that range halts the program before
it writes the tape. Normal link pulses continue while the host supplies the frame or waits
to read the status. The firmware leaves at least 96 bit times between frames. It needs a
40 MHz clock (half-bits of exactly 2 ticks), plus a transformer or an RJ45 jack with
magnetics on two pins. The assembler enforces the clock with an `.assert`.
With the default tape layout, the frame buffer ends before the line-unit configuration.
Keep these regions separate when overriding `FB` or `TB` so the certifier can establish
that the configuration stays constant.

## Sending on another device's clock

A device that answers on its controller's clock cannot use its own bit period. With `txs` (W4 bit 26, version 4.0) and
no `diff`, `n` is an input: the packet's first boundary is still the SEND's deadline, and each boundary after it comes from
a rising edge of `n`, or a falling one with `rxpol`. A pin changes four ticks after the clock edge reaches the chip's pins,
two of them in the synchroniser. While the clock stands still the packet waits, and only OFF, a stop or a fault ends it
early. `abort` has no effect, because the next boundary may come before the line could be read back
([§6.6](11-SEMANTICS.md#66-line-unit-v14-one-global), D-91).

## Receiving: three strobes

When to sample each bit depends on the protocol, so the unit offers three **strobe sources**, chosen by W4's
`rxs` field. Everything after the strobe (decoding, destuffing, the sync hunt, the CRC and
the tape writes) is shared.

**A recovered clock** (`rxs` = 0, and the only source without `ext`). A bit timer runs at
the configured bit period. Every transition on the line restarts it, optionally only
falling ones (`fall`, which CAN needs), and the bit is sampled S ticks after each
restart. This suits signals with frequent edges, where the timer never drifts far from
the sender's clock: UART-like lines, USB with its bit stuffing, CAN with its stuff bits.

**Full-speed USB** (`rxs` = 3) sends a bit as two cells of two ticks and receives with a
four-tick timer: 12 Mb/s at 48 MHz. The receiver uses both pins to
ignore a one-tick SE0 or SE1 during a differential transition. It checks the return to J
when SE0 ends. A CONFIG that asks for it with other settings than full speed's faults
([the configuration and sampling rules](11-SEMANTICS.md#recv-and-reception)).

**A cell decoder** (`rxs` = 1) for two-cell codes such as 802.3 Manchester, where every
bit has a transition in its middle and may have one at its boundary too. The decoder
accepts an edge only if at least S ticks have passed since the last accepted one, with S
set to about three quarters of a bit. Boundary edges therefore fall inside the ignored
window, and each accepted edge is the next bit's middle; the bit is the level after it.
No phase-locked loop is needed, because every bit's own edge re-anchors the decoder.
After the preamble, the decoder hunts for two 1s in a row, the end of the 802.3
start-of-frame delimiter, and a packet ends after one and a half bit times with no
accepted edge, which is how 10BASE-T's end-of-transmission idle looks on the line.

**An external clock** (`rxs` = 2) for clocked buses. The second pin `n` is the clock, and
each rising edge of it (or falling, with `rxpol`) samples the data pin. Data and clock
pass through the same synchronisers, so the skew between them is preserved to the tick,
and a bit can arrive as often as every 2 ticks. A clocked bus has
no start bit, so the receiver starts at once when armed, and a frame ends after one and a
half configured bit times with no clock edge.

**Both-edge sampling.** At 50 MHz a 10BASE-T bit is 5 ticks, and its two halves are
2.5 ticks each, so a cell boundary falls between two ticks. The 802.3 standard lets each
edge wander by about ±13.5 ns. With one sample per 20 ns tick, a boundary edge can be seen
as late as 83.5 ns into the bit, past a three-quarter mask point at 75 ns, and the bit is
misread. With `both`, the decoder also reads the line from the chip's half-tick sample,
taken on the falling clock edge ([01-ARCHITECTURE](01-ARCHITECTURE.md#seeing-the-inputs)),
and counts its timer, period and sample point in half ticks. Each edge is then placed to
within 10 ns, which brings the latest boundary edge to 73.5 ns and the earliest mid-bit
edge to 76.5 ns: inside the mask with 1.5 ns to spare on each side. That margin is
small, and it is why the 10BASE-T receiver uses both-edge sampling by default.

**Long receive.** A RECV's limit normally counts in bytes, up to 256 bits. With `long` it
counts in units of 32 bytes, up to 1,024 bytes, enough for an Ethernet frame carrying a
ping or an ARP request. The tape holds 256 words, so a full-size 1,518-byte frame is cut
at the limit and reported as such rather than overwriting other data.

Each received word is handed over as soon as its 32nd bit arrives and written in the
owner's next commit cycle, while the following bits already go into a fresh word. With
the faster strobes a bit can arrive before that write, and the hand-over is what keeps it
from disturbing the finished word.

### 10BASE-T receive

`firmware/eth_rx.asm` captures 10BASE-T frames and reports them to the host with their FCS
status. The line reaches the chip through a transformer and a comparator biased so that an
idle line reads 1. The receive program leaves the jack's transmit pair free. The firmware
uses a 40 or 50 MHz clock and defaults to both-edge sampling. The line unit runs CRC-32
over the frame and its FCS, so a good frame leaves the fixed residue 0xC704DD7B. The host
gets a header word (FCS good, cause, bits received) followed by the received words.
The receiver rearms once those words have been pushed. At the minimum interpacket gap it
can miss enough of the next frame for that frame to fail its FCS check.

The simulator measures the margin with a transmitter 100 ppm off frequency. With both-edge
sampling, the test frames decode with each edge moved by up to 10 ns. With one sample a
tick, the test demonstrates up to 5 ns. The audit's frames fail at 13.5 ns. The RTL
co-simulation needs both samples. [Receiver tests](../sw/tests/test_eth_rx.py)

### SPI sniffing

`firmware/spi_sniff.asm` logs every frame a controller sends to a target on a shared SPI
bus, without driving anything. The firmware arms the receiver when chip select falls; the
line unit then takes one bit from MOSI per SCK edge of the mode's sampling polarity, at
the controller's own rate, up to one bit every 2 ticks (a 25 MHz SCK at 50 MHz). A frame
ends when SCK has been quiet for one and a half configured periods, and the firmware
pushes the bit count and the bytes to the host. Two limits come from the design: the
first SCK edge must come at least 16 ticks after chip select falls (the time to arm the
receiver, 320 ns at 50 MHz, inside most targets' own setup time), and the controller's
pauses inside a frame must be shorter than the quiet time.

## Reply timing, certified

`escert` proves the firmware free of admission faults for any input, and reports when
each reply leaves:

```
ctx 0: CHECKED, min_lead >= 1 (18 event sites, 2916 states)
  SEND pc 62: deadline = ge + 72, lead >= 12: on time; may be dropped if the line was busy unwaited
  SEND pc 79: deadline = ge + 72, lead >= 4: on time; may be dropped if the line was busy unwaited
  SEND pc 120: deadline = ge + 72, lead >= 4: on time; may be dropped if the line was busy unwaited
  GETL pc 25: waits within 258 ticks of the arm or its last timeout
  GETL pc 94: waits within 8 ticks of the arm or its last timeout
  GETL pc 126: waits within 40 ticks of the arm or its last timeout
  GETL pc 208: waits within 44 ticks of the arm or its last timeout
ctx 1: CHECKED, min_lead >= inf (0 event sites, 16 states)
```

- **The three replies** (data or NAK on endpoint 0, a report or NAK on endpoint 1, and
  the handshake after a SETUP or OUT) have their deadline exactly 72 ticks after `ge`,
  the end tick `GETL` returned, on every path. Each is admitted with at least 4 ticks
  to spare whenever the packet it answers ended after its `GETL` began waiting.
- **Every `GETL` that waits on a reception** begins waiting within 258 ticks of arming
  the receiver (or of its previous timeout). The shortest packet the firmware answers
  is a token: eight SYNC bits, 24 token bits and a receiver EOP of at least 670 ns.
  At 24 MHz that is about 528 ticks for a host at its +500 ppm limit. That leaves ample
  time for the waiting instruction to begin. A reply that misses its deadline is dropped
  and the host retries.

How it models the line unit: the zone also tracks the job's end tick, the tick the
receiver was armed and the end tick `GETL` returned. The unit is idle, armed (a
reception may be under way, its end an input), running a job the program started
(CONFIG ends at c + 9, or c + 17 with `ext`, CRC at c + nb, a packet after its deadline) or unknown. `GETL`
completes in the first slot after the job ends, one slot later after a reception, whose
last tape word is written after its end. The owner's tape accesses wait on the unit's
own. Tape words that no `STT` can write and no receive buffer covers are read as
constants, so the analysis knows which `LINE` operation runs. A paired context can
complete instructions two ticks apart and rechecks a waiting instruction every four
ticks. The simulator tests cover the exact admission boundary and the fault one tick
below it.

## Verification

| Suite | Tests | What |
| --- | ---: | --- |
| `sw/tests/test_line.py` | 175 | Every rule of §6.6 on the simulator: configuration timing and faults, waveforms against an independent USB model written from the USB 2.0 text, packets of 0 to 8 bytes, stuffing including after the CRC, fractional bit periods, reception at ±5% clock and with jitter, truncated SYNC, dribble bits, stuffing errors, keep-alives, resets, CAN frames through the CAN bus model, late `SEND`s dropped; and (3.4.1) the four-tick full-speed receive, with pin skew, one-tick crossovers and short EOPs, an EOP that must return to J, and the selection that needs exactly the full-speed configuration |
| `sw/tests/test_usb_hid.py` | 95 | The keyboard against a reactive USB host. Exact descriptors, minimum gaps, both host clock limits and stress clocks, EOP as short as 17 ticks, keep-alive, dribble and malformed packets, reset detection and recovery, requests and report sequences |
| `sw/tests/test_escert.py` | part of 547 | The certificate above, checked against measured leads; exact boundaries for CONFIG, CRC and reception waits; a CRC job of input-dependent length; the path after a dropped `SEND`; ownership (a `SEND` one tick before the first CONFIG completes, OFF, use before any CONFIG, no `tx_pins`); claimed pins and `tx_pins` taken from the configuration in force at each commit, so a context can switch between a transmit and a receive configuration (an `EMIT` on a pin the old one claims faults until the new one completes, as the simulator does); random programs on the line unit, with operands from the tape and from `MOVI`/`MOVHI` (wherever escert says CHECKED, the simulator never faults and measures no lead below the bound; every OWNER fault is flagged) |
| `sw/tests/test_usbip.py` | 5 | The USB/IP bridge, with the test playing the kernel's side, including an LED report (HID `SET_REPORT`) between key reports: it shares its request number with `SET_CONFIGURATION` but restarts no data toggle (the bridge restarted its own there until 3.4.1 and dropped the next report) |
| `sw/tests/test_line_ext.py`, `test_eth.py` | 6 + 10 | Symbol coding, 10BASE-T frame and FCS, SPI, WS2812, CRC-32 and RECV with cells. Ethernet length refusal, link pulses under host backpressure and the minimum interpacket gap |
| `sw/tests/test_eth_rx.py` | 14 | Clock offsets, jitter, preamble loss at the minimum MAC gap, a frame cut at the buffer limit, sampling configuration and the falling-edge control |
| `sw/tests/test_spi_sniff.py` | 6 | `spi_sniff.asm` logging every frame in all four SPI modes, bits two ticks apart, pauses inside a frame, and a quiet time past the bit timer still ending the frame |
| `formal/esc_line.sby` (`make formal-props`, `make formal-v2`) | T1–T9 | The unit against reference models written from §6.6 alone: every transmit boundary on its tick with exactly the levels §6.6 gives (T1, T2); a receive's start, samples and decoded bits (T3); what it then does with each bit, through destuffing, the sync hunt, the stored bits and tape writes, the CRC and the end (T4–T6); and the CONFIG and CRC jobs (T7–T9). k-induction, and bounded from reset to depth 40; these proofs found the three RTL bugs fixed in versions 3.3 and 3.4 ([verification](04-VERIFICATION.md#formal-proofs)) |
| `make line-test` (`test/line/`) | 20 runs (8 seeds, 12 profiled) | The line unit RTL against the simulator's model, every output on every cycle: configurations from USB-like, CAN-like, 10BASE-T, SPI-clock, pulse-code, full-speed USB (3.4.1) and random profiles, forced receive profiles for the cell decoder (with and without both-edge sampling) and the external clock, packets at offset clocks with jitter and glitches, noise, the unit's own pins read back, owner faults, stop and start, tape writes from elsewhere. On version 3.4.2 ([run](https://github.com/parthDOOM/escapement/actions/runs/51469330070)), 4.0 million edges with no difference, including 555 cell-decoder receives, 489 external-clock receives and 77 with both-edge sampling. |
| `sw/tests/test_firmware.py` | 13 | `can_rx` against a bus model: every frame type, 40 random frames back to back from nodes 0.5% slow or fast, bad CRCs, error flags, DLC over 8, three bits of intermission at 500 kbit/s and 1 Mbit/s from nodes 1.58% slow or fast, and the 12-tick floor |
| `make cosim` | 4 jobs more | The whole chip, RTL against simulator, tick for tick and the final state of every debug register: `usb_hid.asm` enumerating and sending key reports to the USB host model, `can_rx.asm` receiving standard, extended and remote frames back to back, 40 firmware-shaped line unit programs (receives, packets at end-tick deadlines, CRC jobs, GETL timeouts, owner LDT/STT in the unit's tape cycles, another context's traffic), and random programs with line unit instructions from any context; and (3.4.1) two directed full-speed USB transactions, a preloaded NAK to an IN token in all four slot phases and a SETUP/ACK exchange, each with the packets that must get no reply (`test_usb_full_speed_turnaround`, `test_usb_full_speed_setup_ack`) |

Planted bugs check that these tests can fail. While the line unit was first built, 18 bugs planted by
hand in the line unit model, 28 in the firmware and 9 in escert's line unit analysis were
all caught; that campaign was not kept as a script. The planted bugs that can be rerun are
the RTL mutants of `esc_line.v` in the mutation campaign (`make mutation`), and the timing
bugs `make fw-mutants` plants in the line unit programs (90 mutants in the 11 programs in
[version 3.4.2's run](https://github.com/parthDOOM/escapement/actions/runs/51469330048): 77 certified, 13 refuted with a
reproducer, none certified and then faulting). The tests and the
certificate found real problems that earlier tests had passed: the firmware missed a
token sent two bit times after the host's ACK on a transfer's last packet, could send a
report with a stale data toggle after a reset, and went back to wait without re-arming
the receiver after a corrupt DATA stage. The comparison with measured leads found that
escert assumed a reception's `GETL` woke as early as any other job's, and a directed test
found that it read a negative constant added to a deadline as a large positive one.

## On a real Linux kernel

`python -m escusbip` (as root) plugs the simulated keyboard into the running kernel.
`vhci_hcd`, the kernel's USB/IP host controller, takes one end of a socket pair through
its sysfs `attach` file and sends every URB over it; the bridge answers each one by
running the USB transactions, packet by packet, on the pins of the simulator running
`usb_hid.asm`, decoding the chip's line states, and returning what the firmware sent.
Nothing is stubbed: every descriptor and key report the kernel sees was produced by the
firmware through the line unit. Simulated time stands still while the kernel has
nothing outstanding. It runs in WSL2 too.

```
attached to vhci_hcd port 0 as a low-speed device
enumerated in 1.6 s as 1-1; input device /dev/input/event0
Bus 001 Device 002: ID 1209:0001 Generic pid.codes Test PID
typed 'The quick brown fox: 0123456789, jumps; over the lazy dog?!\n'; the kernel reported 'The quick brown fox: 0123456789, jumps; over the lazy dog?!\n'
usb 1-1: new low-speed USB device number 2 using vhci_hcd
input: Escapement as /devices/platform/vhci_hcd.0/usb1/1-1/1-1:1.0/0003:1209:0001.0001/input/input0
hid-generic 0003:1209:0001.0001: input,hidraw0: USB HID v1.11 Keyboard [Escapement] on usb-vhci_hcd.0-1/input0
PASS
```

The real kernel also found bugs in the bridge that its first stand-in for the kernel
had hidden: USB/IP returns no data for OUT transfers, and the bridge could stall when
keys arrived while it was idle. Both are fixed, and the test now reads replies exactly
as `vhci_hcd` does.

## On a real USB port

The same firmware runs on the FPGA build of the chip, clocked at 24 MHz by the bench's Pico
W, with its two data pins wired to a laptop's USB port through two 27 Ω resistors. Windows
enumerated it as a keyboard with the product string `Escapement`, and in six runs out of six
the chip typed exactly the line it was given, up to 151 characters, into a window on the
laptop. The 1.5 kΩ pull-up that announces a low-speed device hangs from a Pico pin, so the
keyboard appears only once the firmware is running. These runs were on version 3.1, rerun
on version 3.3 with the same result, unlogged, and again, logged, on version 3.4.1 on 22 December
and on version 3.4.2 on 23 December. At 48 MHz the line unit's four-tick receive let a
probe written for the bench type lines at full speed too, six of six on each of those two
([3.4.1](../fpga/results/2026-12-22-bench/RUNLOG.md), [3.4.2](../fpga/results/2026-12-23-bench/RUNLOG.md)). The circuit, the runs and the commands
are in [the bench README](../fpga/tangprimer25k/README.md#usb-keyboard-2026-11-22).
