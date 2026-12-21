"""docs/30-TUTORIAL.md, run as a reader runs it: its program and its edge reader are taken
from the page's code blocks, and every command it shows is run from sw/ with the results the
page prints."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

SW = Path(__file__).resolve().parents[1]
PAGE = SW.parent / "docs" / "30-TUTORIAL.md"
UNIT = ".equ US, CLK_KHZ // 1000          ; ticks per microsecond: 25 at 25 MHz"


def blocks(lang: str) -> list[str]:
    return re.findall(rf"^```{lang}\n(.*?)^```", PAGE.read_text(encoding="utf-8"), re.M | re.S)


def run(*args: str) -> str:
    r = subprocess.run([sys.executable, *args], cwd=SW, capture_output=True, text=True,
                       timeout=300)
    assert r.returncode in (0, 1), r.stderr          # escert exits 1 when not CHECKED
    return r.stdout


@pytest.fixture
def mine(tmp_path):
    program = blocks("asm")[0]
    assert UNIT in program
    (tmp_path / "pulse.asm").write_text(program, encoding="utf-8", newline="\n")
    (tmp_path / "edges.py").write_text(blocks("python")[0], encoding="utf-8", newline="\n")
    return tmp_path


def with_unit(mine: Path, unit: str, **edits: str) -> str:
    src = (mine / "pulse.asm").read_text(encoding="utf-8").replace(UNIT, f".equ US, {unit}")
    for old, new in edits.items():
        assert old in src
        src = src.replace(old, new)
    path = mine / f"pulse_{unit}_{len(edits)}.asm"
    path.write_text(src, encoding="utf-8", newline="\n")
    return run("-m", "escert", str(path)).splitlines()[0]


def test_assemble_certify_simulate_decode(mine):
    r = subprocess.run([sys.executable, "-m", "escasm", str(mine / "pulse.asm"), "-l"], cwd=SW,
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0 and "17 words" in r.stderr       # the summary line goes to stderr
    assert r.stdout.splitlines()[-1].split()[:3] == ["16", "02000000", "HALT"]
    assert run("-m", "escert", str(mine / "pulse.asm")).startswith(
        "ctx 0: CHECKED, min_lead >= 9 (36 event sites, 127 states)")
    sim = run("-m", "esciss", str(mine / "pulse.json"), "--ticks", "3000",
              "--trace", str(mine / "trace.jsonl"))
    assert "run cycles: 645" in sim and "min_lead=9 " in sim and "wait_full=62 " in sim
    assert "first fault: none" in sim
    edges = run(str(mine / "edges.py"), str(mine / "trace.jsonl"))
    assert edges.splitlines()[0] == "tick   42: pin 0 -> 1  (after 25 ticks)"
    assert edges.splitlines()[-1] == "start pulse 100 ticks; bits 10100101 = 0xA5"


def test_too_fast_is_refused_where_escert_says(mine):
    assert with_unit(mine, "5").startswith("ctx 0: REFUTED at pc 7: PAST lead in [-8, -7]")
    fast = sorted(mine.glob("pulse_5_*.asm"))[0]
    sim = run("-m", "esciss", str(fast), "--ticks", "3000")
    assert "first fault: cause=3 subcode=3 ctx=0 pc=7 tick=63" in sim


def test_the_limit(mine):
    assert with_unit(mine, "10").startswith("ctx 0: REFUTED at pc 7")
    assert with_unit(mine, "11").startswith("ctx 0: NOT_PROVEN at pc 15")
    assert with_unit(mine, "12").startswith("ctx 0: CHECKED, min_lead >= 9")
    zeros = {"MOVHI r0, 0xA500": "MOVHI r0, 0", "LDLC  8": "LDLC  32"}
    assert with_unit(mine, "12", **zeros).startswith("ctx 0: REFUTED")
    assert with_unit(mine, "14", **zeros).startswith("ctx 0: CHECKED")
