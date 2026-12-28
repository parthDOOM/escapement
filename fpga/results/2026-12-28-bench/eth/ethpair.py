# Ethernet with an understudy: the copy that drives is stopped while a frame is on the wire (docs/11 9.1). Wiring and laptop as ethbench.py.
#     import ethpair
#     ethpair.tx(40)                 numbered 900-byte frames, one stop inside each
#     ethpair.tx(10, single=True)    the control: the same stop with no understudy
#     ethpair.ping(60)               ARP, ping and UDP echo, one stop inside each reply
import random
import barepico, ethbench
from bringup import CS, MOSI, SCK, Fail, P
from barepico import SIO_GPIO_OUT, UI_MASK, UI_SHIFT


def frame(n, size):
    f = ethbench.DST + ethbench.SRC + b"\x88\xb5" + ("escapement eth_pair %d " % n).encode()
    return f + bytes((7 * n + 31 * i) & 255 for i in range(size - len(f)))


class Pair(ethbench.EthBench):
    single = False

    def prepare(self):
        self.n = {"stop": 0, "swap": 0, "joint starts": 0}
        self.at = []
        mem = self.io.platform.mem32
        base = mem[SIO_GPIO_OUT] & ~UI_MASK & 0x3FFFFFFF
        self.tab = [None]
        for mask in (1, 2):                       # CTX_STOP as a burst: 15 us in place of milliseconds
            t = ethbench.array("I", [base])
            for byte in P.plan_ctx_stop(mask)[0]:
                for i in range(7, -1, -1):
                    m = base | ((MOSI if byte >> i & 1 else 0) << UI_SHIFT)
                    t.append(m); t.append(m | (SCK << UI_SHIFT)); t.append(m)
            t.append(base | (CS << UI_SHIFT))
            self.tab.append(t)
        t = ethbench.array("I", [base | (CS << UI_SHIFT)] * 1000); t0 = self.io.ticks_us()
        ethbench.blast(mem, SIO_GPIO_OUT, t, self.delay); self.ns = self.io.ticks_diff(self.io.ticks_us(), t0)    # one write, in ns

    def arm(self):
        """Half the time the understudy drives when the frame is sent. Returns the driver's stop burst."""
        if self.single: return self.tab[1]
        h = self.host; st = h.pair_state(0)
        if len(st["live"]) != 2: raise Fail("a copy is gone: %r" % st)
        if random.randrange(2): h.pair_swap(0, 64); self.n["swap"] += 1; st = h.pair_state(0)
        self.driver = st["driver"]
        return self.tab[1 + self.driver]

    def hit(self, tab, lo, hi, t0):
        """Stop the driver lo to hi microseconds after t0."""
        io = self.io; d = random.randrange(lo, hi)
        while io.ticks_diff(io.ticks_us(), t0) < d: pass
        ethbench.blast(io.platform.mem32, SIO_GPIO_OUT, tab, self.delay)
        self.at.append(io.ticks_diff(io.ticks_us(), t0)); self.n["stop"] += 1

    def last_and_stop(self, words, tab, hi):
        """The last words and, at most hi us after them, the driver's stop, in one burst: a reply lasts 58 us and more."""
        mem = self.io.platform.mem32; base = mem[SIO_GPIO_OUT] & ~UI_MASK & 0x3FFFFFFF
        t = ethbench.burst_table(words, base, UI_SHIFT); n = random.randrange(0, hi * 1000 // self.ns - len(tab))
        idle = base | (CS << UI_SHIFT)
        for _ in range(n): t.append(idle)
        t.extend(tab); ethbench.blast(mem, SIO_GPIO_OUT, t, self.delay)
        self.at.append((n + len(tab)) * self.ns // 1000); self.n["stop"] += 1
        if self.host.status()["host_err"]: raise Fail("a push or the stop was refused")

    def check(self):
        if self.single: return
        st = self.host.pair_state(0)
        if st["live"] != [1 - self.driver] and tuple(st["live"]) != (1 - self.driver,) or st["driver"] != 1 - self.driver:
            raise Fail("the other copy does not drive alone: %r (stopped %d)" % (st, self.driver))

    def both(self):
        """Both copies start together."""
        h = self.host; h.ctx_stop(3); h.ctx_start(1 if self.single else 3); self.n["joint starts"] += 1; self.io.sleep_ms(3)

    def tx(self, count, size, lo, hi, gap_ms):
        io, h = self.io, self.host; ok = 0
        for k in range(1, count + 1):
            w = ethbench.frame_words(frame(k, size)); tab = self.arm()
            self.push_words(w[:-8])
            t = ethbench.burst_table(w[-8:], io.platform.mem32[SIO_GPIO_OUT] & ~UI_MASK & 0x3FFFFFFF, UI_SHIFT)
            ethbench.blast(io.platform.mem32, SIO_GPIO_OUT, t, self.delay); t0 = io.ticks_us()
            self.hit(tab, lo, hi, t0); self.check()
            v = None; t1 = io.ticks_us()
            while v is None and io.ticks_diff(io.ticks_us(), t1) < 200000: v = h.mbx_pop(0)
            if self.single:
                if v is not None: ok += 1
            elif v is None or (v >> 28) & 7 != ethbench.JOB_SEND or (v >> 25) & 7: raise Fail("frame %d: status %r" % (k, v))
            else: ok += 1
            st = h.status()
            if st["fault"] or st["host_err"]: raise Fail("frame %d: %r" % (k, st))
            self.both(); io.sleep_ms(gap_ms)
        return ok


def _open(io, out, bundle, bundles, seed, single):
    random.seed(seed)
    if io is None: io = barepico.open_io(sys_hz=ethbench.SYS_HZ)
    e = Pair(io, bundles, out, bundle); e.single = single; e.setup(); e.prepare(); return e


def _end(e, out):
    tw = e.host.tripwires()
    if tw: raise Fail("tripwires 0x%x" % tw)
    a = sorted(e.at) or [0]
    out("ethpair: %r; stops %d to %d us after the last word, middle %d" % (e.n, a[0], a[-1], a[len(a) // 2]))


def tx(count=40, size=900, lo=20, hi=700, gap_ms=60, seed=1, single=False, settle_ms=8000, bundles="bundles", io=None, out=print):
    e = None
    try:
        e = _open(io, out, "eth_tx" if single else "eth_tx_pair", bundles, seed, single)
        e.io.sleep_ms(settle_ms)
        ok = e.tx(count, size, lo, hi, gap_ms); _end(e, out)
        out("ethpair: %d frames started, %d reported as sent%s" % (count, ok, " (control, no understudy)" if single else ""))
        return ok
    except Fail as x:
        out("ethpair: FAIL  %s" % x)


def ping(seconds=60, ip="169.254.0.42", hi=62, count=0, seed=1, bundles="bundles", io=None, out=print):
    e = None
    try:
        e = _open(io, out, "eth_trx_pair", bundles, seed, False); h = e.host
        push, pop = e.push_words, h.mbx_pop

        def push_words(words):
            if words[0] >> 28 != 2: return push(words)
            tab = e.arm(); push(words[:-3]); e.last_and_stop(words[-3:], tab, hi); e.check()

        def mbx_pop(ctx):
            v = pop(ctx)
            if v is not None and (v >> 24) & 3 == ethbench.TAG_SENT: e.both()
            return v
        e.push_words, h.mbx_pop = push_words, mbx_pop
        n = e.respond(ethbench._ip(ip), ethbench.SRC, seconds, count); _end(e, out)
        out("ethpair: %r" % n)
        return n
    except Fail as x:
        out("ethpair: FAIL  %s" % x)
