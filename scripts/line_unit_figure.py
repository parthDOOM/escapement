#!/usr/bin/env python3
"""The same ten bits sent by the line unit under five configurations, drawn from runs on the simulator.

    python scripts/line_unit_figure.py            # writes docs/img/line-unit-codes.svg; --check: fails if it is out of date"""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "sw"))
sys.path.insert(0, str(REPO / "scripts"))
from escasm import assemble  # noqa: E402
from esciss import Machine  # noqa: E402
from takeover_figure import BLUE, GREEN, GREY, text  # noqa: E402

OUT = REPO / "docs" / "img" / "line-unit-codes.svg"
BITS = [0, 1, 0, 0, 0, 0, 0, 1, 1, 0]
TX, DIFF, NRZI, IDLE, EXT = 1 << 20, 1 << 9 | 1 << 3, 1 << 10, 1 << 18, 1 << 25     # data on pin 0, the second pin is 1
CAN = 5 << 12 | 1 << 15                                         # after five equal bits, their complement
SRC = """.entry 0, main
.own 0, 0
.own 1, 0
.tape 0xF0, {}, {}, {}, {}, {}
.tape 0, {}
main: MOVI r0, 0xF0
 MOVHI r0, 0x3000
 LINE r0
 ADDT 0xFFFFFF
 GETL r1
 ADDT 64
 MOVI r0, 0x0A00
 SEND r0
 ADDT 0xFFFFFF
 GETL r1
 HALT
"""
# name, a note, the names of the pins, W0 to W4, ticks a bit
ROWS = [
    ("USB", "NRZI: a 0 is a change", ("D−", "D+"), (TX | IDLE | DIFF | NRZI | 6 << 12, 16 | 8 << 20, 0, 0, 0), 16),
    ("CAN", "a stuff bit after five equal", ("TXD",), (TX | IDLE | CAN, 16 | 8 << 20, 0, 0, 0), 16),
    ("10BASE-T", "two cells: high-low, low-high", ("TD+", "TD−"),
     (TX | IDLE | DIFF, 8, EXT, 1 | 0b01 << 3 | 0b10 << 11, 0), 16),
    ("SPI", "two cells, and a clock", ("MOSI", "SCK"),
     (TX | IDLE | DIFF, 8, EXT, 1 | 0b11 << 11 | 1 << 19 | 0b10 << 20, 0), 16),
    ("WS2812", "four cells: 1000, 1100", ("DIN",), (TX | IDLE, 4, EXT, 3 | 0b0001 << 3 | 0b0011 << 11, 1 << 20), 16),
]


def run(words):
    """The first two pins on every tick, and the tick from which they show the packet's first bit."""
    m = Machine(assemble(SRC.format(*words, sum(b << (31 - n) for n, b in enumerate(BITS)))))
    m.run(600, stop_when_idle=False)
    assert not m.ff.valid
    line = next(c["t"] for c in m.commits if c["insn"] >> 24 == 0x3C and c["outcome"] == "C")
    start = line + (17 if words[2] & EXT else 9) + 64 + 1      # the CONFIG's end tick, ADDT 64, and the pin register
    return [(p["uio_out"] & 1, p["uio_out"] >> 1 & 1) for p in m.pins], start


def draw():
    x0, x1, lines = 330.0, 930.0, len(BITS) + 1
    w = (x1 - x0) / lines
    body, y, shown = [], 84, []
    for name, note, pins, words, bit in ROWS:
        level, start = run(words)
        sent = list(BITS)
        if name == "CAN":
            sent.insert(7, 1)                                  # the stuff bit, after the five 0s
        shown.append((name, [level[start + bit * n: start + bit * (n + 1)] for n in range(len(sent))]))
        top = y
        x = lambda t: round(x0 + (t - start) * w / bit, 1)
        if name == "CAN":
            body.append(f"<rect x='{x0 + 7 * w:.1f}' y='{top - 8}' width='{w:.1f}' height='44' fill='#fff8c5'/>")
        for k, pin in enumerate(pins):
            at = {1: y, 0: y + 28}
            a, b = start - bit // 2, start + bit * len(sent) + (bit // 2 if len(sent) < lines else 0)
            d = f"M {x(a)} {at[level[a][k]]}" + "".join(
                f" H {x(t)} V {at[level[t][k]]}" for t in range(a + 1, b) if level[t][k] != level[t - 1][k])
            body.append(f"<path d='{d} H {x(b)}' fill='none' stroke='{BLUE if k else GREEN}' stroke-width='3'/>")
            body.append(text(x0 - 40, y + 19, pin, GREY, 13, "end"))
            y += 46
        body += [text(20, top + 15, name, "#1f2328", 15), text(20, top + 34, note, "#57606a", 12)]
        y += 22
    high = y - 8
    s = [f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 960 {high}' width='960' height='{high}' role='img' "
         f"aria-label='The bits {''.join(map(str, BITS))} as the line unit sends them for USB, CAN, 10BASE-T, SPI and WS2812.'>",
         f"<rect width='960' height='{high}' rx='10' fill='#ffffff' stroke='#d0d7de'/>", text(20, 44, "from the tape")]
    for n in range(lines + 1):
        s.append(f"<line x1='{x0 + n * w:.1f}' x2='{x0 + n * w:.1f}' y1='28' y2='{high - 16}' stroke='#eaeef2'/>")
    s += [text(round(x0 + (n + 0.5) * w, 1), 44, b, "#1f2328", 16, "middle") for n, b in enumerate(BITS)]
    return "\n".join(s + body + ["</svg>"]) + "\n", dict(shown)


def check(shown):
    """Each row read back by its protocol's rule."""
    mid = lambda cells, k=0: [c[len(c) // 2][k] for c in cells]
    usb = mid(shown["USB"])
    assert [int(a == b) for a, b in zip([1] + usb, usb)] == BITS and mid(shown["USB"], 1) == [1 - v for v in usb]
    can = mid(shown["CAN"])
    assert can[:7] + can[8:] == BITS and can[7] == 1 and can[2:7] == [0] * 5
    assert [(c[4][0], c[12][0]) for c in shown["10BASE-T"]] == [(0, 1) if b else (1, 0) for b in BITS]
    assert [next(c[t][0] for t in range(1, 16) if c[t][1] and not c[t - 1][1]) for c in shown["SPI"]] == BITS
    assert [sum(v[0] for v in c) for c in shown["WS2812"]] == [8 if b else 4 for b in BITS]


if __name__ == "__main__":
    svg, shown = draw()
    check(shown)
    if "--check" not in sys.argv:
        OUT.write_text(svg, encoding="utf-8", newline="\n")
    elif not OUT.exists() or OUT.read_text(encoding="utf-8") != svg:
        sys.exit(f"{OUT} is out of date: run {sys.argv[0]}")
