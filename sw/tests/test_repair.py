"""A real fault, in its smallest form, and its repair in use (scripts/repair.py, docs/32-UNDERSTUDY.md)."""
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
import interrupted as I  # noqa: E402
import repair as R  # noqa: E402

FIXED = REPO / "firmware" / "i2c_eeprom.asm"


def transfers(image, at):
    ctl = R.I2cController(R.SCL, R.SDA, [("write", R.DEV, 0x10, [0xDE, 0xAD]), ("read", R.DEV, 0x10, 2)], mode="fast")
    m = R.Machine(image, board=R.Board(ctl, R.OneChange(at), record=False), record=False)
    m.run(14000, stop_when_idle=False)
    return [r["acks"] for r in ctl.results] == [[True] * 4, [True] * 3] and ctl.results[1]["data"] == [0xDE, 0xAD]


@pytest.mark.parametrize("pair", [False, True])
def test_one_change_on_an_unused_pin_costs_the_old_program_a_clock(pair):
    """SCL falls at tick 411. A change 6 to 8 ticks before makes version 3.4.2's program miss it, alone or as the
    driving copy of a pair; without a change it works, and the corrected program works either way."""
    old, new = R.assemble(R.OLD), R.assemble_file(FIXED)
    first, last = (R.with_understudy(old, 1, new), R.with_understudy(new, 1)) if pair else (old, new)
    assert transfers(first, 1 << 40)
    for at in (403, 404, 405):
        assert not transfers(first, at)
        assert transfers(last, at)


def test_the_program_is_repaired_while_it_serves():
    r = R.repair(seed=1, transfers=3, say=lambda _: None)
    assert not r["wrong"] and r["memory_right"] and not r["bus_errors"] and len(r["stages"]) == 4


def test_a_copy_that_has_not_seen_an_address_is_told_apart():
    """The new copy's address pointer is 0 until a transfer sets it. Handed the pins before that it answers wrongly, and
    the chip's difference flag says so in time."""
    r = R.too_early(seed=1)
    assert r["flagged"] and r["wrong"] == r["transfers"]


@pytest.mark.parametrize("frames, words", [(22, 40), (29, None), (41, None)])
def test_a_host_that_dies_during_the_repair_is_replaced(frames, words):
    """In the middle of a word of the program, before the difference flag is read, and with the swap asked for. The next
    host writes the whole page (plan_restore) and finishes."""
    r = I.cut(frames, words)
    assert not r["wrong"] and r["page_right"] and r["swapped"] and r["driver_at_the_end_right"]
    assert (r["live_found"] == [1]) == (words is not None)
