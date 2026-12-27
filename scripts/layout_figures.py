#!/usr/bin/env python3
"""Two figures of docs/03-PHYSICAL-DESIGN.md, drawn from finished layouts.

docs/img/floorplan.svg: the two memories, their pin edges and halos, and the pins of the block.
docs/img/clock-trunk.svg: the routed wires of the clock's two root nets in three layouts: version 4.0 with version
3.4.2's settings, the same with version 4.0's, and the adopted layout.

    python scripts/layout_figures.py EARLIER.def SETTINGS.def ADOPTED.def     # the DEF files in runs/<tag>/final/def"""

import re
import sys
from pathlib import Path

IMG = Path(__file__).resolve().parents[1] / "docs" / "img"
SANS = "-apple-system,BlinkMacSystemFont,Segoe UI,Helvetica,Arial,sans-serif"
BLUE, ORANGE, INK, GREY, LINE = "#0969da", "#bc4c00", "#1f2328", "#57606a", "#d0d7de"
SIZE = {"RM_IHPSG13_1P_1024x32_c2_bm_bist": (416.64, 336.46), "RM_IHPSG13_1P_256x32_c2_bm_bist": (416.64, 118.78)}
HALO_X, HALO_Y = 50, 60                                        # src/config.json, FP_MACRO_*_HALO
ROOTS = [("clknet_0_clk", BLUE), ("clknet_0_clk_regs", ORANGE)]


class Layout:
    def __init__(self, path):
        text = Path(path).read_text()
        self.dbu = int(re.search(r"UNITS DISTANCE MICRONS (\d+)", text).group(1))
        self.die = [int(v) / self.dbu for v in re.search(r"DIEAREA \( (\d+) (\d+) \) \( (\d+) (\d+) \)", text).groups()]
        part = lambda name: text[text.index(f"\n{name}"):text.index(f"END {name}")]
        self.cells = {m[1].replace("\\", ""): (m[2], int(m[3]) / self.dbu, int(m[4]) / self.dbu, m[5]) for m in
                      re.finditer(r"- (\S+) (\S+)[^;]*?\( (-?\d+) (-?\d+) \) (\w+)", part("COMPONENTS"))}
        self.pins = [int(x) / self.dbu for x in re.findall(r"- \S+ \+ NET[^;]*?PLACED \( (\d+) \d+ \)", part("PINS"))]
        self.nets = {b.split(None, 1)[0].replace("\\", ""): b for b in re.split(r"\n\s*- ", part("NETS"))[1:]}

    def wires(self, net):
        """The net's routed segments in um, and the lower left corners of the cells on it."""
        body, segments = self.nets[net], []
        for piece in re.split(r"\bROUTED\b|\bNEW\b", body)[1:]:
            x = y = last = None
            for a, b in re.findall(r"\( (\S+) (\S+)(?: \S+)? \)", re.sub(r"RECT \([^)]*\)", "", piece)):
                x = x if a == "*" else int(a) / self.dbu
                y = y if b == "*" else int(b) / self.dbu
                if last:
                    segments.append((*last, x, y))
                last = (x, y)
        ends = [self.cells[c.replace("\\", "")] for c, _ in re.findall(r"\( (\S+) (\S+) \)", body.split("+")[0])]
        return segments, [(c[1], c[2]) for c in ends]


def text(x, y, s, size=13, fill=INK, anchor="start", weight="400"):
    return (f"<text x='{x:.1f}' y='{y:.1f}' font-family='{SANS}' font-size='{size}' fill='{fill}' "
            f"text-anchor='{anchor}' font-weight='{weight}'>{s}</text>")


def svg(name, w, h, label, body):
    (IMG / name).write_text(
        f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {w} {h}' width='{w}' height='{h}' role='img' "
        f"aria-label='{label.replace(chr(39), '&#39;')}'>\n<rect width='{w}' height='{h}' rx='10' fill='#ffffff' stroke='{LINE}'/>\n"
        + "\n".join(body) + "\n</svg>\n", encoding="utf-8", newline="\n")
    print("wrote", IMG / name)


def floorplan(lay):
    s, ox, oy = 0.5, 49, 52
    W, H = lay.die[2], lay.die[3]
    X, Y = (lambda x: ox + x * s), (lambda y: oy + (H - y) * s)
    box = lambda x0, y0, x1, y1, more: (f"<rect x='{X(x0):.1f}' y='{Y(y1):.1f}' width='{(x1 - x0) * s:.1f}' "
                                        f"height='{(y1 - y0) * s:.1f}' {more}/>")
    out = [box(0, 0, W, H, f"fill='#f6f8fa' stroke='{INK}'")]
    for inst, what, words in (("u_sram.sram", "Program store", "1,024 × 32"), ("u_tape.sram", "Tape", "256 × 32")):
        kind, x, y, turn = lay.cells[inst]
        w, h = SIZE[kind]
        up = turn in ("FS", "S")                               # the pins are on the lower edge of an unturned macro
        out.append(box(x - HALO_X, max(0, y - HALO_Y), W, min(H, y + h + HALO_Y), "fill='#eaeef2' stroke='none'"))
        out.append(box(x, y, x + w, y + h, f"fill='#ddf4ff' stroke='{BLUE}'"))
        edge = y + h if up else y
        out.append(f"<line x1='{X(x):.1f}' x2='{X(x + w):.1f}' y1='{Y(edge):.1f}' y2='{Y(edge):.1f}' "
                   f"stroke='{ORANGE}' stroke-width='4'/>")
        out.append(text(X(x + w / 2), Y(y + h / 2) - 2, what, 14, INK, "middle", "600"))
        out.append(text(X(x + w / 2), Y(y + h / 2) + 15, words, 12, GREY, "middle"))
        out.append(text(X(x + w / 2), Y(edge) + (-8 if up else 17), "signal pins", 12, ORANGE, "middle"))
    a, b = min(lay.pins), max(lay.pins)
    out.append(f"<line x1='{X(a):.1f}' x2='{X(b):.1f}' y1='{Y(H):.1f}' y2='{Y(H):.1f}' stroke='{ORANGE}' stroke-width='4'/>")
    out.append(text(X((a + b) / 2), Y(H) + 20, "block pins", 12, ORANGE, "middle"))
    out.append(text(X(640), Y(H / 2) + 4, "Standard cells", 14, INK, "middle", "600"))
    out.append(text(X(W / 2), oy - 18, f"{W:,.2f} µm", 12, GREY, "middle"))
    out.append(f"<text x='{ox - 18}' y='{Y(H / 2):.1f}' font-family='{SANS}' font-size='12' fill='{GREY}' text-anchor='middle' "
               f"transform='rotate(-90 {ox - 18} {Y(H / 2):.1f})'>{H:.2f} µm</text>")
    y0 = Y(0) + 26
    out += [f"<rect x='{ox}' y='{y0 - 10:.1f}' width='16' height='11' fill='#eaeef2' stroke='{LINE}'/>",
            text(ox + 24, y0, "halo: no cell rows", 12, GREY)]
    svg("floorplan.svg", 960, round(y0 + 18), "Floorplan: standard cells on the left, the two memories in one column at the "
        "right, their signal pins facing each other across a channel", out)


def trunk(earlier, settings, adopted):
    s, gap = 0.172, 16
    W, H = adopted.die[2], adopted.die[3]
    out, top = [], 78
    for i, (lay, title) in enumerate(((earlier, "3.4.2's settings"), (settings, "4.0's settings"),
                                      (adopted, "The 4.0 layout"))):
        ox = 19 + i * (W * s + gap)
        X, Y = (lambda x: ox + x * s), (lambda y: top + (H - y) * s)
        out.append(text(ox, 28, title, 14, INK, "start", "600"))
        out.append(f"<rect x='{ox:.1f}' y='{top}' width='{W * s:.1f}' height='{H * s:.1f}' fill='#f6f8fa' stroke='{GREY}'/>")
        for kind, x, y, _ in (lay.cells["u_sram.sram"], lay.cells["u_tape.sram"]):
            w, h = SIZE[kind]
            out.append(f"<rect x='{X(x):.1f}' y='{Y(y + h):.1f}' width='{w * s:.1f}' height='{h * s:.1f}' fill='#eaeef2' stroke='{LINE}'/>")
        for row, (net, colour) in enumerate(ROOTS):
            segments, ends = lay.wires(net)
            length = sum(abs(a - c) + abs(b - d) for a, b, c, d in segments)
            path = " ".join(f"M{X(a):.1f} {Y(b):.1f}L{X(c):.1f} {Y(d):.1f}" for a, b, c, d in segments)
            out.append(f"<path d='{path}' stroke='{colour}' stroke-width='1.5' fill='none' stroke-linecap='round'/>")
            out += [f"<circle cx='{X(x):.1f}' cy='{Y(y):.1f}' r='2.5' fill='{colour}'/>" for x, y in ends]
            label = f"{'Gates and memories' if net == ROOTS[0][0] else 'Registers'}: {length:,.0f} µm"
            out += [f"<rect x='{ox:.1f}' y='{42 + 17 * row}' width='14' height='4' fill='{colour}'/>", text(ox + 20, 48 + 17 * row, label, 12, GREY)]
    svg("clock-trunk.svg", 960, round(top + H * s + 20), "The two root nets of the clock tree as routed in three layouts: "
        "with version 3.4.2's settings they wander, with version 4.0's they run almost straight, in the adopted layout too", out)


if __name__ == "__main__":
    earlier, settings, adopted = map(Layout, sys.argv[1:4])
    floorplan(adopted)
    trunk(earlier, settings, adopted)
