"""Judge for an RC-MM infrared sender.

Source: the RC-MM decoder of Linux 6.12, drivers/media/rc/ir-rcmm-decoder.c (P. Lerda, 2018), read as a description: a
start mark of 416.7 us and a space of 277.8, then for each two bits a mark of 166.7 and a space of 277.8, 444.4, 611.1
or 777.8 us, most significant first, 12 or 24 bits, and a closing mark. In periods of the 36 kHz carrier that is 15,
10, 6, and 10, 16, 22 or 28. `linux` below applies the decoder's own margins. The carrier's duty, the least time of
27.778 ms from one message to the next and the closing mark are from heldout/round2/sheets/rcmm_tx.md; Philips' own
description was not at hand."""
from bench import HIGH, LOW, Host, Reference, Scope, Verdict
from uarts import sleep

PROGRAM = "rcmm_tx.asm"
IR = 0
SPACE = (10, 16, 22, 28)
REPEAT = 27778                           # us


def linux(env):
    """The kernel decoder on [(mark or space, us)]: the bits and their number, or None."""
    near = lambda x, want, m: abs(x - want) <= m                                    # noqa: E731
    if len(env) < 3 or not near(env[0][1], 417, 166) or not near(env[1][1], 278, 166):
        return None
    bits, n = 0, 0
    for k in range(2, len(env) - 1, 2):
        if not near(env[k][1], 166, 83):
            return None
        val = next((i for i, w in enumerate((278, 444, 611, 778)) if near(env[k + 1][1], w, 83)), None)
        if val is None:
            break
        bits, n = bits << 2 | val, n + 2
    return bits, n


def judge(scope, host, khz, pin):
    v = Verdict()
    us = khz / 1000
    per = khz / 36                       # ticks in a carrier period
    c = scope.levels[pin][1:]
    c = c[1:] if c and not c[0][1] else c
    pulses = [(a, b) for (a, x), (b, _) in zip(c, c[1:]) if x]
    v.count("flashes", len(pulses))
    want = [(w & 0xFFFFFF, 24) if w >> 24 & 1 else (w & 0xFFF, 12) for w in host.asked]
    if len(pulses) < 20:
        v.lacks("no message")
    # marks: flashes no more than a period and a half apart
    marks = []
    for a, b in pulses:
        if marks and a - marks[-1][1] < 1.5 * per:
            marks[-1][1] = a
            marks[-1][2] += 1
        else:
            marks.append([a, a, 1])
        if not 0.2 * per <= b - a <= 0.34 * per:
            v.broke("carrier", a, f"a flash of {(b - a) / us:.1f} us")
            break
    for (a, _), (b, _) in zip(pulses, pulses[1:]):
        if b - a < 1.5 * per and abs(b - a - per) > 1.01:
            v.broke("carrier", a, f"a period of {(b - a) / us:.2f} us")
            break
    msgs = []
    for m in marks:
        if msgs and m[0] - msgs[-1][-1][1] < 60 * per:
            msgs[-1].append(m)
        else:
            msgs.append([m])
    v.count("messages", len(msgs))
    for i, (m, w) in enumerate(zip(msgs, want)):
        first = m[0][0]
        if len(m) != w[1] // 2 + 2 and i == len(msgs) - 1 and not host.done:
            v.lacks("the last message is cut off")
            break
        shape = [k[2] for k in m]
        gaps = [round((b[0] - a[0]) / per - a[2], 2) for a, b in zip(m, m[1:])]
        if shape != [15] + [6] * (len(m) - 1):
            v.broke("marks", first, f"{shape} carrier periods")
            continue
        if abs(gaps[0] - 10) > 0.1 or any(min(abs(g - s) for s in SPACE) > 0.1 for g in gaps[1:]):
            v.broke("spaces", first, f"{gaps} carrier periods")
            continue
        got = 0
        for g in gaps[1:]:
            got = got << 2 | min(range(4), key=lambda s: abs(g - SPACE[s]))
        if (got, 2 * len(gaps[1:])) != w:
            v.broke("bits", first, f"{got:X} in {2 * len(gaps[1:])} bits, the host gave {w[0]:X} in {w[1]}")
        env = []
        for a, b in zip(m, m[1:]):
            env += [(1, a[2] * per / us), (0, (b[0] - a[0] - a[2] * per) / us)]
        if linux(env + [(1, 166)]) != w:
            v.broke("Linux", first, f"its decoder makes {linux(env + [(1, 166)])} of it")
        v.count("right")
    for a, b in zip(msgs, msgs[1:]):
        if b[0][0] - a[0][0] < (REPEAT - 1) * us:
            v.broke("message period", b[0][0], f"{(b[0][0] - a[0][0]) / us:.0f} us after the last")
    if len(msgs) > len(want):
        v.broke("bits", msgs[len(want)][0][0], "a message nobody asked for")
    if len(msgs) < len(want) or not host.done:
        v.lacks(f"{len(msgs)} of {len(want)} messages")
        if len(msgs) < len(want):        # a word in hand and the air free: it must go out
            since = max(host.log[len(msgs)][0], (msgs[-1][0][0] if msgs else 0) + REPEAT * us)
            if scope.t - since > 5000 * us:
                v.broke("not sent", since, "a message in hand for 5 ms with the air free")
    if host.done and scope.bus >> pin & 1:
        v.broke("rest", scope.t, "the LED is left on")
    return v


L = lambda b: 1 << 24 | b                                                          # noqa: E731


def give(items):
    def script(h):
        for x in items:
            if x == "jump":
                yield from h.pause(int(29000 * h.us))
                h.later = h.jump
                yield from h.pause(2000)
            else:
                yield from h.push(x)
        yield from h.pause(int(18000 * h.us))
    return script


CASES = {
    "every symbol, both lengths": ("clause", [0x1B4, L(0xE4391B)], 62),
    "one message, all 0": ("clause", [0], 28),
    "24 bits, all 1": ("clause", [L(0xFFFFFF), 0xFFF], 62),
    "a long silence, then a message": ("defect", [0x2C7, "jump", 0x91E], 62),
}
BUILDS = [{"CLK_KHZ": 4000}, {"CLK_KHZ": 25000}, {"CLK_KHZ": 33333, "CTX": 3, "PIN_IR": 7}]

NOT_ON_RTL = ("a long silence, then a message",)


def setup(name, khz, pin=IR, ctx=0):
    _, items, ms = CASES[name]
    host = Host(give(items), ctx, poll=max(16, khz // 100))
    host.us = khz / 1000
    host.jump = ((1 << 31) + 40000, ())
    scope = Scope(host, pullups=0xFF ^ 1 << pin)
    return scope, host, None, (lambda: judge(scope, host, khz, pin)), ms * khz


def chip(name, equ):
    return setup(name, equ["CLK_KHZ"], equ.get("PIN_IR", IR), equ.get("CTX", 0))


class Sender(Reference):
    PER = 28                             # ticks of 1/1008 ms: 36 kHz

    def __init__(self, ns, fault=None):
        super().__init__(ns)
        self.fault = fault
        self.drive(IR, LOW)

    def _mark(self, t, n):
        for i in range(n):
            yield from sleep(self, t + i * self.PER)
            self.drive(IR, HIGH)
            yield from sleep(self, t + i * self.PER + self.PER // (2 if self.fault == "half the period on" else 4))
            self.drive(IR, LOW)

    def script(self):
        f, p, n = self.fault, self.PER, 0
        yield 0, 20
        while True:
            w = yield from self.take()
            n += 1
            if f == "goes quiet" and n == 2:
                return
            t0 = t = self.t + 4
            k = 24 if w >> 24 else 12
            yield from self._mark(t, 15)
            t += 25 * p
            for i in range(k - 2, -1, -2):
                s = w >> i & 3
                if f == "bits reversed":
                    s = s >> 1 | (s & 1) << 1
                yield from self._mark(t, 6 if f != "short marks" else 5)
                t += (6 + SPACE[s] + (1 if f == "long space" and i == 4 else 0)) * p
            if f != "no closing mark":
                yield from self._mark(t, 6)
            if f != "too soon":
                yield from sleep(self, t0 + 28 * 36 * p)
            else:
                yield from sleep(self, t + 100 * p)


E1 = "every symbol, both lengths"
CONTROLS = [("bits reversed", E1, "bits"), ("short marks", E1, "marks"), ("long space", E1, "spaces"),
            ("half the period on", E1, "carrier"), ("no closing mark", E1, "bits"), ("too soon", E1, "message period"),
            ("goes quiet", "a long silence, then a message", "not sent")]


def reference(name, fault=None, cut=1.0):
    scope, host, _, verdict, ticks = setup(name, 1008)
    host.machine = Sender(1e6 / 1008, fault)
    host.machine.run(scope, int(ticks * cut))
    return verdict()
