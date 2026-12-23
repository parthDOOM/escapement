"""Packages: composition checks and a live reload of one package while another runs."""

import copy
import dataclasses
import random

import pytest

from escasm import assemble, paged
from esciss import Machine
from eschost.live import plan_reload
from eschost.packages import ROOT, build, compose, live_reload
from eschost.reload_experiment import CLOCK, experiment, judge_spi, run, spi_schedule
from esccontract import oracle as i2c_oracle


def test_composition_is_checked_in_its_final_allocation():
    i2c = build(ROOT / "packages/i2c-register-read.yaml")
    spi = build(ROOT / "packages/spi-memory-read-mode0.yaml")
    image, checks = compose([i2c, spi], 50_000_000)
    assert all(line.split(": ")[1].startswith("CHECKED") for line in checks["escert"])
    assert set(checks["admission"]["states_checked"]) == {"0", "1"}
    spi.page = 0
    with pytest.raises(ValueError, match="page 0 is taken by two packages"):
        compose([i2c, spi], 50_000_000)


def test_live_reload_leaves_the_other_package_untouched():
    result = experiment(seed=1)
    assert [r["outcome"] for r in result["reloads"]] == ["reloaded"] * 4
    i2c = result["i2c"]
    assert i2c["identical_with_and_without_reloads"] and i2c["replies"] == i2c["transactions"]
    assert i2c["oracle_with_reloads"] == [] and i2c["oracle_without"] == []
    assert all(not s["violations"] for s in result["spi_segments_with_reloads"])
    assert any(s.get("violations") for s in result["spi_segments_without_reloads"])     # the reloads mattered
    r = result["refusals"]
    assert r["update_covers_context_0_page"]["outcome"] == "refused"
    assert r["update_changes_pin_configuration"]["outcome"] == "refused"
    assert r["update_during_a_frame"]["outcome"] == "refused"
    assert r["stop_after_a_frame_began"]["outcome"] == "stopped" and r["i2c_after_the_race"] == []


def packages():
    return (build(ROOT / "packages/i2c-register-read.yaml"), build(ROOT / "packages/spi-memory-read-mode0.yaml"),
            build(ROOT / "packages/spi-memory-read-mode3.yaml"))


def test_a_deployment_refuses_what_a_reload_would_disturb():
    """compose asks plan_reload whether a package can be replaced at all. It used to ask with
    nothing changed, which returned before any check."""
    i2c, spi, _ = packages()
    with pytest.raises(ValueError, match="compiled for 50000000 Hz"):
        compose([i2c, spi], 25_000_000)                    # every interval would double
    for twice in ([spi, spi], [spi, copy.copy(spi)]):
        with pytest.raises(ValueError, match="twice|taken by two packages"):
            compose(twice, 50_000_000)
    both = assemble(".entry 0, a\n.entry 1, b\n.own 0, 0\na: JMP a\nb: JMP b\n")
    with pytest.raises(ValueError, match="page 0, which context 0 fetches"):
        plan_reload(both, both, 1, any_program=True)
    capture = paged({0: assemble(".entry 0, a\na: CAPT r0\nb: JMP b\n"), 1: assemble(".entry 1, b\nb: JMP b\n")})
    with pytest.raises(ValueError, match="capture unit"):
        plan_reload(capture, capture, 1)


def test_live_reload_goes_by_the_program_that_runs():
    """The idle check read the new program's label: with the old one's elsewhere, an idle chip
    was refused. A context an earlier attempt left stopped can be replaced; a package with no
    reload entry is refused, not a crash."""
    i2c, spi0, spi3 = packages()
    moved = dataclasses.replace(spi3, image=dataclasses.replace(
        spi3.image, symbols={k: v + 20 for k, v in spi3.image.symbols.items()}))
    d0, d3 = compose([i2c, spi0], 50_000_000)[0], compose([i2c, spi3], 50_000_000)[0]
    m = Machine(d0, board_b=lambda t, ob: 0b01000, record=False)    # CS (bank B, pin 3) high: idle
    m.run(2_000, stop_when_idle=False)
    assert live_reload(m, d0, d3, i2c)["reason"].endswith("never replaced live")
    m.host_ctx_stop(2)
    m.run(10, stop_when_idle=False)
    assert m.ctx[1].state != 1
    assert live_reload(m, d0, d3, moved, spi0)["outcome"] == "reloaded"
    m.run(2_000, stop_when_idle=False)
    assert m.ctx[1].state == 1 and not m.ff.valid
    back = live_reload(m, d3, d0, spi0, spi3)
    assert back["outcome"] == "reloaded", back


def test_a_violation_between_segments_is_reported():
    """MISO driven for 1 us in the gap where a reload happens: the oracle saw it and the
    experiment's summary dropped it."""
    i2c, spi0, spi3 = packages()
    d0, _ = compose([i2c, spi0], CLOCK)
    rng = random.Random(3)
    rows, judged, gaps, end = spi_schedule(spi0.contract, spi3.contract, rng, 2)
    tape = [rng.randrange(256) for _ in range(256)]
    txs = [i2c_oracle.Transaction(0x42405A03, 1, 2)]
    choices = i2c_oracle.random_choices(i2c.contract, txs, rng, long_holds=0.0)
    _, _, miso, _ = run(d0, (i2c.contract, spi0.contract, spi3.contract), txs, [300], choices, rows, tape, until=end)
    assert not any(s.get("between_segments") for s in judge_spi(judged, miso, tape, end))
    low = sorted([*miso, (gaps[0], 0), (gaps[0] + 50, 1)])
    [between] = [s for s in judge_spi(judged, low, tape, end) if s.get("between_segments")]
    assert between["violations"][0]["tick"] == gaps[0]
