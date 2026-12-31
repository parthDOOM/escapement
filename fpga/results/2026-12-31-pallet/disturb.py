#!/usr/bin/env python3
"""Short lows on Pallet's wire while neither end drives it: what the far end of the bench then reads.

    python disturb.py          # 20 seconds

palletfar.py's own code against the simulated chip, one disturbance a run. Prints the first 20 bits of a damaged frame as the far end
read them, whether its 32 bits and CRC are whole behind them, and whether the chip lost an answer."""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tangprimer25k"))
import palletrehearse as p  # noqa: E402

far, BEATS, AT = p.FAR, 16, 12
far.ptr32 = lambda x: x


class World(p.World):
    lows = ()                                      # (from, to) in ps

    def wire(self):
        v = super().wire()
        return 0 if self.chip_pin is None and not self.sm[1].drives and any(a <= self.now < b for a, b in self.lows) else v


def run(lows):
    w = World()
    w.lows = lows
    c, s, keep = far.table(), [0] * len(far.OUT), [0] * 300
    for v in (62, 0xD555, far.crc16(c, 0) << 16):
        w.sm[1].tx.append(v)
    w.m.host_rx_push(2, far.REF)
    far._play(w, w.second(), BEATS, 2000, 20000, c, far.loads(1), s, [0], keep)
    return w, s, keep


def whole(v, table):
    """The word and its CRC agree, read from bit 16 or 17 on."""
    for extra in (0, 1):
        u = v >> extra
        if not (far.crc16(table, u >> 16 & 0xFFFFFFFF) ^ u >> 48) & (1 << 16 - extra) - 1:
            return True
    return False


def main():
    r, table = random.Random(1), far.table()
    start = run(())[0].starts[AT]
    for name, a, b, widths, n in (("one low, after the answer", 12.7, 14.5, (6, 8, 10, 12), 1), ("one low, after the answer", 12.7, 14.0, (20, 40, 200, 600), 1),
                                  ("two lows, after the answer", 12.7, 14.5, (8, 10, 12), 2), ("one low, just before the answer", 6.0, 7.1, (20, 40, 200), 1)):
        for ns in widths:
            t = start + r.uniform(a, b) * 1e6
            lows = [(t + 150e3 * i, t + 150e3 * i + ns * 1e3) for i in range(n)]
            w, s, keep = run(lows)
            v = keep[1] & 0xFFFFFFFF | (keep[2] & 0xFFFFFFFF) << 32
            read = f"{''.join(str(v >> i & 1) for i in range(20))}, word and CRC {'whole' if whole(v, table) else 'broken'}" if s[1] else "no frame damaged"
            print(f"{name}, {ns} ns: {read}; the chip {'lost an answer' if w.m.tape[0x12] else 'lost none'}", flush=True)


if __name__ == "__main__":
    main()
