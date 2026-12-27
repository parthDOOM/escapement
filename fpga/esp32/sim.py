"""sim.py: the bench without the bench: espside.py, as the Pico runs it, on the simulated board (the host's frames bit by bit, version 4's simulator
behind them), and an ESP32 whose jobs are the repository's bus models. run.py --sim uses it. The PIO, the DMA, the viper loop and the ESP32's own
drivers are not simulated: the first two wiring steps on the bench are their test."""
import builtins, json, sys, types
from pathlib import Path
H = Path(__file__).resolve().parent; R = H.parents[1]
sys.path[:0] = [str(H), str(R / "sw"), str(R / "sw/tests"), str(R / "sw/rp2350"), str(R / "sw/eschost"), str(R / "fpga/tangprimer25k")]
import barepico, bringup
from demoboard_mock import MockBoard, SimChip
from test_barepico import GpioMachine
from escmodels import CanBus, encode_frame
from escmodels.i2c_ctrl import I2cController
from escmodels.uart import UartRx
from espdata import byte_at, frame, rnd


class Chip(SimChip):
    """... with the commands for one context and a program word written during a run; and a record of the bus"""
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

    def _board(self, t, out, oe):
        self._pulls(); v = super()._board(t, out, oe)
        if self.rec is not None: self.rec.append(v | (self.ui & 1) << 8)
        return v


class Paused(I2cController):
    """... with escbench's pause before each transfer"""
    gap = 0

    def _start(self): yield from self._hold(self.gap); yield from super()._start()


class I2c:
    """escbench.ino's I2C job on the repository's controller model, which also judges the target's timing. It fills 32 bytes, not 256"""

    def __init__(self, khz, seed, gap, tick_ns):
        self.shadow = [0] * 256; self.seed, self.gap, self.quit, self.ready, self.ops, self.nbytes, self.bad, self.wrong = seed, gap, False, 0, 0, 0, 0, 0; self.seen = 0
        self.c = Paused(2, 3, [], mode="fast" if khz > 100 else "standard", tick_ns=tick_ns); self.c.script = self.script(); self.c.gap = gap * 1000 / tick_ns; self.step = self.c.step

    def op(self, op):
        while True:
            n = len(self.c.results); yield op; r = self.c.results[n]
            if all(r["acks"]) and len(r["acks"]) == (3 if op[0] == "read" else 2 + len(op[3])): break
            self.bad += 1
        if op[0] == "write": self.shadow[op[2]:op[2] + len(op[3])] = op[3]
        else:
            w = sum(a != b for a, b in zip(r["data"], self.shadow[op[2]:])); self.wrong += w
            if w: self.shadow[op[2]:op[2] + op[3]] = r["data"]

    def script(self):
        for a in range(0, 32, 8): yield from self.op(("write", 0x50, a, [byte_at(self.seed, a + k) for k in range(8)]))
        for a in range(0, 32, 16): yield from self.op(("read", 0x50, a, 16))
        self.ready = 1; k = 0
        while not self.quit:
            k += 1; r = rnd(self.seed ^ 0xA5A5A5A5, k); a = r & 255
            if r >> 31: n = min(1 + (r >> 8 & 7), 8 - (a & 7)); yield from self.op(("write", 0x50, a, [byte_at(~self.seed & 0xFFFFFFFF, 8 * k + j) for j in range(n)]))
            else: n = min(1 + (r >> 8 & 15), 256 - a); yield from self.op(("read", 0x50, a, n))
            self.ops = k; self.nbytes += n
        for a in range(0, 32, 16): yield from self.op(("read", 0x50, a, 16))

    busy = property(lambda s: not s.c.done)

    def end(self): self.quit = True

    def stat(self):
        return dict(job="i2c", ready=self.ready, ops=self.ops, bytes=self.nbytes, bad_ops=self.bad, nack=self.bad, timeout=0, other=len(self.c.violations), wrong=self.wrong, first=self.c.violations[:2])

    def more(self): return dict(job="i2c", memory="".join("%02x" % b for b in self.shadow), read_at_end=True, differ_at_end=0)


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


def boards(keep, say):
    chip = Chip(); board = MockBoard(chip, op_ns=300); T = board.time_mod; gm = GpioMachine(board); gm.Pin.PULL_DOWN = 2
    opened = barepico.open_io; barepico.open_io = lambda sys_hz=None: opened(machine=gm, time_mod=T, sys_hz=sys_hz)
    now = lambda: T.ticks_us(); real = sys.modules["time"]
    fake = types.SimpleNamespace(ticks_us=now, ticks_ms=lambda: now() // 1000, ticks_diff=lambda a, b: a - b, ticks_add=lambda a, b: a + b, sleep_us=T.sleep_us, sleep_ms=T.sleep_ms)
    builtins.ptr32 = lambda b: memoryview(b).cast("B").cast("i"); builtins.ptr8 = memoryview
    sys.modules.update(time=fake, machine=types.SimpleNamespace(Pin=gm.Pin), rp2=types.SimpleNamespace(), micropython=types.SimpleNamespace(viper=lambda f: f, asm_thumb=lambda f: f))
    import espside
    sys.modules["time"] = real; espside.gc = types.SimpleNamespace(collect=lambda: None, enable=lambda: None, disable=lambda: None, mem_free=lambda: 0)

    class Link(bringup.Link):
        def xfer(self, data): T.sleep_us(40); board.op_ns = max(300, int(7.5e9 / max(chip.f_chip, 1))); return super().xfer(data)     # (40 us of MicroPython around the loop)
        def two(self, a, us, b): self.xfer(a); T.sleep_us(us); self.xfer(b)
        def drain(self, room, ms):
            c = bytes((bringup.P.MBX_POP, 1, 0, 0, 0, 0, 0)); k = 0; ms_ = lambda: T.ticks_us() // 1000; t0 = last = ms_()
            while T.ticks_diff(ms_(), t0) < ms:
                r = self.xfer(c)
                if r[2] & 1: room[k:k + 4] = r[3:7]; k += 4; last = ms_()
                elif k and T.ticks_diff(ms_(), last) > 5: break
            return k // 4

    class Rec:
        def __init__(self): self.buf = bytearray(32768); self.n = 8192; self.res = espside.array("i", [0] * 4)

        def start(self): board.sync(); chip.rec = []

        def end(self, nth):
            need = int(8192 * chip.f_chip / espside.RATE) + 20
            while len(chip.rec) < need: T.sleep_us(20)
            p = memoryview(self.buf).cast("I"); r = chip.rec; chip.rec = None
            for i in range(8192):
                v = r[int(i * chip.f_chip / espside.RATE)]; p[i] = (v & 1) << 9 | (v >> 1 & 31) << 18 | (v >> 6 & 3) << 26 | (v >> 8 & 1) << 1
            self.res[0] = nth; return self.res
    espside.Link, espside.Rec = Link, Rec
    import shutil, os
    D = H / "build/sim" / str(os.getpid()) / "bundles"; D.mkdir(parents=True, exist_ok=True)
    for p in (H / "build/bundles").glob("*.json"): shutil.copyfile(p, D / p.name)
    slow_nec(D / "nec.json"); os.chdir(D.parent)

    class Pico:
        def __init__(self): self.rows = []; self.ns = {"s": espside.Side(out=self.put)}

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
            if c == "irtx": self.dev.send(int(a[1], 16), int(a[2]), int(a[4])); return self.emit(ok)
            if c == "cantx": self.dev.send(n[0], n[1], n[2], n[3], n[4]); return self.emit(ok)
            if self.dev is not None:
                if hasattr(self.dev, "end"):
                    self.dev.end()
                    for _ in range(400):
                        if not self.dev.busy: break
                        self.wait(0.0002)
                self.also.append(self.emit(self.dev.stat()))
                if hasattr(self.dev, "more"): self.also.append(self.emit(self.dev.more()))
                chip.devices.clear(); self.dev = None
            chip.uio_ext_low = 0
            chip.ext = 0b11111 if c in ("uopen", "iropen") else 0b11100           # (the ESP32 drives its own pin, and pulls the one it reads up)
            if c == "canopen" and n[2] != n[3]: chip.ext = 0b111100                                # (a transceiver holds RXD high while the bus rests)
            if c == "low": chip.uio_ext_low = 1 << {22: 2, 21: 3, 16: 0, 17: 1, 25: 4}[n[0]]
            if c == "lines": return self.emit({"lines": {str(p): [1, 1] if p in (21, 22, 25) else [0, 0] for p in (21, 22, 16, 17, 25, 26)}})
            if c == "i2c": self.dev = I2c(*n, 1e9 / hz)
            if c == "uopen": self.dev = Uart(n[0], self.next_hz)
            if c == "iropen": self.dev = Ir(2.5e6, self.emit)
            if c == "canopen": self.dev = Can(n[0], a[2], n[2], n[3], n[4], hz)
            if self.dev is not None: chip.devices.append(self.dev)
            return self.emit(ok)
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
