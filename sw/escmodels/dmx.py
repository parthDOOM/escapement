"""DMX512 receiver with the timing checks of ANSI E1.11-2024 (DMX512-A; Tables 6 and 7
are the 2008 edition's, with Table 7's BREAK given a maximum, and clause 9.1 new).

A slot is a start bit, 8 data bits LSB first and two stop bits (Table 5) at 250 kbit/s.
The limits are Table 6's, the output of a transmitting UART, when the model judges a
transmitter (`table="tx"`, the default), or Table 7's, what a receiver must accept
(`table="rx"`):

                      Table 6 (tx)       Table 7 (rx)
    bit time          3.92 - 4.08 us     3.92 - 4.08 us
    BREAK             >= 92 us           88 us - < 1 s
    MARK AFTER BREAK  12 us - < 1 s      8 us - < 1 s
    mark between slots, mark before break: < 1 s
    BREAK to BREAK    1204 us - 1 s      1196 us - 1.25 s

A low longer than a slot but shorter than a break is an invalid break. A packet holds at
most 513 slots (the START Code and 512 data slots, 8.1). A stop bit sampled low that does
not begin a break is a framing error, reported; as clause 9.1 has a receiver do, that slot
and every later slot of the packet are discarded. Each packet is recorded with its measured
break and mark-after-break times and its slots.
"""

from __future__ import annotations

from .board import Device

TABLES = {
    "tx": dict(brk=92.0, brk_max=None, mab=12.0, b2b=1204.0, b2b_max=1.0e6),
    "rx": dict(brk=88.0, brk_max=1.0e6, mab=8.0, b2b=1196.0, b2b_max=1.25e6),
}
BIT_US = (3.92, 4.08)
MARK_MAX_US = 1.0e6                                    # MAB, mark between slots, MBB: < 1 s


class DmxRx(Device):
    def __init__(self, pin: int, clock_hz: float = 25e6, table: str = "tx"):
        self.pin, self.table = pin, table
        self.lim = TABLES[table]
        self.tick_us = 1e6 / clock_hz
        self.bit = 4.0 / self.tick_us                  # ticks per bit (nominal)
        self.break_min = self.lim["brk"] / self.tick_us
        self.rx_break = TABLES["rx"]["brk"] / self.tick_us   # a low this long is a break
        self.mab_min = self.lim["mab"] / self.tick_us
        self.packets: list[dict] = []                  # {break_us, mab_us, slots}
        self.violations: list[str] = []
        self._prev = None
        self._low_since = None                         # start of the current low
        self._high_since = None                        # start of the current high
        self._rise = None                              # end of the last break
        self._brk_fall = None                          # start of the last break
        self._pkt = None                               # packet being received
        self._slot = None                              # tick of the current start bit
        self._acc = 0
        self._framing = None                           # tick a stop bit was sampled low

    def _v(self, msg):
        self.violations.append(f"{msg} (E1.11 Table {'6' if self.table == 'tx' else '7'})")

    def _finish(self):
        if self._pkt is not None:
            if len(self._pkt["slots"]) > 513:
                self._v(f"packet of {len(self._pkt['slots'])} slots, more than 513")
            self.packets.append(self._pkt)
        self._pkt = None

    def step(self, t, bus):
        lvl = (bus >> self.pin) & 1
        if self._prev is None:
            self._prev = lvl
            if lvl:
                self._high_since = t
            return 0, 0
        if self._prev and not lvl:                     # falling edge
            if self._high_since is not None and (t - self._high_since) * self.tick_us >= MARK_MAX_US:
                self._v(f"t={t}: mark of {(t - self._high_since) * self.tick_us / 1e6:.2f} s")
            self._low_since = t
            if self._slot is not None:                 # an edge inside a slot: on a bit boundary
                d = (t - self._slot) * self.tick_us
                self._bit_edge(t, d)
            elif self._pkt is not None:
                if not self._pkt["slots"] and self._pkt["mab_us"] is None:
                    mab = t - self._rise
                    self._pkt["mab_us"] = mab * self.tick_us
                    if mab < self.mab_min:
                        self._v(f"t={t}: mark after break {mab * self.tick_us:.2f} us, "
                                f"under {self.lim['mab']:.0f}")
                self._slot, self._acc = t, 0
        elif lvl and not self._prev:                   # rising edge
            self._high_since = t
            low = t - self._low_since if self._low_since is not None else 0
            if self._slot is not None:
                self._bit_edge(t, (t - self._slot) * self.tick_us)
            if low >= self.rx_break:
                if low < self.break_min:
                    self._v(f"t={t}: break {low * self.tick_us:.2f} us, under {self.lim['brk']:.0f}")
                if self.lim["brk_max"] and low * self.tick_us >= self.lim["brk_max"]:
                    self._v(f"t={t}: break {low * self.tick_us / 1e6:.2f} s, not under 1 s")
                if self._brk_fall is not None:
                    b2b = (self._low_since - self._brk_fall) * self.tick_us
                    if not self.lim["b2b"] <= b2b <= self.lim["b2b_max"]:
                        self._v(f"t={t}: break to break {b2b:.1f} us, outside "
                                f"{self.lim['b2b']:.0f} us to {self.lim['b2b_max'] / 1e6:.2f} s")
                self._brk_fall = self._low_since
                self._finish()
                self._slot = None
                self._rise = t
                self._pkt = {"break_us": low * self.tick_us, "mab_us": None, "slots": []}
            elif low > 9.5 * self.bit and self._pkt is not None:
                self._v(f"t={t}: invalid break, low {low * self.tick_us:.1f} us")
                self._finish()
                self._slot = None
            elif self._framing is not None:
                self._v(f"t={self._framing}: stop bit low (a framing error), not a break")
                if self._pkt is not None:
                    self._pkt["discard"] = True        # 9.1: this slot and every later one
            self._framing = None
        if self._slot is not None:                     # sample each bit at its centre
            k = int((t - self._slot) / self.bit)
            centre = self._slot + (k + 0.5) * self.bit
            if centre <= t < centre + 1:
                if k == 0 and lvl:
                    self._slot = None                  # a glitch, not a start bit
                elif 1 <= k <= 8:
                    self._acc |= lvl << (k - 1)
                elif k in (9, 10) and not lvl:
                    self._slot, self._framing = None, t   # a break starts, or a framing error
                elif k == 10:
                    if not self._pkt.get("discard"):
                        self._pkt["slots"].append(self._acc)
                    self._slot = None
        self._prev = lvl
        return 0, 0

    def _bit_edge(self, t, d_us):
        """An edge d_us after the slot's start bit lies on a bit boundary k: its bit time
        d_us / k must be within 3.92 to 4.08 us."""
        k = round(d_us / 4.0)
        if 1 <= k <= 10:
            b = d_us / k
            if not BIT_US[0] - 1e-9 <= b <= BIT_US[1] + 1e-9:
                self._v(f"t={t}: bit time {b:.3f} us, outside 3.92 to 4.08")

    def errors(self):
        return list(self.violations[:10])
