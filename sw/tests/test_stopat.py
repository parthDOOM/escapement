"""The playground's "stop it here" (site/py/stopat.py): the visitor's program stopped, as a pair and alone. The build
(site/tools/runs.py) holds every stock program to the same at one tick."""
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "site" / "py"))
import escplay  # noqa: E402
import stopat  # noqa: E402


@pytest.mark.parametrize("sid, at", [("i2c", 700), ("i2c", 1900), ("spi", 517), ("can_rx", 6690), ("jtag", 807)])
def test_a_pair_carries_on_where_one_copy_does_not(sid, at):
    r = json.loads(stopat.stop(escplay.source_of(sid), sid, "{}", at))
    assert r["pair"]["ok"] and r["pair"]["differ"] == 0 and r["pair"]["was"]
    assert not r["one"]["ok"] and r["one"]["whole"] == r["pair"]["whole"]


def test_a_program_the_visitor_changed():
    """The certificate does not matter here: a program that falls behind faults, and both copies do."""
    slow = escplay.BLANK.replace(".equ DELAY, 10", ".equ DELAY, 9")
    assert slow != escplay.BLANK
    for source, runs in ((escplay.BLANK.replace("10", "12"), True), (slow, False)):
        r = json.loads(stopat.stop(source, "blank", "{}", 300))
        assert r["pair"]["was"] is runs and r["pair"]["differ"] == 0
        assert (r["one"]["differ"] > 0) is runs


def test_what_cannot_be_stopped_says_why():
    assert "4 contexts" in json.loads(stopat.stop(escplay.source_of("combo"), "combo", "{}", 100))["why"]
    assert "hex" in json.loads(stopat.stop(escplay.source_of("i2c"), "i2c", '{"addr": "zz"}', 100))["why"]
    assert json.loads(stopat.stop("nonsense", "blank", "{}", 100))["ok"] is False


def test_the_usb_keyboard_types():
    """Its host has to push where the program pops."""
    r = json.loads(escplay.run(escplay.source_of("usb"), "usb", '{"text": "Hi!"}'))
    assert "received the keys 'Hi!'" in r["result"]
