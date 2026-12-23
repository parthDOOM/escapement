"""The puzzle chip of the 2026 ASIC reverse-engineering puzzle, as a cycle model (the reference).

The chip checks an 11 x 11 Star Battle board sent one cell per clock, row by row, and
answers with a 16-byte message on O[7:0], one byte per clock. This model was written from
the gate netlist recovered from the puzzle's GDS and is checked against that netlist
cycle by cycle (test/puzzle: random and structured runs, and a formal equivalence proof),
so it states what the gates do, including the cases the puzzle never exercises.

Pins: inputs clk, rst_n (asynchronous, active low), enable, I; outputs O[7:0], success.
Behaviour, edge by edge (every rising clk edge with rst_n high):
- each edge with enable high takes I as the next cell; edges with enable low are skipped;
- the edge that takes the 121st cell starts the check; cells after it are ignored;
- on the next edge, success shows the verdict and O the reply's first byte, then one byte
  per edge for 16 bytes; O is 0 before and after; success holds until reset;
- after a reply the chip does nothing more until rst_n goes low;
- rst_n low clears everything at once (O = 0, success = 0) and holds it there.
"""

from __future__ import annotations

from .board import Device

N = 11
CELLS = N * N

# Each cell's region, row by row (recovered from the netlist's state bits; 11 regions).
REGIONS = (
    (0, 0, 0, 0, 0, 1, 1, 2, 3, 3, 4),
    (0, 0, 5, 0, 0, 1, 2, 2, 3, 3, 4),
    (0, 0, 5, 1, 1, 1, 1, 2, 2, 3, 4),
    (0, 0, 5, 1, 6, 6, 6, 4, 2, 2, 4),
    (5, 0, 5, 1, 6, 4, 4, 4, 4, 4, 4),
    (5, 5, 5, 1, 6, 6, 6, 4, 7, 7, 7),
    (1, 1, 1, 1, 1, 1, 6, 4, 7, 8, 8),
    (1, 9, 9, 9, 6, 6, 6, 4, 7, 8, 8),
    (1, 9, 9, 10, 4, 4, 4, 4, 7, 8, 8),
    (1, 1, 9, 10, 10, 4, 4, 4, 7, 7, 7),
    (1, 9, 9, 10, 4, 4, 4, 4, 4, 4, 4),
)


def _reply(text: str) -> tuple[int, ...]:
    b = text.encode("ascii")
    return tuple(b) + (0,) * (16 - len(b))


SUCCESS = _reply("(* TWO STARS *)")
TRY_AGAIN = _reply("TRY AGAIN")
EMPTY_SKY = _reply("EMPTY SKY")
BIG_BANG = _reply("BIG BANG")
# The touching reply depends on one net that nothing drives in the GDS: two gate inputs in
# the output generator are joined to each other by Metal1/Metal2 and to no output, tie cell
# or pin (net_589 of the recovered netlist). On silicon that node floats. Its value selects
# between these two 16-byte replies (bits 1 of bytes 3 and 12, and bytes 13 and 14, differ);
# every other reply and the example VCD are the same either way. `floating` picks one.
NOT_TOUCH = {0: _reply('TWO"NOT TOUCH'),
             1: (84, 87, 79, 32, 78, 79, 84, 32, 84, 79, 85, 67, 74, 2, 16, 0)}


def verdict(cells: list[int], floating: int = 0) -> tuple[int, tuple[int, ...]]:
    """(success, reply) for a board of 121 cells (row-major, 1 = star); `floating` is the
    value taken for the undriven net (see NOT_TOUCH)."""
    assert len(cells) == CELLS
    if not any(cells):
        return 0, EMPTY_SKY
    if all(cells):
        return 0, BIG_BANG
    rows, cols, regs = [0] * N, [0] * N, [0] * N
    touch = False
    for k, c in enumerate(cells):
        if not c:
            continue
        r, q = divmod(k, N)
        rows[r] += 1
        cols[q] += 1
        regs[REGIONS[r][q]] += 1
        for dr, dq in ((0, -1), (-1, -1), (-1, 0), (-1, 1)):
            rr, qq = r + dr, q + dq
            if 0 <= rr and 0 <= qq < N and cells[rr * N + qq]:
                touch = True
    if all(x == 2 for x in rows + cols + regs):
        return (0, NOT_TOUCH[floating]) if touch else (1, SUCCESS)
    return 0, TRY_AGAIN


class StarChip:
    """Cycle model. `edge(rst_n, enable, I)` is one clock period (inputs set while clk is
    low, then clk rises) and returns (O, success) as they are just after that edge."""

    def __init__(self, floating: int = 0) -> None:
        self.floating = floating
        self.reset()

    def reset(self) -> None:
        self.cells: list[int] = []
        self.pending = False        # the 121st cell was taken on the last edge
        self.reply: tuple[int, ...] | None = None
        self.index = 0
        self.success = 0
        self.O = 0

    def edge(self, rst_n: int, enable: int, I: int) -> tuple[int, int]:  # noqa: E741
        if not rst_n:
            self.reset()
            return self.O, self.success
        if self.pending:
            self.pending = False
            self.success, self.reply = verdict(self.cells, self.floating)
            self.index = 0
        if self.reply is not None:
            self.O = self.reply[self.index] if self.index < 16 else 0
            self.index = min(self.index + 1, 16)
        elif enable and len(self.cells) < CELLS:
            self.cells.append(I & 1)
            self.pending = len(self.cells) == CELLS
        return self.O, self.success


# ---- driving the emulator (firmware/puzzle_chip.asm) on the ISS, the RTL and the bench --

class StarChipDriver:
    """The host side of the puzzle chip's pins, as a bank B device: clk on B0, rst_n on B1,
    enable on B2, I on B3 (success, B4, is the chip's output).

    Cycle k's inputs change at the falling edge before rising edge k, which comes at
    `start + k * period`; clk is high for `high` ticks of each period. Before the first
    falling edge, clk and rst_n are low. `levels(t)` gives the four input levels at tick t.
    The driver records the bank B levels it sees (success is B4) and `probe`, a device for
    bank A, records O; `observed()` reads both just before each rising edge.
    """

    def __init__(self, seq, period: int, high: int, start: int = 2000):
        if not 0 < high < period:
            raise ValueError("clk high must be between 0 and the period")
        self.seq, self.period, self.high, self.start = list(seq), period, high, start
        self.seen_b: dict[int, int] = {}
        self.probe = LevelProbe()

    def rise(self, k: int) -> int:
        return self.start + k * self.period

    def end(self) -> int:
        return self.rise(len(self.seq)) + self.period

    def levels(self, t: int) -> int:
        low = self.period - self.high
        # cycle k's inputs hold from rise(k) - low until rise(k + 1) - low
        k = (t - self.start + low) // self.period
        if k < 0:
            return 0
        # after the sequence: keep clocking, rst_n as it was, enable and I low
        r, e, i = self.seq[k] if k < len(self.seq) else (self.seq[-1][0], 0, 0)
        clk = int(t - self.rise(k) < self.high and t >= self.rise(k))
        return clk | r << 1 | e << 2 | i << 3

    def step(self, t: int, bus: int) -> tuple[int, int]:
        self.seen_b[t] = bus            # the level at t - 1 (devices see the last cycle)
        v = self.levels(t)
        return (~v & 0xF, v & 0xF)

    def errors(self) -> list[str]:
        return []

    def expected(self, model_cls=None, floating: int = 0) -> list[tuple[int, int]]:
        """(O, success) the chip shows just before each rising edge k >= 1: the model's
        output after edge k - 1, or the reset values if rst_n is already low in cycle k."""
        m = (model_cls or StarChip)(floating)
        after = [m.edge(*x) for x in self.seq]
        return [(0, 0) if self.seq[k][0] == 0 else after[k - 1] for k in range(1, len(self.seq))]

    def observed(self) -> list[tuple[int, int]]:
        """(O, success) as they were just before each rising edge k >= 1."""
        return [(self.probe.seen[self.rise(k)], (self.seen_b[self.rise(k)] >> 4) & 1)
                for k in range(1, len(self.seq))]


class LevelProbe(Device):
    """A bank A device that drives nothing and records the level it sees at each tick
    (the level of the tick before)."""

    def __init__(self) -> None:
        self.seen: dict[int, int] = {}

    def step(self, t: int, bus: int) -> tuple[int, int]:
        self.seen[t] = bus
        return 0, 0

    def errors(self) -> list[str]:
        return []
