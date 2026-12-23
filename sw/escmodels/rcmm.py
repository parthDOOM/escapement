"""An RC-MM infrared receiver (the chip is the transmitter), written from SB-Projects
knowledge base, "Philips RC-MM Protocol" (sbprojects.net, last updated 17 July 2025): a
36 kHz carrier, duty cycle 1:3 or 1:4; a header of a 416.7 us mark (15 carrier periods) and a
277.8 us space (10); 2 bits a symbol, most significant first, a 166.7 us mark (6 periods) and
a space of 10, 16, 22 or 28 periods for 00, 01, 10, 11; 12 or 24 bits a message; a signal-free
time of 3.36 ms after a message (Philips' figure with RC-5 and RC-6 about; 1 ms otherwise) and
a repetition time of 27.778 ms. The page's text does not say how the last symbol's space ends;
a pulse-position code needs a mark there, and this receiver wants a symbol mark (6 periods).

The pin is the LED drive, high for light.

It checks:
  * the carrier: each pulse 0.20 to 0.34 of a period (1:3 or 1:4 read either way; one that
    never ends is reported when it passes that), periods
    within 1% of 1/36 kHz inside a mark, and a tick for the chip's rounding (the model's
    window: the page gives no tolerance);
  * marks of whole periods: 15 for the header, 6 for a symbol and the closing mark;
  * spaces within a quarter period of a whole number of periods: 10 after the header; 10, 16,
    22 or 28 after a symbol;
  * 6 or 12 symbols, then the closing mark, then nothing for 3.36 ms at least;
  * messages started 27.778 ms apart at least (1000 periods; the repetition time read as a
    floor, the model's reading).
`messages` lists each as (bits, number of bits), `errors()` every violation.
"""

from __future__ import annotations

from .board import Device

PERIOD_NS = 1e9 / 36000


class RcmmReceiver(Device):
    def __init__(self, pin: int, tick_ns: float):
        self.pin, self.tick = pin, tick_ns
        self.p = PERIOD_NS / tick_ns                   # a period, ticks
        self.messages: list[tuple[int, int]] = []
        self.violations: list[str] = []
        self._prev: int | None = None
        self._rise: int | None = None
        self._mark: list[int] = []                     # the current mark's rises
        self._marks: list[tuple[int, int]] = []        # the message's marks: (first rise, periods)
        self._last_start: int | None = None
        self._last_end: int | None = None

    def errors(self) -> list[str]:
        return [f"RC-MM: {v}" for v in self.violations[:10]]

    def _bad(self, m: str):
        if len(self.violations) < 100:
            self.violations.append(m)

    def step(self, t, bus):
        if t < 0:
            return 0, 0
        e = t - 1
        prev, self._prev = self._prev, bus
        lvl = bus >> self.pin & 1
        if prev is not None:
            p0 = prev >> self.pin & 1
            if lvl and not p0:
                self._pulse_start(e)
            elif p0 and self._rise is not None:
                w = (e - self._rise) / self.p
                if w > 1 if lvl else not 0.20 <= w <= 0.34:   # (still on after a whole period)
                    self._bad(f"t={self._rise}: a carrier pulse {w:.2f} of a period"
                              f"{' and still on' if lvl else ''} (1:3 or 1:4)")
                    self._rise = None                  # said once
        if self._mark and e - self._mark[-1] > 1.5 * self.p:
            self._end_mark()
        if self._marks and not self._mark and e - self._marks[-1][0] > (self._marks[-1][1] + 30) * self.p:
            self._end_message()
        return 0, 0

    def _pulse_start(self, e: int):
        self._rise = e
        if self._mark:
            d = (e - self._mark[-1]) / self.p
            if abs(d - 1) > 0.01 + 1 / self.p:          # 1%, and a tick for the chip's rounding
                self._bad(f"t={e}: a carrier period of {d:.3f} periods in a mark (1, within 1%)")
        self._mark.append(e)

    def _end_mark(self):
        mark, self._mark = self._mark, []
        self._marks.append((mark[0], len(mark)))

    def _end_message(self):
        marks, self._marks = self._marks, []
        start = marks[0][0]
        if self._last_end is not None and (start - self._last_end) * self.tick < 3.36e6:
            self._bad(f"t={start}: {(start - self._last_end) * self.tick / 1e6:.2f} ms after the last "
                      f"message (3.36 signal-free)")
        if self._last_start is not None and (start - self._last_start) < 1000 * self.p - 1:
            self._bad(f"t={start}: {(start - self._last_start) / self.p:.1f} periods after the last "
                      f"message's start (1000: 27.778 ms)")
        self._last_start = start
        self._last_end = round(marks[-1][0] + marks[-1][1] * self.p)
        if marks[0][1] != 15:
            self._bad(f"t={start}: a header mark of {marks[0][1]} periods (15)")
        bits, n = 0, 0
        for i in range(len(marks) - 1):
            first, periods = marks[i]
            if i and periods != 6:
                self._bad(f"t={first}: a mark of {periods} periods (6)")
            space = (marks[i + 1][0] - (first + periods * self.p)) / self.p
            k = round(space)
            if abs(space - k) > 0.25:
                self._bad(f"t={first}: a space of {space:.2f} periods (a whole number)")
            if i == 0:
                if k != 10:
                    self._bad(f"t={first}: a header space of {k} periods (10)")
                continue
            if k not in (10, 16, 22, 28):
                self._bad(f"t={first}: a symbol space of {k} periods (10, 16, 22, 28)")
                continue
            bits, n = bits << 2 | (k - 10) // 6, n + 2
        if marks[-1][1] != 6:
            self._bad(f"t={marks[-1][0]}: a closing mark of {marks[-1][1]} periods (6)")
        if n not in (12, 24):
            self._bad(f"t={start}: {n} bits (12 or 24)")
        self.messages.append((bits, n))

    def finish(self):
        if self._mark:
            self._end_mark()
        if self._marks:
            self._end_message()


def waveform(messages, p_ticks: float, gap_periods: int = 1000, duty: float = 0.25, at: int = 100,
             mark_extra=None, space_extra=None):
    """The LED levels of `messages` ((bits, n) each) from `at`, a message every `gap_periods`
    periods: a stand-in transmitter for the self-test. `mark_extra`/`space_extra` (index, periods)
    lengthen one mark or space to plant a fault."""
    rises, t = [], float(at)
    for bits, n in messages:
        start = t
        seq = [(15, 10)]
        for j in range(n // 2):
            v = bits >> (n - 2 - 2 * j) & 3
            seq.append((6, 10 + 6 * v))
        seq.append((6, 0))
        for i, (m, s) in enumerate(seq):
            if mark_extra and mark_extra[0] == i:
                m += mark_extra[1]
            if space_extra and space_extra[0] == i:
                s += space_extra[1]
            for _ in range(m):
                rises.append(round(t))
                t += p_ticks
            t += s * p_ticks
        t = start + gap_periods * p_ticks
    on = round(duty * p_ticks)
    level = bytearray(round(t) + 10)
    for r in rises:
        level[r:r + on] = b"\x01" * on
    return level


def selftest() -> list[str]:
    """Decode a 12-bit and a 24-bit message from a stand-in transmitter at 100 ns ticks, clean;
    then a header of 14 periods, a symbol space 3 periods too long, a 50% duty cycle, and messages 900
    periods apart, are caught."""
    from .board import Board
    tick = 100.0
    p = PERIOD_NS / tick
    msgs = [(0x9A5, 12), (0x31C0FF, 24)]

    def run(**kw):
        lv = waveform(msgs, p, **kw)

        class Tx(Device):
            def step(self, t, bus):
                return (0, 1) if t < len(lv) and lv[t] else (1, 0)
        rx = RcmmReceiver(0, tick)
        b = Board(rx, Tx())
        for t in range(len(lv) + 20000):
            b(t, 0, 0)
        rx.finish()
        return rx, b

    bad = []
    rx, b = run()
    if b.errors() or rx.messages != msgs:
        bad.append(f"clean: {b.errors()[:3]} {rx.messages}")
    for name, kw in (("a header of 14 periods", {"mark_extra": (0, -1)}),
                     ("a symbol space 3 periods too long", {"space_extra": (2, 3)}),
                     ("a 50% duty cycle", {"duty": 0.5}),
                     ("messages 900 periods apart", {"gap_periods": 900})):
        if not run(**kw)[1].errors():
            bad.append(f"missed: {name}")
    return bad
