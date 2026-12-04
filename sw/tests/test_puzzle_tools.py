"""test/puzzle's own checks as tests (the firmware's are in test_puzzle_chip.py).

- the puzzle's solution, kept once in test/puzzle/solution_cells.txt, reads as a valid
  board, and a damaged copy is refused;
- part B of the proof (unique_board.py): exactly one board meets the rules, the solution;
  without the touching rule, or without the regions, there are more;
- with the puzzle's files (PUZZLE_REPO): the reference model against the recovered gate
  netlist on a few hundred sequences, for both values of the undriven net, with a control
  (the model with the other value must be caught); and the netlist's four flip-flops
  without reset (the reply's byte counter) are 0 after one reset edge, whatever they held.
The formal parts A and C (equiv_puzzle.sh) need yosys and run outside pytest.
"""

from __future__ import annotations

import os
import random
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "test" / "puzzle"))
import stimuli  # noqa: E402
import unique_board  # noqa: E402
from escmodels.starchip import StarChip, verdict  # noqa: E402

PUZZLE = os.environ.get("PUZZLE_REPO")
needs_puzzle = pytest.mark.skipif(not PUZZLE, reason="PUZZLE_REPO (the solution repository) not set")


def test_solution_file_is_a_valid_board():
    bits = stimuli.solution_bits()
    assert len(bits) == 121 and bits.count("1") == 22
    ok, reply = verdict(stimuli.solution())
    assert ok == 1 and bytes(reply).startswith(b"(* TWO STARS *)")


@pytest.mark.parametrize("damage", ["short_row", "bad_char", "extra_row"])
def test_damaged_solution_file_is_refused(tmp_path, damage):
    lines = stimuli.SOLUTION_FILE.read_text().splitlines()
    rows = [i for i, ln in enumerate(lines) if ln.strip() and not ln.startswith("#")]
    if damage == "short_row":
        lines[rows[-1]] = lines[rows[-1]][:-1]
    elif damage == "bad_char":
        lines[rows[0]] = "2" + lines[rows[0]][1:]
    else:
        lines.append(lines[rows[0]])
    p = tmp_path / "cells.txt"
    p.write_text("\n".join(lines) + "\n")
    with pytest.raises(ValueError):
        stimuli.solution_bits(p)


def test_part_b_exactly_one_board():
    assert unique_board.boards() == [stimuli.solution()]


@pytest.mark.parametrize("rule", ["touch_rule", "region_rule"])
def test_part_b_controls_find_more(rule):
    assert len(unique_board.boards(**{rule: False}, limit=2)) > 1


@needs_puzzle
@pytest.mark.parametrize("floating", [0, 1])
def test_model_against_recovered_netlist(floating):
    from compare import first_difference, model_run, run_lanes
    from gatenet import GateNet
    net = GateNet(Path(PUZZLE), ties={"net_589": floating})
    cases = stimuli.suite(random.Random(1), 60)     # 118 sequences, all five replies
    gold = run_lanes(net, [s for _, s in cases])
    same = [first_difference(g, model_run(s, lambda: StarChip(floating)))
            for (_, s), g in zip(cases, gold)]
    assert same == [None] * len(cases)
    other = [first_difference(g, model_run(s, lambda: StarChip(1 - floating)))
             for (_, s), g in zip(cases, gold)]
    assert any(d is not None for d in other), "control: the other floating value not caught"


@needs_puzzle
def test_unreset_byte_counter_clears_on_reset_edge():
    from gatenet import GateNet
    net = GateNet(Path(PUZZLE))
    free = [q for kind, _, q, _, _ in net.flops if kind == "dfxtp"]
    assert len(free) == 4
    sim = net.sim(lanes=16)
    for bit, q in enumerate(free):            # lane v starts with the counter at v
        sim.q[q] = sum(((v >> bit) & 1) << v for v in range(16))
    assert len({tuple((sim.q[q] >> v) & 1 for q in free) for v in range(16)}) == 16
    sim.set(clk=0, rst_n=0, enable=0, I=0)    # control: rst_n low alone does not clear them
    assert any(sim.q[q] for q in free)
    sim.set(clk=sim.M)                        # one rising edge with rst_n low
    assert all(sim.q[q] == 0 for q in free)
