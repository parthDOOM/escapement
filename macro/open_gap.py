#!/usr/bin/env python3
"""A LEF of each SRAM macro without the Metal4 blockage between its two supplies.

    python macro/open_gap.py            # writes <macro>/<macro>_gap.lef
    python macro/open_gap.py --check    # fails if a file is out of date or the GDS has metal there

The macro's supply columns stop at y = 38.825 (VDD!) and start again at 45.465 (VDDARRAY!). The chip joins both to VPWR with
one Metal4 stripe that runs over the gap (src/pdn_cfg.tcl). IHP's LEF blocks the gap, in 32 rectangles that also span the
strips beside each column, which the LEF blocks a second time at full height. OpenROAD 26Q4 therefore reports the stripes as
shorts to the macro, and Magic counts each as an illegal overlap. The GDS has no Metal4 in the gap, so the LEF written here
leaves the 32 rectangles out. Everything else is IHP's, and so are the GDS, the netlist and the timing."""

import re
import sys
from pathlib import Path

import klayout.db as db

GAP = (38.825, 45.465)
NOTE = "# IHP's LEF without 32 Metal4 blockage rectangles between VDD! and VDDARRAY!: macro/open_gap.py\n"
RECT = re.compile(r"^\s+RECT (\S+) (\S+) (\S+) (\S+) ;\n", re.M)


def derive(lef: Path):
    text = lef.read_text(encoding="utf-8")
    height = float(re.search(r"^\s*SIZE \S+ BY (\S+)", text, re.M).group(1))
    start = text.index("LAYER Metal4", text.index("\n  OBS"))
    end = re.compile(r"^\s*(LAYER|END)\b", re.M).search(text, start + 12).start()
    kept, left_out = [], []
    for m in RECT.finditer(text, start, end):
        box = tuple(map(float, m.groups()))
        inside = GAP[0] < box[1] and box[3] < GAP[1]
        assert inside or (box[1], box[3]) == (0, height), f"{lef.name}: unexpected blockage {box}"
        (left_out if inside else kept).append(box)
    assert len(left_out) == 32, f"{lef.name}: {len(left_out)} rectangles in the gap"
    body = RECT.sub(lambda m: "" if GAP[0] < float(m.group(2)) and float(m.group(4)) < GAP[1] else m.group(0), text[start:end])
    return NOTE + text[:start] + body + text[end:], kept, left_out, height


def check_gds(gds: Path, kept, left_out, height):
    """No Metal4 in the area this opens; the same search finds the supply columns above and below it."""
    layout = db.Layout()
    layout.read(str(gds))
    metal = db.Region(layout.top_cell().begin_shapes_rec(layout.layer(50, 0))).merged()

    def region(boxes):
        r = db.Region()
        for b in boxes:
            r.insert(db.DBox(*b).to_itype(layout.dbu))
        return r.merged()

    opened = region(left_out) - region(kept)
    above = region((x0, GAP[1], x1, height) for x0, _, x1, _ in left_out) - region(kept)
    assert opened.count() == 32 and (metal & opened).is_empty(), f"{gds.name}: Metal4 in the gap"
    assert (metal & above).count() == 32, f"{gds.name}: the supply columns were not found"


if __name__ == "__main__":
    for lef in sorted(Path(__file__).resolve().parent.glob("RM_*/RM_*_bist.lef")):
        text, kept, left_out, height = derive(lef)
        check_gds(lef.with_suffix(".gds"), kept, left_out, height)
        out = lef.with_name(lef.stem + "_gap.lef")
        if "--check" in sys.argv:
            assert out.read_text(encoding="utf-8") == text, f"{out.name} is out of date"
        else:
            out.write_text(text, encoding="utf-8", newline="\n")
        print(f"{out.name}: 32 rectangles left out, no Metal4 of the GDS there")
