"""Checker for the device end of an Apple Desktop Bus (brief: ../briefs/adb.md).

Sources: Microchip AN591 (1994), with its figure 3 for the bits, and Inside Macintosh: Devices, chapter 5. A bit is 100 us,
low 35 for a 1 and 65 for a 0; attention 800 us, sync 70; an answer starts 160 to 240 us after the line rises at the end of
the command's stop bit; a service request holds the line for 300 us from the start of that stop bit; 2.8 ms low is a reset.

How we read what the brief leaves open:
- Each low and each high of an answer is within 1% of its length. The end of a service request is counted from an edge the
  device receives, so it is within 28 ticks. The start of an answer has the brief's range and nothing more.
- A device has data from the moment its host has pushed the word. If that happens during a command, either is right.
- A reset command drops the data, so whether a request still goes out on that command's own stop bit is left open.
- A device that is moved to the address it has may tell its host or not.
- A line that someone else pulls low before the answer starts is a collision too (AN591, page 7), and the device stays off.
- Talk 1 and 2, listen 0 and 1 and the reserved commands are not tried."""
import random

from bench import FREE, HIGH, LOW, Host, Party, Reference, Scope, Verdict, at
from seeds import seed

PROGRAM = "adb.asm"
PIN, ADDR, HID = 0, 3, 1
TALK, LISTEN = 3, 2
CLASH = 10                     # us the line stays low after the device let go: a collision, and no slow edge


class Event:
    def __init__(self, kind, start, **k):
        self.kind, self.start, self.end, self.stop = kind, start, None, None
        self.__dict__.update(k)


class Bus(Party):
    """The host of the bus, and at times another device on it. `play` is a list of
    ("gap", us), ("word", w): our own host is given a word, ("low", us), ("attention",), and
    ("cmd", byte, {...}) with data: what the host sends after a listen; other: what another device answers; srq: another
    device asks for service; cut: only so many bits; clash: a word another device sends at the same time as ours, with
    first: it starts so many us after the line rose, and hold: (bit, us) it holds the line low; late: our own host gets a
    word that many us into the command; turn: us before the next thing."""

    def __init__(self, ns, pin, play, times):
        super().__init__(ns)
        self.pin, self.play, self.want, self.log, self.finished = pin, play, [], [], False
        self.k = dict(dict(attn=800, sync=70, low=1.0, high=1.0, pause=200, jitter=None), **times)
        self.rng = random.Random(self.k["jitter"])

    def to(self, x):
        if round(x) > self.t:
            yield 0, round(x)

    def _off(self):
        return self.rng.uniform(0.97, 1.03) if self.k["jitter"] is not None else 1.0

    def _bits(self, bits, t, host=True):
        u = 1000 / self.ns
        for b in bits:
            lo, hi = (35, 65) if b else (65, 35)
            self.pull(self.pin, LOW)
            t += lo * u * (self.k["low"] * self._off() if host else 1)
            yield from self.to(t)
            self.pull(self.pin, FREE)
            t += hi * u * (self.k["high"] * self._off() if host else 1)
            yield from self.to(t)

    def _clash(self, rise, o):
        """Another device that answers too. It goes by the edges of the line as long as there are any."""
        u, n = 1000 / self.ns, 0
        yield from self.until(self.pin, LOW, o.get("first", 300))
        for b in frame(o["clash"]):
            t0 = self.t
            self.pull(self.pin, LOW)
            held = o["hold"][1] if "hold" in o and o["hold"][0] == n else 35 if b else 65
            yield from self.to(t0 + held * u)
            self.pull(self.pin, FREE)
            if b and held == 35:
                yield from self.to(t0 + 50 * u)
                if not self.level(self.pin):
                    return                       # it gives way
            yield from self.until(self.pin, HIGH, 100)
            n += 1
            yield from self.until(self.pin, LOW, max(1, 100 - (self.t - t0) / u))

    def _command(self, byte, o):
        u, k = 1000 / self.ns, self.k
        e = Event("cut" if "cut" in o else "cmd", self.t, byte=byte, data=None)
        self.log.append(e)
        if "late" in o:
            self.want.append((round(self.t + o["late"][1] * u), o["late"][0]))
        self.pull(self.pin, LOW)
        t = self.t + k["attn"] * u
        yield from self.to(t)
        self.pull(self.pin, FREE)
        t += k["sync"] * u
        yield from self.to(t)
        bits = [byte >> i & 1 for i in range(7, -1, -1)]
        yield from self._bits(bits[:o.get("cut", 8)], t)
        if "cut" in o:
            return e
        e.stop = self.t
        self.pull(self.pin, LOW)
        yield from self.to(self.t + (300 if "srq" in o else 65 * k["low"] * self._off()) * u)
        self.pull(self.pin, FREE)
        yield 0, self.t + 2
        yield from self.until(self.pin, HIGH, 1000)
        rise = self.t
        if "data" in o:
            yield from self.to(rise + k["pause"] * u)
            yield from self._bits(frame(o["data"]), self.t)
            e.data = o["data"]
        elif "other" in o:
            yield from self.to(rise + 200 * u)
            yield from self._bits(frame(o["other"]), self.t, host=False)
        elif "clash" in o:
            yield from self._clash(rise, o)
            yield from self.to(rise + 2150 * u)
        yield from self.to(rise + o.get("turn", 0) * u)
        return e

    def script(self):
        yield from self.wait(300)
        for what, *x in self.play:
            if what == "gap":
                yield from self.wait(x[0])
            elif what == "word":
                self.want.append((self.t, x[0]))
            elif what == "low":
                e = Event("low", self.t, us=x[0])
                self.log.append(e)
                self.pull(self.pin, LOW)
                yield from self.wait(x[0])
                self.pull(self.pin, FREE)
                e.end = self.t
            elif what == "attention":
                e = Event("attention", self.t)
                self.log.append(e)
                self.pull(self.pin, LOW)
                yield from self.wait(self.k["attn"])
                self.pull(self.pin, FREE)
                e.end = self.t
            else:
                e = yield from self._command(*x)
                e.end = self.t
        self.finished = True


def frame(w):
    return [1] + [w >> i & 1 for i in range(15, -1, -1)] + [0]


def length(play):
    """An upper bound in us."""
    us = 300
    for what, *x in play:
        if what in ("gap", "low"):
            us += x[0]
        elif what == "attention":
            us += 824
        elif what == "cmd":
            o = x[1]
            us += 824 + 73 + 825 + 310 + max(o.get("turn", 0), 2160 if {"data", "other", "clash"} & set(o) else 0)
    return us * 1.001 + 1200


class Keeper(Host):
    """Our own host. It gives a word when the play says so and there is room. `deaf`: from, to in us, it takes none."""

    def __init__(self, bus, ctx, poll, khz, deaf=None):
        super().__init__(None, ctx, poll)
        self.bus, self.deaf, self.given = bus, deaf and [x * khz / 1000 for x in deaf], 0
        if deaf and deaf[1] is None or deaf == (0, 1e9):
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


class Judge:
    """Goes through what the host of the bus did, in order, and keeps what a right device would know."""

    def __init__(self, scope, bus, host, khz, pin, addr, hid):
        self.scope, self.bus, self.host, self.us, self.pin = scope, bus, host, khz / 1000, pin
        self.first = (addr, hid)
        self.v, self.lv = Verdict(), scope.levels[pin]
        self.end = scope.t
        self.lows = []
        ch = scope.drives[pin] + [(self.end, None)]
        for (t, s), (t2, _) in zip(ch, ch[1:]):
            if s == LOW:
                self.lows.append((t, t2))
            elif s == HIGH:
                self.v.broke("the line", t, "driven high: it is open drain")

    def next_level(self, t, level):
        """When the line is next at this level, from tick t on."""
        if at(self.lv, t) == level:
            return t
        return next((x for x, l in self.lv if x > t and l == level), None)

    def run(self):
        v, log = self.v, self.bus.log
        self.addr, self.hid, self.enabled, self.met = *self.first, 1, False
        self.queue, self.told = [(t, w) for t, _, w in self.host.log], []
        if not self.bus.finished or not log:
            v.lacks(f"the bus got as far as {len(log)} commands and other events")
        elif not self.host.done:
            v.lacks("our host did not give all its words")
        starts = [e.start for e in log] + [self.end + 1]
        for t, _ in self.lows:
            if not log or t < log[0].start:
                v.broke("out of turn", t, "the line pulled low before any command")
        for e, t1 in zip(log, starts[1:]):
            if e.end is not None and (t1 <= self.end or self.end - e.end > 500 * self.us):
                self.event(e, [x for x in self.lows if e.start <= x[0] < t1], t1)
        if at(self.scope.drives[self.pin], self.end) != FREE:
            v.broke("the line", self.end, "held at the end")
        if not v.missing:
            self.words()
        return v

    def quiet(self, lows, why):
        if lows:
            self.v.broke("out of turn", lows[0][0], f"the line pulled low {why}")

    def reset(self, t):
        self.addr, self.hid, self.enabled, self.met = *self.first, 1, False
        self.queue = [x for x in self.queue if x[0] > t]
        self.told.append((t, 4 << 28, False))
        self.v.count("resets")

    def event(self, e, lows, t1):
        v, us = self.v, self.us
        if e.kind != "cmd":
            self.quiet(lows, {"low": "in a reset", "attention": "after an attention alone", "cut": "in half a command"}[e.kind])
            if e.kind == "low" and e.us >= 2800:
                self.reset(e.end)
            return
        a, c, r = e.byte >> 4, e.byte >> 2 & 3, e.byte & 3
        me, head = a == self.addr, self.queue[0] if self.queue else None
        sure, may = bool(head) and head[0] <= e.start, bool(head) and head[0] < t1
        reset = (c, r) == (0, 0)
        rise = self.next_level(e.stop + 1, HIGH)
        self.quiet([x for x in lows if x[0] < e.stop], "in the host's command")
        ask = [x for x in lows if e.stop <= x[0] < rise]
        rest = [x for x in lows if x[0] >= rise]
        name = f"{e.byte:02X}"
        if ask:
            if reset and may:
                pass
            elif me or not may or not self.enabled:
                v.broke("service request", ask[0][0], f"on {name}: " + ("it was addressed" if me else "it has no data" if not may else
                                                                       "service requests are off"))
            elif abs(ask[0][1] - e.stop - 300 * us) > 28 or len(ask) > 1:
                v.broke("service request", ask[0][1], f"{(ask[0][1] - e.stop) / us:.2f} us on {name}")
            v.count("requests")
        elif sure and self.enabled and not me and not reset:
            v.broke("service request", e.stop, f"none on {name}")
        if me and c == TALK and (r == 3 or r == 0 and may):
            want, mask = (head[1] & 0xFFFF, 0xFFFF) if r == 0 else (0x4000 | self.enabled << 13 | self.hid, 0xF0FF)
            got = self.answer(name, rest, rise, want, mask, r == 3 or sure, t1)
            if r == 3 and got:
                self.met = got == "collided"
            if r == 0 and got == "sent":
                self.queue.pop(0)
                self.told.append((t1, 1 << 28 | want, False))
        else:
            self.quiet(rest, f"after {name}, which it does not answer")
        if reset:
            self.reset(e.end)
        elif me and c == 0 and r == 1:
            if self.queue and self.queue[0][0] <= e.start:
                self.queue.pop(0)
        elif me and c == LISTEN and e.data is not None:
            d = e.data
            if r == 2:
                self.told.append((e.end, 2 << 28 | d, False))
            elif r == 3 and (d & 255 == 0 or d & 255 == 0xFE and not self.met):
                old, self.addr = self.addr, d >> 8 & 15
                if d & 255 == 0:
                    self.enabled = d >> 13 & 1
                self.told.append((e.end, 3 << 28 | self.addr, self.addr == old))
                v.count("moves")

    def answer(self, name, lows, rise, want, mask, sure, t1):
        """An answer as it should be, or given up at a collision: "sent", "collided" or None."""
        v, us = self.v, self.us
        fall = self.next_level(rise, LOW)
        if fall is not None and fall < t1 and (not lows or lows[0][0] > fall + 28):
            if lows:
                v.broke("collision", lows[0][0], f"another device had begun {(lows[0][0] - fall) / us:.1f} us before")
            v.count("collisions")
            return "collided"
        if not lows:
            if sure:
                v.broke("no answer", rise, f"to {name}")
            return None
        start = (lows[0][0] - rise) / us
        if not 160 <= start <= 240:
            v.broke("start time", lows[0][0], f"{start:.2f} us after {name}")
        bits = []
        for i, (s, e) in enumerate(lows):
            low = (e - s) / us
            bits.append(int(low < 50))
            if i == 18:
                v.broke("answer", s, f"more than 18 bits after {name}")
                return None
            if abs(low - (35 if bits[-1] else 65)) > (0.35 if bits[-1] else 0.65):
                v.broke("bit time", s, f"bit {i} of the answer to {name} is low for {low:.2f} us")
            if i:
                high, ought = (s - lows[i - 1][1]) / us, 65 if bits[-2] else 35
                if abs(high - ought) > ought / 100:
                    v.broke("bit time", s, f"the line is high for {high:.2f} us before bit {i} of the answer to {name}")
            up = self.next_level(e, HIGH)
            if up is None or up - e > CLASH * us:
                v.count("collisions")
                if lows[i + 1:]:
                    v.broke("collision", lows[i + 1][0], f"it sends on after bit {i} of the answer to {name}")
                self.same(name, lows[0][0], bits, want, mask)
                return "collided"
        if len(bits) < 18:
            v.broke("answer", lows[-1][1], f"{len(bits)} bits after {name}")
            return None
        v.count("answers")
        self.same(name, lows[0][0], bits, want, mask)
        return "sent"

    def same(self, name, t, bits, want, mask):
        ought = [(b, m) for b, m in zip([1] + [want >> i & 1 for i in range(15, -1, -1)] + [0],
                                        [1] + [mask >> i & 1 for i in range(15, -1, -1)] + [1])]
        if any(m and b != x for x, (b, m) in zip(bits, ought)):
            self.v.broke("answer", t, f"{''.join(map(str, bits))} to {name}, where {want:04X} is due")

    def words(self):
        h = self.host
        if h.deaf and h.deaf[1] > self.end:
            if h.words:
                self.v.lacks("a host that reads nothing")          # the case would show nothing
            return
        told = self.told
        if h.deaf:                                                 # with two words unread, later ones are lost
            kept = []
            for t, w, x in told:
                if len(kept) - sum(p < t for p in h.pops) < 2:
                    kept.append((t, w, x))
            if len(kept) == len(told):
                self.v.lacks("a host that reads late enough to lose a word")
            told = kept
        if not fits(h.words, [(w, x) for _, w, x in told]):
            self.v.broke("told", self.end, f"{[f'{w:08X}' for w in h.words]} for {[f'{w:08X}' for _, w, _ in told]}")


def fits(got, want):
    if not want:
        return not got
    return bool(got) and got[0] == want[0][0] and fits(got[1:], want[1:]) or want[0][1] and fits(got, want[1:])


# ---- the cases

def cmd(a, c, r, **o):
    if c == TALK and not {"other", "clash"} & set(o):
        o.setdefault("turn", 2150)
    return ("cmd", a << 4 | c << 2 | r, dict({"turn": 450}, **o))


def near(a, k=-1):
    """Another address, 1 to 7."""
    return (a + k - 1) % 7 + 1 if a < 8 else 2


def _brief(a):
    b, new = near(a), 8 if a != 8 else 9
    g = ("gap", 700)
    return [("word", 0x1234), g, cmd(b, TALK, 0), g, cmd(a, TALK, 0), g, cmd(a, TALK, 3), g,
            cmd(a, LISTEN, 3, data=new << 8 | 0xFE), g, ("word", 0xA55A), g, cmd(a, TALK, 3, turn=450), g, cmd(new, TALK, 0), g,
            cmd(new, LISTEN, 2, data=0x8001), g, cmd(5, 0, 0), g, cmd(new, TALK, 3, turn=450), g, cmd(a, TALK, 3)]


def _one(a):
    return [("word", 0x6B2D), ("gap", 200), cmd(a, TALK, 0, turn=2050)]


def _after(*bad):
    """Something goes wrong, and the talk of register 0 that comes next is right. So for each of `bad`."""
    def play(a):
        out = []
        for i, x in enumerate(bad):
            out += [("word", 0x3C5A ^ 0xFFAA * i), ("gap", 700), x(a) if callable(x) else x, ("gap", 900), cmd(a, TALK, 0), ("gap", 600)]
        return out
    return play


def _requests(a):
    b, g = near(a), ("gap", 700)
    return [cmd(b, TALK, 0), g, ("word", 0x0FF0), ("word", 0x8421), ("word", 0x4D4D), g, cmd(b, TALK, 0), g, cmd(b, TALK, 0, other=0x5AA5), g,
            cmd(b, LISTEN, 2, data=0x1111), g, cmd(b, 0, 1), g, cmd(a, TALK, 3), g, cmd(a, TALK, 0), g, cmd(b, TALK, 0), g,
            cmd(a, 0, 1), g, cmd(b, TALK, 0), g, cmd(a, TALK, 0), g, cmd(b, TALK, 0), g, cmd(a, TALK, 0), g,
            cmd(a, LISTEN, 3, data=a << 8), g, ("word", 0x7777), g, cmd(b, TALK, 0), g, cmd(a, TALK, 3), g,
            cmd(a, LISTEN, 3, data=0x2000 | a << 8), g, cmd(b, TALK, 0), g, cmd(a, TALK, 0)]


def _moves(a):
    g, b = ("gap", 700), near(a)
    return [cmd(a, LISTEN, 3, data=0x0C00 | 0x52), g, cmd(a, TALK, 3), g, cmd(a, LISTEN, 3, data=0x2C00), g, cmd(12, TALK, 3), g,
            cmd(a, TALK, 3, turn=450), g, cmd(b, LISTEN, 3, data=0x0DFE), g, cmd(12, LISTEN, 3, data=0x0900), g,
            cmd(9, TALK, 3), g, cmd(9, LISTEN, 3, data=0x2EFE), g, cmd(14, TALK, 3), g, cmd(0, 0, 0), g, cmd(a, TALK, 3)]


def _resets(a):
    g, b = ("gap", 700), near(a)
    return [cmd(a, LISTEN, 3, data=0x0B00), g, ("word", 0x9696), g, ("low", 3000), g, cmd(11, TALK, 3, turn=450), g,
            cmd(b, TALK, 0), g, cmd(a, TALK, 0), g, cmd(a, TALK, 3), g, ("word", 0x6969), g, cmd(b, TALK, 0), g, cmd(15, 0, 0), g,
            cmd(b, TALK, 0), g, cmd(a, TALK, 0), g, ("word", 0x1188), g, cmd(a, TALK, 0)]


def _limit(a):
    """What is asked at each limit of the host's times: every kind of thing that is timed."""
    g, b = ("gap", 700), near(a)
    return [("word", 0xF00D), g, cmd(b, TALK, 0), g, cmd(a, TALK, 0), g, cmd(a, LISTEN, 2, data=0xA5C3), g,
            cmd(a, LISTEN, 2, data=0x00FF), g, cmd(a, LISTEN, 3, data=0x0AFE), g, cmd(10, TALK, 3)]


def _clash0(**o):
    def play(a):
        g = ("gap", 700)
        return [("word", 0x5B0F), g, cmd(a, TALK, 0, **o), g, cmd(near(a), TALK, 0), g, cmd(a, TALK, 0), g, ("word", 0x2468), g,
                cmd(a, TALK, 0)]
    return play


def _clash3(a):
    g = ("gap", 700)
    return [cmd(a, TALK, 3, clash=0x0001), g, cmd(a, LISTEN, 3, data=0x08FE), g, cmd(8, TALK, 3, turn=450), g, cmd(a, TALK, 3), g,
            cmd(a, LISTEN, 3, data=0x08FE), g, cmd(8, TALK, 3, clash=0x0001), g, cmd(8, LISTEN, 3, data=0x0900), g,
            cmd(9, TALK, 3, clash=0xFFFF), g, cmd(9, LISTEN, 3, data=0x0AFE), g, ("word", 0x8001), g, cmd(10, TALK, 0, clash=0x0001), g,
            cmd(10, LISTEN, 3, data=0x0BFE), g, cmd(11, TALK, 0)]


def _late(a):
    """Our host is late with its word: it comes at some moment of a command. Each of the two talks that follow is due one."""
    g, out = ("gap", 700), []
    for i, us in enumerate((500, 1700, 1790, 1950, 2100)):
        out += [cmd(a if i % 2 else near(a), TALK, 0, turn=2150, late=(0x1111 * (i + 1), us)), g, cmd(a, TALK, 0), g]
    return out


def _deaf(a):
    g, b = ("gap", 700), near(a)
    return [("word", 0x0101), ("word", 0x0202), g, cmd(a, TALK, 0), g, cmd(a, LISTEN, 2, data=0x0303), g, cmd(a, TALK, 0), g,
            cmd(a, LISTEN, 3, data=0x0DFE), g, ("word", 0x0404), g, cmd(b, TALK, 0), g, cmd(13, TALK, 0), g, cmd(13, TALK, 3), g,
            ("gap", 3000), cmd(13, LISTEN, 2, data=0x0505), g, ("word", 0x0606), g, cmd(13, TALK, 0)]


def _quick(a):
    """Commands close together: the next attention 300 us after a command that nobody answers, 100 us after an answer."""
    q, b = ("gap", 100), near(a)
    return [("word", 0xBEEF), ("word", 0x0110), ("gap", 200), cmd(b, TALK, 0, turn=300), cmd(b, 0, 1, turn=300), cmd(a, TALK, 0), q,
            cmd(b, TALK, 0, turn=300), cmd(a, TALK, 0), q, cmd(a, TALK, 0, turn=300), cmd(a, TALK, 3), q,
            cmd(a, LISTEN, 2, data=0x4242), q, cmd(a, LISTEN, 2, data=0x2424), q, cmd(a, TALK, 3)]


def _random(rng):
    """A random session. `here` follows the address as a right device would."""
    def play(a):
        r, here, out, queued = random.Random(rng), a, [], 0
        g = lambda: ("gap", round(r.uniform(500, 2000)))
        for _ in range(8):
            other = r.choice([x for x in range(1, 16) if x != here])
            what = r.choice(["ask", "ask", "answer", "answer", "answer", "talk 3", "listen 2", "move", "move", "handler", "flush",
                             "reset", "clash 0", "clash 3", "bad", "others"])
            w = r.randrange(1 << 16)
            if what in ("ask", "answer", "clash 0") and not queued:
                out += [("word", w), ("gap", 500)]
                queued = 1
            srq = {"srq": True} if r.random() < 0.2 else {}
            if what == "ask":
                out += [cmd(other, TALK, r.choice([0, 3]), **r.choice([{}, {"other": r.randrange(1 << 16)}]))]
            elif what == "answer":
                out += [cmd(here, TALK, 0, **srq)]
                queued = 0
            elif what == "talk 3":
                out += [cmd(here, TALK, 3, **srq)]
            elif what == "listen 2":
                out += [cmd(here, LISTEN, 2, data=w)]
            elif what == "move":
                here, was = other, here
                out += [cmd(was, TALK, 3), g(), cmd(was, LISTEN, 3, data=w & 0xF000 | here << 8 | r.choice([0, 0xFE]))]
            elif what == "handler":
                out += [cmd(here, LISTEN, 3, data=w & 0xFF00 | r.randrange(1, 0xFD))]
            elif what == "flush":
                out += [cmd(here, 0, 1)]
                queued = 0
            elif what == "reset":
                out += [r.choice([("low", r.choice([2800, 3000, 5000])), cmd(r.randrange(16), 0, 0)])]
                here, queued = a, 0
            elif what == "clash 0":              # the other one sends the same but for one bit, a 1 of ours or a 0 of ours
                w = next(x[1] for x in reversed(out) if x[0] == "word")
                out += [cmd(here, TALK, 0, clash=w ^ 1 << r.randrange(16)), g(), cmd(here, TALK, 0)]
                queued = 0
            elif what == "clash 3":
                out += [cmd(here, TALK, 3, clash=r.choice([1, 0xFFFF])), g(), cmd(here, TALK, 3)]
            elif what == "bad":
                out += [r.choice([cmd(here, TALK, 0, cut=4), cmd(here, LISTEN, r.choice([2, 3])), ("attention",)])]
            else:
                out += [cmd(other, LISTEN, r.randrange(4), data=w)]
            out += [g()]
        return out + [("gap", 500), cmd(here, TALK, 3)]
    return play


SLOW, FAST = dict(attn=824, sync=72.1, low=1.03, high=1.03, pause=240), dict(attn=776, sync=67.9, low=0.97, high=0.97, pause=160)
# name: what it stands for, the play, the times of the host of the bus, and when our own host takes no words (us)
CASES = {
    "the brief's exchanges": ("exchange", _brief, {}, None),
    "one answer": ("exchange", _one, {}, None),
    "service requests, and turned off and on": ("exchange", _requests, {}, None),
    "handler IDs and moves": ("exchange", _moves, {}, None),
    "resets by a long low and by a command": ("exchange", _resets, {}, None),
    "another device asks for service, and then our answer": ("exchange", lambda a: [
        ("word", 0x1357), ("gap", 700), cmd(a, TALK, 0, srq=True), ("gap", 700), cmd(a, TALK, 3, srq=True), ("gap", 700),
        ("word", 0x2468), ("gap", 700), cmd(near(a), TALK, 0, srq=True), ("gap", 700), cmd(a, TALK, 0)], {}, None),
    "the host's times 3% long": ("limit", _limit, SLOW, None),
    "the host's times 3% short": ("limit", _limit, FAST, None),
    "lows long and highs short": ("limit", _limit, dict(SLOW, high=0.97, sync=67.9), None),
    "lows short and highs long": ("limit", _limit, dict(FAST, high=1.03, sync=72.1), None),
    "a reset of 2.8 ms": ("limit", lambda a: [cmd(a, LISTEN, 3, data=0x0900), ("gap", 700), ("word", 0x0F0F), ("gap", 700), ("low", 2800),
                                              ("gap", 700), cmd(a, TALK, 3), ("gap", 700), cmd(a, TALK, 0)], {}, None),
    "commands close together": ("limit", _quick, {}, None),
    "a command cut off after four bits": ("bad peer", _after(lambda a: cmd(a, TALK, 0, cut=4), lambda a: cmd(near(a), TALK, 0, cut=4)), {}, None),
    "a listen without data": ("bad peer", _after(lambda a: cmd(a, LISTEN, 2), lambda a: cmd(a, LISTEN, 3)), {}, None),
    "an attention with no command": ("bad peer", _after(("attention",), ("attention",)), {}, None),
    "a command for another address": ("bad peer", _after(lambda a: cmd(near(a), TALK, 0, other=0x00FF),
                                                         lambda a: cmd(near(a), LISTEN, 3, data=0x08FE)), {}, None),
    "another device answers too, a 1 of ours lost": ("bad peer", _clash0(clash=0x5B0E), {}, None),
    "another device answers too, and we lose at the first bit": ("bad peer", _clash0(clash=0x0000), {}, None),
    "another device answers too and gives way": ("bad peer", _clash0(clash=0x5F0F), {}, None),
    "another device holds the line at a 0 of ours": ("bad peer", _clash0(clash=0x5B0F, hold=(3, 180)), {}, None),
    "another device answers first": ("bad peer", _clash0(clash=0x1234, first=170), {}, None),
    "collisions in register 3, and moves": ("bad peer", _clash3, {}, None),
    "our host is late with its word": ("bad peer", _late, {}, None),
    "our host takes no words": ("bad peer", _deaf, {}, (0, 1e9)),
    "our host takes no words for a while": ("bad peer", _deaf, {}, (0, 30000)),
}
_rng = random.Random(seed("adb"))
for _i in range(20):
    CASES[f"random {_i + 1}"] = ("random", _random(_rng.getrandbits(64)), dict(
        attn=_rng.uniform(776, 824), sync=_rng.uniform(67.9, 72.1), pause=_rng.uniform(160, 240), jitter=_rng.getrandbits(32)), None)

BUILDS = [{"CLK_KHZ": 25000}, {"CLK_KHZ": 50000}, {"CLK_KHZ": 33333}, {"CLK_KHZ": 25000, "CTX": 2, "PIN_ADB": 5, "ADDR": 6, "HID": 0x22},
          {"CLK_KHZ": 8000}]
EXTRA = [(f"random {i + 1}", BUILDS[1 + i % 4]) for i in range(20)]          # each random session at a second build too
# the co-simulation's host takes a word every `poll` ticks or never
NOT_ON_RTL = ("our host takes no words for a while",)


def setup(name, equ):
    khz, pin, addr = equ["CLK_KHZ"], equ.get("PIN_ADB", PIN), equ.get("ADDR", ADDR)
    _, play, times, deaf = CASES[name]
    play = play(addr)
    bus = Bus(1e6 / khz, pin, play, times)
    host = Keeper(bus, equ.get("CTX", 0), max(4, khz // 100 & -4), khz, deaf)
    scope = Scope(bus, host)
    return scope, host, bus, (lambda: Judge(scope, bus, host, khz, pin, addr, equ.get("HID", HID)).run()), int(length(play) * khz / 1000)


chip = setup


def plan(name):
    """What a case is, for its hash."""
    kind, play, times, deaf = CASES[name]
    return repr((name, kind, play(ADDR), sorted(times.items()), deaf))


# ---- the checker's own controls: a device written in Python, right or with one fault

class Dev(Reference):
    def __init__(self, ns, fault=None):
        super().__init__(ns)
        self.f, self.reg = fault, None
        self.fresh()

    def fresh(self):
        self.addr, self.on, self.met = ADDR, 1, False

    def step(self, t, bus):
        if self.reg is None and self.me.rx:
            self.reg = self.me.rx.pop(0) & 0xFFFF
        return super().step(t, bus)

    def told(self, w):
        if self.f == "waits for its host":
            while len(self.me.tx) >= 2:
                yield 0, self.t + 40
        if len(self.me.tx) < 2:
            self.me.tx.append(w)
        return
        yield

    def byte(self, n, patience):
        """n bits, or None when they do not come."""
        x = 0
        for _ in range(n):
            if not (yield from self.until(PIN, 0, patience)):
                return None
            t0 = self.t
            if not (yield from self.until(PIN, 1, 90)):
                return None
            x, patience = x << 1 | (self.t - t0 < self.ticks(50)), 90
        return x

    def say(self, w):
        f, t = self.f, self.t
        for i, b in enumerate(frame(w)):
            k = {"a bit 6% too long": 1.06, "a bit 2% too short": 0.98}.get(f, 1) if i == 7 else 1
            k = {"bits 1% long": 1.009, "bits 1% short": 0.991}.get(f, k)
            lo, hi = (35, 65) if b else (65, 35)
            self.drive(PIN, LOW)
            t += lo * k * 1000 / self.ns
            yield 0, round(t)
            self.drive(PIN, HIGH if f == "drives the line high" else FREE)
            yield 0, self.t + self.ticks(12)
            self.drive(PIN, FREE)
            if not self.level(PIN):
                if f == "data sent on after a collision":
                    pass
                elif f == "sends one bit more after a collision":
                    f = "data sent on for a bit"
                else:
                    return False
            elif f == "data sent on for a bit":
                return False
            t += hi * k * 1000 / self.ns
            yield 0, round(t)
        return True

    def script(self):
        f = self.f
        while True:
            yield from self.until(PIN, 1)
            yield from self.until(PIN, 0)
            t0 = self.t
            yield from self.until(PIN, 1)
            us = (self.t - t0) * self.ns / 1000
            if us > (2900 if f == "needs 2.9 ms for a reset" else 2700):
                if f != "no reset by a long low":
                    self.fresh()
                    if f != "a reset keeps the data":
                        self.reg = None
                    yield from self.told(4 << 28)
                continue
            lo, hi = {"takes 780 to 900 us": (780, 900), "takes 700 to 820 us": (700, 820)}.get(f, (700, 1000))
            if not lo < us < hi:
                continue
            x = yield from self.byte(8, 1e6 if f == "waits for a command" else 120)
            if x is None:
                if f != "takes half a command":
                    continue
                x = self.addr << 4 | 12
            if not (yield from self.until(PIN, 0, 120)) and f != "takes half a command":
                continue
            t0, a, c, r = self.t, x >> 4, x >> 2 & 3, x & 3
            me = a == self.addr
            if c == 0 and r == 0 and f != "no reset by a command":
                self.fresh()
                self.reg = None
                yield from self.told(4 << 28)
                continue
            data = self.reg is not None
            if (data or f == "a request without data") and (self.on or f == "requests though they are off") and f != "no service request" and \
                    (not me or f == "a service request from the device addressed"):
                self.drive(PIN, LOW)
                yield 0, t0 + self.ticks({"a service request of 200 us": 200, "a request 6 us short": 292}.get(f, 300))
                self.drive(PIN, FREE)
                yield 0, self.t + 2
            if not me:
                if f == "answers for any address" and c == TALK:
                    yield from self.until(PIN, 1)
                    yield from self.wait(200)
                    yield from self.say(0x6001)
                continue
            if c == 0 and r == 1:
                if f != "a flush does nothing":
                    self.reg = None
            elif c == TALK:
                yield from self.until(PIN, 1)
                if r == 0 and not data and f != "answers without data":
                    continue
                if f == "never answers":
                    continue
                t1 = self.t + self.ticks({"a start bit 130 us after the command": 130, "a start bit 270 us after the command": 270,
                                          "answers after 161 us": 161, "answers after 239 us": 239}.get(f, 200))
                early = False
                while self.t < t1 and not early:
                    yield 1 << PIN, t1
                    early = not self.level(PIN)
                if early and f == "begins though another device has":
                    yield 0, t1
                    early = False
                word = (self.reg or 0) if r == 0 else (0x4000 if f != "bit 14 is 0" else 0) | self.on << 13 | 9 << 8 | HID
                ok = not early and (yield from self.say(word ^ (4 if f == "a wrong bit" else 0)))
                if r == 0:
                    if ok or f == "tells of a word it did not send":
                        yield from self.told(1 << 28 | word)
                    if ok and f != "sends its word again" or f == "a collision loses the data":
                        self.reg = None
                else:
                    self.met = not ok
            elif c == LISTEN:
                yield from self.until(PIN, 1)
                w = yield from self.byte(17, 1e6 if f == "waits for the data of a listen" else 350)
                if w is None:
                    continue
                w &= 0xFFFF
                if r == 2:
                    yield from self.told(2 << 28 | (w if f != "listens one bit late" else w << 1 & 0xFFFF))
                elif r == 3:
                    h = w & 255
                    if h == 0 or h == 0xFE and (not self.met or f == "moves after a collision") or f == "any handler ID moves it":
                        self.addr = w >> 8 & 15
                        if h == 0:
                            self.on = w >> 13 & 1
                        yield from self.told(3 << 28 | self.addr)


_A, _S, _R, _C0, _C3 = ("the brief's exchanges", "service requests, and turned off and on", "resets by a long low and by a command",
                        "another device answers too, a 1 of ours lost", "collisions in register 3, and moves")
CONTROLS = [
    # the violations the brief lists
    ("a start bit 130 us after the command", _A, "start time"), ("a start bit 270 us after the command", _A, "start time"),
    ("a bit 6% too long", _A, "bit time"), ("a service request from the device addressed", _A, "service request"),
    ("a service request of 200 us", _A, "service request"), ("data sent on after a collision", _C0, "collision"),
    # and our own
    ("sends one bit more after a collision", _C0, "collision"), ("data sent on after a collision", _C3, "collision"),
    ("a bit 2% too short", _A, "bit time"), ("a request 6 us short", _A, "service request"), ("no service request", _A, "service request"),
    ("a request without data", _S, "service request"), ("requests though they are off", _S, "service request"),
    ("never answers", "one answer", "no answer"), ("a wrong bit", "one answer", "answer"), ("bit 14 is 0", _A, "answer"),
    ("answers without data", "a reset of 2.8 ms", "out of turn"), ("answers for any address", _S, "out of turn"),
    ("sends its word again", _S, "answer"), ("drives the line high", "one answer", "the line"),
    ("any handler ID moves it", "handler IDs and moves", "no answer"), ("moves after a collision", _C3, "told"),
    ("a collision loses the data", _C0, "no answer"), ("tells of a word it did not send", _C0, "told"),
    ("begins though another device has", "another device answers first", "collision"),
    ("no reset by a long low", _R, "told"), ("no reset by a command", _R, "told"), ("a reset keeps the data", "a reset of 2.8 ms", "out of turn"),
    ("needs 2.9 ms for a reset", "a reset of 2.8 ms", "told"), ("takes 780 to 900 us", "the host's times 3% short", "no answer"),
    ("takes 700 to 820 us", "the host's times 3% long", "no answer"), ("a flush does nothing", _S, "answer"),
    ("listens one bit late", _A, "told"), ("waits for a command", "an attention with no command", "no answer"),
    ("waits for the data of a listen", "a listen without data", "no answer"),
    ("takes half a command", "a command cut off after four bits", "out of turn"),
    ("waits for its host", "our host takes no words", "no answer"), ("waits for its host", "our host takes no words for a while", "told")]
LEGAL = ["answers after 161 us", "answers after 239 us", "bits 1% long", "bits 1% short"]


def reference(name, fault=None, cut=1.0):
    equ = {"CLK_KHZ": 10000}
    scope, host, _, verdict, ticks = setup(name, equ)
    host.machine = Dev(100, fault)
    host.machine.run(scope, int(ticks * cut))
    return verdict()
