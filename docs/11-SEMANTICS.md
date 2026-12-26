# Escapement machine semantics 4.0 (normative, draft)

The Python
instruction-set simulator (`sw/esciss`) and the RTL (`src/`) are two independent implementations of this document, which share only the encoding tables in `isa/isa.yaml`, and the
lockstep co-simulation checks that they agree. A third restatement of section 7, the
instruction checker `formal/esc_isa_check.v`, is written from this document alone and
proved against the RTL at every commit ([04-VERIFICATION](04-VERIFICATION.md)). [01-ARCHITECTURE](01-ARCHITECTURE.md)
explains the same machine informally and [02-ISA](02-ISA.md) is the instruction
reference.

**Compatibility.** Each version adds to the machine without changing what an older program
does: a program that does not use a version's additions behaves exactly as on the version
before, execution digest included.

| Version | Adds |
| --- | --- |
| 1.0 | The base machine: four contexts, events with deadlines, admission, the checker, telemetry. 1.0.1 adds the IRQ status and clear; 1.0.2 cancels the checker at a fault edge (§8) |
| 1.1 | The tape, a second 256 × 32 memory shared by loads, stores and a timestamped capture unit (§6.5, §7.6); the execution digest (§10.1); GETI waits for SAMPLEs in flight (§7.3) |
| 1.2 | Pin bank B: five split pins on the dedicated inputs and outputs, chosen per context (§5) |
| 1.3 | Streaming capture: the host reads and acknowledges records during a run, and no record is written over an unacknowledged one (§6.5, §10) |
| 1.4 | The line unit (§6.6): packets with NRZI, bit stuffing and a CRC, sent from and received into the tape; `SEND`, `LINE` and `GETL` (§7.7). A late `SEND` is dropped, not faulted |
| 1.6 | The line unit's extended configuration (`ext`): symbol coding of up to eight cells, a clock pattern, CRCs to 32 bits, a repeated prefix, a positive end of packet, streams to 8191 bits |
| 1.7 | Pair mode (§3); context stop, restart and program writes during a run (live reload, §9) |
| 2 | Program pages: a 1,024-word store of four pages, one selected per context (§3); proof tripwires (§10) |
| 3 | The half-tick input sample (§5); the line unit's receive strobes, both-edge decoding and long receive (§6.6); the bus timing monitor, `MON` and `GETM` (§6.7, §7.8) |
| 3.1 | Span (§3): a context whose partner is not enabled may also fetch from its partner's page, with a 9-bit PC and link, so its program has 512 words; `ctx_span` (§4) |
| 3.2 | Nothing new in the machine. GETM's Z flag is listed (§7.8; it was always set), and a few cases the text left open are stated as both implementations and the instruction proof have them: the PC after a fault and what a retry fetches (§3), ILLEGAL before PC_RANGE and WAIT (§7), Z after a shift by 0 (§7.1), HALT's outcome (§7.2) and an IRQ meeting the host's clear (§10) |
| 3.4 | Nothing new in the machine. A receive that ends before its last completed word is written writes that word first and then its part word, in order (§6.6 Finish). More cases the text left open are stated, as both implementations have them: no commit at a stop edge, a stop outside a run, start and stop together, and a pending LDT write at a context stop (§9); that only the listed state changes, and one rule for Z (§7); two faults at one edge (§8); LDT and STT as wait-class (§7.6); the receiver's status in ARM, its hunt and its SE0 wait (§6.6); GETM 2's tick (§6.7); the mailbox ports, `tape_busy`, and the digest from reset and in cycle 0 (§10, §10.1) |
| 3.4.1 | USB full-speed receive: `rxs = 3` with two cells, `diff`, `nrzi`, no `clk`, `P_int = 2`, `P_frac = 0` and `S = 2` receives with a four-tick bit timer that reads both pins a tick late, passes over a one-tick crossover, and ends a packet with VIOL unless SE0 returns to J (§6.6). Before 3.4.1 a RECV with that configuration ended at once with VIOL, and `rxs = 3` acted as 0, as it still does with one cell. A context stop at the edge where its line unit's CONFIG completes invalid wins over that fault, so nothing is recorded (§6.6, §9). Before 3.4.1 the RTL recorded the fault, unlike this text and the ISS. Also stated: a restart landing on a context stop's edge happens (§9). A transmit stopped by `abort` at line bit 512 or later reports count 511, as §6.6 says; before 3.4.1 the RTL reported k mod 512, unlike this text and the ISS. Also stated, as both implementations have it: GETM 1 reads the last record's `late`, `rule` and `interval` whether or not it is still valid, as GETM 2 reads its tick (§6.7), and a line unit job ended by OFF, a fault or a stop sets no cause or count, so its status stays as it was (§6.6), and, for the LATE_HEAD that §6.3 makes unreachable, which context is recorded and that a commit of the late context at that edge is a FAULT LATE_HEAD (§8). Corrected: a host write does not make `tape_busy` high (§10), which the text had included by naming every cycle §6.5 calls busy; the RTL never had it |
| 3.4.2 | A timer that has passed stays passed until `tmr` is written (§7.3 "The timer has passed"): before, `reached` turned false again 2^31 ticks later, so a WAITT, WAITP or GETL after a wait of 43 s at 50 MHz waited up to 43 s more, and an event for the old tick was admitted that far ahead. That holds for the end tick a GETL loads, and for a small ADDT or ADDTR to a timer long past. The end of the last EXPECT window is forgotten once it is long past (§6.2 step 6): before, an EXPECT 2^31 to 2^32 ticks after it faulted ADMIT/OVERLAP. A SEND waits while the entry of a SEND that an OFF cancelled is still queued (§6.2, §6.6), so a packet starts at its own deadline. A context restart releases the context's pins and resets, as a run start does, a line unit and a monitor it owns and a capture it armed (§6.5, §9) |
| 4.0 | The understudy (§9.1): context 1 or 3 repeats the program of context 0 or 2 one tick behind and takes its pins over, on the same edge, when that context stops or faults; the two may share the line unit; `ctx_under` (§4), select 28 (§10). Six general registers, r4 and r5 new: a register's bit 2 is a payload bit of its own (§7), 0 in every earlier word; selects 11 and 12 (§10) read them. A transmit on another device's clock, `txs` (§6.6). A configuration with `rxs = 3` and other settings than full-speed USB's is invalid; before, 3 then acted as 0. EXPECT and GETX are gone, with the expectation checker behind them, `last_expect_end`, the subcode OVERLAP, event kind 2, and select 10's counts and the former selects 11 and 12: opcodes 0x2B and 0x33 are ILLEGAL (D-94) |

Notation: all arithmetic on 32-bit values is modulo 2^32 unless stated. `zext` is
zero extension. `ahead(a, b)` means `1 <= (a - b) mod 2^32 < 2^31` ("a is strictly
after b within the half-range horizon"). `reached(t, d)` means `(t - d) mod 2^32 < 2^31`
("tick t is at or after d"). Both see half the 32-bit range, about 43 s at 50 MHz: a tick longer
past than that compares as ahead. For `tmr` a flag covers this (3.4.2, §7.3): "`tmr` has passed"
is that flag, or `reached(c, tmr)`.

---

## 1. Parameters

| Name | Value |
| --- | --- |
| Contexts | 4 (k = 0..3) |
| Instruction memory | 1,024 words × 32 bits in four pages of 256 (v2), single port, shared; a context fetches only from its own page, or (3.1) also from its partner's when it spans (§3) |
| Event FIFO depth | 4 entries per context |
| Protocol pins | 13: bank A, 8 bidirectional (`uio[7:0]`); bank B (v1.2), 5 split pins (out `uo_out[7:3]`, in `ui_in[7:3]`) |
| Pins per context | 8 logical pins, mapped onto the context's bank (§5) |
| Host mailboxes | 2 entries × 32 bits per context per direction |
| Tape (v1.1) | 256 words × 32 bits, single port, shared by all contexts, the capture unit, the line unit (v1.4) and the host |
| Capture staging (v1.1) | 2 records |
| Line unit (v1.4) | 1, half duplex, owned by one context per run |
| Bus timing monitor (v3) | 1, four rules of 16-bit intervals, owned by one context per run |
| Half-tick input sample (v3) | every protocol pin, also sampled at the falling clock edge (§5) |

## 2. Time

The machine is synchronous to `clk`. A **cycle** is the interval between two rising
edges. **Edge E_t** is the rising edge that ends cycle t. Registers change only at
edges; "X during cycle t" is the value of X after edge E_(t-1).

A **run** starts with a one-cycle `start` pulse. If `start` is high during cycle s,
then at edge E_s the machine initialises the run (§9). The cycle after E_s is run
cycle **0**. The **tick counter** `now` equals t during run cycle t and wraps modulo
2^32. All ticks in this document are run cycles.

## 3. Context scheduling (4-slot barrel, pair mode, span)

A context is in one of four states: `IDLE`, `RUNNING`, `HALTED`, `FAULTED`.

**Slots.** Run cycle t is in **slot** `t mod 4`. Context k is **paired** in a run when
`ctx_pair[k]` is set and its **partner** k ^ 2 is not enabled (`ctx_enable[k ^ 2] = 0`);
this is fixed at start (§9). Slot s **belongs to** context s, unless its partner s ^ 2
is paired, in which case it belongs to s ^ 2. So an unpaired context owns one slot in
four, a paired context owns two, two cycles apart (contexts 0 and 2 share slots 0 and 2,
contexts 1 and 3 slots 1 and 3), and a context that is enabled is never paired away
from its own slot. With `ctx_pair = 0` (every configuration before v1.7) slot s belongs
to context s.

**Fetch and commit.** A `RUNNING` context **fetches** in every run cycle t whose slot
it owns (except after an LDT, below). The instruction fetched in cycle t reaches its
**commit tick** t+3 and **commits at edge E_(t+3)** if the context is still `RUNNING`
during cycle t+3, its PC matches the fetch address and no start or stop takes
precedence at that edge (§9). Otherwise it is **discarded**: no commit, no record, no
effect. A context that is not `RUNNING`
during a fetch cycle of its slot does not fetch, and the slot is empty.

Unpaired, context k fetches PC in every cycle t with `t mod 4 == k`, commits only at
ticks c with `c mod 4 == (k + 3) mod 4`, and takes its fetch address directly from PC.

**Fetch address (pair mode).** A paired context fetching in cycle t has the instruction
i it fetched in cycle t-2 (if any) still in flight, with commit scheduled for
E_(t+1). If i's fetch address matches the context's PC during cycle t, the
fetch uses i's predicted **next PC** below. The prediction uses the flags,
loop counter and link register during cycle t, after i's predecessor committed:

| i | next PC |
| --- | --- |
| JMP, CALL | target |
| JZ, JNZ, JC, JNC | target if its condition holds on Z or C, else PC + 1 |
| DJNZ | target if `lc != 1`, else PC + 1 |
| RET | `lr` |
| HALT | PC |
| LDT | none: the context does not fetch in cycle t, and the slot is empty |
| any other instruction | PC + 1 |

Otherwise (nothing in flight, or i will be discarded) the fetch address is PC during
cycle t. The next PC is exact when i completes. When i's outcome is WAIT, PC stays at
i, so the fetch made in cycle t is discarded at its commit tick unless it was of i
itself (HALT); after a FAULT the context is no longer `RUNNING`. So a paired context
commits every 2 ticks while its instructions complete and 4 ticks after an LDT (whose
register load lands at the edge after its commit, §7.6), and retries a waiting
instruction every 4 ticks, as unpaired, but a waiting HALT every 2.

**Instruction memory interface.** In fetch cycle t the machine presents
`imem_addr` = `{ctx_page[k], the fetch address}`, k being the context that fetches in
cycle t (v2: the 8-bit PC selects a word in the context's page; branch targets,
`RET` and every encoding are unchanged). With every `ctx_page` 0, as after reset, this is
the v1.7 machine on page 0. For an SRAM read, the memory returns `imem_rdata = IMEM[imem_addr]` during cycle t+1
(synchronous read registered at E_t). When a context retries a waiting instruction,
the RTL may supply the same word from its hold register instead of reading SRAM.
That fetch still belongs to the context. The host's live writes use slots whose
owners are out of `RUNNING` (§9).

**Span (3.1).** Context k **spans** in a run when `ctx_span[k]` is set and its partner
k ^ 2 is not enabled (`ctx_enable[k ^ 2] = 0`); this is fixed at start (§9), as pairing
is, and the two are independent: a context may pair, span, both or neither. A spanning
context has a 9-bit PC and `lr`, and its program is 512 words: addresses 0 to 255 in its
own page and 256 to 511 in its partner's. Its fetch address `a` (9 bits) presents
`imem_addr` = `{a[8] ? ctx_page[k ^ 2] : ctx_page[k], a[7:0]}`. Everything that computes
a PC (PC + 1, branch targets, `lr`, the pair-mode fetch address above) is 9 bits wide for
a spanning context, so sequential flow runs from 255 on to 256. A context that does not
span has PC[8] = `lr[8]` = 0 always, and its fetch address is taken mod 256, so it
fetches only from its own page. With `ctx_span = 0` (every configuration before 3.1)
this is the 3.0 machine. The partner's page is the page the configuration already gives
the partner (`ctx_page[k ^ 2]`), which no one else fetches from while the partner is
off.

**What a commit sees.** Every decision and value used by the instruction committing
at tick c is taken from state **during cycle c**: registers, flags, `tmr`, `lc`,
`sh`, `ish`, FIFO contents, mailbox contents and the synchronised
input vector `sync`. Only the instruction word, and in pair mode its address, is decided
earlier. (Unpaired, context state can change between fetch and commit only through the
event engine and the host; paired, also through the commit of the instruction before.)

Each commit has one **outcome**:

- **COMPLETE**: effects are applied at E_c, and PC becomes the next PC.
- **WAIT** (wait-class only): no architectural effect except the telemetry counter
  in §7.4; PC is unchanged, so the same instruction is fetched again in cycle c+1, the
  context's next fetch cycle, and commits again at c+4 (paired: the fetch made in cycle
  c-1 is discarded at c+2, except after HALT, which it repeats, at c+2). What is retried
  is the word at that PC when it is fetched again, which a program write during the run
  (§9) may have changed.
- **FAULT**: no architectural effect of the instruction, so registers, flags, `lc`, `lr`,
  `sh`, `tmr` and the PC keep their values (the PC stays at the faulting instruction);
  fault handling (§8) at E_c.

## 4. Architectural state

Per context k: `r0..r5` (32 b; `r0..r3` before 4.0), `sh` (32 b), `lc` (16 b), `tmr` (32 b), `PC` (8 b;
9 b when the context spans, §3), `lr` (8 b; 9 b when spanning), flags `Z`, `C`, state, `ish` (32 b), event FIFO (4 entries),
telemetry, IRQ pending + code, mailboxes.

Global: `now`, pin registers `val[12:0]` and `oe[12:0]`, input synchronisers, the
first-fault register, run flag, the tape `T[0..255]` (not reset, not cleared by start;
written only by STT, the capture unit, the line unit's RECV (§6.6) and the host while
stopped), the capture unit
(§6.5), the line unit (§6.6), the bus timing monitor (§6.7, v3), the half-tick sample
registers `h2`, `h3` (§5, v3), the execution digest `dg` (§10.1), and configuration
(static during a run):
`ctx_enable[3:0]`, `entry_pc[k]`, `pin_owned[12:0]`, `pin_owner[p]` (2 b each),
`pin_od[7:0]`, `ctx_bank[3:0]` (v1.2), `ctx_pair[3:0]` (v1.7, §3), `ctx_page[k]` (2 b
each, v2, §3), `ctx_span[3:0]` (3.1, §3), `ctx_under[1:0]` (4.0, §9.1).

## 5. Pins

**Physical pins** p = 0..12:

| p | Bank | Output | Input |
| --- | --- | --- | --- |
| 0..7 | A | `uio_out[p]`, `uio_oe[p]` | `uio_in[p]` |
| 8..12 (v1.2) | B | `uo_out[p − 5]` | `ui_in[p − 5]` |

A bank B pin is split: its output and its input are different package pins, so it has
no output enable at the package and cannot be open-drain.

**Outputs during cycle t** come from the pin registers during cycle t:

- push-pull pin p < 8 (`pin_od[p]=0`): `uio_out[p] = val[p]`, `uio_oe[p] = oe[p]`
- open-drain pin p < 8 (`pin_od[p]=1`): `uio_out[p] = 0`, `uio_oe[p] = oe[p] & ~val[p]`
- bank B pin p: `uo_out[p − 5] = oe[p] ? val[p] : 1`; written `ob[i]` for p = 8 + i

So on an open-drain pin, `val=1` (or `oe=0`) releases the line and `val=0, oe=1` drives
low. No register state can drive an open-drain pin high. A released bank B output
(`oe=0`) is high, the level a bank A pin floats to on its pull-up, so active-low selects
and idle-high lines (SPI CS, UART TX) are idle from reset and after a fault or stop.

**Inputs.** Two flip-flop synchroniser: at every edge `s1 <= {ui_in[7:3], uio_in}`,
`s2 <= s1`. `psync` during cycle t is `s2` (13 bits), which equals the inputs during
cycle t-2. The synchronisers run continuously (they are not cleared by `start`) and
reset to 0.

**Half-tick sample (v3).** The same 13 inputs are also sampled at the falling clock edge
inside each cycle: `ph(t)` is `{ui_in[7:3], uio_in}` at the falling edge in cycle t. Two
more stages carry it into the clocked logic: at every edge E_t, `h2 <= ph(t)` and
`h3 <= h2`. `hsync` during cycle t is `h3`, which equals `ph(t-2)`: the inputs half a tick
before the value `psync` holds during the same cycle. The registers run continuously and
reset to 0. A source whose pins change only between a falling edge and the next rising
edge (as the test benches drive them) has `ph(t)` equal to the inputs during cycle t-1.
Only the line unit's cell decoder with `both` reads `hsync` (§6.6); every other input
feature uses `psync`.

**Logical pins (v1.2).** Every instruction names pins by an 8-bit logical vector: masks,
values and output enables of DRIVE and WAITP, the SAMPLE pin index and GETP.
Context k's logical pin j is physical pin `phys(k, j)`:

- `ctx_bank[k] = 0`: `phys(k, j) = j`.
- `ctx_bank[k] = 1`: `phys(k, j) = 8 + j` for j < 5; logical pins 5..7 have no
  physical pin.

Context k's view of the inputs, `sync` in the rest of this document when context k
evaluates it, is `sync[j] = psync[phys(k, j)]`, and 0 for a logical pin with no physical
pin. Context k **owns** logical pin j if `phys(k, j)` exists, `pin_owned[phys(k, j)]` and
`pin_owner[phys(k, j)] == k`. A DRIVE of context k changes, for each masked logical pin
j, the registers of physical pin `phys(k, j)`. A context sees only its own bank; contexts
in either bank may run at the same time.

Pin registers change only through DRIVE retirement (§6.3), the line unit (§6.6), fault
release (§8), `stop` and reset (§9). A pin claimed by the line unit (v1.4) is written
only by the line unit.

## 6. Event FIFO and event engine

### 6.1 Entries

| Kind | Fields |
| --- | --- |
| DRIVE (1) | deadline, mask, value, oe |
| SAMPLE (3) | deadline, pin (0..7), dir |
| LINE (0, v1.4) | deadline, command (30 bits; [29:24] is read only with `ext`, §6.6) |

Every queued entry takes its deadline from `tmr` during the commit cycle.

### 6.2 Admission (at the commit edge E_c of an EMIT, EMITR, EMITX, SAMPLE or SEND)

Let Q be the context's FIFO **after** the retirement that happens at E_c (§6.3), and
d the new entry's deadline. Check in this order:

1. If |Q| == 4, the outcome is **WAIT** (§7.4 counts it).
2. DRIVE with `mask == 0` → FAULT ADMIT/MASK.
3. DRIVE whose mask selects any logical pin j that context k does not own (§5), or a pin
   claimed by the line unit (§6.6) → FAULT ADMIT/OWNER. SEND (v1.4) by a context that is
   not the line unit's owner, or while the line unit is unconfigured or has no
   `tx_pins` → FAULT ADMIT/OWNER; SEND while the line unit is engaged, or while the entry of
   a cancelled SEND is still queued (§6.6, OFF) → **WAIT**.
4. Not `ahead(d, c)`, or `tmr` has passed (3.4.2, §7.3) → FAULT ADMIT/PAST. (d is `tmr`: it must be
   ≥ c+1 and < c + 2^31, and not a tick that an earlier commit found passed.)
   SEND (v1.4) instead **drops** the packet: COMPLETE with no entry, no other effect and
   Z = 0 (a reply is on time or not at all: [19-LINE-UNIT](19-LINE-UNIT.md)).
5. Q nonempty and not `ahead(d, tail(Q).deadline)` → FAULT ADMIT/ORDER.

Otherwise the entry is appended at E_c, and the outcome is COMPLETE.

### 6.3 Retirement (every edge E_t, every context)

If the FIFO head h during cycle t has `h.deadline == t`, it retires at E_t:

- **DRIVE**: for every logical pin j with `mask[j]=1`, with p = `phys(k, j)`:
  `val[p] <= value[j]`, `oe[p] <= oe[j]` (from the entry). Pins change in the cycle
  after the deadline: outputs show the new value **during cycle d+1**.
- **SAMPLE**: `ish <= shift_in(ish', sync_t[pin], dir)`, where `ish'` is `ish` after any
  GETI clear at the same edge (§7.3), `sync_t` is `sync` during cycle t, and
  `shift_in(x, b, 0) = (x >> 1) | (b << 31)` (LSB-first), `shift_in(x, b, 1) = (x << 1) | b`
  (MSB-first).
- **LINE** (v1.4): starts the line unit's transmission (§6.6) if it is in PEND.

If the head during cycle t has `reached(t, h.deadline)` and `h.deadline != t`, the
context faults with LATE_HEAD at E_t. Admission rules make this unreachable; it exists
as a checked invariant. At most one entry per context retires per edge. Retirement is
suppressed if the context faults at E_t (§8). Different contexts retire independently
at the same edge; DRIVE pins are disjoint by ownership.

### 6.4 (removed in 4.0)

The expectation checker, which EXPECT started (D-94). The sections after it keep their numbers.

### 6.5 Capture unit (v1.1, one, global)

State: `en` (generating), `snap`, `bank` (v1.2), `mask[7:0]`, `base[7:0]`, `lim[7:0]`,
`ring`, `stream` (v1.3), `ptr[7:0]`, `rptr[7:0]` (v1.3), `prev[7:0]`, flags `ovf`,
`full`, `wrapped`, `ovf_tick[31:0]`, and a staging FIFO of at most 2 records. The capture unit watches one bank: `csync` is
`psync[7:0]` when `bank = 0` and `{3'b0, psync[12:8]}` when `bank = 1`, and `sync_t` in
this section means `csync` during cycle t. A **record** is the word
`{levels[7:0], tick[23:0]}`: bits 31:24 are `csync` during the record's tick, bits 23:0
are that tick mod 2^24.

The **tape port is busy in cycle t** if a commit observed at E_t (`commit_valid`, §10)
has opcode LDT or STT, whatever its outcome, or (v1.3) the host writes the tape in
cycle t (`tape_host_we`, §10; the host writes only while stopped), or (v1.4) the line
unit makes it busy in cycle t (§6.6). Otherwise it is free.

The **successor** of `ptr` is `base` if `ptr + 1 == lim` (8-bit compare) and `ring` or
`stream` is set, and `ptr + 1` otherwise. **Stream mode** (v1.3): with `stream`, the
region is a ring shared with the host. `rptr` is the first word the host has not
acknowledged, and the words from `rptr` up to but not including `ptr`, around the
region, are records the host has not yet read. The drain is **held** in cycle t if
`stream` and the successor of `ptr` equals `rptr`: a held record stays staged, so a
record is never written over an unread one, and the region holds at most size − 1
unread records. If the host falls behind, the staging FIFO fills and the next record
sets `ovf` in step 2, so a loss is never silent and `ovf_tick` says when it began.
The host acknowledges records with `tape_ack` (§10): at every edge E_t with `tape_ack`
during cycle t, except a start edge, `rptr <= tape_ack_v`, while stopped too; a CAPT that
enables at E_t overrides it (step 3). The drain in cycle t uses `rptr` during cycle t. A
`rptr` outside the region never holds the drain.

At every edge E_t of a run, unless start or stop is at E_t, in this order:

1. **Drain.** If the staging FIFO during cycle t is nonempty, the port is free in
   cycle t and the drain is not held, its head is written, `T[ptr] <= head`, and
   removed. Then `ptr <= ptr + 1`; if the new value equals `lim` (8-bit compare): with
   `ring` or `stream`, `ptr <= base` and `wrapped <= 1`; with neither, `full <= 1`,
   `en <= 0`, and the rest of the staging FIFO is discarded. (So the region is
   `[base, lim)` modulo 256, and `base == lim` means all 256 words.)
2. **Generate.** If `en` during cycle t and step 1 did not set `full`, a record
   `{sync_t, t mod 2^24}` is generated when any of these holds: `snap`;
   `((sync_t ^ prev) & mask) != 0`; `t mod 2^24 == 0` (epoch marker). Then
   `prev <= sync_t` and `snap <= 0`. If the staging FIFO after step 1 already holds 2
   records, the record is dropped and `ovf <= 1`, `ovf_tick <= t`, `en <= 0` (records
   already staged are still written). Otherwise it is appended.
3. A **CAPT** completing at E_t suppresses step 2. With `v[31] = 1` it then sets every
   capture register as in §7.6, overriding step 1's `ptr`/flag updates (step 1's tape
   write still happens). With `v[31] = 0` it sets `en = snap = 0` after step 1.

The unit belongs to no context: any may use it, and a capture runs on after the context that armed it
halts, stops or faults, for the host to read. But when the context whose CAPT last armed it restarts
(3.4.2, §9), the unit is reset at that edge as at a start, so that its records do not go on into the
tape under the context's next program.

After stop, records still staged are drained (step 1) at the following edges at which
the port is free and the drain is not held. Start and reset:
`en = snap = ovf = full = wrapped = 0`, `ptr = rptr = 0`, `mask = base = lim = prev = 0`,
`ring = stream = bank = 0`, `ovf_tick = 0`, staging empty.

A decoder recovers absolute ticks from bits 23:0 alone: a record whose tick field is 0
marks the start of a new 2^24-tick epoch, and one is generated at every epoch boundary
while `en`.

### 6.6 Line unit (v1.4, one, global)

The line unit (LU) moves a packet between the tape and two or three pins and does the
line coding on the way: NRZI, bit stuffing, a CRC, and clock recovery on receive. It is
half duplex and runs one **job** at a time. Rationale and profiles:
[19-LINE-UNIT](19-LINE-UNIT.md).

**Owner.** At start the LU has no owner. The context whose `LINE` CONFIG first commits
(§7.7) becomes its owner until the run ends or that context restarts (3.4.2, §9; until 3.4.1, for
the rest of the run).

**Configuration** is three words W0, W1, W2, loaded from the tape by CONFIG:

| Field | Bits | Meaning |
| --- | --- | --- |
| `d` | W0[2:0] | data pin (a logical pin of the owner) |
| `n` | W0[5:3] | complement pin (with `diff`) |
| `r` | W0[8:6] | receive pin (without `diff`) |
| `diff` | W0[9] | differential pair: `d` carries the line level L, `n` carries ¬L, and both low is SE0 |
| `nrzi` | W0[10] | NRZI: a 0 bit toggles L, a 1 keeps it. Otherwise L is the bit |
| `lsb` | W0[11] | bit order of the stream and of byte fields (below) |
| `N` | W0[14:12] | stuffing run length; 0 = no stuffing |
| `any` | W0[15] | 0: after N consecutive 1s a 0 is inserted. 1: after N consecutive equal bits their complement is inserted |
| `eop` | W0[17:16] | with `diff`: SE0 bit times sent after a packet, followed by one bit of L = 1 |
| `idle_drive` | W0[18] | idle state of the claimed pins: L = 1 driven (`oe = 1`), or released (`oe = 0`) |
| `sync_skip` | W0[19] | receive: the decoded bits up to and including the first 1 are a sync pattern, not stored |
| `tx_pins` | W0[20] | claim `d`, and `n` with `diff`, for transmitting. 0: no pins are claimed (receive and CRC jobs only) |
| `prefix` | W0[31:24] | 8 bits sent before the header; 0 = none |
| `P_int` | W1[11:0] | bit period in whole ticks |
| `P_frac` | W1[19:12] | bit period fraction, in 1/256 tick |
| `S` | W1[31:20] | receive sample point, ticks after a bit boundary |
| `poly` | W2[15:0] | CRC polynomial, left-aligned (below) |
| `init_ones` | W2[16] | CRC start value: all ones over its width, else 0 |
| `inv` | W2[17] | a transmitted CRC is inverted |
| `hdr` | W2[18] | packets carry a header byte after the prefix |
| `fall` | W2[19] | receive resyncs only on transitions from L = 1 to L = 0; else on every transition |
| `abort` | W2[20] | transmit stops at the first monitor mismatch (below) |
| `idle_min` | W2[24:21] | receive: bit times of idle line required before a start |
| `ext` | W2[25] | (v1.6) the configuration has two more words, W3 and W4 |
| `cells` | W3[2:0] | symbol coding: each symbol lasts `cells` + 1 cells |
| `p0` | W3[10:3] | the cell levels of a line bit 0: cell c shows bit c |
| `p1` | W3[18:11] | the cell levels of a line bit 1 |
| `clk` | W3[19] | with `diff`, `n` carries the clock pattern instead of ¬L |
| `pc` | W3[27:20] | the clock pattern: `n` shows bit c in cell c |
| `cidle` | W3[28] | with `clk`, the level of `n` in the idle state |
| `poly_hi` | W4[15:0] | the CRC polynomial's high half (below) |
| `prep` | W4[18:16] | the prefix is sent `prep` + 1 times |
| `eopl` | W4[19] | the end-of-packet symbols drive L = 1 instead of SE0, and no J follows |
| `ilow` | W4[20] | the idle state is L = 0 instead of L = 1 |
| `rxs` | W4[22:21] | (v3) the receive strobe: 0 the bit timer, 1 the cell decoder, 2 an external clock on `n`, 3 full-speed USB's bit timer (below), which needs that protocol's settings |
| `rxpol` | W4[23] | (v3) with the cell decoder, a decoded bit is inverted; with an external clock, the strobe is a falling edge of `n` instead of a rising one |
| `both` | W4[24] | (v3) with the cell decoder, both-edge decoding: the line is also read from `hsync` (§5), and the decoder's timer, `P_int` and `S` count half ticks |
| `long` | W4[25] | (v3) RECV's limit counts in units of 256 bits instead of 8 |
| `txs` | W4[26] | (4.0) without `diff`, a transmit follows another device's clock on `n` (below); with `diff` it has no effect |

Bits not listed are ignored. Without `ext`, W3 and W4 are not read and the fields above
take their **legacy values**: one cell, `p0 = 0`, `p1 = 1`, `clk = 0`, `poly_hi` not used,
`prep = 0`, `eopl = 0`, `ilow = 0`, `rxs = 0`, `rxpol = 0`, `both = 0`, `long = 0`, `txs = 0`. A configuration is **invalid** if it has more than one
cell and `P_int < 2`; if it has one cell and `P_int < 8`, `S < 4` or `S ≥ P_int`; or if it has
`rxs = 3` without full speed's settings: two cells, `diff`, `nrzi`, `clk = 0`, `P_int = 2`, `P_frac = 0`
and `S = 2`.

**CRC.** The register `crc` has 32 bits. A polynomial G of width w ≤ 32 is left-aligned in
`poly32 = (G mod x^w) << (32 − w)`: with `ext`, `poly32 = poly_hi << 16 | poly`; without,
`poly32 = poly << 16`, so a 16-bit field holds G written left-aligned in 16 bits, `poly =
(G mod x^w) << (16 − w)` (CRC-5/USB 0x2800, CRC-16/USB 0x8005, CRC-15/CAN 0x8B32; CRC-32
as `poly_hi` 0x04C1, `poly` 0x1DB7). For `poly32 ≠ 0` the width is `w = 32 − ctz(poly32)`
and the width mask is `M = (−(poly32 & −poly32)) mod 2^32`; the start value is `M` if
`init_ones`, else 0. For `poly32 = 0` the start value is 0 and w = 0. A CRC bit b updates
`crc <= ((crc << 1) mod 2^32) XOR ((crc[31] XOR b) ? poly32 : 0)`. A transmitted CRC is w
bits; bit i (i = 0 first) is bit 31 − i of `inv ? ~crc : crc`. (Without `ext` the low 16
bits of `crc` stay 0, and its high half is the 16-bit register of version 1.4.)

**The stream.** A job's tape data is a bit stream from word a. Stream bit j is bit
`j mod 32` of `T[(a + ⌊j/32⌋) mod 256]` with `lsb`, and bit `31 − (j mod 32)` of it
without. A byte field (prefix, header) goes bit 0 first with `lsb`, bit 7 first without.

**Claimed pins.** A configuration with `tx_pins` claims the owner's logical pins `d`, and
`n` with `diff`. Only the LU writes a claimed pin: a DRIVE retiring at E_t leaves the pins
claimed during cycle t unchanged (its other pins change as usual), the LU's own pin
writes at E_t come after DRIVE retirement, and a DRIVE that masks a claimed pin faults
ADMIT/OWNER (§6.2).
**Driving L** sets `val[d] = L`, with `diff` also `val[n] = ¬L` (with `clk`, the clock
level of the cell instead), and `oe = 1` on the claimed pins. **SE0** sets
`val[d] = val[n] = 0`, `oe = 1`. The **idle state** is L = 1, or L = 0 with `ilow`, with
`oe = idle_drive` (with `clk`, `val[n] = cidle`).

**Bit timing.** Each timed boundary B carries an accumulator α. The interval starting at
B lasts `P_int + carry` ticks, where `carry = 1` if `α + P_frac ≥ 256`, else 0; the next
timed boundary is `B + P_int + carry`, with accumulator `(α + P_frac) mod 256`. A job's
first boundary has α = 0. Receive and a configuration of one cell use one interval per
bit, so transmitted bit k starts at `B_k = d + k·P_int + ⌊k·P_frac/256⌋`. With more than
one cell an interval is a cell, and a symbol (below) lasts `cells` + 1 of them.

**A transmit on another device's clock (4.0).** With `txs`, and without `diff`, `n` is an input, and a transmit's boundaries after its
first (E_d) do not follow the bit period. A cycle s > d in which the job is in TX has a clock edge if `sync[n]` is 1 in s and 0 in s - 1, or
with `rxpol` 0 in s and 1 in s - 1; E_(s+1) is then the next boundary. So a pin changes four ticks after the edge reaches the chip's pins
(two in the synchroniser), and while the clock stands still so does the packet: only OFF, a stop or a fault ends it early.
`abort` has no effect, since a boundary may come before `S`. Everything else of a transmit is as below, and the bit period must still be valid.

**Tape access.** The LU uses the tape port only in its owner's commit cycles: SEND and
RECV words in the cycles u with `u mod 4 == (owner + 3) mod 4`, whether or not the owner
commits in u, and CONFIG and CRC words in the cycles 4, 8, ... after the LINE that
started them (v1.7: a paired owner's LINE may commit in its partner's slot, and the job
keeps that slot). The port is busy (§6.5) in the commit cycle of every SEND and LINE,
whatever its outcome, and in every cycle with a **scheduled access** (one requested at an
earlier edge, listed below). For a pair with an understudy the unit's cycles are the understudy's (§9.1). A scheduled access in cycle u happens even if the job ends at E_u, and an LDT or
STT of the owner committing in u has outcome WAIT. A read in cycle u returns T during
cycle u, and the LU can use it from cycle u+1. A write in cycle u sets `T[a] <= v` at E_u.

**Modes.** IDLE; CFG (loading a configuration); PEND (a SEND is queued); TX; ARM (a
receiver waits for a start); RX (receiving, up to the last tape write); CRC. The LU is
**engaged** in CFG, PEND, TX, RX and CRC, and **busy** when engaged or in ARM. When a job
ends it records its **end tick** `e` (32 bits).

**Status** (GETL, dbg sel 21): [31] busy; [30:28] last job (1 RECV, 2 CRC, 3 CONFIG,
4 SEND); [27:25] cause; [24:16] count; [15:0] `crc[31:16]`. Causes: 0 OK; 1 VIOL, a receive
ended by a stuffing violation; 2 SE0, a receive that saw SE0 and no packet; 3 STUFF, a
stuffing violation inside a differential packet; 4 FULL, the receive limit was reached;
5 NOSYNC, a packet ended before its sync pattern did; 6 MISMATCH, a transmit stopped by
`abort`. A job sets the last-job field and clears cause and count when it starts, and
sets cause and count when it ends. `crc` is the live register. All fields are 0 at
start. The status shows the low 9 bits of the 14-bit count (a long receive stores up to
8,192) and the high 16 of the 32-bit `crc`; GETM 3 and 4 read them whole (§7.8).

#### CONFIG (from LINE, word a, committing at E_c)

Mode CFG, last job CONFIG. The LU reads `T[a]` in cycle c, `T[a+1]` in cycle c+4 and
`T[a+2]` in cycle c+8 (addresses mod 256), and completes at E_(c+9). If the new W2 has
`ext`, it also reads `T[a+3]` in cycle c+12 and `T[a+4]` in cycle c+16, and completes at
E_(c+17) instead:

1. If the new W0 has `tx_pins` and `d`, or with `diff` `n`, is not a logical pin the owner
   owns (§5), or `diff` and `d == n`, the owner faults ADMIT/OWNER at the completion edge,
   E_(c+9) or E_(c+17). Otherwise, if the configuration is invalid, it faults ADMIT/CONFIG
   there. A fault leaves the LU unconfigured (§8). A context stop of the owner at that edge
   (§9) wins over either fault: the LU ends as on the stop, and nothing is recorded (3.4.1).
2. Otherwise the new configuration takes effect. Pins claimed before and not claimed now
   are released (`oe <= 0`); the claimed pins are set to the idle state; `crc` = the new
   start value; cause OK, count 0; `e` = the completion edge (c + 9 or c + 17); mode IDLE.

#### SEND and transmission

On admission at E_c (§6.2, with d = `tmr` and `v = R[rs]`) the mode becomes PEND, a LINE
entry {d, v[29:0]} is appended, and if the packet has stream bits the LU reads stream word
0, `T[v[7:0]]`, in cycle c. The **stream length** is `nb = v[14:8]`, and with `ext`
`nb = v[29:24]·128 + v[14:8]` (up to 8191). At E_d the entry retires (§6.3) and the job
starts: mode TX, last job SEND, `crc` = start value. The packet is this bit sequence:

- the 8 prefix bits, `prep` + 1 times, if `prefix ≠ 0`; the 8 bits of the header
  `v[23:16]`, if `hdr`;
- `nb` stream bits from word `v[7:0]`, each also a CRC bit;
- the CRC (w bits), if `v[15]` and `poly32 ≠ 0`.

**Stuffing** covers the whole sequence. With N > 0 the LU tracks the run of the last
line bits: when, after a bit, the run has reached N, the next line bit is a **stuff bit**
(`any = 0`: a 0, which ends the run; `any = 1`: the complement of the run's bit, which
starts a run of 1) and the next packet bit waits. A stuff bit is inserted after the last
packet bit too when the run requires it. **NRZI**, if set, then turns each line bit into
L, starting from L = 1.

Line bit k (stuff bits counted) is driven at E_(B_k), so it shows during cycle B_k + 1.
With `diff` and `eop > 0`, end-of-packet symbols follow: `eop` symbols of SE0 and one of
L = 1, or with `eopl` `eop` symbols of L = 1 only. At the boundary after the last of these
the idle state is applied, the job ends (cause OK, count 0, `e` = that boundary) and the
mode is IDLE. A packet with no bits and no EOP applies the idle state at E_d.

**Symbols.** Each line bit and each end-of-packet symbol is a symbol of `cells` + 1 cells,
each cell one timed interval; the symbol's first cell starts at its boundary B_k. In cell
c a line bit L drives L' = bit c of `p1` (L = 1) or of `p0` (L = 0) on `d`, and with `diff`
¬L' on `n`, or with `clk` bit c of `pc`; an L = 1 symbol drives L = 1 in every cell (with
`clk`, `n` shows `pc`'s bit c), and an SE0 symbol drives SE0 in every cell. Each cell's
levels are applied at the edge that starts it. With the legacy values a symbol is one
cell and drives L, as in version 1.4. (802.3 Manchester, for example, is two cells with
`p0` = 0b01 and `p1` = 0b10; a WS2812 bit is four cells with `p0` = 0b0001 and `p1` =
0b0011.)

**Stream words.** Without `ext`: if stream bits from 32(m+1) remain, stream word m+1 is
read in the first owner commit cycle u > B, where E_B drives stream bit 32m + 31. (It is
usable from u + 1 ≤ B + 5, before the next boundary.) With `ext`: if stream bits from
32(m+1) remain, stream word m+1 is read into a second buffer in the first owner commit
cycle u > B, where E_B drives stream bit 32m + 15, and takes the first buffer's place at
the edge that drives stream bit 32m + 31. (A symbol lasts at least 4 ticks, so the word
arrives long before it is used.)

**Monitor.** With `abort`, without `diff` and with one cell, at tick `B_k + S` of each line
bit k of the packet (not the EOP bits), the LU compares `sync[r]` with the L it drives for
bit k.
At a mismatch the idle state is applied at `B_(k+1)` instead of the next bit, and the job
ends there with cause MISMATCH, count = min(k, 511) and `e = B_(k+1)`.

#### RECV and reception

RECV at E_c (`v = R[rs]`) with a configuration of more than one cell ends at once: last
job RECV, cause VIOL, count 0, `e = c`, mode IDLE, unless it has two cells and uses the
cell decoder (`rxs = 1`) or full-speed USB's bit timer (`rxs = 3`, below). For an accepted
receive: mode ARM, buffer word
a = `v[7:0]`, limit `L_max = 8·v[12:8]` stored bits, or with `long` (v3)
`L_max = 256·v[12:8]` (`v[12:8] = 0` counts as 32, so 256 bits, or with `long` 8,192
bits). During cycle t the **line level** `x_t` is `sync[d]` with `diff` and `sync[r]`
without, and `se0_t` holds if `diff` and `sync[d] = sync[n] = 0`. The line is **idle** at
t if `x_t = 1` and not `se0_t`. (`sync` here is the owner's view, §5.) The receive as a
job starts at t0 (below): until then the status keeps the previous job's fields, with
busy set.

**Full-speed USB's bit timer (`rxs = 3`).** A bit is four ticks, sent as two cells of two. The receive
period is four ticks, in the idle test too; transmit keeps the configured cell period. It reads both pins from the previous tick
for the idle test, resynchronization and samples. If that pair is SE0 or SE1 and differs
from both the pair before it and the current pair, the receiver uses the pair before it
instead, which rejects a one-tick crossover. The two pairs of history are initially the
pins at the RECV commit. Once the receiver waits for the end of SE0, it tests the current
pins.

**Start.** In ARM, the receiver starts at the first tick t0 > c with `x_t0 = 0` for which
the line was idle in each of the K cycles before t0, all of them after c, where
K = max(1, `idle_min` times the receive period). The receive period is `P_int` outside
the four-tick mode. With `rxs = 2` (v3) it starts at t0 = c + 1, since a
clocked bus has no start bit. It takes effect at E_t0, unless a LINE or SEND of the owner
completes at E_t0 (the commit wins and the receiver is cancelled). Then: mode RX, last
job RECV, t0 is a boundary with α = 0, the NRZI reference is L = 1, the stuffing run is
empty, count = 0, `crc` = start value, and the receiver is in **hunt** if `sync_skip`,
else in **data**.

With `rxs` 0 or 3, the receiver finds its sample points from the bit timer, as follows.
With `rxs` 1 or 2 it uses the strobes of the next paragraphs instead, and steps 1 to 5
below apply to each strobe.

**Boundaries** (bit timer). A tick t > t0 is a boundary if `x_t ≠ x_(t−1)` and (not
`fall` or `x_t = 0`) (a resync, α = 0), or else if it is the next timed boundary after
the previous boundary (four ticks later in the four-tick mode). The receiver
**samples** at tick B + S after each boundary B,
unless another boundary comes first.

**Strobes (v3).** The receiver keeps a timer `el`, which is S at t0 with `rxs = 1` and 1
at t0 with `rxs = 2`. At each edge E_t, t > t0, with `x' = x_(t−1)`:

- **Cell decoder** (`rxs = 1`). Without `both`, an edge is `x_t ≠ x'`, and it is a strobe
  if `el + 1 ≥ S`; the level after it is `x_t`. With `both`, the line is also read half a
  tick earlier, `xh_t` (bit `d` or `r` of the owner's view of `hsync`): an **early edge**
  is `xh_t ≠ x'` and a **late edge** is `x_t ≠ xh_t`. If there is an early edge, it is a
  strobe if `el + 1 ≥ S`, with level `xh_t`; if there is only a late edge, it is a strobe
  if `el + 2 ≥ S`, with level `x_t`. So after each accepted mid-bit edge, edges are ignored until S (half) ticks
  have passed, which skips the edges at bit boundaries, and the next edge is the next
  mid-bit edge.
- **External clock** (`rxs = 2`). A strobe is a rising edge of the owner's logical pin `n`
  between cycles t−1 and t (`sync[n]` 0 then 1), or with `rxpol` a falling one. The level
  is `x_t`. `both` has no effect.

At a strobe, `el` becomes 1 for an early edge and 0 otherwise, and the receiver samples
with the level of the strobe. Without a strobe, `el` grows by 2 with `both` and by 1
otherwise, but only while it is below 4,093, so it stops at 4,093, or at 4,094 when `both`
steps it from 4,092, and a start value S above 4,093 stays as it is. (The strobe tests above
compare the full sum: `el` + 1 or + 2 never wraps.) A packet in which at least one bit has
been decoded **ends by silence** at an edge with no strobe at which `el ≥ P_int +
⌊P_int/2⌋` (one and a half bit times) or `el ≥ 4,093`, `el` taken before that edge's update:
the end of packet below, at tick t.

**A sample** at tick t does, in order (once storing has stopped, only step 1):

1. With `se0_t`: end of packet (below).
2. Decode b: with `rxs = 1`, b is the level after the mid-bit edge, XOR `rxpol` (802.3
   Manchester: a rising mid-bit edge is a 1); otherwise, with `nrzi`, b = 1 if `x_t`
   equals the reference and 0 otherwise, and the reference becomes `x_t`; without, b is
   the level.
3. Destuff: if the run has reached N, b must be the stuff bit (0, or the complement of
   the run's bit). If it is, it is dropped and the run continues as in transmission. If
   not, there is a **stuffing violation**: with `diff`, cause STUFF is noted and storing
   stops; without `diff`, the job ends with cause VIOL and `e = t`. Any other bit extends
   or restarts the run.
4. In hunt: a 1 ends the sync pattern and the receiver enters data; with `rxs = 1`, a 1
   that follows a 1 decoded in step 2, a dropped stuff bit included (two 1s in a row, the
   802.3 start-of-frame delimiter). The
   bit is not stored.
5. In data: b becomes stream bit `count` of the LU's buffer word; if `hdr` is off or
   count ≥ 8, b is also a CRC bit; count = count + 1. When count reaches a multiple of 32,
   the completed word is handed over at E_t and written to `T[a + count/32 − 1]` in the
   first owner commit cycle after t, and the buffer starts the next word empty at E_t, so
   a bit that arrives before that write cannot change the word. When count reaches `L_max`: with
   `diff`, cause FULL is noted and storing stops; without `diff`, the job ends with cause
   FULL and `e = t`.

**End of packet** (`diff`, or silence with `rxs` 1 or 2). An end by silence at tick s ends
the job at once, with e = s and the cause below. After the SE0 sample at tick s, the receiver waits for
the first tick t1 > s at which `se0_t1` does not hold, or for tick s + 255, whichever
comes first, and `e` is that tick; during the wait the receiver takes no sample and does
not test for silence. The cause is SE0 if the receiver was in hunt and had
decoded no bit (count = min(e − t0, 255)); NOSYNC if it was in hunt after decoding bits
(count 0); otherwise the cause noted in step 3 or 5, with count = stored bits.
If neither step noted a cause, the cause is VIOL in the four-tick mode when the line
at e is anything other than `sync[d] = 1`, `sync[n] = 0`. The cause is OK otherwise.

**Finish.** The receive writes what it still holds after e, in order, each in its own owner
commit cycle, and the mode becomes IDLE at the edge of the last of these writes; the job
has ended at E_e all the same (cause, count and `e` are set there). First, a full buffer
word still waiting for its write (step 5), which happens only when the receive ends within
three ticks of that word's last bit (v3.4), is written to its address in the first owner
commit cycle u > e. Then, if count is not a multiple of 32 and the cause is not SE0 or
NOSYNC, the part word (bits not stored are 0) is written to `T[a + ⌊(count − 1)/32⌋]`
in the first owner commit cycle after that write (4 cycles later, so the next tape word),
or after e if no full word was waiting. With neither write the mode becomes IDLE at E_e.

#### CRC (from LINE, word a, nb bits, committing at E_c)

Mode CRC, last job CRC, `crc` = start value. The LU reads stream word m in cycle c + 32m,
and stream bit j is a CRC bit at E_(c+1+j), for j < nb. The job ends at E_(c+nb): cause
OK, count = nb, `e = c + nb`, mode IDLE. (With nb = 0 it ends at E_c and reads nothing.)
With the **wire** flag (`v[16]`), at that same edge `crc` becomes the CRC in transmission
order in its high half: bit 16 + i, for i < min(w, 16), is bit 31 − i of `inv ? ~crc : crc`,
the i-th CRC bit a SEND would put on the line, and every other bit is 0, so the status
field shows the first 16 CRC bits from its bit 0. (An LSB-first protocol can then place
the CRC in a field directly, as a USB token's CRC-5.)

#### OFF, faults, stop and HALT

LINE OFF at E_c ends any job and any armed receiver at once (an access scheduled in cycle c
happens; none after it), releases the claimed pins (`oe <= 0`) and unclaims them, and leaves the
LU unconfigured in mode IDLE; the owner stays. A job ended this way sets no cause or count: the
status keeps the last job, cause, count and `crc` it had, so a receive ended by OFF shows cause
OK and the bits it had stored (3.4.1 states this; both implementations had it). OFF does not
touch the event FIFO. If it ends a job in PEND, that SEND is **cancelled** but its LINE entry
stays queued until its deadline. The entry does not say which packet it was for, so a SEND waits
while it is there (§6.2 step 3); it retires with no effect, since the LU is not in PEND. (Until
3.4.1 a SEND did not wait, and the old entry started the new packet at the old deadline.) There
is at most one such entry: OFF at the edge E_d at which it retires leaves none, and a fault, a
stop or a restart of the owner flushes the FIFO. When the owner faults (§8) the LU does the same
at that edge. Start and stop reset the LU (§9). The owner's HALT waits while the LU is engaged
and cancels an armed receiver when it completes (§7.2).

### 6.7 Bus timing monitor (v3, one, global)

The monitor checks the timing of edges on any of the 13 physical pins, whoever drives
them, against up to four rules. Rationale and examples: [22-BUS-MONITOR](22-BUS-MONITOR.md).

**Owner.** At start the monitor has no owner. The context whose MON first commits (§7.8)
becomes its owner until the run ends or that context restarts. Only the owner's MON writes
rules, and only the owner's GETM reads the monitor. The rules keep running after the owner
halts or faults; a start, or a restart of the owner (§9), resets the monitor.

**Rules.** Rule k (k = 0..3) has: `en`; a from-pin `fp` and from-edge `fe`; a to-pin `tp`
and to-edge `te`; `MIN` and `MAX` (16 bits each); and its running state, `armed` and a
16-bit interval counter `cnt`. Pins are physical pin numbers p = 0..12 (§5); 13 to 15 name
no pin, and never have an edge. An edge kind is 1 rise, 2 fall, 3 either, 0 none. The
monitor also counts violations per rule, `nv[k]` (8 bits, saturating at 255), and keeps
one **record**: `valid`, `rule`, `late`, `tick` (32 bits) and `interval` (16 bits).

**Edges.** The monitor keeps `prev`, the value of `psync` (§5) in the previous cycle. At
E_t a pin p has a rise if `psync[p] = 1` and `prev[p] = 0` during cycle t, and a fall if
the reverse. Rule k sees a **from-edge** if `en` and pin `fp` has an edge of kind `fe`, and
a **to-edge** likewise with `tp` and `te`. Because every pin passes through the same
synchroniser, the interval between two edges is the interval between them at the pins, to
within the one tick on which each edge is seen.

**Evaluation** at every edge E_t of a run, except the stop edge (§9), with all of rule k's
values as during cycle t:

1. **Early**: `armed`, a to-edge, `MIN ≠ 0` and `cnt < MIN`.
   **Late**: `armed`, no to-edge, `MAX ≠ 0` and `cnt = MAX`.
   Either is a **violation** of rule k; `nv[k]` grows by 1 unless it is 255.
2. **State**: on a from-edge, `armed = 1` and `cnt = 1`; otherwise, if `armed` and there is
   a to-edge or a late violation, `armed = 0`; otherwise, if `armed`, `cnt` grows by 1 and
   stops at 65,535.
3. **Record**: if the record is not `valid` and any rule has a violation, the record takes
   the lowest-numbered such rule: `valid = 1`, `rule`, `late` (1 for a late violation),
   `tick = now` during cycle t, and `interval` = that rule's `cnt` during cycle t.

So `cnt` is the number of ticks since the from-edge, a good interval is MIN to MAX ticks,
and MIN = 0 or MAX = 0 turns that check off. After a to-edge or a late violation, a rule
waits for its next from-edge. `prev` follows `psync` at every edge, stop edges included.

**MON at E_c** (`a = R[rd]`, `b = R[rs]` during cycle c), applied after the evaluation
above:

| Field | Bits | Meaning |
| --- | --- | --- |
| `en` | a[31] | the rule is enabled |
| `rule` | a[30:29] | which rule is written |
| `fp`, `fe` | a[28:25], a[24:23] | from-pin and from-edge |
| `tp`, `te` | a[22:19], a[18:17] | to-pin and to-edge |
| `keep` | a[16] | 1: write no rule (a clear alone) |
| `MIN` | a[15:0] | |
| `clear` | b[31] | clear every `nv` and the record |
| `MAX` | b[15:0] | |

Unless `keep`, rule `a[30:29]` takes the new fields, with `armed = 0` and `cnt = 0`. With
`clear`, every `nv` is 0 and the record is not `valid` after E_c, including a violation
counted or recorded at E_c. Other bits are ignored.

**Reads** (GETM, §7.8), during cycle c: `sel` 0, the four counts, `nv[k]` in bits
[8k+7:8k]; 1, the record `{[31] valid, [30] late, [17:16] rule, [15:0] interval}`; 2, the
record's `tick`. The record's `late`, `rule`, `interval` and `tick` are those of the last
record taken since reset (0 if none), valid now or not: start and `clear` change only
`valid` (3.4.1 states this for the first three; both implementations had it).

**Start** (§9), or a restart of the owner: every rule has `en = 0`, `armed = 0`, `cnt = 0`,
every `nv` is 0, the record is not `valid`, there is no owner, and `prev` is `psync` during the
start cycle.

## 7. Instructions

Formats and opcodes are in `isa/isa.yaml`. Unlisted opcodes and nonzero reserved bits
→ FAULT ILLEGAL. A register field is two bits and, since 4.0, a third apart from them, its
number's bit 2: rd and ra `[23:22]` and 19, rs and rb `[21:20]` and 18, EMITR's rs `[15:14]` and 13.
The numbers 6 and 7 name no register → FAULT ILLEGAL. Format B's `target` is 9 bits, `[8:0]` (3.1); its bit 8 is reserved
(→ FAULT ILLEGAL) unless the context spans (§3), so every earlier encoding keeps its
meaning. On COMPLETE the next PC is PC+1 unless stated. **PC_RANGE**: an instruction at
the context's last address (PC = 255, or 511 when it spans) whose outcome would be
COMPLETE with a sequential next PC (or a CALL there) faults PC_RANGE instead, with no
effects. An illegal word faults ILLEGAL wherever it is, even at the last address, and
even for a wait-class opcode that would otherwise WAIT.

`R[x]` is register x. Flags are unchanged unless listed, and an instruction changes only
the state its row and its section name, and the PC. Where Z is listed, `Z = (result == 0)`,
the result being the value written to R[rd], or for CMP and CMPI the discarded difference,
unless the row gives another rule (TSTI, WAITP, GETL, SEND, RXREADY, TXREADY).

### 7.1 Data

| Instr | Effect | Flags |
| --- | --- | --- |
| MOV rd, rs | R[rd] = R[rs] | Z |
| MOVI rd, imm16 | R[rd] = zext(imm) | Z |
| MOVHI rd, imm16 | R[rd] = imm<<16 \| R[rd][15:0] | Z |
| ADD rd, rs | R[rd] = R[rd] + R[rs] | Z, C = carry out of bit 31 |
| ADDI rd, imm16 | R[rd] = R[rd] + zext(imm) | Z, C = carry |
| SUB rd, rs | R[rd] = R[rd] − R[rs] | Z, C = borrow (R[rd] < R[rs], unsigned) |
| CMP rd, rs | (R[rd] − R[rs]) discarded | Z, C = borrow |
| CMPI rd, imm16 | (R[rd] − zext(imm)) discarded | Z, C = borrow |
| AND / OR / XOR rd, rs | bitwise | Z |
| TSTI rd, imm16 | Z = (R[rd] & zext(imm)) == 0 | Z |
| SHL rd, n | n=0: no change, C=0; else C = R[rd][32−n], R[rd] <<= n | Z, C |
| SHR rd, n | n=0: no change, C=0; else C = R[rd][n−1], R[rd] >>= n (logical) | Z, C |
| LDSH rs | sh = R[rs] | — |
| STSH rd | R[rd] = sh | — |

Z is set from the written or compared result (§7). For TSTI it is as listed. A shift by
n = 0 writes R[rd] unchanged, so Z is set from that value.

### 7.2 Control

| Instr | Effect |
| --- | --- |
| NOP | none |
| JMP t | PC = t |
| JZ / JNZ / JC / JNC t | PC = t if the condition holds, else PC+1 |
| LDLC imm16 | lc = imm |
| DJNZ t | lc = lc − 1 (16-bit wrap); PC = t if the new lc ≠ 0, else PC+1 |
| CALL t | lr = PC+1, PC = t (PC_RANGE at the last address, above) |
| RET | PC = lr |
| IRQ code | irq_pending = 1, irq_code = code (sticky; cleared by the host) |
| HALT (wait) | if the FIFO after retirement at E_c is empty and (v1.4) the context does not own an engaged line unit during cycle c: the outcome is COMPLETE, state = HALTED at E_c, PC unchanged, pins retained, and an armed receiver of its line unit is cancelled; else WAIT |

### 7.3 Time and input

| Instr | Effect | Flags |
| --- | --- | --- |
| RDTIME rd | R[rd] = c (the commit tick) | — |
| SETT rs | tmr = R[rs] | — |
| ADDT imm24 | tmr = tmr + zext(imm) | — |
| ADDTR rs | tmr = tmr + R[rs] | — |
| WAITT (wait) | COMPLETE if `tmr` has passed, else WAIT | — |
| GETP rd | R[rd] = zext(sync_c) | Z |
| WAITP mask, value (wait) | if `(sync_c & mask) == value`: COMPLETE, Z = 1; else if `tmr` has passed: COMPLETE, Z = 0; else WAIT | Z |
| GETI rd (wait, v1.1) | if the FIFO **during cycle c** holds any SAMPLE entry (including one retiring at E_c): WAIT. Else R[rd] = ish (during cycle c) and ish is cleared at E_c | Z |

A wait-class instruction is retried every 4 ticks, paired or not, and a paired HALT every
2 (§3, WAIT), so its completion is quantised to a 4-tick grid. Exact-tick I/O uses events.

**The timer has passed** (3.4.2). Each context has a flag `tpast`, 0 at start and at the context's
restart. During cycle c, `tmr` *has passed* if `tpast` is 1 or `reached(c, tmr)`. `tpast` changes at
E_c of every commit of the context, whatever the instruction and its outcome (each retry of a WAIT is
one). If the instruction does not write `tmr`, it becomes whether `tmr` has passed during c. If it does:

- a GETL that completes with Z = 1 sets `tpast` to 1, since the end tick `e` it loads is in the past;
- an ADDT, or an ADDTR with R[rs] < 2^30, sets it to 1 if `tmr` has passed during c and
  `(c − tmr) mod 2^32 > 2^30`, since the new tick has then passed too, and to 0 otherwise;
- a SETT, and an ADDTR with a larger R[rs], sets it to 0.

So once a commit has found the tick reached, it stays reached however long the program then waits,
for its host in a POP for one. A context that does not commit for 2^31 ticks cannot happen: a waiting
one retries every 4. `tpast` is not in the digest, the post-commit record or a debug select. The rule for ADDT sees 32 bits: a timer that
passed 2^32 ticks ago or more, 86 s at 50 MHz, can look as if it had just passed, and then a step to
a tick that seems ahead is taken as one. A `SETT` with an old register value starts afresh, and there
the 2^31 horizon applies as before
([14-FIRMWARE-GUIDE](14-FIRMWARE-GUIDE.md)).

### 7.4 Events

| Instr | Entry |
| --- | --- |
| EMIT mask, value, oe | DRIVE {tmr, mask, value, oe} |
| EMITR mask, rs, oe | DRIVE {tmr, mask, R[rs][7:0], oe} |
| EMITX mask, dir, oe | b = dir ? sh[31] : sh[0]; DRIVE {tmr, mask, b ? mask : 0, oe}; on COMPLETE also sh = dir ? sh<<1 : sh>>1 and C = b |
| SAMPLE pin, dir | SAMPLE {tmr, pin, dir} |
| SEND rs (v1.4) | LINE {tmr, R[rs][29:0]}: a packet (§6.6; [29:24] only with `ext`); on COMPLETE, Z = 1 if admitted, 0 if dropped (§6.2 step 4) |

Outcome per §6.2. A dropped SEND changes no telemetry. On a WAIT caused by a full FIFO, `wait_full` (16 b, saturating)
increments at E_c; that is the only effect of a WAIT. On COMPLETE, telemetry updates:
`lead = (d − c) mod 2^32`, `min_lead = min(min_lead, min(lead, 0xFFFF))`,
`max_occupancy = max(max_occupancy, |Q| + 1)`.

### 7.5 Host mailboxes

| Instr | Effect | Flags |
| --- | --- | --- |
| POP rd (wait) | if RX mailbox nonempty during cycle c: R[rd] = head, removed at E_c; else WAIT | — |
| PUSH rs (wait) | if TX mailbox not full during cycle c: append R[rs] at E_c; else WAIT | — |
| RXREADY | Z = (RX mailbox empty) | Z |
| TXREADY | Z = (TX mailbox full) | Z |

The host side of the mailboxes is defined in [12-HOST-PROTOCOL](12-HOST-PROTOCOL.md).
Same-edge host access never changes what the commit at that edge observed.

### 7.6 Tape and capture (v1.1)

`a = (R[rb][7:0] + imm8) mod 256`. T is the tape during cycle c.

| Instr | Effect | Flags |
| --- | --- | --- |
| LDT ra, rb, imm8 | R[ra] = T[a] | — |
| STT ra, rb, imm8 | T[a] <= R[ra] at E_c | — |
| CAPT rs | configure the capture unit from `v = R[rs]` (below): [31] enable, [26] stream (v1.3), [25] bank (v1.2), [24] ring, [23:16] watched pins, [15:8] limit, [7:0] base | — |
| GETC rd | R[rd] = capture status during cycle c: [31] en, [30] ovf, [29] full, [28] wrapped, [9:8] staged count, [7:0] ptr; other bits 0 | Z |

LDT and STT WAIT only in a line unit access cycle of their own context (v1.4, §6.6), so
since v1.4 they are wait-class too (§3) and are retried on the same 4-tick grid.
**Implementation note (LDT):** the memory is read at E_c and
R[ra] is physically written at E_(c+1). No instruction can observe the difference (the
context's next commit is at c+4 or later); a host debug read during cycle c+1 may see the
old value. The observation record of the LDT commit shows the loaded value.

**CAPT** at E_c with `v = R[rs]`: if `v[31]` (enable): `en = 1`, `snap = 1`,
`mask = v[23:16]`, `lim = v[15:8]`, `base = v[7:0]`, `ring = v[24]`, `bank = v[25]`
(v1.2; the capture unit watches a bank directly, whatever bank the configuring context
uses, and needs no pin ownership), `stream = v[26]` and `rptr = base` (v1.3),
`ptr = base`, `ovf = full = wrapped = 0`, `ovf_tick = 0`, staging emptied (so the first record,
generated at E_(c+1), is a snapshot). If `v[31] = 0`: `en = 0` and `snap = 0` (no record
is generated at E_c); the other capture registers keep their values after §6.5 step 1,
and staged records still drain.

### 7.7 Line unit (v1.4)

`v = R[rs]`. SEND is in §7.4 and §6.2. "Owner" is the line unit's owner (§6.6).

| Instr | Effect | Flags |
| --- | --- | --- |
| LINE rs (wait) | op = `v[31:28]`: 0 OFF, 1 RECV (word `v[7:0]`, limit `v[12:8]` bytes, or with `long` units of 32 bytes), 2 CRC (word `v[7:0]`, `v[15:8]` bits, `v[16]` wire), 3 CONFIG (block at word `v[7:0]`); other bits ignored; §6.6 | — |
| GETL rd (wait) | if the line unit is not busy during cycle c: R[rd] = status, Z = 1, `tmr = e`. Else if `tmr` has passed (§7.3): R[rd] = status, Z = 0. Else WAIT | Z |

LINE checks, in order: op 4..15 → FAULT ILLEGAL. CONFIG when another context is the
owner, any other op by a context that is not the owner, and RECV or CRC while the line
unit is unconfigured → FAULT ADMIT/OWNER. Then, except for OFF, if the line unit is
engaged during cycle c: WAIT. Otherwise COMPLETE: an armed receiver is cancelled and the
operation starts at E_c (a CONFIG with no owner makes this context the owner). GETL by a
context that is not the owner → FAULT ADMIT/OWNER. The status GETL returns is the status
during cycle c.

### 7.8 Bus timing monitor (v3)

"Owner" is the monitor's owner (§6.7).

| Instr | Effect | Flags |
| --- | --- | --- |
| MON rd, rs | writes a rule, or clears, from R[rd] and R[rs] at E_c (§6.7) | — |
| GETM rd, sel | R[rd] = the value below for `sel` = imm[15:0], during cycle c | Z |

MON by a context that is not the owner, when the monitor has one → FAULT ADMIT/OWNER.
Otherwise COMPLETE, and if the monitor has no owner this context becomes its owner at E_c.

GETM `sel`: 0, 1 and 2 read the monitor (§6.7) if this context is the monitor's owner, and
0 otherwise (also while the monitor has no owner); 3 reads the line unit's whole count
(14 bits, §6.6) and 4 its `crc` register (32 bits) if this context is the line unit's
owner, and 0 otherwise; every other value reads 0. A context that owns neither unit
therefore always reads 0.

## 8. Faults

A FAULT outcome at E_c (ILLEGAL, PC_RANGE, ADMIT) or a LATE_HEAD at E_t makes the
context `FAULTED` at that edge, with these effects:

- The context's FIFO is flushed. No entry of this context retires at that edge, even
  one due then.
- For each physical pin p owned by the context (`pin_owned[p] && pin_owner[p] == k`):
  `oe[p] <= 0` (released). `val` is unchanged.
- If the first-fault register is empty, it records {cause, subcode (ADMIT only, else
  0), ctx, PC of the faulting instruction (for LATE_HEAD and for a CONFIG completing at
  E_t: PC during cycle t), tick}. At most one commit faults at an edge, but a CONFIG of
  another context may complete with a fault at the same edge (§6.6): the record then
  names the lower-numbered of the two. A LATE_HEAD (unreachable, §6.3) is recorded only
  if neither faults there, and then for the lowest-numbered late context. A commit of a
  context with a late head at that edge has no effect: unless it faults itself, it is a
  FAULT LATE_HEAD, recorded as that commit's fault (3.4.1 states this).
- (v1.4) If the context owns the line unit, the line unit ends its job and any armed
  receiver, unclaims its pins (released above, as the context's own) and becomes
  unconfigured (§6.6).
- (v3) If the context owns the bus timing monitor, it stays the owner and the rules keep
  running (§6.7).

Other contexts are unaffected. ADMIT subcodes: MASK 1, OWNER 2, PAST 3, ORDER 4,
CONFIG 6 (v1.4, an invalid line unit configuration, §6.6).

## 9. Reset, start and stop

**Reset** (`rst_n` low, asynchronous assertion): run flag 0, all contexts IDLE, all
FIFOs empty, `val = oe = 0`, synchronisers 0, first-fault empty, IRQs
clear, mailboxes empty, `now = 0`.

**Start** at E_s:
- run = 1 and `now` = 0 in the next cycle.
- Each context k: state = RUNNING if `ctx_enable[k]` else IDLE; paired (v1.7, §3) if
  `ctx_pair[k]` and not `ctx_enable[k ^ 2]`, and spanning (3.1, §3) if `ctx_span[k]` and
  not `ctx_enable[k ^ 2]`, both for the whole run. No instruction is in flight.
- r0–r3 = sh = tmr = 0, `tpast` = 0, lc = 0, lr = 0, Z = C = 0, PC = entry_pc[k], ish = 0. Entry
  PCs are 8 bits, so a spanning context starts in its own page (PC[8] = 0).
- FIFO empty.
- min_lead = 0xFFFF, max_occupancy = 0, wait_full = 0, IRQ clear.
- `val = oe = 0`, first-fault cleared, mailboxes emptied.
- Capture as in §6.5; no pending LDT write; `dg = 0xFFFFFFFF` (§10.1). The tape keeps
  its contents.
- Line unit (v1.4): no owner, unconfigured (W0 = W1 = W2 = 0), no claimed pins, mode
  IDLE, buffer 0, `crc = 0`, status 0, `e = 0`; it makes no access at the start edge.
- Bus timing monitor (v3): as in §6.7, rules off, counts and record cleared, no owner.

**Stop** at E_t (one-cycle `stop` pulse during cycle t):
- All RUNNING contexts become HALTED and all FIFOs are flushed; nothing due at E_t
  retires.
- `oe = 0` on every pin.
- run = 0 and `now` stops.

Instructions in flight are discarded, the one whose commit tick is t included: no context
commits at a stop edge, as none does at a start edge. A pending LDT register write (§7.6)
still happens. `dg` stops changing; capture generation stops (`en = 0`) and staged records
drain. The line unit (v1.4) ends its job as on OFF (§6.6); no access is made at E_t. The
bus timing monitor (v3) does not evaluate at E_t and keeps its rules, counts and record.

A stop pulse outside a run changes nothing, except that no staged capture record drains
at its edge: none drains at any edge with a start or stop pulse. If start and stop are both high in a
cycle, the start wins: the run starts and the stop is ignored. (The host never sends
both at once: each is a command frame of its own.)

**Context stop** (v1.7) at E_t (`ctx_stop[k]` during cycle t, host CTX_STOP during a run):
- Context k: RUNNING becomes HALTED; its FIFO is flushed and nothing of k due at E_t
  retires; a commit of k at E_t is
  discarded (no record, no effect). Its instructions in flight are discarded.
- `oe[p] <= 0` for each pin p owned by k; `val` unchanged.
- If k owns the line unit, the line unit ends its job as on a fault of its owner (§8).
- A pending LDT register write of k (§7.6) still happens, and folds into the digest at
  E_t (§10.1).
- No first-fault record, no IRQ, even when k's line unit CONFIG completes invalid at E_t
  (§6.6, 3.4.1). Other contexts are unaffected.

**Context restart** (v1.7; `ctx_start[k]`, host CTX_START during a run, k enabled and not
RUNNING): pending until the edge E_t with (t + 1) mod 4 = first(k), where first(k) = k, or
min(k, k ^ 2) if k is paired, so that cycle t + 1 is k's first slot of the frame
4m .. 4m + 3 (4m = t + 1 - first(k)). At E_t context k is reset as at a run start (above,
the per-context items: registers, PC = entry_pc[k], FIFO, statistics, IRQ,
mailboxes), RUNNING, with `tmr = 4m` (the frame's first tick) instead of 0, `tpast` 0. At the same edge
`oe[p] <= 0` for each pin p owned by k; a line unit (§6.6) and a bus timing monitor (§6.7) owned by k
are reset as at a run start, with no owner after it; and so is the capture unit if k's CAPT last
armed it (§6.5). So a program leaves its successor nothing but the tape, whether it halted by itself
or the host stopped it. (Until 3.4.1, with no context stop before the restart, its pins stayed driven
and its line unit configuration kept its claim; with or without one, its monitor rules and its capture
ran on, and the line unit stayed its context's, so that no other could take it.) A context stop
or run stop before that edge cancels the pending restart; a context stop at that edge is
ignored and the restart happens. A `ctx_start[k]` for k not enabled, or in a cycle where k
is RUNNING, is ignored (the host refuses both, but decides a cycle before its strobe). At
E_t nothing of k commits (k is not RUNNING), so k sees from E_t on exactly what a run
started at that frame shows it, and its first fetch is at t + 1 ([12-HOST-PROTOCOL](12-HOST-PROTOCOL.md),
Live reload).

A program word written during a run (host WRITE_IMEM, v1.7) is written in a cycle whose
fetch slot belongs to a context that is not RUNNING, and fetches after that cycle read it.
(3.1: a spanning context fetches from two pages; a word written into either is read by
its next fetch of that address.)

### 9.1 Understudy (4.0)

For p = 0, 1 let k = 2p and u = 2p + 1. **Pair p has an understudy** in a run when `ctx_under[p]`,
`ctx_enable[k]` and `ctx_enable[u]` are all set, and both or neither of k and u take their partner's slots
(§3; else u would not commit in the cycle after k); this is fixed at start. k is then the pair's **lead** and
u its **understudy**. With `ctx_under = 0` (every configuration before 4.0) this section changes nothing.
In the rest of it, pair p has an understudy.

**One tick behind.** Wherever §6 and §7 use the tick of an edge (c or t) or `sync` for context u, they mean
the tick before (t - 1) and `psync` during the cycle before. So u's admission, leads, retirements, waits
and RDTIME in cycle t are what k's were in cycle t - 1. u's slots (§3) are already one
cycle after k's. The records of §10 and the first-fault register keep the real tick.

**Pins.** The pair owns every pin owned by k or u, and both contexts own (§5) all of them. For those pins the
machine keeps two more pairs of registers, `kval`, `koe` and `uval`, `uoe`. Everything that writes k's
pins (a DRIVE, the line unit, a fault, a stop, a restart) writes `kval` and `koe`, and what writes u's writes `uval` and
`uoe`. The pin registers of §5 follow the **driver** (below), at every edge E_t of a run:

- driver k after E_t: `val <= kval`, `oe <= koe`, their values during cycle t;
- driver u after E_t: `val` and `oe` take the values `uval` and `uoe` have after E_t.

So a pin of the pair moves one tick later than §6.3 gives, whichever context drives. While u repeats k, both
rules give the same values.

**Driver.** `live[c]` is 1 from the start or a restart of c until c faults or a context stop stops it; a HALT leaves
it 1. The driver is k at start, and after an edge E_t at which k restarts while a restart of u stays pending: the
two then run in step, as after a start. A swap (below) changes it too. At every other edge E_t, if the driver is not live after E_t and the other context is, the
other becomes the driver. So CTX_STOP of the driver is also the command that switches.

**Swap.** `ctx_swap[p]` during cycle t of a run (host CTX_SWAP), with a number n from 0 to 15, asks for the pair's other
context to drive, while both go on running. It counts if both are live during cycle t and neither stops, faults or restarts at E_t; it
replaces a swap that is pending, and with `cancel` it only takes that back. The ticks are divided into windows of T = 2^(n + 4), each ending with a
tick t for which t + 1 is a multiple of T. An instruction is **calm** if it acts on nothing outside its context: NOP, RET, MOV to CALL
(opcodes 0x08 to 0x1F), RDTIME, SETT, ADDT, ADDTR, WAITT, GETP, RXREADY and TXREADY. If a swap is pending during a whole window, and at none of
the window's edges a commit of k or u has outcome COMPLETE but of a calm instruction, the swap is done: at the first edge after the window the driver changes (then the rule above applies, if a
context ends there). So a swap comes at most 2T ticks after the pair last completed an instruction that is not calm; a program that asks for work in a loop, of its
mailbox or its pins, is quiet, and one that acts in every window never lets a swap happen. A stop, a fault or a restart of k or u cancels a pending swap, and so does a run stop.

**Restart of both.** While a restart of k is pending (§9), one of u waits: it happens at the first edge that suits
u after k's. So one CTX_START of both starts them in the same frame, in step.

**Tape.** An STT of the context that is not the driver after its commit edge writes nothing, and is otherwise as in §7.6.
So while the two are in step the tape gets every store, whichever of them stops or faults and at whichever edge: k drives
until it ends, and u makes each store of k's a tick after it. Two contexts that are not in step (one was reloaded alone)
make a store at different ticks. A swap changes the driver when both have finished what the last event asked of them: with T longer than any wait
inside a transfer, everything a transfer stores, a word read, changed and written back included, is one context's. When the
driver ends instead, a store on either side of that edge may be written twice or not at all.

**Host ports.** The host addresses the pair as context k. A mailbox push or pop, or an IRQ clear, of k takes effect
on k at its edge E_t and on u at E_(t+1) (the pushed word is held on the port in
the two cycles after the strobe's, and k has no strobe of the same kind in that cycle: each is a command frame of its own). A push or a pop is ignored if
the port shows full or empty, and by a context whose own mailbox is. `mbx_rx_full[k]`, `mbx_tx_data` and `mbx_tx_empty[k]` and `irq_pending[k]` are the driver's. For u the ports read
full, empty and not pending, and a push, a pop or a clear does nothing but the next rule.

**Difference flag.** `differ[p]` is set at E_t if both contexts are live after E_t and, on some pin of the pair, `koe`
during cycle t differs from `uoe` after E_t, or both are 1 and `kval` differs from `uval`. A start clears it, and so does
`irq_clear[u]`, which loses to a set at the same edge.

**Line unit.** The pair owns the line unit (§6.6) together: a CONFIG of either makes it the owner, `owner` names k, and to
every rule of §6 and §7 both are its owner. The unit then works on u's tick:

- *Requests.* What k asks of the unit at its edge E_t (a SEND it admits, a LINE that completes, the retirement of a LINE entry, a HALT) reaches the unit at
  E_(t+1), the edge at which u asks the same. Of the two the unit takes the request of the context that drives after
  E_(t+1); k's is dropped if neither context goes on after that edge. So the unit does the same thing at the same edge whichever of the two
  ends, and when. A request of k's was admitted on the unit as it was during cycle t; if an armed RECV begins to receive at E_t, the
  request ends that reception at E_(t+1), its first tick, before it has stored anything.
- *Views.* During cycle t, k sees the unit as it is during cycle t, and u as it was during cycle t - 1: its mode, status, count and CRC
  register, its configuration and the pins it claims. Where the unit uses a tick (the end tick e) or `csync`, it uses u's.
- *Tape.* The unit's cycles are u's commit cycles: SEND and RECV words in the cycles t with `t mod 4 == k mod 4`, CONFIG and CRC words
  in the cycles 4, 8, ... after the edge that started them. An access is booked in the cycle before it, a commit cycle of k's, and the tape port is
  busy (§6.5) in a booked cycle even if the job has ended by then, and in the cycle after a request of k's. An LDT or STT of k has outcome WAIT if the
  unit has booked the next cycle, and one of u's if this cycle is booked or a request of k's, while k drives, uses it.
  A stop clears a booking.
- *Pins.* What the unit writes to a pin it writes to `kval`, `koe`, `uval` and `uoe` and to the pin register at the same edge, whichever context
  drives. A DRIVE of u's on a pin that the unit claims, or claimed a cycle before, changes nothing. When one of the two contexts ends and the other goes on, the pins the unit claims are
  not released and the unit goes on; when neither goes on, the unit ends its job as on OFF, and is unconfigured, as when a lone owner ends.
- *A refused CONFIG* (§6.6) faults at that edge both contexts, but one that has already ended or that the host stops there; neither commits at it. The first-fault record
  names k, or u if k is not among them.
- *A restart* of one of the two while the other goes on leaves the unit as it is: the pair still owns it, and what the restarted context asks counts once it drives.
  When neither goes on, a restart frees the unit, as a lone owner's does.

`differ[p]` is also set at E_t when both contexts are live after E_t and what u asks of the unit at E_t is not what k asked at E_(t-1): another request, another
operand, or none.

**Other units.** The capture unit and the bus timing monitor have no rule here: k and u are two
contexts to them. The host gives an understudy only to a program that uses neither ([12-HOST-PROTOCOL](12-HOST-PROTOCOL.md)).

**What follows.** If k and u start or restart in one frame with the same program, entry point and configuration, neither uses the capture unit or the
monitor, and no other context uses the line unit if they do,
then until one of them stops or faults the state of u during cycle t + 1 is the state of k during cycle t, both ask the same of the line unit, `differ[p]` stays clear, and the
pins are the same at every edge whichever context drives, and whenever it changes.

## 10. Observation interface (verification only)

Both models produce the same records. A commit at tick c produces:

```
{t: c, ctx, pc, insn, outcome: C|W|F,
 post: {r0, r1, r2, r3, r4, r5, sh, lc, tmr, z, c, pc}}   # state of ctx after E_c
```

Every run cycle t produces `{t, uio_out, uio_oe, ob}` (`ob` = `uo_out[7:3]`, v1.2). The
end of a run produces final
per-context state (state, registers, ish, telemetry, IRQ) and the
first-fault register.

**RTL ports** (core module `esc_core`): `dbg_commit_valid`, `dbg_commit_ctx[1:0]`,
`dbg_commit_pc[8:0]` (3.1; `[7:0]` before), `dbg_commit_insn[31:0]` and `dbg_commit_outcome[1:0]` (0 C, 1 W,
2 F) describe a commit at E_c and are valid **during cycle c+1**. During that same cycle,
`dbg_post_*` show the committed context's registers (post-commit): `dbg_post_r0..r5`,
`dbg_post_sh`, `dbg_post_lc[15:0]`, `dbg_post_tmr`, `dbg_post_z`, `dbg_post_c`,
`dbg_post_pc[8:0]` (3.1). A combinational read port `dbg_sel_ctx[1:0]`, `dbg_sel[4:0]` →
`dbg_rdata[31:0]` exposes the state (selects 0–8, 11 and 12 as described below the map). The ISS writes the same fields as JSON lines.

`dbg_sel` map (fields not listed read 0; 14 and 15 ignore `dbg_sel_ctx`):

| sel | Content |
| --- | --- |
| 0–3 | r0–r3 |
| 4 | sh |
| 5 | lc in [15:0] |
| 6 | tmr |
| 7 | [25] lr[8], [24] PC[8] (3.1, 0 unless the context spans), [23:16] lr[7:0], [15:8] PC[7:0], [3:2] state (0 IDLE, 1 RUNNING, 2 HALTED, 3 FAULTED), [1] Z, [0] C |
| 8 | ish |
| 9 | [31:16] min_lead, [15:0] wait_full |
| 10 | [10:8] max_occupancy, [6:4] FIFO count |
| 11, 12 | r4, r5 (4.0) |
| 13 | [8] irq_pending, [7:0] irq_code |
| 14 | first-fault: [31] valid, [27:24] cause, [23:20] subcode, [17:16] ctx, [8:0] PC ([8] since 3.1) |
| 15 | first-fault tick |
| 16 | execution digest `dg` (v1.1) |
| 17 | capture status, as GETC |
| 18 | capture config: [26] stream (v1.3), [25] bank, [24] ring, [23:16] mask, [15:8] lim, [7:0] base |
| 19 | capture `ovf_tick` |
| 20 | capture `rptr` in [7:0] (v1.3) |
| 21 | line unit status, as GETL (v1.4) |
| 22–24 | 0 (the configuration words are tape words the firmware wrote) |
| 25 | line unit end tick `e` (v1.4) |
| 26 | line unit: [31] owned, [29:28] owner, [26:24] mode (0 IDLE, 1 CFG, 2 PEND, 3 TX, 4 ARM, 5 RX, 6 CRC), [20] configured (v1.4) |
| 27 | v2: the proof tripwires in [11:0]: bit i is set if invariant i was ever seen broken since reset (the table in [04-VERIFICATION](04-VERIFICATION.md), "Proof tripwires"); the proofs say every bit stays 0, and this model returns 0 |
| 28 | understudies (4.0, §9.1): for pair p at [4p+3:4p]: `differ`, `live[u]`, `live[k]`, driver (1: u), and at [8+p] a swap that is pending; 0 for a pair without one |
| 29–31 | 0 |

`dbg_sel` is 5 bits wide since v1.1 (16–28 ignore `dbg_sel_ctx`; 22–24 and 29–31 read 0).

Selects 0–8 (v1.4), 11 and 12 show the context's registers as they were in its most recent commit
cycle (`now mod 4 = s - 1` for each slot s it owns, §3) during a run, at most four
cycles before the read (two when paired), and as they were one cycle before the read
while stopped. All other selects show the current state. (v1.7: a context that owns no
slot in a run, one that is off while its partner is paired, has no commit cycle in that
run; reading them during the run returns the value read last, which may
belong to another select or context. Read them while stopped; its registers keep their
start values, §9.)

### 10.1 Execution digest (v1.1)

A 32-bit signature of the run, so a host can check a run of the chip, the netlist, the RTL
or the ISS against the others with one read. At an edge E_t of a run (not a start or stop edge) the digest
is updated **if the edge is active**: a commit is observed at E_t, an LDT completed at
E_(t-1), or the outputs (`uio_out`, `uio_oe`, `ob`) during t differ from the outputs
during t−1 (outputs during cycle 0 are compared with released outputs: `uio_out` =
`uio_oe` = 0, `ob` = 0x1F). Otherwise `dg` is unchanged. So
once every context has stopped (HALT/FAULT) with its FIFO empty, `dg` is final: it does
not depend on when the host's STOP arrives.

```
dg  <= ((dg << 1) mod 2^32) XOR (dg[31] ? 0x04C11DB7 : 0) XOR x_t
x_t  = ((uio_oe_t << 24) | (uio_out_t << 16) | ((ob_t XOR 0x1F) << 8)) XOR cw_t XOR wv_t
       (outputs during t, §5; a released bank B folds as 0)
cw_t = a commit observed at E_t ? (outcome << 14) | (ctx << 12) | pc : 0
       (outcome 0 COMPLETE, 1 WAIT, 2 FAULT, as dbg_commit_*; pc is 9 bits since
       3.1, and a program that does not span has pc[8] = 0, so its digest is unchanged)
wv_t = XOR of every value written to r0-r5 at E_t: the rd result of a COMPLETE
       MOV, MOVI, MOVHI, ADD, ADDI, SUB, AND, OR, XOR, SHL, SHR (n = 0: the unchanged
       value), STSH, RDTIME, GETP, GETI, POP, GETC, GETL (v1.4) or GETM (v3)
       committing at E_t, and the loaded value of an LDT that completed at E_(t-1)
```

The list in `wv_t` is every instruction that writes `R[rd]`; writes to `sh`, `lc`, `lr`
and `tmr` are not folded (CMP, CMPI and TSTI write no register). GETM's result has been
folded since v3, by the chip, the RTL and the ISS; earlier versions of this text left it out
of the list.

`dg = 0xFFFFFFFF` at reset and at start; it does not change while stopped. A run that never drives
bank B (`ob` stays 0x1F) produces the same digest as on 1.1.0.

**Core ports** (besides the debug ports; the v1.1 tape port is the last item):
- Clock and control: `clk`, `rst_n`, `start`, `stop`; `ctx_stop[3:0]` and `ctx_start[3:0]` (v1.7, §9), `ctx_swap[1:0]` and `swap_v[4:0]` = {cancel, n} (4.0, §9.1),
  one bit per context.
- Configuration: `ctx_enable[3:0]`, `entry_pcs[31:0]` (ctx k at [8k+7:8k]),
  `pin_owned[12:0]`, `pin_owner[25:0]` (pin p at [2p+1:2p]), `pin_od[7:0]`,
  `ctx_bank[3:0]` (v1.2), `ctx_pair[3:0]` (v1.7), `ctx_page[7:0]` (v2, ctx k at [2k+1:2k]),
  `ctx_span[3:0]` (3.1), `ctx_under[1:0]` (4.0).
- Instruction memory: `imem_addr[9:0]` out (v2; `[7:0]` before), `imem_rdata[31:0]` in. `imem_re`
  out: this slot's fetch will be used, else the memory may stay idle. `imem_free` out: the cycle's
  slot owner is not RUNNING, so the host may write a program word in it; `imem_wr`, `imem_wpage[1:0]`
  in: it does, into that page.
- Pins: `uio_in[7:0]`, `uio_out[7:0]`, `uio_oe[7:0]`; bank B (v1.2) `ib_in[4:0]`
  (`ui_in[7:3]`) and `ob_out[4:0]` (`uo_out[7:3]`); `pin_h[12:0]` in (v3): {`ib_in`, `uio_in`} sampled at
  the falling edge (§5).
- Status: `running`, `ctx_state[7:0]` (2 bits per context, encoded as in sel 7),
  `irq_pending[3:0]` (per-context IRQ pending), `fault_valid` (first-fault register
  valid).
- IRQ clear (v1.0.1): `irq_clear[3:0]` input. At an edge where `irq_clear[k]` is high,
  context k's `irq_pending` is cleared, unless an IRQ instruction of context k completes
  at that same edge; the set wins, and that instruction's code is recorded. (An IRQ that
  faults there sets nothing, so the clear applies.) The clear leaves `irq_code` as it
  is.
- Mailboxes (host side), per context k (packed buses, ctx k at its slice):
  `mbx_rx_push[3:0]`, `mbx_rx_data[127:0]`, `mbx_rx_full[3:0]`, `mbx_tx_pop[3:0]`,
  `mbx_tx_data[127:0]` (TX head), `mbx_tx_empty[3:0]`. A push or pop on a host port
  takes effect at the edge where it is asserted, is ignored when the mailbox is full
  (push) or empty (pop) during that cycle, whatever a POP or PUSH committing at the same
  edge does, and is never visible to a commit at that same edge.

- Tape (v1.1): `tape_addr[7:0]`, `tape_we`, `tape_re`, `tape_wdata[31:0]` out,
  `tape_rdata[31:0]` in (same timing contract as `imem_rdata`), `tape_busy` out. v1.3:
  `tape_busy` is high exactly in the cycles §6.5 calls busy, other than a host write, and
  in the cycles in which the capture unit drains: a commit observed at that cycle's edge
  is an LDT or STT (whatever its outcome), or (v1.4) a SEND or LINE (whatever its
  outcome), or the line unit has an access scheduled in that cycle (§6.6; also at a start
  or stop edge, where none is made, so a host access may wait one cycle more than it
  needs), or the capture unit drains. The top gives the host the port in every other cycle, during a run too. A
  host access in cycle t changes `tape_rdata` only from cycle t+1 on, and the core
  reads `tape_rdata` only in the cycle right after its own LDT, so a host access never
  changes a value the core sees. `tape_host_we` in: the host
  writes the tape in this cycle (only while stopped); a drain waits for it.
  `tape_ack`, `tape_ack_v[7:0]` in (v1.3): the host acknowledges capture records up to
  `tape_ack_v` (§6.5 step 1). `dbg_sel` is 5 bits.

All configuration inputs must be stable from the `start` edge until the run ends.

## 11. Worked timing example

Context 0 runs `ADDT 10` at PC 0 and `EMIT 0x01,0x01,0x01` at PC 1, with pin 0 owned
by ctx 0, push-pull, from start:

- Fetch PC 0 in cycle 0 → commit at E_3: tmr = 10.
- Fetch PC 1 in cycle 4 → commit at E_7: d = 10, ahead(10, 7) holds, so it is admitted.
- At E_10 the DRIVE retires: `val[0] = oe[0] = 1`.
- `uio_out[0] = uio_oe[0] = 1` during cycle 11 onward.
- `min_lead = 3`.
- An external loopback (`uio_in[0]` = output) makes `sync[0] = 1` during cycle 13.

The same program with `ctx_pair[0]` set (`.pair 0`; context 2 is off, so context 0 is
paired and owns slots 0 and 2):

- Fetch PC 0 in cycle 0 → commit at E_3: tmr = 10.
- Cycle 2 is context 0's too. ADDT, fetched from PC 0 = PC during cycle 2, is in flight
  and completes, so the fetch address is its next PC, 1. Commit at E_5: d = 10,
  ahead(10, 5) holds, so it is admitted.
- The DRIVE retires at E_10 as before: `uio_out[0] = uio_oe[0] = 1` during cycle 11
  onward.
- `min_lead = 5`: the EMIT committed 2 ticks earlier.
- With HALT at PC 2: fetched in cycle 4, it commits at E_7 with outcome WAIT (the FIFO still holds the
  DRIVE), at E_9 the same, and completes at E_11, once the DRIVE has retired at E_10.
