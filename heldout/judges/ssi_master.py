"""Judge for an SSI master that reads an absolute encoder.

Source: SICK 8027422, Technical information: SSI interface description, section 2: the encoder holds its position from
the first falling edge of a train, puts the MSB out at the first rising edge and one bit at each further one, at most
tv < T/2 late; the clock rests high longer than tm (15 to 25 us) between trains, and in asynchronous mode the wait is
constant within 20% and under 600 ms; up to 2 MHz. The words are those of heldout/round2/sheets/ssi_master.md, by which
an answer before the first train is 0."""
from bench import HIGH, LOW, Host, Party, Reference, Scope, Verdict
from uarts import sleep

PROGRAM = "ssi_master.asm"
CLK, DATA = 0, 1


class Encoder(Party):
    """Its position moves all the time. `late` is tv in us. `ready` False: DATA is low when a train begins."""

    def __init__(self, ns, clk, data, nbits, late, ready=True):
        super().__init__(ns)
        self.clk, self.data, self.nbits, self.late, self.ready = clk, data, nbits, late, ready
        self.held = []                   # (tick of the first falling edge, position)

    def position(self):
        return (0x5A5A5A5 ^ self.t * 40503) & (1 << self.nbits) - 1

    def script(self):
        self.pull(self.data, HIGH if self.ready else LOW)
        yield from self.until(self.clk, 1)
        while True:
            yield from self.until(self.clk, 0)
            p = self.position()
            self.held.append((self.t, p))
            for i in range(self.nbits - 1, -1, -1):
                yield from self.until(self.clk, 0)
                yield from self.until(self.clk, 1)
                yield from self.wait(self.late)
                self.pull(self.data, HIGH if p >> i & 1 else LOW)
            yield from self.wait(1)
            t = self.t                   # after the last clock: low for tm, then ready again
            yield from self.until(self.clk, 0, 1)
            self.pull(self.data, LOW)
            yield 0, t + self.ticks(20)
            self.pull(self.data, HIGH if self.ready else LOW)


def judge(scope, host, enc, khz, kbaud, nbits, period, clk):
    v = Verdict()
    us = khz / 1000
    c = [e for e in scope.levels[clk][1:]]
    falls = [t for t, x in c if not x]
    if len(falls) < nbits:
        v.lacks("not one train")
        return v
    half = -(-khz // (2 * kbaud))
    trains, cur = [], []
    for t in falls:
        if cur and t - cur[-1] > 2.5 * half:
            trains.append(cur)
            cur = []
        cur.append(t)
    v.count("trains", len(trains))
    for tr in trains:
        if len(tr) != nbits:
            v.broke("clocks", tr[0], f"{len(tr)} in a train, {nbits} asked for")
            break
    for (a, x), (b, _) in zip(c, c[1:]):
        if not (b - a == half or x and b - a > 2.5 * half):
            v.broke("CLK", a, f"{'high' if x else 'low'} for {b - a} ticks, {half} expected")
            break
        if x and 2.5 * half < b - a < 25 * us:
            v.broke("rest", a, f"{(b - a) / us:.1f} us between trains")
            break
    for a, b in zip(trains, trains[1:]):
        if abs(b[0] - a[0] - period * us) > 1:
            v.broke("period", b[0], f"{(b[0] - a[0]) / us:.2f} us between trains, {period} asked for")
            break
    ready = int(enc.ready) << nbits
    ends = [(tr[-1] + half, p | ready) for tr, (_, p) in zip(trains, enc.held)]
    asked = [t for t, _, _ in host.log]
    if len(host.words) < len(asked) or not host.done:
        v.lacks(f"{len(host.words)} answers for {len(asked)} questions")
    for q, got, w in zip(asked, host.pops, host.words):
        before = [x for e, x in ends if e <= q]
        within = [x for e, x in ends if q < e + 2 * half and e <= got]       # finished while it was answered
        fresh = [e for e, _ in ends if q - us < e <= q]      # a train that ended under 1 us ago may not be stored yet
        allowed = (before[-1:] or [0]) + within + ((before[-2:-1] or [0]) if fresh else [])
        if w not in allowed:
            v.broke("answer", q, f"{w:08X}, the encoder's last was {(before[-1:] or [0])[0]:08X}")
            break
        v.count("answers")
        if before:
            v.count("positions")
    if not v.missing and not v.counts.get("positions"):
        v.lacks("no position was read")
    return v


def ask(waits):
    def script(h):
        for w in waits:
            yield from h.pause(int(w * h.us))
            yield from h.ask(1)
    return script


CASES = {   # source, when the host asks (us apart), tv as a part of half a period, ready
    "a position in every train": ("clause", [130, 90, 100, 110, 100, 77, 200], 0.5, True),
    "asked before the first train is over": ("defect", [1, 3, 150], 0.5, True),
    "the slowest data": ("clause", [130, 100, 100, 100], 0.9, True),
    "the fastest data": ("clause", [130, 100, 100, 100], 0.02, True),
    "an encoder that is not ready": ("sheet", [130, 100, 100], 0.5, False),
}
BUILDS = [{"CLK_KHZ": 25000, "BAUD_KHZ": 500, "BITS": 25, "PERIOD_US": 100},
          {"CLK_KHZ": 25000, "BAUD_KHZ": 893, "PERIOD_US": 60},
          {"CLK_KHZ": 33333, "BAUD_KHZ": 400, "BITS": 31, "PERIOD_US": 150, "CTX": 3, "CTX_HOST": 2, "PIN_CLK": 6,
           "PIN_DATA": 7}, {"CLK_KHZ": 50000, "BAUD_KHZ": 1786, "BITS": 16, "PERIOD_US": 100}]


def setup(name, khz, kbaud, nbits, period, clk=CLK, data=DATA, ctx_host=1):
    _, waits, late, ready = CASES[name]
    enc = Encoder(1e6 / khz, clk, data, nbits, late * 500 / kbaud, ready)
    host = Host(ask(waits), ctx_host, poll=16)
    host.us = khz / 1000
    scope = Scope(enc, host)
    return (scope, host, enc, (lambda: judge(scope, host, enc, khz, kbaud, nbits, period, clk)),
            int((sum(waits) + 2.2 * period + 10) * khz / 1000))


def chip(name, equ):
    return setup(name, equ["CLK_KHZ"], equ["BAUD_KHZ"], equ.get("BITS", 25), equ["PERIOD_US"], equ.get("PIN_CLK", CLK),
                 equ.get("PIN_DATA", DATA), equ.get("CTX_HOST", 1))


class Master(Reference):
    H, N, PERIOD = 25, 25, 100           # ticks of 40 ns, clocks, us

    def __init__(self, ns, fault=None):
        super().__init__(ns, 1)
        self.fault, self.last = fault, 0 if fault != "memory not set" else 0xA5A50000
        self.drive(CLK, HIGH)

    def step(self, t, bus):
        r = super().step(t, bus)
        if self.me.rx and len(self.me.tx) < 2:
            self.me.rx.pop(0)
            self.me.tx.append(self.last)
        return r

    def script(self):
        f, h, n = self.fault, self.H, 0
        yield 0, 50
        t0 = self.t + 2
        while True:
            w = 0
            for i in range(self.N - (f == "a clock short") + (f == "a clock too many")):
                t = t0 + 2 * h * i
                if f != "reads too early":
                    yield from sleep(self, t - 1)
                    w = w << 1 | self.level(DATA)
                yield from sleep(self, t)
                self.drive(CLK, LOW)
                yield from sleep(self, t + h + (4 if f == "clock uneven" and n == 1 and i == 3 else 0))
                self.drive(CLK, HIGH)
                if f == "reads too early":
                    yield from sleep(self, t + h + 2)
                    w = w << 1 | self.level(DATA)
            yield from sleep(self, t + 2 * h - 1)
            if f != "reads too early":
                w = w << 1 | self.level(DATA)
            self.last = w & (2 << self.N) - 1
            n += 1
            t0 += self.PERIOD * 25 + (100 if f == "wait not constant" and n == 2 else 0)

A = "a position in every train"
CONTROLS = [("a clock short", A, "clocks"), ("a clock too many", A, "clocks"), ("clock uneven", A, "CLK"),
            ("wait not constant", A, "period"), ("reads too early", "the slowest data", "answer"),
            ("memory not set", "asked before the first train is over", "answer")]


def reference(name, fault=None, cut=1.0):
    scope, host, _, verdict, ticks = setup(name, 25000, 500, Master.N, Master.PERIOD)
    host.machine = Master(40, fault)
    host.machine.run(scope, int(ticks * cut))
    return verdict()
