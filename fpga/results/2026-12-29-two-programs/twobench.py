# Two authors, one wire (firmware/pairs), judged by the Pico with the bring-up's wiring: the chip on the Tang Primer 25K, two different
# UART programs as lead and understudy, uio[0] into the Pico's UART and its PIO. The chip runs at 25 MHz from the Pico's own clock, so
# the PIO takes one sample of the pin in every tick of the chip.
#
#     import twobench as t; t.edges(300); t.talk(20000); t.stops(20000, 8); t.crash(5000); t.bugs()
import gc, json, random, time
gc.collect()
ROOM = bytearray(65536)               # 524,288 ticks, 128 slots, 21 ms
import machine, rp2, micropython
from machine import mem32
import barepico, bringup, protocol as P

SYS, CLK, PIN, SLOT, BIT = 100000000, 25000000, 9, 4096, 217
EDGE = bytearray(4 * 2400)
SLOT_US = 164


@micropython.viper
def _xfer(tx, rx, n: int):            # SPI mode 0 on GP1 CS, GP2 SCK, GP3 MOSI, GP10 MISO; SCK 0.3 us or more a half, 4 ticks are 0.16
    s = ptr32(0xd0000000)
    a = ptr8(tx)
    b = ptr8(rx)
    s[6] = 2
    i = 0
    k = 0
    while k < 8:
        k += 1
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


@micropython.viper
def _edges(buf, words: int, out, room: int) -> int:      # the ticks at which the recorded pin changes; the first sample is a word's top bit
    p = ptr32(buf)
    o = ptr32(out)
    last = (p[0] >> 31) & 1
    n = 0
    i = 0
    while i < words:
        w = p[i]
        if w != (0 - last):
            k = 31
            while k >= 0:
                b = (w >> k) & 1
                if b != last:
                    if n < room:
                        o[n] = (i << 5) + 31 - k
                    n += 1
                    last = b
                k -= 1
        i += 1
    return n


def program(phase):
    @rp2.asm_pio(in_shiftdir=rp2.PIO.SHIFT_LEFT, autopush=True, push_thresh=32, fifo_join=rp2.PIO.JOIN_RX)
    def p():
        wait(1, gpio, 12)
        set(x, 0)[phase]
        wrap_target()
        in_(pins, 1)[3]
        wrap()
    return p


class Bad(Exception): pass


FRAME = {"stop": (bytearray((P.CTX_STOP, 1)), bytearray((P.CTX_STOP, 2))), "swap": (bytearray((P.CTX_SWAP, 0)),)}


class Bench:
    def __init__(self, seed=1):
        random.seed(seed)
        self.io = io = barepico.open_io(sys_hz=SYS)
        self.b = bringup.Bringup(io, "bundles", out=lambda *a: None)
        io.select(); assert io.set_clock(CLK) == CLK
        io.reset(True); io.sleep_ms(2); io.reset(False); io.sleep_ms(2)
        self.b.connect(); self.slow = self.b.host
        self.h = P.Host(self.xfer); st = self.h.status(); assert st["version"] >= 12 and not st["running"], st
        self.u = machine.UART(1, baudrate=115200, rx=machine.Pin(PIN), rxbuf=8192)
        machine.Pin(PIN, pull=machine.Pin.PULL_UP)
        self.dma = rp2.DMA(); self.sm = rp2.StateMachine(0); self.prog = None; self.name = None; self.want = []; self.n = self.bad = 0
        self.first_bad = None
        self.fp = bytearray((P.MBX_PUSH, 0, 0, 0, 0, 0)); self.rp = bytearray(6); self.fs = bytearray((P.STATUS, 0, 0, 0)); self.rs = bytearray(4)

    def xfer(self, f):
        r = bytearray(len(f)); _xfer(f, r, len(f)); return r

    def load(self, name):
        with open("two/" + name + ".json") as f: self.d = json.load(f)
        h = self.h; h.stop(); h.clear_err()
        for p in range(2):
            w = self.d["words"][256 * p:256 * p + 256]; h.imem_page(p); h.write_imem(0, w)
            for j in range(0, len(w), 32):                             # (in pieces: the Pico has little memory left)
                if list(h.read_imem(j, 32)) != w[j:j + 32]: raise Bad("the program reads back wrong")
            if self.slow.read_imem(0, 8) != w[:8]: raise Bad("the two host links differ")
        h.imem_page(0); h.write_cfg(*self.d["cfg"]); self.name = name; gc.collect()

    # the host's side of the page: a word only when there is room, none in the two slots after a start
    def settle(self): time.sleep_us(2 * SLOT_US + 40); self.h.pair_watch(0)

    def start(self): self.u.read(self.u.any()); self.want = []; self.h.start(); self.settle(); self.u.read(self.u.any())

    def push(self, w=None):
        if w is None: w = random.getrandbits(32)
        t = time.ticks_ms()
        while self.state()[2] & 0x10:
            if time.ticks_diff(time.ticks_ms(), t) > 200: raise Bad('the mailbox stays full')
        f = self.fp; f[2] = w >> 24; f[3] = w >> 16 & 255; f[4] = w >> 8 & 255; f[5] = w & 255
        _xfer(f, self.rp, 6); self.want.append(f[5])

    def state(self): _xfer(self.fs, self.rs, 4); return self.rs       # STATUS: context states in byte 1, full mailboxes in the high half of 2

    def take(self, wait=False):       # what the UART has, against what was sent, in order
        if wait: time.sleep_us(4 * SLOT_US + 300)
        got = self.u.read(self.u.any()) or b""
        for i, c in enumerate(got):
            if i >= len(self.want) or c != self.want[i]:
                self.bad += 1
                if self.first_bad is None: self.first_bad = (self.n + i, c, self.want[i] if i < len(self.want) else None)
        self.want = self.want[len(got):]; self.n += len(got)
        if wait and self.want: self.bad += len(self.want); self.first_bad = self.first_bad or (self.n, "missing", len(self.want)); self.want = []

    def volley(self, act, most=330):            # two words into an empty mailbox and `act` up to 330 us later: every frame ready before
        fs = []
        for _ in range(2): w = random.getrandbits(32); fs.append(bytearray((P.MBX_PUSH, 0, w >> 24, w >> 16 & 255, w >> 8 & 255, w & 255)))
        us = random.randrange(20, most); r = self.rp; n = len(act); f, g = fs; x = _xfer; z = time.sleep_us
        z(3 * SLOT_US); x(f, r, 6); x(g, r, 6); z(us); x(act, r, n); self.at = self.dma.count
        out = [f[5], g[5]]; self.want += out; return out

    def pause(self):                  # half the words straight on, the rest after up to two slots
        if random.randrange(2): time.sleep_us(random.randrange(2 * SLOT_US))

    # one recording from START, `act` done somewhere inside it; the edges against the page
    def record(self, act=None, last=False, n=len(ROOM) // 4):  # `last`: no word after the act
        h = self.h; h.stop(); self.sm.active(0); self.sm.restart(); gc.collect()      # (now, and not in the recording: it takes some ms)
        while self.sm.rx_fifo(): self.sm.get()
        self.sm.init(self.prog, freq=SYS, in_base=machine.Pin(PIN))
        self.dma.config(read=self.sm, write=ROOM, count=n, ctrl=self.dma.pack_ctrl(inc_read=False, inc_write=True, size=2, treq_sel=4), trigger=True)
        self.sm.active(1); self.start(); sent = []; must = 0; at = random.randrange(n // 8, n // 2) if act else -1; left = None
        while self.dma.count > (n // 16 if n > 8192 else 1152):                                # the last slots stay free, so every frame ends inside
            self.push(); sent.append(self.want[-1])
            if self.dma.count > 700: must = len(sent)                # (a pause of the Pico's can carry the last word past the end)
            self.pause()
            if act and left is None and n - self.dma.count >= at:
                if last: _xfer(FRAME["stop"][1], self.rs, 2); time.sleep_us(500)      # to compare: the second program is stopped first
                sent += self.volley(act, 90 if last else 330); left = n - self.at
                if last: break
                must = len(sent) if self.dma.count > 700 else must
        end = time.ticks_add(time.ticks_us(), 100000)
        while self.dma.active():
            if time.ticks_diff(end, time.ticks_us()) < 0: raise Bad("the recording did not end")
        ne = _edges(ROOM, n, EDGE, len(EDGE) // 4)
        if ne > len(EDGE) // 4: raise Bad("too many edges")
        return (sent, must), [EDGE[4 * i] | EDGE[4 * i + 1] << 8 | EDGE[4 * i + 2] << 16 for i in range(ne)], left

    @staticmethod
    def frames(e):                    # edges -> bytes; every edge a whole number of bits after its start bit, every start on one grid
        i, out, grid = 0, [], None
        while i < len(e):
            f = e[i]; g = (f - 128) % SLOT; i += 1
            if grid is None: grid = g
            if g != grid: return out, grid, "start %d ticks off the grid" % ((g - grid + 2048) % SLOT - 2048)
            v, lvl, k0 = 0, 0, 0
            while i < len(e) and e[i] <= f + 9 * BIT:
                k, r = divmod(e[i] - f, BIT)
                if r: return out, grid, "an edge %d ticks into a bit" % r
                if lvl: v |= (1 << k) - (1 << k0)
                k0, lvl = k, lvl ^ 1; i += 1
            if not lvl: return out, grid, "no stop bit"
            v |= (1 << 9) - (1 << k0) if k0 < 9 else 0
            out.append(v >> 1 & 255)
        return out, grid, None

    @staticmethod
    def all(out, s): return s[1] <= len(out) <= len(s[0]) and out == s[0][:len(out)]

    @staticmethod
    def inside(e, at):                # is a byte on the line at that tick (to 32 ticks)?
        f = None
        for x in e:
            if f is None or x > f + 9 * BIT: f = x
            if f <= at < f + 10 * BIT: return 1
            if x > at: return 0
        return 0

    def phase(self):
        for p in range(4):
            if self.prog: self.sm.active(0); rp2.PIO(0).remove_program(self.prog)
            self.prog = program(p); ok = 0
            for _ in range(3):
                s, e, _l = self.record(); out, g, why = self.frames(e); ok += why is None and self.all(out, s)
            if ok == 3: return p, g
        raise Bad("no sampling phase gives clean frames: %s" % why)

    def end(self): ff = self.h.read_dbg(0, 14) >> 31; self.h.stop(); return ff, self.h.tripwires()


def say(**k): print(json.dumps(k))


def edges(n, seed=1):
    B = Bench(seed); h = B.h; allok = True
    for name in ("ab", "ba"):
        B.load(name); p, g0 = B.phase(); tot = {"none": [0, 0], "stop": [0, 0], "swap": [0, 0]}; words = 0; when = [1 << 30, 0]; t0 = time.ticks_ms()
        acts = {"none": None, "stop": FRAME["stop"][0], "swap": FRAME["swap"][0]}; mid = {"stop": 0, "swap": 0}; again = 0
        for i in range(n):
            for k, act in acts.items():
                while True:
                    s, e, at = B.record(act)
                    if (not act or 32 * at < 500000) and s[1] >= 6: break
                    again += 1                                         # a pause of the Pico's: the act came after the recording, or few bytes in it
                st = h.pair_state(0); out, g, why = B.frames(e); words += len(out)
                if act: mid[k] += B.inside(e, 32 * at)
                ok = why is None and B.all(out, s) and g == g0 and not st["differ"] and st["driver"] == (k != "none") and len(st["live"]) == 2 - (k == "stop")
                tot[k][0] += 1; tot[k][1] += ok
                if at: when = [min(when[0], 32 * at), max(when[1], 32 * at)]
                if not ok: say(FAIL=k, run=i, why=why, sent=(len(s[0]), s[1]), got=len(out), grid=g, state=st)
            if i % 25 == 24: say(edges=name, done=i + 1, of=n, right=tot, words=words, s=time.ticks_diff(time.ticks_ms(), t0) // 1000)
        # to compare: no second program, the same stop
        cut = 0
        for i in range(20):
            while True:
                s, e, at = B.record(acts["stop"], True); out, g, why = B.frames(e)
                if len(out) < len(s[0]) or why or 32 * at < e[-1] + 64: break
                again += 1                                             # a pause of the Pico's: both bytes were out before the stop
            cut += why is not None or len(out) < len(s[0])
        ff, tw = B.end(); ok = all(a == b for a, b in tot.values()) and cut == 20 and not ff and not tw; allok &= ok
        say(edges=name, PASS=ok, recordings=tot, words=words, ticks_each=len(ROOM) * 8, sampling_phase=p, grid=g0, acted_at_ticks=when, inside_a_byte=mid, repeated=again, without_second_program_lost=cut, of=20, fault=ff, tripwires=tw)
    return allok


def talk(words, seed=2, stops=0):
    allok = True; B = Bench(seed); h = B.h
    for name in ("ab", "ba"):
        B.load(name); B.n = B.bad = 0; B.first_bad = None; B.start(); did = {"stop_driver": 0, "stop_other": 0}; flags = reads = said = 0; t0 = time.ticks_ms(); i = 0
        while i < words:
            B.push(); i += 1; B.pause()
            if i % 16 == 0: B.take()
            if stops and random.randrange(stops) == 0:
                st = h.pair_state(0); reads += 1; flags += st["differ"]; who = random.randrange(2); did["stop_driver" if who == st["driver"] else "stop_other"] += 1
                B.volley(FRAME["stop"][who]); i += 2
                for _ in range(random.randrange(4)): B.push(); i += 1; B.pause()
                B.take(True); h.ctx_start(1 << who); B.settle()
            elif i % 64 == 0: reads += 1; flags += h.pair_state(0)["differ"]
            if i // 5000 > said: said = i // 5000; say(talk=name, words=i, bad=B.bad, flags=flags, did=did, s=time.ticks_diff(time.ticks_ms(), t0) // 1000)
        B.take(True); reads += 1; flags += h.pair_state(0)["differ"]; ff, tw = B.end(); ok = not B.bad and not flags and B.n == i and not ff and not tw; allok &= ok
        say(talk=name, PASS=ok, words=i, received=B.n, bad=B.bad, first_bad=B.first_bad, flags=flags, flag_reads=reads, stops=did, fault=ff, tripwires=tw)
    return allok


def stops(words, every=8, seed=3): return talk(words, seed, every)


def crash(words, seed=4):             # program A with a bug: it stops on a byte with six ones or more. The host starts it again and gives it the pin back
    allok = True; B = Bench(seed); h = B.h
    for name, bug in (("slow_ab", 0), ("slow_ba", 1), ("alone", 0)):
        alone = name == "alone"; B.load("slow_ab" if alone else name); B.n = B.bad = 0; B.start(); crashes = back = lost = 0; hard = 0
        if alone: h.ctx_stop(2)
        for i in range(words // 4 if alone else words):
            B.push(); hard += bin(B.want[-1]).count("1") >= 6; B.pause()
            if i % 8 == 0 and not alone: B.take()
            if B.state()[1] >> 2 * bug & 3 == 3:
                crashes += 1
                if alone: time.sleep_us(4 * SLOT_US); got = B.u.any(); B.u.read(got); lost += len(B.want) - got; B.want = []
                else: B.take(True)
                h.ctx_start(1 << bug); B.settle()
                if not alone and h.pair_state(0)["driver"] != bug: h.pair_swap(0, 256); back += 1
            elif alone and i % 8 == 0: time.sleep_us(4 * SLOT_US); got = B.u.any(); B.u.read(got); lost += len(B.want) - got; B.want = []
        if alone: time.sleep_us(4 * SLOT_US); got = B.u.any(); B.u.read(got); lost += len(B.want) - got; B.want = []; ok = lost > 0
        else: B.take(True); ok = not B.bad and B.n == words
        h.stop(); tw = h.tripwires(); ok = ok and crashes > 0 and not tw; allok &= ok
        say(crash=name, PASS=ok, words=i + 1, words_it_fails_on=hard, crashes=crashes, received=None if alone else B.n, bad=B.bad, lost=lost, pin_given_back=back, tripwires=tw)
    return allok


def bugs(k, step=1, seed=5):          # every single-bit change of program k, which drives; the other author's beside it. Judged here: the pin, tick by tick
    with open("two/classes.json") as f: C = json.load(f)[k]            # what the simulator said, only to compare
    gc.collect(); B = Bench(seed); h = B.h; name = {"a": "ab", "b": "ba"}[k]; B.load(name); page = B.d["words"][:256]; del B.d; gc.collect()
    p, g0 = B.phase(); c = {}; bad = done = short = 0; only = []; t0 = time.ticks_ms()
    for i, row in enumerate(C):
        for b in range(0, 32, step):
            h.stop(); h.clear_err(); h.imem_page(0); h.write_imem(i, [page[i] ^ 1 << b])
            try:
                for _ in range(5):
                    s, e, _ = B.record(n=5120)
                    if s[1] >= 4: break                                # else a pause of the Pico's left too few bytes to judge by
                    short += 1
                out, g, why = B.frames(e); right = why is None and B.all(out, s) and g == g0; few = s[1] < 4
            except Bad as x: right, out, why, few = False, [], str(x), False
            st = h.pair_state(0); flag = st["differ"]; crash = 0 not in st["live"]
            q = ("too few bytes" if few and why is None else "the pin wrong" if not right else "the pin right", "FLAG" if flag else "no flag", "crashed" if crash else "runs"); c[q] = c.get(q, 0) + 1; done += 1
            if right and flag: only.append((i, b, row[b]))
            if not right and not flag or len(st["live"]) == 0: bad += 1; say(ODD=(i, b), simulator=row[b], q=q, why=why, sent=s, got=out, state=st)
        h.stop(); h.write_imem(i, [page[i]])
        if i % 10 == 9: say(bugs=k, words_done=i + 1, of=len(C), changes=done, wrong_without_flag=bad, s=time.ticks_diff(time.ticks_ms(), t0) // 1000)
    s, e, _ = B.record(); out, g, why = B.frames(e); sound = why is None and B.all(out, s) and g == g0 and not h.pair_state(0)["differ"]    # as it was, at the end
    ff, tw = B.end(); ok = not bad and sound and not tw
    for q in sorted(c): say(bugs=k, outcome=q, count=c[q])
    for j in range(0, len(only), 20): say(bugs=k, flag_and_pin_right=only[j:j + 20])
    say(bugs=k, PASS=ok, changes=done, wrong_without_flag=bad, repeated=short, whole_again=sound, tripwires=tw)
    return ok
