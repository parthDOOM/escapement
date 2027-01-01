"""Checker for a program that plays ZX Spectrum tape blocks (brief: ../briefs/zxtape.md).

Source: the 16K / 48K ZX Spectrum Reference of the World of Spectrum FAQ, "Tape Data Structure": 8,063 or 3,223 pilot pulses of
2,168 T, sync pulses of 667 and 735 T, two pulses of 855 or 1,710 T for each bit, the highest first, and a parity byte.

How we read what the brief leaves open:
- A block of n pulses has n + 1 changes of level: one begins the first pulse, and "one more" ends the last.
- SPEED divides the rest after a block too. The rest is at least 1 ms / SPEED from the last change to the next.
- Our host is late with a byte when the byte before it ends. If its word came before the last bit of that byte began, the
  byte has to be played. If it came after the end, the block is cut. In between either is right.
- A cut block ends with the change that ends its last pulse: without it that pulse would be stretched. In its word [7:0] may
  be anything.
- A byte without the mark of a first one is dropped without a word. No word to our host may be lost: the program can wait
  for it between blocks.
- The level a block begins at is open. In the first 200 ticks the program may set its output."""
import random

from bench import FREE, HIGH, LOW, Host, Party, Reference, Scope, Verdict, at
from seeds import seed

PROGRAM = "zxtape.asm"
EAR = 0
PILOT, SYNC1, SYNC2, ZERO, ONE = 2168, 667, 735, 855, 1710


def pilot(first, equ):
    return equ.get("PILOT", 0) or (8063 if first < 128 else 3223)


def parity(data):
    x = 0
    for b in data:
        x ^= b
    return x


def pulses(data, n):
    """The lengths of a block's pulses in T, the parity byte included."""
    bits = [b >> i & 1 for b in [*data, parity(data)] for i in range(7, -1, -1)]
    return [PILOT] * n + [SYNC1, SYNC2] + [ONE if b else ZERO for b in bits for _ in (0, 1)]


class Ear(Party):
    """Listens: the tick of every change of level."""

    def __init__(self, ns, pin):
        super().__init__(ns)
        self.pin, self.seen = pin, []

    def script(self):
        while True:
            yield from self.until(self.pin, 1 - self.level(self.pin))
            self.seen.append(self.t - 1)


# ---- a play: ("gap", us), ("words", words as they are), and ("b", bytes, {byte: (changes, us)}), a block. Our host's word for
# that byte comes so many changes of level before the byte before it has ended, and us later. (0, us): too late

def words(data):
    return [b | (i == 0) << 8 | (i == len(data) - 1) << 9 for i, b in enumerate(data)]


def talk(play, khz, equ, ear):
    def script(h):
        for what, x, *o in play:
            if what == "gap":
                yield from h.pause(int(x * khz / 1000))
            elif what == "words":
                for w in x:
                    yield from h.push(w)
            else:
                for i, w in enumerate(words(x)):
                    if i == 1 and o[0]:                        # the block has begun when its first word was taken and the line moves
                        while len(ear.seen) <= before:
                            yield
                    if i in o[0]:
                        early, us = o[0][i]
                        while len(ear.seen) < before + pilot(x[0], equ) + 3 + 16 * i - early:
                            yield
                        yield from h.pause(int(us * khz / 1000))
                    if i == 0 and o[0]:                        # alone on the tape, so that its changes can be counted
                        while len(h.words) < h.blocks:
                            yield
                        before = len(ear.seen)
                    yield from h.push(w)
                h.blocks += 1
    return script


class Ours(Host):
    """As the bench's host, but it takes no words from `deaf[0]` to `deaf[1]` us."""
    deaf, blocks = (0, 0), 0

    def step(self, t, bus):
        if self.machine is None or self.repeats or t % self.poll:
            return 0, 0
        if not self.deaf[0] <= t < self.deaf[1]:
            return super().step(t, bus)
        self.t = t
        if self._gen is None:
            self._gen = self._script(self)
        if not self.done:
            try:
                next(self._gen)
            except StopIteration:
                self.done = True
        return 0, 0


class Judge:
    def __init__(self, scope, host, khz, pin, play, equ, planned):
        self.scope, self.host, self.play, self.equ, self.planned = scope, host, play, equ, planned
        self.tick = khz / 3500 / equ.get("SPEED", 1)               # of a T state
        self.rest = khz / equ.get("SPEED", 1)                      # 1 ms
        self.v, self.end, self.own = Verdict(), scope.t, scope.drives[pin]
        self.edges = [t for t, _ in scope.levels[pin][1:] if t > 200]
        self.cut = self.end < planned - 2

    def run(self):
        v, e = self.v, self.edges
        if self.cut:
            v.lacks("the run was cut short")
        elif not self.host.done:
            v.broke("no answer", self.end, "our host could not give all its words")
        if e and any(s == FREE for t, s in self.own if t >= e[0]):
            v.broke("drive", next(t for t, s in self.own if t >= e[0] and s == FREE), "the output let go")
        groups = []                                                 # changes that belong together: no pulse is longer than the pilot's
        for t in e:
            if groups and t - groups[-1][-1] < 1.15 * PILOT * self.tick:
                groups[-1].append(t)
            else:
                groups.append([t])
        if self.cut:
            groups = groups[:-1]
        given = [t for t, _, _ in self.host.log]
        told, n, last = [], 0, None
        for what, x, *o in self.play:
            if what == "words":
                n += len(x)
            if what != "b":
                continue
            g = groups.pop(0) if groups else None
            name = " ".join(f"{b:02X}" for b in x[:4]) + (" .." if len(x) > 4 else "")
            if g is None:
                if not self.cut:
                    v.broke("no answer", self.end, f"no block {name}")
                break
            if last is not None and g[0] - last < self.rest - 1:
                v.broke("rest", g[0], f"{(g[0] - last) / self.rest:.2f} ms after the block before {name}")
            told.append(self.block(name, x, g, given[n:n + len(x)]))
            n += len(x)
            last = g[-1]
        else:
            if groups:
                v.broke("extra", groups[0][0], f"{len(groups[0])} changes of level after the last block")
            if not self.cut:
                self.told(told)
        return v

    def block(self, name, data, g, given):
        """What our host has to be told of it: (parity or None, cut)."""
        v, k = self.v, self.tick
        n = pilot(data[0], self.equ)
        want = pulses(data, n)
        got = [(b - a) / k for a, b in zip(g, g[1:])]
        v.count("blocks")
        m = next((i for i, p in enumerate(got) if p < 1900), len(got))
        if m != n:
            v.broke("pilot", g[m], f"{name}: {m} pilot pulses, where {n} are due")
            return None, None
        if len(got) < n + 2 or abs(got[n] - SYNC1) > 30 or abs(got[n + 1] - SYNC2) > 30:
            v.broke("sync", g[n], f"{name}: sync pulses of {' and '.join(f'{p:.0f}' for p in got[n:n + 2])} T")
            return None, None
        bits, pairs = [], got[n + 2:]
        for i in range(0, len(pairs) - 1, 2):
            a, b = (int(p > (ZERO + ONE) / 2) for p in pairs[i:i + 2])
            if a != b:
                v.broke("bit", g[n + 2 + i], f"{name}: bit {i // 2} has pulses of {pairs[i]:.0f} and {pairs[i + 1]:.0f} T")
                return None, None
            bits.append(a)
        sent, whole = len(pairs) // 16, len(data) + 1
        if len(pairs) % 16 or sent > whole:
            v.broke("bit", g[-1], f"{name}: {len(pairs)} pulses in place of {16 * whole}")
            return None, None
        due = [b >> i & 1 for b in [*data, parity(data)] for i in range(7, -1, -1)]
        for i, (a, b) in enumerate(zip(bits, due)):
            if a != b:
                v.broke("parity" if i >= 8 * len(data) else "data", g[n + 2 + 2 * i], f"{name}: bit {i} is {a}")
                return None, None
        t = 0
        for i, (x, p) in enumerate(zip(g, [0, *want])):
            t += p
            if abs(x - g[0] - t * k) > 1 + 1e-6:
                v.broke("edge", x, f"{name}: change {i} is {x - g[0] - t * k:+.2f} ticks off")
                break
        if sent == whole:
            return parity(data), 0
        v.count("cut off")
        if sent == len(data) or sent == 0:
            v.broke("cut", g[-1], f"{name}: the block ends after {sent} bytes")
        elif sent < len(given) and given[sent] < g[-3]:
            v.broke("cut", g[-1], f"{name}: cut before byte {sent}, whose word had been there for {(g[-1] - given[sent]) / self.rest:.3f} ms")
        return None, 1

    def told(self, told):
        got = self.host.words
        ok = len(got) == len(told) and all(c is None or w >> 8 == c and (p is None or w & 255 == p) for w, (p, c) in zip(got, told))
        if not ok:
            self.v.broke("told", self.end, f"{[f'{w:03X}' for w in got]} for {[(p if p is None else f'{p:02X}', c) for p, c in told]}")


# ---- the cases

HEADER = [0x00, 0x03, *b"ROM       ", 0x02, 0x00, 0x00, 0x00, 0x00, 0x80]                     # the FAQ's example, parity F1


def b(*data, late=None):
    return ("b", list(data), late or {})


G = ("gap", 150)
GOOD, GOOD2 = b(0xFF, 0x12, 0x34), b(0x00, 0x80, 0x01)
CASES = {       # what it stands for, the play, when our own host takes no words (us)
    "the brief's exchanges": ("exchange", [b(0xFF, 0x01), b(0x7F, 0xA5, 0x00)], None),
    "one short block": ("exchange", [b(0xFF, 0x01)], None),
    "the FAQ's header and its data": ("exchange", [b(*HEADER), b(0xFF, 0xF3, 0xAF)], None),
    "blocks of zeros and of ones": ("exchange", [b(0, 0, 0, 0), b(255, 255, 255), b(0x80, 0x7F), b(0x7F, 0x80, 0x55, 0xAA)], None),
    "a byte that is there two bits before it is due": ("limit", [b(0xFF, 0x01, 0x80, 0x33, late={1: (4, 0), 2: (4, 0), 3: (5, 0)}), b(0x12, 0, 0xFF, late={2: (4, 0)})], None),
    "our host reads late": ("limit", [b(0xFF, 1), b(0x00, 2), b(0xF0, 3), b(0x0F, 4), b(0x33, 5)], (0, 1e9)),
    "a byte 1 ms late": ("bad peer", [b(0xFF, 0x11, 0x22, 0x33, late={2: (0, 1000)}), G, GOOD, b(0x01, 0x02, 0x03, 0x04, late={3: (0, 1000)}), GOOD2], None),
    "a byte just too late": ("bad peer", [b(0xFF, 0x11, 0x22, 0x33, late={2: (0, 12)}), GOOD, b(0x55, 0x66, late={1: (0, 12)}), GOOD2,
                                          b(0x80, 0x02, 0x03, 0x04, 0x05, late={1: (0, 30)}), GOOD], None),
    "a block of one byte": ("bad peer", [b(0xA7), GOOD, b(0x00), b(0xFF), GOOD2], None),
    "two blocks back to back": ("bad peer", [GOOD, GOOD2, b(0xFE, 0x01, 0x02, 0x04), GOOD], None),
    "bytes without the mark of a first one": ("bad peer", [("words", [0x055]), G, GOOD, ("words", [0x0AA, 0x2BB]), GOOD2, ("words", [0x200]), G, GOOD], None),
}


def _random(rng):
    r, out = random.Random(rng), []
    for _ in range(5):
        data = [r.choice([0, 255, r.randrange(256)]), *(r.randrange(256) for _ in range(r.choice([0, 1, 2, 3, 5, 8])))]
        late = {}
        if len(data) > 1 and r.random() < 0.5:
            late = {r.randrange(1, len(data)): r.choice([(4, 0), (6, 0), (0, r.choice([12, 60, 400]))])}
        out += [b(*data, late=late)]
        if r.random() < 0.4:
            out += [("words", [r.randrange(256) for _ in range(r.randrange(1, 4))])]
        if r.random() < 0.3:
            out += [("gap", r.randrange(20, 400))]
    return out


_rng = random.Random(seed("zxtape"))
for _i in range(20):
    CASES[f"random {_i + 1}"] = ("random", _random(_rng.getrandbits(64)), None)

BUILDS = [{"CLK_KHZ": 25000, "SPEED": 10, "PILOT": 12}, {"CLK_KHZ": 50000, "SPEED": 10, "PILOT": 12}, {"CLK_KHZ": 33333, "SPEED": 10, "PILOT": 12},
          {"CLK_KHZ": 25000, "CTX": 1, "PIN_EAR": 5, "SPEED": 10, "PILOT": 7}, {"CLK_KHZ": 25000, "SPEED": 1, "PILOT": 3}, {"CLK_KHZ": 25000, "SPEED": 50},
          {"CLK_KHZ": 33333, "SPEED": 50, "PILOT": 40}]
_named = [c for c in list(CASES)[1:] if not c.startswith("random")]
EXTRA = [(c, x) for c in _named for x in (BUILDS[2], BUILDS[6])] + [(f"random {i + 1}", BUILDS[(1, 2, 3, 6)[i % 4]]) for i in range(20)]
NOT_ON_RTL = ("our host reads late",)              # the co-simulation's host takes words at a fixed pace or never


def length(play, equ):
    t, us = 0, 300
    for what, x, *o in play:
        if what == "gap":
            us += x
        elif what == "words":
            us += 30 * len(x)
        else:
            t += pilot(x[0], equ) * PILOT + SYNC1 + SYNC2 + sum(pulses(x, 0)) + 2 * 3500 + 3 * PILOT
            us += 60 + sum(u for _, u in o[0].values())
    return t / 3.5 / equ.get("SPEED", 1) + us


def setup(name, equ):
    khz, pin = equ["CLK_KHZ"], equ.get("PIN_EAR", EAR)
    _, play, deaf = CASES[name]
    play = [("gap", 60), *play]                                    # well after the program has set its output
    ear = Ear(1e6 / khz, pin)
    host = Ours(talk(play, khz, equ, ear), equ.get("CTX", 0), max(4, khz // 200 & -4))
    us = length(play, equ)
    if deaf:                                                       # until all the blocks would have gone out, and the same time again
        host.deaf = (0, int(us * khz / 1000))
        us *= 2.1
    scope = Scope(ear, host, pullups=0xFF & ~(1 << pin))
    ticks = int(us * khz / 1000)
    return scope, host, ear, (lambda: Judge(scope, host, khz, pin, play, equ, ticks).run()), ticks


chip = setup


def plan(name):
    return repr((name, *CASES[name]))


# ---- the checker's own controls: a player written in Python, right or with one fault, at 10 MHz

class Dev(Reference):
    def __init__(self, ns, fault, equ):
        super().__init__(ns)
        self.f, self.equ, self.k, self.x = fault, equ, 1e6 / ns / 3500 / equ["SPEED"], LOW

    def edge(self, t):
        """The level changes at T state t of the block."""
        self.n += 1
        at_ = self.t0 + t * self.k + (self.n if self.f == "an error of a tick for every pulse" else 0)
        if round(at_) > self.t:
            yield 0, round(at_)
        self.x ^= 1
        self.drive(EAR, self.x)

    def byte(self, v, last):
        for i in range(7, -1, -1):
            x = v >> (7 - i if self.f == "the lowest bit first" else i) & 1
            p = ONE if x else ZERO
            for half in (0, 1):
                short = self.f == "half of a 1 with the length of a 0" and x and half and v & 1
                self.at += ZERO if short else p
                yield from self.edge(self.at)

    def script(self):
        f, over = self.f, -10 ** 9
        self.drive(EAR, LOW)
        yield 0, 5
        while True:
            w = yield from self.take()
            if not w >> 8 & 1 and f != "plays a byte without the mark":
                continue
            rest = self.ticks(1000 / self.equ["SPEED"]) * {"a rest of 0.8 ms": 0.8, "a rest of 3 ms": 3}.get(f, 1.01)
            if self.t < over + rest:
                yield 0, round(over + rest)
            if f == "goes back to low after a block" and self.x:
                self.x = LOW
                self.drive(EAR, LOW)
                yield from self.wait(3)
            self.at, self.n, self.t0 = 0, -1, self.t
            yield from self.edge(0)
            n = self.equ["PILOT"] or (8063 if (w & 255 < 128) != (f == "the pilots the wrong way round") else 3223)
            for _ in range(n - (f == "a pilot pulse missing") + (f == "a pilot pulse too many")):
                self.at += PILOT
                yield from self.edge(self.at)
            for p in (SYNC2, SYNC1) if f == "the sync pulses swapped" else (SYNC1, SYNC2):
                self.at += p
                yield from self.edge(self.at)
            x, cut = 0, 0
            first = True
            while True:
                yield from self.byte(w & 255, False)
                x ^= 0 if first and f == "a parity without the first byte" else w & 255
                first = False
                if w >> 9 & 1:
                    break
                if f == "asks for a byte long before it is due":
                    pass
                elif f == "waits for a late byte":
                    t = self.t
                    w = yield from self.take()
                    self.t0 += self.t - t
                    continue
                if not self.me.rx:
                    cut = 1
                    break
                w = self.me.rx.pop(0)
            if not cut:
                yield from self.byte(x ^ (f == "a wrong parity bit"), True)
            if f == "one change too many":
                self.at += ZERO
                yield from self.edge(self.at)
            over = self.t
            if f == "tells at once that it began":
                self.me.tx.append(0)
            if f != "says nothing of a cut block" or not cut:
                yield from self.tell(x | (cut and f != "calls a cut block whole") << 8)
            while cut and f != "goes on after a cut":
                while not self.me.rx:
                    yield 0, self.t + 4
                if self.me.rx[0] >> 8 & 1:
                    break
                self.me.rx.pop(0)
            if cut and f == "goes on after a cut":
                w = yield from self.take()
                self.me.rx.insert(0, w | 1 << 8)


_A, _L, _U, _H = "the brief's exchanges", "a byte 1 ms late", "bytes without the mark of a first one", "the FAQ's header and its data"
CONTROLS = [
    # the violations the brief lists
    ("a pilot pulse missing", _A, "pilot"), ("the sync pulses swapped", _A, "sync"), ("half of a 1 with the length of a 0", _A, "bit"),
    ("a wrong parity bit", _A, "parity"), ("an error of a tick for every pulse", _A, "edge"),
    # and our own
    ("a pilot pulse too many", _A, "pilot"), ("the pilots the wrong way round", _A, "pilot"), ("the lowest bit first", _A, "data"),
    ("a parity without the first byte", _H, "parity"), ("a rest of 0.8 ms", _A, "rest"), ("one change too many", _A, "bit"),
    ("waits for a late byte", _L, "pilot"), ("waits for a late byte", "a byte just too late", "bit"), ("goes on after a cut", _L, "data"), ("says nothing of a cut block", _L, "no answer"),
    ("calls a cut block whole", _L, "told"), ("plays a byte without the mark", _U, "data"), ("tells at once that it began", _A, "told"),
    ("goes back to low after a block", _L, "pilot")]
LEGAL = ["a rest of 3 ms", "the whole pilots"]
WHOLE = ("the pilots the wrong way round", "the whole pilots")


def reference(name, fault=None, cut=1.0):
    equ = {"CLK_KHZ": 10000, "SPEED": 50, "PILOT": 0} if fault in WHOLE else {"CLK_KHZ": 10000, "SPEED": 10, "PILOT": 12}
    scope, host, _, verdict, ticks = setup(name, equ)
    host.machine = Dev(100, fault, equ)
    host.machine.run(scope, int(ticks * cut))
    return verdict()
