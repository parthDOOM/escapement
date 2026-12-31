"""Judge for a TM1637 controller.

Source: Titan Micro Electronics, TM1637 datasheet V2.4: START and STOP while CLK is high, DIO otherwise changed only
while CLK is low, bits least significant first, the chip pulls DIO low from the falling edge of the 8th clock to that of
the 9th; commands 40, 42, 44, C0 to C5, 80 to 8F; CLK at most 500 kHz and 250 kHz for a key read; pulses 400 ns, setup
and hold 100 ns, 1 us of waiting. The host's words are those of heldout/round2/sheets/tm1637.md."""
from bench import FREE, HIGH, LOW, Host, Party, Reference, Scope, Verdict, at, edges

PROGRAM = "tm1637.asm"
CLK, DIO = 0, 1


class Display(Party):
    def __init__(self, ns, clk, dio, key=0xFF, there=True, slow=0.05):
        super().__init__(ns)
        self.clk, self.dio, self.key, self.there, self.slow = clk, dio, key, there, slow
        self.ram, self.control, self.auto, self.addr = [0] * 6, 0, True, 0

    def _next(self):
        """'start', 'stop', or the bit at a rising edge of CLK."""
        while True:
            c, d = self.level(self.clk), self.level(self.dio)
            yield 1 << self.clk | 1 << self.dio, self.t + self.ticks(1e6)
            if c and self.level(self.clk) and self.level(self.dio) != d:
                return "stop" if self.level(self.dio) else "start"
            if not c and self.level(self.clk):
                return self.level(self.dio)

    def _pull(self, state):
        yield from self.until(self.clk, 0)
        yield from self.wait(self.slow)
        self.pull(self.dio, state)

    def script(self):
        r = None
        while True:
            while r != "start":
                r = yield from self._next()
            n = 0
            while True:
                byte = 0
                for i in range(8):
                    r = yield from self._next()
                    if isinstance(r, str):
                        break
                    byte |= r << i
                if isinstance(r, str):
                    break
                if self.there:
                    yield from self._pull(LOW)
                r = yield from self._next()
                if isinstance(r, str):
                    break
                self._take(byte, n)
                n += 1
                if self.there and byte == 0x42 and n == 1:
                    for i in range(8):
                        yield from self._pull(FREE if self.key >> i & 1 else LOW)
                        yield from self._next()
                    yield from self._pull(LOW)
                    yield from self._next()
                yield from self._pull(FREE)

    def _take(self, b, n):
        if not self.there:
            return
        if n == 0:
            if b >> 6 == 1 and not b & 2:
                self.auto = not b & 4
            elif b >> 6 == 3:
                self.addr = b & 15
            elif b >> 6 == 2:
                self.control = b & 15
        elif self.addr < 6:
            self.ram[self.addr] = b
            self.addr += self.auto


def judge(scope, host, disp, khz, bit_khz, clk, dio, ram, control):
    v = Verdict()
    us = khz / 1000
    mine = {t for t, _ in scope.drives[dio]}
    for t, s in scope.drives[dio]:
        if s == HIGH:
            v.broke("open drain", t, "DIO driven high")
    c, d, rise, fall, moved = 1, 1, None, None, None
    items, bits, fell = [], [], None
    for t, p, x in sorted(edges(scope, clk, dio), key=lambda e: (e[0], (e[2] and 2) if e[1] == clk else 1)):
        if p == dio:
            d = x
            if t in mine:
                moved = t
            if c and rise is not None or c and not items:
                items.append(("stop" if x else "start", t, len(bits)))
                if t in mine and rise is not None and t - rise < 0.1 * us:
                    v.broke("setup and hold", t, f"START or STOP {(t - rise) / us:.2f} us after CLK rose")
                bits = []
            elif t in mine and fall is not None and t - fall < 0.1 * us:
                v.broke("setup and hold", t, f"DIO moved {(t - fall) / us:.2f} us after CLK fell")
        elif x:
            c = 1
            if fall is not None and t - fall < 0.4 * us:
                v.broke("CLK", t, f"low for {(t - fall) / us:.2f} us")
            if moved is not None and t - moved < 0.1 * us:
                v.broke("setup and hold", t, f"DIO moved {(t - moved) / us:.2f} us before CLK rose")
            if rise is not None and bits and (t - rise) * bit_khz < khz - 2 * bit_khz:
                v.broke("CLK", t, f"a period of {(t - rise) / us:.2f} us")
            rise = t
            bits.append((d, at(scope.drives[dio], t) == LOW, t))
            if len(bits) == 9:
                items.append(("byte", bits[0][2], bits))
                bits = []
        else:
            if rise is not None and t - rise < 0.4 * us:
                v.broke("CLK", t, f"high for {(t - rise) / us:.2f} us")
            if items and items[-1][0] == "start" and not bits and t - items[-1][1] < 0.1 * us:
                v.broke("setup and hold", t, "CLK fell too soon after START")
            c, fall = 0, t
    k, replies = 0, list(host.words)
    for w in host.asked:
        want = (["start"] if w & 0x100 else []) + ["byte"] + (["stop"] if w & 0x200 else [])
        got = items[k:k + len(want)]
        if len(got) < len(want):
            v.lacks(f"the byte of {w:03X}")
            break
        if [g[0] for g in got] != want or any(g[0] != "byte" and g[2] != (g[0] == "stop") for g in got):
            v.broke("START and STOP", got[0][1], f"{[g[0] for g in got]} for {want}")
            break
        k += len(want)
        b = got[want.index("byte")][2]
        val, t = sum(x[0] << i for i, x in enumerate(b[:8])), b[0][2]
        if w & 0x400:
            if any(x[1] for x in b[:8]):
                v.broke("the display's bits", t, "the controller held DIO")
        elif val != w & 255:
            v.broke("byte sent", t, f"{val:02X} for {w & 255:02X}")
        if b[8][1]:
            v.broke("the display's bits", b[8][2], "the controller held DIO in the 9th clock")
        if not replies:
            v.lacks("a reply")
            break
        r = replies.pop(0)
        if r != val | b[8][0] << 8:
            v.broke("reply", t, f"{r:03X}, the line had {val | b[8][0] << 8:03X}")
        v.count("bytes")
    if replies or k < len(items) and not v.missing:
        v.broke("too much", scope.t, f"{len(replies)} words and {len(items) - k} things on the line that nobody asked for")
    if not host.done:
        v.lacks("the host got no further")
    if not v.counts.get("bytes"):
        v.lacks("no bytes")
    if not v.missing:
        if disp.there and (disp.ram != ram or disp.control != control):
            v.broke("the display", scope.t, f"{disp.ram} {disp.control} for {ram} {control}")
        if not (scope.bus >> clk & 1 and scope.bus >> dio & 1):
            v.broke("rest", scope.t, "a line is low at the end")
    return v


def words(ws):
    def script(h):
        for w in ws:
            yield from h.ask(w)
        yield from h.pause(400)
    return script


def move(*b):
    """One transfer."""
    return [x | (0x100 if i == 0 else 0) | (0x200 if i == len(b) - 1 else 0) for i, x in enumerate(b)]


D = [0x3F, 0x06, 0xDB, 0x00, 0xFF, 0x81]
CASES = {
    "six digits": ("clause", move(0x40) + move(0xC0, *D) + move(0x8A), {}, D, 10),
    "one digit at a fixed address": ("clause", move(0x44) + move(0xC4, 0x55) + move(0xC1, 0xAA) + move(0x8F), {},
                                     [0, 0xAA, 0, 0, 0x55, 0], 15),
    "a key": ("clause", move(0x42, 0x4FF)[:1] + [0x6FF] + move(0x88), {"key": 0b11101011}, [0] * 6, 8),
    "no key, then the display": ("clause", move(0x42, 0x4FF)[:1] + [0x6FF] + move(0x44) + move(0xC0, 0x7F), {},
                                 [0x7F, 0, 0, 0, 0, 0], 0),
    "the display at its slowest": ("clause", move(0x42, 0x4FF)[:1] + [0x6FF] + move(0x40) + move(0xC2, 1, 2),
                                   {"key": 0x5A, "slow": 0.3}, [0, 0, 1, 2, 0, 0], 0),
    "nobody there": ("clause", move(0x40) + move(0xC0, 1), {"there": False}, None, None),
}
BUILDS = [{"CLK_KHZ": 25000, "BIT_KHZ": 249}, {"CLK_KHZ": 4000, "BIT_KHZ": 100},
          {"CLK_KHZ": 50000, "BIT_KHZ": 200, "CTX": 3, "PIN_CLK": 6, "PIN_DIO": 7}]


def setup(name, khz, bit_khz, clk=CLK, dio=DIO, ctx=0):
    _, ws, opt, ram, control = CASES[name]
    disp = Display(1e6 / khz, clk, dio, **opt)
    host = Host(words(ws), ctx, poll=40)
    scope = Scope(disp, host)
    return (scope, host, disp, (lambda: judge(scope, host, disp, khz, bit_khz, clk, dio, ram, control)),
            int(len(ws) * 13 * khz / bit_khz + 2500))


def chip(name, equ):
    return setup(name, equ["CLK_KHZ"], equ["BIT_KHZ"], equ.get("PIN_CLK", CLK), equ.get("PIN_DIO", DIO), equ.get("CTX", 0))


class Controller(Reference):
    def __init__(self, ns, fault=None):
        super().__init__(ns)
        self.fault, self.n = fault, 0
        self.drive(CLK, HIGH)

    def _clock(self, level):
        f, self.n = self.fault, self.n + 1
        self.drive(CLK, LOW)
        yield from self.wait(0.05 if f == "DIO too soon" and self.n == 7 else 1)
        self.drive(DIO, FREE if level else LOW)
        yield from self.wait(0.05 if f == "CLK too soon" and self.n == 7 else 1.5)
        self.drive(CLK, HIGH)
        yield from self.wait(1)
        if f == "DIO moves while CLK is high" and self.n == 14:
            self.drive(DIO, LOW if level else FREE)
        v = self.level(DIO)
        yield from self.wait(1.5)
        return v

    def script(self):
        f = self.fault
        while True:
            w = yield from self.take()
            if w & 0x100:
                yield from self.wait(1)
                self.drive(DIO, LOW)
                yield from self.wait(1)
            got = 0
            for i in range(8):
                k = 7 - i if f == "bits reversed" else i
                got |= (yield from self._clock(1 if w & 0x400 and f != "drives the key" else w >> k & 1)) << i
            ack = yield from self._clock(0 if f == "acknowledges itself" else 1)
            if w & 0x200 and f != "no STOP":
                self.drive(CLK, LOW)
                yield from self.wait(1)
                self.drive(DIO, LOW)
                yield from self.wait(1)
                self.drive(CLK, HIGH)
                yield from self.wait(1)
                self.drive(DIO, FREE)
                yield from self.wait(1)
            yield from self.tell(got | (0 if f == "tells no missing answer" else ack) << 8)


CONTROLS = [("bits reversed", "six digits", "byte sent"), ("DIO too soon", "six digits", "setup and hold"),
            ("CLK too soon", "six digits", "setup and hold"), ("acknowledges itself", "nobody there", "the display's bits"),
            ("DIO moves while CLK is high", "six digits", "START and STOP"), ("no STOP", "six digits", "START and STOP"),
            ("tells no missing answer", "nobody there", "reply")]


def reference(name, fault=None, cut=1.0):
    scope, host, _, verdict, ticks = setup(name, 20000, 200)
    host.machine = Controller(50, fault)
    host.machine.run(scope, int(ticks * cut))
    return verdict()
