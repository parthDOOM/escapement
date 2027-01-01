# The Pico's part of the ESP32 bench's steps repair, cuts and soak. A faulty program is found and replaced in the copy that does not drive,
# while the ESP32 reads and writes the memory that the other copy keeps (scripts/repair.py has the same in simulation). A host dies in the
# middle of that, and another one that knows only the image finishes it (scripts/interrupted.py). And for hours, stops, swaps and new pages.
#
#     import esprepair; s = esprepair.Repair(); s.open("eefix"); s.first(); s.loose(True); s.look(); s.trap(); s.fix(); s.swap()
import time
import random
import machine
import barepico
from espside import Side

HALTED = 2
IN_STEP = {"driver": 1, "live": [0, 1], "differ": False, "swapping": False}          # before copy 0 may have the pins


class Gone(Exception):
    """The host is no more"""


class Repair(Side):
    pwm = ()

    def loose(self, on):
        """uio[0] and uio[1], which the program does not use, move by themselves: two square waves with no common period. The Pico pulls the
        other lines without a device up, and these two when they are not to move: left open they follow the clock beside them, and that is
        enough for the fault"""
        for p in self.pwm: p.deinit()
        self.pwm = ()
        for g in barepico.UIO_GPIO[:2] + barepico.UIO_GPIO[4:]: machine.Pin(g, machine.Pin.IN, machine.Pin.PULL_UP)
        if on: self.pwm = tuple(machine.PWM(machine.Pin(g), freq=f, duty_u16=32768) for g, f in ((9, 1913), (18, 1409)))
        self.say(loose=on)

    def first(self):
        """Before the first transfer: the corrected copy, context 1, takes the pins"""
        d = self.h.pair_swap(0, 64); self.h.pair_watch(0); self.say(driver=d, state=self.h.pair_state(0))

    def look(self):
        self.say(state=self.h.pair_state(0))

    def trap(self, ms=4000):
        """The same faulty program with a trap at the suspect place, into the silent copy; then what the trap caught"""
        h = self.h; t0 = time.ticks_ms(); h.reload(0, self.d["runs"]["trap"], paged=True)
        while h.read_dbg(0, 7) >> 2 & 3 != HALTED:
            if time.ticks_diff(time.ticks_ms(), t0) > ms: self.say(caught=False); return
            time.sleep_ms(1)
        t = time.ticks_diff(time.ticks_ms(), t0); w = h.read_dbg(0, 7); before = h.read_dbg(0, 2) & 255; after = h.read_dbg(0, 1) & 255
        self.say(caught=True, ms=t, address=w >> 8 & 255, before=before, after=after, driver=h.pair_state(0)["driver"])

    def fix(self, settle=6, watch=40):
        """The corrected program into the silent copy, started until it is in step with the one that drives"""
        h = self.h; runs = self.d["runs"]["fix"]
        for n in range(1, 41):
            h.reload(0, runs, paged=True); runs = []
            time.sleep_ms(settle); h.pair_watch(0); time.sleep_ms(watch); st = h.pair_state(0)
            if len(st["live"]) == 2 and not st["differ"]: break
        self.say(starts=n, state=st)

    def swap(self, quiet=512):
        """The pins and the memory to the corrected copy, in a moment without a transfer. Not if the two are not in step, here or in the last look
        that pair_swap takes"""
        st = self.h.pair_state(0)
        try:
            if st != IN_STEP: raise self.h.NotInStep
            d = self.h.pair_swap(0, quiet, driver=1)
        except self.h.NotInStep: st = self.h.pair_state(0); self.say(driver=st["driver"], refused="the silent copy is not in step", state=st); return
        self.say(driver=d, state=self.h.pair_state(0))

    def over(self, d):
        """The pins from context d, which drives, to the other copy. False, and nothing asked of the chip, if the two are not in step"""
        try: return self.h.pair_swap(0, 512, driver=d) == d ^ 1
        except self.h.NotInStep: return False

    def into(self, k, runs, settle=4, watch=6):
        """`runs` into the page of copy k, which does not drive, and k started until it is in step. The starts, or 0"""
        h = self.h
        for n in range(1, 41):
            h.reload(k, [(k << 8 | a & 255, w) for a, w in runs], paged=True); runs = ()
            time.sleep_ms(settle); h.pair_watch(0); time.sleep_ms(watch); st = h.pair_state(0)
            if len(st["live"]) == 2 and not st["differ"]: return n
        return 0

    def cuts(self, every=1):
        """The faulty copy is replaced again and again, and each time the host dies one frame later, or one word later in a frame that writes
        the program (half a word more is sent). The next host knows the image alone: it takes back a waiting swap, reads who drives, writes the
        whole page of the other copy and swaps. Then the copy it wrote is stopped, and the other one has to take over"""
        h, r, real = self.h, self.d["runs"], self.h.xfer; sent = []; end = [None, None]

        def link(tx):
            if len(sent) == end[0]:
                if end[1] is not None: real(tx[:4 + 4 * end[1]])
                raise Gone
            sent.append((len(tx) - 2) // 4 if tx[0] == 0x10 else 0); return real(tx)

        def install():
            k = 1 - h.pair_state(0)["driver"]; h.reload(k, [(k << 8 | a & 255, w) for a, w in r["old"]], paged=True); time.sleep_ms(3)
            del sent[:]; h.xfer = link
            try:
                if not self.into(k, r["new"]): raise self.h.NotInStep
                h.pair_swap(0, 512, driver=1 - k)
            except Gone: return k
            finally: h.xfer = real
        install(); frames = list(sent); places = [(f, w) for f, n in enumerate(frames) for w in [None] + list(range(n))][::every]
        self.say(frames=len(frames), words=sum(frames), places=len(places)); done = drove = off = starts = most = 0; bad = None
        for end[:] in places:
            k = install(); end[0] = None
            if k is None: continue                                       # it was through sooner this time
            time.sleep_ms(2); assert h.status()["running"]; h.clear_err(); h.ctx_swap(0, 0, True); st = h.pair_state(0); o = 1 - st["driver"]
            drove += o != k; off += len(st["live"]) == 1; n = self.into(o, r["page"]); starts += n; most = max(most, n)
            ok = n and self.over(1 - o)
            if not ok: bad = done + 1; break
            h.ctx_stop(1 << o); time.sleep_ms(2); ok = ok and h.pair_state(0)["driver"] == 1 - o and self.into(o, ()); done += 1
            if not ok: bad = done; break
            if done % 20 == 0: self.say(cuts=done)
        self.say(cut=done, bad=bad, new_one_drove=drove, one_was_off=off, starts=starts, most_starts=most, state=h.pair_state(0))

    def soak(self, seconds, seed, kind=2):
        """For a time, one of four kinds: 3, nothing but the traffic; 0, the driving copy stopped at random moments and started again; 1, that, swaps, and the silent copy
        started again and swapped in; 2, as 1 with the copy's page written anew before each start. `ops` keeps the time and the kind of each
        operation, for the ESP32's errors to be matched with. It ends at once if the pair is not as it has to be"""
        h = self.h; page = self.d["runs"]["page"] if kind == 2 else (); self.ops = ops = bytearray(3 * 2000); random.seed(seed); t0 = time.ticks_ms()
        i = stops = swaps = updates = starts = most = 0; to = [0, 0]; bad = None
        if kind == 3: time.sleep_ms(int(seconds * 1000))
        while time.ticks_diff(time.ticks_ms(), t0) < seconds * 1000 and bad is None:
            d = h.pair_state(0)["driver"]; o = d ^ 1; what = random.randrange(4) if kind else 2; k = 1; at = time.ticks_diff(time.ticks_ms(), t0)
            if i < 2000: ops[3 * i] = what << 1 | d; ops[3 * i + 1] = at >> 8 & 255; ops[3 * i + 2] = at & 255; i += 1
            if what > 1:
                time.sleep_us(random.randrange(1200, 3600)); t = time.ticks_us(); h.ctx_stop(1 << d); ok = h.pair_state(0)["driver"] == o
                k = self.into(d, page) if kind else self.into(d, (), 3, 4); most = max(most, time.ticks_diff(time.ticks_us(), t)); stops += 1; starts += k
            else:
                if what: k = self.into(o, page); updates += 1; starts += k
                else: swaps += 1
                ok = k and self.over(d)
            to[o] += 1
            if not ok or not k or h.read_dbg(0, 14) >> 31: bad = what
        self.n = i; self.say(soaked=time.ticks_diff(time.ticks_ms(), t0), kind=kind, stops=stops, swaps=swaps, updates=updates, starts=starts, to=to, most_away_us=most, bad=bad, state=h.pair_state(0), tripwires=h.tripwires())

    def near(self, ms, around=400):
        """The operations of the last soak within `around` ms of `ms`: [time, what (0 a swap, 1 an update, 2 and 3 a stop), who drove]"""
        o = self.ops; self.say(near=[[at, o[3 * i] >> 1, o[3 * i] & 1] for i in range(self.n) for at in [o[3 * i + 1] << 8 | o[3 * i + 2]] if abs(at - ms) <= around])

    def pages(self):
        """After a stop: the words of the two pages that are not the program's"""
        h = self.h; h.stop(); want = self.d["runs"]["page"][0][1]; bad = []
        for p in (0, 1):
            h.imem_page(p)
            for a in range(0, 256, 32): bad += [[p, a + i, w, want[a + i]] for i, w in enumerate(h.read_imem(a, 32)) if w != want[a + i]]
        h.imem_page(0); self.say(pages_wrong=len(bad), first=bad[:4])
