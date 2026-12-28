# Takeovers on the wire (docs/11 9.1), judged by the Pico alone, with the bring-up's wiring and nothing else.
#
# The Pico makes the chip's clock (GP0) from its own system clock, so its PIO can take one sample of uio[1] and uio[2]
# (GP18, GP19) in every tick of the chip, from the tick RUN goes high (GP12). `ticks` compares such recordings bit for bit:
# a run in which nothing happens is the reference; then the context that drives is stopped, crashed (an illegal word is
# written into its page) or swapped at a random moment, and every sample must be the same. Without an understudy the same
# stop must show. `uart` has the chip send bytes without a pause on uio[0] into the Pico's UART while the copies are
# stopped, restarted, watched and swapped for minutes: no byte may be missing, doubled or changed.
#
#     import pairbench; pairbench.ticks("pair_edges", 300); pairbench.ticks("pair_line", 300); pairbench.uart(300)
import gc, json, random, time, binascii
gc.collect()
ROOM = []                             # the recording's memory, taken before the other modules cut the heap into pieces
def room(size):
    while True:
        try:
            ROOM.append(bytearray(size)); return
        except MemoryError:
            size -= 8192
room(65536)                           # (the modules come precompiled from /pb, or they would not fit beside it)
import machine, rp2
import barepico, bringup

SYS, CLK = 100000000, 25000000
RUN_GP, PIN_GP, UART_GP = 12, 18, 9
SKIP = 12000                          # 192,000 ticks, 7.7 ms


def program(phase):
    @rp2.asm_pio(in_shiftdir=rp2.PIO.SHIFT_LEFT, autopush=True, push_thresh=32, fifo_join=rp2.PIO.JOIN_RX)
    def p():
        wait(1, gpio, 12)
        set(x, 0)[phase]
        wrap_target()
        in_(pins, 2)[3]
        wrap()
    return p


class Bench:
    def __init__(self, size=65536):
        gc.collect()
        self.io = io = barepico.open_io(sys_hz=SYS)
        self.b = bringup.Bringup(io, "bundles", out=lambda *a: None)
        io.select(); hz = io.set_clock(CLK); assert hz == CLK, hz
        io.reset(True); io.sleep_ms(2); io.reset(False); io.sleep_ms(2)
        self.b.connect(); self.h = self.b.host
        st = self.h.status(); assert st["version"] >= 12 and not st["running"], st
        gc.collect()
        if not ROOM: room(size)
        self.buf = memoryview(ROOM[0])[:size]
        # a pin nothing drives yet (before a program's first edge) floats and reads differently in every run: hold it low
        for g in (PIN_GP, PIN_GP + 1): machine.Pin(g, machine.Pin.IN, machine.Pin.PULL_DOWN)
        self.dma = rp2.DMA(); self.dma0 = rp2.DMA(); self.sink = bytearray(4); self.sm = rp2.StateMachine(0)
        self.prog = None; self.late = 0; self.name = None

    def load(self, name, under=True):
        gc.collect()
        if self.name != name:
            with open("bundles/" + name + ".json") as f:
                self.d = json.load(f)
            self.name = name; gc.collect()
            tape = self.tape = [0] * 256
            for a, w in self.d["tape"].items():
                tape[int(a)] = w
            self.words = self.d["words"] + [0] * (256 - len(self.d["words"]))
        d = self.d; tape = self.tape; words = self.words
        self.b.load(words + (words if under else []), d["cfg_pair"] if under else d["cfg"], tape)
        gc.collect()

    def phase(self, p):
        if self.prog: rp2.PIO(0).remove_program(self.prog)
        self.prog = program(p)
        self.sm.init(self.prog, freq=SYS, in_base=machine.Pin(PIN_GP))

    # one run: recorded from its first tick, or after `skip` words of 16 ticks (they go nowhere, and the channel that takes them
    # starts the other), `act` done `at` microseconds after START
    def run(self, act=None, at=0, skip=0):
        h = self.h; h.stop(); self.sm.active(0); self.sm.restart()
        while self.sm.rx_fifo(): self.sm.get()
        self.sm.init(self.prog, freq=SYS, in_base=machine.Pin(PIN_GP))
        n = len(self.buf) // 4
        self.dma.config(read=self.sm, write=self.buf, count=n, ctrl=self.dma.pack_ctrl(inc_read=False, inc_write=True, size=2, treq_sel=4), trigger=not skip)
        if skip:
            self.dma0.config(read=self.sm, write=self.sink, count=skip, trigger=True,
                             ctrl=self.dma0.pack_ctrl(inc_read=False, inc_write=False, size=2, treq_sel=4, chain_to=self.dma.channel))
        self.sm.active(1); h.start(); t0 = time.ticks_us(); t1 = t2 = left = None
        if act:
            time.sleep_us(at); t1 = time.ticks_diff(time.ticks_us(), t0); act(); left = self.dma.count; t2 = time.ticks_diff(time.ticks_us(), t0)
        end = time.ticks_add(t0, 500000)      # (the Pico's own housekeeping can hold the program up for 25 ms)
        while self.dma0.active() or self.dma.active():
            if time.ticks_diff(end, time.ticks_us()) < 0: raise OSError("the recording did not end: is RUN (GP12) wired?")
        m = memoryview(self.buf)
        return b"".join(binascii.crc32(m[i:i + 1024]).to_bytes(4, "little") for i in range(0, len(self.buf), 1024)), (t1, t2, left)

    # ... again until the host's action ended inside the recording, a twentieth from its start and a tenth from its end; `late`
    # counts the others. (`mend` puts right what the action broke, before the next)
    def inside(self, act, span, skip=0, mend=None):
        n = len(self.buf) // 4
        while True:
            got, when = self.run(act, random.randrange(50, span), skip)
            if n // 10 < when[2] < n - n // 20: return got, when
            self.late += 1
            if mend: mend()

    def state(self):
        return self.h.pair_state(0), self.h.read_dbg(0, 14) >> 31


def ticks(name, n, seed=1, size=65536, out=print):
    B = Bench(size); h = B.h; rnd = random; rnd.seed(seed); B.load(name)
    window = len(B.buf) * 4 // (CLK // 1000000)                       # microseconds in a recording
    good = None
    for p in range(4):                                                # where in the tick to sample: a phase that repeats itself
        gc.collect(); B.phase(p); r, r2 = B.run()[0], B.run(None, 0, SKIP)[0]; same = True      # (4 bytes of checksum a block of 4,096 ticks)
        for _ in range(5): same = B.run()[0] == r and B.run(None, 0, SKIP)[0] == r2 and same
        edges = len(set(r[j:j + 4] for j in range(0, len(r), 4)))
        out(json.dumps({"program": name, "phase": p, "repeats": same, "different_blocks": edges}))
        if same and 8 * edges > len(r): good = good if good is not None else p
    if good is None: raise OSError("no sampling phase repeats itself")
    B.phase(good); ref = B.run()[0]; st, ff = B.state(); ref2 = B.run(None, 0, SKIP)[0]
    out(json.dumps({"reference": True, "phase": good, "ticks": len(B.buf) * 4, "us": window, "state": st, "fault": ff}))
    word = B.d["loop"]
    def mend(): h.stop(); h.write_imem(word, [B.words[word]])
    # what the host does, how late it may begin (us), the words not recorded, the reference. A crash is a frame of 48 bits, 9 ms:
    # recorded from the start, most would end after the recording
    kinds = {"stop": (lambda: h.ctx_stop(1), 5300, 0, None, ref), "crash": (lambda: h.write_imem(word, [0]), 6500, SKIP, mend, ref2),
             "swap": (lambda: h.ctx_swap(0, 0), 5300, 0, None, ref)}
    total = {k: [0, 0] for k in kinds}; t = time.ticks_ms(); where = {k: [1 << 30, 0] for k in kinds}
    for i in range(n):
        for k, (act, span, skip, fix, want) in kinds.items():
            got, when = B.inside(act, span, skip, fix); st, ff = B.state()
            at = len(B.buf) // 4 - when[2]; where[k] = [min(where[k][0], at), max(where[k][1], at)]
            ok = got == want and st["driver"] == 1 and (ff == (1 if k == "crash" else 0)) and st["live"] == ([1] if k != "swap" else [0, 1])
            total[k][0] += 1; total[k][1] += ok
            if fix: fix()
            if not ok: out(json.dumps({"FAIL": k, "run": i, "us": when, "state": st, "fault": ff, "blocks": sorted({j // 4 for j in range(len(want)) if got[j] != want[j]})[:4]}))
        if i % 100 == 99: out(json.dumps({"done": i + 1, "of": n, "takeovers": total, "late": B.late, "s": time.ticks_diff(time.ticks_ms(), t) // 1000}))
    again = B.run()[0] == ref and B.run(None, 0, SKIP)[0] == ref2
    B.load(name, under=False); alone = B.run()[0]; shown = 0           # the control: the same stop with no understudy must show
    for _ in range(20): shown += B.inside(lambda: h.ctx_stop(1), 5300)[0] != alone
    h.stop(); tw = h.tripwires()
    ok = again and shown == 20 and tw == 0 and all(a == b for a, b in total.values())
    out(json.dumps({"program": name, "PASS": ok, "takeovers": total, "reference_again": again, "control_shown": shown, "control_of": 20, "tripwires": tw, "ticks_each": len(ref) * 1024, "late_and_repeated": B.late, "ended_at_words": where}))
    return ok


def uart(seconds, seed=1, out=print):
    B = Bench(4096); h = B.h; rnd = random; rnd.seed(seed); B.load("pair_uart")
    u = machine.UART(1, baudrate=115200, rx=machine.Pin(UART_GP), rxbuf=16384)
    want = lambda i: (i * 73 + 11) & 255
    back = {want(i): i for i in range(256)}                           # (73 is odd, so each value names one place in 256)
    h.start(); time.sleep_ms(5); u.read(u.any())     # (read() alone waits for a pause, and there is none)
    n = bad = 0; pos = None; did = {"stop": 0, "swap": 0, "restart": 0, "flag": 0}; t0 = time.ticks_ms(); left = None

    def take():
        nonlocal n, bad, pos
        for b in (u.read(u.any()) or b""):
            if pos is not None and b != want(pos + 1):
                bad += 1
                if bad <= 10: out(json.dumps({"FAIL": "byte", "n": n, "got": b, "want": want(pos + 1), "done": did}))
            pos = back[b]; n += 1
    said = 0
    while time.ticks_diff(time.ticks_ms(), t0) < 1000 * seconds:
        st = h.pair_state(0); d = st["driver"]; o = d ^ 1
        if len(st["live"]) == 2 and rnd.randrange(2):                 # hand over by a swap, or by stopping the one that drives
            h.pair_swap(0, 16); did["swap"] += 1; d, o = o, d
        elif len(st["live"]) == 2:
            h.pair_switch(0); did["stop"] += 1; d, o = o, d
        take(); st = h.pair_state(0)
        if o in st["live"]: h.ctx_stop(1 << o)
        h.ctx_start(1 << o); did["restart"] += 1                      # the other one starts again, at any tick, and joins in
        time.sleep_ms(1); h.pair_watch(0); time.sleep_ms(1); take()
        if h.pair_state(0)["differ"]: did["flag"] += 1
        s = time.ticks_diff(time.ticks_ms(), t0) // 10000
        if s > said: said = s; out(json.dumps({"s": 10 * s, "bytes": n, "bad": bad, "done": did}))
    take(); ff = h.read_dbg(0, 14) >> 31; h.stop(); tw = h.tripwires()
    ok = bad == 0 and n > 5000 * seconds and tw == 0 and not ff and did["flag"] == 0
    out(json.dumps({"program": "pair_uart", "PASS": ok, "bytes": n, "bad": bad, "seconds": seconds, "takeovers": did, "fault": ff, "tripwires": tw}))
    return ok
