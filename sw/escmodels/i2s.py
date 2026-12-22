"""An I2S receiver in target mode (the chip is the controller transmitter), written from NXP
UM11732, I2S bus specification, Rev. 3.0 (17 February 2022).

The receiver latches SD and WS on the leading (rising) edge of SCK (3.1, 3.2). WS = 0 is
channel 1 (left) and WS = 1 channel 2 (right), and WS changes one clock period before the MSB
(3.2), so the bit latched on the edge where WS changes is the previous word's LSB, and the
next word's MSB follows on the next edge. Data is two's complement, MSB first (3.1). The
model decodes 16-bit words and pairs them into frames (left, right).

It checks the controller transmitter's timing (section 4, Figure 2 and Table 3):
  * SCK is continuous, its period T steady (controller mode: a fixed mark/space ratio, note
    [2]); a period more than one tick from the first is a violation, and so is a gap of 1.5T
    with no edge once the clock has started;
  * SCK HIGH and LOW each at least 0.35T;
  * SD and WS change only after a rising edge (hold thtr >= 0; a change in the same tick as
    the rising edge cannot be told from one before it, so it counts as a violation) and no
    later than 0.8T after it (delay tdtr, measured from the rising edge, note [5]);
  * every word between two WS changes is exactly `bits` long (16 here: the sheet's word
    length; the specification lets lengths differ, but this receiver is told 16).
And one thing the specification leaves to the system, which the interface sheet fixes: T is
1 / (32 fs) (two 16-bit words a frame) for the sample rate `fs_hz` the sheet asks for, within `rate_tol` (5%).

`frames` lists (left, right) as unsigned 16-bit values; `errors()` lists every violation.
"""

from __future__ import annotations

from .board import Device


class I2sReceiver(Device):
    def __init__(self, sck: int, ws: int, sd: int, tick_ns: float, fs_hz: float,
                 bits: int = 16, rate_tol: float = 0.05):
        self.sck, self.ws, self.sd = sck, ws, sd
        self.tick, self.fs, self.bits, self.tol = tick_ns, fs_hz, bits, rate_tol
        self.frames: list[tuple[int, int]] = []
        self.violations: list[str] = []
        self._prev: int | None = None
        self._rise: list[int] = []          # ticks of the last two rising edges
        self._fall: int | None = None
        self._period: int | None = None     # the first full period, ticks
        self._ws: int | None = None         # WS latched on the last rising edge
        self._word: list[int] | None = None # bits of the word being received (None: not in sync)
        self._left: int | None = None
        self._last_t = 0

    def errors(self) -> list[str]:
        return [f"I2S: {v}" for v in self.violations[:10]]

    def _bad(self, msg: str):
        if len(self.violations) < 100:
            self.violations.append(msg)

    def step(self, t, bus):
        if t < 0:
            return 0, 0
        self._last_t = t
        prev, self._prev = self._prev, bus
        if prev is None:
            return 0, 0
        sck, psck = (bus >> self.sck) & 1, (prev >> self.sck) & 1
        moved = (bus ^ prev) & ((1 << self.ws) | (1 << self.sd))
        T = self._period
        # the clock: stalls
        if self._rise and T and t - max(self._rise[-1], self._fall or 0) > 1.5 * T:
            self._bad(f"t={t}: SCK stopped (no edge for {t - self._rise[-1]} ticks, T = {T})")
            self._rise = []                  # report a stall once
        if sck and not psck:                 # a rising edge: latch
            if moved:
                self._bad(f"t={t}: {'SD' if moved >> self.sd & 1 else 'WS'} changed at a "
                          f"rising edge of SCK (hold thtr >= 0)")
            if self._rise:
                p = t - self._rise[-1]
                if self._period is None:
                    self._period = p
                    T_ns = p * self.tick
                    want = 1e9 / (32 * self.fs)
                    if abs(T_ns - want) > self.tol * want:
                        self._bad(f"t={t}: SCK period {T_ns:.0f} ns, not 1/(32 fs) = "
                                  f"{want:.0f} ns within {self.tol:.0%}")
                elif abs(p - self._period) > 1:
                    self._bad(f"t={t}: SCK period {p} ticks, the clock's is {self._period}")
                if self._fall is not None and self._fall > self._rise[-1]:
                    lo, hi = t - self._fall, self._fall - self._rise[-1]
                    for name, d in (("HIGH tHC", hi), ("LOW tLC", lo)):
                        if d < 0.35 * p:
                            self._bad(f"t={t}: SCK {name} {d} ticks, under 0.35T = {0.35 * p:.1f}")
            self._rise = (self._rise + [t])[-2:]
            self._latch((bus >> self.ws) & 1, (bus >> self.sd) & 1)
        elif not sck and psck:
            self._fall = t
        elif moved and self._rise and T:
            d = t - self._rise[-1]
            if d > 0.8 * T:
                self._bad(f"t={t}: {'SD' if moved >> self.sd & 1 else 'WS'} changed "
                          f"{d} ticks after the rising edge, over 0.8T = {0.8 * T:.1f} (tdtr)")
        return 0, 0

    def _latch(self, ws: int, sd: int):
        if self._ws is not None and ws != self._ws:
            if self._word is not None:       # this edge's bit is the old word's LSB
                self._word.append(sd)
                self._finish(self._ws, self._word)
            self._word = []
        elif self._word is not None:
            self._word.append(sd)
        self._ws = ws

    def _finish(self, ch: int, bits: list[int]):
        if len(bits) != self.bits:
            self._bad(f"a {'right' if ch else 'left'} word of {len(bits)} bits, not {self.bits}")
            self._left = None
            return
        v = 0
        for b in bits:
            v = v << 1 | b
        if ch == 0:
            if self._left is not None:
                self._bad("two left words in a row")
            self._left = v
        else:
            if self._left is None:
                self._bad("a right word with no left word before it")
            else:
                self.frames.append((self._left, v))
            self._left = None


def _drive(frames, half: int, ws0: int = 1, glitch=None):
    """A scripted controller transmitter: the bus level per tick for `frames`, SCK pin 0,
    WS pin 1, SD pin 2, half period `half` ticks, SD and WS changing at the falling edge.
    `glitch(t, level) -> level` plants a fault."""
    out, lvl = [], ws0 << 1                  # SCK low, WS high: then a rising edge latches it
    bits = [(0, 0)]                          # the lead-in bit: WS to left a period before the MSB
    for left, right in frames:
        bits += [((left >> (15 - k)) & 1, 0 if k < 15 else 1) for k in range(16)]
        bits += [((right >> (15 - k)) & 1, 1 if k < 15 else 0) for k in range(16)]
    bits.append((0, 0))                      # a closing bit, so the last LSB is latched
    out += [lvl] * half
    lvl |= 1
    out += [lvl] * half
    for sd, ws in bits:
        lvl = (lvl & ~0b111) | ws << 1 | sd << 2         # SCK low, data and WS together
        out += [lvl] * half
        lvl |= 1                                         # SCK high
        out += [lvl] * half
    if glitch:
        out = [glitch(t, v) for t, v in enumerate(out)]
    return out


def selftest() -> list[str]:
    """Drive the receiver from the scripted transmitter: clean frames decode; a planted SD
    change at a rising edge, a late SD change, a short word and a clock at twice the rate
    are each caught. Returns the failures (empty when every one behaves)."""
    bad = []
    frames = [(0x1234, 0xABCD), (0x8000, 0x7FFF), (0, 0xFFFF)]
    fs, tick = 16000, 40.0
    half = round(1e9 / (32 * fs) / tick / 2)

    def run(levels, fs_hz=fs):
        rx = I2sReceiver(0, 1, 2, tick, fs_hz)
        for t, v in enumerate(levels):
            rx.step(t, v)
        return rx

    rx = run(_drive([(0x5555, 0x5555)] + frames, half))
    if rx.frames[-3:] != frames or rx.violations:
        bad.append(f"clean run: frames {rx.frames}, violations {rx.violations[:3]}")
    lv = _drive(frames, half)
    rises = [t for t in range(1, len(lv)) if lv[t] & 1 and not lv[t - 1] & 1]
    r = rises[len(rises) // 2]
    # SD late: at a falling edge where SD changes, keep the old SD until 1 tick past 0.8T
    # after the rising edge before it (which is still before the next rising edge)
    f = next(t for t in range(r, len(lv)) if not lv[t] & 1 and lv[t - 1] & 1
             and (lv[t] ^ lv[t - 1]) & 0b100)
    late_until = f - half + int(1.6 * half) + 2
    late = [(v & ~0b100) | (lv[f - 1] & 0b100) if f <= t < late_until else v
            for t, v in enumerate(lv)]
    planted = {
        "SD at a rising edge": [v ^ 0b100 if t >= r else v for t, v in enumerate(lv)],
        "SD late": late,
    }
    for name, levels in planted.items():
        if not run(levels).violations:
            bad.append(f"missed: {name}")
    if not run(_drive(frames, half), fs_hz=2 * fs).violations:
        bad.append("missed: the clock at half the rate asked for")
    short = _drive(frames, half)
    cut = rises[20]
    short = short[:cut] + short[cut + 2 * half:]          # one bit fewer in a word
    if not run(short).violations:
        bad.append("missed: a 15-bit word")
    return bad
