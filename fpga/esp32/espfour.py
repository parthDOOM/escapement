# The Pico's part of the ESP32 bench's step four: two pairs of UART transmitters, a stream each, and every page of the program store
# changed under them (scripts/four_pages.py has the same in simulation). The ESP32 receives both streams and knows what has to come.
#
#     import espfour; s = espfour.Four(); s.open("four"); s.ready(51, 52); s.go(4, 2); s.end()
import gc
import random
import time
import micropython
import espside
from espside import Side, _xfer
from espdata import byte_at
from bringup import P

N = 4096                                          # the streams' bytes, then the same again
SLOT = 164                                        # us, of 4,096 ticks at 25 MHz
DBG = P.plan_read_dbg(0, 28)[0]                   # the pairs: who drives, who is live, whether the two differ


class Four(Side):
    def ready(self, one, two):
        self.rec = espside.ROOM = None; gc.collect()                # (nothing is recorded here, and the 32 KB are needed)
        self.steps = [(ctx, [P.plan_write_imem(a + i, ws[i:i + 4])[0] for a, ws in writes for i in range(0, len(ws), 4)]) for ctx, writes in self.d.pop("steps")]; gc.collect()
        self.data = [bytes(byte_at(s, i) for i in range(N)) for s in (one, two)]; self.sent = [0, 0]; self.held = 3; self.spoil = None
        self.say(ready=True, free=gc.mem_free()); self.serve(3 * SLOT); self.h.pair_watch(0); self.h.pair_watch(1); self.held = 0

    @micropython.native
    def serve(self, us):
        """A look at both mailboxes again and again for `us`, and a byte into each that has room, but for a stream that is held back"""
        x = _xfer; rx = self.b.link.rx; st = b"\0\0\0\0"; p = bytearray(b"\x40\0\0\0\0\0"); now = time.ticks_us; diff = time.ticks_diff; t = now()
        da, db = self.data; a, b = self.sent; held = self.held; ga = not held & 1; gb = not held & 2
        while True:
            x(st, rx, 4); full = rx[2] >> 4
            if ga and not full & 1: p[1] = 0; p[5] = da[a & 4095]; a += 1; x(p, rx, 6)
            if gb and not full & 4: p[1] = 2; p[5] = db[b & 4095]; b += 1; x(p, rx, 6)
            if diff(now(), t) >= us: break
        self.sent[0] = a; self.sent[1] = b

    def pair(self, p):
        """Of pair p, from one frame and without a dictionary: bit 0 the understudy drives, 1 and 2 the copies are live, 3 they differ, 4 a swap waits"""
        rx = self.b.link.rx; _xfer(DBG, rx, 7); return rx[6] >> 4 * p & 15 | (rx[5] >> p & 1) << 4

    def swap(self, p, to):
        """The pins of pair p to context `to`, after 1,024 quiet ticks; the streams go on while it waits. Only if the other one drives, both are live,
        the two do not differ and no swap waits"""
        rx = self.b.link.rx; v = self.pair(p)
        if v != 6 | ~to & 1: raise self.h.NotInStep("context %d is not in step: %d" % (to, v))
        _xfer(bytes((P.CTX_SWAP, p << 4 | 6)), rx, 2)
        for _ in range(2000):
            self.serve(0); v = self.pair(p)
            if not v & 16: break
        else: _xfer(bytes((P.CTX_SWAP, p << 4 | 32)), rx, 2); v = self.pair(p)          # taken back
        if v & 17 != to & 1: raise OSError("context %d does not drive: %d" % (to, v))

    def one(self, ctx, frames, kind, work=0):
        """One page: the silent copy stopped, written, started in a pause of its stream and given the pins. kind 1: the same pause and nothing else, after
        `work` us without a change. The time that the writing took"""
        x = _xfer; rx = self.b.link.rx; pair = ctx >> 1; t0 = time.ticks_us()
        if kind == 2:
            if self.pair(pair) & 1 == ctx & 1: self.swap(pair, ctx ^ 1)
            x(bytes((P.CTX_STOP, 1 << ctx)), rx, 2); x(bytes((P.IMEM_PAGE, ctx)), rx, 2)
            for f in frames: x(f, rx, len(f)); self.serve(0)
            x(bytes((P.IMEM_PAGE, 0)), rx, 2)
        else: self.serve(work)
        t = time.ticks_diff(time.ticks_us(), t0)
        self.serve(4 * SLOT); self.held = 1 << pair; self.serve(2 * SLOT)          # what the pair has is sent
        if kind == 2: x(bytes((P.CTX_START, 1 << ctx)), rx, 2)
        self.serve(5 * SLOT // 2); self.held = 0; x(bytes((P.IRQ_CLEAR, 2 << 2 * pair)), rx, 2); self.serve(6 * SLOT)
        v = self.pair(pair)
        if v & 14 != 6 or rx[0] & 0x10: raise OSError("context %d is not in step: %d, status %d" % (ctx, v, rx[0]))
        if kind == 2: self.swap(pair, ctx)
        self.serve(6 * SLOT); return t

    def go(self, rounds, kind, work=0):
        """Each round changes all four pages to the other program, one page at a time. kind 0: the streams alone; 1: the pauses; 2: the change"""
        t0 = time.ticks_ms(); steps = self.steps; lo = 1 << 29; hi = 0; gc.collect()
        for r in range(rounds):
            for ctx, frames in steps[4 * (r & 1):4 * (r & 1) + 4]:
                if kind: w = self.one(ctx, frames, kind, work); lo = min(lo, w); hi = max(hi, w)
                else: self.serve(work)
            if r % 500 == 499: self.say(rounds=r + 1, sent=self.sent)
        h = self.h; self.say(rounds=rounds, kind=kind, pages=4 * rounds if kind == 2 else 0, sent=self.sent, ms=time.ticks_diff(time.ticks_ms(), t0), writing_us=[lo, hi] if kind else None,
                             drivers=[h.pair_state(p)["driver"] for p in (0, 1)], differ=[h.pair_state(p)["differ"] for p in (0, 1)])

    def wrong(self, stream, kind):
        """To try the receiver: a byte with one bit changed, or one left out"""
        if kind == "bit": d = bytearray(self.data[stream]); d[self.sent[stream] + 20 & N - 1] ^= 1; self.data[stream] = bytes(d)
        else: self.sent[stream] += 1
        self.serve(200 * SLOT); self.say(spoilt=kind, stream=stream, sent=self.sent)

    def end(self, rounds=0):
        """The streams run dry; then, with the chip stopped, all four pages are read back"""
        h = self.h; self.held = 3; self.serve(4 * SLOT); ff = h.read_dbg(0, 14) >> 31; h.stop(); want = self.d["b"] if rounds & 1 else self.d["words"] + [0] * (-len(self.d["words"]) % 1024); bad = []
        for p in range(4):
            h.imem_page(p); bad.append(sum(w != want[256 * p + a + i] for a in range(0, 256, 32) for i, w in enumerate(h.read_imem(a, 32))))
        h.imem_page(0); tw = h.tripwires(); self.rest(); self.say(ended=True, sent=self.sent, program="B" if rounds & 1 else "A", words_not_as_written=bad, fault=ff, tripwires=tw)

    # ---- step tally: the counter of scripts/once.py, which the ESP32 gives numbered commands
    def fresh(self):
        """A new session: the chip stopped, its one word of tape set back, started"""
        h = self.h; h.stop(); h.write_tape(16, [40]); h.start(); self.say(fresh=True)

    def stops(self, seed, pair=True):
        """While a session goes on, which the number on the tape tells: the driving copy is stopped at random moments and started again beside the other
        one (`pair` False: the only copy, 0.1 ms later). Ends when command 127 is done"""
        h = self.h; x = _xfer; rx = self.b.link.rx; random.seed(seed); n = 0; to = [0, 0]; t0 = time.ticks_ms(); sleep = time.sleep_us; last = 0
        while last != 127 and time.ticks_diff(time.ticks_ms(), t0) < 4000:
            last = h.read_tape(16, 1)[0] >> 8 & 127
            if not last: continue                                                            # it has not begun
            d = self.pair(0) & 1 if pair else 0; sleep(random.randrange(800)); x(bytes((P.CTX_STOP, 1 << d)), rx, 2)
            if last < 127: n += 1
            if pair:
                v = self.pair(0); to[v & 1] += last < 127
                if v & 7 != (2 if d else 5): raise OSError("after a stop of context %d: %d" % (d, v))
            sleep(100); x(bytes((P.CTX_START, 1 << d)), rx, 2); sleep(1500)                  # (it waits for a request, as the other does, and is beside it from the next one on)
        self.say(stops=n, to=to, last=last, ms=time.ticks_diff(time.ticks_ms(), t0))

    def word(self):
        h = self.h; ff = h.read_dbg(0, 14) >> 31; h.stop(); w = h.read_tape(16, 1)[0]; self.say(last=w >> 8, value=w & 255, fault=ff, tripwires=h.tripwires())
