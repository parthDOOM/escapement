"""A simulated I2C target with a timing window we set: the probe's ground truth on the ISS.

`WindowTarget` acknowledges its address only when every one of the eight address bits met
each window: the SCL low phase before the bit's rise at least `min_low` ticks, the high
phase after it at least `min_high`, and an SDA change during the low phase at least
`min_hold` ticks after SCL fell and at least `min_setup` before it rose. It samples SDA at
the rise and acknowledges by holding SDA low from the eighth fall to the ninth. With
`any_address` it acknowledges whatever address came (the probe's control must catch that).
Like every Board device it sees the bus a cycle late; every interval it measures is
between two edges both seen late, so the intervals are exact.
"""

from __future__ import annotations

from escmodels.board import Device


class WindowTarget(Device):
    def __init__(self, scl: int, sda: int, addr7: int, min_low: int = 0, min_high: int = 0,
                 min_setup: int = 0, min_hold: int = 0, any_address: bool = False):
        self.scl, self.sda, self.addr7 = scl, sda, addr7
        self.min = {"low": min_low, "high": min_high, "setup": min_setup, "hold": min_hold}
        self.any_address = any_address
        self.p_scl = self.p_sda = 1
        self.t_fall = self.t_rise = self.t_sda = None
        self.state = "idle"             # idle | byte | ack
        self.bits = self.shift = 0
        self.ok = True
        self.failed: list[str] = []     # the windows missed in the last byte
        self.seen: list[tuple[int, bool, bool]] = []   # (byte, timing ok, acknowledged)

    def _check(self, what: str, got: int) -> None:
        if got < self.min[what]:
            self.ok = False
            self.failed.append(f"{what} {got} < {self.min[what]}")

    def step(self, t: int, bus: int) -> tuple[int, int]:
        scl, sda = (bus >> self.scl) & 1, (bus >> self.sda) & 1
        rise, fall = scl and not self.p_scl, (not scl) and self.p_scl
        if sda != self.p_sda:
            if scl and self.p_scl:                       # SDA moves while SCL is high
                if not sda:                              # START
                    self.state, self.bits, self.shift, self.ok = "byte", 0, 0, True
                    self.failed = []
                else:                                    # STOP
                    self.state = "idle"
            elif self.state == "byte":                   # a data change in a low phase
                self.t_sda = t
                if self.t_fall is not None:
                    self._check("hold", t - self.t_fall)
        if self.state == "byte":
            if rise:
                if self.t_fall is not None:
                    self._check("low", t - self.t_fall)
                if self.t_sda is not None and self.t_fall is not None and self.t_sda > self.t_fall:
                    self._check("setup", t - self.t_sda)
                self.shift = (self.shift << 1) | sda
                self.bits += 1
                self.t_rise = t
            elif fall and self.bits > 0:
                self._check("high", t - self.t_rise)
                if self.bits == 8:
                    match = (self.shift >> 1) == self.addr7 or self.any_address
                    ack = self.ok and match
                    self.seen.append((self.shift, self.ok, ack))
                    self.state = "ack" if ack else "idle"
        elif self.state == "ack" and fall:               # the ninth clock has ended
            self.state = "idle"
        if fall:
            self.t_fall, self.t_sda = t, None
        self.p_scl, self.p_sda = scl, sda
        hold_low = self.state == "ack"
        return ((1 << self.sda) if hold_low else 0), 0
