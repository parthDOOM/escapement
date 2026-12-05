"""The Sky130 standard cells' pin shapes on li1 and met1, from the library's LEF files.

    python test/puzzle/cell_pins.py SKY130_FD_SC_HD [--compare cell_pins.pkl]

{cell: {pin: {"li1": [(x0, y0, x1, y1), ...], "met1": [...]}}} in micrometres, every pin of
every cell (power pins included), in the order the LEF lists them. extract_puzzle.py places
these shapes at each cell instance of the puzzle's GDS to find which routing net each pin is
on.
It replaces the cell_pins.pkl the solution repository carried without its generator: built
from the pinned library here, nothing derived from the puzzle needs to be kept.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

LAYERS = ("li1", "met1")


def read_lef(path: Path) -> tuple[str, dict]:
    text = path.read_text()
    cell = re.search(r"^MACRO\s+(\S+)", text, re.M).group(1)
    pins = {}
    for m in re.finditer(r"^\s*PIN\s+(\S+)\s*$(.*?)^\s*END\s+\1\s*$", text, re.M | re.S):
        shapes = {layer: [] for layer in LAYERS}
        layer = None
        for line in m.group(2).splitlines():
            t = line.split()
            if not t:
                continue
            if t[0] == "LAYER":
                layer = t[1]
            elif t[0] == "RECT" and layer in shapes:
                shapes[layer].append(tuple(float(v) for v in t[1:5]))
            elif t[0] == "POLYGON" and layer in shapes:
                raise ValueError(f"{path.name}: pin {m.group(1)} has a polygon, not handled")
        pins[m.group(1)] = shapes
    return cell, pins


def cell_pins(lib: Path) -> dict:
    out = {}
    for lef in sorted(Path(lib).glob("cells/*/sky130_fd_sc_hd__*.lef")):
        if lef.name.endswith(".magic.lef"):
            continue
        cell, pins = read_lef(lef)
        out[cell] = pins
    return out


def main(argv=None) -> int:
    import argparse
    import pickle
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("lib")
    ap.add_argument("--compare", help="a pickled catalogue to compare with")
    args = ap.parse_args(argv)
    got = cell_pins(Path(args.lib))
    print(f"{len(got)} cells, {sum(len(p) for p in got.values())} pins")
    if args.compare:
        ref = pickle.loads(Path(args.compare).read_bytes())
        diff = [c for c in sorted(set(ref) | set(got)) if ref.get(c) != got.get(c)]
        print("SAME" if not diff else f"DIFFERENT: {len(diff)} cells, first {diff[:5]}")
        return 1 if diff else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
