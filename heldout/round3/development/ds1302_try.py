"""What `ds1302.asm` was tried with while it was written: python heldout/round3/development/ds1302_try.py [CLK_KHZ]

A microcontroller that shares no code with the checker but `bench.py`. It reads IO just before each rise of SCLK and prints
what it got beside what it expects. The last session slides the clock over the program's polls and gives the slowest bit."""
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "judges"))
import bench  # noqa: E402

KHZ = int(sys.argv[1]) if len(sys.argv) > 1 else 40000
US = KHZ // 1000


class Micro(bench.Party):
    def __init__(self, steps):
        super().__init__(1e6 / KHZ)
        self.steps, self.got, self.falls = steps, [], []

    def until_tick(self, t):
        if t > self.t:
            yield 0, t

    def script(self):
        self.pull(0, 0)
        self.pull(1, 0)
        yield from self.until_tick(40 * US)
        for s in self.steps:
            if isinstance(s, int):
                yield from self.until_tick(self.t + s * US)
                continue
            out, back, *more = s                       # bytes to send, bits to read, and the extra ticks of a clock's low
            slide = more[0] if more else 0
            self.pull(0, 1)
            yield from self.until_tick(self.t + 3 * US)
            bits = [b >> i & 1 for b in out for i in range(8)] + [None] * back
            read = []
            for i, b in enumerate(bits):
                low, high = US + (i * slide) % 7, US + (i * slide) % 5
                t = self.t
                if b is not None:
                    self.pull(2, b)
                yield from self.until_tick(t + low - 1)
                if b is None:
                    read.append(self.level(2))         # the level of the tick before the rise
                yield from self.until_tick(t + low)
                self.pull(1, 1)
                yield from self.until_tick(t + low + US * 3 // 10)
                if i + 1 == len(bits) - back:
                    self.pull(2, bench.FREE)
                yield from self.until_tick(t + low + high)
                self.pull(1, 0)
                self.falls.append(self.t)
            yield from self.until_tick(self.t + US // 4 + 1)
            self.pull(0, 0)
            self.pull(2, bench.FREE)
            self.got.append([sum(b << k for k, b in enumerate(read[j:j + 8])) for j in range(0, len(read), 8)])
            yield from self.until_tick(self.t + 4 * US)


def play(job):
    steps, sets, want = job
    micro = Micro(steps)

    def script(h):
        for at, r, v in sets:
            while h.t < at * US:
                yield
            yield from h.push(1 << 31 | r << 8 | v)
    host = bench.Host(script, 0, 200)
    scope = bench.Scope(micro, host, pullups=0xF8)
    us = sum(s if isinstance(s, int) else 12 + (2 + 11 / US) * (8 * len(s[0]) + s[1]) for s in steps) + 200
    bench.simulate(bench.image("ds1302.asm", {"CLK_KHZ": KHZ}), scope, host, int(us * US))
    got = [x for x in micro.got if x]
    slow = 0
    for t, s in scope.drives[2][1:]:
        f = max((x for x in micro.falls if x < t), default=None)
        if f is not None and s != bench.FREE:
            slow = max(slow, t - f)
    return ("ok " if got == want else "BAD", [[f"{b:02X}" for b in x] for x in got], [[f"{b:02X}" for b in x] for x in want],
            [f"{x:04X}" for x in host.words], f"slowest bit {slow} ticks, {slow / US:.3f} us")


RAM = list(range(0x21, 0x21 + 31))
JOBS = [
    # the brief's examples, protection, the host's own registers
    ([([0x8E, 0], 0), ([0xC6, 0x5A], 0), ([0xC7], 8), ([0x8E, 0x80], 0), ([0xC6, 0xFF], 0), ([0xC7], 8), ([0x8F], 8), 40, ([0xC7], 16), ([0x81], 8)],
     [(345, 35, 0x3C), (350, 0, 0x59)], [[0x5A], [0x5A], [0x80], [0x3C, 0x3C], [0x59]]),
    # bursts: a full one of each kind, a short clock burst, a RAM burst that ends in the middle of a byte
    ([([0x8E, 0], 0), ([0xBE, 1, 2, 3, 4, 5, 6, 7, 0], 0), ([0xBF], 64), ([0xBE, 9, 9, 9, 9, 9], 0), ([0xBF], 64), ([0xFE] + RAM, 0), ([0xFF], 248),
      ([0xFE, 0xAA], 0), ([0xFF], 16), ([0x90, 0xA5], 0), ([0x91], 8), ([0x46, 0x77], 0), ([0xC7], 8), ([0x98, 0x77], 0), ([0x89], 8)],
     [], [[1, 2, 3, 4, 5, 6, 7, 0], [1, 2, 3, 4, 5, 6, 7, 0], RAM, [0xAA, 0x22], [0xA5], [0x24], [5]]),
    # the clock slides over the polls
    ([([0x8E, 0], 0), ([0xFE] + [0x55, 0xAA] * 8, 0, 1)] + [([0xFF], 128, k) for k in (1, 2, 3, 4, 5, 6)], [], [[0x55, 0xAA] * 8] * 6)]

if __name__ == "__main__":
    with ProcessPoolExecutor(3) as pool:
        for r in pool.map(play, JOBS):
            print(*r, sep="\n   ")
