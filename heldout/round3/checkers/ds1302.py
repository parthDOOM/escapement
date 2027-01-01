"""Checker for a program that is a DS1302, a clock and RAM chip on three wires (brief: ../briefs/ds1302.md).

Source: Maxim Integrated, DS1302 datasheet of 3/15: command byte, burst mode, write protection, table 3, and the AC
characteristics at 2.0 V (data 200 ns before and 280 ns after SCLK rises, output 800 ns after it falls, SCLK high and low
1 us each, CE 4 us before the first clock and 4 us low, 240 ns from the last clock to the fall of CE).

How we read what the brief leaves open:
- What a register holds before anyone has set it is unknown (datasheet: the power-on state is not defined), and is not judged.
- A bit is right on IO from 0.8 us after its fall to the next rise. Until the next fall the chip may let go of it, as the
  part does, but not change it.
- A clock burst write with write protect set changes none of the eight, the control register included (datasheet).
- Clocks after the last byte of a write are ignored (datasheet). What a burst read gives after its last register is open, and
  so is what a register that does not exist reads, or a read whose command has bit 7 = 0.
- A word is told for each byte that changed a register: none for a write that is ignored. For the control register the word
  may have the byte as written or as kept.
- A write of up to two bytes has to be told if our host has read what came before. Of a longer burst the first two have to
  be told. The others may be lost, since two words may be unread, and we count them.
- A register set by our host is due in a transfer that starts after CE has been low for 50 us since the word. Before that
  the old value is right too.

Corrected once, after the hashes and before there was a program: the version in ds1302_v1.py also rejects a bit that begins
on IO within the 2 us after CE has fallen. No device can avoid that, since CE can fall between its last look and the pin,
and the brief asks only that IO is free by then. The program is scored with both.

Corrected again after the first score, which was made with ds1302_v2.py: in "one write and one read" the pause after our
host's word was 55 us. The word may take 10 us to go, so at 47 MHz less than the 50 us named above were left, and the
checker could not judge the case. The pause is now 80 us. No rule has changed."""
import math
import random

from bench import FREE, HIGH, LOW, Host, Party, Reference, Scope, Verdict, at
from seeds import seed

PROGRAM = "ds1302.asm"
CE, SCLK, IO = 0, 1, 2
TIMES = dict(low=1.5, high=1.5, cc=5, cwh=8, setup=0.5, hold=0.5, cch=1.0, dirty=False, late_release=False, jitter=None)


class Transfer:
    def __init__(self, t):
        self.up, self.rises, self.falls, self.bits, self.down = t, [], [], [], None


class Micro(Party):
    """The microcontroller. `play`: ("gap", us), ("set", register, value): our own host gets a word, ("idle clocks", n) with CE
    low, and ("x", command, data, {...}): data is a list of bytes to write, or how many bytes to read. Options: clocks: so many
    in all, whatever the data; high: CE falls while SCLK is high; and any of TIMES."""

    def __init__(self, ns, pins, play, times, seed_):
        super().__init__(ns)
        self.pins, self.play, self.times = pins, play, dict(TIMES, **times)
        self.want, self.log, self.finished, self.rng = [], [], False, random.Random(seed_)

    def at_least(self, us):
        """A time of the part's minimum or more: never short of it."""
        return max(1, math.ceil(us * 1000 / self.ns - 1e-6))

    def after(self, t):
        if t > self.t:
            yield 0, t

    def clock(self, k, bit, rec):
        """One clock, SCLK being low since self.t. `bit`: what we put on IO, None: nothing."""
        ce, sclk, io = self.pins
        j = (lambda: self.rng.uniform(1, k["jitter"])) if k["jitter"] else (lambda: 1)
        t0, low, high = self.t, self.at_least(k["low"] * j()), self.at_least(k["high"] * j())
        if bit is not None:
            if k["dirty"] and rec.rises:
                self.pull(io, 1 - bit)               # right only from `setup` before the rise to `hold` after it
            elif not k["dirty"]:
                self.pull(io, bit)
            yield from self.after(t0 + max(0, low - self.at_least(k["setup"])))
            self.pull(io, bit)
        yield from self.after(t0 + low)
        self.pull(sclk, HIGH)
        rise = self.t
        if rec is not None:
            rec.rises.append(rise)
            rec.bits.append(bit)
        last = bit is not None and rec is not None and len(rec.bits) == 8 and rec.bits[0] == 1
        if bit is not None:
            if last and not k["late_release"]:
                yield from self.after(rise + self.at_least(k["hold"]))
                self.pull(io, FREE)
            elif k["dirty"] and not last:
                yield from self.after(rise + self.at_least(k["hold"]))
                self.pull(io, 1 - bit)
        yield from self.after(rise + high)

    def script(self):
        ce, sclk, io = self.pins
        for p in (ce, sclk):
            self.pull(p, LOW)
        yield from self.wait(20)
        for what, *x in self.play:
            if what == "gap":
                yield from self.wait(x[0])
            elif what == "set":
                self.want.append((self.t, 1 << 31 | x[0] << 8 | x[1]))
            elif what == "idle clocks":
                for i in range(x[0]):
                    yield from self.clock(self.times, i * 5 >> 1 & 1, Transfer(0))
                    self.pull(sclk, LOW)
                self.pull(io, FREE)
                yield from self.wait(5)
            else:
                command, data, o = x
                k = dict(self.times, **{a: b for a, b in o.items() if a in TIMES})
                bits = [command >> i & 1 for i in range(8)]
                bits += [None] * 8 * data if command & 1 else [b >> i & 1 for b in data for i in range(8)]
                n = o.get("clocks", len(bits))
                bits += [None if command & 1 else (i // 3) & 1 for i in range(max(0, n - len(bits)))]
                rec = Transfer(self.t)
                self.log.append(rec)
                self.pull(ce, HIGH)
                yield from self.after(self.t + max(0, self.at_least(k["cc"]) - self.at_least(k["low"])))
                for i, b in enumerate(bits[:n]):
                    yield from self.clock(k, b, rec)
                    if i < n - 1 or not o.get("high"):
                        self.pull(sclk, LOW)
                        rec.falls.append(self.t)
                        if i == 7 and command & 1:
                            self.pull(io, FREE)
                if not o.get("high"):
                    yield from self.after(self.t + self.at_least(k["cch"]))
                self.pull(ce, LOW)
                rec.down = self.t
                self.pull(io, FREE)
                if o.get("high"):
                    yield from self.wait(0.5)
                    self.pull(sclk, LOW)
                yield from self.after(rec.down + self.at_least(k["cwh"]))
        self.finished = True


def length(play, times):
    """An upper bound in us."""
    us = 20
    for what, *x in play:
        if what == "gap":
            us += x[0]
        elif what == "idle clocks":
            k = dict(TIMES, **times)
            us += x[0] * (k["low"] + k["high"]) * (k["jitter"] or 1) * 1.05 + 6
        elif what == "x":
            k = dict(TIMES, **times)
            k.update({a: b for a, b in x[2].items() if a in TIMES})
            n = max(8 + 8 * (x[1] if x[0] & 1 else len(x[1])), x[2].get("clocks", 0))
            us += k["cc"] + n * (k["low"] + k["high"]) * (k["jitter"] or 1) * 1.05 + k["cch"] + k["cwh"] + 2
    return us + 450


class Keeper(Host):
    """Our own host: it sets a register when the play says so and there is room. `deaf`: from, to in us, it takes no words."""

    def __init__(self, bus, ctx, poll, khz, deaf=None):
        super().__init__(None, ctx, poll)
        self.bus, self.deaf, self.given = bus, deaf and [x * khz / 1000 for x in deaf], 0
        if deaf == NEVER_READS:
            self.drain = ()

    def step(self, t, bus):
        if self.machine is None or self.repeats or t % self.poll:
            return 0, 0
        self.t = t
        if not (self.deaf and self.deaf[0] <= t < self.deaf[1]):
            w = self.machine.host_tx_pop(self.ctx)
            if w is not None:
                self.words.append(w)
                self.pops.append(t)
        want = self.bus.want
        if self.given < len(want) and want[self.given][0] <= t and len(self.machine.ctx[self.ctx].rx) < 2:
            self.machine.host_rx_push(self.ctx, want[self.given][1])
            self.log.append((t, self.ctx, want[self.given][1]))
            self.given += 1
        self.done = self.bus.finished and self.given == len(want)
        return 0, 0


NEVER_READS = (0, 1e9)
CONTROL = 7


def kept(reg, v):
    return v & 0x80 if reg == CONTROL else v


class Judge:
    def __init__(self, scope, micro, host, khz, pins):
        self.scope, self.micro, self.host, self.us = scope, micro, host, khz / 1000
        self.pins, self.v, self.end = pins, Verdict(), scope.t
        self.io, self.own = scope.levels[pins[2]], scope.drives[pins[2]]
        self.regs = {r: None for r in [*range(9), *range(32, 63)]}        # the values it may hold; None: unknown
        self.told = []                                                    # (values, has to be told)

    def run(self):
        v, log = self.v, self.micro.log
        if not self.micro.finished or not log:
            v.lacks(f"the microcontroller got as far as {len(log)} transfers")
        elif not self.host.done:
            v.lacks("our host did not give all its words")
        if self.scope.contention:
            v.broke("turn", self.scope.contention[0][0], "a pin driven by both ends")
        for p in self.pins[:2]:
            if len(self.scope.drives[p]) > 1:
                v.broke("turn", self.scope.drives[p][1][0], f"pin {p} driven, which is an input")
        log = [x for x in log if x.down is not None and x.down + 3 * self.us < self.end]
        self.drives(self.micro.log)
        sets = [(t, w >> 8 & 63, w & 255) for t, _, w in self.host.log]
        waiting, before, self.busy = [], 0, 0
        for x in log:
            while sets and sets[0][0] < x.down:
                waiting.append(sets.pop(0))
            quiet = lambda p: x.up - max(p, before) >= 50 * self.us
            for p, r, val in [s for s in waiting if quiet(s[0])]:
                self.regs[r] = {kept(r, val)}
            waiting = [s for s in waiting if not quiet(s[0])]
            for p, r, val in waiting:
                self.regs[r] = None if self.regs[r] is None else self.regs[r] | {kept(r, val)}
            self.transfer(x)
            before = x.down
        if not v.missing:
            self.words()
        return v

    def drives(self, log):
        """IO is the chip's only from the fall of a read command's last clock to 2 us after CE has fallen."""
        mine = [(x.falls[7], x.down or self.end) for x in log if len(x.falls) >= 8 and x.bits[0] == 1]
        ch = self.own + [(self.end, None)]
        for (t, s), (t2, _) in zip(ch, ch[1:]):
            if s == FREE or t2 <= t:
                continue
            x = next((m for m in reversed(mine) if m[0] <= t), None)
            if x is None or t > x[1] + 2 * self.us:
                self.v.broke("turn", t, "IO driven when it is not the chip's")
            elif t2 > x[1] + 2 * self.us:
                self.v.broke("letting go", t2, f"IO still driven {(t2 - x[1]) / self.us:.2f} us after CE fell")

    def transfer(self, x):
        v = self.v
        v.count("transfers")
        if len(x.rises) < 8:
            return
        command = sum(b << i for i, b in enumerate(x.bits[:8]))
        ram, reg, valid = command >> 6 & 1, command >> 1 & 31, command >> 7
        if command & 1:
            order = ([*range(32, 63)] if ram else [*range(8)]) if reg == 31 else None
            one = 32 + reg if ram else reg if reg < 9 else None
            self.read(x, command, (lambda i: None) if not valid else (lambda i: one) if order is None
                      else (lambda i: order[i] if i < len(order) else None))
            return
        data = [sum(b << i for i, b in enumerate(x.bits[k:k + 8])) for k in range(8, len(x.bits) - 7, 8)]
        if reg == 31:
            to = [*zip(range(32, 63), data)] if ram else [*zip(range(8), data)] if len(data) >= 8 else []
        else:
            to = [(32 + reg if ram else reg, data[0])] if data and (ram or reg < 9) else []
        if not to or not valid:
            return
        protect = self.regs[CONTROL]
        if reg == CONTROL and not ram:
            protect = {0}                                       # it can always be written
        if protect is None or len(protect) > 1:
            v.lacks("a play that settles the write protection")
            return
        if protect == {0x80}:
            v.count("ignored")
            return
        v.count("bytes written", len(to))
        deaf = self.host.deaf and self.host.deaf[0] <= x.down < self.host.deaf[1]
        for i, (r, b) in enumerate(to):
            due = i < 2 and x.down > self.busy and not (deaf and len(self.told) + 1 > 2)
            self.told.append(({r << 8 | b, r << 8 | kept(r, b)}, due))
            self.regs[r] = {kept(r, b)}
        self.busy = max(self.busy, x.down) + len(to) * 1.5 * self.host.poll + 10 * self.us
        if deaf:
            self.busy = max(self.busy, self.host.deaf[1] + 20 * self.host.poll)

    def read(self, x, command, which):
        v, us = self.v, self.us
        seen = []
        for k, f in enumerate(x.falls[7:]):
            r, n = which(k // 8), 8 + k
            values = None if r is None else self.regs[r]
            if k % 8 == 0:
                seen = []
            start = math.floor(f + 0.8 * us + 1e-6)
            stop = x.rises[n] if n < len(x.rises) else x.down
            if values is None or stop < start:
                continue
            name = f"bit {k % 8} of byte {k // 8} after {command:02X}"
            bit = at(self.io, stop)
            seen.append(bit)
            moved = [t for t, _ in self.io if start < t <= stop]
            if moved:
                v.broke("late bit", moved[-1], f"{name} is there {(moved[-1] - f) / us:.2f} us after the fall")
            if not any([val >> i & 1 for i in range(len(seen))] == seen for val in values):
                v.broke("data", stop, f"{name} is {bit}, where {' or '.join(f'{val:02X}' for val in sorted(values))} is due")
                return
            if n < len(x.falls):                                # the high half: let go, or the same
                for t, s in self.own:
                    if stop < t <= x.falls[n] and s not in (FREE, bit):
                        v.broke("late bit", t, f"{name} changes before the next fall")
            if k % 8 == 7:
                v.count("bytes read")

    def words(self):
        h, told = self.host, self.told
        if h.drain == ():
            if h.words:
                self.v.lacks("a host that reads nothing")
            return
        h_words, n = list(h.words), len(told)
        ways = {0}                                              # how far in `told` the words so far may reach
        for w in h_words:
            new = set()
            for i in ways:
                j = i
                while j < n:
                    if w in told[j][0]:
                        new.add(j + 1)
                    if told[j][1]:
                        break
                    j += 1
            ways = new
        if not any(all(not due for _, due in told[i:]) for i in ways):
            self.v.broke("told", self.end, f"{len(h_words)} words {[f'{w:04X}' for w in h_words[:12]]} for {n} bytes written "
                                           f"{[f'{min(a):04X}' for a, _ in told[:12]]}")
        elif n > len(h_words):
            self.v.count("bytes not told", n - len(h_words))


# ---- the cases

CBW, CBR, RBW, RBR = 0xBE, 0xBF, 0xFE, 0xFF
g = ("gap", 60)
LONG = ("gap", 450)


def x(command, data=1, **o):
    return ("x", command, data, o)


def w(reg, v, **o):
    """Write register 0 to 8, or 32 to 62."""
    return x((0xC0 | reg - 32 << 1) if reg >= 32 else 0x80 | reg << 1, [v], **o)


def r(reg, n=1, **o):
    return x((0xC1 | reg - 32 << 1) if reg >= 32 else 0x81 | reg << 1, n, **o)


OPEN, SHUT = w(7, 0x00), w(7, 0x80)
DAY = [0x56, 0x34, 0x12, 0x31, 0x12, 0x05, 0x27, 0x00]
BYTES = [(37 * i * i + 91 * i + 0x5A) & 255 for i in range(31)]

BRIEF = [OPEN, w(35, 0x5A), r(35), ("set", 0, 0x58), ("set", 1, 0x59), ("set", 2, 0xA3), g, r(0), r(1), r(2), SHUT, w(35, 0xFF), r(35), r(7),
         ("set", 35, 0x3C), g, r(35), OPEN, x(CBW, DAY), LONG, x(CBR, 8), w(8, 0xA5), r(8), x(RBW, BYTES[:5]), g, g, x(RBR, 6), r(36), r(7)]


def _after(*bad, setup=()):
    """Something goes wrong, and after each a normal write and a normal read are right."""
    out = [OPEN, w(0, 0x21), w(34, 0x77), *setup]
    for i, b in enumerate(bad):
        out += [*(b if isinstance(b, list) else [b]), w(40 + i, 0xC5 ^ 0x1F * i), r(40 + i), r(0), r(34)]
    return out


def _each():
    """Each register once by single bytes: written in one order, read in another."""
    regs = [*range(9), *range(32, 63)]
    return [OPEN] + [w(k, (k * 29 + 0x13) & 255) for k in regs if k != 7] + [r(regs[i * 7 % 40]) for i in range(40)]


def _random(rng):
    def play():
        q = random.Random(rng)
        pool = [q.randrange(9), q.randrange(7), 32 + q.randrange(31), 32 + q.randrange(6), 32 + q.randrange(31)]
        out = [OPEN if q.random() < 0.5 else ("set", 7, 0), g]
        for _ in range(14):
            b, k = q.randrange(256), q.choice(pool)
            what = q.choice(["write", "write", "write", "read", "read", "read", "clock burst", "ram burst", "read burst", "set", "protect",
                             "cut", "extra", "unused", "bit 7"])
            if what == "write":
                out += [w(k, b if k != 7 else 0), r(k)]
            elif what == "read":
                out += [r(k, q.choice([1, 1, 2]))]
            elif what == "clock burst":
                out += [x(CBW, [q.randrange(256) for _ in range(7)] + [0], **({"clocks": 8 + q.randrange(64)} if q.random() < 0.4 else {})),
                        LONG, x(CBR, 8)]
            elif what == "ram burst":
                n = q.randrange(1, 32)
                out += [x(RBW, [q.randrange(256) for _ in range(n)], clocks=8 + 8 * n - q.choice([0, 0, 1, 5])), LONG, x(RBR, min(31, n + 1))]
            elif what == "read burst":
                out += [x(q.choice([CBR, RBR]), q.randrange(1, 9))]
            elif what == "set":
                out += [("set", k, b if k != 7 else 0), g, r(k)]
            elif what == "protect":
                out += [w(7, 0x80 | b), w(k, b) if k != 7 else r(7), x(CBW, [b] * 8), r(k), w(7, b & 0x7F), r(7)]
            elif what == "cut":
                out += [q.choice([w(k, b, clocks=q.randrange(1, 16)), r(k, clocks=q.randrange(1, 16))])]
            elif what == "extra":
                out += [w(k, b if k != 7 else 0, clocks=36), r(k, clocks=36)]
            elif what == "unused":
                u = q.randrange(9, 31)
                out += [x(0x80 | u << 1, [b]), x(0x81 | u << 1, 1), r(k)]
            else:
                out += [x(w(k, b)[1] & 0x7F, [b]), r(k)]
        return out
    return play


TIGHT = dict(low=1.0, high=1.0, cc=4, cwh=4, setup=0.2, hold=0.28, cch=0.24)
CASES = {       # what it stands for, the play, the times of the microcontroller, when our host takes no words (us)
    "the brief's exchanges": ("exchange", BRIEF, {}, None),
    "one write and one read": ("exchange", [("set", 7, 0), ("gap", 80), w(35, 0x5A), r(35)], {}, None),
    "each register alone": ("exchange", _each(), {}, None),
    "bursts of all lengths that matter": ("exchange", [OPEN, x(RBW, BYTES), LONG, x(RBR, 31), x(CBW, DAY), LONG, x(CBR, 8), x(RBW, [0xEE]), x(RBR, 31),
                                                       x(RBW, BYTES[10:12]), x(RBR, 4), x(CBR, 3), r(8), w(8, 0x5C), x(CBW, DAY[::-1][1:] + [0]), LONG,
                                                       r(8), x(CBR, 8)], {}, None),
    "write protection": ("exchange", [OPEN, x(CBW, DAY), LONG, x(RBW, BYTES[:4]), g, w(8, 0x11), w(7, 0xFF), r(7), w(0, 0x99), w(8, 0x22), w(33, 0x33),
                                      x(CBW, [0x77] * 7 + [0]), x(RBW, [0x66] * 4), x(CBR, 8), r(8), x(RBR, 4), ("set", 1, 0x01), g, r(1), w(7, 0x7F),
                                      r(7), w(33, 0x33), r(33), x(CBW, DAY[:7] + [0x80]), LONG, w(0, 0x10), r(0), r(7)], {}, None),
    "500 kHz, each time at its limit": ("limit", BRIEF, TIGHT, None),
    "500 kHz, data right only at the edge": ("limit", BRIEF, dict(TIGHT, dirty=True), None),
    "500 kHz, a full burst and at once another transfer": ("limit", [OPEN, x(RBW, BYTES), x(RBR, 31), LONG, x(CBW, DAY), x(CBR, 8), LONG,
                                                                     x(CBW, DAY[:6] + [0x99, 0x80]), w(32, 1), r(32), r(6), r(7)], TIGHT, None),
    "the microcontroller holds IO to the fall": ("limit", BRIEF, dict(TIGHT, late_release=True), None),
    "SCLK high for long, low for 1 us": ("limit", BRIEF, dict(TIGHT, high=3.0), None),
    "SCLK low for long, high for 1 us": ("limit", BRIEF, dict(TIGHT, low=3.0), None),
    "a slow and uneven clock": ("limit", [OPEN, w(50, 0xB2, low=40, high=25), r(50, low=30, high=45), x(CBW, DAY), LONG, x(CBR, 8)], dict(jitter=4), None),
    "CE dropped in a command": ("bad peer", _after(w(0, 0xFF, clocks=3), w(34, 0xFF, clocks=7), r(0, clocks=7), w(0, 0xFF, clocks=1),
                                                   w(0, 0xFF, clocks=5, high=True)), {}, None),
    "CE dropped in a byte": ("bad peer", _after(w(0, 0xFF, clocks=12), w(34, 0xFF, clocks=15), w(0, 0xFF, clocks=8), r(34, clocks=11), r(0, clocks=8),
                                                w(34, 0xFF, clocks=12, high=True), x(RBW, [1, 2, 3], clocks=8 + 21)), {}, None),
    "a clock burst of 5 bytes": ("bad peer", _after(x(CBW, [0x11] * 5), [x(CBW, [0x12] * 8, clocks=8 + 63), x(CBR, 8)],
                                                    setup=[x(CBW, DAY), LONG, w(0, 0x21)]), {}, None),
    "20 clocks too many": ("bad peer", _after(w(35, 0x5A, clocks=36), r(35, clocks=36), [x(CBW, DAY, clocks=92), LONG, x(CBR, 8), w(0, 0x21)],
                                              [x(RBW, BYTES, clocks=276), LONG, x(RBR, 31), w(34, 0x77)]), {}, None),
    "an unused register": ("bad peer", _after(x(0x98, [0xFF]), x(0x99, 1), [x(0x92, [0xEE]), r(8 - 7)], setup=[w(4, 0x08), r(4), w(8, 0x5C), w(1, 0x44)])
                           + [r(4), r(8)], {}, None),
    "a command with bit 7 = 0": ("bad peer", _after(x(0x00, [0xFF]), x(0x44, [0xFF]), x(0x3E, [0xFF] * 8), x(0x7E, [0xFF] * 4), x(0x01, 1),
                                                    x(0x0E, [0x80])), {}, None),
    "clocks while CE is low": ("bad peer", _after([("idle clocks", 8)], [("idle clocks", 3)], [("idle clocks", 16)]), {}, None),
    "our host sets registers in a transfer": ("bad peer", [OPEN, x(CBW, DAY), LONG, ("set", 2, 0x77), ("set", 40, 0x88), x(CBR, 8), x(RBR, 31), w(50, 0x0F),
                                                           ("gap", 80), r(2), r(40), r(50), ("set", 0, 0x01), ("set", 1, 0x02), ("set", 2, 0x03),
                                                           ("set", 3, 0x04), x(CBR, 8), ("gap", 120), x(CBR, 8)], {}, None),
    "our host takes no words": ("bad peer", BRIEF, {}, NEVER_READS),
    "our host takes no words for a while": ("bad peer", [OPEN, *(w(32 + i, 0x80 + i) for i in range(8)), ("gap", 300), x(RBR, 8), w(50, 0x42), g, w(51, 0x43),
                                                         r(50)], {}, (0, 500)),
}
_rng = random.Random(seed("ds1302"))
for _i in range(20):
    _low, _high = _rng.choice([(1.0, 1.0), (_rng.uniform(1, 2), _rng.uniform(1, 2))])
    CASES[f"random {_i + 1}"] = ("random", _random(_rng.getrandbits(64))(), dict(
        low=_low, high=_high, cc=_rng.uniform(4, 8), cwh=_rng.uniform(4, 9), setup=_rng.uniform(0.2, 0.6), hold=_rng.uniform(0.28, 0.6),
        cch=_rng.uniform(0.24, 1), jitter=_rng.choice([None, 1.5]), dirty=_rng.random() < 0.3), None)

BUILDS = [{"CLK_KHZ": 40000}, {"CLK_KHZ": 47000}, {"CLK_KHZ": 50000}, {"CLK_KHZ": 50000, "CTX": 3, "PIN_CE": 6, "PIN_SCLK": 3, "PIN_IO": 7}]
EXTRA = [(c, b) for c in list(CASES)[1:] for b in BUILDS[1:]]         # short enough to run each case at each build
NOT_ON_RTL = ("our host takes no words for a while",)                 # its host takes words at a fixed pace or never


def setup(name, equ):
    khz, pins = equ["CLK_KHZ"], (equ.get("PIN_CE", CE), equ.get("PIN_SCLK", SCLK), equ.get("PIN_IO", IO))
    _, play, times, deaf = CASES[name]
    micro = Micro(1e6 / khz, pins, play, times, name)
    host = Keeper(micro, equ.get("CTX", 0), khz // 100 & -4, khz, deaf)
    scope = Scope(micro, host, pullups=0xFF & ~sum(1 << p for p in pins))
    return scope, host, micro, (lambda: Judge(scope, micro, host, khz, pins).run()), int(length(play, times) * khz / 1000)


chip = setup


def plan(name):
    kind, play, times, deaf = CASES[name]
    return repr((name, kind, play, sorted(times.items()), deaf))


# ---- the checker's own controls: a DS1302 written in Python, right or with one fault

class Dev(Reference):
    def __init__(self, ns, fault=None):
        super().__init__(ns)
        self.f, self.m, self.out_words = fault, {k: 0xC3 for k in [*range(9), *range(32, 63)]}, []
        self.m[7] = 0

    def step(self, t, bus):
        f = self.f
        while self.me.rx:
            v = self.me.rx.pop(0)
            k = v >> 8 & 63
            if not (f == "our host is refused by the protection" and self.m[7]):
                self.m[k] = kept(k, v & 255)
        if f != "waits for its host" and self.out_words and len(self.me.tx) < 2:
            self.me.tx.append(self.out_words.pop(0))
        return super().step(t, bus)

    def put(self, k, b):
        f = self.f
        if k == 12 and f == "register 12 is register 4":
            k = 4
        if k not in self.m:
            return
        if self.m[7] and k != 7 and f != "a protected write takes effect":
            if f == "tells of an ignored write":
                self.out_words.append(k << 8 | b)
            return
        self.m[k] = b if f == "control keeps all its bits" else kept(k, b)
        if f == "waits for its host":
            while len(self.me.tx) >= 2:
                yield 0, self.t + 20
            self.me.tx.append(k << 8 | b)
        elif f == "tells only the first byte" and len(self.out_words) or f == "tells nothing":
            pass
        elif f == "drops a word when two are unread" and len(self.out_words) + len(self.me.tx) >= 2:
            pass
        else:
            self.out_words.append(k << 8 | b)
        return
        yield

    def edge(self, level, always=False):
        """SCLK reaches the level: True. CE falls first: False."""
        while True:
            if not self.level(CE) and not always:
                return False
            if self.level(SCLK) == level:
                return True
            yield 1 << CE | 1 << SCLK, self.t + 10 ** 9

    def take(self, n, always=False):
        v = 0
        for i in range(n):
            if not (yield from self.edge(0, always)) or not (yield from self.edge(1, always)):
                return v, i
            if self.f == "looks at IO late":
                yield from self.wait(0.5)
            v |= self.level(IO) << i
        return v, n

    def script(self):
        f = self.f
        while True:
            if f != "counts clocks without CE":
                yield from self.until(CE, 1)
            c, n = yield from self.take(8, f == "counts clocks without CE")
            if n < 8:
                continue
            ram, reg, ok = c >> 6 & 1, c >> 1 & 31, c >> 7 or f == "bit 7 does not matter"
            base, size = (32, 31) if ram else (0, 8)
            if c & 1:
                yield from self.read(base, size, reg)
                continue
            data = []
            while True:
                b, n = yield from self.take(8)
                if n < 8:
                    if f == "a byte cut short counts" and n:
                        data.append(b)
                    break
                data.append(b)
            if not ok:
                continue
            if reg == 31:
                if f == "a burst writes in the wrong order":
                    data.reverse()
                if not ram and len(data) < 8 and f != "a partial clock burst takes effect" or ram and f == "only a full RAM burst counts" and len(data) < 31:
                    continue
                shut = self.m[7]
                if f == "a burst clears the protection" and not ram and len(data) >= 8:
                    self.m[7] = kept(7, data[7])
                if shut and not ram and f != "a protected write takes effect":
                    continue
                for i, b in enumerate(data[:size]):
                    yield from self.put(base + i, b)
                if f == "a clock burst reaches the trickle charger" and not ram and len(data) >= 8:
                    self.m[8] = data[7]
            elif data:
                yield from self.put(base + reg, data[-1] if f == "takes the last byte of too many" else data[0])

    def read(self, base, size, reg):
        f, k = self.f, 0
        if f == "drives IO before the fall":
            self.drive(IO, HIGH)
            yield from self.wait(0.2)
        while (yield from self.edge(0)):
            yield from self.wait({"a bit valid 1.2 us after the fall": 1.2, "a bit valid 0.9 us after the fall": 0.9, "answers in 0.75 us": 0.75}.get(f, 0.4))
            i = k // 8
            if i and reg != 31 and f == "does not repeat the byte":
                v = 0
            else:
                i = i % size if reg == 31 else reg
                i = size - 1 - i if f == "a burst reads in the wrong order" and reg == 31 else i
                v = self.m.get(base + i, 0)
            b = v >> (7 - k % 8 if f == "sends the highest bit first" else k % 8) & 1
            if not self.level(CE) and f != "a bit begins after CE fell":
                break
            self.drive(IO, b)
            if not (yield from self.edge(1)):
                break
            if f == "lets go while SCLK is high":
                yield from self.wait(0.25)
                self.drive(IO, FREE)
            if f == "changes at the rise":
                yield from self.wait(0.3)
                self.drive(IO, v >> (k + 1) % 8 & 1)
            k += 1
        yield from self.wait({"IO still driven 3 us after CE fell": 3, "lets go 1.9 us after CE": 1.9}.get(f, 0.2))
        self.drive(IO, FREE)
        yield 0, self.t + 1


_A, _B, _P, _L = "the brief's exchanges", "bursts of all lengths that matter", "write protection", "500 kHz, each time at its limit"
_X, _D, _Y = "20 clocks too many", "500 kHz, data right only at the edge", "CE dropped in a byte"
CONTROLS = [
    # the violations the brief lists
    ("a bit valid 1.2 us after the fall", _A, "late bit"), ("a protected write takes effect", _A, "data"),
    ("a partial clock burst takes effect", "a clock burst of 5 bytes", "data"), ("IO still driven 3 us after CE fell", _A, "letting go"),
    ("a burst reads in the wrong order", _B, "data"), ("a burst writes in the wrong order", _B, "data"),
    # and our own
    ("a bit valid 1.2 us after the fall", _L, "data"), ("a bit valid 0.9 us after the fall", _L, "late bit"), ("a protected write takes effect", _P, "data"),
    ("sends the highest bit first", _A, "data"), ("does not repeat the byte", _X, "data"), ("takes the last byte of too many", _X, "data"),
    ("a byte cut short counts", _Y, "data"), ("only a full RAM burst counts", _A, "data"), ("a burst clears the protection", _P, "data"),
    ("a clock burst reaches the trickle charger", _B, "data"), ("control keeps all its bits", _P, "data"),
    ("our host is refused by the protection", _P, "data"), ("register 12 is register 4", "an unused register", "data"),
    ("bit 7 does not matter", "a command with bit 7 = 0", "data"), ("counts clocks without CE", "clocks while CE is low", "data"),
    ("counts clocks without CE", "CE dropped in a command", "data"), ("looks at IO late", _D, "data"), ("drives IO before the fall", _A, "turn"),
    ("changes at the rise", _A, "late bit"), ("tells nothing", _A, "told"), ("tells only the first byte", _B, "told"),
    ("tells of an ignored write", _P, "told"), ("waits for its host", "our host takes no words", "data"),
    ("waits for its host", "our host takes no words for a while", "data")]
LEGAL = ["answers in 0.75 us", "lets go while SCLK is high", "lets go 1.9 us after CE", "a bit begins after CE fell", "drops a word when two are unread"]


def reference(name, fault=None, cut=1.0):
    scope, host, _, verdict, ticks = setup(name, {"CLK_KHZ": 40000})
    host.machine = Dev(25, fault)
    host.machine.run(scope, int(ticks * cut))
    return verdict()
