"""DALI application controller on the bus, for checking control gear firmware.

IEC 62386-101:2022 (Ed. 3.0) is the current standard; it is sold, its free preview stops
before clause 8 (timing), and no earlier edition is free, so the standard itself was not
read. The timing here is IEC 62386-101 ed. 2.x's as Renesas reproduces it: application
notes R01AN5396 (RX65N, ed. 2.1 transmitter tables) and R01AN4653 (RL78/G13, ed. 2.0
receiver Tables 18 and 19). With Microchip's TB3200 for the frame format.

- Manchester at 1200 bit/s, half bit Te = 416.67 us; a 1 is low then high, a 0 high then
  low; MSB first; the bus idles high. A forward frame is a start bit (a 1), 16 bits and a
  stop condition; a backward frame is a start bit and 8 bits.
- Single-master transmitter bit timing (a control gear's backward frame is held to it):
  half bit 366.7 to 466.7 us, double half bit 733.3 to 933.3 us, and a stop condition of at
  least 2450 us. The model checks every interval between the backward frame's edges.
- Settling time: a backward frame starts 5.5 to 10.5 ms after the forward frame, counted
  "from the start of stop condition measurement", that is from the forward frame's last
  edge (for a frame ending in a 1, its mid-bit rising edge).
- Receiver bit timing, which the gear under test must meet: a half bit 333.3 to 500 us, a
  double half bit 666.7 to 1000 us; from the start of a logical bit, 750 to 1400 us is a bit
  timing violation; from an edge inside one, 1200 to 1400 us; a stop condition from 2400
  us (1400 to 2400 grey). The controller here sends a frame's halves at `scale` times Te,
  or at the lengths `halves_us` gives, so that tests can drive the gear at these corners.
- The gear pulls the bus low in its backward frame only: a low during the controller's own
  frame, or outside the window an answer is listened for (20 ms from the last edge), is
  reported, once each time.
"""

from __future__ import annotations

from .board import Device

TE_US = 1e6 / 2400
TX_HALF = (366.7, 466.7)          # transmitter half bit, us
TX_DOUBLE = (733.3, 933.3)        #   and double half bit


def manchester(bits) -> list[int]:
    """Half-bit levels of a start bit and `bits`."""
    out = [0, 1]
    for b in bits:
        out += [1 - b, b]
    return out


class DaliController(Device):
    """Sends `frames` [(tick, 16-bit frame)] on `pin` with its own half bit `scale` times
    the nominal one, and decodes the backward frame after each. `answers[i]` is None or
    (byte, settling time in ms from the forward frame's last edge). `halves_us`, if given,
    is a function (frame index, half index) -> that half's length in us."""

    def __init__(self, pin: int, frames, tick_ns: float = 40.0, scale: float = 1.0, halves_us=None):
        self.pin = pin
        self.tick = tick_ns
        self.te = TE_US * 1000 / tick_ns
        self.te_tx = self.te * scale
        self.halves_us = halves_us
        self.frames = sorted(frames)
        self.answers: list = []
        self.violations: list[str] = []
        self._k = 0                    # next frame to send
        self._tx = None                # (half boundaries in ticks, half levels)
        self._listen = None            # (the forward frame's last edge, edges seen)
        self._prev = 1
        self._mine = [False, False]    # the controller's own low, one and two ticks ago
        self._stray = False            # the gear's low already reported

    def _bounds(self, t0, n):
        if self.halves_us is None:
            return [t0 + h * self.te_tx for h in range(n + 1)]
        out = [t0]
        for h in range(n):
            out.append(out[-1] + self.halves_us(self._k - 1, h) * 1000 / self.tick)
        return out

    def step(self, t, bus):
        lvl = (bus >> self.pin) & 1
        low = 0
        if lvl or any(self._mine):
            self._stray = False if lvl else self._stray
        elif self._listen is None and not self._stray:
            self._stray = True
            self.violations.append(f"t={t}: the gear pulls the bus low "
                                   + ("during the forward frame" if self._tx is not None
                                      else "outside a backward frame"))
        if self._tx is None and self._listen is None and self._k < len(self.frames) \
                and self.frames[self._k][0] <= t:
            f = self.frames[self._k][1]
            halves = manchester([(f >> (15 - i)) & 1 for i in range(16)])
            self._k += 1
            self._tx = (self._bounds(t, len(halves)), halves)
        if self._tx is not None:
            bounds, halves = self._tx
            h = next((i for i in range(len(halves)) if t < bounds[i + 1]), None)
            if h is not None:
                low = halves[h] == 0
            else:
                last = max(i for i in range(1, len(halves)) if halves[i] != halves[i - 1])
                last_edge = bounds[last] if halves[-1] == 1 else bounds[-1]
                self._tx = None
                self._listen = (last_edge, [])
        elif self._listen is not None:
            end, edges = self._listen
            if lvl != self._prev:
                edges.append((t, lvl))
            if t > end + 20e6 / self.tick:               # 10.5 ms + a backward frame
                self._decode(end, edges)
                self._listen = None
        self._prev = lvl
        self._mine = [bool(low), self._mine[0]]
        return (int(low) << self.pin), 0

    def _us(self, ticks):
        return ticks * self.tick / 1000

    def _decode(self, end, edges):
        while edges and edges[0][1] == 1:      # the forward frame's own return to idle
            edges = edges[1:]
        if not edges:
            self.answers.append(None)
            return
        f0 = edges[0][0]
        settle = (f0 - end) * self.tick / 1e6
        if not 5.5 <= settle <= 10.5:
            self.violations.append(f"t={f0}: settling time {settle:.2f} ms from the last edge (5.5-10.5)")
        halves = []
        for (ta, va), (tb, _) in zip(edges, edges[1:]):
            d = self._us(tb - ta)
            if TX_HALF[0] <= d <= TX_HALF[1]:
                halves.append(va)
            elif TX_DOUBLE[0] <= d <= TX_DOUBLE[1]:
                halves += [va, va]
            else:
                self.violations.append(f"t={ta}: backward frame interval {d:.1f} us "
                                       f"(half {TX_HALF[0]}-{TX_HALF[1]}, double {TX_DOUBLE[0]}-{TX_DOUBLE[1]})")
                halves += [va] * max(1, round(d / TE_US))
        if edges[-1][1] != 1:
            self.violations.append(f"t={f0}: backward frame does not end high")
        halves += [1] * (18 - len(halves))
        if len(halves) != 18 or halves[:2] != [0, 1] \
                or any(halves[i] == halves[i + 1] for i in range(2, 18, 2)):
            self.violations.append(f"t={f0}: not a Manchester start bit and 8 bits: {halves}")
        byte = 0
        for i in range(8):
            byte = (byte << 1) | halves[3 + 2 * i]
        self.answers.append((byte, settle))

    def errors(self):
        return [f"dali: {v}" for v in self.violations[:5]]
