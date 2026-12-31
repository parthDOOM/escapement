"""Judge for an SMBus host with packet error checking.

Source: System Management Bus Specification 3.2, 12 January 2022. Table 2, 100 kHz class; notes 3, 4 and 6 to it;
4.2.2 (clock low time-out); 6.4 (packet error code); 6.5 (protocols). The words to and from the host are those of
heldout/round2/sheets/smbus_host.md. Left out: the faster classes, arbitration, ARP, Host Notify."""
from bench import FREE, HIGH, LOW, Host, Party, Reference, Scope, Verdict, at, edges

PROGRAM = "smbus_host.asm"
SCL, SDA = 0, 1
A = 0x2C                                 # the target's address


def crc8(data):
    c = 0
    for v in data:
        c ^= v
        for _ in range(8):
            c = (c << 1 ^ 0x07) & 255 if c & 128 else c << 1
    return c


# ------------------------------------------------------------------------------ the target
class Target(Party):
    """Keeps a byte or a block for each command code. `stretch` {(byte, bit): us} holds SCL after it falls at the end of
    that bit, counting the bytes of the whole run; `bad_pec` spoils the n-th code it sends; `deaf` leaves bytes without
    an acknowledgement."""

    def __init__(self, ns, scl=SCL, sda=SDA, addr=A, stretch=None, bad_pec=None, deaf=(), hold=None):
        super().__init__(ns)
        self.scl, self.sda, self.addr = scl, sda, addr
        self.mem = {0x01: [0x3C], 0x02: [0x34, 0x12], 0x10: [0x00, 0x5A, 0xFF, 0x81]}
        self.sent_byte = None
        self.stretch, self.bad_pec, self.deaf = stretch or {}, bad_pec, set(deaf)
        self.hold = hold                 # (byte, bit, us): SCL held low, past the time-out
        self.n = 0                       # bytes seen in the run
        self.pecs = 0
        self.actions = []                # what a message did, once it was complete and its code right

    def script(self):
        while True:
            yield from self._idle()
            again = True
            while again:
                again = yield from self._message_part()

    def _idle(self):
        self.pull(self.sda, FREE)
        self.msg, self.cmd, self.wrote = [], None, []
        while True:                      # a START: SDA falls while SCL is high
            yield 1 << self.sda | 1 << self.scl, self.t + self.ticks(1e6)
            if self.level(self.scl) and not self.level(self.sda):
                return

    def _clock(self, bit=None):
        """One clock. Returns the bit, or 'start', 'stop', 'late'."""
        if self.level(self.scl):         # still in the high phase before the first bit
            while self.level(self.scl):
                sda = self.level(self.sda)
                yield 1 << self.scl | 1 << self.sda, self.t + self.ticks(1e6)
                if self.level(self.scl) and self.level(self.sda) != sda:
                    return "stop" if self.level(self.sda) else "start"
        fell = self.t
        k = (self.n, self.b)
        extra = self.stretch.get(k, 0)
        if self.hold and self.hold[:2] == k:
            extra, self.hold = self.hold[2], None
        if extra:
            self.pull(self.scl, LOW)
        yield from self.wait(0.3)
        self.pull(self.sda, FREE if bit is None or bit else LOW)
        if extra:
            yield from self.wait(extra - 0.3)
            self.pull(self.scl, FREE)
            if extra >= 25000:
                self.pull(self.sda, FREE)
                return "late"
        while not self.level(self.scl):
            if self.t - fell > self.ticks(27000):
                self.pull(self.sda, FREE)
                return "late"
            yield 1 << self.scl, self.t + self.ticks(500)
        v = self.level(self.sda)
        while self.level(self.scl):
            yield 1 << self.scl | 1 << self.sda, self.t + self.ticks(1e6)
            if self.level(self.scl) and self.level(self.sda) != v:
                return "stop" if self.level(self.sda) else "start"
        return v

    def _byte(self, value=None, ack=None):
        """Receive (value None, answering `ack`) or send a byte. Returns (byte, acknowledgement) or a word."""
        got = 0
        for i in range(8):
            self.b = i
            r = yield from self._clock(None if value is None else value >> (7 - i) & 1)
            if isinstance(r, str):
                return r
            got = got << 1 | r
        self.b = 8
        if callable(ack):
            ack = ack(got)
        if self.n in self.deaf:
            ack = False
        r = yield from self._clock(0 if ack else None)
        self.n += 1
        return r if isinstance(r, str) else (got, r == 0)

    def _message_part(self):
        """From after a START to the STOP (False) or to the next START (True)."""
        r = yield from self._byte(ack=lambda v: v >> 1 == self.addr)
        if isinstance(r, str):
            return r == "start"
        first, _ = r
        if first >> 1 != self.addr:
            while True:                  # someone else's: wait for the end
                r = yield from self._byte(ack=False)
                if isinstance(r, str):
                    return r == "start"
        self.msg.append(first)
        if first & 1:
            data = self.mem.get(self.cmd, [0]) if self.cmd is not None else [self.sent_byte or 0]
            if self.cmd == 0x10:
                data = [len(data)] + data
            if self.wrote and self.cmd == 0x20:             # process call: the word plus one
                w = (self.wrote[0] | self.wrote[1] << 8) + 1 & 0xFFFF
                data = [w & 255, w >> 8]
                self.actions.append(("call", w - 1 & 0xFFFF))
            i = 0
            while True:
                if i < len(data):
                    v = data[i]
                else:
                    v = crc8(self.msg)
                    if self.pecs == self.bad_pec:
                        v ^= 0x10
                    self.pecs += 1
                r = yield from self._byte(v)
                if isinstance(r, str):
                    return r == "start"
                self.msg.append(v)
                i += 1
                if not r[1]:             # not acknowledged: the host has all it wants
                    self.b = 0
                    r = yield from self._clock()
                    while not isinstance(r, str):
                        r = yield from self._clock()
                    return r == "start"
        while True:
            r = yield from self._byte(ack=self._takes)
            if isinstance(r, str):
                if r == "stop":
                    self._act()
                return r == "start"
            self.msg.append(r[0])
            if self.cmd is None:
                self.cmd = r[0]
            else:
                self.wrote.append(r[0])

    def _want(self):
        """Data bytes of this command before the code."""
        if self.cmd == 0x10:
            return 1 + self.wrote[0] if self.wrote else 99
        return {0x01: 1, 0x02: 2, 0x20: 2}.get(self.cmd, 0)

    def _takes(self, v):
        if self.cmd is not None and len(self.wrote) == self._want():
            return v == crc8(self.msg)   # the code: refused when wrong
        return True

    def _act(self):
        if self.cmd is None:
            self.actions.append(("quick",))
            return
        want = self._want()
        if len(self.wrote) < want or len(self.wrote) > want and self.wrote[want] != crc8(self.msg[:-1]):
            return
        if not want:
            self.sent_byte = self.cmd
        else:
            self.mem[self.cmd] = self.wrote[1:want] if self.cmd == 0x10 else self.wrote[:want]
        self.actions.append((self.cmd, *self.wrote[:want]))


# ------------------------------------------------------------------- the host's side, 6.5
def message(h, *ops):
    """Ask the operations of one message; returns the replies."""
    out = []
    for w in ops:
        if w >> 8 == 7:
            yield from h.push(w)
        else:
            r = yield from h.ask(w)
            out.append(r)
            if r & 0xC00:                # time-out or late: the program has ended the message
                return out
    return out


def write(cmd, data, pec=True):
    return [0x100 | A << 1, 0x200 | cmd] + [0x200 | v for v in data] + ([0x500] if pec else []) + [0x700]


def read(cmd, n, pec=True):
    return ([0x100 | A << 1, 0x200 | cmd, 0x100 | A << 1 | 1] + [0x300] * (n - 1 + pec) + [0x600 if pec else 0x400]
            + [0x700])


CHECK = read(0x01, 1)                    # "the next transaction": must bring 3C and its code


def plan(*messages, last=CHECK, gap=0):
    def script(h):
        for m in messages + ((last,) if last else ()):
            if callable(m):
                yield from m(h)
            else:
                yield from message(h, *m)
            if gap:
                yield from h.pause(gap)
    return script


# ------------------------------------------------------------------------------- the judge
def judge(scope, host, target, khz, scl=SCL, sda=SDA, expect=None, tail_us=100) -> Verdict:
    v = Verdict()
    us = khz / 1000                      # ticks in a microsecond
    drives_scl, drives_sda = scope.drives[scl], scope.drives[sda]
    chip = {p: {t for t, _ in scope.drives[p]} for p in (scl, sda)}

    for p, name in ((scl, "SCL"), (sda, "SDA")):
        for t, s in scope.drives[p]:
            if s == HIGH:
                v.broke("open-drain", t, f"{name} driven high")

    # one pass over the bus: bits, bytes, START, STOP and the times of Table 2
    wire, bits, taken = [], [], None     # wire: ("S",t) ("P",t) ("B",t,byte,ack,[sda driven low by chip per bit])
    c = d = 1
    rise = fall = start = stop = d_moved = None
    chip_low = 0.0                       # the chip's own low time in this byte, tLOW:CEXT
    inside = False
    # in one tick SCL falls before SDA moves, and SDA moves before SCL rises
    for t, p, lv in sorted(edges(scope, scl, sda), key=lambda e: (e[0], (e[2] and 2) if e[1] == scl else 1)):
        if p == sda:
            d = lv
            if c and inside | (not lv):
                if not lv:               # START
                    if t in chip[sda] and rise is not None and inside and t - rise < 4.7 * us:
                        v.broke("tSU:STA", t, f"{(t - rise) / us:.2f} us")
                    if stop is not None and not inside and t - stop < 4.7 * us:
                        v.broke("tBUF", t, f"{(t - stop) / us:.2f} us")
                    wire.append(("S", t, len(bits)))
                    start, inside, bits, taken = t, True, [], None
                elif inside:             # STOP
                    if t in chip[sda] and rise is not None and t - rise < 4.0 * us:
                        v.broke("tSU:STO", t, f"{(t - rise) / us:.2f} us")
                    wire.append(("P", t, len(bits)))
                    stop, inside, bits, taken = t, False, [], None
            d_moved = (t, t in chip[sda])
        elif lv:                         # SCL rises
            if fall is not None:
                if t - fall < 4.7 * us:
                    v.broke("tLOW", t, f"{(t - fall) / us:.2f} us")
                chip_low += _held(drives_scl, fall, t) / us
                if chip_low > 10000:
                    v.broke("tLOW:CEXT", t, f"{chip_low:.0f} us in one byte")
            if rise is not None and inside and t - rise < 10 * us - 1:
                v.broke("fSMB", t, f"period {(t - rise) / us:.2f} us")
            if d_moved and d_moved[1] and t - d_moved[0] < 0.25 * us:
                v.broke("tSU:DAT", t, f"{(t - d_moved[0]) * 1000 / us:.0f} ns")
            c, rise = 1, t
            if inside:
                taken = (d, at(drives_sda, t) == LOW, t)
        else:                            # SCL falls
            if inside:
                if start is not None and t - start < 4.0 * us:
                    v.broke("tHD:STA", t, f"{(t - start) / us:.2f} us")
                if rise is not None and rise > start and t - rise < 4.0 * us:
                    v.broke("tHIGH", t, f"{(t - rise) / us:.2f} us")
                if rise is not None and t - rise > 50 * us and rise > start:
                    v.broke("tHIGH,MAX", t, f"{(t - rise) / us:.1f} us")
                if taken is not None:
                    bits.append(taken)
                    taken = None
                if len(bits) == 9:
                    val = 0
                    for b in bits[:8]:
                        val = val << 1 | b[0]
                    wire.append(("B", bits[8][2], val, bits[8][0], [b[1] for b in bits]))
                    bits, chip_low = [], 0.0
            c, fall = 0, t

    # what the host asked and was told, against the bus (6.4, 6.5)
    k = 0                                # next item of the wire
    replies = list(host.words)
    msg, reading, good = [], False, 0
    asked, open_msg = host.asked, False
    for w in asked:
        op, byte = w >> 8, w & 255
        if op == 7:
            if open_msg:
                k2 = k
                while k2 < len(wire) and wire[k2][0] != "P":
                    k2 += 1
                if k2 == len(wire):
                    v.lacks("a STOP that was asked for")
                elif k2 != k:
                    v.broke("STOP", wire[k][1], "something came before the STOP")
                elif wire[k][2] > 1:
                    v.broke("STOP", wire[k][1], f"after {wire[k][2]} bits of a byte")
                k = min(k2 + 1, len(wire))
                open_msg = False
                good += 1
            continue
        r = replies.pop(0) if replies else None
        while r in (0x400, 0x800):       # the message ended early: the bus must end it too
            k2 = k
            while k2 < len(wire) and wire[k2][0] != "P":
                k2 += 1
            if k2 == len(wire):
                v.broke("STOP after a time-out", scope.t, "none followed")
            k = min(k2 + 1, len(wire))
            while k < len(wire) and wire[k][0] == "S" and k + 1 < len(wire) and wire[k + 1][0] == "P":
                k += 2                   # a START and a STOP more, to free the bus
            open_msg = False
            v.count("messages ended early")
            if r == 0x400:               # stands for the answer to this operation
                break
            r = replies.pop(0) if replies else None
        if r == 0x400:
            continue
        if r is None:
            v.lacks(f"the reply to {w:03x}")
            break
        if r & 0x1000:
            if open_msg:
                v.broke("reply", scope.t, f"{r:04x} inside a message")
            continue
        if op == 1:
            if k >= len(wire) or wire[k][0] != "S":
                v.broke("START", wire[k][1] if k < len(wire) else scope.t, "a START was asked for")
                break
            k += 1
            if not open_msg:
                msg = []
            open_msg, reading = True, bool(byte & 1)
        if k >= len(wire) or wire[k][0] != "B":
            v.broke("byte", wire[k][1] if k < len(wire) else scope.t,
                    f"operation {w:03x} was answered {r:03x} with no whole byte on the bus")
            break
        _, t, val, ack, own = wire[k]
        k += 1
        if r & 255 != val:
            v.broke("reply byte", t, f"the host was told {r & 255:02x}, the bus had {val:02x}")
        if r >> 8 & 1 != ack:
            v.broke("reply ACK", t, f"the host was told {r >> 8 & 1}, the bus had {ack}")
        if op in (1, 2, 5):
            want = crc8(msg) if op == 5 else byte
            if val != want:
                v.broke("PEC" if op == 5 else "byte sent", t, f"{val:02x} for {want:02x}")
            if own[8]:
                v.broke("ACK slot", t, "the host held SDA in the target's bit")
            if r & 0x200:
                v.broke("PEC flag", t, "set for a byte that was sent")
        else:
            if any(own[:8]):
                v.broke("target's bits", t, "the host held SDA while it was reading")
            if ack != (op != 3):
                v.broke("ACK sent", t, f"{ack} for operation {op}")
            wrong = op == 6 and val != crc8(msg)
            if bool(r & 0x200) != wrong:
                v.broke("PEC flag", t, f"told {'wrong' if r & 0x200 else 'right'}, it was "
                                       f"{'wrong' if wrong else 'right'}")
        if op in (1, 2, 3, 4):
            msg.append(val)
        v.count("bytes")
    if replies:
        v.broke("reply", scope.t, f"{len(replies)} words too many: {[hex(x) for x in replies[:4]]}")
    v.count("messages", good)

    # the last message is always a good read of command 1
    if not host.done:
        v.lacks("the host got no further")
    if expect is not None:
        expect(v, host, target)
    if good == 0:
        v.lacks("no message was finished")
    for p, name in ((scl, "SCL"), (sda, "SDA")):
        t, lv = scope.levels[p][-1]
        if host.done and (lv != 1 or at(scope.drives[p], scope.t) == LOW):
            v.broke("rest", t, f"{name} low at the end")
    return v


def _held(drives, a, b):
    """Ticks in [a, b) in which the chip pulled the pin low."""
    total, state, since = 0, at(drives, a), a
    for t, s in drives:
        if a < t < b:
            total += (t - since) * (state == LOW)
            state, since = s, t
    return total + (b - since) * (state == LOW)


# ------------------------------------------------------------------------------- the cases
def _last_good(v, host, target):
    """The next transaction: 3C and a right code, in the last four replies but the address's."""
    w = host.words[-2:]
    if host.done and w != [0x03C, 0x100 | crc8([A << 1, 1, A << 1 | 1, 0x3C])]:
        v.broke("next message", host.pops[-1] if host.pops else 0, f"replies {[hex(x) for x in w]}")


def _acts(*want):
    def f(v, host, target):
        _last_good(v, host, target)
        if host.done and target.actions != list(want):
            v.broke("target's memory", 0, f"{target.actions} for {list(want)}")
    return f


def _bad_pec(v, host, target):
    _last_good(v, host, target)
    if host.done and sum(bool(w & 0x200) for w in host.words) != 1:
        v.broke("PEC flag", 0, "the wrong code was not reported once")


def _ended(v, host, target):
    _last_good(v, host, target)
    if host.done and not any(w & 0xC00 for w in host.words):
        v.broke("time-out", 0, "the host was never told")


BLOCK = [3, 0x00, 0xA5, 0xFF]
ALL = (write(1, [0x3C]), read(1, 1), write(2, [0xCD, 0xAB]), read(2, 2), write(0x10, BLOCK), read(0x10, 4),
       [0x100 | A << 1, 0x200 | 0x20, 0x234, 0x212, 0x100 | A << 1 | 1, 0x300, 0x300, 0x600, 0x700],
       [0x100 | A << 1, 0x700], [0x100 | 0x31 << 1, 0x700], write(0x77, [], pec=False))


def _late(op_index, ms):
    """A read of the block whose host goes quiet before operation `op_index`."""
    def m(h, khz):
        ops = read(0x10, 5)
        for w in ops[:op_index]:
            yield from h.ask(w)
        yield from h.pause(int(ms * khz))
        yield from h.reply()             # the 0x800
    return m


# name: (source, description, scripts for the host, options of the target, expectation, milliseconds)
# source: "clause" from the specification, "defect" shaped by a fault found on 23 December 2026,
#         "disturbance" one that round 2's harness made
CASES = {
    "every protocol": ("clause", ALL, {}, _acts(
        (1, 0x3C), (2, 0xCD, 0xAB), (0x10, *BLOCK), ("call", 0x1234), ("quick",), (0x77,)), 16),
    "stretch after a byte": ("clause", (write(2, [1, 2]), read(2, 2)), {"stretch": {(0, 8): 300, (3, 8): 1500}},
                             _acts((2, 1, 2)), 8),
    "stretch in a byte": ("clause", (write(2, [1, 2]), read(2, 2)), {"stretch": {(1, 2): 40, (6, 0): 90, (8, 5): 9}},
                          _acts((2, 1, 2)), 6),
    "stretch of 20 ms": ("clause", (read(2, 2),), {"stretch": {(1, 8): 20000}}, _last_good, 26),
    "wrong code from the target": ("clause", (read(2, 2),), {"bad_pec": 0}, _bad_pec, 5),
    "target refuses a byte": ("clause", ([0x100 | A << 1, 0x202, 0x700],), {"deaf": (1,)}, _last_good, 4),
    "SCL held low while the host sends": ("defect", (write(2, [0xFF, 0xFF]),), {"hold": (2, 4, 31000)}, _ended, 37),
    "SCL held low in an acknowledgement": ("clause", (write(2, [0x00, 0x00]),), {"hold": (2, 8, 31000)}, _ended, 37),
    "SCL held low while the target sends": ("defect", (read(0x10, 4),), {"hold": (4, 5, 31000)}, _ended, 37),
    "host late while the target sends a 0": ("defect", (_late(4, 9),), {}, _ended, 14),
    "host late in a write": ("clause", (lambda h, khz: _late_write(h, khz),), {}, _ended, 14),
}


def _late_write(h, khz):
    yield from h.ask(0x100 | A << 1)
    yield from h.ask(0x202)
    yield from h.pause(int(9 * khz))
    yield from h.reply()


def setup(name, khz=4000, scl=SCL, sda=SDA, ctx=0):
    """(scope, host, target, judge, ticks) of a case."""
    _, msgs, opts, expect, ms = CASES[name]
    bound = tuple((lambda h, m=m: m(h, khz)) if callable(m) else m for m in msgs)
    target = Target(1e6 / khz, scl, sda, **opts)
    host = Host(plan(*bound), ctx, poll=max(40, khz // 100))
    scope = Scope(target, host)
    return scope, host, target, (lambda: judge(scope, host, target, khz, scl, sda, expect)), int(ms * khz)


# -------------------------------------------------- the reference, which the judge is tested on
class Controller(Reference):
    """An SMBus host written from the specification alone. `fault` plants one mistake."""

    def __init__(self, ns, fault=None):
        super().__init__(ns)
        self.fault = fault
        self.nbit = 0

    def _bit(self, b):
        """One clock from SCL low: returns the line, or None after 25 ms of SCL low."""
        f, self.nbit = self.fault, self.nbit + 1
        yield from self.wait(0.5)
        self.drive(SDA, FREE if b else LOW)
        if f == "data late" and self.nbit == 13:
            self.drive(SDA, LOW if b else FREE)
        low = 3.9 if f == "low short" and self.nbit == 13 else 4.8
        yield from self.wait(low)
        if f == "data late" and self.nbit == 13:
            self.drive(SDA, FREE if b else LOW)
        self.drive(SCL, FREE)
        if not (yield from self.until(SCL, 1, 25000)):
            self.drive(SDA, FREE)
            return None
        yield from self.wait(2)
        v = self.level(SDA)
        if f == "extra clock" and self.nbit == 13:
            self.drive(SCL, LOW)
            yield from self.wait(4.8)
            self.drive(SCL, FREE)
            yield from self.wait(2.5)
        yield from self.wait(1.5 if f == "high short" and self.nbit == 13 else 3.3)
        self.drive(SCL, LOW)
        return v

    def _byte(self, send, ack):
        got = 0
        for i in range(8):
            b = 1 if send is None else send >> (7 - i) & 1
            if self.fault == "wrong bit" and self.nbit == 21:
                b ^= 1
            v = yield from self._bit(b)
            if v is None:
                return None
            got = got << 1 | v
        a = yield from self._bit(0 if ack or self.fault == "holds the ACK" and self.nbit > 20 else 1)
        return None if a is None else (got, a)

    def _start(self):
        if not self.oe >> SCL & 1:
            if self.fault != "bus busy too soon":
                yield from self.wait(5)
        else:
            yield from self.wait(0.5)
            self.drive(SDA, FREE)
            yield from self.wait(5)
            self.drive(SCL, FREE)
            yield from self.until(SCL, 1)
            yield from self.wait(3.0 if self.fault == "repeated START early" else 5)
        self.drive(SDA, LOW)
        yield from self.wait(4.5)
        self.drive(SCL, LOW)

    def _stop(self):
        yield from self.wait(0.5)
        self.drive(SDA, LOW)
        yield from self.wait(5)
        self.drive(SCL, FREE)
        yield from self.until(SCL, 1)
        yield from self.wait(4.5)
        self.drive(SDA, FREE)
        yield from self.wait(0 if self.fault == "bus busy too soon" else 5)

    def script(self):
        msg, inside = [], False
        while True:
            w = yield from self.take(5000 if inside else None)
            if w is None:                # the host is late
                yield from self._stop()
                while not self.level(SDA):
                    self.drive(SCL, LOW)
                    yield from self.wait(5)
                    self.drive(SCL, FREE)
                    yield from self.wait(5)
                    if self.level(SDA):
                        self.drive(SDA, LOW)
                        yield from self.wait(5)
                        self.drive(SDA, FREE)
                        yield from self.wait(5)
                inside = False
                yield from self.tell(0x800)
                continue
            op, byte = w >> 8, w & 255
            if op == 7:
                if inside and self.fault != "no STOP":
                    yield from self._stop()
                elif inside:
                    self.drive(SCL, FREE)
                    self.drive(SDA, FREE)
                inside = False
                continue
            if op == 1:
                yield from self._start()
                if not inside:
                    msg = []
                inside = True
            elif not inside:
                yield from self.tell(0x1000 | byte)
                continue
            if op == 5:
                byte = crc8(msg) ^ (1 if self.fault == "wrong code sent" else 0)
            r = yield from self._byte(byte if op in (1, 2, 5) else None, op == 3)
            if r is None:                # held low past the time-out
                yield from self.until(SCL, 1)
                yield from self._stop2()
                inside = False
                yield from self.tell(0x400)
                continue
            bad = op == 6 and r[0] != crc8(msg)
            if self.fault == "wrong code passed":
                bad = False
            if op != 5 and op != 6:
                msg.append(r[0])
            got = r[0] ^ (0x80 if self.fault == "wrong byte told" and op == 3 else 0)
            yield from self.tell(got | r[1] << 8 | bad << 9)

    def _stop2(self):
        """SCL is high, SDA perhaps too: a START and a STOP end whatever is left."""
        yield from self.wait(5)
        self.drive(SDA, LOW)
        yield from self.wait(5)
        self.drive(SDA, FREE)
        yield from self.wait(5)


# the fault, the case it is planted in, the rule that must catch it
CONTROLS = [
    ("low short", "every protocol", "tLOW"), ("high short", "every protocol", "tHIGH"),
    ("data late", "every protocol", "tSU:DAT"), ("wrong bit", "every protocol", "byte sent"),
    ("extra clock", "every protocol", "byte sent"), ("holds the ACK", "every protocol", "ACK slot"),
    ("repeated START early", "every protocol", "tSU:STA"), ("bus busy too soon", "every protocol", "tBUF"),
    ("no STOP", "every protocol", "START"), ("wrong code sent", "every protocol", "PEC"),
    ("wrong byte told", "every protocol", "reply byte"), ("wrong code passed", "wrong code from the target", "PEC flag"),
]


def reference(name, fault=None, khz=4000, cut=1.0):
    scope, host, target, verdict, ticks = setup(name, khz)
    host.machine = Controller(1e6 / khz, fault)
    host.machine.run(scope, int(ticks * cut))
    return verdict()


# builds the cases are run at: every case at the first, the first case at the others
BUILDS = [{"CLK_KHZ": 4000}, {"CLK_KHZ": 25000}, {"CLK_KHZ": 50000, "CTX": 2, "PIN_SCL": 6, "PIN_SDA": 7}]


def chip(name, equ):
    """setup() for a build of the program."""
    return setup(name, equ["CLK_KHZ"], equ.get("PIN_SCL", SCL), equ.get("PIN_SDA", SDA), equ.get("CTX", 0))


# the messages of the three cases of round 2 that let this through
DISTURBED = ["every protocol", "stretch after a byte", "wrong code from the target"]


def old_control(scope, khz=4000):
    """The disturbance of round 2's harness: the high phase of SCL nearest the middle of the run, held low instead.
    Returns the pin and the ticks."""
    e = scope.levels[SCL][1:]
    ups = [i for i in range(len(e) - 1) if e[i][1] == 1 and e[i + 1][0] - e[i][0] < 20 * khz / 1000]
    i = min(ups, key=lambda i: abs(i - len(e) / 2))
    return SCL, e[i][0], e[i + 1][0]
