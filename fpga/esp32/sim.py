"""sim.py: the bench without the bench: espside.py, as the Pico runs it, on the simulated board (the host's frames bit by bit, version 4's simulator
behind them), and an ESP32 whose jobs are the repository's bus models. run.py --sim uses it. The PIO, the DMA, the viper loop and the ESP32's own
drivers are not simulated: the first two wiring steps on the bench are their test."""
import builtins, json, sys, types
from pathlib import Path
H = Path(__file__).resolve().parent; R = H.parents[1]
sys.path[:0] = [str(H), str(R / "sw"), str(R / "sw/tests"), str(R / "sw/rp2350"), str(R / "sw/eschost"), str(R / "fpga/tangprimer25k")]
import barepico, bringup
import run as R0
from demoboard_mock import MockBoard, SimChip
from test_barepico import GpioMachine
from escmodels import CanBus, encode_frame
from escmodels.i2c import I2cTarget
from escmodels.i2c_ctrl import I2cController
from escmodels.uart import UartRx
from escmodels.spiflash import SpiFlashW25
from escmodels.ssd1306 import Ssd1306
from espdata import byte_at, frame, rnd, spi_frame


class Chip(SimChip):
    """... with the commands for one context and a program word written during a run; and a record of the bus"""
    script = usb = None                                              # a USB host on uio[1:0], from the chip's start
    rec = None; ext = 0b11100                                        # the wires' own pull-ups: SCL, SDA and the CAN line

    def _pulls(self): self.pads.pullup |= self.ext

    def uio(self): self._pulls(); return super().uio()

    def _byte(self, rx):
        idx = self.idx
        if idx == 0: self.live = self.running and rx in (0x22, 0x23, 0x25, 0x10)
        if not self.live: return super()._byte(rx)
        self.idx += 1
        if idx == 0: self.cmd, self.wcnt = rx, 0; return
        if self.cmd == 0x10:
            if idx == 1: self.mem_addr = rx; return
            self.word = (self.word << 8 | rx) & 0xFFFFFFFF; self.wcnt = self.wcnt + 1 & 3
            if self.wcnt == 0: self.m.imem_write(self.mem_addr, self.word, self.mem_page); self.mem_write(0, self.mem_addr, self.word); self.mem_addr = self.mem_addr + 1 & 255
        elif idx == 1:
            if self.cmd == 0x22: self.m.host_ctx_stop(rx & 15)
            elif self.cmd == 0x23: self.m.host_ctx_start(rx & 15)
            else: self.m.host_ctx_swap(rx >> 4 & 1, rx & 15, cancel=bool(rx & 32))

    def _start(self):
        if self.script: from escmodels.usb import UsbHost; self.usb = UsbHost()
        super()._start()
        if self.usb: self.m.record = False; self.usb.start(self.script)

    def _board(self, t, out, oe):
        self._pulls(); v = super()._board(t, out, oe)
        if self.usb: v = v & ~3 | self.usb(t, out, oe) & 3
        if self.rec is not None: self.rec.append(v | (self.ui & 1) << 8)
        return v


class Paused(I2cController):
    """... with escbench's pause before each transfer"""
    gap = 0

    def _start(self): yield from self._hold(self.gap); yield from super()._start()


class I2c:
    """escbench.ino's I2C job on the repository's controller model, which also judges the target's timing. It fills 32 bytes, not 256"""

    def __init__(self, khz, seed, gap, tick_ns, every=0):
        self.aborted = False
        self.every = every; self.reads = self.cur = 0; self.last = None; self.most = 0; self.tick_us = tick_ns / 1000
        self.shadow = [0] * 256; self.before = [None] * 256; self.old = 0; self.seed, self.gap, self.quit, self.ready, self.ops, self.nbytes, self.bad, self.wrong = seed, gap, False, 0, 0, 0, 0, 0; self.seen = 0
        self.c = Paused(2, 3, [], mode="fast" if khz > 100 else "standard", tick_ns=tick_ns); self.c.script = self.script(); self.c.gap = gap * 1000 / tick_ns; self.step = self.c.step

    def op(self, op):
        while True:
            n = len(self.c.results); yield op; r = self.c.results[n]
            if all(r["acks"]) and len(r["acks"]) == (3 if op[0] == "read" else 1 if op[0] == "cur" else 2 + len(op[3])): break
            self.bad += 1
            if self.quit: return
        if op[0] == "write": self.before[op[2]:op[2] + len(op[3])] = self.shadow[op[2]:op[2] + len(op[3])]; self.shadow[op[2]:op[2] + len(op[3])] = op[3]
        else:
            for a, b in enumerate(r["data"], self.at if op[0] == "cur" else op[2]):
                if b != self.shadow[a]: self.wrong += 1; self.old += b == self.before[a]; self.shadow[a] = b

    def script(self):
        for a in range(0, 32, 8): yield from self.op(("write", 0x50, a, [byte_at(self.seed, a + k) for k in range(8)]))
        for a in range(0, 32, 16): yield from self.op(("read", 0x50, a, 16))
        self.ready = 1; k = 0
        while not self.quit:
            k += 1; r = rnd(self.seed ^ 0xA5A5A5A5, k); a = r & 255
            if r >> 31: n = min(1 + (r >> 8 & 7), 8 - (a & 7)); yield from self.op(("write", 0x50, a, [byte_at(~self.seed & 0xFFFFFFFF, 8 * k + j) for j in range(n)]))
            else:
                n = min(1 + (r >> 8 & 15), 256 - a); yield from self.op(("read", 0x50, a, n)); self.reads += 1
                if self.every and self.reads % self.every == 0: self.at = a + n & 255; self.cur += 1; yield from self.op(("cur", 0x50, 1))
            if self.last is not None: self.most = max(self.most, self.c.t - self.last)
            self.last = self.c.t
            self.ops = k; self.nbytes += n
        for a in range(0, 32, 16): yield from self.op(("read", 0x50, a, 16))

    busy = property(lambda s: not (s.c.done or s.aborted))

    def end(self): self.quit = True

    def cancel_blocked(self):
        """A broken target can hold SDA after STOP, so the next START waits forever.
        Keep the violation and mark the final read incomplete when detaching the model.
        A timeout with no observed bus violation still fails the shutdown check."""
        if self.quit and self.busy and self.c.violations:
            self.aborted = True

    def stat(self):
        most, self.most = round(self.most * self.tick_us), 0
        return dict(job="i2c", ready=self.ready, ops=self.ops, bytes=self.nbytes, bad_ops=self.bad, nack=self.bad, timeout=0, other=len(self.c.violations), wrong=self.wrong, old=self.old, cur=self.cur, running=self.busy, aborted=self.aborted, most_us=most, first=self.c.violations[:2])

    def more(self): return dict(job="i2c", memory="".join("%02x" % b for b in self.shadow), read_at_end=self.c.done, differ_at_end=0 if self.c.done else -1)


class Uart:
    busy = False

    def __init__(self, baud, hz): self.rx = UartRx(0, hz / baud, table=None); self.bit = hz / baud; self.baud = baud; self.echo = False; self.k = 0; self.n = 0; self.out = []; self.good = self.bad = self.sent = 0; self.seed = None; self.free = 0.0

    def step(self, t, bus):
        self.rx.step(t, bus)
        while self.k < len(self.rx.bytes):
            b = self.rx.bytes[self.k]; self.k += 1
            if self.echo: self.send(t, b)
            elif self.seed is not None: ok = self.k <= self.n and b == byte_at(self.seed, self.k - 1); self.good += ok; self.bad += not ok
        if self.seed is not None and not self.sent:
            for i in range(self.n): self.send(t + 100, byte_at(self.seed, i))
            self.sent = self.n; self.until = self.free + 40 * self.bit
        self.now = t
        while self.out and t >= self.out[0][0] + 10 * self.bit: self.out.pop(0)
        if not self.out or t < self.out[0][0]: return 0, 0
        t0, b = self.out[0]; k = int((t - t0) / self.bit); return (0 if (0x200 | b << 1) >> k & 1 else 2), 0

    def send(self, t, b): self.free = max(self.free, t + 1); self.out.append((self.free, b)); self.free += 10 * self.bit

    def run(self, seed, n): self.rx.bytes.clear(); self.k = 0; self.seed, self.n = seed, n

    def stat(self): return dict(job="uart", baud=self.baud, sent=self.sent, got=len(self.rx.bytes), good=self.good, wrong=self.bad, framing=len(self.rx.framing_errors), overflow=0, done=int(bool(self.sent) and self.now > self.until))


class Ir:
    busy = False

    def __init__(self, hz, ev): self.us = hz / 1e6; self.was = 0; self.edges = []; self.ev = ev; self.low = []; self.frames = 0; self.t = 0

    def step(self, t, bus):
        self.t = t; v = bus & 1
        if v != self.was: self.was = v; self.edges.append(t)
        while self.low and t >= self.low[0][1]: self.low.pop(0)
        return (2 if self.low and t >= self.low[0][0] else 0), 0

    def send(self, word, percent, start_ms):
        t = self.t + start_ms * 1000 * self.us; u = percent / 100 * self.us
        for low, high in [(9000, 4500)] + [(562, 1688 if word >> k & 1 else 562) for k in range(32)] + [(562, 0)]: self.low.append((t, t + low * u)); t += (low + high) * u

    def stat(self):
        up, down = self.edges[0::2], self.edges[1::2]; bursts = []
        for a, b in zip(up, down):
            if bursts and a - bursts[-1][-1][0] < 40 * self.us: bursts[-1].append((a, b))
            else: bursts.append([(a, b)])
        self.edges = []
        while len(bursts) >= 34:
            f, bursts = bursts[:34], bursts[34:]; sp = [(y[0][0] - x[-1][1]) / self.us for x, y in zip(f, f[1:])]
            if 4350 < sp[0] < 4650 and all(500 < s < 625 or 1600 < s < 1770 for s in sp[1:]):
                w = sum((s > 1000) << k for k, s in enumerate(sp[1:])); ns = lambda x: round(1000 * x / self.us); on = [b - a for q in f for a, b in q]; per = [y[0] - x[0] for q in f for x, y in zip(q, q[1:])]
                self.frames += 1; self.ev(dict(ev="nec", word="%08x" % w, lead=len(f[0]), pulses=len(f[-1]), on_ns=[ns(min(on)), ns(max(on))], period_ns=[ns(min(per)), ns(max(per))]))
        return dict(job="ir", frames=self.frames, repeats=0, bad_shape=0, lost_edges=0, lost_bursts=0)


class Can:
    """The ESP32's bit timing: 20 quanta, sample point 80%, jump width 3. On one wire the model must not read back its own pull as the chip's;
    with transceivers RXD follows the bus, the chip's own bits too, and the bus follows TXD, 150 ns there and back"""
    busy = False

    def __init__(self, kbps, mode, tx, rx, seed, hz):
        self.b = CanBus(4, 4 if tx == rx else 5, hz / 1000 / kbps, ack=mode == "ack", timing=(7, 8, 4, 3), rate_tol=1.0); self.wire = tx == rx; self.seed = seed; self.bit = hz / 1000 / kbps; self.hz = hz; self.play = []; self.sent = 0; self.t = 0; self.late = [] if self.wire else [0] * round(150e-9 * hz)

    def step(self, t, bus):
        self.t = t; r = self.b.step(t, bus)[0]
        if self.wire: r = 1 << self.b.rx if self.b._ack_from <= t < self.b._ack_to else 0
        while self.play and t >= self.play[0][0] + len(self.play[0][1]) * self.bit: self.play.pop(0); self.sent += 1
        if self.play and t >= self.play[0][0] and not self.play[0][1][int((t - self.play[0][0]) / self.bit)]: r |= 1 << self.b.rx
        if self.late: self.late.append(r); r = self.late.pop(0)
        return r, 0

    def send(self, seed, n, gap_us, mixed, start_ms):
        t = self.t + (start_ms + 0.1) * self.hz / 1000
        for i in range(n):
            f = frame(seed, i, mixed); lv = encode_frame(f[0], (f[3].to_bytes(4, "big") + f[4].to_bytes(4, "big"))[:f[2]], ack=False, ext=bool(f[1])); self.play.append((t, lv)); t += len(lv) * self.bit + gap_us * self.hz / 1e6

    def stat(self):
        nxt = good = missed = twice = wrong = 0
        for g in self.b.frames:
            if not g["crc_ok"]: continue
            f = lambda i: (lambda x: (x[0], (x[3].to_bytes(4, "big") + x[4].to_bytes(4, "big"))[:x[2]]))(frame(self.seed, i)); me = (g["id"], bytes(g["data"]))
            k = next((k for k in range(17) if me == f(nxt + k)), None)
            if k is not None: good += 1; missed += k; nxt += k + 1
            elif nxt and me == f(nxt - 1): twice += 1
            else: wrong += 1
        bad = len(self.b.violations) + sum(not g["crc_ok"] for g in self.b.frames)
        return dict(job="can", got=len(self.b.frames), good=good, missed=missed, twice=twice, wrong=wrong, sent=self.sent, bus_errors=bad, rec=0 if not bad else 1, first=self.b.violations[:2])


class Steady:
    """A part that outlives the chip's runs: its time goes on where the last run's stopped"""

    def __init__(self, part): self.part, self.base, self.was = part, 0, 0

    def step(self, t, bus):
        if t < self.was: self.base += self.was + 1000000             # (no program or erase is under way any more)
        self.was = t; return self.part.step(self.base + t, bus)


class Memory(I2cTarget):
    """An AT24C256: two address bytes, pages of 64 that a write wraps in, and no answer while it writes (data sheet 0670: t_WR 5 ms, shorter here)"""

    def __init__(self, scl, sda, busy): super().__init__(scl, sda, 0x50); self.mem = bytearray(b"\xff" * 32768); self.at = 0; self.page = {}; self.k = 0; self.busy = busy; self.until = -1

    def step(self, t, bus): self.addr7 = 0x50 if t >= self.until else -1; return super().step(t, bus)

    def _on_start(self, t): self.page = {}; self.k = 0; super()._on_start(t)

    def _on_stop(self, t):
        for a, b in self.page.items(): self.mem[a] = b
        if self.page: self.until = t + self.busy
        self.page = {}; super()._on_stop(t)

    def _on_scl_fall(self, t):
        if self._state == "data_r" and self._ack_phase: self.regs = {self._ptr: self.mem[self.at]}; self.at = self.at + 1 & 32767
        got = self._shift if self._state == "data_w" and not self._ack_phase and self._bits == 8 else None; super()._on_scl_fall(t)
        if got is None: return
        self.k += 1
        if self.k <= 2: self.at = (self.at << 8 | got) & 32767
        else: self.page[self.at] = got; self.at = self.at & ~63 | self.at + 1 & 63


class Oled:
    """escbench.ino's writes to the display, by the repository's controller model"""

    def __init__(self, khz, seed, tick_ns): self.mode = "fast" if khz > 100 else "standard"; self.seed, self.ns, self.c, self.t, self.quit = seed, tick_ns, None, 0, False

    busy = property(lambda s: s.c is not None and not s.c.done)

    def ops(self, n):
        k = 0
        while (not n or k < n) and not self.quit: m = 1 + (rnd(self.seed, k) & 15); yield ("write", 0x3C, 0x40, [byte_at(self.seed ^ 0x5A5A5A5A, 16 * k + j) for j in range(m)]); k += 1

    def go(self, n): self.c = Paused(2, 3, [], mode=self.mode, tick_ns=self.ns, start_at=self.t + 100); self.c.gap = 60000 / self.ns; self.c.script = self.ops(n)

    def step(self, t, bus): self.t = t; return self.c.step(t, bus) if self.c else (0, 0)

    def end(self): self.quit = True

    def stat(self): r = self.c.results if self.c else []; return dict(job="oled", ops=len(r), clocks=sum(9 * len(x["acks"]) for x in r), bad=sum(not all(x["acks"]) for x in r), done=int(not self.busy))


class Spi:
    """escbench.ino's SPI controller, mode 0, a clock phase of two ticks. It only pulls low, as every model here, so the simulated wires have pull-ups"""

    def __init__(self, hz): self.t = 0; self.gen = None; self.low = 0; self.bus = 0xFF; self.us = hz / 1e6; self.r = dict(job="spi", hz=0, frames=0, hidden=0, id="000000", id_bad=0, polls=0, err=0, done=0); self.low = 1 << 4

    busy = property(lambda s: s.gen is not None)

    def step(self, t, bus):
        self.bus = bus
        if self.gen:
            try: self.low = next(self.gen)
            except StopIteration: self.gen = None; self.low = 1 << 4
        return self.low, 0

    def wait(self, us, low):
        for _ in range(int(us * self.us)): yield low

    def xfer(self, d, hide=False):
        cs = 0 if hide else 1 << 7; rx = bytearray(); yield from self.wait(2, 1 << 4 | cs)
        for b in d:
            v = 0
            for k in range(7, -1, -1):
                mo = 0 if b >> k & 1 else 1 << 5; yield 1 << 4 | cs | mo; yield 1 << 4 | cs | mo; yield cs | mo; yield cs | mo; v = v << 1 | self.bus >> 6 & 1
            rx.append(v)
        yield from self.wait(1, 1 << 4 | cs); self.rx = bytes(rx)

    def gap(self, us): yield from self.wait(us, 1 << 4)

    def read(self, seed, n, gap, flip):
        yield from self.gap(200)
        for i in range(n):
            d, hide = spi_frame(seed, i); d = bytearray(d); d[-1] ^= i == flip; yield from self.xfer(d, hide); self.r["hidden"] += hide; self.r["frames"] += 1
            if d[0] == 0x9F and not hide:
                if self.r["id"] == "000000": self.r["id"] = self.rx[1:4].hex()
                self.r["id_bad"] += self.rx[1:4].hex() != self.r["id"]
            yield from self.gap(gap)
        self.r["done"] = 1

    def ready(self, gap):
        while True:
            yield from self.xfer(b"\x05\0"); self.r["polls"] += 1; yield from self.gap(gap)
            if not self.rx[1] & 1: return

    def prog(self, seed, addr, gap):
        we = lambda: self.xfer(b"\x06"); a = lambda c, x: bytes([c]) + x.to_bytes(3, "big")
        yield from we(); yield from self.gap(gap); yield from self.xfer(a(0x20, addr)); yield from self.gap(gap); yield from self.ready(gap)
        for k in range(0, R0.N["size"], 64): yield from we(); yield from self.gap(gap); yield from self.xfer(a(2, addr + k) + bytes(byte_at(seed, k + j) for j in range(64))); self.r["frames"] += 1; yield from self.gap(gap); yield from self.ready(gap)
        self.r["done"] = 1

    def start(self, gen, hz): self.r.update(frames=0, hidden=0, id="000000", id_bad=0, polls=0, err=0, done=0); self.us = hz / 1e6; self.gen = gen

    def end(self): self.gen = None

    def stat(self): return self.r


def boards(keep, say):
    what = R0.side(sys.argv[1:])[0]; new = what == "espmore"; chip = Chip(); board = MockBoard(chip, op_ns=300); T = board.time_mod; gm = GpioMachine(board); gm.Pin.PULL_DOWN = 2
    opened = barepico.open_io; barepico.open_io = lambda sys_hz=None: opened(machine=gm, time_mod=T, sys_hz=sys_hz)
    now = lambda: T.ticks_us(); real = sys.modules["time"]
    fake = types.SimpleNamespace(ticks_us=now, ticks_ms=lambda: now() // 1000, ticks_diff=lambda a, b: a - b, ticks_add=lambda a, b: a + b, sleep_us=T.sleep_us, sleep_ms=T.sleep_ms)
    builtins.ptr32 = lambda b: memoryview(b).cast("B").cast("i"); builtins.ptr8 = memoryview
    sys.modules.update(time=fake, machine=types.SimpleNamespace(Pin=gm.Pin), rp2=types.SimpleNamespace(), micropython=types.SimpleNamespace(viper=lambda f: f, asm_thumb=lambda f: f))
    import espside
    sys.modules["time"] = real; espside.gc = types.SimpleNamespace(collect=lambda: None, enable=lambda: None, disable=lambda: None, mem_free=lambda: 0)

    class Link(bringup.Link):
        def xfer(self, data): T.sleep_us(40); board.op_ns = max(300, int(7.5e9 / max(chip.f_chip, 1))); return super().xfer(data)     # (40 us of MicroPython around the loop)
        def raw(self, data, n): self.rx = self.xfer(data[:n])
        def two(self, a, us, b): self.xfer(a); T.sleep_us(us); self.xfer(b)
        def drain(self, room, ms):
            c = bytes((bringup.P.MBX_POP, 1, 0, 0, 0, 0, 0)); k = 0; ms_ = lambda: T.ticks_us() // 1000; t0 = last = ms_()
            while T.ticks_diff(ms_(), t0) < ms:
                r = self.xfer(c)
                if r[2] & 1: room[k:k + 4] = r[3:7]; k += 4; last = ms_()
                elif k and T.ticks_diff(ms_(), last) > 5: break
            return k // 4

    class Rec:
        rate = espside.RATE

        def __init__(self): self.buf = bytearray(32768); self.n = 8192; self.res = espside.array("i", [0] * 4)

        def start(self): board.sync(); chip.rec = []

        def end(self, nth):
            need = int(8192 * chip.f_chip / self.rate) + 20
            while len(chip.rec) < need: T.sleep_us(20)
            p = memoryview(self.buf).cast("I"); r = chip.rec; chip.rec = None
            for i in range(8192):
                v = r[int(i * chip.f_chip / self.rate)]; p[i] = (v & 1) << 9 | (v >> 1 & 31) << 18 | (v >> 6 & 3) << 26 | (v >> 8 & 1) << 1
            self.res[0] = nth; return self.res
    espside.Link, espside.Rec = Link, Rec
    import shutil, os, subprocess
    if not (H / "build/bundles/SHA256").exists() and subprocess.run([sys.executable, str(H / "bundles.py")]).returncode: raise SystemExit("the chip programs were not built")
    D = H / "build/sim" / str(os.getpid()) / "bundles"; D.mkdir(parents=True, exist_ok=True)
    for p in (H / "build/bundles").glob("*.json"): shutil.copyfile(p, D / p.name)
    slow_nec(D / "nec.json"); os.chdir(D.parent); fixed = []; got = []
    if new:
        import zlib, espmore
        from test_usb_hid import ADDR, enumerate_device, keep_alive, typed
        from escmodels.usb import in_txn
        flash = SpiFlashW25(4, 5, 6, 7, 40.0, t_pp_ms=0.05, t_se_ms=0.2); memory = Memory(2, 3, 12500); fixed += [Steady(flash), Ssd1306(2, 3), Steady(memory)]; chip.devices += fixed; chip.ext = 0b11001100; espmore.More.quick = True

        class Fb:                                                    # (each character has a picture of its own, not a font)
            def __init__(self, b, w, h, k): self.b = b

            def text(self, ch, x, y):
                for j in range(8): self.b[y // 8 * 128 + x + j] = zlib.crc32(b"%s%d" % (ch.encode(), j)) & 255
        sys.modules["framebuf"] = types.SimpleNamespace(FrameBuffer=Fb, MONO_VLSB=0)

        def computer(h):
            yield from enumerate_device(h, {})
            while True:
                for _ in range(4): yield from keep_alive(h); yield ("idle", 6000)
                r = yield from in_txn(h, ADDR, 1)
                if r is not None and r.packet.name != "NAK": got.append(bytes(r.packet.body[:-2]))
        espmore.time = fake; espmore.machine = types.SimpleNamespace(Pin=gm.Pin); espmore.gc = espside.gc; Hook = espmore.More.usb_open

        def usb_open(self, name, attach=9): chip.script = computer; Hook(self, name, attach)
        espmore.More.usb_open = usb_open

    fixer = None
    if what == "esprepair":
        import esprepair
        from escmodels.board import Device
        esprepair.time = fake

        class Moving(Device):
            """The two square waves the Pico puts on uio[0] and uio[1]; quicker here, as the runs are short"""
            on = False

            def step(self, t, bus):
                if not self.on: return 0, 0
                v = (t // 97 & 1) | (t // 131 & 1) << 1; return ~v & 3, v
        moving = Moving(); fixed.append(moving); chip.devices.append(moving)

        class fixer(esprepair.Repair):
            def loose(self, on): board.sync(); moving.on = on; chip.ext = 0b11111; self.say(loose=on)      # (up when not pulled low)

    class Pico:
        def __init__(self): self.rows = []; self.ns = {"s": (espmore.More if new else fixer if fixer else espside.Side)(out=self.put)}

        def put(self, l): self.rows.append(keep("pico", l) or {})

        def run(self, code): say(">> " + code[:200]); self.rows = []; exec(code, self.ns); board.sync(); return self.rows

        def one(self, code, key): return next(r for r in reversed(self.run(code)) if key in r)

    class Esp:
        dev = None; also = ()

        def emit(self, r): return keep("esp32", json.dumps(r))

        def wait(self, s): T.sleep_us(int(s * 1e6)); board.sync()

        def cmd(self, line, want="ok"):
            say("> " + line); board.sync(); a = line.split(); c, n = a[0], [int(x, 0) if x.isdigit() else x for x in a[1:]]; self.also = []; hz = pico.hz() ; ok = {"ok": True, "cmd": c}
            if c == "stat": return self.emit(self.dev.stat())
            if c == "urun": self.dev.run(*n[:2]); return self.emit(ok)
            if c == "uecho": self.dev.echo = True; return self.emit(ok)
            if c == "oledgo": self.dev.go(n[0]); return self.emit(ok)
            if c == "spirun": self.dev.start(self.dev.read(n[0], n[1], n[2], int(a[4])), hz); return self.emit(ok)
            if c == "spiprog" and not chip.running: flash.mem.update({(n[1] + k) % (1 << 20): byte_at(n[0], k) for k in range(R0.N["size"])}); self.dev.r["done"] = 1; return self.emit(ok)
            if c == "spiprog": self.dev.start(self.dev.prog(*n[:3]), hz); return self.emit(ok)
            if c == "spicheck": bad = [k for k in range(n[2] if len(n) > 2 else 4096) if flash.read(n[1] + k) != byte_at(n[0], k)]; return self.emit(dict(check="flash", id="ef4014", addr=n[1], bytes=n[2] if len(n) > 2 else 4096, wrong=len(bad), wrong_pages=len({k >> 8 for k in bad}), err=0))
            if c == "eefind": return self.emit(dict(found=[60, 80], err="ESP_OK"))
            if c == "eeprog": memory.mem[n[1]:n[1] + n[2]] = bytes(byte_at(n[0], n[1] + k) for k in range(n[2])); return self.emit(dict(prog="eeprom", addr=n[1], bytes=n[2], err=0, longest_write_us=0))
            if c == "eecheck": bad = [k for k in range(n[2]) if memory.mem[n[1] + k] != byte_at(n[0], n[1] + k)]; return self.emit(dict(check="eeprom", addr=n[1], bytes=n[2], wrong=len(bad), wrong_pages=len({k >> 6 for k in bad}), err=0))
            if c == "irtx": self.dev.send(int(a[1], 16), int(a[2]), int(a[4])); return self.emit(ok)
            if c == "cantx": self.dev.send(n[0], n[1], n[2], n[3], n[4]); return self.emit(ok)
            if self.dev is not None:
                if hasattr(self.dev, "end"):
                    self.dev.end()
                    for _ in range(400):
                        if not self.dev.busy: break
                        self.wait(0.0002)
                    if isinstance(self.dev, I2c): self.dev.cancel_blocked()
                self.also.append(self.emit(self.dev.stat()))
                if hasattr(self.dev, "more"): self.also.append(self.emit(self.dev.more()))
                chip.devices[:] = fixed; self.dev = None
            chip.uio_ext_low = 0
            chip.ext = 0b11111 if c in ("uopen", "iropen") else 0b11100           # (the ESP32 drives its own pin, and pulls the one it reads up)
            if new: chip.ext = 0b11111100 if c == "spiopen" else 0b11001100
            if c == "canopen" and n[2] != n[3]: chip.ext = 0b111100                                # (a transceiver holds RXD high while the bus rests)
            if c == "low": chip.uio_ext_low = 1 << {22: 2, 21: 3, 16: 0, 17: 1, 25: 4, 18: 4, 23: 5, 19: 6, 5: 7}[n[0]]
            if c == "lines": return self.emit({"lines": {str(p): [1, 1] if p in (21, 22, 25) else [0, 0] for p in (21, 22, 16, 17, 25, 26)}})
            if c == "oled": self.dev = Oled(n[0], n[1], 1e9 / 25e6)
            if c == "spiopen": self.dev = Spi(hz)
            if c == "i2c": self.dev = I2c(*n[:3], 1e9 / hz, *n[3:])
            if c == "uopen": self.dev = Uart(n[0], self.next_hz)
            if c == "iropen": self.dev = Ir(2.5e6, self.emit)
            if c == "canopen": self.dev = Can(n[0], a[2], n[2], n[3], n[4], hz)
            if self.dev is not None: chip.devices.append(self.dev)
            return self.emit(ok)
        def typed(self, line):
            end = now() + 60000
            while typed(got) != line and now() < end: self.wait(0.0005)
            return typed(got).strip()

        def errors(self): return chip.usb.errors
    pico, esp = Pico(), Esp(); pico.hz = lambda: chip.f_chip or 25e6; esp.next_hz = 25e6
    run = pico.run
    def go(code):                                                   # (the ESP32's UART opens before the chip's clock is set: its bit time follows the program's clock)
        if ".open('" in code and isinstance(esp.dev, Uart):
            hz = json.loads((D / (code.split("'")[1] + ".json")).read_text())["clk"]; esp.dev.__init__(esp.dev.baud, hz)
        return run(code)
    pico.run = go
    return pico, esp


def slow_nec(path):
    """The infrared program for a clock of 2.5 MHz, ten times fewer ticks to simulate"""
    from bundles import cfg
    from escasm import assemble
    d = json.loads(path.read_text()); im = assemble(".equ nec_tx.CLK_KHZ, 2500\n.equ nec_rx.CLK_KHZ, 2500\n" + '.include "nec_tx.asm"\n.include "nec_rx.asm"\n', base_dir=R / "firmware", name="nec")
    d.update(clk=2500000, words=im.words[:max(i for i, w in enumerate(im.words) if w) + 1], tape={str(a): im.tape[a] for a in im.tape_used}, cfg=cfg(im)); path.write_text(json.dumps(d))
