# The USB keyboard types into a computer while the two copies of its program are stopped, restarted and swapped, again and
# again (docs/11 9.1). Wiring and windows as usbbench.py; the same line must arrive, and the computer must not see the
# keyboard leave.
#
#     import usbpair; usbpair.run("escapement typed this\n")
import random, time
import usbbench
from bringup import Fail

usbbench.BUNDLE = "usb_hid_pair"


class Pair(usbbench.UsbBench):
    done = None

    def join(self, k):
        # Context k starts again at any moment, in the middle of a packet too, and is watched: a clear flag over several
        # polls says that it does what the other one does. If it is set, k starts once more.
        h, io = self.host, self.io
        for n in range(1, 12):
            if k in h.pair_state(0)["live"]: h.ctx_stop(1 << k)
            h.ctx_start(1 << k); io.sleep_ms(4); h.pair_watch(0); io.sleep_ms(self.watch_ms)
            st = h.pair_state(0)
            if k in st["live"] and not st["differ"]: self.done["starts"] += n; return
            h.irq_clear(2)
        raise Fail("context %d did not get into step: %r" % (k, st))

    def handover(self):
        h = self.host; st = h.pair_state(0); d = st["driver"]
        if len(st["live"]) != 2: raise Fail("a context is gone: %r" % st)
        if random.randrange(2):
            h.pair_swap(0, 128); self.done["swap"] += 1; h.ctx_stop(1 << d)
        else:
            h.pair_switch(0); self.done["stop"] += 1
        self.join(d)

    def type(self, text, timeout_ms=1000, hold_ms=200):
        import escapement_demo
        n = 0
        for r in escapement_demo.key_reports(text):
            for _ in range(self.per_key): self.handover()
            n += usbbench.push_reports(self.io, self.host, [r], timeout_ms)
        self.io.sleep_ms(hold_ms); st = self.host.status()
        if st["ctx_state"] & 15 != 5: raise Fail("a context ended: %r" % st)
        self.say("usbpair: %r in %d key reports" % (self.done, n))
        return n


def run(text, per_key=2, watch_ms=40, seed=1, **kw):
    random.seed(seed); Pair.done = {"stop": 0, "swap": 0, "starts": 0}; Pair.per_key, Pair.watch_ms = per_key, watch_ms
    was, usbbench.UsbBench = usbbench.UsbBench, Pair
    try: return usbbench.run(text, **kw)
    finally: usbbench.UsbBench = was
