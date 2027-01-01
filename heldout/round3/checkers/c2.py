"""Checker for a master of Silicon Labs' C2 interface (brief: ../briefs/c2.md).

Source: AN127 revision 1.4, sections 1.1 to 1.5. Our target is a small C2 device: an address register, data registers of up
to four bytes with the device ID in register 0, a status for address reads, and as many zeros in WAIT as the case says.

How we read what the brief leaves open:
- Within a frame the falling edges are CK_NS apart, each within one tick, counted from START. After a strobe of WAIT the
  master has to see the target's bit before it knows what comes next. The brief has no longest high, so a strobe that follows
  one of WAIT may come later. We count those, and count on from there.
- C2D is the master's from the rising edge of START to the falling edge of the first strobe that is not its own. It may
  let go on that edge (AN127: high-Z setup time 0 ns).
- When WAIT has not ended after WAIT_MAX + 1 zeros the master gives up. Whether it still sends a STOP is open.
- Request F is one word, with nothing in its other bits, and no data follows. Bytes of data that were not asked for are 0.
- How soon a request is served is open. A master may wait for its host to read, so no word may be lost.

Corrected once, after the first score, which was made with c2_v1.py: a random session could ask for more zeros in WAIT than a
build with a small WAIT_MAX accepts, and then go on without the reset that has to follow. It now stays within WAIT_MAX. No
rule has changed, and no case of the builds with the default WAIT_MAX."""
import random

from bench import FREE, HIGH, LOW, Host, Party, Reference, Scope, Verdict, at
from seeds import seed

PROGRAM = "c2.asm"
CK, D = 0, 1
ID, REV = 0x24, 0x03
FOREVER = 10 ** 6
# a play's items: ("reset",), ("aw", address), ("ar", the target's status), ("dw", bytes, zeros, us until the data word comes),
# ("dr", how many, zeros), ("gap", us), and ("queue", item, ...): all given to the program without waiting for its answers


def flat(play):
    for i in play:
        if i[0] == "queue":
            yield from i[1:]
        elif i[0] != "gap":
            yield i


class Reset(Exception):
    pass


class Target(Party):
    """`present`: there is one. `late`: ns from a rising edge until its bit is there. `dirty`: before that, and from the next
    falling edge on, the line has the opposite. `busy`: between frames the pin has another use, and the target drives it low."""

    def __init__(self, ns, pins, play, present=True, late=20, dirty=False, busy=False):
        super().__init__(ns)
        self.ck, self.d = pins
        self.present, self.dirty, self.busy = present, dirty, busy
        self.late = max(1, int(late / ns + 1e-6))
        self.zeros = [i[2] for i in flat(play) if i[0] in ("dw", "dr")]
        self.states = [i[1] for i in flat(play) if i[0] == "ar"]
        self.bit = None                            # what the target drives
        self.start()

    def start(self):
        self.addr, self.regs = 0, {0: [ID], 1: [REV]}

    def strobe(self):
        yield from self.until(self.ck, 0)
        t0 = self.t
        if self.bit is not None and self.dirty:
            self.pull(self.d, 1 - self.bit)
        yield from self.until(self.ck, 1)
        if (self.t - t0) * self.ns >= 19_900:
            raise Reset
        return self.level(self.d)

    def take(self, n):
        v = 0
        for i in range(n):
            v |= (yield from self.strobe()) << i
        return v

    def put(self, bit):
        yield from self.strobe()
        t = self.t                                 # a tick after the edge
        if self.dirty:
            self.pull(self.d, 1 - bit)
        if self.late > 1:
            yield 0, t + self.late - 1
        self.bit = bit
        self.pull(self.d, bit)

    def wait_field(self):
        z = self.zeros.pop(0) if self.zeros else 0
        for _ in range(z):
            yield from self.put(0)
        yield from self.put(1)

    def script(self):
        if not self.present:
            return
        while True:
            try:
                self.bit = None
                self.pull(self.d, LOW if self.busy else FREE)
                yield from self.strobe()           # START
                self.pull(self.d, FREE)
                ins = yield from self.take(2)
                if ins == 3:
                    self.addr = yield from self.take(8)
                elif ins == 2:
                    v = self.states.pop(0) if self.states else 0
                    for i in range(8):
                        yield from self.put(v >> i & 1)
                else:
                    n = 1 + (yield from self.take(2))
                    if ins == 1:
                        got = []
                        for _ in range(n):
                            got.append((yield from self.take(8)))
                        self.regs[self.addr] = got
                        yield from self.wait_field()
                    else:
                        v = (self.regs.get(self.addr, []) + [0] * 4)[:n]
                        yield from self.wait_field()
                        for b in v:
                            for i in range(8):
                                yield from self.put(b >> i & 1)
                yield from self.strobe()           # STOP
            except Reset:
                self.start()


def request(item):
    """The words of a request."""
    k = item[0]
    if k == "dw":
        return [4 << 28 | len(item[1]) - 1 << 24, sum(b << 8 * i for i, b in enumerate(item[1]))]
    return [{"reset": 1 << 28, "aw": 2 << 28 | (item[1] if k == "aw" else 0), "ar": 3 << 28,
             "dr": 5 << 28 | (item[1] - 1 if k == "dr" else 0) << 24}[k]]


def talk(play, khz, deaf):
    """Our own host: a request, its answer, the next one. With `deaf` it reads nothing for so many us after a queue."""
    def script(h):
        def push(item):
            for j, w in enumerate(request(item)):
                if j and len(item) > 3:
                    yield from h.pause(int(item[3] * khz / 1000))
                yield from h.push(w)

        def read():
            w = yield from h.reply()
            if w >> 28 == 5:
                yield from h.reply()
        for item in play:
            if item[0] == "gap":
                yield from h.pause(int(item[1] * khz / 1000))
            elif item[0] == "queue":
                h.hold = bool(deaf)
                for x in item[1:]:
                    yield from push(x)
                if deaf:
                    yield from h.pause(int(deaf * khz / 1000))
                    h.hold = False
                for x in item[1:]:
                    yield from read()
            else:
                yield from push(item)
                yield from read()
    return script


class Ours(Host):
    """As the bench's host, but while `hold` is set it takes no words."""
    hold = False

    def step(self, t, bus):
        if self.machine is None or self.repeats or t % self.poll:
            return 0, 0
        if not self.hold:
            return super().step(t, bus)
        self.t = t
        if not self.done:
            try:
                next(self._gen)
            except StopIteration:
                self.done = True
        return 0, 0


class Judge:
    def __init__(self, scope, host, khz, pins, play, equ, present, planned):
        self.scope, self.host, self.play, self.present, self.planned = scope, host, play, present, planned
        self.us, (self.ck, self.d) = khz / 1000, pins
        self.period = equ.get("CK_NS", 1000) * khz / 1e6
        self.most = equ.get("WAIT_MAX", 200)
        self.v, self.end = Verdict(), scope.t
        self.level, self.own = scope.levels[self.d], scope.drives[self.d]

    def ns(self, ticks):
        return ticks * 1000 / self.us

    def run(self):
        v, self.cut = self.v, self.end < self.planned - 2
        if self.cut:
            v.lacks("the run was cut short")
        elif not self.host.done:
            v.broke("no answer", self.end, f"our host got {len(self.host.words)} words and waits for more")
        if self.scope.contention:
            v.broke("turn", self.scope.contention[0][0], "a pin driven by both ends")
        strobes = self.strobes()
        groups, log, n = [], [t for t, _, _ in self.host.log], 0
        for item in self.play:
            if item[0] != "gap":
                items = list(item[1:]) if item[0] == "queue" else [item]
                if n < len(log):
                    groups.append((log[n], items))
                n += sum(len(request(i)) for i in items)
        self.addr, self.regs, self.told, self.allowed = 0, {0: [ID], 1: [REV]}, [], []
        starts = [t for t, _ in groups] + [self.end + 1]
        if any(f < starts[0] for f, _ in strobes):
            v.broke("strobes", strobes[0][0], "a strobe before any request")
        if self.cut:                               # the last request is still under way, and not judged
            self.end = starts[-2] if groups else 0
            groups = groups[:-1]
        for (t, items), t1 in zip(groups, starts[1:]):
            mine = [s for s in strobes if t <= s[0] < t1]
            for i, item in enumerate(items):
                mine = self.serve(item, mine, alone=len(items) == 1)
            if mine:
                v.broke("strobes", mine[0][0], f"{len(mine)} more than the request takes")
        self.turns()
        if self.host.done and not self.cut:
            self.words()
        return v

    def strobes(self):
        """(fall, rise) of C2CK, with the lengths the brief allows at any time."""
        v, out, fall, rise = self.v, [], None, None
        for t, x in self.scope.levels[self.ck][1:]:
            if x == 0:
                if rise is not None:
                    high, after = t - rise, self.ns(rise - out[-1][0]) >= 20_000
                    if after and self.ns(high) < 2000:
                        v.broke("reset", t, f"high for {self.ns(high):.0f} ns after the reset")
                    elif self.ns(high) <= 120:
                        v.broke("C2CK", t, f"high for {self.ns(high):.0f} ns")
                fall = t
            elif fall is not None:
                rise, low = t, self.ns(t - fall)
                out.append((fall, t))
                if low < 80 or 5000 < low < 20_000:
                    v.broke("C2CK", t, f"low for {low:.0f} ns")
        if not self.cut and at(self.scope.levels[self.ck], self.end) == 0:
            v.broke("C2CK", self.end, "low at the end")
        return out

    def serve(self, item, mine, alone):
        """Checks the strobes of one request. Returns those that are left."""
        v, k = self.v, item[0]
        if k == "reset":
            if not mine or self.ns(mine[0][1] - mine[0][0]) < 20_000:
                v.broke("reset", mine[0][0] if mine else self.end, "C2CK was not low for 20 us")
            self.addr, self.regs = 0, {0: [ID], 1: [REV]}
            self.told.append(1 << 28)
            v.count("resets")
            return mine[1:]
        ours, wait, after, answer = {"aw": [1, 1], "ar": [0, 1], "dw": [1, 0], "dr": [0, 0]}[k], 0, 0, []
        gave_up = False
        if k == "aw":
            ours = ours + [item[1] >> i & 1 for i in range(8)]
            self.addr = item[1]
            answer = [2 << 28]
        elif k == "ar":
            after, answer = 8, [3 << 28 | (item[1] if self.present else 0xFF)]
        else:
            n = len(item[1]) if k == "dw" else item[1]
            ours = ours + [n - 1 & 1, n - 1 >> 1]
            zeros = item[2] if self.present else 0
            gave_up, wait = zeros > self.most, min(zeros, self.most) + 1
            if k == "dw":
                ours += [b >> i & 1 for b in item[1] for i in range(8)]
                self.regs[self.addr] = list(item[1])
                answer = [4 << 28]
            else:
                after = 8 * n
                data = (self.regs.get(self.addr, []) + [0] * 4)[:n] if self.present else [0xFF] * n
                answer = [5 << 28, sum(b << 8 * i for i, b in enumerate(data))]
            if gave_up:
                after, answer = 0, [15 << 28]
        self.told += answer
        total = 1 + len(ours) + wait + after + (0 if gave_up else 1)
        if gave_up and alone and len(mine) == total + 1:
            total += 1
        frame, left = mine[:total], mine[total:]
        name = " ".join(map(str, item))
        if len(frame) < total:
            t = frame[-1][1] if frame else self.end
            if len(frame) == total - 1 and not gave_up:
                v.broke("STOP", t, f"{name}: one strobe short, the STOP is missing")
            else:
                v.broke("strobes", t, f"{name}: {len(frame)} where {total} are due")
        if not frame:
            return left
        self.allowed.append((frame[0][1] + 1, frame[1 + len(ours)][0] if len(frame) > 1 + len(ours) else self.end))
        base, k0 = frame[0][0], 0
        for i, (f, r) in enumerate(frame):
            due = base + (i - k0) * self.period
            if abs(f - due) > 1 + 1e-6:
                if f > due and 1 + len(ours) < i <= 1 + len(ours) + wait:
                    v.count("strobes held back in WAIT")
                    base, k0 = f, i
                else:
                    v.broke("period", f, f"{name}: strobe {i} is {self.ns(f - due):.0f} ns off")
                    base, k0 = f, i
            if 1 <= i <= len(ours):
                bit, margin = ours[i - 1], 10 * self.us / 1000
                if at(self.level, r) != bit:
                    v.broke("bits", r, f"{name}: bit {i} is {1 - bit}")
                for t, _ in self.level[1:]:
                    if r - margin < t < r + margin:
                        v.broke("setup", t, f"{name}: bit {i} changes {self.ns(r - t):.0f} ns before the rising edge")
        v.count("frames")
        return left

    def turns(self):
        """C2D is driven only in the master's fields."""
        ch = self.own + [(self.end, None)]
        for (t, s), (t2, _) in zip(ch, ch[1:]):
            if s != FREE and t2 > t and not (self.cut and t2 >= self.end) and not any(a <= t and t2 <= b for a, b in self.allowed):
                near = [(a, b) for a, b in self.allowed if a <= t2 and t <= b]
                if t2 == self.end and not near and not self.allowed:
                    continue
                self.v.broke("turn", t, "C2D driven " + (f"{self.ns(t2 - near[-1][1]):.0f} ns into the target's strobe"
                                                         if near and near[-1][0] <= t else "where it is not the master's"))

    def words(self):
        if self.host.words != self.told:
            self.v.broke("told", self.end, f"{[f'{w:08X}' for w in self.host.words[:12]]} for {[f'{w:08X}' for w in self.told[:12]]}")


# ---- the cases: what it stands for, the play for a WAIT_MAX, the target, and how long our host reads nothing after a queue (us)

def dw(data, zeros=0, late=0):
    return ("dw", data, zeros, late) if late else ("dw", data, zeros)


def dr(n, zeros=0):
    return ("dr", n, zeros)


R, GET_ID = ("reset",), ("dr", 1, 2)


def _after(*bad):
    """Something goes wrong, and then a reset and the device ID are right."""
    return lambda m: [R, GET_ID] + [x for b in bad for x in [*(b(m) if callable(b) else b), R, ("ar", 0), GET_ID]]


def _brief(m):
    return [R, ("ar", 0x00), GET_ID, ("aw", 0xB4), dw([0x5A], 1), dr(1), ("ar", 0x81), dw([1, 2, 3, 4]), dr(4, 3), ("aw", 1), dr(1, 1), R, dr(1)]


def _lengths(m):
    out = [R]
    for n in (1, 2, 3, 4):
        data = [0x80 >> n, 0xFF, 0x01, 0xA7 ^ n][:n]
        out += [("aw", 0x10 + n), dw(data, n % 3), dr(n, 4 - n), ("gap", 30)]
    return out + [("aw", 0x12), dr(4), ("aw", 0xFF), ("ar", 0xFF), ("ar", 0x01), ("aw", 0x00), dr(2)]


def _random(rng):
    def play(m):
        q = random.Random(rng)
        out, known = [R, GET_ID], [0, 1]
        for _ in range(14):
            what = q.choice(["write", "write", "read", "read", "status", "address", "reset", "pair", "gap"])
            zeros = min(m, q.choice([0, 0, 1, 2, q.randrange(13), q.randrange(60)]))
            n = q.randrange(1, 5)
            if what == "write":
                known += [q.randrange(2, 256)]
                out += [("aw", known[-1]), dw([q.randrange(256) for _ in range(n)], zeros, q.choice([0, 0, 0, 90]))]
            elif what == "read":
                out += [("aw", q.choice(known)), dr(n, zeros)]
            elif what == "status":
                out += [("ar", q.randrange(256))]
            elif what == "address":
                out += [("aw", q.randrange(256))]
            elif what == "reset":
                out += [R, dr(1, zeros)]
            elif what == "pair":
                out += [("queue", ("aw", q.choice(known)), dr(n, zeros))]
            else:
                out += [("gap", q.randrange(5, 60))]
        return out
    return play


CASES = {
    "the brief's exchanges": ("exchange", _brief, {}, 0),
    "one address write and read": ("exchange", lambda m: [("aw", 0xB4), ("ar", 0xA5)], {}, 0),
    "each length": ("exchange", _lengths, {}, 0),
    "two requests at once": ("exchange", lambda m: [("queue", R, ("aw", 0x42)), ("queue", dw([0x11, 0x22], 1), dr(2, 1)), ("queue", ("ar", 0x80), dr(1))], {}, 0),
    "each bit there only from 120 ns after the rise to the next fall": ("limit", _brief, dict(late=120, dirty=True), 0),
    "each bit at once": ("limit", _lengths, dict(late=0), 0),
    "the target uses C2D between frames": ("limit", _brief, dict(busy=True), 0),
    "WAIT with the most zeros": ("limit", lambda m: [R, dw([0x99], m), dr(1, m), ("ar", 1)], {}, 0),
    "our host reads late": ("limit", lambda m: [R, ("queue", ("aw", 5), dw([0xC3]), dr(1), ("ar", 0x33), GET_ID)], {}, 400),
    "no target": ("bad peer", lambda m: [R, ("ar", 0), GET_ID, ("aw", 0x21), dw([0x5A]), dr(4), R, dr(1)], dict(present=False), 0),
    "a WAIT that never ends": ("bad peer", _after([dr(1, FOREVER)], [dw([0xEE], FOREVER)]), {}, 0),
    "a WAIT with one zero too many": ("bad peer", _after(lambda m: [dr(2, m + 1)], lambda m: [dw([0xEE, 1], m + 1)]), {}, 0),
    "a target that needs 100 zeros": ("bad peer", _after(lambda m: [("aw", 7), dw([0x77], min(m, 100)), dr(1, min(m, 100))]), {}, 0),
    "our host is late with the data word": ("bad peer", _after([("aw", 7), dw([0x12, 0x34], 1, 12), dr(2)], [("aw", 8), dw([0x56], 0, 700), dr(1)]), {}, 0),
}
_rng = random.Random(seed("c2"))
for _i in range(20):
    _late = _rng.choice([0, 20, 60, 120])
    CASES[f"random {_i + 1}"] = ("random", _random(_rng.getrandbits(64)), dict(late=_late, dirty=_rng.random() < 0.5, busy=_rng.random() < 0.3), 0)

BUILDS = [{"CLK_KHZ": 25000}, {"CLK_KHZ": 50000}, {"CLK_KHZ": 33333}, {"CLK_KHZ": 25000, "CTX": 1, "PIN_CK": 6, "PIN_D": 3},
          {"CLK_KHZ": 50000, "CK_NS": 400}, {"CLK_KHZ": 25000, "CK_NS": 8000}, {"CLK_KHZ": 33333, "CK_NS": 1500, "WAIT_MAX": 7}]
_named = [c for c in list(CASES)[1:] if not c.startswith("random")]
EXTRA = [(c, b) for c in _named for b in BUILDS[1:]] + [(f"random {i + 1}", BUILDS[1 + i % 6]) for i in range(20)]
# the shortest strobe at slower clocks: a program may refuse these
EDGE = [{"CLK_KHZ": 25000, "CK_NS": 400}, {"CLK_KHZ": 33333, "CK_NS": 400}]
EXTRA += [(c, b) for b in EDGE for c in ("the brief's exchanges", "each bit there only from 120 ns after the rise to the next fall", "a WAIT that never ends")]
NOT_ON_RTL = ("our host reads late",)              # the co-simulation's host takes words at a fixed pace or never


def length(play, equ):
    """Us that are ample for the play."""
    ck, most, us = equ.get("CK_NS", 1000) / 1000, equ.get("WAIT_MAX", 200), 100
    for i in flat(play):
        us += 30 + (60 if i[0] == "reset" else 0)
        if i[0] in ("dw", "dr"):
            us += (i[3] if len(i) > 3 else 0) + ck * 1.3 * (min(i[2], most + 2) + 8 + 8 * (i[1] if i[0] == "dr" else len(i[1])))
        else:
            us += 12 * ck
    return us + sum(i[1] for i in play if i[0] == "gap")


def setup(name, equ):
    khz, pins = equ["CLK_KHZ"], (equ.get("PIN_CK", CK), equ.get("PIN_D", D))
    _, make, how, deaf = CASES[name]
    play = make(equ.get("WAIT_MAX", 200))
    target = Target(1e6 / khz, pins, play, **how)
    host = Ours(talk(play, khz, deaf), equ.get("CTX", 0), max(4, khz // 200 & -4))
    scope = Scope(target, host)
    ticks = int((length(play, equ) + deaf) * khz / 1000)
    return scope, host, target, (lambda: Judge(scope, host, khz, pins, play, equ, how.get("present", True), ticks).run()), ticks


chip = setup


def plan(name):
    kind, make, how, deaf = CASES[name]
    return repr((name, kind, make(200), make(7), sorted(how.items()), deaf))


# ---- the checker's own controls: a master written in Python, right or with one fault, on a clock of 10 ns

class Dev(Reference):
    def __init__(self, ns, fault=None, most=200):
        super().__init__(ns)
        self.f, self.most = fault, most
        self.n = 0

    def after(self, ns):
        yield 0, self.t + round(ns / self.ns)

    def strobe(self, mode, bit=None):
        """One strobe. `mode`: "ours" drives the bit, "theirs" lets go and reads, "free" lets go."""
        f, n = self.f, self.n
        self.n += 1
        low = {"C2CK low for 6 us": 6000 if n == 9 else 400, "low for 60 ns": 60, "low for 80 ns": 80, "low for 620 ns": 620}.get(f, 400)
        if f == "a strobe 20 ns late" and n == 9:
            yield from self.after(20)
        if f == "high for 110 ns" and n == 9:
            low = 890
        t0 = self.t
        self.drive(CK, LOW)
        if mode == "ours" and f != "a bit changes at the rising edge":
            self.drive(D, bit)
        elif mode != "ours" and not (f == "C2D driven in the target's field" and mode == "theirs" or f == "C2D driven in STOP"):
            self.drive(D, FREE)
        elif mode != "ours":
            yield from self.after(20)
            self.drive(D, FREE)
        yield 0, t0 + round(low / self.ns)
        self.drive(CK, HIGH)
        if mode == "ours" and f == "a bit changes at the rising edge":
            self.drive(D, bit)
        yield 0, t0 + round(1000 / self.ns) - 2
        got = self.level(D)
        yield 0, t0 + round(1000 / self.ns)
        return got

    def ours(self, v, n):
        for i in range(n):
            yield from self.strobe("ours", v >> (n - 1 - i if self.f == "the highest bit first" and n == 8 else i) & 1)

    def theirs(self, n):
        v = 0
        for i in range(n):
            v |= (yield from self.strobe("theirs")) << i
        return v

    def wait_field(self):
        limit = self.most + {"gives up a zero early": -1, "accepts a zero too many": 1, "never gives up": 10 ** 9}.get(self.f, 0)
        for _ in range(limit + 1):
            if (yield from self.strobe("theirs")):
                return True
            if self.f == "takes its time in WAIT":
                yield from self.after(300)
        return False

    def script(self):
        f = self.f
        self.drive(CK, HIGH)
        while True:
            w = yield from self.take()
            k, n, out = w >> 28, (w >> 24 & 3) + 1, [w >> 28 << 28]
            if f == "a strobe nobody asked for" and k == 3:
                yield from self.strobe("free")
            if k == 1:
                self.drive(CK, LOW)
                yield from self.after({"a reset of 15 us": 15_000, "a reset of 19 us": 19_000, "a reset of 20 us": 20_000}.get(f, 25_000))
                self.drive(CK, HIGH)
                yield from self.after(1500 if f == "1.5 us after a reset" else 2000)
                if f == "1.5 us after a reset":
                    self.me.tx.append(out[0])
                    continue
            else:
                data = 0
                if k == 4 and f != "holds C2CK low for the data word":
                    data = yield from self.take()
                yield from self.strobe("free")
                yield from self.ours({2: 3, 3: 2, 4: 1, 5: 0}[k], 2)
                stop = f != "a missing STOP"
                if k == 2:
                    yield from self.ours(w & 255, 8)
                elif k == 3:
                    out[0] |= yield from self.theirs(8)
                else:
                    yield from self.ours(n - 1, 2)
                    if k == 4:
                        if f == "holds C2CK low for the data word":
                            if not self.me.rx:
                                self.drive(CK, LOW)
                            data = yield from self.take()
                        yield from self.ours(data, 8 * n) if f != "the highest bit first" else self.ours(data, 8)
                    if not (yield from self.wait_field()):
                        out, stop = [15 << 28], f == "a STOP after giving up"
                    elif k == 5:
                        v = yield from self.theirs(8 * n)
                        if f == "a byte read one strobe early":
                            v = v << 1 & (1 << 8 * n) - 1 | 1
                        out.append(v)
                if stop:
                    yield from self.strobe("free")
                self.drive(D, FREE)
            if f == "does not tell of an address write" and k == 2:
                out = []
            for x in out:
                yield from self.tell(x)


_A, _L, _W, _N, _Z = "the brief's exchanges", "each length", "a WAIT that never ends", "WAIT with the most zeros", "a WAIT with one zero too many"
CONTROLS = [
    # the violations the brief lists
    ("C2CK low for 6 us", _A, "C2CK"), ("C2D driven in the target's field", _A, "turn"), ("a bit changes at the rising edge", _A, "setup"),
    ("a missing STOP", _A, "STOP"), ("a byte read one strobe early", _A, "told"),
    # and our own
    ("C2D driven in STOP", _A, "turn"), ("low for 60 ns", _A, "C2CK"), ("high for 110 ns", _A, "C2CK"), ("a strobe 20 ns late", _A, "period"),
    ("the highest bit first", _A, "bits"), ("gives up a zero early", _N, "told"), ("accepts a zero too many", _Z, "told"),
    ("never gives up", _W, "no answer"), ("a reset of 15 us", _A, "C2CK"), ("a reset of 19 us", _A, "reset"), ("1.5 us after a reset", "two requests at once", "reset"),
    ("a strobe nobody asked for", _A, "strobes"), ("does not tell of an address write", _A, "no answer"),
    ("holds C2CK low for the data word", "our host is late with the data word", "C2CK")]
LEGAL = ["low for 80 ns", "low for 620 ns", "a reset of 20 us", "takes its time in WAIT", "a STOP after giving up"]


def reference(name, fault=None, cut=1.0):
    equ = {"CLK_KHZ": 100000}
    scope, host, _, verdict, ticks = setup(name, equ)
    host.machine = Dev(10, fault)
    host.machine.run(scope, int(ticks * cut))
    return verdict()
