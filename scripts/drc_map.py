"""Where are the detailed-routing DRC violations? (OpenROAD .drc / KLayout-style text)

    python3 scripts/drc_map.py runs/TAG/44-openroad-detailedrouting/reports/drt.drc

Groups violations by type and layer and prints them on a coarse map of the die (8 x 4 tiles,
1724.16 x 710.64 um; until 3.4.1 the 6 x 4 die's 1289.28 um width, so the right quarter piled
into the last column), with the SRAM macros' placements from src/config.json for orientation.
"""

from __future__ import annotations

import collections
import re
import sys

W, H, NX, NY = 1724.16, 710.64, 16, 7


def main() -> None:
    text = open(sys.argv[1]).read()
    items = re.findall(
        r"violation type: ([^\n]+)\n\s*srcs: ([^\n]*)\n(?:\s*comment: [^\n]*\n)?\s*bbox = "
        r"\(([\d.]+), ([\d.]+)\) - \(([\d.]+), ([\d.]+)\) on Layer (\S+)", text)
    print(f"{len(items)} violations")
    kinds = collections.Counter((t.strip(), layer) for t, _, _, _, _, _, layer in items)
    for (t, layer), n in kinds.most_common():
        print(f"{n:5d}  {t}  on {layer}")
    grid = [[0] * NX for _ in range(NY)]
    for _, _, x0, y0, x1, y1, _ in items:
        x, y = (float(x0) + float(x1)) / 2, (float(y0) + float(y1)) / 2
        grid[min(int(y / H * NY), NY - 1)][min(int(x / W * NX), NX - 1)] += 1
    print(f"map (rows top -> bottom, ~{W / NX:.0f} x {H / NY:.0f} um cells):")
    for j in range(NY - 1, -1, -1):
        print(f"y{int(j * H / NY):4d} " + " ".join(f"{v:3d}" for v in grid[j]))
    nets = collections.Counter()
    for _, srcs, *_ in items:
        for n in re.findall(r"net:(\S+)", srcs):
            nets[n] += 1
    print("most involved nets:", ", ".join(f"{n} ({c})" for n, c in nets.most_common(12)))
    import json
    from pathlib import Path
    cfg = json.loads((Path(__file__).resolve().parents[1] / "src" / "config.json").read_text())
    for macro, m in cfg.get("MACROS", {}).items():
        for inst, p in m.get("instances", {}).items():
            x, y = p["location"]
            print(f"macro {inst} ({macro}) lower left at ({x}, {y}): map column {int(x / W * NX)}, "
                  f"row y{int(int(y / H * NY) * H / NY)}")


if __name__ == "__main__":
    main()
