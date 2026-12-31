"""Judge for a KNX TP1 sender behind an analogue transceiver.

Sources: onsemi NCN5121 datasheet (a 0 is a 35 us active pulse at the start of its bit, a 1 none; 9600 bit/s; the
repetitions after BUSY and after a missing or refused acknowledgement); the telegram rules (13 bit times a character,
even parity, the check field, the repeat bit, CC, 0C and C0, 50 bit times of idle and 3 more for low priority) as
heldout/round2/sheets/knx_tx.md and firmware/knx_tx.asm quote them from the KNX Tutor text E0808f, which was not at hand
again. A bus that carries nothing is in neither: the sender must stop trying and say so (ours)."""
from bench import HIGH, LOW, Host, Party, Reference, Scope, Verdict
from uarts import sleep

PROGRAM = "knx_tx.asm"
TX, RX = 0, 1
BIT = 1e6 / 9600                         # us
ACK = {"iack": 0xCC, "inack": 0x0C, "busy": 0xC0}


def char(b):
    """13 bit times: start, eight bits, even parity, stop and two of rest."""
    d = [b >> i & 1 for i in range(8)]
    return [0] + d + [sum(d) & 1, 1, 1, 1]


def telegram(data, again=False):
    data = list(data)
    if again:
        data[0] &= ~0x20
    x = 0
    for b in data:
        x ^= b
    return data + [x ^ 0xFF]


class Bus(Party):
    """`plan`: for each transmission in turn "iack", "inack", "busy", "none", "bad" or ("rival", n): at bit n, where the
    sender has a 1, another device sends a 0 and goes on with a telegram of its own. `dead`: RX never falls."""

    def __init__(self, ns, tx, rx, plan, dead=False):
        super().__init__(ns)
        self.tx, self.rx, self.plan, self.dead = tx, rx, plan, dead
        self.mine = False
        self.pulses = []                 # when the others were active

    def step(self, t, bus):
        super().step(t, bus)
        active = not self.dead and (self.mine or bus >> self.tx & 1)
        return (1 << self.rx, 0) if active else (0, 1 << self.rx)

    def _send(self, t0, bits):
        us = 1000 / self.ns
        for n, b in enumerate(bits):
            if not b:
                yield from sleep(self, t0 + n * BIT * us)
                self.mine = True
                self.pulses.append(self.t)
                yield from sleep(self, t0 + (n * BIT + 35) * us)
                self.mine = False

    def script(self):
        us = 1000 / self.ns
        for p in self.plan:
            yield from self.until(self.tx, 1)
            t0 = last = self.t
            if p[0] == "rival":
                yield from self._send(t0 + p[1] * BIT * us, [0, 1, 1] + char(0x5A) + char(0x33))
                yield from self.wait(100)
                continue
            while True:                  # the end: nothing for 14 bit times
                yield from self.until(self.tx, 0)
                last = self.t if self.t > last else last
                if not (yield from self.until(self.tx, 1, 12 * BIT)):
                    break
            n = round((last - t0) / us / BIT + 0.3) // 13 + 1                      # characters
            at = t0 + (n * 13 + 13) * BIT * us
            if p in ACK:
                yield from self._send(at, char(ACK[p])[:11])
            elif p == "bad":
                yield from self._send(at, [0, 0, 0, 1, 1, 0, 1, 0, 1, 1, 1])
            yield 0, max(self.t + 1, round(at + 12 * BIT * us))


def judge(scope, host, bus, khz, tx, tel, want):
    """`want`: for each telegram (words, attempts as (repetition, bits before it was cut), reply)."""
    v = Verdict()
    us = khz / 1000
    e = scope.levels[tx][1:]
    if e and not e[0][1]:
        e = e[1:]
    pulses = [(a, b) for (a, x), (b, _) in zip(e, e[1:]) if x]
    v.count("pulses", len(pulses))
    sent = []
    for a, b in pulses:
        if abs((b - a) / us - 35) > 1.5:
            v.broke("pulse", a, f"{(b - a) / us:.1f} us")
            break
    for a, _ in pulses:
        if sent and (a - sent[-1][-1]) / us < 20 * BIT:
            sent[-1].append(a)
        else:
            sent.append([a])
    v.count("transmissions", len(sent))
    if not sent:
        v.lacks("nothing on the bus")
        return v
    plan = [(w, *x) for w, xs, _ in want for x in xs]
    for i, (s, (w, again, cut, idle)) in enumerate(zip(sent, plan)):
        bits = [b for c in telegram(w, again) for b in char(c)]
        grid, start, base = [], s[0], 0  # each character from its own start bit, as a receiver takes it
        for a in s:
            g = (a - start) / us / BIT
            if g > 12.5:
                base += 13 * round(g / 13)
                start = a
                g -= 13 * round(g / 13)
            grid.append(base + g)
        off = [g for g in grid if abs(g - round(g)) > 0.02]
        if off:
            v.broke("bit grid", s[0], f"a pulse at {off[0]:.3f} bit times")
            continue
        got = {round(g) for g in grid}
        right = {n for n, b in enumerate(bits) if not b and (cut is None or n < cut)}
        if got != right:
            if i == len(sent) - 1 and got < right and scope.t - s[-1] < 20 * BIT * us:
                v.lacks("the last transmission is cut off")
                break
            n = min(got ^ right)
            what = "arbitration" if cut is not None and n >= cut else ("telegram", "repeat bit")[n in (6,) and not n // 13]
            v.broke(what, s[0], f"transmission {i}: bit {n} is {'a 0' if n in got else 'a 1'}")
        before = [b for a, b in pulses if b < s[0]] + [p + round(35 * us) for p in bus.pulses if p < s[0]]
        if before and not bus.dead:
            rest = (s[0] - max(before)) / us / BIT
            if rest < idle - 0.5:
                v.broke("idle time", s[0], f"{rest:.1f} bit times before transmission {i}, {idle} are due")
    if len(sent) > len(plan):
        v.broke("repetitions", sent[len(plan)][0], f"{len(sent)} transmissions, {len(plan)} are due")
    elif len(sent) < len(plan):
        v.lacks(f"{len(sent)} of {len(plan)} transmissions")
    replies = [r for _, _, r in want]
    for i, (g, r) in enumerate(zip(host.words, replies)):
        if g != r:
            v.broke("reply", scope.t, f"{g:04X} for {r:04X}")
            break
        v.count("replies")
    if len(host.words) < len(replies):
        v.lacks(f"{len(host.words)} of {len(replies)} replies")
        if bus.dead and len(sent) >= len(plan):
            v.broke("told nothing", scope.t, "the bus carries nothing and the host was not told")
    if host.done and scope.bus >> tx & 1:
        v.broke("rest", scope.t, "the driver is left on")
    return v


GRP = [0xBC, 0x11, 0x01, 0x08, 0x01, 0xE1, 0x00, 0x81]                             # low priority
ALARM = [0xB8, 0x11, 0x02, 0x0A, 0x03, 0xE1, 0x00, 0x80]                           # 10: urgent
SHORT = [0xB0, 0xFF, 0x00]                                                         # system
N = None
CASES = {   # source, the bus, [(telegram, [(repetition, cut at bit, idle bit times)], reply)], bit times
    "acknowledged": ("clause", ["iack", "iack"], [(GRP, [(0, N, 53)], 0x01CC), (ALARM, [(0, N, 50)], 0x01CC)], 480),
    "refused, silent, spoilt, then acknowledged": ("clause", ["inack", "none", "bad", "iack"], [
        (SHORT, [(0, N, 50), (1, N, 50), (1, N, 50), (1, N, 50)], 0x04CC)], 660),
    "busy, then acknowledged": ("clause", ["busy", "iack", "iack"], [(GRP, [(0, N, 53), (1, N, 150)], 0x02CC),
                                                                    (SHORT, [(0, N, 50)], 0x01CC)], 740),
    "never acknowledged": ("clause", ["none"] * 4 + ["iack"], [(SHORT, [(0, N, 50)] + [(1, N, 50)] * 3, 0x0400),
                                                              (SHORT, [(0, N, 50)], 0x01CC)], 900),
    "a rival wins": ("clause", [("rival", 5), "iack"], [(GRP, [(0, 6, 53), (0, N, 53)], 0x02CC)], 520),
    "a bus that carries nothing": ("defect", [], [(SHORT, [(0, 1, 0)] * 4, 0x0400)], 700),
}
CASES["a rival wins"][1][0] = ("rival", 3)
BUILDS = [{"CLK_KHZ": 4000}, {"CLK_KHZ": 25000}, {"CLK_KHZ": 33333, "CTX": 3, "PIN_TX": 6, "PIN_RX": 7}]


def setup(name, khz, tx=TX, rx=RX, ctx=0):
    _, plan, want, nbits = CASES[name]
    bus = Bus(1e6 / khz, tx, rx, plan, dead=not plan)

    def script(h):
        for w, _, _ in want:
            for i, b in enumerate(w):
                yield from h.push(b | (i == len(w) - 1) << 8)
            yield from h.reply()
    host = Host(script, ctx, poll=max(16, khz // 100))
    scope = Scope(bus, host, pullups=0xFF ^ 1 << tx)
    return scope, host, bus, (lambda: judge(scope, host, bus, khz, tx, None, want)), int(nbits * BIT * khz / 1000)


def chip(name, equ):
    return setup(name, equ["CLK_KHZ"], equ.get("PIN_TX", TX), equ.get("PIN_RX", RX), equ.get("CTX", 0))


class Sender(Reference):
    def __init__(self, ns, fault=None):
        super().__init__(ns)
        self.fault, self.quiet = fault, 0
        self.drive(TX, LOW)

    def step(self, t, bus):
        if not bus >> RX & 1:
            self.quiet = t
        return super().step(t, bus)

    def script(self):
        f, us = self.fault, 1000 / self.ns
        while True:
            data = []
            while True:
                w = yield from self.take()
                data.append(w & 255)
                if w >> 8:
                    break
            n = nak = busy = deaf = 0
            again, idle, ack = False, 53 if data[0] & 4 else 50, 0
            while True:
                idle_t = (idle if f != "does not wait" else 20) * BIT * us
                while self.t < self.quiet + idle_t:
                    yield 0, max(self.t + 1, int(self.quiet + idle_t) + 1)
                n += 1
                lost = None
                t0 = self.t + 2
                out = telegram(data, again and f != "repeat bit forgotten")
                for k, b in enumerate(b for c in out for b in char(c)):
                    if f == "parity odd" and k % 13 == 9:
                        b ^= 1
                    yield from sleep(self, t0 + k * BIT * us)
                    self.drive(TX, LOW if b else HIGH)
                    yield from sleep(self, t0 + (k * BIT + 17) * us)
                    heard = self.level(RX)
                    yield from sleep(self, t0 + (k * BIT + (35 if f != "long pulses" else 45)) * us)
                    self.drive(TX, LOW)
                    if heard != b and f != "deaf to a rival":
                        lost = "rival" if b else "dead"
                        break
                if lost == "rival":
                    continue
                if lost == "dead":
                    deaf += 1
                    if deaf == 4 and f != "tries for ever":
                        ack = 0
                        break
                    yield from self.wait(60 * BIT)
                    continue
                end = t0 + len(out) * 13 * BIT * us
                got = None
                while self.t < end + 30 * BIT * us:
                    if not self.level(RX) and self.t > end:
                        a = self.t
                        bits = []
                        for k in range(11):
                            yield from sleep(self, a + (k * BIT + 15) * us)
                            bits.append(self.level(RX))
                        got = sum(b << i for i, b in enumerate(bits[1:9]))
                        if sum(bits[1:10]) & 1 or not bits[10] or got not in ACK.values():
                            got = 0
                        break
                    yield 1 << RX, round(end + 30 * BIT * us)
                ack = got or 0
                if ack == 0xCC:
                    break
                if ack == 0xC0:
                    busy += 1
                    idle = 150
                else:
                    nak += 1
                    idle = 50
                if busy > 3 or nak > 3:
                    break
                again = True
            yield from self.tell(ack | n << 8)


A, R = "acknowledged", "refused, silent, spoilt, then acknowledged"
CONTROLS = [("parity odd", A, "telegram"), ("long pulses", A, "pulse"), ("repeat bit forgotten", R, "repeat bit"),
            ("does not wait", R, "idle time"), ("deaf to a rival", "a rival wins", "arbitration"),
            ("tries for ever", "a bus that carries nothing", "told nothing")]


def reference(name, fault=None, cut=1.0):
    scope, host, _, verdict, ticks = setup(name, 1000)
    host.machine = Sender(1000, fault)
    host.machine.run(scope, int(ticks * cut))
    return verdict()
