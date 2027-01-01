"""The recorded I2C runs that scripts/replay.py plays (scripts/replay/i2c_eeprom.json)."""
import copy
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
import replay as P  # noqa: E402

TRACE = json.loads(P.FILE.read_text(encoding="utf-8"))


def test_the_recording_is_current_and_shows_what_it_should():
    """Refused here means that firmware/i2c_eeprom.asm changed: python scripts/replay.py --record."""
    runs = P.replay(TRACE)
    assert [r["wrong"] for r in runs] == [(0, 3), None, (0, 3), None]
    assert [r["differ"] for r in runs] == [False, True, False, False]


@pytest.mark.parametrize("n", range(5))
def test_a_damaged_recording_is_refused_with_its_checksum_made_right(n):
    _, trace, k = P.damaged(TRACE)[n]
    assert P.trace_sha(trace) == trace["sha256"]
    with pytest.raises(P.Refused, match="tick"):
        P.check(trace, trace["runs"][k])


def test_a_change_the_chip_does_not_answer_is_seen_by_the_checksum():
    t = copy.deepcopy(TRACE)
    t["runs"][1]["pin_changes"] += 1
    with pytest.raises(P.Refused, match="checksum"):
        P.replay(t)


def test_a_recording_of_other_program_words_is_refused():
    run = {**TRACE["runs"][0], "words_sha256": "0" * 64}
    with pytest.raises(P.Refused, match="other program words"):
        P.check(TRACE, run)
