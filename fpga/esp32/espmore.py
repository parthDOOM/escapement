# The Pico's part of the ESP32 bench's second set of steps: a bus monitor and an SPI listener beside other devices, a W25Q flash, and a USB
# keyboard and a display at once. run.py on the laptop calls it.
#
#     import espmore; s = espmore.More(); s.open("flash", True); s.flash(0x3F0000, 7)
import gc, json, random, time
import machine, micropython
import bringup
from array import array
from espside import RATE, ROOM, STOP, Side, _scan_i2c
from espdata import byte_at, spi_frame

FS_SYS = 144000000                    # the Pico's clock when the chip needs 24 MHz for USB
STATUS = b"\0\0\0"
POP0 = bytes((bringup.P.MBX_POP, 0, 0, 0, 0, 0, 0))


@micropython.viper
def _shortest(buf, n: int, res):      # of the I2C bus, in samples: SCL high, SCL low, SDA's last change to SCL's rise, SCL's rise to its next; r[4]: rises
    p = ptr32(buf)
    r = ptr32(res)
    was = p[0]
    up = -1
    down = -1
    sda = -1
    i = 1
    while i < n:
        w = p[i]
        x = w ^ was
        if x & 0x180000:
            if x & 0x100000:
                sda = i
            if x & 0x80000:
                if w & 0x80000:
                    r[4] = r[4] + 1
                    if down >= 0:
                        if i - down < r[1]:
                            r[1] = i - down
                    if sda >= 0:
                        if i - sda < r[2]:
                            r[2] = i - sda
                        sda = -1
                    if up >= 0:
                        if i - up < r[3]:
                            r[3] = i - up
                    up = i
                else:
                    if up >= 0:
                        if i - up < r[0]:
                            r[0] = i - up
                    down = i
        was = w
        i += 1


@micropython.viper
def _bytes(buf, n: int, res, to):     # the first whole I2C transfer: its bytes into `to`; r[0] how many, r[1] 1 when a STOP ended it, r[2] bytes not acknowledged
    p = ptr32(buf)
    r = ptr32(res)
    o = ptr8(to)
    was = p[0]
    inside = 0
    bits = 0
    v = 0
    k = 0
    r[0] = 0
    r[1] = 0
    r[2] = 0
    i = 1
    while i < n:
        w = p[i]
        x = w ^ was
        if x & 0x180000:
            if x & 0x100000:
                if w & was & 0x80000:
                    if w & 0x100000:
                        if inside:
                            r[1] = 1
                            break
                    else:
                        inside = 1
                        bits = 0
                        v = 0
            if x & w & 0x80000:
                if inside:
                    bits += 1
                    if bits < 9:
                        v = v << 1
                        if w & 0x100000:
                            v = v | 1
                    else:
                        o[k] = v
                        k += 1
                        if w & 0x100000:
                            r[2] = r[2] + 1
                        bits = 0
                        v = 0
        was = w
        i += 1
    r[0] = k


@micropython.viper
def _scan_spi(buf, n: int, res):      # at the rise of the host's CS_n that ends host frame res[0]: sample, the flash's /CS low or not, samples since SCK's last edge
    p = ptr32(buf)
    r = ptr32(res)
    was = p[0]
    last = -99
    nth = r[0]
    r[0] = -1
    i = 1
    while i < n:
        w = p[i]
        x = w ^ was
        if x & 0x200000:
            last = i
        if x & w & 2:
            nth -= 1
            if nth == 0:
                r[0] = i
                r[1] = 1
                if w & 0x8000000:
                    r[1] = 0
                r[2] = i - last
        was = w
        i += 1


def cmd(*b):                          # i2c_burst: one I2C write of one to three bytes
    w = len(b) << 24
    for i, x in enumerate(b): w |= x << (16 - 8 * i)
    return w


INIT = ((0, 0xAE), (0, 0xD5, 0x80), (0, 0xA8, 0x3F), (0, 0xD3, 0), (0, 0x40), (0, 0x8D, 0x14), (0, 0x20, 0), (0, 0xA1), (0, 0xC8), (0, 0xDA, 0x12), (0, 0x81, 0xCF),
        (0, 0xD9, 0xF1), (0, 0xDB, 0x40), (0, 0xA4), (0, 0xA6))


class More(Side):
    quick = False                     # (the simulated bench's short run)

    def at(self, k): return int.from_bytes(ROOM[4 * k:4 * k + 4], "big")

    # ---- the bus monitor on a bus of two other devices
    def reports(self, ms):
        """i2c_timing's reports, three words each, until none has come for 400 ms: how often each rule was broken, the shortest interval of each, the late ones"""
        gc.collect(); m = self.b.link.drain(ROOM, ms); n = [0] * 4; least = [None] * 4; late = []; bad = full = 0
        for k in range(0, m - m % 3, 3):
            r, c = self.at(k), self.at(k + 2); rule = r >> 16 & 3; v = r & 0xFFFF
            if not r >> 31: bad += 1
            if r >> 30 & 1: late.append([rule, v])
            elif least[rule] is None or v < least[rule]: least[rule] = v
            for j in range(4):
                q = c >> 8 * j & 255; n[j] += q; full += q == 255
        self.say(reports=m // 3, counts=n, least=least, late=late[:3], times_late=len(late), bad=bad + m % 3, full=full, room=m < len(ROOM) // 4 - 3)

    def shortest(self, n):
        """The same intervals from the Pico's own recordings of the two wires, a sample for each tick of the chip"""
        rec = self.rec; r = array("i", [1 << 30] * 4 + [0]); rec.rate = self.d["clk"]
        for i in range(n): rec.start(); rec.end(1); _shortest(rec.buf, rec.n, r); time.sleep_us(377 * (i % 7))
        rec.rate = RATE; self.say(shortest=[None if v == 1 << 30 else v for v in r[:4]], clocks=r[4], recordings=n)

    # ---- the listener on the wires of an ESP32 and a flash
    def heard(self, seed, n, ms):
        """What spi_sniff reports of the sequence that the ESP32 sends to the flash"""
        gc.collect(); m = self.b.link.drain(ROOM, ms); p = good = missed = hidden = nbytes = 0; wrong = []; last = time.ticks_ms()
        for i in range(n):
            f, hide = spi_frame(seed, i)
            if time.ticks_diff(time.ticks_ms(), last) > 5000: last = time.ticks_ms(); self.say(checked=i, of=n)
            if hide: hidden += 1; continue
            if p >= m: missed += 1; continue
            b = self.at(p); k = (b + 31) // 32
            if b != 8 * len(f): missed += 1; continue                # (this one may be the next frame)
            if bytes(ROOM[4 * p + 4:4 * p + 4 + len(f)]) == f: good += 1; nbytes += len(f)
            else: wrong.append(i)
            p += 1 + k
        self.say(heard=good, bytes=nbytes, wrong=wrong[:5], n_wrong=len(wrong), missed=missed, hidden=hidden, left=m - p, of=n, words=m)

    def heard_program(self, seed, addr, ms):
        """The bytes that the ESP32 writes to the flash, put together from the frames that the chip heard"""
        gc.collect(); m = self.b.link.drain(ROOM, ms); p = 0; codes = {}; right = seen = 0; erased = False
        while p < m:
            b = self.at(p); k = (b + 31) // 32; f = ROOM[4 * p + 4:4 * p + 4 + b // 8]; p += 1 + k
            if not b or b & 7 or p > m: codes["?"] = codes.get("?", 0) + 1; continue
            c = "%02x" % f[0]; codes[c] = codes.get(c, 0) + 1; a = int.from_bytes(f[1:4], "big") - addr
            if f[0] == 0x20: erased = a == 0
            if f[0] == 0x02:
                for j in range(4, len(f)): seen += 1; right += 0 <= a + j - 4 < 4096 and f[j] == byte_at(seed, a + j - 4)
        self.say(program=right, bytes=seen, erased=erased, frames=codes, words=m)

    # ---- the flash under the chip's own program
    def feed(self, ctx, words, k=-1, hit=None, us=0, start=-1, k2=-1, hit2=None, cut=False, first=()):
        """The words into a context's mailbox, each when there is room. `hit`, another host frame, goes us after word k and `hit2` after word k2; the
        recording starts before word `start`. Returns which host frame of the recording `hit` was; `cut`: nothing is sent after it;
        `first`: words for context 0, whose mailbox is empty, before all others"""
        fs = [bringup.P.plan_mbx_push(ctx, w)[0] for w in words]; ahead = [bringup.P.plan_mbx_push(0, w)[0] for w in first]; link = self.b.link; raw = link.raw; full = 16 << ctx; nf = nth = 0; wait = time.sleep_us; gc.collect(); gc.disable()
        try:
            for f in ahead: raw(f, 6)
            for i, f in enumerate(fs):
                if i == start: self.rec.start(); nf = 0
                t = 0
                while True:
                    raw(STATUS, 3); nf += 1
                    if not link.rx[2] & full: break
                    t += 1
                    if t > 20000: raise OSError("context %d takes no word" % ctx)
                raw(f, 6); nf += 1
                if i == k:
                    wait(us); raw(hit, 2); nf += 1; nth = nf
                    if cut: break
                if i == k2: raw(hit2, 2); nf += 1
        finally: gc.enable()
        return nth

    def op(self, words, n, stop=False, ms=1000, late=120):
        """One command of spi_flash: its words, then n answers. With `stop` the copy that drives is stopped once on the way"""
        h, rec, done = self.h, self.rec, self.done; got = []; k = nth = -1; hit = None
        if stop:
            st = h.pair_state(0); done["apart"] += st["differ"]; d = st["driver"]; k = random.randrange(len(words) + n); hit = bytes((STOP, 1 << d))
        v = self.feed(0, words, k, hit, random.randrange(late), k)
        if k < len(words): nth = v
        for j in range(n):
            if len(words) + j == k: rec.start(); time.sleep_us(random.randrange(late)); self.x(hit); nth = 1
            got.append(self.pop(0, ms))
        if stop:
            r = rec.end(nth); _scan_spi(rec.buf, rec.n, r); done["stops"] += 1; done["to"][d ^ 1] += 1
            if r[0] < 0: done["unknown"] += 1
            elif r[1]: done["in_transfer"] += 1; done["while_clocking"] += r[2] <= 3
            if h.pair_state(0)["driver"] != d ^ 1: done["bad"] += 1
            if not self.join(d, 1, 1, done): done["bad"] += 1; self.say(FAIL="context %d does not get into step again" % d)
        return got

    def flash(self, addr, seed, sectors=1, stops=False, rseed=7, size=4096):
        """Through spi_flash: the identification; then for each 4 KB from addr an erase, 16 pages written and all of it read back"""
        random.seed(rseed); self.done = done = {"stops": 0, "in_transfer": 0, "while_clocking": 0, "unknown": 0, "apart": 0, "starts": 0, "bad": 0, "to": [0, 0]}
        machine.Pin(27, machine.Pin.IN, machine.Pin.PULL_UP)          # /CS stays high when nobody drives it
        if stops: assert self.join(1, 1, 1, done), "the copies do not get into step"
        t0 = time.ticks_ms(); ident = self.op([1 << 28], 1)[0]; wrong = ops = 0; odd = []
        for s in range(sectors):
            a = addr + 4096 * s; r = self.op([4 << 28 | a], 1, stops, late=3000); ops += 1; odd += [("erase", r)] if r != [0] else []
            for p in range(0, size, 256):
                w = [int.from_bytes(bytes(byte_at(seed + s, p + 4 * j + k) for k in range(4)), "big") for j in range(64)]
                r = self.op([3 << 28 | a + p, 64] + w, 1, stops); ops += 1; odd += [("program", p, r)] if r != [0] else []
                if self.op([2 << 28 | a + p, 64], 64, stops) != w: wrong += 1
                ops += 1
            self.say(done=s + 1, of=sectors, s=time.ticks_diff(time.ticks_ms(), t0) // 1000)
        self.say(flash="%06x" % (ident or 0), sectors=sectors, commands=ops, refused=odd[:4], n_refused=len(odd), pages_read_wrong=wrong, ms=time.ticks_diff(time.ticks_ms(), t0), **done)

    def read(self, addr, seed, size=4096):
        """The bytes at addr through spi_flash, compared"""
        wrong = 0
        for p in range(0, size, 256):
            for j, w in enumerate(self.op([2 << 28 | addr + p, 64], 64)): wrong += w != int.from_bytes(bytes(byte_at(seed, p + 4 * j + k) for k in range(4)), "big")
        self.say(read=size, wrong_words=wrong)

    def flash_alone(self, addr, seed, rseed=8, size=4096):
        """To compare: the same program with the understudy switched off, stopped once in the data of each page and started again"""
        random.seed(rseed); h = self.h; machine.Pin(27, machine.Pin.IN, machine.Pin.PULL_UP); r = self.op([4 << 28 | addr], 1); assert r == [0], r
        for p in range(0, size, 256):
            k = random.randrange(4, 60)
            self.feed(0, [3 << 28 | addr + p, 64] + [int.from_bytes(bytes(byte_at(seed, p + 4 * j + q) for q in range(4)), "big") for j in range(k)], k + 1, b"\x22\x01", random.randrange(200)); time.sleep_ms(5); h.ctx_start(1); time.sleep_ms(1)
        self.say(stopped=size // 256)

    # ---- an AT24C256: i2c_burst writes it and i2c_ctrl reads it, a byte at a time
    def ee_op(self, words, stop=False, ms=200, late=110):
        """One transfer: its words, then the result. With `stop` the copy that drives is stopped once on the way"""
        h, rec, done = self.h, self.rec, self.done; k = nth = -1; hit = None
        if stop: st = h.pair_state(0); done["apart"] += st["differ"]; d = st["driver"]; k = random.randrange(len(words)); hit = bytes((STOP, 1 << d))
        nth = self.feed(0, words, k, hit, random.randrange(late), 0 if stop else -1); v = self.pop(0, ms)
        if stop:
            r = rec.end(nth); _scan_i2c(rec.buf, rec.n, r); done["stops"] += 1; done["to"][d ^ 1] += 1
            if r[0] < 0 or r[1] < 0: done["unknown"] += 1
            elif r[1]: done["in_transfer"] += 1; done["in_byte"] += 1 <= r[2] <= 8
            if h.pair_state(0)["driver"] != d ^ 1: done["bad"] += 1
            if not self.join(d, 1, 1, done): done["bad"] += 1; self.say(FAIL="context %d does not get into step again" % d)
        return v

    def ee_begin(self, stops, rseed):
        random.seed(rseed); self.done = done = {"stops": 0, "in_transfer": 0, "in_byte": 0, "unknown": 0, "apart": 0, "starts": 0, "bad": 0, "to": [0, 0]}
        if stops: assert self.join(1, 1, 1, done), "the copies do not get into step"
        return done

    def ee_ask(self, word):
        """One command and its result, with no memory collected between them: a write lasts 5 ms, a collection may last longer"""
        link = self.b.link; raw = link.raw; raw(bytes((bringup.P.MBX_PUSH, 0)) + word.to_bytes(4, "big"), 6)
        for _ in range(5000):
            raw(POP0, 7); r = link.rx
            if r[2] & 1: return int.from_bytes(r[3:7], "big")
        raise OSError("no result")

    def ee_ready(self):
        """Its address until it acknowledges: it does not while it writes. Returns how often it refused, or None"""
        t = time.ticks_ms(); n = 0
        while time.ticks_diff(time.ticks_ms(), t) < 50:
            if self.ee_ask(cmd(0)) == 1: return n
            n += 1
        return None

    def ee_write(self, addr, seed, pages, stops=False, rseed=11):
        """Pages of 64 bytes: 63 in one transfer, whose words hold the address's low byte and four bytes each, and the last in one of its own"""
        done = self.ee_begin(stops, rseed); t0 = said = time.ticks_ms(); odd = []; busy = 0
        for p in range(pages):
            a = addr + 64 * p; b = bytes((a & 255,)) + bytes(byte_at(seed, a + j) for j in range(63))
            for w, n in (([3 << 30 | a >> 8 << 16 | 16] + [int.from_bytes(b[j:j + 4], "big") for j in range(0, 64, 4)], 65), ([cmd(a >> 8, (a & 255) + 63, byte_at(seed, a + 63))], 3)):
                v = self.ee_op(w, stops); r = self.ee_ready()
                if v != n or r is None: odd.append((a, v, r))
                busy += r or 0
            if time.ticks_diff(time.ticks_ms(), said) > 5000: said = time.ticks_ms(); self.say(done=p + 1, of=pages)
        self.say(wrote=64 * pages, transfers=2 * pages, refused=odd[:4], n_refused=len(odd), busy_seen=busy, ms=time.ticks_diff(time.ticks_ms(), t0), **done)

    def ee_read(self, parts):
        """Every byte of (address, bytes, seed) by a random read of its own, compared"""
        total = wrong = refused = 0; first = []; t0 = said = time.ticks_ms()
        for addr, size, seed in parts:
            for a in range(addr, addr + size):
                v = self.ee_ask(0x50 << 24 | a << 8 | 3); total += 1
                if v >> 8: refused += 1
                elif v != byte_at(seed, a):
                    wrong += 1
                    if len(first) < 4: first.append((a, v))
                if a & 1023 == 0 and time.ticks_diff(time.ticks_ms(), said) > 5000: said = time.ticks_ms(); self.say(read=total)
        self.say(bytes=total, wrong=wrong, refused=refused, first=first, ms=time.ticks_diff(time.ticks_ms(), t0))

    def ee_stops(self, n, addr, size, seed, rseed=12):
        """n random reads, the driving copy stopped in each"""
        done = self.ee_begin(True, rseed); wrong = 0
        for i in range(n):
            a = addr + random.randrange(size); v = self.ee_op([0x50 << 24 | a << 8 | 3], True); wrong += v != byte_at(seed, a)
        self.say(reads=n, wrong=wrong, **done)

    def ee_free(self):
        """Nine clocks and a STOP from the Pico, for a memory that was left in the middle of a byte. The chip is stopped and lets go of both lines"""
        P = machine.Pin; low = lambda g: (P(g, P.OUT, value=0), time.sleep_us(5)); go = lambda g: (P(g, P.IN), time.sleep_us(5))
        for _ in range(9): low(19); go(19)
        low(19); low(20); go(19); go(20)

    def ee_alone(self, addr, seed, pages, rseed=13):
        """To compare: the understudy switched off, and the same stops in the data of each page"""
        random.seed(rseed); h = self.h
        for p in range(pages):
            a = addr + 64 * p; b = bytes((a & 255,)) + bytes(byte_at(seed, a + j) for j in range(63)); k = random.randrange(2, 13)
            self.feed(0, [3 << 30 | a >> 8 << 16 | 16] + [int.from_bytes(b[j:j + 4], "big") for j in range(0, 64, 4)], k, b"\x22\x01", random.randrange(110), cut=True); self.ee_free(); time.sleep_ms(10 if not self.quick else 1); h.ctx_start(1); time.sleep_ms(1)
        self.say(stopped=pages)

    # ---- the keyboard and the display, each with an understudy
    def usb_open(self, name="usboled", attach=9):
        self.io.machine.freq(FS_SYS); self.open(name); import framebuf
        self.pic = bytearray(1024); self.fb = framebuf.FrameBuffer(self.pic, 128, 64, framebuf.MONO_VLSB); self.cell = 0; self.shown = self.right = 0
        self.done = {"keyboard": 0, "display": 0, "in_byte": 0, "in_transfer": 0, "unknown": 0, "starts": 0, "bad": 0}
        for c in INIT + ((0, 0x21, 0), (0, 127), (0, 0x22, 0), (0, 7)): assert self.show([cmd(*c)]) == len(c), "the display does not answer"
        for k in range(16 if not self.quick else 1): assert self.show([3 << 30 | 0x40 << 16 | 16] + [0] * 16) == 65
        assert self.show([cmd(0, 0xAF)]) == 2
        self.pull = machine.Pin(attach, machine.Pin.OUT, value=1) if attach is not None else None; self.say(attached=True, ctx=self.h.status()["ctx_state"])

    def show(self, words):
        self.feed(2, words); return self.pop(2, 100)

    def both_stop(self, words, key, alone=False):
        """A key report and the words of one display transfer; on the way the display's and the keyboard's driving copies are stopped, each at a moment of its own"""
        h, rec, done = self.h, self.rec, self.done; d = [h.pair_state(p)["driver"] for p in (0, 1)] if not alone else [0, 0]; i2, i0 = random.randrange(1, len(words) - 1), random.randrange(1, len(words))
        nth = self.feed(2, words, i2, bytes((STOP, 4 << d[1])), random.randrange(100), 0, i0 if not alone else i2 - 1, bytes((STOP, 1 << d[0])), alone, self.halves(key))
        v = self.pop(2, 100) if not alone else self.pop(2, 10); r = rec.end(nth); _scan_i2c(rec.buf, rec.n, r); done["display"] += 1; done["keyboard"] += 1
        if r[0] < 0 or r[1] < 0: done["unknown"] += 1
        elif r[1]: done["in_transfer"] += 1; done["in_byte"] += 1 <= r[2] <= 8
        to = bytearray(48); _bytes(rec.buf, rec.n, r, to); want = b"\x78\x40" + b"".join(w.to_bytes(4, "big") for w in words[1:]); self.shown += 1
        ok = v == len(want) - 1 and r[0] == len(want) and r[1] == 1 and r[2] == 0 and bytes(to[:len(want)]) == want; self.right += ok
        if not ok and not alone: self.say(FAIL="display transfer", result=v, bytes=r[0], ended=r[1], refused=r[2])
        return d

    def rejoin(self, p, k, settle, watch):
        """Context k of pair p starts again beside the one that works, and must do the same for `watch` ms"""
        h = self.h; self.done["starts"] -= 1
        for n in range(20):
            h.ctx_start(1 << k); self.done["starts"] += 1; time.sleep_ms(settle); h.pair_watch(p); time.sleep_ms(watch); st = h.pair_state(p)
            if len(st["live"]) == 2 and not st["differ"]: return
            if k in st["live"]: h.ctx_stop(1 << k)
        self.done["bad"] += 1; self.say(FAIL="context %d does not get into step again" % k)

    def halves(self, r): return [int.from_bytes(r[i:i + 4], "little") for i in (0, 4)]

    def report(self, r): self.feed(0, self.halves(r))

    def type(self, text, seed=1, settle=20, watch=40, alone_after=None):
        """Each character goes to the computer as a key and to the display as a picture, and both programs' driving copies are stopped while they do it.
        alone_after: the understudies are switched off, and the stops come at that character"""
        from escapement_demo import key_reports
        random.seed(seed); typed = 0; said = time.ticks_ms()
        for i, ch in enumerate(text):
            down, up = key_reports(ch); c = self.cell % 128 if ch >= " " else -1; alone = alone_after is not None
            if c >= 0:
                self.cell += 1; x, y = c % 16 * 8, c // 16; self.fb.text(ch, x, 8 * y); x0 = x & 96                        # the 32 columns around it: a transfer that ends well inside a recording
                for q in ((0, 0x21, x0), (0, x0 + 31), (0, 0x22, y), (0, y)): assert self.show([cmd(*q)]) == len(q), "the display does not answer"
                a = 128 * y + x0; words = [3 << 30 | 0x40 << 16 | 8] + [int.from_bytes(self.pic[a + j:a + j + 4], "big") for j in range(0, 32, 4)]
                if alone and i < alone_after: self.report(down); assert self.show(words) == 33
                elif alone:
                    self.both_stop(words, down, True); self.say(stopped_at=i, display_whole=self.right); break
                else:
                    d = self.both_stop(words, down); self.report(up); typed += 1
                    self.rejoin(1, 2 + d[1], 1, 1); self.rejoin(0, d[0], settle, watch)
                    if time.ticks_diff(time.ticks_ms(), said) > 5000: said = time.ticks_ms(); self.say(done=i + 1, of=len(text))
                    continue
            else: self.report(down)
            self.report(up); typed += 1
        time.sleep_ms(300 if not self.quick else 2); st = self.h.status()
        self.say(typed=typed, shown=self.shown, right=self.right, ctx=st["ctx_state"], host_error=st["host_err"], **self.done)

    def usb_close(self):
        if self.pull is not None: self.pull.value(0)
        time.sleep_ms(50 if not self.quick else 1); self.close(); self.io.machine.freq(100000000)
