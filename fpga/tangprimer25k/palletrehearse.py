#!/usr/bin/env python3
"""Pallet's bench without the boards: palletfar.py's own state machines, cycle by cycle, and its own loop, on one wire with the
simulated chip.

    python palletrehearse.py [BEATS]

Prints the far end's report for a calm run, for a run in which each of the four copies is stopped and started again, and, to compare,
for a stop without second copies; and the constant FIXED of palletfar.py. The time the real processor needs is not in it: the bench
measures that (least_spare)."""
import json
import random
import sys
from pathlib import Path
from types import SimpleNamespace as Has

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "sw")]
from escasm import assemble_file, paged, understudy  # noqa: E402
from escmodels import pio  # noqa: E402
from esciss import Machine  # noqa: E402

FW = HERE.parents[1] / "firmware" / "pallet"
TICK, CYCLE = 20000, 5000                          # ps
ALONE = "alone"


def far():
    """palletfar under CPython."""
    Pin = type("Pin", (), {"IN": 0, "OUT": 1, "PULL_UP": 1, "__init__": lambda self, *a, **k: None, "init": lambda self, *a: None})
    ours = {"rp2": Has(PIO=pio.PIO, asm_pio=pio.asm_pio), "micropython": Has(viper=lambda f: f), "machine": Has(Pin=Pin)}
    before = {n: sys.modules.get(n) for n in ours}
    sys.modules.update(ours)
    try:
        import palletfar
    finally:
        for n, m in before.items():
            if m is None:
                del sys.modules[n]
            else:
                sys.modules[n] = m
    return palletfar


FAR = far()


def chip(pairs=True):
    a, law = (assemble_file(FW / f"{n}.asm") for n in ("controller", "law"))
    return paged({0: understudy(a), 1: understudy(law)}) if pairs else paged({0: a, 1: law})


class World:
    """The chip and the Pico's three state machines, the Pico's crystal `ppm` off. The registers that _play reads and writes are an
    object of this class: every look at an empty FIFO lets the time of a turn of its loop pass. `skew_ps`: the Pico sees rising edges
    so much later than falling ones, or the other way round if negative."""

    def __init__(self, pairs=True, ppm=40.0, rise_ps=100000, acts=(), skew_ps=0):
        self.now, self.t_chip, self.t_pio, self.cycle, self.rise = 0.0, 0.0, 3100.0, CYCLE * (1 + ppm * 1e-6), rise_ps
        self.mid, self.t_mid = 1, 10000.0                                   # the chip also looks half a tick earlier
        self.irqs: set = set()
        self.sm = [pio.Sm(FAR._read, self.irqs), pio.Sm(FAR._send, self.irqs), pio.Sm(FAR._time, set())]
        assert len(FAR._read.code) + len(FAR._send.code) <= 32                # one block of the PIO has no more
        self.sync, self.chip_pin, self.let_go, self.acts, self.starts, self.clash = [1, 1, 1], None, 0.0, sorted(acts), [], 0
        self.answers, self.chip_end = [], 0.0
        self.skew, self.raw, self.since = skew_ps, 1, -1e9
        self.m = Machine(chip(pairs), board=self.board, half=lambda t, a, b: 0xFE | self.mid, record=False)

    def wire(self):
        s = self.sm[1]
        if s.drives and self.chip_pin is not None:
            self.clash += s.level != self.chip_pin
        v = self.chip_pin if self.chip_pin is not None else s.level if s.drives else None
        if v is not None:
            self.last, self.let_go = v, self.now
            return v
        return 1 if getattr(self, "last", 1) or self.now - self.let_go > self.rise else 0           # the pull-up takes a moment

    def seen(self):
        v = self.wire()
        if v != self.raw:
            self.raw, self.since = v, self.now
        late = self.now - self.since < (self.skew if v else -self.skew)
        return 1 - v if late else v

    def board(self, t, out, oe):
        v = out & 1 if oe & 1 else None
        if v is not None and self.chip_pin is None and (not self.starts or self.now - self.starts[-1] > 5e6):
            self.starts.append(self.now)
        if v is None and self.chip_pin is not None:
            self.chip_end = self.now
        self.chip_pin = v
        return 0xFE | self.wire()

    def pass_time(self, ps):
        end = self.now + ps
        while self.now < end:
            if self.t_mid <= min(self.t_chip, self.t_pio):
                self.now = self.t_mid
                self.mid = self.wire()
                self.t_mid += TICK
            elif self.t_chip <= self.t_pio:
                self.now = self.t_chip
                while self.acts and self.now >= self.acts[0][0]:
                    _, f, k = self.acts.pop(0)
                    getattr(self.m, f)(k)
                self.m.run(1, stop_when_idle=False)
                self.t_chip += TICK
            else:
                self.now = self.t_pio
                self.sync = [self.seen(), *self.sync[:2]]
                was = self.sm[1].drives
                for s in self.sm:
                    s.step(self.sync[2])
                if self.sm[1].drives and not was:
                    self.answers.append(self.now - self.chip_end)
                self.t_pio += self.cycle

    def __getitem__(self, i):
        if i == 1:
            v = sum((not s.rx) << 8 + n for n, s in enumerate(self.sm[:2]))
            if v & 0x100:
                self.pass_time(40000)
            return v
        return self.sm[i - 8].rx.pop(0)

    def second(self):
        """The other block, with the timer."""
        t = self.sm[2]
        return type("", (), {"__getitem__": lambda _, i: (not t.rx) << 8 if i == 1 else t.rx.pop(0)})()

    def __setitem__(self, i, v):
        self.sm[i - 4].tx.append(v & 0xFFFFFFFF)


def play(beats, **k):
    w = World(**k)
    c, a, s, led = FAR.table(), FAR.loads(1), [0] * len(FAR.OUT), [0]
    FAR.ptr32 = lambda x: x
    for v in (62, 0xD555, FAR.crc16(c, 0) << 16):
        w.sm[1].tx.append(v)
    w.m.host_rx_push(2, FAR.REF)
    FAR._play(w, w.second(), beats, 2000, 20000, c, a, s, led, [0] * 300)
    assert not w.m.ff.valid and not w.clash, (w.m.ff, w.clash)
    assert 2160000 <= min(w.answers) and max(w.answers) <= 2220000, (min(w.answers), max(w.answers))        # pallet.md: 2.19 us +- 30 ns
    return w, s


def main(beats=60):
    w, s = play(beats)
    d = [(b - a) / w.cycle for a, b in zip(w.starts[9:], w.starts[10:])]
    fixed = [round(sum(d) / len(d) - 2 * x) for x in (s[5], s[6])]
    print("FIXED: between", fixed[1], "and", fixed[0], "| palletfar.py has", FAR.FIXED)
    real, FAR.print = FAR.report, lambda *a: print("  ", *a) if __name__ == "__main__" else None
    out = {"calm": real(s, run="calm")}
    r, acts = random.Random(5), []
    for n, c in enumerate((0, 1, 2, 3, 2, 0)):
        t = (12 + 7 * n + r.random()) * 15e6
        acts += [(t, "host_ctx_stop", 1 << c), (t + r.uniform(0.2, 3) * 15e6, "host_ctx_start", 1 << c)]
    out["stops"] = real(play(beats, acts=acts, ppm=-55.0)[1], run="six stops, each started again")
    out[ALONE] = real(play(beats, pairs=False, acts=[(20.4 * 15e6, "host_ctx_stop", 1)])[1], run="to compare: a stop without second copies")
    assert fixed[1] - 6 <= FAR.FIXED <= fixed[0] + 6
    return out


if __name__ == "__main__":
    o = main(int(sys.argv[1]) if len(sys.argv) > 1 else 60)
    sys.exit(0 if o["calm"]["PASS"] and o["stops"]["PASS"] and not o[ALONE]["PASS"] and json.dumps(o) else 1)
