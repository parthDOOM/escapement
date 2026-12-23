"""An HD44780U character LCD controller on a 4-bit bus (the chip is the MPU), written from
Hitachi, *HD44780U (LCD-II) Dot Matrix Liquid Crystal Display Controller/Driver*,
ADE-207-272(Z), Rev. 0.0, September 1999: "Interfacing to the MPU" (4-bit transfers, high
nibble first, two transfers for the busy flag too), the busy flag and address counter
(Figure 10: tADD), Table 6 (the instructions and their execution times), "Initializing by
Instruction" (Figure 24, 4-bit interface), and the bus timing characteristics at VCC 2.7 to
4.5 V (the stricter of the two tables, so any supply is covered).

Pins: RS, R/W and E from the MPU, DB4 to DB7 both ways (the LCD drives them while E is high
in a read). DB0 to DB3 are not wired.

Timing it checks (write and read operation tables, Figures 25 and 26):
  * E: high 450 ns at least (PWEH), 1000 ns at least from one rise to the next (tcycE);
  * RS and R/W set 60 ns before E rises (tAS), held 20 ns after it falls (tAH: a change in
    the falling edge's own tick is no hold at all), and not changed while E is high;
  * a write's DB4 to DB7 set 195 ns before E falls (tDSW) and held 10 ns after it (tH; at the
    chip's ticks, no change in the falling edge's own tick);
  * nothing but the busy flag read while busy (Table 6's times, scaled by the oscillator:
    37 us and 1.52 ms at 270 kHz), and no instruction or data access within tADD (1.5 clock
    periods) of the busy flag turning off, while the address counter is not yet updated;
  * initialization by instruction: the first transfer 40 ms after VCC rose to 2.7 V at least,
    0011 three times, 4.1 ms after the first and 100 us after the second at least, no busy flag
    read before the fourth, which is 0010 (4 bits);
  * the two nibbles of a transfer with the same RS and R/W; no function set with DL = 1.
The MPU must not drive DB4 to DB7 while the LCD does: the board reports that fight.

It answers a read `ddr_ns` after E rises (tDDR, 360 ns at most) and holds the data 1 tick
after E falls (tDHR 5 ns). `fosc_khz` (190 to 350) sets the execution times; `powered_ns` is
how long VCC has been up at tick 0.

`ddram` maps each display address to its character code (None until written or cleared),
`cgram` the 64 character generator bytes, `log` every instruction and data transfer as
(RS, R/W, byte), `errors()` every violation.
"""

from __future__ import annotations


from .board import Device


class Hd44780(Device):
    def __init__(self, rs: int, rw: int, e: int, d4: int, tick_ns: float, fosc_khz: float = 270.0,
                 ddr_ns: float = 200.0, powered_ns: float = 40e6):
        self.rs, self.rw, self.e, self.d4, self.tick = rs, rw, e, d4, tick_ns
        self.dmask = 0xF << d4
        self.scale = 270.0 / fosc_khz
        self.t_add = 1.5e6 / fosc_khz                  # ns
        self.ddr = max(1, round(ddr_ns / tick_ns))
        self.powered = powered_ns
        self.ddram: dict[int, int | None] = {}
        self.cgram: list[int | None] = [None] * 64
        self.log: list[tuple[int, int, int]] = []
        self.violations: list[str] = []
        self.ac, self.cg, self.inc, self.shift_on, self.shift = 0, False, True, False, 0
        self.lines, self.font, self.display = 1, 0, 0
        self.eight = True                              # 8-bit transfers until 0010
        self.init: list[int] = []                      # ticks of the three 0011 transfers
        self._prev: int | None = None
        self._rise: int | None = None
        self._fall: int | None = None
        self._ctl_chg: int | None = None               # RS or R/W last changed
        self._d_chg: int | None = None                 # DB4 to DB7 last changed by the MPU
        self._hi: tuple[int, int, int] | None = None   # (rs, rw, nibble) of a transfer's first half
        self._rd: int | None = None                    # the byte a read sends
        self._out: int | None = None                   # nibble driven (None: released)
        self._out_from = self._out_to = None
        self._busy_until = 0.0                         # ns
        self._add_at = 0.0                             # ns: the address counter's update
        self._ac_next: int | None = None
        self._ctl_at_rise = (0, 0)

    # ---- helpers
    def errors(self) -> list[str]:
        out = [f"HD44780: {v}" for v in self.violations[:10]]
        if self._hi is not None:
            out.append("HD44780: a 4-bit transfer left at its first half")
        return out

    def _bad(self, m: str):
        if len(self.violations) < 100:
            self.violations.append(m)

    def _addrs(self):
        return list(range(0x50)) if self.lines == 1 else list(range(0x28)) + list(range(0x40, 0x68))

    def _move(self, ac: int, up: bool) -> int:
        if self.cg:
            return (ac + (1 if up else -1)) & 0x3F
        if self.lines == 1:
            return (ac + (1 if up else -1)) % 0x50
        order = self._addrs()
        i = order.index(ac) if ac in order else 0
        return order[(i + (1 if up else -1)) % len(order)]

    def _ns(self, t: int) -> float:
        return t * self.tick

    # ---- the bus
    def step(self, t, bus):
        if t < 0:
            return 0, 0
        e = t - 1
        prev, self._prev = self._prev, bus
        if self._ac_next is not None and self._ns(e) >= self._add_at:
            self.ac, self._ac_next = self._ac_next, None
        if prev is not None:
            ctl = (1 << self.rs) | (1 << self.rw)
            e0, e1 = prev >> self.e & 1, bus >> self.e & 1
            if (prev ^ bus) & ctl:
                self._ctl_chg = e
                if e1 and e0:
                    self._bad(f"t={e}: RS or R/W changed while E is high")
                elif e0 and self._rise is not None:
                    self._bad(f"t={e}: RS or R/W changed as E fell (tAH 20)")
                elif self._fall is not None and self._ns(e - self._fall) < 20:
                    self._bad(f"t={e}: RS or R/W changed {self._ns(e - self._fall):.0f} ns after E "
                              f"fell (tAH 20)")
            if (prev ^ bus) & self.dmask and self._out is None and not self._driving(e):
                self._d_chg = e
                if self._fall is not None and self._ns(e - self._fall) < 10 and self._last_rw == 0:
                    self._bad(f"t={e}: DB changed {self._ns(e - self._fall):.0f} ns after E fell (tH 10)")
            if not e0 and e1:
                self._e_rise(e, bus)
            elif e0 and not e1:
                self._e_fall(e, bus)
        lo = hi = 0
        if self._out is not None and self._out_from is not None and self._out_from <= t \
                and (self._out_to is None or t <= self._out_to):
            v = self._out << self.d4
            hi, lo = v & self.dmask, ~v & self.dmask
        elif self._out_to is not None and t > self._out_to:
            self._out = self._out_from = self._out_to = None
        return lo, hi

    _last_rw = 0

    def _driving(self, e: int) -> bool:
        return self._out is not None and self._out_from is not None and self._out_from <= e \
            and (self._out_to is None or e <= self._out_to)

    def _e_rise(self, e: int, bus: int):
        if self._rise is not None and self._ns(e - self._rise) < 1000:
            self._bad(f"t={e}: {self._ns(e - self._rise):.0f} ns between rises of E (tcycE 1000)")
        if self._ctl_chg is not None and self._ns(e - self._ctl_chg) < 60:
            self._bad(f"t={e}: RS or R/W set {self._ns(e - self._ctl_chg):.0f} ns before E rose (tAS 60)")
        self._rise = e
        rs, rw = bus >> self.rs & 1, bus >> self.rw & 1
        self._ctl_at_rise = (rs, rw)
        self._last_rw = rw
        if not rw:
            return
        if self.eight:
            self._bad(f"t={e}: a read before the 4-bit function set (BF cannot be checked yet)")
            self._rd = 0xFF
            nib = 0xF
        elif self._hi is None:                         # the first half: the byte is chosen now
            if rs:
                self._access(e, "a data read")
                ram = self.cgram[self.ac] if self.cg else self.ddram.get(self.ac)
                self._rd = 0 if ram is None else ram
                if ram is None:
                    self._bad(f"t={e}: a data read of address {self.ac:02X}H, never written")
                self.log.append((1, 1, self._rd))
                self._after(e, 37000, self._move(self.ac, self.inc))
            else:
                busy = self._ns(e) < self._busy_until
                self._rd = (0x80 if busy else 0) | self.ac
            nib = self._rd >> 4
        else:
            nib = self._rd & 0xF
        self._out, self._out_from, self._out_to = nib, e + self.ddr, None

    def _e_fall(self, e: int, bus: int):
        if self._rise is None:
            return                                     # E driven low at reset: no transfer
        if self._ns(e - self._rise) < 450:
            self._bad(f"t={e}: E high {self._ns(e - self._rise):.0f} ns (PWEH 450)")
        self._fall = e
        rs, rw = self._ctl_at_rise
        if rw:
            self._out_to = e + 1                       # tDHR: held a tick after E falls
        elif self._d_chg is not None and self._ns(e - self._d_chg) < 195:
            self._bad(f"t={e}: DB set {self._ns(e - self._d_chg):.0f} ns before E fell (tDSW 195)")
        nib = (bus & self.dmask) >> self.d4
        if self.eight:
            if not rw:
                self._eight_bit(e, rs, nib)
            return
        if self._hi is None:
            self._hi = (rs, rw, nib)
            return
        rs0, rw0, hi = self._hi
        self._hi = None
        if (rs0, rw0) != (rs, rw):
            self._bad(f"t={e}: the halves of a transfer differ in RS or R/W")
        if not rw:
            self._write(e, rs, hi << 4 | nib)

    def _eight_bit(self, e: int, rs: int, nib: int):
        k = len(self.init)
        now = self.powered + self._ns(e)
        if rs:
            self._bad(f"t={e}: a data write before initialization")
            return
        if k < 3:
            if nib != 0b0011:
                self._bad(f"t={e}: initialization transfer {k + 1} is {nib:04b}, not 0011")
            need = (40e6, 4.1e6, 100e3)[k]
            since = now if k == 0 else self._ns(e - self.init[-1])
            if since < need:
                self._bad(f"t={e}: initialization transfer {k + 1} {since / 1e3:.1f} us "
                          f"{'after power on' if k == 0 else 'after the last'} ({need / 1e3:.0f} us)")
            self.init.append(e)
            self._busy_until = self._ns(e) + 37000 * self.scale
            return
        self._access(e, "function set 0010")
        if nib != 0b0010:
            self._bad(f"t={e}: after 0011 three times, {nib:04b}, not 0010")
            return
        self.eight = False
        self.log.append((0, 0, 0x20))
        self._busy_until = self._ns(e) + 37000 * self.scale

    def _access(self, e: int, what: str):
        now = self._ns(e)
        if now < self._busy_until:
            self._bad(f"t={e}: {what} while busy ({(self._busy_until - now) / 1e3:.1f} us left)")
        elif now < self._add_at:
            self._bad(f"t={e}: {what} {(now - self._busy_until):.0f} ns after the busy flag "
                      f"turned off, before the address counter was updated (tADD {self.t_add:.0f} ns)")

    def _after(self, e: int, ns: float, ac: int | None = None):
        """Busy for `ns` at 270 kHz; the address counter moves to `ac` tADD after."""
        self._busy_until = self._ns(e) + ns * self.scale
        self._add_at = self._busy_until
        if ac is not None:
            self._ac_next = ac
            self._add_at += self.t_add

    def _write(self, e: int, rs: int, b: int):
        self._access(e, "data write" if rs else f"instruction {b:02X}H")
        self.log.append((rs, 0, b))
        if rs:
            if self.cg:
                self.cgram[self.ac] = b
            else:
                self.ddram[self.ac] = b
                if self.shift_on:
                    self.shift += -1 if self.inc else 1
            self._after(e, 37000, self._move(self.ac, self.inc))
            return
        if b == 0x01:
            for a in self._addrs():
                self.ddram[a] = 0x20
            self.ac, self.cg, self.inc, self.shift = 0, False, True, 0
            self._after(e, 1520000)
        elif b & 0xFE == 0x02:
            self.ac, self.cg, self.shift = 0, False, 0
            self._after(e, 1520000)
        elif b & 0xFC == 0x04:
            self.inc, self.shift_on = bool(b & 2), bool(b & 1)
            self._after(e, 37000)
        elif b & 0xF8 == 0x08:
            self.display = b & 7
            self._after(e, 37000)
        elif b & 0xF0 == 0x10:
            if b & 8:
                self.shift += 1 if b & 4 else -1
                self._after(e, 37000)
            else:
                self._after(e, 37000, self._move(self.ac, bool(b & 4)))
        elif b & 0xE0 == 0x20:
            if b & 0x10:
                self._bad(f"t={e}: function set {b:02X}H asks for 8 bits on a 4-bit bus")
            self.lines, self.font = (2 if b & 8 else 1), (b >> 2) & 1
            self._after(e, 37000)
        elif b & 0xC0 == 0x40:
            self.ac, self.cg = b & 0x3F, True
            self._after(e, 37000)
        else:
            self.ac, self.cg = b & 0x7F, False
            if self.ac not in self._addrs():
                self._bad(f"t={e}: DDRAM address {self.ac:02X}H does not exist with {self.lines} line(s)")
            self._after(e, 37000)


def selftest() -> list[str]:
    """Drive the LCD from a scripted MPU at 40 ns ticks: initialization, function set, clear,
    entry mode, a string written to both lines, a character generator byte, and reads of the
    busy flag (1 just after the clear) and of the data back, all clean; then an E pulse of
    400 ns, a write while busy, one within tADD of the busy flag turning off, RS changed while E
    is high or as it falls, initialization too soon after power on and 3 ms between its first two transfers,
    and the MPU driving DB in a read, are caught."""
    from .board import Board

    RS, RW, E, D4 = 0, 1, 2, 4

    class Mpu(Device):
        def __init__(self, ops, eh=13, rs_flip=False, rs_fall=False):
            self.plan, self.samples = [], []          # plan: per tick (rs, rw, e, nibble or None)
            cur = (0, 0, 0, 0)
            self.plan += [cur] * 10
            for op in ops:
                kind = op[0]
                if kind == "wait":
                    self.plan += [self.plan[-1][:2] + (0,) + self.plan[-1][3:]] * max(1, round(op[1] / 40))
                    continue
                if kind == "n":
                    nibs, rs, rw = [op[1]], 0, 0
                elif kind == "w":
                    nibs, rs, rw = [op[2] >> 4, op[2] & 0xF], op[1], 0
                else:                                  # read: ("r", rs[, drive])
                    nibs, rs, rw = [None, None], op[1], 1
                for n in nibs:
                    d = (op[2] if len(op) > 2 else None) if kind == "r" else n
                    self.plan += [(rs, rw, 0, d)] * 3
                    hi = [(rs, rw, 1, d)] * eh
                    if rs_flip:
                        hi[eh // 2] = (1 - rs, rw, 1, d)
                    self.plan += hi
                    if kind == "r":
                        self.samples.append(len(self.plan) - 2)
                    self.plan += [((1 - rs) if rs_fall else rs, rw, 0, d)] * 15
            self.got: list[int] = []
            self._s = set(self.samples)

        def step(self, t, bus):
            if t >= len(self.plan):
                return 0, 0
            if t - 1 in self._s:
                self.got.append(bus >> D4 & 0xF)
            rs, rw, e, d = self.plan[t]
            v = rs << RS | rw << RW | e << E
            m = 1 << RS | 1 << RW | 1 << E
            if d is not None:
                v |= d << D4
                m |= 0xF << D4
            return m & ~v & 0xFF, m & v

    def run(ops, powered=40e6, **kw):
        lcd = Hd44780(RS, RW, E, D4, 40.0, powered_ns=powered)
        mpu = Mpu(ops, **kw)
        b = Board(lcd, mpu, pullups=0)
        for t in range(len(mpu.plan) + 20):
            b(t, 0, 0)
        return lcd, mpu, b

    init = [("n", 3), ("wait", 4.2e6), ("n", 3), ("wait", 110e3), ("n", 3), ("wait", 60e3),
            ("n", 2), ("wait", 60e3)]
    w = lambda rs, b, wait=60e3: [("w", rs, b), ("wait", wait)]
    setup = init + w(0, 0x28) + w(0, 0x08) + [("w", 0, 0x01), ("r", 0)] + [("wait", 2.3e6)] \
        + w(0, 0x06) + w(0, 0x0C)
    text = sum((w(1, c) for c in b"HI"), []) + w(0, 0xC0) + w(1, ord("!")) + w(0, 0x40) + w(1, 0x1F) \
        + w(0, 0x80) + [("r", 1), ("wait", 60e3), ("r", 0)]
    bad = []
    lcd, mpu, b = run(setup + text)
    reads = [mpu.got[i] << 4 | mpu.got[i + 1] for i in range(0, len(mpu.got), 2)]
    if b.errors() or lcd.ddram.get(0) != 0x48 or lcd.ddram.get(1) != 0x49 or lcd.ddram.get(0x40) != 0x21 \
            or lcd.ddram.get(2) != 0x20 or lcd.cgram[0] != 0x1F or lcd.lines != 2 \
            or reads[0] & 0x80 == 0 or reads[1:] != [0x48, 0x01]:
        bad.append(f"clean: {b.errors()[:3]} {[hex(r) for r in reads]} {lcd.ddram.get(0)}")
    short = init + w(0, 0x28)
    for name, ops, kw in (
            ("an E pulse of 400 ns", short, {"eh": 10}),
            ("a write while busy", init[:-1] + w(0, 0x28), {}),
            ("a write within tADD", init + w(0, 0x28) + w(0, 0x80) + w(1, 0x41, 37e3 + 1e3) + w(1, 0x42), {}),
            ("RS changed while E is high", short, {"rs_flip": True}),
            ("RS changed as E falls", short, {"rs_fall": True}),
            ("3 ms between the first initialization transfers", [("n", 3), ("wait", 3e6)] + init[2:], {}),
            ("the MPU driving DB in a read", init + [("r", 0, 0xF)], {})):
        if not run(ops, **kw)[2].errors():
            bad.append(f"missed: {name}")
    if not run(short, powered=10e6)[2].errors():
        bad.append("missed: initialization 10 ms after power on")
    return bad
