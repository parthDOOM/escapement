# The test data of the ESP32 bench: the same numbers as fw/escbench/logic.h (test_logic.py compares them)
M = 0xFFFFFFFF


def mix(x):
    x = ((x ^ (x >> 16)) * 0x45D9F3B) & M
    x = ((x ^ (x >> 16)) * 0x45D9F3B) & M
    return x ^ (x >> 16)


def rnd(seed, i):
    return mix((seed * 0x9E3779B9 + i) & M)


def byte_at(seed, i):
    return (rnd(seed, i >> 2) >> (8 * (i & 3))) & 255


def frame(seed, i, mixed=False):
    """CAN frame i of a sequence: (identifier, extended, length, bytes 0 to 3, bytes 4 to 7). `mixed` 1: half are extended; 2 to 5: the last two bits of
    the identifier are `mixed` - 2, so that the nodes that send on one bus never share one"""
    a, b, c, e = rnd(seed, 4 * i), rnd(seed, 4 * i + 1), rnd(seed, 4 * i + 2), rnd(seed, 4 * i + 3)
    ext = 1 if mixed == 1 and a >> 31 else 0
    n = ((a >> 11) & 0xFFFF) % 9
    cut = lambda w, k: w & (M << (8 * (4 - k))) & M if k < 4 else w
    return (e & 0x1FFFFFFF if ext else a & 0x7FF if mixed < 2 else a & 0x7FC | mixed - 2, ext, n, cut(b, min(n, 4)) if n else 0, cut(c, n - 4) if n > 4 else 0)


def spi_frame(seed, i):
    """SPI frame i of a sequence that a W25Q flash only reads for: (its bytes, whether /CS stays high, so that nobody may take it)"""
    a, b = rnd(seed, 2 * i), rnd(seed, 2 * i + 1)
    k = a & 7; d = bytearray(4 if k == 0 else 2 if k == 1 else 1 if k == 2 else 5 + (a >> 8 & 63))
    for j in range(1, len(d)): d[j] = byte_at(b, j)
    d[0] = 0x9F if k == 0 else 0x05 if k == 1 else 0x04 if k == 2 else 0x03
    if k > 2: d[1] &= 0x3F
    return bytes(d), a >> 28 == 0
