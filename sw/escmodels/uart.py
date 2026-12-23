"""UART models: a receiver that decodes and checks frames, and a transmitter.

Start-stop timing is ITU-T V.14 (03/93, in force): a sender's character rate within +1% to
-2.5% of nominal (the basic range, 3 a) or +2.3% to -2.5% (extended, 3 b); one start unit,
the data units and a stop element of at least one unit, characters back to back or with any
added stop element between them (4); start and data elements of the same nominal length,
and a receiver behind a converter given stop elements up to 12.5% (basic) or 25% (extended)
short (7.2)."""

from __future__ import annotations

from .board import Device

TABLES = {"basic": (-0.025, 0.01), "extended": (-0.025, 0.023)}


class UartRx(Device):
    """Decodes 8N1 frames on `pin` (idle high). Samples each bit at its centre,
    measured from the observed falling edge of the start bit.

    With `table` ("basic", the default, or "extended"; None for none) it also holds the
    sender to V.14: the rate from each character's edges (the element length from its last
    edge up to the stop element, so the edges' quantisation is allowed for) inside the
    table's range, every edge at a whole number of elements, the stop element at least
    one element long before the next start, and no low shorter than half an element between
    characters. `quantum` is how finely the sender's edges are
    known, in ticks: 1 for a sender on the same clock, a capture's sample period for a
    recording replayed at a finer tick; an edge may be half a quantum more than that off."""

    def __init__(self, pin: int, ticks_per_bit: float, table: str | None = "basic",
                 quantum: float = 1.0):
        self.pin, self.tpb, self.q = pin, ticks_per_bit, quantum
        self.range = TABLES[table] if table else None
        self.bytes: list[int] = []
        self.framing_errors: list[int] = []
        self.violations: list[str] = []
        self.rates: list[float] = []
        self._start = None
        self._prev = 1
        self._seen_idle = False
        self._edges: list[int] = []
        self._last = None                 # (start, element) of the character before

    def _judge(self, t0):
        """The character from t0: rate and edge positions (V.14 3, 7.2)."""
        pos = [(round((e - t0) / self.tpb), e - t0) for e in self._edges]
        pos = [(m, d) for m, d in pos if 1 <= m <= 9]
        if not pos:
            return self.tpb
        m, d = max(pos)
        el = d / m
        if self.range is None:
            return el
        q = self.q
        lo, hi = self.tpb / ((d + q) / m) - 1, self.tpb / max((d - q) / m, 1e-9) - 1
        self.rates.append(self.tpb / el - 1)
        if hi < self.range[0] or lo > self.range[1]:
            self.violations.append(f"t={t0}: rate {100 * (self.tpb / el - 1):+.2f}% outside "
                                   f"{100 * self.range[1]:+.1f}% / {100 * self.range[0]:+.1f}% "
                                   f"(V.14 3)")
        for mm, dd in pos:
            if abs(dd - mm * el) > 1.5 * q:
                self.violations.append(f"t={t0}: edge {mm} at {dd} ticks, not {mm} x {el:.2f} "
                                       f"(elements of one length, V.14 7.2)")
        return el

    def step(self, t, bus):
        lvl = (bus >> self.pin) & 1
        if not self._seen_idle:
            self._seen_idle = lvl == 1   # ignore the undriven/low line before idle
        elif self._start is None:
            if self._prev == 1 and lvl == 0:
                self._start = t
                self._edges = []
                if self._last is not None and self.range is not None:
                    t0, el = self._last
                    stop = t - (t0 + 9 * el)
                    if stop < el - self.q:
                        self.violations.append(f"t={t}: stop element {stop:.1f} ticks, under one "
                                               f"element of {el:.1f} (V.14 4)")
                self._last = None
        else:
            if lvl != self._prev:
                self._edges.append(t)
            k = (t - self._start) / self.tpb   # bit position
            idx = int(k)
            # sample once, at the first tick past the centre of each bit
            centre = self._start + (idx + 0.5) * self.tpb
            if centre <= t < centre + 1:
                if idx == 0 and lvl != 0:
                    if self.range is not None:
                        self.violations.append(f"t={self._start}: a low of under half an element between "
                                               "characters (V.14 4: a start element or stop polarity)")
                    self._start = None          # a glitch, not a start bit
                elif 1 <= idx <= 8:
                    self._acc = (getattr(self, "_acc", 0) >> 1) | (lvl << 7)
                elif idx == 9:
                    el = self._judge(self._start)
                    if lvl == 1:
                        self.bytes.append(self._acc)
                        self._last = (self._start, el)
                    else:
                        self.framing_errors.append(t)
                    self._acc = 0
                    self._start = None
        self._prev = lvl
        return 0, 0

    def errors(self):
        return [f"UART framing error at t={t}" for t in self.framing_errors] + self.violations


class UartTx(Device):
    """Drives 8N1 frames on `pin` (push-pull from the device side) starting at `start`:
    `ticks_per_bit` (a float: a sender off its nominal rate is a different value), a stop
    element of `stop_bits` elements (under 1 for the shortened stops V.14 7.2 lets a
    converter deliver), then `gap_bits` more of idle."""

    def __init__(self, pin: int, ticks_per_bit: float, data: bytes, start: int = 100,
                 gap_bits: float = 1.0, stop_bits: float = 1.0):
        self.pin, self.tpb = pin, ticks_per_bit
        self.edges: list[tuple[int, int]] = []   # (tick, level) schedule
        t = float(start)
        for b in data:
            bits = [0] + [(b >> i) & 1 for i in range(8)] + [1]
            for bit in bits:
                self.edges.append((round(t), bit))
                t += self.tpb
            t += (stop_bits - 1 + gap_bits) * self.tpb
        self.end = round(t)

    def step(self, t, bus):
        lvl = 1
        for et, bit in self.edges:
            if et > t:
                break
            lvl = bit
        m = 1 << self.pin
        return (0, m) if lvl else (m, 0)
