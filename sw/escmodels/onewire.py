"""1-Wire device model (DS18B20-like ROM behaviour), open-drain, standard speed.

Timing (Maxim DS18B20 datasheet, 19-7487 Rev 6 of 7/19, AC electrical characteristics):
the device waits 30 us after a reset then pulls low 120 us (presence, inside tPDHIGH 15-60 us and
tPDLOW 60-240 us); write/read slots start with a host low pulse; the device samples 30 us
after the falling edge for writes (the datasheet's window is 15-60 us) and, for read
slots of a 0 bit, holds the line low for exactly tRDV = 15 us after the edge, the most
a DS18B20 promises, so a master must sample within 15 us.

The master's side of the same table is checked (OneWireDevice.violations): every low the
master makes is a write-1 or read start (tLOW1 1-15 us), a write 0 (tLOW0 60-120 us) or a
reset (tRSTL >= 480 us); consecutive slots start 61 us apart or more (tSLOT >= 60 us
and tREC >= 1 us) with the line high 1 us or more between them (tREC); and after a reset
the master waits tRSTH >= 480 us before its next slot. One tick of slack each way: the
model sees the bus a cycle late. A run that ends with the master holding the line low past
960 us is reported too (the datasheet's tRSTL has no maximum, but over 960 us may reset a
parasite powered device).
"""

from __future__ import annotations

from .board import Device


class OneWireDevice(Device):
    def __init__(self, pin: int, rom: bytes, tick_ns: float = 40.0):
        assert len(rom) == 8
        self.pin, self.rom = pin, rom
        self.us = 1000.0 / tick_ns            # ticks per microsecond
        self.written: list[int] = []
        self.presences = 0
        self.violations: list[str] = []
        self._prev = 1
        self._t_fall = None
        self._drive_until = -1
        self._drive_from = -1
        self._sample_at = None
        self._wbits = []
        self._tx: list[int] = []              # bits to return in read slots
        self._t_slot = None                   # the last slot's falling edge (tSLOT, tREC)
        self._t_rise = None                   # the last rise the master made (tREC)
        self._t_reset_end = None              # the last reset's rise (tRSTH)
        self._drove = False                   # this slot's low was ours (a 0 we sent)

    def _queue_bytes(self, data):
        for b in data:
            self._tx += [(b >> i) & 1 for i in range(8)]   # LSB first

    def _check(self, t, ok, what):
        if not ok:
            self.violations.append(f"t={t}: {what}")

    def step(self, t, bus):
        lvl = (bus >> self.pin) & 1
        s = 1 / self.us                                    # one tick of slack, in us
        if not lvl and self._prev:                        # falling edge (host or us)
            if t >= self._drive_until or t < self._drive_from:
                if self._t_slot is not None:               # tSLOT + tREC
                    gap = (t - self._t_slot) / self.us
                    self._check(t, gap >= 61 - s, f"slot started {gap:.1f} us after the last "
                                                  "(tSLOT >= 60 us, tREC >= 1 us)")
                if self._t_rise is not None:               # tREC
                    hi = (t - self._t_rise) / self.us
                    self._check(t, hi >= 1 - s, f"line high {hi:.2f} us between slots (tREC >= 1 us)")
                if self._t_reset_end is not None:          # tRSTH
                    wait = (t - self._t_reset_end) / self.us
                    self._check(t, wait >= 480 - s, f"slot {wait:.0f} us after the reset (tRSTH >= 480 us)")
                    self._t_reset_end = None
                self._t_fall = self._t_slot = t
                self._drove = False
                self._sample_at = t + round(30 * self.us)
                if self._tx:                               # read slot
                    if self._tx[0] == 0:                   # our 0: valid tRDV = 15 us
                        self._drive_from, self._drive_until = t, t + round(15 * self.us)
                        self._drove = True
        if lvl and not self._prev and self._t_fall is not None and t >= self._drive_until:
            low = (t - self._t_fall) / self.us
            if low >= 480 - s:                             # reset pulse
                self._wbits, self._tx = [], []
                self._sample_at = None
                self._drive_from = t + round(30 * self.us)
                self._drive_until = self._drive_from + round(120 * self.us)
                self.presences += 1
                self._t_reset_end, self._t_slot = t, None
            elif not self._drove or t > self._drive_until + 1:   # the master's own low
                self._check(t, 1 - s <= low <= 15 + s or 60 - s <= low <= 120 + s,
                            f"low pulse {low:.1f} us is neither a write 1 or read (tLOW1 "
                            "1-15 us), a write 0 (tLOW0 60-120 us) nor a reset (>= 480 us)")
            self._t_fall = None
        if lvl and not self._prev:
            self._t_rise = t
        if self._sample_at is not None and t == self._sample_at:
            self._sample_at = None
            if self._tx:
                self._tx.pop(0)                            # we answered a read slot
            else:
                self._wbits.append(lvl)
                if len(self._wbits) == 8:
                    byte = sum(b << i for i, b in enumerate(self._wbits))
                    self.written.append(byte)
                    self._wbits = []
                    if byte == 0x33:                       # READ ROM
                        self._queue_bytes(self.rom)
        self._prev = lvl
        if self._drive_from <= t < self._drive_until:
            return 1 << self.pin, 0
        return 0, 0

    def at_end(self, t, bus):
        if self._t_fall is None or (bus >> self.pin) & 1 or t < self._drive_until \
                or (t - self._t_fall) / self.us <= 960:
            return []
        return [f"1-Wire: t={t}: the line held low {(t - self._t_fall) / self.us:.0f} us (a reset is 480 to 960)"]

    def errors(self):
        return [f"1-Wire: {v}" for v in self.violations[:10]]


def crc8_maxim(data: bytes) -> int:
    crc = 0
    for b in data:
        for _ in range(8):
            mix = (crc ^ b) & 1
            crc >>= 1
            if mix:
                crc ^= 0x8C
            b >>= 1
    return crc


class OneWireMaster(Device):
    """A 1-Wire bus master at standard speed (Maxim AN126 recommended timings, in us: A 6,
    B 64, C 60, D 10, E 9, F 55, H 480, I 70, J 410), for testing a device. `program(m)` is a
    generator built from m.reset(), m.write(byte), m.read() and m.search(); results land in
    m.results. Pulls DQ low or releases it; reads happen at the AN126 sampling points.

    The device's side of the DS18B20 datasheet's AC electrical characteristics (19-7487 Rev 6)
    is checked, each violation to `violations` (errors()): its presence pulse at every reset
    must start tPDHIGH = 15-60 us after the master releases the line and last tPDLOW =
    60-240 us; a 0 it sends in a read slot must stay on the line tRDV = 15 us from the
    slot's start (the master may sample that late) and end within the slot's 60 us; and it
    may pull the line low nowhere else (not in a write slot, not between slots)."""

    T = dict(A=6, B=64, C=60, D=10, E=9, F=55, H=480, I=70, J=410)

    def __init__(self, pin: int, tick_ns: float, program, start_us: float = 100, **timing):
        self.pin, self.us = pin, 1000.0 / tick_ns
        self.T = dict(self.T, **timing)            # e.g. A=15: a write-1 low for 15 us
        self.results: list = []
        self._gen = self._run(program, start_us)
        self._drive = False
        self._wait = 0
        self._level = 1
        self.done = False
        self.violations: list[str] = []
        self._edges: list[tuple[int, int]] | None = None   # (tick, level) during a reset
        self._now = 0
        self._slot = None                # ("read" | "write", tick its low began)
        self._was_driving = [False, False]   # the master's drive, one and two ticks ago
        self._dev0 = None                # tick the device's 0 was first seen in this slot
        self._flagged = False            # one violation per slot

    def _t(self, us):
        return max(1, round(us * self.us))

    def _run(self, program, start_us):
        yield ("rel", self._t(start_us))
        yield from program(self)

    # primitives (generators)
    def reset(self):
        T = self.T
        self._begin(None)
        yield ("low", self._t(T["H"]))
        self._edges = []
        yield ("rel", self._t(T["I"]))
        present = self._level == 0
        yield ("rel", self._t(T["J"]))
        self._presence(self._edges)
        self._edges = None
        return present

    def _presence(self, edges):
        """tPDHIGH and tPDLOW from the edges seen after the release: the line's rise (the
        release), the device's fall, its rise. A slack of one tick each way: the model sees
        the bus a cycle late, as every device does."""
        rises = [t for t, lv in edges if lv == 1]
        if not rises:
            return
        r0 = rises[0]
        fall = next((t for t, lv in edges if lv == 0 and t > r0), None)
        if fall is None:
            return                                   # no device answered: not a violation
        end = next((t for t, lv in edges if lv == 1 and t > fall), None)
        slack = 1 / self.us
        high = (fall - r0) / self.us
        if not 15 - slack <= high <= 60 + slack:
            self.violations.append(f"t={fall}: presence {high:.1f} us after the release (tPDHIGH 15-60 us)")
        low = None if end is None else (end - fall) / self.us
        if low is None or not 60 - slack <= low <= 240 + slack:
            what = "longer than the reset's wait" if low is None else f"{low:.1f} us"
            self.violations.append(f"t={fall}: presence pulse {what} (tPDLOW 60-240 us)")
        again = None if end is None else next((t for t, lv in edges if lv == 0 and t > end), None)
        if again is not None:
            self.violations.append(f"t={again}: the line low again {(again - end) / self.us:.1f} us after "
                                   "the presence pulse (one a reset)")

    def errors(self):
        return [f"1-Wire master: {v}" for v in self.violations[:10]]

    def write_bit(self, b):
        T = self.T
        self._begin("write")
        if b:
            yield ("low", self._t(T["A"]))
            yield ("rel", self._t(T["B"]))
        else:
            yield ("low", self._t(T["C"]))
            yield ("rel", self._t(T["D"]))

    def read_bit(self):
        """Low for RL us (default A), sampled RS us after the edge (default A + E)."""
        T = self.T
        self._begin("read")
        low, at = T.get("RL", T["A"]), T.get("RS", T["A"] + T["E"])
        yield ("low", self._t(low))
        yield ("rel", self._t(at - low))
        b = self._level
        yield ("rel", self._t(T["A"] + T["E"] + T["F"] - at))
        return b

    def write(self, byte):
        for k in range(8):
            yield from self.write_bit((byte >> k) & 1)

    def read(self):
        v = 0
        for k in range(8):
            v |= (yield from self.read_bit()) << k
        return v

    def read_n(self, n):
        out = []
        for _ in range(n):
            out.append((yield from self.read()))
        return bytes(out)

    def search(self):
        """All ROMs on the bus by Maxim AN187's search: at each bit position the devices
        send the bit and its complement; 1 1 means none, differing values the bit, 0 0 a
        discrepancy, resolved as AN187 does (the last discrepancy goes 1, earlier ones
        repeat the previous path, later ones go 0)."""
        found, last_disc = [], 0
        rom = [0] * 65                              # rom[1..64], 1-based as in AN187
        while True:
            if not (yield from self.reset()):
                return found
            yield from self.write(0xF0)
            last_zero = 0
            for i in range(1, 65):
                a = yield from self.read_bit()
                b = yield from self.read_bit()
                if a and b:
                    return found
                if a != b:
                    d = a
                else:
                    d = rom[i] if i < last_disc else int(i == last_disc)
                    if d == 0:
                        last_zero = i
                rom[i] = d
                yield from self.write_bit(d)
            found.append(sum(rom[k + 1] << k for k in range(64)))
            last_disc = last_zero
            if last_disc == 0:
                return found

    def _begin(self, kind):
        """A slot (or a reset, kind None) starts now: judge the last one's end."""
        self._slot = None if kind is None else (kind, self._now)
        self._dev0, self._flagged = None, False

    def _flag(self, t, what):
        if not self._flagged:
            self.violations.append(f"t={t}: {what}")
            self._flagged = True

    def _judge_device(self, t, lv):
        """The device's lows: a 0 in a read slot (tRDV 15 us, inside the slot's 60 us) or
        presence after a reset; nothing else. The master's own drive is seen two ticks
        late at most (one tick to the bus, one to this model)."""
        s = 1 / self.us
        mine = self._drive or any(self._was_driving)
        kind, t0 = self._slot if self._slot else (None, None)
        if not lv and not mine and self._edges is None:   # (a reset listens for presence)
            since = None if t0 is None else (t - t0) / self.us
            if kind == "read" and since <= 60 + s:
                if self._dev0 is None:
                    self._dev0 = t
            elif kind == "read":
                self._flag(t, f"device held its 0 past the slot's 60 us ({since:.0f} us)")
            else:
                self._flag(t, "device pulled DQ low outside a read slot or presence"
                              + (f" ({kind} slot)" if kind else ""))
        if lv and not self._level and kind == "read" and self._dev0 is not None:
            held = (t - t0) / self.us
            if held < 15 - s:
                self._flag(t, f"device's 0 gone {held:.1f} us after the slot began (tRDV 15 us)")
            self._dev0 = None

    def step(self, t, bus):
        lv = (bus >> self.pin) & 1
        self._now = t
        if self._edges is not None and lv != self._level:
            self._edges.append((t, lv))
        self._judge_device(t, lv)
        self._level = lv
        self._was_driving = [self._drive, self._was_driving[0]]
        while self._wait <= 0 and not self.done:
            try:
                op, n = next(self._gen)
            except StopIteration:
                self.done, self._drive = True, False
                break
            self._drive, self._wait = op == "low", n
        self._wait -= 1
        return (1 << self.pin if self._drive else 0), 0
