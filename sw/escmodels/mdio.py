"""An MDIO PHY (the chip is the station management entity, STA), written from IEEE Std 802.3,
clause 22: the management interface (MDC, MDIO), the management frame and its timing. The
standard's own text was not at hand; the figures below are those every reading of clause 22
gives, checked against the secondary sources named in the interface sheet.

The STA sources MDC. MDIO is bidirectional: the STA drives it except while the PHY answers a
read, and both release it between frames (IDLE), where the board's pull-up holds it at 1.

A frame (clause 22), one bit for each rising edge of MDC:
  PRE    32 ones (the model asks for all 32: preamble suppression is optional in a PHY)
  ST     01
  OP     10 read, 01 write
  PHYAD  5 bits, MSB first        REGAD  5 bits, MSB first
  TA     read: the STA releases MDIO for the first bit (Z), the PHY drives 0 for the second;
         write: the STA drives 10
  DATA   16 bits, MSB first, from the PHY (read) or the STA (write)
The PHY samples what the STA drives on MDC's rising edge, and changes what it drives between
0 and 300 ns after a rising edge (`delay_ns`), so the STA reads each bit before the next
rising edge. A write takes effect at the frame's last rising edge: MDC is aperiodic and may
stop after it (22.2.2.11 of the 1998 and 2002 editions; interpretation 2-07/02: a PHY that
needed more MDC cycles to act on a write would not comply).

It checks the STA's side:
  * MDC: at least 400 ns from one rising edge to the next (2.5 MHz at most) and at least
    160 ns high and 160 ns low; no maximum (aperiodic);
  * MDIO, while the STA drives it, stable from 10 ns before each rising edge of MDC to 10 ns
    after it (setup and hold; at the chip's ticks, no change in the edge's own tick);
  * every frame: a preamble of 32 ones, ST 01, OP read or write, a write's TA 10, a read's
    first TA bit not driven low (the STA has let go); 32 bits, not cut short;
  * the STA does not drive MDIO while the PHY does (the board reports the fight).
And one thing the standard leaves to the STA, which the interface sheet fixes: with `mdc_khz`
given, MDC within a frame (rising edge to rising edge) is never faster than that and no more
than 10% slower: the rate the sheet asks for, the nearest the chip's clock allows below it.

`frames` lists every frame on the line as (32-bit word, ST to the last data bit, as the line
carried it), whoever it was for; `regs` holds the PHY's registers; `errors()` lists every
violation.
"""

from __future__ import annotations

import math

from .board import Device


class MdioPhy(Device):
    def __init__(self, mdc: int, mdio: int, tick_ns: float, addr: int = 1, regs=None,
                 delay_ns: float = 150.0, mdc_khz: float | None = None):
        self.rests(tick_ns, mdio=(mdio, 1, 5000))      # (nobody drives MDIO between frames)
        self.mdc, self.mdio, self.tick, self.addr = mdc, mdio, tick_ns, addr
        self.regs = dict(regs or {})
        self.mdc_ns = None if mdc_khz is None else 1e6 / mdc_khz
        self.d = max(1, round(delay_ns / tick_ns))     # it reacts at the earliest a tick later
        self.sep = max(1, math.ceil(10.0 / tick_ns))   # setup and hold, ticks
        self.frames: list[int] = []
        self.writes: list[tuple[int, int]] = []        # (REGAD, data) written to this PHY
        self.violations: list[str] = []
        self._prev: int | None = None
        self._rise: int | None = None                  # the last rising edge's tick
        self._fall: int | None = None
        self._sta_change: int | None = None            # the last MDIO change the STA made
        self._ones = 0                                 # preamble ones so far
        self._bits: list[int] | None = None            # the frame's bits from ST on
        self._out: int | None = None                   # what the PHY drives (None: released)
        self._plan: list[tuple[int, int | None]] = []  # (tick, level) changes to come
        self._answering = False

    def errors(self) -> list[str]:
        out = [f"MDIO: {v}" for v in self.violations[:10]]
        if self._bits:
            out.append(f"MDIO: a frame cut short after {len(self._bits)} bits")
        return out

    def _bad(self, m: str):
        if len(self.violations) < 100:
            self.violations.append(m)

    def step(self, t, bus):
        if t < 0:
            return 0, 0
        e = t - 1                                      # bus is the level of tick t - 1
        prev, self._prev = self._prev, bus
        if prev is not None:
            ck0, ck1 = (prev >> self.mdc) & 1, (bus >> self.mdc) & 1
            d0, d1 = (prev >> self.mdio) & 1, (bus >> self.mdio) & 1
            if d0 != d1 and not self._phy_drives():
                self._sta_change = e
                if self._rise is not None and e - self._rise < self.sep:
                    self._bad(f"t={e}: MDIO changed {(e - self._rise) * self.tick:.0f} ns after a "
                              f"rising edge of MDC (hold 10 ns)")
            if ck0 == 0 and ck1 == 1:
                self._rising(e, d1)
            elif ck0 == 1 and ck1 == 0:
                if self._rise is not None and (e - self._rise) * self.tick < 160:
                    self._bad(f"t={e}: MDC high {(e - self._rise) * self.tick:.0f} ns (160)")
                self._fall = e
        while self._plan and self._plan[0][0] <= t:
            self._out = self._plan.pop(0)[1]
            if self._out is None:
                self._answering = False                # let go: the STA's line again
        if self._out is None:
            return 0, 0
        m = 1 << self.mdio
        return (m, 0) if self._out == 0 else (0, m)

    def _rising(self, e: int, bit: int):
        if self._rise is not None and (e - self._rise) * self.tick < 400:
            self._bad(f"t={e}: {(e - self._rise) * self.tick:.0f} ns between rising edges of MDC (400)")
        if self.mdc_ns and self._rise is not None and (self._bits is not None or self._ones):
            p = (e - self._rise) * self.tick           # within a frame: the sheet's rate
            if not self.mdc_ns - 1e-6 <= p <= 1.1 * self.mdc_ns:
                self._bad(f"t={e}: an MDC period of {p:.0f} ns in a frame, asked for "
                          f"{self.mdc_ns:.0f} (never faster, 10% slower at most)")
        if self._fall is not None and self._rise is not None and self._fall > self._rise \
                and (e - self._fall) * self.tick < 160:
            self._bad(f"t={e}: MDC low {(e - self._fall) * self.tick:.0f} ns (160)")
        if not self._phy_drives() and self._sta_change is not None and e - self._sta_change < self.sep:
            self._bad(f"t={e}: MDIO changed {(e - self._sta_change) * self.tick:.0f} ns before a "
                      f"rising edge of MDC (setup 10 ns)")
        self._rise = e
        if self._bits is None:                         # in the preamble, or idle
            if bit:
                self._ones += 1
                return
            if self._ones < 32:
                self._bad(f"t={e}: a frame after {self._ones} preamble ones (32)")
            self._bits, self._ones = [], 0
        b = self._bits
        b.append(bit)
        k = len(b)                                     # bits from ST on, this one included
        if k == 14:
            st, op = b[0] << 1 | b[1], b[2] << 1 | b[3]
            phy = int("".join(map(str, b[4:9])), 2)
            if st != 0b01:
                self._bad(f"t={e}: ST {st:02b}, not 01")
            if op not in (0b01, 0b10):
                self._bad(f"t={e}: OP {op:02b}, neither read (10) nor write (01)")
            if st == 0b01 and op == 0b10 and phy == self.addr:
                reg = int("".join(map(str, b[9:14])), 2)
                self._answering, self._value = True, self.regs.get(reg, 0xFFFF) & 0xFFFF
        if k == 15 and b[2:4] == [1, 0] and bit == 0:
            self._bad(f"t={e}: the first TA bit of a read is driven low (the STA must let go)")
        if self._answering and 15 <= k <= 31:         # TA's 0 after edge 15, D15 to D0 after
            level = 0 if k == 15 else self._value >> (31 - k) & 1   # edges 16 to 31
            self._plan.append((e + self.d, level))
        if k == 32:
            word = int("".join(map(str, b)), 2)
            self.frames.append(word)
            self._bits = None
            op, phy, reg = word >> 28 & 3, word >> 23 & 31, word >> 18 & 31
            if word >> 30 == 0b01 and op == 0b01:
                if word >> 16 & 3 != 0b10:
                    self._bad(f"t={e}: a write's TA {word >> 16 & 3:02b}, not 10")
                elif phy == self.addr:
                    self.regs[reg] = word & 0xFFFF
                    self.writes.append((reg, word & 0xFFFF))
            if self._answering:                        # let go of MDIO after the last bit
                self._plan.append((e + self.d, None))

    def _phy_drives(self) -> bool:
        """From TA's second bit until the PHY lets go, MDIO's changes are the PHY's."""
        return self._answering and (self._bits is None or len(self._bits) >= 15)


def frame_word(op: int, phy: int, reg: int, data: int = 0) -> int:
    """A clause 22 frame from ST on: ST 01, OP, PHYAD, REGAD, TA (10 for a write), DATA."""
    return 0b01 << 30 | op << 28 | phy << 23 | reg << 18 | (0b10 << 16 | data if op == 0b01 else 0)


def selftest() -> list[str]:
    """Drive the PHY from a scripted STA: a write, then a read of it back, at 1 MHz and
    40 ns ticks, decode clean; a preamble of 31, a change in a rising edge's tick, a 300 ns
    period, a write's TA of 11 and an STA that keeps driving a read's turnaround are caught."""
    class Sta(Device):
        def __init__(self, phy, words, h=13, pre=32, setup0=False, ta=None, hold_ta=False):
            self.phy, self.got = phy, []
            self.plan = []                         # per tick: (mdc, mdio or None, sample?)
            for w in words:
                read = w >> 28 & 3 == 0b10
                if ta is not None:
                    w = w & ~(3 << 16) | ta << 16
                bits = [1] * pre + [w >> (31 - i) & 1 for i in range(32)]
                for i, b in enumerate(bits):
                    k = i - pre                    # 0: ST's first bit
                    drive = None if read and k >= 14 and not (hold_ta and k == 14) else b
                    lo = [(0, drive, False)] * (h - 1) + [(0, drive, read and k >= 14)]
                    hi = [(1, drive, False)] * h
                    if setup0 and k == 5:          # the data changes in the edge's own tick
                        lo[-1] = (0, 1 - b, False)
                    self.plan += lo + hi
                self.plan += [(0, None, False)] * 40
            self.bits = []

        def step(self, t, bus):
            if t >= len(self.plan):
                return 0, 0
            ck, d, smp = self.plan[t]
            if smp:
                self.bits.append(bus >> 1 & 1)
            low = (0 if ck else 1) | (0 if d is None or d else 2)
            high = (1 if ck else 0) | (2 if d == 1 else 0)
            return low, high

    def run(words, mdc_khz=None, **kw):
        from .board import Board
        phy = MdioPhy(0, 1, 40.0, addr=3, regs={2: 0x0141}, mdc_khz=mdc_khz)
        sta = Sta(phy, words, **kw)
        b = Board(phy, sta)
        for t in range(len(sta.plan) + 50):
            b(t, 0, 0)
        return phy, sta, b

    bad = []
    w, r = frame_word(0b01, 3, 4, 0xBEEF), frame_word(0b10, 3, 4)
    phy, sta, b = run([w, r, frame_word(0b10, 3, 2), frame_word(0b10, 5, 2)], mdc_khz=962)
    want = [0b10 << 16 | 0xBEEF, 0b10 << 16 | 0x0141, 0b11 << 16 | 0xFFFF]
    got = [int("".join(map(str, sta.bits[i:i + 18])), 2) for i in (0, 18, 36)]
    if b.errors() or phy.writes != [(4, 0xBEEF)] or got != want or len(phy.frames) != 4:
        bad.append(f"clean: {b.errors()[:3]} {phy.writes} {[hex(x) for x in got]}")
    for name, kw in (("a preamble of 31", {"pre": 31}), ("a change in a rising edge's tick",
                     {"setup0": True}), ("a 300 ns period", {"h": 3}),
                     ("a write's TA of 11", {"ta": 0b11})):
        if not run([w], **kw)[2].errors():
            bad.append(f"missed: {name}")
    for khz in (1923, 481):                          # the period 1,040 ns: twice and half the rate
        if not run([w], mdc_khz=khz)[2].errors():
            bad.append(f"missed: MDC at {khz} kHz asked for")
    if not run([r], hold_ta=True)[2].errors():
        bad.append("missed: the STA driving a read's first TA bit")
    return bad
