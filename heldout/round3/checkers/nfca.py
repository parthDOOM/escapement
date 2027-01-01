"""Checker for the transmitter of an NFC reader at 106 kbit/s (brief: ../briefs/nfca.md).

Source: ECMA-340, second edition, December 2004: 9.2.1.3 (bit coding), 9.2.1.4, 11.2.1.3 to 11.2.1.5 (times and frames) and
A.1 (the CRC).

How we read what the brief leaves open:
- A frame ends with the bit that has no pause. The 1,172/fc to the next frame count from the end of that bit.
- A pause is as long as PAUSE_NS says within one tick, counted from its own start.
- Our host is late with a byte when the bit before it ends. If its word came before the parity bit in front of it began, the
  byte has to be sent. If it came after that bit's end, the frame ends there. In between either is right.
- A frame that ends early has no CRC, and our host is told the bytes that went out.
- A short frame counts as one byte. Our host sets [9] in its word too.
- No word to our host may be lost: the program can wait for it between frames.
- In the first 200 ticks the program may set its output."""
import random

from bench import FREE, HIGH, Host, Party, Reference, Scope, Verdict, at
from seeds import seed

PROGRAM = "nfca.asm"
MOD = 0
FC = 13560                                    # kHz
BIT = 128 / FC * 1000                         # us


def crc(data):
    """A.1, bit by bit, the lowest first, as the register of figure A.1 has it."""
    c = 0x6363
    for v in data:
        for i in range(8):
            x = (c ^ v >> i) & 1
            c = c >> 1 ^ (0x8408 if x else 0)
    return [c & 255, c >> 8]


def bits_of(data, short=False):
    if short:
        return [data[0] >> i & 1 for i in range(7)]
    return [x for v in data for x in [*(v >> i & 1 for i in range(8)), 1 - bin(v).count("1") % 2]]


def pauses(bits):
    """Where the pauses of a frame are, in bits from its start."""
    out, before = [0.0], 0
    for k, x in enumerate([*bits, 0], 1):
        if x:
            out.append(k + 0.5)
        elif not before:
            out.append(float(k))
        before = x
    return out


class Field(Party):
    """Notes when each frame begins: a pause after three bits without one."""

    def __init__(self, ns, pin):
        super().__init__(ns)
        self.pin, self.begun = pin, []

    def script(self):
        last = -10 ** 9
        while True:
            yield from self.until(self.pin, 1)
            if self.t - last > 3 * BIT * 1000 / self.ns:
                self.begun.append(self.t - 1)
            last = self.t
            yield from self.until(self.pin, 0)


# ---- a play: ("gap", us) and ("f", bytes, {...}), a frame. Options: crc, short, late: {byte: (bits, us)}: its word comes so many
# bits before the byte is due on the air, and us later. (0, us): too late

def words(item):
    _, data, o = item
    k = len(data) - 1
    return [v | bool(o.get("short")) << 8 | (i == k) << 9 | (i == k and bool(o.get("crc"))) << 10 for i, v in enumerate(data)]


def talk(play, khz, field):
    def script(h):
        n = 0
        for item in play:
            if item[0] == "gap":
                yield from h.pause(int(item[1] * khz / 1000))
                continue
            n += 1
            for i, w in enumerate(words(item)):
                if i in item[2].get("late", {}):
                    early, us = item[2]["late"][i]
                    while len(field.begun) < n:
                        yield
                    while h.t < field.begun[n - 1] + ((1 + 9 * i - early) * BIT + us) * khz / 1000:
                        yield
                yield from h.push(w)
    return script


class Ours(Host):
    """As the bench's host, but it takes no words from `deaf[0]` to `deaf[1]` us."""
    deaf = (0, 0)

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
        self.scope, self.host, self.play = scope, host, [i for i in play if i[0] == "f"]
        self.us, self.bit, self.long = khz / 1000, BIT * khz / 1000, equ.get("PAUSE_NS", 2500) * khz / 1e6
        self.v, self.end, self.own, self.cut = Verdict(), scope.t, scope.drives[pin], scope.t < planned - 2
        ch = [x for x in scope.levels[pin][1:] if x[0] > 200]
        self.pauses = [(t, ch[i + 1][0] if i + 1 < len(ch) else None) for i, (t, x) in enumerate(ch) if x]

    def run(self):
        v = self.v
        if self.cut:
            v.lacks("the run was cut short")
        elif not self.host.done:
            v.broke("no answer", self.end, "our host could not give all its words")
        if any(s == FREE for t, s in self.own if t > 200):
            v.broke("drive", next(t for t, s in self.own if t > 200 and s == FREE), "the output let go")
        frames = []
        for p in self.pauses:
            if frames and p[0] - frames[-1][-1][0] < 3 * self.bit:
                frames[-1].append(p)
            else:
                frames.append([p])
        if self.cut:
            frames = frames[:-1]
        given, n, told, last = [t for t, _, _ in self.host.log], 0, [], None
        for item in self.play:
            if not frames:
                if not self.cut:
                    v.broke("no answer", self.end, f"after {v.counts.get('frames', 0)} of {len(self.play)} frames")
                break
            g, k = frames.pop(0), len(item[1])
            name = " ".join(f"{b:02X}" for b in item[1][:4]) + (" .." if k > 4 else "")
            if last:
                if g[0][0] - last[0] < 7000 / FC * 1000 * self.us - 1:
                    v.broke("spacing", g[0][0], f"{name} starts {(g[0][0] - last[0]) / self.us:.1f} us after the frame before it")
                if g[0][0] - last[1] < 1172 / FC * 1000 * self.us - 1:
                    v.broke("spacing", g[0][0], f"{name} starts {(g[0][0] - last[1]) / self.us:.1f} us after the end of the frame before it")
            bits = self.decode(name, g)
            told.append(None if bits is None else self.judge(name, item, bits, g[0][0], given[n:n + k]))
            last = g[0][0], g[0][0] + (3 + len(bits or [])) * self.bit
            n += k
        else:
            if frames:
                v.broke("extra", frames[0][0][0], f"{len(frames)} frames nobody asked for")
            if not self.cut and None not in told and self.host.words != told:
                v.broke("told", self.end, f"{[f'{w:08X}' for w in self.host.words]} for {[f'{w:08X}' for w in told]}")
        return v

    def decode(self, name, g):
        """The data bits, from where the pauses are. None: they are no frame."""
        v, s = self.v, g[0][0]
        v.count("frames")
        at_, wrong = [], False
        for a, b in g:
            p = (a - s) / self.bit
            q = round(2 * p) / 2
            if abs(a - s - q * self.bit) > 1 + 1e-6 and not wrong:
                v.broke("place", a, f"{name}: a pause at {p:.3f} bits is {a - s - q * self.bit:+.1f} ticks off")
                wrong = True
            if b is None or abs(b - a - self.long) > 1 + 1e-6:
                v.broke("pause", a, f"{name}: the pause at {q} bits is {'not over' if b is None else f'{(b - a) / self.us:.3f} us long'}")
                return None
            at_.append(q)
        bits, k = [0], 0
        here = set(at_[1:])
        while True:
            k += 1
            early, late = k in here, k + 0.5 in here
            if early and (late or bits[-1]):
                v.broke("coding", round(s + k * self.bit), f"{name}: a pause at the start of bit {k}, " + ("and one in its middle" if late else "which follows a 1"))
                return None
            if not early and not late and not bits[-1]:
                break                                  # the bit without a pause
            bits.append(int(late))
            here -= {k, k + 0.5}
        if here:
            v.broke("coding", round(s + min(here) * self.bit), f"{name}: a pause at {min(here)} bits, after the end")
            return None
        if len(bits) < 2:
            v.broke("coding", s, f"{name}: a start and nothing else")
            return None
        return bits[1:-1]

    def judge(self, name, item, bits, s, given):
        """The word our host has to be told, or None."""
        v, (_, data, o) = self.v, item
        if o.get("short"):
            if bits != bits_of(data, True):
                v.broke("data", s, f"{name}: the short frame has the bits {''.join(map(str, bits))}")
                return None
            return 1
        if len(bits) % 9:
            v.broke("length", s, f"{name}: {len(bits)} bits are no whole bytes")
            return None
        rows = [bits[i:i + 9] for i in range(0, len(bits), 9)]
        for i, r in enumerate(rows):
            if sum(r) % 2 == 0:
                v.broke("parity", round(s + (1 + 9 * i) * self.bit), f"{name}: byte {i} has an even number of ones")
                return None
        got = [sum(b << i for i, b in enumerate(r[:8])) for r in rows]
        want = data + (crc(data) if o.get("crc") else [])
        v.count("bytes", len(got))
        if got == want:
            return len(want)
        k = len(got)
        if got == data[:k] and k < len(data):
            v.count("cut off")
            if k < len(given) and given[k] < s + 9 * k * self.bit:
                v.broke("cut", round(s + (1 + 9 * k) * self.bit), f"{name}: it ends before byte {k}, whose word had been there for "
                                                                 f"{(s + (1 + 9 * k) * self.bit - given[k]) / self.us:.0f} us")
            return 1 << 31 | k
        i = next((i for i, (a, b) in enumerate(zip(got, want)) if a != b), min(len(got), len(want)))
        v.broke("crc" if i >= len(data) else "data", round(s + (1 + 9 * i) * self.bit), f"{name}: {len(got)} bytes, {len(want)} are due, and byte {i} is "
                f"{f'{got[i]:02X}' if i < len(got) else 'missing'} for {f'{want[i]:02X}' if i < len(want) else 'none'}")
        return None


# ---- the cases

def f(*data, crc=True, **o):
    return ("f", list(data), dict(o, crc=crc))


def short(v):
    return ("f", [v], {"short": True})


LONG = [(i * 73 + 19 ^ i >> 2) & 255 for i in range(64)]
GOOD, GOOD2, NEXT = f(0x12, 0x34), f(0x00, 0x00), ("gap", 30)
CASES = {       # what it stands for, the play, and when our own host takes no words (us)
    "the brief's exchanges": ("exchange", [short(0x26), f(0x00, 0x00), f(0x12, 0x34), f(0x93, 0x20, crc=False)], None),
    "a short frame": ("exchange", [short(0x52)], None),
    "one byte and its CRC": ("exchange", [f(0x50)], None),
    "zeros, ones and every parity": ("exchange", [f(0, 0, 0, crc=False), f(255, 255, 255, crc=False), f(0x01, 0x80, 0x7F, 0xFE, 0x55, 0xAA, 0x0F), short(0x00), short(0x7F),
                                                  f(0x80, crc=False), f(0x01, crc=False)], None),
    "a card is selected": ("exchange", [short(0x26), f(0x93, 0x20, crc=False), f(0x93, 0x70, 0x88, 0x04, 0x6B, 0x21, 0xC6), f(0xE0, 0x80), f(0x50, 0x00)], None),
    "a word that is there two bits before it is due": ("limit", [f(1, 2, 3, 4, late={1: (2, 0), 2: (2, 0), 3: (2, 0)}), f(0xFF, 0x00, 0xFF, late={1: (2, 0), 2: (2, 0)})], None),
    "frames as close as they may be": ("limit", [short(0x26), short(0x26), f(*LONG[:6]), f(*LONG[:3]), f(*LONG[:4], crc=False), short(0x52)], None),
    "our host reads late": ("limit", [f(1, 2), short(0x26), f(3), f(4, 5, 6), f(7)], (0, 1e9)),
    "a host late with the third byte": ("bad peer", [f(0x11, 0x22, 0x33, 0x44, late={2: (0, 300)}), GOOD, f(0x13, 0x00, 0x33, 0x44, 0x55, late={2: (0, 60)}), GOOD2], None),
    "a host just too late": ("bad peer", [f(0x11, 0x22, 0x33, late={1: (0, 6)}), GOOD, f(0x10, 0x22, 0x33, late={2: (0, 6)}), GOOD2, f(0xFF, 0x00, late={1: (0, 12)}), GOOD], None),
    "a frame of one byte": ("bad peer", [f(0x35, crc=False), GOOD, f(0xA0), GOOD2], None),
    "a frame of 64 bytes": ("bad peer", [f(*LONG), GOOD], None),
    "two frames asked for at once": ("bad peer", [f(0x0A, 0x01, crc=False), GOOD, f(0x77, crc=False), f(0x78, crc=False), GOOD2], None),
    "a short frame between two long ones": ("bad peer", [f(*LONG[:20]), short(0x26), f(*LONG[20:40]), GOOD], None),
}


def _random(rng):
    r, out = random.Random(rng), []
    for _ in range(6):
        if r.random() < 0.2:
            out.append(short(r.randrange(128)))
        else:
            data = [r.choice([0, 255, r.randrange(256), r.randrange(256)]) for _ in range(r.choice([1, 2, 2, 3, 4, 7, 12]))]
            late = {}
            if len(data) > 1 and r.random() < 0.4:
                late = {r.randrange(1, len(data)): r.choice([(2, 0), (4, 0), (0, r.choice([6, 40, 250]))])}
            out.append(f(*data, crc=r.random() < 0.7, late=late))
        if r.random() < 0.4:
            out.append(("gap", r.randrange(10, 700)))
    return out


_rng = random.Random(seed("nfca"))
for _i in range(20):
    CASES[f"random {_i + 1}"] = ("random", _random(_rng.getrandbits(64)), None)

BUILDS = [{"CLK_KHZ": 25000}, {"CLK_KHZ": 50000}, {"CLK_KHZ": 33333}, {"CLK_KHZ": 25000, "CTX": 2, "PIN_MOD": 4}, {"CLK_KHZ": 25000, "PAUSE_NS": 2000},
          {"CLK_KHZ": 33333, "PAUSE_NS": 3000}, {"CLK_KHZ": 27120}]
_named = [c for c in list(CASES)[1:] if not c.startswith("random")]
EXTRA = [(c, b) for c in _named for b in (BUILDS[2], BUILDS[5])] + [(f"random {i + 1}", BUILDS[1 + i % 6]) for i in range(20)]
NOT_ON_RTL = ("our host reads late",)              # the co-simulation's host takes words at a fixed pace or never


def length(play):
    us = 300
    for i in play:
        if i[0] == "gap":
            us += i[1]
        else:
            us += 120 + max(520, (3 + 9 * (len(i[1]) + 2)) * BIT + 90) + sum(u for _, u in i[2].get("late", {}).values())
    return us


def setup(name, equ):
    khz, pin = equ["CLK_KHZ"], equ.get("PIN_MOD", MOD)
    _, play, deaf = CASES[name]
    play = [("gap", 60), *play]                                    # well after the program has set its output
    field = Field(1e6 / khz, pin)
    host = Ours(talk(play, khz, field), equ.get("CTX", 0), max(4, khz // 200 & -4))
    us = length(play)
    if deaf:                                                       # until all the frames would have gone out, and the same time again
        host.deaf = (0, int(us * khz / 1000))
        us *= 2.1
    scope = Scope(field, host, pullups=0xFF & ~(1 << pin))
    ticks = int(us * khz / 1000)
    return scope, host, field, (lambda: Judge(scope, host, khz, pin, play, equ, ticks).run()), ticks


chip = setup


def plan(name):
    return repr((name, *CASES[name]))


# ---- the checker's own controls: a transmitter written in Python, right or with one fault, at 20 MHz

class Dev(Reference):
    def __init__(self, ns, fault=None, long=2500):
        super().__init__(ns)
        self.f, self.bit, self.long = fault, BIT * 1000 / ns, long
        self.start, self.over = -10 ** 9, -10 ** 9

    def pause(self, k):
        """A pause k bits from the start of the frame."""
        f = self.f
        self.n += 1
        if f == "a pause moved by half a bit" and self.n == 5:
            k += 0.5
        if f == "a hundredth of a bit for every bit":
            k *= 1.01
        if round(self.start + k * self.bit) > self.t:
            yield 0, round(self.start + k * self.bit)
        t = self.t
        self.drive(MOD, HIGH)
        yield 0, t + round({"a pause of 1.8 us": 1800, "pauses of 2.6 us": 2600}.get(f, self.long) / self.ns)
        self.drive(MOD, 0)

    def send(self, x):
        """The next bit."""
        f = self.f
        self.k += 1
        if x:
            yield from self.pause(self.k + 0.5)
        elif not self.last and not (f == "no pause in a 0 after a 0" and self.k > 1) and not (f == "no pause in a 0 after the start" and self.k == 1):
            yield from self.pause(self.k)
        elif self.last and f == "a pause in every 0":
            yield from self.pause(self.k)
        self.last = x

    def script(self):
        f = self.f
        self.drive(MOD, 0)
        yield 0, 5
        while True:
            w = yield from self.take()
            t = max(self.start + self.ticks({"frames 400 us apart": 400}.get(f, 517)), self.over + self.ticks({"80 us after the end": 80}.get(f, 88)), self.t)
            if f == "takes its time":
                t += self.ticks(300)
            if t > self.t:
                yield 0, t
            self.start, self.k, self.last, self.n = self.t, 0, 0, 0
            yield from self.pause(0)
            sent, late, c = 0, 0, 0x6363 if f != "a CRC that starts from 0" else 0
            queue = [w & 255]
            if w >> 8 & 1:
                for i in range(7):
                    yield from self.send(w >> i & 1)
                if f == "a parity bit in a short frame":
                    yield from self.send(1)
                sent = 1
                queue = []
            while queue:
                v = queue.pop(0)
                one = 0
                for i in range(8):
                    x = v >> (7 - i if f == "the highest bit first" else i) & 1
                    one ^= x
                    y = (c ^ x) & 1
                    c = c >> 1 ^ (0x8408 if y else 0)
                    yield from self.send(x)
                sent += 1
                if f != "no parity":
                    yield from self.send(one if f == "even parity" else 1 - one)
                if queue or w < 0:
                    continue
                if w >> 9 & 1:
                    if w >> 10 & 1 or f == "a CRC nobody asked for":
                        queue = [c & 255, c >> 8] if f != "the CRC's high byte first" else [c >> 8, c & 255]
                    w = -1 if queue else w
                    if not queue:
                        break
                    continue
                yield 0, round(self.start + (self.k + 1) * self.bit) - 2
                if f == "waits for a late byte" and not self.me.rx:
                    t = self.t
                    while not self.me.rx:
                        yield 0, self.t + 4
                    self.start += self.t - t
                if not self.me.rx:
                    late = 1
                    if f == "a CRC after a late byte":
                        queue, w = [c & 255, c >> 8], -1
                        continue
                    break
                w = self.me.rx.pop(0)
                queue = [w & 255]
            if f != "no 0 at the end":
                yield from self.send(0)
            self.over = round(self.start + (self.k + 2) * self.bit)
            yield from self.tell(late << 31 | sent - (2 if f == "counts without the CRC" and w == -1 else 0))
            while late and f != "does not drop the rest":
                x = yield from self.take()
                if x >> 9 & 1:
                    break


_A, _L, _J, _C = "the brief's exchanges", "a host late with the third byte", "a host just too late", "frames as close as they may be"
CONTROLS = [
    # the violations the brief lists
    ("a pause moved by half a bit", _A, "coding"), ("a pause of 1.8 us", _A, "pause"), ("even parity", _A, "parity"),
    ("a hundredth of a bit for every bit", _A, "place"), ("frames 400 us apart", _C, "spacing"),
    # and our own
    ("pauses of 2.6 us", _A, "pause"), ("80 us after the end", _C, "spacing"), ("the highest bit first", _A, "data"), ("no parity", _A, "length"),
    ("no pause in a 0 after a 0", "zeros, ones and every parity", "length"), ("no pause in a 0 after the start", _A, "coding"), ("a pause in every 0", _A, "coding"),
    ("a parity bit in a short frame", _A, "data"), ("a CRC that starts from 0", _A, "crc"), ("the CRC's high byte first", _A, "crc"),
    ("a CRC nobody asked for", _A, "crc"), ("no 0 at the end", _A, "data"), ("waits for a late byte", _J, "coding"), ("waits for a late byte", _L, "data"),
    ("a CRC after a late byte", _L, "data"), ("counts without the CRC", _A, "told"), ("does not drop the rest", _L, "data")]
LEGAL = ["takes its time"]


def reference(name, fault=None, cut=1.0):
    scope, host, _, verdict, ticks = setup(name, {"CLK_KHZ": 20000})
    host.machine = Dev(50, fault)
    host.machine.run(scope, int(ticks * cut) + (20000 if fault in LEGAL else 0))
    return verdict()
