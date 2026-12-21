"""Packages: composition checks and a live reload of one package while another runs."""

import pytest

from eschost.packages import ROOT, build, compose
from eschost.reload_experiment import experiment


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
