"""Judge for the sensor end of an SDI-12 bus.

Source: SDI-12, Version 1.4, 20 February 2023 (SDI-12 Support Group), section 4 (characters, commands) and 7 (timing):
1200 baud, seven bits, even parity; a break is 12 ms of spacing or more, and 6.5 ms or less is none; after it 8.33 ms of
marking; a response starts 8.33 to 15 ms after the command, its characters at most 1.66 ms apart; the line is let go
within 7.5 ms; a sensor sleeps after 100 ms of marking, and needs a break after 87; every limit +-0.40 ms. A host that
has stopped is not in the text: the line must not be held for it, and an old answer must not go out for a new command
(ours). The words are those of heldout/round2/sheets/sdi12_sensor.md."""
import uarts
from bench import FREE, HIGH, LOW, Host, Party, Reference, Scope, Verdict, at

PROGRAM = "sdi12_sensor.asm"
PIN = 0
BIT = 1e6 / 1200


class Recorder(Party):
    """`play`: ("break", ms), ("mark", ms), ("cmd", text), ("bad", text): with a parity error in its second character.
    After each command it leaves the line alone for as long as the answer in `want` takes, 45 ms if there is none."""

    def __init__(self, ns, pin, play, want):
        super().__init__(ns)
        self.pin, self.play = pin, play
        self.turns = [45 if w is None else 21 + 8.34 * len(w) for w in want]
        self.said = []                   # (text, tick of the end of its last stop bit)

    def script(self):
        yield from self.wait(1000)
        for what, x in self.play:
            if what == "break":
                self.pull(self.pin, LOW)
                yield from self.wait(x * 1000)
                self.pull(self.pin, FREE)
            elif what == "mark":
                yield from self.wait(x * 1000)
            else:
                yield from self.wait(100)
                t0 = self.t
                for i, c in enumerate(x):
                    yield from uarts.sleep(self, t0 + i * 10 * BIT * 1000 / self.ns)
                    yield from uarts.send(self, self.pin, ord(c), BIT, bits=7, parity=int(what == "bad" and i == 1),
                                          high=FREE)
                self.said.append((x, self.t))
                yield from self.wait(self.turns[len(self.said) - 1] * 1000)


def judge(scope, host, rec, khz, pin, want, words):
    """`want`: for each command None or the text of the answer. `words`: what the host must have been told, or None."""
    v = Verdict()
    ms = khz
    b = BIT * khz / 1000
    lv, own = scope.levels[pin], scope.drives[pin]
    chars = [c for c in uarts.read(lv, b, bits=7, parity=0) if at(own, c[0]) == LOW]
    v.count("characters", len(chars))
    v.count("commands", len(rec.said))
    if len(rec.said) < len(want):
        v.lacks(f"{len(rec.said)} of {len(want)} commands")
    if scope.contention:
        v.broke("the line", scope.contention[0][0], "driven by both ends")
    ends = [e for _, e in rec.said] + [scope.t + 1]
    for (text, e), nxt, w in zip(rec.said, ends[1:], want):
        got = [c for c in chars if e - ms < c[0] < nxt - 9 * b * len(text)]
        said = "".join(chr(c[1]) for c in got)
        if w is None:
            if got:
                v.broke("answer", got[0][0], f"{said!r} to {text!r}, which is not for this sensor to answer")
            continue
        if not got:
            if scope.t - e > 20 * ms:
                v.broke("no answer", e, f"to {text!r}")
            else:
                v.lacks(f"the answer to {text!r}")
            continue
        if said != w:
            if got[-1][0] > scope.t - 12 * b and w.startswith(said):
                v.lacks("the last answer is cut off")
                continue
            v.broke("answer", got[0][0], f"{said!r} for {w!r}")
        if not all(c[2] and c[3] for c in got):
            v.broke("character", got[0][0], "a parity or stop bit is wrong")
        delay = (got[0][0] - e) / ms
        if not 8.33 - 0.40 <= delay <= 15.40:
            v.broke("response time", got[0][0], f"{delay:.2f} ms")
        for x, y in zip(got, got[1:]):
            if (y[0] - x[0] - 10 * b) / ms > 1.66:
                v.broke("gap", y[0], f"{(y[0] - x[0] - 10 * b) / ms:.2f} ms between characters")
                break
        z = got[-1][0] + 10 * b
        if z + 7.9 * ms < scope.t and at(own, round(z + 7.9 * ms)) != FREE:
            v.broke("letting go", round(z), "the line is still held 7.9 ms after the answer")
        v.count("answers")
    if host.done or words is None:
        if words is not None and host.words != words:
            v.broke("told", scope.t, f"{[hex(x) for x in host.words]} for {[hex(x) for x in words]}")
    else:
        v.lacks("the host got no further")
    if at(own, scope.t) != FREE:
        v.broke("letting go", scope.t, "the line is held at the end")
    return v


def pack(s):
    s = s.encode()
    s += bytes(-len(s) % 4)
    return [int.from_bytes(s[i:i + 4], "big") for i in range(0, len(s), 4)]


def told(cmd):
    return [1 << 24 | len(cmd)] + pack(cmd)


def reply(body):
    return [2 << 24 | len(body)] + pack(body)


WAKE = [("break", 12.5), ("mark", 9)]
ASK = ("cmd", "0!")
CASES = {   # source, the recorder, the answers, the host's part, what the host is told, ms
    "address, wildcard, change of address": ("clause", WAKE + [ASK, ("cmd", "?!"), ("cmd", "0Ab!"), ("cmd", "A!"),
                                                               ("cmd", "0!")], ["0\r\n", "0\r\n", None, None, "0\r\n"],
                                             "answers", None, 480),
    "a measurement and its data": ("clause", WAKE + [("cmd", "0M!"), ("cmd", "0D0!"), ASK],
                                   ["00012\r\n", "0+1.5-20\r\n", "0\r\n"], "answers", ["0M!", "0D0!"], 400),
    "other sensors, a parity error, a short spacing": ("clause", WAKE + [("cmd", "1M!")] + WAKE + [("bad", "0M!"), ASK,
                                                       ("mark", 110), ("break", 6.4), ("mark", 9), ("cmd", "0!")] + WAKE
                                                       + [ASK], [None, None, "0\r\n", None, "0\r\n"], "answers", [], 690),
    "asleep after 100 ms of marking": ("clause", WAKE + [ASK, ("mark", 96), ("cmd", "0!")] + WAKE + [ASK],
                                       ["0\r\n", None, "0\r\n"], "answers", [], 420),
    "a wildcard that is not the address query": ("defect", WAKE + [("cmd", "?M!")] + WAKE + [ASK], [None, "0\r\n"],
                                                 "answers", None, 280),
    "a host that has stopped": ("defect", WAKE + [("cmd", "0M!"), ("cmd", "0M!")] + WAKE + [ASK] + WAKE + [ASK],
                                [None, None, "0\r\n", "0\r\n"], "dead", None, 520),
    "an answer that comes too late": ("defect", WAKE + [("cmd", "0M!"), ("cmd", "0C!")] + WAKE + [ASK],
                                      [None, None, "0\r\n"], "late", None, 400),
}
CASES["address, wildcard, change of address"] = (
    "clause", WAKE + [ASK, ("cmd", "?!"), ("cmd", "0A7!"), ("cmd", "7!"), ("cmd", "0!")],
    ["0\r\n", "0\r\n", "7\r\n", "7\r\n", None], "answers", None, 480)
ANSWER = {"0M!": "0012", "0D0!": "+1.5-20", "0C!": "00199"}
BUILDS = [{"CLK_KHZ": 4000}, {"CLK_KHZ": 8000, "CTX": 1, "PIN": 6}]


def talk(part, khz):
    def script(h):
        if part == "dead":
            yield
            return
        while True:
            w = yield from h.reply(int(300 * khz))
            if w is None:
                return
            if w >> 24 != 1:
                continue
            n, text = w & 255, b""
            for _ in range(-(-n // 4)):
                text += (yield from h.reply()).to_bytes(4, "big")
            text = text[:n].decode()
            if part == "late":           # as the next command is being sent
                yield from h.pause(int((58 if text == "0M!" else 100) * khz))
            for x in reply(ANSWER.get(text, "??")):
                yield from h.push(x)
    return script


def setup(name, khz, pin=PIN, ctx=0):
    _, play, want, part, cmds, ms = CASES[name]
    rec = Recorder(1e6 / khz, pin, play, want)
    host = Host(talk(part, khz), ctx, poll=max(40, khz // 50))
    if part == "dead":
        host.step, host.drain = (lambda t, bus: (0, 0)), ()
    scope = Scope(rec, host)
    words = [x for c in cmds for x in told(c)] if cmds is not None else None

    def verdict():
        host.done = True                 # it only ever answers
        return judge(scope, host, rec, khz, pin, want, words if len(rec.said) == len(want) else None)
    return scope, host, rec, verdict, ms * khz


def chip(name, equ):
    return setup(name, equ["CLK_KHZ"], equ.get("PIN", PIN), equ.get("CTX", 0))


class Sensor(Reference):
    def __init__(self, ns, fault=None):
        super().__init__(ns)
        self.fault = fault

    def pull(self, pin, level):
        self.drive(pin, level)

    def _say(self, text, end):
        f = self.fault
        yield from uarts.sleep(self, end + 9e6 / self.ns * (1 if f != "answers after 20 ms" else 2.2))
        for i, c in enumerate(text):
            yield from uarts.send(self, PIN, ord(c), BIT, bits=7, parity=int(f == "odd parity"))
            if f == "slow between characters":
                yield from self.wait(2500)
        if f == "keeps the line":
            yield from self.wait(9000)
        self.drive(PIN, FREE)
        yield 0, self.t + 2

    def _send(self, w, wait):
        if len(self.me.tx) >= 2 and not (yield from self._room(wait)):
            return False
        self.me.tx.append(w)
        return True

    def _room(self, ms):
        end = self.t + self.ticks(ms * 1000)
        while len(self.me.tx) >= 2:
            if self.t >= end:
                return False
            yield 0, self.t + 8
        return True

    def script(self):
        f, addr, awake = self.fault, "0", False
        while True:
            text = ""
            while True:                  # one command, or a break, or sleep
                if not (yield from self.until(PIN, 0, 95000 if awake else None)):
                    awake = f == "never sleeps"
                    text = ""
                    continue
                t0 = self.t
                if not (yield from self.until(PIN, 1, 9000)):
                    yield from self.until(PIN, 1)
                    awake, text = True, ""
                    continue
                v, up = [], self.t
                for i in range(1, 10):
                    w = t0 + (i + 0.5) * BIT * 1000 / self.ns
                    if w > self.t:
                        yield 0, round(w)
                        v.append(self.level(PIN))
                    else:
                        v.append(int(w >= up))
                if not awake:
                    continue
                if sum(v[:8]) & 1 or not v[8]:
                    if f != "parity ignored":
                        text = "\0" * 9
                text += chr(sum(b << i for i, b in enumerate(v[:7])))
                if text[-1] == "!":
                    break
            end = t0 + 10 * BIT * 1000 / self.ns
            if "\0" in text:
                continue
            if text[0] == "?" and (text == "?!" or f == "wildcard for all"):
                yield from self._say(addr + "\r\n", end)
            elif text[0] != addr:
                awake = False
            elif len(text) == 2:
                yield from self._say(addr + "\r\n", end)
            elif text[1] == "A" and len(text) == 4:
                addr = text[2]
                yield from self._say(addr + "\r\n", end)
            else:
                self.me.rx.clear() if f != "sends what it finds" else None
                ok = True
                for w in told(text):
                    ok = ok and (yield from self._send(w, 7 if f != "waits for its host" else 1e6))
                if not ok:
                    continue
                words, limit = [], end + (8e6 if f != "sends what it finds" else 40e6) / self.ns
                while self.t < limit:
                    if self.me.rx:
                        words.append(self.me.rx.pop(0))
                        n = words[0] & 255
                        if len(words) == 1 - (-n // 4):
                            break
                    yield 0, self.t + 8
                else:
                    continue
                body = b"".join(w.to_bytes(4, "big") for w in words[1:])[:n].decode()
                yield from self._say(addr + body + "\r\n", end)


A, M = "address, wildcard, change of address", "a measurement and its data"
CONTROLS = [("answers after 20 ms", A, "response time"), ("odd parity", A, "character"), ("slow between characters", A, "gap"),
            ("keeps the line", A, "letting go"), ("never sleeps", "asleep after 100 ms of marking", "answer"),
            ("parity ignored", "other sensors, a parity error, a short spacing", "answer"),
            ("wildcard for all", "a wildcard that is not the address query", "answer"),
            ("waits for its host", "a host that has stopped", "no answer"),
            ("sends what it finds", "an answer that comes too late", "answer")]


def reference(name, fault=None, cut=1.0):
    scope, host, _, verdict, ticks = setup(name, 100)
    if name != "a host that has stopped":
        host.poll = 5
    host.machine = Sensor(10000, fault)
    host.machine.run(scope, int(ticks * cut))
    return verdict()
