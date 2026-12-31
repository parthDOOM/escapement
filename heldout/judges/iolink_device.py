"""Judge for an IO-Link device behind a transceiver.

Source: IO-Link Interface and System Specification V1.1.4, June 2024: 5.3.3.1 (frames of eight bits, even parity),
tables 9 and 10 (rates, wake-up 75 to 85 us, ready within 500 us), 7.3.2 and 7.3.3 (states; no answer to a message that
is wrong; back to STARTUP for a message type that is not expected), A.1 (MC, CKT, CKS, the check sum), A.2 (TYPE_0,
TYPE_2_1), A.3 (answer after 1 to 10 bit times, its frames at most 3 apart) and table B.1 (direct parameter page 1). The
device's own values, its host's words and what it leaves out are in heldout/round2/sheets/iolink_device.md. Fallback's
500 ms are left out here."""
import uarts
from bench import HIGH, LOW, Host, Party, Reference, Scope, Verdict, at

PROGRAM = "iolink_device.asm"
RX, TX, EN = 0, 1, 2
RATE = {1: 4800, 2: 38400, 3: 230400}
MINCYC = {1: 0x58, 2: 0x17, 3: 0x04}
STARTUP, PREOPERATE, OPERATE = 1, 2, 3


def check(octets):
    """The six bits of A.1.6 over the octets, the last one with its check bits 0."""
    x = 0x52
    for o in octets:
        x ^= o
    b = [x >> i & 1 for i in range(8)]
    return ((b[7] ^ b[5] ^ b[3] ^ b[1]) << 5 | (b[6] ^ b[4] ^ b[2] ^ b[0]) << 4 | (b[7] ^ b[6]) << 3
            | (b[5] ^ b[4]) << 2 | (b[3] ^ b[2]) << 1 | (b[1] ^ b[0]))


def page(com):
    return [0, 0, MINCYC[com], 0x00, 0x11, 0x08, 0x00, 0x08, 0x88, 0x0A, 0x0B, 0x0C, 0, 0, 0, 0]


def rd(a, kind=0, channel=1, **o):
    return ("msg", 0x80 | channel << 5 | a, kind, None, o)


def wr(a, v, kind=0, **o):
    return ("msg", 0x20 | a, kind, v, o)


class Master(Party):
    """`play`: ("wake",), ("gap", bit times), or a message; options spoil: "check", "parity"; slow: bit times between
    its frames; may: the device may miss it, as a master repeats what gets no answer."""

    def __init__(self, ns, rx, tx, play, bit):
        super().__init__(ns)
        self.rx, self.tx, self.play, self.bit = rx, tx, play, bit
        self.sent = []                   # (octets, wrong, tick of the end)

    def script(self):
        self.pull(self.rx, HIGH)
        yield from self.wait(600)
        for x in self.play:
            if x[0] == "wake":
                self.pull(self.rx, LOW)
                yield from self.wait(80)
                self.pull(self.rx, HIGH)
                yield from self.wait(500)
                self.sent.append(("wake", None, self.t))
            elif x[0] == "gap":
                yield from self.wait(x[1] * self.bit)
            else:
                _, mc, kind, od, o = x
                m = [mc, kind << 6] + ([od] if od is not None else [])
                m[1] |= check(m) ^ (4 if o.get("spoil") == "check" else 0)
                for i, b in enumerate(m):
                    yield from uarts.send(self, self.rx, b, self.bit, parity=int(o.get("spoil") == "parity" and i == 1))
                    if o.get("slow") and i < len(m) - 1:
                        yield from self.wait(o["slow"] * self.bit)
                self.sent.append((m, "may" if o.get("may") else bool(o.get("spoil")), self.t))
                yield from self.wait(52 * self.bit)          # the longest answer and some rest


def judge(scope, host, ma, khz, com, pins, bit):
    v = Verdict()
    rx, tx, en = pins
    b = bit * khz / 1000
    chars = uarts.read(scope.levels[tx], b, parity=0)
    n = sum(1 for x in ma.play if x[0] != "gap")
    v.count("messages", len(ma.sent))
    if len(ma.sent) < n:
        v.lacks(f"{len(ma.sent)} of {n} messages")
    # the device as the specification has it
    state, p1, told = 0, page(com), []
    data = [(t, w & 255) for t, _, w in host.log]
    ends = [e for _, _, e in ma.sent] + [scope.t + 1]
    for i, ((m, wrong, e), nxt) in enumerate(zip(ma.sent, ends[1:])):
        before = ends[i - 1] - 12 * b if i else 0
        if m == "wake":
            state = STARTUP
            continue
        got = [c for c in chars if e - 5 * b < c[0] < min(nxt, e + 50 * b)]
        if wrong == "may":
            wrong = False
            if not got:
                continue
        mc, kind = m[0], m[1] >> 6
        name = bytes(m).hex(" ")
        right = 2 if state == OPERATE else 0
        if not state or wrong or kind != right:
            if got:
                v.broke("answer", got[0][0], f"to {name}, which gets none")
            if state in (PREOPERATE, OPERATE) and not wrong and kind != right:
                state = STARTUP
            continue
        want, after = [], state
        if mc & 0x80:
            want.append(p1[mc & 31] if mc >> 5 & 3 == 1 and mc & 31 < 16 else 0)
        elif mc >> 5 & 3 == 1:
            a = mc & 31
            if a == 0:
                after = {0x97: STARTUP, 0x9A: PREOPERATE, 0x99: OPERATE}.get(m[2], state)
                told.append(m[2] | after << 8)
            elif a in (1, 4, 9, 10, 11):
                p1[a] = m[2]
        known = [w for t, w in data if t < before]           # data may go out a cycle after it came (ours)
        close = [w for t, w in data if before <= t <= e + 12 * b]
        if state == OPERATE:
            want.append(None)            # the process data, below
        if len(got) != len(want) + 1:
            if e + 50 * b > scope.t:
                v.lacks("the last answer is cut off")
            else:
                v.broke("answer" if got else "no answer", e, f"{len(got)} octets to {name}, {len(want) + 1} are due")
            state = after
            continue
        o = [c[1] for c in got]
        if not all(c[2] and c[3] for c in got):
            v.broke("frame", got[0][0], "a parity or stop bit is wrong")
        ta = (got[0][0] - e) / b
        if not 0.95 <= ta <= 10.05:
            v.broke("answer time", got[0][0], f"{ta:.2f} bit times")
        for x, y in zip(got, got[1:]):
            if (y[0] - x[0]) / b - 11 > 3:
                v.broke("answer time", y[0], f"{(y[0] - x[0]) / b - 11:.2f} bit times between frames")
        for t in (got[0][0], got[-1][0] + 10.8 * b):
            if at(scope.levels[en], round(t)) != 1:
                v.broke("driver", round(t), "off in an answer")
                break
        z = got[-1][0] + 14 * b
        if z < scope.t and at(scope.levels[en], round(z)):
            v.broke("driver", round(z), "still on 3 bit times after the answer")
        if o[-1] & 63 != check(o[:-1] + [o[-1] & 0xC0]):
            v.broke("check sum", got[-1][0], bytes(o).hex(" "))
        if o[-1] & 0x80:
            v.broke("event flag", got[-1][0], "set, and there are no events")
        if state == OPERATE:
            ok = known[-1:] + close
            if not known and not close:
                if not o[-1] & 0x40:
                    v.broke("process data", got[-1][0], f"{o[-2]:02X} called valid before the host gave any")
            elif known and (o[-1] & 0x40 or o[-2] not in ok) or not known and not o[-1] & 0x40 and o[-2] not in ok:
                v.broke("process data", got[-1][0], f"{o[-2]:02X} for {ok[0]:02X}")
        if want[:1] != [None] and want and o[0] != want[0]:
            v.broke("parameter", got[0][0], f"{o[0]:02X} to {name}, {want[0]:02X} is there")
        v.count("answers")
        state = after
    seen = sum(1 for c in chars)
    expected = sum(1 for c in chars if any(e - 5 * b < c[0] < e + 50 * b for m, _, e in ma.sent if m != "wake"))
    if seen > expected:
        v.broke("answer", scope.t, "frames that answer nothing")
    if not v.missing and host.words != told:
        v.broke("told", scope.t, f"{[hex(w) for w in host.words]} for {[hex(w) for w in told]}")
    if not v.counts.get("answers"):
        v.lacks("no answers")
    if at(scope.levels[en], scope.t):
        v.broke("driver", scope.t, "on at the end")
    return v


UP = [("wake",)] + [rd(a) for a in (2, 3, 4, 5)]
GO = [wr(0, 0x9A), rd(7), wr(0, 0x99)]
CYC = rd(0, 2, 3)                        # a cycle of OPERATE without on-request data (channel 3, address 0)
CASES = {   # source, the master, when the host gives process data (after so many bit times), the counter's start, bits
    "page 1": ("clause", [("wake",)] + [rd(a) for a in (2, 3, 4, 5, 6, 7, 8, 9, 10, 11)] + [wr(1, 0x20), rd(1)], {0: 0x5A}, 0),
    "up to OPERATE and process data": ("clause", UP + GO + [CYC, rd(8, 2), wr(1, 0x17, 2), CYC, rd(1, 2)],
                                       {0: 0x5A, 700: 0xC3}, 0),
    "messages that are wrong": ("clause", [("wake",), rd(2), rd(2, spoil="check"), rd(3, spoil="parity"), rd(4)] + GO
                                + [CYC, rd(0, 2, 3, spoil="check"), CYC], {0: 0x5A}, 0),
    "a slow master": ("clause", [("wake",), rd(2, slow=0.9), wr(1, 0x33, slow=0.9), rd(1, slow=0.9)], {0: 1}, 0),
    # one message only: at 38.4 kbit/s three low bits last as long as a wake-up, and on RX look the same
    "nobody woke it": ("clause", [rd(2), ("wake",), rd(2, may=True), rd(2), rd(4)], {0: 1}, 0),
    "OPERATE before the host has data": ("defect", UP + GO + [CYC, CYC, CYC], {730: 0x77}, 0),
    "a master that starts again": ("defect", UP + GO + [CYC, CYC, rd(2), rd(2), rd(4), rd(5)] + GO + [CYC], {0: 0x5A}, 0),
    "the counter wraps after the wake-up": ("defect", UP + GO + [CYC], {0: 0x5A}, 1),
}
BUILDS = [{"CLK_KHZ": 8000}, {"CLK_KHZ": 4000, "COM": 1}, {"CLK_KHZ": 50000, "COM": 3},
          {"CLK_KHZ": 25000, "CTX": 3, "PIN_RX": 5, "PIN_TX": 6, "PIN_EN": 7}]

MEMORY = ["page 1", "OPERATE before the host has data"]

NOT_ON_RTL = ("the counter wraps after the wake-up",)


def setup(name, khz, com=2, pins=(RX, TX, EN), ctx=0):
    _, play, given, wrap = CASES[name]
    bit = 1e6 / RATE[com]
    ma = Master(1e6 / khz, pins[0], pins[1], play, bit)
    us = khz / 1000

    def script(h):
        if wrap:                         # 2^32 comes 100 ms after the start, in the 150 ms a wake-up holds
            h.later = (((1 << 32) - 100 * khz) & ~3, ())
        yield from h.pause(int(100 * us))
        for t, w in sorted(given.items()):
            yield from h.pause(max(1, int(t * bit * us) - h.t))
            yield from h.push(w)
    host = Host(script, ctx, poll=max(16, khz // 200))
    scope = Scope(ma, host, pullups=0xFF ^ 1 << pins[2])
    n = sum(x[1] if x[0] == "gap" else 0 if x[0] == "wake" else 52 + 13 * (3 if x[3] is not None else 2) for x in play)
    ticks = int((n * bit + 600 + 600 * sum(x[0] == "wake" for x in play) + 20 * bit) * us)
    if wrap:
        ticks = max(ticks, 1)
    return scope, host, ma, (lambda: judge(scope, host, ma, khz, com, pins, bit)), ticks


def chip(name, equ):
    return setup(name, equ["CLK_KHZ"], equ.get("COM", 2),
                 (equ.get("PIN_RX", RX), equ.get("PIN_TX", TX), equ.get("PIN_EN", EN)), equ.get("CTX", 0))


class Device(Reference):
    def __init__(self, ns, bit, fault=None):
        super().__init__(ns)
        self.fault, self.bit = fault, bit
        self.pd = None if fault != "data called valid" else 0
        self.drive(TX, HIGH)
        self.drive(EN, LOW)

    def pull(self, pin, level):
        self.drive(pin, HIGH if level else LOW)

    def step(self, t, bus):
        if self.me.rx:
            self.pd = self.me.rx.pop(0) & 255
        return super().step(t, bus)

    def script(self):
        f, b, state, p1 = self.fault, self.bit * 1000 / self.ns, 0, page(2)
        yield 0, 20
        while True:
            yield from self.until(RX, 0)
            t0 = self.t
            if not state and f != "answers asleep":
                yield from self.until(RX, 1)
                if 50 <= (self.t - t0) * self.ns / 1000 <= 120:
                    state = STARTUP
                continue
            m, good = [], True
            while True:
                t0, x = self.t, []
                for i in range(1, 11):
                    yield from uarts.sleep(self, t0 + (i + 0.5) * b)
                    x.append(self.level(RX))
                m.append(sum(y << i for i, y in enumerate(x[:8])))
                good = good and sum(x[:9]) % 2 == 0 and x[9]
                if not (yield from self.until(RX, 0, 1.6 * self.bit)):
                    break
            end = t0 + 11 * b
            if (self.t - t0) * self.ns < 100000 and len(m) == 1:
                continue
            kind = 2 if state == OPERATE else 0
            good = good and len(m) == (2 if m[0] & 0x80 else 3)
            if good and f != "check sum ignored":
                good = m[1] & 63 == check([m[0], m[1] & 0xC0] + m[2:])
            if good and m[1] >> 6 != kind and f != "answers any type":
                state = STARTUP if f != "stays in OPERATE" else state
                good = False
            if not good:
                continue
            out, after = [], state
            page1 = m[0] >> 5 & 3 == 1
            if m[0] & 0x80:
                out.append(p1[m[0] & 31] if page1 and m[0] & 31 < 16 else 0)
            elif page1 and m[0] & 31 == 0:
                after = {0x97: STARTUP, 0x9A: PREOPERATE, 0x99: OPERATE}.get(m[2], state)
                yield from self.tell(m[2] | after << 8)
            elif page1 and m[0] & 31 in (1, 4, 9, 10, 11):
                p1[m[0] & 31] = m[2]
            if state == OPERATE:
                out.append(self.pd or 0)
            flag = 0x40 if self.pd is None else 0
            out.append(flag | check(out + [flag]) ^ (f == "check sum wrong"))
            state = after
            yield from uarts.sleep(self, end + (4 if f != "answers late" else 11) * b)
            self.drive(EN, HIGH)
            yield from self.wait(self.bit / 2)
            for o in out:
                yield from uarts.send(self, TX, o, self.bit, parity=0)
            if f != "driver left on":
                self.drive(EN, LOW)


A = "up to OPERATE and process data"
CONTROLS = [("check sum wrong", A, "check sum"), ("answers late", A, "answer time"), ("driver left on", A, "driver"),
            ("check sum ignored", "messages that are wrong", "answer"),
            ("stays in OPERATE", "a master that starts again", "no answer"),
            ("answers asleep", "nobody woke it", "answer"),
            ("data called valid", "OPERATE before the host has data", "process data")]


def reference(name, fault=None, cut=1.0):
    scope, host, _, verdict, ticks = setup(name, 1000)
    host.machine = Device(1000, 1e6 / 38400, fault)
    host.machine.run(scope, int(ticks * cut))
    return verdict()
