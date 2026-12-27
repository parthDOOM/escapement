"""The site's "when the program stops" figure (site/py/stopplay.py): at a few of its points, a pair's
pins are those of the undisturbed run on every tick and one copy alone loses the transfer; and the
count of differing ticks sees an edge that comes one tick late."""
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "site" / "py"))
import stopplay  # noqa: E402


@pytest.mark.parametrize("action", stopplay.ACTIONS)
@pytest.mark.parametrize("pid", list(stopplay.PROGRAMS))
def test_a_pair_carries_on_and_one_copy_does_not(pid, action):
    for n in (5, 17, 30):
        r = stopplay.study(pid, n, action)
        assert r["differ"] == 0 and r["pair_ok"] and r["ticks"] == stopplay.PROGRAMS[pid].span
        assert r["at"] < r["took"] < r["at"] + 400            # a stop at once, a swap after its quiet window
        assert not r["one_ok"]
    assert stopplay.wrong({"id": pid, "span": r["ticks"], "runs": {action: [r]}}) == []


def test_an_edge_one_tick_late_is_counted():
    whole = stopplay.play("uart", True)
    late = {**whole, "pins": whole["pins"][:1] + whole["pins"][:-1]}
    edges = sum(a != b for a, b in zip(whole["pins"], whole["pins"][1:]))
    assert edges > 20 and stopplay.differing(whole, late) == edges
    assert stopplay.differing(whole, whole) == 0


def test_a_difference_stops_the_build():
    r = stopplay.study("uart", 17, "stop")
    assert stopplay.wrong({"id": "uart", "span": 9_000, "runs": {"stop": [{**r, "differ": 1}]}})
