"""HDLC framing on a bit-synchronous link, written from RFC 1662, "PPP in HDLC-like Framing"
(STD 51, July 1994): the flag 01111110 (3.1), a 0 after every five contiguous 1s (5.2), a
frame ending in more than six 1s or under 4 octets discarded (5.3), flags or at least 15
1s between frames (5.4), octets least significant bit first (5.5), and the 16-bit FCS (3.1,
appendix C): x^16 + x^12 + x^5 + 1 from 0xFFFF, sent complemented, low octet first, leaving
0xF0B8 over a good frame.

The line is a clock and a data wire, each side clocking its own data: the data changes while
the clock is low and is read on its rising edge. RFC 1662 leaves the electrical layer to the
equipment (5.5); this rule, and the rate, are the interface sheet's.

`HdlcTap` reads the chip's sender: on each rising edge of `clk` it takes `data`, and decodes
flags, stuffed 0s, aborts and frames. It checks that the data changes only while the clock is
low, that the clock's periods are the sheet's rate (never faster, 5% slower at most) and its
high and low halves within a tick of each other, and every frame's FCS. `frames` lists each
frame's bytes without its FCS; `aborts` counts the aborted ones; `errors()` lists every
violation.

`HdlcSource` drives the chip's receiver: a clock at `period` ticks (high `duty` of it), and
the data changed `skew` ticks after each falling edge, from a script of (the clock stops, low,
when the script is out)
  ("flags", n)                          n flags
  ("ones", n)                           n 1s (mark idle, or an abort after a frame's bits)
  ("frame", payload, opts)              a frame: its FCS, stuffing and closing flag; opts
                                        "fcs": a wrong FCS, "cut": only the first n bits
                                        (stuffed) and no FCS or flag, "extra": n more 0 bits
                                        before the FCS (not whole octets)
It needs no flag before a frame of its own: the script says where flags go.
"""

from __future__ import annotations

from .board import Device

FLAG = [0, 1, 1, 1, 1, 1, 1, 0]


def fcs16(data: bytes, crc: int = 0xFFFF) -> int:
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0x8408 if crc & 1 else crc >> 1
    return crc


def lsb_bits(data: bytes) -> list[int]:
    return [(b >> i) & 1 for b in data for i in range(8)]


def stuff(bits: list[int]) -> list[int]:
    out, ones = [], 0
    for b in bits:
        out.append(b)
        ones = ones + 1 if b else 0
        if ones == 5:
            out.append(0)
            ones = 0
    return out


def frame_bits(payload: bytes, fcs_wrong: bool = False, cut: int | None = None, extra: int = 0) -> list[int]:
    """A frame's bits on the line after the opening flag: stuffed data and FCS, closing flag."""
    f = fcs16(payload) ^ 0xFFFF
    if fcs_wrong:
        f ^= 0x0001
    bits = lsb_bits(payload) + [0] * extra
    if cut is not None:
        return stuff(bits)[:cut]
    return stuff(bits + lsb_bits(bytes([f & 0xFF, f >> 8]))) + FLAG


class HdlcTap(Device):
    def __init__(self, clk: int, data: int, tick_ns: float, baud: float):
        self.rests(tick_ns, data=(data, 1, 20e6 / baud))      # (a zero run is 5 bits at most)
        self.clk, self.data, self.tick = clk, data, tick_ns
        self.period = 1e9 / baud / tick_ns          # ticks, the sheet's rate
        self.frames: list[bytes] = []
        self.aborts = 0
        self.violations: list[str] = []
        self._prev = None
        self._rise = self._fall = None
        self._ones = 0
        self._bits: list[int] | None = None          # a frame's bits since its flag
        self._last: int | None = None                # the bits since the last flag (window)

    def errors(self) -> list[str]:
        return [f"HDLC: {v}" for v in self.violations[:10]]

    def _bad(self, m):
        if len(self.violations) < 100:
            self.violations.append(m)

    def step(self, t, bus):
        if t < 0:
            return 0, 0
        e = t - 1
        prev, self._prev = self._prev, bus
        if prev is None:
            return 0, 0
        c0, c1 = (prev >> self.clk) & 1, (bus >> self.clk) & 1
        d0, d1 = (prev >> self.data) & 1, (bus >> self.data) & 1
        if d0 != d1 and (c1 == 1 or c0 == 1):
            self._bad(f"t={e}: the data changed while the clock was high (or in its edge)")
        if c0 == 0 and c1 == 1:
            if self._rise is not None:
                p = e - self._rise
                if not self.period - 1 <= p <= 1.05 * self.period + 1:
                    self._bad(f"t={e}: a clock period of {p} ticks, the rate asks for {self.period:.1f}")
                if self._fall is not None and abs((e - self._fall) - (self._fall - self._rise)) > 1:
                    self._bad(f"t={e}: the clock high {self._fall - self._rise} ticks, low {e - self._fall}")
            self._rise = e
            self._bit(d1)
        elif c0 == 1 and c1 == 0:
            self._fall = e
        return 0, 0

    def _bit(self, b):
        if b:
            self._ones += 1
            if self._ones == 7 and self._bits is not None:
                if len(self._bits) > 5:              # bits before these 1s: an abort
                    self.aborts += 1
                self._bits = None                    # (else idle 1s): wait for a flag
            if self._ones <= 5 and self._bits is not None:
                self._bits.append(1)
            return
        ones, self._ones = self._ones, 0
        if ones == 6:                                # a flag
            if self._bits is not None and self._bits[:-6]:   # its own 0 and five 1s went in;
                self._end(self._bits[:-6])           # flags back to back: no frame (3.1)
            self._bits = []
            return
        if ones == 5:
            return                                   # a stuffed 0
        if ones >= 7:
            return
        if self._bits is not None:
            self._bits.append(0)

    def _end(self, bits):
        if len(bits) % 8:
            self._bad(f"a frame of {len(bits)} bits, not whole octets")
            return
        data = bytes(sum(bits[i + k] << k for k in range(8)) for i in range(0, len(bits), 8))
        if len(data) < 4:
            self._bad(f"a frame of {len(data)} octets (4 at least)")
            return
        if fcs16(data) != 0xF0B8:
            self._bad(f"a frame with its FCS wrong: {data.hex()}")
            return
        self.frames.append(data[:-2])


class HdlcSource(Device):
    def __init__(self, clk: int, data: int, period: int, script, duty: float = 0.5, skew: int = 1):
        self.clk, self.data, self.period, self.duty, self.skew = clk, data, period, duty, skew
        bits: list[int] = []
        for item in script:
            if item[0] == "flags":
                bits += FLAG * item[1]
            elif item[0] == "ones":
                bits += [1] * item[1]
            else:
                o = item[2] if len(item) > 2 else {}
                bits += frame_bits(bytes(item[1]), o.get("fcs", False), o.get("cut"), o.get("extra", 0))
        self.bits = bits
        self.end = (len(bits) + 2) * period              # ticks until the script is out

    def step(self, t, bus):
        if t < 0:
            return 0, 0
        k, ph = divmod(t, self.period)
        high = int(self.period * (1 - self.duty))
        clk = 1 if ph >= high and k < len(self.bits) else 0   # low, then high; stops after the script
        i = k if ph >= self.skew else k - 1              # the data changes skew ticks into the low
        d = self.bits[i] if 0 <= i < len(self.bits) else 1
        lo = (0 if clk else 1 << self.clk) | (0 if d else 1 << self.data)
        hi = (1 << self.clk if clk else 0) | (1 << self.data if d else 0)
        return lo, hi


def selftest() -> list[str]:
    """A source wired to a tap: frames with flags between, mark idle, an abort, decode clean;
    a wrong FCS, a frame not whole octets, data changed while the clock is high, a clock too
    fast and a clock high 70% of the time are caught."""
    from .board import Board
    P = 40

    def run(script, **kw):
        src = HdlcSource(0, 1, P, script, **{k: v for k, v in kw.items() if k in ("duty", "skew")})
        tap = HdlcTap(0, 1, 40.0, kw.get("baud", 1e9 / (P * 40.0)))
        b = Board(src, tap)
        for t in range(src.end):
            b(t, 0, 0)
        return tap

    ok_script = [("flags", 2), ("frame", b"\x7e\xff\x03\x00\x21"), ("flags", 1),
                 ("frame", b"\xff\xff\xff\x7d"), ("ones", 16), ("flags", 1),
                 ("frame", b"\x01\x02\x03", {"cut": 20}), ("ones", 8), ("flags", 1),
                 ("frame", b"\x10\x20\x30\x40"), ("flags", 2)]
    bad = []
    t = run(ok_script)
    if t.violations or t.frames != [b"\x7e\xff\x03\x00\x21", b"\xff\xff\xff\x7d", b"\x10\x20\x30\x40"] or t.aborts != 1:
        bad.append(f"clean: {t.violations[:3]} {t.frames} aborts {t.aborts}")
    for name, script, kw in (
            ("a wrong FCS", [("flags", 1), ("frame", b"\x01\x02\x03\x04", {"fcs": True}), ("flags", 1)], {}),
            ("not whole octets", [("flags", 1), ("frame", b"\x01\x02\x03\x04", {"extra": 3}), ("flags", 1)], {}),
            ("data changed while high", [("flags", 1), ("frame", b"\x01\x02\x03\x04"), ("flags", 1)], {"skew": P - 5}),
            ("a clock too fast", [("flags", 1), ("frame", b"\x01\x02\x03\x04"), ("flags", 1)], {"baud": 1e9 / (P * 40.0) / 1.2}),
            ("high 70%", [("flags", 1), ("frame", b"\x01\x02\x03\x04"), ("flags", 1)], {"duty": 0.7})):
        if not run(script, **kw).violations:
            bad.append(f"missed: {name}")
    return bad
