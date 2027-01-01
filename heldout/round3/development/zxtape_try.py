"""What `zxtape.asm` was tried with while it was written: python heldout/round3/development/zxtape_try.py

It records the pin and then loads the recording as the Spectrum's ROM does: pilot pulses, a short one, then two pulses a bit,
told apart by their sum. It shares no code with the checker but `bench.py`. Each edge is also compared with exact fractions."""
import sys
from concurrent.futures import ProcessPoolExecutor
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "judges"))
import bench  # noqa: E402


def load(edges, t_state):
    """[(pilot pulses, sync pulses in T, bytes, pulses over, the worst edge in ticks)]"""
    out, i = [], 0
    while i < len(edges) - 1:
        start, ps = i, []
        while i < len(edges) - 1 and edges[i + 1] - edges[i] < 2500 * t_state:
            ps.append(edges[i + 1] - edges[i])
            i += 1
        i += 1
        n = 0
        while n < len(ps) and ps[n] > 1900 * t_state:
            n += 1
        rest = ps[n + 2:]
        bits = [int(a + b > 2565 * t_state) for a, b in zip(rest[::2], rest[1::2])]
        data = [int("".join(map(str, bits[k:k + 8])), 2) for k in range(0, len(bits) - 7, 8)]
        at, worst = Fraction(0), 0
        for k, want in enumerate([0] + [2168] * n + [667, 735] + [855 * (1 + b) for b in bits for _ in (0, 1)]):
            at += want * t_state
            if start + k < len(edges):
                worst = max(worst, abs(edges[start + k] - edges[start] - at))
        out.append((n, [round(float(p / t_state)) for p in ps[n:n + 2]], [f"{x:02X}" for x in data], len(rest) % 16, round(float(worst), 2)))
    return out


def block(data, gaps=None):
    """Words, each with the us our host lets pass before it."""
    return [(b | (i == 0) << 8 | (i == len(data) - 1) << 9, (gaps or {}).get(i, 0)) for i, b in enumerate(data)]


def play(job):
    what, khz, equ, words, ms = job

    def script(h):
        yield from h.pause(khz // 20)
        for w, us in words:
            yield from h.pause(us * khz // 1000)
            yield from h.push(w)
    host = bench.Host(script, 0, 100)
    scope = bench.Scope(host)
    bench.simulate(bench.image("zxtape.asm", {"CLK_KHZ": khz, **equ}), scope, host, int(ms * khz))
    edges = [t for t, _ in scope.levels[0][1:] if t > 200]
    return what, load(edges, Fraction(khz, 3500 * equ.get("SPEED", 1))), [f"{w:03X}" for w in host.words]


ROM = [0x00, 0x03, *b"ROM       ", 0x02, 0x00, 0x00, 0x00, 0x00, 0x80]
JOBS = [("the worked example and a block of one byte", 25000, dict(SPEED=10, PILOT=12), block([0xFF, 1]) + block([0xA7]), 9),
        ("the FAQ's header, parity F1, and its data, parity A3", 33333, dict(SPEED=10, PILOT=12), block(ROM) + block([0xFF, 0xF3, 0xAF]), 16),
        ("late in the third byte, then a whole block", 25000, dict(SPEED=10, PILOT=12), block([0xFF, 2, 3, 4], {2: 5000}) + block([0x55, 0xAA]), 14),
        ("the whole pilot of a data block, 3223", 25000, dict(SPEED=50), block([0xFF, 1]), 42),
        ("the whole pilot of a header block, 8063", 25000, dict(SPEED=50), block([0x10, 0]), 103),
        ("bytes without a mark", 50000, dict(SPEED=10, PILOT=4), [(0x12, 0), (0x234, 0)] + block([0x80, 0x01]), 6),
        ("the speed of a real tape", 25000, dict(PILOT=3), block([0xFF, 1]), 32)]
if __name__ == "__main__":
    with ProcessPoolExecutor(7) as pool:
        for what, blocks, told in pool.map(play, JOBS):
            print(what, *(f"   {b}" for b in blocks), f"   host: {told}", sep="\n")
