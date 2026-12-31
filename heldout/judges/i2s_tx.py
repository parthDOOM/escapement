"""Judge for an I2S transmitter that is also the controller of the bus.

Source: NXP UM11732, I2S bus specification: data in two's complement, MSB first; WS changes one clock before the MSB,
0 for the left word; SD and WS are taken on the rising edge of SCK; clock high and low at least 0.35 T, outputs settled
within 0.8 T of the falling edge and held to the rising edge at least. What is sent when the host has nothing is not in
the specification: silence, counted (heldout/round2/sheets/i2s_tx.md)."""
from bench import HIGH, LOW, Host, Reference, Scope, Verdict

PROGRAM = "i2s_tx.asm"
SCK, WS, SD, UNDER = 0, 1, 2, 0xFF


def judge(scope, host, khz, fs, sck, ws, sd, frames, under=UNDER):
    v = Verdict()
    c = scope.levels[sck][1:]
    up = [t for t, x in c if x]
    v.count("clocks", len(up))
    if len(up) < 96:
        v.lacks("fewer than three frames")
        return v
    half = round(khz * 1000 / (64 * fs))
    first = up[0]
    for (a, x), (b, _) in zip(c, c[1:]):
        if a < first:
            continue
        if b - a != half:
            v.broke("SCK", a, f"{'high' if x else 'low'} for {b - a} ticks, {half} expected")
            break
    falls = [t for t, x in c if not x and t > first]
    k = 0
    for p, name in ((ws, "WS"), (sd, "SD")):
        k = 0
        for t, _ in scope.levels[p][1:]:
            if t <= first:
                continue
            while k + 1 < len(falls) and falls[k + 1] <= t:
                k += 1
            if not falls[k] <= t <= falls[k] + 0.8 * 2 * half:
                v.broke("settling", t, f"{name} changes {t - falls[k]} ticks after SCK fell")
                break
    # words: WS changes with the last bit of a word, so a word is the 16 bits up to the first with a new WS
    pos = [0, 0]
    lv = {ws: scope.levels[ws], sd: scope.levels[sd]}

    def taken(p, t):
        i = p == sd
        while pos[i] + 1 < len(lv[p]) and lv[p][pos[i] + 1][0] < t:    # what it was as SCK rose
            pos[i] += 1
        return lv[p][pos[i]][1]
    bits = [(taken(ws, t), taken(sd, t), t) for t in up]
    words, start = [], None
    for i in range(1, len(bits)):
        if bits[i][0] != bits[i - 1][0]:
            if start is not None and i + 1 - start != 16:
                v.broke("word length", bits[i][2], f"{i + 1 - start} clocks")
            if i >= 15:
                w = bits[i - 15:i + 1]
                words.append((bits[i - 1][0], sum(b[1] << 15 - j for j, b in enumerate(w)), w[0][2]))
            start = i + 1
    if words and words[0][0]:            # begin with a left word
        words = words[1:]
    sent = [(a[1] << 16 | b[1], a[2]) for a, b in zip(words[::2], words[1::2])]
    asked, i, silent = host.asked, 0, 0
    for w, t in sent:
        if i < len(asked) and w == asked[i]:
            i += 1
        elif w == 0:
            silent += 1
        else:
            v.broke("sample", t, f"{w:08X}, the host's next is {asked[i] if i < len(asked) else 0:08X}")
            break
    v.count("frames", i)
    v.count("silent", silent)
    if i < min(frames, len(asked)) or not host.done:
        v.lacks(f"{i} of {frames} frames")
    elif host.tape[under] not in (silent, silent + 1, silent + 2):    # the frame under way is counted already
        v.broke("silence count", scope.t, f"{host.tape[under]}, there were {silent}")
    return v


def feed(*blocks):
    def script(h):
        for b in blocks:
            if isinstance(b, float):
                yield from h.pause(int(b * h.frame))
            else:
                for w in b:
                    yield from h.push(w)
        yield from h.pause(int(3.2 * h.frame))
    return script


W = lambda left, right: (left & 0xFFFF) << 16 | right & 0xFFFF       # noqa: E731
TONE = [W(0x8000, 0x7FFF), W(-1, 0), W(1, -2), W(0x5555, 0xAAAA), W(0x0001, 0x8000), W(0xF00F, 0x0FF0)]
CASES = {
    "samples of every sign": ("clause", (TONE,), 6),
    "the channels differ": ("clause", ([W(0xFFFF, 0), W(0, 0xFFFF), W(0x8001, 0), W(0, 0x8001)],), 4),
    "a host that is late once": ("sheet", (TONE[:3], 5.0, TONE[3:]), 6),
    "late in the frame": ("sheet", (TONE[:2], 1.7, TONE[2:4], 2.45, TONE[4:]), 6),
}
BUILDS = [{"CLK_KHZ": 25000, "FS_HZ": 26000}, {"CLK_KHZ": 33333, "FS_HZ": 22050}, {"CLK_KHZ": 50000, "FS_HZ": 48000},
          {"CLK_KHZ": 25000, "FS_HZ": 16000, "CTX": 3, "PIN_SCK": 5, "PIN_WS": 7, "PIN_SD": 6}]


def setup(name, khz, fs, sck=SCK, ws=WS, sd=SD, ctx=0):
    _, blocks, frames = CASES[name]
    host = Host(feed(*blocks), ctx, poll=32)
    host.frame = khz * 1000 / fs
    scope = Scope(host)
    ticks = int((sum(b if isinstance(b, float) else len(b) for b in blocks) + 6) * host.frame)
    return scope, host, None, (lambda: judge(scope, host, khz, fs, sck, ws, sd, frames)), ticks


def chip(name, equ):
    return setup(name, equ["CLK_KHZ"], equ["FS_HZ"], equ.get("PIN_SCK", SCK), equ.get("PIN_WS", WS),
                 equ.get("PIN_SD", SD), equ.get("CTX", 0))


class Transmitter(Reference):
    H = 16

    def __init__(self, ns, fault=None):
        super().__init__(ns)
        self.fault, self.tape = fault, [0] * 256
        for p in (SCK, WS, SD):
            self.drive(p, LOW)

    def script(self):
        f, h = self.fault, self.H
        word = yield from self.take()
        t, n, last = self.t + 20, 0, 0
        while True:
            for i in range(32):
                ws = 1 if 15 <= i <= 30 else 0
                bit = word >> (31 - i) & 1
                if f == "WS with the MSB":
                    ws = 1 if i >= 16 else 0
                if f == "one bit late":
                    bit, last = last, bit
                if f == "wrong bit" and n == 2 and i == 9:
                    bit ^= 1
                yield 0, t
                self.drive(SCK, LOW)
                if f == "SD late" and n == 1:
                    yield 0, t + int(1.8 * h)
                self.drive(WS, HIGH if ws else LOW)
                self.drive(SD, HIGH if bit else LOW)
                if self.t < t + h:
                    yield 0, t + h
                self.drive(SCK, HIGH)
                t += 2 * h + (3 if f == "SCK uneven" and n == 1 and i == 5 else 0)
            n += 1
            if self.me.rx:
                word = self.me.rx.pop(0)
            else:
                word = 0
                self.tape[UNDER] += f != "no count"
                if f == "repeats when late":
                    word = 0x12345678


CONTROLS = [("wrong bit", "samples of every sign", "sample"), ("one bit late", "samples of every sign", "sample"),
            ("WS with the MSB", "samples of every sign", "sample"), ("SCK uneven", "samples of every sign", "SCK"),
            ("SD late", "samples of every sign", "SCK"), ("repeats when late", "a host that is late once", "sample"),
            ("no count", "a host that is late once", "silence count")]


def reference(name, fault=None, cut=1.0):
    khz = 25000
    scope, host, _, verdict, ticks = setup(name, khz, khz * 1000 / 64 / Transmitter.H)
    host.poll = 16
    host.machine = Transmitter(40, fault)
    host.machine.run(scope, int(ticks * cut))
    return verdict()
