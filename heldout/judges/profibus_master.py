"""Judge for the data link of a PROFIBUS DP master.

Source: the open-source master profirust (github.com/Rahix/profirust, main, read 31 December 2026), src/consts.rs and
src/fdl/telegram.rs: SD1 10, SD2 68 with its length twice, SD3 A2, SC E5, ED 16, the check sum over DA to the last
octet, the function codes. Characters of 11 bits with even parity, 33 bit times of idle before a request, the slot time
and the retries as heldout/round2/sheets/profibus_master.md gives them; the standard itself is not public. This judges
the framing and the retries, not PROFIBUS conformance."""
import uarts
from bench import HIGH, LOW, Host, Party, Reference, Scope, Verdict, at

PROGRAM = "profibus_master.asm"
RX, TX, DE = 0, 1, 2


def frame(o):
    o = list(o)
    tail = [sum(o) & 255, 0x16]
    if len(o) == 3:
        return [0x10] + o + tail
    if len(o) == 11:
        return [0xA2] + o + tail
    return [0x68, len(o), len(o), 0x68] + o + tail


def valid(f):
    """The octets of a response, "SC", or None. `f`: [(octet, parity right, stop bit)]."""
    b = [x for x, _, _ in f]
    if not all(p and s for _, p, s in f) or not b:
        return None
    if b == [0xE5]:
        return "SC"
    o = b[1:-2] if b[0] in (0x10, 0xA2) else b[4:-2]
    return o if len(b) > 5 and b == frame(o) else None


class Station(Party):
    """`plan`: for each request (what, delay in bits, octets): "say" a frame of the octets, "raw" send them as they are,
    "parity" the frame with one parity bit wrong, "silent"."""

    def __init__(self, ns, rx, tx, plan, bit):
        super().__init__(ns)
        self.rx, self.tx, self.plan, self.bit = rx, tx, plan, bit
        self.used = 0

    def script(self):
        self.pull(self.rx, HIGH)
        while True:
            yield from self.until(self.tx, 0)
            while True:                  # until the line has rested for 12 bits
                yield from self.until(self.tx, 1)
                up = self.t
                if not (yield from self.until(self.tx, 0, 12 * self.bit)):
                    break
            if self.used >= len(self.plan):
                return
            what, delay, o = self.plan[self.used]
            self.used += 1
            if what == "silent":
                continue
            yield from uarts.sleep(self, max(self.t + 1, up + delay * self.bit * 1000 / self.ns))
            for i, b in enumerate(frame(o) if what != "raw" else o):
                yield from uarts.send(self, self.rx, b, self.bit, parity=1 if what == "parity" and i == 2 else 0)


def judge(scope, host, st, khz, pins, bit, slot, retries, reqs, want):
    """`want`: for each request (transmissions, None or the octets or "SC" or "none expected")."""
    v = Verdict()
    rx, tx, de = pins
    us = khz / 1000
    b = bit * us                         # ticks in a bit
    chars = uarts.read(scope.levels[tx], b, parity=0)
    v.count("characters", len(chars))
    if not chars:
        v.lacks("nothing was sent")
        return v
    sent = []
    for c in chars:
        if sent and c[0] - sent[-1][-1][0] < 15 * b:
            gap = (c[0] - sent[-1][-1][0]) / b
            if abs(gap - 11) > 0.3:
                v.broke("gap", c[0], f"{gap:.2f} bits from one start bit to the next")
            sent[-1].append(c)
        else:
            sent.append([c])
    v.count("telegrams", len(sent))
    lows = [t for t, x in scope.levels[rx] + scope.levels[tx] if x and t > 0]
    plan = [r for r, (n, _) in zip(reqs, want) for _ in range(n)]
    last = scope.t - 14 * b
    for i, (s, r) in enumerate(zip(sent, plan)):
        got = [c[1] for c in s]
        if got != frame(r):
            if i == len(sent) - 1 and s[-1][0] > last:
                v.lacks("the last telegram is cut off")
                break
            v.broke("telegram", s[0][0], f"{bytes(got).hex(' ')} for {bytes(frame(r)).hex(' ')}")
            continue
        if not all(c[2] and c[3] for c in s):
            v.broke("character", s[0][0], "a parity or stop bit is wrong")
        a, z = s[0][0], s[-1][0] + 11 * b
        for t in (a - 1, a + (z - a) // 2, z - 2):
            if at(scope.levels[de], round(t)) != 1:
                v.broke("driver", round(t), "off during a telegram")
                break
        if z + 11 * b < scope.t and at(scope.levels[de], round(z + 11 * b)):
            v.broke("driver", round(z), "still on 11 bits after the telegram")
        before = [t for t in lows if t < a]
        if before and (a - max(before)) / b < 32.8:
            v.broke("idle time", a, f"{(a - max(before)) / b:.1f} bits before a request")
    if len(sent) > len(plan):
        v.broke("retries", sent[len(plan)][0][0], f"{len(sent)} telegrams, {len(plan)} are due")
    elif len(sent) < len(plan):
        v.lacks(f"{len(sent)} of {len(plan)} telegrams")
    words = list(host.words)
    for i, (n, o) in enumerate(want):
        if not words:
            v.lacks(f"{i} of {len(want)} answers")
            break
        w = words.pop(0)
        k = len(o) if isinstance(o, list) else 0
        right = k | (o == "SC") << 8 | (o is None) << 9 | (o == "none expected") << 10
        if w & 0xFFF != right or w >> 16:
            v.broke("status", scope.t, f"request {i}: {w:05X} for {right | n << 12:05X}")
        if w >> 12 & 15 != n:            # the field has four bits
            v.broke("status", scope.t, f"request {i}: {w >> 12 & 15} transmissions told, there were {n}")
        got = b"".join(x.to_bytes(4, "big") for x in words[:-(-(w & 255) // 4)])[:w & 255]
        words = words[-(-(w & 255) // 4):]
        if k and got != bytes(o):
            v.broke("response", scope.t, f"{got.hex(' ')} for {bytes(o).hex(' ')}")
        v.count("answers")
    if words:
        v.broke("status", scope.t, "words too many")
    if host.done and (scope.bus >> de & 1 or not scope.bus >> tx & 1):
        v.broke("rest", scope.t, "the driver is on or TX low")
    return v


DIAG = [0x83, 0x82, 0x6D, 0x3C, 0x3E]
DREP = [0x82, 0x83, 0x08, 0x3E, 0x3C, 0x02, 0x05, 0x00, 0xFF, 0x12, 0x34]          # 11 octets: SD3
DX = [0x03, 0x02, 0x7D, 0x55, 0xAA, 0x00]
DXR = [0x02, 0x03, 0x08, 0x16, 0x68, 0xE5, 0x10]
PLAIN = [0x03, 0x02, 0x49]
GLOBAL = [0xFF, 0x82, 0x46, 0x3A, 0x3E, 0x00, 0x00]
BAD = frame(DXR)[:-2] + [frame(DXR)[-2] ^ 1, 0x16]
LAST = ([PLAIN], [("say", 20, [0x02, 0x03, 0x00])], [(1, [0x02, 0x03, 0x00])])
CASES = {   # source, requests, what the station does, (transmissions, response)
    "one of each telegram": ("clause", [PLAIN, DIAG, DX, [3, 2, 0x5D] + list(range(8))],
                             [("raw", 15, [0xE5]), ("say", 15, DREP), ("say", 60, DXR), ("say", 11, [2, 3, 0])],
                             [(1, "SC"), (1, DREP), (1, DXR), (1, [2, 3, 0])]),
    "a request nobody answers": ("clause", [GLOBAL, DX], [("silent", 0, []), ("say", 15, DXR)],
                                 [(1, "none expected"), (1, DXR)]),
    "answers that are spoilt": ("clause", [DX, DX, DX, DX], [
        ("raw", 15, BAD), ("say", 15, DXR), ("parity", 15, DXR), ("say", 15, DXR), ("raw", 15, frame(DXR)[:-3]),
        ("say", 15, DXR), ("raw", 15, [0x68, 7, 6, 0x68] + frame(DXR)[4:]), ("say", 15, DXR)], [(2, DXR)] * 4),
    "silence": ("clause", [DX], [("silent", 0, [])] * 2, [(2, None)]),
    "the last moment of the slot time": ("clause", [DX], [("say", 195, DXR)], [(1, DXR)]),
}
BUILDS = [{"CLK_KHZ": 25000, "BAUD": 500000}, {"CLK_KHZ": 4000, "BAUD": 9600},
          {"CLK_KHZ": 33333, "BAUD": 93750, "CTX": 3, "PIN_RX": 5, "PIN_TX": 6, "PIN_DE": 7}]
_MANY = "as many retries as asked"
EXTRA = [(_MANY, {"CLK_KHZ": 25000, "BAUD": 500000, "MAX_RETRY": 14}),
         (_MANY, {"CLK_KHZ": 25000, "BAUD": 500000, "MAX_RETRY": 15})]


def setup(name, khz, baud, pins=(RX, TX, DE), ctx=0, retries=1):
    if name == _MANY:
        reqs, plan, want = [PLAIN], [("silent", 0, [])] * (retries + 1), [(retries + 1, None)]
    else:
        _, reqs, plan, want = CASES[name]
    reqs, plan, want = reqs + LAST[0], plan + LAST[1], want + LAST[2]
    bit = 1e6 / baud
    st = Station(1e6 / khz, pins[0], pins[1], plan, bit)

    def script(h):
        for r in reqs:
            for i, x in enumerate(r):
                yield from h.push(x | (i == len(r) - 1) << 8)
            w = yield from h.reply()
            for _ in range(-(-(w & 255) // 4)):
                yield from h.reply()
    host = Host(script, ctx, poll=40)
    scope = Scope(st, host, pullups=0xFF ^ 1 << pins[2])
    n = sum(k * (33 + 11 * (len(r) + 6) + 220) + 170 for r, (k, _) in zip(reqs, want)) + 200
    return (scope, host, st, (lambda: judge(scope, host, st, khz, pins, bit, 200, retries, reqs, want)),
            int(n * bit * khz / 1000))


def chip(name, equ):
    return setup(name, equ["CLK_KHZ"], equ["BAUD"], (equ.get("PIN_RX", RX), equ.get("PIN_TX", TX), equ.get("PIN_DE", DE)),
                 equ.get("CTX", 0), equ.get("MAX_RETRY", 1))


class Master(Reference):
    def __init__(self, ns, bit, fault=None):
        super().__init__(ns)
        self.fault, self.bit, self.rest = fault, bit, 0
        self.drive(TX, HIGH)
        self.drive(DE, LOW)

    def step(self, t, bus):
        if (bus >> RX & 1) == 0 or (self.oe >> TX & 1 and not self.out >> TX & 1):
            self.rest = t
        return super().step(t, bus)

    def pull(self, pin, level):          # uarts.send speaks for a party: here it drives the pin
        self.drive(pin, HIGH if level else LOW)

    def script(self):
        f, b = self.fault, self.bit * 1000 / self.ns
        while True:
            o = []
            while True:
                w = yield from self.take()
                o.append(w & 255)
                if w >> 8:
                    break
            n, got = 0, None
            while n < (2 if f != "never tries again" else 1) and got is None:
                while self.t < self.rest + (34 if f != "does not wait" else 5) * b:
                    yield 0, int(self.rest + 34 * b) + 1 if f != "does not wait" else self.t + 5
                n += 1
                self.drive(DE, HIGH)
                yield 0, self.t + 5
                out = frame(o)
                if f == "check sum wrong":
                    out[-2] ^= 1
                for i, x in enumerate(out):
                    yield from uarts.send(self, TX, x, self.bit, parity=1 if f == "odd parity" else 0)
                    if f == "gaps between characters" and i == 2:
                        yield from self.wait(self.bit)
                if f != "driver left on":
                    self.drive(DE, LOW)
                if o[2] & 15 in (0, 4, 6):
                    got = "none expected"
                    break
                chars, wait = [], 200
                while (yield from self.until(RX, 0, wait * self.bit)):
                    t0, v = self.t, []
                    for k in range(1, 11):
                        yield from uarts.sleep(self, t0 + (k + 0.4) * b)
                        v.append(self.level(RX))
                    chars.append((sum(x << i for i, x in enumerate(v[:8])), sum(v[:9]) % 2 == 0, v[9]))
                    wait = 1.4
                got = valid(chars)
                if f == "takes what comes" and got is None and chars:
                    got = [c[0] for c in chars][4:-2]
            k = len(got) if isinstance(got, list) else 0
            yield from self.tell(k | (got == "SC") << 8 | (got is None) << 9 | (got == "none expected") << 10
                                 | (n if f != "miscounts" else n - 1) << 12)
            r = bytes(got) + bytes(-k % 4) if k else b""
            for i in range(0, len(r), 4):
                yield from self.tell(int.from_bytes(r[i:i + 4], "big"))


A = "one of each telegram"
CONTROLS = [("check sum wrong", A, "telegram"), ("odd parity", A, "character"), ("gaps between characters", A, "gap"),
            ("driver left on", A, "driver"), ("does not wait", A, "idle time"),
            ("miscounts", A, "status"), ("takes what comes", "answers that are spoilt", "status"), ("never tries again", "silence", "status")]


def reference(name, fault=None, cut=1.0):
    scope, host, _, verdict, ticks = setup(name, 10000, 250000)
    host.machine = Master(100, 4, fault)
    host.machine.run(scope, int(ticks * cut))
    return verdict()
