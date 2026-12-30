"""Escapement instruction-set simulator: a cycle-by-cycle model of docs/11-SEMANTICS.md.

Besides the contexts, the model has the tape and capture unit (§6.5, §7.6), the execution
digest (§10.1), and pin bank B (§5): five split pins seen by a context as its logical
pins 0..4. Bus models keep the 8-bit `board(t, uio_out, uio_oe) -> uio_in` interface for
bank A; bank B has its own `board_b(t, ob) -> ib` (5 bits, default 0). Streaming capture
(§6.5): CAPT bit 26, the host's read pointer `rptr` set by TAPE_ACK (`host_tape_ack`), and
a drain that is held rather than overwrite an unacknowledged record. Host tape reads never
affect the machine; `tape_log` records every tape write (unless record=False, for long runs,
or log_tape=False) so a host read at any cycle can be
checked. The line unit (§6.6, `line.py`) with SEND, LINE and GETL (§6.2, §7.7) and its
extended configuration (symbol coding, clock pattern, CRC up to 32 bits, prefix, long
streams), the bus timing monitor (§6.7, `monitor.py`), pair mode, live reload and pages.

One loop iteration = one run cycle t, ending with edge E_t. State held in the Python
objects is always "state during cycle self.now" (i.e. the register values after the
previous edge). Each edge is computed in two phases, so that every decision reads only
state during cycle t (§3 "What a commit sees"):

  plan   - event engine (§6.3 retirement) and the commit (§7, §6.2) are evaluated
           from state during cycle t, without modifying anything;
  apply  - all results are written, giving state during cycle t+1.

Spec section numbers are given in the comments. Choices made where the spec is silent or
ambiguous are marked "SPEC-Q n" and listed in SPEC_QUESTIONS.md.
"""

from __future__ import annotations

import json
import copy
from dataclasses import dataclass, field
from typing import Callable, Optional

from escasm import Image

from . import cover
from .decode import ADMIT_SUB, EVENT_KIND, FAULT_CAUSE, ISA, decode
from .line import IDLE as LU_IDLE, LineUnit, OP_CONFIG, OP_OFF, OP_RECV, OP_CRC
from .monitor import Monitor

M32 = 0xFFFFFFFF
HALF = 1 << 31

# §10 sel 7 state encoding
IDLE, RUNNING, HALTED, FAULTED = 0, 1, 2, 3
STATE_NAMES = {IDLE: "IDLE", RUNNING: "RUNNING", HALTED: "HALTED", FAULTED: "FAULTED"}

DRIVE, SAMPLE = EVENT_KIND["DRIVE"], EVENT_KIND["SAMPLE"]
LINE = EVENT_KIND["LINE"]     # the line unit's entries

FIFO_DEPTH = 4          # §1
MBX_DEPTH = 2           # §1
N_CTX = 4               # §1
N_PINS = 8              # §1 logical pins per context, and bank A
N_PHYS = 13             # §5 physical pins: 0..7 bank A, 8..12 bank B
BANK_B = 8              # first bank B physical pin
TAPE_WORDS = 256        # §1
CAP_STAGE = 2           # §1 capture staging records
OP_LDT, OP_STT = ISA.by_name["LDT"].op, ISA.by_name["STT"].op
OP_SEND, OP_LINE = ISA.by_name["SEND"].op, ISA.by_name["LINE"].op
DG_POLY = 0x04C11DB7    # §10.1
OUTCOME_CODE = {"C": 0, "W": 1, "F": 2}

Board = Callable[[int, int, int], int]
BoardB = Callable[[int, int], int]
Half = Callable[[int, int, int], int]    # (t, inputs t-1, inputs t) -> pins at the falling edge


# --------------------------------------------------------------------------- notation


def ahead(a: int, b: int) -> bool:
    """Notation: 1 <= (a - b) mod 2^32 < 2^31."""
    return 1 <= ((a - b) & M32) < HALF


def reached(t: int, d: int) -> bool:
    """Notation: (t - d) mod 2^32 < 2^31."""
    return ((t - d) & M32) < HALF


def shift_in(x: int, b: int, direction: int) -> int:
    """§6.3 SAMPLE: dir 0 LSB-first (shift right, bit enters at 31); dir 1 MSB-first."""
    if direction == 0:
        return ((x >> 1) | (b << 31)) & M32
    return ((x << 1) | b) & M32


def default_board(t: int, uio_out: int, uio_oe: int) -> int:
    """Pull-up loopback: for each bit, uio_in = uio_oe ? uio_out : 1."""
    return ((uio_out & uio_oe) | (~uio_oe & 0xFF)) & 0xFF


def no_board_b(t: int, ob: int) -> int:
    """Bank B inputs (ui_in[7:3]) held low."""
    return 0


def loopback_b(t: int, ob: int) -> int:
    """Bank B wired back: ui_in[3+i] = uo_out[3+i]."""
    return ob & 0x1F


def to_phys(bank: int, v: int) -> int:
    """§5: a context's 8-bit logical vector as a 13-bit physical one."""
    return ((v & 0x1F) << BANK_B) if bank else (v & 0xFF)


def view(bank: int, psync: int) -> int:
    """§5: a context's logical view of the 13 synchronised physical inputs."""
    return ((psync >> BANK_B) & 0x1F) if bank else (psync & 0xFF)


# --------------------------------------------------------------------------- state (§4)


@dataclass
class Entry:
    """§6.1 event FIFO entry."""
    kind: int
    deadline: int
    mask: int = 0
    value: int = 0
    oe: int = 0
    pin: int = 0
    dir: int = 0
    cmd: int = 0            # LINE: the SEND command, R[rs][23:0]


@dataclass
class InFlight:
    """An instruction fetched in cycle t that commits at E_(t+3) (§3)."""
    pc: int
    insn: int
    commit_tick: int


@dataclass
class Context:
    """§4 per-context state."""
    state: int = IDLE
    r: list[int] = field(default_factory=lambda: [0] * ISA.registers)
    sh: int = 0
    lc: int = 0
    tmr: int = 0
    passed: bool = False         # §7.3: tmr has been reached since it was last written
    pc: int = 0
    lr: int = 0
    z: int = 0
    c: int = 0
    ish: int = 0
    fifo: list[Entry] = field(default_factory=list)
    # telemetry (§7.4)
    min_lead: int = 0xFFFF
    max_occupancy: int = 0
    wait_full: int = 0
    # IRQ (§7.2)
    irq_pending: int = 0
    irq_code: int = 0
    # mailboxes (§7.5)
    rx: list[int] = field(default_factory=list)
    tx: list[int] = field(default_factory=list)
    inflight: list[InFlight] = field(default_factory=list)   # two when paired


@dataclass
class Capture:
    """§6.5 capture unit."""
    en: bool = False
    snap: bool = False
    mask: int = 0
    base: int = 0
    lim: int = 0
    ring: bool = False
    stream: bool = False    # ring shared with the host
    bank: int = 0           # the watched pin bank
    ptr: int = 0
    rptr: int = 0           # first record the host has not acknowledged
    prev: int = 0
    ovf: bool = False
    full: bool = False
    wrapped: bool = False
    ovf_tick: int = 0
    stage: list[int] = field(default_factory=list)
    by: Optional[int] = None    # the context whose CAPT armed it; its restart resets the unit

    def status(self) -> int:
        """§7.6 GETC / §10 sel 17."""
        return ((int(self.en) << 31) | (int(self.ovf) << 30) | (int(self.full) << 29)
                | (int(self.wrapped) << 28) | (len(self.stage) << 8) | self.ptr)

    def config(self) -> int:
        """§10 sel 18."""
        return ((int(self.stream) << 26) | (self.bank << 25) | (int(self.ring) << 24)
                | (self.mask << 16) | (self.lim << 8) | self.base)

    def succ(self) -> int:
        """The successor of ptr (§6.5)."""
        n = (self.ptr + 1) & 0xFF
        return self.base if (n == self.lim and (self.ring or self.stream)) else n

    def held(self) -> bool:
        """§6.5: the drain would make ptr reach rptr."""
        return self.stream and self.succ() == self.rptr


@dataclass
class FirstFault:
    """§8 first-fault register."""
    valid: bool = False
    cause: int = 0
    subcode: int = 0
    ctx: int = 0
    pc: int = 0
    tick: int = 0


# --------------------------------------------------------------------------- plan records


@dataclass
class EventPlan:
    """Event-engine plan for one context at E_t (§6.3)."""
    retire: Optional[Entry] = None
    late: bool = False


@dataclass
class Commit:
    """Outcome and pending effects of the commit at E_c (§3, §7)."""
    k: int
    pc: int
    insn: int
    outcome: str = "C"                  # C / W / F
    cause: int = 0
    subcode: int = 0
    # effects, applied at E_c only if outcome == "C" (except wait_full_inc on "W")
    r: Optional[list[int]] = None
    sh: int = 0
    lc: int = 0
    tmr: int = 0
    passed: bool = False                # the timer-passed flag after E_c (§7.3)
    z: int = 0
    c: int = 0
    lr: int = 0
    next_pc: int = 0
    pc_mask: int = 0xFF                 # 0x1FF when the context spans (3.1, §3)
    sequential: bool = True             # next PC is PC+1 (for PC_RANGE, §7)
    halt: bool = False
    geti_clear: bool = False
    append: Optional[Entry] = None
    lead: int = 0
    occupancy: int = 0
    irq_code: Optional[int] = None
    rx_pop: bool = False
    tx_push: Optional[int] = None
    wait_full_inc: bool = False
    # tape and digest
    rd_val: Optional[int] = None        # §10.1 wv: rd result written at E_c
    ld_val: Optional[int] = None        # §7.6 LDT loaded value (digest folds it at E_(c+1))
    tape_write: Optional[tuple[int, int]] = None   # STT (address, word)
    capt: Optional[int] = None          # CAPT operand
    mon: Optional[tuple[int, int]] = None   # MON operands (R[rd], R[rs])
    # line unit
    lu_op: Optional[tuple[str, int, int]] = None   # ("LINE"|"SEND", R[rs], ctx)


class _Done(Exception):
    """Internal: instruction semantics reached a WAIT or FAULT outcome."""


# --------------------------------------------------------------------------- machine


# §9.1 Swap: instructions that act on nothing outside their context
QUIET_OPS = {op for op, i in ISA.by_op.items() if i.name in (
    "NOP MOV MOVI MOVHI ADD SUB AND OR XOR CMP TSTI SHL SHR ADDI CMPI LDSH STSH JMP "
    "JZ JNZ JC JNC DJNZ LDLC CALL RET RDTIME SETT ADDT ADDTR WAITT GETP RXREADY TXREADY").split()}


class Machine:
    def __init__(self, image: Image, board: Optional[Board] = None,
                 board_b: Optional[BoardB] = None, half: Optional[Half] = None,
                 record: bool = True, log_tape: Optional[bool] = None):
        # log_tape (default: as record): keep every tape write in tape_log, for tape_at.
        self.log_tape = record if log_tape is None else log_tape
        # record=False keeps no per-cycle pin record and no commit record (write_trace then
        # writes only the final state). A run of 20 M ticks otherwise holds several GB.
        self.record = record
        if len(image.words) not in (256, 1024):
            raise ValueError("image must have 256 words (one page) or 1024 (four pages)")
        self.image = image
        self.board: Board = board or default_board
        self.board_b: BoardB = board_b or no_board_b
        # The 13 pins at the falling edge inside cycle t (the both-edge sample),
        # half(t, before, during) with before/during the inputs of cycles t-1 and t. The
        # default, `before`, is a pin that changes after the falling edge, as every bench
        # drives them; then the half-tick view equals the previous full-tick view.
        self.half: Optional[Half] = half
        # A 1,024-word program store of four 256-word pages; context k fetches from
        # page ctx_page[k]. A 256-word image is page 0, with every context on it.
        self.imem = [w & M32 for w in image.words] + [0] * (1024 - len(image.words))
        self.ctx_page = ([p & 3 for p in getattr(image, "ctx_page", [0] * N_CTX)]
                         if len(image.words) == 1024 else [0] * N_CTX)
        # §4: the tape is not reset and not cleared by start; it starts with the
        # image's host-loaded contents (WRITE_TAPE before START).
        self.tape = [w & M32 for w in getattr(image, "tape", [0] * TAPE_WORDS)]
        self.image_tape = list(self.tape)
        self.tape_log: list[tuple[int, int, int]] = []   # (edge t, address, word)
        # static configuration (§4)
        self.ctx_enable = [bool(e) for e in image.ctx_enable]
        self.entry_pc = [pc & 0xFF for pc in image.entry_pcs]
        self.pin_owned = [bool(o) for o in image.pin_owned] + [False] * N_PHYS
        self.pin_owner = [o & 3 for o in image.pin_owner] + [0] * N_PHYS
        del self.pin_owned[N_PHYS:], self.pin_owner[N_PHYS:]
        self.pin_od = [bool(o) for o in image.pin_od]
        self.ctx_bank = [int(bool(b)) for b in getattr(image, "ctx_bank", [0] * N_CTX)]
        # Pair mode: context k also takes its partner's slot k^2 when that one is off
        pair = list(getattr(image, "ctx_pair", [0] * N_CTX)) + [0] * N_CTX
        self.pair_on = [bool(pair[k]) and not self.ctx_enable[k ^ 2] for k in range(N_CTX)]
        # Span (3.1, §3): context k also fetches from its partner's page when that one is
        # off; its PC and lr are then 9 bits (pc_mask 0x1FF), else 8 (0xFF)
        span = list(getattr(image, "ctx_span", [0] * N_CTX)) + [0] * N_CTX
        self.span_on = [bool(span[k]) and not self.ctx_enable[k ^ 2] for k in range(N_CTX)]
        self.pc_mask = [0x1FF if self.span_on[k] else 0xFF for k in range(N_CTX)]
        # Understudy (4.0, §9.1): pair p's context 2p + 1 repeats context 2p one tick behind
        under = list(getattr(image, "ctx_under", [0] * 2)) + [0] * 2
        self.under = [bool(under[p]) and self.ctx_enable[2 * p] and self.ctx_enable[2 * p + 1]
                      and self.pair_on[2 * p] == self.pair_on[2 * p + 1]
                      for p in range(2)]
        self.pair_pins = [sum(1 << i for i in range(N_PHYS) if self.pin_owned[i]
                              and self.pin_owner[i] >> 1 == p) if self.under[p] else 0 for p in range(2)]
        # observation records (§10)
        self.commits: list[dict] = []
        self.pins: list[dict] = []
        self._stop_pending = False
        self._host_rx_push: list[Optional[int]] = [None] * N_CTX
        self._host_tx_pop: list[bool] = [False] * N_CTX
        self._host_irq_clear = 0
        self._host_tape_ack: Optional[int] = None
        # Live reload: contexts to stop at the next edge, and contexts waiting for
        # their first slot to restart; the contexts restarted at the edge being simulated
        self._ctx_stop = 0
        self._ctx_start = 0
        self._ctx_swap: dict[int, Optional[int]] = {}          # CTX_SWAP: pair -> n, None to cancel
        self._restarted = self._stopped = 0
        self._reset()
        self._start_cycle()

    # ------------------------------------------------------------------ §9 reset / start

    def _reset(self) -> None:
        """§9 Reset."""
        self.run_flag = False
        self.ctx = [Context() for _ in range(N_CTX)]
        self.val = 0
        self.oe = 0
        self.kval = self.koe = self.uval = self.uoe = 0     # §9.1: the pair's pins, by context
        self.driver = [0, 0]                       # §9.1: 1 when the understudy drives
        self.swap: list = [None, None]             # §9.1 Swap: [n, busy] while one is pending
        self.swap_go = [False, False]              # ... its window ended quiet: at the next edge
        self.live = [False] * N_CTX
        self.differ = [False, False]
        self._irq_later = 0
        self._later: list[tuple] = []              # §9.1: host strobes for u, one edge on
        self.s1 = 0
        self.s2 = 0
        self.s3 = 0                                # psync during the cycle before (§9.1)
        self.h2 = 0                                # the falling-edge sample, re-timed;
        self.h4 = 0
        self.h3 = 0                                # h3 is half a tick older than s2
        self.pin_before = 0                        # the inputs of the previous cycle
        self.ff = FirstFault()
        self.now = 0
        self.cap = Capture()
        self.mon = Monitor()                       # bus timing monitor
        self.lu = LineUnit()
        self._lu_acc = False
        self._acc_next = False                     # §9.1: a pair's unit uses the port in the next cycle
        self._lu_prev = self.lu                    # the unit's state during the cycle before, the understudy's view
        self._ask_differ = [False, False]
        self._ev_op = None                         # the pair whose lead's op reaches the unit in this cycle
        self._k_ev = [None, None]                  # the lead's unit events of the edge before
        self.lupv = self.lupo = 0                  # the levels and enables a pair's unit drives
        self._lu_busy_port = False
        self.dg = 0xFFFFFFFF
        self._ld_dg: Optional[int] = None
        self._dg_prev = (0, 0, 0)

    def _start_cycle(self) -> None:
        """The start cycle s = -1 (§2) and the start edge E_s (§9 Start).

        The synchronisers are not cleared by start (§5), so we model exactly one pre-start
        cycle: uio_in during cycle -1 = board(-1, outputs during -1) = board(-1, 0, 0)
        (reset pin registers). At E_-1: s1 <= uio_in(-1), s2 <= s1 (= 0, reset value).
        Hence sync during cycle 0 = 0 and sync during cycle 1 = uio_in during cycle -1.
        """
        out, oe = self._pin_outputs()
        p_start = self.s2                          # psync during cycle -1 (the monitor)
        self._sync_shift(self._inputs(-1, out, oe, self._ob()), -1)
        self._apply_start()
        self.mon.start()                           # at E_-1 rules off, counts cleared;
        self.mon.prev = p_start & 0x1FFF           # prev follows the pins at every edge

    def _apply_start(self) -> None:
        """§9 Start at E_s."""
        self.run_flag = True
        self.now = 0
        for k in range(N_CTX):
            ctx = Context()
            ctx.state = RUNNING if self.ctx_enable[k] else IDLE
            ctx.pc = self.entry_pc[k]
            # r0-r5 = sh = tmr = lc = lr = Z = C = ish = 0, FIFO empty, min_lead 0xFFFF,
            # max_occupancy 0, wait_full 0, IRQ clear, mailboxes emptied: Context defaults.
            self.ctx[k] = ctx
        self.val = 0
        self.oe = 0
        self.kval = self.koe = self.uval = self.uoe = 0
        self.driver, self.differ, self.live = [0, 0], [False, False], list(self.ctx_enable)
        self.swap, self.swap_go = [None, None], [False, False]
        self._later = []
        self.ff = FirstFault()
        self.cap = Capture()                       # §6.5 start
        self.lu = LineUnit()                       # §9 line unit
        self.dg = 0xFFFFFFFF                       # §10.1
        self._ld_dg = None                         # no pending LDT write
        self._dg_prev = (0, 0, 0)                  # outputs during the previous cycle

    # ------------------------------------------------------------------ public API

    def run(self, max_ticks: int, stop_when_idle: bool = True) -> bool:
        """Simulate at most max_ticks run cycles from the current cycle. True if the run ended before they did."""
        for _ in range(max_ticks):
            if not self.run_flag:
                return True
            idle = self._cycle()
            if stop_when_idle and idle:
                return True
        return False

    def stop(self) -> None:
        """§9 Stop at the next edge."""
        self._stop_pending = True

    def host_ctx_stop(self, mask: int) -> None:
        """CTX_STOP at the next edge: each context in mask stops there as on a run
        stop (RUNNING becomes HALTED, FIFO emptied, its commit at that edge
        discarded), its pins release and a line-unit job it owns ends; no fault record."""
        self._ctx_stop |= mask & 0xF

    def host_ctx_start(self, mask: int) -> None:
        """CTX_START: each context in mask restarts at the edge ending the cycle
        before its first slot (k, or min(k, k^2) when paired), as at a run start at that
        frame: registers cleared, PC = entry, tmr = the frame base, RUNNING if enabled.
        A context not enabled, or RUNNING in the strobe's cycle, is left out (the host
        refuses both, the second a cycle earlier, which a pending restart landing on that
        edge can make stale)."""
        self._ctx_start |= mask & 0xF & sum(1 << k for k in range(N_CTX)
                                            if self.ctx_enable[k] and self.ctx[k].state != RUNNING)

    def host_ctx_swap(self, pair: int, n: int, cancel: bool = False) -> None:
        """CTX_SWAP at the next edge (§9.1, Swap): the pair's other context drives after a window of
        2^(n + 4) ticks in which neither completes an instruction; `cancel` takes back one that waits."""
        if self.run_flag:
            self._ctx_swap[pair & 1] = None if cancel else n & 15

    def imem_write(self, addr: int, word: int, page: int = 0) -> None:
        """A program word written during a run (the chip writes it in a cycle with
        no fetch); fetches from the next cycle on read it. It goes into page `page` (the
        host's IMEM_PAGE), at addr mod 256."""
        self.imem[256 * (page & 3) + (addr & 0xFF)] = word & M32

    def _first_slot(self, k: int) -> int:
        """The first of context k's slots in a frame (k, or min(k, k^2) when paired)."""
        return k & 1 if self.pair_on[k] else k

    def host_rx_push(self, ctx: int, value: int) -> None:
        """Host pushes into ctx's RX mailbox at the next edge (§7.5, §10 mbx_rx_push).
        Ignored if RX is full during that cycle. One push per context per edge. While stopped
        the edges are not simulated, so it takes effect at once (as host_tape_ack)."""
        if self._is_under(ctx):
            return                                 # §9.1: the pair is addressed as its lead
        if self._host_rx_push[ctx] is not None:
            raise RuntimeError("one host RX push per context per edge")
        if self.under[ctx >> 1] and len(self.front(ctx).rx) >= MBX_DEPTH:
            return
        self._host_rx_push[ctx] = value & M32
        if self.under[ctx >> 1]:
            self._later.append(("push", ctx + 1, value & M32))
        if not self.run_flag:
            self._apply_mailboxes(None)
            self._apply_mailboxes(None)

    def host_tx_pop(self, ctx: int) -> Optional[int]:
        """Host pops ctx's TX mailbox at the next edge; returns the current TX head
        (mbx_tx_data) or None if TX is empty. One pop per context per edge; while stopped, at
        once."""
        if self._is_under(ctx):
            return None
        if self._host_tx_pop[ctx]:
            raise RuntimeError("one host TX pop per context per edge")
        tx = self.front(ctx).tx
        if not tx:
            return None
        self._host_tx_pop[ctx], head = True, tx[0]
        if self.under[ctx >> 1]:
            self._later.append(("pop", ctx + 1, 0))
        if not self.run_flag:
            self._apply_mailboxes(None)
            self._apply_mailboxes(None)
        return head

    def front(self, ctx: int) -> Context:
        """The context whose mailboxes and IRQ the host sees at ctx: a pair's driver (§9.1)."""
        p = ctx >> 1
        return self.ctx[2 * p + self.driver[p]] if self.under[p] else self.ctx[ctx]

    def host_tape_ack(self, rptr: int) -> None:
        """§6.5 TAPE_ACK: rptr <= rptr at the next edge. While stopped the edges are
        not simulated one by one, so it applies at once and the records it releases
        drain at once (the host cannot observe the few cycles this takes)."""
        if self.run_flag:
            self._host_tape_ack = rptr & 0xFF
        else:
            self.cap.rptr = rptr & 0xFF
            self._drain_stopped()

    def tape_at(self, t: int, addr: int) -> int:
        """The tape word at addr during cycle t of this run (for host reads)."""
        if not self.log_tape:
            raise RuntimeError("no tape log: Machine(record=False) needs log_tape=True for tape_at")
        v = self.image_tape[addr]
        for te, a, w in self.tape_log:
            if te >= t:
                break
            if a == addr:
                v = w
        return v

    def _log_tape(self, a: int, w: int) -> None:
        if self.log_tape:
            self.tape_log.append((self.now, a, w))

    def outputs(self) -> tuple[int, int]:
        """(uio_out, uio_oe) during the current cycle (§5)."""
        return self._pin_outputs()

    def outputs_b(self) -> int:
        """Bank B outputs uo_out[7:3] during the current cycle (§5)."""
        return self._ob()

    def host_irq_clear(self, mask: int) -> None:
        """§10 irq_clear[3:0], asserted for the next edge (while stopped, at once)."""
        self._host_irq_clear |= mask & 0xF
        if not self.run_flag:
            self.differ = [d and not mask >> 2 * p + 1 & 1 for p, d in enumerate(self.differ)]
            self._apply_irq_clear(None)
            self._apply_irq_clear(None)

    @property
    def irq_pending(self) -> int:
        """§10 status port irq_pending[3:0] (current state)."""
        return sum(self.front(k).irq_pending << k for k in range(N_CTX) if not self._is_under(k))

    @property
    def fault_valid(self) -> bool:
        """§10 status port fault_valid (first-fault register valid)."""
        return self.ff.valid

    def dbg_read(self, ctx: int, sel: int) -> int:
        """§10 dbg_sel map, current state."""
        x = self.ctx[ctx & 3]
        sel &= 0x1F
        if sel >= 16:                              # global selects, ignore ctx
            lu = self.lu
            return {16: self.dg, 17: self.cap.status(), 18: self.cap.config(),
                    19: self.cap.ovf_tick, 20: self.cap.rptr,
                    21: lu.status(), 25: lu.e, 26: lu.dbg26(),
                    # 27, the tripwires: 0. The model keeps every invariant by
                    # construction, so the cosim's end-of-case read of 27 requires the
                    # RTL's tripwires to be 0 in every case
                    27: 0,
                    28: sum((self.driver[p] | self.live[2 * p] << 1 | self.live[2 * p + 1] << 2
                             | self.differ[p] << 3) << 4 * p | (self.swap[p] is not None or self.swap_go[p]) << 8 + p
                            for p in range(2) if self.under[p])
                    }.get(sel, 0)
        if sel <= 3:
            return x.r[sel]
        if sel in (11, 12):
            return x.r[sel - 7]
        if sel == 4:
            return x.sh
        if sel == 5:
            return x.lc & 0xFFFF
        if sel == 6:
            return x.tmr
        if sel == 7:
            return ((x.lr >> 8 << 25) | (x.pc >> 8 << 24) | ((x.lr & 0xFF) << 16)
                    | ((x.pc & 0xFF) << 8) | (x.state << 2) | (x.z << 1) | x.c)
        if sel == 8:
            return x.ish
        if sel == 9:
            return (x.min_lead << 16) | x.wait_full
        if sel == 10:
            return ((x.max_occupancy & 7) << 8) | ((len(x.fifo) & 7) << 4)
        if sel in (11, 12):
            return 0
        if sel == 13:
            return (x.irq_pending << 8) | x.irq_code
        if sel == 14:
            f = self.ff
            return ((int(f.valid) << 31) | ((f.cause & 0xF) << 24) | ((f.subcode & 0xF) << 20)
                    | ((f.ctx & 3) << 16) | (f.pc & 0x1FF))
        return self.ff.tick  # sel 15

    # ------------------------------------------------------------------ §5 pins

    def _pin_outputs(self) -> tuple[int, int]:
        """§5 outputs during the current cycle from the pin registers."""
        out = oe = 0
        for i in range(N_PINS):
            v = (self.val >> i) & 1
            e = (self.oe >> i) & 1
            if self.pin_od[i]:
                oe |= (e & (v ^ 1)) << i      # uio_out = 0, uio_oe = oe & ~val
            else:
                out |= v << i
                oe |= e << i
        return out, oe

    def _ob(self) -> int:
        """§5 bank B outputs: uo_out[3+i] = oe ? val : 1 for physical pin 8+i (released
        split pins are high)."""
        return ((self.val >> BANK_B) | ~(self.oe >> BANK_B)) & 0x1F

    def _inputs(self, t: int, out: int, oe: int, ob: int) -> int:
        """The 13 physical inputs during cycle t: {ui_in[7:3], uio_in}."""
        return ((self.board(t, out, oe) & 0xFF)
                | ((self.board_b(t, ob) & 0x1F) << BANK_B))

    def _sync_shift(self, pins_in: int, t: int) -> None:
        """§5 two flip-flop synchroniser, at every edge, and the falling-edge sample of
        cycle t and its two re-timing stages."""
        h = self.pin_before if self.half is None else self.half(t, self.pin_before, pins_in)
        self.s3 = self.s2
        self.s2 = self.s1
        self.s1 = pins_in
        self.h4 = self.h3
        self.h3 = self.h2
        self.h2 = h & 0x1FFF
        self.pin_before = pins_in

    def _phys_owned(self, k: int, p: int) -> bool:
        if self.under[k >> 1]:                     # §9.1: both own the pair's pins
            return bool(self.pair_pins[k >> 1] >> p & 1)
        return self.pin_owned[p] and self.pin_owner[p] == k

    def _lead(self, k: int) -> int:
        """The context the line unit counts as its owner for k (§9.1): a pair's lead."""
        return k & 2 if self.under[k >> 1] else k

    def _luv(self, k: int) -> LineUnit:
        """The line unit as context k sees it: an understudy sees the cycle before (§9.1)."""
        return self._lu_prev if self._is_under(k) else self.lu

    def _is_under(self, k: int) -> bool:
        return self.under[k >> 1] and k & 1 == 1

    def _tick(self, k: int, t: int) -> int:
        """The tick context k sees at the edge of tick t: one behind for an understudy (§9.1)."""
        return (t - 1) & M32 if self._is_under(k) else t

    def _drives_after(self, k: int, ends: int) -> bool:
        """§9.1: a commit of k is of the context that drives after its edge, or of no pair. `ends`: the
        contexts that end at this edge, by a context stop or by a fault that is not a commit's."""
        p = k >> 1
        d = 2 * p + self.driver[p]
        return not self.under[p] or d == k or bool(ends >> d & 1)

    def _owns(self, k: int, pin: int) -> bool:
        """§5: context k owns logical pin `pin`."""
        if self.ctx_bank[k]:
            return pin < 5 and self._phys_owned(k, BANK_B + pin)
        return self._phys_owned(k, pin)

    # ------------------------------------------------------------------ one run cycle

    def _is_idle(self) -> bool:
        return (all(x.state != RUNNING and not x.fifo for x in self.ctx)
                and not self.cap.en and not self.cap.stage and self.lu.mode == LU_IDLE
                and not self._ctx_start)           # (a restart that waits for its slot)

    def _cycle(self) -> bool:
        """Run cycle t = self.now, ending with edge E_t. Returns True if the state during
        cycle t was idle (every context IDLE/HALTED/FAULTED, FIFOs empty,
        capture off with nothing staged, line unit IDLE: _is_idle)."""
        t = self.now
        tm = t & M32
        out, oe = self._pin_outputs()                          # §5 outputs during t
        ob = self._ob()
        if self.record:
            self.pins.append({"t": t, "uio_out": out, "uio_oe": oe, "ob": ob})
        pins_in = self._inputs(t, out, oe, ob)                 # inputs during t
        psync = self.s2                                        # §5 psync during t
        idle = self._is_idle()
        cov = cover.pre(self, t) if cover.ON else None         # (corner counting only)

        commit = None
        self._restarted = self._stopped = 0                    # (for the corner counts)
        if self._stop_pending:                                 # §9 Stop at E_t
            self._edge_stop()
            self._ctx_stop = self._ctx_start = 0
            self._ctx_swap, self.swap, self.swap_go = {}, [None, None], [False, False]
            self.mon.prev = psync & 0x1FFF                     # no evaluation at a stop
        else:
            self._fetch(t)                                     # §3
            # live reload: restarts at E_t, then stops (a restart wins over a same-edge stop)
            rs = sum(1 << k for k in range(N_CTX)
                     if self._ctx_start >> k & 1 and (t + 1) % N_CTX == self._first_slot(k)
                     and not (self._is_under(k) and self._ctx_start >> (k - 1) & 1))    # (§9.1)
            cs, raw_stop = self._ctx_stop & ~rs, self._ctx_stop
            self._ctx_start &= ~rs & ~raw_stop
            self._ctx_stop = 0
            self._restarted, self._stopped = rs, cs
            commit = self._edge(t, tm, psync, cs, raw_stop, rs)
            if self.cap.by is not None and rs >> self.cap.by & 1:
                self.cap = Capture()                           # its context restarts: as at a start
                self._host_tape_ack = None
            else:
                self._capture_edge(tm, psync, commit)          # §6.5
            mon_c = commit.mon if (commit is not None and commit.outcome == "C") else None
            if self.mon.owner is not None and rs >> self.mon.owner & 1:
                self.mon.start()                               # its owner restarts: as at a start
                self.mon.prev = psync & 0x1FFF
            else:
                self.mon.edge(tm, psync, True, mon_c)          # bus timing monitor
            if mon_c is not None and self.mon.owner is None:
                self.mon.owner = commit.k                      # the first MON takes it
            self._digest_edge(out, oe, ob, commit)             # §10.1
        self._apply_mailboxes(commit)                          # §7.5, §10 host ports
        self._apply_irq_clear(commit)                          # §10 irq_clear
        if cov is not None:
            cover.post(self, t, cov, commit)
        self._sync_shift(pins_in, t)                           # §5
        self.now = t + 1                                       # §2
        return idle

    # ------------------------------------------------------------------ §3 fetch

    def _owner(self, s: int) -> int:
        """The context of slot s (mod 4): s, or its partner s^2 when that one is paired."""
        s %= N_CTX
        return s ^ 2 if self.pair_on[s ^ 2] else s

    def _fetch(self, t: int) -> None:
        """§3: a RUNNING context fetches in its slots, t = k (mod 4) (and k ^ 2 if paired).

        A paired context fetches while its previous instruction is one cycle from
        committing. If that instruction was fetched from the context's PC, the fetch uses
        its next PC as computed from the state during t (exact for branches, RET and HALT;
        PC + 1 otherwise, WAITT included), and after an LDT the slot is skipped (§3)."""
        k = self._owner(t)
        x = self.ctx[k]
        if x.state != RUNNING:
            return
        m = self.pc_mask[k]
        pc = x.pc
        prev = [fl for fl in x.inflight if fl.commit_tick == t + 1]
        if prev and prev[0].pc == x.pc:
            word = prev[0].insn
            info = ISA.by_op.get((word >> 24) & 0xFF)
            name = info.name if info is not None else ""
            if name == "LDT":
                cover.hit("PM03_paired_ldt_skip")
                return
            if (name in ("JMP", "CALL") or (name == "JZ" and x.z) or (name == "JNZ" and not x.z)
                    or (name == "JC" and x.c) or (name == "JNC" and not x.c)
                    or (name == "DJNZ" and x.lc != 1)):
                pc = word & m
            elif name == "RET":
                pc = x.lr
            elif name == "HALT":
                pc = x.pc
            else:
                pc = (x.pc + 1) & m
        x.inflight.append(InFlight(pc, self.imem[self.imem_index(k, pc)], t + 3))

    def imem_index(self, k: int, a: int) -> int:
        """§3 (3.1): {a[8] ? ctx_page[k ^ 2] : ctx_page[k], a[7:0]}; a context that does not
        span fetches a mod 256 from its own page."""
        a &= self.pc_mask[k]
        page = self.ctx_page[k ^ 2] if a >> 8 else self.ctx_page[k]
        return 256 * page + (a & 0xFF)

    # ------------------------------------------------------------------ edge E_t

    def _edge(self, t: int, tm: int, psync: int, cs: int = 0, raw_stop: int = 0,
              rs: int = 0) -> Optional[Commit]:
        # Each context sees its own bank's inputs as its logical pins (§5).
        # (§9.1: an understudy sees the inputs and the tick of the cycle before.)
        views = [view(self.ctx_bank[k], self.s3 if self._is_under(k) else psync)
                 for k in range(N_CTX)]
        tick = [self._tick(k, tm) for k in range(N_CTX)]
        # ---- plan: event engine for every context (§6.3), state during cycle t
        plans = [self._event_plan(x, tick[k]) for k, x in enumerate(self.ctx)]
        # ---- plan: the line unit (§6.6): its scheduled access in cycle t (the
        # owner's LDT/STT then waits) and a CONFIG completing at E_t that faults the owner
        lu = self.lu
        lu_owner = lu.owner
        paired = lu_owner is not None and self.under[lu_owner >> 1]    # (§9.1: its own tick is t - 1)
        lu.lag = int(paired)
        self._lu_acc = self._acc_next if paired else lu.access_scheduled(t)
        self._acc_next = paired and lu.access_scheduled(t)
        cfg_fault = (lu.config_fault(t - paired, lambda j: self._owns(lu_owner, j))
                     if lu_owner is not None else None)
        cfg_dead = ([] if cfg_fault is None else [k for k in (lu_owner, lu_owner + 1) if self.live[k]] if paired
                    else [lu_owner])                   # (of a pair, those that have not ended)
        self._ev_op = next((p for p in range(2) if self._k_ev[p] is not None and self._k_ev[p][0] is not None), None)
        claims = [v.claimed if (v := self._luv(k)).owner == self._lead(k) else 0 for k in range(N_CTX)]

        # ---- plan: the commit at E_t, context j = (t - 3) mod 4 (§3)
        commit: Optional[Commit] = None
        j = self._owner(t - 3)
        xj = self.ctx[j]
        due = [f for f in xj.inflight if f.commit_tick == t]
        if due:
            fl = due[0]
            xj.inflight.remove(fl)
            # SPEC-Q 1: an instruction whose context is no longer RUNNING during its
            # commit cycle (only possible after LATE_HEAD) is discarded, like §9 Stop; so
            # is one fetched from a PC that is not the context's (a wrong guess), and one
            # whose context a CTX_STOP stops at E_t.
            if xj.state == RUNNING and fl.pc == xj.pc and not raw_stop >> j & 1 and not (paired and j in cfg_dead):
                commit = self._commit(j, fl, tick[j], views[j], plans[j])
            elif cover.ON:
                cover.discard(self, j)

        # SPEC-Q 2 (§6.3, §8; unreachable, P2): a context with a late head faults at E_t, so
        # its commit there has no effects: an outcome other than FAULT becomes FAULT
        # LATE_HEAD, which counts as that commit's fault for the record (as the RTL has it,
        # src/ESC_CORE_SPEC_QUESTIONS.md Q4).
        if commit is not None and plans[commit.k].late and commit.outcome != "F":
            commit.outcome, commit.cause, commit.subcode = "F", FAULT_CAUSE["LATE_HEAD"], 0

        # ---- apply
        live = list(self.live)
        for p in range(2):                         # §9.1 Swap: the edge after a quiet window
            self.driver[p] ^= self.swap_go[p]
        # (§9.1: a pair with an understudy writes its own copies of its pins, k's kept with the
        # pins of the other contexts)
        pp_all = self.pair_pins[0] | self.pair_pins[1]
        new_val = self.val & ~pp_all | self.kval
        new_oe = self.oe & ~pp_all | self.koe
        other_val, other_oe = self.uval, self.uoe
        dead = 0
        owner_faulted = False
        line_retired = False
        lr: set[int] = set()
        late_pc: dict[int, int] = {}               # late heads whose record waits (§8)
        swapped = False
        ends = cs | sum(1 << k for k in range(N_CTX) if plans[k].late or k in cfg_dead)
        for k, x in enumerate(self.ctx):
            if swapped != self._is_under(k):       # the pin copies this context writes
                new_val, new_oe, other_val, other_oe = other_val, other_oe, new_val, new_oe
                swapped = not swapped
            p = plans[k]
            sync, bank = views[k], self.ctx_bank[k]
            my_commit = commit if (commit is not None and commit.k == k) else None
            commit_fault = my_commit is not None and my_commit.outcome == "F"
            pc_during_t = x.pc

            if cs >> k & 1:
                # CTX_STOP: as §9 Stop for this context; its pins release as on
                # a fault, and a line-unit job of its ends (the unit's kill), no record.
                if x.state == RUNNING:
                    x.state = HALTED
                x.fifo.clear()
                x.inflight = []
                for pp in range(N_PHYS):
                    if self._phys_owned(k, pp):
                        new_oe &= ~(1 << pp)
                owner_faulted |= k == lu_owner
                dead |= 1 << k
                continue
            if commit_fault:
                dead |= 1 << k
                new_oe = self._fault(k, my_commit.cause, my_commit.subcode, my_commit.pc,
                                     tm, new_oe)
                owner_faulted |= k == lu_owner
                continue
            if k in cfg_dead:
                # §6.6 CONFIG completing at E_t faults the owner (never on its commit edge);
                # like any fault it cancels the retirement at this edge (§8).
                dead |= 1 << k
                new_oe = self._fault(k, FAULT_CAUSE["ADMIT"], ADMIT_SUB[cfg_fault],
                                     pc_during_t, tm, new_oe)
                owner_faulted = True
                continue
            if p.late:
                # SPEC-Q 2: LATE_HEAD (unreachable, P2) is a fault like the others (§8): no
                # retirement; it is recorded only if no commit or
                # CONFIG faults at this edge, the lowest such context, PC during t (below).
                dead |= 1 << k
                new_oe = self._fault(k, FAULT_CAUSE["LATE_HEAD"], 0, pc_during_t, tm, new_oe,
                                     record=False)
                late_pc[k] = pc_during_t
                owner_faulted |= k == lu_owner
                continue

            # §7.3 GETI reads ish during c; ish is cleared at E_c, then a retiring
            # SAMPLE shifts into the cleared value (§6.3).
            if my_commit is not None and my_commit.outcome == "C" and my_commit.geti_clear:
                x.ish = 0
            # §6.3 retirement (at most one entry per context per edge)
            if p.retire is not None:
                e = x.fifo.pop(0)
                assert e is p.retire
                if e.kind == DRIVE:                # §6.3 onto the context's bank
                    mask = e.mask & ~claims[k]         # §6.6
                    pm = to_phys(bank, mask)
                    new_val = (new_val & ~pm) | (to_phys(bank, e.value) & pm)
                    new_oe = (new_oe & ~pm) | (to_phys(bank, e.oe) & pm)
                elif e.kind == SAMPLE:
                    x.ish = shift_in(x.ish, (sync >> e.pin) & 1, e.dir)
                elif e.kind == LINE:
                    line_retired = True            # §6.3: starts the line unit
                    lr.add(k)
            if my_commit is not None:
                self._apply_commit(x, my_commit, self._drives_after(k, ends))
        if swapped:
            new_val, new_oe, other_val, other_oe = other_val, other_oe, new_val, new_oe
        if late_pc and not self.ff.valid:
            k = min(late_pc)
            self.ff = FirstFault(True, FAULT_CAUSE["LATE_HEAD"], 0, k, late_pc[k], tm)

        # CTX_START: at the restart edge k's pins release and a line unit it owns is
        # unconfigured, as at a CTX_STOP, so that a program that halted by itself leaves
        # nothing behind that its successor's certificate does not know of.
        for k in range(N_CTX):
            if rs >> k & 1:
                for pp in range(N_PHYS):
                    if self._phys_owned(k, pp):
                        if self._is_under(k):
                            other_oe &= ~(1 << pp)
                        else:
                            new_oe &= ~(1 << pp)
                owner_faulted |= k == lu_owner

        # ---- the line unit at E_t (§6.6), after DRIVE retirement
        op = None
        halt_done = False
        if commit is not None and commit.outcome == "C":
            op = commit.lu_op
            halt_done = commit.halt and commit.k == lu_owner
        ev = [None, None]                          # §9.1: what each pair's driver asks of the unit
        surv = [False, False]
        for p in range(2):
            if not self.under[p]:
                continue
            k, u = 2 * p, 2 * p + 1
            mine = [(op if commit is not None and commit.k == c else None, c in lr,
                     commit is not None and commit.k == c and commit.outcome == "C" and bool(commit.halt)) for c in (k, u)]
            after = [bool(rs >> c & 1 or live[c] and not dead >> c & 1) for c in (k, u)]
            surv[p] = any(live[c] and not (dead | rs) >> c & 1 for c in (k, u))
            d = self.driver[p]
            d = 0 if rs >> k & 1 and self._ctx_start >> u & 1 else d ^ 1 if not after[d] and after[d ^ 1] else d
            asked = [(e[0] and (e[0][0], e[0][1] >> 28 if e[0][0] == "LINE" else 0, e[0][1] & 0x3FFFFFFF), *e[1:]) for e in (self._k_ev[p] or (None, False, False), mine[1])]
            self._ask_differ[p] = asked[0] != asked[1] and surv[p]
            ev[p], self._k_ev[p] = mine[1] if d else self._k_ev[p], mine[0] if after[0] and not rs >> k & 1 else None
            if ev[p] is not None and not (surv[p] and any(ev[p])):
                ev[p] = None
        q = lu_owner >> 1 if paired else next((p for p in range(2) if ev[p] is not None and ev[p][0] is not None), None)
        if commit is not None and self.under[commit.k >> 1]:
            op = None
        self._lu_prev = copy.copy(lu)
        if q is not None:
            o, r, h = ev[q] or (None, False, False)
            if o is not None:
                o = (o[0], o[1], 2 * q)
            lb = self.ctx_bank[2 * q]
            if paired and not surv[q]:             # both ended: as OFF, as when a lone owner ends
                new_oe, other_oe = new_oe & ~self.pair_pins[q], other_oe & ~self.pair_pins[q]
                lu_pins, lu_tw, _ = lu.step(t - 1, self.tape, 0, owner_faulted=True)
            else:
                lu_pins, lu_tw, _ = lu.step(t - 1, self.tape, view(lb, self.s3), op=o, line_retired=r,
                                            halt_completed=h, sync_h=view(lb, self.h4))
            for w in lu_pins:                      # the unit's pins are the pair's: every copy gets them
                pm = to_phys(lb, w.mask)
                if w.val is not None:
                    self.lupv = self.lupv & ~pm | to_phys(lb, w.val) & pm
                self.lupo = self.lupo & ~pm | to_phys(lb, w.oe) & pm
                pv, po = self.lupv & pm, self.lupo & pm
                new_val, new_oe, other_val, other_oe = (new_val & ~pm | pv, new_oe & ~pm | po, other_val & ~pm | pv, other_oe & ~pm | po)
                self.kval, self.koe = self.kval & ~pm | pv, self.koe & ~pm | po
            if surv[q]:                            # and keeps them over the end or the restart of one context
                pm = to_phys(lb, lu.claimed)
                pv, po = self.lupv & pm, self.lupo & pm
                new_val, new_oe, other_val, other_oe = (new_val & ~pm | pv, new_oe & ~pm | po, other_val & ~pm | pv, other_oe & ~pm | po)
                self.kval, self.koe = self.kval & ~pm | pv, self.koe & ~pm | po
        lu_sync = views[lu_owner] if lu_owner is not None else 0
        lu_sync_h = view(self.ctx_bank[lu_owner], self.h3) if lu_owner is not None else 0
        if q is None:
            lu_pins, lu_tw, _ = lu.step(t, self.tape, lu_sync, owner_faulted=owner_faulted,
                                        op=op, line_retired=line_retired, halt_completed=halt_done,
                                        sync_h=lu_sync_h)
        if lu.owner is not None and q is None:
            lb = self.ctx_bank[lu.owner]
            for w in lu_pins:
                pm = to_phys(lb, w.mask)
                if w.val is not None:
                    new_val = (new_val & ~pm) | (to_phys(lb, w.val) & pm)
                new_oe = (new_oe & ~pm) | (to_phys(lb, w.oe) & pm)
        if lu_tw is not None:
            a, w = lu_tw
            self.tape[a] = w & M32
            self._log_tape(a, w & M32)
        # §6.6: the port is busy in cycle t for a scheduled access, and in the commit cycle
        # of every SEND and LINE whatever its outcome
        self._lu_busy_port = self._lu_acc or self._ev_op is not None or (
            commit is not None and ((commit.insn >> 24) & 0xFF) in (OP_SEND, OP_LINE))

        self._pins_edge(new_val & 0x1FFF, new_oe & 0x1FFF, other_val & 0x1FFF, other_oe & 0x1FFF,
                        dead & ~rs, rs)
        self._swap_edge(tm, live, dead | rs, commit)

        # CTX_START: k re-initialises at E_t as at a run start (the start wins over
        # everything else of k at this edge), with tmr the frame base; a line unit it owns is
        # reset with it, and has no owner.
        for k in range(N_CTX):
            if rs >> k & 1:
                if lu.owner == self._lead(k) and not surv[k >> 1]:
                    self.lu = LineUnit()
                ctx = Context()
                ctx.state = RUNNING if self.ctx_enable[k] else IDLE
                ctx.pc = self.entry_pc[k]
                ctx.tmr = (t + 1) & ~3 & M32
                self.ctx[k] = ctx

        if commit is not None:
            self._record_commit(commit, t)
        return commit

    def _pins_edge(self, val: int, oe: int, uval: int, uoe: int, dead: int, started: int) -> None:
        """The pin registers at E_t (§5, §9.1): val and oe of the pins of no pair, and of a pair's
        lead; uval and uoe of its understudy; the contexts that stopped or faulted, and restarted."""
        for k in range(N_CTX):
            self.live[k] = started >> k & 1 == 1 or self.live[k] and not dead >> k & 1
        kval, koe = self.kval, self.koe            # the lead's during cycle t
        for p in range(2):
            m = self.pair_pins[p]
            if not self.under[p]:
                continue
            k, u = 2 * p, 2 * p + 1
            if started >> k & 1 and self._ctx_start >> u & 1:
                self.driver[p] = 0                             # both restart: the lead drives
            elif not self.live[k + self.driver[p]] and self.live[k + (self.driver[p] ^ 1)]:
                self.driver[p] ^= 1
            unlike = m & ((koe ^ uoe) | koe & uoe & (kval ^ uval))
            if self._host_irq_clear >> u & 1:
                self.differ[p] = False
            if self.live[k] and self.live[u] and (unlike or self._ask_differ[p]):
                self.differ[p] = True
            self.kval, self.koe = self.kval & ~m | val & m, self.koe & ~m | oe & m
            self.uval, self.uoe = self.uval & ~m | uval & m, self.uoe & ~m | uoe & m
            dv, de = (uval, uoe) if self.driver[p] else (kval, koe)
            val, oe = val & ~m | dv & m, oe & ~m | de & m
        self.val, self.oe = val, oe

    def _swap_edge(self, tm: int, live: list, ends: int, commit) -> None:
        """§9.1 Swap at E_t: the windows of the pending swaps, and CTX_SWAP. `ends`: the contexts that
        stop, fault or restart at E_t."""
        for p in range(2):
            w, self.swap_go[p] = self.swap[p], False
            if not (self.under[p] and live[2 * p] and live[2 * p + 1]) or ends >> 2 * p & 3:
                self.swap[p] = None                            # cancelled, and a new one is refused
            elif p in self._ctx_swap:
                n = self._ctx_swap[p]
                self.swap[p] = None if n is None else [n, True]
            elif w is not None:
                w[1] |= (commit is not None and commit.outcome == "C" and commit.k >> 1 == p
                         and (commit.insn >> 24) & 0xFF not in QUIET_OPS)
                if (tm + 1) % (16 << w[0]) == 0:               # the last tick of a window
                    if not w[1]:
                        self.swap[p], self.swap_go[p] = None, True
                    w[1] = False
        self._ctx_swap = {}

    def _edge_stop(self) -> None:
        """§9 Stop at E_t. SPEC-Q 3: the commit due at E_t is discarded as in flight; no
        retirement or fault happens at E_t."""
        for x in self.ctx:
            if x.state == RUNNING:
                x.state = HALTED
            x.fifo.clear()
            x.inflight = []
        self.oe = self.koe = self.uoe = 0
        self.run_flag = False
        self._stop_pending = False
        # §6.5/§9: generation stops; staged records drain in the following cycles
        # (the port is free while stopped), so their effect is applied here.
        self.cap.en = self.cap.snap = False
        self._take_ack()
        self._drain_stopped()
        self._ld_dg = None                         # dg does not change while stopped
        self.lu._abort()                           # §9: as OFF, no access at E_t
        self.lu._unconfigure()

    # ------------------------------------------------------------------ §6.5 capture

    def _take_ack(self) -> None:
        """§6.5: rptr <= tape_ack_v at this edge, if the host acknowledged."""
        if self._host_tape_ack is not None:
            self.cap.rptr, self._host_tape_ack = self._host_tape_ack, None

    def _drain_stopped(self) -> None:
        """Staged records drain after stop while the drain is not held (§6.5)."""
        while self.cap.stage and not self.cap.held():
            self._capture_drain()

    def _capture_drain(self) -> bool:
        """§6.5 step 1: write the staged head at ptr. Returns True if this set `full`."""
        cp = self.cap
        w = cp.stage.pop(0)
        self.tape[cp.ptr] = w
        self._log_tape(cp.ptr, w)
        nptr = (cp.ptr + 1) & 0xFF
        set_full = False
        if nptr == cp.lim:
            if cp.ring or cp.stream:
                nptr, cp.wrapped = cp.base, True
            else:
                cp.full, cp.en, set_full = True, False, True
                cp.stage.clear()
        cp.ptr = nptr
        return set_full

    def _capture_edge(self, tm: int, psync: int, commit: Optional[Commit]) -> None:
        """§6.5 at E_t (not start/stop): drain, generate, then CAPT."""
        cp = self.cap
        sync = view(cp.bank, psync)                                     # csync
        en_t, snap_t, prev_t, mask_t = cp.en, cp.snap, cp.prev, cp.mask
        busy = ((commit is not None and ((commit.insn >> 24) & 0xFF) in (OP_LDT, OP_STT))
                or self._lu_busy_port)             # line unit (§6.6)
        capt = commit.capt if (commit is not None and commit.outcome == "C") else None
        set_full = False
        if cp.stage and not busy and not cp.held():                     # 1 drain
            set_full = self._capture_drain()
        self._take_ack()                                                # TAPE_ACK
        if en_t and not set_full and capt is None:                      # 2 generate
            if snap_t or ((sync ^ prev_t) & mask_t) or (tm & 0xFFFFFF) == 0:
                cp.prev, cp.snap = sync & 0xFF, False
                if len(cp.stage) >= CAP_STAGE:
                    cp.ovf, cp.ovf_tick, cp.en = True, tm, False
                else:
                    cp.stage.append(((sync & 0xFF) << 24) | (tm & 0xFFFFFF))
        if capt is not None:                                            # 3 CAPT
            if capt >> 31:
                self.cap = Capture(en=True, snap=True, mask=(capt >> 16) & 0xFF,
                                   base=capt & 0xFF, lim=(capt >> 8) & 0xFF,
                                   ring=bool((capt >> 24) & 1), bank=(capt >> 25) & 1,
                                   stream=bool((capt >> 26) & 1), ptr=capt & 0xFF,
                                   rptr=capt & 0xFF, prev=cp.prev, by=commit.k)
            else:
                cp.en = cp.snap = False

    # ------------------------------------------------------------------ §10.1 digest

    def _digest_edge(self, out: int, oe: int, ob: int, commit: Optional[Commit]) -> None:
        # §10.1: only active edges fold (commit observed, LDT write, or outputs changed)
        ob_low = (ob ^ 0x1F) & 0x1F                # bank B folds as ~ob: released is 0
        active = (commit is not None or self._ld_dg is not None
                  or (out, oe, ob_low) != self._dg_prev)
        self._dg_prev = (out, oe, ob_low)
        if not active:
            return
        x = ((oe & 0xFF) << 24) | ((out & 0xFF) << 16) | (ob_low << 8)
        if commit is not None:
            x ^= (OUTCOME_CODE[commit.outcome] << 14) | (commit.k << 12) | commit.pc
            if commit.outcome == "C" and commit.rd_val is not None:
                x ^= commit.rd_val
        if self._ld_dg is not None:                # LDT completed at E_(t-1)
            x ^= self._ld_dg
        self._ld_dg = (commit.ld_val if (commit is not None and commit.outcome == "C")
                       else None)
        d = self.dg
        self.dg = (((d << 1) & M32) ^ (DG_POLY if d >> 31 else 0) ^ x) & M32

    # ------------------------------------------------------------------ §6.3 plan

    def _event_plan(self, x: Context, tm: int) -> EventPlan:
        p = EventPlan()
        if x.fifo:
            h = x.fifo[0]
            if h.deadline == tm:
                p.retire = h
            elif reached(tm, h.deadline):
                p.late = True                      # §6.3 LATE_HEAD
        return p

    # ------------------------------------------------------------------ §8 faults

    def _fault(self, k: int, cause: int, subcode: int, pc: int, tm: int, new_oe: int,
               record: bool = True) -> int:
        """§8 at E_t. record=False leaves the first-fault register to the caller (a
        LATE_HEAD, recorded only if no commit or CONFIG faults at the edge)."""
        x = self.ctx[k]
        x.state = FAULTED
        x.fifo.clear()                            # flushed, nothing retires at this edge
        for p in range(N_PHYS):                   # release owned physical pins (oe only)
            if self._phys_owned(k, p):
                new_oe &= ~(1 << p)
        if record and not self.ff.valid:
            self.ff = FirstFault(True, cause, subcode if cause == FAULT_CAUSE["ADMIT"] else 0,
                                 k, pc, tm)
        return new_oe

    # ------------------------------------------------------------------ §7 commit

    def _commit(self, k: int, fl: InFlight, c: int, sync: int, plan: EventPlan) -> Commit:
        x = self.ctx[k]
        cm = Commit(k, fl.pc, fl.insn)
        # Working copies of the state during cycle c; modified by the semantics below.
        cm.r = list(x.r)
        cm.sh, cm.lc, cm.tmr, cm.z, cm.c, cm.lr = x.sh, x.lc, x.tmr, x.z, x.c, x.lr
        cm.passed = x.passed or reached(c, x.tmr)   # §7.3: every attempt evaluates it
        cm.pc_mask = m = self.pc_mask[k]
        cm.next_pc = (fl.pc + 1) & m
        dec = decode(fl.insn)
        try:
            if dec is None:
                self._fail(cm, "ILLEGAL")
            # §7 (3.1): format B's target bit 8 is reserved unless the context spans
            if ISA.by_name[dec.name].format == "B" and dec.f["target"] > m:
                self._fail(cm, "ILLEGAL")
            # Q = FIFO after the retirement at E_c (§6.2, §7.2 HALT)
            q = x.fifo[1:] if plan.retire is not None else list(x.fifo)
            _SEM[dec.name](self, x, k, cm, dec.f, c, sync, q)
            if dec.name in ("SETT", "ADDT", "ADDTR") or (dec.name == "GETL" and cm.z):
                # §7.3: tmr is written. The new tick is known to have passed when it is a GETL's e,
                # and after an addition of less than 2^30 to a tick more than 2^30 ago
                add = cm.tmr - x.tmr & M32 if dec.name in ("ADDT", "ADDTR") else M32
                cm.passed = dec.name == "GETL" or ((x.passed or reached(c, x.tmr))
                                                   and (c - x.tmr) & M32 > 1 << 30 and add < 1 << 30)
            # §7 PC_RANGE, at the context's last address (255, or 511 when it spans)
            if fl.pc == m and (cm.sequential or dec.name == "CALL"):
                self._fail(cm, "PC_RANGE")
        except _Done:
            pass
        return cm

    @staticmethod
    def _fail(cm: Commit, cause: str, sub: str | None = None) -> None:
        cm.outcome = "F"
        cm.cause = FAULT_CAUSE[cause]
        cm.subcode = ADMIT_SUB[sub] if sub else 0
        raise _Done

    @staticmethod
    def _wait(cm: Commit, full: bool = False) -> None:
        cm.outcome = "W"
        cm.wait_full_inc = full
        raise _Done

    def _apply_commit(self, x: Context, cm: Commit, drives: bool = True) -> None:
        x.passed = cm.passed
        if cm.outcome == "W":
            if cm.wait_full_inc:                       # §7.4 only effect of a WAIT
                x.wait_full = min(x.wait_full + 1, 0xFFFF)
            return
        x.r = [v & M32 for v in cm.r]
        x.sh, x.lc, x.tmr = cm.sh & M32, cm.lc & 0xFFFF, cm.tmr & M32
        x.z, x.c, x.lr = cm.z, cm.c, cm.lr & cm.pc_mask
        x.pc = cm.next_pc & cm.pc_mask
        if cm.halt:
            x.state = HALTED                           # §7.2 HALT, PC unchanged
        if cm.append is not None:                      # §6.2 append at E_c
            x.fifo.append(cm.append)
            x.min_lead = min(x.min_lead, min(cm.lead, 0xFFFF))      # §7.4 telemetry
            x.max_occupancy = max(x.max_occupancy, cm.occupancy)
        if cm.irq_code is not None:
            x.irq_pending, x.irq_code = 1, cm.irq_code
        if cm.tape_write is not None:                  # §7.6 STT at E_c
            a, w = cm.tape_write
            if drives:                                 # §9.1: a pair writes once, its driver
                self.tape[a] = w & M32
                self._log_tape(a, w & M32)
        # cm.rx_pop / cm.tx_push are applied with the host ports (_apply_mailboxes)

    def _record_commit(self, cm: Commit, t: int) -> None:
        if not self.record:
            return
        x = self.ctx[cm.k]
        self.commits.append({
            "t": t, "ctx": cm.k, "pc": cm.pc, "insn": cm.insn, "outcome": cm.outcome,
            "post": {"r0": x.r[0], "r1": x.r[1], "r2": x.r[2], "r3": x.r[3], "r4": x.r[4], "r5": x.r[5], "sh": x.sh,
                     "lc": x.lc, "tmr": x.tmr, "z": x.z, "c": x.c, "pc": x.pc},
        })

    # ------------------------------------------------------------------ §7.5 mailboxes

    def _apply_mailboxes(self, commit: Optional[Commit]) -> None:
        """Mailbox updates at the edge: the committing context's POP/PUSH (COMPLETE only)
        and the host ports. Host full/empty checks use the state during the cycle (§10:
        ignored when full or empty; never visible to a commit at the same edge). SPEC-Q 9."""
        for k, x in enumerate(self.ctx):
            if self._restarted >> k & 1:
                continue                           # live reload: its start wins, mailboxes empty
            mine = commit if (commit is not None and commit.k == k
                              and commit.outcome == "C") else None
            rx_full_before = len(x.rx) >= MBX_DEPTH
            tx_empty_before = not x.tx
            if mine is not None and mine.rx_pop:
                x.rx.pop(0)
            if self._host_rx_push[k] is not None and not rx_full_before:
                x.rx.append(self._host_rx_push[k])
            if self._host_tx_pop[k] and not tx_empty_before:
                x.tx.pop(0)
            if mine is not None and mine.tx_push is not None:
                x.tx.append(mine.tx_push)
        self._host_rx_push = [None] * N_CTX
        self._host_tx_pop = [False] * N_CTX
        self._later, due = [], self._later         # §9.1: the understudy's, at the next edge
        for what, k, v in due:
            if what == "push":
                self._host_rx_push[k] = v
            elif what == "pop":
                self._host_tx_pop[k] = True

    def _apply_irq_clear(self, commit: Optional[Commit]) -> None:
        """§10: at an edge where irq_clear[k] is high, irq_pending[k] is cleared,
        unless an IRQ instruction of context k commits at that edge (set wins; its code
        was recorded by _apply_commit). SPEC-Q 15: "commits" = COMPLETE (an IRQ at PC 255
        faults PC_RANGE and has no effect, so the clear applies); irq_code is left as is.
        """
        later = sum(2 << 2 * p for p in range(2)   # §9.1: clearing k clears u an edge later, and
                    if self.under[p] and self._host_irq_clear >> 2 * p & 1)    # u's bit is differ's
        mask = self._host_irq_clear & ~sum(2 << 2 * p for p in range(2) if self.under[p])
        mask, self._irq_later = mask | self._irq_later, later
        for k, x in enumerate(self.ctx):
            if not (mask >> k) & 1:
                continue
            irq_set = (commit is not None and commit.k == k and commit.outcome == "C"
                       and commit.irq_code is not None)
            if not irq_set:
                x.irq_pending = 0
        self._host_irq_clear = 0

    # ------------------------------------------------------------------ §6.2 admission

    def _admit(self, x: Context, k: int, cm: Commit, e: Entry, c: int, q: list[Entry]) -> bool:
        if len(q) == FIFO_DEPTH:                                        # 1
            self._wait(cm, full=True)
        if e.kind == DRIVE and e.mask == 0:                             # 2
            self._fail(cm, "ADMIT", "MASK")
        lu = self._luv(k)
        claimed = lu.claimed if lu.owner == self._lead(k) else 0         # §6.6
        if e.kind == DRIVE and any((e.mask >> i) & 1 and (not self._owns(k, i)
                                                          or (claimed >> i) & 1)
                                   for i in range(N_PINS)):             # 3
            self._fail(cm, "ADMIT", "OWNER")
        if e.kind == LINE:                                              # 3 (SEND)
            if lu.owner != self._lead(k) or not lu.configured or not lu.cfg.tx_pins:
                self._fail(cm, "ADMIT", "OWNER")
            if lu.engaged() or lu.cancelled:       # (a cancelled SEND's entry is queued, §6.6)
                self._wait(cm)
        if x.passed or not ahead(e.deadline, c):                        # 4 (deadline = tmr)
            if e.kind == LINE:                                          # a late SEND
                cm.z = 0                                                # is dropped
                return False
            self._fail(cm, "ADMIT", "PAST")
        if q and not ahead(e.deadline, q[-1].deadline):                 # 5
            self._fail(cm, "ADMIT", "ORDER")
        cm.append = e
        cm.lead = (e.deadline - c) & M32                                # §7.4 telemetry
        cm.occupancy = len(q) + 1
        return True

    # ------------------------------------------------------------------ trace / summary

    def final_state(self) -> dict:
        ctxs = []
        for x in self.ctx:
            ctxs.append({
                "state": STATE_NAMES[x.state], "r0": x.r[0], "r1": x.r[1], "r2": x.r[2],
                "r3": x.r[3], "r4": x.r[4], "r5": x.r[5], "sh": x.sh, "lc": x.lc, "tmr": x.tmr, "pc": x.pc, "lr": x.lr,
                "z": x.z, "c": x.c, "ish": x.ish,
                "min_lead": x.min_lead, "max_occupancy": x.max_occupancy,
                "wait_full": x.wait_full, "fifo_count": len(x.fifo),
                "irq_pending": x.irq_pending, "irq_code": x.irq_code,
            })
        f = self.ff
        return {
            "now": self.now,
            "contexts": ctxs,
            "first_fault": {"valid": int(f.valid), "cause": f.cause, "subcode": f.subcode,
                            "ctx": f.ctx, "pc": f.pc, "tick": f.tick},
            "digest": self.dg,
            "capture": {"status": self.cap.status(), "config": self.cap.config(),
                        "ovf_tick": self.cap.ovf_tick},
            "line": {"status": self.lu.status(), "end_tick": self.lu.e,
                     "dbg26": self.lu.dbg26()},
        }

    def write_trace(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as fh:
            for rec in self.commits:
                fh.write(json.dumps(rec) + "\n")
            for rec in self.pins:
                fh.write(json.dumps(rec) + "\n")
            fh.write(json.dumps({"final": self.final_state()}) + "\n")


# =========================================================================== §7 semantics
# Each function: (machine, ctx, k, commit, fields, c, sync, Q).
# They modify the working copies in `cm` and may raise via _wait/_fail.


def _z(v: int) -> int:
    return 1 if (v & M32) == 0 else 0


def _write(cm: Commit, rd: int, v: int) -> None:
    """Write R[rd] and set Z from the written result (§7.1)."""
    v &= M32
    cm.r[rd] = v
    cm.z = _z(v)
    cm.rd_val = v                                   # §10.1 wv


def _jump(cm: Commit, target: int) -> None:
    cm.next_pc = target & cm.pc_mask
    cm.sequential = False


# ---- §7.1 data

def _MOV(m, x, k, cm, f, c, sync, q):
    _write(cm, f["rd"], cm.r[f["rs"]])


def _MOVI(m, x, k, cm, f, c, sync, q):
    _write(cm, f["rd"], f["imm"])


def _MOVHI(m, x, k, cm, f, c, sync, q):
    _write(cm, f["rd"], (f["imm"] << 16) | (cm.r[f["rd"]] & 0xFFFF))


def _add(cm, rd, b):
    s = cm.r[rd] + b
    _write(cm, rd, s)
    cm.c = 1 if s > M32 else 0                      # carry out of bit 31


def _ADD(m, x, k, cm, f, c, sync, q):
    _add(cm, f["rd"], cm.r[f["rs"]])


def _ADDI(m, x, k, cm, f, c, sync, q):
    _add(cm, f["rd"], f["imm"])


def _sub_flags(cm, a, b):
    cm.z = _z(a - b)
    cm.c = 1 if a < b else 0                         # borrow, unsigned


def _SUB(m, x, k, cm, f, c, sync, q):
    a, b = cm.r[f["rd"]], cm.r[f["rs"]]
    cm.r[f["rd"]] = cm.rd_val = (a - b) & M32
    _sub_flags(cm, a, b)


def _CMP(m, x, k, cm, f, c, sync, q):
    _sub_flags(cm, cm.r[f["rd"]], cm.r[f["rs"]])


def _CMPI(m, x, k, cm, f, c, sync, q):
    _sub_flags(cm, cm.r[f["rd"]], f["imm"])


def _AND(m, x, k, cm, f, c, sync, q):
    _write(cm, f["rd"], cm.r[f["rd"]] & cm.r[f["rs"]])


def _OR(m, x, k, cm, f, c, sync, q):
    _write(cm, f["rd"], cm.r[f["rd"]] | cm.r[f["rs"]])


def _XOR(m, x, k, cm, f, c, sync, q):
    _write(cm, f["rd"], cm.r[f["rd"]] ^ cm.r[f["rs"]])


def _TSTI(m, x, k, cm, f, c, sync, q):
    cm.z = _z(cm.r[f["rd"]] & f["imm"])


def _SHL(m, x, k, cm, f, c, sync, q):
    rd, n = f["rd"], f["n"]
    v = cm.r[rd]
    if n == 0:
        # SPEC-Q 5: "no change, C=0"; Z is still set from the (unchanged) result.
        cm.c = 0
        cm.z = _z(v)
        cm.rd_val = v                                 # §10.1: n = 0 writes the unchanged value
        return
    cm.c = (v >> (32 - n)) & 1
    _write(cm, rd, v << n)


def _SHR(m, x, k, cm, f, c, sync, q):
    rd, n = f["rd"], f["n"]
    v = cm.r[rd]
    if n == 0:
        cm.c = 0                                      # SPEC-Q 5
        cm.z = _z(v)
        cm.rd_val = v                                 # §10.1
        return
    cm.c = (v >> (n - 1)) & 1
    _write(cm, rd, v >> n)


def _LDSH(m, x, k, cm, f, c, sync, q):
    cm.sh = cm.r[f["rs"]]


def _STSH(m, x, k, cm, f, c, sync, q):
    cm.r[f["rd"]] = cm.rd_val = cm.sh


# ---- §7.2 control

def _NOP(m, x, k, cm, f, c, sync, q):
    pass


def _JMP(m, x, k, cm, f, c, sync, q):
    _jump(cm, f["target"])


def _JZ(m, x, k, cm, f, c, sync, q):
    if cm.z:
        _jump(cm, f["target"])


def _JNZ(m, x, k, cm, f, c, sync, q):
    if not cm.z:
        _jump(cm, f["target"])


def _JC(m, x, k, cm, f, c, sync, q):
    if cm.c:
        _jump(cm, f["target"])


def _JNC(m, x, k, cm, f, c, sync, q):
    if not cm.c:
        _jump(cm, f["target"])


def _LDLC(m, x, k, cm, f, c, sync, q):
    cm.lc = f["imm"]


def _DJNZ(m, x, k, cm, f, c, sync, q):
    cm.lc = (cm.lc - 1) & 0xFFFF
    if cm.lc != 0:
        _jump(cm, f["target"])


def _CALL(m, x, k, cm, f, c, sync, q):
    cm.lr = (cm.pc + 1) & cm.pc_mask                  # PC_RANGE at the last address: caller
    _jump(cm, f["target"])


def _RET(m, x, k, cm, f, c, sync, q):
    _jump(cm, cm.lr)


def _IRQ(m, x, k, cm, f, c, sync, q):
    cm.irq_code = f["code"]


def _HALT(m, x, k, cm, f, c, sync, q):
    # An owner of an engaged line unit waits too (§7.2)
    if not q and not (m._luv(k).owner == m._lead(k) and m._luv(k).engaged()):
        cm.halt = True
        cm.next_pc = cm.pc                            # PC unchanged (not sequential)
        cm.sequential = False
    else:
        Machine._wait(cm)


# ---- §7.3 time and input

def _RDTIME(m, x, k, cm, f, c, sync, q):
    cm.r[f["rd"]] = cm.rd_val = c


def _SETT(m, x, k, cm, f, c, sync, q):
    cm.tmr = cm.r[f["rs"]]


def _ADDT(m, x, k, cm, f, c, sync, q):
    cm.tmr = (cm.tmr + f["imm"]) & M32


def _ADDTR(m, x, k, cm, f, c, sync, q):
    cm.tmr = (cm.tmr + cm.r[f["rs"]]) & M32


def _WAITT(m, x, k, cm, f, c, sync, q):
    if not cm.passed:
        Machine._wait(cm)


def _GETP(m, x, k, cm, f, c, sync, q):
    _write(cm, f["rd"], sync)


def _WAITP(m, x, k, cm, f, c, sync, q):
    if (sync & f["mask"]) == f["value"]:
        cm.z = 1
    elif cm.passed:
        cm.z = 0
    else:
        Machine._wait(cm)


def _GETI(m, x, k, cm, f, c, sync, q):
    # D-20: wait while the FIFO during cycle c holds a SAMPLE (even one retiring
    # at E_c), so the last sampled bit is never lost into the next word.
    if any(e.kind == SAMPLE for e in x.fifo):
        Machine._wait(cm)
    _write(cm, f["rd"], x.ish)
    cm.geti_clear = True


# ---- §7.4 events

def _EMIT(m, x, k, cm, f, c, sync, q):
    m._admit(x, k, cm, Entry(DRIVE, cm.tmr, mask=f["mask"], value=f["value"], oe=f["oe"]), c, q)


def _EMITR(m, x, k, cm, f, c, sync, q):
    m._admit(x, k, cm, Entry(DRIVE, cm.tmr, mask=f["mask"], value=cm.r[f["rs"]] & 0xFF,
                             oe=f["oe"]), c, q)


def _EMITX(m, x, k, cm, f, c, sync, q):
    d = f["dir"]
    b = (cm.sh >> 31) & 1 if d else cm.sh & 1
    m._admit(x, k, cm, Entry(DRIVE, cm.tmr, mask=f["mask"], value=f["mask"] if b else 0,
                             oe=f["oe"]), c, q)
    # only reached on COMPLETE
    cm.sh = ((cm.sh << 1) if d else (cm.sh >> 1)) & M32
    cm.c = b


def _SAMPLE(m, x, k, cm, f, c, sync, q):
    m._admit(x, k, cm, Entry(SAMPLE, cm.tmr, pin=f["pin"], dir=f["dir"]), c, q)


def _SEND(m, x, k, cm, f, c, sync, q):
    v = cm.r[f["rs"]]
    if m._admit(x, k, cm, Entry(LINE, cm.tmr, cmd=v & 0xFFFFFF), c, q):
        cm.z = 1
        cm.lu_op = ("SEND", v, k)                     # admitted; Z = 0 if dropped


# ---- §7.7 line unit

def _LINE(m, x, k, cm, f, c, sync, q):
    v = cm.r[f["rs"]]
    op = (v >> 28) & 0xF
    lu = m._luv(k)
    if op > OP_CONFIG:
        Machine._fail(cm, "ILLEGAL")
    if op == OP_CONFIG:
        if lu.owner is not None and lu.owner != m._lead(k):
            Machine._fail(cm, "ADMIT", "OWNER")
    else:
        if lu.owner != m._lead(k) or (op in (OP_RECV, OP_CRC) and not lu.configured):
            Machine._fail(cm, "ADMIT", "OWNER")
    if op != OP_OFF and lu.engaged():
        Machine._wait(cm)
    cm.lu_op = ("LINE", v, k)


def _GETL(m, x, k, cm, f, c, sync, q):
    lu = m._luv(k)
    if lu.owner != m._lead(k):
        Machine._fail(cm, "ADMIT", "OWNER")
    st = lu.status()                                  # status during cycle c
    if not lu.busy():
        cm.z, cm.tmr = 1, lu.e
    elif cm.passed:
        cm.z = 0
    else:
        Machine._wait(cm)
    cm.r[f["rd"]] = cm.rd_val = st


# ---- §7.6 tape and capture

def _tape_addr(cm, f):
    return (cm.r[f["rb"]] + f["imm"]) & 0xFF


def _lu_conflict(m, k, cm) -> None:
    """§6.6: the owner's LDT/STT waits in a cycle with a scheduled LU access."""
    lead = m.lu.owner == k and m.under[k >> 1]                   # (§9.1: its understudy's cycle is the next one)
    p = m._ev_op
    if (m._acc_next if lead else m._lu_acc) or p is not None and not m.driver[p] ^ m.swap_go[p]:
        Machine._wait(cm)


def _LDT(m, x, k, cm, f, c, sync, q):
    _lu_conflict(m, k, cm)
    v = m.tape[_tape_addr(cm, f)]                     # T during cycle c
    cm.r[f["ra"]] = v
    cm.ld_val = v                                     # flags unchanged


def _STT(m, x, k, cm, f, c, sync, q):
    _lu_conflict(m, k, cm)
    cm.tape_write = (_tape_addr(cm, f), cm.r[f["ra"]])


def _CAPT(m, x, k, cm, f, c, sync, q):
    cm.capt = cm.r[f["rs"]]


def _GETC(m, x, k, cm, f, c, sync, q):
    _write(cm, f["rd"], m.cap.status())               # capture state during cycle c


def _MON(m, x, k, cm, f, c, sync, q):
    # The monitor belongs to the first context whose MON commits in a run (taken at E_c);
    # another context's MON faults ADMIT/OWNER, like a LINE
    if m.mon.owner is not None and m.mon.owner != k:
        Machine._fail(cm, "ADMIT", "OWNER")
    cm.mon = (cm.r[f["rd"]], cm.r[f["rs"]])            # the rule is written at E_c


def _GETM(m, x, k, cm, f, c, sync, q):
    # Monitor state during cycle c (sel 0..2) and the line unit's whole bit count (3) and
    # CRC register (4) (the status word holds 9 and 16 bits of them), each for its owner only
    sel, lu = f["imm"], m._luv(k)
    if sel in (3, 4):
        v = (lu.count if sel == 3 else lu.crc) if lu.owner == m._lead(k) else 0
    else:
        v = m.mon.read(sel) if m.mon.owner == k else 0
    _write(cm, f["rd"], v & M32)


# ---- §7.5 host mailboxes

def _POP(m, x, k, cm, f, c, sync, q):
    if not x.rx:
        Machine._wait(cm)
    cm.r[f["rd"]] = cm.rd_val = x.rx[0]
    cm.rx_pop = True


def _PUSH(m, x, k, cm, f, c, sync, q):
    if len(x.tx) >= MBX_DEPTH:
        Machine._wait(cm)
    cm.tx_push = cm.r[f["rs"]]


def _RXREADY(m, x, k, cm, f, c, sync, q):
    cm.z = 1 if not x.rx else 0


def _TXREADY(m, x, k, cm, f, c, sync, q):
    cm.z = 1 if len(x.tx) >= MBX_DEPTH else 0


_SEM = {name[1:]: fn for name, fn in dict(globals()).items()
        if name.startswith("_") and name[1:].isupper() and callable(fn)}
assert set(_SEM) == set(ISA.by_name), sorted(set(_SEM) ^ set(ISA.by_name))
