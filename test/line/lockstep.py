#!/usr/bin/env python3
"""Lockstep vectors for src/esc_line.v: random stimulus on the ISS line unit
(sw/esciss/line.py), written as one line per edge for tb_line.v to replay (run.py).

    python lockstep.py SEED EDGES OUTDIR

Writes OUTDIR/tape.hex (initial tape) and OUTDIR/vec.txt, one line per edge t:

  inputs   now view owns start kill stop op opctx opv lret halt ewe eaddr edata
  expected owned owner conf claimed engaged busy status e mode flto fltc
           port pwe paddr pwdata w0 w1 w2 rel drv dval doe

all hex. op: 0 none, 1 SEND, 2 OFF, 3 RECV, 4 CRC, 5 CONFIG. The stimulus follows the
core's rules: a context commits only in its slot, LINE and SEND only when they would
COMPLETE, a CONFIG fault becomes an owner fault at that edge, retirement at the deadline,
tape writes from elsewhere only in cycles the unit leaves free.
"""
import random
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "sw"))
from esciss.line import (LineUnit, Cfg, crc_step, IDLE, CFG, PEND, TX, ARM, RX, CRC,  # noqa: E402
                         OP_OFF, OP_RECV, OP_CRC, OP_CONFIG, FULL)

M32 = 0xFFFFFFFF


def rand_ext(rng, w2, w3=None, w4=None):
    """v1.6: set ext in W2, with W3 and W4 random unless given."""
    return (w2 | 1 << 25, rng.getrandbits(32) if w3 is None else w3,
            rng.getrandbits(32) if w4 is None else w4)


def rand_cfg(rng, force=None):
    """(w0, w1, w2, w3, w4) from a profile (`force`: always that one; without it the
    random stream is the same as before forced runs existed)."""
    prof = force or rng.choice(["usb", "usb", "can", "can", "rand", "rand", "rand", "bad",
                       "eth", "spi", "pulse", "xrand", "xrand"])
    canmon = prof == "canmon"                # (forced only) can with S = P - 1, F = 0
    longp = prof in ("rxlongc", "rxlongk")   # (forced only) v3 receive, 1.5 P past el's 4,093
    if longp:
        prof = "rxcell" if prof == "rxlongc" else "rxclk"
    fullp = prof == "rxfull"                 # (forced only) v3 long receive filled to its limit
    if fullp:
        prof = rng.choice(["rxcell", "rxclk"])
    if canmon:
        prof = "can"
    if prof == "usbfs":
        d, n = rng.sample(range(8), 2)
        w0 = (d | n << 3 | 1 << 9 | 1 << 10 | 1 << 11 | 6 << 12 | 2 << 16
              | 1 << 19 | 1 << 20 | 0x80 << 24)
        w1 = 2 | 2 << 20
        w2 = 1 << 16 | 1 << 17 | 1 << 18 | 1 << 21 | 1 << 25
        return w0, w1, w2, 1 | 3 << 11, 3 << 21 | 0x8005
    if prof == "eth":                          # 10BASE-T: Manchester half-bits, CRC-32, TP_IDL
        d, n = rng.sample(range(8), 2)
        w0 = (d | n << 3 | 1 << 9 | 1 << 11 | rng.choice([1, 3]) << 16 | rng.randint(0, 1) << 18
              | 1 << 20 | rng.choice([0x55, 0x55, 0]) << 24)
        w1 = rng.choice([2, 2, 3, 4]) | rng.choice([0, 0, 128]) << 12 | rng.randint(0, 15) << 20
        w2, w3, w4 = rand_ext(rng, 0x1DB7 | 1 << 16 | 1 << 17 | rng.randint(0, 1) << 18,
                              1 | 0b01 << 3 | 0b10 << 11,
                              0x04C1 | rng.choice([6, 6, 0, rng.randint(0, 7)]) << 16 | 1 << 19)
        return w0, w1, w2, w3, w4
    if prof in ("rxcell", "rxclk"):            # v3 S-D receive (forced only)
        r, n = rng.sample(range(8), 2)
        w0 = (r << 6 | n << 3 | (rng.randint(0, 1) if prof == "rxclk" else 0) << 10 | rng.randint(0, 1) << 11
              | rng.choice([0, 0, 0, 5, 6]) << 12 | rng.randint(0, 1) << 15 | rng.randint(0, 1) << 19
              | rng.choice([0, 0, rng.randint(0, 255)]) << 24)
        P = rng.choice([4, 5, 6, 8, 10, 16]) if rng.random() < 0.9 else rng.randint(2, 40)
        if longp or (not fullp and rng.random() < 0.04):
            P = rng.randint(2729 if longp else 2700, 4095)   # 1.5 P near or past el's 4,093
        if fullp:
            P = rng.choice([4, 5, 6, 8])       # short bits: 8,192 of them fit a run
        both = int(prof == "rxcell" and rng.random() < 0.4)   # P and S then count half ticks
        S = max(1, min(P - 1, round(0.75 * P) + rng.choice([0, 0, -1, 1])))
        if rng.random() < 0.05:
            S = rng.randint(0, P + 2)          # the mask point anywhere, now and then
        w1 = P | rng.choice([0, 0, rng.randint(0, 255)]) << 12 | S << 20
        cells = 1 if prof == "rxcell" else 0   # (W3[2:0] = cells - 1)
        if rng.random() < 0.05:
            cells = rng.randint(0, 7)          # a coding the receiver refuses, now and then
        w3 = cells | 0b01 << 3 | 0b10 << 11 | (rng.getrandbits(10) << 19 if rng.random() < 0.3 else 0)
        w4 = (rng.choice([0x04C1, 0, rng.getrandbits(16)]) | rng.randint(0, 7) << 16
              | (1 if prof == "rxcell" else 2) << 21 | rng.randint(0, 1) << 23
              | (both if prof == "rxcell" else rng.randint(0, 1)) << 24 | rng.choice([0, 0, 1]) << 25)
        if fullp:
            w4 |= 1 << 25                      # long: the limit counts 256 bits
        w2, w3, w4 = rand_ext(rng, rng.choice([0x1DB7, 0x8005, 0, rng.getrandbits(16)])
                              | rng.randint(0, 3) << 16 | rng.randint(0, 1) << 18
                              | rng.choice([0, 0, 0, 1, 2]) << 21, w3, w4)   # short idle minimum
        return w0, w1, w2, w3, w4
    if prof == "spi":                          # clocked: data on d, the clock pattern on n
        d, n = rng.sample(range(8), 2)
        w0 = (d | n << 3 | 1 << 9 | rng.randint(0, 1) << 11 | rng.randint(0, 1) << 18 | 1 << 20
              | rng.choice([0, 0, rng.randint(0, 255)]) << 24)
        w1 = rng.choice([2, 2, 3, 5]) | rng.choice([0, 0, rng.randint(0, 255)]) << 12
        cells = rng.choice([2, 2, 4])
        pc = rng.choice([0b10, 0b01, 0b1100, 0b0011]) & ((1 << cells) - 1)
        w3 = ((cells - 1) | (0 if cells == 2 else 0) << 3 | ((1 << cells) - 1) << 11 | 1 << 19
              | pc << 20 | rng.randint(0, 1) << 28)
        w2, w3, w4 = rand_ext(rng, rng.choice([0, 0x8005]) | rng.randint(0, 3) << 16, w3,
                              rng.randint(0, 0xFFFF))
        return w0, w1, w2, w3, w4
    if prof == "pulse":                        # pulse-width codes (WS2812, DShot): cells 3..8
        d, r = rng.sample(range(8), 2)
        w0 = d | r << 6 | rng.randint(0, 1) << 11 | rng.randint(0, 1) << 18 | 1 << 20
        cells = rng.randint(3, 8)
        hi0, hi1 = rng.randint(1, cells - 1), rng.randint(1, cells - 1)
        w3 = (cells - 1) | ((1 << hi0) - 1) << 3 | ((1 << hi1) - 1) << 11
        w1 = rng.choice([2, 3, 8, 13, 20]) | rng.choice([0, rng.randint(0, 255)]) << 12 | 5 << 20
        w2, w3, w4 = rand_ext(rng, 0, w3, rng.randint(0, 0xFFFF))
        return w0, w1, w2, w3, w4
    if prof == "xrand":                        # any ext configuration
        w0 = rng.getrandbits(32)
        P = rng.choice([2, 2, 3, 4, 8, 9, 16]) if rng.random() < 0.9 else rng.randint(0, 40)
        w1 = P | rng.choice([0, 0, rng.randint(0, 255)]) << 12 | rng.randint(0, 20) << 20
        w2, w3, w4 = rand_ext(rng, rng.getrandbits(25))
        if rng.random() < 0.3:
            w2 &= ~0xFFFF
            w4 &= ~0xFFFF
        return w0, w1, w2, w3, w4
    P = rng.choice([8, 8, 9, 10, 12, 16, 16, 20, 33]) if rng.random() < 0.9 else rng.randint(8, 70)
    F = rng.choice([0, 0, rng.randint(0, 255), 255, 128])
    S = rng.randint(4, P - 1)
    if canmon:                                 # the monitor samples in the cycle before a boundary
        S, F = P - 1, 0
    if prof == "usb":
        d, n = rng.sample(range(8), 2)
        w0 = (d | n << 3 | 1 << 9 | 1 << 10 | 1 << 11 | 6 << 12 | rng.randint(0, 3) << 16
              | rng.randint(0, 1) << 18 | rng.randint(0, 1) << 19 | 1 << 20
              | rng.choice([0x80, 0x80, 0, rng.randint(0, 255)]) << 24)
        w2 = (rng.choice([0x8005, 0x2800, 0x8005]) | 1 << 16 | 1 << 17 | rng.randint(0, 1) << 18
              | rng.randint(0, 1) << 19 | rng.randint(0, 1) << 21)
    elif prof == "can":
        d, r = rng.sample(range(8), 2)
        w0 = (d | r << 6 | rng.randint(0, 1) << 11 | 5 << 12 | 1 << 15 | 1 << 18
              | rng.randint(0, 1) << 19 | 1 << 20)
        w2 = (0x8B32 | 1 << 19 | 1 << 20 | rng.randint(0, 11) << 21 | rng.randint(0, 1) << 18)
    else:
        w0 = rng.getrandbits(32)
        w2 = rng.getrandbits(32) & ~(1 << 25)   # (ext: the xrand profile)
        if rng.random() < 0.3:
            w2 &= ~0xFFFF                      # poly 0
        if rng.random() < 0.5:
            w2 &= ~(0xF << 21)
    w1 = P | F << 12 | S << 20
    if prof == "bad":
        w1 = rng.choice([rng.randint(0, 7) | 5 << 20, 10 | 10 << 20, 10 | 3 << 20,
                         10 | 11 << 20 | rng.getrandbits(8) << 12])
    return w0, w1, w2, rng.getrandbits(32), rng.getrandbits(32)


class Line:
    """The owner's logical input view, tick by tick: idle, noise, encoded packets, or the
    unit's own pins read back."""

    def __init__(self, rng):
        self.rng = rng
        self.segs = []          # [(ticks, view)]
        self.left = 0
        self.cur = 0xFF
        self.loop = False
        self.flip = 0.0
        self.full = False       # (the rxfull profile) packets long enough to fill a long receive

    def _emit(self, ticks, v):
        if ticks > 0:
            self.segs.append((2 * ticks, v & 0xFF))     # (segments count half ticks)

    def _emit_h(self, halves, v):
        """v3: a segment of half ticks (an edge between two clock edges)."""
        if halves > 0:
            self.segs.append((halves, v & 0xFF))

    def plan(self, cfg: Cfg, configured: bool):
        rng = self.rng
        self.loop = False
        self.flip = rng.choice([0.0, 0.0, 0.0, 0.003, 0.03])
        k = rng.random()
        base = 0xFF
        if not configured or k < 0.12:
            for _ in range(rng.randint(1, 12)):
                self._emit(rng.randint(1, 3 * max(8, cfg.P_int)), rng.getrandbits(8) | (base if rng.random() < 0.3 else 0))
            return
        if k < 0.25:
            self.loop = True
            self._emit(rng.randint(50, 2000), base)
            return
        if k < 0.32:
            self._emit(rng.randint(1, 300), base)
            return
        self._packet(cfg)

    def _level(self, cfg, L, se0=False):
        v = 0xFF
        if cfg.diff:
            v &= ~(1 << cfg.d) & ~(1 << cfg.n)
            if not se0:
                v |= (L << cfg.d) | ((L ^ 1) << cfg.n)
        else:
            v &= ~(1 << cfg.r)
            v |= L << cfg.r
        if self.rng.random() < 0.1:
            others = ~((1 << cfg.d) | (1 << cfg.n) | (1 << cfg.r)) & 0xFF
            v = (v & ~others) | (self.rng.getrandbits(8) & others)
        return v

    def _packet(self, cfg: Cfg):
        rng = self.rng
        P = max(1, cfg.rx_period) + cfg.P_frac / 256
        P *= 1 + rng.choice([0, 0, rng.uniform(-0.05, 0.05)])
        jit = rng.choice([0, 0, 1])
        self._emit(rng.randint(1, max(2, cfg.idle_min * cfg.rx_period + rng.randint(-3, 20))), self._level(cfg, 1))
        bits = []
        if cfg.sync_skip and cfg.rxs == 1:      # v3: an 802.3-style preamble, then 1 1
            bits += [1, 0] * rng.randint(0, 9) + [1, 1]
        elif cfg.sync_skip:
            bits += [0] * rng.randint(0, 9) + [1]
        nb = rng.choice([0, 1, 7, 8, 16, 31, 32, 33, 64, 72, rng.randint(0, 300)])
        if self.full:
            nb = rng.choice([200, 300, 520, 8300])
        data = [rng.getrandbits(1) for _ in range(nb)]
        if rng.random() < 0.5 and cfg.poly32:
            crc = cfg.crc_start()
            start = 8 if cfg.hdr else 0
            for b in data[start:]:
                crc = crc_step(crc, b, cfg.poly32)
            w = cfg.width()
            x = crc ^ (M32 if cfg.inv else 0)
            data += [(x >> (31 - i)) & 1 for i in range(w)]
        bits += data
        # stuffing
        line, run, rb = [], 0, 0
        for b in bits:
            line.append(b)
            if cfg.any:
                run, rb = (run + 1, rb) if (run and b == rb) else (1, b)
            else:
                run = run + 1 if b else 0
            if cfg.N and run >= cfg.N and rng.random() > 0.01:
                sb = (rb ^ 1) if cfg.any else 0
                line.append(sb)
                if cfg.any:
                    run, rb = 1, sb
                else:
                    run = 0
        if not cfg.diff and rng.random() < 0.6:
            line += [1] * rng.randint(1, 12)       # CAN-style end by violation
        if rng.random() < 0.03:
            line = line[:rng.randint(0, len(line))]
        if cfg.rxs in (1, 2):                   # v3: two half-bit cells per bit
            t = 0.0
            for b in line:
                if cfg.rxs == 1:                # Manchester: the level after mid-bit = b ^ rxpol
                    halves = [(b ^ cfg.rxpol ^ 1, None), (b ^ cfg.rxpol, None)]
                else:                           # a clock on n, its active edge mid-bit
                    act = cfg.rxpol ^ 1
                    halves = [(b, act ^ 1), (b, act)]
                hb = cfg.rxs == 1 and cfg.both   # durations in half ticks
                emit = self._emit_h if hb else self._emit
                for lv, ck in halves:
                    t2 = t + P / 2
                    n = int(round(t2)) - int(round(t)) + (rng.randint(-jit, jit) if jit else 0)
                    v = self._level(cfg, lv)
                    if ck is not None:
                        v = (v & ~(1 << cfg.n)) | (ck << cfg.n)
                    emit(max(1, n), v)
                    if rng.random() < 0.004:
                        emit(1, v ^ (1 << cfg.r))
                    t = t2
            self._emit(rng.randint(1, max(2, int(3 * P))), self._level(cfg, 1))
            return
        L = 1
        t = 0.0
        for b in line:
            if cfg.nrzi:
                if b == 0:
                    L ^= 1
            else:
                L = b
            t2 = t + P
            n = int(round(t2)) - int(round(t)) + (rng.randint(-jit, jit) if jit else 0)
            self._emit(max(1, n), self._level(cfg, L))
            if rng.random() < 0.004:
                self._emit(1, self._level(cfg, L ^ 1))
            t = t2
        if cfg.diff:
            self._emit(rng.choice([1, 2, int(2 * P), int(2 * P), rng.randint(1, 400)]), self._level(cfg, 0, se0=True))
            self._emit(rng.randint(1, int(3 * P)), self._level(cfg, 1))
        else:
            self._emit(rng.randint(1, 40), self._level(cfg, 1))

    def _half(self, cfg, configured):
        if self.left == 0:
            if not self.segs:
                self.plan(cfg, configured)
            if self.segs:
                self.left, self.cur = self.segs.pop(0)
            else:
                self.left, self.cur = 2, 0xFF
        self.left -= 1
        return self.cur

    def tick(self, cfg, configured, pins_val, pins_oe, claimed, tx=False):
        """(view half a tick early, view) for one tick."""
        vh = self._half(cfg, configured)
        v = self._half(cfg, configured)
        if self.loop or tx:
            lv = (pins_val & pins_oe) | (~pins_oe & 0xFF)
            v = (v & ~claimed) | (lv & claimed)
            if cfg.r is not None and not cfg.diff:
                r = cfg.r
                src = (lv >> cfg.d) & 1
                if self.rng.random() < self.flip:
                    src ^= 1
                v = (v & ~(1 << r)) | (src << r)
            vh = v                              # (the unit's own pins change only at edges)
        return vh & 0xFF, v & 0xFF


def scheduled_addr(lu: LineUnit, t: int):
    if lu.mode == CFG:
        return (lu.cfg_addr + len(lu.cfg_words)) & 0xFF, False
    if lu.mode == CRC:
        return (lu.crc_addr + (t - lu.crc_c) // 32) & 0xFF, False
    return lu.req.addr, lu.req.write


def main():
    seed, edges, out = int(sys.argv[1]), int(sys.argv[2]), Path(sys.argv[3])
    force = sys.argv[4] if len(sys.argv) > 4 else None    # a profile for every config block
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    tape = [rng.getrandbits(32) for _ in range(256)]
    lu = LineUnit()
    line = Line(rng)
    line.full = force == "rxfull"
    owns = 0xFF if rng.random() < 0.7 else rng.getrandbits(8)
    pending = []                 # deadlines of the owner's queued LINE entries
    pval = poe = 0               # the owner's logical pin state, as the unit leaves it
    now = 0
    stats = {}
    cap_seen = 0                 # LineUnit.cap_ends at the last count

    def st(k, n=1):
        stats[k] = stats.get(k, 0) + n

    # config blocks in the tape: refreshed now and then
    def new_cfg_block():
        a = rng.randint(0, 255)
        w = rand_cfg(rng, force)
        for i in range(5):
            tape[(a + i) & 0xFF] = w[i]
        return a

    cfg_blocks = [new_cfg_block() for _ in range(6)]
    (out / "tape.hex").write_text("".join(f"{w:08x}\n" for w in tape))
    rate = rng.choice([0.05, 0.2, 0.6])
    lines = []
    for t in range(edges):
        tm = now
        start = kill = stop = 0
        op = opctx = opv = 0
        lret = halt = 0
        ewe = eaddr = edata = 0

        # ---- expected state during cycle t
        acc = lu.access_scheduled(tm)
        flt = lu.config_fault(tm, lambda j: (owns >> j) & 1) if lu.owner is not None else None
        paddr, pwe = scheduled_addr(lu, tm) if acc else (0, False)
        # v3: a receive write takes the word handed over when it completed
        wsrc = lu.req.data if (lu.req is not None and lu.req.write) else lu.buf
        pwdata = wsrc if (acc and pwe) else 0
        exp_state = (int(lu.owner is not None), lu.owner or 0, int(lu.configured), lu.claimed,
                     int(lu.engaged()), int(lu.busy()), lu.status(), lu.e, lu.mode,
                     int(flt == "OWNER"), int(flt == "CONFIG"), int(acc), int(pwe), paddr, pwdata,
                     lu.cfg.w0, lu.cfg.w1, lu.cfg.w2, lu.cfg.w3, lu.cfg.w4)

        # ---- inputs
        r = rng.random()
        if force == "rxfull" and lu.mode in (ARM, RX):
            r = 1.0                  # (rxfull) a long receive runs to its end: no start or stop
        if r < 0.00002:
            start = 1
        elif r < 0.00006:
            stop = kill = 1
        elif lu.owner is not None and r < 0.00010:
            kill = 1
        if flt is not None:
            kill = 1
        commit_k = (tm - 3) % 4
        if not (start or kill):
            mode = lu.mode
            engaged = lu.engaged()
            mine = lu.owner == commit_k
            # an owner slot with the unit free: act now and then, as firmware does; an armed
            # receiver is mostly left to find its packet
            act = rng.random() < (rate * 0.02 if mode == ARM else rate)
            if force == "rxfull" and mode in (ARM, RX):
                act = False          # (rxfull) nor any op
            if act and not engaged and (lu.owner is None or mine) and (
                    not lu.configured or rng.random() < 0.04):
                op = 5
                opv = (OP_CONFIG << 28) | rng.getrandbits(20) << 8 | rng.choice(cfg_blocks)
            elif act and mine and rng.random() < 0.03:
                op = 2
                opv = (OP_OFF << 28) | rng.getrandbits(24)
            elif act and mine and not engaged and rng.random() < 0.02:
                halt = 1
            elif act and mine and lu.configured and not engaged:
                k = rng.choices(["recv", "send", "crc"], weights=[5, 4, 1])[0]
                if k == "recv":
                    op = 3
                    opv = (OP_RECV << 28) | rng.getrandbits(13) | rng.getrandbits(15) << 13
                    if rng.random() < 0.5:
                        opv = (opv & ~0x1F00) | rng.choice([1, 2, 4, 8, 9, 31, 0]) << 8
                    if force == "rxfull":   # 256 or 512 bits, or 0: the most, 8,192
                        opv = (opv & ~0x1F00) | rng.choice([1, 1, 2, 0, 0]) << 8
                elif k == "crc":
                    op = 4
                    nb = rng.choice([0, 1, 5, 16, 31, 32, 33, 64, 255, rng.randint(0, 255)])
                    opv = (OP_CRC << 28) | rng.getrandbits(8) | nb << 8 | rng.getrandbits(12) << 16
                elif lu.cfg.tx_pins:
                    dmin = max([tm + 1] + [p + 1 for p in pending])
                    d = dmin + rng.choice([0, 0, 1, 3, rng.randint(0, 60), rng.randint(0, 400)])
                    if len(pending) < 4:
                        op = 1
                        nb = rng.choice([0, 0, 1, 8, 16, 31, 32, 33, 63, 64, 65, 127,
                                         rng.randint(0, 127)])
                        if lu.cfg.ext and rng.random() < 0.4:
                            nb = rng.choice([15, 16, 17, 47, 48, 49, 128, 160, 200, 300,
                                             rng.randint(0, 700)])
                        opv = (rng.getrandbits(8) | (nb & 0x7F) << 8 | rng.getrandbits(1) << 15
                               | rng.getrandbits(8) << 16 | (nb >> 7) << 24
                               | rng.getrandbits(2) << 30)
                        pending.append(d)
            opctx = commit_k if op else 0
        if pending and pending[0] == tm and not kill and not start:
            lret = 1
        if pending and pending[0] == tm:
            pending.pop(0)
        if kill or start:
            if start or stop or lu.owner is not None:
                pending = []

        if lu.owner is not None:
            view_h, view = line.tick(lu.cfg, lu.configured, pval, poe, lu.claimed,
                                     lu.mode in (PEND, TX))
        else:
            view = rng.getrandbits(8)
            view_h = view

        # ---- step the ISS
        tw = None
        pins = []
        if start:
            lu = LineUnit()
            cap_seen = 0
            pval = poe = 0
        elif stop:
            lu._abort()
            lu._unconfigure()
            poe = 0
        else:
            opt = None
            if op == 1:
                opt = ("SEND", opv, commit_k)
            elif op:
                opt = ("LINE", opv, commit_k)
            pins, tw, _ = lu.step(tm, tape, view, owner_faulted=bool(kill), op=opt,
                                  line_retired=bool(lret), halt_completed=bool(halt),
                                  sync_h=view_h)
            if kill:
                poe = 0
        rel = drv = dval = doe = 0
        for w in pins:
            if w.val is None:
                rel |= w.mask
                poe &= ~w.mask
            else:
                drv |= w.mask
                dval |= w.val & w.mask
                doe = 1 if w.oe else 0
                pval = (pval & ~w.mask) | (w.val & w.mask)
                poe = (poe & ~w.mask) | (w.oe & w.mask)
        if tw is not None:
            if stop:
                tw = None
            else:
                a, w = tw
                tape[a] = w
                st("rx_write")
        # tape writes from elsewhere, in cycles the unit leaves free
        commit_read = op in (1, 4, 5)
        if not acc and not commit_read and rng.random() < 0.03:
            ea = rng.getrandbits(8)
            if all((ea - b) & 0xFF > 4 for b in cfg_blocks):      # keep the config blocks
                ewe, eaddr, edata = 1, ea, rng.getrandbits(32)
                tape[eaddr] = edata
        if not start:
            st(f"mode{exp_state[8]}")
            if lu.mode == IDLE and exp_state[8] in (TX, RX, CRC, CFG):
                st(f"end{exp_state[8]}_cause{lu.cause}")
                if exp_state[8] == RX and lu.cfg.rxs:           # v3: the new strobe sources
                    st(f"rxs{lu.cfg.rxs}_jobs")
                    st(f"rxs{lu.cfg.rxs}_bits", lu.count)
                    if lu.cfg.rxs == 1 and lu.cfg.both:
                        st("both_jobs")
                        st("both_bits", lu.count)
                    if lu.cap_ends != cap_seen:                # ended by silence at el's cap
                        st("sil_cap")
                        cap_seen = lu.cap_ends
                if exp_state[8] == RX and lu.cfg.long and lu.cause == FULL:
                    st("long_full")                            # v3: a long receive filled
                    if lu.rx_limit in (256, 8192):             # RECV's limit field 1 or 0
                        st(f"long_full_{lu.rx_limit}")
        lines.append(" ".join(f"{x:x}" for x in (
            tm & M32, view, owns, start, kill, stop, op, opctx, opv & 0x3FFFFFFF, lret, halt,
            ewe, eaddr, edata) + exp_state + (rel, drv, dval, doe, view_h)))
        now = 0 if start else now + 1
    (out / "vec.txt").write_text("\n".join(lines) + "\n")
    print(" ".join(f"{k}={v}" for k, v in sorted(stats.items())))


if __name__ == "__main__":
    main()
