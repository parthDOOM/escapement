"""PS/2 host model: receives device-to-host frames and checks them.

The DEVICE (the chip) drives CLK and DATA open-drain. A frame is 11 bits, each sampled
by the host on a falling CLK edge: start (0), 8 data bits LSB first, odd parity, stop (1).

Sources (IBM, the last editions; PS/2 has no later standard):
  [CI] "Personal System/2 Hardware Interface Technical Reference: Common Interfaces"
       (84F9735, Oct 1990; its Keyboard/Auxiliary Device Controller pages of September
       1991): "System Receiving Data", steps 1-7, with Figure 8 (T1-T5).
  [KB] "Keyboards (101- and 102-Key)" (October 1990): "Data Output", "Data Input".

Timing checked ([CI] Figure 8): T1, DATA change to CLK fall, 5-25 us, the start bit's
included; T2, CLK rise to DATA change, at least 5 us (its maximum, T4 - 5, is T1's 5 us
again); T3 and T4, CLK low and high, 30-50 us each (so a clock period of 60-100 us).
T5 lets the host inhibit up to 50 us after clock 11 and still stop the next byte, drawn
from the 11th clock's rising edge: the device begins a frame only after CLK has been high
for 50 us ("CLK high before the start bit").

terminate: [(k, n), ...] - act as a host that stops a byte part way ([CI] step 3: "The
system can terminate transmission anytime during the first 10 clock cycles"; [KB] Data
Output: line contention). In the attempt made while k bytes have been received, 10 us
after the device's n-th clock rises (n = 0: after the start bit's DATA fall; n <= 9, so
the pull comes before the 10th clock), the host pulls CLK low for TERM_US. The device
checks CLK "at intervals not exceeding 100 microseconds" ([CI] step 3), so after 100 us
it must have stopped: a DATA change later than that is a violation, and DATA must be high
(released) and CLK free when the host lets go. The bits so far are dropped (`cut`,
`contentions`); the device must send the byte again from the start.

rts: [(t_us, give_up_us), ...] - from t_us, once the bus is idle, act as a host that asks
to send ([KB] Data Input): CLK low for RTS_CLK_US ("more than 60 microseconds"), DATA
pulled low, CLK let go. A device that takes no commands (ps2_device) must not clock while
DATA is held low ([KB] Data Output: it sends only when CLK and DATA are both high), and
this host gives up after give_up_us and lets DATA go. Counted in `requests`.

hold: act as a PC that inhibits after every frame, as a real one does (test_real_devices:
53 us after the 11th falling edge, for 250 or 525 us): CLK held low from hold[0] to
hold[1] us after each frame's last falling edge. The host knows its own edges; while it
holds CLK low (outside a terminate) the device must leave DATA alone.

inhibits: for a recording of a real host, which holds CLK low to inhibit the device (for
at least 100 us, at any time). A CLK low of 100 us or more is then the host's, not a
clock: it is counted (`inhibits`), its falling edge is no bit (the checks made there are
withdrawn), and a frame it cuts short is dropped (`cut`; the device sends it again). A
host that starts inhibiting as a frame's 11th clock ends can make that last falling edge
itself, or leave a glitch of a microsecond before its own. The strict default, for the
chip, flags any long CLK low.
"""

from __future__ import annotations

from .board import Device

TERM_US = 250.0          # a terminating host holds CLK low this long
TERM_AFTER_US = 10.0     # and pulls it this long after the device's clock rises
CHECK_US = 100.0         # [CI] step 3: the device looks at CLK at least this often
RTS_CLK_US = 100.0       # a request to send: CLK low this long first ([KB]: > 60 us)


class Ps2Host(Device):
    def __init__(self, clk: int, data: int, tick_ns: float = 40.0, inhibits: bool = False,
                 hold: tuple[float, float] | None = None, terminate=(), rts=()):
        self.rests(tick_ns, clk=(clk, 1, 2000), data=(data, 1, 2000))
        self.clk, self.data, self.inhibit_ok, self.hold = clk, data, inhibits, hold
        self.terminate = list(terminate)
        self.rts = sorted(rts)
        self.inhibits = self.contentions = self.requests = 0
        self.cut: list[list[int]] = []
        self.us = 1000.0 / tick_ns            # ticks per microsecond
        self.bytes: list[int] = []
        self.violations: list[str] = []
        self._bits: list[int] = []
        self._pclk, self._pdata = 1, 1
        self._t_fall = self._t_rise = None
        self._t_data = -10**9
        self._t_low, self._mark = None, 0
        self._held = self._dheld = None       # this host's own CLK / DATA low (from, to)
        self._drove = self._drove_prev = False
        self._ddrove = self._ddrove_prev = False
        self._term = None                     # tick this host pulls CLK to cut a byte
        self._rts_win = None                  # DATA held low, CLK free: no device clock

    def _chk(self, t, what, ticks, lo_us, hi_us):
        us = ticks / self.us
        if hi_us is None and us < lo_us - 0.1:
            self.violations.append(f"t={t}: {what} {us:.1f} us, under {lo_us} us")
        elif hi_us is not None and not (lo_us - 0.1 <= us <= hi_us + 0.1):
            self.violations.append(f"t={t}: {what} {us:.1f} us outside {lo_us}-{hi_us} us")

    def _arm(self, t, n):
        """The device's n-th clock rose (n = 0: its start bit fell) at t."""
        if self._term is None and self.terminate and self.terminate[0] == (len(self.bytes), n):
            self.terminate.pop(0)
            a = t + TERM_AFTER_US * self.us
            self._term, self._held = a, (a, a + TERM_US * self.us)

    def _end_term(self, t, clk, data):
        """This host lets CLK go after cutting a byte: the device must have stopped."""
        if not data:
            self.violations.append(f"t={t}: DATA still low as the host lets CLK go after "
                                   f"line contention (the device did not stop)")
        if not clk:
            self.violations.append(f"t={t}: CLK held low by the device as the host lets "
                                   f"it go after line contention")
        self.cut.append(self._bits)
        self.contentions += 1
        self._bits, self._t_fall, self._term = [], None, None

    def step(self, t, bus):
        clk, data = (bus >> self.clk) & 1, (bus >> self.data) & 1
        if (self.rts and self._held is None and self._dheld is None and self._term is None
                and not self._bits and clk and data and t >= self.rts[0][0] * self.us):
            give = self.rts.pop(0)[1] * self.us
            b = t + RTS_CLK_US * self.us
            self._held, self._dheld = (t, b), (b - 10 * self.us, b + give)
            self._rts_win = (b, b + give)
            self.requests += 1
        dclk = self._held is not None and self._held[0] <= t < self._held[1]
        ddat = self._dheld is not None and self._dheld[0] <= t < self._dheld[1]
        if self._held is not None and t >= self._held[1]:
            self._held = None
        if self._dheld is not None and t >= self._dheld[1]:
            self._dheld = None
        if self._rts_win is not None and t >= self._rts_win[1]:
            self._rts_win = None
        # the bus shows last step's drive: own now, was one step before
        own, was = self._drove, self._drove_prev
        self._drove_prev, self._drove = own, dclk
        down, dwas = self._ddrove, self._ddrove_prev
        self._ddrove_prev, self._ddrove = down, ddat
        if was and not own and self._term is not None:
            self._end_term(t, clk, data)
        if data != self._pdata and down == dwas:           # the device's DATA change
            if self._term is not None and t >= self._term:
                if t - self._term > CHECK_US * self.us:
                    self.violations.append(
                        f"t={t}: DATA changed {(t - self._term) / self.us:.1f} us after the "
                        f"host pulled CLK low (line contention): the device checks CLK at "
                        f"least every {CHECK_US:g} us")
            elif own and was:
                self.violations.append(f"t={t}: DATA changed while the host holds CLK low")
            elif clk and not own and self._t_rise is not None:
                if self._bits:
                    self._chk(t, "CLK rise to DATA", t - self._t_rise, 5, None)
                elif not data:                     # a start bit: the device begins
                    self._chk(t, "CLK high before the start bit", t - self._t_rise, 50, None)
            self._t_data = t
            if not data and not self._bits and clk:
                self._arm(t, 0)
        if clk != self._pclk and own != was:      # this host's pull or release: no clock
            if clk:
                self._t_rise = t                   # CLK high from here
        elif clk != self._pclk:
            if clk == 0:                                   # falling edge: sample
                if self._rts_win is not None and self._rts_win[0] <= t:
                    self.violations.append(f"t={t}: the device pulled CLK low while the "
                                           f"host held DATA low (a request to send)")
                self._t_low, self._mark = t, len(self.violations)
                if self._t_rise is not None and self._bits:
                    self._chk(t, "CLK high", t - self._t_rise, 30, 50)
                if self._t_fall is not None and self._bits:
                    self._chk(t, "clock period", t - self._t_fall, 60, 100)
                if (t - self._t_data) / self.us < 5:
                    self.violations.append(f"t={t}: DATA changed {(t - self._t_data) / self.us:.1f} us before the falling edge")
                if self._t_rise is not None and self._t_data > self._t_rise:
                    self._chk(t, "DATA to CLK fall", t - self._t_data, 5, 25)
                elif not self._bits and self._t_rise is None and self._t_data >= 0:
                    self._chk(t, "DATA to CLK fall", t - self._t_data, 5, 25)   # 1st frame
                self._t_fall = t
                self._bits.append(data)
                if len(self._bits) == 11:
                    self._frame(t)
            else:
                low = t - self._t_fall if self._t_fall is not None else None
                if self.inhibit_ok and self._t_low is not None and (t - self._t_low) / self.us >= 100:
                    self.inhibits += 1                     # the host's, not a clock
                    if self._bits:                         # its falling edge was no bit
                        del self.violations[self._mark:]
                        if self._bits[:-1]:
                            self.cut.append(self._bits[:-1])
                    self._bits, self._t_fall = [], None
                elif low is not None:
                    self._chk(t, "CLK low", low, 30, 50)
                self._t_rise = t
                if self._bits and len(self._bits) <= 9:
                    self._arm(t, len(self._bits))
        self._pclk, self._pdata = clk, data
        return (1 << self.clk if dclk else 0) | (1 << self.data if ddat else 0), 0

    def _frame(self, t):
        b = self._bits
        self._bits = []
        byte = sum(bit << i for i, bit in enumerate(b[1:9]))
        if b[0] != 0:
            self.violations.append(f"t={t}: start bit not 0")
        if (sum(b[1:9]) + b[9]) % 2 != 1:
            self.violations.append(f"t={t}: parity error on 0x{byte:02x}")
        if b[10] != 1:
            self.violations.append(f"t={t}: stop bit not 1")
        self.bytes.append(byte)
        self._t_fall = self._t_rise = None
        if self.hold:
            self._held = (t + self.hold[0] * self.us, t + self.hold[1] * self.us)

    def errors(self):
        out = list(self.violations[:5])
        if self.terminate:
            out.append(f"terminations never made: {self.terminate}")
        if self.rts:
            out.append(f"requests to send never made: {self.rts}")
        return out
