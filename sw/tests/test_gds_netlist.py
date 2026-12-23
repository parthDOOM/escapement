"""formal/gds_netlist.py keeps every shape of a pin: one name can label several (an SRAM's
power rails), and the layout check must see each of them wired, not the last one read."""

import sys
from pathlib import Path

import pytest

kdb = pytest.importorskip("klayout.db")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "formal"))
import gds_netlist as G  # noqa: E402


def placed(second_rail_wired, joined=None):
    """A cell with two shapes labelled VDD!, and a top cell whose metal reaches one or both."""
    ly = kdb.Layout()
    top, cell = ly.create_cell("top"), ly.create_cell("ram")
    k = max(G.TEXT.values())                                    # the top conductor, and its text layer
    metal, text = ly.layer(*G.CONDUCTORS[k][0]), next(ly.layer(*t) for t, c in G.TEXT.items() if c == k)
    for x in (0, 10_000):
        cell.shapes(metal).insert(kdb.Box(x, 0, x + 1000, 5000))
        cell.shapes(text).insert(kdb.Text("VDD!", kdb.Trans(x + 500, 2500)))
    top.insert(kdb.CellInstArray(cell.cell_index(), kdb.Trans()))
    top.shapes(metal).insert(kdb.Box(0, 4000, 11_000 if second_rail_wired else 1000, 6000))
    top.shapes(text).insert(kdb.Text("VPWR", kdb.Trans(500, 5500)))
    l2n, _ = G.connect_layout(ly, top)
    return G.placed_cells(l2n.netlist().circuit_by_name("top"), {"ram": ("macro", "RAM", [])},
                          {"ram": cell.dbbox()}, joined)


def test_a_rail_left_unwired_is_seen():
    good, = placed(True)
    assert good["pins"] == {"VDD!": "VPWR"} and good["apart"] == {}
    bad, = placed(False)
    assert bad["pins"] == {"VDD!": "VPWR"} and list(bad["apart"]) == ["VDD!"]
    assert "VPWR" in bad["apart"]["VDD!"] and len(bad["apart"]["VDD!"]) == 2


def test_a_rail_the_macro_joins_inside_needs_one_tap():
    cell, = placed(False, {"RAM": {"VDD!"}})
    assert cell["apart"] == {} and cell["rails"]["VDD!"] == (1, 2)
    ly = kdb.Layout()
    k = max(G.TEXT.values())
    metal, tag = ly.layer(*G.CONDUCTORS[k][0]), next(t for t, c in G.TEXT.items() if c == k)
    for bridge, want in ((False, set()), (True, {"VDD!"})):
        top = ly.create_cell("ram")
        for x in (0, 10_000):
            top.shapes(metal).insert(kdb.Box(x, 0, x + 1000, 5000))
        if bridge:
            top.shapes(metal).insert(kdb.Box(0, 0, 11_000, 1000))
        assert G.joined_inside(ly, top, [("VDD!", tag, 500, 2500), ("VDD!", tag, 10_500, 2500)]) == want
