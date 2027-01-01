"""What `c2.asm` was tried with while it was written: python heldout/round3/development/c2_try.py

A C2 target that counts edges, and shares no code with the checker but `bench.py`. It notes each frame as it understood it.
For each build: the frames, the strobes in each, the words our host got, and how far the falling edges are from their place."""
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "judges"))
import bench  # noqa: E402
from escmodels.board import Device  # noqa: E402


class Chip(Device):
    """C2CK on pin 0, C2D on pin 1. `zeros`: in each WAIT. `status`: what an address read gives."""

    def __init__(self, khz, zeros, status):
        self.khz, self.zeros, self.status = khz, zeros, status
        self.was, self.fell, self.out, self.addr = 1, 0, None, 0
        self.regs, self.notes, self.falls = {0: [0x24], 1: [3]}, [], []
        self.n, self.bits, self.reply = 0, [], None

    def done(self, *what):
        self.notes.append((*what, self.n + 1))             # with the STOP still to come
        self.stop = True

    def rise(self, t, d):
        if (t - self.fell) * 1000 / self.khz >= 20:
            self.n, self.bits, self.reply, self.out, self.addr, self.stop = 0, [], None, None, 0, False
            self.notes.append(("reset", round((t - self.fell) * 1000 / self.khz)))
            self.falls.append([])
            return
        if getattr(self, "stop", False):
            self.n, self.bits, self.reply, self.out, self.stop = 0, [], None, None, False
            self.falls.append([])
            return
        self.n += 1
        if self.n == 1:
            return                                          # START
        if self.reply is not None:
            self.out = self.reply.pop(0)
            if not self.reply:
                self.done(*self.what)
            return
        self.bits.append(d)
        b = self.bits
        num = lambda x: sum(v << i for i, v in enumerate(x))
        if b[:2] == [1, 1] and len(b) == 10:
            self.addr = num(b[2:])
            self.done("address", hex(self.addr))
        elif b[:2] == [0, 1] and len(b) == 2:
            self.reply, self.what = [self.status >> i & 1 for i in range(8)], ("status",)
        elif b[:2] == [1, 0] and len(b) >= 4 and len(b) == 4 + 8 * (num(b[2:4]) + 1):
            self.regs[self.addr] = [num(b[i:i + 8]) for i in range(4, len(b), 8)]
            self.reply, self.what = [0] * self.zeros + [1], ("write", [hex(x) for x in self.regs[self.addr]])
        elif b[:2] == [0, 0] and len(b) == 4:
            n = num(b[2:4]) + 1
            v = (self.regs.get(self.addr, []) + [0] * 4)[:n]
            self.reply, self.what = [0] * self.zeros + [1] + [x >> i & 1 for x in v for i in range(8)], ("read", n)

    def step(self, t, bus):
        ck, d = bus & 1, bus >> 1 & 1
        if self.was and not ck:
            self.fell = t
            if not self.falls:
                self.falls.append([])
            self.falls[-1].append(t)
        elif ck and not self.was:
            self.rise(t, d)
        self.was = ck
        return (2, 0) if self.out == 0 else (0, 2) if self.out == 1 else (0, 0)


ASK = [1 << 28, 3 << 28, 5 << 28, 2 << 28 | 0xB4, 4 << 28 | 1 << 24, 0xC35A, 5 << 28 | 1 << 24, 2 << 28 | 0x21, 4 << 28 | 3 << 24, 0x89ABCDEF,
       5 << 28 | 3 << 24, 5 << 28 | 2 << 24, 1 << 28, 5 << 28]
WANT = [1 << 28, 3 << 28 | 0x81, 5 << 28, 0x24, 2 << 28, 4 << 28, 5 << 28, 0xC35A, 2 << 28, 4 << 28, 5 << 28, 0x89ABCDEF, 5 << 28, 0xABCDEF,
        1 << 28, 5 << 28, 0x24]


def play(job):
    khz, ck, zeros = job
    chip = Chip(khz, zeros, 0x81)

    def script(h):
        for w in ASK:
            yield from h.push(w)
    host = bench.Host(script, 0, 100)
    scope = bench.Scope(chip, host)
    bench.simulate(bench.image("c2.asm", {"CLK_KHZ": khz, "CK_NS": ck}), scope, host, int((400 + (380 + 7 * zeros) * ck / 1000) * khz / 1000))
    period, off, steps = ck * khz / 1e6, 0, set()
    for f in chip.falls:
        if len(f) > 1:
            steps |= {b - a for a, b in zip(f, f[1:])}
            off = max([off] + [abs(x - f[0] - i * period) for i, x in enumerate(f)])
    return (f"{'ok ' if host.words == WANT else 'BAD'} {khz} kHz, {ck} ns, {zeros} zeros: falls at most {off:.2f} ticks off, steps {sorted(steps)}, "
            f"{[f'{w:X}' for w in host.words] if host.words != WANT else ''} {chip.notes if job == JOBS[0] else ''}")


JOBS = [(25000, 1000, 2), (50000, 1000, 0), (33333, 1000, 5), (33333, 1500, 3), (50000, 400, 0), (50000, 400, 4), (25000, 8000, 1), (25000, 1000, 9)]
if __name__ == "__main__":
    with ProcessPoolExecutor(8) as pool:
        print(*pool.map(play, JOBS), sep="\n")
