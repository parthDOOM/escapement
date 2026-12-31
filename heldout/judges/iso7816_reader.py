"""Judge for a smart card reader: T = 0 characters and the answer to reset.

Source: ETSI TS 102 221 V18.4.0 (2026-05), 5.1.4 (clock 1 to 5 MHz, high 40 to 60% of the period), 7.2.1 (character),
7.2.2.1 (12 etu between leading edges), 7.2.2.4 (error signal and repetition). The reset, RST low for 400 clocks, is
ISO/IEC 7816-3's as secondary sources give it, and the only thing here taken from it. An etu is 372 clocks. The words to
and from the host are those of heldout/round2/sheets/iso7816_reader.md.

The card has no time of its own, so every time here is counted in clocks of CLK, and CLK itself against the outside."""
from bisect import bisect_right

from bench import FREE, HIGH, LOW, Host, Party, Reference, Scope, Verdict, at

PROGRAM = "iso7816_reader.asm"
IO, CLK, RST = 0, 1, 2
ETU = 372
TS = {0x3B: 0, 0x3F: 1}                  # direct, inverse


def levels(byte, inverse, parity_wrong=False):
    """The ten levels of a character, the start bit first."""
    one = sum(byte >> i & 1 for i in range(8)) & 1
    bits = [byte >> (7 - i if inverse else i) & 1 for i in range(8)] + [one ^ parity_wrong]
    return [0] + [b ^ inverse for b in bits]


def decode(lv, inverse):
    """(byte, parity right) of nine levels after the start bit."""
    b = [x ^ inverse for x in lv]
    v = sum(x << (7 - i if inverse else i) for i, x in enumerate(b[:8]))
    return v, sum(b) % 2 == 0


# -------------------------------------------------------------------------------- the card
class Card(Party):
    """`play` is what it does after a reset: ("send", byte, {options}) and ("get", times refused). Options: `bad` sends it
    once with wrong parity, `off` moves its edges by so many etu, `raw` sends these levels instead."""

    def __init__(self, ns, io, clk, rst, inverse, play, late=600):
        super().__init__(ns)
        self.io, self.clk, self.rst = io, clk, rst
        self.inverse, self.play, self.late = inverse, play, late
        self.got = []

    def _clocks(self, n):
        yield 0, self.t + max(1, round(n * self.cp))

    def script(self):
        yield from self.until(self.rst, 0)
        while True:
            yield from self.until(self.rst, 1)
            yield from self.until(self.clk, 0)
            yield from self.until(self.clk, 1)
            a = self.t
            for _ in range(8):
                yield from self.until(self.clk, 0)
                yield from self.until(self.clk, 1)
            self.cp = (self.t - a) / 8
            self.last = self.t - 12 * ETU * self.cp + self.late * self.cp
            for what, *arg in self.play:
                yield from (self._send(*arg) if what == "send" else self._get(*arg))
            yield from self.until(self.rst, 0)

    def _sleep(self, tick):
        if tick > self.t:
            yield 0, round(tick)

    def _send(self, byte, opt=None):
        opt = opt or {}
        e = ETU * self.cp
        wrong = opt.get("bad", False)
        while True:
            yield from self._sleep(self.last + opt.get("gap", 12) * e)
            t0 = self.last = self.t
            lv = opt.get("raw") or levels(byte, self.inverse, wrong)
            for n, x in enumerate(lv):
                if n:
                    yield from self._sleep(t0 + (n + opt.get("off", 0)) * e)
                self.pull(self.io, LOW if not x else FREE)
            yield from self._sleep(t0 + 10 * e)
            self.pull(self.io, FREE)
            yield from self._sleep(t0 + 11 * e)
            if self.level(self.io):
                return
            wrong = False                # refused: again, 2 etu after that at the earliest
            yield from self._sleep(t0 + 13 * e)

    def _get(self, refuse=0):
        e = ETU * self.cp
        while True:
            yield from self.until(self.io, 0)
            t0 = self.last = self.t
            lv = []
            for n in range(1, 10):
                yield from self._sleep(t0 + (n + 0.5) * e)
                lv.append(self.level(self.io))
            v, right = decode(lv, self.inverse)
            if right and refuse <= 0:
                self.got.append(v)
                yield from self._sleep(t0 + 10.6 * e)
                return
            refuse -= 1
            yield from self._sleep(t0 + 10.5 * e)
            self.pull(self.io, LOW)
            yield from self._sleep(t0 + 12 * e)
            self.pull(self.io, FREE)
            yield 0, self.t + 3          # let the line rise before looking for the next start bit


# ------------------------------------------------------------------------------- the judge
def judge(scope, host, card, khz, io, clk, rst, want, notes=0, clocks_only=False) -> Verdict:
    """`want`: the words the host must get. `notes`: characters the reader must have refused."""
    v = Verdict()
    us = khz / 1000
    up = [t for t, x in scope.levels[clk][1:] if x]
    down = [t for t, x in scope.levels[clk][1:] if not x]
    if len(up) < 100:
        v.lacks("CLK did not run")
        return v
    for a, b in zip(up, up[16:]):        # the rate over 16 clocks, so a tick more or less does not count
        f = 16 * us / (b - a)
        if not 0.999 <= f <= 5.001:
            v.broke("CLK rate", a, f"{f:.3f} MHz")
            break
    i = 0
    for a, b in zip(up, up[1:]):
        while down[i] < a:
            i += 1
        if down[i] < b and not 0.4 <= (down[i] - a) / (b - a) <= 0.6:
            v.broke("CLK duty", a, f"high {100 * (down[i] - a) / (b - a):.0f}% of the period")
            break
    v.count("clocks", len(up))
    if clocks_only:
        return v

    def clocks(t):
        k = bisect_right(up, t) - 1
        return k + (t - up[k]) / (up[min(k + 1, len(up) - 1)] - up[k] or 1) if 0 <= k < len(up) - 1 else float(k)

    # the reset
    rises = [t for t, x in scope.levels[rst][1:] if x]
    if not rises:
        v.lacks("RST never went high")
        return v
    for t in rises:
        low = max(a for a, x in scope.levels[rst] + [(0, 0)] if not x and a < t)
        if clocks(t) - max(0, clocks(low)) < 400:
            v.broke("reset", t, f"RST low for {clocks(t) - max(0, clocks(low)):.0f} clocks")
        if at(scope.levels[io], t) == 0:
            v.broke("reset", t, "I/O low when RST rises")
    for t, s in scope.drives[io]:
        if s == HIGH:
            v.broke("open drain", t, "I/O driven high")

    # characters: a falling edge of I/O outside a character starts one
    wave = scope.levels[io]
    own = scope.drives[io]
    chip = {t for t, _ in own}
    chars, busy = [], -1.0
    for t, x in wave[1:]:
        if x or t < rises[0]:
            continue
        c = clocks(t)
        if c < busy:
            continue
        mine = at(own, t) == LOW
        lv, bad = [], None
        for n in range(1, 10):
            s = _tick(up, c + (n + 0.5) * ETU)
            lv.append(at(wave, s) if s is not None else None)
        if None in lv:
            v.lacks("a character was cut off by the end of the run")
            break
        for a, y in wave[1:]:            # each of its edges at (n +- 0.2) etu
            n = (clocks(a) - c) / ETU if t < a else 0
            if n > 10.2:
                break
            if n > 0 and abs(n - round(n)) > 0.2 + 0.004 and bad is None and a in chip:
                bad = (a, n)
        if mine and bad:
            v.broke("bit timing", bad[0], f"an edge at {bad[1]:.2f} etu")
        # the error signal
        sig = [(clocks(a) - c) / ETU for a, y in wave[1:] if y == 0 and a > t and clocks(a) < c + 11.2 * ETU
               and clocks(a) > c + 10.05 * ETU]
        end = None
        if sig:
            end = next(((clocks(a) - c) / ETU for a, y in wave[1:] if y and (clocks(a) - c) / ETU > sig[0]), None)
        chars.append({"t": t, "c": c, "mine": mine, "lv": lv, "sig": sig[0] if sig else None, "end": end,
                      "sig_mine": bool(sig) and at(own, _tick(up, c + (sig[0] + 0.1) * ETU) or t) == LOW,
                      "touched": any(s == LOW and c + 0.05 * ETU < clocks(a) < c + 10.2 * ETU for a, s in own)})
        busy = c + (end if sig and end else 10.2) * ETU
    v.count("characters", len(chars))

    # what the card sent, as the host should see it, and what the reader sent
    inverse, first, told, sent, prev, refusals = 0, True, [], [], None, 0
    for ch in chars:
        c, lv = ch["c"], ch["lv"]
        if prev is not None and ch["mine"]:
            gap = (c - prev["c"]) / ETU
            if gap < 12 - 0.005:
                v.broke("guard time", ch["t"], f"{gap:.2f} etu after the last character")
            if prev["mine"] and prev["sig"] is not None and gap < 13 - 0.2:
                v.broke("repetition", ch["t"], f"{gap:.2f} etu after a refused character")
        prev = ch
        if ch["mine"]:
            b, right = decode(lv, inverse)
            if not right:
                v.broke("parity", ch["t"], f"sent {b:02X} with odd parity")
            sent.append((b, ch["sig"] is not None, ch["t"]))
            if ch["sig_mine"]:
                v.broke("error signal", ch["t"], "on the reader's own character")
            continue
        if ch["touched"]:
            v.broke("card's bits", ch["t"], "the reader pulled I/O while the card was sending")
        if first:
            first = False
            t3b, t3f = decode(lv, 0), decode(lv, 1)
            if t3b == (0x3B, True):
                told.append(0x3B)
            elif t3f == (0x3F, True):
                inverse = 1
                told.append(0x3F)
            else:
                told.append(None)        # no TS: 1xx with whatever levels
            continue
        b, right = decode(lv, inverse)
        if right:
            told.append(b)
            if ch["sig_mine"]:
                v.broke("error signal", ch["t"], f"on {b:02X}, whose parity is right")
        else:
            refusals += 1
            if not ch["sig_mine"]:
                v.broke("error signal", ch["t"], f"none on {b:02X}, whose parity is wrong")
            elif not 10.3 - 0.005 <= ch["sig"] <= 10.7 + 0.005:
                v.broke("error signal", ch["t"], f"starts at {ch['sig']:.2f} etu")
            elif ch["end"] is None or not 0.995 <= ch["end"] - ch["sig"] <= 2.005:
                v.broke("error signal", ch["t"], f"lasts {(ch['end'] or 99) - ch['sig']:.2f} etu")

    # the reader's characters against the host's words: a refused one comes again, the same
    orders = [w & 255 for w in host.asked if w >> 24 == 2]
    k = 0
    for b, refused, t in sent:
        if k >= len(orders):
            v.broke("byte sent", t, f"{b:02X} that nobody asked for")
            break
        if b != orders[k]:
            v.broke("byte sent", t, f"{b:02X} for {orders[k]:02X}")
        if not refused:
            k += 1
    given_up = [w for w in host.words if w >> 8 == 2]
    if k < len(orders) and not given_up:
        v.lacks(f"{len(orders) - k} bytes not sent")
        # added after the first score: a byte in hand, the line idle, and nothing sent for 40 etu
        since = max([t for t, _, w in host.log if w >> 24 == 2][k], chars[-1]["t"] if chars else 0)
        if clocks(scope.t) - clocks(since) > 40 * ETU:
            v.broke("byte not started", since, f"{orders[k]:02X} was not sent in 40 etu of an idle line")

    # the words the host got
    words = [w for w in host.words if w >> 8 != 2]
    shown = [x if x is not None else words[i] if i < len(words) and words[i] >> 8 == 1 else 0x100
             for i, x in enumerate(told)]
    for i, (a, b) in enumerate(zip(words, shown)):
        if a != b:
            v.broke("byte told", chars[0]["t"], f"word {i}: {a:03X} for {b:03X}")
            break
    if len(words) > len(shown):
        v.broke("byte told", scope.t, f"{len(words) - len(shown)} words more than characters")
    if refusals != notes:
        v.lacks(f"{refusals} characters with wrong parity were seen, {notes} were planned")
    if not host.done:
        v.lacks("the host got no further")
    elif [w for w in host.words if w >> 8 != 1] != [w for w in want if w >> 8 != 1]:
        v.broke("the exchange", scope.t, f"{[hex(w) for w in host.words]} for {[hex(w) for w in want]}")
    if host.done and at(own, scope.t) == LOW:
        v.broke("rest", scope.t, "I/O held at the end")
    return v


def _tick(up, c):
    k = int(c)
    return None if k >= len(up) - 1 else int(up[k] + (c - k) * (up[k + 1] - up[k]))


# ------------------------------------------------------------------------------- the cases
def talk(items, pause=0, jump=None):
    """The host of an exchange. items: a number of words to read, or a list of bytes to send."""
    def script(h):
        yield from h.push(0x01000000)
        for x in items:
            if isinstance(x, list):
                for b in x:
                    yield from h.push(0x02000000 | b)
            elif x == "jump":
                yield from h.pause(20000)
                h.later = jump
                yield from h.pause(4000)
            else:
                for _ in range(x):
                    yield from h.reply()
    return script


S, G = (lambda b, **o: ("send", b, o)), (lambda refuse=0: ("get", refuse))
HEAD = [0x00, 0xB0, 0x00, 0x00, 0x02]
# name: (source, inverse, the card's part, the host's items, words the host must get, refusals by the reader, etu)
CASES = {
    "answer and a read command": ("clause", 0, [S(0x3B), S(0x00)] + [G()] * 5 + [S(0xB0), S(0xFF), S(0x01), S(0x90),
                                  S(0x00)], [2, HEAD, 5], [0x3B, 0, 0xB0, 0xFF, 1, 0x90, 0], 0, 165),
    "inverse convention": ("clause", 1, [S(0x3F), S(0x00), G(), G(), S(0x6E), S(0x80)], [2, [0x80, 0x01], 2],
                           [0x3F, 0, 0x6E, 0x80], 0, 88),
    "card's parity wrong once": ("clause", 0, [S(0x3B), S(0x31, bad=True), S(0x80), G(), S(0x61)], [3, [0xA5], 1],
                                 [0x3B, 0x31, 0x80, 0x61], 1, 80),
    "card refuses twice": ("clause", 0, [S(0x3B), S(0x00), G(2), G(), S(0x90)], [2, [0x5A, 0x00], 1],
                           [0x3B, 0, 0x90], 0, 100),
    "card always refuses": ("clause", 0, [S(0x3B), S(0x00), G(99)], [2, [0x5A], 1], [0x3B, 0, 0x25A], 0, 110),
    "first character is no TS": ("clause", 0, [S(0, raw=[0, 1, 0, 1, 0, 1, 0, 1, 0, 1])], [1], [0x155], 0, 30),
    "card's edges 0.2 etu late": ("clause", 0, [S(0x3B, off=0.19), S(0x55, off=0.19), G(), S(0xA7, off=0.19)],
                                  [2, [0x0F], 1], [0x3B, 0x55, 0xA7], 0, 66),
    "card's edges 0.2 etu early": ("clause", 0, [S(0x3B, off=-0.19), S(0x55, off=-0.19), G(), S(0xA7, off=-0.19)],
                                   [2, [0x0F], 1], [0x3B, 0x55, 0xA7], 0, 66),
    "a long silence, then a command": ("defect", 0, [S(0x3B), S(0x00), G(), G(), S(0x90), S(0x00)],
                                       [2, "jump", [0x12, 0x34], 2], [0x3B, 0, 0x90, 0], 0, 90),
}

NOT_ON_RTL = ("a long silence, then a command",)


def setup(name, khz, cp, io=IO, clk=CLK, rst=RST, ctx=0, clk_ctx=1):
    _, inverse, play, items, want, notes, etus = CASES[name]
    card = Card(1e6 / khz, io, clk, rst, inverse, play)
    jump = ((1 << 31) + 4096) // (4 * cp) * (4 * cp) + 4 * cp
    host = Host(talk(items, jump=(jump, (clk_ctx,))), ctx, poll=400)
    scope = Scope(card, host)
    return scope, host, card, (lambda: judge(scope, host, card, khz, io, clk, rst, want, notes)), etus * ETU * cp


BUILDS = [{"CLK_KHZ": 25000, "CP": 20},
          {"CLK_KHZ": 50000, "CP": 20, "CTX": 2, "CTX_CLK": 3, "PIN_IO": 5, "PIN_CLK": 6, "PIN_RST": 7}]


def chip(name, equ):
    return setup(name, equ["CLK_KHZ"], equ["CP"], equ.get("PIN_IO", IO), equ.get("PIN_CLK", CLK),
                 equ.get("PIN_RST", RST), equ.get("CTX", 0), equ.get("CTX_CLK", 1))


# -------------------------------------------------- the reference, which the judge is tested on
class Reader(Reference):
    """Written from the specification alone. CLK comes from `step`, two ticks high and two low."""
    CP = 4

    def __init__(self, ns, fault=None, high=2):
        super().__init__(ns)
        self.fault, self.high = fault, high
        self.drive(CLK, LOW)
        self.drive(RST, LOW)

    def step(self, t, bus):
        r = super().step(t, bus)
        self.drive(CLK, HIGH if t % self.CP < self.high else LOW)
        return r

    def _etu(self, t0, n):
        end = round(t0 + n * ETU * self.CP)
        if end > self.t:
            yield 0, end

    def script(self):
        f, e = self.fault, ETU * self.CP
        inverse, waiting, stopped, last = 0, False, False, -20 * e
        while True:
            if not self.level(IO):       # a character from the card
                t0 = last = self.t
                lv = []
                for n in range(1, 10):
                    yield from self._etu(t0, n + 0.5)
                    lv.append(self.level(IO))
                b, right = decode(lv, inverse)
                if waiting:
                    waiting, right = False, True
                    d, i = decode(lv, 0), decode(lv, 1)
                    inverse = int(i == (0x3F, True))
                    ok = d == (0x3B, True) or inverse
                    yield from self.tell((0x3F if inverse else 0x3B) if ok else 0x100 | sum(x << k for k, x in
                                                                                            enumerate(lv[:8])))
                elif right or f == "bad parity passed":
                    yield from self.tell(b ^ (f == "wrong byte told"))
                    if f == "refuses a good one":
                        right = False
                if not right and f != "bad parity passed":
                    yield from self._etu(t0, 10.5 if f != "error signal early" else 10.1)
                    self.drive(IO, LOW)
                    yield from self._etu(t0, 12 if f != "error signal long" else 13)
                    self.drive(IO, FREE)
                yield from self._etu(t0, 10.6)
                yield 0, self.t + 2
                continue
            if not self.me.rx:
                yield 1 << IO, self.t + 50
                continue
            w = self.me.rx.pop(0)
            if w >> 24 == 1:
                self.drive(RST, LOW)
                yield 0, self.t + (300 if f == "reset short" else 450) * self.CP
                self.drive(RST, HIGH)
                waiting, stopped = True, False
                continue
            if stopped:
                continue
            if f == "goes quiet" and w & 255 == 0x12:
                yield 0, 1 << 60
            b = w & 255 ^ (0x10 if f == "wrong bit" else 0)
            for attempt in range(5):
                yield from self._etu(last, 11.5 if f == "guard short" else 12)
                t0 = last = self.t
                for n, x in enumerate(levels(b, inverse, f == "parity odd")):
                    yield from self._etu(t0, n + (0.3 if f == "edge late" and n else 0))
                    self.drive(IO, FREE if x else LOW)
                yield from self._etu(t0, 10)
                self.drive(IO, FREE)
                yield from self._etu(t0, 11)
                if self.level(IO) or f == "refusal ignored":
                    break
                yield from self._etu(t0, 12.2 if f == "repeats too soon" else 13)
            else:
                stopped = True
                yield from self.tell(0x200 | w & 255)


FIRST = "answer and a read command"
CONTROLS = [
    ("wrong bit", FIRST, "byte sent"), ("parity odd", FIRST, "parity"), ("edge late", FIRST, "bit timing"),
    ("guard short", FIRST, "guard time"), ("reset short", FIRST, "reset"), ("wrong byte told", FIRST, "byte told"),
    ("refuses a good one", FIRST, "error signal"),
    ("bad parity passed", "card's parity wrong once", "error signal"),
    ("error signal early", "card's parity wrong once", "error signal"),
    ("error signal long", "card's parity wrong once", "error signal"),
    ("repeats too soon", "card refuses twice", "repetition"), ("refusal ignored", "card refuses twice", "byte sent"),
    ("goes quiet", "a long silence, then a command", "byte not started"),
    ("CLK 0.8 MHz", FIRST, "CLK rate"), ("CLK 6.25 MHz", FIRST, "CLK rate"), ("CLK high 25%", FIRST, "CLK duty"),
]
LEGAL = ["CLK 1.25 MHz", "CLK 5 MHz"]    # what round 2's clock control turned 2.5 MHz into


def reference(name, fault=None, cut=1.0):
    mhz = float(fault.split()[1]) if fault and "MHz" in fault else 2.5
    khz = int(mhz * 1000 * Reader.CP)
    scope, host, card, verdict, ticks = setup(name, khz, Reader.CP)
    host.poll = 40
    host.machine = Reader(1e6 / khz, fault, high=1 if fault == "CLK high 25%" else 2)
    host.machine.run(scope, int(ticks * cut))
    return verdict()
