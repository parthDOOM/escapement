"""Judge for a DMX512 receiver.

Source: ANSI E1.11-2024, section 8 and tables 6 and 7: 250 kbit/s +- 2%, a start bit, eight data bits, two stop bits;
a BREAK of 88 us or more and a MARK AFTER BREAK of 8 us or more must be taken (senders make 92 and 12); up to 512 slots
after the START Code; time between slots 0 to 1 s; packets of any length. A slot whose stop bits are missing ends what
can be used of the packet (9.1). Words and tape are those of heldout/round2/sheets/dmx512_rx.md. Only the slots of the last
packet are looked up: what is left of an earlier, longer one is not in the standard."""
import random

import uarts
from bench import FREE, HIGH, LOW, Host, Party, Reference, Scope, Verdict

PROGRAM = "dmx512_rx.asm"
RX, TAPE = 0, 0


class Desk(Party):
    """`play`: (slots, options) or ("mark", us). Options: brk, mab, gap (us between slots), bad (a slot without stops)."""

    def __init__(self, ns, pin, play, rate=1.0):
        super().__init__(ns)
        self.pin, self.play, self.bit = pin, play, 4 / rate

    def script(self):
        self.pull(self.pin, HIGH)
        yield from self.wait(60)
        for x in self.play:
            if x[0] == "mark":
                yield from self.wait(x[1])
                continue
            slots, o = x
            self.pull(self.pin, LOW)
            yield from self.wait(o.get("brk", 92))
            self.pull(self.pin, HIGH)
            yield from self.wait(o.get("mab", 12))
            for i, b in enumerate(slots):
                yield from uarts.send(self, self.pin, b, self.bit, stops=2, bad_stop=o.get("bad") == i)
                if o.get("gap"):
                    yield from self.wait(o["gap"])


def judge(scope, host, desk, khz, pin, tape, late=False):
    """Every packet but one still open at the end must have been told, and the last whole one with START Code 0 must be
    in the tape. With a host that reads late, whole packets may be missing, but none may be wrong (ours)."""
    v = Verdict()
    us = khz / 1000
    lv = scope.levels[pin]
    lows = [(t, next((u for u, y in lv if u > t and y), None)) for t, x in lv[1:] if not x]
    breaks = [(a, b) for a, b in lows if b is not None and b - a >= 87.9 * us]
    planned = [x for x in desk.play if x[0] != "mark"]
    v.count("packets", len(breaks))
    if len(breaks) < len(planned):
        v.lacks(f"{len(breaks)} of {len(planned)} packets")
    want, store = [], None
    for i, (a, b) in enumerate(breaks[:-1]):
        end = breaks[i + 1][0]
        chars = [c for c in uarts.read(lv, desk.bit * us, start=b) if c[0] < end - 40 * us]
        good, bad = [], False
        for c in chars:
            if not c[3]:
                bad = True
                break
            good.append(c[1])
        if not good:
            continue
        want.append(good[0] | len(good) << 16 | bad << 31)
        if good[0] == 0:
            store = good
    got = host.words
    if not want:
        v.lacks("no whole packet")
        return v
    if late and not v.missing:
        rest = iter(want)
        for g in got:
            if g not in rest:
                v.broke("packet", scope.t, f"{g:08X} is none of the packets sent, or out of order")
                return v
        if got[-1:] != want[-1:]:
            v.broke("packet lost", scope.t, "the last one, long after the host was back")
        want = got
    for i, (g, w) in enumerate(zip(got, want)):
        if g != w:
            v.broke("packet", scope.t, f"word {i} is {g:08X}, the line had {w:08X}")
            break
    else:
        if len(got) != len(want) and not v.missing:
            v.broke("packet lost" if len(got) < len(want) else "packet", scope.t, f"{len(got)} words for {len(want)}")
    v.count("told", len(got))
    if not v.missing and not v.findings:
        t = host.tape
        for n, x in enumerate(store or []):
            y = t[tape + n // 4 & 255] >> 8 * (n % 4) & 255
            if x != y:
                v.broke("slot", scope.t, f"slot {n} is {y:02X} in the tape, {x:02X} was sent")
                break
    if any(s != FREE for _, s in scope.drives[pin][1:]):
        v.broke("input", scope.t, "the receiver drove its input")
    return v


_r = random.Random(512)
FULL = [0] + [_r.randrange(256) for _ in range(512)]
SHORT = [0, 0x11, 0x22, 0x33, 0xFF, 0x00, 0x80]
END = [([0, 9, 8, 7], {}), ([0], {"brk": 200}), ("mark", 60)]        # the next packet, and the BREAK that ends it
# source, what is sent, the sender's rate, ticks the host waits before it reads (0: at once)
CASES = {
    "short packets": ("clause", [(SHORT, {}), ([0], {}), ([0, 1], {"gap": 30})] + END, 1.0, 0),
    "shortest BREAK and mark, 2% fast": ("clause", [(SHORT, {"brk": 88, "mab": 8}), ([0, 0, 0, 0xFF], {"brk": 88, "mab": 8})]
                                         + END, 1.02, 0),
    "2% slow": ("clause", [(SHORT, {}), ([0, 0, 0, 0xFF], {})] + END, 0.98, 0),
    "other START Codes": ("clause", [(SHORT, {}), ([0xCC, 1, 2, 3, 4, 5, 6, 7], {}), ([0x17, 65], {})] + END[1:], 1.0, 0),
    "a slot without stop bits": ("clause", [(SHORT, {}), ([0, 5, 6, 7, 8], {"bad": 3, "gap": 20})] + END, 1.0, 0),
    "the longest packet, then the shortest mark": ("defect", [(FULL, {"brk": 88, "mab": 8}), (SHORT, {"brk": 88, "mab": 8})]
                                                   + END, 1.0, 0),
}
_LATE = [([0, 1], {}), ([0, 2, 3], {}), ([0, 4], {}), ([0, 5, 6, 7, 8, 9, 10, 11], {}), ("mark", 500), (SHORT, {})]
for _us in (870, 900, 930, 960, 990, 1020):        # the host comes back at six places of the fourth packet
    CASES[f"a host that reads after {_us} us"] = ("defect", _LATE + END, 1.0, _us)
BUILDS = [{"CLK_KHZ": 20000}, {"CLK_KHZ": 25000}, {"CLK_KHZ": 50000, "CTX": 3, "PIN_RX": 7, "TAPE": 128}]

NOT_ON_RTL = tuple(c for c in CASES if CASES[c][3])


def setup(name, khz, pin=RX, ctx=0, tape=TAPE):
    _, play, rate, late = CASES[name]
    d = Desk(1e6 / khz, pin, play, rate)

    def reader(h):
        yield

    host = Host(reader, ctx, poll=max(40, khz // 200))
    if late:                             # the first word is left standing for so many us
        real = host.step

        def step(t, bus):
            return (0, 0) if t < late * khz / 1000 else real(t, bus)
        host.step = step
    scope = Scope(d, host)
    us = 60 + sum(x[1] if x[0] == "mark" else x[1].get("brk", 92) + 12 + len(x[0]) * (45 + x[1].get("gap", 0))
                  for x in play)
    return scope, host, d, (lambda: judge(scope, host, d, khz, pin, tape, bool(late))), int(us * khz / 1000)


def chip(name, equ):
    return setup(name, equ["CLK_KHZ"], equ.get("PIN_RX", RX), equ.get("CTX", 0), equ.get("TAPE", TAPE))


class Receiver(Reference):
    def __init__(self, ns, fault=None):
        super().__init__(ns)
        self.fault, self.tape = fault, [0] * 256

    def script(self):
        f, n, code, bad, taking = self.fault, 0, 0, False, False
        yield from self.wait(20)
        while True:
            yield from self.until(RX, 0)
            t0, b = self.t, 0
            if (yield from self.until(RX, 1, 87.5 if f != "BREAK of 100 us" else 100)):
                if (self.t - t0) * self.ns < 37500:
                    v = 0
                    lows = self.t
                    # sample the rest from the start edge
                    v = [0] * 9
                    k = int(((lows - t0) * self.ns / 4000))
                    for i in range(9):
                        w = t0 + (i + 1.5) * 4000 / self.ns
                        if round(w) > self.t:
                            yield 0, round(w)
                            v[i] = self.level(RX)
                        else:
                            v[i] = int(i + 1.5 > (lows - t0) * self.ns / 4000)
                    del k
                    b, stop = sum(x << i for i, x in enumerate(v[:8])), v[8]
                else:
                    b, stop = 0, 0
                if not taking or bad:
                    continue
                if not stop:
                    bad = f != "misses a bad slot"
                    yield from self.until(RX, 1)
                    continue
                if n == 0:
                    code = b
                if code == 0 and n < 513 or f == "stores every code":
                    m = n + (f == "one slot off")
                    s = 8 * (m % 4)
                    self.tape[m // 4] = self.tape[m // 4] & ~(255 << s) | b << s
                n += 1
                continue
            yield from self.until(RX, 1)  # a BREAK
            if taking and n:
                t = self.t
                yield from self.tell(code | n << 16 | bad << 31)
                if self.t - t > 8 and f != "reads on in mid-packet":
                    n, bad, taking = 0, False, False        # it has missed something: wait for a BREAK
                    continue
            n, bad, taking = 0, False, True


CONTROLS = [("one slot off", "short packets", "slot"), ("misses a bad slot", "a slot without stop bits", "packet"),
            ("stores every code", "other START Codes", "slot"),
            ("BREAK of 100 us", "shortest BREAK and mark, 2% fast", "packet lost"),
            ("reads on in mid-packet", "a host that reads after 870 us", "packet")]


def reference(name, fault=None, cut=1.0):
    scope, host, _, verdict, ticks = setup(name, 4000)
    host.machine = Receiver(250, fault)
    host.machine.run(scope, int(ticks * cut))
    return verdict()
