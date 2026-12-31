"""The second judges of held-out round 2 (heldout/judges/README.md) must pass good exchanges, fail each planted mistake
by the rule it breaks, and call a run that shows too little incomplete. No chip and no simulator here: the programs
themselves are judged by heldout/judges/score.py, in CI's `judges` job."""
import re
import subprocess
import sys
from pathlib import Path

import pytest

JUDGES = Path(__file__).resolve().parents[2] / "heldout" / "judges"
NAMES = re.search(r"JUDGES = \[(.*?)\]", (JUDGES / "controls.py").read_text(encoding="utf-8"), re.S).group(1)
NAMES = re.findall(r'"(\w+)"', NAMES)


@pytest.mark.parametrize("name", NAMES)
def test_a_judge_passes_and_fails_what_it_should(name):
    r = subprocess.run([sys.executable, "-B", "controls.py", name], cwd=JUDGES, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-2000:]


def test_every_program_of_the_round_has_a_judge():
    hand_ins = {p.stem for p in (JUDGES.parent / "round2" / "handins").glob("*.json")}
    assert set(NAMES) == hand_ins and all((JUDGES / f"{n}.py").exists() for n in NAMES)
