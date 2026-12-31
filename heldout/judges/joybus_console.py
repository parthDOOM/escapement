"""Judge for the console's side of the N64 and GameCube controller bus.

Sources, both by the community: the Joybus implementation notes at sites.google.com/site/consoleprotocols and the PIO
program github.com/Doridian/Joybus-PIO. A bit is 4 us: low 1 us and high 3 for a 1, low 3 and high 1 for a 0, most
significant first. The console ends with a stop bit, low 1 us. The controller answers with the same bits by its own
clock, and ends with a stop bit, low 2 us. The console's low times are held to 0.15 us here and its bits to 5%
(ours); the controller's clock is up to 5% off (ours). The words are those of heldout/round2/sheets/joybus_console.md."""
from bench import FREE, HIGH, LOW, Host, Party, Reference, Scope, Verdict
from uarts import sleep

PROGRAM = "joybus_console.asm"
DATA = 0


class Pad(Party):
    """`answers`: for each command in turn, None for silence or (bytes, options): rate (of its bits: 0.95 is 5% fast),
    wait (us after the console's stop bit), cut (bits sent before it falls silent), nostop, stuck (a bit held low)."""

    def __init__(self, ns, pin, answers):
        super().__init__(ns)
        self.pin, self.answers = pin, list(answers)
        self.sent = []                   # what a console can make of each answer: (bytes, short, no stop bit)

    def script(self):
        for a in self.answers:
            yield from self.until(self.pin, 0)
            while True:                  # the end of the command: high for 8 us
                yield from self.until(self.pin, 1)
                rose = self.t
                if not (yield from self.until(self.pin, 0, 8)):
                    break
            if a is None:
                self.sent.append((b"", True, False))
                yield from self.wait(100)
                continue
            data, o = a
            us = 1000 / self.ns
            yield from sleep(self, rose + max(8.1, o.get("wait", 8.1)) * us)
            bits = [b >> 7 - i & 1 for b in data for i in range(8)][:o.get("cut")]
            t0, bit = self.t, 4 * o.get("rate", 1) * us
            for n, b in enumerate(bits):
                yield from sleep(self, t0 + n * bit)
                self.pull(self.pin, LOW)
                yield from sleep(self, t0 + (n + (0.25 if b else 0.75)) * bit)
                self.pull(self.pin, FREE)
            yield from sleep(self, t0 + len(bits) * bit)
            if o.get("stuck"):
                self.pull(self.pin, LOW)
                yield from self.wait(40)
                self.pull(self.pin, FREE)
            elif o.get("cut") is None and not o.get("nostop"):
                self.pull(self.pin, LOW)
                yield from sleep(self, t0 + (len(bits) + 0.5) * bit)
                self.pull(self.pin, FREE)
            yield 0, self.t + 3          # let the line rise before listening again
            self.sent.append((bytes(data[:len(bits) // 8]), o.get("cut") is not None, bool(o.get("nostop"))))


def judge(scope, host, pad, khz, pin):
    v = Verdict()
    us = khz / 1000
    lv = scope.levels[pin]
    if any(s == HIGH for _, s in scope.drives[pin]):
        v.broke("open drain", 0, "the line driven high")
    own = scope.drives[pin]
    lows = [(a, b) for (a, s), (b, _) in zip(own, own[1:]) if s == LOW]
    cmds = []
    for a, b in lows:
        if cmds and a - cmds[-1][-1][0] < 6 * us:
            cmds[-1].append((a, b))
        else:
            cmds.append([(a, b)])
    asked = [w for w in host.asked]
    v.count("commands", len(cmds))
    for c, w in zip(cmds, asked):
        n = (w >> 6 & 3) * 8
        want = [w >> 31 - i & 1 for i in range(n)] + [1]
        if len(c) != n + 1:
            v.broke("command", c[0][0], f"{len(c)} bits for {n} and a stop bit")
            continue
        for i, ((a, b), x) in enumerate(zip(c, want)):
            low, right = (b - a) / us, 1 if x else 3
            if abs(low - right) > 0.15:
                other = 3 if x else 1
                v.broke("command" if abs(low - other) <= 0.15 else "bit shape", a, f"bit {i} is low for {low:.2f} us")
                break
            if i and abs((a - c[i - 1][0]) / us - 4) > 0.2:
                v.broke("bit shape", a, f"bit {i - 1} lasts {(a - c[i - 1][0]) / us:.2f} us")
                break
    words = list(host.words)
    done = 0
    for i, w in enumerate(asked):
        if i >= len(cmds) or i >= len(pad.sent) or not words:
            break
        data, short, nostop = pad.sent[i]
        need = w & 63
        got = data[:need]
        st = words.pop(0)
        missing = len(got) < need
        if st & 0xFF != len(got):
            v.broke("status", scope.t, f"{st & 0xFF} bytes read, {len(got)} came")
        elif bool(st & 0x100) != missing:
            v.broke("status", scope.t, f"command {i}: {st:03X}, the answer was {'short' if missing else 'whole'}")
        elif not missing and bool(st & 0x200) != nostop:
            v.broke("status", scope.t, f"command {i}: {st:03X}, the stop bit was {'missing' if nostop else 'there'}")
        k = -(-len(got) // 4)
        if len(words) < k:
            v.lacks("the bytes of an answer")
            break
        told = b"".join(x.to_bytes(4, "big") for x in words[:k])
        words = words[k:]
        if told != got + bytes(-len(got) % 4):
            v.broke("answer", scope.t, f"{told.hex(' ')} for {got.hex(' ')}")
        done += 1
    if done < len(pad.answers) or not host.done:
        v.lacks(f"{done} of {len(pad.answers)} commands were answered")
    if words:
        v.broke("status", scope.t, f"{len(words)} words too many")
    if host.done and lv[-1][1] == 0:
        v.broke("rest", scope.t, "the line is left low")
    v.count("answers", done)
    return v


def cmd(b, n):
    return int.from_bytes(bytes(b) + bytes(3 - len(b)), "big") << 8 | len(b) << 6 | n


ID, POLL = cmd([0x00], 3), cmd([0x01], 4)
LAST = (POLL, (b"\x80\x01\x7f\x81", {}))
Z = bytes(4)
CASES = {   # source, [(word, the controller's answer)]
    "identity and state": ("clause", [(ID, (b"\x05\x00\x02", {})), (POLL, (b"\xff\x00\xa5\x5a", {}))]),
    "a GameCube poll of three bytes": ("clause", [(cmd([0x40, 0x03, 0x00], 8), (bytes(range(0x70, 0x78)), {}))]),
    "33 bytes": ("clause", [(cmd([0x02, 0x80, 0x01], 33), (bytes((i * 37) & 255 for i in range(33)), {}))]),
    "all 0, the controller 5% fast": ("defect", [(POLL, (Z, {"rate": 0.95})), (cmd([2, 0, 0], 33), (bytes(33), {"rate": 0.95}))]),
    "all 0": ("defect", [(POLL, (Z, {})), (POLL, (b"\x00\xff\x00\xff", {}))]),
    "the controller 5% slow": ("clause", [(POLL, (b"\x00\xff\xa5\x18", {"rate": 1.05}))]),
    "a controller that thinks for 90 us": ("sheet", [(POLL, (b"\x12\x34\x56\x78", {"wait": 90}))]),
    "no controller": ("sheet", [(ID, None), (POLL, None)]),
    "an answer that breaks off": ("sheet", [(POLL, (b"\x12\x34\x56\x78", {"cut": 19}))]),
    "no stop bit": ("sheet", [(POLL, (b"\x12\x34\x56\x78", {"nostop": True}))]),
}
BUILDS = [{"CLK_KHZ": 20000}, {"CLK_KHZ": 33333, "CTX": 3, "PIN_DATA": 7}, {"CLK_KHZ": 50000}]


def setup(name, khz, pin=DATA, ctx=0):
    ex = CASES[name][1] + [LAST]
    pad = Pad(1e6 / khz, pin, [a for _, a in ex])

    def script(h):
        for w, _ in ex:
            yield from h.push(w)
            st = yield from h.reply()
            for _ in range(-(-(st & 0xFF) // 4)):
                yield from h.reply()
            yield from h.pause(int(60 * khz / 1000))
    host = Host(script, ctx, poll=40)
    scope = Scope(pad, host)
    us = sum(((w >> 6 & 3) * 8 + (w & 63) * 8) * 4.3 + 320 for w, _ in ex)
    return scope, host, pad, (lambda: judge(scope, host, pad, khz, pin)), int(us * khz / 1000)


def chip(name, equ):
    return setup(name, equ["CLK_KHZ"], equ.get("PIN_DATA", DATA), equ.get("CTX", 0))


class Console(Reference):
    def __init__(self, ns, fault=None):
        super().__init__(ns)
        self.fault = fault

    def script(self):
        f = self.fault
        while True:
            w = yield from self.take()
            us, t0 = 1000 / self.ns, self.t + 10
            bits = [w >> 31 - i & 1 for i in range((w >> 6 & 3) * 8)] + [1]
            if f == "no stop bit":
                bits.pop()
            for i, b in enumerate(bits):
                if f == "wrong bit" and i == 7:
                    b ^= 1
                bit = 4.4 if f == "10% slow" else 4
                yield from sleep(self, t0 + i * bit * us)
                self.drive(DATA, LOW)
                yield from sleep(self, t0 + (i * bit + (1 if b else 3 if f != "0 too short" else 2.5)) * us)
                self.drive(DATA, FREE)
            got, n, need, wait, stop = 0, 0, (w & 63) * 8, 100, True
            yield 0, self.t + 2
            t0 = None
            while n < need:
                if not (yield from self.until(DATA, 0, wait)):
                    break
                t0 = self.t if t0 is None else t0
                if f == "reads by its own clock":
                    yield from sleep(self, t0 + (4 * n + 2) * us)
                else:
                    yield from self.wait(2)
                got, n, wait = got << 1 | self.level(DATA), n + 1, 8
                if not (yield from self.until(DATA, 1, 8)):
                    n -= 1
                    got >>= 1
                    break
            whole = n // 8
            if n == need:
                stop = yield from self.until(DATA, 0, 8)
                yield from self.until(DATA, 1, 8)
            st = whole | (n < need) << 8 | (not stop) << 9
            if f == "says nothing of a short answer":
                st &= 0xFF
            yield from self.tell(st)
            b = (got >> n % 8).to_bytes(whole, "big") if whole else b""
            b += bytes(-whole % 4)
            for i in range(0, len(b), 4):
                yield from self.tell(int.from_bytes(b[i:i + 4], "big"))


A = "identity and state"
CONTROLS = [("wrong bit", A, "command"), ("no stop bit", A, "command"), ("10% slow", A, "bit shape"),
            ("0 too short", A, "bit shape"), ("reads by its own clock", "all 0, the controller 5% fast", "answer"),
            ("says nothing of a short answer", "an answer that breaks off", "status")]


def reference(name, fault=None, cut=1.0):
    scope, host, _, verdict, ticks = setup(name, 20000)
    host.machine = Console(50, fault)
    host.machine.run(scope, int(ticks * cut))
    return verdict()
