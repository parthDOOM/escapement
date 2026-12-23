"""An SSI absolute encoder (the chip is the SSI master), written from SICK AG, *Technical
Information: SSI Interface Description, Synchronous Serial Interface for Absolute Encoders*,
8027422, 2022-02-08: 2.2 (the sequence of a transmission and Figure 2: the position is
loaded at the first high-low edge of the clock, the MSB goes out at the first low-high edge
and each next bit at every next one, the master stops the clock after the last bit, and new
values are loaded after tm, 15 to 25 us; tv, the delay to the data, is under T/2), Figure 3
(the clock interval Tp, set by the master, always greater than tm), 2.1 (up to 2 MHz), 2.3
(error bits after the position), 2.4 (Gray code), and 2.8 with the product sections' SSI mode
(asynchronous: a position formed every 125 us, the wait between two clock trains constant to
+/-20% and at most 600 ms; synchronous: formed from 20 us after a train's end and ready 125 us
later, the wait at least 150 us).

Lines: the clock from the master, idle high; the data from the encoder, push-pull (an RS-422
receiver's output on the master's side), high when the encoder is ready.

It checks the master's side:
  * each clock train exactly `bits` clocks (the frame: position bits and error bits);
  * within a train, at most 2 MHz (rise to rise 500 ns at least), each phase 250 ns at least,
    and, with `baud_khz` given (the interface sheet's rate), never faster than that and no more
    than 10% slower;
  * the clock high for more than tm between trains (Tp > tm: from the last edge to the next
    train's first falling edge), so the encoder has loaded a new value;
  * asynchronous mode: every wait between trains within 20% of the first, and at most 600 ms;
    synchronous mode: every wait 150 us at least.
The master must not drive the data line: the board reports that fight.

It sends the frame MSB first `tv_ns` after each rising edge, holds the last bit while the clock
stays high, and goes high (ready) `tm_ns` after the last clock edge. `value(ns)` is the
position at a time; the frame is its `bits - err_bits` low bits, in Gray code with `gray`,
then the error bits `err`. `frames` lists each train's (first falling tick, frame) and
`errors()` every violation.
"""

from __future__ import annotations

from .board import Device


def gray(v: int) -> int:
    return v ^ (v >> 1)


def ungray(g: int) -> int:
    v = 0
    while g:
        v ^= g
        g >>= 1
    return v


class SsiEncoder(Device):
    def __init__(self, clk: int, data: int, tick_ns: float, bits: int, value=lambda ns: 0,
                 err_bits: int = 0, err: int = 0, gray_code: bool = False, tv_ns: float = 100.0,
                 tm_ns: float = 20000.0, mode: str = "async", baud_khz: float | None = None):
        self.rests(tick_ns, clk=(clk, 1, 1000))
        self.clk, self.data, self.tick, self.bits = clk, data, tick_ns, bits
        self.value, self.err_bits, self.err, self.gray = value, err_bits, err, gray_code
        self.tv = max(1, round(tv_ns / tick_ns))
        self.tm = tm_ns
        self.mode = mode
        self.period_ns = None if baud_khz is None else 1e6 / baud_khz
        self.frames: list[tuple[int, int]] = []
        self.violations: list[str] = []
        self._prev: int | None = None
        self._edge: int | None = None                  # the last clock edge
        self._rise: int | None = None
        self._fall: int | None = None
        self._train = False
        self._k = 0                                    # rising edges in this train
        self._frame = 0
        self._end: int | None = None                   # the last train's last edge
        self._wait0: float | None = None
        self._out = 1
        self._plan: list[tuple[int, int]] = []

    def errors(self) -> list[str]:
        return [f"SSI: {v}" for v in self.violations[:10]]

    def _bad(self, m: str):
        if len(self.violations) < 100:
            self.violations.append(m)

    def _position(self, e: int) -> int:
        ns = e * self.tick
        if self.mode == "sync":
            # formed 20 us after the last train's end (at power on, before the first)
            t = 0.0 if self._end is None else self._end * self.tick + 20000
        else:
            t = ns // 125000 * 125000                  # formed every 125 us
        pos = self.value(t) & ((1 << (self.bits - self.err_bits)) - 1)
        code = gray(pos) if self.gray else pos
        return code << self.err_bits | (self.err & ((1 << self.err_bits) - 1))

    def step(self, t, bus):
        if t < 0:
            return 0, 0
        e = t - 1
        prev, self._prev = self._prev, bus
        if prev is not None:
            c0, c1 = prev >> self.clk & 1, bus >> self.clk & 1
            if c0 and not c1:
                self._falling(e)
            elif c1 and not c0:
                self._rising(e)
        if self._train and self._k and self._edge is not None and (e - self._edge) * self.tick >= self.tm \
                and bus >> self.clk & 1:
            self._close(e)
        while self._plan and self._plan[0][0] <= t:
            self._out = self._plan.pop(0)[1]
        m = 1 << self.data
        return (0, m) if self._out else (m, 0)

    def _close(self, e: int):
        """The clock stayed high for tm: the train is over and the encoder ready again."""
        if self._k != self.bits:
            self._bad(f"t={self._edge}: a train of {self._k} clocks, the frame is {self.bits}"
                      + (" (a train started within tm of the last runs on as one)" if self._k > self.bits else ""))
        self._train, self._end = False, self._edge
        self._plan.append((e + 1, 1))

    def _falling(self, e: int):
        if not self._train:
            if self._end is not None:
                wait = (e - self._end) * self.tick
                if wait <= self.tm:
                    self._bad(f"t={e}: a train {wait:.0f} ns after the last (Tp > tm {self.tm:.0f})")
                if self.mode == "sync" and wait < 150000:
                    self._bad(f"t={e}: {wait / 1e3:.1f} us between trains (synchronous: 150 us)")
                if self.mode == "async":
                    if self._wait0 is None:
                        self._wait0 = wait
                    elif abs(wait - self._wait0) > 0.2 * self._wait0:
                        self._bad(f"t={e}: {wait / 1e3:.1f} us between trains, the first was "
                                  f"{self._wait0 / 1e3:.1f} (asynchronous: constant to 20%)")
                    if wait > 600e6:
                        self._bad(f"t={e}: {wait / 1e6:.0f} ms between trains (600 ms at most)")
            elif self._out != 1:
                self._bad(f"t={e}: a train while the encoder is not ready")
            self._train, self._k = True, 0
            self._frame = self._position(e)
            self.frames.append((e, self._frame))
        elif self._rise is not None and (e - self._rise) * self.tick < 250:
            self._bad(f"t={e}: clock high {(e - self._rise) * self.tick:.0f} ns (250 at 2 MHz)")
        self._fall = self._edge = e

    def _rising(self, e: int):
        if not self._train:
            self._bad(f"t={e}: a rising clock edge outside a train")
            return
        if self._fall is not None and (e - self._fall) * self.tick < 250:
            self._bad(f"t={e}: clock low {(e - self._fall) * self.tick:.0f} ns (250 at 2 MHz)")
        if self._k and self._rise is not None:
            p = (e - self._rise) * self.tick
            if p < 500:
                self._bad(f"t={e}: {p:.0f} ns between rising clock edges (2 MHz: 500)")
            if self.period_ns and not self.period_ns - 1e-6 <= p <= 1.1 * self.period_ns:
                self._bad(f"t={e}: a clock period of {p:.0f} ns, asked for {self.period_ns:.0f} "
                          f"(never faster, 10% slower at most)")
        self._k += 1
        self._rise = self._edge = e
        k = self._k
        bit = self._frame >> (self.bits - k) & 1 if k <= self.bits else 0
        self._plan.append((e + self.tv, bit))


def selftest() -> list[str]:
    """Drive the encoder from a scripted master at 40 ns ticks: 25-bit frames (24 Gray-coded
    position bits and an error bit) at 500 kHz every 200 us, read back and decoded to the
    position; then a train one clock short, a 2.5 MHz clock, a train 15 us after the last,
    a wait off by 30%, and in synchronous mode a 100 us wait, are caught."""
    from .board import Board

    class Master(Device):
        def __init__(self, n, bits=25, h=25, period=5000, short=False, jitter_at=None, gap0=None):
            self.plan, self.samples = [1] * 200, []
            for i in range(n):
                k = bits - 1 if short and i == 1 else bits
                start = len(self.plan)
                for j in range(k):
                    self.plan += [0] * h + [1] * h
                    self.samples.append(len(self.plan) - 1)
                p = period if gap0 is None or i != 0 else gap0
                if jitter_at == i:
                    p = int(period * 1.3)
                self.plan += [1] * (p - (len(self.plan) - start))
            self.got: list[int] = []
            self._s = set(self.samples)

        def step(self, t, bus):
            if t - 1 in self._s:
                self.got.append(bus >> 1 & 1)
            ck = self.plan[t] if t < len(self.plan) else 1
            return (0, 1) if ck else (1, 0)

    def run(n=4, mode="async", **kw):
        pos = lambda ns: 1_000_000 + int(ns // 1000)       # turning: one step a microsecond
        enc = SsiEncoder(0, 1, 40.0, 25, value=pos, err_bits=1, err=0, gray_code=True, mode=mode,
                         baud_khz=500)
        m = Master(n, **kw)
        b = Board(enc, m)
        for t in range(len(m.plan) + 1000):
            b(t, 0, 0)
        return enc, m, b

    bad = []
    enc, m, b = run()
    words = [int("".join(map(str, m.got[i:i + 25])), 2) for i in range(0, len(m.got), 25)]
    want = [f for _, f in enc.frames]
    pos = [ungray(w >> 1) for w in words]
    expect = [1_000_000 + int(t * 40 // 125000 * 125000 // 1000) for t, _ in enc.frames]
    if b.errors() or words != want or pos != [p & 0xFFFFFF for p in expect]:
        bad.append(f"clean: {b.errors()[:3]} {words[:2]} {want[:2]}")
    for name, kw in (("a train one clock short", {"short": True}),
                     ("a 2.5 MHz clock", {"h": 5}),
                     ("a train 15 us after the last", {"period": 25 * 50 + 375}),
                     ("a wait off by 30%", {"jitter_at": 1})):
        if not run(**kw)[2].errors():
            bad.append(f"missed: {name}")
    if not run(mode="sync", period=2500)[2].errors():
        bad.append("missed: a 100 us wait in synchronous mode")
    if run(mode="sync", period=5000)[2].errors():
        bad.append("synchronous mode at 200 us: false alarm")
    return bad
