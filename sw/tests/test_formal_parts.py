"""The instruction proof runs in parts (formal/esc_core.sby, tasks tagged isa_part). Every assertion
of the checker (formal/esc_isa_check.v) that the isa task proves must be in exactly one part, or
nothing proves it: a pattern of a first split missed two of the four registers."""

import re
from fnmatch import fnmatchcase
from pathlib import Path

FORMAL = Path(__file__).resolve().parents[2] / "formal"


def _assertions():
    text = re.sub(r"//.*", "", (FORMAL / "esc_isa_check.v").read_text(encoding="utf-8"))
    names = re.findall(r"\b(isa_\w+)\s*:\s*assert\b", text)
    assert len(names) == len(set(names))
    return [n for n in names if not n.startswith(("isa_retry_", "isa_hand_"))]


def test_each_assertion_is_in_one_part():
    sby = (FORMAL / "esc_core.sby").read_text(encoding="utf-8")
    parts = re.findall(r"^(isa_\w+) isa_part$", sby, re.M)
    keeps = {}
    for p in parts:
        (line,) = re.findall(rf"^{p}: chformal -assert -remove c:isa_\* (.*)$", sby, re.M)
        assert re.fullmatch(r"(c:[\w*?]+ %d ?)+", line), line      # no range: Yosys has none
        keeps[p] = re.findall(r"c:(\S+) %d", line)
    names = _assertions()
    assert len(names) > 50 and len(parts) == 9
    for n in names:
        of = [p for p, pats in keeps.items() if any(fnmatchcase(n, x) for x in pats)]
        assert len(of) == 1, (n, of)
    for p, pats in keeps.items():
        for x in pats:
            assert any(fnmatchcase(n, x) for n in names), (p, x)
