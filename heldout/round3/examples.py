"""Recompute the worked examples of the briefs and look for each in its brief: python heldout/round3/examples.py"""
from pathlib import Path

BRIEFS = Path(__file__).resolve().parent / "briefs"


def crc(bits, poly, reg, width):
    for b in bits:
        top = (reg >> (width - 1)) & 1
        reg = (reg << 1) & ((1 << width) - 1)
        if top ^ b:
            reg ^= poly
    return reg


def msb(data):
    return [(v >> k) & 1 for v in data for k in range(7, -1, -1)]


def lsb(data, n=8):
    return [(v >> k) & 1 for v in data for k in range(n)]


def rev(v, n=8):
    return int(f"{v:0{n}b}"[::-1], 2)


def sht(status, data):
    return rev(crc(msb(data), 0x31, rev(status & 15) & 0xF0, 8))


def opentherm(kind, item, value):
    w = kind << 28 | item << 16 | value
    return w | (bin(w).count("1") & 1) << 31


def mfm_spacing(byte, prev, missing=None):
    """Spacings, in us, between the transitions of a byte that follows a bit `prev` (cells of 2 us)."""
    at, last = [], prev
    for k, b in enumerate(msb([byte])):
        if not b and not last and k != missing:
            at.append(2 * k)
        if b:
            at.append(2 * k + 1)
        last = b
    return at


def nfca(data, short):
    """Pauses, in bits from the start of the frame."""
    bits = lsb(data, 7) if short else [x for v in data for x in lsb([v]) + [1 ^ bin(v).count("1") & 1]]
    at, last = [0.0], 0
    for k, b in enumerate(bits + [0], 1):
        if b:
            at.append(k + 0.5)
        elif not last:
            at.append(float(k))
        last = b
    return at


def ltc(h, m, s, f):
    w = f % 10 | f // 10 << 8 | s % 10 << 16 | s // 10 << 24
    return w, m % 10 | m // 10 << 8 | h % 10 << 16 | h // 10 << 24


def main():
    found = []

    def look(name, *texts):
        page = " ".join((BRIEFS / f"{name}.md").read_text(encoding="utf-8").split())
        for t in texts:
            assert t in page, f"{name}: {t!r} is not in the brief"
            found.append(t)

    look("sht1x", f"CRC `{sht(0, [0x05, 0x09, 0x31]):02X}`", f"CRC `{sht(1, [0x07, 0x01]):02X}`")
    look("opentherm", *(f"`{opentherm(*x):08X}`" for x in (
        (0, 25, 0), (4, 25, 0x3480), (0, 0, 0x0300), (4, 0, 0x0302), (0, 26, 0), (7, 26, 0))))
    look("adb", f"`{2 << 4 | 0xC:02X}`", f"`{3 << 4 | 0xF:02X}`", f"`{3 << 4 | 0xB:02X}`")
    look("ds1302", f"`{0xC0 | 3 << 1:02X}`", f"`{0xC0 | 3 << 1 | 1:02X}`")
    look("c2", " ".join(map(str, lsb([0xB4]))), f"takes {1 + 2 + 2 + 3 + 8 + 1} strobes")
    b = "".join(map(str, msb([0x15, 0x8B])))
    look("sbw", " ".join(b[k:k + 4] for k in range(0, 16, 4)))
    look("unio", ", ".join("up" if x else "down" for x in msb([0x55])))
    look("zxtape", f"the parity `{0xFF ^ 0x01:02X}`")
    look("ltc", "`{:08X}` and `{:08X}`".format(*ltc(1, 23, 45, 12)))
    c = crc(msb([0xA1] * 3 + [0xFE, 0, 0, 1, 2]), 0x1021, 0xFFFF, 16)
    look("mfm", f"CRC `{c >> 8:02X} {c & 255:02X}`")
    at = mfm_spacing(0xA1, 0)
    star = mfm_spacing(0xA1, 0, 5)
    look("mfm", "transitions {}, {}, {} and {} µs apart".format(*(y - x for x, y in zip(star, star[1:]))),
         "would give {}, {}, {}, {} and {}".format(*(y - x for x, y in zip(at, at[1:]))))
    look("nfca", "26` as a short frame", ", ".join(f"{x:g}" for x in nfca([0x26], True)).rsplit(", ", 1)[0])
    for d, t in (([0, 0], "A0 1E"), ([0x12, 0x34], "26 CF")):
        c = rev(crc(lsb(d), 0x1021, rev(0x6363, 16), 16), 16)
        assert f"{c & 255:02X} {c >> 8:02X}" == t, (d, hex(c))
        look("nfca", f"`{t}`")
    print(f"{len(found)} values recomputed and found in the briefs")


if __name__ == "__main__":
    main()
