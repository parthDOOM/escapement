"""DCF77 time code receiver at logic level (low while the carrier is reduced).

PTB's DCF77 time code for ordinary minutes: a mark at the start of every second,
0.1 s for a 0 and 0.2 s for a 1, with no mark in second 59. The date and time apply
to the following minute and use BCD, least significant bit first. Bit 0 is 0,
bit 20 is 1, and bits 17 and 18 select CEST or CET. Bits 21–28, 29–35 and 36–58
each have even parity. Positive leap-second insertion uses a different marker sequence.
"""

from __future__ import annotations

from .board import Device

FIELDS = {"minute": (21, 7), "hour": (29, 6), "day": (36, 6), "weekday": (42, 3),
          "month": (45, 5), "year": (50, 8)}
RANGES = {"minute": (0, 59), "hour": (0, 23), "day": (1, 31), "weekday": (1, 7),
          "month": (1, 12), "year": (0, 99)}
WEIGHTS = [1, 2, 4, 8, 10, 20, 40, 80]


def bcd(bits):
    return sum(w for b, w in zip(bits, WEIGHTS) if b)


def encode(minute, hour, day, weekday, month, year, cest=False):
    """The 59 bits of a minute (bit 0 first), with correct parity, for tests."""
    bits = [0] * 59
    for name, v in (("minute", minute), ("hour", hour), ("day", day), ("weekday", weekday),
                    ("month", month), ("year", year)):
        start, n = FIELDS[name]
        tens, ones = divmod(v, 10)
        val = [(ones >> k) & 1 for k in range(4)] + [(tens >> k) & 1 for k in range(4)]
        bits[start:start + n] = val[:n]
    bits[17], bits[18] = (1, 0) if cest else (0, 1)
    bits[20] = 1
    bits[28] = sum(bits[21:28]) & 1
    bits[35] = sum(bits[29:35]) & 1
    bits[58] = sum(bits[36:58]) & 1
    return bits


class Dcf77Receiver(Device):
    def __init__(self, pin: int, tick_ns: float, real_line: bool = False):
        """real_line: for a recording of a real receiver module, as a clock on the radio
        does: runs under 30 ms are noise; a mark counts only on the seconds grid (a whole
        number of seconds, +-40 ms, after the last good one), 0 below 150 ms, 1 up to 260
        ms; marks off the grid are noise (`noise`), and a minute that is not 59 good marks
        or has invalid fields is not a minute (`bad_minutes`). In the digital transmitter
        judge, marks and second spacing have one tick of sampling tolerance."""
        self.pin, self.tick, self.real_line = pin, tick_ns, real_line
        self.noise = self.bad_minutes = 0
        self.levels: list[int] = []
        self.minutes: list[dict] = []
        self.violations: list[str] = []
        self.falls: list[int] = []

    def step(self, t, bus):
        self.levels.append((bus >> self.pin) & 1)
        return 0, 0

    def _ms(self, ticks):
        return ticks * self.tick / 1e6

    def finish(self):
        if self.real_line:
            return self._finish_real()
        lv = self.levels
        tolerance = self._ms(1) + 1e-9
        marks = []                                      # (fall, width in ms)
        t = 0
        while t < len(lv) and lv[t] == 0:
            t += 1
        if self._ms(t) > 200 + tolerance:
            self.violations.append(f"initial low of at least {self._ms(t):.1f} ms")
        t += 1
        while t < len(lv):
            if lv[t - 1] == 1 and lv[t] == 0:
                f = t
                while t < len(lv) and lv[t] == 0:
                    t += 1
                width = self._ms(t - f)
                if t < len(lv) or width > 200 + tolerance:
                    marks.append((f, width))
            t += 1
        self.falls = [f for f, _ in marks]
        frame: list[int | None] = []
        for k, (f, w) in enumerate(marks):
            if abs(w - 100) <= tolerance:
                b = 0
            elif abs(w - 200) <= tolerance:
                b = 1
            else:
                self.violations.append(f"mark of {w:.1f} ms at tick {f}")
                b = None
            if k:
                gap = self._ms(f - marks[k - 1][0])
                if abs(gap - 2000) <= tolerance:        # second 59: the minute ends
                    self._minute(frame)
                    frame = []
                elif abs(gap - 1000) > tolerance:
                    self.violations.append(f"seconds {gap:.1f} ms apart at tick {f}")
                    b = None
            frame.append(b)

    def _finish_real(self):
        ms = self.tick / 1e6
        lv = list(self.levels)
        runs, s = [], 0
        for t in range(1, len(lv) + 1):
            if t == len(lv) or lv[t] != lv[s]:
                runs.append([s, t - s, lv[s]])
                s = t
        for r in runs[1:]:                              # debounce: a short run is noise
            if r[1] * ms < 30:
                for t in range(r[0], r[0] + r[1]):
                    lv[t] = lv[r[0] - 1]
        marks, t = [], 1
        while t < len(lv):
            if lv[t - 1] == 1 and lv[t] == 0:
                f = t
                while t < len(lv) and lv[t] == 0:
                    t += 1
                if t < len(lv):
                    marks.append((f * ms, (t - f) * ms))
            t += 1
        last, frame = None, []
        for f, w in marks:
            if last is not None:
                n = round((f - last) / 1000)
                if n < 1 or abs(f - last - 1000 * n) > 40:
                    self.noise += 1                     # off the seconds grid
                    continue
                if n == 2:                              # second 59: the minute ends
                    self._minute(frame, real=True)
                    frame = []
                elif n > 2:                             # reception lost: start again
                    frame = []
            last = f
            frame.append(0 if w < 150 else 1 if w <= 260 else None)

    def _minute(self, bits, real=False):
        if len(bits) != 59:
            return self._bad_minute(f"a minute of {len(bits)} marks", real)
        if None in bits:
            return self._bad_minute("a minute contains an invalid mark", real)
        if bits[0] or not bits[20] or any(
            sum(bits[a:b]) % 2 for a, b in ((21, 29), (29, 36), (36, 59))
        ):
            return self._bad_minute("bit 0, bit 20 or a parity wrong", real)
        if bits[17] == bits[18]:
            return self._bad_minute("invalid CET/CEST bits", real)
        m = {}
        for name, (start, size) in FIELDS.items():
            field = bits[start:start + size]
            value = bcd(field)
            lo, hi = RANGES[name]
            if bcd(field[:4]) > 9 or not lo <= value <= hi:
                return self._bad_minute(f"invalid {name} BCD field", real)
            m[name] = value
        m["cest"] = bits[17] == 1 and bits[18] == 0
        self.minutes.append(m)

    def _bad_minute(self, reason, real):
        if real:
            self.bad_minutes += 1
        else:
            self.violations.append(reason)
