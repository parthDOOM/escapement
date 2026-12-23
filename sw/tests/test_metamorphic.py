"""Runs of the chip that must look alike (test/cosim/metagen.py): the tests that need no model.

Each mode found faults that the simulator and the RTL shared (3.4.2, D-87 to D-89), so the
last test here makes sure it would find them again."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "test" / "cosim"))

import metagen                                    # noqa: E402
from escert import certify                        # noqa: E402
from esciss import machine                        # noqa: E402


@pytest.mark.parametrize("first", range(0, 120, 20))
@pytest.mark.parametrize("mode", sorted(metagen.MODES))
def test_runs_that_must_look_alike(mode, first):
    bad = [r for r in map(metagen.check, ((mode, s) for s in range(first, first + 20))) if r]
    assert not bad, "\n".join(bad)


def _old_overlap(self, x, k, cm, e, c, q, _new=machine.Machine._admit):
    """Step 6 as it was: the end of the last window compared over half the 32-bit range."""
    if e.kind == machine.EXPECT and x.expect_admitted:
        x.last_expect_end = self.now + ((x.last_expect_end - self.now + (1 << 31)) % (1 << 32) - (1 << 31))
    return _new(self, x, k, cm, e, c, q)


def test_the_idle_test_finds_a_window_that_comes_round(monkeypatch):
    monkeypatch.setattr(machine.Machine, "_admit", _old_overlap)
    assert any(metagen.check(("idle", s)) for s in range(120))


def test_the_restart_test_finds_a_capture_that_runs_on(monkeypatch):
    class Forgets(machine.Capture):
        by = property(lambda self: None, lambda self, v: None)
    monkeypatch.setattr(machine, "Capture", Forgets)
    assert any(metagen.check(("restart", s)) for s in range(60))


@pytest.mark.parametrize("first", range(0, 60, 20))
def test_a_certified_program_does_not_fault_after_a_long_wait(first):
    """The certificate checker's rules for a tick the chip keeps over a wait (sec. 6.2 step 6, 7.3):
    whatever it certifies runs without a fault, however long the host is silent."""
    checked = 0
    for seed in range(first, first + 20):
        image = metagen.assemble(metagen.idle_program(seed))
        if certify(image)[0].status == "CHECKED":
            checked += 1
            for wait in metagen.JUMPS[seed % 2::2]:
                assert not metagen.IdleRun(seed, wait).m.ff.valid, (seed, wait)
    assert checked
