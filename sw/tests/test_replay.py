"""The recorded runs that scripts/replay.py plays (scripts/replay/)."""
import copy
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
import replay as P  # noqa: E402

TRACE, ADB = (json.loads(P.FILES[n].read_text(encoding="utf-8")) for n in ("i2c_eeprom", "adb"))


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


def test_the_keyboard_s_recording_is_current_and_shows_what_it_should():
    """Refused here means that firmware/adb.asm changed: python scripts/replay.py adb --record."""
    alone, pair = P.replay(ADB)
    assert (alone["wrong"], pair["wrong"], pair["differ"]) == ((0, 1), None, False)
    assert [[b for b, *_ in x] for x in alone["seen"]] == [[0x3C], [0x3C]]                 # neither the key down nor up
    assert [[b for b, *_ in x] for x in pair["seen"]] == [[0x3C, 0x0E, 0xFF], [0x3C, 0x8E, 0xFF]]


def test_the_stopped_pair_drives_the_line_as_one_that_is_not_stopped():
    image = P.image_of([P.ADB, P.ADB], ADB["set"])
    computer = P.R.Board(P.Computer(P.ADB_PIN, P.ADB_MHZ))
    assert P.changes(P.play(image, computer, None, ADB["ticks"], P.KEYS)[0]) == ADB["runs"][1]["out"]


@pytest.mark.parametrize("n", range(5))
def test_a_damaged_recording_of_the_keyboard_is_refused(n):
    _, trace, k = P.damaged(ADB)[n]
    assert P.trace_sha(trace) == trace["sha256"]
    with pytest.raises(P.Refused, match="tick"):
        P.check(trace, trace["runs"][k])


@pytest.mark.parametrize("low, pause, answers", [(1, 1, 3), (1.1, 1, 1), (1, 0.6, 1), (1, 1.4, 1)])
def test_the_decoder_reads_an_answer_only_at_the_bus_s_times(low, pause, answers):
    """A line made here: one command, and an answer whose bits are `low` and whose pause is `pause` times what they have to be."""
    us, line = 4, []

    def put(level, length):
        line.extend([level] * round(length * us))

    def bits(values, by=1):
        for b in values:
            put(0, 35 if b else 65)
            put(1, 100 * by - (35 if b else 65))

    byte = lambda v: [v >> 7 - i & 1 for i in range(8)]
    put(1, 100), put(0, 800), put(1, 70), bits([*byte(0x3C), 0]), put(1, 200 * pause - 35)
    bits([1, *byte(0x12), *byte(0x34), 0], low), put(1, 300)
    (seen,) = P.Adb.decode(line, {"clock_mhz": us, "line": 0})
    assert [b for b, *_ in seen] == [0x3C, 0x12, 0x34][:answers]


def test_a_change_the_chip_does_not_answer_is_seen_by_the_checksum():
    t = copy.deepcopy(TRACE)
    t["runs"][1]["pin_changes"] += 1
    with pytest.raises(P.Refused, match="checksum"):
        P.replay(t)


def test_a_recording_of_other_program_words_is_refused():
    run = {**TRACE["runs"][0], "words_sha256": "0" * 64}
    with pytest.raises(P.Refused, match="other program words"):
        P.check(TRACE, run)
