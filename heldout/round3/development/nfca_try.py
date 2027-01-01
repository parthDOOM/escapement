"""What `nfca.asm` was tried with while it was written: python heldout/round3/development/nfca_try.py

It records the pin and then reads it as a card does: in each bit it asks whether there is a pause in the first half, in the
second, or none, and takes two bits without one after a 0 for the end. It shares no code with the checker but `bench.py`,
and its CRC comes from a table made with `binascii.crc_hqx` on reversed bits."""
import binascii
import sys
from concurrent.futures import ProcessPoolExecutor
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "judges"))
import bench  # noqa: E402


def turn(x, n=8):
    return int(f"{x:0{n}b}"[::-1], 2)


def crc(data):
    c = turn(binascii.crc_hqx(bytes(turn(b) for b in data), turn(0x6363, 16)), 16)
    return [c & 255, c >> 8]


def read(up, khz):
    """[(us since the last frame began, what was in it, the worst place in ticks, the lengths of its pauses)]"""
    bit, out, i, before = Fraction(128 * khz, 13560), [], 0, None
    while i < len(up):
        s, k, seen, worst, longs = up[i][0], 0, "", 0.0, set()
        while True:
            a, b = s + bit * k - bit / 4, s + bit * k + bit / 4
            half = None
            for h, lo in ((0, a), (1, b)):
                while i < len(up) and lo <= up[i][0] < lo + bit / 2:
                    worst = max(worst, abs(float(up[i][0] - s - bit * k - h * bit / 2)))
                    longs.add(up[i][1] - up[i][0])
                    half = h if half is None else 9
                    i += 1
            seen += {None: ".", 0: "z", 1: "x", 9: "?"}[half]
            k += 1
            if seen.endswith("z.") or seen.endswith(".."):
                break
        data = seen[1:-2].replace("z", "0").replace(".", "0").replace("x", "1")
        if len(data) == 7:
            what = f"short {turn(int(data, 2), 7):02X}"
        else:
            rows = [data[j:j + 9] for j in range(0, len(data), 9)]
            bad = [r for r in rows if len(r) != 9 or r.count("1") % 2 == 0]
            v = [turn(int(r[:8], 2)) for r in rows]
            what = " ".join(f"{x:02X}" for x in v) + ("" if not bad else f" BAD {bad}") + (" +CRC" if len(v) > 2 and crc(v[:-2]) == v[-2:] else "")
        out.append((None if before is None else round(float(s - before) / khz * 1000, 1), what, round(worst, 2), sorted(longs)))
        before = s
    return out


def play(job):
    what, khz, equ, words, ms = job

    def script(h):
        yield from h.pause(khz // 20)
        for w, us in words:
            yield from h.pause(us * khz // 1000)
            yield from h.push(w)
    host = bench.Host(script, 0, 100)
    scope = bench.Scope(host)
    bench.simulate(bench.image("nfca.asm", {"CLK_KHZ": khz, **equ}), scope, host, int(ms * khz))
    ch = [x for x in scope.levels[0][1:] if x[0] > 200]
    return what, read([(t, n) for (t, x), (n, _) in zip(ch, ch[1:]) if x], khz), [f"{w:08X}" for w in host.words]


def frame(data, with_crc=True, late=None):
    k = len(data) - 1
    return [(b | (i == k) << 9 | (i == k and with_crc) << 10, (late or {}).get(i, 0)) for i, b in enumerate(data)]


FEW = [(0x326, 0)] + frame([0, 0]) + frame([0x12, 0x34]) + frame([0x93, 0x20], False) + frame([0x50])
JOBS = [("26, 00 00, 12 34, 93 20 and one byte", 25000, {}, FEW, 4), ("the same at 50 MHz", 50000, {}, FEW, 4), ("the same at 33,333 kHz, 3 us", 33333, dict(PAUSE_NS=3000), FEW, 4),
        ("the same at 20 MHz, 2 us", 20000, dict(PAUSE_NS=2000), FEW, 4),
        ("late with the third byte, then a whole frame", 25000, {}, frame([1, 2, 3, 4], late={2: 700}) + frame([0xA0, 0xFF]), 2.5),
        ("64 bytes and a short frame", 25000, {}, frame([(i * 37) & 255 for i in range(64)]) + [(0x352, 0)], 7)]
if __name__ == "__main__":
    with ProcessPoolExecutor(6) as pool:
        for what, frames, told in pool.map(play, JOBS):
            print(what, *(f"   {f}" for f in frames), f"   host: {told}", sep="\n")
