"""A step/direction stepper driver's logic interface (Allegro A4988 datasheet, Figure 1 and
"Step Input"), for testing a motion program.

Written from the datasheet, not from any firmware: a low-to-high transition on STEP advances
the motor one increment, in the direction DIR selects (here DIR high counts +1). STEP high at
least tA = 1 us, low at least tB = 1 us; DIR set up tC = 200 ns before a rising STEP and held
tD = 200 ns after it. The model keeps the position and the time of every step.
"""

from __future__ import annotations

from .board import Device


class StepDirDriver(Device):
    def __init__(self, step, dirp, tick_ns):
        self.step_pin, self.dir_pin, self.tick = step, dirp, tick_ns
        self.position = 0
        self.steps: list[tuple[float, int]] = []      # (us, +1 or -1)
        self.violations: list[str] = []
        self._first = True
        self._s = self._d = 0
        self._t_s = self._t_d = None
        self._t_rise = None

    def _ns(self, a, b):
        return (b - a) * self.tick

    def step(self, t, bus):
        s, d = (bus >> self.step_pin) & 1, (bus >> self.dir_pin) & 1
        if self._first:
            self._first = False
            self._s, self._d = s, d
            return 0, 0
        if d != self._d:
            if self._t_rise is not None and self._ns(self._t_rise, t) < 200:
                self.violations.append(f"t={t}: DIR changed {self._ns(self._t_rise, t):.0f} ns after STEP rose (tD 200)")
            self._t_d = t
        if s != self._s:
            if self._t_s is not None:
                w = self._ns(self._t_s, t)
                if w < 1000:
                    self.violations.append(f"t={t}: STEP {'low' if s else 'high'} {w:.0f} ns (tA, tB 1 us)")
            if s:
                if self._t_d is not None and self._ns(self._t_d, t) < 200:
                    self.violations.append(f"t={t}: DIR set up {self._ns(self._t_d, t):.0f} ns (tC 200)")
                k = 1 if d else -1
                self.position += k
                self.steps.append((t * self.tick / 1000.0, k))
                self._t_rise = t
            self._t_s = t
        self._s, self._d = s, d
        return 0, 0


def ramp_errors(intervals_us, accel, tol=0.03):
    """A speed ramp checked against physics, not against any recurrence: under a constant
    acceleration `accel` (steps/s^2) from rest, step n falls at sqrt(2 n / accel), so the
    interval from step n to n + 1 is sqrt(2 / accel) (sqrt(n + 1) - sqrt(n)). The ramp up
    (the intervals while they fall) must keep each interval after the first within `tol` of
    that; the first is AVR446's c0, 0.676 times the ideal, checked by the caller against the
    c0 it sent. AVR446's recurrence is itself off by about 2.1% at the second interval and
    less after (measured on firmware/stepper.asm), so 3% passes it and catches an interval
    that loses or gains one of its delays. The ramp down mirrors the ramp up (checked apart)."""
    s = (2 / accel) ** 0.5 * 1e6
    k = 1
    while k < len(intervals_us) and intervals_us[k] < intervals_us[k - 1] - 0.01:
        k += 1
    errs = []
    for n in range(1, k):
        ideal = s * ((n + 1) ** 0.5 - n ** 0.5)
        if abs(intervals_us[n] - ideal) > tol * ideal:
            errs.append(f"ramp interval {n}: {intervals_us[n]:.2f} us, constant acceleration "
                        f"gives {ideal:.2f} us")
    return errs


def avr446_ramp(c0, cmin, count):
    """The first `count` intervals of AVR446's ramp, in us, as the application note defines
    them (Atmel AVR446, "Linear speed control of stepper motor", 8017A-AVR-06/06, 3.2.2.1):
    from c0, new_step_delay = step_delay - (2 step_delay + rest) / (4 accel_count + 1) and
    new_rest = (2 step_delay + rest) mod (4 accel_count + 1), accel_count 1, 2, ..., until
    the delay reaches the top speed's cmin."""
    out, c, rest, n = [c0], c0, 0, 1
    while len(out) < count:
        c, rest = c - (2 * c + rest) // (4 * n + 1), (2 * c + rest) % (4 * n + 1)
        if c <= cmin:
            out.append(cmin)
            break
        out.append(c)
        n += 1
    return out


def avr446_errors(intervals_us, c0, cmin):
    """The ramp up (the intervals while they fall) against avr446_ramp, interval by
    interval, to 0.01 us: the firmware promises AVR446's ramp, so a delay lost or gained
    anywhere in it shows, however small (ramp_errors allows AVR446's own 2%)."""
    k = 1
    while k < len(intervals_us) and intervals_us[k] < intervals_us[k - 1] - 0.01:
        k += 1
    want = avr446_ramp(c0, cmin, k)
    return [f"ramp interval {n}: {intervals_us[n]:.2f} us, AVR446 gives {w} us"
            for n, w in enumerate(want[:k]) if abs(intervals_us[n] - w) > 0.01]
