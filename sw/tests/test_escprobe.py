"""escprobe: trial programs that ask an I2C target what timing it accepts, and the search.

On the ISS against WindowTarget, a target whose windows are set here: for each probed
quantity the search must find the window it was given, to the tick, and a window moved by
some ticks must move the answer by as many (the control: a probe that answered the same
for both would be measuring itself). A target that acknowledges any address must be
caught by the wrong-address control, and one that never acknowledges must be reported,
not given a threshold. The search itself is checked on made-up trials, a fuzzy edge
among them.
"""

from __future__ import annotations

import pytest

from escert import certify
from escprobe import i2c, search
from escprobe.sim import SimProbe
from escprobe.target import WindowTarget

ADDR, WRONG = 0x3C, 0x55
KW = {"low": "min_low", "high": "min_high", "setup": "min_setup", "hold": "min_hold"}


@pytest.mark.parametrize("mode", i2c.MODES)
def test_trial_programs_are_certified(mode):
    """Every probed value, every path: no edge can be refused."""
    certs = certify(i2c.image(mode))
    assert [c.status for c in certs] == ["CHECKED"] and certs[0].min_lead >= 1, [str(c) for c in certs]


def probe(mode, window, **target_kw):
    tg = WindowTarget(2, 3, ADDR, **{KW[mode]: window}, **target_kw)
    p = SimProbe(mode, tg)
    trial = search.AddressedTrial(p.ack, ADDR, WRONG, mode)
    res = search.threshold(trial, 0, (1 << i2c.BITS) - 1, repeats=1)
    assert not p.errors(), p.errors()
    return res, trial


@pytest.mark.parametrize("mode,windows", [("low", (30, 41)), ("high", (17, 9)),
                                          ("setup", (9, 23)), ("hold", (12, 5))])
def test_the_window_set_is_the_window_found(mode, windows):
    found = []
    for w in windows:
        res, trial = probe(mode, w)
        assert res["sharp"] and not trial.control_acks, res
        found.append(i2c.phase_ticks(mode, res["threshold"]))
    assert found == list(windows)            # moved by exactly as much as the window was


def test_the_low_probe_refuses_the_one_address_it_cannot_measure():
    """At 0x55 every bit changes SDA, so no low phase is shortened: a target that needs 30
    ticks looked as if it accepted the shortest. Every other address has a bit to probe."""
    refused = []
    for addr in range(128):
        try:
            search.AddressedTrial(None, addr, WRONG, "low")
        except ValueError:
            refused.append(addr)
    assert refused == [0x55]
    for mode in ("high", "setup", "hold"):
        search.AddressedTrial(None, 0x55, WRONG, mode)
    p = SimProbe("low", WindowTarget(2, 3, 0x55, min_low=30))     # what the refusal prevents
    assert search.threshold(search.AddressedTrial(p.ack, 0x55, 0x2A), 0, 127, 1)["reason"] == "accepts lo"


def test_the_low_phase_is_not_confounded_with_setup_or_hold():
    """A target that also needs 5 ticks of hold and 8 of setup: the low phases probed are
    those of bits whose SDA does not change, so its low window is still found exactly. (A
    probe that changed SDA one tick after every fall found no threshold at all here.)"""
    tg = WindowTarget(2, 3, ADDR, min_low=30, min_hold=5, min_setup=8)
    p = SimProbe("low", tg)
    res = search.threshold(search.AddressedTrial(p.ack, ADDR, WRONG), 0, 127, repeats=1)
    assert res["sharp"] and i2c.phase_ticks("low", res["threshold"]) == 30, res


def test_a_target_that_answers_any_address_is_caught():
    res, trial = probe("low", 30, any_address=True)
    assert trial.control_acks                # the wrong address was acknowledged
    assert res["threshold"] is None and res["reason"] == "rejects hi"


def test_a_target_that_never_answers_is_reported():
    tg = WindowTarget(2, 3, 0x3D, min_low=30)                 # another address
    p = SimProbe("low", tg)
    res = search.threshold(search.AddressedTrial(p.ack, ADDR, WRONG), 0, 127, repeats=1)
    assert res["threshold"] is None and res["reason"] == "rejects hi"


# ---- the search on made-up trials ---------------------------------------------------

def test_search_finds_a_sharp_edge():
    res = search.threshold(lambda v: v >= 37, 0, 127, repeats=3)
    assert (res["threshold"], res["rejected_below"], res["sharp"]) == (37, 36, True)


def test_search_measures_a_fuzzy_edge():
    count = {}

    def trial(v):                            # 33..36 accepted on some tries only
        count[v] = count.get(v, 0) + 1
        return v >= 37 or (33 <= v < 37 and count[v] % 2 == 0)
    res = search.threshold(trial, 0, 127, repeats=4)
    assert res["threshold"] == 37 and res["rejected_below"] == 32
    assert not res["sharp"] and res["reason"] == "a fuzzy edge"


def test_search_refuses_what_it_cannot_bound():
    assert search.threshold(lambda v: False, 0, 127)["reason"] == "rejects hi"
    res = search.threshold(lambda v: True, 0, 127)
    assert (res["threshold"], res["reason"]) == (0, "accepts lo")
