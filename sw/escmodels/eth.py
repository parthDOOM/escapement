"""Digital 10BASE-T models from IEEE Std 802.3-2012, clauses 3, 4, 7 and 14.

`EthTxMonitor` checks the two transmit pins. The link pulse and TP_IDL checks use ideal
pin levels. The loaded analogue voltage templates are Figures 14-11 and 14-13.

`EthSource` plays 802.3 frames on one pin: preamble (seven 0x55), SFD (0xD5), the frame,
its CRC-32 frame check sequence, then TP_IDL (the line held high). Bits go least
significant first, each as two Manchester cells: a 1 is low then high (the level after
the mid-bit edge is the bit), a 0 high then low. Between frames the comparator reads 1
(it is biased toward TP_IDL's level, so the idle line and link pulses read high).

Edges are placed in continuous time and sampled twice per tick, as the chip samples its
pins: `level(h)` is the pin at half tick h, the core's rising-edge sample in cycle t is
level(2t), and its falling-edge sample in cycle t (project.v pin_h) is level(2t - 1).
`half` is that sample in the form Machine(half=...) and the co-simulation take. The
transmitter's clock may be off by `ppm` and each edge may move by up to `jitter` half
ticks (uniform, seeded): a fixed waveform, so the ISS and RTL twins see the same pins.
"""

from __future__ import annotations

import bisect
import random
import zlib

from .board import Device

PREAMBLE = b"\x55" * 7 + b"\xd5"
BIT_NS = 100
MIN_FRAME_BYTES = 64                            # Table 4-2, including FCS
MIN_FRAME_GAP_BITS = 96
MIN_LINK_IDLE_NS, MAX_LINK_IDLE_NS = 8_000_000, 24_000_000  # 14.2.1.1


def wire_bits(frame: bytes, fcs: bool = True) -> list[int]:
    """The bits on the wire for one frame, in order: preamble, SFD, frame, FCS."""
    data = PREAMBLE + frame + (zlib.crc32(frame).to_bytes(4, "little") if fcs else b"")
    return [(b >> i) & 1 for b in data for i in range(8)]


class EthTxMonitor(Device):
    """Check full packets and normal link pulses on a digital differential pair.

    The board pulls both pins high when they are released. The firmware drives a nominal
    100 ns link pulse, with no Manchester data during that pulse. The comparator bias and
    the analogue envelope at the transformer are outside this model.
    """

    def __init__(self, tdp: int = 0, tdn: int = 1, tick_ns: float = 25):
        self.tdp, self.tdn = tdp, tdn
        self.tick_ns = tick_ns
        if tick_ns <= 0:
            raise ValueError("tick_ns must be positive")
        self.half = round(BIT_NS / (2 * tick_ns))
        if self.half < 1 or not (BIT_NS / (2 * self.half * 1.0001)
                                 <= tick_ns <= BIT_NS / (2 * self.half * 0.9999)):
            raise ValueError("monitor needs a whole number of ticks per 10BASE-T half-bit")
        self.frames: list[bytes] = []             # destination address through payload/pad
        self.link_pulses: list[tuple[int, int]] = []  # start and width in ticks
        self.violations: list[str] = []
        self._burst: list[int] = []              # 1 positive, 2 negative, 0 both low
        self._start = 0
        self._last_end: int | None = None
        self._last_frame_end: int | None = None
        self._now = 0

    def step(self, t, bus):
        if t < 0:
            return 0, 0
        self._now = t
        state = ((bus >> self.tdp) & 1) | (((bus >> self.tdn) & 1) << 1)
        if state != 3:
            if not self._burst:
                self._start = t
                if (t - (self._last_end or 0)) * self.tick_ns > MAX_LINK_IDLE_NS:
                    self.violations.append(f"t={t}: 10BASE-T idle exceeded 24 ms")
            self._burst.append(state)
        elif self._burst:
            self._finish(t)
            self._last_end = t
            self._burst.clear()
        return 0, 0

    def _finish(self, t: int) -> None:
        half = self.half
        if all(s == 1 for s in self._burst):
            width = t - self._start
            self.link_pulses.append((self._start, width))
            if width != 2 * half:
                self.violations.append(f"t={t}: link pulse width {width} ticks, expected {2 * half}")
            if (self._last_end is not None
                    and (self._start - self._last_end) * self.tick_ns < MIN_LINK_IDLE_NS):
                self.violations.append(f"t={t}: link pulse after less than 8 ms of silence")
            return

        positive, negative = [1] * half, [2] * half
        bits, pos = [], 0
        while pos + 2 * half <= len(self._burst):
            first = self._burst[pos:pos + half]
            second = self._burst[pos + half:pos + 2 * half]
            if first == positive and second == negative:
                bits.append(0)
            elif first == negative and second == positive:
                bits.append(1)
            else:
                break
            pos += 2 * half

        if self._last_frame_end is not None:
            gap = (self._start - self._last_frame_end) / (2 * half)
            if gap < MIN_FRAME_GAP_BITS:
                self.violations.append(f"t={self._start}: interpacket gap {gap:g} bits below 96")
        self._last_frame_end = self._start + pos
        # A final 1 went positive at its centre. A final 0 goes positive at its end.
        high = len(self._burst) - pos + (half if bits and bits[-1] else 0)
        if (not bits or not all(s == 1 for s in self._burst[pos:])
                or not 5 * half <= high <= 9 * half):
            self.violations.append(f"t={t}: invalid Manchester cells or TP_IDL ({high} ticks high)")
        if len(bits) % 8:
            self.violations.append(f"t={t}: frame has a partial octet")
            return
        data = bytes(sum(bit << j for j, bit in enumerate(bits[i:i + 8]))
                     for i in range(0, len(bits), 8))
        if not data.startswith(PREAMBLE):
            self.violations.append(f"t={t}: bad preamble or SFD")
            return
        frame, fcs = data[len(PREAMBLE):-4], data[-4:]
        self.frames.append(frame)
        if len(frame) + 4 < MIN_FRAME_BYTES:
            self.violations.append(f"t={t}: frame below the 64-byte minimum")
        if fcs != zlib.crc32(frame).to_bytes(4, "little"):
            self.violations.append(f"t={t}: bad frame check sequence")

    def errors(self) -> list[str]:
        """Report violations in a capture ending at the most recent sample."""
        if self._burst:
            return self.violations + [f"t={self._now}: unfinished transmit burst at {self._start}"]
        if (self._now - (self._last_end or 0)) * self.tick_ns > MAX_LINK_IDLE_NS:
            return self.violations + [f"t={self._now}: 10BASE-T idle exceeded 24 ms"]
        return list(self.violations)


class EthSource(Device):
    """Plays `frames`, a list of (start tick, wire bits), on `pin`; `bit_ht` is the bit
    time in half ticks (10 at 50 MHz: 100 ns)."""

    def __init__(self, pin: int, frames: list[tuple[int, list[int]]], bit_ht: float,
                 ppm: float = 0.0, jitter: float = 0.0, seed: int = 1, tp_idl: float = 3.0):
        self.pin = pin
        rng = random.Random(seed)
        cell = bit_ht * (1 + ppm * 1e-6) / 2
        times, levels = [], []           # an edge at half tick times[i] makes the pin levels[i]
        self.end = 0.0
        for t0, bits in sorted(frames):
            cells = [c for b in bits for c in (1 - b, b)]
            h0 = 2 * t0
            lv = 1                       # idle
            for i, c in enumerate(cells):
                if c != lv:
                    at = h0 + i * cell
                    if i:                # (the frame's first edge is its start: no jitter)
                        at += rng.uniform(-jitter, jitter)
                    times.append(at)
                    levels.append(c)
                    lv = c
            if lv != 1:                  # TP_IDL: back to high at the end of the last bit
                times.append(h0 + len(cells) * cell)
                levels.append(1)
            self.end = h0 + (len(cells) + 2 * tp_idl) * cell
        order = sorted(range(len(times)), key=times.__getitem__)
        self._t = [times[i] for i in order]
        self._v = [levels[i] for i in order]

    def level(self, h: float) -> int:
        """The pin at half tick h: the last edge at or before h, else idle (1)."""
        i = bisect.bisect_right(self._t, h)
        return self._v[i - 1] if i else 1

    def step(self, t, bus):
        return ((1 << self.pin) if t >= 0 and self.level(2 * t) == 0 else 0), 0

    def half(self, t: int, before: int, during: int) -> int:
        """Machine.half: this pin at the falling edge in cycle t, the other pins as they
        were in cycle t - 1 (they change after that edge, as every bench drives them)."""
        if t <= 0:
            return before
        m = 1 << self.pin
        return (before & ~m) | (self.level(2 * t - 1) << self.pin)
