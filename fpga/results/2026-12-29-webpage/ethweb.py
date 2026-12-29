# A web page over 10BASE-T, the copy of eth_trx that drives the wire stopped inside every frame. On the Pico W beside ethpair.py
# (fpga/results/2026-12-28-bench/eth), with the wiring and clock of ethbench.py.
#     import ethweb
#     ethweb.serve(120)                 a page at http://169.254.0.42/, a stop inside each frame the chip sends
#     ethweb.serve(120, single=True)    to compare: one copy, stopped inside each frame of the page the first time it is sent
#     ethweb.serve(120, stops=False)    one copy, no stops: the wiring and the browser alone
# A line of JSON for each frame sent: its number, kind, segment, length, CRC-32, the stop, and what the chip reported.
import json
import random
import binascii
import barepico, ethbench, ethpair, webtcp
from bringup import Fail, P
from barepico import SIO_GPIO_OUT, UI_MASK, UI_SHIFT

START_US = 4                          # from the last word pushed to the frame's first bit (measured on the simulated chip's pins)
TIMERAWL = 0x40054028                 # the RP2040's microsecond timer
if ethbench.MPY:
    import machine, micropython

    @micropython.viper
    def _shot(addr: uint, a, na: int, b, nb: int, wait: int, out, timer: uint):
        """Table a, `wait` microseconds from its last write, table b. out: the timer at a's last write and at b's."""
        p = ptr32(addr)
        tm = ptr32(timer)
        o = ptr32(out)
        t = ptr32(a)
        i = 0
        while i < na:
            p[0] = t[i]
            i += 1
        t0 = tm[0]
        while tm[0] - t0 < wait:
            pass
        t = ptr32(b)
        i = 0
        while i < nb:
            p[0] = t[i]
            i += 1
        o[1] = tm[0]
        o[0] = t0
SHORT_US = 56                         # a 60-byte frame ends 62 us after the last word: its stop comes before this


class Server(ethpair.Pair):
    def arm(self, copy=None):
        """The stop burst for the copy that drives; `copy` (0 or 1) is made the driver first."""
        if self.single:
            self.driver = 0
            return self.tab[1]
        h = self.host
        st = h.pair_state(0)
        if len(st["live"]) != 2:
            raise Fail("a copy is gone: %r" % st)
        if copy is None:
            copy = random.randrange(2)
        if st["driver"] != copy:
            h.pair_swap(0, 64)
            self.n["swap"] += 1
            st = h.pair_state(0)
        self.driver = st["driver"]
        if self.driver != copy:
            raise Fail("the swap did not make copy %d the driver: %r" % (copy, st))
        return self.tab[1 + self.driver]

    def shot(self, a, b, wait):
        """Two bursts, `wait` microseconds between them, with the interrupts held off: the Pico's USB would now and then come between
        for up to 200 us. Returns the microseconds from the first one's end to the second one's, by the Pico's timer."""
        mem = self.io.platform.mem32
        if not ethbench.MPY:                    # the simulated chip's host: a write takes self.ns
            ethbench.blast(mem, SIO_GPIO_OUT, a, self.delay)
            n = wait * 1000 // self.ns
            ethbench.blast(mem, SIO_GPIO_OUT, [self.idle()] * n + list(b), self.delay)
            return (n + len(b)) * self.ns // 1000
        irq = machine.disable_irq()
        _shot(SIO_GPIO_OUT, a, len(a), b, len(b), wait, self.stamps, TIMERAWL)
        machine.enable_irq(irq)
        return (self.stamps[1] - self.stamps[0]) & 0xFFFFFFFF    # (ticks_diff takes 30 bits)

    def prepare(self):
        super().prepare()
        if self.delay:
            raise Fail("the burst needs a delay of %d here, and the stop's has none" % self.delay)
        self.stamps = ethbench.array("I", [0, 0])
        t = ethbench.array("I", [self.idle()] * len(self.tab[1]))
        self.tab_us = min([self.shot(t, t, 0) for _ in range(3)])      # how long the stop's own burst takes

    def idle(self):
        return (self.io.platform.mem32[SIO_GPIO_OUT] & ~UI_MASK & 0x3FFFFFFF) | (ethpair.CS << UI_SHIFT)

    def burst(self, words, tab, us):
        """The frame's last words and the driver's stop, `us` after the frame's first bit. Returns where it came."""
        t = ethbench.burst_table(words, self.idle() & ~(ethpair.CS << UI_SHIFT), UI_SHIFT)
        self.n["stop"] += 1
        return self.shot(t, tab, max(0, us + START_US - self.tab_us)) - START_US

    def put(self, o, stop):
        """One frame, with the driver's stop inside it if `stop`, and its line in the log. The copy that is left goes on alone and
        listens: an answer can come microseconds after the frame. Both start together again just before the next frame."""
        io, h = self.io, self.host
        if self.alone:
            self.both()
            self.alone = False
        w = ethbench.frame_words(o.frame)
        w[0] |= ethbench.CMD_SEND
        self.sent += 1
        at = None
        if not stop:
            self.push_words(w)
        else:
            tab = self.arm(o.plan[1] if o.plan else None)
            k = 8 if o.plan else 3
            self.push_words(w[:-k])
            at = self.burst(w[-k:], tab, o.plan[0] if o.plan else random.randrange(self.tab_us, SHORT_US) - START_US)
            self.check()
        # the chip's report: from the copy that is left. A copy stopped alone reports nothing
        v, t1, held = None, io.ticks_us(), False
        limit = 20000 if self.single and stop else 200000
        while io.ticks_diff(io.ticks_us(), t1) < limit:
            v = h.mbx_pop(0)
            if v is not None and (v >> 24) & 3 == ethbench.TAG_SENT:
                break
            held = held or v is not None  # a frame that came before this one was sent: it is lost, and comes again
            v = None
        ok = v is not None and (v >> 3) & 7 == ethbench.JOB_SEND and not v & 7
        st = h.status()
        if st["fault"] or st["host_err"]:
            raise Fail("frame %d: %r" % (self.sent, st))
        if not ok and not (self.single and stop):
            raise Fail("frame %d: the chip did not report it as sent (%r)" % (self.sent, v))
        self.say("tx " + json.dumps({"n": self.sent, "kind": o.kind, "seg": o.seg, "again": o.again, "len": len(o.frame),
                                     "crc": "%08x" % (binascii.crc32(o.frame) & 0xFFFFFFFF), "stop_us": at, "plan_us": o.plan[0] if stop and o.plan else None,
                                     "copy": self.driver if stop else None, "reported": ok}))
        if self.single and stop:
            self.both()                   # nobody is left
        else:
            self.alone = stop
            if held:                      # only then: an answer may be in the buffer already, and has to stay there until it is read
                self.push_words([ethbench.CMD_RELEASE])

    def get(self, v):
        """A received frame as webtcp wants it: its first 64 bytes and the last four of its IP packet, or None."""
        h = self.host
        bits = v & 0x3FFF
        if not v >> 31 or bits < 60 * 8:
            self.n["bad"] = self.n.get("bad", 0) + 1
            return None
        ws = h.read_tape(ethbench.TRX_RB, 16)
        head = b"".join([w.to_bytes(4, "little") for w in ws])
        if not self.web.wants(head):
            return None
        end = 14 + ((head[16] << 8) | head[17])
        if head[13] == 6 or end <= 64:
            return head, head[end - 4:end]
        if end > bits // 8 - 4:
            return None
        a = (end - 4) // 4
        ws = h.read_tape(ethbench.TRX_RB + a, 2 if end % 4 else 1)
        t = b"".join([w.to_bytes(4, "little") for w in ws])
        return head, t[(end - 4) % 4:(end - 4) % 4 + 4]

    def serve(self, seconds, stops, pages, rows, ip):
        io, h = self.io, self.host
        self.sent, self.alone = 0, False
        single = self.single

        def page(path):
            if path != b"/":
                return [webtcp.NOT_FOUND], None
            segs, plans = webtcp.make_page(stops, single, rows)
            c = 0
            for s in segs:
                c = binascii.crc32(s, c)
            self.say("page " + json.dumps({"frames": len(segs), "bytes": sum([len(s) for s in segs]), "crc": "%08x" % (c & 0xFFFFFFFF)}))
            return segs, plans
        w = self.web = webtcp.Web(ip, ethbench.SRC, page)
        t0 = io.ticks_us()
        up = 0                            # milliseconds since the start: ticks_us wraps after 18 minutes on this port
        try:
            while up < seconds * 1000 and not (pages and w.finished >= pages and not w.conns):
                d = io.ticks_diff(io.ticks_us(), t0) // 1000
                if d >= 100:
                    up += d
                    t0 = io.ticks_us()
                    d = 0
                now = up + d
                v = h.mbx_pop(0)
                o = None
                if v is None:
                    o = w.tick(now, lambda a, b: a - b)
                elif (v >> 24) & 3 == ethbench.TAG_RECEIVED:
                    g = self.get(v)
                    if g is not None:
                        o = w.rx(g[0], g[1], now)
                    self.push_words([ethbench.CMD_RELEASE])
                if o is not None:
                    # to compare: only a page's frames are stopped, and each only the first time, so that the page can end
                    self.put(o, stops and (not single or (o.plan is not None and o.again == 0)))
        except KeyboardInterrupt:
            pass
        return w


def serve(seconds=120, single=False, stops=True, pages=1, rows=12, seed=1, ip="169.254.0.42", settle_ms=0, bundles="bundles", io=None, out=print):
    """Serves until `pages` pages have been acknowledged to the end, or `seconds`. Returns the server's counts, or None."""
    e = None
    try:
        random.seed(seed)
        if io is None:
            io = barepico.open_io(sys_hz=ethbench.SYS_HZ)
        one = single or not stops
        e = Server(io, bundles, out, "eth_trx" if one else "eth_trx_pair")
        e.single = one
        e.setup()
        e.prepare()
        if settle_ms:
            io.sleep_ms(settle_ms)
        out("ethweb: http://%s/  %s" % (ip, "one copy, no stops" if not stops else "one copy, stopped inside each frame of the page the first time"
                                        if single else "two copies, the driver stopped inside every frame"))
        w = e.serve(seconds, stops, pages, rows, bytes([int(x) for x in ip.split(".")]))
        tw = e.host.tripwires()
        if tw:
            raise Fail("tripwires 0x%x: %s" % (tw, "; ".join(P.tripwire_names(tw))))
        r = {"pages": w.finished, "frames": e.sent}
        r.update(w.n)
        r.update(e.n)
        out("end " + json.dumps(r))
        return r
    except Fail as x:
        out("ethweb: FAIL  %s" % x)
        return None
