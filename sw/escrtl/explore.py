"""Input words for a chip, found by trying: a search for a list that reaches every decision.

The list grows a burst at a time. Each time a number of bursts are played on the model from
where the chip is now, and the best one is kept: the one that takes most decisions both ways
for the first time, or that brings a register closer to a number it is compared with. Bursts
are what the world does to such chips: a level held, one pin toggled, a clock on one pin with
data on another, with or without a start and a stop condition, a serial frame. Lengths come
from the numbers in the design's own comparisons. A burst that helped is kept as a recipe and
tried again with a bit turned, a byte added or another speed, which is how the search gets past
an address or a command.
"""

from __future__ import annotations

import random
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace

from . import ir
from .gen import parts
from .model import Model
from .netlist import Chip, read_chip


@dataclass(frozen=True)
class Frame:
    """Bits on a pin: with a clock on another one, or by time alone (clk 0)."""
    clk: int
    data: int
    h: int                                       # steps per half clock, or per bit
    bits: tuple[int, ...]
    bus: bool = False                            # a start and a stop condition around them
    stop: bool = True
    low: int = 0                                 # pins held low, and high, meanwhile
    high: int = 0
    noise: int = 0                               # pins with random data of their own
    seed: int = 0

    def words(self, v: int) -> list[int]:
        c, d, h, out = self.clk, self.data, self.h, []
        v = v & ~self.low | self.high
        if not c:
            for x in self.bits:
                out += [v | d if x else v & ~d] * h
            return [*out, v | d]
        r = random.Random(self.seed)
        if self.bus:
            out += [v & ~c | d] * h + [v | c | d] * h + [(v | c) & ~d] * h
        v &= ~c
        for x in self.bits:
            out += [v] * (h // 2)                # the data changes in the middle of the low half
            v = v | d if x else v & ~d
            if self.noise:
                v ^= self.noise & r.getrandbits(16)
            out += [v] * (h - h // 2) + [v | c] * h
        if self.bus and self.stop:
            out += [v] * (h // 2) + [v & ~d] * (h - h // 2) + [v & ~d | c] * h + [v | d | c] * h
            v |= d | c
        return [*out, *[v ^ (self.low if not self.bus else 0)] * h]


class _Bursts:
    def __init__(self, chip: Chip, r: random.Random, longest: int):
        self.r, self.n, self.longest = r, len(chip.inputs), longest
        self.clk = 0 if chip.clk_pin is None else 1 << chip.clk_pin
        self.free = [1 << i for i in range(self.n) if 1 << i != self.clk]
        self.good: list[Frame] = []
        self.events = [1 << i for i in sorted({*chip.prev, *chip.async_pins})]
        every = parts([x.next for x in chip.regs.values()] + [e for m in chip.mems.values() for e in (m.wen, m.waddr)])
        self.words = sorted({(e.a[1].a[0], e.a[0].w) for e in every if e.op == "eq" and e.a[1].op == "const" and 3 < e.a[0].w <= 16})
        self.times = sorted({k for e in every if e.op in ("eq", "lt") for y in e.a
                             if y.op == "const" and 6 <= y.a[0] <= longest // 12 for k in (y.a[0], y.a[0] + 1)})

    def length(self, short) -> int:
        if self.times and self.r.random() < 0.3:
            t = self.r.choice(self.times)
            return max(1, self.r.choice((t, t, 2 * t, t // 2, t // 4)))
        return self.r.choice(short)

    def some_bits(self, n: int) -> tuple[int, ...]:
        """Random bits, or a number the design compares something with, then random ones."""
        if self.words and self.r.random() < 0.4:
            v, w = self.r.choice(self.words)
            b = [v >> i & 1 for i in range(w)]
            b = tuple(b if self.r.random() < 0.3 else b[::-1])
            return b + tuple(self.r.getrandbits(1) for _ in range(max(1, n - w)))
        bias = self.r.choice((0.5, 0.5, 0.2, 0.8))
        return tuple(int(self.r.random() < bias) for _ in range(n))

    def change(self, f: Frame) -> Frame:
        r, k = self.r, self.r.random()
        if k < 0.1 and self.words:
            i, b = r.randrange(len(f.bits)), self.some_bits(1)
            return replace(f, bits=(f.bits[:i] + b + f.bits[i + len(b):])[:90])
        if k < 0.45:
            b = list(f.bits)
            for _ in range(r.choice((1, 1, 1, 2, 3))):
                b[r.randrange(len(b))] ^= 1
            return replace(f, bits=tuple(b))
        if k < 0.8 and len(f.bits) < 90:         # it goes on
            return replace(f, bits=f.bits + (() if f.clk else (1, 1, 0)) + self.some_bits(r.choice((1, 8, 8, 9, 9, 16, 18))) + (() if f.clk else (1, 1)))
        if k < 0.85 and len(f.bits) > 8:
            return replace(f, bits=f.bits[:r.randrange(4, len(f.bits))])
        if k < 0.92:
            return replace(f, stop=r.random() < 0.6, seed=r.getrandbits(16))
        return replace(f, h=self.length((1, 2, 3, 4, 5, 6, 8, 10)))

    def apart(self, v: int, words: list[int]) -> list[int]:
        """Pins that clock or reset something change one at a time and after the data: with two at
        the same moment it is chance what the design does."""
        if not self.events:
            return words
        out, every = [], sum(self.events)
        for w in words:
            turned = [b for b in self.events if (v ^ w) & b]
            if turned and (len(turned) > 1 or (v ^ w) & ~every):
                if (v ^ w) & ~every:
                    out.append(v & every | w & ~every)
                    v = out[-1]
                for b in turned:
                    v ^= b
                    out.append(v)
            else:
                out.append(w)
            v = w
        return out

    def next(self, v: int) -> tuple[list[int], Frame | None]:
        r = self.r
        if not self.free:
            return [0] * self.length((4, 16, 64, 256)), None
        kind = r.random()
        if self.good and kind < 0.5:
            f = self.good[-1 - min(int(r.expovariate(0.25)), len(self.good) - 1)]
            f = self.change(f) if r.random() < 0.9 else f
            return f.words(v), f
        some = lambda: r.choice(self.free)      # noqa: E731
        if kind < 0.62:                          # new levels, held
            for _ in range(r.randrange(1, 4)):
                v ^= some()
            return [v] * self.length((1, 2, 3, 5, 8, 20, 60, 200)), None
        if kind < 0.70:                          # one pin, up and down
            b, h = some(), self.length((1, 1, 2, 3, 6, 12))
            return [v ^ b if i // h & 1 ^ 1 else v for i in range(2 * h * r.randrange(1, 12))], None
        if kind < 0.76:                          # serial frames on one pin
            bits: tuple = ()
            for _ in range(r.randrange(1, 4)):
                bits += (0, *self.some_bits(r.choice((7, 8, 8, 8, 9))), 1, 1)
            f = Frame(0, some(), self.length((1, 2, 4, 8, 16)), bits)
            return f.words(v), f
        if kind < 0.95 and len(self.free) > 1:   # a clock on one pin, data on others
            c, d = r.sample(self.free, 2)
            rest = [b for b in self.free if b not in (c, d)]
            low = high = noise = 0
            if rest and r.random() < 0.7:        # a select
                b = r.choice(rest)
                low, high = (b, 0) if r.random() < 0.6 else (0, b)
            for b in rest:
                noise |= b if b & ~(low | high) and r.random() < 0.15 else 0
            f = Frame(c, d, self.length((1, 1, 2, 3, 4, 6, 10)), self.some_bits(r.choice((8, 9, 16, 18, 24, 27, 36))),
                      r.random() < 0.5, r.random() < 0.6, low, high, noise, r.getrandbits(16))
            return f.words(v), f
        out = []
        for _ in range(r.choice((4, 16, 40))):
            for _ in range(r.randrange(1, 3)):
                v ^= some()
            out.append(v)
        return out, None


def _again(data: dict, spec: dict, name: str, steps: int, seed: int) -> tuple[list[int], int, int]:
    return search(read_chip(data, spec, name), steps, seed)          # (equal expressions are one object only within a process)


def explore(chip: Chip, steps: int, seeds=range(1, 9), jobs: int = 1) -> tuple[list[int], int, int]:
    """(words, decisions taken both ways, decisions): the best list of a few searches. One on which the outputs never move
    shows little of the design, whatever it decides."""
    best = None
    data, spec, _ = chip.source
    pool = ProcessPoolExecutor(min(jobs, len(seeds))) if jobs > 1 else None
    tries = pool.map(_again, *zip(*[(data, spec, chip.name, steps, s) for s in seeds])) if pool else (search(chip, steps, s) for s in seeds)
    for x in tries:
        m = Model(chip)
        key = (len({m.step(w) for w in x[0]}) > 1, x[1])
        if best is None or key > best[0]:
            best = (key, x)
        if key == (True, x[2]):
            break
    if pool:
        pool.shutdown(cancel_futures=True)
    return best[1]


def search(chip: Chip, steps: int, seed: int, tries: int = 24) -> tuple[list[int], int, int]:
    """One list. The first word is 0."""
    r = random.Random(seed)
    m, bursts = Model(chip, near=True), _Bursts(chip, r, steps)
    words = [0]
    m.step(0)
    seen_out: set = set()
    full = ir.ones(len(m.watch))
    while len(words) < steps:
        here, was, near = m.snapshot(), (m.ones, m.zeros), list(m.near)
        base = m.covered()
        best = None
        for _ in range(tries if base < len(m.watch) else 3):
            v = words[-1]
            for b in bursts.free if r.random() < 0.3 else ():      # perhaps from other levels
                v ^= b if r.random() < 0.3 else 0
            b, frame = bursts.next(v)
            b = bursts.apart(words[-1], b)
            b = b[:max(1, min(steps - len(words), steps // 8))]
            outs = {m.step(w) for w in b}
            new = m.covered() - base
            half = ((m.ones & ~was[0]) & full).bit_count() + ((m.zeros & ~was[1]) & full).bit_count()
            closer = sum(x - y for x, y in zip(near, m.near) if x < 99)
            cost = 1 + len(b) / (steps / 20)     # a long burst has to bring more
            key = (new / cost, half / cost, closer / cost, min(len(outs - seen_out), 8) / cost, r.random() / cost)
            if best is None or key > best[0]:
                best = (key, b, m.snapshot(), (m.ones, m.zeros), outs, list(m.near), frame)
            m.restore(here)
            m.ones, m.zeros = was
            m.near[:] = near
        key, b, after, cov, outs, near, frame = best
        if frame and any(key[:4]):
            bursts.good = [*bursts.good[-30:], frame]
        words += b
        seen_out |= outs
        m.restore(after)
        m.ones, m.zeros = cov
        m.near[:] = near
    return words, m.covered(), len(m.watch)
