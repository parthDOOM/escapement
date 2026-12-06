"""The site's puzzle chip scenario (site/py/escplay.py, `puzzle`): each board on the page
gets the reply the page names, the same as the reference model at every edge, and the
board the page finds from the rules is the solution's one copy (test/puzzle)."""
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "site" / "py"))
sys.path.insert(0, str(REPO / "test" / "puzzle"))
import escplay  # noqa: E402
from stimuli import solution  # noqa: E402

REPLIES = {"the solution": ("(* TWO STARS *)", "high"), "two stars touch": ('TWO"NOT TOUCH', "low"),
           "one star moved": ("TRY AGAIN", "low"), "no star": ("EMPTY SKY", "low"),
           "every cell a star": ("BIG BANG", "low")}


def test_the_clock_is_the_rated_one():
    from escasm import assemble_file
    sym = assemble_file(REPO / "firmware" / "puzzle_chip.asm").symbols
    assert escplay.PUZZLE_CLOCK == (sym["CLK_PERIOD"], sym["CLK_HIGH"])


def test_the_search_finds_the_solution():
    assert escplay._puzzle_board("the solution") == solution()


@pytest.mark.parametrize("board", escplay.PUZZLE_BOARDS)
def test_board_gets_its_reply(board):
    r = json.loads(escplay.run(escplay.source_of("puzzle"), "puzzle", json.dumps({"board": board})))
    assert r["ok"] and r["fault"] is None and not r["errors"], r.get("error")
    text, succ = REPLIES[board]
    assert f'answered "{text}" with success {succ}' in r["result"], r["result"]
    assert "the reference model shows the same at every one" in r["result"], r["result"]
    assert [c["status"] for c in r["certs"]] == ["CHECKED", "CHECKED"]
