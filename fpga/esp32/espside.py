# The Pico's part of the ESP32 bench: it loads the chip, stops, restarts and swaps the copies of its program while the ESP32 talks to it,
# and records every pin around each stop, so that where in a transfer the stop fell is known. run.py on the laptop calls it.
#
#     import espside; s = espside.Side(); s.open("ee", True); s.i2c(1000)
import gc
gc.collect()
ROOM = bytearray(32768)               # the recording's memory, before the other modules cut the heap into pieces
import json, random, time
import machine, micropython, rp2
import barepico, bringup
from array import array
from espdata import byte_at, frame

SYS, RATE = 100000000, 2000000        # the recording: every GPIO, 2 million times a second, 4.1 ms
SCL, SDA, LINE = 1 << 19, 1 << 20, 1 << 21                        # uio[2], uio[3], uio[4]
STOP = 0x22                           # CTX_STOP


@micropython.asm_thumb
def _xfer(r0, r1, r2):                # tx, rx, bytes: one host frame, mode 0: SCK GP2, MOSI GP3, CS_n GP1, MISO GP10 read just before each rise
    mov(r3, 0xD0)
    lsl(r3, r3, 24)                   # SIO: IN 4, OUT_SET 0x14, OUT_CLR 0x18
    mov(r7, 2)
    str(r7, [r3, 0x18])
    label(BYTE)
    ldrb(r4, [r0, 0])
    add(r0, 1)
    lsl(r4, r4, 24)
    mov(r5, 0)
    mov(r6, 8)
    label(BIT)
    mov(r7, 8)
    lsl(r4, r4, 1)                    # the next bit: carry
    bcs(ONE)
    str(r7, [r3, 0x18])
    b(OUT)
    label(ONE)
    str(r7, [r3, 0x14])
    label(OUT)
    mov(r7, 9)                        # 27 cycles, 270 ns; the chip needs 4 of its own, 160 ns
    label(LOW)
    sub(r7, 1)
    bne(LOW)
    ldr(r7, [r3, 4])
    lsr(r7, r7, 11)                   # GP10 to the carry
    adc(r5, r5)
    mov(r7, 4)
    str(r7, [r3, 0x14])
    mov(r7, 9)
    label(HIGH)
    sub(r7, 1)
    bne(HIGH)
    mov(r7, 4)
    str(r7, [r3, 0x18])
    sub(r6, 1)
    bne(BIT)
    strb(r5, [r1, 0])
    add(r1, 1)
    sub(r2, 1)
    bne(BYTE)
    mov(r7, 9)
    label(END)
    sub(r7, 1)
    bne(END)
    mov(r7, 2)
    str(r7, [r3, 0x14])


@micropython.viper
def _scan_i2c(buf, n: int, res):      # at the rise of CS_n that ends host frame res[0] (1: the first): sample, 1 inside a transaction / 0 idle / -1 not known, clocks since the last ACK
    p = ptr32(buf)
    r = ptr32(res)
    was = p[0]
    inside = -1
    bits = 0
    i = 1
    nth = r[0]
    r[0] = -1
    r[3] = 0
    while i < n:
        w = p[i]
        x = w ^ was
        if x & 0x180002:
            if x & 0x100000:
                if w & was & 0x80000:
                    if w & 0x100000:
                        inside = 0
                    else:
                        inside = 1
                        bits = 0
                        r[3] = r[3] + 1
            if x & w & 0x80000:
                bits += 1
                if bits > 9:
                    bits = 1
            if x & w & 2:
                nth -= 1
                if nth == 0:
                    r[0] = i
                    r[1] = inside
                    r[2] = bits
        was = w
        i += 1


@micropython.viper
def _scan_can(buf, n: int, res, spb: int):   # ... the line's start of frame, or -1 between frames; the samples since; r[3]: frames begun
    p = ptr32(buf)
    r = ptr32(res)
    was = p[0]
    last = 0
    sof = -1
    i = 1
    nth = r[0]
    r[0] = -1
    r[3] = 0
    while i < n:
        w = p[i]
        if w & 0x200000 == 0:
            if i - last > 11 * spb:
                sof = i
                r[3] = r[3] + 1
            last = i
        if (w ^ was) & w & 2:
            nth -= 1
            if nth == 0:
                r[0] = i
                r[1] = -1
                if sof >= 0:
                    if i - last < 6 * spb:
                        r[1] = sof
                r[2] = i - sof
        was = w
        i += 1


@micropython.viper
def _line(buf, n: int, res):          # samples from the end of the first host frame to the line's first and last low
    p = ptr32(buf)
    r = ptr32(res)
    i = 1
    at = -1
    r[1] = -1
    r[2] = -1
    while i < n:
        if at < 0:
            if (p[i] ^ p[i - 1]) & p[i] & 2:
                at = i
        elif p[i] & 0x200000 == 0:
            if r[1] < 0:
                r[1] = i - at
            r[2] = i - at
        i += 1


@micropython.viper
def _flag(buf, n: int, long: int) -> int:     # the first sample of a low of `long` samples or more: a CAN error flag, six bits; -1 none
    p = ptr32(buf)
    i = 0
    run = 0
    while i < n:
        if p[i] & 0x200000:
            run = 0
        else:
            run += 1
            if run == long:
                return i - run + 1
        i += 1
    return -1


class Link:
    """bringup.Link's frames, two hundred times faster: a stop reaches the chip some 20 us after it is asked for."""

    def __init__(self, io):
        self.rx = bytearray(1100); io.write_ui(1)
        t = bytes(64); t0 = time.ticks_us(); self.xfer(t); self.phase_ns = time.ticks_diff(time.ticks_us(), t0) * 1000 // (2 * 8 * 64)   # an unknown command (0): refused, and the flag is cleared afterwards

    def xfer(self, data):
        n = len(data); _xfer(data, self.rx, n)
        return bytes(memoryview(self.rx)[:n])

    def raw(self, data, n):
        """One host frame of n bytes; what comes back stays in `rx`"""
        _xfer(data, self.rx, n)

    def drain(self, room, ms):
        """Every word that context 1 sends, into `room`, until none comes for 400 ms. Nothing here takes memory: a collection would last longer
        than the chip's mailbox and two buffers can wait, and frames would be missed"""
        x = _xfer; rx = self.rx; c = bytes((bringup.P.MBX_POP, 1, 0, 0, 0, 0, 0)); ms_ = time.ticks_ms; diff = time.ticks_diff; k = 0; end = len(room) - 3; t0 = last = ms_(); gc.disable()
        while k < end and diff(ms_(), t0) < ms:
            x(c, rx, 7)
            if rx[2] & 1: room[k] = rx[3]; room[k + 1] = rx[4]; room[k + 2] = rx[5]; room[k + 3] = rx[6]; k += 4; last = ms_()
            elif k and diff(ms_(), last) > 400: break
        gc.enable(); return k // 4

    def two(self, a, us, b):
        """Two host frames, the second one `us` after the first, and nothing between them"""
        x = _xfer; rx = self.rx; n = len(a); m = len(b); wait = time.sleep_us
        x(a, rx, n); wait(us); x(b, rx, m)


def _sample():
    in_(pins, 32)


class Rec:
    rate = RATE

    def __init__(self):
        self.buf = memoryview(ROOM); self.n = len(ROOM) // 4; self.dma = rp2.DMA(); self.res = array("i", [0] * 4)
        prog = rp2.asm_pio(in_shiftdir=rp2.PIO.SHIFT_LEFT, autopush=True, push_thresh=32, fifo_join=rp2.PIO.JOIN_RX)(_sample)
        self.prog = prog; self.sm = rp2.StateMachine(0, prog, freq=RATE, in_base=machine.Pin(0))
        self.ctrl = self.dma.pack_ctrl(inc_read=False, inc_write=True, size=2, treq_sel=4)

    def start(self):
        sm = self.sm; sm.active(0); sm.restart()
        while sm.rx_fifo(): sm.get()
        sm.init(self.prog, freq=self.rate, in_base=machine.Pin(0))
        self.dma.config(read=sm, write=self.buf, count=self.n, ctrl=self.ctrl, trigger=True); sm.active(1)

    def end(self, nth):
        """The recording is complete; `nth`: which host frame since start() was the stop"""
        t = time.ticks_ms()
        while self.dma.active():
            if time.ticks_diff(time.ticks_ms(), t) > 50: raise OSError("the recording did not end")
        self.res[0] = nth; return self.res


class Side:
    def __init__(self, out=print):
        self.out = out; self.io = io = barepico.open_io(sys_hz=SYS); self.b = bringup.Bringup(io, "bundles", out=lambda *a: None)
        io.select(); self.rec = Rec(); self.hz = 0; self.h = None; self.say(ready=True, free=gc.mem_free())

    def say(self, **k):
        self.out(json.dumps(k))

    def rest(self):
        """The chip in reset: it drives nothing, and the Pico's own pins on uio are inputs without pulls."""
        self.io.reset(True)
        for g in barepico.UIO_GPIO: machine.Pin(g, machine.Pin.IN, None)
        self.hz = 0

    def levels(self, up):
        """uio[7:0] as the Pico reads them, with its own weak pull-ups or pull-downs"""
        for g in barepico.UIO_GPIO: machine.Pin(g, machine.Pin.IN, machine.Pin.PULL_UP if up else machine.Pin.PULL_DOWN)
        time.sleep_ms(2); v = self.io.platform.read_uio_byte()
        for g in barepico.UIO_GPIO: machine.Pin(g, machine.Pin.IN, None)
        return v

    def open(self, name, under=False, start=True):
        gc.collect()
        with open("bundles/" + name + ".json") as f: d = json.load(f)
        self.d = d; io = self.io
        self.rest(); hz = io.set_clock(d["clk"]); assert hz == d["clk"], hz
        io.sleep_ms(2); io.reset(False); io.sleep_ms(2)
        self.b.connect(); self.b.link = Link(io); self.h = h = self.b.host = bringup.P.Host(self.b.link.xfer); self.x = self.b.link.xfer
        h.clear_err(); st = h.status(); assert st["version"] >= 12 and not st["running"] and not st["host_err"], st
        tape = [0] * 256
        for a, w in d["tape"].items(): tape[int(a)] = w
        words = d["words"] + [0] * (-len(d["words"]) % 256)
        self.b.load(words + (words if under else []), d["cfg_pair"] if under else d["cfg"], tape); self.which = ["a", "a"]
        if start: h.start()
        gc.collect(); self.say(open=name, understudy=under, clock=hz, phase_ns=getattr(self.b.link, "phase_ns", 0), free=gc.mem_free())

    def close(self):
        """Stop, and what the run left: a fault, a broken proof invariant"""
        h = self.h; ff = h.read_dbg(0, 14) >> 31; tape = h.stop() and h.read_tape(0, 256); tw = h.tripwires(); self.rest()
        self.say(closed=True, fault=ff, tripwires=tw, tape="".join("%02x" % (w & 255) for w in tape) if self.d["name"].startswith("ee") else None)

    # the stopped copy k starts again while the other one works, and must do the same as it does before it is trusted: the
    # difference flag stays clear for `watch` ms of traffic. A start that falls badly is tried again
    def join(self, k, settle, watch, done):
        h = self.h
        for n in range(1, 40):
            h.ctx_start(1 << k); time.sleep_ms(settle); h.pair_watch(0); time.sleep_ms(watch); st = h.pair_state(0)
            done["starts"] += 1
            if len(st["live"]) == 2 and not st["differ"]: return True
            if k in st["live"]: h.ctx_stop(1 << k)
        return False

    def both(self, done):
        """Between two frames: both copies stop, and start again in one frame"""
        h = self.h; h.ctx_stop(3); h.ctx_start(3); time.sleep_ms(1); h.pair_watch(0); time.sleep_ms(1); st = h.pair_state(0); done["starts"] += 1
        return len(st["live"]) == 2 and not st["differ"]

    def i2c(self, n, seed=1, settle=3, watch=4, quiet=512, swaps=True):
        """n takeovers while the ESP32 reads and writes: the driver is stopped at a random moment, or the pair swaps"""
        h, rec = self.h, self.rec; random.seed(seed); t0 = said = time.ticks_ms()
        done = {"stops": 0, "swaps": 0, "starts": 0, "in_byte": 0, "in_transfer": 0, "idle": 0, "unknown": 0, "to": [0, 0]}; bits = [0] * 10; bad = 0
        assert self.join(1, settle, watch, done), "the copies do not get into step"
        for i in range(n):
            d = h.pair_state(0)["driver"]; o = d ^ 1
            if swaps and random.randrange(3) == 0:
                now = h.pair_swap(0, quiet, driver=d); done["swaps"] += 1
            else:
                cmd = bytes((STOP, 1 << d)); wait = random.randrange(1200, 3600); rec.start(); time.sleep_us(wait); self.x(cmd)
                r = rec.end(1); _scan_i2c(rec.buf, rec.n, r); done["stops"] += 1
                if r[0] < 0 or r[1] < 0: done["unknown"] += 1
                elif not r[1]: done["idle"] += 1
                else:
                    done["in_transfer"] += 1; bits[r[2]] += 1
                    if 1 <= r[2] <= 8: done["in_byte"] += 1
                now = h.pair_state(0)["driver"]
                if not self.join(d, settle, watch, done): bad += 1; self.say(FAIL="context %d does not get into step again" % d, at=i); break
            done["to"][o] += 1
            if now != o: bad += 1; self.say(FAIL="the other copy does not drive", at=i)
            if time.ticks_diff(time.ticks_ms(), said) > 10000: said = time.ticks_ms(); self.say(done=i + 1, of=n, s=time.ticks_diff(said, t0) // 1000, starts=done["starts"])
        self.say(takeovers=done["stops"] + done["swaps"], bad=bad, clocks_in_byte=bits, ms=time.ticks_diff(time.ticks_ms(), t0), state=h.pair_state(0), **done)

    def update(self, n, seed=2, settle=6, watch=6, quiet=512):
        """n times a program is written into the copy that does not drive, joins the traffic and is swapped in; `b` answers a tick later than `a`"""
        h = self.h; random.seed(seed); t0 = said = time.ticks_ms(); bad = written = other = same = 0; kinds = {"aa": 0, "ab": 0, "ba": 0, "bb": 0}
        for i in range(n):
            d = h.pair_state(0)["driver"]; o = d ^ 1; to = random.choice("ab") if i & 1 else "ab"[self.which[d] == "a"]
            for k in range(20):
                h.reload(o, [(o << 8 | at, ws) for at, ws in self.d["runs"][str(o) + to]], paged=True); written += 1
                time.sleep_ms(settle); h.pair_watch(0); time.sleep_ms(watch); st = h.pair_state(0); self.which[o] = to
                if self.which[d] != to or not st["differ"]: break     # the same build must do the same; another one may not
            else:
                bad += 1; self.say(FAIL="the same build does not get into step", at=i); break
            kinds[self.which[d] + to] += 1; other += self.which[d] != to and st["differ"]
            if h.pair_swap(0, quiet) != o: bad += 1; self.say(FAIL="no swap", at=i)
            if time.ticks_diff(time.ticks_ms(), said) > 10000: said = time.ticks_ms(); self.say(done=i + 1, of=n, s=time.ticks_diff(said, t0) // 1000)
        self.say(updates=n, bad=bad, written=written, kinds=kinds, another_build_shows=other, ms=time.ticks_diff(time.ticks_ms(), t0), state=h.pair_state(0))

    def alone(self, n, off_ms=2, every_ms=100, seed=3):
        """The control: the same stops of a program without an understudy, started again off_ms later"""
        h = self.h; random.seed(seed)
        for i in range(n):
            time.sleep_us(random.randrange(3000)); h.ctx_stop(1); time.sleep_ms(off_ms); h.ctx_start(1); time.sleep_ms(every_ms)
        self.say(stopped=n)

    def pop(self, ctx, ms):
        t = time.ticks_us()
        while True:
            v = self.h.mbx_pop(ctx)
            if v is not None or time.ticks_diff(time.ticks_us(), t) > 1000 * ms: return v

    def uart(self, n, seed):
        """n bytes through the library's sender; the ESP32 sends each back and the library's receiver reads it"""
        h = self.h; time.sleep_ms(5); bad = 0
        while h.mbx_pop(1) is not None: pass
        for i in range(n):
            want = byte_at(seed, i); h.mbx_push(0, want); got = self.pop(1, 60)
            if got != want:
                bad += 1
                if bad < 6: self.say(FAIL="byte", at=i, got=got, want=want)
        self.say(uart=self.d["baud"], bytes=n, bad=bad)

    def ir(self, words, ms):
        """Frames for nec_tx, one after the other, and whatever nec_rx reports, for ms"""
        h = self.h; t0 = time.ticks_ms(); todo = list(words); inside = sent = 0; got = []
        while time.ticks_diff(time.ticks_ms(), t0) < ms:
            if todo and inside < 2: h.mbx_push(0, todo.pop(0)); inside += 1
            if inside and h.mbx_pop(0) is not None: inside -= 1; sent += 1
            v = h.mbx_pop(1)
            if v is not None: got.append("%08x" % v)
            if not words and not v: time.sleep_ms(1)
        self.say(sent=sent, got=got)

    def frame_at(self):
        """Of the frame just sent: us from the host's last word to the line's first and last low"""
        self.rec.end(1); r = self.rec.res; _line(self.rec.buf, self.rec.n, r); assert r[2] > 0, "no frame in the recording"
        return r[1] * 1000000 // RATE, r[2] * 1000000 // RATE

    def runs(self):
        """The line in the recording, as the samples between its changes, the first one high"""
        b = self.rec.buf; o = []; was = 1; at = 0
        for i in range(self.rec.n):
            v = b[4 * i + 2] >> 5 & 1
            if v != was: o.append(i - at); was = v; at = i
        return o[:140]

    def windows(self, f, win):
        """Sends this frame unstopped and learns when a frame of its length lies on the line. True when that is not known well yet"""
        w = win.get(f[2])
        if w and w[2] >= 2: return False
        h = self.h; gc.collect(); h.mbx_push(0, f[0] << 16 | f[2]); h.mbx_push(0, f[3]); self.rec.start(); self.x(bringup.P.plan_mbx_push(0, f[4])[0]); self.v = self.pop(0, 100)
        a, b = self.frame_at(); win[f[2]] = (max(a, w[0]), min(b, w[1]), 2) if w else (a, b, 1); return True

    def can(self, n, seed, takeovers=False, gap_us=0, rseed=4, want=1, together=False):
        """n frames; with `takeovers` the copy that drives is stopped once in each, anywhere from the host's last word to the end of the frame.
        `together`: then both copies start again in one frame, in step, as a program needs that keeps its working values on the tape
        (can_tx builds the frame there): a copy that joined alone is up to a slot apart, and a hard stop may then lose or repeat a store
        (docs/11-SEMANTICS 9.1; test/pairs/joined.py: 26 of 960 such stops spoil the frame, none of 480 in step)"""
        h, rec = self.h, self.rec; random.seed(rseed); spb = RATE // (1000 * self.d["kbps"]); t0 = said = time.ticks_ms(); acks = odd = silent = bad = 0
        done = {"starts": 0, "in_frame": 0, "outside": 0, "to": [0, 0]}; win = {}; bits = {}; push = bringup.P.plan_mbx_push
        if takeovers: assert self.both(done) if together else self.join(1, 1, 1, done), "the copies do not get into step"
        for i in range(n):
            f = frame(seed, i); stop = takeovers and not self.windows(f, win)
            if takeovers and not stop: v = self.v
            else:
                h.mbx_push(0, f[0] << 16 | f[2]); h.mbx_push(0, f[3])
                if stop:
                    d = h.pair_state(0)["driver"]; c = push(0, f[4])[0]; x = bytes((STOP, 1 << d)); wait = random.randrange(max(1, win[f[2]][1] - 40))
                    if not i & 3: gc.collect()                      # here, not between a recording's start and its stop
                    rec.start(); self.b.link.two(c, wait, x)
                else: h.mbx_push(0, f[4])
                v = self.pop(0, 100)
            if v is None: silent += 1
            elif v == want: acks += 1
            else: odd += 1
            if stop:
                r = rec.end(2); g = _flag(rec.buf, rec.n, 6 * spb); _scan_can(rec.buf, rec.n, r, spb); done["to"][d ^ 1] += 1; k = -1
                if r[0] < 0: bad += 1; self.say(FAIL="the stop is not in the recording", at=i)
                elif r[1] >= 0: done["in_frame"] += 1; k = r[2] // spb; bits[k // 10 * 10] = bits.get(k // 10 * 10, 0) + 1
                else: done["outside"] += 1
                if g >= 0: self.say(flag=g, at=i, dlc=f[2], stop=r[0], bit=k, driver=d, runs=self.runs())
                if h.pair_state(0)["driver"] != d ^ 1: bad += 1; self.say(FAIL="the other copy does not drive", at=i)
                if not (self.both(done) if together else self.join(d, 1, 1, done)): bad += 1; self.say(FAIL="context %d does not get into step again" % d, at=i); break
            if gap_us: time.sleep_us(gap_us)
            if time.ticks_diff(time.ticks_ms(), said) > 10000: said = time.ticks_ms(); self.say(done=i + 1, of=n, s=time.ticks_diff(said, t0) // 1000, as_wanted=acks)
        self.say(frames=n, as_wanted=acks, other=odd, silent=silent, bad=bad, takeovers=sum(done["to"]), windows_us=sorted(win.items()), by_ten_bits=sorted(bits.items()), ms=time.ticks_diff(time.ticks_ms(), t0), **done)

    def share(self, n, seed, kind, stops=False, rseed=6):
        """n frames on a bus where other nodes send too; with `stops` the copy that drives is stopped once for each, at any moment of the wait or the frame"""
        h = self.h; random.seed(rseed); acks = odd = silent = bad = 0; done = {"starts": 0}; t0 = said = time.ticks_ms(); took = [0, 0]; push = bringup.P.plan_mbx_push
        if stops: assert self.join(1, 1, 1, done), "the copies do not get into step"
        for i in range(n):
            f = frame(seed, i, kind); h.mbx_push(0, f[0] << 16 | f[2]); h.mbx_push(0, f[3])
            if stops: d = h.pair_state(0)["driver"]; self.b.link.two(push(0, f[4])[0], random.randrange(700), bytes((STOP, 1 << d))); took[d ^ 1] += 1
            else: h.mbx_push(0, f[4])
            v = self.pop(0, 500)
            if v is None: silent += 1
            elif v == 1: acks += 1
            else: odd += 1; self.say(odd=v, at=i)
            if stops:
                if h.pair_state(0)["driver"] != d ^ 1: bad += 1; self.say(FAIL="the other copy does not drive", at=i)
                if not self.join(d, 1, 1, done): bad += 1; self.say(FAIL="context %d does not get into step again" % d, at=i); break
            if time.ticks_diff(time.ticks_ms(), said) > 10000: said = time.ticks_ms(); self.say(done=i + 1, of=n, s=time.ticks_diff(said, t0) // 1000, acknowledged=acks)
        self.say(shared=n, acknowledged=acks, other=odd, silent=silent, bad=bad, takeovers=sum(took), to=took, ms=time.ticks_diff(time.ticks_ms(), t0), **done)

    def can_stops(self, n, seed, rseed=5):
        """The control: a program without an understudy, stopped inside each frame and started again. Frames of a length not yet timed go unstopped"""
        h = self.h; random.seed(rseed); acks = stops = 0; win = {}
        for i in range(n):
            f = frame(seed, i)
            if self.windows(f, win): time.sleep_ms(2); continue
            a, b, _ = win[f[2]]; h.mbx_push(0, f[0] << 16 | f[2]); h.mbx_push(0, f[3]); stops += 1
            self.b.link.two(bringup.P.plan_mbx_push(0, f[4])[0], random.randrange(a, max(b - 60, a + 1)), b"\x22\x01"); acks += self.pop(0, 3) == 1
            h.ctx_start(1); time.sleep_ms(3)
        self.say(stopped=stops, finished=acks, frames=n, windows_us=sorted(win.items()))

    def canrx(self, seed, n, ms, mixed=True):
        """What can_rx reports of n frames of a sequence that the ESP32 sends: all its words first, then the comparison"""
        gc.collect(); m = self.b.link.drain(ROOM, ms); last = time.ticks_ms()
        good = missed = wrong = crc = i = p = 0; at = lambda k: int.from_bytes(ROOM[4 * k:4 * k + 4], "big") if k < m else 0
        while p < m:
            if time.ticks_diff(time.ticks_ms(), last) > 5000: last = time.ticks_ms(); self.say(checked=i, of=n)
            a = at(p)
            if a == 0x20000000: crc += 1; p += 1; continue
            k = at(p + 1); q = 0 if not k else 1 if k < 5 else 2; got = (a & 0x1FFFFFFF, a >> 31, k, at(p + 2) if q else 0, at(p + 3) if q > 1 else 0)
            for j in range(9):
                if i + j < n and got == frame(seed, i + j, mixed): good += 1; missed += j; i += j + 1; p += 2 + q; break
            else:
                wrong += 1; p += 1
                if wrong > 20: break
                if wrong < 6: self.say(FAIL="frame", near=i, got=got, want=frame(seed, i, mixed))
        self.say(received=good, missed=missed + n - i, wrong=wrong, crc=crc, of=n, words=m)
