"""docs/30-TUTORIAL.md, run as a reader runs it: its program and its edge reader are taken
from the page's code blocks, and every command it shows is run from sw/ with the results the
page prints. The load step runs here on the simulated board and in CI on the RTL (make load)."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

SW = Path(__file__).resolve().parents[1]
PAGE = SW.parent / "docs" / "30-TUTORIAL.md"
UNIT = ".equ US, 25                       ; ticks in a microsecond, at 25 MHz"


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


def test_every_shown_answer_is_on_the_page_as_printed(mine):
    """Each command's lines from the page, but for those cut with "...", in the tool's own output."""
    page = PAGE.read_text(encoding="utf-8")
    listing = subprocess.run([sys.executable, "-m", "escasm", str(mine / "pulse.asm"), "-l"], cwd=SW,
                             capture_output=True, text=True, timeout=300).stdout
    shown = re.search(r"17 words -> ../mine/pulse.json\n(.*?)```", page, re.S)[1]
    for line in shown.splitlines():
        assert line.strip() == "..." or line in listing.splitlines(), line


def test_another_byte(mine):
    src = (mine / "pulse.asm").read_text(encoding="utf-8")
    assert "0xA500" in src
    (mine / "h.asm").write_text(src.replace("0xA500", "0x4800"), encoding="utf-8", newline="\n")
    run("-m", "escasm", str(mine / "h.asm"))
    assert run("-m", "escert", str(mine / "h.asm")).startswith("ctx 0: CHECKED, min_lead >= 9")
    run("-m", "esciss", str(mine / "h.json"), "--ticks", "3000", "--trace", str(mine / "h.jsonl"))
    assert run(str(mine / "edges.py"), str(mine / "h.jsonl")).splitlines()[-1] == \
        "start pulse 100 ticks; bits 01001000 = 0x48"


def test_load_on_the_simulated_board(mine, monkeypatch, capsys):
    monkeypatch.syspath_prepend(str(SW / "rp2350"))
    import bringup
    import escapement_demo
    import make_bundle
    from demoboard_mock import MockBoard, SimChip
    make_bundle.main([str(mine / "board"), str(mine / "pulse.asm")])
    capsys.readouterr()
    assert escapement_demo.run(str(mine / "board" / "pulse.json"), io=MockBoard(SimChip()).io(bringup))
    out = capsys.readouterr().out.splitlines()
    page = PAGE.read_text(encoding="utf-8").splitlines()
    for line in (next(x for x in out if x.startswith("pulse.asm")), "ctx 0 min_lead 9 wait_full 62",
                 "first fault none", "THE CHIP MATCHES THE MODEL"):
        assert line in out and line in page, line
    late = mine / "late.asm"
    late.write_text((mine / "pulse.asm").read_text(encoding="utf-8").replace(UNIT, ".equ US, 5"), encoding="utf-8")
    with pytest.raises(ValueError, match="expected CHECKED"):
        make_bundle.bundle(late)


def test_the_figure_is_current():
    r = subprocess.run([sys.executable, "scripts/tutorial_figure.py", "--check"], cwd=SW.parent, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_stopped_halfway_alone_and_with_an_understudy(mine):
    """Step 9: context 0 stopped at tick 300. The lone program loses the byte; its understudy sends it whole."""
    page = PAGE.read_text(encoding="utf-8")

    def edges(*options: str) -> list[str]:
        run("-m", "esciss", str(mine / "pulse.asm"), "--ticks", "3000", *options, "--trace", str(mine / "t.jsonl"))
        return run(str(mine / "edges.py"), str(mine / "t.jsonl")).splitlines()

    whole, cut = edges(), edges("--stop", "0:300")
    pair, saved = edges("--understudy"), edges("--understudy", "--stop", "0:300")
    assert cut[:-1] == whole[:7] and cut[-1] == "start pulse 100 ticks; bits 10 = 0x02"
    assert saved == pair and saved[-1] == whole[-1] == "start pulse 100 ticks; bits 10100101 = 0xA5"
    ticks = [[int(line[5:9]) for line in x[:-1]] for x in (whole, saved)]
    assert [t + 1 for t in ticks[0]] == ticks[1]                       # one tick later, every change
    assert edges("--understudy", "--stop", "1:300") == pair            # and the other copy may stop as well
    for options, out in (("--stop 0:300", cut), ("--understudy --stop 0:300", saved)):
        shown = re.search(rf"--ticks 3000 {options} --trace .*?\n\$ python .*?\n(.*?)```", page, re.S)[1]
        for line in shown.splitlines():
            assert line == "..." or line in out, line


def test_a_stop_after_the_end_and_a_program_without_an_understudy(mine):
    late = run("-m", "esciss", "../firmware/uart_tx.asm", "--ticks", "50", "--stop", "0:90", "--no-stop-when-idle")
    assert late.startswith("run cycles: 50 ")
    for tick in (644, 645, 2000):                                     # at or after its last cycle: the run it was
        assert run("-m", "esciss", str(mine / "pulse.asm"), "--ticks", "3000", "--stop", f"0:{tick}").startswith("run cycles: 645 ")
    split = run("-m", "esciss", "../firmware/uart_tx.asm", "--ticks", "50", "--stop", "0:20", "--no-stop-when-idle")
    assert split.startswith("run cycles: 50 ") and "ctx0: HALTED" in split
    r = subprocess.run([sys.executable, "-m", "esciss", "../firmware/combo_two_banks.asm", "--ticks", "50", "--understudy"], cwd=SW,
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 2 and "an understudy needs a one-page image with one context" in r.stderr


def test_too_fast_is_refused_where_escert_says(mine):
    assert with_unit(mine, "5").startswith("ctx 0: REFUTED at pc 7: PAST lead in [-8, -7]")
    fast = sorted(mine.glob("pulse_5_*.asm"))[0]
    sim = run("-m", "esciss", str(fast), "--ticks", "3000")
    assert "first fault: cause=3 subcode=3 ctx=0 pc=7 tick=63" in sim


def test_the_limit(mine):
    assert with_unit(mine, "10").startswith("ctx 0: REFUTED at pc 7")
    assert with_unit(mine, "11").startswith("ctx 0: NOT_PROVEN at pc 15")
    assert with_unit(mine, "11", **{"MOVHI r0, 0xA500": "MOVHI r0, 0"}).startswith("ctx 0: REFUTED")
    assert with_unit(mine, "12").startswith("ctx 0: CHECKED, min_lead >= 9")
    zeros = {"MOVHI r0, 0xA500": "MOVHI r0, 0", "LDLC  8": "LDLC  32"}
    assert with_unit(mine, "13", **zeros).startswith("ctx 0: REFUTED")
    assert with_unit(mine, "12", **zeros).startswith("ctx 0: REFUTED")
    assert with_unit(mine, "14", **zeros).startswith("ctx 0: CHECKED")
