"""What `unio.asm` was tried with while it was written: python heldout/round3/development/unio_try.py

A UNI/O memory of 256 bytes that shares no code with the checker but `bench.py`. It knows the bit rate and looks at the line
at a quarter and three quarters of each bit, in a loop over the bits of a frame. It prints each command as it understood it,
the words our host got, and the high time before each header."""
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "judges"))
import bench  # noqa: E402


class Memory(bench.Party):
    def __init__(self, khz, kbit, deaf_to=()):
        super().__init__(1e6 / khz)
        self.T, self.us, self.deaf_to = khz / kbit, khz / 1000, deaf_to
        self.mem, self.log, self.n = [i ^ 0x5A for i in range(256)], [], 0

    def go(self, t):
        if round(t) > self.t:
            yield 0, round(t)

    def script(self):
        up = 0
        while True:
            yield from self.until(0, 0)
            high, t = (self.t - up) / self.us, self.t
            yield from self.until(0, 1)
            low, t = (self.t - t) / self.us, self.t
            frame, ends = yield from self.frame(t)
            self.log.append((f"high {high:.0f}", f"low {low:.1f}", frame, ends))
            yield from self.until(0, 1)
            up = self.t

    def bits(self, t, n, out=None):
        """n bits from tick t: what the line says, with `out` driven on it."""
        got = []
        for i in range(n):
            if out is not None:
                yield from self.go(t + i * self.T + 2)
                self.pull(0, 1 - out[i])
            yield from self.go(t + (i + 0.25) * self.T)
            a = self.level(0)
            if out is not None:
                yield from self.go(t + (i + 0.5) * self.T)
                self.pull(0, out[i])
            yield from self.go(t + (i + 0.75) * self.T)
            got.append({(0, 1): "1", (1, 0): "0"}.get((a, self.level(0)), "-"))
            if out is not None and i == n - 1:
                yield from self.go(t + n * self.T - 2)
                self.pull(0, bench.FREE)
        return "".join(got)

    def frame(self, t):
        got, k, a = [], 0, None
        head = yield from self.bits(t, 10)
        if head[:9] != "010101011":
            return head, "no header"
        t += 10 * self.T
        self.n += 1
        while True:
            if a is not None:
                v = self.mem[a] if got[1] == 3 else 0
                a = a + 1 & 255
                yield from self.bits(t, 8, [v >> i & 1 for i in range(7, -1, -1)])
                got.append(v)
            else:
                b = yield from self.bits(t, 8)
                if "-" in b:
                    return [f"{x:02X}" for x in got], "lost in " + b
                got.append(int(b, 2))
            t += 8 * self.T
            mak = yield from self.bits(t, 1)
            held = 0
            if mak == "-":
                yield from self.until(0, 1)
                held = (self.t - t) / self.T
                t = self.t - 1 - self.T / 2
                mak = "1"
            t += self.T
            if got[0] != 0xA0 or (self.n, k) in self.deaf_to:
                return [f"{x:02X}" for x in got], "no SAK"
            yield from self.bits(t, 1, [1])
            t += self.T
            if held:
                self.log.append((f"held after byte {k}, low for {held + 0.25:.2f} bits",))
            if mak == "0":
                if len(got) > 4 and got[1] == 0x6C:
                    for i, x in enumerate(got[4:]):
                        self.mem[(got[3] + i) & 255] = x
                return [f"{x:02X}" for x in got], "good"
            if k == 1 and got[1] == 5:
                a = 0
            if k == 3 and got[1] == 3:
                a = got[3]
            k += 1


def command(out, n=0, standby=False):
    k = len(out) + n
    return [(out[i] if i < len(out) else 0) | (i == 0) << 8 | (i == k - 1) << 9 | (i >= len(out)) << 10 | (i == 0 and standby) << 11 for i in range(k)]


FIRST = command([0xA0, 3, 0, 0x10], 2, True) + command([0xA0, 0x96]) + command([0xA0, 0x6C, 0, 0x20, 0x12, 0xFE, 0x80]) + command([0xA0, 3, 0, 0x1F], 5)
WANT = [0x1A0, 0x103, 0x100, 0x110, 0x14A, 0x14B, 0x1A0, 0x196, 0x1A0, 0x16C, 0x100, 0x120, 0x112, 0x1FE, 0x180, 0x1A0, 0x103, 0x100, 0x11F,
        0x145, 0x112, 0x1FE, 0x180, 0x179]
BAD = command([0xA1, 3, 0, 0], 1, True) + command([0xA0, 5], 1) + command([0xA0, 3, 0, 1], 1) + command([0xA0, 3, 0, 2], 1)
WANT_BAD = [0x0A1, 0x203, 0x200, 0x200, 0x200, 0x1A0, 0x105, 0x100, 0x1A0, 0x103, 0x000, 0x201, 0x200, 0x1A0, 0x103, 0x100, 0x102, 0x158]
LONG = command([0xA0, 3, 0, 0], 230, True)                  # more than the program keeps before it has to hold
WANT_LONG = [0x1A0, 0x103, 0x100, 0x100] + [0x100 | i ^ 0x5A for i in range(230)]


def play(job):
    khz, kbit, words, want, slow = job
    mem = Memory(khz, kbit, {(3, 2)} if words == BAD else ())

    def script(h):
        for i, w in enumerate(words):
            if slow and i % 4 == 2:
                while len(h.words) < i - 1:
                    yield
                yield from h.pause(int(slow * khz / 1000))
            yield from h.push(w)
    host = bench.Host(script, 0, 100)
    scope = bench.Scope(mem, host)
    bench.simulate(bench.image("unio.asm", {"CLK_KHZ": khz, "BIT_KHZ": kbit}), scope, host,
                   int((3500 + len(words) * 11000 / kbit + 1300 * (words == BAD) * 4 + len(words) * slow / 3) * khz / 1000))
    good = [w & 0x3FF for w in host.words] == [w if w >> 8 != 0 or w == 0xA1 else w for w in want]
    return [f"{'ok ' if good else 'BAD'} {khz} kHz, {kbit} kbit/s{', a slow host' if slow else ''}: {len(host.words)} words",
            *([] if good else [" ".join(f"{w:03X}" for w in host.words), " ".join(f"{w:03X}" for w in want)]), *map(str, mem.log)]


JOBS = [(25000, 50, FIRST, WANT, 0), (25000, 50, BAD, WANT_BAD, 0), (25000, 50, FIRST, WANT, 300), (33333, 50, FIRST, WANT, 0), (25000, 100, FIRST, WANT, 150),
        (25000, 100, BAD, WANT_BAD, 0), (50000, 50, FIRST, WANT, 0), (33333, 37, FIRST, WANT, 0), (25000, 100, LONG, WANT_LONG, 0)]
if __name__ == "__main__":
    with ProcessPoolExecutor(9) as pool:
        for r in pool.map(play, JOBS):
            print("\n   ".join(r))
