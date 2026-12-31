"""Judge for an HD44780 driver on a 4-bit bus.

Source: Hitachi HD44780U datasheet (ADE-207-272(Z), Rev. 0.0): bus timing at 2.7 to 4.5 V (E high 450 ns, cycle 1000 ns,
RS and R/W 60 ns before E and 20 after, data 195 ns before E falls and 10 after, read data 360 ns after E rises),
Figure 24 (initialization by instruction: 3, 4.1 ms, 3, 100 us, 3, 2) and Table 6 (execution times, busy flag, and 4 us
from the busy flag to the address counter's change). A display that stays busy for ever, or is not there, is not in the
datasheet: the driver has to tell its host and be usable again (ours; the words of firmware/hd44780.asm since 23
December 2026, otherwise heldout/round2/sheets/hd44780.md)."""
from bench import FREE, HIGH, LOW, Host, Party, Reference, Scope, Verdict, at

PROGRAM = "hd44780.asm"
RS, RW, E, D4 = 0, 1, 2, 4


class Lcd(Party):
    """`stuck` (n, us): after the n-th write the busy flag stays up for so long. `there` False: nobody."""

    def __init__(self, ns, pins, stuck=None, there=True, speed=1.0):
        super().__init__(ns)
        self.rs, self.rw, self.e, self.d = pins
        self.stuck, self.there, self.speed = stuck, there, speed
        self.four, self.half, self.addr, self.cg = False, None, 0, False
        self.ddram, self.cgram, self.up, self.free = {}, {}, 1, 0
        self.writes, self.reads, self.n = [], [], 0
        self.early = []

    def busy(self):
        return self.t < self.free

    def _nibble(self):
        return self.bus >> self.d & 15

    def script(self):
        if not self.there:
            return
        out = 0
        while True:
            yield from self.until(self.e, 1)
            rs, rw = self.level(self.rs), self.level(self.rw)
            if rw:
                if self.half is None:
                    out = self.addr | self.busy() << 7 if not rs else (self.cgram if self.cg else self.ddram).get(self.addr, 32)
                    status = not rs
                    if rs and self.busy():
                        self.early.append(self.t)
                yield from self.wait(0.36)
                v = out >> 4 if self.half is None else out & 15
                for i in range(4):
                    self.pull(self.d + i, HIGH if v >> i & 1 else LOW)
                yield from self.until(self.e, 0)
                for i in range(4):
                    self.pull(self.d + i, FREE)
                if self.half is None:
                    self.half = 0
                else:
                    self.half = None
                    if not status:
                        self.reads.append(out)
                        self.addr = self.addr + self.up & 127
                        self._run(37 + 4)
                continue
            while self.level(self.e):
                v = self._nibble()
                yield 0xFF, self.t + self.ticks(1e6)
            if not self.four:
                self._take(rs, v << 4, True)
            elif self.half is None:
                self.half = v
            else:
                b, self.half = self.half << 4 | v, None
                self._take(rs, b)

    def _run(self, us):
        self.free = self.t + self.ticks(us * self.speed)

    def _take(self, rs, b, alone=False):
        if self.busy():
            self.early.append(self.t)
        self.writes.append((rs, b, self.t, alone))
        self.n += 1
        if rs:
            (self.cgram if self.cg else self.ddram)[self.addr] = b
            self.addr = self.addr + self.up & 127
            self._run(37 + 4)
        else:
            self._run(37)
            if b >= 0x80:
                self.addr, self.cg = b & 127, False
            elif b >= 0x40:
                self.addr, self.cg = b & 63, True
            elif b >= 0x20:
                self.four = not b & 16
                if alone and len(self.writes) < 4:
                    self.free = self.t + self.ticks([4100, 100, 37][len(self.writes) - 1])    # at any oscillator
            elif 4 <= b < 8:
                self.up = 1 if b & 2 else -1
            elif b in (1, 2, 3):
                self.addr, self.cg = 0, False
                if b == 1:
                    self.ddram = {}
                self._run(1520)
        if self.stuck and self.n == self.stuck[0]:
            self._run(self.stuck[1] / self.speed)


def judge(scope, host, lcd, khz, pins, lost):
    v = Verdict()
    us = khz / 1000
    rs, rw, e, d = pins
    ev = scope.levels[e][1:]
    ups = [(a, b) for (a, x), (b, _) in zip(ev, ev[1:]) if x]
    v.count("strobes", len(ups))
    if len(ups) < 6:
        v.lacks("no more than the initialization")
    ns = lambda n: n * us / 1000 - 1e-9                                             # noqa: E731
    for i, (a, b) in enumerate(ups):
        if b - a < ns(450):
            v.broke("E", a, f"high for {(b - a) * 1000 / us:.0f} ns")
            break
        if i and a - ups[i - 1][0] < ns(1000):
            v.broke("E", a, f"a cycle of {(a - ups[i - 1][0]) * 1000 / us:.0f} ns")
            break
    for p, name in ((rs, "RS"), (rw, "R/W")):
        for t, _ in scope.levels[p][1:]:
            for a, b in ups:
                if a - ns(60) < t < b + ns(20):
                    v.broke("set-up and hold", t, f"{name} moved around E")
                    break
    read = [at(scope.levels[rw], a) for a, _ in ups]
    for (a, b), r in zip(ups, read):
        for i in range(4):
            own = scope.drives[d + i]
            if r and any(at(own, x) != FREE for x in (a, (a + b) // 2, b)):
                v.broke("the display's bits", a, "the driver held the bus in a read")
                break
            if not r and any(b - ns(195) < t < b + ns(10) for t, _ in own):
                v.broke("set-up and hold", b, "data moved around the fall of E")
                break
    if scope.contention:
        v.broke("the display's bits", scope.contention[0][0], "both ends drove the bus")
    if not lcd.there:
        if not host.done:
            v.lacks("the host got no further")
            word = next((t for t, _, _ in host.log), None)
            if word is not None and scope.t - word > 45000 * us and not host.words:
                v.broke("no display", word, "a word in hand for 45 ms, and the host told nothing")
        elif any(not w & 0x100 for w in host.words) or len(host.words) != len(host.asked):
            v.broke("no display", scope.t, f"{[hex(w) for w in host.words]} for {len(host.asked)} words")
        v.count("told", len(host.words))
        return v
    w = lcd.writes
    init = [(x[1], x[3]) for x in w[:4]]
    if len(w) >= 4 and init != [(0x30, True)] * 3 + [(0x20, True)]:
        v.broke("initialization", w[0][2], f"{[hex(x[0]) for x in init]}")
    elif len(w) >= 4 and (w[1][2] - w[0][2] < 4100 * us or w[2][2] - w[1][2] < 100 * us):
        v.broke("initialization", w[1][2], "too soon")
    if lcd.early:
        v.broke("busy", lcd.early[0], "a transfer while the display was busy")
    asked = [x for i, x in enumerate(host.asked) if i not in lost]
    told = [r for r in host.words if not r & 0x100]
    want = [(x >> 8 & 1, x & 255) for x in asked if not x & 0x200]
    got = [(x[0], x[1]) for x in w[4:]]
    if got != want[:len(got)]:
        i = next((k for k, (a, b) in enumerate(zip(got, want)) if a != b), len(want))
        v.broke("byte sent", w[4 + i][2], f"number {i}: {got[i]}, the host gave {want[i] if i < len(want) else None}")
    elif len(got) < len(want) or not host.done:
        v.lacks(f"{len(got)} of {len(want)} writes")
    if not host.done:
        since = max([t for t, _, _ in host.log[-1:]] + [0])
        if scope.t - since > 45000 * us:
            v.broke("no answer", since, "a word in hand for 45 ms, and the host told nothing")
    else:
        reads = [x for x in host.expect if x is not None]
        if told != reads:
            v.broke("byte read", scope.t, f"{[hex(x) for x in told]} for {[hex(x) for x in reads]}")
        n = sum(1 for r in host.words if r & 0x100)
        if n != len(lost):
            v.broke("told of a loss", scope.t, f"{n} times, {len(lost)} words were lost")
    v.count("writes", len(got))
    v.count("reads", len(told))
    return v


def script(items):
    """items: a word, or (word, answer) for a read, or ("lost", word) for one that must be reported."""
    def run(h):
        for x in items:
            w = x if isinstance(x, int) else x[1] if x[0] == "lost" else x[0]
            yield from h.push(w)
            if not isinstance(x, int):
                yield from h.reply()
                if x[0] == "lost":
                    yield from h.pause(int(h.rest * h.us))      # by then the display is well again
        yield from h.pause(int(2200 * h.us))
    return run


SET = [0x28, 0x0C, 0x01, 0x06]
CH = lambda s: [0x100 | b for b in s]                                              # noqa: E731
CASES = {   # source, the host's words, the display's options, words lost, ms
    "set up, write and read back": ("clause", SET + CH(b"Hi\xff\x00") + [0x80, (0x300, 0x48), (0x300, 0x69), (0x200, 2)], {},
                                    (), 13),
    "a character of its own": ("clause", SET + [0x48] + CH([0x1F, 0x11, 0]) + [(0x200, 11), 0xC0] + CH(b"A")
                               + [(0x200, 0x41)], {}, (), 13),
    "the slowest oscillator": ("clause", SET + CH(b"Z") + [0x02, 0x81] + CH(b"y") + [(0x200, 2)], {"speed": 1.42}, (), 16),
    "busy for 18 ms": ("sheet", SET + CH(b"ab") + [(0x200, 2)], {"stuck": (9, 18000)}, (), 32),
    "busy for ever, then well again": ("defect", SET + CH(b"a") + [("lost", 0x200)] + CH(b"c") + [(0x200, 2)],
                                       {"stuck": (9, 45000)}, (5,), 86),
    "no display": ("defect", [("lost", 0x28), ("lost", 0x141)], {"there": False}, (0, 1), 96),
}
BUILDS = [{"CLK_KHZ": 4000}, {"CLK_KHZ": 25000},
          {"CLK_KHZ": 33333, "CTX": 3, "PIN_D4": 0, "PIN_RS": 4, "PIN_RW": 5, "PIN_E": 6}]


def setup(name, khz, pins=(RS, RW, E, D4), ctx=0):
    _, items, opt, lost, ms = CASES[name]
    lcd = Lcd(1e6 / khz, pins, **opt)
    host = Host(script(items), ctx, poll=max(40, khz // 100))
    host.us, host.rest = khz / 1000, 28000 if lcd.there else 0
    host.expect = [None if isinstance(x, int) or x[0] == "lost" else x[1] for x in items]
    scope = Scope(lcd, host, pullups=0xFF ^ 1 << pins[2])
    return scope, host, lcd, (lambda: judge(scope, host, lcd, khz, pins, lost)), ms * khz


def chip(name, equ):
    return setup(name, equ["CLK_KHZ"], (equ.get("PIN_RS", RS), equ.get("PIN_RW", RW), equ.get("PIN_E", E),
                                        equ.get("PIN_D4", D4)), equ.get("CTX", 0))


class Driver(Reference):
    def __init__(self, ns, fault=None):
        super().__init__(ns)
        self.fault, self.n = fault, 0
        self.drive(E, LOW)

    def _strobe(self, rs, rw, v=None):
        f, self.n = self.fault, self.n + 1
        if f == "RS late" and self.n == 20:
            yield from self.wait(0.3)
        else:
            self.drive(RS, HIGH if rs else LOW)
        self.drive(RW, HIGH if rw else LOW)
        for i in range(4):
            self.drive(D4 + i, FREE if rw and f != "drives in a read" else HIGH if v is None or v >> i & 1 else LOW)
        yield from self.wait(0.2)
        self.drive(E, HIGH)
        if f == "RS late" and self.n == 20:
            self.drive(RS, LOW if rs else HIGH)
            yield from self.wait(0.1)
            self.drive(RS, HIGH if rs else LOW)
        yield from self.wait(0.2 if f == "E too short" and self.n == 9 else 0.6)
        r = self.bus >> D4 & 15
        self.drive(E, LOW)
        yield from self.wait(0.6)
        return r

    def script(self):
        f = self.fault
        for v, us in ((3, 4200 if f != "initialization hurried" else 1000), (3, 110), (3, 110), (2, 60)):
            yield from self._strobe(0, 0, v)
            yield from self.wait(us)
        while True:
            w = yield from self.take()
            end = self.t + self.ticks(20000)
            while f != "busy flag not read":
                a = yield from self._strobe(0, 1)
                yield from self._strobe(0, 1)
                if not a & 8 or self.t > end and f != "waits for ever":
                    break
            else:
                a = 0
            if a & 8:
                yield from self.tell(0x100)
                continue
            yield from self.wait(8)
            rs = w >> 8 & 1
            if w & 0x200:
                a = yield from self._strobe(rs, 1)
                b = yield from self._strobe(rs, 1)
                yield from self.tell(a << 4 | b)
            else:
                x = (w & 15, w >> 4 & 15) if f == "low half first" else (w >> 4 & 15, w & 15)
                yield from self._strobe(rs, 0, x[0])
                yield from self._strobe(rs, 0, x[1])


A = "set up, write and read back"
CONTROLS = [("low half first", A, "byte sent"), ("busy flag not read", A, "busy"), ("E too short", A, "E"),
            ("RS late", A, "set-up and hold"), ("drives in a read", A, "the display's bits"),
            ("initialization hurried", A, "initialization"),
            ("waits for ever", "busy for ever, then well again", "told of a loss"), ("waits for ever", "no display", "no display")]


def reference(name, fault=None, cut=1.0):
    scope, host, _, verdict, ticks = setup(name, 20000)
    host.machine = Driver(50, fault)
    host.machine.run(scope, int(ticks * cut))
    return verdict()
