"""The puzzle chip's program made by escrtl (docs/26, "From Verilog"): test/puzzle/small has the chip's rules in
Verilog, proved equal to the netlist recovered from the puzzle's layout by way of starchip_ref.v (prove.sh), and the
program that escrtl makes of it. Judged by the same model and the same sequences as firmware/puzzle_chip.asm."""

from __future__ import annotations

from pathlib import Path

import pytest

from escasm import assemble_file
from escert import certify
from escrtl import compile_chip, image_of, load
from test_puzzle_chip import SEQUENCES, differences, reply_of, run

SMALL = Path(__file__).resolve().parents[2] / "test" / "puzzle" / "small"
STEP = 478                         # ticks a step, one at every change of the pins: the page quotes it


@pytest.fixture(scope="module")
def img():
    return assemble_file(SMALL / "chip.asm")


def test_the_program_is_what_escrtl_makes():
    p = compile_chip(load(SMALL), seconds=1000)
    assert p.text == (SMALL / "chip.asm").read_text(encoding="utf-8")
    assert image_of(p.text).words == assemble_file(SMALL / "chip.asm").words


def test_certificate(img):
    assert all(c.status == "CHECKED" for c in certify(img))


@pytest.mark.parametrize("name,seq", SEQUENCES, ids=[n for n, _ in SEQUENCES])
def test_matches_reference_model(img, name, seq):
    """Inputs change with the clock's falling edge, so a period holds two steps."""
    for period, high in ((2 * STEP + 4, STEP + 2), (1200, 600)):
        obs, exp, m = run(img, seq, period, high)
        assert not m.fault_valid
        assert not differences(obs, exp), (period, differences(obs, exp)[:5])


def test_it_solves_the_puzzle(img):
    obs, _, _ = run(img, dict(SEQUENCES)["solution"], 1200, 600)
    assert reply_of(obs) == b"(* TWO STARS *)" and obs[-1][1] == 1


def test_a_clock_too_fast_is_wrong(img):
    """Control: at the rated clock of firmware/puzzle_chip.asm, 142 ticks, this program cannot follow."""
    assert differences(*run(img, dict(SEQUENCES)["solution"], 142, 71)[:2])
