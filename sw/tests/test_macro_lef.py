"""The SRAM LEFs the layout uses are IHP's without 32 Metal4 blockages, and the GDS has no metal there (macro/open_gap.py)."""

import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("klayout.db")
REPO = Path(__file__).resolve().parents[2]


def test_the_gap_lefs():
    r = subprocess.run([sys.executable, REPO / "macro" / "open_gap.py", "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.count("no Metal4 of the GDS there") == 2


def test_metal_in_the_gap_is_found(tmp_path):
    import klayout.db as db
    sys.path.insert(0, str(REPO / "macro"))
    import open_gap
    lef = REPO / "macro/RM_IHPSG13_1P_256x32_c2_bm_bist/RM_IHPSG13_1P_256x32_c2_bm_bist.lef"
    _, kept, left_out, height = open_gap.derive(lef)
    layout = db.Layout()
    layout.read(str(lef.with_suffix(".gds")))
    layout.top_cell().shapes(layout.layer(50, 0)).insert(db.DBox(5, 41, 6, 42))
    layout.write(str(tmp_path / "metal.gds"))
    with pytest.raises(AssertionError, match="Metal4 in the gap"):
        open_gap.check_gds(tmp_path / "metal.gds", kept, left_out, height)
