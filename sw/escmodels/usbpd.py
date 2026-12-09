"""USB Power Delivery receiver for CC at logic level (Release 3.3 v1.0, chapter 5).

Written from the specification's description of the physical layer, not from any firmware:
Biphase Mark Coding at 270 to 330 kbit/s (a transition at every bit boundary, one more in
the middle of a 1); a preamble of 64 alternating bits starting with 0; the SOP ordered set
Sync-1 Sync-1 Sync-1 Sync-2; the header and data objects as 4b5b symbols, each byte least
significant first and each byte's low nibble first, every symbol least significant bit first;
the CRC-32 of IEEE 802.3 over the header and data objects (computed here with zlib, the
reference implementation); and EOP. Table 5.2 gives the 4b5b codes. The ideal transmitter
check uses Tables 5.9 and 5.10 and the midpoint crossing in Figure 5.12. The recording
decoder tolerates skew from the analyser and the missing first edge of the preamble.
"""

from __future__ import annotations

import struct
import zlib

from .board import Board, Device

MIN_RATE, MAX_RATE = 270, 330              # kbit/s, Table 5.9
MAX_DRIFT = 0.0025                         # relative to the last 32 preamble bits
START_DRIVE_US, END_DRIVE_US = 1, 23
MIN_HOLD_LOW_US, MIN_GAP_US = 1, 25
PREAMBLE = [0, 1] * 32

DATA_5B = {0b11110: 0x0, 0b01001: 0x1, 0b10100: 0x2, 0b10101: 0x3, 0b01010: 0x4,
           0b01011: 0x5, 0b01110: 0x6, 0b01111: 0x7, 0b10010: 0x8, 0b10011: 0x9,
           0b10110: 0xA, 0b10111: 0xB, 0b11010: 0xC, 0b11011: 0xD, 0b11100: 0xE,
           0b11101: 0xF}
SYNC1, SYNC2, EOP = 0b11000, 0b10001, 0b01101
SYNC3, RST1, RST2 = 0b00110, 0b00111, 0b11001
ORDERED_SETS = {(SYNC1, SYNC1, SYNC1, SYNC2): "SOP", (SYNC1, SYNC1, SYNC3, SYNC3): "SOP'",
                (SYNC1, SYNC3, SYNC1, SYNC3): "SOP''", (RST1, RST1, RST1, RST2): "Hard Reset",
                (RST1, SYNC1, RST1, SYNC3): "Cable Reset"}


class UsbPdSink(Device):
    def __init__(self, pin: int, tick_ns: float, real_line: bool = False):
        """real_line: for a logic analyser recording of a real CC wire, tell half bits from
        whole bits at 3/4 of a nominal UI (2.5 us) instead of the narrow windows that judge
        the chip's own output, since sampling moves every edge by up to one sample; lock on
        wherever the burst starts; accept a preamble of 32 or more alternating bits ending in
        a 1 (a receiver locks on during it; the first bit can merge into the idle line); and
        count the ordered sets other than SOP (`other`) and bursts of under 20 edges, which
        are the CC level changing, not messages (`line_events`); and take out a skew between
        rising and falling edges (a threshold offset), measured from BMC's DC balance over
        the burst. The bit rate is still checked over each message."""
        self.pin, self.tick, self.real_line = pin, tick_ns, real_line
        self.other: dict[str, int] = {}             # real_line: SOP', SOP'', resets seen
        self.line_events = 0                         # real_line: bursts of under 20 edges
        self.levels: list[int] = []
        self.driven: list[bool] = []
        self.messages: list[dict] = []
        self.violations: list[str] = []
        self._last_end = None

    def step(self, t, bus, *, driven=None):
        self.levels.append((bus >> self.pin) & 1)
        if driven is not None:
            self.driven.append(driven)
        return 0, 0

    def _us(self, ticks):
        return ticks * self.tick / 1000.0

    def finish(self):
        if self.driven:
            self._finish_driven()
            return
        lv = self.levels
        edges = [t for t in range(1, len(lv)) if lv[t] != lv[t - 1]]
        # messages are separated by idle time far longer than a bit (> 20 us)
        bursts, cur = [], []
        for e in edges:
            if cur and self._us(e - cur[-1]) > 20:
                bursts.append(cur)
                cur = []
            cur.append(e)
        if cur:
            bursts.append(cur)
        for b in bursts:
            self._message(b)

    def _finish_driven(self):
        changes = [t for t, (a, b) in enumerate(zip([False] + self.driven, self.driven))
                   if a != b]
        if self.driven[-1]:
            self.violations.append("CC driver still enabled at end of capture")
            changes.append(len(self.driven))
        for on, off in zip(changes[::2], changes[1::2]):
            edges = [t for t in range(on + 1, off) if self.levels[t] != self.levels[t - 1]]
            if self.levels[on] or not edges:
                self.violations.append(f"t={on}: preamble must start low")
                continue
            self._message(edges, (on, off))

    def _bits(self, ivs):
        # These windows classify intervals. The ideal-output check measures the BMC
        # midpoint and the 32-bit rate separately after decoding.
        half = lambda x: 0.8 <= x < 2.5
        whole = lambda x: 2.5 <= x < 5.0
        bits, i, uis = [], 0, []
        while i < len(ivs):
            if half(ivs[i]) and i + 1 < len(ivs) and half(ivs[i + 1]):
                bits.append(1)
                uis.append(ivs[i] + ivs[i + 1])
                i += 2
            elif whole(ivs[i]):
                bits.append(0)
                uis.append(ivs[i])
                i += 1
            else:
                break                                   # the end: hold low, then idle
        if self.real_line and i == len(ivs) and ivs:
            # A logic analyser can miss the trailing EOP edge at the idle crossing.
            bits.append(0)
        return bits, uis

    @staticmethod
    def _sets(bits):
        """(index, name) of the first ordered set in bits (SOP, or with real_line the others)."""
        def sym(k):
            return sum(bits[k + j] << j for j in range(5)) if k + 5 <= len(bits) else None
        for k in range(len(bits) - 19):
            four = (sym(k), sym(k + 5), sym(k + 10), sym(k + 15))
            if four in ORDERED_SETS:
                return k, ORDERED_SETS[four]
        return None, None

    def _message(self, edges, drive=None):
        if self.real_line and len(edges) < 20:          # a CC level change, not a message
            self.line_events += 1
            return
        if not self.real_line and self.levels[edges[0]]:
            # A low idle hides the first transition. Bit 1 starts high and has a
            # midpoint edge, so its two intervals give the length of the opening bit.
            if len(edges) < 3 or not all(0.8 <= self._us(dt) < 2.5 for dt in (
                edges[1] - edges[0], edges[2] - edges[1],
            )):
                self.violations.append("preamble must start with a low zero bit")
                return
            edges = [2 * edges[0] - edges[2]] + edges
        ivs = [self._us(b - a) for a, b in zip(edges, edges[1:])]
        if self.real_line and ivs:
            # a threshold offset on a slow CC edge moves every rising edge one way and every
            # falling edge the other: high levels all short by 2s, low levels long by 2s (one
            # ZY12PDS capture: 0.67 us, a fifth of a UI). BMC is DC balanced, so over a burst
            # the high and the low levels last as long: the skew is what makes them differ.
            hi = [k for k in range(len(ivs)) if self.levels[edges[k]]]
            lo = [k for k in range(len(ivs)) if not self.levels[edges[k]]]
            s = (sum(ivs[k] for k in lo) - sum(ivs[k] for k in hi)) / len(ivs)
            ivs = [v + s if self.levels[edges[k]] else v - s for k, v in enumerate(ivs)]
        # real_line: a receiver locks on wherever the recording's burst starts (an edge of
        # the driver turning on, or the middle of a bit): try the first edges as the start
        bits, uis, start, kind = [], [], None, None
        for off in (range(min(6, len(ivs))) if self.real_line else (0,)):
            bits, uis = self._bits(ivs[off:])
            start, kind = self._sets(bits)
            if start is not None:
                break
        if self.real_line and uis:
            rate = 1e3 / (sum(uis) / len(uis))
            if not MIN_RATE <= rate <= MAX_RATE:
                self.violations.append(f"bit rate {rate:.1f} kbit/s")

        def sym(k):
            return sum(bits[k + j] << j for j in range(5)) if k + 5 <= len(bits) else None

        if start is None or (kind != "SOP" and not self.real_line):
            self.violations.append(f"no SOP in {len(bits)} bits")
            return
        if kind != "SOP":                               # SOP', SOP'', resets: counted
            self.other[kind] = self.other.get(kind, 0) + 1
            if kind in ("Hard Reset", "Cable Reset"):
                return
        pre = bits[:start]
        if self.real_line:
            if len(pre) < 32 or pre[-1] != 1 or any(a == b for a, b in zip(pre, pre[1:])):
                self.violations.append(f"preamble of {len(pre)} bits: {pre[:8]}...")
        elif pre != PREAMBLE:
            self.violations.append(f"preamble of {len(pre)} bits: {pre[:8]}...")
        k = start + 20

        def value(nibbles):
            nonlocal k
            v = 0
            for n in range(nibbles):
                s = sym(k)
                if s not in DATA_5B:
                    raise ValueError(f"symbol {s} at bit {k}")
                v |= DATA_5B[s] << (4 * n)
                k += 5
            return v

        try:
            header = value(4)
            n = (header >> 12) & 7
            data = [value(8) for _ in range(n)]
            crc = value(8)
        except ValueError as e:
            self.violations.append(str(e))
            return
        eop = sym(k) == EOP
        want = zlib.crc32(struct.pack("<H" + "I" * n, header, *data))
        self.messages.append({"header": header, "data": data, "crc": crc, "crc_ok": crc == want,
                              "eop": eop, "eop_end": k + 5, "bits": len(bits)})
        if not eop:
            self.violations.append("no EOP with a trailing edge")
        elif not self.real_line and pre == PREAMBLE:
            self._check_transmit(bits[:k + 5], edges, drive)
        if crc != want:
            self.violations.append(f"CRC {crc:08x}, want {want:08x}")

    def _check_transmit(self, bits, edges, drive):
        boundary = [edges[0]]
        i = 0
        bad_midpoint = False
        for bit in bits:
            end = edges[i + 1 + bit]
            if bit:
                fraction = (edges[i + 1] - edges[i]) / (end - edges[i])
                bad_midpoint |= not 0.485 <= fraction <= 0.515
            boundary.append(end)
            i += 1 + bit
        if bad_midpoint:
            self.violations.append("BMC midpoint outside 48.5–51.5% of the bit")

        spans = [b - a for a, b in zip(boundary, boundary[32:])]
        rates = [32e3 / self._us(span) for span in spans]
        ref_span = spans[32]                            # last 32 bits of the preamble
        if any(rate < MIN_RATE - 1e-9 or rate > MAX_RATE + 1e-9 for rate in rates):
            self.violations.append(f"bit rate {min(rates):.3f}–{max(rates):.3f} kbit/s")
        if any(abs(ref_span - span) >= MAX_DRIFT * span for span in spans):
            self.violations.append("bit rate drift reaches 0.25%")

        start, end = boundary[0], boundary[-1]
        if self._last_end is not None and self._us(start - self._last_end) < MIN_GAP_US:
            self.violations.append("inter-frame gap below 25 us")
        self._last_end = end
        fall = end
        if self.levels[end]:
            if len(edges) != i + 2:
                self.violations.append("expected a falling edge after the high EOP tail")
                return
            fall = edges[-1]
            if abs((fall - end) - ref_span / 32) > 1:
                self.violations.append("EOP high tail must last one bit")
        elif len(edges) != i + 1:
            self.violations.append("extra transitions after EOP")
        if drive is not None:
            on, off = drive
            if abs(self._us(start - on)) > START_DRIVE_US:
                self.violations.append("driver enabled more than 1 us from preamble start")
            if self._us(off - fall) < MIN_HOLD_LOW_US:
                self.violations.append("driver held low less than 1 us after EOP")
            if self._us(off - end) > END_DRIVE_US:
                self.violations.append("driver released more than 23 us after EOP")


class UsbPdBoard(Board):
    """Time the transmitter's CC level and output enable on the same tick."""

    def __init__(self, sink: UsbPdSink, *devices: Device):
        super().__init__(*devices, pullups=0)
        self.sink = sink

    def __call__(self, t: int, uio_out: int, uio_oe: int) -> int:
        level = super().__call__(t, uio_out, uio_oe)
        if t >= 0:
            self.sink.step(t, level, driven=bool(uio_oe & (1 << self.sink.pin)))
        return level
