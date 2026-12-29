"""What the four chips are fed: one input word per step, bit i for input i of `chip.inputs`.

A step is one clock edge (hc595: one change of its pins). Every list starts with a reset and is
the same for the same seed. The words are what the outside world drives; on an open-drain or
two-way pin the chip's own level is added by whoever runs the list.
"""

from __future__ import annotations

import random


def hc595(seed: int, n: int) -> list[int]:
    """SCLR_n, SER, RCK, SRCK, G: bytes shifted and latched, then pins that change at random."""
    r = random.Random(seed)
    CLR, SER, RCK, SRCK, G = 1, 2, 4, 8, 16
    v = 0
    out = [0, 0]

    def put(mask, on):
        nonlocal v
        v = v | mask if on else v & ~mask
        out.append(v)
    put(CLR, 1)
    while len(out) < n // 2:
        for b in range(r.choice((8, 8, 8, 16, r.randrange(1, 12)))):
            put(SER, r.getrandbits(1))
            put(SRCK, 1)
            put(SRCK, 0)
        put(RCK, 1)
        put(RCK, 0)
        if r.random() < 0.3:
            put(G, r.getrandbits(1))
        if r.random() < 0.15:
            put(CLR, 0)
            if r.random() < 0.5:                 # clocks during a clear do nothing
                put(SRCK, 1)
                put(SRCK, 0)
            put(CLR, 1)
    while len(out) < n:
        w = r.getrandbits(5) | (CLR if r.random() < 0.8 else 0)
        if w != v:
            v = w
            out.append(v)
    return out[:n]


def rc5_frame(control: int, address: int, command: int, start: int = 1) -> list[int]:
    """A frame as the receiver takes it, one sample a bit. It counts 13 samples from the first 1:
    the second start bit, the control bit, five of address and six of command. With both start
    bits in the line (start=2) it reads everything one bit early, like the original."""
    v = 3 << 12 | control << 11 | address << 6 | command
    return [v >> i & 1 for i in reversed(range(12 + start))]


def rc5(seed: int, n: int) -> list[int]:
    """clock (0 here), reset, infrared: frames with volume up and down, others, and noise."""
    r = random.Random(seed)
    out = [2, 2]
    control = 0
    while len(out) < n:
        control ^= r.random() < 0.8              # a held key repeats with the same control bit
        command = r.choice((16, 16, 17, 17, 17, r.getrandbits(6)))
        bits = rc5_frame(control, r.getrandbits(5), command, r.choice((1, 1, 1, 2)))
        if r.random() < 0.1:
            bits = [r.getrandbits(1) for _ in range(r.randrange(1, 40))]
        out += [b << 2 for b in bits] + [0] * r.choice((0, 1, 2, 5, 20))
        if r.random() < 0.03:
            out += [2 | r.getrandbits(1) << 2] * r.randrange(1, 4)
    return out[:n]


def spi_pwm(seed: int, n: int) -> list[int]:
    """clock (0 here), reset, SCLK, CS_n, MOSI: writes and reads of the seven levels."""
    r = random.Random(seed)
    RST, SCK, CS, MO = 2, 4, 8, 16
    out = [RST | CS] * 2

    def byte(v, half, bits=8):
        for i in range(bits):
            m = MO if v >> (7 - i) & 1 else 0
            out.extend([m] * r.choice(half))
            out.extend([m | SCK] * r.choice(half))
    while len(out) < n:
        half = r.choice(((1,), (1,), (2,), (1, 2, 3)))
        a = r.randrange(8)
        kind = r.random()
        if kind < 0.6:
            byte(0x80 | a, half)
            byte(r.choice((0, 1, 127, 128, 254, 255, r.getrandbits(8))), half)
            if r.random() < 0.5:                 # the chip sends the level back in the next byte
                byte(r.getrandbits(8), half)
        elif kind < 0.9:
            byte(a, half)
            byte(r.getrandbits(8), half)
        else:
            byte(r.getrandbits(8), half, r.randrange(1, 8))          # cut short
        out.extend([0] * r.choice((0, 1)))
        out.extend([CS | (MO if r.random() < 0.5 else 0)] * r.randrange(1, 6))
        if r.random() < 0.4:
            out.extend([CS] * r.randrange(100, 520))                 # PWM alone
        if r.random() < 0.02:
            out.extend([RST | CS] * 2)
    return out[:n]


def i2c_regs(seed: int, n: int) -> list[int]:
    """GPIO, SDA, SCL, two more pins, rst_n: transfers to 0x70, to others, with repeated starts."""
    r = random.Random(seed)
    SDA, SCL, RST = 2, 4, 32
    out: list[int] = []
    side = r.getrandbits(2) << 3 | r.getrandbits(1)

    def put(sda, scl, k):
        out.extend([side | RST | (SDA if sda else 0) | (SCL if scl else 0)] * k)
    out += [SDA | SCL] * 3
    put(1, 1, 12)
    # first every register on purpose: PWM on at three levels, the memory filled and read, the pins read
    t = lambda *a, **k: out.extend(i2c_transfer(0x70, *a, low=10, high=6, **k))      # noqa: E731
    t([8, 0x35, 0x01])
    put(1, 1, 150)
    t([8], read=4)
    t([8, 0x7F])
    put(1, 1, 150)
    t([8, 0x80])
    put(1, 1, 20)
    t([0, *[r.getrandbits(8) for _ in range(8)]])
    t([0], read=8)
    t([9, 0x00])

    def bit(b, q):
        put(b, 0, q)
        put(b, 1, 2 * q)
        put(b, 0, q)

    def byte(v, q, ack=1):
        for i in reversed(range(8)):
            bit(v >> i & 1, q)
        bit(ack, q)
    while len(out) < n:
        q = r.choice((5, 5, 6, 8))               # clocks per quarter bit
        side = r.getrandbits(2) << 3 | r.getrandbits(1)
        put(1, 1, 2 * q)
        put(0, 1, 2 * q)                         # start
        put(0, 0, q)
        mine = r.random() < 0.9
        a = 0x70 if mine else r.getrandbits(7)
        reg = r.choice((*range(8), 8, 8, 9, 9, 10, 11, r.getrandbits(8)))
        byte(a << 1, q)
        byte(reg, q)
        if r.random() < 0.55:
            for _ in range(r.randrange(1, 5)):
                byte(r.choice((0x00, 0xFF, 0x80, 0x81, r.getrandbits(8))), q)
        else:
            put(1, 0, q)                         # repeated start, then read
            put(1, 1, 2 * q)
            put(0, 1, 2 * q)
            put(0, 0, q)
            byte(a << 1 | 1, q)
            k = r.randrange(1, 5)
            for i in range(k):
                byte(0xFF, q, ack=int(i == k - 1))
        put(0, 0, q)
        put(0, 1, 2 * q)
        put(1, 1, 2 * q)                         # stop
        if r.random() < 0.05:
            put(1, 1, 200)
        if r.random() < 0.02:
            out += [SDA | SCL] * 3               # rst_n
    return out[:n]


LISTS = {"hc595": hc595, "rc5": rc5, "spi_pwm": spi_pwm, "i2c_regs": i2c_regs}


# ---- single transfers, as somebody using the chip would make them

def spi_transfer(data: list[int], half: int = 1) -> list[int]:
    """One SPI transfer to spi_pwm (mode 0), `half` clocks a half bit, and a pause after it."""
    out = []
    for v in data:
        for i in reversed(range(8)):
            m = 16 if v >> i & 1 else 0
            out += [m] * half + [m | 4] * half
    return out + [0] * half + [8] * 4


def i2c_transfer(address: int, write: list[int] | None = None, read: int = 0, low: int = 12, high: int = 8) -> list[int]:
    """One I2C transfer to i2c_regs: start, the bytes of `write`, then with `read` a repeated start
    and that many bytes read, stop. `low` and `high` are clocks of the chip in each SCL phase; SDA
    changes in the middle of the low one."""
    up, out = 32 | 1, []

    def put(sda, scl, k):
        out.extend([up | (2 if sda else 0) | (4 if scl else 0)] * k)

    def byte(v, ack):
        for b in [v >> i & 1 for i in reversed(range(8))] + [ack]:
            put(last[0], 0, low // 2)
            put(b, 0, low - low // 2)
            put(b, 1, high)
            last[0] = b
    last = [1]

    def start():
        put(1, 0, low if out else 0)
        put(1, 1, high)
        put(0, 1, high)
        last[0] = 0
    if write is not None:
        start()
        for v in [address << 1, *write]:
            byte(v, 1)
    if read:
        start()
        byte(address << 1 | 1, 1)
        for i in range(read):
            byte(0xFF, int(i == read - 1))
    put(last[0], 0, low // 2)
    put(0, 0, low - low // 2)
    put(0, 1, high)
    put(1, 1, 2 * high)
    return out
