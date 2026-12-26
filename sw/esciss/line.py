"""The line unit (docs/11-SEMANTICS.md §6.6), as the ISS models it.

Written from the semantics document only, like the rest of the ISS. For every edge E_t of
a run the machine calls

  plan phase   `access_scheduled(t)`  the LU uses the tape port in cycle t for an access
                                      requested at an earlier edge
               `config_fault(t, ...)` a CONFIG completing at E_t that faults its owner
  apply phase  `step(...)`            what the LU does at E_t, after the contexts' DRIVE
                                      retirements; returns pin writes and a tape write

and the commit semantics (machine.py) read `owner`, `configured`, `engaged()`, `busy()`,
`status()` and `e`, all as they are during the commit cycle.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from . import cover

M32 = 0xFFFFFFFF

IDLE, CFG, PEND, TX, ARM, RX, CRC = 0, 1, 2, 3, 4, 5, 6     # §10 sel 26 mode encoding
JOB_RECV, JOB_CRC, JOB_CONFIG, JOB_SEND = 1, 2, 3, 4
OK, VIOL, SE0, STUFF, FULL, NOSYNC, MISMATCH = 0, 1, 2, 3, 4, 5, 6
OP_OFF, OP_RECV, OP_CRC, OP_CONFIG = 0, 1, 2, 3


def owner_cycle(t: int, owner: Optional[int]) -> bool:
    """§6.6: the owner's commit cycles are the cycles u with u mod 4 == (owner + 3) mod 4."""
    return owner is not None and t % 4 == (owner + 3) % 4


def crc_step(crc: int, b: int, poly: int) -> int:
    """§6.6: crc <= ((crc << 1) mod 2^32) XOR ((crc[31] XOR b) ? poly32 : 0)."""
    return ((crc << 1) & M32) ^ (poly if ((crc >> 31) & 1) ^ b else 0)


@dataclass(frozen=True)
class Cfg:
    """The fields of W0..W4 (§6.6 configuration table; W3 and W4 with ext)."""
    w0: int = 0
    w1: int = 0
    w2: int = 0
    w3: int = 0
    w4: int = 0

    @property
    def d(self): return self.w0 & 7
    @property
    def n(self): return (self.w0 >> 3) & 7
    @property
    def r(self): return (self.w0 >> 6) & 7
    @property
    def diff(self): return (self.w0 >> 9) & 1
    @property
    def nrzi(self): return (self.w0 >> 10) & 1
    @property
    def lsb(self): return (self.w0 >> 11) & 1
    @property
    def N(self): return (self.w0 >> 12) & 7
    @property
    def any(self): return (self.w0 >> 15) & 1
    @property
    def eop(self): return (self.w0 >> 16) & 3
    @property
    def idle_drive(self): return (self.w0 >> 18) & 1
    @property
    def sync_skip(self): return (self.w0 >> 19) & 1
    @property
    def tx_pins(self): return (self.w0 >> 20) & 1
    @property
    def prefix(self): return (self.w0 >> 24) & 0xFF
    @property
    def P_int(self): return self.w1 & 0xFFF
    @property
    def P_frac(self): return (self.w1 >> 12) & 0xFF
    @property
    def S(self): return (self.w1 >> 20) & 0xFFF
    @property
    def poly(self): return self.w2 & 0xFFFF
    @property
    def init_ones(self): return (self.w2 >> 16) & 1
    @property
    def inv(self): return (self.w2 >> 17) & 1
    @property
    def hdr(self): return (self.w2 >> 18) & 1
    @property
    def fall(self): return (self.w2 >> 19) & 1
    @property
    def abort(self): return (self.w2 >> 20) & 1
    @property
    def idle_min(self): return (self.w2 >> 21) & 0xF
    @property
    def ext(self): return (self.w2 >> 25) & 1
    # Extended configuration (W3, W4); without ext they take their plain values
    @property
    def cells(self): return ((self.w3 & 7) + 1) if self.ext else 1
    @property
    def p0(self): return (self.w3 >> 3) & 0xFF if self.ext else 0x00
    @property
    def p1(self): return (self.w3 >> 11) & 0xFF if self.ext else 0x01
    @property
    def clk(self): return (self.w3 >> 19) & 1 if self.ext else 0
    @property
    def pc(self): return (self.w3 >> 20) & 0xFF
    @property
    def cidle(self): return (self.w3 >> 28) & 1
    @property
    def poly32(self):
        """The polynomial left-aligned in 32 bits: {W4[15:0], W2[15:0]} with ext, else
        W2[15:0] << 16."""
        return ((self.w4 & 0xFFFF) << 16 | self.poly) if self.ext else self.poly << 16
    @property
    def prep(self): return (self.w4 >> 16) & 7 if self.ext else 0
    @property
    def eopl(self): return (self.w4 >> 19) & 1 if self.ext else 0
    @property
    def ilow(self): return (self.w4 >> 20) & 1 if self.ext else 0

    # The receive strobe source, its polarity, both-edge sampling, long receive
    @property
    def rxs(self): return (self.w4 >> 21) & 3 if self.ext else 0

    @property
    def rxpol(self): return (self.w4 >> 23) & 1 if self.ext else 0

    @property
    def long(self): return (self.w4 >> 25) & 1 if self.ext else 0

    @property
    def txs(self):
        """4.0: a transmit's boundaries after its first follow the edges of n (an input: no diff)."""
        return (self.w4 >> 26) & 1 if self.ext and not self.diff else 0

    @property
    def both(self):
        """Both-edge sampling of the receive line for the cell decoder: a second sample
        half a tick earlier, and the decoder's timer, P and S count half ticks."""
        return (self.w4 >> 24) & 1 if self.ext else 0

    @property
    def fast_rx(self) -> bool:
        """Full-speed USB's receiver: four ticks a bit, both pins read."""
        return self.rxs == 3

    @property
    def rx_period(self) -> int:
        return 4 if self.fast_rx else self.P_int

    @property
    def sil(self) -> int:
        """A packet with the cell decoder or an external clock ends after this many
        ticks with no strobe (1.5 bit times; 13 bits, so never above 6142)."""
        return self.P_int + (self.P_int >> 1)

    def valid(self) -> bool:
        if self.rxs == 3 and not (self.cells == 2 and self.diff == self.nrzi == 1 and not self.clk
                                  and self.P_int == self.S == 2 and self.P_frac == 0):
            return False
        if self.cells > 1:
            return self.P_int >= 2
        return self.P_int >= 8 and 4 <= self.S < self.P_int

    def width(self) -> int:
        """CRC width w = 32 - ctz(poly32); 0 when poly32 == 0."""
        p = self.poly32
        return 32 - ((p & -p).bit_length() - 1) if p else 0

    def crc_start(self) -> int:
        """M = -(poly32 & -poly32) mod 2^32 if init_ones, else 0 (and 0 when poly32 == 0)."""
        p = self.poly32
        return (-(p & -p)) & M32 if (p and self.init_ones) else 0

    def claimed(self) -> int:
        """Logical mask of the pins this configuration claims."""
        if not self.tx_pins:
            return 0
        return (1 << self.d) | ((1 << self.n) if self.diff else 0)

    def cell(self, L: int, c: int) -> int:
        """The level a line bit L drives in its cell c (the symbol coding)."""
        return ((self.p1 if L else self.p0) >> c) & 1

    def stream_bits(self, v: int) -> int:
        """Stream bits of a SEND: v[14:8], with ext also v[29:24] above them."""
        return ((v >> 8) & 0x7F) | ((((v >> 24) & 0x3F) << 7) if self.ext else 0)

    def byte_bit(self, v: int, i: int) -> int:
        """Bit i (0 first on the line) of a byte field."""
        return (v >> i) & 1 if self.lsb else (v >> (7 - i)) & 1

    def word_pos(self, j: int) -> int:
        """Position of stream bit j inside its tape word."""
        return j % 32 if self.lsb else 31 - (j % 32)

    def bit_len(self, alpha: int) -> int:
        """Length of a bit whose boundary carries accumulator alpha."""
        return self.P_int + (1 if alpha + self.P_frac >= 256 else 0)


@dataclass
class Stuffer:
    """The run of the last line bits (§6.6 stuffing), the same for transmit and receive."""
    run: int = 0
    bit: int = 0

    def due(self, cfg: Cfg) -> bool:
        return cfg.N > 0 and self.run >= cfg.N

    def stuff_bit(self, cfg: Cfg) -> int:
        return (self.bit ^ 1) if cfg.any else 0

    def push(self, b: int, cfg: Cfg) -> None:
        if cfg.any:
            if self.run > 0 and b == self.bit:
                self.run += 1
            else:
                self.run, self.bit = 1, b
        else:
            self.run = self.run + 1 if b else 0


@dataclass
class Request:
    """A tape access made in the first owner commit cycle u >= earliest."""
    earliest: int
    addr: int
    write: bool
    nxt: bool = False            # ext transmit: the read fills the next-word buffer
    data: int = 0                # a receive write's word, handed over when it completed


@dataclass
class PinWrite:
    """The owner's logical pins in `mask` get val (None: unchanged) and oe at this edge."""
    mask: int
    val: Optional[int]
    oe: int


@dataclass
class LineUnit:
    owner: Optional[int] = None
    lag: int = 0                 # 1 for a pair with an understudy: an access is booked a tick ahead (§9.1)
    cap_ends: int = 0            # silence ends at el's cap (coverage only)
    configured: bool = False
    cfg: Cfg = field(default_factory=Cfg)
    claimed: int = 0
    mode: int = IDLE
    buf: int = 0
    nxt: int = 0                 # ext transmit: the next stream word
    crc: int = 0
    last_job: int = 0
    cause: int = 0
    count: int = 0
    e: int = 0
    cancelled: bool = False      # an OFF cancelled a SEND whose LINE entry is still queued
    req: Optional[Request] = None
    # CONFIG
    cfg_c: int = 0
    cfg_addr: int = 0
    cfg_words: list[int] = field(default_factory=list)
    # CRC job
    crc_c: int = 0
    crc_addr: int = 0
    crc_nb: int = 0
    crc_wire: bool = False
    # SEND
    tx_cmd: int = 0
    tx_nxt: int = 0              # next boundary at which a symbol (or the idle state) goes
    tx_alpha: int = 0
    tx_kn: int = 0               # with txs: n during the previous cycle
    tx_L: int = 1
    tx_stf: Stuffer = field(default_factory=Stuffer)
    tx_segs: list[tuple[str, int]] = field(default_factory=list)
    tx_seg: int = 0
    tx_pos: int = 0
    tx_k: int = 0                # line bits driven so far
    tx_tail: list[str] = field(default_factory=list)
    tx_sym: Optional[tuple] = None   # the symbol in progress (kind, L) and its cell
    tx_cel: int = 0
    mon_at: Optional[int] = None
    mon_L: int = 0
    mon_k: int = 0
    tx_abort: bool = False
    # RECV
    rx_c: int = 0
    rx_addr: int = 0
    rx_limit: int = 0
    idle_run: int = 0
    rx_t0: int = 0
    rx_alpha: int = 0            # accumulator of the current bit's boundary
    rx_nxt: int = 0              # next timed boundary
    rx_sample: Optional[int] = None
    rx_prev_view: int = 0        # last two raw samples for the four-tick receiver
    rx_old_view: int = 0
    rx_el: int = 0               # the receive timer of the cell decoder / external clock
    k_prev: int = 0              # n during the previous cycle (external clock)
    pb: int = 0                  # the last decoded bit (the 802.3 hunt)
    x_prev: int = 1
    ref: int = 1
    rx_stf: Stuffer = field(default_factory=Stuffer)
    hunt: bool = False
    decoded: bool = False
    storing: bool = True
    noted: int = OK
    eop_s: Optional[int] = None
    finishing: bool = False
    req2: Optional[Request] = None   # v3.4: a part word written after the waiting full word

    # ------------------------------------------------------------------ views

    def engaged(self) -> bool:
        return self.mode in (CFG, PEND, TX, RX, CRC)

    def busy(self) -> bool:
        return self.mode != IDLE

    def status(self) -> int:
        """§6.6: [31] busy, [30:28] last job, [27:25] cause, [24:16] count, [15:0] crc[31:16]."""
        return ((int(self.busy()) << 31) | (self.last_job << 28) | (self.cause << 25)
                | ((self.count & 0x1FF) << 16) | ((self.crc >> 16) & 0xFFFF))

    def dbg26(self) -> int:
        """§10 sel 26."""
        own = self.owner if self.owner is not None else 0
        return ((int(self.owner is not None) << 31) | (own << 28) | (self.mode << 24)
                | (int(self.configured) << 20))

    # ------------------------------------------------------------------ plan phase

    def access_scheduled(self, t: int) -> bool:
        """The LU uses the tape port in cycle t for an access requested at an earlier edge:
        CONFIG words 1 and 2, CRC words from 1, SEND words from 1, RECV writes.

        CONFIG and CRC reads keep the slot of the LINE that started them (every 4 ticks
        after it); SEND and RECV words move in the owner's own slot (in pair mode, a paired owner's
        LINE may commit in its partner's slot, which is also its commit cycle)."""
        if self.owner is None:
            return False
        if self.mode == CFG:
            return t in self._cfg_reads()
        if self.mode == CRC:
            m, rem = divmod(t - self.crc_c, 32)
            return rem == 0 and m >= 1 and 32 * m < self.crc_nb
        if self.mode in (TX, RX):
            return (owner_cycle(t, self.owner) and self.req is not None
                    and t >= self.req.earliest + self.lag)
        return False

    def _cfg_ext(self) -> bool:
        """The CONFIG being loaded has ext (known once its W2 has arrived, in cycle c+9)."""
        return len(self.cfg_words) >= 3 and bool((self.cfg_words[2] >> 25) & 1)

    def _cfg_reads(self) -> tuple:
        return ((self.cfg_c + 4, self.cfg_c + 8, self.cfg_c + 12, self.cfg_c + 16)
                if self._cfg_ext() else (self.cfg_c + 4, self.cfg_c + 8))

    def _cfg_done_at(self) -> int:
        return self.cfg_c + (17 if self._cfg_ext() else 9)

    def config_fault(self, t: int, owns) -> Optional[str]:
        """The ADMIT subcode with which a CONFIG completing at E_t faults the owner, if any.
        owns(j) tells whether the owner owns its logical pin j (§5)."""
        if self.mode != CFG or t != self._cfg_done_at():
            return None
        new = Cfg(*self.cfg_words)
        if new.tx_pins and (not owns(new.d) or (new.diff and (not owns(new.n)
                                                                or new.d == new.n))):
            cover.hit("LU14a_config_fault_owner")
            return "OWNER"
        if not new.valid():
            cover.hit("LU14b_config_fault_invalid")
            return "CONFIG"
        return None

    # ------------------------------------------------------------------ helpers

    def _abort(self) -> None:
        """End any job and any armed receiver at once; no pending access happens."""
        self.cancelled = False                   # (OFF sets it again: only it keeps the FIFO)
        self.mode = IDLE
        self.req = None
        self.req2 = None
        self.finishing = False

    def _scheduled_write(self, t: int) -> Optional[tuple[int, int]]:
        """A write scheduled in cycle t still happens when the job ends at E_t (a scheduled
        read would only load the buffer, which nothing reads afterwards)."""
        if self.access_scheduled(t) and self.req is not None and self.req.write:
            return self.req.addr, self.req.data
        return None

    def _unconfigure(self) -> None:
        self.claimed = 0
        self.configured = False

    def _drive(self, L: int, oe: int = 1, ck: Optional[int] = None) -> PinWrite:
        """d = L; with diff, n = not L, or with clk the clock level ck (cidle when idle)."""
        c, m = self.cfg, self.claimed
        val = L << c.d
        if c.diff:
            nv = (ck if ck is not None else c.cidle) if c.clk else (L ^ 1)
            val |= nv << c.n
        return PinWrite(m, val & m, m if oe else 0)

    def _se0(self) -> PinWrite:
        return PinWrite(self.claimed, 0, self.claimed)

    def _idle(self) -> Optional[PinWrite]:
        """The idle state: L = 1, or with ilow L = 0, driven with idle_drive."""
        return self._drive(self.cfg.ilow ^ 1, self.cfg.idle_drive) if self.claimed else None

    def _end(self, cause: int, count: int, e: int) -> None:
        self.cause, self.count, self.e = cause, count, e & M32

    def _line(self, sync: int) -> tuple[int, bool]:
        """(x_t, se0_t) from the owner's view during cycle t."""
        c = self.cfg
        if c.diff:
            dv, nv = (sync >> c.d) & 1, (sync >> c.n) & 1
            return dv, (dv == 0 and nv == 0)
        return (sync >> c.r) & 1, False

    def _receive_view(self, sync: int) -> int:
        c = self.cfg
        if not c.fast_rx:
            return sync
        mask = (1 << c.d) | (1 << c.n)
        old, prev, current = self.rx_old_view & mask, self.rx_prev_view & mask, sync & mask
        self.rx_old_view, self.rx_prev_view = self.rx_prev_view, sync
        pair = old if prev in (0, mask) and old != prev != current else prev
        return (sync & ~mask) | pair

    # ------------------------------------------------------------------ apply phase

    def step(self, t: int, tape: list[int], sync: int, *, owner_faulted: bool = False,
             op: Optional[tuple[str, int, int]] = None, line_retired: bool = False,
             halt_completed: bool = False, sync_h: Optional[int] = None
             ) -> tuple[list[PinWrite], Optional[tuple[int, int]], bool]:
        """Everything the LU does at E_t.

        sync           the owner's logical input view during cycle t (0 with no owner)
        sync_h         the same view sampled half a tick earlier (default: sync)
        owner_faulted  the owner faults at E_t (§8)
        op             a COMPLETE commit at E_t acting on the LU: ("LINE", v, k) or
                       ("SEND", v, k), k the committing context
        line_retired   the owner's LINE entry retires at E_t
        halt_completed the owner's HALT completes at E_t
        Returns (pin writes, tape write (addr, word) or None, port used in cycle t).
        """
        if owner_faulted:                        # §8: as OFF; the fault releases the pins
            tw = self._scheduled_write(t)
            if cover.ON:
                if self.mode != IDLE:
                    cover.hit(f"LU16a_owner_kill_mode{self.mode}")
                if tw is not None:
                    cover.hit("LU16b_owner_kill_scheduled_write")
            self._abort()
            self._unconfigure()
            return [], tw, tw is not None

        if halt_completed and self.mode == ARM:  # §7.2
            cover.hit("LU10b_halt_cancels_arm")
            self.mode = IDLE
        if op is not None and self.mode == ARM:
            cover.hit("LU10a_op_cancels_arm")
        if line_retired and self.mode != PEND:
            cover.hit("LU11_line_entry_not_pend")
        if line_retired:
            self.cancelled = False               # (at an OFF's own edge: _op, below)

        if op is not None:
            if op[0] == "LINE" and op[1] >> 28 == OP_RECV and self.cfg.fast_rx:
                self.rx_prev_view = self.rx_old_view = sync
            return self._op(t, tape, op, line_retired)

        pins: list[PinWrite] = []
        if self.mode == CFG:
            return self._cfg_edge(t, tape)
        if self.mode == CRC:
            return pins, None, self._crc_edge(t, tape)
        if line_retired and self.mode == PEND:
            self._tx_start(t)
        if self.mode == TX:
            return pins, None, self._tx_edge(t, tape, sync, pins)
        if self.mode == ARM:
            self._arm_edge(t, self._receive_view(sync))
            return pins, None, False
        if self.mode == RX:
            return (pins,) + self._rx_edge(t, sync, sync if sync_h is None else sync_h)
        return pins, None, False

    def _op(self, t: int, tape: list[int], op: tuple[str, int, int], line_retired: bool = False):
        kind, v, k = op
        if kind == "SEND":                       # §6.6 SEND admission at E_c
            self.mode = PEND
            self.tx_cmd = v & 0x3FFFFFFF
            if self.cfg.stream_bits(v):
                self.buf = tape[v & 0xFF]
                return [], None, True
            return [], None, False
        o = (v >> 28) & 0xF
        if o == OP_OFF:
            tw = self._scheduled_write(t)        # an access scheduled in cycle c happens
            if cover.ON:
                cover.hit(f"LU16c_off_mode{self.mode}")
                if tw is not None:
                    cover.hit("LU16d_off_scheduled_write")
            # the entry of a queued SEND stays in the FIFO, and the next SEND waits for it
            cancelled = (self.cancelled or self.mode == PEND) and not line_retired
            self._abort()
            self.cancelled = cancelled
            if cancelled:
                cover.hit("LU16e_off_cancels_send")
            pins = [PinWrite(self.claimed, None, 0)] if self.claimed else []
            self._unconfigure()
            return pins, tw, tw is not None
        if o == OP_CONFIG:
            if self.owner is None:
                self.owner = k
            self.mode, self.last_job, self.cause, self.count = CFG, JOB_CONFIG, 0, 0
            self.cfg_c, self.cfg_addr = t, v & 0xFF
            if self.cfg_addr > 0xFB:
                cover.hit("TP10a_config_block_wraps")
            self.cfg_words = [tape[self.cfg_addr]]
            return [], None, True
        if o == OP_RECV:
            # Two cells can receive with the cell decoder or the four-tick bit timer.
            if self.cfg.cells > 1 and not (self.cfg.rxs == 1 and self.cfg.cells == 2
                                           or self.cfg.fast_rx):
                cover.hit("LU05_recv_refused_coding")
                self.last_job, self.mode = JOB_RECV, IDLE
                self._end(VIOL, 0, t)
                return [], None, False
            n = (v >> 8) & 0x1F
            self.mode, self.rx_c, self.rx_addr = ARM, t, v & 0xFF
            self.rx_limit = (256 if self.cfg.long else 8) * (n if n else 32)
            self.idle_run = 0
            return [], None, False
        if o == OP_CRC:
            self.mode, self.last_job, self.cause, self.count = CRC, JOB_CRC, 0, 0
            self.crc = self.cfg.crc_start()
            self.crc_c, self.crc_addr, self.crc_nb = t, v & 0xFF, (v >> 8) & 0xFF
            self.crc_wire = bool((v >> 16) & 1)
            if cover.ON:
                cover.hit("LU06a_crc_job")
                if self.crc_nb == 0:
                    cover.hit("LU06b_crc_nb0")
                if self.crc_nb > 32:
                    cover.hit("LU06c_crc_multiword")
                if self.crc_wire:
                    cover.hit("LU06d_crc_wire")
                if self.cfg.width() == 32:
                    cover.hit("LU06e_crc_width32")
                if self.crc_nb and self.crc_addr + (self.crc_nb - 1) // 32 > 255:
                    cover.hit("TP10b_crc_words_wrap")
            if self.crc_nb == 0:
                self._crc_done(t)
                return [], None, False
            self.buf = tape[self.crc_addr]
            return [], None, True
        raise AssertionError("LINE ops 4..15 fault at the commit")

    # ------------------------------------------------------------------ CONFIG, CRC

    def _cfg_edge(self, t: int, tape: list[int]):
        if t in self._cfg_reads():
            self.cfg_words.append(tape[(self.cfg_addr + len(self.cfg_words)) & 0xFF])
            return [], None, True
        if t != self._cfg_done_at():
            return [], None, False
        pins: list[PinWrite] = []                # (a faulting CONFIG is handled by the owner fault)
        new = Cfg(*self.cfg_words)
        newc = new.claimed()
        if self.claimed & ~newc:
            pins.append(PinWrite(self.claimed & ~newc, None, 0))
        self.cfg, self.claimed, self.configured = new, newc, True
        idle = self._idle()
        if idle:
            pins.append(idle)
        self.crc = new.crc_start()
        self._end(OK, 0, t)
        self.mode = IDLE
        if cover.ON:
            cover.hit("LU02a_config_ok")
            if new.ext:
                cover.hit("LU02b_config_ext")
        return pins, None, False

    def _crc_edge(self, t: int, tape: list[int]) -> bool:
        j = t - self.crc_c - 1
        if 0 <= j < self.crc_nb:
            b = (self.buf >> self.cfg.word_pos(j)) & 1
            self.crc = crc_step(self.crc, b, self.cfg.poly32)
            if j == self.crc_nb - 1:
                self._crc_done(t)
                return False
        m, rem = divmod(t - self.crc_c, 32)
        if rem == 0 and m >= 1 and 32 * m < self.crc_nb:
            self.buf = tape[(self.crc_addr + m) & 0xFF]
            return True
        return False

    def _crc_done(self, t: int) -> None:
        """The CRC job ends at E_t; with the wire flag crc becomes its transmitted form."""
        c = self.cfg
        if self.crc_wire:
            x = self.crc ^ (M32 if c.inv else 0)
            self.crc = sum(((x >> (31 - i)) & 1) << (16 + i) for i in range(min(c.width(), 16)))
        self.mode = IDLE
        self._end(OK, self.crc_nb, t)

    # ------------------------------------------------------------------ transmit

    def _tx_start(self, d: int) -> None:
        c, v = self.cfg, self.tx_cmd
        self.mode, self.last_job, self.cause, self.count = TX, JOB_SEND, 0, 0
        self.crc = c.crc_start()
        segs = []
        if c.prefix:
            segs.append(("pre", 8 * (c.prep + 1)))
        if c.hdr:
            segs.append(("hdr", 8))
        if c.stream_bits(v):
            segs.append(("dat", c.stream_bits(v)))
        if (v >> 15) & 1 and c.poly32:
            segs.append(("crc", c.width()))
        self.tx_segs, self.tx_seg, self.tx_pos = segs, 0, 0
        if cover.ON:
            nb = c.stream_bits(v)
            cover.hit("LU_send_start")
            if (v >> 15) & 1 and c.poly32:
                cover.hit("LU06f_send_crc_appended")
            if nb >= 8176:
                cover.hit("LU08a_send_ge_8176")
            if nb and (v & 0xFF) + (nb - 1) // 32 > 255:
                cover.hit("TP10c_send_words_wrap")
            if c.ext:
                cover.hit("LU02c_send_ext")
        if c.diff and c.eop:                     # eopl sends L = 1 and no J after it
            self.tx_tail = ["pos"] * c.eop if c.eopl else ["se0"] * c.eop + ["j"]
        else:
            self.tx_tail = []
        self.tx_stf, self.tx_L, self.tx_k = Stuffer(), 1, 0
        self.tx_sym, self.tx_cel = None, 0
        self.tx_nxt, self.tx_alpha = d, 0
        self.mon_at, self.tx_abort, self.req = None, False, None

    def _packet_bit(self) -> Optional[tuple[int, Optional[int]]]:
        """Next packet bit and its stream index (None if not a stream bit); None at the end."""
        c, v = self.cfg, self.tx_cmd
        while self.tx_seg < len(self.tx_segs):
            kind, n = self.tx_segs[self.tx_seg]
            if self.tx_pos == n:
                self.tx_seg, self.tx_pos = self.tx_seg + 1, 0
                continue
            i = self.tx_pos
            self.tx_pos += 1
            if kind == "pre":
                return c.byte_bit(c.prefix, i % 8), None
            if kind == "hdr":
                return c.byte_bit((v >> 16) & 0xFF, i), None
            if kind == "dat":
                return (self.buf >> c.word_pos(i)) & 1, i
            w = self.crc ^ (M32 if c.inv else 0)
            return (w >> (31 - i)) & 1, None
        return None

    def _symbol(self, B: int) -> Optional[PinWrite]:
        """The symbol driven at boundary E_B, or None once the packet and its EOP are done."""
        c = self.cfg
        b: Optional[int] = None
        if self.tx_stf.due(c):
            b = self.tx_stf.stuff_bit(c)
            if cover.ON:
                cover.hit("LU07c_tx_stuff_bit")
                left = self.tx_segs[self.tx_seg:]
                if not left or (len(left) == 1 and self.tx_pos == left[0][1]):
                    cover.hit("LU07d_tx_stuff_after_last_bit")
        else:
            pb = self._packet_bit()
            if pb is not None:
                b, j = pb
                if j is not None:
                    self.crc = crc_step(self.crc, b, c.poly32)
                    nb = c.stream_bits(self.tx_cmd)
                    nw = ((self.tx_cmd & 0xFF) + (j + 1) // 32) & 0xFF   # the next word's address
                    if not c.ext and j % 32 == 31 and j + 1 < nb:
                        self.req = Request(B + 1, nw, False)
                    if c.ext and j % 32 == 15 and j + 17 < nb:   # fetched mid-word
                        self.req = Request(B + 1, ((self.tx_cmd & 0xFF) + (j + 17) // 32) & 0xFF,
                                           False, nxt=True)
                    if c.ext and j % 32 == 31 and j + 1 < nb:
                        assert self.req is None, "the next stream word arrives mid-word"
                        self.buf = self.nxt
        if b is not None:                        # a line bit
            self.tx_stf.push(b, c)
            if c.nrzi:
                if b == 0:
                    self.tx_L ^= 1
            else:
                self.tx_L = b
            if c.abort and not c.diff and c.cells == 1 and not c.txs:
                self.mon_at, self.mon_L, self.mon_k = B + c.S, self.tx_L, self.tx_k
            self.tx_k += 1
            self.tx_sym, self.tx_cel = ("bit", self.tx_L), 0
            return self._cell_write()
        if self.tx_tail:
            s = self.tx_tail.pop(0)
            self.tx_sym, self.tx_cel = (s, 1), 0
            return self._cell_write()
        return None

    def _cell_write(self) -> PinWrite:
        """The pins of the symbol in progress during its cell tx_cel."""
        kind, L = self.tx_sym
        if kind == "se0":
            return self._se0()
        lv = self.cfg.cell(L, self.tx_cel) if kind == "bit" else 1
        return self._drive(lv, ck=self.cfg.pc >> self.tx_cel & 1)

    def _tx_edge(self, t: int, tape: list[int], sync: int, pins: list[PinWrite]) -> bool:
        c = self.cfg
        if not c.txs:
            return self._tx_tick(t, tape, sync, pins)
        # 4.0: the edge of n seen in cycle t makes E_(t+1) a boundary, not one of the start edge's cycle
        n, was, first = (sync >> c.n) & 1, self.tx_kn, self.tx_sym is None
        used = self._tx_tick(t, tape, sync, pins)
        self.tx_nxt = -1
        if not first and (was, n) == ((1, 0) if c.rxpol else (0, 1)):
            self.tx_nxt = t + 1
        self.tx_kn = n
        return used

    def _tx_tick(self, t: int, tape: list[int], sync: int, pins: list[PinWrite]) -> bool:
        c = self.cfg
        if t == self.tx_nxt and self.tx_sym is not None and self.tx_cel + 1 < c.cells:
            self.tx_cel += 1                     # the next cell of the same symbol
            pins.append(self._cell_write())
            self.tx_nxt = t + c.bit_len(self.tx_alpha)
            self.tx_alpha = (self.tx_alpha + c.P_frac) & 0xFF
        elif t == self.tx_nxt:
            sym = None if self.tx_abort else self._symbol(t)
            if sym is None:                      # the idle state; the job ends here
                idle = self._idle()
                if idle:
                    pins.append(idle)
                if self.tx_abort:
                    self._end(MISMATCH, min(self.mon_k, 511), t)
                    cover.hit("LU05_send_MISMATCH")
                else:
                    self._end(OK, 0, t)
                    cover.hit("LU05_send_OK")
                self.mode, self.req, self.mon_at = IDLE, None, None
                return False
            pins.append(sym)
            self.tx_nxt = t + c.bit_len(self.tx_alpha)
            self.tx_alpha = (self.tx_alpha + c.P_frac) & 0xFF
        if self.mon_at is not None and t == self.mon_at:
            self.mon_at = None
            if ((sync >> c.r) & 1) != self.mon_L:
                self.tx_abort = True
        if self.req is not None and owner_cycle(t, self.owner) and t >= self.req.earliest + self.lag:
            if self.req.nxt:
                self.nxt = tape[self.req.addr]
            else:
                self.buf = tape[self.req.addr]
            self.req = None
            return True
        return False

    # ------------------------------------------------------------------ receive

    def _arm_edge(self, t: int, sync: int) -> None:
        c = self.cfg
        x, se0 = self._line(sync)
        k_need = max(1, c.idle_min * c.rx_period)
        # An external-clock receive starts at once (no start bit on a clocked bus)
        if c.rxs == 2 or (x == 0 and self.idle_run >= k_need):
            self._rx_start(t, x, (sync >> c.n) & 1)
            return
        self.idle_run = self.idle_run + 1 if (x == 1 and not se0) else 0

    def _rx_start(self, t0: int, x: int, nl: int = 0) -> None:
        c = self.cfg
        if cover.ON:
            if c.rxs == 1:
                cover.hit("LU03a_rx_cell_decoder")
                if c.S <= 1:
                    cover.hit("LU03s_rx_cell_S_le_1")
                if c.both:
                    cover.hit("LU03b_rx_cell_both")
            elif c.rxs == 2:
                cover.hit("LU04a_rx_ext_clock")
                if c.rxpol:
                    cover.hit("LU04p_rx_ext_clock_falling")
            else:
                cover.hit("LU_rx_bit_timer")
            if c.long:
                cover.hit("LU08c_rx_long")
        self.rx_el, self.k_prev, self.pb = (c.S if c.rxs == 1 else 1), nl, 0
        self.mode, self.last_job, self.cause, self.count = RX, JOB_RECV, 0, 0
        self.crc = c.crc_start()
        self.rx_t0, self.rx_alpha = t0, 0
        self.rx_nxt = t0 + c.rx_period
        self.rx_sample = t0 + c.S
        self.x_prev, self.ref = x, 1
        self.rx_stf = Stuffer()
        self.hunt, self.decoded, self.storing = bool(c.sync_skip), False, True
        self.noted, self.eop_s, self.finishing, self.req = OK, None, False, None
        self.req2 = None
        self.buf = 0

    def _rx_edge(self, t: int, sync: int, sync_h: int) -> tuple[Optional[tuple[int, int]], bool]:
        c = self.cfg
        rx_view = self._receive_view(sync)
        tw: Optional[tuple[int, int]] = None
        used = False
        if self.req is not None and owner_cycle(t, self.owner) and t >= self.req.earliest + self.lag:
            tw, used = (self.req.addr, self.req.data), True   # the handed-over word
            self.req = None
            if self.req2 is not None:            # v3.4: then the part word, in the next slot
                self.req, self.req2 = self.req2, None
                self.req.earliest = max(self.req.earliest, t + 1)
                self.nxt = self.req.data         # (the RTL hands it to its next-word register)
                return tw, used
            if self.finishing:
                self.mode, self.finishing = IDLE, False
                return tw, used
        if self.finishing:
            return tw, used
        x, se0 = self._line(sync)
        nl = (sync >> c.n) & 1
        if self.eop_s is not None:               # waiting for the end of SE0
            if se0 and t == self.eop_s + 255:
                cover.hit("LU09_eop_wait_255")
            if not se0 or t == self.eop_s + 255:
                self._eop_end(t, idle=(x == 1 and nl == 0))
            self.x_prev, self.k_prev = x, nl
            return tw, used
        x, se0 = self._line(rx_view)
        if c.rxs in (1, 2):                      # cell decoder or external clock
            both = c.rxs == 1 and c.both         # (the early sample matters to the decoder)
            xh = self._line(sync_h)[0] if both else x
            e1 = both and xh != self.x_prev      # an edge in the first half of the tick
            e2 = (x != xh) if both else (x != self.x_prev)
            if c.rxs == 1:                       # an edge S or more (half) ticks after the last
                strobe = (e1 or e2) and self.rx_el + (1 if (e1 or not both) else 2) >= c.S
            else:                                # an edge of n of the chosen polarity
                strobe = (self.k_prev, nl) == ((1, 0) if c.rxpol else (0, 1))
            # (or at the counter's saturation: 1.5 P passes it when P > 2,728)
            silent = not strobe and self.decoded and (self.rx_el >= c.sil or self.rx_el >= 0xFFD)
            if strobe:
                self.rx_el = 1 if (c.rxs == 1 and e1) else 0
            elif self.rx_el < 0xFFD:             # saturates as the RTL
                self.rx_el += 2 if both else 1
            self.x_prev, self.k_prev = x, nl
            lvl = xh if e1 else x                # the level after the accepted edge
            if strobe:                           # (may meet a buffer write: it takes the full
                if used:                         #  word, then the bit starts the next one)
                    cover.hit("LU17_strobe_meets_write")
                self._sample(t, lvl, se0)
            elif silent:
                cover.hit("LU_rx_silence_end")
                if self.rx_el < c.sil:
                    self.cap_ends += 1           # (coverage only: test/line counts these)
                    cover.hit("LU15_silence_at_el_cap")
                self._eop_end(t)
            return tw, used
        if x != self.x_prev and (not c.fall or x == 0):          # resync boundary
            self.rx_alpha = 0
            self.rx_nxt = t + c.rx_period
            self.rx_sample = t + c.S
        elif t == self.rx_nxt:                                   # timed boundary
            self.rx_alpha = (self.rx_alpha + c.P_frac) & 0xFF
            self.rx_nxt = t + c.rx_period + ((self.rx_alpha + c.P_frac) >> 8)
            self.rx_sample = t + c.S
        self.x_prev = x
        if self.rx_sample == t:
            assert not used or c.fast_rx, "with S >= 4 a sample cannot meet a buffer write"
            self.rx_sample = None
            self._sample(t, x, se0)
        return tw, used

    def _sample(self, t: int, x: int, se0: bool) -> None:
        c = self.cfg
        if se0:                                  # 1. end of packet
            self.eop_s = t
            return
        if not self.storing:
            return
        if c.rxs == 1:                           # 2. decode (the level after a mid-bit edge)
            b = x ^ c.rxpol
        elif c.nrzi:
            b = 1 if x == self.ref else 0
            self.ref = x
        else:
            b = x
        pb, self.pb = self.pb, b
        self.decoded = True
        if self.rx_stf.due(c):                   # 3. destuff
            if b == self.rx_stf.stuff_bit(c):
                self.rx_stf.push(b, c)
                cover.hit("LU07a_rx_stuff_dropped")
                return
            cover.hit("LU07b_rx_stuff_violation")
            if c.diff:
                self.noted, self.storing = STUFF, False
            else:
                self._finish(VIOL, self.count, t)
            return
        self.rx_stf.push(b, c)
        if self.hunt:                            # 4. sync pattern (decoder: two 1s, an SFD)
            if b == 1 and (c.rxs != 1 or pb == 1):
                self.hunt = False
            return
        n = self.count                           # 5. store
        self.buf |= b << c.word_pos(n)
        if not c.hdr or n >= 8:
            self.crc = crc_step(self.crc, b, c.poly32)
        self.count = n + 1
        if self.count % 32 == 0:
            # The word and its address are handed over now and the buffer starts the next
            # word, so a bit that arrives before the owner's write slot cannot touch it
            assert self.req is None, "a receive word completes while the last one is unwritten"
            if cover.ON and self.rx_addr + self.count // 32 - 1 > 255:
                cover.hit("TP10d_recv_words_wrap")
            self.req = Request(t + 1, (self.rx_addr + self.count // 32 - 1) & 0xFF, True,
                               data=self.buf)
            self.nxt, self.buf = self.buf, 0     # (the RTL holds it in the next-word register)
        if self.count == self.rx_limit:
            if c.diff:
                self.noted, self.storing = FULL, False
            else:
                self._finish(FULL, self.count, t)

    def _eop_end(self, e: int, *, idle: bool = False) -> None:
        if self.hunt and not self.decoded:
            self._finish(SE0, min(e - self.rx_t0, 255), e)
        elif self.hunt:
            self._finish(NOSYNC, 0, e)
        else:
            cause = VIOL if self.cfg.fast_rx and self.noted == OK and not idle else self.noted
            self._finish(cause, self.count, e)

    def _finish(self, cause: int, count: int, e: int) -> None:
        """The job ends at E_e; a last word, if any, goes in the first owner cycle > e."""
        if cover.ON:
            cover.hit(f"LU05_recv_{('OK', 'VIOL', 'SE0', 'STUFF', 'FULL', 'NOSYNC')[cause]}")
            if self.req is not None and cause == FULL and not self.cfg.diff:
                cover.hit("LU01f_limit_at_handover")     # the word completes the limit
            elif self.req is not None:           # v3.4 (the model's j_wx): a handed-over word still unwritten
                cover.hit("LU01_end_within_write_latency")
                last = cause not in (SE0, NOSYNC) and self.count % 32
                cover.hit("LU01b_two_words_due" if last else "LU01a_no_bit_after_word")
            if self.count >= 8176:
                cover.hit("LU08b_recv_ge_8176")
            if self.cfg.rxs:
                cover.hit(f"LU_recv_end_rxs{self.cfg.rxs}")
        self._end(cause, count, e)
        self.eop_s = None
        self.rx_sample = None
        if cause not in (SE0, NOSYNC) and self.count % 32:
            part = Request(e + 1, (self.rx_addr + (self.count - 1) // 32) & 0xFF, True,
                           data=self.buf)
            if self.req is None:
                self.req = part
                self.nxt, self.buf = self.buf, 0
            else:
                # v3.4 (§6.6 Finish): the receive ended before a completed word's write; that
                # word goes first, and the part word after it, in the owner's next slot
                self.req2 = part
        if self.req is not None:
            self.req.earliest = max(self.req.earliest, e + 1)
            self.finishing = True
        else:
            self.mode = IDLE
