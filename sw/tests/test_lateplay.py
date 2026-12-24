"""The site's "make it late" challenge (site/py/lateplay.py): every trick on the page ends
the way the page says, and the audit that compares the pins with the queued events
catches an edge one tick late or one tick early."""
import json
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "site" / "py"))
import escplay  # noqa: E402
import lateplay  # noqa: E402


@pytest.mark.parametrize("aid", [a["id"] for a in lateplay.ATTEMPTS])
def test_trick_ends_as_the_page_says(aid):
    a = lateplay.BY_ID[aid]
    r = json.loads(lateplay.attempt(a["source"]))
    assert r["ok"], r
    assert lateplay.verdict(r) == a["expect"]
    assert r["audit"]["mismatch_ticks"] == 0 and r["audit"]["mismatches"] == []


def first_edge(m, pin=0):
    rows = m.pins
    return next(t for t in range(1, len(rows))
                if (rows[t]["uio_out"] ^ rows[t - 1]["uio_out"]) >> pin & 1)


@pytest.mark.parametrize("shift", ["late", "early"])
def test_audit_catches_an_edge_off_by_one_tick(shift):
    json.loads(escplay.run(lateplay.source_of("crowd"), "blank", '{"ticks": 2000}'))
    m = escplay.LAST["m"]
    assert lateplay.audit(m)["mismatches"] == []
    t = first_edge(m)
    if shift == "late":
        m.pins[t] = dict(m.pins[t - 1], t=t)       # the pin keeps its old level one tick longer
    else:
        m.pins[t - 1] = dict(m.pins[t], t=t - 1)   # the pin changes one tick before its deadline
    a = lateplay.audit(m)
    assert a["mismatch_ticks"] == 1
    assert a["mismatches"] == [{"t": t if shift == "late" else t - 1, "pins": 1}]


def test_the_guided_walks_edits():
    """Two steps of "Show me how" edit a program for the reader (Tour steps in Late.tsx and
    Playground.tsx): the lines they replace are there, and the result is what the walk says."""
    src = REPO / "site" / "src" / "playground"
    wait = next(a["source"] for a in lateplay.ATTEMPTS if a["id"] == "wait")
    late = r"    WAITT.*\n    EMIT  1, 1, 1.*\n"
    assert f".replace(/{late}/" in (src / "Late.tsx").read_text(encoding="utf-8")
    moved, n = re.subn(late, "    EMIT  1, 1, 1\n    WAITT\n", wait)
    assert n == 1
    run = json.loads(lateplay.attempt(moved))
    assert run["ok"] and run["fault"] is None
    assert run["audit"]["due_drives"] == 1 and run["audit"]["mismatch_ticks"] == 0
    uart = (REPO / "firmware" / "uart_tx.asm").read_text(encoding="utf-8")
    line = r"MOVI  r0, 0x4B55.*"
    assert f".replace(/{line}/" in (src / "Playground.tsx").read_text(encoding="utf-8")
    assert len(re.findall(line, uart)) == 1
