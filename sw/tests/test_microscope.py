"""test/microscope: the bit-parallel gate simulator and the non-interference microscope.

The cycle semantics and the SRAM model are checked on small netlists built here, with a
small Liberty file, so they need nothing outside the repository. The run on the chip's own
netlist (read back from the GDS by formal/gds_netlist.py extract) needs that netlist and the
PDK's Liberty file, and skips without them:
  MICROSCOPE_EXTRACTED  the extract's JSON
  MICROSCOPE_LIBERTY    sg13cmos5l_stdcell_typ_1p20V_25C.lib
"""

from __future__ import annotations

import copy
import json
import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "test" / "microscope"))

from gatesim import TAPE, GateSim  # noqa: E402

LIB = """library(t) {
  cell (sg13cmos5l_inv_1) { pin(A) { direction : input; } pin(Y) { direction : output; function : "!A"; } }
  cell (sg13cmos5l_buf_1) { pin(A) { direction : input; } pin(X) { direction : output; function : "A"; } }
  cell (sg13cmos5l_and2_1) { pin(A) { direction : input; } pin(B) { direction : input; }
    pin(X) { direction : output; function : "(A*B)"; } }
  cell (sg13cmos5l_xor2_1) { pin(A) { direction : input; } pin(B) { direction : input; }
    pin(X) { direction : output; function : "(A^B)"; } }
  cell (sg13cmos5l_dfrbpq_1) { pin(Q) { direction : output; function : "IQ"; } }
  cell (sg13cmos5l_dlhrq_1) { pin(Q) { direction : output; function : "IQ"; } }
  cell (sg13cmos5l_dllrq_1) { pin(Q) { direction : output; function : "IQ"; } }
  cell (sg13cmos5l_tiehi) { pin(L_HI) { direction : output; function : "1"; } }
}
"""


def cell(ref, x, **pins):
    return {"kind": "std", "ref": ref, "ll": [float(x), 0.0], "pins": pins}


def small():
    """A clock gate (enable ui_in[1]) over a flip-flop G (D ui_in[2]) and a latch L (D = G's Q);
    a flip-flop F on clk (D ui_in[0]); a falling-edge flip-flop N (D = L); outputs F, L, N."""
    rst = "rst_n"
    return {"ports": ["clk", "rst_n", "ui_in[0]", "ui_in[1]", "ui_in[2]",
                      "uo_out[0]", "uo_out[1]", "uo_out[2]"],
            "cells": [
                cell("sg13cmos5l_buf_1", 0, A="clk", X="clkb"),
                cell("sg13cmos5l_dllrq_1", 1, D="ui_in[1]", GATE_N="clkb", RESET_B=rst, Q="en_l"),
                cell("sg13cmos5l_and2_1", 2, A="clkb", B="en_l", X="gclk"),
                cell("sg13cmos5l_dfrbpq_1", 3, D="ui_in[0]", CLK="clkb", RESET_B=rst, Q="uo_out[0]"),
                cell("sg13cmos5l_dfrbpq_1", 4, D="ui_in[2]", CLK="gclk", RESET_B=rst, Q="g"),
                cell("sg13cmos5l_dlhrq_1", 5, D="g", GATE="gclk", RESET_B=rst, Q="uo_out[1]"),
                cell("sg13cmos5l_inv_1", 6, A="clk", Y="clkn"),
                cell("sg13cmos5l_dfrbpq_1", 7, D="uo_out[1]", CLK="clkn", RESET_B=rst, Q="uo_out[2]"),
                cell("sg13cmos5l_fill_1", 8),
            ]}


@pytest.fixture
def lib(tmp_path):
    p = tmp_path / "t.lib"
    p.write_text(LIB)
    return p


def test_cycle_semantics(lib):
    sim = GateSim(small(), lib, lanes=2)
    assert len(sim.icg) == 1 and len(sim.latches) == 1
    assert [len(sim.flops[e]) for e in ("rise", "fall")] == [2, 1]
    M = sim.M
    base = {"rst_n": M, "ui_in[0]": 0, "ui_in[1]": 0, "ui_in[2]": 0}

    def cyc(**kw):
        o = sim.cycle(base | kw)
        return o["uo_out[0]"], o["uo_out[1]"], o["uo_out[2]"]
    # F follows its input at the edge; the gate is shut, so G and L keep 0
    assert cyc(**{"ui_in[0]": M, "ui_in[2]": M}) == (M, 0, 0)
    # gate open: G takes 1 at the edge, L copies it in the same high phase, N at the fall
    # (after the outputs are sampled), so N shows it one cycle later
    assert cyc(**{"ui_in[1]": M, "ui_in[2]": M}) == (0, M, 0)
    assert cyc() == (0, M, M)
    # gate shut: a new input does not get in
    assert cyc(**{"ui_in[2]": 0}) == (0, M, M)
    # lanes are independent: open the gate in lane 1 only, input 0
    assert cyc(**{"ui_in[1]": 2}) == (0, 1, M)
    assert cyc() == (0, 1, 1)
    # reset clears every state cell in its lanes
    assert cyc(rst_n=0) == (0, 0, 0)


def test_unknown_clock_is_refused(lib):
    net = small()
    net["cells"][4]["pins"]["CLK"] = "ui_in[0]"       # a flip-flop clocked by data
    with pytest.raises(ValueError, match="unknown clock"):
        GateSim(net, lib, lanes=1)


def test_combinational_loop_is_refused(lib):
    net = small()
    net["cells"].append(cell("sg13cmos5l_xor2_1", 9, A="loop_a", B="ui_in[0]", X="loop_b"))
    net["cells"].append(cell("sg13cmos5l_inv_1", 10, A="loop_b", Y="loop_a"))
    with pytest.raises(ValueError, match="loop"):
        GateSim(net, lib, lanes=1)


def sram_net():
    pins = {"A_MEN": "men", "A_WEN": "wen", "A_REN": "ren", "A_CLK": "clk", "A_DLY": "one",
            "A_BIST_EN": "zero"}
    for i in range(8):
        pins[f"A_ADDR<{i}>"] = f"ui_in[{i}]" if i < 2 else "zero"
    for i in range(32):
        pins[f"A_DIN<{i}>"] = "din" if i == 3 else "zero"
        pins[f"A_BM<{i}>"] = "bm"
        pins[f"A_DOUT<{i}>"] = f"dout{i}"
    return {"ports": ["clk", "rst_n", "ui_in[0]", "ui_in[1]", "ui_in[2]", "ui_in[3]", "ui_in[4]",
                      "ui_in[5]", "ui_in[6]"],
            "cells": [{"kind": "macro", "ref": TAPE, "ll": [0.0, 0.0], "pins": pins},
                      cell("sg13cmos5l_buf_1", 1, A="ui_in[2]", X="men"),
                      cell("sg13cmos5l_buf_1", 2, A="ui_in[3]", X="wen"),
                      cell("sg13cmos5l_buf_1", 3, A="ui_in[4]", X="ren"),
                      cell("sg13cmos5l_buf_1", 4, A="ui_in[5]", X="din"),
                      cell("sg13cmos5l_buf_1", 5, A="ui_in[6]", X="bm")]}


def test_sram_model(lib):
    sim = GateSim(sram_net(), lib, lanes=2)
    s = sim.sram(TAPE)
    M = sim.M
    dout3 = lambda: sim.v[sim.net["dout3"]]                  # noqa: E731
    go = lambda a0=0, a1=0, men=M, wen=0, ren=0, din=0, bm=M: sim.cycle(  # noqa: E731
        {"ui_in[0]": a0, "ui_in[1]": a1, "ui_in[2]": men, "ui_in[3]": wen, "ui_in[4]": ren,
         "ui_in[5]": din, "ui_in[6]": bm})
    s.load(1, 0x8)                                          # back door: word 1 has bit 3 set
    go(a0=M, ren=M)
    assert dout3() == M                                     # a read
    go(a0=0, ren=0)
    assert dout3() == M                                     # held while not read
    go(a0=0, ren=M)
    assert dout3() == 0                                     # word 0 reads 0
    go(a0=0, wen=M, ren=M, din=M)
    assert dout3() == M                                     # write-through
    go(a0=0, wen=M, din=0, bm=0)                            # masked: nothing written
    go(a0=0, ren=M)
    assert dout3() == M
    go(a0=1, ren=M)                                         # lanes at different addresses:
    assert dout3() == M                                     # lane 0 word 1, lane 1 word 0, both 1
    go(a0=1, wen=M, din=0)                                  # lane 0 clears word 1, lane 1 word 0
    go(a0=0, ren=M)
    assert dout3() == 1                                     # word 0: lane 0 kept it, lane 1 cleared
    go(men=0, ren=M, a0=M)
    assert dout3() == 1                                     # memory off: no read


# ---- the chip's own netlist --------------------------------------------------------------

EXTRACTED = os.environ.get("MICROSCOPE_EXTRACTED")
LIBERTY = os.environ.get("MICROSCOPE_LIBERTY")
chip_files = pytest.mark.skipif(not (EXTRACTED and LIBERTY),
                                reason="MICROSCOPE_EXTRACTED and MICROSCOPE_LIBERTY not set")


def digest_run(ext, liberty, stuck=None):
    from chip import Chip
    from escasm import assemble_file
    sim = GateSim(ext, liberty, lanes=1)
    chip = Chip(sim)
    image = assemble_file(REPO / "firmware" / "uart_tx.asm")
    chip.reset()
    chip.load_config(image)
    chip.load_program(image)
    chip.host.start()
    chip.run(4 * 10 * 218 + 2000)        # uart_tx's four 8N1 bytes (217 ticks a bit), and margin
    return (chip.host.read_dbg(0, 7) >> 2) & 3, chip.host.read_dbg(0, 16)


@chip_files
def test_digest_on_the_gds_netlist():
    """The GL test's digest check (test/test.py test_digest_matches_iss), on the netlist read
    back from the GDS: uart_tx through the pins, then one read of the digest, which must equal
    the ISS's. Control: the program store's read bit 5 left open (stuck at 0) must change it."""
    from esciss import Machine
    from escasm import assemble_file
    ext = json.loads(Path(EXTRACTED).read_text())
    m = Machine(assemble_file(REPO / "firmware" / "uart_tx.asm"))
    m.run(200_000)
    assert digest_run(ext, LIBERTY) == (2, m.dg)
    bad = copy.deepcopy(ext)
    store = next(c for c in bad["cells"] if c["ref"].startswith("RM_IHPSG13_1P_1024"))
    store["pins"]["A_DOUT<5>"] = "control_open"
    assert digest_run(bad, LIBERTY)[1] != m.dg


MICROSCOPE_DEF = os.environ.get("MICROSCOPE_DEF")


@pytest.mark.skipif(not (EXTRACTED and LIBERTY and MICROSCOPE_DEF),
                    reason="MICROSCOPE_EXTRACTED, MICROSCOPE_LIBERTY and MICROSCOPE_DEF not set")
def test_microscope(tmp_path):
    """The whole experiment (test/microscope/microscope.py, about seven minutes): no cell named
    as a context's own and no context's pin is reached by another context's changes, and the
    control (a tape write the reload guard refuses) is seen in contexts 1 and 2's cells and on
    context 1's pin."""
    import microscope
    assert microscope.main([EXTRACTED, LIBERTY, MICROSCOPE_DEF, "-o", str(tmp_path)]) == 0
    data = json.loads((tmp_path / "microscope.json").read_text())
    assert data["control_hits"].get("1") and data["control_hits"].get("2")


# ---- the verdict, on made-up results: it must fail for want of evidence, not only on a leak

def made_up():
    """Two named cells a context, one reached by its own changes only; each pin reached by its
    own context; the control reaching a cell of contexts 1 and 2 and context 1's pin."""
    reach, names = {}, {}
    for j in range(4):
        for i in range(2):
            k = 10 * j + i
            names[k] = f"u_core.g_ctx[{j}].u_ctx.r{i}.l"
            reach[k] = {"ctx": [j] if i == 0 else [], "control": j in (1, 2) and i == 0}
    reach[99] = {"ctx": [0, 1, 2, 3], "control": True}              # a shared flip-flop
    names[99] = "_12345_"
    pins = {f"uio_out[{k}]": {"ctx": [k], "control": k == 1} for k in range(4)}
    return reach, pins, names


def test_verdict_passes_on_good_results():
    import microscope
    assert microscope.verdict(*made_up()) == []


@pytest.mark.parametrize("damage", ["leak", "renamed", "unreached", "pin_leak", "pin_silent",
                                    "control_blind", "control_pin_blind"])
def test_verdict_fails(damage):
    import microscope
    reach, pins, names = made_up()
    if damage == "leak":                       # context 3 reaches context 2's register
        reach[20]["ctx"] = [2, 3]
    elif damage == "renamed":                  # the design's names changed: nothing to audit
        names = {k: n.replace("g_ctx", "g_context") for k, n in names.items()}
    elif damage == "unreached":                # context 1's own state never exercised
        reach[10]["ctx"] = []
    elif damage == "pin_leak":
        pins["uio_out[2]"]["ctx"] = [0, 2]
    elif damage == "pin_silent":               # context 3's changes never reached its pin
        pins["uio_out[3]"]["ctx"] = []
    elif damage == "control_blind":            # the control reached nothing of context 2
        reach[20]["control"] = False
    elif damage == "control_pin_blind":
        pins["uio_out[1]"]["control"] = False
    why = microscope.verdict(reach, pins, names)
    expect = {"leak": "was reached by contexts [2, 3]", "renamed": "names have changed",
              "unreached": "context 1's 2 named cells", "pin_leak": "uio_out[2] was reached",
              "pin_silent": "uio_out[3] was reached by contexts []",
              "control_blind": "no cell of context 2", "control_pin_blind": "context 1's pin"}
    assert any(expect[damage] in w for w in why), why
