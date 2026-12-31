"""Judge for an MDIO manager (IEEE 802.3 clause 22 frames).

Sources: Texas Instruments DP83848C datasheet, "Serial Management Interface" and its AC timing (10 ns setup and hold of
MDIO around the rising edge of MDC), and clause 22's limits as heldout/round2/sheets/mdio_manager.md gives them: MDC at
most 2.5 MHz, high and low 160 ns, a PHY's bit 0 to 300 ns after the edge. The IEEE text itself was not at hand."""
from bench import FREE, HIGH, LOW, Host, Party, Reference, Scope, Verdict, at

PROGRAM = "mdio_manager.asm"
MDC, MDIO = 0, 1


class Phy(Party):
    """Answers at `addr`. Its bits change `delay` ns after the rising edge."""

    def __init__(self, ns, mdc, mdio, addr, delay):
        super().__init__(ns)
        self.mdc, self.mdio, self.addr, self.delay = mdc, mdio, addr, delay / 1000
        self.regs = {k: k * 0x1111 & 0xFFFF ^ 0x8001 for k in range(32)}

    def _bit(self):
        yield from self.until(self.mdc, 0)
        yield from self.until(self.mdc, 1)
        return self.level(self.mdio)

    def script(self):
        ones = 0
        while True:
            b = yield from self._bit()
            if b or ones < 32:
                ones = ones + 1 if b else 0
                continue
            ones, f = 0, 0
            for _ in range(13):
                f = f << 1 | (yield from self._bit())
            st, op, phy, reg = f >> 12, f >> 10 & 3, f >> 5 & 31, f & 31
            if st != 1 or phy != self.addr or op not in (1, 2):
                for _ in range(18):
                    yield from self._bit()
                continue
            if op == 1:
                w = 0
                for _ in range(18):
                    w = w << 1 | (yield from self._bit())
                if w >> 16 == 2:
                    self.regs[reg] = w & 0xFFFF
                continue
            yield from self._bit()       # the first half of the turnaround: nobody drives
            for b in [0] + [self.regs[reg] >> 15 - i & 1 for i in range(16)]:
                if self.delay * 1000 >= self.ns:
                    yield from self.wait(self.delay)
                self.pull(self.mdio, HIGH if b else LOW)
                yield from self._bit()
            if self.delay * 1000 >= self.ns:
                yield from self.wait(self.delay)
            self.pull(self.mdio, FREE)


def judge(scope, host, phy, khz, mdc, mdio, regs):
    v = Verdict()
    ns = 1e6 / khz
    c = scope.levels[mdc]
    up = [t for t, x in c[1:] if x]
    for (a, x), (b, _) in zip(c[1:], c[2:]):
        if (b - a) * ns < 160:
            v.broke("MDC", a, f"{'high' if x else 'low'} for {(b - a) * ns:.0f} ns")
            break
    for a, b in zip(up, up[1:]):
        if (b - a) * ns < 400:
            v.broke("MDC", a, f"a period of {(b - a) * ns:.0f} ns")
            break
    mine = [t for t, _ in scope.drives[mdio][1:]]
    j = 0
    for t in up:
        while j < len(mine) and mine[j] < t - 10 / ns:
            j += 1
        if j < len(mine) and mine[j] <= t + 10 / ns:
            v.broke("setup and hold", t, f"MDIO moved {(mine[j] - t) * ns:.0f} ns from the edge")
            break
    frames = [up[i:i + 64] for i in range(0, len(up), 64)]
    asked, replies = host.asked, list(host.words)
    v.count("frames", len(frames))
    if len(frames) < len(asked) or not frames or len(frames[-1]) < 64 or not host.done:
        v.lacks(f"{len(frames)} frames for {len(asked)} words")
    for f, w in zip(frames, asked):
        if len(f) < 64:
            break
        lv = [at(scope.levels[mdio], t - 1) for t in f]
        own = [at(scope.drives[mdio], t - 1) != FREE for t in f]
        if not all(lv[:32]):
            v.broke("preamble", f[0], f"{lv[:32].index(0)} ones before the frame")
            break
        read = w >> 29 & 1
        n = 14 if read else 32
        got = sum(b << 31 - i for i, b in enumerate(lv[32:32 + n]))
        if got != w >> 32 - n << 32 - n:
            v.broke("frame", f[32], f"{got:08X} for {w:08X}")
        if read:
            if any(own[46:]):
                v.broke("turnaround", f[46 + own[46:].index(True)], "the manager drove MDIO in the PHY's bits")
            if not replies:
                v.lacks("a reply")
                break
            line = sum(b << 17 - i for i, b in enumerate(lv[46:]))
            r = replies.pop(0)
            if r != line:
                v.broke("reply", f[63], f"{r:05X}, the line had {line:05X}")
            v.count("reads")
    if replies:
        v.broke("reply", scope.t, "a word nobody asked for")
    if host.done and not v.missing:
        for k, x in regs.items():
            if phy.regs[k] != x:
                v.broke("register", scope.t, f"{k} holds {phy.regs[k]:04X}, {x:04X} was written")
        if at(scope.drives[mdio], scope.t) != FREE:
            v.broke("rest", scope.t, "MDIO driven between frames")
    return v


def wr(reg, x, phy=5):
    return 1 << 30 | 1 << 28 | phy << 23 | reg << 18 | 2 << 16 | x


def rd(reg, phy=5):
    return 1 << 30 | 2 << 28 | phy << 23 | reg << 18


def words(ws):
    def script(h):
        for w in ws:
            yield from h.push(w)
        for w in ws:
            if w >> 29 & 1:
                yield from h.reply()
        yield from h.pause(int(100 * h.us))
    return script


CASES = {   # source, words, the PHY's address and delay, registers at the end
    "write, then read back": ("clause", [wr(0, 0x1234), rd(0), wr(31, 0xFFFF), rd(31), wr(16, 0), rd(16), wr(4, 0x8001),
                                         rd(4)], 5, 150, {0: 0x1234, 31: 0xFFFF, 16: 0, 4: 0x8001}),
    "a PHY that is not there": ("clause", [rd(3, 9), wr(3, 0x5A5A, 9), rd(3)], 5, 150, {3: 0x3333 ^ 0x8001}),
    "a PHY at its slowest": ("clause", [rd(7), rd(8), wr(9, 0xAAAA), rd(9)], 0, 300, {}),
    "a PHY at its fastest": ("clause", [rd(7, 31), rd(8, 31), wr(9, 0x5555, 31), rd(9, 31)], 31, 0, {9: 0x5555}),
}
CASES["a PHY at its slowest"][1][:] = [rd(7, 0), rd(8, 0), wr(9, 0xAAAA, 0), rd(9, 0)]
BUILDS = [{"CLK_KHZ": 25000, "MDC_KHZ": 800}, {"CLK_KHZ": 4000, "MDC_KHZ": 140},
          {"CLK_KHZ": 50000, "MDC_KHZ": 1780, "CTX": 2, "PIN_MDC": 7, "PIN_MDIO": 3}]


def setup(name, khz, mhz, mdc=MDC, mdio=MDIO, ctx=0):
    _, ws, addr, delay, regs = CASES[name]
    phy = Phy(1e6 / khz, mdc, mdio, addr, delay)
    host = Host(words(ws), ctx, poll=40)
    host.us = khz / 1000
    scope = Scope(phy, host)
    return (scope, host, phy, (lambda: judge(scope, host, phy, khz, mdc, mdio, regs)),
            int((len(ws) * 66 / mhz * 1.15 + 130) * khz / 1000))


def chip(name, equ):
    return setup(name, equ["CLK_KHZ"], equ["MDC_KHZ"] / 1000, equ.get("PIN_MDC", MDC), equ.get("PIN_MDIO", MDIO),
                 equ.get("CTX", 0))


class Manager(Reference):
    H = 500                              # ns

    def __init__(self, ns, fault=None):
        super().__init__(ns)
        self.fault = fault
        self.drive(MDC, LOW)

    def script(self):
        f, h, n = self.fault, round(self.H / self.ns), 0
        while True:
            w = yield from self.take()
            n += 1
            read, got = w >> 29 & 1, 0
            for i in range(-32 if f != "short preamble" else -30, 32):
                b = 1 if i < 0 else w >> 31 - i & 1
                if f == "wrong bit" and i == 9:
                    b ^= 1
                t = self.t
                self.drive(MDC, LOW)
                yield 0, t + 1
                free = read and i >= (15 if f == "drives the turnaround" else 14)
                self.drive(MDIO, FREE if free else HIGH if b else LOW)
                yield 0, t + (h if f != "MDC too fast" or n != 2 else h // 4)
                if f == "samples late":
                    pass
                elif i >= 14:
                    got = got << 1 | self.level(MDIO)
                self.drive(MDC, HIGH)
                if f == "holds too little" and i == 3:
                    self.drive(MDIO, FREE)
                yield 0, t + (2 * h if f != "MDC too fast" or n != 2 else h // 2)
                if f == "samples late" and i >= 14:
                    got = got << 1 | self.level(MDIO)
            self.drive(MDC, LOW)
            self.drive(MDIO, FREE)
            if read:
                yield from self.tell(got)


FIRST = "write, then read back"
CONTROLS = [("wrong bit", FIRST, "frame"), ("short preamble", FIRST, "preamble"), ("MDC too fast", FIRST, "MDC"),
            ("drives the turnaround", FIRST, "turnaround"), ("samples late", FIRST, "reply"),
            ("holds too little", FIRST, "setup and hold")]


def reference(name, fault=None, cut=1.0):
    scope, host, _, verdict, ticks = setup(name, 100000, 1.0)
    host.machine = Manager(10, fault)
    host.machine.run(scope, int(ticks * cut))
    return verdict()
