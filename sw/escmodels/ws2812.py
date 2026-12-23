"""WS2812(B) LED chain input decoder with datasheet timing checks."""

from __future__ import annotations

from .board import Device

# WorldSemi's WS2812B Data Transfer Time tables, ns: (min, max) per code, RES the reset low.
TABLES = {
    # The current datasheet: WS2812B V5 (revision record to V5.0, 2019-03-23), WS2812B-V5W
    # (document V6.1, 2020-07-22) and WS2812B-V6 (V1.1, 2025-10-21) carry the same table.
    "V5": dict(T0H=(220, 380), T1H=(580, 1000), T0L=(580, 1000), T1L=(580, 1000),
               RES=280_000, TBIT=None),
    # The 2013 WS2812B datasheet (no version number): each +/-150 ns, TH + TL 1.25 us
    # +/-600 ns, RES above 50 us.
    "2013": dict(T0H=(250, 550), T1H=(650, 950), T0L=(700, 1000), T1L=(300, 600),
                 RES=50_000, TBIT=(650, 1850)),
}


class Ws2812Decoder(Device):
    """Decodes high-pulse widths on `pin` into bits against `table` (TABLES): a high in the
    T0H window is a 0, in the T1H window a 1, anything else is reported. The low after it
    must be in that code's T0L / T1L window, unless it lasts RES or more, when the chain
    latches the frame; a low that is neither (longer than TL, shorter than RES) is reported.
    (A bit's own TL needs a following bit to end it: the last bit of a frame ends in the
    reset.) A frame counts only once the line has been low for RES after it (`finish()`
    leaves one the run ended on sooner in `unlatched`). `reset_us` may lengthen
    RES (never shorten it below the table's).
    """

    def __init__(self, pin: int, tick_ns: float = 40.0, reset_us: float | None = None,
                 table: str = "V5"):
        self.rests(tick_ns, din=(pin, 0, 50))          # (a low of the reset time latches the colours)
        self.pin, self.tick, self.table = pin, tick_ns, table
        self.lim = TABLES[table]
        res = max(self.lim["RES"], (reset_us or 0) * 1000)
        self.reset_ticks = res / tick_ns
        self.frames: list[list[int]] = []     # each frame: list of 24-bit GRB words
        self.violations: list[str] = []
        self._bits: list[int] = []
        self._prev = None          # first sample only records the level (no edge)
        self._t_rise = self._t_fall = None
        self._code = None          # the code of the last high: 0, 1 or None
        self.unlatched: list[int] = []   # bits the run ended on before RES
        self._t = 0

    def _ns(self, ticks):
        return ticks * self.tick

    def _in(self, name, ns):
        lo, hi = self.lim[name]
        return lo - 1e-6 <= ns <= hi + 1e-6

    def step(self, t, bus):
        self._t = t
        lvl = (bus >> self.pin) & 1
        if self._prev is None:
            self._prev = lvl
            return 0, 0
        if lvl and not self._prev:                      # rising edge
            if self._t_fall is not None:
                low = t - self._t_fall
                if low >= self.reset_ticks:
                    self._latch()
                elif self._code is not None:
                    name = f"T{self._code}L"
                    if not self._in(name, self._ns(low)):
                        self.violations.append(f"t={t}: low {self._ns(low):.0f} ns after a "
                                               f"{self._code}: outside {name} {self.lim[name]} "
                                               f"and short of RES ({self.table})")
                    elif self.lim["TBIT"] and self._t_rise is not None:
                        period = self._ns(t - self._t_rise)
                        lo, hi = self.lim["TBIT"]
                        if not lo <= period <= hi:
                            self.violations.append(f"t={t}: bit period {period:.0f} ns")
            self._t_rise = t
        elif not lvl and self._prev and self._t_rise is not None:   # falling edge
            high = self._ns(t - self._t_rise)
            if self._in("T0H", high):
                self._code = 0
            elif self._in("T1H", high):
                self._code = 1
            else:
                self._code = None
                self.violations.append(f"t={t}: high time {high:.0f} ns is neither T0H "
                                       f"{self.lim['T0H']} nor T1H {self.lim['T1H']} ({self.table})")
            if self._code is not None:
                self._bits.append(self._code)
            self._t_fall = t
        self._prev = lvl
        return 0, 0

    def _latch(self):
        if self._bits:
            words = [int("".join(map(str, self._bits[i:i + 24])), 2)
                     for i in range(0, len(self._bits) - len(self._bits) % 24, 24)]
            if len(self._bits) % 24:
                self.violations.append(f"frame of {len(self._bits)} bits is not a multiple of 24")
            self.frames.append(words)
        self._bits = []

    def finish(self):
        """The run has ended: the bits in hand become a frame only if the line has been low
        for RES since (an LED latches nothing sooner); otherwise they are left in
        `unlatched`, and a test that expects the frame sees it missing."""
        low = self._t - self._t_fall if self._t_fall is not None and not self._prev else 0
        if self._bits and low < self.reset_ticks:
            self.unlatched, self._bits = list(self._bits), []
        self._latch()

    def errors(self):
        return [f"WS2812: {v}" for v in self.violations[:10]]
