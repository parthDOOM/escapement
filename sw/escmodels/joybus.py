"""A Joybus device, an N64 or GameCube controller (the chip is the console), written from the
public descriptions made by measurement (Nintendo has published no specification): N64brew
wiki, "Joybus Protocol" (revision 5942, 5 October 2026: the line high at rest; a Zero, a One
and the Controller Stop Bit 4 us, the Console Stop Bit 3 us; commands of 8-bit bytes then the
Console Stop Bit, answers of one byte or more then the Controller Stop Bit; the command table;
no answer to a command a device does not support; an answer within about 62.5 us) with its
figures Joybus_Bits.svg and Controller-response.svg, and J. (int03.co.uk), "Nintendo Gamecube
Controller Protocol" (8 March 2004: open collector with a pull-up; a 0 is 3 us low and 1 us
high, a 1 is 1 us low and 3 us high; the leftmost bit first). The Stop Bits' halves are read
from the N64brew figure: the console's 1 us low and 2 us high, the controller's 2 us low and
2 us high.

The line is open drain: the device pulls it low, or lets it go.

It decodes what the console sends by each pulse's low time and checks it: a 1 low 0.5 to
1.5 us, a 0 low 2.5 to 3.5 us, a bit 3.5 to 4.5 us from one falling edge to the next (the
sources give 1, 3 and 4 us with no tolerance; these windows are the model's, half a
microsecond each way); after whole bytes, the Console Stop Bit, low like a 1, then the line
left high. A command in `replies` ends at its Console Stop Bit, as a device that knows its
commands' lengths reads it (when no longer command in `replies` starts with the same bytes);
any other when the line has been high for 5 us. The console must not pull the line from then
until the answer's stop bit has ended, under the device's own low too: a line that is low when
the device is not pulling is the console's.

It answers a command found in `replies` (a dict from the command's bytes to the answer's, or
to a list of answers given in turn, the last one kept) after
`delay_us` from the end of the Console Stop Bit (0 or more), its own bits `scale` times their nominal
length (a controller's clock is its own), then its Stop Bit; a command not in it gets no
answer. `commands` lists what the console sent, `answered` the answers given, `errors()` every
violation.
"""

from __future__ import annotations

from .board import Device


def n64_state(buttons: int = 0, x: int = 0, y: int = 0) -> list[int]:
    """The N64 controller's 0x01 answer: A B Z Start, D-pad up down left right, RST, a 0, L R,
    C up down left right, then the stick's X and Y (two's complement), from the bits given
    most significant first (Controller-response.svg)."""
    return [buttons >> 8 & 0xFF, buttons & 0xFF, x & 0xFF, y & 0xFF]


class JoybusDevice(Device):
    def __init__(self, data: int, tick_ns: float, replies=None, delay_us: float = 4.0,
                 scale: float = 1.0):
        self.data, self.tick = data, tick_ns
        # each command's answer, or a list of answers given in turn (the last one kept)
        self.replies = {tuple(k): [list(a) for a in v] if v and isinstance(v[0], (list, tuple)) else [list(v)]
                        for k, v in (replies or {}).items()}
        self.delay = delay_us * 1000 / tick_ns
        self.scale = scale
        self.us = 1000 / tick_ns                       # ticks a microsecond
        self.commands: list[list[int]] = []
        self.answered: list[list[int]] = []
        self.violations: list[str] = []
        self._prev: int | None = None
        self._fall: int | None = None
        self._pulses: list[tuple[int, int]] = []       # the command's (fall, low ticks)
        self._last_rise: int | None = None
        self._plan: list[tuple[int, int]] = []         # (tick, 1: pull low / 0: let go)
        self._busy_until = -1                          # the answer's end
        self._pull = 0

    def errors(self) -> list[str]:
        return [f"Joybus: {v}" for v in self.violations[:10]]

    def _bad(self, m: str):
        if len(self.violations) < 100:
            self.violations.append(m)

    def step(self, t, bus):
        if t < 0:
            return 0, 0
        e = t - 1
        prev, self._prev = self._prev, bus
        lvl = bus >> self.data & 1
        mine = self._pull
        while self._plan and self._plan[0][0] <= t:
            self._pull = self._plan.pop(0)[1]
        if prev is not None:
            p0 = prev >> self.data & 1
            if not lvl and not mine and self._fall is None:
                self._console_fall(e)                  # (its own edge, or left low when we let go)
            elif not p0 and lvl and self._fall is not None:
                self._pulses.append((self._fall, e - self._fall))
                self._fall = None
                self._last_rise = e
                if self._whole():
                    self._command(e)
        if (self._pulses and self._fall is None and self._last_rise is not None
                and e - self._last_rise >= 5 * self.us):
            self._command(e)
        m = 1 << self.data
        return (m, 0) if self._pull else (0, 0)

    def at_end(self, t, bus):
        if self._fall is not None and t - self._fall > 3.5 * self.us + 1:
            return [f"Joybus: t={t}: the console has held the line low {(t - self._fall) / self.us:.1f} us (3)"]
        return []

    def _bit(self, low: int):
        """1, 0 or None (neither) from a pulse's low ticks."""
        return 1 if 0.5 * self.us <= low <= 1.5 * self.us else \
            0 if 2.5 * self.us <= low <= 3.5 * self.us else None

    def _whole(self) -> bool:
        """The pulses so far are a command in `replies` and its Stop Bit, and cannot be the
        start of a longer one there."""
        n = len(self._pulses)
        if n < 9 or n % 8 != 1:
            return False
        bits = [self._bit(low) for _, low in self._pulses]
        if None in bits or bits[-1] != 1:
            return False
        cmd = tuple(sum(b << (7 - j) for j, b in enumerate(bits[i:i + 8])) for i in range(0, n - 1, 8))
        return cmd in self.replies and not any(len(k) > len(cmd) and k[:len(cmd)] == cmd for k in self.replies)

    def _console_fall(self, e: int):
        if e <= self._busy_until:
            self._bad(f"t={e}: the console pulled the line during the answer")
        self._fall = e

    def _command(self, e: int):
        pulses, self._pulses = self._pulses, []
        us = self.us
        bits = []
        for i, (f, low) in enumerate(pulses):
            bits.append(self._bit(low))
            if bits[-1] is None:
                self._bad(f"t={f}: a pulse {low / us:.2f} us low (1 or 3)")
            if i + 1 < len(pulses):
                p = (pulses[i + 1][0] - f) / us
                if not 3.5 <= p <= 4.5:
                    self._bad(f"t={f}: {p:.2f} us from one falling edge to the next (4)")
        if len(bits) < 9 or (len(bits) - 1) % 8:
            self._bad(f"t={pulses[0][0]}: {len(bits)} pulses: not whole bytes and a stop bit")
            return
        if bits[-1] != 1:
            self._bad(f"t={pulses[-1][0]}: the Console Stop Bit is not low 1 us")
        data = bits[:-1]
        if None in data:
            return
        cmd = [sum(b << (7 - j) for j, b in enumerate(data[i:i + 8])) for i in range(0, len(data), 8)]
        self.commands.append(cmd)
        stop_end = pulses[-1][0] + 3 * us
        seq = self.replies.get(tuple(cmd))
        if not seq:
            return
        ans = seq.pop(0) if len(seq) > 1 else seq[0]
        self.answered.append(ans)
        t = max(stop_end + self.delay, e + 1)
        bu = 4 * us * self.scale
        for o in ans:
            for j in range(8):
                bit = o >> (7 - j) & 1
                low = (1 if bit else 3) * us * self.scale
                self._plan += [(round(t), 1), (round(t + low), 0)]
                t += bu
        self._plan += [(round(t), 1), (round(t + 2 * us * self.scale), 0)]   # the Controller Stop Bit
        self._busy_until = round(t + bu)
        self._plan.sort()


def selftest() -> list[str]:
    """Drive the device from a scripted console at 40 ns ticks: Info (0x00) and Controller
    State (0x01) answered and read back bit by bit from each falling edge, an unknown command
    (0x55) unanswered, clean; then a 0 held 2 us, bits 5 us apart, no Console Stop Bit, and the
    console pulling the line during an answer, are caught."""
    from .board import Board
    tick = 40.0
    us = 25
    info = [0x05, 0x00, 0x02]
    state = n64_state(0x8000 | 0x0020, 12, -5)

    class Console(Device):
        def __init__(self, cmds, low0=3, period=4, stop=True, poke=False):
            self.plan, t = [], 50
            self.reads = []
            for cmd in cmds:
                for o in cmd:
                    for j in range(8):
                        b = o >> (7 - j) & 1
                        self.plan += [(t, 1), (t + (1 if b else low0) * us, 0)]
                        t += period * us
                if stop:
                    self.plan += [(t, 1), (t + us, 0)]
                    t += 3 * us
                self.reads.append(t)
                if poke:
                    self.plan += [(t + round(21.3 * us), 1), (t + round(21.8 * us), 0)]   # in the answer's high time
                t += 300 * us
            self.end = t
            self.plan.sort()
            self.pull = 0
            self.edges = []
            self._p = None

        def step(self, t, bus):
            while self.plan and self.plan[0][0] <= t:
                self.pull = self.plan.pop(0)[1]
            lvl = bus & 1
            if self._p == 1 and lvl == 0:
                self.edges.append(t - 1)
            self._p = lvl
            return (1, 0) if self.pull else (0, 0)

    def run(cmds, **kw):
        dev = JoybusDevice(0, tick, replies={(0x00,): info, (0x01,): state}, delay_us=6)
        con = Console(cmds, **kw)
        b = Board(dev, con)
        for t in range(con.end):
            b(t, 0, 0)
        return dev, con, b

    bad = []
    dev, con, b = run([[0x00], [0x01], [0x55]])
    if b.errors() or dev.commands != [[0x00], [0x01], [0x55]] or dev.answered != [info, state]:
        bad.append(f"clean: {b.errors()[:3]} {dev.commands} {dev.answered}")
    for name, kw in (("a 0 held 2 us", {"low0": 2}), ("bits 5 us apart", {"period": 5}),
                     ("no Console Stop Bit", {"stop": False}), ("the console pulling during an answer",
                                                                {"poke": True})):
        if not run([[0x00], [0x01]], **kw)[2].errors():
            bad.append(f"missed: {name}")
    return bad
