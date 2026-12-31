"""Judge for an HDLC sender and receiver on a clocked line.

Source: RFC 1662, section 5 (bit-synchronous framing: the flag 01111110, a 0 after every five 1s, seven or more 1s abort)
and appendix C (the 16-bit frame check sequence: initial FFFF, complemented, low octet first, good residue F0B8); bits
least significant first. A host too slow for the sender is not in the RFC: the frame must then be aborted, and nothing
of it may go out as another frame (ours). Words and tape counters are those of heldout/round2/sheets/hdlc.md, with the
mark [9] on a frame's first byte that the program asks for since 23 December 2026."""
from bench import HIGH, LOW, Host, Party, Reference, Scope, Verdict, at

PROGRAM = "hdlc.asm"
TXC, TXD, RXC, RXD, TAPE = 0, 1, 2, 3, 0xD0


def fcs(data):
    r = 0xFFFF
    for v in data:
        for i in range(8):
            r = r >> 1 ^ (0x8408 if (r ^ v >> i) & 1 else 0)
    return r


def with_fcs(data):
    r = fcs(data) ^ 0xFFFF
    return bytes(data) + bytes([r & 255, r >> 8])


def bits(data):
    return [v >> i & 1 for v in data for i in range(8)]


def stuff(b):
    out, ones = [], 0
    for x in b:
        out.append(x)
        ones = ones + 1 if x else 0
        if ones == 5:
            out.append(0)
            ones = 0
    return out


FLAG = [0, 1, 1, 1, 1, 1, 1, 0]


def parse(stream):
    """What a line said: ("frame", bits without the stuffing) and ("abort", bits so far), with the place of its end."""
    out, ones, buf, inside = [], 0, [], False
    for i, x in enumerate(stream):
        if x:
            ones += 1
            if ones == 7 and inside:
                out.append(("abort", buf[:-5] if len(buf) >= 5 else [], i))
                inside = False
            elif ones <= 5:
                buf.append(1)
            continue
        if ones == 6:                    # a flag: its first 0 and five of its 1s are in buf
            if inside:
                out.append(("frame", buf[:-6], i))
            buf, inside = [], True
        elif ones == 5:
            pass                         # the stuffed 0
        elif ones < 5:
            buf.append(0)
        ones = 0
    return out, inside


def octets(b):
    return bytes(sum(x << i for i, x in enumerate(b[k:k + 8])) for k in range(0, len(b) - 7, 8))


class Line(Party):
    """The far end of the receiver: sends `stream` at `us` a bit, RXD changed while RXC is low."""

    def __init__(self, ns, rxc, rxd, stream, us):
        super().__init__(ns)
        self.rxc, self.rxd, self.stream, self.us = rxc, rxd, stream, us

    def script(self):
        self.pull(self.rxc, LOW)
        self.pull(self.rxd, HIGH)
        yield 0, 400
        t0 = self.t
        for n, x in enumerate(self.stream):
            a = t0 + n * self.us * 1000 / self.ns
            yield 0, round(a)
            self.pull(self.rxc, LOW)
            self.pull(self.rxd, HIGH if x else LOW)
            yield 0, round(a + self.us * 500 / self.ns)
            self.pull(self.rxc, HIGH)


def sampled(scope, clk, data):
    up = [t for t, x in scope.levels[clk][1:] if x]
    return [at(scope.levels[data], t - 1) for t in up], up


def judge_tx(scope, host, khz, baud, txc, txd, want, aborts):
    v = Verdict()
    s, up = sampled(scope, txc, txd)
    v.count("bits", len(s))
    if len(s) < 40:
        v.lacks("fewer than 40 bits")
        return v
    half = -(-khz * 1000 // (2 * baud))
    c = [e for e in scope.levels[txc] if e[0] >= up[0]]         # from the first clock on
    for (a, x), (b, _) in zip(c, c[1:]):
        if b - a != half:
            v.broke("TXC", a, f"{'high' if x else 'low'} for {b - a} ticks, {half} expected")
            break
    high = [(a, b) for (a, x), (b, _) in zip(c, c[1:]) if x]
    k = 0
    for t, _ in scope.levels[txd][1:]:
        while k < len(high) and high[k][1] <= t:
            k += 1
        if k < len(high) and high[k][0] <= t:
            v.broke("TXD", t, "changed while TXC was high")
            break
    items, _ = parse(s)
    good = []
    for what, b, i in items:
        if what == "abort":
            v.count("aborts")
            continue
        if not b:
            continue                     # flags back to back
        if len(b) % 8:
            v.broke("whole octets", up[i], f"a frame of {len(b)} bits")
            continue
        o = octets(b)
        if fcs(o) != 0xF0B8:
            v.broke("FCS", up[i], o.hex(" "))
        good.append(o[:-2])
    v.count("frames", len(good))
    for i, (g, w) in enumerate(zip(good, want)):
        if g != bytes(w):
            v.broke("frame", scope.t, f"number {i} is {g.hex(' ')}, the host gave {bytes(w).hex(' ')}")
            break
    if len(good) > len(want):
        v.broke("frame", scope.t, f"one that the host did not give: {good[len(want)].hex(' ')}")
    if len(good) < len(want) or not host.done:
        v.lacks(f"{len(good)} of {len(want)} frames")
    if not v.missing:
        if v.counts.get("aborts", 0) != aborts:
            v.broke("abort", scope.t, f"{v.counts.get('aborts', 0)} on the line, {aborts} expected")
        t = host.tape
        if (t[TAPE + 1], t[TAPE + 2]) != (len(good), aborts):
            v.broke("counters", scope.t, f"{t[TAPE + 1]} sent and {t[TAPE + 2]} aborted, {len(good)} and {aborts} were")
    return v


def judge_rx(scope, host, khz, rxc, rxd, planned):
    v = Verdict()
    s, up = sampled(scope, rxc, rxd)
    v.count("bits", len(s))
    if len(s) < planned:
        v.lacks(f"{len(s)} of {planned} bits")
    want = []
    for what, b, _ in parse(s)[0]:
        o = octets(b)
        if not o:
            continue
        kind = (3 if what == "abort" else 4 if len(b) % 8 else 5 if len(o) < 4 else 1 if fcs(o) == 0xF0B8 else 2)
        want.append((o, kind))
    got, cur = [], []
    for w in host.words:
        if w >> 24:
            got.append((bytes(cur), w >> 24, w & 0xFFFF))
            cur = []
        else:
            cur.append(w & 255)
    v.count("frames", len(got))
    if not want:
        v.lacks("no frame on the line")
    for i, (g, w) in enumerate(zip(got, want)):
        if g[1] != w[1]:
            v.broke("status", scope.t, f"frame {i} is called {g[1]}, it was {w[1]}")
        elif w[1] in (3, 4):             # no whole frame: its last octet may hold bits of the abort or the flag
            n = min(len(g[0]), len(w[0]))
            if abs(len(g[0]) - len(w[0])) > 1 or g[0][:n] != w[0][:n] or g[2] != len(g[0]):
                v.broke("octets", scope.t, f"frame {i}: {g[0].hex(' ')} ({g[2]}) for {w[0].hex(' ')}")
        elif g[0] != w[0] or g[2] != len(w[0]):
            v.broke("octets", scope.t, f"frame {i}: {g[0].hex(' ')} ({g[2]}) for {w[0].hex(' ')}")
    if not v.missing and len(got) != len(want):
        v.broke("frame lost" if len(got) < len(want) else "status", scope.t, f"{len(got)} frames told, {len(want)} sent")
    return v


def frame(data, marks=True):
    return [b | (0x100 if i == len(data) - 1 else 0) | (0x200 if i == 0 and marks else 0) for i, b in enumerate(data)]


F1, F2 = [0xFF, 0x03, 0xC0, 0x21], [0x7E, 0x7D, 0xFF, 0xFF, 0xFF, 0x00, 0x3F, 0xF8]
F3 = [0x55]


def sender(*blocks):
    def script(h):
        for b in blocks:
            if isinstance(b, int):
                yield from h.pause(b * h.bit)
            else:
                for w in b:
                    yield from h.push(w)
        yield from h.pause(int(60 * h.bit))
    return script


W = with_fcs
SPOILT = W(F1)[:-1] + bytes([W(F1)[-1] ^ 0x10])
TX = {   # what the host gives, the frames that must go out, aborts, bits
    "send: octets that need stuffing": ("clause", [frame(F1), frame(F2), frame(F3)], [F1, F2, F3], 0, 330),
    "send: 1s across octets and into the FCS": ("clause", [frame([0xF8, 0x1F]), frame([0xFF] * 6), frame([0, 0])],
                                                [[0xF8, 0x1F], [0xFF] * 6, [0, 0]], 0, 300),
    "send: a host that stops for 60 bits": ("defect", [frame(F2)[:3], 60, frame(F2)[3:], frame(F1)], [F1], 1, 400),
    "send: a host that gives a frame up": ("sheet", [frame(F2)[:3], 60, frame(F3), frame(F1)], [F3, F1], 1, 400),
}
RX = {
    "receive: good frames": ("clause", FLAG + stuff(bits(W(F1))) + FLAG + stuff(bits(W(F2))) + FLAG * 3
                             + stuff(bits(W(F3 * 2))) + FLAG * 2),
    "receive: a wrong FCS, then a good frame": ("clause", FLAG * 2 + stuff(bits(SPOILT)) + FLAG + stuff(bits(W(F1)))
                                                + FLAG * 2),
    "receive: aborted, then a good frame": ("clause", FLAG + stuff(bits(W(F2)))[:45] + [1] * 9 + [0] + FLAG
                                            + stuff(bits(W(F1))) + FLAG * 2),
    "receive: one bit more than whole octets": ("defect", FLAG * 2 + stuff(bits(W(F2)) + [1]) + FLAG * 2
                                                + stuff(bits(W(F1))) + FLAG * 2),
    "receive: one bit less": ("clause", FLAG * 2 + stuff(bits(W(F2))[:-1]) + FLAG * 2 + stuff(bits(W(F1))) + FLAG * 2),
    "receive: three octets, idle 1s, a good frame": ("clause", FLAG + stuff(bits([1, 2, 3])) + FLAG + [1] * 20 + FLAG
                                                     + stuff(bits(W(F1))) + FLAG * 2),
}
CASES = {**TX, **RX}
BUILDS = [{"CLK_KHZ": 25000, "BAUD": 125000}, {"CLK_KHZ": 4000, "BAUD": 20000},
          {"CLK_KHZ": 50000, "BAUD": 600000, "RX_BAUD": 250000, "CTX_TX": 2, "CTX_RX": 3, "PIN_TXC": 7, "PIN_TXD": 6}]


def setup(name, khz, baud, rx_baud=None, pins=(TXC, TXD, RXC, RXD), ctx=(0, 1)):
    txc, txd, rxc, rxd = pins
    if name in TX:
        _, blocks, want, aborts, n = TX[name]
        host = Host(sender(*blocks), ctx[0], poll=16)
        host.bit = khz * 1000 // baud
        scope = Scope(host)
        return (scope, host, None, (lambda: judge_tx(scope, host, khz, baud, txc, txd, want, aborts)),
                n * host.bit + 2000)
    stream = RX[name][1]
    us = 1e6 / (rx_baud or baud)
    host = Host(lambda h: iter(()), ctx[1], poll=100)
    line = Line(1e6 / khz, rxc, rxd, stream, us)
    scope = Scope(line, host)
    return (scope, host, line, (lambda: judge_rx(scope, host, khz, rxc, rxd, len(stream))),
            int((len(stream) + 3) * us * khz / 1000) + 3000)


def chip(name, equ):
    return setup(name, equ["CLK_KHZ"], equ["BAUD"], equ.get("RX_BAUD"),
                 (equ.get("PIN_TXC", TXC), equ.get("PIN_TXD", TXD), RXC, RXD), (equ.get("CTX_TX", 0), equ.get("CTX_RX", 1)))


class Both(Reference):
    """Sender on context 0, receiver on context 1, a bit of 40 ticks."""
    BIT = 40

    def __init__(self, ns, fault=None, rx=False):
        super().__init__(ns, 1 if rx else 0)
        self.fault, self.rx, self.tape = fault, rx, [0] * 256
        self.drive(TXC, LOW)

    def script(self):
        yield from (self._receive() if self.rx else self._send())

    def _put(self, b):
        h = self.BIT // 2
        t = self.t
        self.drive(TXC, LOW)
        self.drive(TXD, HIGH if b else LOW)
        yield 0, t + h
        self.drive(TXC, HIGH)
        if self.fault == "TXD changes high" and self.tape[TAPE + 1] == 1:
            yield 0, t + h + 3
            self.drive(TXD, HIGH)
        yield 0, t + 2 * h

    def _send(self):
        f = self.fault
        skipping = False
        while True:
            while skipping and self.me.rx:
                w = self.me.rx[0]
                if w & 0x200:
                    skipping = False
                    break
                self.me.rx.pop(0)
                skipping = not w & 0x100
            if not self.me.rx or skipping:
                for b in FLAG:
                    yield from self._put(b)
                continue
            data, ones = [], 0
            for b in FLAG:
                yield from self._put(b)
            while True:
                if not self.me.rx:
                    data = None
                    break
                w = self.me.rx.pop(0)
                data.append(w & 255)
                for b in bits([w & 255]):
                    yield from self._put(b)
                    ones = ones + 1 if b else 0
                    if ones == 5:
                        if f != "no stuffing":
                            yield from self._put(0)
                        ones = 0
                if w & 0x100:
                    break
            if data is None:
                self.tape[TAPE + 2] += 1
                for _ in range(8):
                    yield from self._put(1)
                yield from self._put(0)
                skipping = f != "sends the rest"
                continue
            tail = with_fcs(data)[-2:]
            if f == "FCS not complemented":
                tail = bytes(x ^ 255 for x in tail)
            for b in bits(tail):
                yield from self._put(b)
                ones = ones + 1 if b else 0
                if ones == 5:
                    yield from self._put(0)
                    ones = 0
            self.tape[TAPE + 1] += 1

    def _receive(self):
        f, ones, buf, inside, told = self.fault, 0, [], False, 0
        while True:
            yield from self.until(RXC, 0)
            yield from self.until(RXC, 1)
            x = self.level(RXD)
            end = None
            if x:
                ones += 1
                if ones == 7 and inside:
                    end = "abort"
                elif ones <= 5:
                    buf.append(1)
            else:
                if ones == 6:
                    end = "flag"
                elif ones < 5:
                    buf.append(0)
                ones = 0
            if inside and end is None and len(buf) - told * 8 >= 14:
                yield from self.tell(octets(buf[told * 8:])[0])   # held back: a flag may be starting
                told += 1
            if end is None:
                continue
            b = buf[:-6] if end == "flag" else buf[:-5]
            if inside and len(b) >= 8:
                o = octets(b)
                while told < len(o):
                    yield from self.tell(o[told])
                    told += 1
                extra = len(b) % 8
                if f == "one bit over is fine" and extra == 1:
                    extra = 0
                k = (3 if end == "abort" else 4 if extra else 5 if len(o) < 4 else 1 if fcs(o) == 0xF0B8 else 2)
                if f == "FCS not checked" and k == 2:
                    k = 1
                yield from self.tell(k << 24 | len(o))
            buf, inside, told = [], end == "flag", 0


S = "send: octets that need stuffing"
CONTROLS = [("no stuffing", S, "frame"), ("FCS not complemented", S, "FCS"), ("TXD changes high", S, "TXD"),
            ("sends the rest", "send: a host that stops for 60 bits", "frame"),
            ("one bit over is fine", "receive: one bit more than whole octets", "status"),
            ("FCS not checked", "receive: a wrong FCS, then a good frame", "status")]


def reference(name, fault=None, cut=1.0):
    khz = 4000
    scope, host, _, verdict, ticks = setup(name, khz, khz * 1000 // Both.BIT)
    host.poll = 8
    host.machine = Both(1e6 / khz, fault, name in RX)
    host.machine.run(scope, int(ticks * cut))
    return verdict()
