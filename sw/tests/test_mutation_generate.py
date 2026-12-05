"""The RTL mutation generator (test/mutation/generate.py) mutates synthesised code only.

A mutant inside a verification-only block (`ifdef FORMAL, ESC_MON_CHECK, ...) changes no
gate, so the campaign can only prove it equivalent, at the cost of a test run and an
equivalence proof each. Up to 3.4 the generator's list of such macros lacked several, and
the 3.4 campaign's generated set held 47 mutants in the monitor's check blocks.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "test" / "mutation"))

import generate  # noqa: E402

GUARD = re.compile(r"^\s*`(ifdef|ifndef|elsif)\s+(\w+)", re.MULTILINE)
CHECK = re.compile(r"\b(assert|assume|cover)\s*\(|\$past\b|\(\*\s*any(const|seq)\s*\*\)")


def test_every_guard_in_the_mutated_files_is_classified():
    unknown = {}
    for f in generate.FILES:
        for _, name in GUARD.findall((generate.SRC / f).read_text()):
            if name not in generate.VERIFY_ONLY | generate.VARIANTS:
                unknown.setdefault(name, f)
    assert not unknown, ("a new `ifdef guard: add it to VERIFY_ONLY (never synthesised) or "
                         f"VARIANTS (a synthesisable choice) in generate.py: {unknown}")


def test_no_generated_mutant_is_in_check_code():
    in_check = [(m.id, m.desc) for m in generate.generate() if CHECK.search(m.old)]
    assert not in_check, in_check[:5]


def test_verification_only_blocks_are_skipped_through_elsif_and_else():
    text = "\n".join([
        "assign a = b & c;",
        "`ifdef ESC_NI",
        "assign d = e & f;",
        "`elsif ESC_TAPE_CHECK",
        "assign g = h & i;",
        "`else",
        "assign j = k & l;",
        "`endif",
        "`ifndef FORMAL",
        "assign m = n & o;",
        "`else",
        "assign p = q & r;",
        "`endif",
    ])
    kept = [ln.split("=")[0].split()[-1] for _, ln in generate.usable_lines(text)]
    assert kept == ["a", "j", "m"]
