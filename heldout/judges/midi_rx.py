"""Judge for a MIDI receiver.

Source: MIDI 1.0 Detailed Specification, as summarised by the MIDI Association (Summary of MIDI 1.0 Messages): 31,250
bit/s +- 1%, a start bit, eight data bits, a stop bit; running status for channel messages; System Real-Time bytes
anywhere, even inside another message; System Common messages end the running status. What a framing error does is not in
the summary. Here (ours) the byte is not taken, what was begun with it is not completed, and a receiver may report more
broken bytes until the line has rested for a character: many UARTs take a line that is still low for a start bit. The
words are those of heldout/round2/sheets/midi_rx.md."""
import random

import uarts
from bench import FREE, HIGH, LOW, Host, Party, Reference, Scope, Verdict

PROGRAM = "midi_rx.asm"
IN, TAPE = 0, 0xFE
LEN = {0x8: 2, 0x9: 2, 0xA: 2, 0xB: 2, 0xC: 1, 0xD: 1, 0xE: 2}
COMMON = {0xF1: 1, 0xF2: 2, 0xF3: 1, 0xF4: 0, 0xF5: 0, 0xF6: 0, 0xF7: 0}


def meaning(chars):
    """The words the host must get for [(byte, stop bit)], and the number of stray data bytes."""
    words, stray = [], 0
    status = need = None                 # the status in force, and its data bytes
    data, sysex = [], False
    for b, stop in chars:
        if not stop:
            words.append(0x02000000 | b)
            status, data, sysex = None, [], False
        elif b >= 0xF8:
            words.append(b << 16)
        elif b >= 0x80:
            sysex, data = b == 0xF0, []
            if b < 0xF0:
                status, need = b, LEN[b >> 4]
            elif COMMON.get(b):
                status, need = b, COMMON[b]
            else:
                status = None
                words.append(b << 16)
        elif sysex:
            words.append(0x01000000 | b)
        elif status is None:
            stray += 1
        else:
            data.append(b)
            if len(data) == need:
                words.append(status << 16 | data[0] << 8 | (data[1] if need == 2 else 0))
                data = []
                if status >= 0xF0:
                    status = None
    return words, stray


class Sender(Party):
    """`play`: bytes, ("gap", us), or ("bad", byte) for one whose stop bit is low."""

    def __init__(self, ns, pin, play, rate=1.0):
        super().__init__(ns)
        self.pin, self.play, self.bit = pin, play, 32 / rate

    def script(self):
        self.pull(self.pin, HIGH)
        yield from self.wait(200)
        for x in self.play:
            if isinstance(x, tuple) and x[0] == "gap":
                yield from self.wait(x[1])
            else:
                bad = isinstance(x, tuple)
                yield from uarts.send(self, self.pin, x[1] if bad else x, self.bit, bad_stop=bad,
                                      stops=1 if not bad else 1.2)
                if bad:
                    yield from self.wait(11 * self.bit)     # a character of rest: any receiver finds its feet


def judge(scope, host, sender, khz, pin, tape=TAPE):
    v = Verdict()
    bit = sender.bit * khz / 1000
    chars = [(b, stop) for _, b, _, stop in uarts.read(scope.levels[pin], bit)]
    v.count("bytes", len(chars))
    planned = [x for x in sender.play if not (isinstance(x, tuple) and x[0] == "gap")]
    if len(chars) < len(planned):
        v.lacks(f"{len(chars)} of {len(planned)} bytes were on the line")
    want, stray = meaning(chars)
    got, own = [], False
    for w in host.words:                 # broken bytes straight after a broken byte count once
        if not (own and w >> 24 == 2):
            got.append(w)
        own = w >> 24 == 2
    v.count("words", len(got))
    if not chars or not want:
        v.lacks("nothing to judge")
        return v
    for i, (g, w) in enumerate(zip(got, want)):
        if g != w:
            v.broke("message", scope.t, f"word {i} is {g:07X}, the line said {w:07X}")
            break
    else:
        if len(got) > len(want):
            v.broke("message", scope.t, f"{len(got) - len(want)} words too many")
        elif len(got) < len(want) and len(chars) >= len(planned):
            v.broke("message lost", scope.t, f"{len(got)} words for {len(want)}, the first missing {want[len(got)]:07X}")
    if len(got) == len(want) and host.tape[tape] != stray:
        v.broke("stray bytes", scope.t, f"counted {host.tape[tape]}, there were {stray}")
    if any(s != FREE for _, s in scope.drives[pin][1:]):
        v.broke("input", scope.t, "the receiver drove its input")
    return v


_r = random.Random(1983)
LAST = [("gap", 400), 0x9F, 0x45, 0x40]    # the next message
NOISE = [_r.choice([_r.randrange(128), _r.randrange(128), _r.randrange(0x80, 0x100)]) for _ in range(120)]
CASES = {   # source, what is sent, rate
    "one of each": ("clause", [0x80, 1, 2, 0x91, 3, 4, 0xA2, 5, 6, 0xB3, 7, 8, 0xC4, 9, 0xD5, 10, 0xE6, 11, 12, 0xF1, 13,
                               0xF2, 14, 15, 0xF3, 16, 0xF6, 0xF8, 0xFA, 0xFE, 0xFF] + LAST, 1.0),
    "running status": ("clause", [0x90, 0x3C, 0x64, 0x3D, 0x65, 0x3E, 0, 0xC1, 5, 6, 7, 0xF6, 9, 0x9A, 1, 2] + LAST, 1.0),
    "real-time bytes inside messages": ("clause", [0x90, 0xF8, 0x3C, 0xFA, 0xFE, 0x64, 0x3D, 0xFC, 0x65, 0xF0, 1, 0xF8, 2,
                                                   0xF7] + LAST, 1.0),
    "system exclusive": ("clause", [0xF0, 0x7E, 0x7F, 9, 1, 0xF7, 0xF0, 1, 2, 0x90, 0x3C, 0x64, 5] + [6] + LAST, 1.0),
    "stray data": ("clause", [1, 2, 0xF2, 3, 4, 5, 0xF6, 6, 0xF4, 7, 0xF5] + LAST, 1.0),
    "framing error in a message": ("defect", [0x90, 0x3C, 0x64, 0x3D, 0x65, ("bad", 0x3E), 0x66, 0x3F, 0x67, 0x80, 0x3C,
                                              0x40] + LAST, 1.0),
    "120 random bytes, 1% fast": ("defect", NOISE + LAST, 1.01),
    "120 random bytes, 1% slow": ("clause", NOISE + LAST, 0.99),
    "a long run of data, 1% fast": ("defect", [0xC0] + [i % 128 for i in range(60)] + LAST, 1.01),
}
BUILDS = [{"CLK_KHZ": 8000}, {"CLK_KHZ": 25000}, {"CLK_KHZ": 50000, "CTX": 1, "PIN_IN": 6}]


def setup(name, khz, pin=IN, ctx=0, tape=TAPE):
    _, play, rate = CASES[name]
    s = Sender(1e6 / khz, pin, play, rate)
    host = Host(lambda h: iter(()), ctx, poll=max(40, khz // 80))
    scope = Scope(s, host)
    us = 200 + sum(x[1] if isinstance(x, tuple) and x[0] == "gap" else 330 for x in play) + 1000
    return scope, host, s, (lambda: judge(scope, host, s, khz, pin, tape)), us * khz // 1000


def chip(name, equ):
    return setup(name, equ["CLK_KHZ"], equ.get("PIN_IN", IN), equ.get("CTX", 0))


class Receiver(Reference):
    """Written from the summary. `fault` plants one mistake."""

    def __init__(self, ns, fault=None):
        super().__init__(ns)
        self.fault, self.tape = fault, [0] * 256

    def script(self):
        f, status, data, sysex, bytes_ = self.fault, 0, [], False, 0
        yield from self.wait(50)
        while True:
            yield from self.until(IN, 0)
            t0, v = self.t, 0
            for i in range(9):
                yield from uarts.sleep(self, t0 + (i + 1.5) * 32000 / self.ns)
                v |= self.level(IN) << i
            b, stop, bytes_ = v & 255, v >> 8, bytes_ + 1
            if f == "one bit wrong" and bytes_ == 6:
                b ^= 2
            if f == "loses a byte" and bytes_ == 9:
                continue
            if not stop:
                if f != "passes a bad byte":
                    yield from self.tell(0x02000000 | b)
                    if f != "keeps the status":
                        status, sysex = 0, False
                    data = []
                yield from self.until(IN, 1)
                continue
            if b >= 0xF8:
                yield from self.tell(b << 16)
                if f == "real-time ends a message":
                    data = []
                continue
            if b >= 0x80:
                data, sysex = [], b == 0xF0
                n = LEN[b >> 4] if b < 0xF0 else COMMON.get(b, 0)
                status = b if n else 0
                if not n:
                    yield from self.tell(b << 16)
                continue
            if sysex:
                yield from self.tell(0x01000000 | b)
            elif not status:
                self.tape[TAPE] += f != "no count"
            else:
                data.append(b)
                if len(data) == n:
                    yield from self.tell(status << 16 | data[0] << 8 | (data[1] if n == 2 else 0))
                    data = []
                    if status >= 0xF0 or f == "no running status":
                        status = 0


CONTROLS = [("one bit wrong", "one of each", "message"), ("loses a byte", "one of each", "message"),
            ("real-time ends a message", "real-time bytes inside messages", "message"),
            ("no running status", "running status", "message"), ("no count", "stray data", "stray bytes"),
            ("keeps the status", "framing error in a message", "message"),
            ("passes a bad byte", "framing error in a message", "message")]


def reference(name, fault=None, cut=1.0):
    scope, host, _, verdict, ticks = setup(name, 2000)
    host.machine = Receiver(500, fault)
    host.machine.run(scope, int(ticks * cut))
    return verdict()
