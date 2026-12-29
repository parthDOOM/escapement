# The chips translated from their Verilog (test/chips) against the originals, both on the FPGA with the
# bring-up's wiring. One image has the authors' own Verilog on the pins (originals.v), the other is the
# Escapement, which runs the translations. The Pico plays the same input words to each at the shortest
# period the program states, takes the pins once in every step, and compares.
#
#     import chipbench
#     chipbench.run(500)        with originals.fs loaded, then again with the chip loaded
#
# On the originals run() keeps what they did in 500 blocks of 6,000 steps, on the chip it compares.
# The chip's clock is the Pico's, 50 MHz, two cycles of the PIO a tick. chip_bundles.py writes chips/.
import gc, json, time
import machine, micropython, rp2

SYS, CLK = 100000000, 50000000
DIR = "/chips"                  # (absolute: mpremote mount changes the working directory)
NAMES = ("hc595", "rc5", "spi_pwm", "i2c_regs", "i2c_regs_2")     # the last: the same chip as two programs in step
STEPS = 6000                    # words in a list and in a block
SKIP = 8                        # steps at the start that nobody compares: the originals have no power-on state
HOLD = 8                        # us from a fall of SCL to the next bit on SDA, for i2c()
EARLY, REST = 6, 24             # timer: the next word goes out EARLY ticks after a sample


# ---- the state machine: a word for every step, the pins GP9 to GP27 after every step

def program(kind):
    P, rest = rp2.PIO, REST     # (a program's body sees no names of the module)
    k = dict(out_shiftdir=P.SHIFT_RIGHT, in_shiftdir=P.SHIFT_RIGHT, autopull=True, pull_thresh=32, autopush=True, push_thresh=32)
    if kind == "pins":          # B0 to B4 on GP4 to GP8, all from the word
        @rp2.asm_pio(out_init=(P.OUT_LOW,) * 5, **k)
        def p():
            out(y, 32)
            wrap_target()
            out(pins, 5)
            out(null, 3)
            mov(x, y)
            label("hold")
            jmp(x_dec, "hold")
            in_(pins, 19)       # just before the next word
            in_(null, 13)
            wrap()
    elif kind == "pin":         # B0 is the chip's clock: low with the new word, high for the last 8 ticks
        @rp2.asm_pio(out_init=(P.OUT_LOW,) * 4, sideset_init=P.OUT_LOW, **k)
        def p():
            out(y, 32).side(0)
            wrap_target()
            out(null, 1).side(0)
            out(pins, 4).side(0)
            out(null, 3).side(0)
            mov(x, y).side(0)
            label("low")
            jmp(x_dec, "low").side(0)
            in_(pins, 19).side(0)
            in_(null, 13).side(1)[15]
            wrap()
    else:                       # A1 to A4 on GP18 to GP21, each pulled low by a 1 in the word; reset on GP27 for three steps
        @rp2.asm_pio(out_init=(P.IN_LOW,) * 4, sideset_init=P.OUT_LOW, **k)
        def p():
            out(y, 32).side(0)
            out(x, 32).side(0)
            wait(1, gpio, 12).side(0)
            label("reset")
            jmp(x_dec, "reset").side(0)
            wrap_target()
            out(pindirs, 4).side(1)
            out(null, 4).side(1)
            mov(x, y).side(1)
            label("hold")
            jmp(x_dec, "hold").side(1)
            in_(pins, 19).side(1)
            in_(null, 13).side(1)
            set(x, rest).side(1)
            label("rest")
            jmp(x_dec, "rest").side(1)
            wrap()
    return p


def header(kind, period, first):  # the first words for the state machine: its delays, for a period in ticks
    if kind == "pins": return [2 * period - 6]
    if kind == "pin": return [2 * period - 22]
    return [2 * period - 8 - REST, 2 * (first + 2 * period + EARLY) - 4]


# ---- input words

class Rng:
    def __init__(self, seed): self.s = seed * 2654435761 & 0xFFFFFFFF or 1

    def __call__(self, n):
        s = self.s
        s ^= s << 13 & 0xFFFFFFFF
        s ^= s >> 17
        s ^= s << 5 & 0xFFFFFFFF
        self.s = s
        return (s >> 8) % n


def splice(d, lists, seed, out):  # a block nobody wrote: a reset, then pieces of the lists, cut and joined anywhere
    r, n = Rng(seed), len(out)
    k = d["head"]
    out[:k] = lists[0][:k]
    while k < n:
        a, m = lists[r(len(lists))], min(n - k, 20 + r(d["piece"]))
        at = r(len(a) - m)
        if d["kind"] == "pins":     # one pin at a time across the join, as everywhere
            v, w = out[k - 1] & 31, a[at] & 31
            for b in range(5):
                if (v ^ w) >> b & 1 and k < n:
                    v ^= 1 << b
                    out[k] = v | (v & d["release"] and 128)
                    k += 1
            if v & d["release"]:    # Q let go: the pull-ups need a few steps
                for _ in range(d["settle"]):
                    if k < n: out[k] = v | 128; k += 1
            m = min(m, n - k)
        out[k:k + m] = a[at:at + m]
        k += m


@micropython.viper
def _digest(rec, words, n: int, mask: int, res):    # two sums over the masked pins; a single wrong step always changes both
    r = ptr32(rec)
    w = ptr8(words)
    o = ptr32(res)
    a = 0
    b = 0
    c = 0
    last = -1
    i = 8
    while i < n:
        if w[i] < 128:
            x = r[i] & mask
            if x != last:
                c += 1
                last = x
            a = (a * 251 + x) & 0x7FFFFF
            b = (b * 113 + x) & 0x7FFFFF
        i += 1
    o[0] = a
    o[1] = b
    o[2] = c


# ---- the board

@micropython.viper
def _xfer(tx, rx, n: int):       # the host link, mode 0: CS on GP1, SCK GP2, MOSI GP3, MISO GP10; SCK 0.3 us or more a half
    s = ptr32(0xd0000000)
    a = ptr8(tx)
    b = ptr8(rx)
    s[6] = 2
    k = 0
    while k < 8:
        k += 1
    i = 0
    while i < n:
        v = a[i]
        r = 0
        k = 0
        while k < 8:
            if v & 0x80:
                s[5] = 8
            else:
                s[6] = 8
            v = v << 1
            g = s[1]
            g = s[1]
            r = (r << 1) | ((g >> 10) & 1)
            s[5] = 4
            g = s[1]
            g = s[1]
            g = s[1]
            k += 1
            s[6] = 4
        b[i] = r
        i += 1
    k = 0
    while k < 8:
        k += 1
    s[5] = 2


def xfer(frame):
    r = bytearray(len(frame)); _xfer(frame, r, len(frame)); return r


class Board:
    def __init__(self, sel=None):
        import barepico, bringup
        self.io = io = barepico.open_io(sys_hz=SYS)
        self.b = bringup.Bringup(io, "bundles", out=lambda *a: None)
        io.select()
        assert io.set_clock(CLK) == CLK
        io.reset(True); io.write_ui(1); io.sleep_ms(2)
        top = io.read_uo() >> 3
        if top not in (0b01010, 0b11111): raise RuntimeError("neither image answers: uo_out[7:3] is %d" % top)
        self.original = top == 0b01010
        self.release()
        if not self.original:
            io.reset(False); io.sleep_ms(2)
            self.b.connect()
            self.b.host = self.b.host.__class__(xfer)      # bringup's link takes 8 s for the longest program, this one a quarter of a second
        self.tx, self.rx, self.sm, self.p, self.kind = rp2.DMA(), rp2.DMA(), rp2.StateMachine(0), None, None

    def release(self):               # bank A's wires, which a state machine or the I2C controller may still hold
        for g in (9, 18, 19, 20, 21, 22, 26, 27): machine.Pin(g, machine.Pin.IN, machine.Pin.PULL_UP)

    def load(self, d, other=None):   # `other`: a translation of the changed original, in place of d's
        self.stop(); self.release()  # (first: the next chip may drive them)
        if self.original:
            self.io.reset(True)
            self.io.write_ui(d["sel"])
            if d["kind"] != "timer": self.start()
            return
        h = self.b.host
        e = other or d
        for k in range(3):           # each read back; a load that has to be repeated is on the console
            try: self.b.load(e["words"], (), None); break
            except Exception as x:
                say(load_repeated=str(x))
                if k == 2: raise
        h.write_cfg(*e["cfg"])
        h.write_tape(0, e["tape"])
        if d["kind"] != "timer": self.start()

    def start(self): self.io.reset(False) if self.original else self.b.host.start()

    def stop(self): self.io.reset(True) if self.original else self.b.host.stop()

    def fault(self): return 0 if self.original else self.b.host.read_dbg(0, 14) >> 31 or self.b.host.tripwires()

    def play(self, kind, period, first, words, rec):
        if kind != self.kind:
            if self.p: self.sm.active(0); rp2.PIO(0).remove_program(self.p)
            self.p, self.kind = program(kind), kind
        sm, n = self.sm, len(words)
        sm.active(0)
        if kind == "timer": self.stop()
        sm.init(self.p, freq=SYS, in_base=machine.Pin(9), out_base=machine.Pin({"pins": 4, "pin": 5, "timer": 18}[kind]),
                **({} if kind == "pins" else {"sideset_base": machine.Pin(4 if kind == "pin" else 27)}))
        while sm.rx_fifo(): sm.get()
        for w in header(kind, period, first): sm.put(w)
        self.rx.config(read=sm, write=rec, count=n, ctrl=self.rx.pack_ctrl(inc_read=False, inc_write=True, size=2, treq_sel=4), trigger=True)
        self.tx.config(read=words, write=sm, count=n // 4, ctrl=self.tx.pack_ctrl(inc_read=True, inc_write=False, size=2, treq_sel=0), trigger=True)
        sm.active(1)
        if kind == "timer": self.start()
        end = time.ticks_add(time.ticks_ms(), 100 + n * period // 40000)
        while self.rx.active():
            if time.ticks_diff(end, time.ticks_ms()) < 0: raise RuntimeError("the recording did not end")
        sm.active(0)


# ---- the runs

def say(**k): print(json.dumps(k))


class Bench:
    def __init__(self, board=None):
        # the large pieces once, before the memory is in pieces: the recording, up to four lists, a block
        self.rec, self.store, self.block, self.res = bytearray(4 * STEPS), bytearray(4 * STEPS), bytearray(STEPS), bytearray(12)
        self.board = board or Board()
        self.who = "original" if self.board.original else "translation"

    def chip(self, name):
        self.d = d = None; gc.collect()
        with open(DIR + "/" + name + ".json") as f: self.d = d = json.load(f)
        with open(DIR + "/" + d["lists"], "rb") as f: n = f.readinto(self.store)
        self.lists = [memoryview(self.store)[i:i + STEPS] for i in range(0, n, STEPS)]
        self.name = name
        self.board.load(d)
        gc.collect()
        return d

    def period(self): return (self.d["own"][0] if self.board.original and "own" in self.d else self.d["period"])

    def digest(self, words, period=None):
        d, r = self.d, self.res; p, first = d["own"] if self.board.original and "own" in d else (d["period"], d["first"])
        self.board.play(d["kind"], period or p, first, words, self.rec)
        _digest(self.rec, words, len(words), d["mask"], r)
        return [int.from_bytes(r[i:i + 4], "little") for i in (0, 4, 8)]

    def names(self, only):          # the original is there once, whatever runs its translation
        return [n for n in NAMES if (not only or n in only) and not (self.board.original and n.endswith("_2"))]


def lists(only=None, bench=None):  # every list, against what Icarus Verilog made of the original's source
    B = bench or Bench(); good = True
    for name in B.names(only):
        d = B.chip(name); got = [B.digest(w) for w in B.lists]; right = sum(a[:2] == b[:2] for a, b in zip(got, d["digests"])); bad = B.board.fault()
        ok = right == len(got) and not bad; good &= ok
        say(lists=name, PASS=ok, runs=B.who, right=right, of=len(got), steps=len(got) * STEPS, pin_changes=sum(a[2] for a in got), period=B.period(), fault=bad)
    return good


def blocks(n, only=None, bench=None, seed=1):  # spliced inputs: the original's digests are kept, the translation's compared
    B = bench or Bench(); good = True; words = B.block
    for name in B.names(only):
        d = B.chip(name); path = DIR + "/" + d["lists"][:-4] + ".ref"; wrong = []; moved = 0; t0 = time.ticks_ms()
        with open(path, "wb" if B.board.original else "rb") as f:
            if B.board.original: f.write(bytes((n >> 8, n & 255, seed)))
            else:
                h = f.read(3)
                if h[0] << 8 | h[1] < n or h[2] != seed: raise RuntimeError("the original played %d blocks from seed %d" % (h[0] << 8 | h[1], h[2]))
            for i in range(n):
                splice(d, B.lists, seed * 65536 + i, words); g = B.digest(words); moved += g[2]; now = bytes(B.res[:3] + B.res[4:7])
                if B.board.original: f.write(now)
                elif f.read(6) != now: wrong.append(i)
                if i % 100 == 99: say(blocks=name, done=i + 1, of=n, wrong=len(wrong), s=time.ticks_diff(time.ticks_ms(), t0) // 1000)
        bad = B.board.fault(); ok = not wrong and not bad; good &= ok
        say(blocks=name, PASS=ok, runs=B.who, blocks_=n, steps=n * STEPS, wrong=wrong[:20], pin_changes=moved, period=B.period(), fault=bad, s=time.ticks_diff(time.ticks_ms(), t0) // 1000)
    return good


def limits(only=None, bench=None):   # to compare: faster than the program allows, until the pins are wrong
    B = bench or Bench(); good = True
    for name in B.names(only):
        d = B.chip(name)
        if d["kind"] == "timer": continue              # its period is its own
        p = d["period"]
        while p > 30 and all(B.digest(w, p)[:2] == g[:2] for w, g in zip(B.lists, d["digests"])): p -= 2
        ok = p < d["period"]; good &= ok
        say(limits=name, PASS=ok, runs=B.who, stated=d["period"], right_down_to=p + 2, wrong_at=p)
    return good


def bugs(path, only=None, bench=None):  # translations of the original with one cell changed: the pins have to differ when the netlist's do
    B = bench or Bench(); good = True
    for name in ("hc595", "rc5", "spi_pwm", "i2c_regs"):
        if only and name not in only: continue
        d = B.chip(name); c = {}; odd = []
        with open(path + "/" + name + ".bugs") as f:
            for line in f:
                e = json.loads(line); gc.collect()
                B.board.load(d, e); d["first"] = e["first"]
                differs = [B.digest(w, e["period"])[:2] != g[:2] for w, g in zip(B.lists, d["digests"])]
                k = ("shows" if any(e["shows"]) else "hidden", "differs" if any(differs) else "equal"); c[k] = c.get(k, 0) + 1
                if differs != e["shows"]: odd.append(e["what"])
        ok = not odd and c.get(("shows", "differs"), 0) > 0; good &= ok
        say(bugs=name, PASS=ok, changes=sum(c.values()), show_in_the_netlist_and_on_the_pins=c.get(("shows", "differs"), 0), in_neither=c.get(("hidden", "equal"), 0), odd=odd[:9])
    return good


def i2c(n, freq=10000, seed=1, names=None, bench=None, bus=None):
    # the register chip as anybody would use it: the Pico's own I2C controller on GP18 and GP19, no list
    B = bench.board if bench else Board(); good = True; r = Rng(seed)
    for name in names or (("i2c_regs",) if B.original else ("i2c_regs", "i2c_regs_2")):
        gc.collect()
        with open(DIR + "/" + name + ".json") as f: d = json.load(f)
        B.load(d); rst = machine.Pin(27, machine.Pin.OUT, value=0); B.start(); time.sleep_ms(2); rst.value(1); time.sleep_ms(2)
        bus_ = bus or _controller(freq)
        there = _scan(bus_); mem = {}; bad = []; bytes_ = 0; duty = []; t0 = time.ticks_ms()
        for i in range(n):
            a = r(8); m = 1 + r(8 - a); v = bytes([r(256) for _ in range(m)])
            try:
                if r(2):
                    bus_.writeto_mem(0x70, a, v)
                    for k in range(m): mem[a + k] = v[k]
                else:
                    got = bus_.readfrom_mem(0x70, a, m)
                    if any(a + k in mem and got[k] != mem[a + k] for k in range(m)): bad.append((i, a, list(got)))
                bytes_ += m
            except OSError as e: bad.append((i, a, str(e)))
        bus_.writeto_mem(0x70, 9, b"\x01")                  # its GPIO pin on: level over 128 is the duty
        for level in (0, 32, 64, 100, 127, 128):
            bus_.writeto_mem(0x70, 8, bytes((level,))); time.sleep_ms(5); pin = machine.Pin(9, machine.Pin.IN); high = B.high(pin) if bus else _high(20000)
            duty.append((level, high))
        pwm = all(abs(h - (1000 * l // 128 if l < 128 else 1000)) < 25 for l, h in duty)
        bad_ = B.fault(); ok = there == [0x70] and not bad and pwm and not bad_; good &= ok
        say(i2c=name, PASS=ok, runs="original" if B.original else "translation", scan=there, transfers=n, bytes=bytes_, wrong=bad[:5], level_and_duty_permille=duty, bus_hz=freq, fault=bad_, s=time.ticks_diff(time.ticks_ms(), t0) // 1000)
        B.stop(); B.release()
    return good


def _scan(bus):                  # (the RP2040's I2C.scan() makes its own SCL for a transfer without data, too fast for this chip)
    there = []
    for a in range(8, 120):
        try: bus.writeto(a, b"\0"); there.append(a)
        except OSError: pass
    return there


def rise():                      # how long a line takes that nobody drives, on the Pico's pull-ups alone. The lists are right up to 3.6 us
    # (chiprehearse.py --rise 180); above that the two I2C lines need a resistor of 4.7 kilohms each to 3.3 V
    good = True
    for g in (18, 19):
        machine.Pin(g, machine.Pin.IN, machine.Pin.PULL_UP); t = [0, 0]
        for way in (0, 1):
            t0 = time.ticks_us(); _pull(1 << g, way, 2000); t[way] = time.ticks_diff(time.ticks_us(), t0)
        machine.Pin(g, machine.Pin.IN, machine.Pin.PULL_UP); us = (t[0] - t[1]) / 2000; good &= us < 3
        say(rise=g, PASS=us < 3, us=us)
    return good


@micropython.viper
def _pull(m: int, way: int, n: int):   # pulled low, then let go (0) or driven high (1), until the Pico reads a 1
    p = ptr32(0xd0000000)
    while n > 0:
        p[6] = m
        p[9] = m
        k = 0
        while k < 20:
            k += 1
        if way:
            p[5] = m
        else:
            p[10] = m
        while not (p[1] & m):
            pass
        n -= 1


def run(n=500, bugs_in=None):    # everything for the image that is loaded
    B = Bench(); say(image=B.who); good = True
    if B.board.original: good &= rise()
    good &= lists(bench=B); good &= blocks(n, bench=B)
    if not B.board.original: good &= limits(bench=B)
    good &= i2c(n, bench=B)
    if not B.board.original: good &= i2c(n, 20000, names=("i2c_regs_2",), bench=B)      # twice the speed that one program allows
    if bugs_in and not B.board.original: good &= bugs(bugs_in, bench=B)
    say(ALL="PASS" if good else "FAIL", image=B.who); return good


def _controller(freq):           # MicroPython's 0.3 us between SCL's fall and SDA's change is less than one step of the program, and
    # the original takes the two in one step for a stop
    from machine import mem32
    c = machine.I2C(1, sda=machine.Pin(18), scl=machine.Pin(19), freq=freq); base = 0x40048000
    mem32[base + 0x6C] = 0
    while mem32[base + 0x9C] & 1: pass
    mem32[base + 0x7C] = HOLD * (SYS // 1000000)
    mem32[base + 0x6C] = 1
    return c


@micropython.viper
def _high(n: int) -> int:        # how much of the time GP9 is high, in thousandths; 2 us a look
    p = ptr32(0xd0000000)
    c = 0
    i = 0
    while i < n:
        c += (p[1] >> 9) & 1
        k = 0
        while k < 12:
            k += 1
        i += 1
    return c * 1000 // n
