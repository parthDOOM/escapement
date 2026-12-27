#!/usr/bin/env python3
"""The signal docs/30-TUTORIAL.md builds, read off the simulator's pin while the page's own program runs.

    python scripts/tutorial_figure.py          # writes docs/img/tutorial-pulse.svg; --check: fails if it is out of date"""

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "sw"), str(REPO / "scripts")]
from escasm import assemble  # noqa: E402
from esciss import Machine  # noqa: E402
from takeover_figure import BLUE, GREEN, GREY, text  # noqa: E402

OUT = REPO / "docs" / "img" / "tutorial-pulse.svg"
PAGE = REPO / "docs" / "30-TUTORIAL.md"
INK, US = "#1f2328", 25                              # ticks in a microsecond at 25 MHz
X0, PX, HIGH, LOW = 44, 33, 60, 104       # pixels: left edge, one microsecond, the two levels
H = 172


def edges():
    """(tick, level) at every change of pin 0 from the program's first event on."""
    image = assemble(re.search(r"^```asm\n(.*?)^```", PAGE.read_text(encoding="utf-8"), re.M | re.S)[1])
    m = Machine(image)
    m.run(3000)
    out = []
    for p in m.pins:
        if p["uio_oe"] & 1 and (not out or out[-1][1] != p["uio_out"] & 1):
            out.append((p["t"], p["uio_out"] & 1))
    return out


def draw():
    e = edges()
    t0 = e[0][0]
    x = lambda t: round(X0 + (t - t0) / US * PX, 1)
    y = lambda v: HIGH if v else LOW
    s = [f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 960 {H}' width='960' height='{H}' role='img' "
         "aria-label='Pin 0: a start pulse of 4 microseconds, then the bits 1 0 1 0 0 1 0 1 as pulses of 2 and 1 microseconds.'>",
         f"<rect width='960' height='{H}' rx='10' fill='#ffffff' stroke='#d0d7de'/>"]
    highs = [(a, b) for (a, v), (b, _) in zip(e, e[1:]) if v]
    bits = ""
    for i, (a, b) in enumerate(highs):
        wide, one = (b - a) // US, (b - a) == 2 * US
        fill = "#eaeef2" if not i else "#ddf4ff" if one else "#dafbe1"
        s.append(f"<rect x='{x(a)}' y='{HIGH}' width='{wide * PX}' height='{LOW - HIGH}' fill='{fill}'/>")
        mid = (x(a) + x(b)) / 2
        s.append(text(mid, 40, "start" if not i else "1" if one else "0", INK if not i else BLUE if one else GREEN, 17, "middle"))
        bits += "" if not i else "01"[one]
    assert bits == "10100101" and e[-1][1] == 0, (bits, e)
    s.append(f"<path d='M{X0} {y(0)}" + "".join(f"H{x(t)}V{y(v)}" for t, v in e[1:]) + f"H{x(e[-1][0]) + PX}' fill='none' stroke='{INK}' stroke-width='2.5'/>")
    end = (e[-1][0] - t0) // US
    s.append(f"<path d='M{X0} 124H{X0 + end * PX}" + "".join(f"M{X0 + k * PX} 124v{8 if k % 5 == 0 else 4}" for k in range(end + 1)) + f"' stroke='{GREY}' fill='none'/>")
    s += [text(X0 + k * PX, 150, f"{k}" + (" µs" if not k else ""), GREY, 13, "middle") for k in range(0, end + 1, 5)]
    return "\n".join(s + ["</svg>"]) + "\n"


if __name__ == "__main__":
    svg = draw()
    if "--check" not in sys.argv:
        OUT.write_text(svg, encoding="utf-8", newline="\n")
    elif not OUT.exists() or OUT.read_text(encoding="utf-8") != svg:
        sys.exit(f"{OUT} is out of date: run {sys.argv[0]}")
