#!/usr/bin/env python3
"""The puzzle chip's board and its reply to the solution, the reply read off the simulator's pins.

    python scripts/puzzle_figure.py            # writes docs/img/puzzle-chip.svg; --check: fails if it is out of date"""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
for p in ("sw", "scripts", "test/puzzle"):
    sys.path.insert(0, str(REPO / p))
from escasm import assemble_file  # noqa: E402
from esciss import Machine  # noqa: E402
from escmodels import Board, SplitBoard  # noqa: E402
from escmodels.starchip import CELLS, N, REGIONS, StarChipDriver  # noqa: E402
from stimuli import frame, solution  # noqa: E402
from takeover_figure import BLUE, GREEN, GREY, text  # noqa: E402

OUT = REPO / "docs" / "img" / "puzzle-chip.svg"
FILL = ("#ddf4ff", "#fff8c5", "#dafbe1", "#ffebe9", "#eaeef2", "#fbefff", "#ffe2cc", "#c8f0ee", "#f6d5e5", "#e2e0ff", "#e8efc4")
INK = "#1f2328"
CELL, BX, BY = 28, 20, 48                      # the board
X0, STEP, BEFORE, EDGES = 402, 22, 8, 24       # the waveform: 8 cells, then the reply


def run():
    """The levels of the four inputs, success and O on every tick, and the driver."""
    image = assemble_file(REPO / "firmware" / "puzzle_chip.asm")
    period = image.symbols["CLK_PERIOD"]
    drv = StarChipDriver(frame(solution(), post=EDGES), period, period // 2)
    m = Machine(image, board=Board(drv.probe, pullups=0, record=False),
                board_b=SplitBoard(drv, outputs=0x10, pullups=0, record=False))
    m.run(drv.end(), stop_when_idle=False)
    assert not m.fault_valid and drv.observed() == drv.expected()
    return drv


def board():
    s = [text(BX, 28, "the board the chip accepts", INK)]
    for k, star in enumerate(solution()):
        r, c = divmod(k, N)
        x, y = BX + c * CELL, BY + r * CELL
        s.append(f"<rect x='{x}' y='{y}' width='{CELL}' height='{CELL}' fill='{FILL[REGIONS[r][c]]}' stroke='#d0d7de'/>")
        if star:
            s.append(text(x + CELL // 2, y + 21, "★", INK, 19, "middle"))
    d = ""
    for r in range(N):
        for c in range(N):
            x, y = BX + c * CELL, BY + r * CELL
            if c and REGIONS[r][c] != REGIONS[r][c - 1]:
                d += f"M{x} {y}v{CELL}"
            if r and REGIONS[r][c] != REGIONS[r - 1][c]:
                d += f"M{x} {y}h{CELL}"
    return s + [f"<path d='{d}M{BX} {BY}h{N * CELL}v{N * CELL}h-{N * CELL}z' fill='none' stroke='{INK}' stroke-width='2'/>"]


def wave(drv):
    first = 3 + 1 + CELLS - BEFORE                 # stimuli.frame: three edges in reset, one idle, then the cells
    t0 = drv.rise(first) - drv.period // 2
    x = lambda t: round(X0 + (t - t0) * STEP / drv.period, 1)
    end = t0 + EDGES * drv.period
    ticks = range(t0, end)
    level = lambda t: (drv.seen_b[t + 1], drv.probe.seen[t + 1])
    s = [text(X0, 28, "its last eight cells, and the reply", INK)]
    for name, pin, colour, y in (("clk", 0, GREY, 78), ("enable", 2, GREY, 132), ("I", 3, GREEN, 186), ("success", 4, BLUE, 240)):
        at = lambda t: y - 22 * (level(t)[0] >> pin & 1)
        d = f"M{x(t0)} {at(t0)}" + "".join(f"H{x(t)}V{at(t)}" for t in ticks[1:] if at(t) != at(t - 1))
        s += [f"<path d='{d}H{x(end)}' fill='none' stroke='{colour}' stroke-width='2.5'/>", text(X0 - 8, y - 4, name, GREY, 13, "end")]
    s.append(text(X0 - 8, 294, "O", GREY, 13, "end"))
    shown, a = "", t0
    for t in list(ticks[1:]) + [end]:
        if t == end or level(t)[1] != level(a)[1]:
            byte, wide = level(a)[1], x(t) - x(a)
            fill = "#ddf4ff" if byte else "#ffffff"
            s.append(f"<rect x='{x(a)}' y='276' width='{wide:.1f}' height='26' fill='{fill}' stroke='{BLUE}'/>")
            if byte:
                shown += chr(byte)
                s.append(text(round((x(a) + x(t)) / 2, 1), 294, "␣" if byte == 32 else chr(byte), INK, 14, "middle"))
            a = t
    assert shown == "(* TWO STARS *)", shown
    return s


def draw():
    h = BY + N * CELL + 20
    return "\n".join(
        [f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 960 {h}' width='960' height='{h}' role='img' "
         f"aria-label='The Star Battle board the puzzle chip accepts, and its reply, (* TWO STARS *), one byte a clock.'>",
         f"<rect width='960' height='{h}' rx='10' fill='#ffffff' stroke='#d0d7de'/>"] + board() + wave(run()) + ["</svg>"]) + "\n"


if __name__ == "__main__":
    svg = draw()
    if "--check" not in sys.argv:
        OUT.write_text(svg, encoding="utf-8", newline="\n")
    elif not OUT.exists() or OUT.read_text(encoding="utf-8") != svg:
        sys.exit(f"{OUT} is out of date: run {sys.argv[0]}")
