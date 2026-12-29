#!/usr/bin/env python3
"""chipbench.py without the boards: its own code, its PIO programs cycle by cycle (escmodels/pio.py), and simulated chips.

    python chiprehearse.py [--dir DIR] [--steps N] [--lists N] [--rise TICKS] [--phase 1] [--hz N] [--jobs N] [NAME ...]

plays every list to the complete Escapement's RTL (Verilator, test/chips/chip.cpp) and to originals.v (Icarus Verilog)
at the times the Pico would, and says whether chipbench.lists() passes on each. DIR has chip_bundles.py's files; without
it they are made first. test_chipbench.py does the same with short lists on the simulator.
"""
import argparse
import json
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [str(HERE), str(REPO / "sw"), str(REPO / "sw" / "tests"), str(REPO / "test" / "chips")]
from escmodels import pio  # noqa: E402


# ---- what MicroPython has and Python has not

class ptr:
    """viper's ptr8 and ptr32 on a bytearray."""
    def __init__(self, b, size):
        self.b, self.size = memoryview(b), size

    def __getitem__(self, i):
        return int.from_bytes(self.b[i * self.size:(i + 1) * self.size], "little")

    def __setitem__(self, i, v):
        self.b[i * self.size:(i + 1) * self.size] = v.to_bytes(self.size, "little")


def modules():
    """chipbench under CPython: stand-ins for rp2, micropython, machine and the Pico's clock, for that module alone."""
    from types import SimpleNamespace as Has
    ours = {"rp2": Has(PIO=pio.PIO, asm_pio=pio.asm_pio), "micropython": Has(viper=lambda f: f),
            "machine": Has(Pin=type("Pin", (), {"IN": 0, "OUT": 1, "PULL_UP": 1, "__init__": lambda self, *a, **k: None, "value": lambda self, v=None: 0}))}
    before = {n: sys.modules.get(n) for n in ours}
    sys.modules.update(ours)
    try:
        import chipbench
    finally:
        for n, m in before.items():
            if m is None:
                del sys.modules[n]
            else:
                sys.modules[n] = m
    chipbench.time = Has(ticks_ms=lambda: int(time.monotonic() * 1000), ticks_diff=lambda a, b: a - b, ticks_add=lambda a, b: a + b,
                         sleep_ms=lambda n: None, sleep_us=lambda n: None)
    chipbench.ptr8, chipbench.ptr32 = (lambda b: ptr(b, 1)), (lambda b: ptr(b, 4))
    return chipbench


CB = modules()
LATER = 400                                      # ticks from RUN to the first word, for a chip that waits for its pins


def timeline(kind, period, first, words, phase=0):
    """[(tick from RUN, 0 levels | 1 directions | 2 look, mask, value)], by GPIO number."""
    p = CB.program(kind)
    b = bytes(words) + bytes(-len(words) % 4)
    fifo = CB.header(kind, period, first) + [int.from_bytes(b[i:i + 4], "little") for i in range(0, len(b), 4)]
    base = {"pins": 4, "pin": 5, "timer": 18}[kind]
    seen = pio.run(p, fifo, base, 4 if kind == "pin" else 27)
    late = 0 if kind == "timer" else 2 * LATER
    # an input passes two flip-flops before the state machine has it
    out = [((c + late + phase - (2 if k == "in" else 0)) // 2, {"out": 0, "dir": 1, "in": 2}[k], m, v) for c, k, m, v in seen]
    looks = [e for e in out if e[1] == 2]
    assert len(looks) >= len(words)
    return out[:out.index(looks[len(words) - 1]) + 1] if len(looks) > len(words) else out


class Simulated:
    """What chipbench.Board is to the bench: load, play, fault. `run` is the simulator's part."""
    original = False
    phase = 0                                    # half a tick later
    rise = 0                                     # ticks until a pin that nobody drives is high

    def load(self, d, other=None):
        e = other or d
        self.d, self.words, self.cfg, self.tape = d, e["words"], e["cfg"], e["tape"]

    def stop(self):
        pass

    def release(self):
        pass

    def fault(self):
        return self.bad

    def play(self, kind, period, first, words, rec):
        seen, self.bad = self.run(timeline(kind, period, first, words, self.phase), kind == "timer")
        assert len(seen) == len(words), (len(seen), len(words))
        for i, v in enumerate(seen):
            rec[4 * i:4 * i + 4] = v.to_bytes(4, "little")


class Iss(Simulated):
    """The simulator."""

    def run(self, events, timer):
        from chip_bundles import RUN
        from demoboard_mock import cfg_image
        from esciss import Machine
        c, tape = self.cfg, self.tape
        im = cfg_image(self.words + [0] * (1024 - len(self.words)), tape + [0] * (256 - len(tape)), c[:6], c[7], c[8], c[6], c[9])
        at = {}
        for t, k, m, v in events:
            at.setdefault(t - RUN, []).append((k, m, v))
        level, direction, seen, a, b = 0, 0, [], 0xFF, 0
        drives = 1 << 27 if timer else 0
        od = c[4]

        def bank_a(t, out, oe):
            nonlocal level, direction, a, b
            full, low = oe & ~od, oe & ~out & od
            pins = (a & ~full | out & full) & ~low & 0xFF
            for k, m, v in at.get(t, ()):
                if k == 0:
                    level = level & ~m | v
                elif k == 1:
                    direction = direction & ~m | v
                else:
                    seen.append(pins & 1 | (pins >> 1 & 31) << 9 | pins >> 6 << 17)
                g = level | ~(direction | 0x1F0 | drives)
                b, a = level >> 4 & 31, g >> 9 & 1 | (g >> 18 & 31) << 1 | (g >> 26 & 3) << 6
            return (a & ~full | out & full) & ~low & 0xFF
        m = Machine(im, board=bank_a, board_b=lambda t, ob: b, record=False)
        m.run(events[-1][0] - RUN + 2, stop_when_idle=False)
        return seen, int(m.ff.valid)


class Rtl(Simulated):
    """The complete chip's RTL, loaded over its host port."""

    def __init__(self, exe):
        self.exe = str(exe)

    def run(self, events, timer):
        from eschost import protocol as P
        fs = [P.plan_stop()]
        for p in range(0, len(self.words), 256):
            fs += [P.plan_imem_page(p // 256), P.plan_write_imem(0, self.words[p:p + 256])]
        fs += [P.plan_write_tape(0, self.tape), P.plan_write_cfg(*self.cfg), P.plan_start()]
        L = [f"job x kind=4 od={self.cfg[4]} drives={1 << 27 if timer else 0} rise={self.rise} mine=0 period=0"]
        L += [f"f {bytes(f).hex()}" for f, _ in fs] + [f"e {t} {k} {m:x} {v:x}" for t, k, m, v in events] + ["go", ""]
        r = subprocess.run([self.exe], input="\n".join(L), capture_output=True, text=True, check=True)
        _, bad, _, hexes = r.stdout.split()
        return [int(hexes[i:i + 5], 16) for i in range(0, len(hexes), 5)], int(bad)


BENCH = """`timescale 1ns/1ps
module tb;
  reg clk = 0, rst_n = 0; reg [31:0] level = 0, dir = 0; integer f, n, t, k, tick; reg [31:0] m, v;
  wire [7:0] uo, uio;
  originals dut (.clk(clk), .rst_n(rst_n), .ui_in({level[8:4], 1'b0, 2'dSEL}), .uo_out(uo), .uio(uio));
  wire [31:0] d = dir | DRIVES;
  wire [7:0] low = (dut.oe & ~dut.q) | ({d[27:26], d[22:18], d[9]} & ~{level[27:26], level[22:18], level[9]});
  reg [7:0] up = 8'hFF;                         // the pull-ups, slower than the drivers
  genvar j; generate for (j = 0; j < 8; j = j + 1) begin : pull
    realtime since = 0;
    always @(low[j]) since = $realtime;
    always @(posedge clk) #1 up[j] = low[j] !== 1'b1 && $realtime - since >= 20.0 * RISE;
    assign (weak1, weak0) uio[j] = up[j];
  end endgenerate
  assign uio[0] = d[9] ? level[9] : 1'bz, uio[5:1] = 5'bz, uio[7] = d[27] ? level[27] : 1'bz;
  genvar i; generate for (i = 1; i < 6; i = i + 1) begin : g assign uio[i] = d[17 + i] ? level[17 + i] : 1'bz; end endgenerate
  always #10 clk = !clk;
  integer rose = -1; initial tick = 0;
  always @(posedge clk) begin tick <= tick + 1; end
  always @(posedge uo[2]) rose = tick;
  initial begin
    f = $fopen("events", "r"); repeat (4) @(posedge clk); #15 rst_n = 1; wait (rose >= 0);
    while ($fscanf(f, "%d %d %h %h", t, k, m, v) == 4) begin
      while (tick < rose + t) @(posedge clk) #5;
      if (k == 0) level = (level & ~m) | v; else if (k == 1) dir = (dir & ~m) | v;
      else $display("%b", {uio[7:6], 3'b000, uio[5:1], uo, uio[0]});
      #0.1;
    end
    $finish(0);
  end
endmodule
"""


class Original(Simulated):
    """originals.v with the authors' sources, under Icarus Verilog."""
    original = True

    def __init__(self, iverilog="iverilog"):
        self.iverilog = iverilog

    def run(self, events, timer):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            (d / "tb.v").write_text(BENCH.replace("SEL", str(self.d["sel"])).replace("RISE", str(self.rise)).replace("DRIVES", f"32'd{1 << 27 if timer else 0}"))
            (d / "events").write_text("".join(f"{max(x, 0)} {k} {m:x} {v:x}\n" for x, k, m, v in events))
            src = [str(HERE / "originals.v"), *(str(f) for n in ("hc595", "rc5", "spi_pwm", "i2c_regs") for f in sorted((REPO / "test/chips" / n).glob("*.v")))]
            subprocess.run([self.iverilog, "-g2012", "-s", "tb", "-o", "sim", "tb.v", *src], cwd=d, check=True, capture_output=True, text=True)
            r = subprocess.run(["vvp", "-n", "sim"], cwd=d, check=True, capture_output=True, text=True)
        return [int(x.replace("x", "0"), 2) for x in r.stdout.split()], 0          # x: a register before its reset, 0 in the FPGA


def controller(transfers, hz, hold_us=CB.HOLD, rate=50_000_000, start=4000):
    """The events of an I2C controller as the RP2040 has it: SCL low three fifths of the time, SDA changing some time after
    its fall. A transfer is (bytes to write, then how many to read, or 0). It looks at SDA in the middle of every high."""
    t, ev = start, [(0, 1, 0x3C0000, 0), (0, 0, 1 << 27, 0), (2000, 0, 1 << 27, 1 << 27)]
    low, high, hold = rate * 3 // 5 // hz, rate * 2 // 5 // hz, rate * hold_us // 1_000_000
    sda, scl = 1 << 18, 1 << 19

    def line(at, pin, up):
        ev.append((at, 1, pin, 0 if up else pin))

    def bit(b):                                  # SCL is low since t
        nonlocal t
        line(t + hold, sda, b)
        line(t + low, scl, 1)
        ev.append((t + low + high * 3 // 4, 2, 0, 0))
        t += low + high
        line(t, scl, 0)

    def begin():
        nonlocal t
        line(t + hold, sda, 1)
        line(t + low, scl, 1)
        t += low + high
        line(t, sda, 0)
        t += high
        line(t, scl, 0)
    for write, read in transfers:
        begin()
        for v in write:
            for i in reversed(range(8)):
                bit(v >> i & 1)
            bit(1)
        if read:
            begin()
            for i in reversed(range(8)):
                bit((write[0] | 1) >> i & 1)
            bit(1)
            for k in range(read):
                for _ in range(8):
                    bit(1)
                bit(int(k == read - 1))
        line(t + hold, sda, 0)
        line(t + low, scl, 1)
        t += low + high
        line(t, sda, 1)
        t += low + high
    return sorted(ev, key=lambda e: e[0])


def talk(where, name, folder, exe, hz, rise):
    """Write eight bytes, read them back in two pieces, and an address that nobody has."""
    CB.DIR = str(folder)
    board = Original() if where == "original" else Rtl(exe)
    board.rise = rise
    data = [0x12, 0x34, 0xFF, 0x00, 0xA5, 0x5A, 0x81, 0x7E]
    with open(folder / f"{name}.json", encoding="utf-8") as f:
        board.load(json.load(f))
    seen, bad = board.run(controller([([0xE0, 0, *data], 0), ([0xE0, 2], 4), ([0xE0, 6], 2), ([0x42, 0], 0)], hz), True)
    got = [sum((v >> 9 & 1) << 8 - i for i, v in enumerate(seen[k:k + 9])) for k in range(0, len(seen), 9)]      # eight bits and the acknowledge
    a = lambda *v: [x << 1 for x in v]           # noqa: E731  (acknowledged: a 0 behind the byte)
    want = [*a(0xE0, 0, *data), *a(0xE0, 2, 0xE1, *data[2:5]), data[5] << 1 | 1, *a(0xE0, 6, 0xE1, data[6]), data[7] << 1 | 1, 0x42 << 1 | 1, 1]
    return where, name, got == want and not bad


def one(where, name, folder, exe, k, rise, phase):
    CB.DIR = str(folder)
    board = Original() if where == "original" else Rtl(exe)
    board.rise, board.phase = rise, phase
    B = CB.Bench(board)
    d = B.chip(name)
    g = B.digest(B.lists[k])
    return where, name, k, g[:2] == list(d["digests"][k]) and not B.board.fault(), g[2]


def main():
    ap = argparse.ArgumentParser(usage=__doc__)
    ap.add_argument("names", nargs="*")
    ap.add_argument("--dir", type=Path)
    ap.add_argument("--steps", type=int, default=6000)
    ap.add_argument("--lists", type=int, default=4)
    ap.add_argument("--rise", type=int, default=0, help="ticks until a pin that nobody drives is high: the pull-ups against the wires")
    ap.add_argument("--hz", type=int, default=10000, help="the I2C controller's clock")
    ap.add_argument("--phase", type=int, default=0, help="1: the Pico half a tick later")
    ap.add_argument("--jobs", type=int, default=6)
    a = ap.parse_args()
    import chip_bundles
    import run
    exe = run.compile_bench()
    run.calibrate(exe)
    assert run.RUN == chip_bundles.RUN, f"RUN rises {run.RUN} ticks before tick 0"
    with tempfile.TemporaryDirectory() as t:
        folder = a.dir or Path(t)
        if not a.dir:
            chip_bundles.write(folder, "iverilog", a.steps, a.lists)
        CB.STEPS = a.steps
        with ProcessPoolExecutor(a.jobs) as pool:
            todo = [pool.submit(one, w, n, folder, exe, k, a.rise, a.phase) for w in ("original", "RTL") for n in CB.NAMES if not a.names or n in a.names
                    for k in range(a.lists) if not (w == "original" and n.endswith("_2"))]
            ok = True
            for f in todo:
                w, n, k, good, moved = f.result()
                ok &= good
                print(f"{n}, list {k}, {'the original (originals.v)' if w == 'original' else 'the translation on the RTL'}: "
                      f"{'as Icarus says' if good else 'DIFFERENT'}, {moved} changes of the pins", flush=True)
            for f in [pool.submit(talk, w, n, folder, exe, a.hz, max(a.rise, 1)) for w, n in (("original", "i2c_regs"), ("RTL", "i2c_regs"), ("RTL", "i2c_regs_2"))]:
                w, n, good = f.result()
                ok &= good
                print(f"{n}, an I2C controller at {a.hz} Hz, {'the original' if w == 'original' else 'the translation'}: {'every byte right' if good else 'WRONG'}", flush=True)
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
