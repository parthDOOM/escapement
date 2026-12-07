"""firmware/puzzle_chip.asm: the puzzle chip of the 2026 ASIC reverse-engineering puzzle,
emulated.

Three judges, each compared on every clock cycle, just before each rising edge of clk:
- the reference model (escmodels.starchip), which test/puzzle proves equal to the gate
  netlist recovered from the puzzle's GDS (equiv_puzzle.sh parts A and C, with
  unique_board.py as part B);
- that recovered netlist itself (PUZZLE_REPO: the directory test/puzzle/fetch.sh builds, with
  netlist_geometry.json and the Sky130 cell models);
- the puzzle's own example_inputs.vcd, time-scaled (PUZZLE_VCD, or PUZZLE_REPO).
The puzzle's files are not in this repository; the tests that need them skip without them.

Timing: the limits in the firmware's header are checked at every alignment of the clock
with the checker's poll and the mirror's loop, and one tick past each limit some alignment
must fail.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from escasm import assemble, assemble_file
from escert import certify
from esciss import Machine
from escmodels import Board, SplitBoard
from escmodels.starchip import (BIG_BANG, CELLS, EMPTY_SKY, N, NOT_TOUCH, REGIONS, SUCCESS,
                                TRY_AGAIN, LevelProbe, StarChipDriver)

REPO = Path(__file__).resolve().parents[2]
FW = REPO / "firmware"
sys.path.insert(0, str(REPO / "test" / "puzzle"))
from stimuli import frame, named_sequences, solution  # noqa: E402

# The rated timing, in ticks (the firmware's CLK_PERIOD, CLK_HIGH, CLK_LOW: see its header).
_SYM = assemble_file(FW / "puzzle_chip.asm").symbols
PERIOD, HIGH, LOW = _SYM["CLK_PERIOD"], _SYM["CLK_HIGH"], _SYM["CLK_LOW"]
# Alignments. The checker restarts its poll a fixed time after each edge it sees, so where a
# poll falls at the next edge is set by the phases before it, not only by where the clock
# starts; the mirror's loop runs free, so the start moves it. A limit is therefore held
# fixed while the other phase takes OTHER consecutive values (the checker's poll loop: 5
# instructions, 2 ticks each, paired), each at STARTS starts: the mirror's loop (MPER), and
# the 4-tick grid on which the checker's WAITP for the end of a reset retries, which sets
# the phase its polls keep for the whole frame (lcm(4, 10) = 20). Until 6 December only the
# start was swept, over 20, which never moved the checker's poll relative to the edges.
OTHER, STARTS = 10, 20
assert _SYM["MPER"] == OTHER


def image(**equ):
    if not equ:
        return assemble_file(FW / "puzzle_chip.asm")
    head = "".join(f".equ puzzle_chip.{k}, {v}\n" for k, v in equ.items())
    return assemble(head + '.include "puzzle_chip.asm"\n', base_dir=FW)


def run(img, seq, period=None, high=None, phase=0, model_floating=0):
    """(observed, expected, machine) for one input sequence on the ISS."""
    period = period or PERIOD
    high = high or HIGH
    drv = StarChipDriver(seq, period, high, start=2000 + phase)
    board_a = Board(drv.probe, pullups=0, record=False)
    board_b = SplitBoard(drv, outputs=0x10, pullups=0, record=False)
    m = Machine(img, board=board_a, board_b=board_b)
    m.run(drv.end(), stop_when_idle=False)
    return drv.observed(), drv.expected(floating=model_floating), m


def differences(observed, expected):
    if len(observed) != len(expected):              # a missing edge is a difference too
        return [("edges", len(observed), len(expected))]
    return [(k + 1, o, e) for k, (o, e) in enumerate(zip(observed, expected)) if o != e]


def reply_of(observed):
    return bytes(o for o, _ in observed if o)


@pytest.fixture(scope="module")
def img():
    return image()


SEQUENCES = named_sequences()      # the bench plays the same ones (puzzle_bundles.py)


def test_certificate(img):
    certs = certify(img)
    assert [c.ctx for c in certs] == [0, 1]
    assert img.ctx_pair[0] and img.ctx_pair[1] and not any(img.ctx_enable[2:]), "both paired"
    assert all(c.status == "CHECKED" and c.min_lead >= 1 for c in certs), [str(c) for c in certs]


def test_tables_are_the_models(img):
    """The descriptors and replies in the tape are the reference model's region map and
    replies (a transcription check), for both FLOAT builds."""
    s = img.symbols
    last = {REGIONS[k // N][k % N]: k for k in range(CELLS)}
    for k in range(CELLS):
        r, c = divmod(k, N)
        g = REGIONS[r][c]
        w = img.tape[s["DESC"] + k]
        assert w & 0xFF == s["COL"] + c and (w >> 16) & 0xFF == s["REG"] + g, k
        flags = (w >> 8) & 0xFF
        assert flags == ((c == N - 1) | (r == N - 1) << 1 | (last[g] == k) << 2 | (k == CELLS - 1) << 3), k
    replies = {"T_SUCC": SUCCESS, "T_TOUCH": NOT_TOUCH[0], "T_TRY": TRY_AGAIN,
               "T_EMPTY": EMPTY_SKY, "T_BANG": BIG_BANG}
    for name, rep in replies.items():
        assert [img.tape[s[name] + i] for i in range(16)] == list(rep), name
    one = image(FLOAT=1)
    assert [one.tape[s["T_TOUCH"] + i] for i in range(16)] == list(NOT_TOUCH[1])


@pytest.mark.parametrize("name,seq", SEQUENCES, ids=[n for n, _ in SEQUENCES])
def test_matches_reference_model(img, name, seq):
    obs, exp, m = run(img, seq)
    assert not m.fault_valid
    assert not differences(obs, exp), differences(obs, exp)[:5]


def test_replies_are_seen(img):
    """The five replies (and success with the first) reach the pins."""
    seen = {}
    for name in ("solution", "try_again", "empty_sky", "big_bang", "not_touch"):
        obs, _, _ = run(img, dict(SEQUENCES)[name])
        seen[name] = (reply_of(obs), max(s for _, s in obs))
    assert seen["solution"] == (b"(* TWO STARS *)", 1)
    assert seen["try_again"] == (b"TRY AGAIN", 0)
    assert seen["empty_sky"] == (b"EMPTY SKY", 0)
    assert seen["big_bang"] == (b"BIG BANG", 0)
    assert seen["not_touch"] == (b'TWO"NOT TOUCH', 0)


def test_float1_build():
    """FLOAT=1 builds the other touching reply; the default build is caught by a model
    with the other value (the comparison is not blind to the reply's bytes)."""
    seq = dict(SEQUENCES)["not_touch"]
    obs, exp, _ = run(image(FLOAT=1), seq, model_floating=1)
    assert not differences(obs, exp)
    obs, exp, _ = run(image(), seq, model_floating=1)
    assert differences(obs, exp)


@pytest.mark.parametrize("cell", [7, 57, 113])
def test_control_region_moved_is_caught(cell):
    """Control: an image whose descriptor puts one of the solution's stars in another
    region must differ from the model on the solution (TRY AGAIN instead of success)."""
    img = image()
    s = img.symbols
    w = img.tape[s["DESC"] + cell]
    g = ((w >> 16) & 0xFF) - s["REG"]
    img.tape[s["DESC"] + cell] = (w & 0xFFFF) | (s["REG"] + (g + 1) % N) << 16
    assert solution()[cell] == 1
    obs, exp, _ = run(img, dict(SEQUENCES)["solution"])
    assert differences(obs, exp)
    assert reply_of(obs) == b"TRY AGAIN"


# ---- timing ----------------------------------------------------------------------------

# The full board twice: after an idle edge, and from the first edge after the reset, which
# set the rated period (at 248 ticks its reply came one edge late, found 6 December).
STRESS = [dict(SEQUENCES)[n] for n in ("solution", "big_bang", "reset_mid_reply", "one_edge_reset")] + \
    [frame([1] * CELLS, idle=0)]


def fails(img, combos, first=False, starts=range(STARTS)):
    """The (period, high, start, sequence) runs that differ from the model, over the given
    (period, high) pairs and starts; with `first`, stop at the first."""
    n = 0
    for period, high in combos:
        for start in starts:
            for seq in STRESS:
                if differences(*run(img, seq, period, high, start)[:2]):
                    n += 1
                    if first:
                        return n
    return n


def corner(which, period=PERIOD):
    """The shortest high phase or the shortest low phase, held at its limit while the period
    takes OTHER values from `period` (so the other phase takes OTHER values too)."""
    if which == "high":
        return [(period + d, HIGH) for d in range(OTHER)]
    return [(period + d, period + d - LOW) for d in range(OTHER)]


def long_phase(high=None, low=None):
    """One phase at its value, the other long (from 2 * PERIOD) over OTHER values."""
    if high is not None:
        return [(high + 2 * PERIOD + d, high) for d in range(OTHER)]
    return [(low + 2 * PERIOD + d, 2 * PERIOD + d) for d in range(OTHER)]


@pytest.mark.parametrize("block", range(4))
@pytest.mark.parametrize("which", ["high", "low"])
def test_rated_timing_every_alignment(img, which, block):
    """The shortest high phase, and the shortest low phase, at the shortest periods, at every
    alignment (the starts in four blocks, to spread the runs over the test workers)."""
    assert PERIOD - HIGH >= LOW
    assert fails(img, corner(which), starts=range(block, STARTS, 4)) == 0


@pytest.mark.parametrize("limit", ["period", "high", "low"])
def test_limits_are_tight(img, limit):
    """One tick past a limit, some alignment fails: the rated numbers are the bound. The
    period is tried at both corners; high and low alone with the other phase long."""
    if limit == "period":
        assert fails(img, [(PERIOD - 1, HIGH), (PERIOD - 1, PERIOD - 1 - LOW)], first=True)
    elif limit == "high":
        assert fails(img, long_phase(high=HIGH - 1), first=True)
    else:
        assert fails(img, long_phase(low=LOW - 1), first=True)


# ---- the outside judges: the recovered netlist and the puzzle's VCD ---------------------

PUZZLE = os.environ.get("PUZZLE_REPO")
VCD = os.environ.get("PUZZLE_VCD") or (PUZZLE and str(Path(PUZZLE) / "example_inputs.vcd"))


def netlist_before_edges(net, seq):
    """The recovered netlist's (O, success) just before each rising edge k >= 1."""
    sim = net.sim()
    out = []
    for k, (r, e, i) in enumerate(seq):
        sim.set(clk=0, rst_n=r, enable=e, I=i)
        if k:
            out.append((sim.O(), sim.success()))
        sim.set(clk=1)
    return out


@pytest.mark.skipif(not PUZZLE, reason="PUZZLE_REPO (test/puzzle/fetch.sh) not set")
@pytest.mark.parametrize("floating", [0, 1])
def test_against_recovered_netlist(floating):
    from gatenet import GateNet
    net = GateNet(PUZZLE, ties={"net_589": floating})
    img = image(FLOAT=floating)
    for name, seq in SEQUENCES:
        obs, _, _ = run(img, seq)
        assert obs == netlist_before_edges(net, seq), name
    # control: the other floating value differs on a touching board
    other = GateNet(PUZZLE, ties={"net_589": 1 - floating})
    seq = dict(SEQUENCES)["not_touch"]
    assert run(img, seq)[0] != netlist_before_edges(other, seq)


@pytest.mark.skipif(not (VCD and Path(VCD).exists()),
                    reason="the puzzle's VCD not found (PUZZLE_VCD or PUZZLE_REPO)")
def test_puzzle_vcd_time_scaled(img):
    """example_inputs.vcd, every event time-scaled to the emulator's clock (a 10 ns period
    becomes `PERIOD` ticks or more), judged by the outputs the VCD itself records: it shows
    TRY AGAIN twice."""
    from puzzle_vcd import VcdReplay
    tpn = -(-PERIOD // 10)
    rep = VcdReplay(VCD, ticks_per_ns=tpn)
    probe = LevelProbe()
    m = Machine(img, board=Board(probe, pullups=0, record=False),
                board_b=SplitBoard(rep, outputs=0x10, pullups=0, record=False))
    m.run(rep.end, stop_when_idle=False)
    diffs, shown = rep.judge(probe)
    assert not diffs, diffs[:5]
    assert bytes(shown) == b"TRY AGAIN" * 2
    # control: the same replay against a build that answers otherwise must differ
    bad = image()
    bad.tape[bad.symbols["T_TRY"]] = ord("X")
    probe2, rep2 = LevelProbe(), VcdReplay(VCD, ticks_per_ns=tpn)
    m = Machine(bad, board=Board(probe2, pullups=0, record=False),
                board_b=SplitBoard(rep2, outputs=0x10, pullups=0, record=False))
    m.run(rep2.end, stop_when_idle=False)
    assert rep2.judge(probe2)[0]
