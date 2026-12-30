#!/usr/bin/env python3
"""Two figures of a takeover, drawn from runs on the simulator.

docs/img/takeover.svg: uart_tx, its driving copy stopped in the middle of a byte, with and without a second copy.
docs/img/understudy-ticks.svg: the pin registers of a pair tick by tick, around a stop of the lead.

    python scripts/takeover_figure.py            # writes the figures; --check: fails if a file is out of date"""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "sw"))
from escasm import assemble, assemble_file, understudy  # noqa: E402
from esciss import Machine  # noqa: E402

IMG = REPO / "docs" / "img"
BIT, BYTE, TICKS = 217, 0x4B, 9000                             # 115,200 baud at 25 MHz; the program's second byte
MONO = "ui-monospace,SFMono-Regular,Menlo,Consolas,monospace"
GREEN, BLUE, RED, INK, GREY = "#1a7f37", "#0969da", "#cf222e", "#1f2328", "#8c959f"


def run(stop=None, twin=True):
    """Pin 0 on every tick: 0, 1, or None where the chip does not drive it."""
    image = assemble_file(REPO / "firmware" / "uart_tx.asm")
    m = Machine(understudy(image) if twin else image)
    if stop is not None:
        m.run(stop, stop_when_idle=False)
        m.host_ctx_stop(1)
    m.run(TICKS - m.now, stop_when_idle=False)
    return [(p["uio_out"] & 1) if p["uio_oe"] & 1 else None for p in m.pins], m


def decode(pin, start):
    """The UART byte whose start bit falls at `start`; None if the stop bit is not there."""
    at = [pin[start + BIT * n + BIT // 2] for n in range(10)]
    if at[0] != 0 or at[9] != 1 or None in at:
        return None
    return sum(b << n for n, b in enumerate(at[1:9]))


def text(px, py, s, fill="#57606a", size=14, anchor="start"):
    return f"<text x='{px}' y='{py}' font-family='{MONO}' font-size='{size}' fill='{fill}' text-anchor='{anchor}'>{s}</text>"


def draw():
    ref, _ = run()
    first = next(t for t in range(1, TICKS) if ref[t] == 0 and ref[t - 1] == 1)
    start = next(t for t in range(first + 10 * BIT, TICKS) if ref[t] == 0 and ref[t - 1] == 1)
    assert decode(ref, start) == BYTE
    stop = start + 4 * BIT + BIT // 2                          # the middle of the byte's fourth data bit
    pair, m = run(stop)
    alone, _ = run(stop, twin=False)
    assert pair == ref and m.driver[0] == 1 and decode(pair, start) == BYTE and decode(alone, start) is None

    t0, t1, x0, x1 = start - BIT, start + 11 * BIT, 214.0, 930.0
    x = lambda t: round(x0 + (t - t0) * (x1 - x0) / (t1 - t0), 1)

    def wave(pin, a, b, hi, lo, colour, width):
        y = {1: hi, 0: lo}
        d, last = f"M {x(a)} {y[pin[a]]}", pin[a]
        for t in range(a + 1, b):
            if pin[t] != last:
                d, last = d + f" H {x(t)} V {y[pin[t]]}", pin[t]
        return f"<path d='{d} H {x(b)}' fill='none' stroke='{colour}' stroke-width='{width}'/>"

    green, blue, red, ink = GREEN, BLUE, RED, INK
    s = [f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 960 300' width='960' height='300' role='img' "
         f"aria-label='A UART byte. The program driving the pin is stopped in its fourth data bit. With a second copy the byte "
         f"is unchanged; without one the pin is released and the byte is lost.'>",
         "<rect width='960' height='300' rx='10' fill='#ffffff' stroke='#d0d7de'/>"]
    names = ["start"] + [f"bit {n}" for n in range(8)] + ["stop"]
    for n in range(11):
        s.append(f"<line x1='{x(start + BIT * n)}' x2='{x(start + BIT * n)}' y1='40' y2='276' stroke='#eaeef2'/>")
        if n < 10:
            s.append(text(x(start + BIT * n + BIT // 2), 30, names[n], "#8c959f", 12, "middle"))
    xs = x(stop)
    s += [text(20, 72, "first copy"), text(20, 104, "second copy"), text(20, 160, "the pin"),
          text(20, 236, "the pin with"), text(20, 254, "one copy only")]
    s += [f"<rect x='{x0}' y='60' width='{xs - x0:.1f}' height='14' rx='3' fill='{green}'/>",
          f"<rect x='{x0}' y='92' width='{x1 - x0}' height='14' rx='3' fill='#b6d4fe'/>",
          f"<rect x='{xs}' y='92' width='{x1 - xs:.1f}' height='14' rx='3' fill='{blue}'/>",
          text(xs + 10, 72, "stopped", red)]
    s += [wave(pair, t0, stop, 138, 172, green, 4), wave(pair, stop, t1, 138, 172, blue, 4)]
    end = next(t for t in range(stop, TICKS) if alone[t] is None)
    s += [wave(alone, t0, end, 222, 256, ink, 3),
          f"<line x1='{x(end)}' x2='{x1}' y1='239' y2='239' stroke='#8c959f' stroke-dasharray='5 5'/>",
          text(x(end) + 12, 231, "released, byte lost")]
    s.append(f"<line x1='{xs}' x2='{xs}' y1='48' y2='276' stroke='{red}' stroke-width='2'/>")
    return "\n".join(s + ["</svg>"]) + "\n"


TOGGLE = ".entry 0, start\n.own 0, 0\nstart:\n    ADDT 24\n" + "".join(
    f"    EMIT 1, {n & 1}, 1\n    ADDT 8\n" for n in range(12)) + "    HALT\n"


def ticks(stop=None, until=90):
    """The pair's registers in every cycle, as (lead, understudy, pin, driver); None is a released pin."""
    m, rows = Machine(understudy(assemble(TOGGLE))), []
    while m.now < until:
        if m.now == stop:
            m.host_ctx_stop(1)
        rows.append(tuple(v & 1 if e & 1 else None for v, e in ((m.kval, m.koe), (m.uval, m.uoe), (m.val, m.oe)))
                    + (m.driver[0],))
        m.run(1, stop_when_idle=False)
    return rows


def draw_ticks():
    ref = ticks()
    edge = [t for t in range(1, 90) if None not in (ref[t][2], ref[t - 1][2]) and ref[t][2] != ref[t - 1][2]]
    a = edge[2] - 4                                            # 24 ticks, with an edge of the pin on the fourth
    stop, b = edge[3] + 3, a + 24
    rows = ticks(stop)
    assert [r[2] for r in rows] == [r[2] for r in ref] and rows[stop][3] == 0 and rows[stop + 1][3] == 1
    lead, under, pin = ([r[n] for r in rows] for n in range(3))
    late = [None] + lead[:-1]                                  # the lead's level one register later
    assert all(late[t] == under[t] == pin[t] for t in range(a, stop + 1)) and lead[stop + 1] is None

    x0, x1 = 236.0, 932.0
    x = lambda t: round(x0 + (t - a) * (x1 - x0) / (b - a), 1)

    def wave(v, y, colour, t0=a, t1=b):
        """The level v in cycles t0 to t1 - 1, dashed where the register does not drive."""
        out, t = [], t0
        while t < t1:
            e = t
            while e < t1 and (v[e] is None) == (v[t] is None):
                e += 1
            if v[t] is None:
                out.append(f"<line x1='{x(t)}' x2='{x(e)}' y1='{y + 14}' y2='{y + 14}' stroke='{GREY}' stroke-dasharray='5 5'/>")
            else:
                at = lambda n: y if v[n] else y + 28
                d = f"M {x(t)} {at(t)}" + "".join(f" H {x(n)} V {at(n)}" for n in range(t + 1, e) if v[n] != v[n - 1])
                out.append(f"<path d='{d} H {x(e)}' fill='none' stroke='{colour}' stroke-width='3'/>")
            t = e
        return "".join(out)

    s = ["<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 960 336' width='960' height='336' role='img' "
         "aria-label='Pin levels of a pair, tick by tick. The lead copy changes level one tick before the understudy; one register later "
         "the two are equal. When the lead copy is stopped the multiplexer selects the understudy and the pin does not change.'>",
         "<rect width='960' height='336' rx='10' fill='#ffffff' stroke='#d0d7de'/>"]
    for t in range(a, b + 1):
        s.append(f"<line x1='{x(t)}' x2='{x(t)}' y1='40' y2='312' stroke='#eaeef2'/>")
        if t < b and (t - a) % 4 == 0:
            s.append(text(round((x(t) + x(t + 1)) / 2, 1), 30, f"t+{t - a}" if t > a else "t", GREY, 12, "middle"))
    s += [text(20, 75, "lead copy"), text(20, 125, "the same, a tick later"), text(20, 175, "understudy"),
          text(20, 231, "multiplexer selects"), text(20, 285, "the pin")]
    s += [wave(lead, 56, GREEN), wave(late, 106, GREEN), wave(under, 156, BLUE)]
    turn = stop + 1                                            # the first cycle after the edge that stops the lead
    s += [f"<rect x='{x0}' y='216' width='{x(turn) - x0:.1f}' height='20' rx='3' fill='{GREEN}'/>",
          f"<rect x='{x(turn)}' y='216' width='{x1 - x(turn):.1f}' height='20' rx='3' fill='{BLUE}'/>",
          text(x0 + 10, 231, "lead copy", "#ffffff", 13), text(x(turn) + 10, 231, "understudy", "#ffffff", 13)]
    s += [wave(pin, 266, GREEN, a, turn), wave(pin, 266, BLUE, turn, b)]
    s += [f"<line x1='{x(turn)}' x2='{x(turn)}' y1='44' y2='312' stroke='{RED}' stroke-width='2'/>",
          text(x(turn) + 8, 60, "lead copy stopped", RED, 13)]
    return "\n".join(s + ["</svg>"]) + "\n"


if __name__ == "__main__":
    for out, svg in ((IMG / "takeover.svg", draw()), (IMG / "understudy-ticks.svg", draw_ticks())):
        if "--check" not in sys.argv:
            out.write_text(svg, encoding="utf-8", newline="\n")
        elif not out.exists() or out.read_text(encoding="utf-8") != svg:
            sys.exit(f"{out} is out of date: run {sys.argv[0]}")
