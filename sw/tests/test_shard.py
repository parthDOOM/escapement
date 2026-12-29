"""What CI spreads over machines: the shares of the software tests (conftest.py), the co-simulation cases."""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import part

HERE = Path(__file__).resolve().parent


@pytest.mark.parametrize("n", [1, 2, 3, 7])
def test_the_shares_are_a_partition(n):
    items = list(range(20))
    mine = [part(items, f"{k}/{n}") for k in range(1, n + 1)]
    assert sorted(x for a, _ in mine for x in a) == items
    assert all(sorted(a + b) == items for a, b in mine)


@pytest.mark.parametrize("bad", ["0/3", "4/3", "2", "a/b"])
def test_a_wrong_share_is_an_error(bad):
    with pytest.raises(ValueError, match="SW_SHARD"):
        part([], bad)


def test_ci_runs_every_share():
    """The matrix of the software job names each share of its N once, and pytest obeys it."""
    yaml = (HERE.parents[1] / ".github/workflows/test.yaml").read_text(encoding="utf-8")
    job = yaml[yaml.index("\n  software:"):yaml.index("\n  verification:")]
    shards = [int(x) for x in re.search(r"shard: \[(.*)\]", job)[1].split(",")]
    n = int(re.search(r"SW_SHARD: \$\{\{ matrix\.shard \}\}/(\d+)", job)[1])
    assert shards == list(range(1, n + 1)) and f"of {n})" in job

    def tests(share):
        r = subprocess.run([sys.executable, "-m", "pytest", "--co", "-q", "-p", "no:cacheprovider", str(HERE / "test_shard.py")],
                           capture_output=True, text=True, env={**os.environ, "SW_SHARD": share})
        return [x for x in r.stdout.splitlines() if "::" in x]
    assert sorted(x for k in shards for x in tests(f"{k}/{n}")) == sorted(tests("")) != []


def test_ci_sees_every_cosimulation_case(monkeypatch):
    """run_parallel.py reads the names of the cases from fw_cases.py's text."""
    monkeypatch.syspath_prepend(str(HERE.parents[1] / "test/cosim"))
    monkeypatch.setenv("COSIM_CASES", "all")
    import fw_cases
    import run_parallel
    assert sorted(run_parallel.firmware_cases()) == sorted(fw_cases.FIRMWARE_CASES)
