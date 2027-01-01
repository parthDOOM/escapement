"""Checker for a master of Microchip's UNI/O bus (brief: ../briefs/unio.md).

Sources: UNI/O Bus Specification DS22076D (bits, acknowledge, start header, hold, table 12-2) and the 11AAXXX/11LCXXX
datasheet DS22067J (instructions, status, pages of 16 bytes). Our slaves are such EEPROMs, which take their bit period from
the header and their phase from each MAK, as the specification says.

How we read what the brief leaves open:
- Each edge of the master is within one tick of its place, counted from the rise that ends the header's low pulse, and after
  a hold from the rise of the MAK that ends it. In its own bits the master drives both levels.
- A standby pulse is the time the line has been high when the header begins. The 10 us between two good commands count from
  the end of the SAK bit.
- The slave's edges are off by up to 0.24 of a bit here. At 0.25 the edge at the start of a bit and the one in its middle can
  fall together, and nobody could tell the bit.
- A slave whose read bit has no transition is lost: it sends nothing more, no SAK either. The master still ends the byte
  with its MAK bit. What it tells of that byte's data is not judged.
- A dropped byte comes back with [9] = 1 and [8] = 0. Its [7:0] may be the byte or 0, and for a byte to read anything.
- A hold is right only while the next word is not there, or while our host leaves two words unread.

Corrected once, after the first score, which was made with unio_v1.py. A run was too short for a master that waits for two
standby pulses where an error and our host's wish for one meet, which the brief allows. And "our host late by a bit or
less" is new: how late our host is had been counted from the answers it gets, and a master that gives them only in a hold or
at the end was never asked for a short one. No rule has changed."""
import random

from bench import FREE, HIGH, LOW, Host, Party, Reference, Scope, Verdict, at
from seeds import seed

PROGRAM = "unio.asm"
SCIO = 0
READ, WRITE, WREN, WRDI, RDSR = 0x03, 0x6C, 0x96, 0x91, 0x05
SIZE, PAGE = 512, 16


def content(addr):
    return [(i * 29 ^ i >> 3 ^ addr) & 255 for i in range(SIZE)]


class Lost(Exception):
    """The slave goes idle until a standby pulse."""


class Eeprom(Party):
    """`shift`: how far its edges are off, in bits: a function of the edge's number. `quits`: {command: (byte, bit)}: in that
    command, the first being 0, it is lost at that byte, for a byte it sends at that bit. `cycle`: us that a write takes."""

    def __init__(self, ns, pin, addr=0xA0, shift=None, quits=None, cycle=1500):
        super().__init__(ns)
        self.pin, self.addr, self.quits, self.cycle = pin, addr, quits or {}, cycle
        self.shift = {None: lambda k: 0, "late": lambda k: 0.24, "early": lambda k: -0.24, "both": lambda k: 0.24 if k % 2 else -0.24,
                      "mixed": lambda k: (-0.24, 0.1, 0.24, -0.1, 0.0)[k * 7 % 5]}[shift]
        self.mem, self.wel, self.busy, self.n, self.edge, self.writes = content(addr), 0, -1, -1, 0, False
        self.seen = []                                          # commands it has answered to the end
        self.line, self.moved = 0xFF, 0                         # the pins as last seen, and when the line last changed

    def step(self, t, bus):
        if (bus ^ self.line) >> self.pin & 1:
            self.line, self.moved = bus, t
        return super().step(t, bus)

    def till(self, x):
        if round(x) > self.t:
            yield 0, round(x)

    def look(self, x):
        """The level at tick x."""
        yield from self.till(x + 1)
        return self.level(self.pin)

    def standby(self):
        """Until the line has been high for 600 us."""
        while True:
            yield from self.until(self.pin, 1)
            left = 599.5 - (self.t - self.moved) * self.ns / 1000     # it counts from the rise, whatever it did meanwhile
            if left <= 0 or not (yield from self.until(self.pin, 0, left)):
                return

    def header(self):
        yield from self.until(self.pin, 0)
        t = self.t
        yield from self.until(self.pin, 1)
        if (self.t - t) * self.ns < 4990:
            raise Lost
        first = None
        for i in range(8):
            if not (yield from self.until(self.pin, i % 2, 160)):
                raise Lost
            first = first or self.t
            last = self.t
        self.te = (last - first) / 7
        self.start = last - 1 + self.te / 2                     # the next bit begins
        if not (yield from self.ack(answer=False)):
            raise Lost

    def byte(self):
        v = 0
        for i in range(8):
            a = yield from self.look(self.start + (i + 0.25) * self.te)
            b = yield from self.look(self.start + (i + 0.75) * self.te)
            if a == b:
                raise Lost
            v = v << 1 | b
        self.start += 8 * self.te
        return v

    def ack(self, answer=True):
        """The master's bit and ours. True for a MAK."""
        first = yield from self.look(self.start + 0.25 * self.te)
        t = self.t
        if not (yield from self.until(self.pin, 1 - first, 20000)):
            raise Lost
        middle = self.t - 1
        if first and self.t - t > self.te / 2:
            raise Lost
        self.start = middle + self.te / 2
        if answer:
            yield from self.put(1, True)
            yield from self.let_go()
        self.start += self.te
        return not first

    def put(self, bit, begins=False):
        """One bit from `start`, which is not moved. Its edges are off as `shift` says, but never before we may drive."""
        off = lambda: self.te * self.shift(self._count())
        a, b = self.start + off(), self.start + self.te / 2 + off()
        yield from self.till(max(a, self.start + 2) if begins else a)
        self.pull(self.pin, 1 - bit)
        yield from self.till(b)
        self.pull(self.pin, bit)

    def _count(self):
        self.edge += 1
        return self.edge

    def let_go(self):
        yield from self.till(self.start + self.te - 2)
        self.pull(self.pin, FREE)

    def send(self, v, lost_at=None):
        for i in range(8):
            if i == lost_at:
                self.pull(self.pin, FREE)
                raise Lost
            yield from self.put(v >> (7 - i) & 1, i == 0)
            if i < 7:
                self.start += self.te
        yield from self.let_go()
        self.start += self.te

    def script(self):
        ready = False
        while True:
            try:
                if not ready:
                    yield from self.standby()
                ready = False
                yield from self.header()
                self.n += 1
                yield from self.command(self.quits.get(self.n, (99, None)))
                ready = True
                self.seen.append(self.n)
            except Lost:
                self.pull(self.pin, FREE)

    def command(self, quits):
        k, got, data, mine = 0, [], None, False
        while True:
            if mine:
                yield from self.send(next(data), quits[1] if quits[0] == k else None)
            else:
                got.append((yield from self.byte()))
                if k == 0 and got[0] != self.addr or quits[0] == k:
                    raise Lost
                working = self.t < self.busy
                if k == 1 and (got[1] not in (READ, WRITE, WREN, WRDI, RDSR) or working and got[1] in (READ, WRITE)):
                    raise Lost
            if quits[0] == k and mine:
                raise Lost
            more = yield from self.ack()
            if not more:
                self.end(got)
                return
            if k == 1 and got[1] == RDSR:
                mine, data = True, self.status()
            elif k == 1 and got[1] in (WREN, WRDI):
                raise Lost
            elif k == 3 and got[1] == READ:
                mine, data = True, self.cells((got[2] << 8 | got[3]) % SIZE)
            k += 1

    def status(self):
        while True:
            self.written()
            yield (self.t < self.busy) | self.wel << 1

    def cells(self, a):
        while True:
            yield self.mem[a]
            a = (a + 1) % SIZE

    def end(self, got):
        self.written()
        if len(got) < 2:
            return
        if got[1] in (WREN, WRDI):
            self.wel = int(got[1] == WREN)
        elif got[1] == WRITE and len(got) > 4 and self.wel:
            a = (got[2] << 8 | got[3]) % SIZE
            for i, b in enumerate(got[4:]):
                self.mem[a & -PAGE | a + i & PAGE - 1] = b
            self.busy, self.writes = self.t + self.ticks(self.cycle), True

    def written(self):
        """The write enable latch is cleared when the write is complete."""
        if self.writes and self.t >= self.busy:
            self.wel, self.writes = 0, False


class Watch(Party):
    """Notes when the first bit of each header begins that comes after a standby pulse."""

    def __init__(self, ns, pin):
        super().__init__(ns)
        self.pin, self.begun = pin, []

    def script(self):
        while True:
            yield from self.until(self.pin, 1)
            if (yield from self.until(self.pin, 0, 550)):
                continue
            yield from self.until(self.pin, 0)
            yield from self.until(self.pin, 1)
            self.begun.append(self.t - 1)


# ---- a play: ("gap", us) and ("c", bytes, to read, {...}), a command. Options: standby: [11] is set; want: the bytes read, None
# for any; fail: the byte that gets no SAK; late: {byte: us by which our host's word for it comes
# after the master needs it, which is at the MAK bit before}; at_once: the next words follow
# without waiting for the answers; short: (byte, bits), its word comes so many bits after the MAK bit before it has begun, as
# seen on the line, in a play in which every command has a standby pulse

def words(item):
    _, out, n, o = item
    k = len(out) + n
    return [(out[i] if i < len(out) else 0) | (i == 0) << 8 | (i == k - 1) << 9 | (i >= len(out)) << 10 |
            (i == 0 and o.get("standby", False)) << 11 for i in range(k)]


def talk(play, khz, te, watch):
    def script(h):
        due = commands = 0
        for item in play:
            if item[0] == "gap":
                yield from h.pause(int(item[1] * khz / 1000))
                continue
            commands += 1
            for i, w in enumerate(words(item)):
                if i == item[3].get("short", (None,))[0]:
                    while len(watch.begun) < commands:
                        yield
                    while h.t < watch.begun[-1] + (8 + 10 * i + item[3]["short"][1]) * te * khz / 1000:
                        yield
                if i in item[3].get("late", {}):
                    # the byte before this one begins when the one before that has been told, or after the header
                    while len(h.words) < due - 1:
                        yield
                    wait = 8 * te + item[3]["late"][i] + (10 * te + (620 if item[3].get("standby") else 15) if i == 1 else 0)
                    yield from h.pause(int((wait if i else item[3]["late"][i]) * khz / 1000))
                yield from h.push(w)
                due += 1
            while not item[3].get("at_once") and len(h.words) < due:
                yield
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


class Wrong(Exception):
    """The wire went wrong in a way after which nothing more can be told from it."""


class Judge:
    def __init__(self, scope, host, khz, pin, play, te, planned):
        self.scope, self.host, self.play, self.te, self.us = scope, host, [i for i in play if i[0] == "c"], te, khz / 1000
        self.v, self.end, self.cut = Verdict(), scope.t, scope.t < planned - 2
        self.own, self.level, self.late = scope.drives[pin], scope.levels[pin], host.deaf[1] > 0

    def run(self):
        v = self.v
        if self.cut:
            v.lacks("the run was cut short")
        if self.scope.contention:
            v.broke("turn", self.scope.contention[0][0], "SCIO driven by both ends")
        self.told, self.given = [], [t for t, _, _ in self.host.log]
        self.i, self.over, self.error, self.n = 1, 0, False, 0       # the next change of our drive, the end of the last command
        try:
            for item in self.play:
                self.command(item)
            while self.i < len(self.own):
                if self.own[self.i][1] == LOW:
                    v.broke("stop", self.own[self.i][0], "SCIO pulled low after the last command")
                    break
                self.i += 1
        except Wrong as e:
            if e.args:
                v.broke(*e.args)
        except IndexError:
            if not self.cut:
                v.broke("no answer", self.end, f"after {v.counts.get('commands', 0)} of {len(self.play)} commands")
        if not self.cut:
            self.words()
        return v

    def change(self, state, due, rule, what):
        """The next change of the drive is to `state`, within a tick of `due`. Returns its tick."""
        t, s = self.own[self.i]
        if s != state:
            raise Wrong("turn" if FREE in (s, state) else rule, t, f"{what}: {('pulled low', 'driven high', 'let go')[s]}, where "
                        f"{('low', 'high', 'a free line')[state]} is due")
        if abs(t - due) > 1 + 1e-6:
            raise Wrong("turn" if state == FREE else "edge", t, f"{what}: {(t - due) / self.te:+.3f} bits off, {(t - due) / self.us:+.2f} us")
        self.i += 1
        return t

    def still(self, until, what, rule="edge"):
        """Nothing changes before `until`."""
        if self.i < len(self.own) and self.own[self.i][0] < until - 1 - 1e-6:
            t, s = self.own[self.i]
            raise Wrong("turn" if self.state() == FREE or s == FREE else rule, t, f"{what}: {('pulled low', 'driven high', 'let go')[s]}")
        if self.i >= len(self.own) and until > self.end:
            raise IndexError

    def state(self):
        return self.own[self.i - 1][1]

    def half(self, t, level, what, rule="edge"):
        """A half bit of ours that begins at t."""
        self.still(t, what, rule)
        if self.state() != level:
            self.change(level, t, rule, what)

    def bit(self, b, what, rule="edge"):
        self.half(self.start, 1 - b, what, rule)
        self.half(self.start + self.te / 2, b, what, rule)
        self.start += self.te

    def theirs(self, n, what):
        """n bits in which the line is not ours."""
        self.still(self.start, what)
        if self.state() != FREE:
            self.change(FREE, self.start, "turn", what)
        self.start += n * self.te
        if self.start > self.end:
            raise IndexError
        self.still(self.start, what, "turn")

    def command(self, item):
        v, te, us = self.v, self.te, self.us
        _, out, n, o = item
        k, fail = len(out) + n, o.get("fail", 99)
        while self.own[self.i][1] != LOW:                            # at rest the master may drive high or let go
            self.i += 1
        t = self.own[self.i][0]
        name = " ".join(f"{b:02X}" for b in out[:4])
        if t < self.over + 1:
            raise Wrong("stop", t, "SCIO pulled low before the last command was over")
        rises = [x for x, l in self.level if l and x < t]
        high = (t - max(rises[-1], 0)) / us
        if (o.get("standby") or self.error) and high < 600:
            v.broke("standby", t, f"SCIO was high for {high:.1f} us before {name}")
        if self.over and (t - self.over) / us < 10:
            v.broke("standby", t, f"{(t - self.over) / us:.1f} us after the command before {name}")
        self.i += 1
        r, s = self.own[self.i]
        if s != HIGH:
            raise Wrong("turn", r, "let go in the header")
        if (r - t) / us < 5:
            v.broke("header", r, f"low for {(r - t) / us:.2f} us")
        self.i += 1
        self.start = r
        for i in range(8):
            self.bit(i % 2, f"bit {i} of the header before {name}")
        self.bit(1, f"the MAK after the header before {name}", "MAK")
        self.theirs(1, f"the bit after the header before {name}")
        given = self.given[self.n:self.n + k]
        for j in range(k):
            what = f"byte {j} of {name}"
            if j < len(out):
                for i in range(7, -1, -1):
                    self.bit(out[j] >> i & 1, what)
            else:
                self.theirs(8, what)
            self.ack(j == k - 1, given[j + 1] if j + 1 < len(given) else self.end, f"the MAK bit after {what}")
            self.theirs(1, f"the SAK bit after {what}")
            sak = j != fail
            want = out[j] if j < len(out) else None if not sak else o["want"][j - len(out)]
            self.told.append((want, sak << 8))
            if not sak:
                break
        self.told += [(out[i] if i < len(out) else None, 1 << 9) for i in range(j + 1, k)]
        self.n += k
        self.over, self.error = self.start, j == fail
        v.count("commands")
        v.count("bytes", j + 1)
        if self.error:
            v.count("without SAK")

    def ack(self, last, given, what):
        te = self.te
        if last:
            return self.bit(0, what, "MAK")
        s = self.start
        self.half(s, LOW, what, "MAK")
        t, x = self.own[self.i]
        if x == HIGH and t - s > te / 2 + 1 + 1e-6:
            if t - s < 1.5 * te - 1:
                raise Wrong("hold", t, f"{what}: low for {(t - s) / te:.2f} bits")
            if given < s - 2 * te and not self.late:
                self.v.broke("hold", s, f"{what}: held, though the next word had been there for {(s - given) / self.us:.0f} us")
            self.v.count("holds")
            self.i += 1
            self.start = t + te / 2
            return
        self.half(s + te / 2, HIGH, what, "MAK")
        self.start += te

    def words(self):
        got, told = self.host.words, self.told
        if len(got) != len(told):
            return self.v.broke("told", self.end, f"{len(got)} words for {len(told)} bytes")
        for i, (g, (want, flags)) in enumerate(zip(got, told)):
            data = g & 255
            if g >> 8 << 8 != flags or want is not None and data != want and not (flags >> 9 and data == 0):
                return self.v.broke("told", self.end, f"word {i} is {g:03X}, where {flags | (want or 0):03X}{'' if want is not None else ' and any data'} is due")


# ---- the cases

class Book:
    """Writes a play and keeps what the EEPROM should hold."""

    def __init__(self, addr=0xA0):
        self.addr, self.mem, self.items, self.new = addr, {a: content(a) for a in (0xA0, 0xA1)}, [], True

    def c(self, out, n=0, **o):
        if self.new:
            o["standby"] = True
        self.new = False
        self.items.append(("c", [self.addr] + out, n, o))
        return self

    def to(self, addr):
        self.new |= addr != self.addr
        self.addr = addr
        return self

    def gap(self, us):
        self.items.append(("gap", us))
        return self

    def read(self, a, n, **o):
        return self.c([READ, a >> 8, a & 255], n, want=[self.mem[self.addr][(a + i) % SIZE] for i in range(n)], **o)

    def wren(self, **o):
        return self.c([WREN], **o)

    def write(self, a, data, **o):
        if "fail" not in o:
            for i, b in enumerate(data):
                self.mem[self.addr][a & -PAGE | a + i & PAGE - 1] = b
        return self.c([WRITE, a >> 8, a & 255, *data], **o)

    def status(self, *want, **o):
        return self.c([RDSR], len(want), want=list(want), **o)


def _brief():
    return (Book().read(0x10, 2).wren().status(2).write(0x10, [0x5A, 0xC3, 0x00, 0xFF]).status(3, 3, at_once=True).gap(1700)
            .status(0).read(0x0F, 5))


def _quick():
    b = Book().read(0x1FE, 4, at_once=True).wren(at_once=True).read(0x55, 1, at_once=True)
    return b.status(2, 2, at_once=True).c([WRDI], at_once=True).status(0)


def _page():
    return Book().wren().write(0x38, [0xA0 ^ i * 17 & 255 for i in range(16)]).gap(1700).read(0x30, 16)


def _two():
    return Book().read(0x20, 2).to(0xA1).read(0x20, 2).wren().to(0xA0).status(0).to(0xA1).status(2).write(0x21, [0x77]).gap(1700).read(0x20, 3)


def _late():
    b = Book().read(0x10, 3, late={1: 300, 5: 300}).wren(late={1: 300}).write(0x40, [1, 2, 3], late={2: 4, 5: 300, 6: 1000})
    return b.gap(1700).read(0x40, 3, late={0: 300, 4: 25, 6: 70})


def _gone():
    return Book(0xA5).c([READ, 0, 0], 2, fail=0).to(0xA0).read(0x10, 2).to(0xA4).c([], fail=0).to(0xA0).read(0x12, 1)


def _stops():
    b = Book().read(0x10, 2).wren().write(0x50, [1, 2, 3, 4], fail=5).read(0x50, 2)                  # commands 2, 4 and 6
    return b.c([READ, 0, 0x10], 2, fail=1).read(0x10, 2).c([READ, 0, 0x11], 1, fail=3, late={3: 200}).read(0x11, 1)


def _bit():
    b = Book().c([READ, 0, 0x10], 3, want=[content(0xA0)[0x10], None, None], fail=5).read(0x10, 3)      # commands 0 and 2
    return b.c([READ, 0, 0x20], 1, want=[None], fail=4).read(0x20, 2)


def _busy():
    b = Book().wren().write(0x60, [0x99, 0x66]).c([READ, 0, 0x60], 2, fail=1).status(3).c([READ, 0, 0x60], 1, fail=1).status(3, 3)
    return b.gap(5200).status(0).read(0x60, 2)


def _short():
    b = Book()
    for i, late in ((1, 0.1), (2, 0.3), (3, 0.6), (4, 0.9), (1, 1.1), (5, 1.4), (3, 2.0)):
        b.read(0x10 + i, 3, standby=True, short=(i, late))
    return b


def _random(rng):
    r, b = random.Random(rng), Book()
    for _ in range(5):
        what, a, n = r.choice(["read", "read", "write", "write", "gone", "status", "other"]), r.randrange(SIZE), r.randrange(1, 7)
        k = 4 + n
        o = {"late": {r.randrange(1, k): r.choice([30, 120, 300])}} if r.random() < 0.4 else {"at_once": True} if r.random() < 0.3 else {}
        if what == "read":
            b.read(a, n, **o)
        elif what == "write":
            b.wren().write(a, [r.randrange(256) for _ in range(n)], **o).gap(1700).read(a & -PAGE, r.randrange(1, 5))
        elif what == "gone":
            here = b.addr
            b.to(r.choice([0xA2, 0xA7, 0x50, 0xAF])).c([READ, 0, r.randrange(256)][:r.randrange(4)], fail=0).to(here)
        elif what == "status":
            b.status(*[0] * r.randrange(1, 4), **({"at_once": True} if "at_once" in o else {}))
        else:
            b.to(0xA1 if b.addr == 0xA0 else 0xA0).read(a, n, **o)
    return b


TWO = [dict(addr=0xA0), dict(addr=0xA1)]
CASES = {       # what it stands for, the play, the slaves, and when our own host takes no words (us)
    "the brief's exchanges": ("exchange", _brief().items, [{}], None),
    "one status byte": ("exchange", Book().status(0).items, [{}], None),
    "commands 10 us apart": ("exchange", _quick().items, [{}], None),
    "a page of 16 bytes": ("exchange", _page().items, [{}], None),
    "two devices": ("exchange", _two().items, TWO, None),
    "the slave's edges 0.24 of a bit late": ("limit", _brief().items, [dict(shift="late")], None),
    "the slave's edges 0.24 of a bit early": ("limit", _brief().items, [dict(shift="early")], None),
    "the slave's edges early and late in turn": ("limit", _brief().items, [dict(shift="both")], None),
    "the slave's edges here and there": ("limit", _page().items, [dict(shift="mixed")], None),
    "no device at the address": ("bad peer", _gone().items, [{}], None),
    "a device that stops answering after a byte": ("bad peer", _stops().items, [dict(quits={2: (5, None), 4: (1, None), 6: (3, None)})], None),
    "a read bit without a transition": ("bad peer", _bit().items, [dict(quits={0: (5, 3), 2: (4, 0)})], None),
    "a busy EEPROM": ("bad peer", _busy().items, [dict(cycle=8000)], None),
    "our host late with a byte": ("bad peer", _late().items, [{}], None),
    "our host late by a bit or less": ("bad peer", _short().items, [{}], None),
    "our host late in reading": ("bad peer", Book().read(0x10, 8).read(0x33, 2).items, [{}], (900, 2400)),
}
_rng = random.Random(seed("unio"))
for _i in range(20):
    _shift = _rng.choice([None, "late", "early", "both", "mixed"])
    CASES[f"random {_i + 1}"] = ("random", _random(_rng.getrandbits(64)).items, [dict(x, shift=_shift) for x in TWO], None)

BUILDS = [{"CLK_KHZ": 25000}, {"CLK_KHZ": 50000}, {"CLK_KHZ": 33333}, {"CLK_KHZ": 25000, "CTX": 3, "PIN_SCIO": 6}, {"CLK_KHZ": 25000, "BIT_KHZ": 100},
          {"CLK_KHZ": 33333, "BIT_KHZ": 37}, {"CLK_KHZ": 25000, "BIT_KHZ": 10}]
_named = [c for c in list(CASES)[1:] if not c.startswith("random")]
EXTRA = [(c, b) for c in _named for b in BUILDS[2:5:2]] + [(f"random {i + 1}", BUILDS[1 + i % 5]) for i in range(20)]
NOT_ON_RTL = ("our host late in reading",)          # the co-simulation's host takes words at a fixed pace or never


def length(play, te):
    us = 300
    for i in play:
        if i[0] == "gap":
            us += i[1]
        else:
            us += 1300 + te * (11 + 10 * (len(i[1]) + i[2])) + sum(x + 2 * te + 700 for x in i[3].get("late", {}).values())
    return us


def setup(name, equ):
    khz, pin, te = equ["CLK_KHZ"], equ.get("PIN_SCIO", SCIO), 1000 / equ.get("BIT_KHZ", 50)
    _, play, slaves, deaf = CASES[name]
    # at another bit rate a write has to outlast the commands that find it busy, and the pauses for it stay long enough
    slaves = [Eeprom(1e6 / khz, pin, **dict(x, cycle=x.get("cycle", 1500) * max(1, te / 20))) for x in slaves]
    play = [("gap", i[1] * max(1, te / 20)) if i[0] == "gap" else i for i in play]
    watch = Watch(1e6 / khz, pin)
    host = Ours(talk(play, khz, te, watch), equ.get("CTX", 0), max(4, khz // 200 & -4))
    if deaf:
        host.deaf = tuple(x * khz / 1000 for x in deaf)
    scope = Scope(*slaves, watch, host)
    ticks = int((length(play, te) + (deaf[1] - deaf[0] if deaf else 0)) * khz / 1000)
    return scope, host, slaves, (lambda: Judge(scope, host, khz, pin, play, te * khz / 1000, ticks).run()), ticks


chip = setup


def plan(name):
    kind, play, slaves, deaf = CASES[name]
    return repr((name, kind, play, slaves, deaf))


# ---- the checker's own controls: a master written in Python, right or with one fault, at 10 MHz and 50 kHz

class Dev(Reference):
    def __init__(self, ns, fault=None):
        super().__init__(ns)
        self.f, self.te = fault, 20000 / ns * (1.01 if fault == "bits 1% long" else 1)
        self.count = self.start = 0

    def till(self, x):
        if round(x) > self.t:
            yield 0, round(x)

    def bit(self, b):
        self.count += 1
        off = self.te / 10 if self.f == "a transition 0.1 of a bit late" and self.count == 30 else 0
        yield from self.till(self.start)
        self.drive(SCIO, 1 - b)
        yield from self.till(self.start + self.te / 2 + off)
        self.drive(SCIO, FREE if b and self.f == "lets the pull-up make its highs" else b)
        self.start += self.te

    def theirs(self, driven=False):
        """One bit of the slave's: 0, 1, or None for no transition."""
        early = 0.4 if self.f == "looks at 0.4 of a bit" else 0.25
        yield from self.till(self.start)
        self.drive(SCIO, HIGH if driven else FREE)
        yield from self.till(self.start + early * self.te)
        self.drive(SCIO, FREE)
        a = self.level(SCIO)
        yield from self.till(self.start + 0.75 * self.te)
        b = self.level(SCIO)
        self.start += self.te
        return None if a == b else b

    def word(self):
        return self.me.rx.pop(0) if self.me.rx else None

    def script(self):
        f, error = self.f, False
        yield 0, 20
        while True:
            w = yield from self.take()
            t = max(self.t, self.start)
            if error and f != "no standby pulse after an error" or w >> 11 & 1:
                t += self.ticks({"a standby pulse of 500 us": 500, "a standby pulse of 595 us": 595, "a standby pulse of 2 ms": 2000}.get(f, 602))
            else:
                t += self.ticks({"8 us between commands": 5}.get(f, 11))
            error = False
            yield from self.till(t)
            self.drive(SCIO, LOW)
            yield from self.wait({"a header of 4 us": 4, "a header of 50 us": 50}.get(f, 6))
            self.start = self.t
            for i in range(8):
                yield from self.bit(i % 2)
            yield from self.bit(1)
            sak = yield from self.theirs()
            if f == "wants a SAK after the header" and not sak:
                self.me.tx.append(w & 255)
                continue
            while True:
                v, last = 0, w >> 9 & 1
                for i in range(8):
                    if w >> 10 & 1:
                        b = yield from self.theirs()
                        v = v << 1 | (b or 0)
                    else:
                        yield from self.bit(w >> (i if f == "the lowest bit first" else 7 - i) & 1)
                        v = w & 255
                nxt = None
                if last:
                    yield from self.bit(int(f == "a MAK after the last byte"))
                else:
                    yield from self.till(self.start)
                    self.drive(SCIO, LOW)
                    nxt = self.word()
                    if nxt is None or len(self.me.tx) >= 2 or f == "holds though the word is there":
                        t = self.t
                        while nxt is None:
                            nxt = self.word()
                            yield 0, self.t + 4
                        while len(self.me.tx) >= 2:
                            yield 0, self.t + 4
                        self.start = max(self.t, t + (0.6 if f == "holds for half a bit" else 1.1) * self.te)
                    yield from self.bit(1)
                sak = yield from self.theirs(driven=f == "SCIO driven in a SAK bit")
                flag = 1 if sak or f == "reports a SAK that was not there" else 0
                yield from self.tell(v | flag << 8)
                if f == "goes on without a SAK":
                    sak = 1
                if not sak:
                    error = True
                    while not last:
                        x = nxt if nxt is not None else (yield from self.take())
                        nxt, last = None, x >> 9 & 1
                        if f != "says nothing of dropped bytes":
                            yield from self.tell(x & 255 | (1 << 8 if f == "takes dropped bytes for sent" else 1 << 9))
                if last:
                    break
                w = nxt


_A, _G, _Q, _L = "the brief's exchanges", "no device at the address", "commands 10 us apart", "our host late with a byte"
CONTROLS = [
    # the violations the brief lists
    ("a transition 0.1 of a bit late", _A, "edge"), ("a standby pulse of 500 us", _G, "standby"), ("SCIO driven in a SAK bit", _A, "turn"),
    ("a MAK after the last byte", _A, "MAK"), ("reports a SAK that was not there", _G, "told"),
    # and our own
    ("a standby pulse of 595 us", _A, "standby"), ("no standby pulse after an error", "a device that stops answering after a byte", "standby"),
    ("8 us between commands", _Q, "standby"), ("a header of 4 us", _A, "header"), ("bits 1% long", _A, "edge"), ("the lowest bit first", _A, "edge"),
    ("lets the pull-up make its highs", _A, "turn"), ("looks at 0.4 of a bit", "the slave's edges 0.24 of a bit early", "told"),
    ("wants a SAK after the header", _A, "edge"), ("holds for half a bit", _L, "hold"), ("holds for half a bit", "our host late by a bit or less", "hold"), ("holds though the word is there", _A, "hold"),
    ("goes on without a SAK", _G, "standby"), ("says nothing of dropped bytes", _G, "no answer"), ("takes dropped bytes for sent", _G, "told")]
LEGAL = ["a standby pulse of 2 ms", "a header of 50 us"]


def reference(name, fault=None, cut=1.0):
    scope, host, _, verdict, ticks = setup(name, {"CLK_KHZ": 10000})
    host.machine = Dev(100, fault)
    host.machine.run(scope, int(ticks * cut) + (100000 if fault in LEGAL else 0))
    return verdict()
